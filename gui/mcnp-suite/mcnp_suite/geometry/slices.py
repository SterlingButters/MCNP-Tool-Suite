"""2-D slices of the deck at the plotter's cut planes (mcnpcsg.slice_cells), coloured
by material as the 3-D views colour them. Pixels in two cells (overlaps) and in none
(gaps) stand out, so a slice doubles as a geometry check; zero-importance cells are left
out, as in 3-D.

    SliceView(text)              the deck read for slicing (lo / hi, scene, colours)
    view.figure(planes, hidden)  a Plotly figure: one panel per cut plane in use
    view.zoom_to(relayout)       a panel zoomed or panned: sliced again over what it shows
    view.at(k, u, v)             what is at a point of panel k (the cell, its path)
    frame(n)                     the in-plane axes of a plane with normal n

Plain Python (no Dash).
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from .cad import VOID_COLOR

OVERLAP_COLOR = "#ff2d55"
GAP_COLOR = "#000000"
RESOLUTION = {1: 520, 2: 380, 3: 300}          # pixels along a panel's longer side


def frame(n) -> Tuple[np.ndarray, np.ndarray, Tuple[str, str]]:
    """(u, v, labels): the in-plane axes of a plane with normal ``n``. Planes normal to x,
    y or z use the other two axes (as MCNP's plotter: px → y z, py → x z, pz → x y);
    others get u, v with v as close to z (or, for a nearly horizontal plane, to y) as
    the plane allows, and u × v = n."""
    n = np.asarray(n, float)
    n = n / (np.linalg.norm(n) or 1.0)
    for ax in range(3):
        if abs(abs(n[ax]) - 1.0) < 1e-9:
            a, b = [i for i in range(3) if i != ax]
            return np.eye(3)[a], np.eye(3)[b], ("xyz"[a], "xyz"[b])
    up = np.array([0.0, 0.0, 1.0]) if abs(n[2]) < 0.99 else np.array([0.0, 1.0, 0.0])
    v = up - (up @ n) * n
    v /= np.linalg.norm(v)
    u = np.cross(v, n)
    return u, v, ("u", "v")


def _vec(a) -> str:
    return "(" + ", ".join(f"{x:.3g}" for x in np.where(np.abs(a) < 1e-12, 0.0, a)) + ")"


def equation(n, d) -> str:
    """'z = 3.2 cm', '0.707x + 0.707y = 4 cm'."""
    from mcnpviz.cutbar import equation as eq
    return eq(n, d).replace("≤", "=")


class SliceView:
    """The deck read for 2-D slices: its model, box and material colours (those of the
    3-D views: the materials of the drawn cells in order, mcnpviz's categorical
    palette). Interface shared with the 3-D views: ``scene`` (planes, centre), ``lo`` /
    ``hi``, ``title``, ``warnings``."""

    slices = True
    traced = False
    is_mesh = False

    def __init__(self, text: str, log=None):
        from mcnpviz import csg
        from mcnpviz.colors import categorical
        from mcnpviz.scene import Scene
        say = log or (lambda m: None)
        say("reading the deck")
        self.model = m = csg.MCNPModel.from_string(text)
        if not m.cells:
            raise ValueError("no cells to slice")
        b = m.guess_bounds()
        self.lo, self.hi = np.array(b[0::2], float), np.array(b[1::2], float)
        self.scene = Scene(self.lo, self.hi)
        used = m.used_universes()
        live = [c for c in m.cells.values() if c.universe in used and not c.dead
                and c.fill_spec is None]
        mats = sorted({c.mat for c in live if c.mat})
        self.colors: Dict[int, str] = {k: categorical(i) for i, k in enumerate(mats)}
        self.warnings = [str(w) for w in m.warnings]
        self.cuts: Dict[int, tuple] = {}           # panel -> (SliceData, u, v, origin)
        self.windows: Dict[int, tuple] = {}        # panel -> (normal, (u0, u1, v0, v1))
        self._normals: Dict[int, np.ndarray] = {}
        n = len(live)
        self.title = f"{n} cell{'s' if n != 1 else ''} · sliced at the cut planes"

    # ------------------------------------------------------------------ one plane
    def cut(self, n, d, resolution: int, window=None):
        """The slice through the plane n . x = d over the box (or ``window``, (u0, u1, v0,
        v1) in the plane's coordinates): (SliceData, u, v, labels, origin)."""
        from mcnpcsg.slicing import slice_cells
        n = np.asarray(n, float)
        n = n / (np.linalg.norm(n) or 1.0)
        u, v, labels = frame(n)
        o = n * d               # (u, v ⟂ o: on x / y / z planes they are plain coordinates)
        corners = np.array([[x, y, z] for x in (self.lo[0], self.hi[0])
                            for y in (self.lo[1], self.hi[1]) for z in (self.lo[2], self.hi[2])])
        cu, cv = (corners - o) @ u, (corners - o) @ v
        if window is None:
            window = (float(cu.min()), float(cu.max()), float(cv.min()), float(cv.max()))
        sd = slice_cells(self.model, (u, v), origin=o, bounds=window, resolution=resolution)
        return sd, u, v, labels, o

    # ------------------------------------------------------------------ the figure
    def _color(self, cid: int) -> Tuple[tuple, str, str]:
        """(sort key, legend label, colour) of a pixel value."""
        from mcnpviz.csg import GAP, OVERLAP
        if cid == OVERLAP:
            return (2, 0), "overlap", OVERLAP_COLOR
        if cid == GAP:
            return (2, 1), "no cell", GAP_COLOR
        c = self.model.cells.get(cid)
        m = c.mat if c is not None else 0
        if not m:
            return (1, 0), "void", VOID_COLOR
        return (0, m), self.model.material_label(m), self.colors.get(m, VOID_COLOR)

    def figure(self, planes, hidden: Sequence[int] = (), theme: Optional[dict] = None) -> dict:
        """One panel per cut plane in use (a plane at its slider's far end cuts nothing and
        is left out); ``hidden`` cells (and what fills them) are not drawn."""
        from ..ui import plots
        th = theme or {}
        ink, muted = th.get("ink", plots.INK), th.get("muted", plots.MUTED)
        paper = th.get("paper", plots.PAPER)
        use = [p for p in (planes or []) if (p.get("f") if p.get("f") is not None else 1) < 1]
        self.cuts, self._normals = {}, {}
        if not use:
            return _empty("Move a cut plane's slider into the deck to slice it there.",
                          paper, muted)
        res = RESOLUTION[min(len(use), 3)]
        hide = {int(h) for h in hidden} | {c.id for c in self.model.cells.values() if c.dead}
        panels = []
        for k, p in enumerate(use[:3]):
            n, d, _, _ = self.scene.plane(p["n"], p.get("f"))
            zoom = self.windows.get(k)
            window = zoom[1] if zoom and np.allclose(zoom[0], n) else None
            sd, u, v, labels, o = self.cut(n, d, res, window)
            self.cuts[k] = (sd, u, v, o)
            self._normals[k] = n
            panels.append((p, n, d, sd, u, v, labels))
        values = sorted({int(x) for _p, _n, _d, sd, *_ in panels for x in np.unique(sd.cell_id)})
        infos = {cid: self._color(cid) for cid in values}
        traces, layout = [], {}
        gap = 0.06
        width = (1.0 - gap * (len(panels) - 1)) / len(panels)
        for k, (p, n, d, sd, u, v, labels) in enumerate(panels):
            ax = "" if k == 0 else str(k + 1)
            z = sd.cell_id.astype(np.float32)
            mask = _hidden(sd, hide)
            z[mask] = np.nan
            shown = sorted({int(x) for x in np.unique(sd.cell_id[~mask])})
            if shown:
                scale, zmin, zmax = _banded(shown, [infos[c][2] for c in shown])
                traces.append(dict(
                    type="heatmap", x=_floats(sd.u), y=_floats(sd.v), z=_grid(z),
                    colorscale=scale, zmin=zmin, zmax=zmax, showscale=False,
                    zsmooth=False, hoverongaps=False, name=f"plane {p.get('k', k + 1)}",
                    xaxis=f"x{ax}", yaxis=f"y{ax}",
                    hovertemplate=(f"{labels[0]} %{{x:.4g}}, {labels[1]} %{{y:.4g}}"
                                   "<br>cell %{z:.0f}<extra></extra>")))
                edge = _edges(sd.cell_id, mask)
                if edge.any():
                    traces.append(dict(
                        type="heatmap", x=_floats(sd.u), y=_floats(sd.v),
                        z=edge.astype(np.uint8).tolist(), zmin=0, zmax=1, showscale=False,
                        zsmooth=False, hoverinfo="skip", xaxis=f"x{ax}", yaxis=f"y{ax}",
                        colorscale=[[0, "rgba(0,0,0,0)"], [0.5, "rgba(0,0,0,0)"],
                                    [0.5, "rgba(0,0,0,0.45)"], [1, "rgba(0,0,0,0.45)"]]))
            lo = k * (width + gap)
            title = equation(n, d)
            if labels[0] == "u":
                title += f"   u = {_vec(u)}, v = {_vec(v)}"
            layout[f"xaxis{ax}"] = dict(
                domain=[lo, lo + width], range=[float(sd.u[0]), float(sd.u[-1])],
                constrain="domain", title=dict(text=f"{labels[0]} (cm)", font=dict(color=muted)),
                **_axis(muted))
            layout[f"yaxis{ax}"] = dict(
                range=[float(sd.v[0]), float(sd.v[-1])], scaleanchor=f"x{ax}", scaleratio=1,
                constrain="domain", anchor=f"x{ax}",
                title=dict(text=f"{labels[1]} (cm)", font=dict(color=muted)), **_axis(muted))
            layout.setdefault("annotations", []).append(dict(
                text=f"Plane {p.get('k', k + 1)}:  {title}", x=lo + width / 2, y=1.0,
                xref="paper", yref="paper", yanchor="bottom", showarrow=False,
                font=dict(color=ink, size=12)))
        # the legend: materials, void, and overlaps / gaps when there are any
        seen = {}
        for cid in values:
            sk, label, col = infos[cid]
            if cid in hide:
                continue
            seen.setdefault(label, (sk, col))
        for label, (_sk, col) in sorted(seen.items(), key=lambda t: t[1][0]):
            traces.append(dict(type="scatter", x=[None], y=[None], mode="markers", name=label,
                               marker=dict(size=11, symbol="square", color=col),
                               hoverinfo="skip", showlegend=True))
        layout.update(
            paper_bgcolor=paper, plot_bgcolor=paper,
            uirevision=" ".join(f"{p['n']}" for p in use),    # a new normal: a new view
            margin=dict(l=56, r=8, t=48, b=44), font=dict(plots.FONT, color=muted),
            legend=dict(x=1.0, xanchor="left", y=1.0, yanchor="top",
                        bgcolor="rgba(0,0,0,0)", font=dict(color=ink)),
            hoverlabel=dict(bgcolor=plots.HOVER, font=dict(color=ink)))
        return {"data": traces, "layout": layout}

    def zoom_to(self, relayout: dict) -> bool:
        """Keep the window a panel was zoomed or panned to (Plotly's relayoutData), so the
        next figure slices just that at full resolution; a reset (double click) goes back
        to the whole box. False when the event moved no axis."""
        got: Dict[int, dict] = {}
        for key, val in (relayout or {}).items():
            m = re.match(r"([xy])axis(\d*)\.(range\[(\d)\]|range|autorange)$", key)
            if not m:
                continue
            k = int(m.group(2) or 1) - 1
            box = got.setdefault(k, {})
            if m.group(3) == "autorange":
                box["reset"] = True
            elif m.group(3) == "range":
                box[m.group(1) + "0"], box[m.group(1) + "1"] = float(val[0]), float(val[1])
            else:
                box[m.group(1) + m.group(4)] = float(val)
        changed = False
        for k, box in got.items():
            if box.get("reset"):
                changed |= self.windows.pop(k, None) is not None
                continue
            got_cut = self.cuts.get(k)
            if got_cut is None:
                continue
            sd = got_cut[0]
            old = self.windows.get(k, (None, (float(sd.u[0]), float(sd.u[-1]),
                                              float(sd.v[0]), float(sd.v[-1]))))[1]
            w = (box.get("x0", old[0]), box.get("x1", old[1]),
                 box.get("y0", old[2]), box.get("y1", old[3]))
            w = (min(w[0], w[1]), max(w[0], w[1]), min(w[2], w[3]), max(w[2], w[3]))
            if w[1] > w[0] and w[3] > w[2]:
                self.windows[k] = (self._normals[k], w)
                changed = True
        return changed

    # ------------------------------------------------------------------ read-out
    def at(self, k: int, x: float, y: float) -> str:
        """What panel ``k`` shows at (x, y): the cell, its material and density, and its
        place in the repeated structures ("cell 20 · m1 10.4 g/cm³ · in 30[3,-4,0] < 1")."""
        from mcnpviz.csg import GAP, OVERLAP
        got = self.cuts.get(k)
        if got is None:
            return ""
        sd, u, v, o = got
        iu = int(np.argmin(np.abs(sd.u - x)))
        iv = int(np.argmin(np.abs(sd.v - y)))
        cid = int(sd.cell_id[iv, iu])
        P = o + sd.u[iu] * u + sd.v[iv] * v
        where = "(" + ", ".join(f"{c:.4g}" for c in np.where(np.abs(P) < 1e-12, 0.0, P)) + ")"
        if cid == OVERLAP:
            pairs = ", ".join(f"{a} and {b}" for (a, b) in list(sd.overlaps)[:3])
            return f"{where}: cells overlap here" + (f" ({pairs})" if pairs else "")
        if cid == GAP:
            return f"{where}: in no cell"
        c = self.model.cells.get(cid)
        what = f"cell {cid}"
        if c is not None:
            if c.mat:
                rho = c.density
                what += f" · {self.model.material_label(c.mat)}" + ("" if rho is None else
                                          f" {abs(rho):.4g} " + ("g/cm³" if rho < 0 else "atoms/b·cm"))
            else:
                what += " · void"
        inst = int(sd.instance[iv, iu]) if sd.instance is not None else -1
        path = sd.paths[inst] if inst >= 0 else ()
        chain = [f"{p}[{','.join(str(i) for i in ijk)}]" if ijk is not None else str(p)
                 for p, ijk in reversed(path[:-1])] if len(path) > 1 else []
        return f"{where}: {what}" + (" · in " + " < ".join(chain) if chain else "")


# ---------------------------------------------------------------------- helpers
def _empty(msg: str, paper: str, muted: str) -> dict:
    return {"data": [], "layout": dict(
        paper_bgcolor=paper, plot_bgcolor=paper, xaxis=dict(visible=False),
        yaxis=dict(visible=False), margin=dict(l=0, r=0, t=0, b=0),
        annotations=[dict(text=msg, x=0.5, y=0.5, xref="paper", yref="paper",
                          showarrow=False, font=dict(color=muted, size=13))])}


def _axis(muted: str) -> dict:
    return dict(tickfont=dict(color=muted), showgrid=False, zeroline=False, ticks="outside",
                linecolor=muted, tickcolor=muted)


def _floats(a) -> list:
    return [float(f"{x:.6g}") for x in np.asarray(a, float)]


def _grid(z: np.ndarray) -> list:
    """Rows of cell ids (None where hidden): ints, so the figure stays small."""
    return [[None if np.isnan(x) else int(x) for x in row] for row in z]


def _banded(values: Sequence[int], colors: Sequence[str]):
    """A piecewise-constant colorscale giving z == values[i] colors[i]."""
    if len(values) == 1:
        return [[0, colors[0]], [1, colors[0]]], values[0] - 0.5, values[0] + 0.5
    vmin, vmax = values[0] - 0.5, values[-1] + 0.5
    edges = [vmin] + [(a + b) / 2 for a, b in zip(values[:-1], values[1:])] + [vmax]
    norm = [(e - vmin) / (vmax - vmin) for e in edges]
    norm[0], norm[-1] = 0.0, 1.0
    scale = []
    for i, c in enumerate(colors):
        scale += [[norm[i], c], [norm[i + 1], c]]
    return scale, vmin, vmax


def _hidden(sd, hide: set) -> np.ndarray:
    """Pixels in a hidden cell, or in anything a hidden cell holds."""
    if not hide:
        return np.zeros(sd.cell_id.shape, bool)
    out = np.isin(sd.cell_id, list(hide))
    if sd.instance is not None and sd.paths:
        flags = np.array([any(c in hide for c, _ in p) for p in sd.paths] + [False])
        out |= flags[sd.instance]
    return out


def _edges(cid: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Pixels where the cell changes (outlines between cells)."""
    a = np.where(mask, -3, cid)
    e = np.zeros(a.shape, bool)
    e[:, :-1] |= a[:, :-1] != a[:, 1:]
    e[:-1, :] |= a[:-1, :] != a[1:, :]
    return e & ~mask


def hidden_cells(view, hidden: Sequence[str]) -> List[int]:
    """Cell ids of the 3-D legend's hidden entries ("geo:20" for a traced deck's cell 20;
    "geo:3" for a solid view's third part)."""
    out = []
    parts = getattr(getattr(view, "obj", None), "parts", None)
    for h in hidden or []:
        m = re.match(r"geo:(\d+)$", str(h))
        if not m:
            continue
        k = int(m.group(1))
        if parts is not None and getattr(view, "traced", False) is False:
            if 1 <= k <= len(parts) and parts[k - 1].cell:
                out.append(int(parts[k - 1].cell))
        else:
            out.append(k)
    return out
