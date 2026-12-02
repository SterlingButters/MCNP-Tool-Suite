"""Plane slices of the geometry: the innermost cell at every pixel of a plane
(with overlaps and gaps), as plots and meshes use them."""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from .common import GAP, OVERLAP
from .evaluate import Classifier, describe_path
from .model import MCNPModel
from .surfaces import AXES


@dataclass
class SliceData:
    """Raster of a planar cut through the geometry."""
    u: np.ndarray                       # horizontal pixel-centre coordinates
    v: np.ndarray                       # vertical pixel-centre coordinates
    cell_id: np.ndarray                 # (nv, nu) int64; OVERLAP / GAP sentinels
    count: np.ndarray                   # (nv, nu) number of cells covering each pixel
    plane: str
    labels: Tuple[str, str]
    normal_name: str
    at: float
    skipped: Dict[int, str]             # cells that could not be evaluated
    overlaps: Dict[Tuple[int, int], int]  # (earlier cell, later cell) -> pixels
    instance: Optional[np.ndarray] = None  # (nv, nu) index into ``paths``; -1 = top level
    paths: List[tuple] = field(default_factory=list)  # ((cell, lattice index|None), ...)
    gaps: Dict[int, int] = field(default_factory=dict)            # universe -> pixels
    lattice_misses: Dict[int, int] = field(default_factory=dict)  # lattice cell -> pixels
    missing_universes: Dict[int, int] = field(default_factory=dict)
    overlap_universe: Dict[Tuple[int, int], int] = field(default_factory=dict)
    model: Optional["MCNPModel"] = field(default=None, repr=False)

    @property
    def overlap_fraction(self) -> float:
        return float(np.mean(self.count > 1))

    @property
    def gap_fraction(self) -> float:
        return float(np.mean(self.count == 0))

    def path_at(self, u: float, v: float) -> str:
        """Cell path at the pixel nearest to plane coordinates (u, v)."""
        iu = int(np.argmin(np.abs(self.u - u)))
        iv = int(np.argmin(np.abs(self.v - v)))
        p = int(self.instance[iv, iu]) if self.instance is not None else -1
        path = self.paths[p] if p >= 0 else ()
        cid = int(self.cell_id[iv, iu])
        tail = {GAP: "no cell", OVERLAP: "overlap"}.get(cid, f"cell {cid}")
        return (describe_path(self.model, path) if self.model is not None else str(path)) \
            + f"    -> {tail}"

    def report(self) -> str:
        out = [f"{self.plane} slice, {self.cell_id.shape[1]} x {self.cell_id.shape[0]} px: "
               f"{100 * self.overlap_fraction:.3f}% overlapped, {100 * self.gap_fraction:.3f}% undefined"]
        for (a, b), n in sorted(self.overlaps.items(), key=lambda kv: -kv[1])[:10]:
            u = self.overlap_universe.get((a, b), 0)
            out.append(f"  cells {a} and {b} overlap on {n} px" + (f" (universe {u})" if u else ""))
        for u, n in sorted(self.gaps.items()):
            out.append(f"  universe {u}: {n} px are in no cell")
        for c, n in sorted(self.lattice_misses.items()):
            out.append(f"  lattice cell {c}: {n} px fall in elements outside its FILL array")
        for u, n in sorted(self.missing_universes.items()):
            out.append(f"  {n} px are in lattice elements filled with undefined universe {u}")
        for cid, why in list(self.skipped.items())[:10]:
            out.append(f"  cell {cid} skipped: {why}")
        return "\n".join(out)


def _plane_spec(plane, at, origin):
    if isinstance(plane, str):
        p = plane.lower().strip()
        if len(p) != 2 or p[0] == p[1] or any(c not in AXES for c in p):
            raise ValueError("plane must be 'xy', 'xz', 'yz' (or reversed), or a pair of vectors")
        u = np.zeros(3)
        v = np.zeros(3)
        u[AXES.index(p[0])] = 1.0
        v[AXES.index(p[1])] = 1.0
        third = AXES.index(next(c for c in AXES if c not in p))
        o = np.zeros(3)
        o[third] = float(at)
        return u, v, o, (p[0], p[1]), AXES[third], float(at), p
    u = np.asarray(plane[0], float)
    v = np.asarray(plane[1], float)
    if np.linalg.norm(u) == 0 or np.linalg.norm(v) == 0:
        raise ValueError("plane vectors must be non-zero")
    u = u / np.linalg.norm(u)
    v = v - np.dot(v, u) * u
    if np.linalg.norm(v) < 1e-12:
        raise ValueError("plane vectors must not be parallel")
    v = v / np.linalg.norm(v)
    n = np.cross(u, v)
    base = np.zeros(3) if origin is None else np.asarray(origin, float)
    pos = float(base @ n)
    return u, v, pos * n, ("u", "v"), "n", pos, "custom"


def _slice_bounds(model, u, v, bounds):
    b = tuple(float(x) for x in (model.guess_bounds() if bounds is None else bounds))
    if len(b) == 4:
        return b
    if len(b) == 6:
        corners = np.array(list(itertools.product((b[0], b[1]), (b[2], b[3]), (b[4], b[5]))))
        pu, pv = corners @ u, corners @ v
        return float(pu.min()), float(pu.max()), float(pv.min()), float(pv.max())
    raise ValueError("bounds must be (umin, umax, vmin, vmax) or (xmin, xmax, ymin, ymax, zmin, zmax)")


def _grid_size(resolution, du: float, dv: float) -> Tuple[int, int]:
    if isinstance(resolution, (tuple, list)):
        nu, nv = int(resolution[0]), int(resolution[1])
    else:
        r = int(resolution)
        if du >= dv:
            nu, nv = r, int(round(r * dv / du))
        else:
            nv, nu = r, int(round(r * du / dv))
    return max(nu, 2), max(nv, 2)


def slice_cells(model: MCNPModel, plane="xy", at: float = 0.0, bounds=None,
                resolution=600, origin=None, cache_mb: float = 256.0) -> SliceData:
    """Classify every pixel of a planar cut by the cell that contains it.

    ``plane``   'xy' | 'xz' | 'yz' (or reversed), or a pair of in-plane vectors.
    ``at``      coordinate of the plane along its normal (named planes only);
                for a vector pair give ``origin`` instead.
    ``bounds``  (umin, umax, vmin, vmax) in absolute plane coordinates, or a
                3-D box (xmin, xmax, ymin, ymax, zmin, zmax); default: guessed.
    ``resolution``  pixels along the longer side, or (nu, nv).

    Pixels covered by several cells get ``OVERLAP`` (-1), pixels covered by none
    get ``GAP`` (-2).  FILLs and lattices are followed down to the innermost
    cell, so ``cell_id`` holds that cell; overlaps and gaps are detected inside
    every universe, and lattice elements outside a FILL array count as gaps.
    ``instance`` / ``paths`` record the full path of every pixel
    (see ``SliceData.path_at``).
    """
    u, v, o, labels, nname, atv, pname = _plane_spec(plane, at, origin)
    umin, umax, vmin, vmax = _slice_bounds(model, u, v, bounds)
    if umax <= umin or vmax <= vmin:
        raise ValueError("slice window is empty")
    nu, nv = _grid_size(resolution, umax - umin, vmax - vmin)
    us, vs = np.linspace(umin, umax, nu), np.linspace(vmin, vmax, nv)
    UU, VV = np.meshgrid(us, vs)
    X = o[0] + UU * u[0] + VV * v[0]
    Y = o[1] + UU * u[1] + VV * v[1]
    Z = o[2] + UU * u[2] + VV * v[2]
    c = Classifier(model, cache_mb)
    leaf, inst, count = c.run(X, Y, Z)
    shape = X.shape
    return SliceData(us, vs, leaf.reshape(shape), count.reshape(shape), pname, labels, nname,
                     atv, c.skipped, c.overlaps, inst.reshape(shape), c.paths.paths, c.gaps,
                     c.lattice_misses, c.missing_universes, c.overlap_universe, model)
