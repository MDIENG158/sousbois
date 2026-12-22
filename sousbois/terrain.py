"""Rasters : terrain (MNT), surface (MNS), hauteur (MNH), ombrage, micro-relief."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from affine import Affine
from scipy import ndimage
from scipy.interpolate import LinearNDInterpolator
from scipy.spatial import cKDTree

from .points import BATIMENT, SOL, VEGETATION, Nuage


@dataclass(frozen=True)
class Grille:
    x0: float   # bord gauche
    y1: float   # bord haut
    pas: float
    lignes: int
    colonnes: int

    @classmethod
    def depuis(cls, xmin, ymin, xmax, ymax, pas) -> Grille:
        return cls(xmin, ymax, pas, round((ymax - ymin) / pas), round((xmax - xmin) / pas))

    @property
    def transform(self) -> Affine:
        return Affine(self.pas, 0, self.x0, 0, -self.pas, self.y1)

    def cellule(self, x, y):
        col = np.clip(((x - self.x0) / self.pas).astype("i8"), 0, self.colonnes - 1)
        lig = np.clip(((self.y1 - y) / self.pas).astype("i8"), 0, self.lignes - 1)
        return lig * self.colonnes + col

    def centres(self):
        x = self.x0 + (np.arange(self.colonnes) + 0.5) * self.pas
        y = self.y1 - (np.arange(self.lignes) + 0.5) * self.pas
        return np.meshgrid(x, y)


def _maximum(g: Grille, n: Nuage) -> np.ndarray:
    r = np.full(g.lignes * g.colonnes, -np.inf, "f4")
    np.maximum.at(r, g.cellule(n.x, n.y), n.z)
    r[np.isinf(r)] = np.nan
    return r.reshape(g.lignes, g.colonnes)


def interpoler_sol(x, y, z, g: Grille, cible=None):
    """Triangulation de Delaunay des points sol.

    Les points sont d'abord moyennés par cellule (x, y et z ensemble) : la moyenne
    reste sur le plan local, donc une pente n'introduit pas de biais.
    """
    if len(x) < 3:
        raise ValueError("moins de 3 points sol : terrain impossible à calculer")
    # origine locale : évite les pertes de précision avec les grandes coordonnées
    ox, oy = g.x0, g.y1
    c = g.cellule(x, y)
    n = np.bincount(c, minlength=g.lignes * g.colonnes)
    plein = n > 0
    m = [np.bincount(c, weights=v, minlength=n.size)[plein] / n[plein]
         for v in (x - ox, y - oy, z.astype("f8"))]
    pts = np.column_stack(m[:2])
    if cible is None:
        cx, cy = g.centres()
    else:
        cx, cy = cible
    q = np.column_stack([np.ravel(cx) - ox, np.ravel(cy) - oy])
    r = LinearNDInterpolator(pts, m[2])(q)
    trou = np.isnan(r)              # hors de l'enveloppe des points sol
    if trou.any():
        r[trou] = m[2][cKDTree(pts).query(q[trou])[1]]
    return r.reshape(np.shape(cx)).astype("f4"), plein.reshape(g.lignes, g.colonnes)


def modeles(n: Nuage, g: Grille) -> dict[str, np.ndarray]:
    sol = n.filtre(np.isin(n.classe, SOL))
    mnt, observe = interpoler_sol(sol.x, sol.y, sol.z, g)
    mns = _maximum(g, n)
    # petits trous : médiane des voisins ; grands trous (eau) : terrain
    vides = np.isnan(mns)
    if vides.any():
        proche = ndimage.distance_transform_edt(vides, return_distances=False,
                                                return_indices=True)
        petit = vides & (ndimage.distance_transform_edt(vides) <= 2)
        mns[petit] = mns[tuple(proche)][petit]
        mns = np.where(np.isnan(mns), mnt, mns)
    mns = np.maximum(mns, mnt)
    veg = _maximum(g, n.filtre(np.isin(n.classe, VEGETATION)))
    b = n.filtre(n.classe == BATIMENT)
    bati = np.bincount(g.cellule(b.x, b.y), minlength=mnt.size).reshape(mnt.shape) > 0
    return {
        "mnt": mnt,
        "mns": mns.astype("f4"),
        "mnh": (mns - mnt).astype("f4"),
        "vegetation": np.nan_to_num(np.maximum(veg - mnt, 0), nan=0.0).astype("f4"),
        "bati": bati,
        # distance au point sol le plus proche : plus elle est grande, moins le MNT est sûr
        "distance_sol": (ndimage.distance_transform_edt(~observe) * g.pas).astype("f4"),
    }


def ombrage(mnt: np.ndarray, pas: float, azimuts=(225, 270, 315, 360), hauteur=45) -> np.ndarray:
    """Ombrage multidirectionnel, 0 à 255."""
    dy, dx = np.gradient(mnt, pas)
    pente = np.arctan(np.hypot(dx, dy))
    aspect = np.arctan2(-dx, dy)
    zen = np.radians(90 - hauteur)
    o = np.mean([np.clip(np.cos(zen) * np.cos(pente)
                         + np.sin(zen) * np.sin(pente) * np.cos(np.radians(a) - aspect), 0, 1)
                 for a in azimuts], axis=0)
    return (o * 254 + 1).astype("u1")


def micro_relief(mnt: np.ndarray, pas: float, rayon: float = 10) -> np.ndarray:
    """Écart au relief moyen local : fait ressortir fossés, talus et chemins."""
    return (mnt - ndimage.gaussian_filter(mnt, rayon / pas, mode="nearest")).astype("f4")
