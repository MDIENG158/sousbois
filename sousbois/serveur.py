"""Interface web : python -m sousbois.serveur, puis http://localhost:8000

Pensée pour une personne sur son poste : un seul traitement à la fois, pas de comptes.
"""
from __future__ import annotations

import filecmp
import os
import shutil
import tempfile
import threading
from functools import lru_cache
from pathlib import Path
from typing import Annotated

import geopandas as gpd
import numpy as np
import rasterio
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .pipeline import Reglages, lancer
from .points import BATIMENT, SOL, VEGETATION, lire_emprise, lister
from .rendu import COUCHES, emprise, image

WEB = Path(__file__).parent / "web"
DEMO = Path(os.environ.get("SOUSBOIS_DEMO", Path(__file__).parents[1] / "data" / "demo"))
NOMS = {"demo": "Extrait de démonstration", "fichiers": "Mes dalles", "dossier": "Dossier du serveur"}


class Atelier:
    """État du traitement en cours et du dernier résultat."""

    def __init__(self) -> None:
        self.travail = Path(tempfile.mkdtemp(prefix="sousbois_"))
        self.verrou = threading.Lock()
        self.phase, self.message = "vide", ""
        self.fait = self.total = self.version = 0
        self.source = "demo"
        self.bilan: dict = {}

    @property
    def entree(self) -> Path:
        if self.source == "fichiers":
            return self.travail / "depots"
        return DEMO if self.source == "demo" else Path(os.environ["SOUSBOIS_DONNEES"])

    @property
    def sortie(self) -> Path:
        return self.travail / f"sortie_{self.source}"

    def suivre(self, fait: int, total: int, message: str) -> None:
        self.fait, self.total, self.message = fait, total, message

    def traiter(self, reglages: Reglages, processus: int) -> None:
        try:
            self.bilan = lancer(self.entree, self.sortie, reglages, processus, self.suivre)
            if not self.bilan["dalles"]:
                raise ValueError("Aucune dalle n'a pu être traitée. " + " ".join(
                    f"{n} : {e}." for n, e in self.bilan["erreurs"].items()))
            self.version += 1
            self.phase = "pret"
        except Exception as e:  # noqa: BLE001 - affiché dans l'interface
            self.message = str(e) if isinstance(e, ValueError) else f"{type(e).__name__} : {e}"
            self.phase = "erreur"


def deposer(fichiers: list[UploadFile], dossier: Path) -> None:
    """Range les dépôts. Un fichier identique garde sa date, donc il ne sera pas recalculé."""
    dossier.mkdir(exist_ok=True)
    gardes = set()
    for f in fichiers:
        nom = Path((f.filename or "").replace("\\", "/")).name
        if Path(nom).suffix.lower() not in (".las", ".laz"):
            raise HTTPException(400, f"« {nom} » n'est pas un fichier LAS ou LAZ.")
        if nom in gardes:
            raise HTTPException(400, f"« {nom} » est présent deux fois.")
        gardes.add(nom)
        tmp = dossier / f"{nom}.depot"
        with tmp.open("wb") as g:
            shutil.copyfileobj(f.file, g, 1 << 20)
        if (dossier / nom).exists() and filecmp.cmp(tmp, dossier / nom, shallow=False):
            tmp.unlink()
        else:
            tmp.replace(dossier / nom)
    for vieux in dossier.iterdir():
        if vieux.name not in gardes:
            vieux.unlink()


def creer_app() -> FastAPI:
    app = FastAPI(title="Sous-bois", version="2.1.0")
    a = Atelier()

    def pret() -> None:
        if a.phase != "pret":
            raise HTTPException(409, "Aucun résultat disponible pour le moment.")

    @lru_cache(maxsize=4)
    def arbres(version: int) -> gpd.GeoDataFrame | None:
        p = a.sortie / "arbres.gpkg"
        return gpd.read_file(p) if p.exists() else None

    @lru_cache(maxsize=24)
    def png(version: int, couche: str, cote: int | None):
        return image(a.sortie, couche, cote)

    @app.get("/api/etat")
    def etat() -> dict:
        return {"phase": a.phase, "message": a.message, "fait": a.fait, "total": a.total,
                "version": a.version, "source": NOMS[a.source], "coeurs": os.cpu_count() or 1,
                "dossier": bool(os.environ.get("SOUSBOIS_DONNEES"))}

    @app.post("/api/traitements", status_code=202)
    def traitement(source: Annotated[str, Form()] = "demo", pas: Annotated[float, Form()] = 0.5,
                   hauteur_min: Annotated[float, Form(ge=1, le=30)] = 3,
                   processus: Annotated[int, Form(ge=1, le=64)] = 1,
                   fichiers: Annotated[list[UploadFile] | None, File()] = None) -> dict:
        if source not in NOMS or (source == "dossier" and not os.environ.get("SOUSBOIS_DONNEES")):
            raise HTTPException(400, "Source de données inconnue.")
        if source == "fichiers" and not fichiers:
            raise HTTPException(400, "Ajoutez au moins une dalle LAS ou LAZ.")
        try:
            reglages = Reglages(pas=pas, hauteur_min=hauteur_min)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        if not a.verrou.acquire(blocking=False):
            raise HTTPException(409, "Un traitement est déjà en cours.")
        avant = a.phase
        try:
            if a.phase == "en_cours":
                raise HTTPException(409, "Un traitement est déjà en cours.")
            a.phase, a.message, a.fait, a.total = "en_cours", "Lecture des dalles", 0, 0
            if source == "fichiers":
                deposer(fichiers or [], a.travail / "depots")
            a.source = source
            threading.Thread(target=a.traiter, args=(reglages, processus), daemon=True).start()
        except BaseException:
            a.phase = avant
            raise
        finally:
            a.verrou.release()
        return {"phase": a.phase}

    @app.get("/api/resultat")
    def resultat() -> dict:
        pret()
        g = arbres(a.version)
        liste = []
        if g is not None:
            formes = g.geometry.simplify(0.25)
            liste = [{"id": i, "h": h, "s": s, "x": x, "y": y,
                      "p": np.round(np.array(f.exterior.coords), 2).tolist()}
                     for i, (h, s, x, y, f) in enumerate(
                         zip(g.hauteur_m, g.houppier_m2, g.x, g.y, formes, strict=True))]
        couches = [{"id": k, **v, "legende": png(a.version, k, None)[1]} for k, v in COUCHES.items()]
        return {"version": a.version, "source": NOMS[a.source], "emprise": emprise(a.sortie),
                "bilan": a.bilan, "couches": couches, "arbres": liste}

    @app.get("/api/couches/{couche}.png")
    def vue(couche: str, cote: int | None = None) -> Response:
        pret()
        if couche not in COUCHES or (cote is not None and not 16 <= cote <= 2400):
            raise HTTPException(404, "Couche inconnue.")
        return Response(png(a.version, couche, cote)[0], media_type="image/png")

    @app.get("/api/arbres/{i}/points")
    def silhouette(i: int) -> dict:
        """Tranche de 3 m d'épaisseur du nuage d'origine, à travers le sommet de l'arbre."""
        pret()
        g = arbres(a.version)
        if g is None or not 0 <= i < len(g):
            raise HTTPException(404, "Arbre inconnu.")
        t = g.iloc[i]
        x0, _, x1, _ = t.geometry.bounds
        demi = float(max(t.x - x0, x1 - t.x, t.hauteur_m * 0.6)) + 2
        cadre = (t.x - demi, t.y - 1.5, t.x + demi, t.y + 1.5)
        morceaux = [lire_emprise(d, cadre) for d in lister(a.entree)[0]
                    if d.xmin < cadre[2] and d.xmax > cadre[0] and d.ymin < cadre[3] and d.ymax > cadre[1]]
        x, z, c = (np.concatenate([getattr(m, k) for m in morceaux]) for k in ("x", "z", "classe"))
        with rasterio.open(a.sortie / "mnt" / "mosaique.vrt") as f:
            sol = float(next(f.sample([(t.x, t.y)]))[0])
        if len(x) > 5000:
            k = np.random.default_rng(0).choice(len(x), 5000, replace=False)
            x, z, c = x[k], z[k], c[k]
        groupe = np.select([np.isin(c, SOL), np.isin(c, VEGETATION), c == BATIMENT], [0, 1, 2], 3)
        return {"demi": round(demi, 2), "h": float(t.hauteur_m), "x": np.round(x - t.x, 2).tolist(),
                "z": np.round(z - sol, 2).tolist(), "g": groupe.tolist()}

    @app.get("/api/archive.zip")
    def archive() -> FileResponse:
        pret()
        cible = a.travail / f"sousbois_{a.version}"
        if not cible.with_suffix(".zip").exists():
            shutil.make_archive(str(cible), "zip", a.sortie)
        return FileResponse(cible.with_suffix(".zip"), filename="sousbois.zip")

    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    app.state.atelier = a
    return app


def main() -> None:
    import uvicorn
    hote, port = os.environ.get("SOUSBOIS_HOTE", "127.0.0.1"), int(os.environ.get("SOUSBOIS_PORT", "8000"))
    print(f"Sous-bois : http://localhost:{port}")
    uvicorn.run(creer_app(), host=hote, port=port, log_level="warning")


if __name__ == "__main__":
    main()
