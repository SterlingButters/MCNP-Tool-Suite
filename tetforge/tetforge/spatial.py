"""
Vectorized geometric queries against triangle surfaces and point sets.

* inside_parity   -- is a point inside a closed surface? (ray casting, majority of 3 rays)
* TriIndex        -- uniform-grid index of triangles: closest point, ray first hit
* mis_select      -- Poisson-disk thinning by priority
* AssemblyClassifier -- inside tests for all bodies at once (closest-point pseudonormal
                      + scanline-classified background grid)

Concept: *ray parity*.  A ray from a point crosses a closed surface an odd number of
times exactly when the point is inside.  Casting along three skewed directions and
taking the majority vote makes the test robust to rays grazing edges and to small holes
in imperfect CAD exports.
"""
from __future__ import annotations

import numpy as np

from ._kernels import closest_batch, closest_batch_grouped, poisson_thin

# Three skewed, roughly orthogonal directions (irrational-ish components avoid hitting
# triangle edges/vertices of axis-aligned CAD geometry exactly).
_DIRS = np.array([[0.8246211, 0.2972131, 0.4813122],
                  [-0.3187643, 0.9312474, 0.1765263],
                  [-0.4673721, -0.2112917, 0.8584121]])
_DIRS /= np.linalg.norm(_DIRS, axis=1, keepdims=True)


def _frame(d):
    a = np.array([1.0, 0, 0]) if abs(d[0]) < 0.9 else np.array([0, 1.0, 0])
    e1 = np.cross(d, a)
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(d, e1)
    return e1, e2


def _expand_ranges(start, count):
    """Concatenate arange(start[i], start[i]+count[i]) for all i, plus the owner index."""
    count = np.asarray(count, np.int64)
    tot = int(count.sum())
    owner = np.repeat(np.arange(count.size), count)
    off = np.arange(tot) - np.repeat(np.cumsum(count) - count, count)
    return np.repeat(start, count) + off, owner


def _bisect(A, B, C, big):
    """Split the triangles flagged ``big`` in two at the midpoint of their longest edge
    (the surface is unchanged; the others are kept as they are)."""
    a, b, c = A[big], B[big], C[big]
    L = np.stack([np.einsum("ij,ij->i", b - a, b - a), np.einsum("ij,ij->i", c - b, c - b),
                  np.einsum("ij,ij->i", a - c, a - c)], 1)
    k = np.argmax(L, 1)[:, None]
    p = np.where(k == 0, a, np.where(k == 1, b, c))        # longest edge p -> q, r opposite
    q = np.where(k == 0, b, np.where(k == 1, c, a))
    r = np.where(k == 0, c, np.where(k == 1, a, b))
    m = 0.5 * (p + q)
    keep = ~big
    return (np.concatenate([A[keep], p, m]), np.concatenate([B[keep], m, q]),
            np.concatenate([C[keep], r, r]))


def _slice(A, B, C, maxlen, extra=None):
    """Cut triangles whose longest edge exceeds ``maxlen`` into slabs perpendicular to that
    edge.  A long CAD strip (say 40 x 0.5) becomes ~2*40/maxlen pieces, all short, instead
    of thousands of slivers from repeated bisection."""
    L = np.stack([np.linalg.norm(B - A, axis=1), np.linalg.norm(C - B, axis=1),
                  np.linalg.norm(A - C, axis=1)], 1)
    big = L.max(1) > maxlen
    if not big.any():
        return (A, B, C) if extra is None else (A, B, C, extra)
    a, b, c = A[big], B[big], C[big]
    k = np.argmax(L[big], 1)
    p = np.where((k == 0)[:, None], a, np.where((k == 1)[:, None], b, c))
    q = np.where((k == 0)[:, None], b, np.where((k == 1)[:, None], c, a))
    r = np.where((k == 0)[:, None], c, np.where((k == 1)[:, None], a, b))
    pq = q - p
    s = np.clip(np.einsum("ij,ij->i", r - p, pq) / np.einsum("ij,ij->i", pq, pq), 0.0, 1.0)
    n = np.ceil(L[big].max(1) / maxlen).astype(np.int64)
    m = big.sum()
    # parameters t = j/n (j = 0..n) plus s, sorted per triangle
    cnt = n + 2
    tri = np.repeat(np.arange(m), cnt)
    j = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    t = np.where(j <= n[tri], j / n[tri], s[tri])
    o = np.lexsort((t, tri))
    tri, t = tri[o], t[o]
    same = np.zeros(t.size, bool)
    same[1:] = tri[1:] == tri[:-1]
    ia = np.flatnonzero(same) - 1          # consecutive pairs within one triangle
    ib = ia + 1
    g = tri[ia]
    ta, tb = t[ia], t[ib]

    def bottom(tt):
        return p[g] + pq[g] * tt[:, None]

    def top(tt):
        ss = s[g]
        lo_ = p[g] + (r[g] - p[g]) * (tt / np.where(ss > 0, ss, 1))[:, None]
        hi_ = r[g] + (q[g] - r[g]) * ((tt - ss) / np.where(ss < 1, 1 - ss, 1))[:, None]
        return np.where((tt <= ss)[:, None], lo_, hi_)

    Pa, Pb, Ta, Tb = bottom(ta), bottom(tb), top(ta), top(tb)
    nA = np.concatenate([A[~big], Pa, Pa])
    nB = np.concatenate([B[~big], Pb, Tb])
    nC = np.concatenate([C[~big], Tb, Ta])
    ar = np.linalg.norm(np.cross(nB - nA, nC - nA), axis=1)
    keep = np.ones(nA.shape[0], bool)
    keep[(~big).sum():] = ar[(~big).sum():] > 1e-14 * maxlen * maxlen
    res = (nA[keep], nB[keep], nC[keep])
    if extra is not None:
        ex = np.concatenate([extra[~big], extra[big][g], extra[big][g]])
        res = res + (ex[keep],)
    return res


# ============================================================================ parity
class _ParityGrid:
    """Triangles projected along direction d onto a 2D grid.  Long triangles (common in
    CAD tessellations) are split so each one only covers a few grid cells."""

    def __init__(self, V, F, d, max_tris=3_000_000):
        self.d = d
        self.e1, self.e2 = _frame(d)
        A = V[F]                                            # (m,3,3)
        u = A @ self.e1
        v = A @ self.e2
        self.lo = np.array([u.min(), v.min()])
        hi = np.array([u.max(), v.max()])
        # cell size ~ typical triangle *width*: long skinny CAD strips are then split
        # along their length instead of piling up hundreds per cell
        ar2 = np.abs((u[:, 1] - u[:, 0]) * (v[:, 2] - v[:, 0]) - (u[:, 2] - u[:, 0]) * (v[:, 1] - v[:, 0]))
        le = np.max([np.hypot(u[:, i] - u[:, j], v[:, i] - v[:, j]) for i, j in ((0, 1), (1, 2), (2, 0))], 0)
        wid = ar2 / np.maximum(le, 1e-300)            # triangle height in the projection
        wid = np.median(wid[wid > 0]) if np.any(wid > 0) else 1.0
        ext = float(np.max(hi - self.lo))
        self.G = int(np.clip(max(ext / max(wid, 1e-300), np.sqrt(F.shape[0]) * 2), 8, 1024))
        self.cs = np.maximum((hi - self.lo) / self.G, 1e-300)
        for _ in range(40):
            uu, vv = A @ self.e1, A @ self.e2
            big = ((uu.max(1) - uu.min(1)) > 3 * self.cs[0]) | ((vv.max(1) - vv.min(1)) > 3 * self.cs[1])
            if not big.any() or A.shape[0] + big.sum() > max_tris:
                break
            a, b, c = _bisect(A[:, 0], A[:, 1], A[:, 2], big)
            A = np.stack([a, b, c], 1)
        self.u = A @ self.e1
        self.v = A @ self.e2
        self.w = A @ d
        m = A.shape[0]
        i0 = np.clip(((self.u.min(1) - self.lo[0]) / self.cs[0]).astype(np.int64), 0, self.G - 1)
        i1 = np.clip(((self.u.max(1) - self.lo[0]) / self.cs[0]).astype(np.int64), 0, self.G - 1)
        j0 = np.clip(((self.v.min(1) - self.lo[1]) / self.cs[1]).astype(np.int64), 0, self.G - 1)
        j1 = np.clip(((self.v.max(1) - self.lo[1]) / self.cs[1]).astype(np.int64), 0, self.G - 1)
        ni, nj = i1 - i0 + 1, j1 - j0 + 1
        cnt = ni * nj
        k, tri = _expand_ranges(np.zeros(m, np.int64), cnt)
        ci = i0[tri] + k // nj[tri]
        cj = j0[tri] + k % nj[tri]
        cell = ci * self.G + cj
        o = np.argsort(cell, kind="stable")
        self.cell_tri = tri[o]
        self.cell_start = np.searchsorted(cell[o], np.arange(self.G * self.G + 1))

    def count(self, Q):
        qu, qv, qw = Q @ self.e1, Q @ self.e2, Q @ self.d
        ci = ((qu - self.lo[0]) / self.cs[0]).astype(np.int64)
        cj = ((qv - self.lo[1]) / self.cs[1]).astype(np.int64)
        ok = (ci >= 0) & (ci < self.G) & (cj >= 0) & (cj < self.G)
        hits = np.zeros(Q.shape[0], np.int64)
        qi = np.flatnonzero(ok)
        cell = ci[qi] * self.G + cj[qi]
        s, e = self.cell_start[cell], self.cell_start[cell + 1]
        idx, own = _expand_ranges(s, e - s)
        t = self.cell_tri[idx]
        q = qi[own]
        px, py = qu[q], qv[q]
        u, v, w = self.u[t], self.v[t], self.w[t]
        # barycentric coordinates in the projection plane
        d1 = (u[:, 1] - u[:, 0]) * (py - v[:, 0]) - (v[:, 1] - v[:, 0]) * (px - u[:, 0])
        d2 = (u[:, 2] - u[:, 1]) * (py - v[:, 1]) - (v[:, 2] - v[:, 1]) * (px - u[:, 1])
        d3 = (u[:, 0] - u[:, 2]) * (py - v[:, 2]) - (v[:, 0] - v[:, 2]) * (px - u[:, 2])
        inside = ((d1 > 0) & (d2 > 0) & (d3 > 0)) | ((d1 < 0) & (d2 < 0) & (d3 < 0))
        tot = d1 + d2 + d3
        with np.errstate(divide="ignore", invalid="ignore"):
            depth = (d2 * w[:, 0] + d3 * w[:, 1] + d1 * w[:, 2]) / tot
        hit = inside & (depth > qw[q])
        np.add.at(hits, q[hit], 1)
        return hits


def inside_parity(Q, V, F, ndir=3, chunk=50000):
    """Boolean inside test of points Q (k,3) against the closed surface (V, F)."""
    Q = np.atleast_2d(Q)
    votes = np.zeros(Q.shape[0], np.int64)
    for d in _DIRS[:ndir]:
        g = _ParityGrid(V, F, d)
        for s in range(0, Q.shape[0], chunk):
            votes[s:s + chunk] += g.count(Q[s:s + chunk]) % 2
    return votes * 2 > ndir


# ============================================================================ closest point
class TriIndex:
    """Uniform grid over triangles (large triangles are split for indexing only).
    Pass F with two columns to index line segments instead."""

    def __init__(self, V, F, cell, face_ids=None):
        self.segments = F.shape[1] == 2
        if self.segments:
            F = np.column_stack([F, F[:, 1]])
        self.V, self.F = V, F
        self.cell = float(cell)
        A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
        fid = np.arange(F.shape[0]) if face_ids is None else face_ids
        # split triangles until their longest edge is below 2 cells
        if self.segments:
            L = np.linalg.norm(B - A, axis=1)
            n = np.maximum(1, np.ceil(L / (2 * self.cell)).astype(np.int64))
            s = np.repeat(np.arange(A.shape[0]), n)
            j = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
            t0, t1 = j / n[s], (j + 1) / n[s]
            A, B = A[s] + (B[s] - A[s]) * t0[:, None], A[s] + (B[s] - A[s]) * t1[:, None]
            C, fid = B.copy(), fid[s]
        else:
            for _ in range(2):          # second pass catches wide triangles cut lengthwise
                A, B, C, fid = _slice(A, B, C, 2 * self.cell, fid)
        self.A, self.B, self.C, self.fid = A, B, C, fid
        self.cen = (A + B + C) / 3
        self.rad = np.sqrt(np.max([((X - self.cen) ** 2).sum(1) for X in (A, B, C)], 0))
        nrm = np.cross(B - A, C - A)
        self.nrm = nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-300)
        lo = np.minimum.reduce([A, B, C])
        hi = np.maximum.reduce([A, B, C])
        self.origin = lo.min(0) - self.cell
        i0 = np.floor((lo - self.origin) / self.cell).astype(np.int64)
        i1 = np.floor((hi - self.origin) / self.cell).astype(np.int64)
        n = i1 - i0 + 1
        cnt = n[:, 0] * n[:, 1] * n[:, 2]
        k, tri = _expand_ranges(np.zeros(A.shape[0], np.int64), cnt)
        nyz = n[tri, 1] * n[tri, 2]
        cx = i0[tri, 0] + k // nyz
        r = k % nyz
        cy = i0[tri, 1] + r // n[tri, 2]
        cz = i0[tri, 2] + r % n[tri, 2]
        key = self._key(cx, cy, cz)
        o = np.argsort(key, kind="stable")
        self.keys = key[o]
        self.tris = tri[o]

    @staticmethod
    def _key(x, y, z):
        return ((x + 1048576) << 42) | ((y + 1048576) << 21) | (z + 1048576)

    def closest(self, Q, ring=1, max_dist=None):
        """Closest surface point within ``ring`` cells.  Returns (dist, point, face id);
        dist = inf where no triangle is that close (exact whenever dist <= ring*cell)."""
        Q = np.atleast_2d(Q)
        k = Q.shape[0]
        dist = np.full(k, np.inf)
        pt = np.zeros((k, 3))
        face = np.full(k, -1, np.int64)
        lim = np.full(k, ring * self.cell * 1.0000001)
        if max_dist is not None:
            lim = np.minimum(lim, np.broadcast_to(np.asarray(max_dist, float), (k,)) * 1.0000001)
        sub = np.full(k, -1, np.int64)
        closest_batch(np.ascontiguousarray(Q, float), lim, self.keys, self.tris, self.A,
                      self.B, self.C, self.cen, self.rad, self.nrm, self.origin,
                      float(self.cell), int(ring), bool(self.segments), dist, pt, sub)
        hit = sub >= 0
        face[hit] = self.fid[sub[hit]]
        dist[~hit] = np.inf
        return dist, pt, face

    def ray_hit(self, O, D, max_dist, skip_faces=None, eps=1e-9, ray_group=None, face_group=None):
        """First hit distance along unit rays O + t D (t in (eps, max_dist]); inf if none
        (``max_dist``: one value, or one per ray).
        Rays walk the grid cell by cell (3D DDA), testing only the triangles binned in
        each visited cell, so the first hit found is the nearest one.
        ``skip_faces`` (k,) optional original face id to ignore for each ray (its origin).
        ``ray_group``/``face_group``: only count faces whose group equals the ray's group."""
        k = O.shape[0]
        md = np.broadcast_to(np.asarray(max_dist, float), (k,))   # one, or one per ray
        tbest = np.full(k, np.inf)
        hitf = np.full(k, -1, np.int64)
        c = np.floor((O - self.origin) / self.cell).astype(np.int64)
        st = np.where(D >= 0, 1, -1)
        with np.errstate(divide="ignore", invalid="ignore"):
            inv = np.where(D != 0, 1.0 / D, np.inf)
            tmax = np.where(D != 0, ((c + (st > 0)) * self.cell + self.origin - O) * inv, np.inf)
        tdel = np.abs(self.cell * inv)
        tmax = np.where(np.isfinite(tmax), tmax, np.inf)
        tent = np.zeros(k)
        active = np.arange(k)
        while active.size:
            ca = c[active]
            key = self._key(ca[:, 0], ca[:, 1], ca[:, 2])
            s = np.searchsorted(self.keys, key, "left")
            e = np.searchsorted(self.keys, key, "right")
            idx, own = _expand_ranges(s, e - s)
            if idx.size:
                ra = active[own]
                t = self.tris[idx]
                texit = np.minimum(tmax[ra].min(1), md[ra])
                tt, ok = _ray_tri(O[ra], D[ra], self.A[t], self.B[t], self.C[t])
                ok &= (tt > eps) & (tt <= texit + 1e-12 * self.cell)
                if skip_faces is not None:
                    ok &= self.fid[t] != skip_faces[ra]
                if ray_group is not None:
                    ok &= face_group[self.fid[t]] == ray_group[ra]
                if ok.any():
                    r, tv, fv = ra[ok], tt[ok], self.fid[t[ok]]
                    o = np.lexsort((tv, r))
                    first = np.ones(o.size, bool)
                    first[1:] = r[o][1:] != r[o][:-1]
                    sel = o[first]
                    upd = tv[sel] < tbest[r[sel]]
                    tbest[r[sel][upd]] = tv[sel][upd]
                    hitf[r[sel][upd]] = fv[sel][upd]
            # advance to the next cell along each ray
            tm = tmax[active]
            ax = tm.argmin(1)
            rows = np.arange(active.size)
            tent[active] = tm[rows, ax]
            c[active, ax] += st[active, ax]
            tmax[active, ax] += tdel[active, ax]
            active = active[~np.isfinite(tbest[active]) & (tent[active] <= md[active])]
        return tbest, hitf


def _ray_tri(O, D, A, B, C):
    """Moller-Trumbore ray/triangle intersection.  Returns (t, hit)."""
    e1, e2 = B - A, C - A
    p = np.cross(D, e2)
    det = np.einsum("ij,ij->i", e1, p)
    ok = np.abs(det) > 1e-300
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        inv = 1.0 / det
        s = O - A
        u = np.einsum("ij,ij->i", s, p) * inv
        qv = np.cross(s, e1)
        v = np.einsum("ij,ij->i", D, qv) * inv
        t = np.einsum("ij,ij->i", e2, qv) * inv
    with np.errstate(invalid="ignore"):
        ok &= (u >= 0) & (v >= 0) & (u + v <= 1)
    return t, ok


# ============================================================================ point sets
def mis_select(P, R, priority, keep=None):
    """Poisson-disk thinning.  Returns a boolean mask of kept points such that no two kept
    points are closer than min(R_i, R_j) (pairs where both are in ``keep`` are exempt),
    preferring higher ``priority``.  Points in ``keep`` are always kept.  One greedy pass
    in priority order (compiled; accepted points live in per-radius-octave hash grids)."""
    n = P.shape[0]
    keep = np.zeros(n, bool) if keep is None else np.asarray(keep, bool)
    if n == 0:
        return keep.copy()
    R = np.asarray(R, float)
    order = np.lexsort((-np.asarray(priority, float), ~keep))
    return poisson_thin(np.ascontiguousarray(P, float), R, order, keep, float(R.min()))


# ============================================================================ fast inside test
def _scanline_inside(V, F, lo, sp, n):
    """Scanline parity along +x for every node of the grid (lo, sp, n).  Rows are offset
    by a tiny irrational amount so they never pass exactly through CAD vertices or edges.
    Returns a bool array (nx, ny, nz)."""
    off = np.array([0.0, 1.234567e-6, 2.345671e-6]) * sp * np.pi
    A = V[F]
    y, z, x = A[:, :, 1] - lo[1] - off[1], A[:, :, 2] - lo[2] - off[2], A[:, :, 0]
    j0 = np.clip(np.ceil(y.min(1) / sp).astype(np.int64), 0, n[1])
    j1 = np.clip(np.floor(y.max(1) / sp).astype(np.int64), -1, n[1] - 1)
    k0 = np.clip(np.ceil(z.min(1) / sp).astype(np.int64), 0, n[2])
    k1 = np.clip(np.floor(z.max(1) / sp).astype(np.int64), -1, n[2] - 1)
    nj = np.maximum(j1 - j0 + 1, 0)
    nk = np.maximum(k1 - k0 + 1, 0)
    r, tri = _expand_ranges(np.zeros(F.shape[0], np.int64), nj * nk)
    j = j0[tri] + r // np.maximum(nk[tri], 1)
    k = k0[tri] + r % np.maximum(nk[tri], 1)
    py, pz = j * sp, k * sp
    yy, zz, xx = y[tri], z[tri], x[tri]
    d1 = (yy[:, 1] - yy[:, 0]) * (pz - zz[:, 0]) - (zz[:, 1] - zz[:, 0]) * (py - yy[:, 0])
    d2 = (yy[:, 2] - yy[:, 1]) * (pz - zz[:, 1]) - (zz[:, 2] - zz[:, 1]) * (py - yy[:, 1])
    d3 = (yy[:, 0] - yy[:, 2]) * (pz - zz[:, 2]) - (zz[:, 0] - zz[:, 2]) * (py - yy[:, 2])
    hit = ((d1 > 0) & (d2 > 0) & (d3 > 0)) | ((d1 < 0) & (d2 < 0) & (d3 < 0))
    tot = d1 + d2 + d3
    with np.errstate(divide="ignore", invalid="ignore"):
        xh = (d2 * xx[:, 0] + d3 * xx[:, 1] + d1 * xx[:, 2]) / tot
    row = (j * n[2] + k)[hit]
    xh = xh[hit]
    nrow = n[1] * n[2]
    xs = lo[0] + np.arange(n[0]) * sp
    span = (xs[-1] - xs[0]) + 2 * sp
    keyh = row + np.clip((xh - xs[0] + sp) / span, 0, 0.999999)
    keyh.sort()
    rows = np.arange(nrow)
    keyn = rows[:, None] + ((xs - xs[0] + sp) / span)[None, :]
    cnt = np.searchsorted(keyh, keyn.ravel()) - np.repeat(np.searchsorted(keyh, rows.astype(float)), n[0])
    inside = (cnt % 2 == 1).reshape(n[1], n[2], n[0])
    return np.moveaxis(inside, 2, 0)


def _far_nodes(S, lo, sp, n, dil=4):
    """Nodes with no surface sample S within ``dil`` nodes (Chebyshev): points nearest to
    such a node can take its inside/outside answer without any surface query."""
    f = np.clip(np.rint((S - lo) / sp).astype(np.int64), 0, n - 1)
    occ = np.zeros(tuple(n), bool)
    occ[f[:, 0], f[:, 1], f[:, 2]] = True
    for ax in range(3):
        o = occ.copy()
        for s in range(1, dil + 1):
            sl_a = [slice(None)] * 3
            sl_b = [slice(None)] * 3
            sl_a[ax], sl_b[ax] = slice(s, None), slice(None, -s)
            o[tuple(sl_a)] |= occ[tuple(sl_b)]
            o[tuple(sl_b)] |= occ[tuple(sl_a)]
        occ = o
    return ~occ


class AssemblyClassifier:
    """Fast inside/outside tests for every body of an assembly, answered in bulk.

    Concept: *sign of the closest point*.  For a watertight surface, a point q is inside
    exactly when (q - p) . n < 0, where p is the closest surface point and n the surface
    normal there -- using the *angle-weighted pseudonormal* when p lies on an edge or a
    vertex (Baerentzen & Aanaes 2005).  Far from the surface we skip even that: a
    background grid around each body is classified once by casting one ray per grid row
    (scanline parity), and a point inherits the answer of its nearest grid node whenever
    the surface is farther away than that node.

    All bodies share one triangle index and flat arrays, so a query for many (point,
    body) pairs is a handful of vectorized / compiled calls however many bodies there are.
    """

    def __init__(self, bodies, lo, sp, n):
        lo, sp, n = np.asarray(lo, float), float(sp), np.asarray(n)
        self.sp = sp
        Vs, Fs, fb, off = [], [], [], 0
        for i, b in enumerate(bodies):           # bodies keep their own (unwelded) vertices
            Vs.append(b.vertices)
            Fs.append(b.faces + off)
            fb.append(np.full(b.faces.shape[0], i))
            off += b.vertices.shape[0]
        V, F = np.vstack(Vs), np.vstack(Fs)
        self.V, self.F, self.face_body = V, F, np.concatenate(fb)
        self.index = TriIndex(V, F, sp)
        self.tri_body = self.face_body[self.index.fid]
        # within each grid cell, order entries by body so a query scans only its body's run
        ix = self.index
        o = np.lexsort((self.tri_body[ix.tris], ix.keys))
        ix.keys, ix.tris = ix.keys[o], ix.tris[o]
        fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
        fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-300)
        self.fn = fn
        vn = np.zeros_like(V)                    # angle-weighted vertex pseudonormals
        for i in range(3):
            a, b_, c = F[:, i], F[:, (i + 1) % 3], F[:, (i + 2) % 3]
            e1 = V[b_] - V[a]
            e2 = V[c] - V[a]
            cosang = np.einsum("ij,ij->i", e1, e2) / np.maximum(
                np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1), 1e-300)
            ang = np.arccos(np.clip(cosang, -1, 1))
            for c_ in range(3):
                np.add.at(vn[:, c_], a, ang * fn[:, c_])
        self.vn = vn
        E = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])   # edge pseudonormals
        fo = np.tile(np.arange(F.shape[0]), 3)
        key = np.sort(E, axis=1)
        self.ekey_n = np.int64(V.shape[0] + 1)
        uk, inv = np.unique(key[:, 0] * self.ekey_n + key[:, 1], return_inverse=True)
        en = np.zeros((uk.size, 3))
        for c_ in range(3):
            np.add.at(en[:, c_], inv.ravel(), fn[fo, c_])
        self.ekeys, self.en = uk, en
        # per-body background grids (aligned with the global one), stored flat
        nb = len(bodies)
        self.g_lo = np.zeros((nb, 3))
        self.g_n = np.zeros((nb, 3), np.int64)
        self.g_off = np.zeros(nb + 1, np.int64)
        ix = self.index
        order = np.argsort(self.tri_body, kind="stable")
        tstart = np.searchsorted(self.tri_body[order], np.arange(nb + 1))
        ins, far = [], []
        for i, b in enumerate(bodies):
            i0 = np.clip(np.floor((b.vertices.min(0) - lo) / sp).astype(np.int64) - 3, 0, n - 1)
            i1 = np.clip(np.ceil((b.vertices.max(0) - lo) / sp).astype(np.int64) + 3, 0, n - 1)
            i1 = np.maximum(i1, np.minimum(i0 + 1, n - 1))
            blo, bn = lo + i0 * sp, i1 - i0 + 1
            self.g_lo[i], self.g_n[i] = blo, bn
            self.g_off[i + 1] = self.g_off[i] + int(np.prod(bn))
            ins.append(_scanline_inside(b.vertices, b.faces, blo, sp, bn).ravel())
            t = order[tstart[i]: tstart[i + 1]]
            S = np.vstack([ix.A[t], ix.B[t], ix.C[t], ix.cen[t], (ix.A[t] + ix.B[t]) / 2,
                           (ix.B[t] + ix.C[t]) / 2, (ix.C[t] + ix.A[t]) / 2])
            far.append(_far_nodes(S, blo, sp, bn).ravel())
        self.g_inside = np.concatenate(ins)
        self.g_far = np.concatenate(far)

    def inside(self, X, body):
        """Inside test of points X (k,3) against bodies ``body`` (k,).  Returns (inside,
        distance to that body's surface where it was computed -- near the surface --, inf
        elsewhere)."""
        X = np.atleast_2d(np.asarray(X, float))
        k = X.shape[0]
        dist = np.full(k, np.inf)
        res = np.zeros(k, bool)
        if k == 0:
            return res, dist
        sp = self.sp
        lo, nn = self.g_lo[body], self.g_n[body]
        f = np.rint((X - lo) / sp).astype(np.int64)
        outside = np.any((X < lo - sp) | (X > lo + (nn - 1) * sp + sp), axis=1)
        f = np.clip(f, 0, nn - 1)
        flat = self.g_off[body] + (f[:, 0] * nn[:, 1] + f[:, 1]) * nn[:, 2] + f[:, 2]
        res = self.g_inside[flat] & ~outside
        todo = np.flatnonzero(~outside & ~self.g_far[flat])
        if todo.size:
            node = lo[todo] + f[todo] * sp
            nd = np.linalg.norm(X[todo] - node, axis=1)
            ix = self.index
            q = np.ascontiguousarray(X[todo])
            d = np.empty(todo.size)
            p = np.zeros((todo.size, 3))
            sub = np.full(todo.size, -1, np.int64)
            closest_batch_grouped(q, body[todo].astype(np.int64), np.full(todo.size, ix.cell * 1.0000001),
                                  self.tri_body, ix.keys, ix.tris, ix.A, ix.B, ix.C, ix.cen, ix.rad,
                                  ix.nrm, ix.origin, float(ix.cell), 1, d, p, sub)
            hit = sub >= 0
            d[~hit] = np.inf
            dist[todo] = d
            near = hit & (d <= nd * 1.000001 + 1e-12)
            t2 = todo[near]
            if t2.size:
                res[t2] = self._sign_inside(X[t2], p[near], ix.fid[sub[near]])
        return res, dist

    def _sign_inside(self, Q, p, face):
        V, F = self.V, self.F
        A, B, C = V[F[face, 0]], V[F[face, 1]], V[F[face, 2]]
        # barycentric coordinates of the closest point
        v0, v1, v2 = B - A, C - A, p - A
        d00 = np.einsum("ij,ij->i", v0, v0)
        d01 = np.einsum("ij,ij->i", v0, v1)
        d11 = np.einsum("ij,ij->i", v1, v1)
        d20 = np.einsum("ij,ij->i", v2, v0)
        d21 = np.einsum("ij,ij->i", v2, v1)
        den = np.maximum(d00 * d11 - d01 * d01, 1e-300)
        bv = (d11 * d20 - d01 * d21) / den
        bw = (d00 * d21 - d01 * d20) / den
        bu = 1 - bv - bw
        bar = np.stack([bu, bv, bw], 1)
        eps = 1e-7
        small = bar < eps
        nsmall = small.sum(1)
        n = self.fn[face].copy()
        # vertex
        mv = nsmall >= 2
        if mv.any():
            vi = np.argmax(bar[mv], 1)
            n[mv] = self.vn[F[face[mv], vi]]
        # edge
        me = nsmall == 1
        if me.any():
            zi = np.argmax(small[me], 1)                       # vertex opposite the edge
            a = F[face[me], (zi + 1) % 3]
            b = F[face[me], (zi + 2) % 3]
            k = np.minimum(a, b) * self.ekey_n + np.maximum(a, b)
            idx = np.clip(np.searchsorted(self.ekeys, k), 0, self.ekeys.size - 1)
            n[me] = self.en[idx]
        s = np.einsum("ij,ij->i", Q - p, n)
        return s < 0
