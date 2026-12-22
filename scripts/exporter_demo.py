"""Fabrique docs/donnees.js, lu par la démo web, à partir de l'extrait de démonstration."""
import base64
import json
import tempfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from scipy.ndimage import map_coordinates

from sousbois.pipeline import lancer
from sousbois.points import lire, lister
from sousbois.terrain import ombrage

RACINE = Path(__file__).parents[1]


def b64(a):
    return base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()


def main():
    with tempfile.TemporaryDirectory() as t:
        bilan = lancer(RACINE / "data/demo", t)

        def raster(nom):
            with rasterio.open(Path(t) / nom / "mosaique.vrt") as f:
                return f.read(1), f.bounds

        mnt, b = raster("mnt")
        mns, _ = raster("mns")
        dist, _ = raster("distance_sol")
        a = gpd.read_file(Path(t) / "arbres.gpkg")
    dalles, _ = lister(RACINE / "data/demo")
    n = lire(dalles[0], dalles[1:], 200)
    pas, z0 = 0.5, float(np.floor(mnt.min()))
    sol = map_coordinates(mnt, [(b.top - n.y) / pas - 0.5, (n.x - b.left) / pas - 0.5], order=1, mode="nearest")
    groupe = np.select([np.isin(n.classe, (2, 9, 66)), np.isin(n.classe, (3, 4, 5)), n.classe == 6], [0, 1, 2], 3)
    cm = lambda v: np.clip(np.round(v * 100), 0, 65535).astype("<u2")
    ordre = np.random.default_rng(0).permutation(len(n))
    d = {
        "n": len(n), "cote": b.right - b.left, "grille": mnt.shape[0], "z0": z0,
        "xyz": b64(np.column_stack([cm(n.x - b.left), cm(n.y - b.bottom), cm(n.z - z0)])[ordre]),
        "h": b64(cm(n.z - sol)[ordre]), "g": b64(groupe[ordre].astype("u1")),
        "mnt": b64(cm(mnt - z0)), "trou": b64((dist > 0).astype("u1")),
        "ombre": b64(ombrage(mns, pas)),
        "arbres": [[round(x - b.left, 1), round(y - b.bottom, 1), h, c]
                   for x, y, h, c in zip(a.x, a.y, a.hauteur_m, a.houppier_m2, strict=True)],
        "bilan": bilan["dalles"],
    }
    (RACINE / "docs/donnees.js").write_text("window.DEMO=" + json.dumps(d) + ";\n", encoding="utf-8")
    print(len(n), "points,", len(a), "arbres")


if __name__ == "__main__":
    main()
