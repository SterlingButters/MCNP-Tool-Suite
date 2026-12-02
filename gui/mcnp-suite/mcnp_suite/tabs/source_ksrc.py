"""Sources tab › KCODE card › KSRC: the starting points (as the deck has them, editable)
and the search for points in the fuel (``ksrc``): pick the fuel materials, sample the
geometry, look at the card, write it. They are drawn inside the KCODE card's block
(``cards.EXTRAS``); KSRC is not in the card list itself (``cards.OWN_SECTION``)."""
from __future__ import annotations

from dash import Input, Output, State, callback, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import jobs
from ..deck import cardio, syntax
from ..source import ksrc
from ..ui.widgets import card_preview, num, row, text_input
from . import cards
from .parameterization import deck_model

VIEW = "view-Sources"            # the Sources tab's view (app.py)


def stores():
    """What outlives a redraw of the card list: the search's job, its card, its poll."""
    return html.Div([dcc.Store(id="ks-job"), dcc.Store(id="ks-lines"),
                     dcc.Interval(id="ks-poll", interval=500, disabled=True)])


def in_kcode(text: str):
    """The KSRC part of the KCODE card's block (redrawn with the card list)."""
    toks = cardio.get(text or "", "KSRC")
    if toks is None:
        now = [html.Div("○ No KSRC card in the deck.", className="muted")]
    else:
        try:
            n = len(ksrc.read(text or ""))
            head = f"● {n:,} point{'s' if n != 1 else ''} in the deck"
        except ValueError as e:
            head = f"● ✕ {e}"
        c = cardio.data_cards(text or "")["KSRC"]
        now = [html.Div(head, className="muted"),
               card_preview(syntax.blocks(text or "").lines[c.start:c.end + 1], limit=12,
                            keep_end=2)]
    return html.Div([
        html.H4("KSRC: initial fission source points", className="card-group"),
        html.Div("The starting points of the first cycle (§5.8.11): x y z of each, in "
                 "fissile material.", className="hint"),
        html.Div(now, id="ks-card"),
        html.Div([html.Span("Points", className="label"),
                  text_input("ks-entries", " ".join(toks or []),
                             "x y z  x y z …  (empty: no KSRC card)")],
                 className="wwg-row ks-points"),
        html.Span(id="ks-entries-msg", className="muted"),
        html.H4("Find points in the fuel", className="card-group"),
        html.Div("One (or a few) per fuel cell, near its centre, in every lattice element and "
                 "filled universe, each labelled with its cell and lattice path so it traces "
                 "back to the geometry.", className="hint"),
        row("Fuel", dcc.Dropdown(id="ks-mats", multi=True, options=[], value=[],
                                 placeholder="materials with fissile nuclides",
                                 className="grow")),
        row("Points per cell", num("ks-per", 1, min=1, max=50, step=1),
            "more than one: spread along the cell's longest direction"),
        row("Grid spacing", num("ks-spacing", placeholder="auto", min=0),
            "cm; a cell thinner than this can be missed"),
        html.Div([html.Button("Find points", id="ks-go"),
                  html.Span(id="ks-status", className="muted")], className="row top-gap"),
        html.Div(id="ks-preview"),
        html.Div([html.Button("Write KSRC", id="ks-write", className="primary", disabled=True),
                  html.Span(id="ks-msg", className="muted")], className="row top-gap"),
    ], className="ks-in-kcode")


cards.EXTRAS["KCODE"] = in_kcode


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("ks-entries-msg", "children"),
          Input("ks-entries", "n_submit"), Input("ks-entries", "n_blur"),
          State("ks-entries", "value"), State("editor", "value"), prevent_initial_call=True)
def entries(_s, _b, value, text):
    """The points typed: written as the KSRC card (empty: the card goes)."""
    toks = (value or "").split()
    if toks == (cardio.get(text or "", "KSRC") or []):
        raise PreventUpdate
    new = cardio.put(text or "", "KSRC", toks or None)
    if toks:
        try:
            ksrc.read(new)
        except ValueError as e:
            return no_update, html.Span(f"✕ {e}", className="err")
    msg = "KSRC written" if toks else "KSRC taken out"
    return {"text": new, "message": msg}, msg


@callback(Output("ks-mats", "options"), Output("ks-mats", "value"),
          State("editor", "value"), State("study-preview", "value"),
          State("ks-mats", "value"), Input(VIEW, "data"), Input("ks-mats", "id"))
def mats(text_, preview_, value, _view, _drawn):
    """The deck's materials with fissile nuclides, to pick the fuel from (when the KCODE
    card is drawn, and as the deck changes)."""
    model = deck_model(text_, preview_)
    model = model or {}
    opts = [{"label": f"M{m['id']}" + (f" · {m['label']}" if m.get("label") else ""),
             "value": m["id"]} for m in model.get("materials", [])]
    have = {o["value"] for o in opts}
    keep = [v for v in (value or []) if v in have]
    return opts, keep or ksrc.fuel_materials(model)


@callback(Output("ks-job", "data"), Output("ks-poll", "disabled"),
          Output("ks-status", "children"),
          Input("ks-go", "n_clicks"), State("editor", "value"),
          State("ks-mats", "value"), State("ks-spacing", "value"),
          State("ks-per", "value"), State("ks-job", "data"),
          prevent_initial_call=True)
def go(_n, text, mats_, spacing, per, old):
    """Find the points in the fuel cells."""
    if not _n:                                   # (the button drawn anew with the cards)
        raise PreventUpdate
    jobs.cancel(old)
    if not mats_:
        return no_update, True, html.Span("✕ Pick the fuel materials", className="err")
    jid = jobs.start("ksrc", lambda job: ksrc.pick(text or "", mats_, spacing or None,
                                                   per or 1, job))
    return jid, False, "Sampling the geometry…"


@callback(Output("ks-status", "children", allow_duplicate=True),
          Output("ks-preview", "children"), Output("ks-lines", "data"),
          Output("ks-write", "disabled"), Output("ks-poll", "disabled", allow_duplicate=True),
          Input("ks-poll", "n_intervals"), State("ks-job", "data"),
          prevent_initial_call=True)
def poll(_n, jid):
    """The search's progress; the KSRC card when done."""
    j = jobs.get(jid)
    if j is None:
        return no_update, no_update, no_update, no_update, True
    if j.status == "running":
        return (j.lines[-1] if j.lines else "Sampling…"), no_update, no_update, \
            no_update, False
    if j.status != "done":
        return html.Span(f"✕ {j.error or 'stopped'}", className="err"), None, None, True, True
    p = j.result
    lines = ksrc.card(p)
    head = (f"{len(p.points):,} point{'s' if len(p.points) != 1 else ''} in "
            f"{p.instances:,} fuel cell instance{'s' if p.instances != 1 else ''} "
            f"(grid {p.spacing:.3g} cm)")
    return head, [card_preview(lines, limit=23, keep_end=2),
                  *[html.Div(f"⚠ {n}", className="warn") for n in p.notes]], lines, \
        False, True


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("ks-msg", "children"),
          Input("ks-write", "n_clicks"), State("ks-lines", "data"),
          State("editor", "value"), prevent_initial_call=True)
def write(_n, lines, text):
    """Write the KSRC card."""
    if not _n or not lines:                      # (the button drawn anew with the cards)
        raise PreventUpdate
    new = ksrc.write(text or "", lines)
    msg = f"KSRC: {len(lines)} points written"
    if cardio.get(new, "KCODE") is None:
        msg += " · ⚠ the deck has no KCODE card: KSRC is for criticality problems"
    return {"text": new, "message": msg}, msg
