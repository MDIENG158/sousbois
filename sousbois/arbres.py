"""Détection des arbres un par un : sommets puis découpage des houppiers."""
from __future__ import annotations

import geopandas as gpd
import numpy as np
from rasterio import features
from scipy import ndimage
from shapely.geometry import shape
from skimage.segmentation import watershed

from .terrain import Grille

COLONNES = ["hauteur_m", "houppier_m2", "x", "y", "geometry"]


def _rayon_recherche(h: np.ndarray) -> np.ndarray:
    """Plus l'arbre est haut, plus sa couronne est large (Popescu & Wynne, 2004, feuillus)."""
    return (3.09632 + 0.00895 * h ** 2) / 2


def detecter(vegetation: np.ndarray, bati: np.ndarray, g: Grille,
             emprise: tuple[float, float, float, float], crs,
             hauteur_min: float = 3.0, houppier_min: float = 4.0) -> gpd.GeoDataFrame:
    """Ne garde que les arbres dont le sommet est dans `emprise` : pas de doublon entre dalles."""
    h = np.where(bati, 0, vegetation)
    h = ndimage.grey_closing(h, size=3)
    h = ndimage.gaussian_filter(h, 0.6 / g.pas)

    rayon = np.maximum(1, np.round(_rayon_recherche(h) / g.pas)).astype(int)
    sommets = np.zeros(h.shape, bool)
    haut = h >= hauteur_min
    for r in np.unique(rayon[haut]):
        yy, xx = np.ogrid[-r:r + 1, -r:r + 1]
        voisin = ndimage.maximum_filter(h, footprint=xx ** 2 + yy ** 2 <= r ** 2)
        sommets |= haut & (rayon == r) & (h == voisin)

    marques, nb = ndimage.label(sommets, structure=np.ones((3, 3)))
    if nb == 0:
        return gpd.GeoDataFrame(columns=COLONNES, geometry="geometry", crs=crs)
    zones = watershed(-h, marques, mask=h >= hauteur_min / 2)
    # un houppier s'arrête là où la hauteur tombe sous 40 % du sommet
    pics = ndimage.maximum(h, marques, np.arange(nb + 1))
    zones[h < 0.4 * pics[zones]] = 0

    lignes = []
    centres = ndimage.center_of_mass(sommets, marques, np.arange(1, nb + 1))
    brute = ndimage.maximum(np.where(bati, 0, vegetation), zones, np.arange(1, nb + 1))
    formes: dict[int, list] = {}
    for geo, v in features.shapes(zones.astype("i4"), mask=zones > 0, transform=g.transform):
        formes.setdefault(int(v), []).append(shape(geo))
    x0, y0, x1, y1 = emprise
    for i, (li, co) in enumerate(centres, start=1):
        x, y = g.x0 + (co + 0.5) * g.pas, g.y1 - (li + 0.5) * g.pas
        if i not in formes or not (x0 <= x < x1 and y0 <= y < y1):
            continue
        poly = max(formes[i], key=lambda p: p.area)
        if poly.area >= houppier_min:
            lignes.append((round(float(brute[i - 1]), 2), round(poly.area, 1),
                           round(x, 2), round(y, 2), poly))
    return gpd.GeoDataFrame(lignes, columns=COLONNES, geometry="geometry", crs=crs)
