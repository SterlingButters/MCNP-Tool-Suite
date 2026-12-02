"""
3D mesh views rendered by vtk.js -- inside Dash (dash-vtk) or as a standalone HTML file.

    view = MeshView(mesh)
    app.layout = html.Div(view.component(id="view"))           # a dash_vtk.View
    # in a callback: Output("view-mesh", "state")  ->  view.state(normal, fraction)
    view.write_html("cut.html", normal=(0, 0, 1), fraction=0.5)

Why vtk.js: the browser draws the triangles on the GPU from compact binary arrays, so
meshes with millions of faces stay smooth to rotate, and a new cut only has to send the
faces that are visible.  Plotly's Mesh3d works on JSON lists and slows down long before.

What is drawn
-------------
A *cut* keeps the tets whose centroid lies on the negative side of a plane
n . x <= d and shows the boundary of what is kept: the outer surfaces of the regions on
that side plus the exposed tets on the cut, each face coloured by its region -- the
"guts" of the mesh, element by element.  ``fraction`` places the plane along its normal:
0 = everything cut away, 1 = nothing cut.

The look follows Plotly's default 3D scene: white page, light blue-grey back walls, white
grid lines, dark blue-grey labels, and the same region colours as ``mesh.plot()``.  Back
walls are flat squares facing into the box with back-face culling, so -- as in Plotly --
whichever walls are behind the mesh are the ones you see, from any viewing angle.
"""
from __future__ import annotations

import base64
import json

import numpy as np

from .plot import region_color

# Plotly's default ("plotly" template) 3D scene
THEME = {
    "paper": "#ffffff",          # page / view background
    "pane": "#E5ECF6",           # back walls of the scene box
    "font": "#2a3f5f",           # axis titles and tick labels
    "family": '"Open Sans", verdana, arial, sans-serif',
    "edges": "#33415c",          # element edges (a dark blue-grey, softer than black)
    "legend_bg": "rgba(255,255,255,0.8)",
}


def _rgb(color):
    c = color.lstrip("#")
    return [int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]


def _b64(a):
    """A numpy array as a vtk.js typed array (base64), the compact form dash-vtk takes."""
    a = np.ascontiguousarray(a)
    return {"bvals": base64.b64encode(a.tobytes()).decode("ascii"), "dtype": str(a.dtype),
            "shape": list(a.shape)}


class MeshView:
    """Fast plane cuts of a tet mesh for vtk.js.

    The face adjacency of the mesh is computed once here; every cut afterwards is a few
    vectorized operations (about 0.1-0.5 s for a few million tets)."""

    def __init__(self, mesh, color_by=None, edges=None, theme=None):
        """color_by: "material" (regions with the same material share a colour -- the
        default when materials are set) or "region".  edges: draw element edges (default:
        when the uncut mesh shows fewer than 40,000 faces; denser views turn grey)."""
        self.mesh = mesh
        self.theme = {**THEME, **(theme or {})}
        P = np.asarray(mesh.points, float)
        T = np.asarray(mesh.tets, np.int64)
        self.P = P.astype(np.float32)
        # every face once, oriented outward from its first tet t0; t1 = tet on the other
        # side (-1 on the outer boundary)
        F = np.concatenate([T[:, [1, 2, 3]], T[:, [0, 3, 2]], T[:, [0, 1, 3]], T[:, [0, 2, 1]]])
        owner = np.tile(np.arange(T.shape[0]), 4)
        key = np.sort(F, axis=1)
        if P.shape[0] < (1 << 21):                        # pack the sorted face into one int64
            k1 = (key[:, 0] << 42) | (key[:, 1] << 21) | key[:, 2]
            order = np.argsort(k1, kind="stable")
            ks1 = k1[order]
            dup = np.zeros(order.size, bool)
            dup[1:] = ks1[1:] == ks1[:-1]                 # second copy of a shared face
        else:
            order = np.lexsort(key.T[::-1])
            ks = key[order]
            dup = np.zeros(order.size, bool)
            dup[1:] = np.all(ks[1:] == ks[:-1], axis=1)
        first = order[~dup]
        partner = np.full(order.size, -1, np.int64)
        partner[np.flatnonzero(dup) - 1] = owner[order[dup]]
        self.F = F[first].astype(np.int32)
        self.t0 = owner[first].astype(np.int32)
        self.t1 = partner[~dup].astype(np.int32)
        self.C = P[T].mean(1).astype(np.float32)          # tet centroids
        mats = list(mesh.region_materials or [])
        if color_by is None:
            color_by = "material" if any(m is not None for m in mats) else "region"
        if color_by == "material":
            labels = [m if m is not None else n for m, n in
                      zip(mats or [None] * len(mesh.region_names), mesh.region_names)]
            groups = list(dict.fromkeys(labels))            # first-appearance order
            gid = np.array([groups.index(m) for m in labels])
        elif color_by == "region":
            groups, gid = list(mesh.region_names), np.arange(len(mesh.region_names))
        else:
            raise ValueError("color_by must be 'material' or 'region'")
        self.groups = [str(g) for g in groups]
        self.grouped = color_by == "material"
        self.part_group = gid                              # part (region-1) -> group
        self.part_color = [region_color(int(g)) for g in gid]
        pal = np.array([_rgb(region_color(i)) for i in range(len(groups))])
        self.treg = np.asarray(mesh.region, np.int64)
        self.tcolor = np.round(255 * pal[gid[self.treg - 1]]).astype(np.uint8)
        self.lo, self.hi = P.min(0), P.max(0)
        if edges is None:
            edges = int(np.sum(self.t1 < 0)) < 40000
        self.edges = edges

    # ------------------------------------------------------------------ data
    def plane(self, normal, fraction):
        """Unit normal and offset d of the cut plane n . x = d at ``fraction`` of the mesh
        extent along n.  Returns (n, d, dmin, dmax)."""
        n = np.asarray(normal, float)
        ln = np.linalg.norm(n)
        n = n / ln if ln > 0 else np.array([0.0, 0.0, 1.0])
        corners = np.array([[x, y, z] for x in (self.lo[0], self.hi[0])
                            for y in (self.lo[1], self.hi[1]) for z in (self.lo[2], self.hi[2])])
        s = corners @ n
        dmin, dmax = float(s.min()), float(s.max())
        f = float(np.clip(fraction, 0.0, 1.0))
        return n, dmin + f * (dmax - dmin), dmin, dmax

    def faces(self, normal=(0, 0, 1), fraction=1.0, hidden=()):
        """Visible faces of a cut: (faces (m,3) into mesh.points, RGB colours (m,3)).
        ``hidden``: part numbers (1-based regions) left out, so what they enclose shows."""
        n, d, _, dmax = self.plane(normal, fraction)
        if fraction >= 1.0:
            d = dmax + 1.0                                # keep everything
        kept = self.C @ n.astype(np.float32) <= d
        if len(hidden):
            show = np.ones(len(self.mesh.region_names) + 1, bool)
            show[np.asarray(list(hidden), np.int64)] = False
            kept &= show[self.treg]
        k0 = kept[self.t0]
        k1 = np.zeros_like(k0)
        has1 = self.t1 >= 0
        k1[has1] = kept[self.t1[has1]]
        a = k0 & ~k1                                      # as stored: outward from t0
        b = k1 & ~k0                                      # seen from t1: reverse it
        F = np.concatenate([self.F[a], self.F[b][:, ::-1]])
        col = np.concatenate([self.tcolor[self.t0[a]], self.tcolor[self.t1[b]]])
        return F, col

    def state(self, normal=(0, 0, 1), fraction=1.0, hidden=()):
        """The ``state`` of the ``dash_vtk.Mesh`` showing this cut (binary arrays)."""
        F, col = self.faces(normal, fraction, hidden)
        if F.shape[0] == 0:
            # nothing visible: vtk.js ignores an update without triangles (it would keep
            # showing the old picture), so send one zero-area triangle instead, coloured
            # like the back walls so its single pixel disappears
            F = np.zeros((1, 3), np.int32)
            col = np.round(255 * np.array([_rgb(self.theme["pane"])])).astype(np.uint8)
        used = np.zeros(self.P.shape[0], bool)
        used[F.ravel()] = True
        remap = np.cumsum(used, dtype=np.int64) - 1
        polys = np.empty((F.shape[0], 4), np.int32)
        polys[:, 0] = 3
        polys[:, 1:] = remap[F]
        return {"mesh": {"points": _b64(self.P[used].ravel()), "polys": _b64(polys.ravel())},
                "field": {"name": "region colour", "values": _b64(col.ravel()),
                          "numberOfComponents": 3, "type": "Uint8Array",
                          "location": "CellData", "dataRange": [0, 255]}}

    # ------------------------------------------------------------------ scene
    def _box(self):
        """Scene box: the mesh bounds with a small margin (like Plotly's autorange)."""
        pad = 0.04 * (self.hi - self.lo) + 1e-9
        return self.lo - pad, self.hi + pad

    def _panes(self):
        """Six walls just outside the box, each facing inward: with back-face culling only
        the walls behind the mesh are drawn."""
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
                if side == 1:                             # normal must point inward
                    q = q[::-1]
                base = len(pts)
                pts.extend(q)
                polys.extend([4, base, base + 1, base + 2, base + 3])
        return np.array(pts).ravel().tolist(), polys

    def _margin(self):
        """Corner points of a box 20% larger than the scene: drawn as nothing, but they make
        the camera fit leave room for the axis labels."""
        lo, hi = self._box()
        c, r = (lo + hi) / 2, (hi - lo) / 2 * 1.2
        return [v for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)
                for v in (c + r * np.array([x, y, z])).tolist()]

    def _frame(self):
        lo, hi = self._box()
        return [c for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])
                for c in (x, y, z)]

    def _axes_style(self):
        th = self.theme
        unit = self.mesh.unit
        return {"axisLabels": [f"x ({unit})", f"y ({unit})", f"z ({unit})"], "gridLines": True,
                "axisTextStyle": {"fontColor": th["font"], "fontFamily": th["family"],
                                  "fontStyle": "normal", "fontSize": 16},
                "tickTextStyle": {"fontColor": th["font"], "fontFamily": th["family"],
                                  "fontStyle": "normal", "fontSize": 12}}

    def _mesh_property(self):
        return {"interpolation": 0,                       # flat shading: one shade per face
                "edgeVisibility": bool(self.edges), "edgeColor": _rgb(self.theme["edges"]),
                "lineWidth": 1, "ambient": 0.25, "diffuse": 0.8, "specular": 0.05}

    @staticmethod
    def camera_for(normal):
        """A viewing direction that looks at the cut face (which faces +normal), from a bit
        above and to the side, like Plotly's default view."""
        n = np.asarray(normal, float)
        n = n / (np.linalg.norm(n) or 1.0)
        c = n + 0.6 * np.array([1.0, 1.0, 1.0]) / np.sqrt(3)
        if np.linalg.norm(np.cross(c, [0, 0, 1])) < 1e-3 * np.linalg.norm(c):
            c = c + np.array([0.3, 0.3, 0.0])
        return (c / np.linalg.norm(c) * 2.2).tolist()

    def legend(self):
        """Legend entries: [(group name or None, colour, [(part number, part name), ...])].
        Parts are grouped by material when the view is coloured by material."""
        names = [str(n) for n in self.mesh.region_names]
        if not self.grouped:
            return [(None, None, [(r + 1, names[r]) for r in range(len(names))])]
        return [(g, region_color(i),
                 [(r + 1, names[r]) for r in np.flatnonzero(self.part_group == i)])
                for i, g in enumerate(self.groups)]

    def scene_spec(self, normal=(0, 0, 1), fraction=1.0, camera=None, hidden=()):
        """Everything the page needs, as plain data (used by both renderers)."""
        th = self.theme
        pane_pts, pane_polys = self._panes()
        return {"background": _rgb(th["paper"]), "camera": camera or self.camera_for(normal),

                "panes": {"points": pane_pts, "polys": pane_polys,
                          "property": {"color": _rgb(th["pane"]), "backfaceCulling": True,
                                       "lighting": False}},
                "frame": {"points": self._frame(), "axes": self._axes_style()},
                "margin": self._margin(),
                "mesh": {"state": self.state(normal, fraction, hidden),
                         "property": self._mesh_property()}}

    def component(self, id="tetforge-view", normal=(0, 0, 1), fraction=1.0, camera=None,
                  style=None):
        """A ``dash_vtk.View`` with the cut mesh.  Update ``f"{id}-mesh"`` ``state`` in a
        callback to move the cut (see examples/dash_view.py)."""
        import dash_vtk
        from dash import dcc, html
        s = self.scene_spec(normal, fraction, camera)
        th = self.theme
        legend = [self._legend_component(id), dcc.Store(id=f"{id}-hidden", data=[]),
                  dcc.Store(id=f"{id}-legend-event"), dcc.Store(id=f"{id}-legend-seen"),
                  dcc.Store(id=f"{id}-axes-on", data=1), dcc.Store(id=f"{id}-axes-done")]
        view = dash_vtk.View(
            id=id, background=s["background"], cameraPosition=s["camera"],
            cameraViewUp=[0, 0, 1], style={"width": "100%", "height": "100%"},
            children=[
                dash_vtk.GeometryRepresentation(
                    id=f"{id}-panes", property=s["panes"]["property"],
                    children=[dash_vtk.PolyData(points=s["panes"]["points"],
                                                polys=s["panes"]["polys"])]),
                dash_vtk.GeometryRepresentation(
                    id=f"{id}-frame", showCubeAxes=True, cubeAxesStyle=s["frame"]["axes"],
                    children=[dash_vtk.PolyData(points=s["frame"]["points"])]),
                dash_vtk.GeometryRepresentation(
                    id=f"{id}-margin", children=[dash_vtk.PolyData(points=s["margin"])]),
                dash_vtk.GeometryRepresentation(
                    id=f"{id}-rep", property=s["mesh"]["property"],
                    mapper={"interpolateScalarsBeforeMapping": False},
                    children=[dash_vtk.Mesh(id=f"{id}-mesh", state=s["mesh"]["state"])]),
            ])
        axes = html.Div(className="vtk-axes", **{"data-view": id},
                        style={"position": "absolute", "left": "8px", "bottom": "10px",
                               "width": f"{AXES_SIZE}px", "height": f"{AXES_SIZE}px",
                               "zIndex": 1, "pointerEvents": "none", "fontFamily": th["family"]})
        return html.Div(legend + [view, axes], style={"position": "relative", "width": "100%",
                                                      "height": "100%", **(style or {})})

    # ------------------------------------------------------------------ legend
    def _legend_style(self):
        th = self.theme
        return {"position": "absolute", "top": "10px", "right": "12px", "zIndex": 1,
                "maxHeight": "calc(100% - 20px)", "overflowY": "auto", "minWidth": "120px",
                "background": th["legend_bg"], "padding": "4px 8px",
                "fontFamily": th["family"], "fontSize": "12px", "color": th["font"]}

    @staticmethod
    def _row_style(hidden, indent=False, bold=False):
        return {"display": "flex", "alignItems": "center", "gap": "6px", "lineHeight": "20px",
                "cursor": "pointer", "userSelect": "none", "opacity": 0.4 if hidden else 1,
                "paddingLeft": "14px" if indent else 0, "fontWeight": 600 if bold else 400}

    def _legend_component(self, id):
        """Plotly-style legend: click a part to hide / show it, double-click it to show
        only that part (double-click again to show everything); when parts are grouped by
        material, the material entry does the same for all of its parts.  It scrolls, so any
        number of parts fits; long groups start folded (click the count to unfold)."""
        from dash import html
        sw = {"width": "14px", "height": "10px", "flex": "none"}
        rows = []
        for gi, (gname, gcol, parts) in enumerate(self.legend()):
            items = [html.Div(id={"type": f"{id}-part", "index": int(r)},
                              style=self._row_style(False, indent=gname is not None),
                              children=[html.Span(style={**sw, "background": self.part_color[r - 1]}),
                                        name]) for r, name in parts]
            if gname is None:
                rows += items
                continue
            rows.append(html.Div(id={"type": f"{id}-group", "index": gi},
                                 style=self._row_style(False, bold=True),
                                 children=[html.Span(style={**sw, "background": gcol}), gname]))
            if len(parts) > 12:
                rows.append(html.Details(open=False, children=[
                    html.Summary(f"{len(parts)} parts", style={"cursor": "pointer",
                                                               "paddingLeft": "14px",
                                                               "lineHeight": "20px"})] + items))
            else:
                rows += items
        return html.Div(id=f"{id}-legend", style=self._legend_style(), children=rows)

    def register_legend(self, app, id="tetforge-view"):
        """Wire the legend clicks of ``component(id)`` into ``app``: they update the list
        of hidden parts in ``f"{id}-hidden"`` (a dcc.Store) and grey out hidden entries.
        Feed that store to the cut callback: ``view.state(normal, fraction, hidden)``.
        Also installs the orientation axes (bottom left) that turn with the camera."""
        from dash import ALL, Input, Output, State, no_update
        groups = self.legend()
        app.clientside_callback("function (x) {\n" + AXES_JS + "\nreturn x;\n}",
                                Output(f"{id}-axes-done", "data"), Input(f"{id}-axes-on", "data"))

        # In the browser: tell single from double clicks the way Plotly does -- a click
        # waits briefly; a second click on the same entry in that time means "isolate".
        app.clientside_callback(_LEGEND_CLICKS.replace("__STORE__", f"{id}-legend-event"),
                                Output(f"{id}-legend-event", "data", allow_duplicate=True),
                                Input({"type": f"{id}-part", "index": ALL}, "n_clicks"),
                                Input({"type": f"{id}-group", "index": ALL}, "n_clicks"),
                                prevent_initial_call=True)
        n_parts = len(self.mesh.region_names)

        # On the server, only on clicks: updating the legend while the page loads would
        # disturb vtk.js's first camera fit
        @app.callback(Output(f"{id}-hidden", "data"),
                      Output({"type": f"{id}-part", "index": ALL}, "style"),
                      Output({"type": f"{id}-group", "index": ALL}, "style"),
                      Output(f"{id}-legend-seen", "data"),
                      Input(f"{id}-legend-event", "data"),
                      State(f"{id}-legend-seen", "data"),
                      State(f"{id}-hidden", "data"),
                      State({"type": f"{id}-part", "index": ALL}, "id"),
                      State({"type": f"{id}-group", "index": ALL}, "id"),
                      prevent_initial_call=True)
        def _legend(ev, seen, hidden, part_ids, group_ids):
            # Dash can deliver the same event twice; act on each one once
            if not ev or ev.get("t") == seen:
                return no_update, no_update, no_update, no_update
            hidden = set(hidden or [])
            if ev:
                if ev["type"] == f"{id}-part":
                    members = {ev["index"]}
                else:
                    members = {r for r, _ in groups[ev["index"]][2]}
                if ev["action"] == "isolate":
                    everything = set(range(1, n_parts + 1))
                    shown = everything - hidden
                    hidden = set() if shown == members else everything - members
                elif ev["type"] == f"{id}-part":
                    hidden ^= members
                else:
                    hidden = hidden - members if members <= hidden else hidden | members
            ps = [self._row_style(p["index"] in hidden, indent=self.grouped) for p in part_ids]
            gs = [self._row_style({r for r, _ in groups[g["index"]][2]} <= hidden, bold=True)
                  for g in group_ids]
            return sorted(hidden), ps, gs, ev["t"]

    def _legend_html(self, hidden=()):
        """Static legend for the standalone page (hidden parts greyed)."""
        import html as _h
        h = set(hidden)
        out = []
        for gname, gcol, parts in self.legend():
            if gname is not None:
                off = {r for r, _ in parts} <= h
                out.append(f'<div class="g{" off" if off else ""}"><span style="background:{gcol}">'
                           f'</span>{_h.escape(gname)}</div>')
            items = "".join(f'<div class="p{" in" if gname is not None else ""}'
                            f'{" off" if r in h else ""}"><span style="background:'
                            f'{self.part_color[r - 1]}"></span>{_h.escape(n)}</div>'
                            for r, n in parts)
            if gname is not None and len(parts) > 12:
                out.append(f'<details><summary>{len(parts)} parts</summary>{items}</details>')
            else:
                out.append(items)
        return "".join(out)

    # ------------------------------------------------------------------ export
    def write_html(self, path, normal=(0, 0, 1), fraction=1.0, title=None, camera=None,
                   hidden=()):
        """Standalone HTML of a cut: one file, no server, works offline.  It is rendered by
        the same vtk.js code as the Dash view (bundled from dash-vtk), so it looks the same
        and can be rotated and zoomed."""
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.html(normal, fraction, title, camera, hidden))
        return path

    def html(self, normal=(0, 0, 1), fraction=1.0, title=None, camera=None, hidden=()):
        spec = self.scene_spec(normal, fraction, camera, hidden)
        spec["legend_html"] = self._legend_html(hidden)
        n, d, _, _ = self.plane(normal, fraction)
        title = title or (f"{self.mesh.tets.shape[0]:,} tets - cut "
                          f"{n[0]:.3g} x + {n[1]:.3g} y + {n[2]:.3g} z = {d:.4g} {self.mesh.unit}")
        return _standalone_page(spec, title, self.theme)


# Clientside: one legend event per click or double-click, {action, type, index}, posted to
# the event store with set_props from a short timer (a click waits ~0.35 s to see whether a
# second one follows), so later clicks never cancel earlier ones.
_LEGEND_CLICKS = """
function () {
    var dc = window.dash_clientside, cc = dc.callback_context;
    var trig = (cc.triggered || [])[0];
    if (!trig || !trig.value) { return dc.no_update; }
    var key = trig.prop_id.slice(0, trig.prop_id.lastIndexOf("."));
    var id = JSON.parse(key), store = "__STORE__";
    var st = window.__tetforgeLegend = window.__tetforgeLegend || {};
    var post = function (action, ev) {
        dc.set_props(store, {data: {action: action, type: ev.type, index: ev.index,
                                    t: Date.now() + Math.random()}});
    };
    var counts = st.counts = st.counts || {};
    var jump = trig.value - (counts[key] || 0);       // a fast double-click arrives as one
    counts[key] = trig.value;                         // update with n_clicks up by 2
    if (jump <= 0) { return dc.no_update; }           // re-run without a new click
    var p = st[store];
    if (p) { clearTimeout(p.timer); st[store] = null; }
    if (jump >= 2 || (p && p.key === key)) { post("isolate", id); return dc.no_update; }
    if (p) { post("toggle", p.id); }                 // a different entry: finish that one
    var q = {key: key, id: id};
    q.timer = setTimeout(function () { st[store] = null; post("toggle", id); }, 350);
    st[store] = q;
    return dc.no_update;
}
"""


# Orientation axes: an x / y / z triad (bottom left) that turns with the camera.  dash-vtk
# 0.0.9 has no orientation widget, so it is an SVG overlay that finds the View's React
# component from the View's DOM node and redraws on the camera's Modified events (the same
# code as mcnpviz.scene.AXES_JS).
AXES_SIZE = 88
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


# ============================================================================ standalone page
def _asset(name):
    import os

    import dash_vtk
    with open(os.path.join(os.path.dirname(dash_vtk.__file__), name), encoding="utf-8") as f:
        return f.read()


def _react_assets():
    """Babel polyfill, React, ReactDOM and prop-types as shipped with Dash (what dash-vtk
    runs on inside a Dash app)."""
    import glob
    import os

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
  #legend { position: absolute; right: 12px; top: 10px; z-index: 1; font-size: 12px; padding: 4px 8px;
            background: __LEGENDBG__; max-height: calc(100% - 20px); overflow-y: auto; min-width: 120px; }
  #legend div { display: flex; align-items: center; gap: 6px; line-height: 20px; }
  #legend span { width: 14px; height: 10px; display: inline-block; flex: none; }
  #legend .g { font-weight: 600; } #legend .in, #legend summary { padding-left: 14px; }
  #legend .off { opacity: 0.4; } #legend summary { cursor: pointer; line-height: 20px; }
  #view { position: absolute; inset: 0; }
  .vtk-axes { position: absolute; left: 8px; bottom: 10px; width: 88px; height: 88px; z-index: 1;
              pointer-events: none; }
</style>
__SCRIPTS__
</head><body>
<div id="title">__TITLE__</div><div id="legend"></div><div id="view"></div>
<div class="vtk-axes" data-view="tetforge-standalone-view"></div>
<script>__AXES__</script>
<script>
(function () {
  var spec = __SPEC__;
  var V = window.dash_vtk, h = React.createElement;
  document.getElementById("legend").innerHTML = spec.legend_html;
  var tree = h(V.View, {id: "tetforge-standalone-view", background: spec.background,
                        cameraPosition: spec.camera, cameraViewUp: [0, 0, 1],
                        style: {width: "100%", height: "100%"}},
    h(V.GeometryRepresentation, {property: spec.panes.property},
      h(V.PolyData, {points: spec.panes.points, polys: spec.panes.polys})),
    h(V.GeometryRepresentation, {showCubeAxes: true, cubeAxesStyle: spec.frame.axes},
      h(V.PolyData, {points: spec.frame.points})),
    h(V.GeometryRepresentation, {}, h(V.PolyData, {points: spec.margin})),
    h(V.GeometryRepresentation, {property: spec.mesh.property,
                                 mapper: {interpolateScalarsBeforeMapping: false}},
      h(V.Mesh, {state: spec.mesh.state})));
  var root = document.getElementById("view");
  if (ReactDOM.createRoot) { ReactDOM.createRoot(root).render(tree); } else { ReactDOM.render(tree, root); }
})();
</script></body></html>
"""


def _standalone_page(spec, title, theme):
    def tag(js):
        return "<script>" + js.replace("</script", "<\\/script") + "</script>"
    scripts = [tag(js) for js in _react_assets()]
    # the lazily loaded vtk.js chunk goes first, so dash-vtk finds it already installed
    scripts.append(tag(_asset("async-ReactVTK.js")))
    scripts.append(tag(_asset("dash_vtk.min.js")))
    esc = title.replace("&", "&amp;").replace("<", "&lt;")
    page = _PAGE
    for k, v in (("__PAPER__", theme["paper"]), ("__FAMILY__", theme["family"]),
                 ("__FONT__", theme["font"]), ("__LEGENDBG__", theme["legend_bg"]),
                 ("__TITLE__", esc)):
        page = page.replace(k, v)
    page = page.replace("__SCRIPTS__", "\n".join(scripts))
    page = page.replace("__AXES__", AXES_JS.replace("</script", "<\\/script"))
    return page.replace("__SPEC__", json.dumps(spec))
