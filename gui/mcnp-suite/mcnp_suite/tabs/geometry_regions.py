"""Geometry tab › Highlighted regions: parts of space the user names (a macrobody, or a
cell's geometry over the deck's surfaces), drawn over the deck in the plotter with the
volume each takes up (``geometry.regions``).

Also here: whether the deck's solids are see-through (``geo-fade``). They are while
something is drawn inside them — the source points, what Overlaps and gaps found, the
highlighted regions — in Solids (the faces' opacity) and in Ray trace (the ghost look)."""
from __future__ import annotations

import hashlib

import numpy as np
from dash import Input, Output, State, callback, ctx, dcc, html
from dash.exceptions import PreventUpdate

from .. import jobs
from ..geometry import regions as R
from ..ui import widgets
from ..ui.widgets import table

VIEW_ID = "geo-view"
LAYER_KEY = "hl"
COLUMNS = [{"name": "", "id": "sw", "editable": False},
           {"name": "Region (macrobody, or cell geometry)", "id": "text", "editable": True},
           {"name": "≈ Volume (cm³)", "id": "vol", "editable": False}]
SWATCHES = [{"if": {"row_index": i, "column_id": "sw"},
             "color": "rgb(%d,%d,%d)" % R.color(i)} for i in range(24)]


def section():
    """The Highlighted regions section of the Geometry tab."""
    return widgets.section(
        "Highlighted regions",
        html.Div("Parts of space drawn over the deck (the cells turn see-through), each with "
                 "the volume it takes up: a macrobody — RPP −5 5 −5 5 0 20, SPH 0 0 10 3, "
                 "RCC 0 0 0 0 0 30 4 … — or a cell's geometry over the deck's surfaces and "
                 "cells: −20 21 −30, (−4 : 5) #2. Type one in the empty last row.",
                 className="hint"),
        table("hl-table", COLUMNS, fit=True, compact=True, editable=True, row_deletable=True,
              page_action="none", data=[{"sw": "", "text": "", "vol": ""}],
              style_cell_conditional=[
                  {"if": {"column_id": "sw"}, "width": "30px", "textAlign": "center"},
                  {"if": {"column_id": "text"}, "width": "62%", "fontFamily": "var(--mono)"},
                  {"if": {"column_id": "vol"}, "width": "34%"}],
              style_data_conditional=SWATCHES + [
                  {"if": {"filter_query": '{vol} contains "✕"', "column_id": "vol"},
                   "color": "var(--error)"}]),
        dcc.Store(id="hl-regions", data=[]),          # the regions drawn: [text, ...]
        dcc.Store(id="geo-fade", data=False),         # the deck's solids see-through
        id="hl-section")


def layer():
    """The plotter's layer of highlighted regions (see-through, coloured by row)."""
    from mcnpviz.scene import LayerSpec, surface_property
    return LayerSpec(LAYER_KEY, "polys", surface_property(0.55, 0.55, 0.1, opacity=0.5),
                     actor={"pickable": False})


def _fmt(v: float) -> str:
    return f"{v:.4g}" if v < 1e4 else f"{v:,.0f}" if v < 1e7 else f"{v:.4e}"


@callback(Output("hl-table", "data"), Output("hl-regions", "data"),
          Input("hl-table", "data_timestamp"), Input("geo-edit", "data"),
          State("hl-table", "data"), State("editor", "value"), prevent_initial_call=True)
def regions(_ts, _edit, rows, text):
    """The regions as typed: each one's volume (or why it can't be drawn), an empty row
    to type the next one in."""
    texts = [" ".join(str(r.get("text") or "").split()) for r in rows or []]
    texts = [t for t in texts if t]
    if ctx.triggered_id == "geo-edit" and not texts:
        raise PreventUpdate
    shapes = R.shapes(text or "", texts) if texts else []
    out = [{"sw": "■", "text": s.text,
            "vol": f"✕ {s.error}" if s.error else _fmt(s.volume)} for s in shapes]
    return out + [{"sw": "", "text": "", "vol": ""}], texts


def payload_for(shapes, planes=None):
    """The regions' triangles, coloured by row, kept where the cut keeps them."""
    from mcnpviz.scene import payload
    P, tris, cols, n = [], [], [], 0
    for i, s in enumerate(shapes):
        if s.mesh is None:
            continue
        V, F = s.mesh
        if planes:
            mid = V[F].mean(1)
            keep = np.ones(len(F), bool)
            for nrm, d in planes:
                keep &= mid @ np.asarray(nrm, float) <= d + 1e-9
            F = F[keep]
        if not len(F):
            continue
        P.append(V)
        tris.append(F + n)
        cols.append(np.tile(R.color(i), (len(F), 1)))
        n += len(V)
    if not tris:
        return None
    return payload(np.concatenate(P), [np.concatenate(tris)], "polys",
                   colors=np.concatenate(cols).astype(np.uint8))


@callback(Output(f"{VIEW_ID}-{LAYER_KEY}-mesh", "state"),
          Input("hl-regions", "data"), Input("geo-planes", "data"),
          Input("geo-view-key", "data"), State("editor", "value"), State("geo-show", "value"))
def drawn(texts, planes, vkey, text, show):
    """The regions in the plotter (over the deck's 3-D view)."""
    from mcnpviz.cutbar import spec_cuts
    from mcnpviz.scene import empty_payload, state_from_payload
    v = jobs.STORE.get(vkey)
    if v is None or not hasattr(v, "scene") or getattr(v, "slices", False):
        raise PreventUpdate                       # (no 3-D view on screen)
    if not texts and ctx.triggered_id != "hl-regions":
        raise PreventUpdate
    p = None
    if texts and show == "deck":
        pl = v.scene.planes(planes) if planes and spec_cuts(planes) else None
        p = payload_for(R.shapes(text or "", texts), pl)
    return state_from_payload(p or empty_payload("polys", v.scene.center))


def _hash(text) -> str:
    return hashlib.sha1((text or "").encode()).hexdigest()


@callback(Output("geo-fade", "data"),
          Input("src-on", "value"), Input("chk-result", "data"), Input("hl-regions", "data"),
          Input("geo-edit", "data"), Input("geo-show", "value"), State("editor", "value"),
          State("geo-fade", "data"))
def fade(src_on, chk, texts, _edit, show, text, was):
    """See-through solids while something is drawn inside them (over the deck)."""
    from .geometry_check import RESULTS
    rep = RESULTS.get((chk or {}).get("key"))
    problems = bool(rep is not None and rep.problems and chk.get("hash") == _hash(text))
    on = show == "deck" and ("on" in (src_on or []) or problems or bool(texts))
    if on == was:
        raise PreventUpdate
    return on
