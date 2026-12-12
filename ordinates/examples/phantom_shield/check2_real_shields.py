"""Check 2b: phantom vs real shield, separating the effects: shield width (finite size),
edge-on placement, closeness to a scatterer (reflection back), for two responses behind:
flux in a 1 cm layer (particles that went through the shield) and current out of the back."""
import sys
import time

import numpy as np

import mc3d
import slab1d
import world as W
import xsdata as X

NU = int(sys.argv[1]) if len(sys.argv) > 1 else 1_000_000
NS = int(sys.argv[2]) if len(sys.argv) > 2 else 500_000
B = 20
mugrid = np.linspace(0, 1, 1001)


def tables(d):
    mu, Tf, _ = slab1d.transfer([(X.STEEL, d)], 0, X.st, X.ss, X.response, N=256, h=0.02)
    _, Tc, _ = slab1d.transfer([(X.STEEL, d)], 0, X.st, X.ss, X.response, N=256, h=0.02,
                               detector="current")
    f = np.array([np.interp(mugrid, mu, Tf[g]) for g in range(X.G)])
    c = np.array([np.interp(mugrid, mu, Tc[g]) for g in range(X.G)])
    return f, c


Tf, Tc = tables(W.D)
flat = np.repeat(X.response[:, None], mugrid.size, 1)          # r_g for a plain current

# configurations: (label, shield box, front plane, patch, back plane, detector layer)
C = []
def cfg(label, shield, axis, front, sign, lo, hi, back, det):
    C.append(dict(label=label, shield=shield, axis=axis, front=front, sign=sign, lo=lo, hi=hi,
                  back=back, det=det))
pat = dict(lo=(-5, -5), hi=(5, 5))
cfg("P1 40x40", ((50, 60), (-20, 20), (-20, 20)), 0, 50, +1, **pat, back=60, det=((60, 61), (-5, 5), (-5, 5)))
cfg("P1 80x80", ((50, 60), (-40, 40), (-40, 40)), 0, 50, +1, **pat, back=60, det=((60, 61), (-5, 5), (-5, 5)))
cfg("P1 wall to wall", ((50, 60), (-60, 50), (-40, 40)), 0, 50, +1, **pat, back=60, det=((60, 61), (-5, 5), (-5, 5)))
cfg("P2 40x40 by the wall", ((80, 90), (10, 50), (-20, 20)), 0, 80, +1, lo=(25, -5), hi=(35, 5), back=90,
    det=((90, 91), (25, 35), (-5, 5)))
cfg("P3 edge-on (faces wall)", ((70, 110), (30, 40), (-20, 20)), 1, 40, -1, lo=(-5, 85), hi=(5, 95), back=30,
    det=((85, 95), (29, 30), (-5, 5)))
cfg("P4 40x40, 2 cm from block", ((32, 42), (-20, 20), (-20, 20)), 0, 32, +1, **pat, back=42,
    det=((42, 43), (-5, 5), (-5, 5)))
cfg("P4 wall to wall, 2 cm", ((32, 42), (-60, 50), (-40, 40)), 0, 32, +1, **pat, back=42,
    det=((42, 43), (-5, 5), (-5, 5)))

# one unshielded run scores every phantom: front patches with the flux and current tables
planes = []
for c in C:
    planes.append(dict(axis=c["axis"], node=W.node(c["axis"], c["front"]), sign=c["sign"],
                       lo=c["lo"], hi=c["hi"], tables=np.stack([Tf, Tc])))
t0 = time.time()
base = W.base_mat()
un = mc3d.Run(W.xe, W.ye, W.ze, base, X.st, X.ss, W.SOURCE, X.spectrum, implicit=True,
              planes=planes, mugrid=mugrid).run(NU, B, seed=101)
print(f"unshielded: {un.N:.1e} histories in {un.seconds:.0f} s", flush=True)

print(f"\n{'configuration':28s} | {'flux behind: real':>20s} {'phantom':>10s} {'ratio':>7s} |"
      f" {'current out: real':>20s} {'phantom':>10s} {'ratio':>7s}")
res = []
for q, c in enumerate(C):
    m = W.put(base, c["shield"], X.STEEL)
    back = dict(axis=c["axis"], node=W.node(c["axis"], c["back"]), sign=c["sign"], lo=c["lo"],
                hi=c["hi"], tables=np.stack([flat]))
    sh = mc3d.Run(W.xe, W.ye, W.ze, m, X.st, X.ss, W.SOURCE, X.spectrum, implicit=True,
                  boxes=[W.det_cells(c["det"])], planes=[back], mugrid=mugrid,
                  tag=X.STEEL).run(NS, B, seed=300 + q)
    V = W.det_volume(c["det"])
    rf, ef = mc3d.stats((sh.boxt_b[:, 0, :] / V * X.response).sum(1))
    rc, ec = mc3d.stats(sh.pl_b[:, 0, 0, :].sum(1))
    pf, epf = mc3d.stats(un.pl_b[:, q, 0, :].sum(1))
    pc, epc = mc3d.stats(un.pl_b[:, q, 1, :].sum(1))
    ratio_f, ratio_c = pf / rf, pc / rc
    erf = np.hypot(ef, epf); erc = np.hypot(ec, epc)
    res.append((c["label"], rf, pf, ratio_f, erf, rc, pc, ratio_c, erc))
    print(f"{c['label']:28s} | {rf:.3e} ±{ef*100:4.1f}%  {pf:.3e} {ratio_f:6.3f}±{erf*ratio_f:.3f} |"
          f" {rc:.3e} ±{ec*100:4.1f}%  {pc:.3e} {ratio_c:6.3f}±{erc*ratio_c:.3f}   ({sh.seconds:.0f} s)",
          flush=True)
print(f"\ntotal {time.time()-t0:.0f} s")
