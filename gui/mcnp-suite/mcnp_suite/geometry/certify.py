"""Volumes without random points: how much of a mesh lies outside the geometry, worked
out by classifying boxes and integrating along exact line intervals.

The question — what part of a box (an FMESH's, a voxel's) is in no cell of the real world
or in a cell of zero importance — is answered deterministically, with no number of points
or rays to choose:

1. **Boxes, certified.** Over a box every surface's sense function is bounded: exactly
   for a plane; for a quadric x·Qx + g·x + k by its centre value ± (|∇f(m)|·h + h·|Q|·h),
   a true bound. A surface whose bounds don't straddle 0 has one sense on the whole box,
   and the cells are judged in three-valued logic (in / out / undecided). A box still
   undecided with a few undecided surfaces is tried with each way their senses can go
   (Shannon expansion): one straddling the boundary between two live cells is wholly
   inside although neither cell alone is. Decided boxes are counted; undecided ones are
   split in eight. The decided outside volume is a guaranteed lower bound, adding the
   undecided boxes an upper bound.
2. **Lines, exact.** In each undecided box, along the axis its surfaces cross most
   steeply, a line's outside length is exact: the surfaces' roots (degree ≤ 2) cut it
   into pieces of one sense each, judged whole. The lengths are integrated over the box's
   face with 6 × 6 Gauss–Legendre points. Only where the length isn't smooth over the
   face (an edge, a tangency) is the quadrature inexact, and those boxes shrink with
   every level, so the estimate converges fast; it stops when two levels agree within
   the tolerance.

Each box carries the cells still undecided on it (its parent's), so the work at a level
follows the boundaries, not the number of cells.

    r = outside_volume(model, grid, particle="n", tol=1e-4)
    r.fraction, r.low, r.high       # estimate; certified bounds
    r.change, r.boxes, r.levels     # the estimate's change at the last level; effort

Surfaces are the ray tracer's primitives (mcnpviz.raytrace: planes and quadrics with every
TR folded in; one-sheet cones and tori are left undecided, i.e. bounded by subdividing).
Universe 0 only: what fills a cell doesn't change whether a point is inside the geometry.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional

import numpy as np

T, F, U = 1, 0, 2                                  # three-valued: true, false, undecided
P_PLANE, P_QUAD = 0, 1
GAUSS = np.polynomial.legendre.leggauss(6)
SHANNON = 4                            # undecided surfaces a box is tried every way with
MAXK = 10                              # … its lines are integrated with
COLUMNS = 3_000_000                    # line pieces looked up at once (memory)
TABLE = 40_000_000                     # senses copied for a batch's truth tables (memory)
SHORT, CHUNK = 64, 4096                # longer programs are simplified per chunk of columns


@dataclass
class Result:
    fraction: float                    # the estimate (fraction of the region's volume)
    low: float                         # certified: at least this fraction is outside
    high: float                        # certified: at most this fraction
    volume: float                      # the region's volume (cm³)
    boxes: int                         # boxes classified, all levels
    levels: int
    change: float                      # the estimate's change at the last level (fraction)


# ------------------------------------------------------------------ three-valued logic
def _and(a, b):
    return np.where((a == F) | (b == F), F, np.where((a == T) & (b == T), T, U)).astype(np.int8)


def _or(a, b):
    return np.where((a == T) | (b == T), T, np.where((a == F) & (b == F), F, U)).astype(np.int8)


def _not(a):
    return np.where(a == U, U, 1 - np.minimum(a, 1)).astype(np.int8)


def run_program(prog, s, cols=None):
    """A cell's postfix program (raytrace: primitive >= 0, AND -1, OR -2, NOT -3) over the
    senses ``s`` (primitives × columns, T / F / U), at ``cols`` (all by default)."""
    stack: List[np.ndarray] = []
    for tok in prog:
        if tok >= 0:
            stack.append(s[tok] if cols is None else s[tok, cols])
        elif tok == -1:
            b = stack.pop()
            stack[-1] = _and(stack[-1], b)
        elif tok == -2:
            b = stack.pop()
            stack[-1] = _or(stack[-1], b)
        else:
            stack[-1] = _not(stack[-1])
    return stack[0]


def simplify(prog, prims, s, cols):
    """``prog`` with the primitives whose sense is the same at every column of ``cols``
    put in: a shorter program, or T / F. (Columns close in space share most senses: a
    cell that is the complement of a thousand boxes is a handful of terms near one.)"""
    sub = s[prims][:, cols]
    mn, mx = sub.min(1), sub.max(1)
    const = {int(p): int(mn[i]) for i, p in enumerate(prims) if mn[i] == mx[i] and mn[i] != U}
    stack: list = []
    for tok in prog:
        if tok >= 0:
            c = const.get(tok)
            stack.append(c if c is not None else [tok])
        elif tok == -3:
            a = stack.pop()
            if isinstance(a, int):
                stack.append(1 - a)
            else:
                a.append(-3)
                stack.append(a)
        else:
            b, a = stack.pop(), stack.pop()
            absorb, neutral = (F, T) if tok == -1 else (T, F)
            if isinstance(a, int) and isinstance(b, int):
                stack.append(T if (a and b if tok == -1 else a or b) else F)
            elif isinstance(a, int):
                stack.append(absorb if a == absorb else b)
            elif isinstance(b, int):
                stack.append(absorb if b == absorb else a)
            else:
                a.extend(b)
                a.append(tok)
                stack.append(a)
    return stack[0]


# ------------------------------------------------------------------ bounds over boxes
def bounds(kind: int, q: np.ndarray, lo: np.ndarray, hi: np.ndarray):
    """(lower, upper) of a primitive's sense function over each box (lo, hi: N × 3), or
    None for one not bounded here (one-sheet cone, torus)."""
    m, h = (lo + hi) / 2, (hi - lo) / 2
    if kind == P_PLANE:
        n, d = q[:3], q[3]
        v = m @ n - d
        r = h @ np.abs(n)
        return v - r, v + r
    if kind == P_QUAD:
        Q, g = _quads(q[None])
        Q, g, k = Q[0], g[0], q[9]
        v = np.einsum("ni,ij,nj->n", m, Q, m) + m @ g + k
        r = (np.abs(2 * m @ Q + g) * h).sum(1) + np.einsum("ni,ij,nj->n", h, np.abs(Q), h)
        return v - r, v + r
    return None


def _sense(kind, q, lo, hi):
    b = bounds(kind, q, lo, hi)
    if b is None:
        return np.full(lo.shape[0], U, np.int8)
    a, z = b
    eps = 1e-12 * (np.abs(a) + np.abs(z) + 1.0)           # touching a box's face: decided
    return np.where(a >= -eps, T, np.where(z <= eps, F, U)).astype(np.int8)


def _quads(q):
    """(Q, g) of quadrics given as the ten GQ coefficients (n × 10)."""
    Q = np.empty((q.shape[0], 3, 3))
    Q[:, 0, 0], Q[:, 1, 1], Q[:, 2, 2] = q[:, 0], q[:, 1], q[:, 2]
    Q[:, 0, 1] = Q[:, 1, 0] = q[:, 3] / 2
    Q[:, 1, 2] = Q[:, 2, 1] = q[:, 4] / 2
    Q[:, 0, 2] = Q[:, 2, 0] = q[:, 5] / 2
    return Q, q[:, 6:9]


# ------------------------------------------------------------------ the problem
UND = -2                               # an outcome key: undecided
GAP = -1                               # … (cover) in no cell; 0 is fine; > 0 an overlap
ID = 10 ** 8                           # overlap key = 1 + a · ID + b (cell ids a < b)


def overlap_key(a, b):
    return 1 + np.minimum(a, b) * ID + np.maximum(a, b)


def overlap_cells(key: int):
    return divmod(int(key) - 1, ID)


class Problem:
    """Cells (postfix programs over primitives), the region's program, and the primitives
    (kind, ten coefficients), all in the region's coordinates. Two ways to judge a point:

    - ``ids`` None — *outside*: in the region and in none of the (live) cells (key 1, else 0);
    - ``ids`` given (each program's cell id; several programs may be one cell) — *cover*:
      in the region, in exactly one cell (key 0), in none (GAP) or in two (an overlap,
      ``overlap_key`` of the first two); outside the region: 0."""

    def __init__(self, kinds, data, cells, region, ids=None):
        kinds, data, cells, region = canonical(kinds, data, cells, region)
        self.kinds = np.asarray(kinds, np.int32)
        self.data = np.asarray(data, float).reshape(-1, 10)
        self.cells = cells                               # [postfix program]
        self.region = region                             # postfix program or None
        self.ids = None if ids is None else np.asarray(ids, np.int64)
        self.prims = [np.unique([t for t in p if t >= 0]).astype(int) for p in cells]
        self.rprims = np.unique([t for t in (region or []) if t >= 0]).astype(int)

    def senses(self, lo, hi, pk, pb):
        """Senses of the primitives of each active (cell, box) pair and of the region's,
        on their boxes: P × N, U where not needed."""
        P, N = len(self.kinds), lo.shape[0]
        s = np.full((P, N), U, np.int8)
        if pk.size:
            cnt = np.array([len(p) for p in self.prims])[pk]
            boxes = np.repeat(pb, cnt)
            prims = np.concatenate([self.prims[k] for k in pk])
            key = np.unique(prims.astype(np.int64) * N + boxes)
            prims, boxes = key // N, key % N
            cut = np.flatnonzero(np.diff(prims)) + 1
            for grp in np.split(np.arange(prims.size), cut):
                if grp.size:
                    p, b = int(prims[grp[0]]), boxes[grp]
                    s[p, b] = _sense(self.kinds[p], self.data[p], lo[b], hi[b])
        for p in self.rprims:
            s[p] = _sense(self.kinds[p], self.data[p], lo, hi)
        return s

    def _groups(self, s, pk, pc):
        """(pairs, cell, columns, its value there) per cell judged."""
        order = np.argsort(pk, kind="stable")
        cut = np.flatnonzero(np.diff(pk[order])) + 1
        for grp in np.split(order, cut):
            if not grp.size:
                continue
            k, cols = int(pk[grp[0]]), pc[grp]
            prog = self.cells[k]
            if len(prog) <= SHORT:
                v = run_program(prog, s, cols)
            else:                                # long: simplified chunk by chunk
                v = np.empty(cols.size, np.int8)
                for i in range(0, cols.size, CHUNK):
                    cc = cols[i:i + CHUNK]
                    sp = simplify(prog, self.prims[k], s, cc)
                    v[i:i + CHUNK] = sp if isinstance(sp, int) else run_program(sp, s, cc)
            yield grp, k, cols, v

    def judge(self, s, pk, pc, ncols):
        """Each column's outcome key (UND when undecided) and each pair's cell value; a
        cell is judged only at its pairs' columns ``pc`` (pk: the cell)."""
        vals = np.empty(pk.size, np.int8)
        r = run_program(self.region, s) if self.region is not None else \
            np.full(ncols, T, np.int8)
        if self.ids is None:
            alive = np.full(ncols, F, np.int8)
            for grp, _k, cols, v in self._groups(s, pk, pc):
                vals[grp] = v
                alive[cols] = _or(alive[cols], v)
            out = _and(r, _not(alive))
            return np.where(out == T, 1, np.where(out == F, 0, UND)).astype(np.int64), vals
        nT = np.zeros(ncols, np.int16)
        nU = np.zeros(ncols, np.int16)
        t1 = np.full(ncols, -1, np.int64)
        t2 = np.full(ncols, -1, np.int64)
        for grp, k, cols, v in self._groups(s, pk, pc):
            vals[grp] = v
            cid = int(self.ids[k])
            c = cols[v == T]
            if c.size:                            # distinct cells in it, the first two
                c1 = t1[c]
                empty = c1 < 0
                t1[c[empty]] = cid
                nT[c[empty]] += 1
                co = c[~empty & (c1 != cid)]
                c2 = t2[co]
                e2 = c2 < 0
                t2[co[e2]] = cid
                nT[co[e2 | (c2 != cid)]] += 1
            nU[cols[v == U]] += 1
        key = np.full(ncols, UND, np.int64)
        dec = r == T
        key[dec & (nT == 0) & (nU == 0)] = GAP
        over = dec & (nT >= 2)
        key[over] = overlap_key(t1[over], t2[over])
        key[((nT == 1) & (nU == 0)) | (r == F)] = 0
        return key, vals


def canonical(kinds, data, cells, region, digits: int = 9):
    """The primitives with repeats merged: the same surface given twice (another number,
    a macrobody's facet, a transformation's round-off) or the other way round (its
    complement) becomes one primitive (NOT for the other way), so no box is left undecided
    between a surface and itself."""
    kinds = [int(k) for k in kinds]
    data = [np.asarray(q, float) for q in data]
    seen, remap = {}, {}
    out_k, out_d = [], []
    for i, (k, q) in enumerate(zip(kinds, data)):
        if k == P_PLANE:
            n = float(np.linalg.norm(q[:3])) or 1.0
            c = np.r_[q[:3] / n, q[3] / n]
        elif k == P_QUAD:
            c = q / (float(np.abs(q).max()) or 1.0)
        else:
            c = q
        nz = np.flatnonzero(np.abs(c) > 10.0 ** -digits)
        sign = -1.0 if (k in (P_PLANE, P_QUAD) and nz.size and c[nz[0]] < 0) else 1.0
        key = (k,) + tuple(np.round(sign * c, digits).tolist())
        if key in seen:
            j, s0 = seen[key]
            remap[i] = (j, s0 * sign < 0)
        else:
            seen[key] = (len(out_k), sign)
            remap[i] = (len(out_k), False)
            out_k.append(k)
            out_d.append(q)

    def prog(p):
        if p is None:
            return None
        out = []
        for t in p:
            if t >= 0:
                j, flip = remap[t]
                out += [j, -3] if flip else [j]
            else:
                out.append(t)
        return out
    return out_k, out_d, [prog(p) for p in cells], prog(region)


# ------------------------------------------------------------------ the integration
def integrate(pr: Problem, lo, hi, volume: float, tol: float = 1e-4,
              max_boxes: int = 3_000_000, trace: Optional[list] = None) -> Result:
    """Level by level: boxes classified, the decided counted, the undecided split (each
    child keeps its parent's undecided cells). From level 2 on, the undecided boxes'
    outside volume is integrated along lines: the estimate; it stops when two levels
    agree within ``tol`` of ``volume`` (or the box budget is spent)."""
    N = lo.shape[0]
    pk = np.repeat(np.arange(len(pr.cells)), N)             # active (cell, box) pairs
    pb = np.tile(np.arange(N), len(pr.cells))
    low = 0.0
    nboxes, level, prev = 0, 0, None
    while True:
        N = lo.shape[0]
        nboxes += N
        s = pr.senses(lo, hi, pk, pb)
        key, vals = pr.judge(s, pk, pb, N)
        und = np.flatnonzero(key == UND)
        if und.size:
            key[und] = _shannon(pr, s, pk, pb, vals, und, lo, hi)
        v = np.prod(hi - lo, axis=1)
        low += v[key == 1].sum()
        und = key == UND
        high = low + v[und].sum()
        keep = und[pb] & (vals == U)                # the pairs that go on
        pk, pb = pk[keep], pb[keep]
        est = None
        if level >= 2 or not und.any():
            ln = lines(pr, lo, hi, s, pk, pb, np.flatnonzero(und))
            est = low + float(ln.vol[ln.key == 1].sum()) + 0.5 * float(
                v[np.flatnonzero(und)[ln.skipped]].sum())
        if trace is not None:
            trace.append((level, N, low / volume, high / volume,
                          None if est is None else est / volume))
        if not und.any() or (prev is not None and abs(est - prev) < tol * volume) or \
                nboxes + 8 * und.sum() > max_boxes:
            if est is None:
                est = (low + high) / 2
            change = abs(est - prev) / volume if prev is not None else (high - low) / volume
            return Result(est / volume, low / volume, high / volume, volume, nboxes, level,
                          change)
        prev = est
        lo, hi, pk, pb = split(lo, hi, np.flatnonzero(und), pk, pb)
        level += 1


def split(lo, hi, idx, pk, pb):
    """Boxes ``idx`` split in eight, children numbered parent·8 + octant (spatially close
    stay close); the pairs (pk, pb; on boxes of ``idx`` only) carried to the children."""
    new = np.full(lo.shape[0], -1)
    new[idx] = np.arange(idx.size)
    lo, hi = _split(lo[idx], hi[idx])
    pb = (new[pb][:, None] * 8 + np.arange(8)[None]).ravel()
    return lo, hi, np.repeat(pk, 8), pb


def _split(lo, hi):
    m = (lo + hi) / 2
    o = np.array([[(k >> i) & 1 for i in range(3)] for k in range(8)], bool)   # 8 × 3
    L = np.where(o[None], m[:, None], lo[:, None])
    H = np.where(o[None], hi[:, None], m[:, None])
    return L.reshape(-1, 3), H.reshape(-1, 3)


def _undecided_sets(pr, s, pk, pb, boxes):
    """For each box in ``boxes``: the primitives undecided on it among its active cells'
    and the region's (sorted arrays)."""
    where = np.full(s.shape[1], -1)
    where[boxes] = np.arange(boxes.size)
    sel = np.flatnonzero(where[pb] >= 0)
    cnt = np.array([len(q) for q in pr.prims])[pk[sel]]
    prims = np.concatenate([pr.prims[k] for k in pk[sel]] + [np.zeros(0, int)])
    bx = np.repeat(pb[sel], cnt)
    if pr.rprims.size:
        prims = np.r_[prims, np.tile(pr.rprims, boxes.size)]
        bx = np.r_[bx, np.repeat(boxes, pr.rprims.size)]
    keep = s[prims, bx] == U
    key = np.unique(where[bx[keep]].astype(np.int64) * s.shape[0] + prims[keep])
    b, q = key // s.shape[0], key % s.shape[0]
    cut = np.searchsorted(b, np.arange(1, boxes.size))
    return np.split(q.astype(int), cut)


def _shannon(pr, s, pk, pb, vals, und, lo=None, hi=None):
    """Undecided boxes with at most SHANNON undecided surfaces: every way their senses can
    go (that can be: ``feasible``, given the boxes ``lo``, ``hi``) tried; when the outcome
    is the same every way, it is the box's."""
    sets = _undecided_sets(pr, s, pk, pb, und)
    out = np.full(und.size, UND, np.int64)
    for j in range(1, SHANNON + 1):
        which = [i for i, r in enumerate(sets) if r.size == j]
        if not which:
            continue
        boxes = und[which]
        where = np.full(s.shape[1], -1)
        where[boxes] = np.arange(len(boxes))
        m = (where[pb] >= 0) & (vals != F)
        blo = None if lo is None else lo[boxes]
        bhi = None if hi is None else hi[boxes]
        ck, cb = pk[m], where[pb[m]]
        sub = s[:, boxes]
        idx = np.array([sets[i] for i in which])                    # n × j
        col = np.arange(len(boxes))
        can = feasible(pr, blo, bhi, idx, np.ones(idx.shape, bool)) if lo is not None \
            else np.ones((len(boxes), 2 ** j), bool)
        first = np.full(len(boxes), UND, np.int64)
        same = np.ones(len(boxes), bool)
        for combo in range(2 ** j):
            ss = sub.copy()
            for bit in range(j):
                ss[idx[:, bit], col] = T if (combo >> bit) & 1 else F
            o, _ = pr.judge(ss, ck, cb, len(boxes))
            c = can[:, combo]
            fresh = c & (first == UND)
            first[fresh] = o[fresh]
            same &= ~c | fresh | (o == first)
        out[which] = np.where(same & (first != UND), first, UND)
    return out


def feasible(pr, lo, hi, idx, real) -> np.ndarray:
    """Which ways the boxes' undecided surfaces' senses can go (n × 2^K, bit j: surface
    idx[:, j] positive) are possible at all, as far as pairs of surfaces of one shape tell:
    two planes of one direction, or two quadrics of one quadratic part (concentric
    spheres, coaxial cylinders, offset copies), differ by a linear function, bounded
    exactly over a box — where f_i > α f_j throughout, f_j's side decides f_i's. (Without
    this, a box between a sphere and a slightly smaller one would stay undecided, because
    "inside the small one, outside the big one" looks possible.)"""
    n, K = idx.shape
    nc = 2 ** K
    ok = np.ones((n, nc), bool)
    combo = np.arange(nc)
    D, kinds = pr.data, pr.kinds
    for a in range(K):
        for b in range(K):
            if a >= b:
                continue
            rows = np.flatnonzero(real[:, a] & real[:, b]
                                  & (kinds[idx[:, a]] == kinds[idx[:, b]])
                                  & np.isin(kinds[idx[:, a]], (P_PLANE, P_QUAD)))
            if not rows.size:
                continue
            qi, qj = D[idx[rows, a]], D[idx[rows, b]]
            plane = kinds[idx[rows, a]] == P_PLANE
            part = np.where(plane[:, None], np.c_[qi[:, :3], np.zeros((rows.size, 3))],
                            qi[:, :6])
            pj = np.where(plane[:, None], np.c_[qj[:, :3], np.zeros((rows.size, 3))],
                          qj[:, :6])
            nn = np.einsum("ij,ij->i", pj, pj)
            with np.errstate(divide="ignore", invalid="ignore"):
                alpha = np.einsum("ij,ij->i", part, pj) / nn
            rest = np.linalg.norm(part - alpha[:, None] * pj, axis=1)
            same = (nn > 0) & (rest <= 1e-9 * np.linalg.norm(part, axis=1)) & (alpha != 0)
            if not same.any():
                continue
            rows, qi, qj, alpha = rows[same], qi[same], qj[same], alpha[same]
            plane = plane[same]
            g = qi - alpha[:, None] * qj                 # f_i - α f_j
            if plane.any():                              # (a plane's d enters with -)
                g[plane, 4:] = 0.0
            glo, ghi = _bounds_rows(g, plane, lo[rows], hi[rows])
            ba, bb = (combo >> a) & 1, (combo >> b) & 1
            pos = alpha > 0
            # g > 0: f_i > α f_j; with α f_j ≥ 0 (j positive if α > 0, else negative)
            # f_i is positive: "i negative, j that way" can't be
            up = glo > 0
            jb = np.where(pos, 1, 0)
            bad = up[:, None] & (ba[None] == 0) & (bb[None] == jb[:, None])
            # g < 0: f_i < α f_j; with α f_j ≤ 0, f_i is negative
            dn = ghi < 0
            jb2 = np.where(pos, 0, 1)
            bad |= dn[:, None] & (ba[None] == 1) & (bb[None] == jb2[:, None])
            ok[rows] &= ~bad
    return ok


def _bounds_rows(q, plane, lo, hi):
    """(lower, upper) of each row's own primitive (planes where ``plane``, else quadrics)
    over its box."""
    m, h = (lo + hi) / 2, (hi - lo) / 2
    v = np.where(plane, np.einsum("ij,ij->i", m, q[:, :3]) - q[:, 3], 0.0)
    r = np.where(plane, np.einsum("ij,ij->i", h, np.abs(q[:, :3])), 0.0)
    qq = np.flatnonzero(~plane)
    if qq.size:
        Q, g = _quads(q[qq])
        mm, hh = m[qq], h[qq]
        v[qq] = np.einsum("ni,nij,nj->n", mm, Q, mm) + np.einsum("ni,ni->n", mm, g) + q[qq, 9]
        r[qq] = (np.abs(2 * np.einsum("nij,nj->ni", Q, mm) + g) * hh).sum(1) + \
            np.einsum("ni,nij,nj->n", hh, np.abs(Q), hh)
    return v - r, v + r


@dataclass
class Lines:
    """What ``lines`` found in the undecided boxes (indices into the boxes it was given):
    volume per (box, outcome key); the keys each box's surfaces could give (every way
    their senses go); boxes it couldn't integrate; a few pieces of line per key."""
    box: np.ndarray
    key: np.ndarray
    vol: np.ndarray
    pbox: np.ndarray                   # (pbox, pkey): a key box pbox could hold
    pkey: np.ndarray
    skipped: np.ndarray                # bool per box
    pieces: dict                       # key -> [(start, end)] (≤ 8 per batch)


def lines(pr, lo, hi, s, pk, pb, boxes, min_len: float = 0.0) -> Lines:
    """The undecided ``boxes`` (their active pairs: pk, pb — cells false on a box may be
    left out) integrated along exact line intervals: the volume of each outcome in each.
    A box with more than MAXK undecided surfaces, or one that isn't a plane or quadric,
    is skipped. A plane along the lines (px when they run along y) would make their
    lengths jump across the face, which quadrature handles badly: the box is cut there
    first, so each part's lengths are smooth. Pieces shorter than ``min_len`` (round-off
    between surfaces that are the same) count as fine."""
    empty = np.zeros(0, np.int64)
    out = Lines(empty, empty, np.zeros(0), empty, empty, np.zeros(boxes.size, bool), {})
    if not boxes.size:
        return out
    sets = _undecided_sets(pr, s, pk, pb, boxes)
    idx, real = _slots(sets)
    sizes = real.sum(1)
    plain = np.isin(pr.kinds[idx], (P_PLANE, P_QUAD)) | ~real
    ok = (sizes <= MAXK) & plain.all(1)
    out.skipped = ~ok
    good = np.flatnonzero(ok)
    if not good.size:
        return out
    L, H = lo[boxes[good]], hi[boxes[good]]
    axis = _axes(pr, L, H, idx[good], real[good])
    plo, phi, parent, paxis = _parts(pr, L, H, idx[good], real[good], axis)
    # each part's pairs: its box's (cb: an index into boxes)
    where = np.full(s.shape[1], -1)
    where[boxes] = np.arange(boxes.size)
    m = where[pb] >= 0
    ck_all, cb_all = pk[m], where[pb[m]]
    gpos = np.full(boxes.size, -1)
    gpos[good] = np.arange(good.size)
    m = gpos[cb_all] >= 0
    ck_all, cg_all = ck_all[m], gpos[cb_all[m]]                     # cg: index into good
    order = np.argsort(cg_all, kind="stable")
    ck_all, cg_all = ck_all[order], cg_all[order]
    start = np.searchsorted(cg_all, np.arange(good.size))
    stop = np.searchsorted(cg_all, np.arange(good.size), "right")
    # batches of parts with as many undecided surfaces each (their truth tables align)
    psize = sizes[good][parent]
    P = s.shape[0]
    acc_b, acc_k, acc_v, pos_b, pos_k = [], [], [], [], []
    for k in np.unique(psize):
        mine = np.flatnonzero(psize == k)
        step = max(1, min(COLUMNS // (36 * (2 * k + 1)), TABLE // (P * 2 ** int(k))))
        for i in range(0, mine.size, step):
            sel = mine[i:i + step]
            pa = parent[sel]
            cnt = stop[pa] - start[pa]
            off = np.cumsum(cnt) - cnt
            take = np.repeat(start[pa], cnt) + np.arange(int(cnt.sum())) - np.repeat(off, cnt)
            bb, kk, vv, tab = _line_batch(pr, plo[sel], phi[sel], s[:, boxes[good[pa]]],
                                          [sets[good[q]] for q in pa], paxis[sel],
                                          ck_all[take], np.repeat(np.arange(sel.size), cnt),
                                          out.pieces, min_len)
            acc_b.append(good[pa[bb]])
            acc_k.append(kk)
            acc_v.append(vv)
            rows = np.repeat(np.arange(sel.size), tab.shape[1])
            pos_b.append(good[pa[rows]])
            pos_k.append(tab.ravel())
    b, k, v = np.concatenate(acc_b), np.concatenate(acc_k), np.concatenate(acc_v)
    if b.size:
        out.box, out.key, inv = _pairs(b, k)
        out.vol = np.bincount(inv, v)
    out.pbox, out.pkey, _ = _pairs(np.concatenate(pos_b), np.concatenate(pos_k))
    return out


def _pairs(b, k):
    """The distinct (b, k) pairs (as two arrays) and each input's place among them."""
    uk, kinv = np.unique(k, return_inverse=True)
    comb = b.astype(np.int64) * uk.size + kinv.ravel()
    uc, inv = np.unique(comb, return_inverse=True)
    return uc // uk.size, uk[uc % uk.size], inv.ravel()


def _parts(pr, L, H, idx, real, axis):
    """The boxes cut at the planes that run along their lines and are aligned with one of
    the face's axes: (lo, hi, the box each part is of, its line axis)."""
    D = pr.data
    nv = D[idx, :3]                                                 # n × K × 3
    big = np.abs(nv) > 1e-12 * np.abs(nv).max(-1, keepdims=True)
    one = (big.sum(-1) == 1) & real & (pr.kinds[idx] == P_PLANE)
    d = np.argmax(big, -1)
    one &= d != axis[:, None]
    with np.errstate(divide="ignore", invalid="ignore"):
        xc = D[idx, 3] / np.take_along_axis(nv, d[..., None], -1)[..., 0]
    lo_d = np.take_along_axis(L, d, 1)
    hi_d = np.take_along_axis(H, d, 1)
    one &= (xc > lo_d) & (xc < hi_d)
    has = one.any(1)
    plain_ = np.flatnonzero(~has)
    parts_lo, parts_hi = [L[plain_]], [H[plain_]]
    parent, paxis = [plain_], [axis[plain_]]
    hb = np.flatnonzero(has)
    if hb.size:
        E = []                                   # per axis: lo, the cuts (sorted), hi
        for k in range(3):
            c = np.where(one[hb] & (d[hb] == k), xc[hb], np.nan)
            kc = int(np.isfinite(c).sum(1).max())
            c = np.sort(c, axis=1)[:, :kc]
            c = np.where(np.isfinite(c), c, H[hb, k, None])
            E.append(np.concatenate([L[hb, k, None], c, H[hb, k, None]], 1))
        for i0 in range(E[0].shape[1] - 1):
            for i1 in range(E[1].shape[1] - 1):
                for i2 in range(E[2].shape[1] - 1):
                    pl = np.stack([E[0][:, i0], E[1][:, i1], E[2][:, i2]], 1)
                    ph = np.stack([E[0][:, i0 + 1], E[1][:, i1 + 1], E[2][:, i2 + 1]], 1)
                    keep = (ph > pl).all(1)
                    parts_lo.append(pl[keep])
                    parts_hi.append(ph[keep])
                    parent.append(hb[keep])
                    paxis.append(axis[hb[keep]])
    return (np.concatenate(parts_lo), np.concatenate(parts_hi), np.concatenate(parent),
            np.concatenate(paxis))


def _slots(sets):
    """The sets as an index matrix (n × K) and which entries are real."""
    n = len(sets)
    K = max(max((r.size for r in sets), default=1), 1)
    idx = np.zeros((n, K), int)
    real = np.zeros((n, K), bool)
    for b, r in enumerate(sets):
        idx[b, :r.size], real[b, :r.size] = r, True
    return idx, real


def _axes(pr, lo, hi, idx, real):
    """Each box's line direction: the axis its undecided surfaces cross most steeply."""
    n, K = idx.shape
    m, h = (lo + hi) / 2, (hi - lo) / 2
    D, kinds = pr.data, pr.kinds
    steep = np.zeros((n, 3))
    for j in range(K):
        q = D[idx[:, j]]
        grad = np.where((kinds[idx[:, j]] == P_PLANE)[:, None], q[:, :3], 0.0)
        quad = kinds[idx[:, j]] == P_QUAD
        if quad.any():
            Q, g = _quads(q[quad])
            grad[quad] = 2 * np.einsum("nij,nj->ni", Q, m[quad]) + g
        nrm = np.linalg.norm(grad, axis=1, keepdims=True)
        steep += np.where(real[:, j, None], np.abs(grad) / np.maximum(nrm, 1e-300), 0) * h
    return np.argmax(steep, axis=1)


def _line_batch(pr, lo, hi, s, sets, axis, ck, cb, pieces, min_len):
    """``lines`` for a batch of boxes (or parts of boxes) with K undecided surfaces each:
    s their senses, axis their line directions, (ck, cb) their active pairs (cb: the
    box's place in the batch). Each box's outcome as a function of its K surfaces' senses
    is tabulated first (2^K ways), then looked up for every piece of every line. Returns
    (box, key, volume) for the keys other than 0, and the table."""
    n = lo.shape[0]
    idx, real = _slots(sets)
    K = idx.shape[1]
    col = np.arange(n)
    nc = 2 ** K                                  # the truth table: column (box, combo)
    ss = np.repeat(s, nc, axis=1)
    combo = np.tile(np.arange(nc), n)
    for j in range(K):
        ss[idx[:, j].repeat(nc), np.arange(n * nc)] = np.where((combo >> j) & 1, T, F)
    pk2 = np.repeat(ck, nc)
    pc2 = (cb[:, None] * nc + np.arange(nc)[None]).ravel()
    table, _ = pr.judge(ss, pk2, pc2, n * nc)
    table = np.where(feasible(pr, lo, hi, idx, real), table.reshape(n, nc), 0)
    del ss
    m, h = (lo + hi) / 2, (hi - lo) / 2
    D, kinds = pr.data, pr.kinds
    x, w = GAUSS
    ob, ok_, ov = [], [], []
    for a in range(3):
        bx = np.flatnonzero(axis == a)
        if not bx.size:
            continue
        b_, c_ = [i for i in range(3) if i != a]
        M, Hh, L = m[bx], h[bx], lo[bx]
        ub = M[:, b_, None, None] + Hh[:, b_, None, None] * x[None, :, None]
        uc = M[:, c_, None, None] + Hh[:, c_, None, None] * x[None, None, :]
        ww = (w[:, None] * w[None, :])[None] * (Hh[:, b_] * Hh[:, c_])[:, None, None]
        t0 = L[:, a, None, None] + 0.0 * (ub + uc)
        t1 = t0 + 2 * Hh[:, a, None, None]
        coef, cuts = [], [t0, t1]
        for j in range(K):
            pj = idx[bx, j]
            p2, p1, p0 = (np.zeros_like(t0) for _ in range(3))
            for kind in (P_PLANE, P_QUAD):
                sub = np.flatnonzero((kinds[pj] == kind) & real[bx, j])
                if sub.size:
                    c2, c1, c0 = _along(kind, D[pj[sub]], a, b_, c_, ub[sub], uc[sub])
                    p2[sub], p1[sub], p0[sub] = c2, c1, c0
            coef.append((p2, p1, p0))
            for r in _roots(p2, p1, p0):
                cuts.append(np.where(np.isfinite(r), np.clip(r, t0, t1), t1))
        Tt = np.sort(np.stack(cuts, -1), axis=-1)                    # n × G × G × (2K + 2)
        A_, B_ = Tt[..., :-1], Tt[..., 1:]
        mid = (A_ + B_) / 2
        code = np.zeros(mid.shape, np.int64)
        for j, (p2, p1, p0) in enumerate(coef):
            val = (p2[..., None] * mid + p1[..., None]) * mid + p0[..., None]
            code |= (val > 0).astype(np.int64) << j
        keyv = table[col[bx][:, None, None, None], code]
        seg = B_ - A_
        keyv = np.where(seg > min_len, keyv, 0)
        hit = np.flatnonzero((keyv != 0).ravel())
        if not hit.size:
            continue
        wv = (seg * ww[..., None]).ravel()[hit]
        kv = keyv.ravel()[hit]
        bv = bx[np.unravel_index(hit, keyv.shape)[0]]
        ob.append(bv)
        ok_.append(kv)
        ov.append(wv)
        for key in np.unique(kv):                # a few pieces of line to draw, per key
            got = pieces.setdefault(int(key), [])
            if len(got) >= 64:
                continue
            for f in hit[kv == key][:8]:
                i, gi, gj, pc = np.unravel_index(f, keyv.shape)
                p0 = np.empty(3)
                p0[a], p0[b_], p0[c_] = A_[i, gi, gj, pc], ub[i, gi, 0], uc[i, 0, gj]
                p1 = p0.copy()
                p1[a] = B_[i, gi, gj, pc]
                got.append((p0, p1))
    if not ob:
        e = np.zeros(0, np.int64)
        return e, e, np.zeros(0), table
    return np.concatenate(ob), np.concatenate(ok_), np.concatenate(ov), table


def _along(kind, q, a, b, c, ub, uc):
    """A primitive along axis ``a`` at the points (ub, uc) of the other two: the
    coefficients (p2, p1, p0) of p2 t² + p1 t + p0 (q: per box, n × 10)."""
    zero = 0.0 * (ub + uc)
    e = lambda M: M[:, None, None]                                  # noqa: E731
    if kind == P_PLANE:
        return zero, e(q[:, a]) + zero, e(q[:, b]) * ub + e(q[:, c]) * uc - e(q[:, 3])
    Q, g = _quads(q)
    k = q[:, 9]
    p2 = e(Q[:, a, a]) + zero
    p1 = 2 * (e(Q[:, a, b]) * ub + e(Q[:, a, c]) * uc) + e(g[:, a])
    p0 = (e(Q[:, b, b]) * ub ** 2 + e(Q[:, c, c]) * uc ** 2 + 2 * e(Q[:, b, c]) * ub * uc
          + e(g[:, b]) * ub + e(g[:, c]) * uc + e(k))
    return p2, p1, p0


def _roots(p2, p1, p0):
    """The real roots of p2 t² + p1 t + p0 (NaN where there are fewer)."""
    lin = np.abs(p2) < 1e-300
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        disc = p1 * p1 - 4 * p2 * p0
        sq = np.sqrt(np.maximum(disc, 0))
        hh = -0.5 * (p1 + np.copysign(sq, p1))
        r1 = np.where(lin, -p0 / p1, hh / p2)
        r2 = np.where(lin, np.nan, p0 / hh)
    ok = lin | (disc >= 0)
    return np.where(ok, r1, np.nan), np.where(ok & ~lin, r2, np.nan)


# ------------------------------------------------------------------ a mesh's outside
def outside_volume(model, grid, particle: Optional[str] = None, tol: float = 1e-4,
                   max_boxes: int = 3_000_000, trace: Optional[list] = None) -> Result:
    """The part of ``grid``'s volume (geometry.grids.Grid: xyz, or cyl over a full turn)
    beyond the geometry — in no cell of the real world, or in one of zero importance for
    ``particle`` (the grid's by default)."""
    from mcnpviz import raytrace as RT
    c = RT.compile_model(model)
    part = particle or getattr(grid, "particle", None) or "n"
    to_aux = None
    if getattr(grid, "tr", None) is not None:
        A, b = grid.tr                               # aux = A main + b
        to_aux = (A.T, -A.T @ b)                     # main = A' aux + b'
    root = c.ucells[c.ustart[c.root]:c.ustart[c.root] + c.ulen[c.root]]
    progs = []
    for ci in root:
        cell = c.cells[ci]
        imp = cell.importance.get(part) if part in cell.importance else \
            (0 if cell.dead else 1)
        start, n = c.cinfo[ci, 0], c.cinfo[ci, 1]
        if imp != 0 and n:
            progs.append([int(t) for t in c.prog[start:start + n]])
    used = sorted({t for p in progs for t in p if t >= 0})
    remap = {p: i for i, p in enumerate(used)}
    kinds, data = [], []
    for p in used:
        k, q = int(c.ptype[p]), c.pdata[p]
        if to_aux is not None:
            k, q = RT.transform_piece(k, q, *to_aux)
        kinds.append(k)
        data.append(np.asarray(q, float))
    progs = [[remap[t] if t >= 0 else t for t in p] for p in progs]
    lo, hi, region, volume = _region(grid, kinds, data)
    return integrate(Problem(kinds, data, progs, region), lo, hi, volume, tol, max_boxes,
                     trace)


def _region(grid, kinds, data):
    """The grid's region in its own coordinates: (starting box lo, hi; the program saying
    whether a box is in it — None for a box —; its volume). The mesh's own surfaces are
    appended to kinds / data."""
    g = grid
    if g.geometry == "xyz":
        lo = np.array([[e[0] for e in g.edges]], float)
        hi = np.array([[e[-1] for e in g.edges]], float)
        return lo, hi, None, float(np.prod(hi - lo))
    if g.geometry != "cyl":
        raise NotImplementedError("spherical meshes: not yet")
    a, e1, e2 = g.frame()
    r, z, t = g.edges
    o = np.asarray(g.origin, float)
    R0, R1, Z0, Z1 = r[0], r[-1], z[0], z[-1]
    if t[-1] - t[0] < 1 - 1e-9:
        raise NotImplementedError("a cylindrical mesh over part of a turn: not yet")
    base = len(kinds)
    Q = np.eye(3) - np.outer(a, a)
    for rr, sign in ((R1, -1.0), (R0, 1.0)):          # inside R1, outside R0
        g_ = -2 * Q @ o
        k = float(o @ Q @ o) - rr * rr
        Qs, gs, ks = sign * Q, sign * g_, sign * k
        kinds.append(P_QUAD)
        data.append(np.array([Qs[0, 0], Qs[1, 1], Qs[2, 2], 2 * Qs[0, 1], 2 * Qs[1, 2],
                              2 * Qs[0, 2], gs[0], gs[1], gs[2], ks]))
    kinds.append(P_PLANE)                              # above the base
    data.append(np.r_[a, a @ o + Z0, np.zeros(6)])
    kinds.append(P_PLANE)                              # below the top
    data.append(np.r_[-a, -(a @ o + Z1), np.zeros(6)])
    prog = [base, base + 2, -1, base + 3, -1]
    if R0 > 0:
        prog += [base + 1, -1]
    ends = [o + Z0 * a, o + Z1 * a]
    ext = R1 * np.sqrt(np.maximum(1 - a * a, 0))
    lo = np.minimum(*ends) - ext
    hi = np.maximum(*ends) + ext
    return lo[None], hi[None], prog, math.pi * (R1 ** 2 - R0 ** 2) * (Z1 - Z0)
