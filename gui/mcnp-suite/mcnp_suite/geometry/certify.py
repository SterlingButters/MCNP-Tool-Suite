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
class Problem:
    """The live cells (postfix programs over primitives), the region's program, and the
    primitives (kind, ten coefficients), all in the region's coordinates."""

    def __init__(self, kinds, data, cells, region):
        self.kinds = np.asarray(kinds, np.int32)
        self.data = np.asarray(data, float).reshape(-1, 10)
        self.cells = cells                               # [postfix program]
        self.region = region                             # postfix program or None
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

    def outside(self, s, pk, pc, ncols):
        """In the region and in no live cell, per column (T / F / U), and each pair's
        cell value; a cell is judged only at its pairs' columns ``pc`` (pk: the cell)."""
        alive = np.full(ncols, F, np.int8)
        vals = np.empty(pk.size, np.int8)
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
            vals[grp] = v
            alive[cols] = _or(alive[cols], v)
        out = _not(alive)
        if self.region is not None:
            out = _and(run_program(self.region, s), out)
        return out, vals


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
        out, vals = pr.outside(s, pk, pb, N)
        und = np.flatnonzero(out == U)
        if und.size:
            out[und] = _shannon(pr, s, pk, pb, vals, und)
        v = np.prod(hi - lo, axis=1)
        low += v[out == T].sum()
        und = out == U
        high = low + v[und].sum()
        keep = und[pb] & (vals == U)                # the pairs that go on
        pk, pb = pk[keep], pb[keep]
        est = None
        if level >= 2 or not und.any():
            est = low + _lines(pr, lo, hi, s, pk, pb, np.flatnonzero(und))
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
        # split: children numbered parent·8 + octant (spatially close stay close)
        idx = np.flatnonzero(und)
        new = np.full(N, -1)
        new[idx] = np.arange(idx.size)
        lo, hi = _split(lo[idx], hi[idx])
        pb = (new[pb][:, None] * 8 + np.arange(8)[None]).ravel()
        pk = np.repeat(pk, 8)
        level += 1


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


def _shannon(pr, s, pk, pb, vals, und):
    """Undecided boxes with at most SHANNON undecided surfaces: every way their senses can
    go tried; when the outcome is the same every way, it is the box's."""
    sets = _undecided_sets(pr, s, pk, pb, und)
    out = np.full(und.size, U, np.int8)
    for j in range(1, SHANNON + 1):
        which = [i for i, r in enumerate(sets) if r.size == j]
        if not which:
            continue
        boxes = und[which]
        where = np.full(s.shape[1], -1)
        where[boxes] = np.arange(len(boxes))
        m = (where[pb] >= 0) & (vals == U)
        ck, cb = pk[m], where[pb[m]]
        sub = s[:, boxes]
        idx = np.array([sets[i] for i in which])                    # n × j
        col = np.arange(len(boxes))
        first, same = None, np.ones(len(boxes), bool)
        for combo in range(2 ** j):
            ss = sub.copy()
            for bit in range(j):
                ss[idx[:, bit], col] = T if (combo >> bit) & 1 else F
            o, _ = pr.outside(ss, ck, cb, len(boxes))
            if first is None:
                first = o
            else:
                same &= o == first
        out[which] = np.where(same, first, U)
    return out


def _lines(pr, lo, hi, s, pk, pb, boxes) -> float:
    """The outside volume in the undecided ``boxes`` (their active pairs: pk, pb),
    integrated along exact line intervals; a box with more than MAXK undecided surfaces,
    or one that isn't a plane or quadric, counted half. A plane along the lines (px when
    they run along y) would make their lengths jump across the face, which quadrature
    handles badly: the box is cut there first, so each part's lengths are smooth."""
    if not boxes.size:
        return 0.0
    sets = _undecided_sets(pr, s, pk, pb, boxes)
    v = np.prod(hi[boxes] - lo[boxes], axis=1)
    idx, real = _slots(sets)
    sizes = real.sum(1)
    plain = np.isin(pr.kinds[idx], (P_PLANE, P_QUAD)) | ~real
    ok = (sizes <= MAXK) & plain.all(1)
    total = 0.5 * float(v[~ok].sum())
    good = np.flatnonzero(ok)
    if not good.size:
        return total
    L, H = lo[boxes[good]], hi[boxes[good]]
    axis = _axes(pr, L, H, idx[good], real[good])
    # the parts: cut at planes along the lines (aligned with one of the face's axes)
    D = pr.data
    nv = D[idx[good], :3]                                           # ng × K × 3
    big = np.abs(nv) > 1e-12 * np.abs(nv).max(-1, keepdims=True)
    one = (big.sum(-1) == 1) & real[good] & (pr.kinds[idx[good]] == P_PLANE)
    d = np.argmax(big, -1)
    one &= d != axis[:, None]
    with np.errstate(divide="ignore", invalid="ignore"):
        xc = D[idx[good], 3] / np.take_along_axis(nv, d[..., None], -1)[..., 0]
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
    plo, phi = np.concatenate(parts_lo), np.concatenate(parts_hi)
    parent, paxis = np.concatenate(parent), np.concatenate(paxis)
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
    for k in np.unique(psize):
        mine = np.flatnonzero(psize == k)
        step = max(1, min(COLUMNS // (36 * (2 * k + 1)), TABLE // (P * 2 ** int(k))))
        for i in range(0, mine.size, step):
            sel = mine[i:i + step]
            pa = parent[sel]
            cnt = stop[pa] - start[pa]
            off = np.cumsum(cnt) - cnt
            take = np.repeat(start[pa], cnt) + np.arange(int(cnt.sum())) - np.repeat(off, cnt)
            total += _line_batch(pr, plo[sel], phi[sel], s[:, boxes[good[pa]]],
                                 [sets[good[q]] for q in pa], paxis[sel], ck_all[take],
                                 np.repeat(np.arange(sel.size), cnt))
    return total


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


def _line_batch(pr, lo, hi, s, sets, axis, ck, cb) -> float:
    """``_lines`` for a batch of boxes (or parts of boxes) with K undecided surfaces each:
    s their senses, axis their line directions, (ck, cb) their active pairs (cb: the
    box's place in the batch). Each box's outcome as a function of its K surfaces' senses
    is tabulated first (2^K ways), then looked up for every piece of every line."""
    n = lo.shape[0]
    idx, real = _slots(sets)
    K = idx.shape[1]
    col = np.arange(n)
    # the truth table: column (box, combo)
    nc = 2 ** K
    ss = np.repeat(s, nc, axis=1)
    combo = np.tile(np.arange(nc), n)
    for j in range(K):
        ss[idx[:, j].repeat(nc), np.arange(n * nc)] = np.where((combo >> j) & 1, T, F)
    pk2 = np.repeat(ck, nc)
    pc2 = (cb[:, None] * nc + np.arange(nc)[None]).ravel()
    table, _ = pr.outside(ss, pk2, pc2, n * nc)
    table = table.reshape(n, nc) == T
    del ss
    m, h = (lo + hi) / 2, (hi - lo) / 2
    D, kinds = pr.data, pr.kinds
    x, w = GAUSS
    total = 0.0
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
                sub = np.flatnonzero(kinds[pj] == kind)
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
        inside = table[col[bx][:, None, None, None], code]
        length = ((B_ - A_) * inside).sum(-1)
        total += float((length * ww).sum())
    return total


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
