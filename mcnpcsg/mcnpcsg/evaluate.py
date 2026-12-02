"""Evaluating the geometry at points: a cell's region, the innermost cell through
fills and lattices (with its instance path), and locate()."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from functools import reduce
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

import numpy as np

from .common import GAP, OVERLAP, Unsupported
from .model import Cell
from .surfaces import facet_error

if TYPE_CHECKING:                                   # annotations only
    from .model import MCNPModel
    from .surfaces import Transform


class PointEval:
    """Evaluate cell regions at points (X, Y, Z broadcast together; any shape).

    mode "bool"   region arrays are boolean, True inside.
    mode "field"  region arrays are float32 pseudo-distance fields, negative
                  inside, composed with max (AND) / min (OR) / negation (NOT).
                  Each surface value g is divided by |grad g| (central
                  differences with ``step``), so the fields of different
                  surfaces are comparable and close to the distance from the
                  surface; that is what lets marching cubes place vertices
                  accurately.  This works on any point set, including points
                  mapped into a universe's or a TRCL'd cell's own coordinates.
    A cell with TRCL is evaluated in its own frame (``frame``), so its surfaces,
    and any cells it complements, move with it.
    """

    def __init__(self, model: "MCNPModel", X, Y, Z, mode: str = "bool",
                 spacing=None, limit: float = 1e30, cache_mb: float = 256.0,
                 step: Optional[float] = None, normalize: bool = True, grid=None):
        self.model = model
        self.X, self.Y, self.Z = (np.asarray(a, dtype=float) for a in (X, Y, Z))
        self.shape = np.broadcast_shapes(self.X.shape, self.Y.shape, self.Z.shape)
        self.mode = mode
        self.limit = limit
        self.normalize = normalize
        if step is None:
            step = 0.25 * min(spacing) if spacing else 1e-3
        self.step = float(step)
        # grid = (shape, spacing) when the points are a raveled regular 'ij' grid (or a
        # rigid transform of one): the gradient then comes cheaply from np.gradient
        self.grid = grid
        self._cache: "OrderedDict[tuple, np.ndarray]" = OrderedDict()
        self._bytes = 0
        self._budget = int(cache_mb * 1e6)
        self._frames: Dict[int, "PointEval"] = {}

    def frame(self, T: "Transform") -> "PointEval":
        """Evaluator for the same points expressed in T's auxiliary coordinates."""
        ev = self._frames.get(id(T))
        if ev is None:
            X, Y, Z = T.apply(self.X, self.Y, self.Z)
            ev = PointEval(self.model, X, Y, Z, self.mode, None, self.limit,
                            self._budget / 1e6, self.step, self.normalize, self.grid)
            self._frames[id(T)] = ev
        return ev

    # -- per-surface arrays, kept in a small byte-limited LRU cache -----------
    def _put(self, key, arr: np.ndarray) -> None:
        self._cache[key] = arr
        self._bytes += arr.nbytes
        while self._bytes > self._budget and len(self._cache) > 1:
            _, old = self._cache.popitem(last=False)
            self._bytes -= old.nbytes

    def _piece(self, sid: int, k: int) -> np.ndarray:
        key = (sid, k)
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
            return hit
        s = self.model.surfaces.get(sid)
        if s is None:
            raise Unsupported(f"surface {sid} is not defined")
        if not s.supported:
            raise Unsupported(f"surface {sid}: {s.error}")
        X, Y, Z = self.X, self.Y, self.Z
        g = np.asarray(s.eval_piece(k, X, Y, Z), float)
        if self.mode == "bool":
            out = np.broadcast_to(g > 0, self.shape)
        else:
            if self.normalize:
                if self.grid is not None:
                    gshape, spacing = self.grid
                    g3 = np.broadcast_to(g, self.shape).reshape(gshape)
                    gx, gy, gz = np.gradient(g3, *spacing)
                    mag = np.sqrt(gx * gx + gy * gy + gz * gz).reshape(self.shape)
                else:
                    h = self.step
                    gx = s.eval_piece(k, X + h, Y, Z) - s.eval_piece(k, X - h, Y, Z)
                    gy = s.eval_piece(k, X, Y + h, Z) - s.eval_piece(k, X, Y - h, Z)
                    gz = s.eval_piece(k, X, Y, Z + h) - s.eval_piece(k, X, Y, Z - h)
                    mag = np.sqrt(gx * gx + gy * gy + gz * gz) / (2.0 * h)
                g = g / np.maximum(mag, 1e-12)
            out = np.clip(np.broadcast_to(g, self.shape), -self.limit, self.limit).astype(np.float32)
        self._put(key, out)
        return out

    def _sense(self, sid: int, facet: Optional[int]) -> np.ndarray:
        """Array for 'the positive sense of surface (or facet)': bool g>0, or the field g."""
        s = self.model.surfaces.get(sid)
        if s is None:
            raise Unsupported(f"surface {sid} is not defined")
        if not s.supported:
            raise Unsupported(f"surface {sid}: {s.error}")
        if not s.macro:
            if facet is not None:
                raise Unsupported(f"surface {sid} is not a macrobody, so '.{facet}' is invalid")
            return self._piece(sid, 0)
        if facet is None:                       # whole body: positive sense = outside
            parts = [self._piece(sid, k) for k in range(len(s.pieces))]
            return reduce(np.logical_or if self.mode == "bool" else np.maximum, parts)
        if s.facets is None or facet not in s.facets:
            raise Unsupported(facet_error(s, sid, facet))
        return self._piece(sid, facet - 1)

    # -- AST evaluation ------------------------------------------------------
    def region(self, node, _stack: Tuple[int, ...] = ()) -> np.ndarray:
        boolean = self.mode == "bool"
        t = node[0]
        if t == "ref":
            _, sign, sid, facet = node
            g = self._sense(sid, facet)
            if boolean:
                return g if sign > 0 else ~g
            return -g if sign > 0 else g
        if t == "and":
            return reduce(np.logical_and if boolean else np.maximum,
                          (self.region(c, _stack) for c in node[1]))
        if t == "or":
            return reduce(np.logical_or if boolean else np.minimum,
                          (self.region(c, _stack) for c in node[1]))
        if t == "not":
            r = self.region(node[1], _stack)
            return ~r if boolean else -r
        if t == "cell":
            cid = node[1]
            if cid in _stack:
                raise Unsupported(f"cell {cid} is complemented inside its own definition")
            other = self.model.cells.get(cid)
            if other is None:
                raise Unsupported(f"complement of undefined cell {cid}")
            return self.cell_region(other, _stack)
        raise AssertionError(f"bad node {t}")

    def cell_region(self, cell: Cell, _stack: Tuple[int, ...] = ()) -> np.ndarray:
        """The cell's own region (not its contents), including its TRCL."""
        if cell.error or cell.ast is None:
            raise Unsupported(f"cell {cell.id}: {cell.error}")
        ev = self if cell.trcl is None else self.frame(cell.trcl)
        return np.broadcast_to(ev.region(cell.ast, _stack + (cell.id,)), self.shape)


# ==========================================================================
# 5b. walking universes: FILL, lattices, TRCL
# ==========================================================================
MAX_DEPTH = 64


class _Paths:
    """Interned instance paths: tuples of (cell id, lattice index or None),
    outermost first.  Every distinct path is one *instance* of a cell."""

    def __init__(self) -> None:
        self.paths: List[tuple] = []
        self._index: Dict[tuple, int] = {}

    def intern(self, path: tuple) -> int:
        i = self._index.get(path)
        if i is None:
            i = len(self.paths)
            self.paths.append(path)
            self._index[path] = i
        return i

    def _base(self, p: int) -> tuple:
        return self.paths[p] if p >= 0 else ()

    def extend(self, prefix: np.ndarray, cell_id: int, ijk=None) -> np.ndarray:
        if prefix.size == 0:
            return prefix.copy()
        if ijk is None:
            keys, inv = np.unique(prefix, return_inverse=True)
            new = [self.intern(self._base(p) + ((cell_id, None),)) for p in keys.tolist()]
        else:
            stack = np.stack([prefix, ijk[0], ijk[1], ijk[2]], axis=1)
            keys, inv = np.unique(stack, axis=0, return_inverse=True)
            new = [self.intern(self._base(p) + ((cell_id, (a, b, c)),))
                   for p, a, b, c in keys.tolist()]
        return np.asarray(new, np.int64)[np.asarray(inv).reshape(-1)]


def describe_path(model: "MCNPModel", path: tuple) -> str:
    """MCNP repeated-structure chain, innermost first: ``1 (u=1) < 10[1,0,0] (u=2) < 100``."""
    parts = []
    for cid, ijk in reversed(path):
        c = model.cells.get(cid)
        u = f" (u={c.universe})" if c is not None and c.universe else ""
        parts.append(f"{cid}" + ("" if ijk is None else f"[{ijk[0]},{ijk[1]},{ijk[2]}]") + u)
    return " < ".join(parts) if parts else "(outside every cell)"


WHY_OK, WHY_GAP, WHY_OVERLAP, WHY_LATTICE, WHY_MISSING = range(5)


class Classifier:
    """Assign points to the innermost cell instance that contains them.

    Walks from the real world (universe 0) down through FILLs and lattices,
    mapping the points into each universe's coordinates on the way.  Overlaps
    and gaps are detected inside every universe, not only at the top level.
    """

    def __init__(self, model: "MCNPModel", cache_mb: float = 256.0):
        self.model = model
        self.cache_mb = cache_mb
        self.paths = _Paths()
        self.skipped: Dict[int, str] = {}
        self.overlaps: Dict[Tuple[int, int], int] = {}
        self.overlap_universe: Dict[Tuple[int, int], int] = {}
        self.gaps: Dict[int, int] = {}                 # universe -> points in no cell
        self.lattice_misses: Dict[int, int] = {}       # lattice cell -> points outside its array
        self.missing_universes: Dict[int, int] = {}    # universe -> points (no such universe)

    def run(self, X, Y, Z):
        X, Y, Z = (np.asarray(a, float).ravel() for a in (X, Y, Z))
        n = X.size
        self.leaf = np.full(n, GAP, np.int64)
        self.inst = np.full(n, -1, np.int64)
        self.count = np.zeros(n, np.int16)
        # per point, where it went wrong: why (WHY_*), the universe, the cells involved
        # (an overlap's first two cells; a lattice miss: the lattice cell; a missing
        # universe: the universe asked for, in pair[:, 0])
        self.why = np.zeros(n, np.int8)
        self.where = np.zeros(n, np.int64)
        self.pair = np.full((n, 2), -1, np.int64)
        self._universe(0, X, Y, Z, np.arange(n), np.full(n, -1, np.int64), 0)
        return self.leaf, self.inst, self.count

    def _terminal(self, idx, inst, leaf, count) -> None:
        self.leaf[idx] = leaf
        self.inst[idx] = inst
        self.count[idx] = count

    def _universe(self, u, X, Y, Z, idx, prefix, depth) -> None:
        if depth > MAX_DEPTH:
            raise RuntimeError("universe nesting deeper than 64 levels")
        cells = self.model.universes.get(u, [])
        m = idx.size
        ev = PointEval(self.model, X, Y, Z, "bool", cache_mb=self.cache_mb)
        count = np.zeros(m, np.int16)
        first = np.full(m, -1, np.int64)
        second = np.full(m, -1, np.int64)
        for ci, cell in enumerate(cells):
            if cell.error:
                self.skipped.setdefault(cell.id, f"cell {cell.id}: {cell.error}")
                continue
            if cell.lattice is not None:
                inside = np.ones(m, bool)            # a lattice fills its whole universe
            else:
                try:
                    inside = np.asarray(ev.cell_region(cell)).ravel()
                except Unsupported as e:
                    self.skipped.setdefault(cell.id, str(e))
                    continue
            prior = inside & (count > 0)
            if prior.any():
                for a in np.unique(first[prior]).tolist():
                    key = (cells[a].id, cell.id)
                    self.overlaps[key] = self.overlaps.get(key, 0) + \
                        int(np.count_nonzero(prior & (first == a)))
                    self.overlap_universe[key] = u
            second[prior & (second < 0)] = ci
            first[inside & (count == 0)] = ci
            count += inside
        gap = count == 0
        if gap.any():
            self._terminal(idx[gap], prefix[gap], GAP, 0)
            self.gaps[u] = self.gaps.get(u, 0) + int(gap.sum())
            self.why[idx[gap]], self.where[idx[gap]] = WHY_GAP, u
        over = count > 1
        if over.any():
            self._terminal(idx[over], prefix[over], OVERLAP, count[over])
            ids = np.array([c.id for c in cells], np.int64)
            self.why[idx[over]], self.where[idx[over]] = WHY_OVERLAP, u
            self.pair[idx[over], 0] = ids[first[over]]
            self.pair[idx[over], 1] = ids[second[over]]
        one = count == 1
        for ci in np.unique(first[one]).tolist():
            sel = one & (first == ci)
            cell = cells[ci]
            x, y, z, sub, pre = X[sel], Y[sel], Z[sel], idx[sel], prefix[sel]
            if cell.trcl is not None and cell.is_filled:     # contents move with the cell
                x, y, z = cell.trcl.apply(x, y, z)
            if cell.lattice is not None:
                self._lattice(cell, x, y, z, sub, pre, depth)
            elif cell.is_filled:
                v, T = cell.fill_spec.entries[0]
                if T is not None:
                    x, y, z = T.apply(x, y, z)
                self._universe(v, x, y, z, sub, self.paths.extend(pre, cell.id), depth + 1)
            else:
                self._terminal(sub, self.paths.extend(pre, cell.id), cell.id, 1)

    def _lattice(self, cell, x, y, z, idx, prefix, depth) -> None:
        lat, spec = cell.lattice, cell.fill_spec
        i, j, k, lx, ly, lz, ok = lat.locate(x, y, z)
        ids = self.paths.extend(prefix, cell.id, (i, j, k))
        e = np.where(ok, spec.index(i, j, k), -1)
        miss = e < 0
        if miss.any():
            self._terminal(idx[miss], ids[miss], GAP, 0)
            self.lattice_misses[cell.id] = self.lattice_misses.get(cell.id, 0) + int(miss.sum())
            self.why[idx[miss]], self.where[idx[miss]] = WHY_LATTICE, cell.universe
            self.pair[idx[miss], 0] = cell.id
        groups: "OrderedDict[tuple, tuple]" = OrderedDict()
        for ent in np.unique(e[~miss]).tolist():
            v, T = spec.entries[ent]
            groups.setdefault((v, 0 if T is None else id(T)), (v, T, []))[2].append(ent)
        for v, T, ents in groups.values():
            sel = np.isin(e, ents)
            if v == 0 or v == cell.universe:             # the lattice cell's own material
                self._terminal(idx[sel], ids[sel], cell.id, 1)
            elif v not in self.model.universes:
                self._terminal(idx[sel], ids[sel], GAP, 0)
                self.missing_universes[v] = self.missing_universes.get(v, 0) + int(sel.sum())
                self.why[idx[sel]], self.where[idx[sel]] = WHY_MISSING, cell.universe
                self.pair[idx[sel], 0] = v
            else:
                px, py, pz = lx[sel], ly[sel], lz[sel]
                if T is not None:
                    px, py, pz = T.apply(px, py, pz)
                self._universe(v, px, py, pz, idx[sel], ids[sel], depth + 1)


@dataclass
class Location:
    """Result of ``locate``: the innermost cell at a point and how it got there."""
    point: Tuple[float, float, float]
    cell: int                      # innermost cell id, or OVERLAP / GAP
    path: tuple                    # ((cell id, lattice index or None), ...) outermost first
    text: str

    def __str__(self) -> str:
        return self.text


def locate(model: "MCNPModel", x: float, y: float, z: float) -> Location:
    """Which cell is at (x, y, z)?  Follows FILLs, lattices and transformations.

    >>> print(locate(model, 0.3, 1.1, 0.0))
    3 (u=1) < 20[0,1,0] (u=2) < 100    -> cell 3, mat 1
    """
    c = Classifier(model)
    leaf, inst, _ = c.run([float(x)], [float(y)], [float(z)])
    cid, i = int(leaf[0]), int(inst[0])
    path = c.paths.paths[i] if i >= 0 else ()
    where = describe_path(model, path)
    if cid == GAP:
        if c.lattice_misses:
            what = "lattice element outside the FILL array"
        elif c.missing_universes:
            what = f"lattice element filled with undefined universe {list(c.missing_universes)[0]}"
        else:
            what = "no cell here (gap)"
    elif cid == OVERLAP:
        what = "overlap: " + ", ".join(f"cells {a} and {b}" for a, b in c.overlaps)
    else:
        cell = model.cells[cid]
        what = f"cell {cid}, " + ("void" if cell.is_void else f"mat {cell.mat}")
    if c.skipped:
        what += f"  (could not evaluate: {', '.join(str(k) for k in c.skipped)})"
    return Location((float(x), float(y), float(z)), cid, path, f"{where}    -> {what}")
