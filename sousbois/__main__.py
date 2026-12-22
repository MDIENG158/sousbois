"""python -m sousbois data/demo sorties -j 4"""
import argparse
import sys
from pathlib import Path

from .pipeline import Reglages, lancer


def main() -> int:
    p = argparse.ArgumentParser(prog="sousbois", description="Terrain, hauteurs et arbres depuis le LiDAR HD")
    p.add_argument("entree", type=Path)
    p.add_argument("sortie", type=Path)
    p.add_argument("--pas", type=float, default=0.5, help="résolution en mètres")
    p.add_argument("--marge", type=float, default=25, help="recouvrement entre dalles en mètres")
    p.add_argument("--hauteur-min", type=float, default=3, help="hauteur minimale d'un arbre")
    p.add_argument("-j", "--processus", type=int, default=1)
    a = p.parse_args()
    try:
        b = lancer(a.entree, a.sortie, Reglages(a.pas, a.marge, a.hauteur_min), a.processus,
                   lambda f, t, m: print(f"[{f}/{t}] {m}", flush=True))
    except (ValueError, OSError) as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 2
    print(f"{b['traitees']} traitée(s), {b['deja_a_jour']} déjà à jour, {b['secondes']} s, "
          f"{sum(d['arbres'] for d in b['dalles'])} arbres")
    for nom, e in b["erreurs"].items():
        print(f"  ÉCHEC {nom} : {e}", file=sys.stderr)
    return 1 if b["erreurs"] else 0


if __name__ == "__main__":
    sys.exit(main())
