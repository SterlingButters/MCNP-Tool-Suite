"""MPI over directions (angular decomposition, mpi4py).

Every rank holds the whole problem and runs the same iteration. A sweep covers only the
rank's share of the directions; the flux moments, the boundary flows and the surface
tallies it produces are then summed over the ranks (Allreduce), so every rank ends every
sweep with the full moments and the iterations (Krylov or source iteration, DSA / TSA,
the group loops) stay identical on all ranks. What is not a sweep (first-collision
sources, diffusion corrections, tallies) is done by every rank alike.

Directions that are each other's mirror images at a reflecting boundary read each other's
outgoing flux, so a direction's whole family of mirror images goes to one rank: with
reflecting boundaries a set of N directions splits into at most N/8 (or N/4, N/2) pieces.

    from mpi4py import MPI
    import ordinates as od
    od.parallel.use(MPI.COMM_WORLD)          # before solving (``use(None)``: back to serial)
    ...                                      # every rank runs the same script

Regular grids only: on tet meshes the sweep order couples directions through lagged
faces, so a tet problem raises while a communicator is in use.
"""
from __future__ import annotations

from typing import Optional

import numpy as np

_COMM = None


def use(comm) -> None:
    """Sweep over the ranks of ``comm`` (an mpi4py communicator); None or one rank: serial."""
    global _COMM
    _COMM = comm if comm is not None and comm.Get_size() > 1 else None


def comm():
    """The communicator in use, or None."""
    return _COMM


def rank() -> int:
    return 0 if _COMM is None else _COMM.Get_rank()


def size() -> int:
    return 1 if _COMM is None else _COMM.Get_size()


def key() -> tuple:
    """What a sweep set-up depends on besides the quadrature: (rank, number of ranks)."""
    return (rank(), size())


def families(mirror: np.ndarray, axes) -> np.ndarray:
    """(n,) family index of each direction: directions joined by mirroring across any of
    ``axes`` (those with a reflecting boundary) are one family."""
    n = mirror.shape[0]
    parent = np.arange(n)

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for d in axes:
        for i in range(n):
            j = mirror[i, d]
            if j >= 0:
                a, b = find(i), find(j)
                if a != b:
                    parent[max(a, b)] = min(a, b)
    roots = np.array([find(i) for i in range(n)])
    _, fam = np.unique(roots, return_inverse=True)
    return fam


def share(fam: np.ndarray, cost: Optional[np.ndarray] = None, ranks: Optional[int] = None,
          me: Optional[int] = None) -> np.ndarray:
    """(n,) bool: the directions rank ``me`` sweeps. Families are dealt out largest first
    to the rank with the least work so far (ties: the lowest rank), the same on every
    rank."""
    ranks = size() if ranks is None else ranks
    me = rank() if me is None else me
    cost = np.ones(fam.size) if cost is None else np.asarray(cost, float)
    nf = int(fam.max()) + 1 if fam.size else 0
    work = np.bincount(fam, weights=cost, minlength=nf)
    load = np.zeros(ranks)
    owner = np.empty(nf, np.int64)
    for f in sorted(range(nf), key=lambda f: (-work[f], f)):
        r = int(np.argmin(load))
        owner[f] = r
        load[r] += work[f]
    return owner[fam] == me


def allreduce(*arrays: np.ndarray) -> None:
    """Sum each array over the ranks, in place (nothing without a communicator)."""
    if _COMM is None:
        return
    from mpi4py import MPI
    for a in arrays:
        if a.size:
            buf = np.ascontiguousarray(a)
            _COMM.Allreduce(MPI.IN_PLACE, buf, op=MPI.SUM)
            if buf is not a:
                a[...] = buf
