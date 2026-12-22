import json
import shutil
from pathlib import Path

import geopandas as gpd
import laspy
import numpy as np
import pytest
import rasterio

from sousbois.pipeline import Reglages, lancer
from sousbois.points import lire, lister
from sousbois.terrain import Grille, modeles, ombrage

DEMO = Path(__file__).parents[1] / "data" / "demo"


def ecrire_las(chemin, x, y, z, classe):
    h = laspy.LasHeader(point_format=6, version="1.4")
    h.offsets, h.scales = [np.floor(x.min()), np.floor(y.min()), 0], [0.01] * 3
    las = laspy.LasData(h)
    las.x, las.y, las.z, las.classification = x, y, z, classe
    las.write(chemin)


@pytest.fixture(scope="module")
def foret(tmp_path_factory):
    """Forêt fabriquée sur une pente connue : 2 dalles de 60 m, arbres dont on connaît la position."""
    d = tmp_path_factory.mktemp("foret")
    rng = np.random.default_rng(1)
    X, Y = 700_000, 6_900_000
    x, y = X + rng.random(120_000) * 120, Y + rng.random(120_000) * 60
    sol = lambda a, b: 50 + 0.10 * (a - X) + 0.05 * (b - Y)
    arbres = np.array([(X + 6 + 12 * i, Y + 6 + 12 * j) for i in range(10) for j in range(5)], float)
    arbres += rng.uniform(-1.5, 1.5, arbres.shape)
    haut = rng.uniform(8, 20, len(arbres))
    dist = np.hypot(x[:, None] - arbres[:, 0], y[:, None] - arbres[:, 1])
    k = dist.argmin(1)
    dm = dist[np.arange(len(x)), k]
    cime = (dm < 4) & (rng.random(len(x)) < 0.8)      # 80 % des tirs s'arrêtent dans l'arbre
    z = sol(x, y) + np.where(cime, haut[k] * (1 - 0.5 * (dm / 4) ** 2), 0)
    classe = np.where(cime, 5, 2)
    for i in range(2):
        m = (x >= X + 60 * i) & (x < X + 60 * (i + 1))
        ecrire_las(d / f"d{i}.laz", x[m], y[m], z[m], classe[m])
    return d, sol, arbres, haut


def test_terrain_retrouve_la_pente_sous_les_arbres(foret, tmp_path):
    d, sol, *_ = foret
    lancer(d, tmp_path)
    with rasterio.open(tmp_path / "mnt" / "mosaique.vrt") as f:
        mnt = f.read(1)
        x, y = Grille.depuis(*f.bounds, 0.5).centres()
        assert f.shape == (120, 240)
    dedans = np.s_[4:-4, 4:-4]
    assert np.abs(mnt - sol(x, y))[dedans].max() < 0.05


def test_arbres_retrouves_sans_doublon_au_raccord(foret, tmp_path):
    d, _, vrais, haut = foret
    lancer(d, tmp_path)
    a = gpd.read_file(tmp_path / "arbres.gpkg")
    assert len(a) == len(vrais)
    dist = np.hypot(a.x.values[:, None] - vrais[:, 0], a.y.values[:, None] - vrais[:, 1])
    assert dist.min(1).max() < 1.5
    assert len(set(dist.argmin(1))) == len(vrais)
    assert np.abs(a.hauteur_m.values - haut[dist.argmin(1)]).max() < 1


def test_raccord_invisible_entre_dalles_reelles(tmp_path):
    """Dalle par dalle ou d'un bloc, le terrain doit être le même."""
    lancer(DEMO, tmp_path)
    with rasterio.open(tmp_path / "mnt" / "mosaique.vrt") as f:
        par_dalle, b = f.read(1), f.bounds
    dalles, _ = lister(DEMO)
    bloc = modeles(lire(dalles[0], dalles[1:], 200), Grille.depuis(*b, 0.5))["mnt"]
    assert np.abs(par_dalle - bloc).max() < 0.02


def test_reprise_et_nouvelle_dalle(tmp_path):
    entree, sortie = tmp_path / "in", tmp_path / "out"
    entree.mkdir()
    fichiers = sorted(DEMO.glob("*.laz"))
    shutil.copy2(fichiers[0], entree)
    assert lancer(entree, sortie)["traitees"] == 1
    assert lancer(entree, sortie)["traitees"] == 0
    # une voisine arrive : l'ancienne est recalculée car sa marge a changé
    shutil.copy2(fichiers[1], entree)
    assert lancer(entree, sortie)["traitees"] == 2
    # une dalle part : ses sorties partent aussi
    (entree / fichiers[1].name).unlink()
    b = lancer(entree, sortie)
    assert len(b["dalles"]) == 1 and len(list((sortie / "mnt").glob("*.tif"))) == 1


def test_fichier_abime_nempeche_pas_le_lot(tmp_path):
    entree = tmp_path / "in"
    shutil.copytree(DEMO, entree)
    (entree / "casse.laz").write_bytes(b"pas un nuage")
    tronque = entree / "tronque.laz"
    tronque.write_bytes(next(DEMO.glob("*.laz")).read_bytes()[:60_000])
    b = lancer(entree, tmp_path / "out", processus=2)
    assert "casse.laz" in b["erreurs"]
    assert "tronque.laz" in b["erreurs"]
    json.loads((tmp_path / "out" / "bilan.json").read_text("utf-8"))


def test_ombrage_eclaire_les_versants_ouest():
    x = np.tile(np.arange(20.0), (20, 1))
    assert ombrage(x, 1, azimuts=(270,))[10, 10] > ombrage(-x, 1, azimuts=(270,))[10, 10]


def test_cog_valide(tmp_path):
    from rio_cogeo.cogeo import cog_validate
    lancer(DEMO, tmp_path)
    ok, erreurs, _ = cog_validate(next((tmp_path / "mnt").glob("*.tif")))
    assert ok, erreurs


def test_reglage_absurde_refuse():
    with pytest.raises(ValueError):
        Reglages(pas=0.3)
