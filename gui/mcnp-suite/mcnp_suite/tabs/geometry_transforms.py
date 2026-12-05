"""Geometry tab › Transformations: move a cell (TRCL), a filled cell's universe (the
transformation on its FILL=u) or a TR card by a displacement and
rotations about the global x, y and z axes. The 3×3 matrix (cosines and the angles MCNP
writes with ``*``) and a view of the moved axes against the global ones follow the
controls; Apply writes the card, Copy, moved adds ``n LIKE cell BUT *TRCL=(…)``. The
cards are written by ``geometry.transforms``."""
from __future__ import annotations

import math

import numpy as np
from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..geometry import transforms as T
from ..ui import drawn, plots, widgets
from ..ui.widgets import GRAPH_CONFIG, HIDE

VIEW = "view-Geometry"
ANGLES = ("tr-ax", "tr-ay", "tr-az")
MOVES = ("tr-dx", "tr-dy", "tr-dz")
AXIS_COLORS = ("#e34948", "#1baf7a", "#2a78d6")        # x', y', z' (red, green, blue)


def _slider(id_, axis):
    return html.Div([
        html.Span(f"about {axis}", className="muted tr-label"),
        html.Div(dcc.Slider(id=id_, min=-180, max=180, step=0.01, value=0, updatemode="drag",
                            marks={v: f"{v}°" for v in (-180, -90, 0, 90, 180)},
                            allow_direct_input=True), className="grow"),
    ], className="row tr-slider")


def section():
    """The Transformations section of the Geometry tab."""
    moves = html.Div([html.Span("Displacement (cm)", className="muted tr-label")] + [
        html.Label([html.Span(a, className="muted"),
                    dcc.Input(id=i, type="number", value=0, step="any", debounce=True,
                              placeholder=a, className="num tr-move")],
                   className="row tight", title=f"{a} of the moved origin")
        for i, a in zip(MOVES, T.AXES)], className="row")
    return widgets.section(
        "Transformations",
        html.Div("Move a cell (TRCL on its card: the cell and what fills it), what fills a "
                 "cell (its FILL=u (…): the universe inside a cell that stays put) or a TR "
                 "card (used by surfaces, TRCL=n and FILL): a displacement, then rotations "
                 "about the global x, then y, then z axes. The matrix and the axes follow "
                 "the controls; Apply writes the card.", className="hint"),
        html.Div([
            dcc.RadioItems(id="tr-what", value="cell", inline=True, className="segmented",
                           options=[{"label": "A cell (TRCL)", "value": "cell"},
                                    {"label": "What fills a cell (FILL)", "value": "fill"},
                                    {"label": "A TR card", "value": "tr"}]),
            dcc.Dropdown(id="tr-target", options=[], value=None, clearable=False,
                         placeholder="pick one", className="grow"),
        ], className="row"),
        html.Div(id="tr-note", className="muted status-line"),
        moves,
        html.Div("Rotation (degrees), applied about x, then y, then z",
                 className="muted top-gap"),
        *[_slider(i, a) for i, a in zip(ANGLES, T.AXES)],
        html.Div([
            html.Div(id="tr-matrix", className="tr-matrix"),
            html.Div([
                dcc.Graph(id="tr-view", config={**GRAPH_CONFIG, "displayModeBar": False},
                          className="tr-view"),
                html.Div("grey: the global axes · coloured: the moved axes x′ y′ z′ · "
                         "dashed: the displacement (drag to turn the view)", className="hint"),
            ]),
        ], className="tr-body"),
        html.Code(id="tr-card", className="tr-card"),
        html.Div([
            html.Button("Apply", id="tr-apply", className="primary", disabled=True,
                        title="write the card as shown"),
            html.Button("Copy, moved", id="tr-copy", disabled=True,
                        title="a new cell n LIKE cell BUT *TRCL=(…): the cell as shown, "
                              "the original left where it is"),
        ], className="row top-gap"),
        html.Div(id="tr-msg", className="status-line"),
        dcc.Store(id="tr-loaded"), drawn.store("tr-target-drawn"), drawn.store("tr-preview-drawn"),
        id="tr-section")


# ------------------------------------------------------------------ the picker
def _cell_label(cid, rec, trs):
    if rec["kind"] == "tr":
        return f"cell {cid} · TRCL={rec['tr']} (TR{rec['tr']})"
    if rec["kind"] == "inline":
        return f"cell {cid} · " + ("TRCL ✕" if rec["error"] else "moved")
    return f"cell {cid}" + (f" · LIKE {rec['like']}" if rec.get("like") else "")


def _users(rec) -> str:
    parts = []
    for key, word in (("surfaces", "surface"), ("cells", "TRCL cell"), ("fills", "FILL cell")):
        ids = rec.get(key) or []
        if ids:
            more = f" …(+{len(ids) - 6})" if len(ids) > 6 else ""
            parts.append(f"{word}{'s' if len(ids) > 1 else ''} "
                         + ", ".join(map(str, ids[:6])) + more)
    return "; ".join(parts) or "not used"


@callback(Output("tr-target", "options"), Output("tr-target", "value"),
          Output("tr-target-drawn", "data"),
          Input(VIEW, "data"), Input("tr-what", "value"), State("editor", "value"),
          State("tr-target", "value"), State("tr-target-drawn", "data"),
          prevent_initial_call=True)
@drawn.view("value")
def targets(_view, what, text, current):
    """The deck's cells (moved ones marked) or its TR cards and a new one."""
    r = T.read(text or "")
    if what == "tr":
        opts = [{"label": f"TR{n} · {_users(rec)}" + (" · ✕" if rec["error"] else ""),
                 "value": f"tr:{n}"} for n, rec in sorted(r["trs"].items())]
        opts.append({"label": f"new TR{T.next_tr(text or '')}", "value": "tr:new"})
    elif what == "fill":
        filled = [(cid, rec["fill"]) for cid, rec in r["cells"].items()
                  if (rec.get("fill") or {}).get("u") is not None]
        opts = [{"label": _fill_label(cid, f), "value": f"fill:{cid}"} for cid, f in filled]
    else:
        opts = [{"label": _cell_label(cid, rec, r["trs"]), "value": f"cell:{cid}"}
                for cid, rec in r["cells"].items()]
    values = [o["value"] for o in opts]
    if current in values:
        return opts, no_update if ctx.triggered_id == VIEW else current
    if what == "fill":
        moved = [o["value"] for o, (_c, f) in zip(opts, filled) if f["kind"] != "none"]
    elif what == "cell":
        moved = [o["value"] for o, (cid, rec) in zip(opts, r["cells"].items())
                 if rec["kind"] != "none"]
    else:
        moved = []
    return opts, (moved[0] if moved else values[0]) if values else None


def _fill_label(cid, f) -> str:
    move = {"none": "", "tr": f" ({f['tr']}) · TR{f['tr']}",
            "inline": " (…) · ✕" if f["error"] else " (…) · moved"}[f["kind"]]
    return f"cell {cid} · FILL={f['u']}{move}"


def _target(text, target):
    """(kind, number, d, Q, note, problems) of the picked target as the deck has it."""
    if not target:
        return None
    kind, _, n = target.partition(":")
    r = T.read(text or "")
    if kind == "tr":
        num = T.next_tr(text or "") if n == "new" else int(n)
        rec = r["trs"].get(num)
        if rec is None:
            return "tr", num, np.zeros(3), np.eye(3), f"TR{num} is new: Apply adds it.", []
        note = f"TR{num}: {_users(rec)}."
        if rec["error"]:
            note = f"✕ TR{num}: {rec['error']}"
        return "tr", num, rec["d"], rec["Q"], note, []
    cid = int(n)
    rec = r["cells"].get(cid)
    if rec is None:
        return None
    if kind == "fill":
        f = rec.get("fill") or {}
        if f.get("u") is None:
            return None
        u = f["u"]
        if f["kind"] == "tr":
            note = (f"Universe {u} in cell {cid} is moved by TR{f['tr']}. Apply writes "
                    f"this fill's own (…); change TR{f['tr']} itself under A TR card.")
        elif f["kind"] == "inline":
            note = (f"✕ Cell {cid}'s FILL: {f['error']}" if f["error"] else
                    f"Universe {u} is moved inside cell {cid}.")
        else:
            note = f"Universe {u} sits in cell {cid} as it is."
        note += (" The displacement is where the universe's origin goes in the cell; "
                 "the cell's boundaries stay.")
        if f["error"] and f["kind"] == "tr":
            note = f"✕ {f['error']}"
        return "fill", cid, f["d"], f["Q"], note, []
    probs = T.problems(text or "", cid)
    if rec["kind"] == "tr":
        users = r["trs"].get(rec["tr"], {})
        note = (f"Cell {cid} uses TRCL={rec['tr']} (TR{rec['tr']}: {_users(users)}). "
                "Apply writes this cell's own *TRCL; change TR"
                f"{rec['tr']} itself under A TR card.")
    elif rec["kind"] == "inline":
        note = (f"✕ Cell {cid}'s TRCL: {rec['error']}" if rec["error"] else
                f"Cell {cid} is moved by its TRCL.")
    else:
        note = f"Cell {cid} is where its card puts it."
    if rec.get("filled"):
        note += " Its fill moves with it."
    return "cell", cid, rec["d"], rec["Q"], note, probs


def _key(t):
    """What the deck has for the target, to tell a deck change from a control change."""
    return [t[0], t[1], T.entries(t[2], t[3])] if t else None


@callback(*[Output(i, "value") for i in MOVES + ANGLES], Output("tr-note", "children"),
          Output("tr-loaded", "data"),
          Input("tr-target", "value"), Input(VIEW, "data"), State("editor", "value"),
          State("tr-loaded", "data"), prevent_initial_call=True)
def load(target, _view, text, loaded):
    """The controls set from the deck's card (a deck edit that leaves the card as it was
    leaves the controls alone)."""
    t = _target(text, target)
    if t is None:
        return (*([no_update] * 6), "", None)
    key = _key(t)
    note = [html.Span(t[4])] + [html.Div(f"⚠ {p}", className="warn") for p in t[5]]
    if ctx.triggered_id == VIEW and loaded == key:
        return (*([no_update] * 6), note, no_update)
    ax, ay, az = T.angles(t[3])
    return (*[float(T.num(v)) for v in t[2]], ax, ay, az, note, key)


# ------------------------------------------------------------------ the preview
def _f(v) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) else 0.0


def controls(dx, dy, dz, ax, ay, az):
    """(d, Q) from the controls (blank = 0)."""
    return np.array([_f(dx), _f(dy), _f(dz)]), T.rotation(_f(ax), _f(ay), _f(az))


def matrix_table(Q) -> html.Table:
    """Rows x', y', z' (the moved axes), columns x, y, z: the cosine and the angle."""
    head = html.Tr([html.Th("")] + [html.Th(a) for a in T.AXES])
    rows = []
    for k, a in enumerate(T.AXES):
        cells = []
        for j in range(3):
            c = float(Q[j, k])
            deg = math.degrees(math.acos(max(-1.0, min(1.0, c))))
            cells.append(html.Td([html.Span(f"{0.0 if abs(c) < 5e-13 else c:+.6f}"),
                                  html.Span(f"{T.num(deg)}°", className="muted")]))
        rows.append(html.Tr([html.Th(f"{a}′", style={"color": AXIS_COLORS[k]})] + cells))
    det = float(np.linalg.det(Q))
    return html.Div([
        html.Table([html.Thead(head), html.Tbody(rows)], className="mono"),
        html.Div(f"rows: the moved axes in global coordinates (cos, angle) · det {det:+.6f}",
                 className="hint"),
    ])


def _arrow(p0, p1, color, name, width=6, dash=None, show=True, label=None):
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    line = dict(type="scatter3d", mode="lines+text" if label else "lines",
                x=[p0[0], p1[0]], y=[p0[1], p1[1]], z=[p0[2], p1[2]],
                line=dict(color=color, width=width, dash=dash), name=name, showlegend=show,
                legendgroup=name, hoverinfo="skip",
                text=["", label] if label else None, textposition="top center",
                textfont=dict(color=color, size=13))
    v = p1 - p0
    n = float(np.linalg.norm(v))
    if n == 0:
        return [line]
    cone = dict(type="cone", x=[p1[0]], y=[p1[1]], z=[p1[2]], u=[v[0] / n], v=[v[1] / n],
                w=[v[2] / n], anchor="tip", sizemode="absolute", sizeref=0.12 * n,
                colorscale=[[0, color], [1, color]], showscale=False, hoverinfo="skip",
                legendgroup=name, name=name, showlegend=False)
    return [line, cone]


def view_figure(d, Q) -> dict:
    """The global axes (grey, at the origin) and the moved ones (coloured, at d), with the
    displacement dashed between the origins."""
    d = np.asarray(d, float)
    L = max(1.0, 0.45 * float(np.linalg.norm(d)))
    traces = []
    for k, a in enumerate(T.AXES):
        e = np.eye(3)[k] * L
        traces += _arrow([0, 0, 0], e, plots.MUTED, "global axes", width=4,
                         show=k == 0, label=a)
    for k, a in enumerate(T.AXES):
        traces += _arrow(d, d + L * Q[:, k], AXIS_COLORS[k], f"{a}′", label=f"{a}′")
    if np.linalg.norm(d) > 0:
        traces.append(dict(type="scatter3d", mode="lines", x=[0, d[0]], y=[0, d[1]],
                           z=[0, d[2]], line=dict(color=plots.INK, width=3, dash="dash"),
                           name="displacement", hoverinfo="skip"))
    pts = np.vstack([np.zeros(3), d, np.eye(3) * L, d + L * Q.T])
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    pad = 0.15 * max(float((hi - lo).max()), L)
    ax = lambda i, t: dict(range=[lo[i] - pad, hi[i] + pad], title=dict(text=""),
                           backgroundcolor="rgba(0,0,0,0)", gridcolor=plots.AXIS,
                           zerolinecolor=plots.AXIS, color=plots.MUTED, showspikes=False,
                           tickfont=dict(size=9), nticks=5)
    span = hi - lo + 2 * pad
    return dict(data=traces, layout=dict(
        height=300, margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor=plots.PAPER,
        font=dict(plots.FONT, color=plots.MUTED), uirevision="tr", showlegend=False,
        scene=dict(xaxis=ax(0, "x"), yaxis=ax(1, "y"), zaxis=ax(2, "z"),
                   aspectmode="manual", aspectratio=dict(x=span[0] / span.max(),
                                                         y=span[1] / span.max(),
                                                         z=span[2] / span.max()),
                   camera=dict(eye=dict(x=1.15, y=1.0, z=0.65)))))


def card_line(kind, num, d, Q, u=None) -> str:
    if kind == "fill":
        return f"cell {num} … {T.fill_text(u, d, Q)}"
    if kind == "tr":
        e = T.entries(d, Q)
        if T.is_identity(d, Q):
            return f"TR{num}: no move (removed unless something uses it)"
        return f"{'*' if len(e) > 3 else ''}TR{num} " + " ".join(e)
    if T.is_identity(d, Q):
        return f"cell {num}: no TRCL"
    return f"cell {num} … {T.card_text(d, Q)}"


@callback(Output("tr-matrix", "children"), Output("tr-view", "figure"),
          Output("tr-card", "children"), Output("tr-apply", "disabled"),
          Output("tr-copy", "disabled"), Output("tr-copy", "style"),
          Output("tr-preview-drawn", "data"),
          *[Input(i, "value") for i in MOVES + ANGLES], Input("tr-target", "value"),
          Input(VIEW, "data"), State("editor", "value"),
          State("tr-preview-drawn", "data"),
          prevent_initial_call=True)
@drawn.view
def preview(dx, dy, dz, ax, ay, az, target, _view, text):
    """The matrix, the axes and the card as the controls stand."""
    d, Q = controls(dx, dy, dz, ax, ay, az)
    t = _target(text, target)
    if t is None:
        return "", view_figure(d, Q), "", True, True, HIDE
    same = bool(np.allclose(d, t[2], atol=1e-6) and np.allclose(Q, t[3], atol=1e-6))
    is_cell = t[0] == "cell"
    u = (T.read(text or "")["cells"][t[1]].get("fill") or {}).get("u") \
        if t[0] == "fill" else None
    return (matrix_table(Q), view_figure(d, Q), card_line(t[0], t[1], d, Q, u), same,
            not is_cell or T.is_identity(d, Q), {} if is_cell else HIDE)


@callback(Output("card-edit", "data", allow_duplicate=True), Output("tr-msg", "children"),
          Output("tr-target", "value", allow_duplicate=True),
          Input("tr-apply", "n_clicks"), Input("tr-copy", "n_clicks"),
          *[State(i, "value") for i in MOVES + ANGLES], State("tr-target", "value"),
          State("editor", "value"), prevent_initial_call=True)
def apply(_a, _c, dx, dy, dz, ax, ay, az, target, text):
    """Apply: the cell's TRCL or the TR card written; Copy, moved: a LIKE BUT cell added."""
    t = _target(text, target)
    if t is None:
        raise PreventUpdate
    d, Q = controls(dx, dy, dz, ax, ay, az)
    kind, num = t[0], t[1]
    try:
        if ctx.triggered_id == "tr-copy":
            out, new = T.copy_moved(text or "", num, d, Q)
            msg = (f"Added cell {new} LIKE {num} BUT {T.card_text(d, Q)}. It overlaps the cell "
                   f"it lands in until that cell excludes it (e.g. #{new} on its card).")
        elif kind == "tr":
            out = T.set_tr(text or "", num, d, Q)
            msg = f"TR{num} written" if out != text else f"TR{num}: no change"
        elif kind == "fill":
            out = T.set_fill(text or "", num, d, Q)
            msg = (f"Cell {num}: its universe put back as it is" if T.is_identity(d, Q)
                   else f"Cell {num}: its universe moved")
        else:
            out = T.set_trcl(text or "", num, d, Q)
            msg = (f"Cell {num}: TRCL removed" if T.is_identity(d, Q) else
                   f"Cell {num}: {T.card_text(d, Q)}")
    except ValueError as e:
        return no_update, html.Span(f"✕ {e}", className="err"), no_update
    if out == text:
        return no_update, msg, no_update
    pick = f"tr:{num}" if target == "tr:new" else no_update      # the new card, picked
    return {"text": out, "message": msg}, msg, pick
