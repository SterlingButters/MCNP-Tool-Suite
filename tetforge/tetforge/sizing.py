"""
The sizing field h(x): the target element edge length everywhere in space.

Concepts
--------
A good mesh is fine only where it must be.  We store h on a regular background grid and
build it from the constraints below, each "splatted" (min-combined) into the grid:

  * h_max everywhere, and h_min as a floor
  * per body: ``Body.size`` inside the body, ``Body.surface_size`` on its surface
  * curvature: an element may span at most ``curvature_angle`` degrees of arc, so
    h <= angle * R  (R = radius of curvature from the CAD tessellation)
  * thickness: at least ``cells_across`` elements through thin walls, h <= t / cells_across,
    where t is measured by shooting a ray from the surface into the body
  * short CAD edges: h <= edge length, so small faces (chamfers, fillets) are resolved

Gradation
    Sizes must change smoothly or the transition elements are distorted.  We enforce
    |h(x) - h(y)| <= g |x - y| (``gradation`` g, e.g. 0.3: size grows by at most 30% of the
    distance travelled) with fast sweeping along each grid axis.
"""
from __future__ import annotations

import numpy as np

from ._kernels import trilinear


class SizingField:
    """The target element size over the model's box, on a grid (curvature, gaps and features
    make it smaller)."""
    def __init__(self, lo, hi, h_max, h_min, max_nodes=2_000_000):
        lo = np.asarray(lo, float)
        hi = np.asarray(hi, float)
        ext = hi - lo
        sp = max(h_min, float(np.max(ext)) / 160.0)
        while np.prod(np.ceil(ext / sp) + 1) > max_nodes:
            sp *= 1.25
        self.sp = sp
        self.n = (np.ceil(ext / sp).astype(int) + 1)
        self.lo = lo - 0.5 * (self.n * sp - ext) / 1.0 * 0  # grid starts at lo
        self.lo = lo
        self.h = np.full(tuple(self.n), float(h_max))
        self.h_max, self.h_min = float(h_max), float(h_min)

    # ------------------------------------------------------------------ building
    def splat(self, X, h):
        """Impose h at points X: the 8 grid nodes around each point get min(current, h)."""
        X = np.atleast_2d(X)
        h = np.broadcast_to(np.asarray(h, float), (X.shape[0],))
        f = (X - self.lo) / self.sp
        inside = np.all((f >= -1) & (f <= self.n), axis=1)    # ignore points off the grid
        f, h = f[inside], h[inside]
        i0 = np.clip(np.floor(f).astype(int), 0, self.n - 2)
        flat = self.h.ravel()
        strides = np.array([self.n[1] * self.n[2], self.n[2], 1])
        for dx in (0, 1):
            for dy in (0, 1):
                for dz in (0, 1):
                    idx = (i0 + [dx, dy, dz]) @ strides
                    np.minimum.at(flat, idx, h)
        self.h = flat.reshape(self.n)

    def grade(self, g, passes=2):
        """Enforce the Lipschitz bound h(x) <= h(y) + g*|x-y| (sweeps along each axis)."""
        dh = g * self.sp
        h = self.h
        for _ in range(passes):
            for ax in range(3):
                hm = np.moveaxis(h, ax, 0)
                for i in range(1, hm.shape[0]):
                    np.minimum(hm[i], hm[i - 1] + dh, out=hm[i])
                for i in range(hm.shape[0] - 2, -1, -1):
                    np.minimum(hm[i], hm[i + 1] + dh, out=hm[i])
            # diagonal neighbours (keeps the bound close to Euclidean)
            dd = dh * np.sqrt(2)
            for a, b in ((0, 1), (0, 2), (1, 2)):
                for sa in (1, -1):
                    for sb in (1, -1):
                        sh = np.roll(np.roll(h, sa, a), sb, b) + dd
                        sl = [slice(None)] * 3
                        sl[a] = slice(1, None) if sa == 1 else slice(None, -1)
                        sl[b] = slice(1, None) if sb == 1 else slice(None, -1)
                        sl = tuple(sl)
                        np.minimum(h[sl], sh[sl], out=h[sl])
        self.h = np.clip(h, self.h_min, self.h_max)

    # ------------------------------------------------------------------ evaluation
    def __call__(self, X):
        """Trilinear interpolation of h at points X (k,3)."""
        X = np.atleast_2d(X)
        out = np.empty(X.shape[0])
        trilinear(self.h, self.lo, float(self.sp), np.ascontiguousarray(X, float), out)
        return np.clip(out, self.h_min, self.h_max)


# ============================================================================ sampling
def surface_samples(V, F, spacing, rng, per_area=2.0):
    """Random points covering triangles with about ``per_area`` points per spacing^2,
    always including each triangle's centroid.  ``spacing`` may be per triangle.
    Returns (points, face index)."""
    A, B, C = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    area = 0.5 * np.linalg.norm(np.cross(B - A, C - A), axis=1)
    sp = np.broadcast_to(np.asarray(spacing, float), area.shape)
    cnt = np.floor(area / sp ** 2 * per_area + rng.random(area.size)).astype(np.int64)
    fid = np.repeat(np.arange(F.shape[0]), cnt)
    r1 = np.sqrt(rng.random(fid.size))
    r2 = rng.random(fid.size)
    w0, w1, w2 = 1 - r1, r1 * (1 - r2), r1 * r2
    P = A[fid] * w0[:, None] + B[fid] * w1[:, None] + C[fid] * w2[:, None]
    P = np.vstack([P, (A + B + C) / 3])
    fid = np.concatenate([fid, np.arange(F.shape[0])])
    return P, fid


def resample_polyline(X, h_of):
    """Points along polyline X (k,3) spaced by the local size h_of(points), endpoints kept.
    Uses the integral of 1/h along the arc so spacing follows the sizing field."""
    seg = np.linalg.norm(np.diff(X, axis=0), axis=1)
    if seg.sum() <= 0:
        return X[:1]
    # fine evaluation of 1/h along the polyline
    sub = []
    for i in range(seg.size):
        m = max(1, int(np.ceil(seg[i] / max(h_of(X[i:i + 1])[0] * 0.25, 1e-300))))
        m = min(m, 200)
        t = np.arange(m) / m
        sub.append(X[i] + (X[i + 1] - X[i]) * t[:, None])
    sub.append(X[-1:])
    S = np.vstack(sub)
    ds = np.linalg.norm(np.diff(S, axis=0), axis=1)
    hm = h_of(0.5 * (S[1:] + S[:-1]))
    u = np.concatenate([[0.0], np.cumsum(ds / hm)])
    nseg = max(1, int(np.round(u[-1])))
    target = np.linspace(0, u[-1], nseg + 1)
    s = np.concatenate([[0.0], np.cumsum(ds)])
    st = np.interp(target, u, s)
    j = np.clip(np.searchsorted(s, st, side="right") - 1, 0, ds.size - 1)
    tt = np.where(ds[j] > 0, (st - s[j]) / np.where(ds[j] > 0, ds[j], 1), 0)
    P = S[j] + (S[j + 1] - S[j]) * tt[:, None]
    # snap to the polyline's own vertices when close (they lie exactly on the CAD curve,
    # while points in between sit on chords)
    sv = np.concatenate([[0.0], np.cumsum(seg)])
    k = np.clip(np.searchsorted(sv, st), 1, sv.size - 1)
    k = np.where(np.abs(sv[k - 1] - st) < np.abs(sv[k] - st), k - 1, k)
    spacing = np.diff(st).mean() if st.size > 1 else seg.sum()
    near = np.abs(sv[k] - st) < 0.35 * spacing
    P[near] = X[k[near]]
    P[0], P[-1] = X[0], X[-1]
    return P


def distance_field(lo, sp, n, P):
    """Approximate unsigned distance from every grid node to the point cloud P (dense
    surface samples): exact distances at the nodes around each sample, then chamfer
    sweeps (26-neighbour steps of length 1, sqrt2, sqrt3 grid units).  The result
    over-estimates the true distance to P by at most ~8%."""
    n = tuple(int(x) for x in n)
    d = np.full(n, np.inf)
    f = (P - lo) / sp
    i0 = np.clip(np.floor(f).astype(np.int64), 0, np.array(n) - 2)
    flat = d.ravel()
    strides = np.array([n[1] * n[2], n[2], 1])
    for dx in (0, 1):
        for dy in (0, 1):
            for dz in (0, 1):
                node = i0 + [dx, dy, dz]
                dist = np.linalg.norm(lo + node * sp - P, axis=1)
                np.minimum.at(flat, node @ strides, dist)
    d = flat.reshape(n)
    for _ in range(2):
        for ax in range(3):
            # forward/backward sweeps along one axis, with diagonal neighbours in the
            # previous slice
            for direction in (1, -1):
                dm = np.moveaxis(d, ax, 0)
                rng = range(1, dm.shape[0]) if direction == 1 else range(dm.shape[0] - 2, -1, -1)
                for i in rng:
                    prev = dm[i - direction]
                    best = prev + sp
                    for a in (-1, 1):
                        sh = np.roll(prev, a, 0)
                        sh = sh + sp * np.sqrt(2)
                        if a == 1:
                            sh[0] = np.inf
                        else:
                            sh[-1] = np.inf
                        best = np.minimum(best, sh)
                        sh2 = np.roll(prev, a, 1) + sp * np.sqrt(2)
                        if a == 1:
                            sh2[:, 0] = np.inf
                        else:
                            sh2[:, -1] = np.inf
                        best = np.minimum(best, sh2)
                        for b in (-1, 1):
                            sh3 = np.roll(np.roll(prev, a, 0), b, 1) + sp * np.sqrt(3)
                            if a == 1:
                                sh3[0] = np.inf
                            else:
                                sh3[-1] = np.inf
                            if b == 1:
                                sh3[:, 0] = np.inf
                            else:
                                sh3[:, -1] = np.inf
                            best = np.minimum(best, sh3)
                    np.minimum(dm[i], best, out=dm[i])
            # in-slice propagation along the other two axes is covered by their sweeps
    return d
