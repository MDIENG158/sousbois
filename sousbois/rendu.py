"""Images de la carte : chaque raster devient un PNG coloré, allégé pour les grandes zones."""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling

from .terrain import ombrage

COTE_MAX = 2400

# Couleurs de la maquette, du plus bas au plus haut
RAMPES = {
    "terrain": ["#3f5d4c", "#8d8a5b", "#e6c48a", "#f7ecd2"],
    "hauteur": ["#f1efe3", "#b9dcae", "#5fae74", "#1f6b45", "#0d3a2a"],
    "relief": ["#1d5c6b", "#8fbcc0", "#f3f1e8", "#eda873", "#a83c0b"],
    "confiance": ["#dfe8d6", "#f2cf9a", "#ff8a4c", "#8f2f08"],
}
COUCHES = {
    "ensemble": {"titre": "Vue d'ensemble", "aide": "Sol, végétation et bâtiments, ombrés"},
    "terrain": {"titre": "Terrain nu", "aide": "Altitude du sol, sans arbres ni toits", "unite": "m"},
    "hauteur": {"titre": "Hauteurs", "aide": "Hauteur au-dessus du sol", "unite": "m"},
    "relief": {"titre": "Micro-relief", "aide": "Écart au relief voisin : fossés, talus, chemins", "unite": "m"},
    "confiance": {"titre": "Confiance", "aide": "Distance au point sol mesuré le plus proche", "unite": "m"},
}


def _rvb(h: str) -> list[int]:
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


def _colorer(a: np.ndarray, rampe: str, bas: float, haut: float) -> np.ndarray:
    c = np.array([_rvb(h) for h in RAMPES[rampe]], float)
    t = np.clip((np.nan_to_num(a, nan=bas) - bas) / max(haut - bas, 1e-6), 0, 1)
    return np.stack([np.interp(t, np.linspace(0, 1, len(c)), c[:, i]) for i in range(3)], -1)


def _lire(sortie: Path, nom: str, mode=Resampling.average) -> tuple[np.ndarray, float]:
    with rasterio.open(sortie / nom / "mosaique.vrt") as f:
        k = max(1.0, max(f.shape) / COTE_MAX)
        a = f.read(1, out_shape=(round(f.height / k), round(f.width / k)), masked=True, resampling=mode)
        return a.astype("f4").filled(np.nan), f.res[0] * k


def emprise(sortie: Path) -> list[float]:
    with rasterio.open(sortie / "mnt" / "mosaique.vrt") as f:
        return list(f.bounds)


def _ombre(a: np.ndarray, pas: float, force: float) -> np.ndarray:
    o = ombrage(np.nan_to_num(a, nan=float(np.nanmean(a))), pas).astype("f4") / 255
    return (1 - force + force * o / 0.7)[..., None]


def image(sortie: Path, couche: str, cote: int | None = None) -> tuple[bytes, dict]:
    """Renvoie le PNG et sa légende (couleurs, bornes)."""
    legende: dict = {}
    if couche == "ensemble":
        mns, pas = _lire(sortie, "mns")
        occ, _ = _lire(sortie, "occupation", Resampling.nearest)
        h, _ = _lire(sortie, "mnh")
        base = np.array([_rvb("#e6c48a"), _rvb("#6fbf82"), _rvb("#f1efe9")], float)
        rvb = base[np.clip(np.nan_to_num(occ, nan=1).astype(int) - 1, 0, 2)]
        # plus l'arbre est haut, plus le vert est profond
        fonce = np.where(occ == 2, 1 - 0.4 * np.clip(np.nan_to_num(h) / 20, 0, 1), 1)[..., None]
        rvb, vide = rvb * fonce * _ombre(mns, pas, 0.75), np.isnan(mns)
    else:
        nom = {"terrain": "mnt", "hauteur": "mnh", "relief": "micro_relief", "confiance": "distance_sol"}[couche]
        a, pas = _lire(sortie, nom)
        if couche == "relief":
            v = max(0.1, float(np.nanpercentile(np.abs(a), 98)))
            bas, haut = -v, v
        elif couche == "terrain":
            bas, haut = (float(v) for v in np.nanpercentile(a, [1, 99]))
        else:
            bas, haut = 0.0, max(1.0, float(np.nanpercentile(a, 99.5)))
        rvb, vide = _colorer(a, couche, bas, haut), np.isnan(a)
        if couche == "terrain":
            rvb = rvb * _ombre(a, pas, 0.8)
        legende = {"couleurs": RAMPES[couche], "bas": round(bas, 2), "haut": round(haut, 2),
                   "unite": COUCHES[couche]["unite"]}
    rvba = np.dstack([np.clip(rvb, 0, 255), np.where(vide, 0, 255)]).astype("u1")
    im = Image.fromarray(rvba, "RGBA")
    if cote:
        im.thumbnail((cote, cote))
    f = io.BytesIO()
    im.save(f, "PNG")
    return f.getvalue(), legende
