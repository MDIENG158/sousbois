"""Contrôle du MNT sans donnée de référence : on cache des points sol, puis on les prédit."""
from __future__ import annotations

import numpy as np

from .points import SOL, Nuage
from .terrain import Grille, interpoler_sol


def _bilan(e: np.ndarray) -> dict:
    return {"points": int(e.size), "rmse_cm": round(float(np.sqrt(np.mean(e ** 2))) * 100, 1),
            "biais_cm": round(float(np.mean(e)) * 100, 1),
            "p95_cm": round(float(np.percentile(np.abs(e), 95)) * 100, 1)}


def validation_croisee(n: Nuage, g: Grille, bloc: float = 5.0, part: float = 0.1,
                       fenetre: float = 250.0, graine: int = 0) -> dict:
    """Deux épreuves : points isolés (cas facile), puis blocs entiers retirés.

    La seconde imite un bâtiment ou un couvert dense, là où aucun point n'atteint le sol.
    Sur une grande dalle, le calcul porte sur une fenêtre centrale.
    """
    cx, cy = g.x0 + g.colonnes * g.pas / 2, g.y1 - g.lignes * g.pas / 2
    garde = (np.isin(n.classe, SOL) & (np.abs(n.x - cx) <= fenetre / 2)
             & (np.abs(n.y - cy) <= fenetre / 2))
    s = n.filtre(garde)
    if len(s) < 500:
        return {}
    rng = np.random.default_rng(graine)
    epreuves = {"points_isoles": rng.random(len(s)) < part}
    ib = np.floor((s.x - g.x0) / bloc).astype("i8")
    jb = np.floor((g.y1 - s.y) / bloc).astype("i8")
    ident = ib * 1_000_003 + jb
    blocs = np.unique(ident)
    choisis = rng.choice(blocs, max(1, int(len(blocs) * part)), replace=False)
    epreuves[f"blocs_{bloc:g}m"] = np.isin(ident, choisis)
    sortie = {}
    for nom, cache in epreuves.items():
        if cache.sum() < 20 or (~cache).sum() < 100:
            continue
        v = ~cache
        pred, _ = interpoler_sol(s.x[v], s.y[v], s.z[v], g, (s.x[cache], s.y[cache]))
        sortie[nom] = _bilan(pred - s.z[cache])
    return sortie
