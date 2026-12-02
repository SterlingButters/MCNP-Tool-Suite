#!/usr/bin/env python3
"""
mcnpviz.csg -- MCNP CSG geometry drawn with Plotly: 2-D slices (``plot_slice``,
``plot_slices``: like the MCNP geometry plotter, with overlaps and gaps shown) and 3-D
meshes (``plot_3d``, ``cell_mesh``); and the command line. The vtk.js 3-D view built on
it is ``mcnpviz.csgview``.

The deck parser and the point evaluator (cells, surfaces, transformations, repeated
structures, where a point is) are the numpy-only package ``mcnpcsg``; its API is
re-exported here (``MCNPModel``, ``locate``, ``slice_cells``, ``Classifier`` …), and
what it supports is listed in its docstring.

>>> from mcnpviz.csg import MCNPModel, plot_slice, plot_slices, plot_3d
>>> model = MCNPModel.from_file("deck.i")
>>> plot_slice(model, plane="xy", at=0.0).show()
>>> plot_slices(model, at=(0, 0, 0)).show()           # xy | xz | yz
>>> plot_3d(model, clip=("y", 0.0)).show()            # cut-away view
>>> print(locate(model, 1.26, 0.0, 10.0))             # cell path at a point

or from the command line::

    python -m mcnpviz.csg deck.i --plane xz --at 0 --res 900 -o xz.html
    python -m mcnpviz.csg deck.i --3d --clip y 0 -o deck3d.html
    python -m mcnpviz.csg deck.i --locate 1.26 0 10

Dependencies: mcnpcsg (numpy), plotly (plots), scikit-image (3-D meshes only).
"""
from __future__ import annotations

import argparse
import math
import sys
import warnings
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np
from mcnpcsg import (GAP, OVERLAP, Cell, Classifier, FillSpec, Location, MCNPModel,
                     MCNPParseError, PointEval, SliceData, Surface, Transform, Unsupported,
                     ast_refs, build_surface, describe_path, facet_error, locate, parse_floats,
                     rodrigues, slice_cells, split_input)
from mcnpcsg.evaluate import MAX_DEPTH

__version__ = "0.3.0"
__all__ = [   # the plots, and mcnpcsg's API
    "plot_slice", "plot_slices", "plot_3d", "cell_mesh", "main",
    "MCNPModel", "MCNPParseError", "Unsupported", "Cell", "FillSpec", "Surface", "Transform",
    "PointEval", "Classifier", "Location", "SliceData", "locate", "slice_cells", "describe_path",
    "ast_refs", "build_surface", "facet_error", "rodrigues", "parse_floats", "split_input",
    "GAP", "OVERLAP",
]
_AX = "xyz"


# --------------------------------------------------------------------------
# colours (reference palette from the data-viz skill, validated light + dark)
# --------------------------------------------------------------------------
_CAT = {
    "light": ["#2a78d6", "#eb6834", "#1baf7a", "#eda100",
              "#e87ba4", "#008300", "#6250d6", "#e34948"],
    "dark":  ["#3987e5", "#d95926", "#199e70", "#c98500",
              "#d55181", "#008300", "#9085e9", "#e66767"],
}


_THEME = {
    "light": dict(surface="#fcfcfb", ink="#0b0b0b", ink2="#52514e",
                  muted="#898781", grid="#e1e0d9", void="#e1e0d9",
                  gap="#0b0b0b", overlap="#d03b3b", other="#898781",
                  outline="rgba(11,11,11,0.55)"),
    "dark":  dict(surface="#1a1a19", ink="#f0efec", ink2="#c3c2b7",
                  muted="#898781", grid="#2c2c2a", void="#383835",
                  gap="#f0efec", overlap="#d03b3b", other="#898781",
                  outline="rgba(240,239,236,0.55)"),
}


_FONT = "system-ui, -apple-system, 'Segoe UI', sans-serif"


# ==========================================================================
# 7. plotting helpers (plotly is imported lazily)
# ==========================================================================
def _go():
    try:
        import plotly.graph_objects as go
    except ImportError as e:                                   # pragma: no cover
        raise ImportError("plotting needs plotly:  pip install plotly") from e
    return go


class _ColorMap:
    """Colour / label / legend order for a cell id (or the OVERLAP / GAP sentinels).

    Material colours follow the *model's* sorted material list, so a material
    keeps its colour whatever the view shows.  Past 8 materials the remainder
    share one neutral colour (hover and legend still name them); pass
    ``colors={material: "#rrggbb"}`` to override any of them.
    """

    def __init__(self, model: MCNPModel, color_by: str, colors, theme: str):
        if color_by not in ("material", "cell", "universe"):
            raise ValueError("color_by must be 'material', 'cell' or 'universe'")
        if theme not in _THEME:
            raise ValueError("theme must be 'light' or 'dark'")
        self.model, self.color_by, self.th = model, color_by, _THEME[theme]
        self.user = dict(colors or {})
        pal = _CAT[theme]
        if color_by == "material":
            mats = sorted({c.mat for c in model.cells.values() if c.mat > 0})
            self._col = {m: (pal[i] if i < len(pal) else self.th["other"]) for i, m in enumerate(mats)}
        elif color_by == "universe":
            us = sorted({c.universe for c in model.cells.values()})
            self._col = {u: (pal[i] if i < len(pal) else self.th["other"]) for i, u in enumerate(us)}
        else:
            self._col = {cid: pal[i % len(pal)] for i, cid in enumerate(model.cells)}

    def info(self, v: int):
        """(sort key, legend label, colour)"""
        th = self.th
        if v == OVERLAP:
            return (2, 0), "overlap (hover: cell -1)", th["overlap"]
        if v == GAP:
            return (2, 1), "no cell (hover: cell -2)", th["gap"]
        cell = self.model.cells[v]
        if self.color_by == "material":
            m = cell.mat
            col = self.user.get(m) or (th["void"] if m == 0 else self._col[m])
            return (0, m), ("void" if m == 0 else f"mat {m}"), col
        if self.color_by == "universe":
            u = cell.universe
            return (0, u), f"universe {u}", self.user.get(u) or self._col[u]
        return (0, v), f"cell {v}", self.user.get(v) or self._col[v]


def _banded_colorscale(values: np.ndarray, colors: Sequence[str]):
    """Piecewise-constant colorscale: z equal to values[i] gets colors[i].

    z is the cell id itself so hover can show it without custom data.
    """
    vmin, vmax = float(values[0]) - 0.5, float(values[-1]) + 0.5
    edges = [vmin] + [(float(a) + float(b)) / 2 for a, b in zip(values[:-1], values[1:])] + [vmax]
    norm = [(e - vmin) / (vmax - vmin) for e in edges]
    norm[0], norm[-1] = 0.0, 1.0
    scale = []
    for i, c in enumerate(colors):
        scale += [[norm[i], c], [norm[i + 1], c]]
    return scale, vmin, vmax


def _hidden_mask(model, sd: SliceData, hide_zero_importance, hide_cells, only_cells) -> np.ndarray:
    """Pixels to hide.  A pixel is hidden when any cell on its path is hidden
    (so hiding a container hides its contents), or, with ``only_cells``, when no
    cell on its path is listed.  Top-level gaps and overlaps always stay visible."""
    hide = set(hide_cells or ())
    if hide_zero_importance:
        hide |= {c.id for c in model.cells.values() if c.dead}
    only = None if only_cells is None else set(only_cells)
    flags = np.zeros(len(sd.paths) + 1, bool)          # last slot: instance -1
    for i, path in enumerate(sd.paths):
        ids = {cid for cid, _ in path}
        flags[i] = bool(ids & hide) or (only is not None and not ids & only)
    return flags[sd.instance]


def _instance_labels(model, paths: List[tuple]) -> np.ndarray:
    """Short hover line per instance in MCNP's repeated-structure chain notation,
    innermost first: ``u=1, in 10[3,-5,0] < 20[1,0,0]`` (lattice cell[i,j,k]), or
    ``u=1, in 100`` for a plain FILL.  Kept short and ASCII on purpose: it is
    stored once per pixel in the figure."""
    out = []
    for path in paths:
        if len(path) < 2:
            out.append("")
            continue
        leaf = model.cells.get(path[-1][0])
        lat = [f"{cid}[{ijk[0]},{ijk[1]},{ijk[2]}]" for cid, ijk in reversed(path)
               if ijk is not None]
        where = " < ".join(lat) if lat else str(path[0][0])
        out.append(f"<br>u={leaf.universe if leaf is not None else '?'}, in {where}")
    out.append("")                                       # instance -1
    return np.array(out, dtype=object)


def _warn_skipped(skipped: Dict[int, str]) -> None:
    if skipped:
        ids = sorted(skipped)
        warnings.warn(f"{len(ids)} cell(s) could not be evaluated and are not drawn: "
                      f"{ids[:10]}{'...' if len(ids) > 10 else ''} (first reason: "
                      f"{skipped[ids[0]]})", stacklevel=3)


def _axis_kw(th, title: str) -> dict:
    return dict(title=dict(text=title, font=dict(color=th["ink2"])),
                tickfont=dict(color=th["muted"]), linecolor=th["grid"],
                ticks="outside", tickcolor=th["grid"], showgrid=False, zeroline=False)


_HOVER_BUDGET = 16e6         # bytes of per-pixel hover text per figure for hover_path="auto"


def _slice_traces(go, model, sd: SliceData, cmap: _ColorMap, outline: bool,
                  hidden: np.ndarray, theme: str, max_legend: int, hover_path="auto",
                  budget: Optional[float] = None):
    th = _THEME[theme]
    z = sd.cell_id.astype(np.float32)          # float for NaN (hidden); cell ids are exact in f32
    z[hidden] = np.nan
    vals = np.unique(z[~np.isnan(z)])
    traces, legend = [], []
    if vals.size == 0:
        return traces, legend
    infos = [cmap.info(int(v)) for v in vals]
    scale, zmin, zmax = _banded_colorscale(vals, [i[2] for i in infos])
    extra = {}
    template = "%{x:.4g}, %{y:.4g}<br>cell %{z:.0f}<extra></extra>"
    if hover_path and model.has_universes:
        table = _instance_labels(model, sd.paths)
        budget = _HOVER_BUDGET if budget is None else budget
        size = float(np.array([len(s) + 3 for s in table])[sd.instance].sum())   # JSON bytes
        if hover_path == "auto" and size > budget:
            warnings.warn(f"hover path text left out: it would add {size / 1e6:.0f} MB to the "
                          "figure (pass hover_path=True to keep it, or lower the resolution)",
                          stacklevel=4)
        else:
            extra["customdata"] = table[sd.instance]
            template = "%{x:.4g}, %{y:.4g}<br>cell %{z:.0f}%{customdata}<extra></extra>"
    traces.append(go.Heatmap(
        x=sd.u, y=sd.v, z=z, colorscale=scale, zmin=zmin, zmax=zmax,
        showscale=False, zsmooth=False, hoverongaps=False, name="",
        hovertemplate=template, **extra))
    if outline:
        # boundaries between cell instances: shows cell edges and lattice element edges
        a = np.where(hidden, -3, sd.cell_id)
        b = np.where(hidden, -3, sd.instance)
        edge = np.zeros(a.shape, bool)
        edge[:, :-1] |= (a[:, :-1] != a[:, 1:]) | (b[:, :-1] != b[:, 1:])
        edge[:-1, :] |= (a[:-1, :] != a[1:, :]) | (b[:-1, :] != b[1:, :])
        traces.append(go.Heatmap(                # 0/1 mask, 0 drawn transparent (1 byte per pixel)
            x=sd.u, y=sd.v, z=edge.astype(np.uint8), zmin=0, zmax=1,
            colorscale=[[0, "rgba(0,0,0,0)"], [0.5, "rgba(0,0,0,0)"],
                        [0.5, th["outline"]], [1, th["outline"]]],
            showscale=False, hoverinfo="skip", zsmooth=False))
    entries: "OrderedDict[str, tuple]" = OrderedDict()
    for sk, label, col in sorted(infos, key=lambda t: t[0]):
        entries.setdefault(label, (sk, col))
    if len(entries) <= max_legend:
        for label, (_, col) in entries.items():
            legend.append(go.Scatter(
                x=[None], y=[None], mode="markers", name=label, legendgroup=label,
                marker=dict(size=11, symbol="square", color=col),
                hoverinfo="skip", showlegend=True))
    return traces, legend


def _default_slice_title(model: MCNPModel, sd: SliceData) -> str:
    where = f"{sd.normal_name} = {sd.at:g}"
    return f"{model.title or 'MCNP geometry'}  |  {sd.plane.upper()} slice at {where}"


def plot_slice(model: MCNPModel, plane="xy", at: float = 0.0, bounds=None,
               resolution=700, *, origin=None, color_by: str = "material",
               colors: Optional[dict] = None, outline: bool = True,
               hide_zero_importance: bool = True, hide_cells: Iterable[int] = (),
               only_cells: Optional[Iterable[int]] = None, legend: bool = True,
               max_legend: int = 40, hover_path="auto", theme: str = "light",
               title: Optional[str] = None, width: Optional[int] = None,
               height: Optional[int] = None):
    """2-D slice through the geometry as a Plotly figure (see ``slice_cells``).

    Colour is per material (default), per cell, or per universe
    (``color_by="universe"``) of the innermost cell.  Void cells are light grey,
    overlaps red and undefined points black; hover shows the cell number
    (-1 = overlap, -2 = no cell) and, for decks with universes, the universe of
    that cell and every lattice element on its path, innermost first, in MCNP's
    chain notation, e.g. ``u=1, in 10[3,5,0] < 20[1,0,0]``.
    That line is stored per pixel (25-45 bytes each), so with the default
    ``hover_path="auto"`` it is kept only while it adds under ~16 MB to the figure
    (a warning says when it is left out); ``True`` always keeps it, ``False``
    never does.  Outlines follow cell instances, so
    lattice element boundaries show.  ``hide_cells`` / ``only_cells`` act on
    containers too: hiding a filled cell hides its contents.
    Zero-importance cells are hidden by default.
    """
    go = _go()
    sd = slice_cells(model, plane, at, bounds, resolution, origin)
    _warn_skipped(sd.skipped)
    cmap = _ColorMap(model, color_by, colors, theme)
    hidden = _hidden_mask(model, sd, hide_zero_importance, hide_cells, only_cells)
    traces, leg = _slice_traces(go, model, sd, cmap, outline, hidden, theme, max_legend,
                                hover_path)
    th = _THEME[theme]
    fig = go.Figure(data=traces + (leg if legend else []))
    fig.update_layout(
        title=dict(text=title or _default_slice_title(model, sd), x=0.02,
                   font=dict(color=th["ink"], size=15)),
        paper_bgcolor=th["surface"], plot_bgcolor=th["surface"],
        font=dict(family=_FONT, color=th["ink2"]),
        margin=dict(l=60, r=20, t=60, b=50),
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(color=th["ink2"])),
        width=width, height=height)
    fig.update_xaxes(range=[float(sd.u[0]), float(sd.u[-1])], constrain="domain",
                     **_axis_kw(th, f"{sd.labels[0]} (cm)"))
    fig.update_yaxes(range=[float(sd.v[0]), float(sd.v[-1])], scaleanchor="x", scaleratio=1,
                     **_axis_kw(th, f"{sd.labels[1]} (cm)"))
    return fig


def plot_slices(model: MCNPModel, at=(0.0, 0.0, 0.0), bounds=None, resolution=500,
                planes: Sequence[str] = ("xy", "xz", "yz"), *, color_by: str = "material",
                colors: Optional[dict] = None, outline: bool = True,
                hide_zero_importance: bool = True, hide_cells: Iterable[int] = (),
                only_cells: Optional[Iterable[int]] = None, theme: str = "light",
                title: Optional[str] = None, width: Optional[int] = None,
                height: Optional[int] = None, max_legend: int = 40, hover_path="auto"):
    """Side-by-side orthogonal slices.  ``at`` is the point (x, y, z) they pass through.
    Options as for ``plot_slice``."""
    go = _go()
    from plotly.subplots import make_subplots
    if bounds is None:
        bounds = model.guess_bounds()
    if len(bounds) != 6:
        raise ValueError("plot_slices needs a 3-D bounds box (xmin, xmax, ymin, ymax, zmin, zmax)")
    cmap = _ColorMap(model, color_by, colors, theme)
    th = _THEME[theme]
    fig = make_subplots(rows=1, cols=len(planes), horizontal_spacing=0.06,
                        subplot_titles=[p.upper() for p in planes])
    seen: Set[str] = set()
    skipped: Dict[int, str] = {}
    for k, p in enumerate(planes, start=1):
        third = next(c for c in _AX if c not in p.lower())
        sd = slice_cells(model, p, at[_AX.index(third)], bounds, resolution)
        skipped.update(sd.skipped)
        hidden = _hidden_mask(model, sd, hide_zero_importance, hide_cells, only_cells)
        traces, leg = _slice_traces(go, model, sd, cmap, outline, hidden, theme, max_legend,
                                    hover_path, _HOVER_BUDGET / len(planes))   # shared budget
        for t in traces:
            fig.add_trace(t, row=1, col=k)
        for t in leg:
            if t.name not in seen:
                seen.add(t.name)
                fig.add_trace(t, row=1, col=k)
        suffix = "" if k == 1 else str(k)
        fig.update_xaxes(range=[float(sd.u[0]), float(sd.u[-1])], constrain="domain",
                         row=1, col=k, **_axis_kw(th, f"{sd.labels[0]} (cm)"))
        fig.update_yaxes(range=[float(sd.v[0]), float(sd.v[-1])], scaleanchor=f"x{suffix}",
                         scaleratio=1, row=1, col=k, **_axis_kw(th, f"{sd.labels[1]} (cm)"))
    _warn_skipped(skipped)
    fig.update_layout(
        title=dict(text=title or f"{model.title or 'MCNP geometry'}  |  slices through "
                                 f"({at[0]:g}, {at[1]:g}, {at[2]:g})",
                   x=0.02, font=dict(color=th["ink"], size=15)),
        paper_bgcolor=th["surface"], plot_bgcolor=th["surface"],
        font=dict(family=_FONT, color=th["ink2"]),
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(color=th["ink2"])),
        width=width, height=height)
    fig.update_annotations(font=dict(color=th["ink2"], size=13))
    return fig


# ==========================================================================
# 8. 3-D meshes
# ==========================================================================
@dataclass(eq=False)
class _Grid3D:
    xs: np.ndarray
    ys: np.ndarray
    zs: np.ndarray
    spacing: Tuple[float, float, float]
    limit: float

    @property
    def coords(self):
        return (self.xs[:, None, None], self.ys[None, :, None], self.zs[None, None, :])

    @property
    def shape(self) -> Tuple[int, int, int]:
        return (self.xs.size, self.ys.size, self.zs.size)

    @property
    def size(self) -> int:
        return self.xs.size * self.ys.size * self.zs.size

    def flat(self):
        X, Y, Z = np.meshgrid(self.xs, self.ys, self.zs, indexing="ij")
        return X.ravel(), Y.ravel(), Z.ravel()


def _make_grid3d(model: MCNPModel, bounds, resolution: int, cache_mb: float = 256.0) -> _Grid3D:
    b = [float(x) for x in (model.guess_bounds() if bounds is None else bounds)]
    if len(b) != 6:
        raise ValueError("bounds must be (xmin, xmax, ymin, ymax, zmin, zmax)")
    spans = (b[1] - b[0], b[3] - b[2], b[5] - b[4])
    if min(spans) <= 0:
        raise ValueError("bounds must have xmax > xmin, ymax > ymin, zmax > zmin")
    h = max(spans) / (max(int(resolution), 4) - 1)
    n = [max(3, int(round(s / h)) + 1) for s in spans]
    xs, ys, zs = (np.linspace(b[2 * i], b[2 * i + 1], n[i]) for i in range(3))
    spacing = tuple(s / (k - 1) for s, k in zip(spans, n))
    limit = 2.0 * math.sqrt(sum(s * s for s in spans))
    return _Grid3D(xs, ys, zs, spacing, limit)


class _FieldWalker:
    """Distance fields on a 3-D grid for every innermost cell (or material),
    following FILLs, lattices and transformations.

    Each field is negative inside and is the union (min) over all instances of
    that cell, clipped (max) by every enclosing container, so one marching-cubes
    mesh covers every copy of a repeated cell.  Where a lattice element lacks a
    cell that its neighbour has, the field is set to the (positive) distance to
    the element boundary, so the surface lands on the shared face.

    ``key``        "cell" (default) or "material": what one field / mesh stands for.
    ``explicit``   only draw cells listed here, or anything inside them.
    ``hide``       cells skipped together with their contents.
    ``want_regions`` cells whose own region (container shape) to record.
    """

    def __init__(self, model: MCNPModel, grid: _Grid3D, *, key: str = "cell",
                 normalize: bool = True, cache_mb: float = 256.0, hide=(),
                 hide_dead: bool = True, explicit=None, want_regions=()):
        self.model, self.grid = model, grid
        self.n = grid.size
        self.voxel = float(max(grid.spacing))
        self.band = 2.0 * self.voxel
        self.step = 0.25 * float(min(grid.spacing))
        self.limit = float(grid.limit)
        self.normalize, self.cache_mb = normalize, cache_mb
        self.hide, self.hide_dead = set(hide or ()), hide_dead
        self.explicit = None if explicit is None else set(explicit)
        self.want_regions = set(want_regions or ())
        self.key = (lambda c: c.id) if key == "cell" else (lambda c: c.mat)
        # with an explicit selection, skip every branch that cannot lead to it
        self.needed = None
        if self.explicit is not None:
            self.needed = model._cells_leading_to(self.explicit | self.want_regions)
        self.fields: Dict[int, np.ndarray] = {}
        self.members: Dict[int, List[int]] = {}       # field key -> cell ids in it
        self.regions: Dict[int, np.ndarray] = {}
        self.skipped: Dict[int, str] = {}

    def run(self) -> "_FieldWalker":
        X, Y, Z = self.grid.flat()
        self._universe(0, X, Y, Z, np.arange(self.n), None, 0, self.explicit is None)
        return self

    def _acc(self, store: Dict[int, np.ndarray], key: int, idx: np.ndarray, values) -> None:
        arr = store.get(key)
        if arr is None:
            arr = np.full(self.n, self.limit, np.float32)
            store[key] = arr
        arr[idx] = np.minimum(arr[idx], np.asarray(values, np.float32))

    def _leaf(self, cell: Cell, idx: np.ndarray, values) -> int:
        k = self.key(cell)
        self._acc(self.fields, k, idx, values)
        mem = self.members.setdefault(k, [])
        if cell.id not in mem:
            mem.append(cell.id)
        return k

    def _universe(self, u, X, Y, Z, idx, clip, depth, selected) -> Set[int]:
        if depth > MAX_DEPTH:
            raise RuntimeError("universe nesting deeper than 64 levels")
        written: Set[int] = set()
        on_grid = (self.grid.shape, self.grid.spacing) if depth == 0 else None
        ev = PointEval(self.model, X, Y, Z, "field", limit=self.limit, cache_mb=self.cache_mb,
                        step=self.step, normalize=self.normalize, grid=on_grid)
        for cell in self.model.universes.get(u, []):
            if not selected and self.needed is not None and cell.id not in self.needed:
                continue
            listed = self.explicit is not None and cell.id in self.explicit
            if cell.id in self.hide or (self.hide_dead and cell.dead and not listed):
                continue
            if cell.error:
                self.skipped.setdefault(cell.id, f"cell {cell.id}: {cell.error}")
                continue
            sel = selected or listed
            if cell.lattice is not None:
                phi = np.full(idx.size, -self.limit, np.float32)
            else:
                try:
                    phi = np.asarray(ev.cell_region(cell), np.float32).ravel()
                except Unsupported as e:
                    self.skipped.setdefault(cell.id, str(e))
                    continue
            if clip is not None:
                phi = np.maximum(phi, clip)
            if cell.id in self.want_regions:
                self._acc(self.regions, cell.id, idx, phi)
            if not cell.is_filled:
                if sel:
                    written.add(self._leaf(cell, idx, phi))
                continue
            near = phi < self.band
            if not near.any():
                continue
            x, y, z = X[near], Y[near], Z[near]
            if cell.trcl is not None:                    # contents move with the cell
                x, y, z = cell.trcl.apply(x, y, z)
            if cell.lattice is not None:
                written |= self._lattice(cell, x, y, z, idx[near], phi[near], depth, sel)
            else:
                v, T = cell.fill_spec.entries[0]
                if T is not None:
                    x, y, z = T.apply(x, y, z)
                written |= self._universe(v, x, y, z, idx[near], phi[near], depth + 1, sel)
        return written

    def _lattice(self, cell, x, y, z, idx, clip, depth, selected) -> Set[int]:
        lat, spec = cell.lattice, cell.fill_spec
        i, j, k, lx, ly, lz, ok = lat.locate(x, y, z)
        e = np.where(ok, spec.index(i, j, k), -1)
        # distance to the boundary of each point's own element, floored so it never
        # reaches zero (grid points that sit exactly on a face must not read as "on
        # the surface", or neighbouring elements would grow seams)
        to_face = np.maximum(-lat.element_field(lx, ly, lz), 0.05 * self.voxel).astype(np.float32)
        # inside an element, every field is also clipped by that element's faces, so a
        # cell that stops at the face (neighbour lacks it) gets its surface right there
        elem = np.maximum(clip, -to_face)
        groups: "OrderedDict[tuple, tuple]" = OrderedDict()
        for ent in np.unique(e[e >= 0]).tolist():
            v, T = spec.entries[ent]
            groups.setdefault((v, 0 if T is None else id(T)), (v, T, []))[2].append(ent)
        parts: List[Tuple[np.ndarray, Set[int]]] = []
        written: Set[int] = set()
        for v, T, ents in groups.values():
            sel = np.isin(e, ents)
            got: Set[int] = set()
            if v == 0 or v == cell.universe:             # the lattice cell's own material
                if selected:
                    got.add(self._leaf(cell, idx[sel], elem[sel]))
            elif v in self.model.universes:
                px, py, pz = lx[sel], ly[sel], lz[sel]
                if T is not None:
                    px, py, pz = T.apply(px, py, pz)
                got = self._universe(v, px, py, pz, idx[sel], elem[sel], depth + 1, selected)
            parts.append((sel, got))
            written |= got
        for key in written:                              # absent in an element: positive up to its face
            absent = np.ones(idx.size, bool)
            for sel, got in parts:
                if key in got:
                    absent &= ~sel
            if absent.any():
                self._acc(self.fields, key, idx[absent], np.maximum(clip[absent], to_face[absent]))
        return written


def _parse_clip(clip):
    if clip is None:
        return None
    axis, value, *rest = clip
    keep = rest[0] if rest else "below"
    if str(axis).lower() not in _AX or keep not in ("below", "above"):
        raise ValueError("clip must be (axis, value) or (axis, value, 'below'|'above')")
    return _AX.index(str(axis).lower()), float(value), keep


def _mesh_for(grid: _Grid3D, phi, clip) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """Marching cubes on a field (flat or grid-shaped), closed at the window edge."""
    try:
        from skimage.measure import marching_cubes
    except ImportError as e:                                   # pragma: no cover
        raise ImportError("3-D meshes need scikit-image:  pip install scikit-image") from e
    phi = np.asarray(phi, np.float32).reshape(grid.shape)
    if clip is not None:
        ax, val, keep = clip
        c = grid.coords[ax]
        phi = np.maximum(phi, (c - val) if keep == "below" else (val - c)).astype(np.float32)
    if not (phi < 0).any():
        return None                                   # cell is outside the window
    padded = np.pad(np.asarray(phi, dtype=np.float32), 1, mode="constant",
                    constant_values=np.float32(grid.limit))
    try:
        verts, faces, _, _ = marching_cubes(padded, level=0.0, spacing=grid.spacing)
    except ValueError:
        return None
    origin = np.array([grid.xs[0], grid.ys[0], grid.zs[0]]) - np.array(grid.spacing)
    # float32 / int32 halve what the figure stores; float32 is ample at voxel resolution
    return (verts + origin).astype(np.float32), faces.astype(np.int32)


def cell_mesh(model: MCNPModel, cell_id: int, bounds=None, resolution: int = 80, clip=None,
              *, normalize: bool = True):
    """Triangle mesh ``(vertices (N,3), faces (M,3))`` of the region one cell
    occupies (every instance of it, in real-world coordinates), or None if the
    cell does not reach into the window.  Surfaces are closed at the window edge.
    For a filled cell this is the container shape, not its contents.
    """
    if cell_id not in model.cells:
        raise ValueError(f"no cell {cell_id}")
    grid = _make_grid3d(model, bounds, resolution)
    w = _FieldWalker(model, grid, normalize=normalize, hide_dead=False, explicit=set(),
                     want_regions={cell_id}).run()
    if cell_id in w.skipped:
        raise ValueError(w.skipped[cell_id])
    phi = w.regions.get(cell_id)
    return None if phi is None else _mesh_for(grid, phi, _parse_clip(clip))


def plot_3d(model: MCNPModel, bounds=None, resolution: int = 80, *,
            cells: Optional[Iterable[int]] = None, color_by: str = "material",
            colors: Optional[dict] = None, show_void: bool = False,
            hide_zero_importance: bool = True, hide_cells: Iterable[int] = (),
            opacity: float = 1.0, clip=None, legend: bool = True,
            mesh_by: str = "cell", theme: str = "light", title: Optional[str] = None,
            width: Optional[int] = None, height: Optional[int] = None,
            cache_mb: float = 256.0):
    """3-D view: triangle meshes from marching cubes on the CSG distance field.

    FILLs and lattices are expanded: there is one mesh per innermost cell,
    covering all of its copies (or, with ``mesh_by="material"``, one mesh per
    material, which is lighter for big models).
    ``resolution``  grid points along the longest side of ``bounds``.
    ``clip``        ``(axis, value)`` keeps the part with coordinate <= value;
                    ``(axis, value, 'above')`` keeps >= value.  The cut is closed,
                    so you see the cross-section.
    ``show_void``   void cells are skipped by default (they would hide the inside).
    ``cells``       draw only these cells and whatever they contain (void and
                    zero-importance included).
    ``hide_cells``  cells to leave out, together with their contents.
    """
    go = _go()
    if mesh_by not in ("cell", "material"):
        raise ValueError("mesh_by must be 'cell' or 'material'")
    if mesh_by == "material" and color_by != "material":
        raise ValueError("mesh_by='material' needs color_by='material'")
    grid = _make_grid3d(model, bounds, resolution)
    clipv = _parse_clip(clip)
    cmap = _ColorMap(model, color_by, colors, theme)
    walker = _FieldWalker(model, grid, key=mesh_by, cache_mb=cache_mb, hide=hide_cells,
                          hide_dead=hide_zero_importance,
                          explicit=None if cells is None else set(cells)).run()

    traces, shown = [], set()
    order = list(model.cells)
    keys = sorted(walker.fields, key=(lambda k: k) if mesh_by == "material"
                  else (lambda k: order.index(k)))          # stable legend order
    for key in keys:
        phi = walker.fields[key]
        members = walker.members[key]
        first = model.cells[members[0]]
        if cells is None and not show_void and first.is_void:
            continue
        mesh = _mesh_for(grid, phi, clipv)
        if mesh is None:
            continue
        verts, faces = mesh
        _, label, col = cmap.info(first.id)
        if mesh_by == "cell":
            text = f"cell {first.id} ({label})" + (f", u={first.universe}" if first.universe else "")
        else:
            text = f"{label}: cells " + ", ".join(str(c) for c in members[:12]) + \
                ("..." if len(members) > 12 else "")
        traces.append(go.Mesh3d(
            x=verts[:, 0], y=verts[:, 1], z=verts[:, 2],
            i=faces[:, 0], j=faces[:, 1], k=faces[:, 2],
            color=col, opacity=opacity, name=label, legendgroup=label,
            showlegend=bool(legend and label not in shown),
            hovertext=text, hoverinfo="text", flatshading=False,
            lighting=dict(ambient=0.55, diffuse=0.75, specular=0.15, roughness=0.7)))
        shown.add(label)
    _warn_skipped(walker.skipped)
    if not traces:
        raise ValueError("nothing to draw: no selected cell reaches into the window "
                         "(check bounds, show_void and the importance settings)")
    th = _THEME[theme]
    ax = lambda name: dict(title=dict(text=f"{name} (cm)", font=dict(color=th["ink2"])),
                           backgroundcolor=th["surface"], gridcolor=th["grid"],
                           zerolinecolor=th["grid"], showbackground=True,
                           color=th["muted"])
    fig = go.Figure(data=traces)
    fig.update_layout(
        title=dict(text=title or f"{model.title or 'MCNP geometry'}  |  3-D"
                                 + ("  (cut-away)" if clipv else ""),
                   x=0.02, font=dict(color=th["ink"], size=15)),
        scene=dict(aspectmode="data", xaxis=ax("x"), yaxis=ax("y"), zaxis=ax("z")),
        paper_bgcolor=th["surface"], font=dict(family=_FONT, color=th["ink2"]),
        margin=dict(l=0, r=0, t=50, b=0),
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(color=th["ink2"])),
        width=width, height=height)
    return fig


# ==========================================================================
# 9. command line
# ==========================================================================
def main(argv: Optional[Sequence[str]] = None) -> int:
    """``python -m mcnpviz.csg deck.i``: slices, a 3-D view or a point's cell, from the command
    line."""
    ap = argparse.ArgumentParser(
        prog="mcnpviz.csg", description="Plot MCNP CSG geometry with Plotly.")
    ap.add_argument("input", help="MCNP input deck")
    ap.add_argument("--summary", action="store_true", help="print a model summary and exit")
    ap.add_argument("--3d", dest="three_d", action="store_true", help="3-D mesh view")
    ap.add_argument("--plane", default="xy", help="xy | xz | yz | all   (default xy)")
    ap.add_argument("--at", type=float, nargs="+", default=[0.0],
                    help="plane position (one value), or x y z with --plane all")
    ap.add_argument("--bounds", type=float, nargs="+",
                    help="umin umax vmin vmax (slice) or xmin xmax ymin ymax zmin zmax")
    ap.add_argument("--res", type=int, help="pixels (slice) / grid points (3-D) along the long side")
    ap.add_argument("--color-by", choices=("material", "cell", "universe"), default="material")
    ap.add_argument("--locate", type=float, nargs=3, metavar=("X", "Y", "Z"),
                    help="print which cell (and universe / lattice path) is at a point, and exit")
    ap.add_argument("--mesh-by", choices=("cell", "material"), default="cell",
                    help="3-D: one mesh per cell (default) or per material (lighter)")
    ap.add_argument("--clip", nargs="+", metavar=("AXIS", "VALUE"),
                    help="3-D cut-away: AXIS VALUE [below|above]")
    ap.add_argument("--show-void", action="store_true", help="3-D: also draw void cells")
    ap.add_argument("--hover-path", choices=("auto", "on", "off"), default="auto",
                    help="slice hover line with universe / lattice path (default: auto, size-capped)")
    ap.add_argument("--dark", action="store_true")
    ap.add_argument("-o", "--output", help="output .html (default: <input>_<view>.html)")
    ap.add_argument("--offline", action="store_true", help="embed plotly.js in the html")
    ap.add_argument("--show", action="store_true", help="open the figure in a browser")
    a = ap.parse_args(argv)

    model = MCNPModel.from_file(a.input)
    for w in model.warnings:
        print(f"warning: {w}", file=sys.stderr)
    if a.summary:
        print(model.summary())
        return 0
    if a.locate:
        print(locate(model, *a.locate))
        return 0

    theme = "dark" if a.dark else "light"
    hp = {"auto": "auto", "on": True, "off": False}[a.hover_path]
    bounds = tuple(a.bounds) if a.bounds else None
    stem = Path(a.input).with_suffix("")
    if a.three_d:
        clip = None
        if a.clip:
            clip = (a.clip[0], float(a.clip[1])) + tuple(a.clip[2:3])
        fig = plot_3d(model, bounds=bounds, resolution=a.res or 80, color_by=a.color_by,
                      show_void=a.show_void, clip=clip, mesh_by=a.mesh_by, theme=theme)
        view = "3d"
    elif a.plane.lower() == "all":
        at = (list(a.at) + [0.0, 0.0, 0.0])[:3]
        fig = plot_slices(model, at=at, bounds=bounds, resolution=a.res or 500,
                          color_by=a.color_by, theme=theme, hover_path=hp)
        view = "slices"
    else:
        fig = plot_slice(model, a.plane, a.at[0], bounds, a.res or 700,
                         color_by=a.color_by, theme=theme, hover_path=hp)
        view = a.plane.lower()
    out = a.output or f"{stem}_{view}.html"
    fig.write_html(out, include_plotlyjs=True if a.offline else "cdn")
    print(f"wrote {out}")
    if a.show:
        fig.show()
    return 0


if __name__ == "__main__":
    main()
