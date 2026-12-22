"""Lecture des dalles LAS/LAZ/COPC, avec une marge prise chez les voisines."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import laspy
import numpy as np

# Codes de classification du LiDAR HD (IGN)
SOL = (2, 9, 66)            # sol, eau, points virtuels
VEGETATION = (3, 4, 5)
BATIMENT = 6
BRUIT = (7, 18, 65)         # bruit bas, bruit haut, artefacts


@dataclass(frozen=True)
class Dalle:
    chemin: Path
    xmin: float
    ymin: float
    xmax: float
    ymax: float
    nb_points: int

    @property
    def nom(self) -> str:
        return self.chemin.name.split(".")[0]

    def touche(self, autre: Dalle, marge: float) -> bool:
        return (self.xmin - marge < autre.xmax and self.xmax + marge > autre.xmin
                and self.ymin - marge < autre.ymax and self.ymax + marge > autre.ymin)


@dataclass
class Nuage:
    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    classe: np.ndarray

    def __len__(self) -> int:
        return len(self.x)

    def filtre(self, masque: np.ndarray) -> Nuage:
        return Nuage(self.x[masque], self.y[masque], self.z[masque], self.classe[masque])


def _bord_bas(v: float) -> float:
    return float(np.floor(v + 0.02))


def _bord_haut(v: float) -> float:
    return float(np.ceil(v - 0.02))


def decrire(chemin: Path) -> Dalle:
    """Lit seulement l'en-tête : rapide même sur des centaines de dalles."""
    with laspy.open(chemin) as f:
        h = f.header
        if h.point_count == 0:
            raise ValueError("dalle vide")
        return Dalle(chemin, _bord_bas(h.mins[0]), _bord_bas(h.mins[1]),
                     _bord_haut(h.maxs[0]), _bord_haut(h.maxs[1]), h.point_count)


def lister(dossier: Path) -> tuple[list[Dalle], dict[str, str]]:
    """Renvoie les dalles lisibles et, à part, les fichiers en erreur."""
    dalles, erreurs = [], {}
    for p in sorted(Path(dossier).iterdir()):
        if p.suffix.lower() not in (".las", ".laz"):
            continue
        try:
            dalles.append(decrire(p))
        except Exception as e:  # noqa: BLE001 - un fichier abîmé ne doit pas bloquer le lot
            erreurs[p.name] = f"{type(e).__name__} : {e}"
    return dalles, erreurs


def lire_emprise(d: Dalle, emprise: tuple[float, float, float, float]) -> Nuage:
    x0, y0, x1, y1 = emprise
    if d.chemin.name.lower().endswith(".copc.laz"):
        # COPC : seuls les blocs utiles sont décompressés
        with laspy.CopcReader.open(str(d.chemin)) as f:
            morceaux = [f.query(laspy.copc.Bounds(np.array([x0, y0]), np.array([x1, y1])))]
    else:
        with laspy.open(d.chemin) as f:
            morceaux = list(f.chunk_iterator(2_000_000))
    sorties = []
    for m in morceaux:
        x, y = np.asarray(m.x), np.asarray(m.y)
        cl = np.asarray(m.classification)
        ok = (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1) & ~np.isin(cl, BRUIT)
        sorties.append((x[ok], y[ok], np.asarray(m.z)[ok].astype("f4"), cl[ok].astype("u1")))
    return Nuage(*(np.concatenate(c) for c in zip(*sorties)))


def lire(d: Dalle, voisines: list[Dalle], marge: float) -> Nuage:
    """Points de la dalle plus une bande de `marge` mètres chez les voisines."""
    emprise = (d.xmin - marge, d.ymin - marge, d.xmax + marge, d.ymax + marge)
    nuages = [lire_emprise(v, emprise) for v in [d, *voisines]]
    return Nuage(*(np.concatenate([getattr(n, c) for n in nuages])
                   for c in ("x", "y", "z", "classe")))
