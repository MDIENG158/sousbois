"""Orchestration : parallèle, reprise après coupure, une dalle en erreur n'arrête pas le lot."""
from __future__ import annotations

import hashlib
import json
import multiprocessing
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from pathlib import Path
from xml.sax.saxutils import escape

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio

from . import __version__
from .arbres import detecter
from .points import Dalle, lire, lister
from .qualite import validation_croisee
from .terrain import Grille, micro_relief, modeles, ombrage

RASTERS = ("mnt", "mns", "mnh", "ombrage", "micro_relief", "distance_sol", "occupation")


@dataclass(frozen=True)
class Reglages:
    pas: float = 0.5
    marge: float = 25.0
    hauteur_min: float = 3.0
    seuil_fiable: float = 2.0   # m : au-delà, le MNT est jugé extrapolé
    epsg: int = 2154

    def __post_init__(self):
        if not 0.1 <= self.pas <= 10 or abs(1 / self.pas - round(1 / self.pas)) > 1e-9 and self.pas % 1:
            raise ValueError("pas invalide : utiliser 0,2 / 0,25 / 0,5 m ou un nombre entier de mètres")


def _empreinte(d: Dalle, voisines: list[Dalle], r: Reglages) -> str:
    """Change si la dalle, une voisine, un réglage ou la version du code change."""
    etat = [(v.chemin.name, v.chemin.stat().st_size, v.chemin.stat().st_mtime_ns)
            for v in [d, *sorted(voisines, key=lambda v: v.nom)]]
    return hashlib.sha256(json.dumps([etat, asdict(r), __version__]).encode()).hexdigest()


def _ecrire(chemin: Path, a: np.ndarray, transform, epsg: int, nodata) -> None:
    """GeoTIFF optimisé pour le cloud (COG), écrit puis renommé : jamais de fichier à moitié fait."""
    tmp = chemin.with_suffix(".tmp.tif")
    with rasterio.open(tmp, "w", driver="COG", height=a.shape[0], width=a.shape[1], count=1,
                       dtype=a.dtype, crs=f"EPSG:{epsg}", transform=transform, nodata=nodata,
                       compress="deflate") as f:
        f.write(a, 1)
    os.replace(tmp, chemin)


def traiter(d: Dalle, voisines: list[Dalle], sortie: Path, r: Reglages) -> dict:
    t0 = time.perf_counter()
    n = lire(d, voisines, r.marge)
    # la grille de calcul déborde de la dalle, mais seulement là où il y a des points
    gx0, gy0 = max(d.xmin - r.marge, np.floor(n.x.min())), max(d.ymin - r.marge, np.floor(n.y.min()))
    gx1, gy1 = min(d.xmax + r.marge, np.ceil(n.x.max())), min(d.ymax + r.marge, np.ceil(n.y.max()))
    g = Grille.depuis(gx0, gy0, gx1, gy1, r.pas)
    m = modeles(n, g)
    m["ombrage"] = ombrage(m["mnt"], r.pas)
    m["micro_relief"] = micro_relief(m["mnt"], r.pas)
    # 1 sol, 2 végétation, 3 bâtiment
    m["occupation"] = np.select([m["bati"], m["vegetation"] >= 0.5], [3, 2], 1).astype("u1")

    emprise = (d.xmin, d.ymin, d.xmax, d.ymax)
    arbres = detecter(m["vegetation"], m["bati"], g, emprise, f"EPSG:{r.epsg}", r.hauteur_min)

    coeur = Grille.depuis(*emprise, r.pas)
    l0, c0 = round((g.y1 - coeur.y1) / r.pas), round((coeur.x0 - g.x0) / r.pas)
    vue = np.s_[l0:l0 + coeur.lignes, c0:c0 + coeur.colonnes]
    for nom in RASTERS:
        _ecrire(sortie / nom / f"{d.nom}.tif", m[nom][vue], coeur.transform, r.epsg,
                0 if m[nom].dtype == np.uint8 else -9999)
    chemin_arbres = sortie / "arbres" / f"{d.nom}.parquet"
    arbres.to_parquet(chemin_arbres)

    return {
        "dalle": d.nom, "points": d.nb_points, "surface_m2": (d.xmax - d.xmin) * (d.ymax - d.ymin),
        "densite_pts_m2": round(d.nb_points / ((d.xmax - d.xmin) * (d.ymax - d.ymin)), 1),
        "arbres": len(arbres),
        "terrain_fiable_pct": round(float((m["distance_sol"][vue] <= r.seuil_fiable).mean()) * 100, 1),
        "canopee_pct": round(float((m["vegetation"][vue] >= r.hauteur_min).mean()) * 100, 1),
        "validation": validation_croisee(n, g),
        "secondes": round(time.perf_counter() - t0, 2),
    }


def _vrt(dossier: Path, epsg: int) -> None:
    """Mosaïque virtuelle : QGIS ouvre toute la zone comme une seule couche."""
    fichiers = sorted(p for p in dossier.glob("*.tif") if ".tmp" not in p.name)
    if not fichiers:
        return
    infos = []
    for p in fichiers:
        with rasterio.open(p) as f:
            infos.append((p.name, f.bounds, f.width, f.height, f.res[0], f.dtypes[0], f.nodata))
    pas, dtype, nodata = infos[0][4], infos[0][5], infos[0][6]
    x0, y1 = min(i[1].left for i in infos), max(i[1].top for i in infos)
    w = round((max(i[1].right for i in infos) - x0) / pas)
    h = round((y1 - min(i[1].bottom for i in infos)) / pas)
    gdal = {"float32": "Float32", "uint8": "Byte"}[dtype]
    src = "".join(
        f'<ComplexSource><SourceFilename relativeToVRT="1">{escape(n)}</SourceFilename>'
        f'<SourceBand>1</SourceBand><SrcRect xOff="0" yOff="0" xSize="{cw}" ySize="{ch}"/>'
        f'<DstRect xOff="{round((b.left - x0) / pas)}" yOff="{round((y1 - b.top) / pas)}" '
        f'xSize="{cw}" ySize="{ch}"/><NODATA>{nodata}</NODATA></ComplexSource>'
        for n, b, cw, ch, *_ in infos)
    (dossier / "mosaique.vrt").write_text(
        f'<VRTDataset rasterXSize="{w}" rasterYSize="{h}"><SRS>EPSG:{epsg}</SRS>'
        f'<GeoTransform>{x0}, {pas}, 0, {y1}, 0, {-pas}</GeoTransform>'
        f'<VRTRasterBand dataType="{gdal}" band="1"><NoDataValue>{nodata}</NoDataValue>{src}'
        f'</VRTRasterBand></VRTDataset>', encoding="utf-8")


def lancer(entree: Path, sortie: Path, reglages: Reglages | None = None, processus: int = 1,
           suivi=lambda fait, total, message: None) -> dict:
    entree, sortie, reglages = Path(entree), Path(sortie), reglages or Reglages()
    dalles, erreurs = lister(entree)
    if not dalles:
        raise ValueError(f"aucune dalle LAS/LAZ lisible dans {entree}")
    noms = [d.nom for d in dalles]
    if len(set(noms)) != len(noms):
        raise ValueError("deux dalles portent le même nom")
    for s in (*RASTERS, "arbres"):
        (sortie / s).mkdir(parents=True, exist_ok=True)
    registre = sortie / "registre.json"
    connu = json.loads(registre.read_text("utf-8")) if registre.exists() else {}

    # une dalle retirée de l'entrée disparaît aussi des sorties
    for vieux in set(connu) - set(noms):
        for s in RASTERS:
            (sortie / s / f"{vieux}.tif").unlink(missing_ok=True)
        (sortie / "arbres" / f"{vieux}.parquet").unlink(missing_ok=True)
        del connu[vieux]

    a_faire = []
    for d in dalles:
        vois = [v for v in dalles if v is not d and d.touche(v, reglages.marge)]
        cle = _empreinte(d, vois, reglages)
        complet = all((sortie / s / f"{d.nom}.tif").exists() for s in RASTERS)
        if connu.get(d.nom, {}).get("empreinte") != cle or not complet:
            a_faire.append((d, vois, cle))
    ignorees, total = len(dalles) - len(a_faire), len(dalles)
    suivi(ignorees, total, f"{ignorees} dalle(s) déjà à jour")

    t0, fait = time.perf_counter(), ignorees

    def noter(d, cle, resultat=None, erreur=None):
        nonlocal fait
        fait += 1
        if erreur is None:
            connu[d.nom] = {"empreinte": cle, **resultat}
            tmp = registre.with_suffix(".tmp")
            tmp.write_text(json.dumps(connu, indent=1, ensure_ascii=False), "utf-8")
            os.replace(tmp, registre)
        else:
            erreurs[d.chemin.name] = f"{type(erreur).__name__} : {erreur}"
        suivi(fait, total, d.nom if erreur is None else f"{d.nom} : ÉCHEC")

    if processus <= 1:
        for d, v, cle in a_faire:
            try:
                res = traiter(d, v, sortie, reglages)
            except Exception as e:  # noqa: BLE001 - consigné, le lot continue
                noter(d, cle, erreur=e)
            else:
                noter(d, cle, res)
    elif a_faire:
        # « spawn » : avec « fork », les fils d'exécution déjà ouverts (serveur web, pyarrow) bloquent tout
        with ProcessPoolExecutor(processus, multiprocessing.get_context("spawn")) as pool:
            futurs = {pool.submit(traiter, d, v, sortie, reglages): (d, cle) for d, v, cle in a_faire}
            for f in as_completed(futurs):
                e = f.exception()
                noter(*futurs[f], None if e else f.result(), e)

    for s in RASTERS:
        _vrt(sortie / s, reglages.epsg)
    parts = [gpd.read_parquet(p) for p in sorted((sortie / "arbres").glob("*.parquet"))]
    pleins = [p for p in parts if len(p)]
    if pleins:
        tous = gpd.GeoDataFrame(pd.concat(pleins, ignore_index=True), crs=pleins[0].crs)
        tous.to_file(sortie / "arbres.gpkg", driver="GPKG")
    else:
        (sortie / "arbres.gpkg").unlink(missing_ok=True)
    bilan = {"version": __version__, "reglages": asdict(reglages), "traitees": len(a_faire),
             "deja_a_jour": ignorees, "secondes": round(time.perf_counter() - t0, 2),
             "erreurs": erreurs, "dalles": [
                 {k: v for k, v in connu[n].items() if k != "empreinte"} for n in noms if n in connu]}
    (sortie / "bilan.json").write_text(json.dumps(bilan, indent=1, ensure_ascii=False), "utf-8")
    return bilan
