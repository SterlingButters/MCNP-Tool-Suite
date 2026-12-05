"""Geometry tab › Boundary conditions: the deck's surfaces (those bounding the problem
first), and what happens to a particle that reaches the picked ones — it leaves (none),
is reflected like a mirror (specular, ``*j``), is reflected with a cosine distribution
(white, ``+j``), or re-enters through its partner plane (periodic, ``j -k``). The cards
are written by ``geometry.boundaries``; the editor stays the one place they live."""
from __future__ import annotations

from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..geometry import boundaries
from ..ui import widgets
from ..ui.widgets import HIDE, table

VIEW = "view-Geometry"            # the Geometry tab's view (app.py)

COLUMNS = [{"name": "Surface", "id": "id"}, {"name": "Type", "id": "type"},
           {"name": "Boundary", "id": "boundary"}, {"name": "Bounds", "id": "bounds"},
           {"name": "Comment", "id": "comment"}]
BUTTONS = [("bc-none", "None", "none", "particles leave through it (the usual outer boundary, "
            "into a zero-importance cell)"),
           ("bc-spec", "Specular  *", "specular", "mirror reflection: *j on the card"),
           ("bc-white", "White  +", "white", "reflected with a cosine distribution, "
            "p(µ) = µ: +j on the card"),
           ("bc-per", "Periodic", "periodic", "two planes: a particle leaving one re-enters "
            "through the other (j -k on each card)")]


def section():
    """The Boundary conditions section of the Geometry tab."""
    return widgets.section(
        "Boundary conditions",
        html.Div("What a particle does at a surface. Pick surfaces in the table, then set "
                 "their boundary; the surface cards change in the editor.", className="hint"),
        html.Div([dcc.RadioItems(id="bc-show", value="outer", inline=True,
                                 className="segmented",
                                 options=[{"label": "Bounding the problem", "value": "outer"},
                                          {"label": "All surfaces", "value": "all"}])],
                 className="row"),
        table("bc-table", COLUMNS, compact=True, row_selectable="multi", selected_rows=[],
              page_action="none", style_table={"maxHeight": "260px"}),
        html.Div([html.Span("Set the picked surfaces to", className="muted"),
                  *[html.Button(label, id=bid, title=tip, disabled=True)
                    for bid, label, _k, tip in BUTTONS]], className="row wrap top-gap"),
        html.Div(id="bc-msg", className="status-line"),
        html.P("Detectors (F5) and DXTRAN give wrong answers with reflecting, white or "
               "periodic surfaces; periodic surfaces must be planes without a TR, each with a "
               "single zero-importance cell on one side (manual §2.2.3, §5.3).",
               className="hint"),
        id="bc-section")


def _rows(text, show):
    out = []
    for r in boundaries.read(text or ""):
        if show == "outer" and not r["outer"] and r["bc"] == "none":
            continue
        b = boundaries.LABEL[r["bc"]] + (f" with {r['partner']}" if r["partner"] else "")
        out.append({"id": r["id"], "type": r["kind"].upper() + (f" (TR{r['tr']})" if r["tr"]
                                                                  else ""),
                    "boundary": b,
                    "bounds": ", ".join(f"cell {c}" for c in r["dead"]) if r["dead"] else "",
                    "comment": r["comment"]})
    return out


@callback(Output("bc-table", "data"), Output("bc-table", "selected_rows"),
          Input(VIEW, "data"), Input("bc-show", "value"), State("editor", "value"),
          State("bc-table", "data"), State("bc-table", "selected_rows"), prevent_initial_call=True)
def rows(_view, show, text, old, picked):
    """The surfaces and their boundaries (those bounding the problem: used by a
    zero-importance cell, or with a boundary already), the picks kept by number."""
    data = _rows(text, show)
    keep = {(old or [])[i]["id"] for i in (picked or []) if i < len(old or [])}
    sel = [k for k, r in enumerate(data) if r["id"] in keep]
    if data == old and sel == (picked or []):
        raise PreventUpdate                     # (as the page has them: nothing re-renders)
    return data if data != old else no_update, sel if sel != (picked or []) else no_update


@callback(*[Output(bid, "disabled") for bid, *_ in BUTTONS],
          Input("bc-table", "selected_rows"), prevent_initial_call=True)
def buttons(picked):
    """Periodic takes exactly two surfaces; the others one or more."""
    n = len(picked or [])
    return n == 0, n == 0, n == 0, n != 2


@callback(Output("card-edit", "data", allow_duplicate=True), Output("bc-msg", "children"),
          *[Input(bid, "n_clicks") for bid, *_ in BUTTONS],
          State("bc-table", "selected_rows"), State("bc-table", "data"),
          State("editor", "value"), prevent_initial_call=True)
def apply(*args):
    """The picked surfaces' cards rewritten with the boundary clicked."""
    picked, data, text = args[-3:]
    kind = {bid: k for bid, _l, k, _t in BUTTONS}.get(ctx.triggered_id)
    if kind is None or not picked:
        raise PreventUpdate
    ids = [data[i]["id"] for i in picked if i < len(data or [])]
    try:
        out, notes = boundaries.set_boundary(text or "", ids, kind)
    except ValueError as e:
        return no_update, html.Span(f"✕ {e}", className="err")
    which = ", ".join(map(str, ids))
    msg = (f"Surfaces {which} are periodic with each other" if kind == "periodic" else
           f"Surface{'s' if len(ids) > 1 else ''} {which}: {boundaries.LABEL[kind]}")
    if out == text:
        return no_update, msg + " (no change)"
    return ({"text": out, "message": msg},
            [html.Div(msg)] + [html.Div(f"⚠ {n}", className="warn") for n in notes])


# ------------------------------------------------------------------ in the plotter
VIEW_ID = "geo-view"
LAYER_KEYS = ("bcface", "bcghost", "bcedge")


def layers():
    """The plotter's boundary layers: the surfaces tinted by kind, the model's images
    beyond its mirror and periodic planes (faint), the planes' outlines."""
    from mcnpviz.scene import LayerSpec, line_property, surface_property
    return [LayerSpec("bcface", "polys", surface_property(0.6, 0.4, 0.3, opacity=0.32),
                      actor={"pickable": False}),
            LayerSpec("bcghost", "polys", surface_property(opacity=0.22),
                      actor={"pickable": False}),
            LayerSpec("bcedge", "lines", line_property(2.0), actor={"pickable": False})]


def tools():
    """The plotter toolbar's Boundaries switch."""
    return html.Div(dcc.Checklist(
        id="bc-on", value=["on"], inline=True, className="chips src-switch",
        persistence=True, persistence_type="local",
        options=[{"label": "Boundaries", "value": "on",
                  "title": "draw the surfaces with a boundary condition (mirror, white, "
                           "periodic) and the model's images beyond mirrors and periodic "
                           "planes"}]), id="bc-grp")


def overlay():
    """The boundaries' read-out over the plotter."""
    return html.Div(id="bc-overlay", className="bc-overlay", style=HIDE)


def _shown(vkey, on, text, show):
    """(view, boundaries) when the deck's 3-D view is on screen with the switch on."""
    from .. import jobs
    from ..geometry import bcview
    v = jobs.STORE.get(vkey)
    if v is None or not hasattr(v, "scene") or getattr(v, "slices", False):
        raise PreventUpdate                       # (no 3-D view on screen)
    return v, (bcview.read(text) if show == "deck" and "on" in (on or []) else [])


# (two callbacks: the meshes live in the view, which isn't always on the page, and a
# callback with some outputs missing is an error where one with all missing is skipped)
@callback(*[Output(f"{VIEW_ID}-{k}-mesh", "state") for k in LAYER_KEYS],
          Input("geo-view-key", "data"), Input("geo-planes", "data"), Input("bc-on", "value"),
          Input("geo-edit", "data"), State("editor", "value"), State("geo-show", "value"))
def drawn(vkey, planes, on, _edit, text, show):
    """The deck's boundary conditions in the plotter (Deck view; the switch on)."""
    from dash import ctx
    from mcnpviz.cutbar import spec_cuts
    from mcnpviz.scene import empty_payload, state_from_payload
    from ..geometry import bcview
    v, bcs = _shown(vkey, on, text, show)
    if not bcs and ctx.triggered_id in ("geo-planes", "geo-edit") and vkey == _LAST.get("k") \
            and not _LAST.get("drawn"):
        raise PreventUpdate                       # nothing was drawn, nothing to draw
    pl = v.scene.planes(planes) if planes and spec_cuts(planes) else None
    out, notes = bcview.overlay(bcs, v, pl) if bcs else ({}, [])
    _LAST.update(k=vkey, drawn=bool(bcs), notes=notes, ghosts=bool(out.get("ghosts")))
    return [state_from_payload(out.get(k) or empty_payload(
        "lines" if k == "edges" else "polys", v.scene.center))
        for k in ("faces", "ghosts", "edges")]


@callback(Output("bc-overlay", "children"), Output("bc-overlay", "style"),
          Input(f"{VIEW_ID}-bcface-mesh", "state"), State("geo-view-key", "data"),
          State("bc-on", "value"), State("editor", "value"), State("geo-show", "value"),
          prevent_initial_call=True)
def readout(_state, vkey, on, text, show):
    """What the boundary layers show, named."""
    from ..geometry import bcview
    _v, bcs = _shown(vkey, on, text, show)
    if not bcs:
        return [], HIDE
    rows = [html.Div([html.Span("■ ", style={"color": "rgb(%d,%d,%d)" % bcview.COLORS[k]}),
                      f"{bcview.LABELS[k]}: {ids}"]) for k, ids in bcview.summary(bcs)]
    if _LAST.get("ghosts"):
        rows.append(html.Div("faint: the model as a particle sees it beyond them",
                             className="bc-note"))
    rows += [html.Div(n, className="bc-note") for n in _LAST.get("notes") or []]
    return rows, {}


_LAST: dict = {}
