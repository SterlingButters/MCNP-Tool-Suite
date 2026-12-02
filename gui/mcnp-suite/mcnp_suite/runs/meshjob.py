"""The mesher as a cluster job, with no import from the rest of the suite (only tetforge):
the job folder gets this file and a pickle of the tetforge model and its options; every
MPI rank meshes its share of the model (``tetforge.parallel.mesh_mpi``, domain
decomposition) and rank 0 writes the mesh.

    python meshjob.py mesh_job.pkl       -> mesh.pkl next to it
"""
from __future__ import annotations

import os
import pickle
import sys
import time


def job(model, options: dict) -> dict:
    """The model and the mesher's options as the job file holds them."""
    return {"model": model, "options": dict(options)}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    path = argv[0]
    with open(path, "rb") as fh:
        d = pickle.load(fh)
    try:
        from mpi4py import MPI
        comm = MPI.COMM_WORLD
    except ImportError:
        comm = None
    t0 = time.time()
    if comm is not None and comm.Get_size() > 1:
        from tetforge.parallel import mesh_mpi
        opts = {k: v for k, v in d["options"].items() if k in _MESHER_KEYS}
        mesh = mesh_mpi(d["model"], comm=comm, **opts)
        me = comm.Get_rank()
    else:
        from tetforge.mesher import mesh as serial
        mesh, me = serial(d["model"], **d["options"]), 0
    if me == 0:
        with open(os.path.join(os.path.dirname(os.path.abspath(path)), "mesh.pkl"), "wb") as fh:
            pickle.dump(mesh, fh)
        print(f"meshed: {mesh.tets.shape[0]:,} tets in {time.time() - t0:.1f} s", flush=True)
    return 0


# the serial mesher's options (mesh_mpi takes the same ones)
_MESHER_KEYS = {"h_max", "h_min", "curvature_angle", "cells_across", "gradation",
                "feature_angle", "surface_tol", "max_radius_edge", "min_dihedral", "smooth",
                "gap_tol", "max_points", "seed", "verbose"}


if __name__ == "__main__":
    sys.exit(main())
