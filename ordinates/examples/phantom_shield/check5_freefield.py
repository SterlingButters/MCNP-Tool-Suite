"""Check 5: the free-field half. S_N's free field (first-collision source, angular flux
rebuilt along rays from the emission density) folded with the vehicle's response function,
against a Monte Carlo that folds the same function along its tracks."""
import pathlib
import sys
import time

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import freefield as FF
import vehicle as V
import xsdata as X

NPER = int(sys.argv[1]) if len(sys.argv) > 1 else 200_000
t = time.time()
d, w, A, _ = V.sn_response("qr8x8", fcs=True)
Atab = A + V.uncollided(d)                      # the vehicle's response function, qr8x8
print(f"vehicle A(E, Omega): {time.time()-t:.0f} s")
points = [(370, 310, 310), (450, 310, 310), (530, 310, 310), (410, 430, 310), (250, 250, 470)]
dist = [np.linalg.norm(np.array(p) - FF.SOURCE) for p in points]

t = time.time()
mc = FF.mc_fold(Atab, d, points, nper=NPER)
print(f"Monte Carlo {32*NPER:.1e} histories: {time.time()-t:.0f} s")
mflux = mc[:, :, 0].mean(0); mfold = mc[:, :, 1].sum(2)
fold_m = mfold.mean(0); fold_e = mfold.std(0, ddof=1) / np.sqrt(mfold.shape[0]) / fold_m

for quad in ("qr4x4", "qr8x8"):
    t = time.time()
    res, flux, sol = FF.sn_fold(Atab, d, points, quad=quad)
    print(f"\nS_N free field with {quad}, rays rebuilt on qr16x16: {time.time()-t:.0f} s")
    print(f"{'point':18s} {'distance':>8s} {'mfp(fast)':>9s} {'MC fold':>16s} {'S_N/MC':>7s} "
          f"{'uncollided share':>17s} {'flux S_N/MC by group':>28s}")
    for q, p in enumerate(points):
        unc, coll = res[q]
        R = (unc + coll).sum()
        fr = flux[q] / mflux[q]
        print(f"{str(p):18s} {dist[q]:7.0f}  {dist[q]*X.st[X.AIR,0]:8.1f}  {fold_m[q]:.3e} ±{fold_e[q]*100:3.1f}% "
              f"{R/fold_m[q]:7.3f} {unc.sum()/R:16.2f}   " + " ".join(f"{v:5.2f}" for v in fr))
