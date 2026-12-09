"""Mesh grids drawn over the geometry: the deck's FMESH tallies, its MESH card (the
weight-window generator's superimposed mesh) and the weight-window file the deck reads.

A grid is rectangular (``xyz``: edges along x, y, z) or cylindrical (``cyl``: edges in
r, in height along the axis from the origin, and in θ in revolutions from VEC), the way
FMESH, MESH and the WWINP file define them (manual §5.11.8, §5.12.4, Appendix A).

In 3-D a grid is drawn as lines on its outer faces (so it reads as a cage, not a fog of
lines), clipped by the plotter's cut planes; in a 2-D slice as the boundaries between its
cells where the slice crosses it (any slice orientation, either geometry).

    from_deck(text) -> [Grid]              FMESH cards, then the MESH card
    from_ww(path) -> Grid | None           a WWINP / WWOUT file (rectangular, cylindrical)
    lines(grid) -> (points (N, 3), segments (M, 2))
    clip(points, segments, planes) -> (points, segments)   kept where n·x ≤ d of each
    index(grid, P (…, 3)) -> (…) int       the grid cell of each point, -1 outside
    boundaries(grid, P (H, W, 3)) -> (H, W) bool   where the cell changes (a slice's pixels)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import numpy as np

COLORS = {"mesh": (239, 82, 181), "ww": (255, 209, 102)}
FMESH_COLORS = [(53, 221, 235), (155, 227, 122), (163, 160, 255), (255, 138, 91)]
ARC = 72                                   # segments per revolution of a circle


@dataclass
class Grid:
    name: str                              # "FMESH14:n", "MESH (WWG)", "windows.ww"
    kind: str                              # fmesh | mesh | ww (its colour)
    geometry: str                          # xyz | cyl
    edges: Tuple[np.ndarray, np.ndarray, np.ndarray]
    origin: np.ndarray = field(default_factory=lambda: np.zeros(3))
    axis: np.ndarray = field(default_factory=lambda: np.array([0.0, 0.0, 1.0]))
    vector: np.ndarray = field(default_factory=lambda: np.array([1.0, 0.0, 0.0]))
    note: str = ""
    rgb: Optional[Tuple[int, int, int]] = None

    @property
    def shape(self) -> Tuple[int, int, int]:
        return tuple(e.size - 1 for e in self.edges)            # type: ignore[return-value]

    @property
    def color(self) -> Tuple[int, int, int]:
        return self.rgb or COLORS.get(self.kind, FMESH_COLORS[0])

    def describe(self) -> str:
        i, j, k = self.shape
        what = "r × z × θ" if self.geometry == "cyl" else "x × y × z"
        return f"{self.name}: {i} × {j} × {k} ({what})" + (f" · {self.note}" if self.note else "")

    def frame(self) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(axis, θ = 0 direction, their cross product), orthonormal (cylindrical)."""
        a = self.axis / (np.linalg.norm(self.axis) or 1.0)
        v = self.vector - (self.vector @ a) * a
        if np.linalg.norm(v) < 1e-9:                         # VEC along the axis: any other
            v = np.eye(3)[int(np.argmin(np.abs(a)))]
            v = v - (v @ a) * a
        v = v / np.linalg.norm(v)
        return a, v, np.cross(a, v)


# ============================================================================== reading
def _floats(tokens) -> List[float]:
    out = []
    for t in tokens or []:
        try:
            out.append(float(t))
        except ValueError:
            pass
    return out


def _edges(start: float, bounds: Sequence[float], ints: Sequence[float]) -> np.ndarray:
    """Fine-mesh edges from a start and coarse upper bounds, each split in ``ints``."""
    counts = [max(1, int(n)) for n in ints] if ints else [1] * len(bounds)
    e = [start]
    for b, n in zip(bounds, counts + [1] * (len(bounds) - len(counts))):
        e += list(np.linspace(e[-1], b, n + 1)[1:])
    return np.array(e, float)


def _from_keywords(name: str, kind: str, kw: dict, cyl_words=("CYL", "RZT")) -> Optional[Grid]:
    geom = str((kw.get("GEOM") or ["xyz"])[0]).strip().upper()
    o = np.array((_floats(kw.get("ORIGIN")) + [0.0, 0.0, 0.0])[:3], float)
    notes = []
    if kw.get("TR"):
        notes.append("its TR is not applied")
    if geom in cyl_words:
        axs = np.array((_floats(kw.get("AXS")) or [0.0, 0.0, 1.0])[:3], float)
        vec = np.array((_floats(kw.get("VEC")) or [1.0, 0.0, 0.0])[:3], float)
        r = _edges(0.0, _floats(kw.get("IMESH")), _floats(kw.get("IINTS")))
        z = _edges(0.0, _floats(kw.get("JMESH")), _floats(kw.get("JINTS")))
        t = _edges(0.0, _floats(kw.get("KMESH")) or [1.0], _floats(kw.get("KINTS")))
        if r.size < 2 or z.size < 2:
            return None
        return Grid(name, kind, "cyl", (r, z, t), o, axs, vec, "; ".join(notes))
    if geom not in ("XYZ", "REC"):
        return None                        # (spherical: not drawn)
    e = tuple(_edges(o[a], _floats(kw.get(f"{c}MESH")), _floats(kw.get(f"{c}INTS")))
              for a, c in enumerate("IJK"))
    if any(x.size < 2 for x in e):
        return None
    return Grid(name, kind, "xyz", e, o, note="; ".join(notes))     # type: ignore[arg-type]


def from_deck(text: str) -> List[Grid]:
    """The deck's FMESH tallies and its MESH card, as grids (cards that can't be read, or
    spherical meshes, are left out)."""
    from ..deck import cardio
    from ..deck.model import fmesh_keywords
    out: List[Grid] = []
    for head, card in cardio.data_cards(text or "").items():
        if head.upper().startswith("FMESH"):
            g = _from_keywords(head, "fmesh", fmesh_keywords(list(card.tokens)))
            if g is not None:
                g.rgb = FMESH_COLORS[len(out) % len(FMESH_COLORS)]
                out.append(g)
    kw, _ = cardio.read_keywords(cardio.get(text or "", "MESH"))
    if kw:
        g = _from_keywords("MESH (WWG)", "mesh",
                           {k.upper(): str(v).split() for k, v in kw.items()})
        if g is not None:
            out.append(g)
    return out


def from_ww(path: Optional[str]) -> Optional[Grid]:
    """The mesh of a weight-window file (None when there is none, or it can't be read, or
    it is spherical)."""
    import os
    if not path or not os.path.isfile(path):
        return None
    try:
        from ..siblings import ensure_path
        ensure_path()
        from mcnpviz import wwio
        if not wwio.is_ww(path):
            return None
        m = wwio.read(path)
    except Exception:                       # noqa: BLE001 - not a grid to draw
        return None
    if m.geometry not in ("xyz", "cyl"):
        return None
    e = tuple(np.asarray(x, float) for x in m.edges)
    if m.geometry == "cyl":                 # (wwio: radii, heights, θ in revolutions)
        return Grid(os.path.basename(path), "ww", "cyl", e, np.asarray(m.origin, float),
                    np.asarray(m.axis, float), np.asarray(m.vector, float))
    return Grid(os.path.basename(path), "ww", "xyz", e)              # type: ignore[arg-type]


# ================================================================================ 3-D
def lines(g: Grid) -> Tuple[np.ndarray, np.ndarray]:
    """The grid's lines on its outer faces: (points, segments)."""
    P: List[np.ndarray] = []

    def seg(a, b):
        P.append(np.asarray(a, float))
        P.append(np.asarray(b, float))

    if g.geometry == "xyz":
        x, y, z = g.edges
        for zz in (z[0], z[-1]):                          # bottom and top
            for xx in x:
                seg((xx, y[0], zz), (xx, y[-1], zz))
            for yy in y:
                seg((x[0], yy, zz), (x[-1], yy, zz))
        for yy in (y[0], y[-1]):                          # front and back
            for xx in x:
                seg((xx, yy, z[0]), (xx, yy, z[-1]))
            for zz in z:
                seg((x[0], yy, zz), (x[-1], yy, zz))
        for xx in (x[0], x[-1]):                          # left and right
            for yy in y:
                seg((xx, yy, z[0]), (xx, yy, z[-1]))
            for zz in z:
                seg((xx, y[0], zz), (xx, y[-1], zz))
    else:
        a, e1, e2 = g.frame()
        r, h, t = g.edges
        full = t[-1] - t[0] >= 1.0 - 1e-9

        def at(rr, hh, tt):
            ang = 2 * math.pi * tt
            return g.origin + hh * a + rr * (math.cos(ang) * e1 + math.sin(ang) * e2)

        def arc(rr, hh):
            n = max(8, int(math.ceil(ARC * (t[-1] - t[0]))))
            ts = np.linspace(t[0], t[-1], n + 1)
            for t0, t1 in zip(ts[:-1], ts[1:]):
                seg(at(rr, hh, t0), at(rr, hh, t1))

        for hh in (h[0], h[-1]):                          # the end discs: rings, spokes
            for rr in r[1:]:
                arc(rr, hh)
            for tt in (t[:-1] if full else t):
                seg(at(r[0], hh, tt), at(r[-1], hh, tt))
        for hh in h[1:-1]:                                # the side: rings …
            arc(r[-1], hh)
        for tt in (t[:-1] if full else t):                # … and lines along the axis
            seg(at(r[-1], h[0], tt), at(r[-1], h[-1], tt))
        if not full:                                      # the two cut faces of a wedge
            for tt in (t[0], t[-1]):
                for rr in r[1:-1]:
                    seg(at(rr, h[0], tt), at(rr, h[-1], tt))
                for hh in h[1:-1]:
                    seg(at(r[0], hh, tt), at(r[-1], hh, tt))
    pts = np.array(P, float).reshape(-1, 3)
    return pts, np.arange(len(pts)).reshape(-1, 2)


def clip(P: np.ndarray, S: np.ndarray, planes=None) -> Tuple[np.ndarray, np.ndarray]:
    """The segments' parts where n·x ≤ d for every plane (n, d)."""
    a, b = P[S[:, 0]], P[S[:, 1]]
    keep = np.ones(len(S), bool)
    for n, d in planes or []:
        n = np.asarray(n, float)
        fa, fb = a @ n - d, b @ n - d
        keep &= ~((fa > 1e-9) & (fb > 1e-9))
        cross = (fa > 0) != (fb > 0)
        with np.errstate(divide="ignore", invalid="ignore"):
            t = np.where(cross, fa / (fa - fb), 0.0)[:, None]
        m = a + t * (b - a)
        a = np.where((cross & (fa > 0))[:, None], m, a)
        b = np.where((cross & (fb > 0))[:, None], m, b)
    a, b = a[keep], b[keep]
    pts = np.empty((2 * len(a), 3))
    pts[0::2], pts[1::2] = a, b
    return pts, np.arange(len(pts)).reshape(-1, 2)


# ================================================================================ 2-D
def index(g: Grid, P: np.ndarray) -> np.ndarray:
    """The grid cell of each point (one number per cell), -1 outside the grid."""
    P = np.asarray(P, float)
    if g.geometry == "xyz":
        c = [P[..., k] for k in range(3)]
    else:
        a, e1, e2 = g.frame()
        q = P - g.origin
        hh = q @ a
        x1, x2 = q @ e1, q @ e2
        rr = np.hypot(x1, x2)
        tt = np.mod(np.arctan2(x2, x1) / (2 * math.pi), 1.0)
        c = [rr, hh, tt]
    out = np.zeros(P.shape[:-1], np.int64)
    inside = np.ones(P.shape[:-1], bool)
    mult = 1
    for k in range(3):
        e = g.edges[k]
        i = np.searchsorted(e, c[k], side="right") - 1
        inside &= (i >= 0) & (i < e.size - 1)
        out += np.clip(i, 0, e.size - 2) * mult
        mult *= e.size - 1
    return np.where(inside, out, -1)


def boundaries(g: Grid, P: np.ndarray) -> np.ndarray:
    """Where a slice's pixels (H, W, 3) change grid cell, inside or at the edge of it."""
    idx = index(g, P)
    b = np.zeros(idx.shape, bool)
    dx = idx[:, 1:] != idx[:, :-1]
    dy = idx[1:, :] != idx[:-1, :]
    b[:, 1:] |= dx & ((idx[:, 1:] >= 0) | (idx[:, :-1] >= 0))
    b[1:, :] |= dy & ((idx[1:, :] >= 0) | (idx[:-1, :] >= 0))
    return b
