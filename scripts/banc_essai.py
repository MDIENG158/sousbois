"""Mesure le temps et la mémoire sur une dalle fabriquée de 1 km² (10 points/m² par défaut)."""
import resource
import sys
import tempfile
import time
from pathlib import Path

import laspy
import numpy as np

from sousbois.pipeline import Reglages, lancer

densite = float(sys.argv[1]) if len(sys.argv) > 1 else 10
pas = float(sys.argv[2]) if len(sys.argv) > 2 else 0.5
rng = np.random.default_rng(0)
n = int(1e6 * densite)
x, y = rng.random(n) * 1000, rng.random(n) * 1000
z = 60 + 10 * np.sin(x / 90) + 6 * np.cos(y / 70)
cx, cy = (x % 9) - 4.5, (y % 9) - 4.5
d2 = cx ** 2 + cy ** 2
foret = (np.sin(x / 150) + np.cos(y / 130) > 0) & (d2 < 16) & (rng.random(n) < 0.8)
z = z + np.where(foret, 18 * (1 - d2 / 32), 0)
with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    (t / "in").mkdir()
    h = laspy.LasHeader(point_format=6, version="1.4")
    h.offsets, h.scales = [700_000, 6_900_000, 0], [0.01] * 3
    las = laspy.LasData(h)
    las.x, las.y, las.z = x + 700_000, y + 6_900_000, z
    las.classification = np.where(foret, 5, 2)
    las.write(t / "in" / "km.laz")
    del las, x, y, z, cx, cy, d2, foret
    t0 = time.perf_counter()
    b = lancer(t / "in", t / "out", Reglages(pas=pas), processus=1)
    print(f"{n / 1e6:.0f} M points, pas {pas} m : {time.perf_counter() - t0:.0f} s, "
          f"pic {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6:.1f} Go,",
          b["dalles"][0]["arbres"], "arbres", b["erreurs"])
