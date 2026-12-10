"""The plotter's Grids switch: the deck's FMESH tallies, its MESH card (the weight-window
generator's mesh) and the weight-window file the Variance Reduction tab names, drawn over
the deck (``geometry.grids``) — in 3-D as lines on each mesh's outer faces, clipped by the
cut planes; in Slices as the boundaries of the mesh cells the slice crosses. A read-out
names each grid in its colour with its size, and warns of one reaching beyond the geometry
(the Tallies table warns of such an FMESH too): at once from points (≈), then exactly when
that is worked out in the background (``grids.exact_start``; ``exact`` polls for it, and
says in the status bar when it turned a warning on or off)."""
from __future__ import annotations

import numpy as np
from dash import Input, Output, State, callback, dcc, html, no_update, set_props
from dash.exceptions import PreventUpdate

from .. import jobs
from ..geometry import grids as G
from ..ui.widgets import HIDE

VIEW_ID = "geo-view"
LAYER_KEY = "grid"


def tools():
    """The plotter toolbar's Grids switch (and the poll for the grids' exact shares beyond
    the geometry: ``exact``)."""
    return html.Div([dcc.Checklist(
        id="grid-on", value=[], inline=True, className="chips src-switch",
        persistence=True, persistence_type="local",
        options=[{"label": "Grids", "value": "on",
                  "title": "draw the deck's FMESH tallies, its MESH card (the weight-window "
                           "generator's mesh) and the weight-window file the Variance "
                           "Reduction tab names, over the deck"}]),
        dcc.Store(id="grid-exact"), dcc.Interval(id="grid-poll", interval=800, disabled=True)],
        id="grid-grp")


def watch(text) -> None:
    """Poll for the deck's grids' exact shares while they are being worked out (called by
    whatever showed the quick ones)."""
    if G.exact_state(text or "") == "pending":
        set_props("grid-poll", {"disabled": False})


def notice(text) -> str:
    """The status bar's line when the exact shares turned a warning on or off."""
    out = []
    for name, quick, exact in G.flips(text or ""):
        if exact > G.WARN_OUTSIDE:
            out.append(f"⚠ {name}: {100 * exact:.3g} % of it is outside the geometry — the "
                       f"quick estimate from points missed that ({100 * quick:.2g} %)")
        else:
            out.append(f"✓ {name}: only {100 * exact:.3g} % of it is outside the geometry "
                       f"after all (the quick estimate from points said {100 * quick:.2g} %)")
    return " · ".join(out)


@callback(Output("grid-exact", "data"), Output("grid-poll", "disabled"),
          Output("message", "children", allow_duplicate=True),
          Input("grid-poll", "n_intervals"), State("editor", "value"),
          State("grid-exact", "data"), prevent_initial_call=True)
def exact(_n, text, have):
    """The grids' exact shares, once worked out: the read-out and the Tallies table are
    drawn again with them; the status bar says if one turned a warning on or off."""
    st = G.exact_state(text or "")
    if st == "pending":
        raise PreventUpdate
    sha = G.text_key(text or "")
    if st != "done" or have == sha:
        return no_update, True, no_update
    return sha, True, notice(text) or no_update


def overlay():
    """The grids' read-out over the plotter."""
    return html.Div(id="grid-overlay", className="bc-overlay grid-overlay", style=HIDE)


def layer():
    """The plotter's layer of grid lines (coloured by grid)."""
    from mcnpviz.scene import LayerSpec, line_property
    return LayerSpec(LAYER_KEY, "lines", line_property(1.2, opacity=0.75),
                     actor={"pickable": False})


def shown(on, text, ww_path, show) -> list:
    """The grids to draw: none unless the switch is on over the deck."""
    if show != "deck" or "on" not in (on or []):
        return []
    out = G.from_deck(text or "")
    w = G.from_ww((ww_path or "").strip())
    return out + ([w] if w is not None else [])


def payload_for(grids, planes=None):
    from mcnpviz.scene import payload
    P, segs, cols, n = [], [], [], 0
    for g in grids:
        pts, S = G.clip(*G.lines(g), planes)
        if not len(S):
            continue
        P.append(pts)
        segs.append(S + n)
        cols.append(np.tile(g.color, (len(S), 1)))
        n += len(pts)
    if not segs:
        return None
    return payload(np.concatenate(P), [np.concatenate(segs)], "lines",
                   colors=np.concatenate(cols).astype(np.uint8))


# (two callbacks: the layer lives in the 3-D view, which isn't on the page with Slices, and a
# callback with some outputs missing is an error where one with all missing is skipped)
@callback(Output(f"{VIEW_ID}-{LAYER_KEY}-mesh", "state"),
          Input("grid-on", "value"), Input("geo-view-key", "data"),
          Input("geo-planes", "data"), Input("geo-edit", "data"), Input("ww-path", "value"),
          State("editor", "value"), State("geo-show", "value"))
def drawn(on, vkey, planes, _edit, ww_path, text, show):
    """The grids over the deck's 3-D view."""
    from mcnpviz.cutbar import spec_cuts
    from mcnpviz.scene import empty_payload, state_from_payload
    v = jobs.STORE.get(vkey)
    if v is None or not hasattr(v, "scene") or getattr(v, "slices", False):
        raise PreventUpdate
    gs = shown(on, text, ww_path, show)
    pl = v.scene.planes(planes) if planes and spec_cuts(planes) else None
    p = payload_for(gs, pl) if gs else None
    return state_from_payload(p or empty_payload("lines", v.scene.center))


@callback(Output("grid-overlay", "children"), Output("grid-overlay", "style"),
          Input("grid-on", "value"), Input("geo-edit", "data"), Input("ww-path", "value"),
          Input("geo-show", "value"), Input("geo-render", "value"),
          Input("grid-exact", "data"), State("editor", "value"))
def readout(on, _edit, ww_path, show, render, _exact, text):
    """Each grid drawn, named in its colour with its size (in Slices: the figure's
    legend names them)."""
    gs = shown(on, text, ww_path, show)
    if gs:
        watch(text)
    if render == "slice" and gs:
        return [], HIDE
    rows = []
    for g in gs:
        rows.append(html.Div([html.Span("▦ ", style={"color": "rgb(%d,%d,%d)" % g.color}),
                              g.describe(),
                              html.Span(f" · {g.short_warning}", className="grid-warn")
                              if g.warning else None]))
    if any(g.warning for g in gs):
        rows.append(html.Div("outside the geometry: in no cell, or where the mesh's particle "
                             "has zero importance" + ("; ≈ from points, the exact share "
                                                      "follows" if any(
                                                          g.warning and g.exact is None
                                                          for g in gs) else ""),
                             className="bc-note"))
    if "on" in (on or []) and show == "deck" and not gs:
        rows = [html.Div("No FMESH, MESH card or weight-window file to draw",
                         className="bc-note")]
    return rows, ({} if rows else HIDE)


def slice_traces(v, grids) -> list:
    """Heatmap traces of the grids' cell boundaries on each slice panel of ``v`` (a
    SliceView whose figure was just made): one per grid and panel, in the grid's colour."""
    out = []
    for k, cut in sorted((getattr(v, "cuts", None) or {}).items()):
        sd, u, w, o = cut
        U, V = np.meshgrid(np.asarray(sd.u, float), np.asarray(sd.v, float))
        P = o + U[..., None] * u + V[..., None] * w
        ax = "" if k == 0 else str(k + 1)
        for g in grids:
            b = G.boundaries(g, P)
            if not b.any():
                continue
            c = "rgba(%d,%d,%d,0.9)" % g.color
            out.append(dict(
                type="heatmap", x=np.asarray(sd.u, float).tolist(),
                y=np.asarray(sd.v, float).tolist(), z=b.astype(np.uint8).tolist(), zmin=0,
                zmax=1, showscale=False, zsmooth=False, hoverinfo="skip", name=g.name,
                xaxis=f"x{ax}", yaxis=f"y{ax}",
                colorscale=[[0, "rgba(0,0,0,0)"], [0.5, "rgba(0,0,0,0)"], [0.5, c], [1, c]]))
    for g in grids:                                   # named in the legend
        name = g.label() + (f" {g.short_warning}" if g.warning else "")
        out.append(dict(type="scatter", x=[None], y=[None], mode="lines", name=name,
                        line=dict(color="rgb(%d,%d,%d)" % g.color, width=2),
                        hoverinfo="skip", showlegend=True))
    return out
