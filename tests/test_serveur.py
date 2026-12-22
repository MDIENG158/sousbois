import io
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sousbois.serveur import creer_app

DEMO = Path(__file__).parents[1] / "data" / "demo"


def attendre(c):
    for _ in range(300):
        e = c.get("/api/etat").json()
        if e["phase"] != "en_cours":
            return e
        time.sleep(0.1)
    raise AssertionError("trop long")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("SOUSBOIS_DONNEES", raising=False)
    with TestClient(creer_app()) as c:
        yield c


def test_parcours_demo(client):
    assert client.get("/api/resultat").status_code == 409
    assert client.post("/api/traitements", data={"source": "demo"}).status_code == 202
    assert attendre(client)["phase"] == "pret"
    r = client.get("/api/resultat").json()
    assert len(r["arbres"]) == 57 and sum(d["points"] for d in r["bilan"]["dalles"]) == 276_547
    for c in r["couches"]:
        i = client.get(f"/api/couches/{c['id']}.png?cote=64")
        assert i.status_code == 200 and i.content.startswith(b"\x89PNG")
    s = client.get("/api/arbres/0/points").json()
    assert len(s["x"]) == len(s["z"]) == len(s["g"]) > 50
    # le point le plus haut de la tranche correspond à la hauteur annoncée, à 1 m près
    veg = [z for z, g in zip(s["z"], s["g"], strict=True) if g == 1]
    assert abs(max(veg) - s["h"]) < 1
    z = zipfile.ZipFile(io.BytesIO(client.get("/api/archive.zip").content))
    assert {"bilan.json", "arbres.gpkg"} <= set(z.namelist())


def test_depot_puis_meme_depot_non_recalcule(client):
    f = sorted(DEMO.glob("*.laz"))[:2]
    envoi = lambda: client.post("/api/traitements", data={"source": "fichiers"},
                                files=[("fichiers", (p.name, p.read_bytes())) for p in f])
    assert envoi().status_code == 202 and attendre(client)["phase"] == "pret"
    assert client.get("/api/resultat").json()["bilan"]["traitees"] == 2
    assert envoi().status_code == 202 and attendre(client)["phase"] == "pret"
    assert client.get("/api/resultat").json()["bilan"]["traitees"] == 0


@pytest.mark.parametrize("nom", ["virus.exe", "../../etc/passwd"])
def test_mauvais_fichier_refuse(client, nom):
    r = client.post("/api/traitements", data={"source": "fichiers"}, files=[("fichiers", (nom, b"x"))])
    assert r.status_code == 400 and client.get("/api/etat").json()["phase"] == "vide"


def test_dalle_illisible_message(client):
    client.post("/api/traitements", data={"source": "fichiers"}, files=[("fichiers", ("a.laz", b"rien"))])
    e = attendre(client)
    assert e["phase"] == "erreur" and "aucune dalle" in e["message"].lower()


def test_dossier_serveur_seulement_si_configure(client):
    assert client.post("/api/traitements", data={"source": "dossier"}).status_code == 400
    assert client.post("/api/traitements", data={"pas": "0.3"}).status_code == 400
