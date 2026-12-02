"""
The vtk.js scene every mcnpviz view is drawn in -- inside Dash (dash-vtk) or as one
standalone HTML file.

It is tetforge's MeshView scene (``tetforge.vtkview``) made generic: the same Plotly-like
look (white page, light blue-grey back walls drawn with back-face culling, white grid,
dark blue-grey labels), the same cut plane (unit normal + a fraction of the box along it),
the same camera aim and the same click / double-click legend.  What it adds:

* several *layers* (volume faces, geometry surfaces, outlines, particle tracks), each a
  ``GeometryRepresentation`` holding a ``Mesh``;
* *frames*: a layer's colours can change per frame (time bins) without resending its
  geometry.  The server ships one byte per face per frame plus a 256-colour table; a
  clientside callback (or the standalone page's player) turns bytes into colours;
* an HTML colour bar in Plotly's style, a hover read-out, and a title.

A layer payload (what a view computes; the browser turns it into a vtk.js state with
``STATE_LIB_JS``, in Dash and in the standalone page alike).  Every kind has a ``uid`` that
changes whenever anything but the frame changes.

    kind "polys" | "lines":  {"geometry": {"points": b64 f32, "polys" | "lines": b64 i32},
                              "colors": b64 u8 RGB per cell   -- fixed colours, or
                              "frames": [b64 u8 per cell, ...] + "lut": [256*3]}
    kind "cells":  faces between cells, both sides known (``a`` owner, ``b`` cell beyond or
                   -1) and one byte per *cell* per frame (0-253 colour, 254 grey).  Each
                   frame the browser keeps the faces where coloured meets not-coloured
                   (drawn opaque, in the coloured cell's colour) and where grey meets
                   nothing (drawn see-through grey by the layer {"ref": key, "part": "grey"}).
                   So the grey region is a translucent hull and the coloured cells inside
                   it show through.
    kind "volume": {"image": {dimensions, spacing, origin}, "map_uid", "frames": [b64 u8 per
                   cell], "lut": [256*4 RGBA], "plane": [nx, ny, nz, d] | None}; the grid ->
                   cell map (b64 i32, -1 = none) comes once per mesh (``map``, or a store).
"""
from __future__ import annotations

import base64
import glob
import html as _html
import json
import os
import uuid
from typing import Dict, Optional, Sequence

import numpy as np

from .colors import OUTLINE, rgb01

# Plotly's default ("plotly" template) 3D scene -- identical to tetforge.vtkview.THEME
THEME = {
    "paper": "#ffffff",
    "pane": "#E5ECF6",
    "font": "#2a3f5f",
    "family": '"Open Sans", verdana, arial, sans-serif',
    "edges": "#33415c",
    "legend_bg": "rgba(255,255,255,0.8)",
}


# =============================================================================== payloads
def b64(a) -> dict:
    """A numpy array as a vtk.js typed array (base64), the compact form dash-vtk reads."""
    a = np.ascontiguousarray(a)
    return {"bvals": base64.b64encode(a.tobytes()).decode("ascii"), "dtype": str(a.dtype),
            "shape": list(a.shape)}


def b64_raw(a) -> str:
    """Bytes of an array (as uint8) in base64, for vtk.js."""
    return base64.b64encode(np.ascontiguousarray(a, np.uint8).tobytes()).decode("ascii")


def cell_array(cells: Sequence[np.ndarray]) -> np.ndarray:
    """vtk cell array [n, i0..in-1, n, ...] from per-size blocks: a list of (m, k) arrays."""
    parts = []
    for c in cells:
        c = np.asarray(c, np.int64)
        if c.size == 0:
            continue
        parts.append(np.concatenate([np.full((c.shape[0], 1), c.shape[1]), c], 1).reshape(-1))
    return np.concatenate(parts).astype(np.int32) if parts else np.zeros(0, np.int32)


def compact(points: np.ndarray, blocks: Sequence[np.ndarray]):
    """Drop unused points; returns (points f32, re-indexed blocks)."""
    used = np.zeros(points.shape[0], bool)
    for b in blocks:
        if np.size(b):
            used[np.asarray(b).reshape(-1)] = True
    remap = np.cumsum(used) - 1
    return points[used].astype(np.float32), [remap[np.asarray(b, np.int64)] if np.size(b)
                                             else np.zeros((0, np.shape(b)[1] if np.ndim(b) == 2 else 2),
                                                           np.int64) for b in blocks]


def payload(points, cells: Sequence[np.ndarray], kind: str = "polys", colors=None,
            frames=None, lut=None) -> dict:
    """Layer payload from points and cell blocks; colours either fixed RGB (n_cells, 3)
    or frames of bytes (list of (n_cells,) uint8) with a 256-entry ``lut``."""
    pts, blocks = compact(np.asarray(points, float), cells)
    out = {"geometry": {"points": b64(pts.reshape(-1)), kind: b64(cell_array(blocks))},
           "kind": kind, "uid": uuid.uuid4().hex,
           "n": int(sum(np.shape(b)[0] for b in blocks))}
    if frames is not None:
        out["frames"] = [b64_raw(f) for f in frames]
        out["lut"] = list(lut)
    elif colors is not None:
        out["colors"] = b64_raw(np.asarray(colors, np.uint8).reshape(-1))
    return out


def b64_f32(a) -> str:
    """A float32 array in base64, for the browser."""
    return base64.b64encode(np.ascontiguousarray(a, np.float32).tobytes()).decode("ascii")


def b64_i32(a) -> str:
    """An int32 array in base64, for vtk.js."""
    return base64.b64encode(np.ascontiguousarray(a, np.int32).tobytes()).decode("ascii")


def cells_payload(points, blocks, a, b, frames, lut) -> dict:
    """Two-sided faces (see the module notes): blocks of tris / quads, owner ``a`` and other
    side ``b`` per face (in block order), one byte per cell per frame."""
    pts, blocks = compact(np.asarray(points, float), blocks)
    return {"kind": "cells", "uid": uuid.uuid4().hex,
            "geometry": {"points": b64(pts.reshape(-1))}, "faces": b64_i32(cell_array(blocks)),
            "a": b64_i32(a), "b": b64_i32(b), "frames": [b64_raw(f) for f in frames],
            "lut": list(lut), "n": int(sum(np.shape(x)[0] for x in blocks))}


def volume_payload(dims, origin, spacing, map_uid, frames, lut, plane=None, cell_map=None,
                   planes=None):
    """The vtk.js payload of a volume: its image, colour frames, lookup table and cut planes."""
    p = {"kind": "volume", "uid": uuid.uuid4().hex,
         "image": {"dimensions": [int(v) for v in dims], "origin": [float(v) for v in origin],
                   "spacing": [float(v) for v in spacing]},
         "map_uid": map_uid, "frames": [b64_raw(f) for f in frames], "lut": list(lut),
         "plane": None if plane is None else [float(v) for v in plane],
         "planes": None if planes is None else [[float(v) for v in pl] for pl in planes],
         "n": int(np.prod(dims))}
    if cell_map is not None:
        p["map"] = b64_i32(cell_map)
    return p


def empty_volume_state(at=(0.0, 0.0, 0.0)) -> dict:
    """An empty volume (a tiny transparent image at ``at``)."""
    return {"image": {"dimensions": [2, 2, 2], "spacing": [1e-6] * 3,
                      "origin": [float(v) for v in at]},
            "field": {"name": "rgba", "values": b64(np.zeros(32, np.uint8)),
                      "numberOfComponents": 4, "type": "Uint8Array", "dataRange": [0, 255]}}


def empty_payload(kind="polys", at=(0.0, 0.0, 0.0)) -> dict:
    """Nothing to show.  vtk.js ignores an update without cells (it would keep the old
    picture), so this is one zero-size triangle / line at ``at`` (put it inside the scene
    box, or the camera fit would reach out to it), coloured like the back walls."""
    if kind == "volume":
        return {"kind": "volume", "uid": uuid.uuid4().hex, "empty": empty_volume_state(at),
                "n": 0}
    pts = np.tile(np.asarray(at, np.float32).reshape(1, 3), (3, 1))
    blk = np.array([[0, 1, 2]]) if kind == "polys" else np.array([[0, 1]])
    col = np.array([[int(255 * c) for c in rgb01(THEME["pane"])]], np.uint8)
    return {"geometry": {"points": b64(pts.reshape(-1)), kind: b64(cell_array([blk]))},
            "kind": kind, "uid": uuid.uuid4().hex, "n": 0, "colors": b64_raw(col)}


def cells_select(p: dict, frame: int = 0, part: str = "opaque"):
    """Which faces of a "cells" payload a frame draws -- the Python twin of the browser
    code (``STATE_LIB_JS``), for tests and server-side previews.  Returns (face indices,
    colour byte per face): opaque faces take the colour of their coloured side; grey faces
    are where a grey cell meets nothing."""
    a = np.frombuffer(base64.b64decode(p["a"]), np.int32)
    b = np.frombuffer(base64.b64decode(p["b"]), np.int32)
    f = min(max(int(frame), 0), len(p["frames"]) - 1)
    code = np.frombuffer(base64.b64decode(p["frames"][f]), np.uint8)
    ca = code[a]
    cb = np.where(b >= 0, code[np.maximum(b, 0)], 255)
    col_a, col_b = ca < 254, cb < 254
    if part == "grey":
        sel = ~col_a & ~col_b & ((ca == 254) != (cb == 254))
        return np.flatnonzero(sel), np.full(int(sel.sum()), 254, np.uint8)
    sel = col_a != col_b
    return np.flatnonzero(sel), np.where(col_a, ca, cb)[sel]


def state_from_payload(p: dict, frame: int = 0) -> dict:
    """The dash_vtk.Mesh ``state`` of a payload at one frame (server-side, for export
    previews and tests; in the browser the clientside callback does the same)."""
    if "frames" in p:
        fr = p["frames"][min(max(frame, 0), len(p["frames"]) - 1)]
        idx = np.frombuffer(base64.b64decode(fr), np.uint8)
        lut = np.asarray(p["lut"], np.uint8).reshape(-1, 3)
        rgb = lut[idx]
    else:
        rgb = np.frombuffer(base64.b64decode(p["colors"]), np.uint8)
    return {"mesh": p["geometry"],
            "field": {"name": "colour", "values": b64(np.asarray(rgb, np.uint8).reshape(-1)),
                      "numberOfComponents": 3, "type": "Uint8Array", "location": "CellData",
                      "dataRange": [0, 255]}}


# =============================================================================== scene box
class Scene:
    """Box, back walls, axes, camera and the shared cut plane of one view."""

    def __init__(self, lo, hi, unit="cm", theme=None):
        self.lo, self.hi = np.asarray(lo, float), np.asarray(hi, float)
        span = np.maximum(self.hi - self.lo, 1e-9)
        self.hi = self.lo + span
        self.unit = unit
        self._theme = dict(theme or {})

    @property
    def theme(self):
        """The module's THEME as it is now (a host app may change it while views are
        kept), with this scene's own overrides."""
        return {**THEME, **self._theme}

    @theme.setter
    def theme(self, value):
        self._theme = dict(value or {})

    @property
    def center(self):
        return 0.5 * (self.lo + self.hi)

    def plane(self, normal, fraction):
        """Unit normal n and offset d of the cut plane n . x = d at ``fraction`` of the box
        along n (0 = everything cut away, 1 = nothing cut).  Returns (n, d, dmin, dmax)."""
        n = np.asarray(normal, float)
        ln = np.linalg.norm(n)
        n = n / ln if ln > 0 else np.array([0.0, 0.0, 1.0])
        corners = np.array([[x, y, z] for x in (self.lo[0], self.hi[0])
                            for y in (self.lo[1], self.hi[1]) for z in (self.lo[2], self.hi[2])])
        s = corners @ n
        dmin, dmax = float(s.min()), float(s.max())
        f = float(np.clip(0.0 if fraction is None else fraction, 0.0, 1.0))
        d = dmin + f * (dmax - dmin)
        if f >= 1.0:
            d = dmax + 1e-6 * (dmax - dmin + 1.0)            # keep everything
        return n, d, dmin, dmax

    def planes(self, normal, fraction=None):
        """The cut as a list of (unit n, d): ``normal``/``fraction`` for one plane, or
        ``normal`` a list of up to three planes, each {"n": [nx, ny, nz], "f": fraction}
        or (normal, fraction). Planes at fraction 1 (no cut) are left out; with no cut at
        all the first plane is returned beyond the box, so callers always get one."""
        if fraction is not None or (len(normal) == 3 and not isinstance(normal[0], (dict, list, tuple))):
            spec = [(normal, fraction)]
        else:
            spec = [((p["n"], p.get("f")) if isinstance(p, dict) else tuple(p)) for p in normal]
        out = []
        for nn, f in spec[:3]:
            n, d, _, _ = self.plane(nn, f)
            if f is not None and f < 1.0:
                out.append((n, d))
        if not out:
            n, d, _, _ = self.plane(spec[0][0] if spec else (0, 0, 1), 1.0)
            out = [(n, d)]
        return out

    def cuts(self, normal, fraction=None) -> bool:
        """True when any plane cuts the box."""
        if fraction is not None or (len(normal) == 3 and not isinstance(normal[0], (dict, list, tuple))):
            return fraction is not None and fraction < 1.0
        return any(((p.get("f") if isinstance(p, dict) else p[1]) or 0) < 1.0 for p in normal)

    @staticmethod
    def camera_for(normal, distance=2.2):
        """Looking at the cut face (which faces +normal) from a bit above and aside. Not on a
        diagonal: there two axes of the frame project onto each other and their end labels
        overprint (the corner read "-1010")."""
        n = np.asarray(normal, float)
        n = n / (np.linalg.norm(n) or 1.0)
        aside = np.array([1.0, 0.55, 0.8])
        c = n + 0.6 * aside / np.linalg.norm(aside)
        if np.linalg.norm(np.cross(c, [0, 0, 1])) < 1e-3 * np.linalg.norm(c):
            c = c + np.array([0.3, 0.3, 0.0])
        return (c / np.linalg.norm(c) * distance).tolist()

    def _box(self):
        pad = 0.04 * (self.hi - self.lo) + 1e-9
        return self.lo - pad, self.hi + pad

    def panes(self):
        """Six walls just outside the box, facing inward (back-face culling shows only the
        ones behind the scene, as in Plotly)."""
        lo, hi = self._box()
        eps = 1e-3 * float(np.linalg.norm(hi - lo))
        lo, hi = lo - eps, hi + eps
        pts, polys = [], []
        for a in range(3):
            u, v = (a + 1) % 3, (a + 2) % 3
            for side, val in ((0, lo[a]), (1, hi[a])):
                q = []
                for cu, cv in ((lo[u], lo[v]), (hi[u], lo[v]), (hi[u], hi[v]), (lo[u], hi[v])):
                    p = np.zeros(3)
                    p[a], p[u], p[v] = val, cu, cv
                    q.append(p)
                if side == 1:
                    q = q[::-1]
                base = len(pts)
                pts.extend(q)
                polys.extend([4, base, base + 1, base + 2, base + 3])
        return np.array(pts).ravel().tolist(), polys

    def margin(self):
        lo, hi = self._box()
        c, r = (lo + hi) / 2, (hi - lo) / 2 * 1.2
        return [v for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)
                for v in (c + r * np.array([x, y, z])).tolist()]

    def frame(self):
        lo, hi = self._box()
        return [c for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])
                for c in (x, y, z)]

    def axes_style(self):
        th = self.theme
        return {"axisLabels": [f"x ({self.unit})", f"y ({self.unit})", f"z ({self.unit})"],
                "gridLines": True,
                "axisTextStyle": {"fontColor": th["font"], "fontFamily": th["family"],
                                  "fontStyle": "normal", "fontSize": 16},
                "tickTextStyle": {"fontColor": th["font"], "fontFamily": th["family"],
                                  "fontStyle": "normal", "fontSize": 12}}

    def static_spec(self):
        th = self.theme
        pane_pts, pane_polys = self.panes()
        return {"background": rgb01(th["paper"]),
                "panes": {"points": pane_pts, "polys": pane_polys,
                          "property": {"color": rgb01(th["pane"]), "backfaceCulling": True,
                                       "lighting": False}},
                "frame": {"points": self.frame(), "axes": self.axes_style()},
                "margin": self.margin()}

    def view(self, id, layers: Sequence["LayerSpec"], camera=None, normal=(0, 0, 1),
             picking=True):
        """The ``dash_vtk.View``: walls, axes, margin, then one representation per layer
        (ids ``f"{id}-{layer.key}"``, meshes ``f"{id}-{layer.key}-mesh"``)."""
        import dash_vtk
        s = self.static_spec()
        children = [
            dash_vtk.GeometryRepresentation(
                id=f"{id}-panes", property=s["panes"]["property"], actor={"pickable": False},
                children=[dash_vtk.PolyData(points=s["panes"]["points"],
                                            polys=s["panes"]["polys"])]),
            dash_vtk.GeometryRepresentation(
                id=f"{id}-frame", showCubeAxes=True, cubeAxesStyle=s["frame"]["axes"],
                actor={"pickable": False},
                children=[dash_vtk.PolyData(points=s["frame"]["points"])]),
            dash_vtk.GeometryRepresentation(
                id=f"{id}-margin", actor={"pickable": False},
                children=[dash_vtk.PolyData(points=s["margin"])]),
        ]
        for L in layers:
            if L.kind == "volume":
                children.append(dash_vtk.VolumeRepresentation(
                    id=f"{id}-{L.key}", property=L.property, mapper=L.mapper,
                    colorDataRange=[0, 255],
                    # not pickable: dash-vtk's hover picking fails on a volume (null prop)
                    volume={"pickable": False},
                    children=[dash_vtk.Volume(id=f"{id}-{L.key}-mesh",
                                              state=empty_volume_state(self.center))]))
                continue
            children.append(dash_vtk.GeometryRepresentation(
                id=f"{id}-{L.key}", property=L.property, actor=L.actor,
                mapper={"interpolateScalarsBeforeMapping": False},
                children=[dash_vtk.Mesh(id=f"{id}-{L.key}-mesh",
                                        state=state_from_payload(
                                            empty_payload(L.kind, self.center)))]))
        return dash_vtk.View(
            id=id, background=s["background"], cameraPosition=camera or self.camera_for(normal),
            cameraViewUp=[0, 0, 1], style={"width": "100%", "height": "100%"},
            pickingModes=["hover"] if picking else [], children=children)


class LayerSpec:
    """A drawn layer: ``key`` (id suffix), ``kind`` ("polys" | "lines" | "volume"), vtk.js
    property (and mapper, for volumes)."""

    def __init__(self, key, kind="polys", property=None, actor=None, mapper=None):
        self.key, self.kind = key, kind
        self.property = property or {}
        self.actor = actor or {}
        self.mapper = mapper or {}


def fog_property(box_diag, spacing):
    """Volume rendering of RGBA samples (colour and opacity from the data, linear
    interpolation, no shading).  The opacity unit distance is a fixed fraction of the box,
    so the fog looks the same on a 5 cm pin as on a 5 m room; the mapper samples at half
    the grid spacing."""
    h = float(np.min(spacing))
    return ({"independentComponents": False, "interpolationType": 1, "shade": False,
             "scalarOpacityUnitDistance": [0, float(box_diag) / 6.0]},
            {"sampleDistance": 0.5 * h,
             "maximumSamplesPerRay": int(min(4000, 4 * float(box_diag) / max(h, 1e-12) + 10))})


def surface_property(ambient=0.25, diffuse=0.8, specular=0.05, opacity=1.0, edges=False,
                     color=None):
    """tetforge's flat-shaded face look."""
    p = {"interpolation": 0, "edgeVisibility": bool(edges), "edgeColor": rgb01(OUTLINE),
         "lineWidth": 1, "ambient": ambient, "diffuse": diffuse, "specular": specular}
    if opacity < 1:
        p["opacity"] = opacity
    if color is not None:
        p["color"] = rgb01(color)
    return p


def value_property():
    """Faces coloured by value: mostly ambient so shading barely shifts the colour (the
    colour *is* the number), with a little diffuse so the shape still reads."""
    return surface_property(ambient=0.78, diffuse=0.3, specular=0.0)


def line_property(width=2.0, opacity=1.0):
    """vtk.js properties of unlit lines."""
    p = {"lineWidth": width, "lighting": False, "ambient": 1.0, "diffuse": 0.0}
    if opacity < 1:
        p["opacity"] = opacity
    return p


# =============================================================================== legend
class Legend:
    """Plotly-style legend in sections.  Click an entry to hide / show it; double-click to
    show only it within its section (double-click again: show the whole section).  A group
    row does the same for all of its entries.

    sections: [{"key": "geo", "title": str | None,
                "groups": [(group name | None, group colour, [(item, name, colour), ...])]}]
    Entry keys are "<section>:<item>"; the hidden ones live in the ``f"{id}-hidden"``
    store.  The legend can be swapped at run time (a new file): ``register_legend`` is
    generic and reads the group membership from the ``f"{id}-legend-members"`` store."""

    def __init__(self, sections):
        self.sections = [s for s in sections if any(g[2] for g in s["groups"])]

    def items(self, section=None):
        return [f"{s['key']}:{it}" for s in self.sections if section in (None, s["key"])
                for g in s["groups"] for it, _, _ in g[2]]

    def members(self) -> dict:
        """{"groups": {group key: [entry keys]}, "sections": {section: [entry keys]}}"""
        groups = {}
        for s in self.sections:
            for gi, (gname, _, items) in enumerate(s["groups"]):
                if gname is not None:
                    groups[f"{s['key']}:{gi}"] = [f"{s['key']}:{it}" for it, _, _ in items]
        return {"groups": groups, "sections": {s["key"]: self.items(s["key"])
                                               for s in self.sections}}

    @staticmethod
    def style(th=THEME):
        return {"position": "absolute", "top": "10px", "right": "12px", "zIndex": 2,
                "maxHeight": "45%", "overflowY": "auto", "minWidth": "120px",
                "background": th["legend_bg"], "padding": "4px 8px",
                "fontFamily": th["family"], "fontSize": "12px", "color": th["font"]}

    @staticmethod
    def row_style(hidden, indent=False, bold=False):
        return {"display": "flex", "alignItems": "center", "gap": "6px", "lineHeight": "20px",
                "cursor": "pointer", "userSelect": "none", "opacity": 0.4 if hidden else 1,
                "paddingLeft": "14px" if indent else 0, "fontWeight": 600 if bold else 400}

    def component(self, id, hidden=(), theme=THEME):
        """The legend box (rows only; the stores come from ``legend_stores``)."""
        from dash import html
        h = set(hidden)
        sw = {"width": "14px", "height": "10px", "flex": "none"}
        rows = []
        for s in self.sections:
            if s.get("title"):
                rows.append(html.Div(s["title"], style={"fontWeight": 600, "lineHeight": "22px",
                                                        "borderBottom": "1px solid #e5ecf6"}))
            for gi, (gname, gcol, items) in enumerate(s["groups"]):
                entries = [html.Div(id={"type": f"{id}-item", "index": f"{s['key']}:{it}"},
                                    style=self.row_style(f"{s['key']}:{it}" in h,
                                                         indent=gname is not None),
                                    children=[html.Span(style={**sw, "background": col}), name])
                           for it, name, col in items]
                if gname is None:
                    rows += entries
                    continue
                keys = {f"{s['key']}:{it}" for it, _, _ in items}
                rows.append(html.Div(id={"type": f"{id}-group", "index": f"{s['key']}:{gi}"},
                                     style=self.row_style(keys <= h, bold=True),
                                     children=[html.Span(style={**sw, "background": gcol}), gname]))
                if len(items) > 12:
                    rows.append(html.Details(open=False, children=[html.Summary(
                        f"{len(items)} entries", style={"cursor": "pointer", "paddingLeft": "14px",
                                                         "lineHeight": "20px"})] + entries))
                else:
                    rows += entries
        return html.Div(id=f"{id}-legend", style=self.style(theme), children=rows)

    def html(self, hidden=()):
        h = set(hidden)
        out = []
        for s in self.sections:
            if s.get("title"):
                out.append(f'<div class="t">{_html.escape(s["title"])}</div>')
            for gname, gcol, items in s["groups"]:
                keys = {f"{s['key']}:{it}" for it, _, _ in items}
                if gname is not None:
                    out.append(f'<div class="g{" off" if keys <= h else ""}"><span style="'
                               f'background:{gcol}"></span>{_html.escape(str(gname))}</div>')
                sec = s["key"]
                rows = "".join(
                    f'<div class="p{" in" if gname is not None else ""}'
                    f'{" off" if (sec + ":" + str(it)) in h else ""}"><span style="background:'
                    f'{col}"></span>{_html.escape(str(name))}</div>' for it, name, col in items)
                if gname is not None and len(items) > 12:
                    out.append(f"<details><summary>{len(items)} entries</summary>{rows}</details>")
                else:
                    out.append(rows)
        return "".join(out)


# Clientside: one legend event per click or double-click (as in tetforge): a click waits
# ~0.35 s to see whether a second one follows.
LEGEND_CLICKS_JS = """
function () {
    var dc = window.dash_clientside, cc = dc.callback_context;
    var trig = (cc.triggered || [])[0];
    if (!trig || !trig.value) { return dc.no_update; }
    var key = trig.prop_id.slice(0, trig.prop_id.lastIndexOf("."));
    var id = JSON.parse(key), store = "__STORE__";
    var st = window.__mcnpvizLegend = window.__mcnpvizLegend || {};
    var post = function (action, ev) {
        dc.set_props(store, {data: {action: action, type: ev.type, index: ev.index,
                                    t: Date.now() + Math.random()}});
    };
    var counts = st.counts = st.counts || {};
    var jump = trig.value - (counts[key] || 0);
    counts[key] = trig.value;
    if (jump <= 0) { return dc.no_update; }
    var p = st[store];
    if (p) { clearTimeout(p.timer); st[store] = null; }
    if (jump >= 2 || (p && p.key === key)) { post("isolate", id); return dc.no_update; }
    if (p) { post("toggle", p.id); }
    var q = {key: key, id: id};
    q.timer = setTimeout(function () { st[store] = null; post("toggle", id); }, 350);
    st[store] = q;
    return dc.no_update;
}
"""

def legend_stores(id):
    """The stores a legend keeps its state in (hidden entries, members, events)."""
    from dash import dcc
    return [dcc.Store(id=f"{id}-hidden", data=[]), dcc.Store(id=f"{id}-legend-members", data={}),
            dcc.Store(id=f"{id}-legend-event"), dcc.Store(id=f"{id}-legend-seen")]


def toggle_hidden(ev, hidden, members, item_type):
    """New hidden set after a legend event {action, type, index} (pure, for tests)."""
    hidden = set(hidden or [])
    key = ev["index"]
    groups = (members or {}).get("groups", {})
    sections = (members or {}).get("sections", {})
    mem = {key} if ev["type"] == item_type else set(groups.get(key, []))
    if ev["action"] == "isolate":
        everything = set(sections.get(key.split(":", 1)[0], []))
        shown = everything - hidden
        return (hidden - everything) if shown == mem else (hidden | everything) - mem
    if ev["type"] == item_type:
        return hidden ^ mem
    return hidden - mem if mem <= hidden else hidden | mem


def register_legend(app, id):
    """Wire legend clicks (any legend later rendered with ``Legend.component(id)``) to the
    ``f"{id}-hidden"`` store, and grey out hidden entries."""
    from dash import ALL, Input, Output, State, no_update
    app.clientside_callback(LEGEND_CLICKS_JS.replace("__STORE__", f"{id}-legend-event"),
                            Output(f"{id}-legend-event", "data", allow_duplicate=True),
                            Input({"type": f"{id}-item", "index": ALL}, "n_clicks"),
                            Input({"type": f"{id}-group", "index": ALL}, "n_clicks"),
                            prevent_initial_call=True)

    # only on clicks: restyling the legend while the page loads would disturb vtk.js's
    # first camera fit (as in tetforge)
    @app.callback(Output(f"{id}-hidden", "data", allow_duplicate=True),
                  Output({"type": f"{id}-item", "index": ALL}, "style"),
                  Output({"type": f"{id}-group", "index": ALL}, "style"),
                  Output(f"{id}-legend-seen", "data"),
                  Input(f"{id}-legend-event", "data"),
                  State(f"{id}-legend-seen", "data"), State(f"{id}-hidden", "data"),
                  State(f"{id}-legend-members", "data"),
                  State({"type": f"{id}-item", "index": ALL}, "id"),
                  State({"type": f"{id}-group", "index": ALL}, "id"),
                  prevent_initial_call=True)
    def _legend(ev, seen, hidden, members, item_ids, group_ids):
        if not ev or ev.get("t") == seen:            # Dash may deliver an event twice
            return no_update, no_update, no_update, no_update
        hidden = toggle_hidden(ev, hidden, members, f"{id}-item")
        groups = (members or {}).get("groups", {})
        grouped = {k for m in groups.values() for k in m}
        ps = [Legend.row_style(p["index"] in hidden, indent=p["index"] in grouped)
              for p in item_ids]
        gs = [Legend.row_style(set(groups.get(g["index"], [])) <= hidden, bold=True)
              for g in group_ids]
        return sorted(hidden), ps, gs, ev["t"]


# Payload -> vtk.js state, in the browser (Dash clientside callbacks and the standalone
# page share this code).  Decoded arrays and built frames are cached per payload uid.
STATE_LIB_JS = r"""
if (!window.__mv) { window.__mv = (function () {
  var u8 = function (s) {
    var bin = atob(s), n = bin.length, out = new Uint8Array(n);
    for (var i = 0; i < n; i++) { out[i] = bin.charCodeAt(i); }
    return out;
  };
  var i32 = function (s) { var b = u8(s); return new Int32Array(b.buffer, 0, b.length >> 2); };
  var cache = {}, maps = {};
  var entry = function (p, slot) {
    var c = cache[p.uid];
    if (!c) {
      for (var k in cache) { if (cache[k].slot === slot) { delete cache[k]; } }
      c = cache[p.uid] = {slot: slot, out: {}, codes: {}};
    }
    return c;
  };
  var frameOf = function (p, f) { return Math.max(0, Math.min(p.frames.length - 1, (f || 0) | 0)); };
  var codes = function (p, c, f) { return c.codes[f] || (c.codes[f] = u8(p.frames[f])); };
  var f32 = function (s) { var b = u8(s); return new Float32Array(b.buffer, 0, b.length >> 2); };
  // lines that grow with time (PTRAC): segments sorted by end time; frame f shows those
  // ended by times[f] (null = all) and the ones in flight cut at that time
  var reveal = function (p, f, c) {
    var R = p.reveal, n_t = R.times.length;
    f = Math.max(0, Math.min(n_t - 1, (f || 0) | 0));
    var key = "r" + f;
    if (c.out[key]) { return c.out[key]; }
    var B = c.rev || (c.rev = {pts: f32(p.geometry.points.bvals),
                               lines: i32(p.geometry.lines.bvals), t0: f32(R.t0),
                               t1: f32(R.t1), col: u8(p.colors)});
    var t = R.times[f] === null ? Infinity : R.times[f], m = B.t1.length;
    var lo = 0, hi = m;
    while (lo < hi) { var mid = (lo + hi) >> 1; if (B.t1[mid] <= t) { lo = mid + 1; } else { hi = mid; } }
    var n = lo, part = [];
    for (var j = n; j < m; j++) { if (B.t0[j] <= t) { part.push(j); } }
    var np0 = B.pts.length / 3, k = part.length;
    var pts = new Float32Array(B.pts.length + 3 * k); pts.set(B.pts);
    var lines = new Int32Array(3 * (n + k)); lines.set(B.lines.subarray(0, 3 * n));
    var rgb = new Uint8Array(3 * (n + k)); rgb.set(B.col.subarray(0, 3 * n));
    for (var q = 0; q < k; q++) {
      var s = part[q], a = B.lines[3 * s + 1], b = B.lines[3 * s + 2];
      var w = (t - B.t0[s]) / Math.max(B.t1[s] - B.t0[s], 1e-30);
      for (var d = 0; d < 3; d++) { pts[3 * (np0 + q) + d] = B.pts[3 * a + d] + w * (B.pts[3 * b + d] - B.pts[3 * a + d]); }
      lines[3 * (n + q)] = 2; lines[3 * (n + q) + 1] = a; lines[3 * (n + q) + 2] = np0 + q;
      for (var e = 0; e < 3; e++) { rgb[3 * (n + q) + e] = B.col[3 * s + e]; }
    }
    return (c.out[key] = {mesh: {points: pts, lines: lines},
            field: {name: "colour", values: rgb, numberOfComponents: 3, type: "Uint8Array",
                    location: "CellData", dataRange: [0, 255]}});
  };
  var mesh = function (p, f, slot) {
    var c = entry(p, slot), rgb, key;
    if (p.reveal && p.colors) { return reveal(p, f, c); }
    if (p.frames) {
      f = frameOf(p, f); key = "f" + f; rgb = c.out[key];
      if (!rgb) {
        var idx = codes(p, c, f), lut = p.lut, n = idx.length;
        rgb = new Uint8Array(3 * n);
        for (var i = 0; i < n; i++) {
          var j = 3 * idx[i];
          rgb[3 * i] = lut[j]; rgb[3 * i + 1] = lut[j + 1]; rgb[3 * i + 2] = lut[j + 2];
        }
        c.out[key] = rgb;
      }
    } else { rgb = c.out.fixed = c.out.fixed || u8(p.colors); }
    return {mesh: p.geometry, field: {name: "colour", values: rgb, numberOfComponents: 3,
            type: "Uint8Array", location: "CellData", dataRange: [0, 255]}};
  };
  var cells = function (p, f, part, slot) {
    var c = entry(p, slot);
    f = frameOf(p, f);
    var key = part + f;
    if (c.out[key]) { return c.out[key]; }
    if (!c.faces) {
      c.faces = i32(p.faces); c.a = i32(p.a); c.b = i32(p.b);
      var nf = c.a.length, off = new Int32Array(nf), q = 0;
      for (var i = 0; i < nf; i++) { off[i] = q; q += c.faces[q] + 1; }
      c.off = off;
    }
    var code = codes(p, c, f), F = c.faces, A = c.a, B = c.b, off = c.off, lut = p.lut;
    var nf = A.length, sel = new Uint8Array(nf), size = 0, cnt = 0;
    for (var i = 0; i < nf; i++) {
      var ca = code[A[i]], cb = B[i] >= 0 ? code[B[i]] : 255;
      var colA = ca < 254, colB = cb < 254;
      var s = 0;
      if (part === "grey") { s = (!colA && !colB && ((ca === 254) !== (cb === 254))) ? 1 : 0; }
      else if (colA !== colB) { s = colA ? 1 : 2; }
      if (s) { sel[i] = s; size += F[off[i]] + 1; cnt++; }
    }
    var polys, rgb, grey = part === "grey";
    if (!cnt) { polys = new Int32Array([3, 0, 0, 0]); cnt = 1; size = 4; }
    else { polys = new Int32Array(size); }
    rgb = new Uint8Array(3 * cnt);
    if (grey) { for (var g = 0; g < cnt; g++) { rgb[3 * g] = lut[762]; rgb[3 * g + 1] = lut[763];
                                                rgb[3 * g + 2] = lut[764]; } }
    var w = 0, k = 0;
    for (var i = 0; i < nf; i++) {
      if (!sel[i]) { continue; }
      var o = off[i], m = F[o];
      for (var t = 0; t <= m; t++) { polys[w++] = F[o + t]; }
      if (!grey) {
        var cc = sel[i] === 1 ? code[A[i]] : code[B[i]];
        rgb[3 * k] = lut[3 * cc]; rgb[3 * k + 1] = lut[3 * cc + 1]; rgb[3 * k + 2] = lut[3 * cc + 2];
      }
      k++;
    }
    if (k === 0) { rgb[0] = 229; rgb[1] = 236; rgb[2] = 246; }
    var st = {mesh: {points: p.geometry.points, polys: polys},
              field: {name: "colour", values: rgb, numberOfComponents: 3, type: "Uint8Array",
                      location: "CellData", dataRange: [0, 255]}};
    c.out[key] = st;
    return st;
  };
  var volume = function (p, f, extra, slot) {
    if (p.empty) { return p.empty; }
    var c = entry(p, slot);
    f = frameOf(p, f);
    var key = "v" + f;
    if (c.out[key]) { return c.out[key]; }
    var map = maps[p.map_uid];
    if (!map) {
      var src = p.map || (extra && extra.uid === p.map_uid ? extra.map : null);
      if (!src) { return null; }
      for (var u in maps) { delete maps[u]; }
      map = maps[p.map_uid] = i32(src);
    }
    var code = codes(p, c, f), lut = p.lut, im = p.image, d = im.dimensions;
    var nx = d[0], ny = d[1], nz = d[2], N = nx * ny * nz, rgba = new Uint8Array(4 * N);
    var pls = p.planes || (p.plane ? [p.plane] : []), o = im.origin, h = im.spacing, idx = 0;
    for (var kz = 0; kz < nz; kz++) {
      for (var jy = 0; jy < ny; jy++) {
        for (var ix = 0; ix < nx; ix++, idx++) {
          var m = map[idx];
          if (m < 0) { continue; }
          var out = false;
          for (var q = 0; q < pls.length; q++) {
            var pl = pls[q];
            if (pl[0] * (o[0] + ix * h[0]) + pl[1] * (o[1] + jy * h[1]) + pl[2] * (o[2] + kz * h[2]) - pl[3] > 0) { out = true; break; }
          }
          if (out) { continue; }
          var j = 4 * code[m], r = 4 * idx;
          rgba[r] = lut[j]; rgba[r + 1] = lut[j + 1]; rgba[r + 2] = lut[j + 2]; rgba[r + 3] = lut[j + 3];
        }
      }
    }
    var st = {image: im, field: {name: "rgba", values: rgba, numberOfComponents: 4,
              type: "Uint8Array", dataRange: [0, 255]}};
    c.out = {}; c.out[key] = st;            // keep one volume frame (they are large)
    return st;
  };
  return {
    state: function (all, key, f, extra) {
      var p = all ? all[key] : null;
      if (!p) { return null; }
      if (p.ref) {
        var base = all[p.ref];
        return base && base.kind === "cells" ? cells(base, f, p.part, p.ref) : null;
      }
      if (p.kind === "cells") { return cells(p, f, "opaque", key); }
      if (p.kind === "volume") { return volume(p, f, extra, key); }
      return p.geometry ? mesh(p, f, key) : null;
    }
  };
})(); }
"""

# Clientside: (all layer payloads, frame number[, fog map]) -> the state of layer __KEY__.
FRAME_STATE_JS = """
function (all, frame, extra) {
    __LIB__
    var st = window.__mv.state(all, "__KEY__", frame, extra);
    return st ? st : window.dash_clientside.no_update;
}
""".replace("__LIB__", STATE_LIB_JS)

FOG_STATE_JS = """
function (all, frame, fogmap) {
    __LIB__
    var dc = window.dash_clientside;
    var st = window.__mv.state(all, "fog", frame, fogmap);
    return st ? [st, Date.now()] : [dc.no_update, dc.no_update];
}
""".replace("__LIB__", STATE_LIB_JS)

# Clientside: (payloads, view key) -> View.triggerResetCamera, once per newly opened view.
# The View component is reused when another file opens, and vtk.js only frames the scene
# when the camera prop changes, so a new scene at the same viewing angle kept the old
# framing.  Fired after the first payloads of a new key, a little later so the layers'
# new states are in the scene first.
RESET_CAMERA_JS = """
function (payloads, key) {
    var dc = window.dash_clientside;
    if (!payloads || !key) { return dc.no_update; }
    window.__mvFramed = window.__mvFramed || {};
    var id = dc.callback_context && dc.callback_context.outputs_list ?
        dc.callback_context.outputs_list.id : "view";
    if (window.__mvFramed[id] === key) { return dc.no_update; }
    window.__mvFramed[id] = key;
    // The View's own reset (triggerResetCamera) can run before vtk.js has the meshes, which
    // leaves the camera where camera_for put it (a unit distance from the origin, i.e.
    // inside any model in cm). So frame it here once the scene has bounds, retrying while
    // the representations load; the returned value still triggers the View's reset.
    var viewOf = function (el) {
        var nodes = [el].concat(Array.prototype.slice.call(el.querySelectorAll("*")));
        for (var i = 0; i < nodes.length; i++) {
            var k = Object.keys(nodes[i]).filter(function (k) {
                return k.indexOf("__reactFiber$") === 0 || k.indexOf("__reactInternalInstance$") === 0; })[0];
            for (var f = k ? nodes[i][k] : null; f; f = f["return"]) {
                var s = f.stateNode;
                if (s && s.camera && s.renderer && s.renderWindow) { return s; }
            }
        }
        return null;
    };
    var ok = function (b) {
        return b && isFinite(b[0]) && isFinite(b[1]) && b[1] > b[0] && b[3] > b[2] && b[5] > b[4];
    };
    return new Promise(function (done) {
        var tries = 0;
        var step = function () {
            var el = document.getElementById(id), v = el && viewOf(el);
            if (v && ok(v.renderer.computeVisiblePropBounds())) {
                if (v.resetCamera) { v.resetCamera(); } else { v.renderer.resetCamera(); }
                v.renderWindow.render();
                done(Date.now());
            } else if (++tries < 30) {
                setTimeout(step, 100);
            } else {
                done(Date.now());
            }
        };
        setTimeout(step, 120);
    });
}
"""


# Clientside: redraw the View a moment after new layer states arrive. Each layer's Mesh
# gets its state in the same update, but vtk.js may draw once before the last of them is
# applied (seen with a cut face missing behind the surfaces until the next redraw), so
# ask for one more frame once they have all landed.
RERENDER_JS = """
function () {
    return new Promise(function (done) { setTimeout(function () { done(Date.now()); }, 250); });
}
"""


def register_rerender(app, view_id, *inputs):
    """Redraw ``view_id`` 250 ms after any of ``inputs`` (the payload store, the frame)."""
    from dash import Output
    app.clientside_callback(RERENDER_JS, Output(view_id, "triggerRender", allow_duplicate=True),
                            *inputs, prevent_initial_call=True)


# Clientside: forward hover picks at most every ~120 ms (vtk.js reports every 10 ms).
HOVER_THROTTLE_JS = """
function (info) {
    var dc = window.dash_clientside;
    var st = window.__mcnpvizHover = window.__mcnpvizHover || {};
    var now = Date.now();
    var pack = function (i) {
        return i ? {p: i.worldPosition, r: i.ray, id: i.representationId, t: now} : {t: now};
    };
    // a ray-traced picture answers the pointer itself (rtview): picking sees only the walls
    var rt = window.__mvRT;
    if (rt && rt.owns && rt.owns("__STORE__".replace(/-hover$/, ""))) { return dc.no_update; }
    if (st.timer) { clearTimeout(st.timer); st.timer = null; }
    if (!st.last || now - st.last > 120) { st.last = now; return pack(info); }
    st.timer = setTimeout(function () {
        st.last = Date.now();
        dc.set_props("__STORE__", {data: pack(info)});
    }, 130);
    return dc.no_update;
}
"""

# Clientside: Play advances the frame slider (skipping a total bin), wrapping around.
PLAY_TICK_JS = """
function (n, value, cfg) {
    var dc = window.dash_clientside;
    if (!cfg || !cfg.frames || cfg.frames.length < 2) { return dc.no_update; }
    var seq = cfg.frames, i = seq.indexOf(value);
    return seq[(i + 1) % seq.length];
}
"""


# =============================================================================== orientation axes
AXES_COLORS = {"x": "#d62728", "y": "#2ca02c", "z": "#1f77b4"}   # x red, y green, z blue
AXES_SIZE = 88                                                    # px


def axes_overlay(view_id, theme=THEME, size=AXES_SIZE, style=None):
    """A screen-fixed x / y / z triad in the bottom-left corner that turns with the camera
    of the ``dash_vtk.View`` whose id is ``view_id`` (put it in the same positioned box as
    the view).  ``AXES_JS`` draws it; in Dash, install that once with ``axes_stores`` in
    the layout and ``register_axes``."""
    from dash import html
    return html.Div(className="vtk-axes", **{"data-view": view_id},
                    style={"position": "absolute", "left": "8px", "bottom": "10px",
                           "width": f"{size}px", "height": f"{size}px", "zIndex": 2,
                           "pointerEvents": "none", "fontFamily": theme["family"],
                           **(style or {})})


# Draws every ".vtk-axes" box on the page.  dash-vtk 0.0.9 has no orientation widget, so
# the triad is an SVG overlay: each box finds its View's React component (the DOM node
# of a dash_vtk.View carries the View's id) and redraws on the camera's Modified events.
# Projection: screen right = direction of projection x view up, screen up = right x dop;
# an axis pointing away from the viewer is drawn first, fainter.
AXES_JS = r"""
(function () {
  if (window.__vtkAxes) { return; }
  var COL = {x: "#d62728", y: "#2ca02c", z: "#1f77b4"};
  var cross = function (a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
                                        a[0] * b[1] - a[1] * b[0]]; };
  var dot = function (a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; };
  var unit = function (a) { var n = Math.sqrt(dot(a, a)) || 1; return [a[0] / n, a[1] / n, a[2] / n]; };
  var viewOf = function (el) {
    var key = Object.keys(el).filter(function (k) {
      return k.indexOf("__reactFiber$") === 0 || k.indexOf("__reactInternalInstance$") === 0; })[0];
    for (var f = key ? el[key] : null; f; f = f["return"]) {
      var s = f.stateNode;
      if (s && s.camera && s.renderWindow && s.camera.getDirectionOfProjection) { return s; }
    }
    return null;
  };
  var draw = function (box, cam) {
    var S = box.clientWidth || 88, c = S / 2, L = 0.30 * S;
    var d = unit(cam.getDirectionOfProjection()), r = unit(cross(d, cam.getViewUp()));
    var up = unit(cross(r, d));
    var ax = [["x", [1, 0, 0]], ["y", [0, 1, 0]], ["z", [0, 0, 1]]].map(function (a) {
      return {n: a[0], x: dot(a[1], r), y: dot(a[1], up), z: -dot(a[1], d)}; });
    ax.sort(function (a, b) { return a.z - b.z; });
    var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="' + S + '" height="' + S +
              '" style="overflow: visible">';
    ax.forEach(function (a) {
      var op = a.z < -0.05 ? 0.45 : 1, x1 = c + L * a.x, y1 = c - L * a.y;
      var tx = c + (L + 10) * a.x, ty = c - (L + 10) * a.y;
      svg += '<g opacity="' + op + '"><line x1="' + c + '" y1="' + c + '" x2="' + x1.toFixed(1) +
             '" y2="' + y1.toFixed(1) + '" stroke="' + COL[a.n] + '" stroke-width="2.5" ' +
             'stroke-linecap="round"/><text x="' + tx.toFixed(1) + '" y="' + ty.toFixed(1) +
             '" fill="' + COL[a.n] + '" font-size="13" font-weight="600" text-anchor="middle" ' +
             'dominant-baseline="central" stroke="white" stroke-width="3" paint-order="stroke">' +
             a.n + '</text></g>';
    });
    svg += '<circle cx="' + c + '" cy="' + c + '" r="2.2" fill="#2a3f5f"/></svg>';
    box.innerHTML = svg;
  };
  var scan = function () {
    var boxes = document.querySelectorAll(".vtk-axes");
    for (var i = 0; i < boxes.length; i++) {
      var box = boxes[i], el = document.getElementById(box.getAttribute("data-view"));
      var v = el ? viewOf(el) : null;
      if (!v || box.__axesView === v) { continue; }
      if (box.__axesSub) { box.__axesSub.unsubscribe(); }
      box.__axesView = v;
      (function (box, cam) {
        var queued = false;
        var redraw = function () {
          if (queued) { return; }
          queued = true;
          requestAnimationFrame(function () { queued = false; draw(box, cam); });
        };
        box.__axesSub = cam.onModified(redraw);
        redraw();
      })(box, v.camera);
    }
  };
  window.__vtkAxes = setInterval(scan, 400);
  scan();
})();
"""

_AXES_INSTALL_JS = "function (x) {\n" + AXES_JS + "\nreturn x;\n}"


def axes_stores(id):
    """Two tiny stores that let ``register_axes`` run ``AXES_JS`` once on page load."""
    from dash import dcc
    return [dcc.Store(id=f"{id}-axes-on", data=1), dcc.Store(id=f"{id}-axes-done")]


def register_axes(app, id):
    """Install the orientation-axes drawer (one per page is enough; more are harmless)."""
    from dash import Input, Output
    app.clientside_callback(_AXES_INSTALL_JS, Output(f"{id}-axes-done", "data"),
                            Input(f"{id}-axes-on", "data"))


# =============================================================================== colour bar
def colorbar_tree(cb: Optional[dict], theme=THEME):
    """Colour bar as a small (tag, style, children) tree, so Dash and the standalone page
    draw the same thing.  cb: {"title", "gradient" (CSS), "ticks": [(pos, label)],
    "masked": str | None}."""
    if not cb:
        return None
    th = theme
    ticks = []
    for pos, label in cb["ticks"]:
        ticks.append(("div", {"position": "absolute", "left": "22px",
                              "bottom": f"calc({100 * pos:.2f}% - 7px)", "whiteSpace": "nowrap",
                              "fontSize": "12px", "lineHeight": "14px"}, [label]))
        ticks.append(("div", {"position": "absolute", "left": "16px", "width": "4px",
                              "bottom": f"{100 * pos:.2f}%", "borderTop": f"1px solid {th['font']}"},
                      []))
    kids = [("div", {"fontSize": "12px", "marginBottom": "6px", "maxWidth": "150px",
                     "lineHeight": "15px"}, [cb["title"]]),
            ("div", {"position": "relative", "height": "220px", "width": "90px"},
             [("div", {"position": "absolute", "left": 0, "top": 0, "bottom": 0, "width": "16px",
                       "background": cb["gradient"], "border": "1px solid #c8d4e3"}, [])] + ticks)]
    if cb.get("masked"):
        kids.append(("div", {"display": "flex", "alignItems": "center", "gap": "6px",
                             "marginTop": "10px", "fontSize": "11px", "maxWidth": "160px",
                             "lineHeight": "14px"},
                     [("span", {"width": "14px", "height": "10px", "flex": "none",
                                "background": cb["masked_color"]}, []), cb["masked"]]))
    return ("div", {"position": "absolute", "right": "14px", "bottom": "24px", "zIndex": 1,
                    "background": th["legend_bg"], "padding": "6px 8px",
                    "fontFamily": th["family"], "color": th["font"]}, kids)


def tree_to_dash(t):
    """A legend tree as Dash components."""
    from dash import html
    if t is None:
        return None
    if isinstance(t, str):
        return t
    tag, style, kids = t
    return getattr(html, tag.capitalize())(style=style, children=[tree_to_dash(k) for k in kids])


def tree_to_html(t) -> str:
    """A legend tree as HTML text."""
    if t is None:
        return ""
    if isinstance(t, str):
        return _html.escape(t)
    tag, style, kids = t

    def css(k, v):
        k = "".join("-" + c.lower() if c.isupper() else c for c in k)
        return f"{k}:{v}"
    st = ";".join(css(k, v) for k, v in style.items())
    return f'<{tag} style="{_html.escape(st)}">' + "".join(tree_to_html(k) for k in kids) + f"</{tag}>"


# =============================================================================== standalone
def _asset(name):
    import dash_vtk
    with open(os.path.join(os.path.dirname(dash_vtk.__file__), name), encoding="utf-8") as f:
        return f.read()


def _react_assets():
    import dash
    deps = os.path.join(os.path.dirname(dash.__file__), "deps")
    out = []
    for pat in ("polyfill@*.min.js", "react@*.min.js", "react-dom@*.min.js",
                "prop-types@*.min.js"):
        hits = sorted(glob.glob(os.path.join(deps, pat)))
        if not hits:
            raise FileNotFoundError(f"{pat} not found in {deps}")
        with open(hits[-1], encoding="utf-8") as f:
            out.append(f.read())
    return out


_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  html, body { margin: 0; height: 100%; background: __PAPER__; font-family: __FAMILY__; color: __FONT__; }
  #title { position: absolute; left: 12px; top: 8px; font-size: 15px; z-index: 1; pointer-events: none; }
  #legend { position: absolute; right: 12px; top: 10px; z-index: 2; font-size: 12px; padding: 4px 8px;
            background: __LEGENDBG__; max-height: 45%; overflow-y: auto; min-width: 120px; }
  #legend:empty { display: none; }
  #legend div { display: flex; align-items: center; gap: 6px; line-height: 20px; }
  #legend span { width: 14px; height: 10px; display: inline-block; flex: none; }
  #legend .g, #legend .t { font-weight: 600; } #legend .in, #legend summary { padding-left: 14px; }
  #legend .off { opacity: 0.4; } #legend summary { cursor: pointer; line-height: 20px; }
  #player { position: absolute; left: 104px; bottom: 12px; z-index: 2; display: none; align-items: center;
            gap: 10px; background: __LEGENDBG__; padding: 6px 10px; font-size: 13px; }
  #player button { font: inherit; color: inherit; background: white; border: 1px solid #c8d4e3;
                   border-radius: 4px; padding: 3px 10px; cursor: pointer; }
  #view { position: absolute; inset: 0; }
  .vtk-axes { position: absolute; left: 8px; bottom: 10px; width: __AXSIZE__px; height: __AXSIZE__px;
              z-index: 2; pointer-events: none; }
</style>
__SCRIPTS__
</head><body>
<div id="title">__TITLE__</div><div id="legend"></div>__COLORBAR__
<div id="player"><button id="play">Play</button><input id="frame" type="range" min="0" step="1">
<span id="flabel"></span></div><div id="view"></div>
<div class="vtk-axes" data-view="mv-standalone-view"></div>
<script>__LIB__</script>
<script>__AXES__</script>
<script>
(function () {
  var spec = window.__mvSpec = __SPEC__;
  var V = window.dash_vtk, h = React.createElement;
  document.getElementById("legend").innerHTML = spec.legend_html || "";
  var all = {};
  spec.layers.forEach(function (L) { all[L.key] = L.payload; });
  var root = document.getElementById("view"), rr = ReactDOM.createRoot ? ReactDOM.createRoot(root) : null;
  var nrender = 0;
  var render = function (f) {
    var kids = [
      h(V.GeometryRepresentation, {key: "panes", property: spec.panes.property},
        h(V.PolyData, {points: spec.panes.points, polys: spec.panes.polys})),
      h(V.GeometryRepresentation, {key: "frame", showCubeAxes: true, cubeAxesStyle: spec.frame.axes},
        h(V.PolyData, {points: spec.frame.points})),
      h(V.GeometryRepresentation, {key: "margin"}, h(V.PolyData, {points: spec.margin}))];
    spec.layers.forEach(function (L) {
      var st = window.__mv.state(all, L.key, f, null);
      if (!st) { return; }
      if (L.kind === "volume") {
        kids.push(h(V.VolumeRepresentation, {key: L.key, property: L.property, mapper: L.mapper,
                    colorDataRange: [0, 255]}, h(V.Volume, {state: st})));
      } else {
        kids.push(h(V.GeometryRepresentation, {key: L.key, property: L.property,
                    mapper: {interpolateScalarsBeforeMapping: false}}, h(V.Mesh, {state: st})));
      }
    });
    nrender += 1;                    // vtk.js does not redraw a volume on new data by itself
    var tree = h(V.View, {id: "mv-standalone-view", background: spec.background, cameraPosition: spec.camera,
                          cameraViewUp: [0, 0, 1], style: {width: "100%", height: "100%"},
                          triggerRender: nrender}, kids);
    if (rr) { rr.render(tree); } else { ReactDOM.render(tree, root); }
  };
  var frames = spec.frames || [], labels = spec.frame_labels || [], cur = spec.frame_index || 0;
  render(cur);
  if (frames.length > 1) {
    var pl = document.getElementById("player"), sl = document.getElementById("frame"),
        lab = document.getElementById("flabel"), btn = document.getElementById("play"), timer = null;
    pl.style.display = "flex"; sl.max = labels.length - 1; sl.value = cur; lab.textContent = labels[cur];
    var show = function (k) { cur = k; sl.value = k; lab.textContent = labels[k]; render(k); };
    sl.oninput = function () { show(parseInt(sl.value, 10)); };
    btn.onclick = function () {
      if (timer) { clearInterval(timer); timer = null; btn.textContent = "Play"; return; }
      btn.textContent = "Pause";
      timer = setInterval(function () { var i = frames.indexOf(cur);
                                        show(frames[(i + 1) % frames.length]); }, spec.interval || 400);
    };
  }
})();
</script></body></html>
"""


def standalone_html(scene: Scene, layers: Sequence[LayerSpec], payloads: Dict[str, dict],
                    title: str, camera=None, legend_html: str = "", colorbar=None,
                    frame: int = 0, play_frames: Sequence[int] = (), frame_labels=(),
                    interval_ms: int = 400) -> str:
    """One HTML file, no server, works offline; drawn by the same vtk.js code as Dash."""
    spec = scene.static_spec()
    spec["camera"] = camera or scene.camera_for((0, 0, 1))
    spec["layers"] = [{"key": L.key, "kind": L.kind, "property": L.property, "mapper": L.mapper,
                       "payload": payloads[L.key]} for L in layers if L.key in payloads]
    spec["legend_html"] = legend_html
    spec["frame_index"] = int(frame)          # ("frame" is the cube-axes box)
    spec["frames"] = list(play_frames)
    spec["frame_labels"] = list(frame_labels)
    spec["interval"] = int(interval_ms)

    def tag(js):
        return "<script>" + js.replace("</script", "<\\/script") + "</script>"
    scripts = [tag(js) for js in _react_assets()]
    scripts.append(tag(_asset("async-ReactVTK.js")))      # lazily loaded chunk first
    scripts.append(tag(_asset("dash_vtk.min.js")))
    th = scene.theme
    esc = _html.escape(title)
    page = _PAGE
    for k, v in (("__PAPER__", th["paper"]), ("__FAMILY__", th["family"]),
                 ("__FONT__", th["font"]), ("__LEGENDBG__", th["legend_bg"]),
                 ("__TITLE__", esc)):
        page = page.replace(k, v)
    page = page.replace("__COLORBAR__", tree_to_html(colorbar_tree(colorbar, th)))
    page = page.replace("__SCRIPTS__", "\n".join(scripts))
    page = page.replace("__LIB__", STATE_LIB_JS).replace("__AXSIZE__", str(AXES_SIZE))
    page = page.replace("__AXES__", AXES_JS.replace("</script", "<\\/script"))
    return page.replace("__SPEC__", json.dumps(spec).replace("</", "<\\/"))
