"""
The results viewer: a Dash app around the views (FMESH, EEOUT, PTRAC, CSG).

    python -m mcnpviz                                   # empty; type paths and press Open
    python -m mcnpviz case.ir.h5 --deck case.i          # FMESH voxels + CSG reference
    python -m mcnpviz case.eeout.h5                     # UM elemental edits
    python -m mcnpviz case.ip.h5 --deck case.i          # PTRAC tracks
    python -m mcnpviz --deck case.i                     # the CSG geometry alone

Then open http://127.0.0.1:8050.

One control per job
-------------------
* File bar: the results file (any MCNP HDF5 output; the kind is read from its content)
  and, optionally, the input deck whose CSG geometry is drawn for reference.  Open.
* Cut bar (as in tetforge): plane normal nx ny nz, the slider moves the plane along it;
  cells beyond the plane go, crossed cells are clipped, so the cut face shows the values
  inside.  Export HTML saves the current view (with its time animation) as one file.
* Result bar (FMESH / EEOUT): which tally or edit, which energy bin, the relative-error
  limit above which cells turn grey, log or linear colour, and an optional fixed range.
  PTRAC: colour by particle or energy, and how many histories to draw.
* Geometry: Mesh | Ray trace (when a deck is open).  Mesh draws the deck's cells as
  triangles (marching cubes).  Ray trace follows one ray per pixel through the CSG itself
  -- exact surfaces, and a whole core costs no more than one pin -- each time the camera
  comes to rest; while it moves the mesh shows.
* Axes (bottom left): x / y / z as seen from the camera, turning with the view.
* Player (beside the axes, when there are time bins): Play animates the time bins, the
  slider picks one.  The colour range is the same for every time bin.  PTRAC tracks grow
  with the events' times (a segment in flight is drawn up to the particle).
* Legend (top right): click to hide / show, double-click to show only that entry.
* Hover over the picture for the value, error and cell under the pointer.

Embedding
---------
``layout(prefix)`` + ``register(app, prefix)`` mount the same viewer inside another Dash
app (the MCNP suite's Outputs view); ``build_app`` does that for a standalone page.  A host
that picks the files itself uses ``layout(prefix, file_bar=False)`` and writes
``{"path": results or None, "deck": deck path / UM .h5 / deck_token(text) or None}`` to the
``f"{prefix}-request"`` store (optionally ``"scale": {"factor", "unit"}``: FMESH / EEOUT
results multiplied and relabelled, e.g. per second at a reactor's power);
``f"{prefix}-status"`` says what was opened (or why not).
"""
from __future__ import annotations

import argparse
import os
import sys
import traceback
from typing import Dict

import dash_vtk  # noqa: F401  (component libraries must be imported before callbacks run)
import numpy as np

from . import cutbar, rtview
from .colors import CMAPS, DEFAULT_CMAP, GREY_OPACITY, MASKED
from .scene import (FOG_STATE_JS, FRAME_STATE_JS, HOVER_THROTTLE_JS, PLAY_TICK_JS,
                    register_rerender,
                    RESET_CAMERA_JS, THEME, LayerSpec, axes_overlay, axes_stores, colorbar_tree, fog_property, legend_stores,
                    register_axes, register_legend, standalone_html, tree_to_dash)
from .views import geometry_look, open_view

PLAY_MS = 450
NORMAL = (0, 0, 1)                      # initial cut plane: z = middle of the box (as tetforge)
# every layer any view draws; a view leaves the ones it does not use empty, so the set of
# components (and callbacks) never changes when another file is opened
LAYER_KEYS = ("vol", "grey", "edges", "bound", "cells", "caps", "geo", "outline", "tracks", "fog")

# Colours: a host page's theme variables when it has them (the MCNP suite does), else
# mcnpviz's own Plotly-like look.
FONT = {"fontFamily": THEME["family"], "color": f"var(--text2, {THEME['font']})",
        "fontSize": "14px"}
BOX = {"width": "64px", "padding": "4px 6px", "fontSize": "14px",
       "border": "1px solid var(--border, #c8d4e3)", "borderRadius": "4px",
       "color": f"var(--text2, {THEME['font']})", "background": "var(--surface, white)"}
PATH = {**BOX, "width": "auto", "flex": 1, "minWidth": "160px"}
BTN = {**BOX, "width": "auto", "cursor": "pointer"}
BAR = {"display": "flex", "alignItems": "center", "gap": "14px", "padding": "8px 16px",
       "borderBottom": "1px solid var(--border, #e5ecf6)", "flexWrap": "wrap"}
LABEL = {"marginRight": "6px"}
OVERLAY = {"position": "absolute", "zIndex": 2,
           "background": f"var(--legend-bg, {THEME['legend_bg']})",
           "fontFamily": THEME["family"], "color": f"var(--text2, {THEME['font']})"}
HIDE = {"display": "none"}

_VIEWS: Dict[str, object] = {}          # opened views, by key (one process, local use)


_DECK_TEXT: Dict[str, str] = {}         # deck_token -> deck text (decks that are not files)


def deck_token(text: str) -> str:
    """A stand-in for a deck path when the deck is text (the suite's editor, or the input
    listing read back from OUTP)."""
    import hashlib
    tok = "text:" + hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:16]
    _DECK_TEXT[tok] = text
    return tok


def _deck_arg(deck):
    if deck and deck.startswith("text:"):
        from .csg import MCNPModel
        if deck not in _DECK_TEXT:
            raise ValueError("the deck text is no longer in memory; open the run again")
        return MCNPModel.from_string(_DECK_TEXT[deck])
    return deck


def _key(path, deck):
    d = deck if (deck or "").startswith("text:") else (os.path.abspath(deck) if deck else "")
    return f"{os.path.abspath(path) if path else ''}|{d}"


MAX_VIEWS = 3                           # views kept in memory (Outputs, VR, standalone)


def get_view(key):
    """The view of a key ('path|deck'), opened on first use and kept."""
    v = _VIEWS.get(key)
    if v is None and key:
        path, deck = key.split("|", 1)
        v = open_view(path or None, _deck_arg(deck) if deck else None)
        while len(_VIEWS) >= MAX_VIEWS:     # a few views (one per mounted viewer)
            _VIEWS.pop(next(iter(_VIEWS)))
        _VIEWS[key] = v
    return v


# =============================================================================== layout
def layout(p="mv", path="", deck="", file_bar=True):
    """The viewer as a Div (ids prefixed with ``p``).  ``file_bar=False``: the host app
    chooses the files (``f"{p}-request"`` store) and the path fields are hidden."""
    from dash import dcc, html
    dd = {"fontSize": "14px"}
    show_files = file_bar
    file_bar = html.Div(style=BAR if show_files else HIDE, children=[
        html.Span("Results", style=LABEL),
        dcc.Input(id=f"{p}-path", value=path, debounce=True, style=PATH,
                  placeholder="runtape (FMESH), EEOUT or PTRAC .h5 — or leave empty for geometry only"),
        html.Span("Geometry", style=LABEL),
        dcc.Input(id=f"{p}-deck", value=deck, debounce=True, style=PATH,
                  placeholder="input deck (CSG) or UM .h5 (optional, drawn for reference)"),
        html.Button("Open", id=f"{p}-open", style=BTN),
        html.Span(id=f"{p}-status", style={"fontSize": "13px"}),
    ])
    cut_bar = html.Div(style={**BAR, "display": "block"}, children=[
        cutbar.layout(p, fraction=0.5, extra=[
            html.Button("Export HTML", id=f"{p}-export", style=BTN),
            dcc.Download(id=f"{p}-download"),
            html.Div(id=f"{p}-rendergrp", style=HIDE, children=[
                html.Span("Geometry", style=LABEL),
                dcc.RadioItems(id=f"{p}-render", value="mesh", inline=True,
                               options=[{"label": " mesh", "value": "mesh"},
                                        {"label": " ray trace", "value": "ray"}],
                               inputStyle={"marginLeft": "8px"}, persistence=True,
                               persistence_type="local")]),
            # over results: the reference geometry faint (see-through) or solid
            html.Div(id=f"{p}-geostylegrp", style=HIDE, children=[
                html.Span("·", id=f"{p}-geostylesep", style={"marginLeft": "10px"}),
                dcc.RadioItems(id=f"{p}-geostyle", value="faint", inline=True,
                               options=[{"label": " faint", "value": "faint",
                                         "title": "see-through, outlined: the results show "
                                                  "through the geometry"},
                                        {"label": " solid", "value": "solid",
                                         "title": "opaque cells in their legend colours: "
                                                  "hide cells in the legend to see the "
                                                  "results inside them (with Draw: volume, "
                                                  "grey and half see-through, so the fog "
                                                  "shows through)"}],
                               inputStyle={"marginLeft": "8px"}, persistence=True,
                               persistence_type="local")])]),
    ])
    group = {"display": "contents"}
    vol_grp = html.Div(id=f"{p}-volgrp", style=HIDE, children=[
        html.Span("Result", style=LABEL),
        dcc.Dropdown(id=f"{p}-result", options=[], clearable=False, searchable=False,
                     style={**dd, "minWidth": "280px"}),
        html.Span("Energy", style=LABEL),
        dcc.Dropdown(id=f"{p}-energy", options=[], clearable=False, searchable=False,
                     style={**dd, "minWidth": "150px"}),
        html.Span("Draw", style=LABEL),
        dcc.RadioItems(id=f"{p}-draw", options=[{"label": " cells", "value": "cells"},
                                                {"label": " volume", "value": "volume"}],
                       value="cells", inline=True, inputStyle={"marginLeft": "8px"}),
        html.Div(id=f"{p}-foggrp", style=HIDE, children=[
            html.Span("Fog", style=LABEL),
            html.Div(style={"width": "120px"}, children=[
                dcc.Slider(id=f"{p}-fog", min=-1, max=1, step=0.05, value=0, marks=None,
                           updatemode="mouseup")])]),
        html.Span("Grey if rel. error >", style=LABEL),
        dcc.Input(id=f"{p}-thr", type="number", min=0, step=0.01, value=0.1, debounce=True,
                  style=BOX),
        dcc.RadioItems(id=f"{p}-scale", options=[{"label": " log", "value": "log"},
                                                 {"label": " linear", "value": "linear"}],
                       value="log", inline=True, inputStyle={"marginLeft": "8px"}),
        html.Span("Range", style=LABEL),
        dcc.Input(id=f"{p}-vmin", type="number", debounce=True, placeholder="auto",
                  style={**BOX, "width": "72px"}),
        html.Span("–"),
        dcc.Input(id=f"{p}-vmax", type="number", debounce=True, placeholder="auto",
                  style={**BOX, "width": "72px"}),
    ])
    pt_grp = html.Div(id=f"{p}-ptgrp", style=HIDE, children=[
        html.Span("Colour by", style=LABEL),
        dcc.RadioItems(id=f"{p}-colorby", options=[{"label": " particle", "value": "particle"},
                                                   {"label": " energy", "value": "energy"}],
                       value="particle", inline=True, inputStyle={"marginLeft": "8px"}),
        html.Span("Histories", style=LABEL),
        dcc.Input(id=f"{p}-hist", type="number", min=1, step=1, value=1000, debounce=True,
                  style={**BOX, "width": "90px"}),
    ])
    col_grp = html.Div(style=group, children=[
        html.Span("Colours", style=LABEL),
        dcc.Dropdown(id=f"{p}-cmap", options=list(CMAPS), value=DEFAULT_CMAP, clearable=False,
                     searchable=False, style={**dd, "minWidth": "125px"}),
    ])
    res_bar = html.Div(id=f"{p}-resbar", style=HIDE, children=[vol_grp, pt_grp, col_grp])
    player = html.Div(id=f"{p}-player", style=HIDE, children=[
        html.Button("Play", id=f"{p}-play", style=BTN),
        html.Div(style={"width": "260px"}, children=[
            dcc.Slider(id=f"{p}-frame", min=0, max=0, step=1, value=0, marks=None,
                       updatemode="drag")]),
        html.Span(id=f"{p}-flabel", style={"minWidth": "120px",
                                           "fontVariantNumeric": "tabular-nums"}),
    ])
    stage = html.Div(style={"flex": 1, "position": "relative", "minHeight": "300px"}, children=[
        html.Div(id=f"{p}-root", style={"position": "absolute", "inset": 0}),
        html.Div(id=f"{p}-title", style={**OVERLAY, "left": "12px", "top": "8px",
                                         "fontSize": "15px", "background": "none",
                                         "pointerEvents": "none"}),
        html.Div(id=f"{p}-readout", style={**OVERLAY, "left": "12px", "top": "34px",
                                           "fontSize": "12px", "lineHeight": "17px",
                                           "padding": "2px 6px", "pointerEvents": "none",
                                           "fontVariantNumeric": "tabular-nums"}),
        html.Div(id=f"{p}-colorbar"),
        player,
        html.Details(id=f"{p}-notes-box", style={**OVERLAY, "left": "12px", "bottom": "104px",
                                                 "fontSize": "12px", "maxWidth": "46%",
                                                 "padding": "2px 8px", "display": "none"},
                     children=[html.Summary(id=f"{p}-notes-head", style={"cursor": "pointer"}),
                               html.Div(id=f"{p}-notes")]),
    ])
    stores = [dcc.Store(id=f"{p}-key", data=""), dcc.Store(id=f"{p}-payloads"),
              dcc.Store(id=f"{p}-request"),
              dcc.Store(id=f"{p}-fogmap"),
              dcc.Store(id=f"{p}-mode", data="client"), dcc.Store(id=f"{p}-play-cfg"),
              dcc.Store(id=f"{p}-hover"), dcc.Store(id=f"{p}-boot", data=bool(path or deck)),
              dcc.Interval(id=f"{p}-tick", interval=PLAY_MS, disabled=True)] \
        + legend_stores(p) + axes_stores(p) + rtview.stores(p)
    return html.Div(style={**FONT, "height": "100%", "display": "flex", "flexDirection": "column"},
                    children=[file_bar, cut_bar, res_bar, stage] + stores)


def _layers_for(view):
    """The layers of every view; the fog's sampling follows the scene's size."""
    lo, hi = view.scene.lo, view.scene.hi
    from .views import FOG_POINTS
    h = (float(np.prod(hi - lo)) / FOG_POINTS) ** (1 / 3)
    prop, mapper = fog_property(float(np.linalg.norm(hi - lo)), [h, h, h])
    specs = dict(_LAYERS, fog=LayerSpec("fog", "volume", prop, mapper=mapper))
    return [specs[k] for k in LAYER_KEYS]


def _viewer(view, p, normal=NORMAL):
    """The dash_vtk.View (+ legend) of a freshly opened view, aimed at the cut face."""
    from dash import html
    layers = _layers_for(view)
    kids = [view.scene.view(f"{p}-view", layers, normal=normal), axes_overlay(f"{p}-view"),
            rtview.badge(f"{p}-view")]
    if view.legend is not None and view.legend.sections:
        kids.append(view.legend.component(p, hidden=getattr(view, "initial_hidden", [])))
    return html.Div(kids, style={"position": "absolute", "inset": 0})


def geometry_property(look="faint"):
    """The reference-geometry layer's look (views.geometry_look): "faint" (see-through
    tint), "solid" (opaque, coloured per cell by the payload) or "ghost" (grey per cell,
    half see-through: solid geometry with fog)."""
    from .raytrace import GHOST_ALPHA
    from .scene import surface_property
    op = {"solid": 1.0, "ghost": GHOST_ALPHA}.get(look, 0.18)
    prop = surface_property(0.5, 0.6, 0.0, opacity=op)
    prop["opacity"] = op                                    # (always set: it is updated)
    return prop


def _layer_specs():
    from .scene import line_property, surface_property, value_property
    return {"vol": LayerSpec("vol", "polys", value_property()),
            "grey": LayerSpec("grey", "polys", surface_property(0.9, 0.2, 0.0, opacity=GREY_OPACITY,
                                                                color=MASKED)),
            "edges": LayerSpec("edges", "lines", line_property(1.0, opacity=0.35)),
            "bound": LayerSpec("bound", "lines", line_property(2.0)),
            "cells": LayerSpec("cells", "polys", surface_property()),
            "caps": LayerSpec("caps", "polys", surface_property(0.6, 0.45, 0.0)),
            "geo": LayerSpec("geo", "polys", geometry_property("faint")),
            "outline": LayerSpec("outline", "lines", line_property(2.0)),
            "tracks": LayerSpec("tracks", "lines", line_property(1.5))}


_LAYERS = _layer_specs()


def _normal(nx, ny, nz):
    n = [float(v or 0) for v in (nx, ny, nz)]
    return n if any(n) else [0.0, 0.0, 1.0]


def _opts(item, energy, thr, scale, vmin, vmax, colorby, hist, draw=None, fog=None, cmap=None,
          geostyle=None):
    return {"item": item, "energy": energy, "threshold": thr, "scale": scale, "vmin": vmin,
            "vmax": vmax, "color_by": colorby, "histories": hist, "draw": draw or "cells",
            "fog": 10.0 ** float(fog or 0.0), "cmap": cmap or DEFAULT_CMAP,
            "geostyle": geostyle if geostyle in ("faint", "solid") else "faint"}


def _has_overlay(view):
    """The view draws results with reference geometry over them (not geometry alone)."""
    return view is not None and getattr(view, "geo", None) is not None and view.kind != "csg"


def _group_style(show):
    return {"display": "contents"} if show else HIDE


def _bar_style(show):
    return BAR if show else HIDE


def _player_style(show):
    return {**OVERLAY, "left": "104px", "bottom": "12px", "padding": "6px 10px",     # right of the axes
            "display": "flex" if show else "none", "alignItems": "center", "gap": "10px",
            "fontSize": "13px"}


def _frames(view, item):
    """(labels, play sequence, default frame) of a view's time axis."""
    if not hasattr(view, "frame_info"):
        return [], [], 0
    labels, play, default = view.frame_info(item)
    return labels, play, default


# =============================================================================== callbacks
def register(app, p="mv", boot=True):
    """The viewer's callbacks for the layout with prefix ``p`` (``app``: a Dash app, or the
    dash module for its global callbacks). ``boot=False``: the page never starts with a
    file (an embedding app opens them through ``{p}-request``), so nothing runs at load."""
    from dash import Input, Output, State, ctx, dcc, no_update
    from dash.exceptions import PreventUpdate
    register_axes(app, p)

    @app.callback(Output(f"{p}-root", "children"), Output(f"{p}-key", "data"),
                  Output(f"{p}-status", "children"), Output(f"{p}-notes", "children"),
                  Output(f"{p}-notes-head", "children"), Output(f"{p}-notes-box", "style"),
                  Output(f"{p}-result", "options"), Output(f"{p}-result", "value"),
                  Output(f"{p}-resbar", "style"), Output(f"{p}-volgrp", "style"),
                  Output(f"{p}-ptgrp", "style"),
                  Output(f"{p}-hidden", "data"), Output(f"{p}-legend-members", "data"),
                  Input(f"{p}-open", "n_clicks"), Input(f"{p}-boot", "data"),
                  Input(f"{p}-request", "data"),
                  State(f"{p}-path", "value"), State(f"{p}-deck", "value"),
                  State(f"{p}-notes-box", "style"), State(f"{p}-planes", "data"),
                  prevent_initial_call=not boot)
    def _open(_, booted, request, path, deck, notes_style, planes):
        if ctx.triggered_id in (None, f"{p}-boot") and not booted:
            raise PreventUpdate                         # page load without files
        scale = None
        if ctx.triggered_id == f"{p}-request":
            if not request:
                raise PreventUpdate
            path, deck = request.get("path"), request.get("deck")
            scale = request.get("scale")
        path, deck = (path or "").strip() or None, (deck or "").strip() or None
        for f in (path, deck):
            if f and not f.startswith("text:") and not os.path.isfile(f):
                return (no_update, no_update, f"✕ no such file: {f}", *([no_update] * 10))
        if not path and not deck:
            return (no_update, no_update, "Give a results file, a deck, or both.",
                    *([no_update] * 10))
        key = _key(path, deck)
        try:
            _VIEWS.pop(key, None)                       # re-read the files on Open
            view = get_view(key)
            if scale and hasattr(view, "set_scale"):   # the host's normalisation
                view.set_scale(scale.get("factor", 1.0), scale.get("unit", ""))
        except Exception as e:                          # show the reason, keep the old view
            traceback.print_exc()
            return (no_update, no_update, f"✕ {e}", *([no_update] * 10))
        notes = [dcc.Markdown(f"- {n}", style={"margin": 0}) for n in view.notes]
        nstyle = {**(notes_style or {}), "display": "block" if notes else "none"}
        items = [{"label": lab, "value": v} for v, lab in view.item_options()] \
            if hasattr(view, "item_options") else []
        item = view.default_item() if hasattr(view, "default_item") else None
        status = {"fmesh": f"FMESH · {len(items)} mesh tall{'y' if len(items) == 1 else 'ies'}",
                  "um": f"EEOUT · {view.cells_.n_cells:,} elements" if view.kind == "um" else "",
                  "ptrac": f"PTRAC · {view.pt.histories.size:,} histories"
                  if view.kind == "ptrac" else "",
                  "csg": f"CSG · {len(view.geo.cell_ids)} cells" if view.kind == "csg" else "",
                  "ww": f"weight windows · {view.cells_.n_cells:,} mesh cells, "
                        f"{len(items)} particle{'s' if len(items) != 1 else ''}"
                  if view.kind == "ww" else ""
                  }.get(view.kind, "")
        hidden = list(getattr(view, "initial_hidden", []))
        members = view.legend.members() if view.legend is not None else {}
        return (_viewer(view, p, cutbar.first_normal(planes)), key, status, notes, f"notes ({len(notes)})", nstyle, items,
                item, _bar_style(view.kind in ("fmesh", "um", "ptrac", "ww")),
                _group_style(view.kind in ("fmesh", "um", "ww")), _group_style(view.kind == "ptrac"),
                hidden, members)

    @app.callback(Output(f"{p}-energy", "options"), Output(f"{p}-energy", "value"),
                  Output(f"{p}-frame", "max"), Output(f"{p}-frame", "value"),
                  Output(f"{p}-play-cfg", "data"), Output(f"{p}-player", "style"),
                  Input(f"{p}-result", "value"), Input(f"{p}-key", "data"),
                  State(f"{p}-energy", "value"), State(f"{p}-frame", "value"))
    def _item(item, key, energy, frame):
        view = get_view(key)
        if view is None:
            raise PreventUpdate
        if not hasattr(view, "energy_options"):
            return [], None, 0, 0, {"frames": [], "labels": []}, _player_style(False)
        eopts, edef = view.energy_options(item)
        labels, play, fdef = _frames(view, item)
        # keep the energy / time bin when switching between tallies with the same bins
        e = energy if ctx.triggered_id == f"{p}-result" and energy is not None and \
            energy < len(eopts) else edef
        f = frame if ctx.triggered_id == f"{p}-result" and frame is not None and \
            frame < len(labels) else fdef
        return (eopts, e, max(len(labels) - 1, 0), f, {"frames": play, "labels": labels},
                _player_style(len(labels) > 1))

    @app.callback(Output(f"{p}-payloads", "data"), Output(f"{p}-colorbar", "children"),
                  Output(f"{p}-title", "children"), Output(f"{p}-cut-eq", "children"),
                  Output(f"{p}-mode", "data"),
                  Input(f"{p}-key", "data"), Input(f"{p}-planes", "data"),
                  Input(f"{p}-hidden", "data"), Input(f"{p}-energy", "value"),
                  Input(f"{p}-thr", "value"), Input(f"{p}-scale", "value"),
                  Input(f"{p}-vmin", "value"), Input(f"{p}-vmax", "value"),
                  Input(f"{p}-colorby", "value"), Input(f"{p}-hist", "value"),
                  Input(f"{p}-frame", "value"), Input(f"{p}-draw", "value"),
                  Input(f"{p}-fog", "value"), Input(f"{p}-cmap", "value"),
                  Input(f"{p}-geostyle", "value"),
                  State(f"{p}-result", "value"), State(f"{p}-mode", "data"),
                  prevent_initial_call=True)                # (nothing to draw before a key)
    def _compute(key, planes, hidden, energy, thr, scale, vmin, vmax, colorby,
                 hist, frame, draw, fog, cmap, geostyle, item, mode):
        view = get_view(key)
        if view is None:
            raise PreventUpdate
        if ctx.triggered_id == f"{p}-frame" and mode != "server":
            raise PreventUpdate                         # the browser has every frame
        opts = _opts(item, energy, thr, scale, vmin, vmax, colorby, hist, draw, fog, cmap,
                     geostyle)
        r = view.compute(planes or [{"n": [0, 0, 1], "f": 1.0}], None, hidden or [], opts,
                         frame=frame)
        eq = cutbar.equations(r.get("planes") or [(r["n"], r["d"])], cutbar.spec_cuts(planes))
        cb = tree_to_dash(colorbar_tree(r["colorbar"]))
        return r["payloads"], cb, r["title"], eq, r.get("mode", "client")

    for k in LAYER_KEYS:
        if k == "fog":
            continue
        app.clientside_callback(FRAME_STATE_JS.replace("__KEY__", k),
                                Output(f"{p}-view-{k}-mesh", "state"),
                                Input(f"{p}-payloads", "data"), Input(f"{p}-frame", "value"))
    # frame each newly opened view (the View is reused, so it would keep the old framing)
    app.clientside_callback(RESET_CAMERA_JS, Output(f"{p}-view", "triggerResetCamera"),
                            Input(f"{p}-payloads", "data"), State(f"{p}-key", "data"))
    register_rerender(app, f"{p}-view", Input(f"{p}-payloads", "data"))
    # the fog also asks the view to redraw: vtk.js does not redraw a volume on new data
    app.clientside_callback(FOG_STATE_JS, Output(f"{p}-view-fog-mesh", "state"),
                            Output(f"{p}-view", "triggerRender"),
                            Input(f"{p}-payloads", "data"), Input(f"{p}-frame", "value"),
                            Input(f"{p}-fogmap", "data"))

    # fog: the grid -> cell map goes to the browser once per result, not with every cut
    @app.callback(Output(f"{p}-fogmap", "data"), Input(f"{p}-draw", "value"),
                  Input(f"{p}-result", "value"), Input(f"{p}-key", "data"),
                  State(f"{p}-fogmap", "data"), prevent_initial_call=True)
    def _fogmap(draw, item, key, have):
        view = get_view(key)
        if draw != "volume" or view is None or not hasattr(view, "fog_map"):
            raise PreventUpdate
        m = view.fog_map(item)
        if have and have.get("uid") == m["uid"]:
            raise PreventUpdate
        return m

    app.clientside_callback(
        """function (d) { return d === "volume" ? {display: "contents"} : {display: "none"}; }""",
        Output(f"{p}-foggrp", "style"), Input(f"{p}-draw", "value"))

    # time player -------------------------------------------------------------------
    app.clientside_callback(
        """function (n, stopped) {
            var dc = window.dash_clientside;
            if (!n) { return [dc.no_update, dc.no_update]; }
            return [!stopped, stopped ? "Pause" : "Play"];   // toggle
        }""",
        Output(f"{p}-tick", "disabled"), Output(f"{p}-play", "children"),
        Input(f"{p}-play", "n_clicks"), State(f"{p}-tick", "disabled"),
        prevent_initial_call=True)
    app.clientside_callback(
        """function () { return [true, "Play"]; }""",                # new axis: stop
        Output(f"{p}-tick", "disabled", allow_duplicate=True),
        Output(f"{p}-play", "children", allow_duplicate=True),
        Input(f"{p}-play-cfg", "data"), State(f"{p}-tick", "disabled"),
        prevent_initial_call=True)
    app.clientside_callback(PLAY_TICK_JS, Output(f"{p}-frame", "value", allow_duplicate=True),
                            Input(f"{p}-tick", "n_intervals"), State(f"{p}-frame", "value"),
                            State(f"{p}-play-cfg", "data"), prevent_initial_call=True)
    app.clientside_callback(
        """function (f, cfg) {
            if (!cfg || !cfg.labels || !cfg.labels.length) { return ""; }
            var i = Math.max(0, Math.min(cfg.labels.length - 1, f | 0));
            return "time " + cfg.labels[i];
        }""",
        Output(f"{p}-flabel", "children"), Input(f"{p}-frame", "value"),
        Input(f"{p}-play-cfg", "data"))

    # camera --------------------------------------------------------------------------
    @app.callback(Output(f"{p}-view", "cameraPosition"),
                  Input(f"{p}-p1-nx", "value"), Input(f"{p}-p1-ny", "value"),
                  Input(f"{p}-p1-nz", "value"),
                  State(f"{p}-key", "data"), prevent_initial_call=True)
    def _aim(nx, ny, nz, key):
        """Turn the camera toward plane 1's face when its orientation changes."""
        view = get_view(key)
        if view is None:
            raise PreventUpdate
        return view.scene.camera_for(_normal(nx, ny, nz))

    # hover read-out ------------------------------------------------------------------
    app.clientside_callback(HOVER_THROTTLE_JS.replace("__STORE__", f"{p}-hover"),
                            Output(f"{p}-hover", "data"), Input(f"{p}-view", "hoverInfo"),
                            prevent_initial_call=True)

    @app.callback(Output(f"{p}-readout", "children"), Input(f"{p}-hover", "data"),
                  State(f"{p}-key", "data"), State(f"{p}-result", "value"),
                  State(f"{p}-energy", "value"), State(f"{p}-frame", "value"),
                  State(f"{p}-colorby", "value"), State(f"{p}-hist", "value"),
                  prevent_initial_call=True)
    def _hover(h, key, item, energy, frame, colorby, hist):
        from dash import html
        view = get_view(key)
        if view is not None and h and h.get("rt") is not None:    # on a ray-traced picture
            try:
                return [html.Div(t) for t in view.ray_probe(
                    *h["rt"], _opts(item, energy, None, None, None, None, colorby, hist), frame)]
            except Exception:
                traceback.print_exc()
                return []
        if view is None or not h or h.get("p") is None:
            return []
        P = np.asarray(h["p"], float)
        lo, hi = view.scene.lo, view.scene.hi
        pad = 0.02 * (hi - lo)
        if np.any(P < lo - pad) or np.any(P > hi + pad):
            return []                                  # on a back wall, not on the model
        try:
            lines = view.probe(h["p"], h.get("r"), h.get("id"),
                               _opts(item, energy, None, None, None, None, colorby, hist), frame)
        except Exception:                              # a read-out must never break the page
            traceback.print_exc()
            return []
        return [html.Div(t) for t in lines]

    # export ---------------------------------------------------------------------------
    @app.callback(Output(f"{p}-download", "data"), Input(f"{p}-export", "n_clicks"),
                  State(f"{p}-key", "data"), State(f"{p}-planes", "data"),
                  State(f"{p}-hidden", "data"), State(f"{p}-result", "value"),
                  State(f"{p}-energy", "value"), State(f"{p}-thr", "value"),
                  State(f"{p}-scale", "value"), State(f"{p}-vmin", "value"),
                  State(f"{p}-vmax", "value"), State(f"{p}-colorby", "value"),
                  State(f"{p}-hist", "value"), State(f"{p}-frame", "value"),
                  State(f"{p}-draw", "value"), State(f"{p}-fog", "value"),
                  State(f"{p}-cmap", "value"), State(f"{p}-geostyle", "value"),
                  prevent_initial_call=True)
    def _export(_, key, planes, hidden, item, energy, thr, scale, vmin, vmax,
                colorby, hist, frame, draw, fog, cmap, geostyle):
        view = get_view(key)
        if view is None:
            raise PreventUpdate
        opts = _opts(item, energy, thr, scale, vmin, vmax, colorby, hist, draw, fog, cmap,
                     geostyle)
        html_text, name = export_html(view, planes, None, hidden or [], opts, frame)
        return dcc.send_string(html_text, name)

    # ray-traced geometry ----------------------------------------------------------------
    rtview.register(app, p, refresh=[Input(f"{p}-planes", "data"), Input(f"{p}-hidden", "data"),
                                     Input(f"{p}-geostyle", "value"), Input(f"{p}-draw", "value")])

    @app.callback(Output(f"{p}-rt-cfg", "data"), Output(f"{p}-rendergrp", "style"),
                  Output(f"{p}-geostylegrp", "style"), Output(f"{p}-render", "style"),
                  Output(f"{p}-geostylesep", "style"),
                  Input(f"{p}-render", "value"), Input(f"{p}-key", "data"),
                  Input(f"{p}-geostyle", "value"), Input(f"{p}-draw", "value"),
                  prevent_initial_call=True)
    def _rt_cfg(render, key, geostyle, draw):
        """Which layers the traced picture stands in for, and whether it is on."""
        view = get_view(key) if key else None
        can = view is not None and view.can_trace
        ids = [f"{p}-view-{k}" for k in view.ray_standins] if can else []
        shown = {"display": "flex", "alignItems": "center"}
        return (rtview.config(p, f"{p}-view", can and render == "ray", ids, key,
                              hover=can and view.ray_style_for(geostyle, draw) == "solid"),
                shown if can or _has_overlay(view) else HIDE,
                shown if _has_overlay(view) else HIDE,
                {"display": "inline-block"} if can else HIDE,         # (no numba: mesh only)
                {"marginLeft": "10px"} if can else HIDE)

    # the geometry layer's opacity follows the style (its colours come with the payload)
    @app.callback(Output(f"{p}-view-geo", "property"), Input(f"{p}-geostyle", "value"),
                  Input(f"{p}-draw", "value"), Input(f"{p}-key", "data"))
    def _geo_property(geostyle, draw, key):
        if not _has_overlay(get_view(key) if key else None):
            raise PreventUpdate
        return geometry_property(geometry_look(geostyle, draw))

    @app.callback(Output(f"{p}-rt-pic", "data"), Input(f"{p}-rt-cam", "data"),
                  State(f"{p}-planes", "data"), State(f"{p}-hidden", "data"),
                  State(f"{p}-render", "value"), State(f"{p}-key", "data"),
                  State(f"{p}-geostyle", "value"), State(f"{p}-draw", "value"),
                  prevent_initial_call=True)
    def _trace(cam, planes, hidden, render, key, geostyle, draw):
        """Trace the camera the browser is showing.  It reports it (with a running number)
        whenever it comes to rest and whenever the cut or the hidden cells change."""
        if render != "ray" or not cam or not key or cam.get("key") != key:
            raise PreventUpdate
        view = get_view(key)
        if view is None or not view.can_trace:
            raise PreventUpdate
        try:
            return view.ray_shot(cam, f"{p}-view", planes or [], hidden or [],
                                 cancel=rtview.latest(p, cam), geostyle=geostyle,
                                 draw=draw)
        except rtview.raytrace.Cancelled:
            raise PreventUpdate                         # a newer camera is being traced
        except Exception as e:                          # shown in the view's corner
            traceback.print_exc()
            return rtview.failed(f"{p}-view", cam, e)

    register_legend(app, p)
    cutbar.register(app, p)


def export_html(view, normal, fraction, hidden, opts, frame=None):
    """(standalone HTML, file name) of a view as it is shown, with every time bin."""
    kw = {"all_frames": True} if view.kind in ("fmesh", "um", "ww") else {}
    r = view.compute(normal, fraction, hidden, opts, frame=frame, **kw)
    fog = r["payloads"].get("fog")
    if fog and fog.get("map_uid"):                   # the page carries its own fog map
        fog["map"] = view.fog_map(opts.get("item"))["map"]
    labels, play, fdef = _frames(view, opts.get("item"))
    layers = [LayerSpec("geo", "polys", geometry_property(
                  geometry_look(opts.get("geostyle"), opts.get("draw"))))
              if L.key == "geo" else L
              for L in _layers_for(view) if L.key in r["payloads"]]
    legend_html = view.legend.html(hidden) if view.legend is not None else ""
    f = fdef if frame is None else int(frame)
    title = r["title"]                    # the time bin is shown by the page's player
    page = standalone_html(view.scene, layers, r["payloads"], title,
                           camera=view.scene.camera_for(
                               normal if fraction is not None else cutbar.first_normal(normal)),
                           legend_html=legend_html,
                           colorbar=r["colorbar"], frame=f, play_frames=play,
                           frame_labels=labels, interval_ms=PLAY_MS)
    stem = os.path.splitext(os.path.basename(getattr(view, "path", None) or "geometry"))[0]
    return page, f"{stem}_view.html"


def build_app(path="", deck="", title="mcnpviz"):
    """The stand-alone viewer app (a file bar and one viewer), opening ``path`` with ``deck``."""
    import dash
    app = dash.Dash(__name__, title=title, suppress_callback_exceptions=True)
    from dash import html
    app.layout = html.Div(layout("mv", path or "", deck or ""),
                          style={"height": "100vh", "margin": 0})
    register(app, "mv")
    return app


def main(argv=None) -> int:
    """``mcnpviz [file] [--deck deck.i]``: the viewer in the browser."""
    ap = argparse.ArgumentParser(prog="mcnpviz", description=(
        "3-D viewer for MCNP results: FMESH (runtape), EEOUT (UM) and PTRAC HDF5 files, "
        "with the CSG geometry of the input deck for reference."))
    ap.add_argument("results", nargs="?", default="", help="runtape / EEOUT / PTRAC .h5")
    ap.add_argument("--deck", default="", help="MCNP input deck (CSG geometry overlay)")
    ap.add_argument("--port", type=int, default=8050)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--html", metavar="OUT", help="write a standalone HTML view and exit")
    ap.add_argument("--threshold", type=float, default=0.1,
                    help="with --html: grey cells above this relative error (default 0.1)")
    ap.add_argument("--draw", choices=("cells", "volume"), default="cells",
                    help="with --html: cells (each voxel / element coloured) or volume (fog)")
    ap.add_argument("--cmap", choices=list(CMAPS), default=DEFAULT_CMAP,
                    help=f"with --html: colour scale (default {DEFAULT_CMAP})")
    a = ap.parse_args(argv)
    if a.html:
        view = open_view(a.results or None, a.deck or None)
        opts = _opts(view.default_item() if hasattr(view, "default_item") else None, None,
                     a.threshold, "log", None, None, "particle", 1000, a.draw, 0, a.cmap)
        page, _ = export_html(view, NORMAL, 0.5, getattr(view, "initial_hidden", []), opts)
        with open(a.html, "w", encoding="utf-8") as f:
            f.write(page)
        print(f"wrote {a.html}")
        return 0
    app = build_app(a.results, a.deck)
    app.run(debug=a.debug, host=a.host, port=a.port)
    return 0


if __name__ == "__main__":                                       # pragma: no cover
    sys.exit(main())
