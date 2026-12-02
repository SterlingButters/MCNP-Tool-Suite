"""Unstructured tetrahedral meshes and their transport sweeps.

Cell schemes (all conservative, upwind across faces):

    "ld"      linear discontinuous Galerkin: four unknowns per tet, second order, the
              scheme of Attila and its successors (Wareing, McGhee, Morel & Pautz 2001).
              Not strictly positive in optically thick tets.
    "lumped"  the same with lumped mass and face matrices: more robust in thick cells
              (fewer and smaller negative fluxes), a little less accurate in thin ones.
    "step"    one unknown per tet (upwind finite volume): positive, first order.

Tets are swept in the order of the flow for each direction (a topological sort of the
"upwind of" graph). A Delaunay mesh has no cycles in that graph (Edelsbrunner); a
smoothed one can have a few, and each is broken by taking one face's incoming flux from
the previous sweep (``mesh.lagged`` is then True and the solver falls back to source
iteration, which converges the lagged faces along with the scattering).

The boundary is vacuum, or carries an isotropic incoming flux.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
from numba import get_num_threads, njit, prange

SCHEMES = {"step": 0, "ld": 1, "lumped": 2}
_TINY = 1e-12


@njit(cache=True)
def _order(A, areaf, nbr, nbf, om, order, lag):
    """Sweep order for direction om; ``lag[t, f]`` = 1 on the faces whose upwind flux is
    lagged to break a cycle (faces already flagged on entry stay lagged if they are inflow
    faces). Returns the number of lagged faces."""
    nt = nbr.shape[0]
    indeg = np.zeros(nt, np.int32)
    queue = np.empty(nt, np.int32)
    done = np.zeros(nt, np.bool_)
    head = tail = 0
    n = nlag = 0
    for t in range(nt):
        for f in range(4):
            inflow = False
            if nbr[t, f] >= 0:
                d = A[t, f, 0] * om[0] + A[t, f, 1] * om[1] + A[t, f, 2] * om[2]
                inflow = d < -_TINY * areaf[t, f]
            if inflow and lag[t, f] == 0:
                indeg[t] += 1
            elif inflow:
                nlag += 1
            else:
                lag[t, f] = 0
        if indeg[t] == 0:
            queue[tail] = t
            tail += 1
    while n < nt:
        if head == tail:                         # a cycle: free the least-blocked tet
            best, bd = -1, 99
            for t in range(nt):
                if not done[t] and indeg[t] > 0 and indeg[t] < bd:
                    best, bd = t, indeg[t]
            for f in range(4):
                nb = nbr[best, f]
                if nb >= 0 and not done[nb]:
                    d = A[best, f, 0] * om[0] + A[best, f, 1] * om[1] + A[best, f, 2] * om[2]
                    if d < -_TINY * areaf[best, f]:
                        lag[best, f] = 1
                        nlag += 1
            indeg[best] = 0
            queue[tail] = best
            tail += 1
        t = queue[head]
        head += 1
        done[t] = True
        order[n] = t
        n += 1
        for f in range(4):
            nb = nbr[t, f]
            if nb >= 0 and not done[nb] and lag[nb, nbf[t, f]] == 0:
                d = A[t, f, 0] * om[0] + A[t, f, 1] * om[1] + A[t, f, 2] * om[2]
                if d > _TINY * areaf[t, f]:
                    indeg[nb] -= 1
                    if indeg[nb] == 0:
                        queue[tail] = nb
                        tail += 1
    return nlag


@njit(cache=True)
def _solve4(M, b):
    """Solve the 4x4 system in place (partial pivoting); the solution ends up in b."""
    for c in range(4):
        piv = c
        big = abs(M[c, c])
        for r in range(c + 1, 4):
            if abs(M[r, c]) > big:
                big = abs(M[r, c])
                piv = r
        if piv != c:
            for k in range(4):
                tmp = M[c, k]
                M[c, k] = M[piv, k]
                M[piv, k] = tmp
            tmp = b[c]
            b[c] = b[piv]
            b[piv] = tmp
        inv = 1.0 / M[c, c]
        for r in range(c + 1, 4):
            f = M[r, c] * inv
            if f != 0.0:
                for k in range(c, 4):
                    M[r, k] -= f * M[c, k]
                b[r] -= f * b[c]
    for c in range(3, -1, -1):
        s = b[c]
        for k in range(c + 1, 4):
            s -= M[c, k] * b[k]
        b[c] = s / M[c, c]


@njit(cache=True)
def _sweep_angle(scheme, order, vol, A, areaf, nbr, nbloc, lagmap, lagval, sig, Q, coef, om,
                 bval, psi, flow):
    nt = order.size
    nm = Q.shape[0]
    has_lag = lagmap.size > 1
    d = np.empty(4)
    M = np.empty((4, 4))
    b = np.empty(4)
    up = np.empty(4)
    out = inn = 0.0
    for idx in range(nt):
        t = order[idx]
        V, s = vol[t], sig[t]
        for f in range(4):
            d[f] = A[t, f, 0] * om[0] + A[t, f, 1] * om[1] + A[t, f, 2] * om[2]
            if abs(d[f]) <= _TINY * areaf[t, f]:
                d[f] = 0.0
        if scheme == 0:
            q = 0.0
            for lm in range(nm):
                q += coef[lm] * Q[lm, t]
            num, den = V * q, s * V
            for f in range(4):
                if d[f] > 0.0:
                    den += d[f]
                elif d[f] < 0.0:
                    nb = nbr[t, f]
                    if nb < 0:
                        u = bval
                        inn -= d[f] * bval
                    elif has_lag and lagmap[4 * t + f] >= 0:
                        u = lagval[lagmap[4 * t + f], 0]
                    else:
                        u = psi[nb]
                    num -= d[f] * u
            p = num / den if den > 0.0 else 0.0
            psi[t] = p
            for f in range(4):
                if d[f] > 0.0 and nbr[t, f] < 0:
                    out += d[f] * p
            continue
        lump = scheme == 2
        for i in range(4):
            q = 0.0
            for lm in range(nm):
                q += coef[lm] * Q[lm, 4 * t + i]
            up[i] = q                                   # nodal sources for now
        qs = up[0] + up[1] + up[2] + up[3]
        for i in range(4):
            for j in range(4):
                M[i, j] = d[i] / 12.0
            if lump:
                M[i, i] += s * V / 4.0
                b[i] = V / 4.0 * up[i]
            else:
                for j in range(4):
                    M[i, j] += s * V / 20.0
                M[i, i] += s * V / 20.0
                b[i] = V / 20.0 * (qs + up[i])
        for f in range(4):
            if d[f] > 0.0:
                for i in range(4):
                    if i == f:
                        continue
                    if lump:
                        M[i, i] += d[f] / 3.0
                    else:
                        for j in range(4):
                            if j != f:
                                M[i, j] += d[f] / 12.0
                        M[i, i] += d[f] / 12.0
            elif d[f] < 0.0:
                nb = nbr[t, f]
                tot = 0.0
                for j in range(4):
                    if j == f:
                        continue
                    if nb < 0:
                        u = bval
                    elif has_lag and lagmap[4 * t + f] >= 0:
                        u = lagval[lagmap[4 * t + f], j]
                    else:
                        u = psi[4 * nb + nbloc[t, f, j]]
                    up[j] = u
                    tot += u
                if nb < 0:
                    inn -= d[f] * bval
                for i in range(4):
                    if i == f:
                        continue
                    if lump:
                        b[i] -= d[f] / 3.0 * up[i]
                    else:
                        b[i] -= d[f] / 12.0 * (tot + up[i])
        _solve4(M, b)
        tot = b[0] + b[1] + b[2] + b[3]
        for i in range(4):
            psi[4 * t + i] = b[i]
        for f in range(4):
            if d[f] > 0.0 and nbr[t, f] < 0:
                out += d[f] * (tot - b[f]) / 3.0
    if has_lag:                                        # keep the lagged faces for next time
        nodes = 1 if scheme == 0 else 4
        for t in range(nt):
            for f in range(4):
                k = lagmap[4 * t + f]
                if k >= 0:
                    nb = nbr[t, f]
                    if nodes == 1:
                        lagval[k, 0] = psi[nb]
                    else:
                        for j in range(4):
                            if j != f:
                                lagval[k, j] = psi[4 * nb + nbloc[t, f, j]]
    flow[0] = out
    flow[1] = inn


@njit(parallel=True, cache=True)
def _sweep(scheme, orders, vol, A, areaf, nbr, nbloc, lagmaps, lagvals, lagptr, sig, Q, m2d,
           d2m, dirs, bval, phi, flows, nbatch):
    nm, nu = Q.shape
    na = dirs.shape[0]
    phi[:, :] = 0.0
    psib = np.empty((nbatch, nu))
    b0 = 0
    while b0 < na:
        nb = min(nbatch, na - b0)
        for ib in prange(nb):
            n = b0 + ib
            k = lagptr[n]
            if k >= 0:
                _sweep_angle(scheme, orders[n], vol, A, areaf, nbr, nbloc, lagmaps[k],
                             lagvals[k], sig, Q, m2d[n], dirs[n], bval, psib[ib], flows[n])
            else:
                _sweep_angle(scheme, orders[n], vol, A, areaf, nbr, nbloc, lagmaps[0][:1],
                             lagvals[0], sig, Q, m2d[n], dirs[n], bval, psib[ib], flows[n])
        for u in prange(nu):
            for ib in range(nb):
                p = psib[ib, u]
                for lm in range(nm):
                    phi[lm, u] += d2m[lm, b0 + ib] * p
        b0 += nb


@njit(parallel=True, cache=True)
def _orders(A, areaf, nbr, nbf, dirs, orders, nlag):
    for n in prange(dirs.shape[0]):
        lag = np.zeros((nbr.shape[0], 4), np.uint8)
        nlag[n] = _order(A, areaf, nbr, nbf, dirs[n], orders[n], lag)


def _forced(nt, n, fraction):
    """Test hook: flag a random fraction of faces as lagged for direction n."""
    return (np.random.default_rng(1000 + n).uniform(size=(nt, 4)) < fraction).astype(np.uint8)


class TetMesh:
    """points (np, 3) in cm, tets (nt, 4) point indices, mat (nt,) material index.
    Coincident points are welded (``weld`` = tolerance relative to the mesh size, None to
    skip), so tets of different regions that touch are neighbours."""
    kind = "tets"
    default_scheme = "ld"

    def __init__(self, points, tets, mat=None, weld: Optional[float] = 1e-9):
        P = np.ascontiguousarray(points, float)
        T = np.ascontiguousarray(tets, np.int64)
        if weld is not None:
            scale = np.ptp(P, axis=0).max() or 1.0
            key = np.round(P / (weld * scale)).astype(np.int64)
            _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
            P, T = P[first], inv.reshape(-1)[T]
        self.points, self.tets = P, T
        self.ncell = nt = T.shape[0]
        self.mat = np.zeros(nt, np.int64) if mat is None else np.ascontiguousarray(mat, np.int64)
        p = P[T]
        self.volume = np.abs(np.einsum("ij,ij->i", p[:, 1] - p[:, 0],
                                       np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0]))) / 6.0
        if (self.volume <= 0).any():
            raise ValueError(f"{int((self.volume <= 0).sum())} tets have no volume")
        self.centers = p.mean(1)
        # faces: f is opposite local vertex f
        others = np.array([[1, 2, 3], [0, 2, 3], [0, 1, 3], [0, 1, 2]])
        fv = np.sort(T[:, others], axis=2)                       # (nt, 4, 3) sorted corners
        a, b, c = P[fv[..., 0]], P[fv[..., 1]], P[fv[..., 2]]
        n = 0.5 * np.cross(b - a, c - a)                         # same for both neighbours
        away = np.einsum("tfk,tfk->tf", n, a - P[T])             # P[T][t, f] = opposite corner
        self.A = np.ascontiguousarray(n * np.where(away > 0, 1.0, -1.0)[..., None])
        self.areaf = np.linalg.norm(self.A, axis=2)
        flat = fv.reshape(-1, 3)
        o = np.lexsort((flat[:, 2], flat[:, 1], flat[:, 0]))
        s = flat[o]
        same = (s[1:] == s[:-1]).all(1)
        nbr = np.full(4 * nt, -1, np.int64)
        nbf = np.zeros(4 * nt, np.int64)
        i = np.flatnonzero(same)
        if i.size and (same[1:] & same[:-1]).any():
            raise ValueError("a face is shared by more than two tets")
        nbr[o[i]], nbr[o[i + 1]] = o[i + 1] // 4, o[i] // 4
        nbf[o[i]], nbf[o[i + 1]] = o[i + 1] % 4, o[i] % 4
        self.nbr, self.nbf = nbr.reshape(nt, 4), nbf.reshape(nt, 4)
        # where my corner j sits in the neighbour across face f
        nb = np.maximum(self.nbr, 0)
        eq = T[nb][:, :, None, :] == T[:, None, :, None]         # (nt, f, j, local)
        self.nbloc = np.ascontiguousarray(eq.argmax(3))
        self.boundary_area = float(self.areaf[self.nbr < 0].sum())
        self.nodes = 4
        self.lagged = False
        self._setup = {}

    # ------------------------------------------------------------------ helpers
    def weights(self):
        return np.repeat(self.volume / self.nodes, self.nodes)

    def cell_average(self, phi):
        return phi.reshape(self.ncell, self.nodes).mean(1)

    def boundary_faces(self):
        return ("boundary",)

    def locate(self, pts):
        """Index of the tet holding each point (-1 outside): brute force over a uniform
        bucket grid of tet bounding boxes."""
        pts = np.atleast_2d(np.asarray(pts, float))
        p = self.points[self.tets]
        lo, hi = p.min(1), p.max(1)
        out = np.full(len(pts), -1, np.int64)
        Tm = np.linalg.inv((p[:, 1:] - p[:, :1]).transpose(0, 2, 1))   # barycentric maps
        for k, x in enumerate(pts):
            cand = np.flatnonzero(((lo <= x + 1e-9) & (hi >= x - 1e-9)).all(1))
            if cand.size:
                lam = np.einsum("tij,tj->ti", Tm[cand], x - p[cand, 0])
                ok = (lam >= -1e-9).all(1) & (lam.sum(1) <= 1 + 1e-9)
                if ok.any():
                    out[k] = cand[np.argmax(ok)]
        return out

    def holding(self, point):
        """(the tets holding the point, their barycentric coordinates there (k, 4)):
        several when it is on a face, edge or corner they share; none outside."""
        x = np.asarray(point, float)
        p = self.points[self.tets]
        cand = np.flatnonzero(((p.min(1) <= x + 1e-9) & (p.max(1) >= x - 1e-9)).all(1))
        if not cand.size:
            return cand, np.zeros((0, 4))
        Tm = np.linalg.inv((p[cand, 1:] - p[cand, :1]).transpose(0, 2, 1))
        lam = np.einsum("tij,tj->ti", Tm, x - p[cand, 0])
        lam = np.c_[1 - lam.sum(1), lam]
        ok = (lam >= -1e-9).all(1)
        return cand[ok], lam[ok]

    def value_at(self, phi, point) -> float:
        """One group's scalar flux (unknowns) at a point: the linear function of the tet
        holding it (its average for one node per tet); on a face, edge or corner shared by
        several tets, the mean of theirs (the scheme is discontinuous there)."""
        t, lam = self.holding(point)
        if not t.size:
            raise ValueError(f"the point {tuple(point)} is outside the mesh")
        v = np.asarray(phi, float).reshape(self.ncell, -1)[t]
        return float((v * lam).sum(1).mean() if v.shape[1] == 4 else v[:, 0].mean())

    # ------------------------------------------------------------------ sweeping
    def prepare(self, quad, L: int, scheme: str = "ld", fixup: bool = False):
        from . import parallel
        if parallel.size() > 1:
            raise ValueError("MPI over directions is for regular grids: solve tet meshes on "
                             "one rank")
        if scheme not in SCHEMES:
            raise ValueError(f"tet schemes: {sorted(SCHEMES)}")
        self.nodes = 1 if scheme == "step" else 4
        force = getattr(self, "_force_lag", 0.0)            # (tests: lag faces on purpose)
        key = (id(quad), L, scheme, force)
        if key in self._setup:
            self.lagged = self._setup[key]["nlag"].any()
            return self._setup[key]
        m2d, d2m, ls = quad.moments(L)
        nt = self.ncell
        orders = np.empty((quad.n, nt), np.int32)
        nlag = np.zeros(quad.n, np.int64)
        if not force:
            _orders(self.A, self.areaf, self.nbr, self.nbf, quad.dirs, orders, nlag)
        else:
            nlag[:] = 1
        lagptr = np.full(quad.n, -1, np.int64)
        maps, vals = [], []
        for n in np.flatnonzero(nlag):                 # the few directions with cycles
            lag = _forced(nt, n, force) if force else np.zeros((nt, 4), np.uint8)
            nlag[n] = _order(self.A, self.areaf, self.nbr, self.nbf, quad.dirs[n], orders[n], lag)
            m = np.full(4 * nt, -1, np.int64)
            idx = np.flatnonzero(lag.ravel())
            m[idx] = np.arange(idx.size)
            lagptr[n] = len(maps)
            maps.append(m)
            vals.append(np.zeros((idx.size, 4)))
        if not maps:
            lagmaps, lagvals = np.full((1, 1), -1, np.int64), np.zeros((1, 1, 4))
        else:
            k = max(v.shape[0] for v in vals)
            lagmaps = np.stack(maps)
            lagvals = np.zeros((len(vals), k, 4))
        self.lagged = bool(nlag.any())
        s = dict(m2d=m2d, d2m=d2m, ls=ls, nm=len(ls), orders=orders, nlag=nlag,
                 lagptr=lagptr, lagmaps=lagmaps, lagvals=lagvals, scheme=SCHEMES[scheme],
                 quad=quad, linear=True)
        self._setup[key] = s
        return s

    def sweep(self, setup, sig, Q, bval=None):
        q = setup["quad"]
        phi = np.empty_like(Q)
        flows = np.zeros((q.n, 2))
        b = 0.0 if bval is None else float(np.ravel(bval)[0])
        _sweep(setup["scheme"], setup["orders"], self.volume, self.A, self.areaf, self.nbr,
               self.nbloc, setup["lagmaps"], setup["lagvals"], setup["lagptr"],
               np.ascontiguousarray(sig), Q, setup["m2d"], setup["d2m"], q.dirs, b, phi,
               flows, max(1, get_num_threads()))
        tot = (q.w[:, None] * flows).sum(0)
        return phi, tot[:1], tot[1:]


def box_mesh(x, y, z, mat=None) -> TetMesh:
    """A box cut into cubes and each cube into six tets (Kuhn), conforming. x, y, z: cell
    edges; mat: material per cube (nz, ny, nx) or None."""
    x, y, z = (np.asarray(a, float) for a in (x, y, z))
    nx, ny, nz = x.size - 1, y.size - 1, z.size - 1
    Z, Y, X = np.meshgrid(z, y, x, indexing="ij")
    P = np.stack([X.ravel(), Y.ravel(), Z.ravel()], 1)

    def pid(i, j, k):
        return (k * (ny + 1) + j) * (nx + 1) + i

    k, j, i = np.meshgrid(np.arange(nz), np.arange(ny), np.arange(nx), indexing="ij")
    i, j, k = i.ravel(), j.ravel(), k.ravel()
    import itertools
    tets = []
    for perm in itertools.permutations(range(3)):          # the six paths corner to corner
        d = np.zeros((4, 3), int)
        for step, ax in enumerate(perm):
            d[step + 1] = d[step]
            d[step + 1, ax] = 1
        tets.append(np.stack([pid(i + a, j + b, k + c) for a, b, c in d], 1))
    T = np.stack(tets, 1).reshape(-1, 4)
    m = None if mat is None else np.repeat(np.asarray(mat).reshape(-1), 6)
    return TetMesh(P, T, m, weld=None)
