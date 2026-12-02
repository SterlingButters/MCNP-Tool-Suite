"""Solve a few problems and save what they give: run alone, or under mpiexec with
``mpi`` (angular decomposition, ordinates.parallel); test_parallel compares the two."""
import sys

import numpy as np

import ordinates as od


def problems():
    e = np.linspace(0, 8, 9)
    mat = np.zeros((2, 8, 8), int)
    mat[:, :, 5:] = 1
    # mirrors on x- (one face) and on both z faces (lagged); vacuum elsewhere
    g = od.Grid(e, e, [0, 2, 4], mat, bc=("reflect", "vacuum", "vacuum", "vacuum",
                                          "reflect", "reflect"))
    ss = np.zeros((2, 2, 2, 2))
    ss[0, 0] = [[0.30, 0.20], [0.02, 0.50]]            # down- and upscatter
    ss[1, 0] = [[0.60, 0.40], [0.05, 1.10]]
    ss[:, 1] = 0.2 * ss[:, 0]
    xs = od.MGXS([[0.9, 1.0], [1.4, 1.8]], ss, bounds=np.array([20.0, 1.0, 1e-11]))
    src = [od.point_source((1.5, 4.2, 1.0), [0.7, 0.3]),
           od.volume_source(od.box(g, (0, 0, 0), (2, 3, 2)), [1.0, 0.0])]
    tal = [od.cell_flux("far", od.box(g, (6, 2, 0), (8, 6, 2))),
           od.surface_flux("plane", "x", 5.0),
           od.point_flux("point", (7.5, 4.0, 1.0))]
    out = {}
    for solver, acc in (("gmres", "dsa"), ("si", None)):
        f = od.forward(g, xs, src, tal, quad="qr4x4", pn=1, solver=solver, accel=acc,
                       tol=1e-10)
        out[f"phi_{solver}"] = f.solution.scalar()
        out[f"tal_{solver}"] = np.array([f[t.name].value for t in tal])
        out[f"sweeps_{solver}"] = np.array(f.solution.sweeps)
    w = od.weight_windows(g, xs, src, [tal[0]], method="cadis", quad="qr4x4", pn=1,
                          solver="gmres", tol=1e-10)
    out["adjoint"] = w.adjoint.scalar()
    out["lower"] = w.cadis.lower
    return out


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[2] == "mpi":
        from mpi4py import MPI
        od.parallel.use(MPI.COMM_WORLD)
    r = problems()
    if od.parallel.rank() == 0:
        np.savez(sys.argv[1], ranks=od.parallel.size(), **r)
