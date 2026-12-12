"""Check 2c, part A: a laterally uniform problem (mirrors on y and z, a uniform source in the
block): the phantom formula is exact here except for reflection back and forth between the
shield and the source block. With a black (non-scattering) block it should be exact."""
import sys
import numpy as np
import mc3d, slab1d, xsdata as X

NH = int(sys.argv[1]) if len(sys.argv) > 1 else 200_000
B = 20
mugrid = np.linspace(0, 1, 1001)
d = 10.0
mu, Tf, _ = slab1d.transfer([(X.STEEL, d)], 0, X.st, X.ss, X.response, N=256, h=0.02)
_, Tc, _ = slab1d.transfer([(X.STEEL, d)], 0, X.st, X.ss, X.response, N=256, h=0.02, detector="current")
Tf = np.array([np.interp(mugrid, mu, Tf[g]) for g in range(X.G)])
Tc = np.array([np.interp(mugrid, mu, Tc[g]) for g in range(X.G)])
flat = np.repeat(X.response[:, None], mugrid.size, 1)

xe = np.array([0, 10, 20, 30, 40, 50, 60, 61, 70, 80, 90, 100, 110, 111, 120], float)
ye = ze = np.array([-10.0, 10.0])
lo, hi = (-10, -10), (10, 10)
refl = (False, False, True, True, True, True)

def node(v): return int(np.flatnonzero(np.isclose(xe, v))[0])

print(f"{'block':10s} {'shield at':10s} | {'flux behind: real':>22s} {'phantom':>10s} {'ratio':>13s} |"
      f" {'current out: real':>22s} {'phantom':>10s} {'ratio':>13s}")
for blockmat, bname in ((X.BLACK, "black"), (X.CONCRETE, "concrete")):
    for (s0, s1) in ((30, 40), (50, 60), (100, 110)):
        mat = np.where(0.5 * (xe[1:] + xe[:-1]) < 30, blockmat, X.VOID).astype(np.int64)
        un = mc3d.Run(xe, ye, ze, mat, X.st, X.ss, (0, -10, -10), X.spectrum, source_box=((0, -10, -10), (30, 10, 10)),
                      reflect=refl, planes=[dict(axis=0, node=node(s0), sign=1, lo=lo, hi=hi,
                                                 tables=np.stack([Tf, Tc]))], mugrid=mugrid).run(NH, B, seed=7)
        ms = mat.copy(); ms[(0.5 * (xe[1:] + xe[:-1]) > s0) & (0.5 * (xe[1:] + xe[:-1]) < s1)] = X.STEEL
        det_i = node(s1)
        sh = mc3d.Run(xe, ye, ze, ms, X.st, X.ss, (0, -10, -10), X.spectrum, source_box=((0, -10, -10), (30, 10, 10)),
                      reflect=refl, boxes=[(det_i, det_i + 1, 0, 1, 0, 1)], tag=X.STEEL,
                      planes=[dict(axis=0, node=node(s1), sign=1, lo=lo, hi=hi, tables=np.stack([flat]))],
                      mugrid=mugrid).run(NH, B, seed=9)
        V = (xe[det_i + 1] - xe[det_i]) * 400.0
        rf, ef = mc3d.stats((sh.boxt_b[:, 0].sum((1, 2)) / V * X.response).sum(1))
        rc, ec = mc3d.stats(sh.pl_b[:, 0, 0, :].sum(1))
        pf, epf = mc3d.stats(un.pl_b[:, 0, 0, :].sum(1))
        pc, epc = mc3d.stats(un.pl_b[:, 0, 1, :].sum(1))
        print(f"{bname:10s} {s0:3.0f}-{s1:3.0f} cm | {rf:.4e} ±{ef*100:4.2f}%  {pf:.4e} {pf/rf:6.3f}±{np.hypot(ef,epf)*pf/rf:.3f} |"
              f" {rc:.4e} ±{ec*100:4.2f}%  {pc:.4e} {pc/rc:6.3f}±{np.hypot(ec,epc)*pc/rc:.3f}", flush=True)
