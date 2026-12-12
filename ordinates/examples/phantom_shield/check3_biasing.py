"""Check 3: does FW-CADIS on the phantom response converge what matters behind a shield that
could be anywhere? Same Monte Carlo, three ways: analog (implicit capture), FW-CADIS on the
flux of every void voxel (the usual global windows), FW-CADIS on the phantom response
R(c) = sum_g Tbar_g phi_g(c) of every void voxel. Windows from ordinates."""
import pathlib
import sys
import time

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))     # ordinates itself
import ordinates as od
from ordinates.cadis import fw_cadis_source

import mc3d
import slab1d
import xsdata as X

SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0     # Monte Carlo time per method
ROOM = X.WET if (len(sys.argv) > 2 and sys.argv[2] == "wet") else X.CONCRETE
print("room material:", ["", "concrete", "", "", "moderating concrete"][ROOM])
B = 20

# world: 5 cm voxels; concrete source block x<30, concrete wall 60<x<90 (y<50), side wall y>50
h = 5.0
xe = np.arange(0, 120 + h, h); ye = np.arange(-60, 60 + h, h); ze = np.arange(-40, 40 + h, h)
cx, cy, cz = (0.5 * (e[1:] + e[:-1]) for e in (xe, ye, ze))
Z, Y, Xc = np.meshgrid(cz, cy, cx, indexing="ij")
mat = np.full(Xc.shape, X.VOID, np.int64)
mat[Xc < 30] = ROOM
mat[(Xc > 60) & (Xc < 90)] = ROOM
mat[(Y > 50) & (Xc > 30)] = ROOM
mat = mat.ravel()
r0 = np.array([12.5, 2.5, 2.5])
grid = od.Grid(xe, ye, ze, mat)
xs = X.mgxs()
void = mat == X.VOID
behind = void & (Xc.ravel() > 90)
front = void & (Xc.ravel() < 60)
vol = grid.volume

# the shield template: 10 cm steel, dose-like response behind; orientation-averaged Tbar
mu, T, _ = slab1d.transfer([(X.STEEL, 10.0)], 0, X.st, X.ss, X.response, N=256, h=0.02)
xg, wg = np.polynomial.legendre.leggauss(256)
Tbar = slab1d.tbar(mu, T, wg[xg > 0])          # weights of the positive cosines (symmetric set)
print("Tbar by group:", " ".join(f"{v:.3e}" for v in Tbar))

t0 = time.time()
quad = od.quadrature.make("qr4x4")
fwd = od.forward(grid, xs, [od.point_source(r0, X.spectrum)], [], quad=quad, normalize=False,
                 accel="dsa", tol=1e-6)
phi_sn = fwd.solution.scalar()                       # (G, cells), per source particle
print(f"forward S_N {time.time()-t0:.0f} s")

windows = {}
for name, resp in (("flux FW-CADIS", np.where(void[None, :], 1.0, 0.0) * np.ones((X.G, 1))),
                   ("phantom FW-CADIS", np.where(void[None, :], 1.0, 0.0) * Tbar[:, None])):
    q = fw_cadis_source(fwd.solution, resp)
    t1 = time.time()
    adj = od.solve(od.Problem(grid, xs, quad, source=q), adjoint=True, accel="dsa", tol=1e-6)
    cad = od.cadis(adj, X.spectrum[None, :], grid, ratio=5.0, points=[r0])
    c0 = grid.cell_index(r0)
    windows[name] = (cad.lower, cad.biased[:, c0] / cad.biased[:, c0].sum())
    print(f"{name}: adjoint {time.time()-t1:.0f} s; biased source spectrum "
          + " ".join(f"{v:.3f}" for v in windows[name][1]))


def run(name, nper, seed):
    kw = dict(implicit=True, mesh=True)
    if name != "analog":
        lower, pb = windows[name]
        kw.update(wl=lower, ratio=5.0, src_bias=pb)
    return mc3d.Run(xe, ye, ze, mat, X.st, X.ss, r0, X.spectrum, **kw).run(nper, B, seed=seed)


results = {}
for name in ("analog", "flux FW-CADIS", "phantom FW-CADIS"):
    trial = run(name, 2000, 1)                     # calibrate the time per history
    rate = trial.N / max(trial.seconds, 1e-3)
    nper = max(200, int(SECONDS * rate / B))
    r = run(name, nper, 1000 + len(results))
    results[name] = r
    print(f"{name}: {r.N:.2e} histories in {r.seconds:.0f} s (splits {r.counts[1]:.2e})", flush=True)

print()
# per voxel: phantom response R(c) and the flux, with relative errors and FOM
summary = {}
for name, r in results.items():
    phi_b = r.mesh_b / vol[None, None, :]              # (B, G, cells)
    Rb = (phi_b * Tbar[None, :, None]).sum(1)          # (B, cells)
    R, eR = mc3d.stats(Rb)
    F, eF = mc3d.stats(phi_b.sum(1))
    Gm, eG = mc3d.stats(phi_b)                         # per group
    summary[name] = dict(R=R, eR=eR, F=F, eF=eF, G=Gm, eG=eG, t=r.seconds)

def pct(a, m, q):
    v = a[m]; v = np.where(np.isfinite(v), v, 10.0)
    return np.percentile(v, q)

print("relative error of the phantom response R(c) over the void voxels (equal time per method)")
print(f"{'':18s} {'region':8s} {'median':>8s} {'90th pct':>9s} {'<5%':>6s} {'<10%':>6s}  "
      f"{'median FOM':>11s}")
for name, s in summary.items():
    for lab, m in (("front", front), ("behind", behind)):
        fom = 1.0 / (np.where(np.isfinite(s["eR"]), s["eR"], 10.0) ** 2 * s["t"])
        print(f"{name:18s} {lab:8s} {pct(s['eR'], m, 50)*100:7.2f}% {pct(s['eR'], m, 90)*100:8.2f}% "
              f"{(s['eR'][m] < .05).mean()*100:5.0f}% {(s['eR'][m] < .10).mean()*100:5.0f}%  "
              f"{np.median(fom[m]):11.3g}")

print("\nrelative error of the total flux (what flux FW-CADIS aims at)")
for name, s in summary.items():
    for lab, m in (("front", front), ("behind", behind)):
        print(f"{name:18s} {lab:8s} median {pct(s['eF'], m, 50)*100:6.2f}%  90th {pct(s['eF'], m, 90)*100:6.2f}%")

print("\nflux by group behind the wall (S_N): " + " ".join(f"{v:.3f}" for v in phi_sn[:, behind].mean(1) / phi_sn[:, behind].mean(1).sum())
      + "   share of R: " + " ".join(f"{v:.3f}" for v in (Tbar * phi_sn[:, behind].mean(1)) / (Tbar * phi_sn[:, behind].mean(1)).sum()))
print("\nper group, behind the wall: median relative error of phi_g (g0 carries "
      f"{(Tbar*phi_sn[:, behind].mean(1))[0]/(Tbar*phi_sn[:, behind].mean(1)).sum()*100:.1f}% of R there)")
for name, s in summary.items():
    print(f"{name:18s} " + "  ".join(f"g{g} {pct(s['eG'][g], behind, 50)*100:6.2f}%" for g in range(X.G)))

print("\nunbiased? R summed over each region, relative to flux FW-CADIS (an independent run with"
      " a different game); 1 sigma between independent and fully correlated voxels")
ref = summary["flux FW-CADIS"]
for name in ("analog", "phantom FW-CADIS"):
    s = summary[name]
    for lab, m in (("front", front), ("behind", behind)):
        m = m & np.isfinite(s["eR"]) & np.isfinite(ref["eR"])
        S, Sr = s["R"][m].sum(), ref["R"][m].sum()
        up = np.hypot((s["R"][m] * s["eR"][m]).sum() / S, (ref["R"][m] * ref["eR"][m]).sum() / Sr)
        lo = np.hypot(np.sqrt(((s["R"][m] * s["eR"][m]) ** 2).sum()) / S,
                      np.sqrt(((ref["R"][m] * ref["eR"][m]) ** 2).sum()) / Sr)
        print(f"{name:18s} {lab:8s} {S/Sr:.4f}  (1 sigma {lo:.4f} .. {up:.4f})")
s = summary["phantom FW-CADIS"]
Rsn = (phi_sn * Tbar[:, None]).sum(0)
m = void & (s["eR"] < 0.03)
print(f"S_N forward vs phantom-FW-CADIS MC: median ratio {np.median(Rsn[m]/s['R'][m]):.3f}")
out = pathlib.Path(__file__).resolve().parent / "out"
out.mkdir(exist_ok=True)
np.savez(out / f"check3_{ROOM}.npz", **{f"{k}_{q}": v for k, s in summary.items() for q, v in s.items()
                          if isinstance(v, np.ndarray)}, void=void, behind=behind, front=front,
         Tbar=Tbar, phi_sn=phi_sn)
