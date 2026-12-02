"""Forward mode against an independent Monte Carlo on the same multigroup data.

A 20 cm cube of a light scatterer (two groups, upscatter) with a 2 cm absorbing slab, an
isotropic fast point source on one side and four tallies on the other: F4 over a box,
F1 and F2 over a 5 x 5 cm window of a plane, F5 at a point. The deterministic answers
are given for two cell schemes and two cell sizes, next to an analog Monte Carlo
(tests/mc_reference.py) with its statistical error.

    python examples/forward_vs_monte_carlo.py [histories, default 2e7]
"""
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "tests"))
import ordinates as od                          # noqa: E402
import mc_reference as mc                       # noqa: E402

XS = od.MGXS([[0.25, 0.4], [0.6, 1.2]],
             np.array([[[[0.12, 0.1], [0.01, 0.34]]], [[[0.3, 0.2], [0.0, 0.7]]]]),
             bounds=np.array([10, 1, 1e-6]))
R0, DET = (4.5, 10.5, 10.5), (15.5, 10.5, 10.5)


def problem(n):
    e = np.linspace(0, 20, n + 1)
    c = 0.5 * (e[1:] + e[:-1])
    mat = np.zeros((n, n, n), int)
    mat[:, :, (c > 10) & (c < 12)] = 1
    g = od.Grid(e, e, e, mat)
    win = ((8, 13), (8, 13))
    tal = [od.cell_flux("F4 box", od.box(g, (14, 8, 8), (17, 13, 13))),
           od.surface_current("F1 window", "x", 13, window=win),
           od.surface_flux("F2 window", "x", 13, window=win),
           od.point_flux("F5 point", DET)]
    return g, tal


def main(histories):
    rows = {}
    for n in (20, 40):
        for scheme in ("sc", "dd"):
            g, tal = problem(n)
            t = time.time()
            f = od.forward(g, XS, [od.point_source(R0, [1, 0])], tal, quad="qr4x4",
                           scheme=scheme, tol=1e-6, groups="krylov")
            rows[f"S_N {scheme}, {20 / n:g} cm ({time.time() - t:.0f} s)"] = \
                [f[t_.name].bins[::-1] for t_ in tal]
    g, tal = problem(20)
    t = time.time()
    f = od.forward_extrapolated(g, XS, [od.point_source(R0, [1, 0])], tal, quad="qr4x4",
                                tol=1e-6, groups="krylov")
    rows[f"S_N sc, 1 + 0.5 cm extrapolated ({time.time() - t:.0f} s)"] = \
        [f[t_.name].bins[::-1] for t_ in tal]
    t = time.time()
    m, e = mc.run(g, XS, R0, [1, 0], histories, (14, 17, 8, 13, 8, 13), 13.0, DET,
                  (8, 13, 8, 13))
    unc = od.fcs.direct(g, XS, R0, [1, 0], DET)
    ref = [m[0] / 75, m[1] + m[2], m[3] / 25, m[4] + unc]
    err = [e[0] / 75, np.hypot(e[1], e[2]), e[3] / 25, e[4]]
    print(f"Monte Carlo: {histories:.3g} histories, {time.time() - t:.0f} s\n")
    for k, t_ in enumerate(tal):
        print(f"{t_.name} (per source neutron)   fast group      thermal group")
        print(f"  {'Monte Carlo':40s}" + "".join(f"{v:.4e} ±{100 * s / v:4.1f}%  "
                                                 for v, s in zip(ref[k], err[k])))
        for name, r in rows.items():
            print(f"  {name:40s}" + "".join(f"{v:.4e} {100 * (v / w - 1):+5.1f}%  "
                                             for v, w in zip(r[k], ref[k])))
        print()


if __name__ == "__main__":
    main(int(float(sys.argv[1])) if len(sys.argv) > 1 else int(2e7))
