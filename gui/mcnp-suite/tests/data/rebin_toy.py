# Generator of tests/data/rebin_covariance.npz (python3 rebin_toy.py 1 20000 thin; 2 30000 deep).
"""Neutron slowing down in a hydrogenous slab: track-length flux in a detector region,
binned in energy, with every history's score vector kept -> the exact covariance."""
import sys

import numpy as np

rng = np.random.default_rng(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
NB = 48
edges = np.logspace(-8, np.log10(2.0), NB + 1)          # MeV
def run(N, thick, det, absorb, aniso):
    S = np.zeros((N, NB))
    for h in range(N):
        x, mu, E, w = 0.0, 1.0, 2.0, 1.0
        while True:
            sig = 1.0 + 0.5 / np.sqrt(E / 1e-6 + 1)     # 1/cm, rises at low E
            d = -np.log(rng.random()) / sig
            x1 = x + mu * d
            lo, hi = det                              # track length inside [lo, hi]
            a, b = sorted((x, x1))
            l = max(0.0, min(b, hi) - max(a, lo))
            if l > 0:
                S[h, np.searchsorted(edges, E) - 1] += w * l
            if x1 < 0 or x1 > thick:
                break
            x = x1
            if rng.random() < absorb(E):
                break
            E *= rng.random()                         # elastic on H
            if E < 1e-8:
                break
            mu = 2 * rng.random() - 1 if not aniso else np.clip(rng.random() ** 0.5 * 2 - 1, -1, 1)
    return S
cases = {"thin":  dict(thick=10, det=(4, 6), absorb=lambda E: 0.02, aniso=False),
         "deep":  dict(thick=14, det=(11, 14), absorb=lambda E: 0.03 + 0.1 * (E < 1e-6), aniso=True)}
for name, kw in [(n, k) for n, k in cases.items() if n in sys.argv[3:]]:
    S = run(int(sys.argv[2]) if len(sys.argv) > 2 else 20000, **kw)
    np.save(f"S_{name}.npy", S)
    print(name, "scoring histories", (S.sum(1) > 0).mean())
