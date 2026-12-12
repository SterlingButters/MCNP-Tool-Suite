"""Check 4: a vehicle's response function A(E, Omega) from one adjoint S_N solve, against
Monte Carlo plane waves, direction by direction and folded with free fields."""
import math
import pathlib
import sys
import time

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import vehicle as V
import xsdata as X

NPER = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000
QUADS = ["qr4x4", "qr8x8", "qr16x16"]

sn = {}
for qn in QUADS:
    for fcs in (False, True):
        if fcs and qn == "qr16x16":
            continue
        t = time.time()
        d, w, A, sol = V.sn_response(qn, fcs=fcs)
        if fcs:
            A = A + V.uncollided(d)
        sn[(qn, fcs)] = (d, w, A)
        print(f"S_N {qn} {'first-collision' if fcs else 'plain':15s} {time.time()-t:5.0f} s, "
              f"{d.shape[0]} directions", flush=True)

# --- direction by direction on qr8x8's directions
d8, w8, A8 = sn[("qr8x8", False)]
_, _, A8f = sn[("qr8x8", True)]
Au = V.uncollided(d8)
rng = np.random.default_rng(5)
los = np.argsort(-Au[0])[:8]                       # the most direct lines of sight
others = rng.choice(np.setdiff1d(np.arange(len(d8)), los), 16, replace=False)
pick = np.r_[los, others]
print(f"\nMonte Carlo plane waves at {len(pick)} of qr8x8's directions (8 with the most direct "
      "line of sight to the target), groups 0 and 1")
rows = []
t = time.time()
for n in pick:
    for g in (0, 1):
        m, e = V.mc(V.beam(d8[n], g), nper=NPER, batches=32, seed=int(n) * 4 + g)
        rows.append((n, g, m, e, A8[g, n], A8f[g, n], Au[g, n]))
print(f"({time.time()-t:.0f} s)")
rows = np.array(rows)
for g in (0, 1):
    r = rows[rows[:, 1] == g]
    for lab, sel in (("line of sight", np.isin(r[:, 0], los)), ("other", ~np.isin(r[:, 0], los))):
        rr = r[sel]
        ep = rr[:, 4] / rr[:, 2] - 1
        ef = rr[:, 5] / rr[:, 2] - 1
        print(f"  g{g} {lab:13s} MC error {np.median(rr[:,3])*100:4.1f}%  |  S_N plain: median |err| "
              f"{np.median(np.abs(ep))*100:5.1f}%, worst {ep[np.argmax(np.abs(ep))]*100:+6.1f}%  |  "
              f"first-collision: median {np.median(np.abs(ef))*100:5.1f}%, worst {ef[np.argmax(np.abs(ef))]*100:+6.1f}%")

# --- folded with free fields
def field(m):
    return dict(p=[0.5, 0.3, 0.2], kind=[0, 1, 2], m=m, kappa=3.0,
                spec=[[0.8, 0.15, 0.05, 0.0], [0.4, 0.3, 0.2, 0.1], [0.2, 0.3, 0.3, 0.2]])


def nearest_interp(d, A, u, k=4):
    """A at direction u: inverse-angle weights of the k nearest ordinates."""
    c = d @ u
    idx = np.argsort(-c)[:k]
    ang = np.arccos(np.clip(c[idx], -1, 1)) + 1e-9
    wt = 1 / ang
    return (A[:, idx] * wt).sum(1) / wt.sum()


def fold(key, f):
    d, w, A = sn[key]
    m = np.asarray(f["m"], float); m /= np.linalg.norm(m)
    p, spec = np.asarray(f["p"]), np.asarray(f["spec"])
    kap = f["kappa"]
    fv = kap / (4 * np.pi * np.sinh(kap)) * np.exp(kap * (d @ m))
    beam_dirs = A.copy()
    if key[1]:                                       # exact uncollided at the beam direction
        Ab = V.uncollided(m[None])[:, 0] + nearest_interp(d, A - V.uncollided(d), m)
    else:
        Ab = nearest_interp(d, A, m)
    R = 0.0
    for g in range(X.G):
        R += p[0] * spec[0, g] * Ab[g]
        R += p[1] * spec[1, g] * (w * fv * A[g]).sum()
        R += p[2] * spec[2, g] * (w * A[g]).sum() / (4 * np.pi)
    return R


print("\nfolded with a free field (half a beam, 30% a lobe around it, 20% isotropic):"
      " S_N / Monte Carlo")
fields = {"beam through the porthole": [0.1, -1, 0.05],
          "beam through engine and skin": [1, -0.3, -0.2],
          "beam down through the roof": [0.2, 0.1, -1]}
hdr = "  ".join(f"{q}{' fc' if f else ''}" for (q, f) in sn)
print(f"{'':32s} {'MC':>10s}   " + "  ".join(f"{(q + (' fcs' if f else '')):>12s}" for (q, f) in sn))
for name, m in fields.items():
    f = field(m)
    mc, e = V.mc(f, nper=4 * NPER, batches=32, seed=99)
    print(f"{name:32s} {mc:.3e} ±{e*100:3.1f}% " + "  ".join(f"{fold(k, f)/mc:12.3f}" for k in sn))
