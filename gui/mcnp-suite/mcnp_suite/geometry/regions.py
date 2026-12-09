"""Highlighted regions: parts of space named by the user, drawn over the geometry in the
plotter with the volume each takes up inside the deck's bounds.

A region is written the way MCNP writes geometry:

- a macrobody: ``RPP -5 5 -5 5 0 20``, ``SPH 0 0 10 3``, ``RCC 0 0 0  0 0 30  4``, ``BOX``,
  ``RHP`` / ``HEX``, ``REC``, ``TRC``, ``ELL``, ``WED``, ``ARB`` (the region inside it);
- or a cell's geometry over the deck's own surfaces and cells: ``-20 21 -30``,
  ``(-4 : 5) #2`` (intersections, ``:`` unions, parentheses, ``#n`` complements).

The region is added to a copy of the deck's model as one more cell (its macrobody as one
more surface) and its own field is evaluated on a grid over the deck's bounds (no fills
walked: a region is a shape in the real world); marching cubes wraps it.

    shapes(text, regions, resolution=RESOLUTION) -> [Shape]   (one per region, in order)
    Shape: text, mesh (vertices, triangles) or None, volume (cm³), error ("" when drawn)
"""
from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from dataclasses import dataclass
from typing import List, Optional, Tuple

import numpy as np

MACROBODIES = {"rpp", "box", "sph", "rcc", "rhp", "hex", "rec", "trc", "ell", "wed", "arb"}
RESOLUTION = 96                    # grid points along the deck's longest side
COLORS = [(53, 221, 235), (239, 82, 181), (155, 227, 122), (255, 209, 102),
          (163, 160, 255), (255, 138, 91)]
_CACHE: "OrderedDict[tuple, Shape]" = OrderedDict()
_TOKEN = re.compile(r"#?[+-]?\d+|[():#]|\S")


@dataclass
class Shape:
    text: str
    mesh: Optional[Tuple[np.ndarray, np.ndarray]] = None
    volume: float = 0.0
    error: str = ""


def color(i: int) -> Tuple[int, int, int]:
    return COLORS[i % len(COLORS)]


def _volume(V: np.ndarray, F: np.ndarray) -> float:
    a, b, c = V[F[:, 0]].astype(float), V[F[:, 1]].astype(float), V[F[:, 2]].astype(float)
    return abs(float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum()) / 6.0)


def _references(expr: str) -> Tuple[List[int], List[int]]:
    """The surfaces and the cells (#n) an expression names."""
    surfs, cells = [], []
    for t in _TOKEN.findall(expr):
        if t.startswith("#") and len(t) > 1:
            cells.append(abs(int(t[1:])))
        elif re.fullmatch(r"[+-]?\d+", t):
            surfs.append(abs(int(t)))
    return surfs, cells


def shapes(text: str, regions: List[str], resolution: int = RESOLUTION) -> List[Shape]:
    """Each region's shape over the deck (see the module's doc); a region that can't be
    read gets its error instead."""
    key0 = hashlib.sha1((text or "").encode()).hexdigest()
    out: List[Optional[Shape]] = []
    todo = []
    for r in regions:
        k = (key0, " ".join(r.split()).lower(), resolution)
        if k in _CACHE:
            _CACHE.move_to_end(k)
            out.append(_CACHE[k])
        else:
            out.append(None)
            todo.append((len(out) - 1, r, k))
    if not todo:
        return out                                   # type: ignore[return-value]
    from ..siblings import ensure_path
    ensure_path()
    from mcnpcsg import MCNPModel
    from mcnpcsg.evaluate import PointEval
    from mcnpviz.csg import _make_grid3d, _mesh_for
    try:
        model = MCNPModel.from_string((text or "") + "\n")
        bounds = model.guess_bounds(pad=0.02)
    except Exception as e:                           # noqa: BLE001 - the deck itself
        for i, r, _k in todo:
            out[i] = Shape(r, error=f"the deck can't be read: {e}")
        return out                                   # type: ignore[return-value]
    grid = _make_grid3d(model, bounds, resolution)
    X, Y, Z = grid.flat()
    ev = PointEval(model, X, Y, Z, mode="field", spacing=grid.spacing, limit=grid.limit,
                   grid=(grid.shape, grid.spacing))
    sid = max(model.surfaces, default=0) + 1000
    cid = max(model.cells, default=0) + 1000
    for i, r, k in todo:
        out[i] = s = _one(model, ev, grid, _mesh_for, r, sid + i, cid + i)
        _CACHE[k] = s
        while len(_CACHE) > 64:
            _CACHE.popitem(last=False)
    return out                                       # type: ignore[return-value]


def _one(model, ev, grid, mesh_for, r: str, sid: int, cid: int) -> Shape:
    words = r.split()
    if not words:
        return Shape(r, error="empty")
    if words[0].lower() in MACROBODIES:
        model._parse_surface(0, f"{sid} {r}")
        s = model.surfaces[sid]
        if s.error:
            return Shape(r, error=s.error)
        expr = f"-{sid}"
    else:
        expr = r
        surfs, cells = _references(expr)
        missing = [f"surface {n}" for n in surfs if n not in model.surfaces] + \
                  [f"cell {n}" for n in cells if n not in model.cells]
        if missing:
            return Shape(r, error="the deck has no " + ", ".join(missing))
        bad = [n for n in surfs if model.surfaces[n].error]
        if bad:
            return Shape(r, error=f"surface {bad[0]}: {model.surfaces[bad[0]].error}")
    model._parse_cell(0, f"{cid} 0 {expr}")
    cell = model.cells.pop(cid)                      # (evaluated, not part of the deck)
    if cell.error:
        return Shape(r, error=cell.error.split(": ", 1)[-1])
    try:
        phi = ev.cell_region(cell)
        m = mesh_for(grid, phi, None)
    except Exception as e:                           # noqa: BLE001 - said in its row
        return Shape(r, error=str(e))
    if m is None:
        h = max(grid.spacing)
        return Shape(r, error=f"nothing of it on the plotter's grid: outside the deck's "
                              f"bounds, or thinner than about {h:.2g} cm")
    return Shape(r, mesh=m, volume=_volume(*m))
