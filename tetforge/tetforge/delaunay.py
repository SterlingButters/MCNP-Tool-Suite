"""
Incremental 3D Delaunay triangulation (Bowyer-Watson), compiled with Numba.

Concepts
--------
Delaunay triangulation
    A set of tetrahedra filling the convex hull of the points such that no point lies
    strictly inside the circumscribed sphere ("circumsphere") of any tetrahedron.
    Among all tetrahedralizations of a point set it avoids long skinny elements as much
    as the points allow, which is why almost every quality tet mesher is built on it.

Bowyer-Watson insertion
    Start with one huge "super tetrahedron" enclosing everything.  To insert a point p:
      1. *locate* the tet containing p (walk from a nearby tet toward p),
      2. collect the *cavity*: all tets whose circumsphere contains p (they are connected),
      3. delete the cavity and fill it with new tets connecting p to each face of the
         cavity boundary.
    The result is again Delaunay.

Insertion order
    Points are inserted one at a time by a compiled loop (``_kernels.dt_insert``) in a
    "biased randomized insertion order": random rounds of doubling size, each sorted along
    a Morton (Z-order) curve.  Consecutive points are then close to each other, so the walk
    to the next containing tet is short, while the randomness rules out worst cases.

Robustness
    Floating point orientation tests can return the wrong sign for nearly-flat
    configurations, which is how naive meshers produce inverted or overlapping elements.
    Here every coordinate is snapped to an integer grid (2^17 cells across the bounding
    box) so the orientation determinant is computed *exactly* in int64 arithmetic.  The
    in-sphere test uses floating point when the answer is clear-cut and switches to an
    exact integer evaluation for close calls.  Points exactly on a circumsphere are
    ordered by a per-point priority (symbolic perturbation), so the triangulation of a
    point set is unique: any process meshing the same points with the same priorities
    builds exactly the same tets -- the MPI driver and ``mesh_parts`` rely on that.  As a
    last line of defence every new tet is checked with the exact orientation test
    (cavities are repaired until every boundary face is strictly visible from the new
    point), so the mesh can never become invalid.
"""
from __future__ import annotations

import numpy as np

from . import _jit  # noqa: F401  (imports numba, or explains how to install it)

GRID_BITS = 17
L = 1 << GRID_BITS          # grid cells across the (padded) bounding box
_SUPER = np.array([[-L, -L, -L], [6 * L, -L, -L], [-L, 6 * L, -L], [-L, -L, 6 * L]], dtype=np.int64)
# The super-tet span is 7L < 2^20, which keeps |u.(v x w)| < 6*(2^20)^3 < 2^63: no int64 overflow.

def orient(a, b, c, d):
    """Exact orientation determinant det[b-a, c-a, d-a] for int64 (k,3) arrays.

    > 0 : d lies on the positive side of triangle (a, b, c)  (tet a,b,c,d positively oriented)
    = 0 : coplanar
    """
    u = b - a
    v = c - a
    w = d - a
    return (u[:, 0] * (v[:, 1] * w[:, 2] - v[:, 2] * w[:, 1])
            - u[:, 1] * (v[:, 0] * w[:, 2] - v[:, 2] * w[:, 0])
            + u[:, 2] * (v[:, 0] * w[:, 1] - v[:, 1] * w[:, 0]))


def circumspheres(A, B, C, D, exact_det=None):
    """Circumcenters and squared radii of tets given float (k,3) vertex arrays.
    ``exact_det``: the orientation determinant computed exactly (int64).  Passing it keeps
    near-flat tets (whose determinant suffers cancellation in floating point) accurate --
    which is what keeps flat "slivers" out of the triangulation."""
    u = B - A
    v = C - A
    w = D - A
    vw = np.cross(v, w)
    wu = np.cross(w, u)
    uv = np.cross(u, v)
    if exact_det is None:
        den = 2.0 * np.einsum("ij,ij->i", u, vw)
    else:
        den = 2.0 * exact_det.astype(float)
    num = (np.einsum("ij,ij->i", u, u)[:, None] * vw
           + np.einsum("ij,ij->i", v, v)[:, None] * wu
           + np.einsum("ij,ij->i", w, w)[:, None] * uv)
    with np.errstate(divide="ignore", invalid="ignore"):
        off = num / den[:, None]
    off[~np.isfinite(off)] = 1e30
    return A + off, np.einsum("ij,ij->i", off, off)


def _part1by2(x):
    x = x.astype(np.int64) & 0x1FFFFF
    x = (x | (x << 32)) & 0x1F00000000FFFF
    x = (x | (x << 16)) & 0x1F0000FF0000FF
    x = (x | (x << 8)) & 0x100F00F00F00F00F
    x = (x | (x << 4)) & 0x10C30C30C30C30C3
    x = (x | (x << 2)) & 0x1249249249249249
    return x


def morton(G):
    """Morton (Z-order) code of integer grid coordinates: nearby points get nearby codes."""
    G = np.clip(G, 0, L - 1)
    return _part1by2(G[:, 0]) | (_part1by2(G[:, 1]) << 1) | (_part1by2(G[:, 2]) << 2)


class Delaunay:
    """Incremental 3D Delaunay triangulation.

    Parameters
    ----------
    lo, hi : (3,) float
        Bounding box that every inserted point must lie in.  Points outside are rejected.

    Vertex ids 0..3 are the super tetrahedron; real vertices start at 4.
    Each tet slot carries an integer ``tag`` (used by the mesher for region labels); new
    tets are created with tag -1.  Dead tet slots are reused by later insertions.
    """

    def __init__(self, lo, hi, seed=0):
        lo = np.asarray(lo, float)
        hi = np.asarray(hi, float)
        ext = float(np.max(hi - lo))
        if ext <= 0:
            ext = 1.0
        self.lo = lo
        self.scale = ext / (L - 1)
        self.rng = np.random.default_rng(seed)

        self.nv = 4
        self.V = np.zeros((1024, 3), np.int64)
        self.V[:4] = _SUPER
        self.v2t = np.zeros(1024, np.int64)
        self.prio = np.zeros(1024, np.int64)          # tie-break order (see insert)
        self.prio[:4] = np.iinfo(np.int64).max - 4 + np.arange(4)
        self._next_prio = 0

        self.nt = 1
        cap = 4096
        self.T = np.zeros((cap, 4), np.int64)
        self.N = np.full((cap, 4), -1, np.int64)
        self.alive = np.zeros(cap, bool)
        self.cc = np.zeros((cap, 3))
        self.r2 = np.zeros(cap)
        self.tag = np.full(cap, -1, np.int64)
        self.birth = np.zeros(cap, np.int64)      # value of self.epoch when the tet was made
        self.epoch = 0
        self.T[0] = [0, 1, 2, 3]
        self.alive[0] = True
        c, r = circumspheres(*[self.V[[i]].astype(float) for i in range(4)])
        self.cc[0], self.r2[0] = c[0], r[0]


    # ------------------------------------------------------------------ coordinates
    def to_grid(self, X):
        return np.rint((np.asarray(X, float) - self.lo) / self.scale).astype(np.int64)

    def to_world(self, G):
        return np.asarray(G, float) * self.scale + self.lo

    @property
    def points(self):
        """World coordinates of all vertices (rows 0..3 are the super tet)."""
        return self.to_world(self.V[: self.nv])

    # ------------------------------------------------------------------ storage
    def _grow_t(self, need):
        cap = self.T.shape[0]
        if need <= cap:
            return
        new = max(need, 2 * cap)
        def ext(a, fill):
            b = np.full((new,) + a.shape[1:], fill, a.dtype)
            b[:cap] = a
            return b
        self.T = ext(self.T, 0)
        self.N = ext(self.N, -1)
        self.alive = ext(self.alive, False)
        self.cc = ext(self.cc, 0.0)
        self.r2 = ext(self.r2, 0.0)
        self.tag = ext(self.tag, -1)
        self.birth = ext(self.birth, 0)

    def _grow_v(self, need):
        cap = self.V.shape[0]
        if need <= cap:
            return
        new = max(need, 2 * cap)
        V = np.zeros((new, 3), np.int64)
        V[:cap] = self.V
        v2t = np.zeros(new, np.int64)
        v2t[:cap] = self.v2t
        pr = np.zeros(new, np.int64)
        pr[:cap] = self.prio
        self.V, self.v2t, self.prio = V, v2t, pr

    # ------------------------------------------------------------------ insert
    def insert(self, X, prio=None):
        """Insert world points X (k,3).  Returns vertex ids (-1 if rejected: outside the
        bounding box, duplicate of an existing vertex, or numerically impossible).

        ``prio`` (int64 per point) breaks ties between exactly cospherical points; give
        points stable ids (the default is the insertion count) so that any process meshing
        the same points builds the same triangulation."""
        from ._kernels import dt_insert
        X = np.atleast_2d(np.asarray(X, float))
        k = X.shape[0]
        ids = np.full(k, -1, np.int64)
        if k == 0:
            return ids
        G = self.to_grid(X)
        cand = np.flatnonzero(np.all((G >= 0) & (G <= L - 1), axis=1))
        n = cand.size
        if n == 0:
            return ids
        self._grow_v(self.nv + n)
        vid = self.nv + np.arange(n)
        self.V[vid] = G[cand]
        self.prio[vid] = (np.asarray(prio, np.int64)[cand] if prio is not None
                          else self._next_prio + np.arange(n))
        self._next_prio += n
        self.nv += n
        # biased randomized insertion order (BRIO): random rounds of doubling size,
        # Morton-sorted within each round -> short walks and no worst cases
        codes = morton(G[cand])
        rnd = np.floor(np.log2(np.maximum(self.rng.random(n) * n, 1.0)))
        order = np.lexsort((codes, rnd))
        pts = vid[order]
        out = np.full(n, -1, np.int64)
        # each inserted point adds about 6.5 tets: size the arrays once
        alive_now = int(self.alive[: self.nt].sum())
        self._grow_t(alive_now + 7 * n + 8192)
        cap = self.T.shape[0]
        mark = getattr(self, "_mark", None)
        if mark is None or mark.shape[0] != cap:
            m2 = np.zeros(cap, np.int64)
            if mark is not None:
                m2[: min(cap, mark.shape[0])] = mark[: min(cap, mark.shape[0])]
            self._mark = m2
        vm = getattr(self, "_vmark", None)
        if vm is None or vm.shape[0] != self.V.shape[0]:
            v2 = np.zeros(self.V.shape[0], np.int64)
            if vm is not None:
                v2[: vm.shape[0]] = vm
            self._vmark = v2
        dead = np.flatnonzero(~self.alive[: self.nt])
        free = np.zeros(cap, np.int64)
        free[: dead.size] = dead
        state = np.array([self.nt, dead.size, getattr(self, "_hint", -1),
                          getattr(self, "_stamp", 0)], np.int64)
        start = 0
        while True:
            start = dt_insert(self.V, pts, out, start, self.T, self.N, self.alive, self.cc,
                              self.r2, self.tag, self.birth, self.epoch, self._mark,
                              self._vmark, self.v2t, free, state, self.prio)
            if start >= n:
                break
            # out of tet slots: grow every per-tet array and continue
            self._grow_t(2 * self.T.shape[0])
            m2 = np.zeros(self.T.shape[0], np.int64)
            m2[: self._mark.shape[0]] = self._mark
            self._mark = m2
            f2 = np.zeros(self.T.shape[0], np.int64)
            f2[: free.shape[0]] = free
            free = f2
        self.nt, self._hint, self._stamp = int(state[0]), int(state[2]), int(state[3])
        ids[cand[order]] = out
        return ids

    # ------------------------------------------------------------------ output
    def real_tets(self):
        """Indices of alive tets that do not touch the super tetrahedron."""
        idx = np.flatnonzero(self.alive[: self.nt])
        return idx[np.all(self.T[idx] >= 4, axis=1)]

    def check(self, delaunay=True, sample=None):
        """Validate the data structure.  Returns a dict of counts (all zero = valid)."""
        idx = np.flatnonzero(self.alive[: self.nt])
        T = self.T[idx]
        V = self.V
        o = orient(V[T[:, 0]], V[T[:, 1]], V[T[:, 2]], V[T[:, 3]])
        res = {"tets": idx.size, "nonpositive": int(np.sum(o <= 0))}
        N = self.N[idx]
        bad_nb = 0
        for i in range(4):
            n = N[:, i]
            h = n >= 0
            back = np.any(self.N[n[h]] == idx[h][:, None], axis=1)
            bad_nb += int(np.sum(~back)) + int(np.sum(~self.alive[n[h]]))
        res["bad_neighbors"] = bad_nb
        if delaunay:
            pts = V[4: self.nv].astype(float)
            if sample is not None and pts.shape[0] > sample:
                pts = pts[self.rng.choice(pts.shape[0], sample, replace=False)]
            viol = 0
            cc, r2 = self.cc[idx], self.r2[idx]
            for s in range(0, pts.shape[0], 256):
                d = ((pts[s:s + 256, None, :] - cc[None]) ** 2).sum(-1)
                viol += int(np.sum(d < r2[None] * (1 - 1e-9)))
            res["delaunay_violations"] = viol
        return res
