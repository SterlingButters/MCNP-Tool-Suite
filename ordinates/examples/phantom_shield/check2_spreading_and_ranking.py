"""Check 2d (3-D world): (1) the lateral spreading explanation: the phantom at the centre vs
the phantom integrated over the whole face, for wall-to-wall shields at three distances;
(2) which incident groups and angles carry the response behind: real shield (particles
tagged with the group and angle at which they entered it) vs the phantom's T."""
import sys
import numpy as np
import mc3d, slab1d, world as W, xsdata as X

NU = int(sys.argv[1]) if len(sys.argv) > 1 else 1_000_000
NS = int(sys.argv[2]) if len(sys.argv) > 2 else 1_000_000
B = 20
NA = 5
mugrid = np.linspace(0, 1, 1001)
d = float(sys.argv[3]) if len(sys.argv) > 3 else 10.0
if len(sys.argv) > 4 and sys.argv[4] == "flat":
    X.response = np.ones(X.G)
mu, Tf, _ = slab1d.transfer([(X.STEEL, d)], 0, X.st, X.ss, X.response, N=256, h=0.02)
_, Tc, _ = slab1d.transfer([(X.STEEL, d)], 0, X.st, X.ss, X.response, N=256, h=0.02, detector="current")
print(f"shield {d} cm, response behind {X.response}")
Tf = np.array([np.interp(mugrid, mu, Tf[g]) for g in range(X.G)])
Tc = np.array([np.interp(mugrid, mu, Tc[g]) for g in range(X.G)])
flat = np.repeat(X.response[:, None], mugrid.size, 1)
abin = np.minimum((mugrid * NA).astype(int), NA - 1)
masked = [Tf * (abin == a)[None, :] for a in range(NA)]

W.xe = np.unique(np.r_[W.xe, 111.0, [v + d for v in (32, 50, 100)], [v + d + 1 for v in (32, 50, 100)]])
xe, ye, ze = W.xe, W.ye, W.ze
base = W.base_mat()
cen = ((-5, -5), (5, 5))
whole = ((-60, -40), (50, 40))
configs = [(f"wall to wall at x=32 (2 cm from block)", 32, 32 + d),
           (f"wall to wall at x=50", 50, 50 + d),
           (f"wall to wall at x=100", 100, 100 + d)]
planes = []
for _, f, _b in configs:
    for (lo, hi) in (cen, whole):
        planes.append(dict(axis=0, node=W.node(0, f), sign=1, lo=lo, hi=hi,
                           tables=np.stack([Tc, Tf] + masked)))
un = mc3d.Run(xe, ye, ze, base, X.st, X.ss, W.SOURCE, X.spectrum, planes=planes,
              mugrid=mugrid).run(NU, B, seed=11)
print(f"unshielded {un.N:.1e} histories, {un.seconds:.0f} s\n")
print("current out of the back face per cm^2: real / phantom")
print(f"{'':42s} {'centre 10x10':>26s} {'whole face 110x80':>26s}")
shares = []
for c, (label, f, b_) in enumerate(configs):
    m = W.put(base, ((f, b_), (-60, 50), (-40, 40)), X.STEEL)
    backs = [dict(axis=0, node=W.node(0, b_), sign=1, lo=lo, hi=hi, tables=np.stack([flat]))
             for (lo, hi) in (cen, whole)]
    di = W.node(0, b_)
    box = (di, di + 1, *W.cells(ye, -5, 5), *W.cells(ze, -5, 5))
    sh = mc3d.Run(xe, ye, ze, m, X.st, X.ss, W.SOURCE, X.spectrum, planes=backs, boxes=[box],
                  mugrid=mugrid, tag=X.STEEL, tag_axis=0, angle_bins=NA).run(NS, B, seed=50 + c)
    out = []
    for k in range(2):
        rc, ec = mc3d.stats(sh.pl_b[:, k, 0, :].sum(1))
        pc, epc = mc3d.stats(un.pl_b[:, 2 * c + k, 0, :].sum(1))
        out.append(f"{pc/rc:6.3f} ± {np.hypot(ec, epc)*pc/rc:.3f}")
    print(f"{label:42s} {out[0]:>26s} {out[1]:>26s}", flush=True)
    # shares by entering group and angle (flux in the 1 cm layer behind the centre)
    t = (sh.boxt_b[:, 0] * X.response[None, None, None, :]).sum(-1).mean(0)   # (G, NA)
    p = np.array([[un.pl_b[:, 2 * c, 2 + a, g].mean() for a in range(NA)] for g in range(X.G)])
    shares.append((label, t / t.sum(), p / p.sum()))

print("\nshare of the response behind the centre by the group in which it entered the shield")
print(f"{'':42s} {'real (g0..g3)':>28s}   {'phantom (g0..g3)':>28s}")
for label, t, p in shares:
    print(f"{label:42s} " + " ".join(f"{v:6.3f}" for v in t.sum(1)) + "   " + " ".join(f"{v:6.3f}" for v in p.sum(1)))
print("\n... and by the cosine at which it entered (bins 0-.2 .. .8-1)")
for label, t, p in shares:
    print(f"{label:42s} " + " ".join(f"{v:6.3f}" for v in t.sum(0)) + "   " + " ".join(f"{v:6.3f}" for v in p.sum(0)))
