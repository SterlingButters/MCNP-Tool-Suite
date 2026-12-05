"""Geometry tab › Cells and surfaces: what uses a cell or surface (dependents), what it is
built from (precedents), and renumbering one, or a range, everywhere the deck names it
(``refs``). Renumbering refuses numbers another cell / surface already has; the changed
lines are shown before anything is written."""
from __future__ import annotations

from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..deck import refs
from ..ui import drawn, widgets
from ..ui.widgets import HIDE, num
from .parameterization import deck_model

VIEW = "view-Geometry"            # the Geometry tab's view (app.py)

SHOW_LINES = 30


def _number(id, placeholder):
    """A cell / surface number (a whole number from 1)."""
    return num(id, placeholder=placeholder, step=1, min=1)


def section():
    """The Cells and surfaces section of the Geometry tab."""
    return widgets.section(
        "Cells and surfaces",
        html.Div("What uses a cell or surface (its dependents: cells, tallies, source and "
                 "other cards, and what uses those), what it is built from (its precedents), "
                 "and renumbering it everywhere the deck names it.", className="hint"),
        html.Div([
            dcc.RadioItems(id="ref-kind", value="cell", inline=True, className="segmented",
                           options=[{"label": "Cell", "value": "cell"},
                                    {"label": "Surface", "value": "surface"}]),
            dcc.Dropdown(id="ref-id", options=[], placeholder="pick one", className="grow",
                         maxHeight=360),
            html.Button("Dependents", id="ref-dep", title="what uses it, and what uses those"),
            html.Button("Precedents", id="ref-prec", title="what it is built from"),
        ], className="row"),
        html.Div(id="ref-tree", className="ref-tree"),
        dcc.Store(id="ref-mode"), drawn.store("ref-id-drawn"),
        html.Div("Renumber", className="subhead"),
        html.Div([
            dcc.RadioItems(id="ref-how", value="one", inline=True, className="segmented",
                           options=[{"label": "the one picked", "value": "one"},
                                    {"label": "a range", "value": "range"}]),
            html.Span([html.Span("to", className="muted"), _number("ref-new", "new number")],
                      id="ref-one", className="row tight"),
            html.Span([html.Span("from", className="muted"), _number("ref-lo", "first"),
                       html.Span("to", className="muted"), _number("ref-hi", "last"),
                       html.Span("become", className="muted"), _number("ref-start", "start"),
                       html.Span("onward", className="muted")],
                      id="ref-range", className="row tight", style=HIDE),
        ], className="row wrap"),
        html.Div(id="ref-preview"),
        html.Div([html.Button("Renumber", id="ref-go", className="primary", disabled=True),
                  html.Span(id="ref-msg", className="muted")], className="row top-gap"),
        id="ref-section")


def _tree(nodes):
    if not nodes:
        return None
    items = []
    for n in nodes:
        bits = [html.Span(n.label, className="ref-label")]
        if n.how:
            bits.append(html.Span(f" — {n.how}", className="muted"))
        if n.more:
            bits.append(html.Span(f"  (+{n.more} more)", className="muted"))
        kids = _tree(n.kids)
        items.append(html.Li(bits + ([kids] if kids else [])))
    return html.Ul(items)


def _mapping(text, kind, how, pick, new, lo, hi, start):
    if how == "one":
        if pick in (None, "") or new in (None, ""):
            return None
        return {int(pick): int(new)}
    if None in (lo, hi, start) or "" in (lo, hi, start):
        return None
    if int(hi) < int(lo):
        raise ValueError("the range ends before it starts")
    m = refs.range_map(refs.exists(text, kind), int(lo), int(hi), int(start))
    if not m:
        raise ValueError(f"no {kind} numbered {lo}–{hi}")
    return m


def _summary(kind, m):
    pairs = sorted(m.items())
    shown = ", ".join(f"{a}→{b}" for a, b in pairs[:6]) + (" …" if len(pairs) > 6 else "")
    return f"{len(pairs)} {kind}{'s' if len(pairs) != 1 else ''}: {shown}"


@callback(Output("ref-id", "options"), Output("ref-id", "value"),
          Output("ref-id-drawn", "data"),
          State("editor", "value"), State("study-preview", "value"), Input("ref-kind", "value"),
          State("ref-id", "value"), Input(VIEW, "data"),
          State("ref-id-drawn", "data"),
          prevent_initial_call=True)
@drawn.view("value")
def options(text_, preview_, kind, value, _view):
    """The cells or surfaces the deck defines, to pick from."""
    model = deck_model(text_, preview_)
    model = model or {}
    if kind == "cell":
        opts = [{"label": f"{c['id']}" + (f" · {c['comment']}" if c.get("comment") else ""),
                 "value": c["id"]} for c in model.get("cells", [])]
    else:
        opts = [{"label": " · ".join([s["id"], s["kind"]] + ([s["comment"]]
                                                            if s.get("comment") else [])),
                 "value": int(s["id"])} for s in model.get("surfaces", [])
                if s["id"].isdigit()]
    keep = value if value in [o["value"] for o in opts] else None
    return opts, keep


@callback(Output("ref-tree", "children"), Output("ref-mode", "data"),
          Input("ref-dep", "n_clicks"), Input("ref-prec", "n_clicks"),
          Input("ref-id", "value"), State("editor", "value"),
          State("ref-kind", "value"), State("ref-mode", "data"), Input(VIEW, "data"), prevent_initial_call=True)
def tree(_d, _p, pick, text, kind, mode, _view):
    """What uses the picked cell or surface (dependents) or what it is built from (precedents)."""
    trig = ctx.triggered_id
    mode = {"ref-dep": "dep", "ref-prec": "prec"}.get(trig, mode)
    if mode is None or pick is None:
        return (html.Div("Pick one, then Dependents or Precedents.", className="muted")
                if trig in ("ref-dep", "ref-prec") else None), mode
    fn = refs.dependents if mode == "dep" else refs.precedents
    try:
        nodes = fn(text or "", kind, int(pick))
    except Exception as e:                      # noqa: BLE001 - the deck mid-edit
        return html.Div(f"✕ {e}", className="err"), mode
    what = f"{kind} {pick}"
    head = (f"What uses {what}" if mode == "dep" else f"What {what} is built from")
    if not nodes:
        return html.Div(f"{head}: nothing" + (" — renumbering it changes only its own "
                                              "card" if mode == "dep" else ""),
                        className="muted"), mode
    return [html.Div(head, className="subhead"), _tree(nodes)], mode


@callback(Output("ref-one", "style"), Output("ref-range", "style"),
          Input("ref-how", "value"), prevent_initial_call=True)
def how_fields(how):
    """One number or a range to renumber."""
    return (None, HIDE) if how == "one" else (HIDE, None)


@callback(Output("ref-preview", "children"), Output("ref-go", "disabled"),
          Input("ref-how", "value"), Input("ref-kind", "value"), Input("ref-id", "value"),
          Input("ref-new", "value"), Input("ref-lo", "value"), Input("ref-hi", "value"),
          Input("ref-start", "value"), State("editor", "value"), Input(VIEW, "data"), prevent_initial_call=True)
def preview(how, kind, pick, new, lo, hi, start, text, _view):
    """The lines the renumbering changes, before anything is written."""
    text = text or ""
    try:
        m = _mapping(text, kind, how, pick, new, lo, hi, start)
        if m is None:
            return None, True
        out, changed, notes = refs.renumber(text, kind, m)
    except ValueError as e:
        return html.Div(f"✕ {e}", className="err"), True
    if not changed:
        return html.Div("Nothing changes.", className="muted"), True
    lines = out.split("\n")
    rows = [f"{i + 1:>5}  {lines[i]}" for i in changed[:SHOW_LINES]]
    if len(changed) > SHOW_LINES:
        rows.append(f"      … {len(changed) - SHOW_LINES} more lines")
    return [html.Div(f"{_summary(kind, m)} · {len(changed)} line"
                     f"{'s' if len(changed) != 1 else ''} change:", className="muted"),
            html.Pre("\n".join(rows), className="card-preview"),
            *[html.Div(f"⚠ {n}", className="warn") for n in notes]], False


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("ref-msg", "children"), Output("ref-new", "value"),
          Output("ref-id", "value", allow_duplicate=True),
          Input("ref-go", "n_clicks"),
          State("ref-how", "value"), State("ref-kind", "value"), State("ref-id", "value"),
          State("ref-new", "value"), State("ref-lo", "value"), State("ref-hi", "value"),
          State("ref-start", "value"), State("editor", "value"),
          prevent_initial_call=True)
def go(_n, how, kind, pick, new, lo, hi, start, text):
    """Renumber everywhere the deck names it."""
    try:
        m = _mapping(text or "", kind, how, pick, new, lo, hi, start)
        if not m:
            raise PreventUpdate
        out, changed, notes = refs.renumber(text or "", kind, m)
    except ValueError as e:
        return no_update, html.Span(f"✕ {e}", className="err"), no_update, no_update
    msg = f"Renumbered {_summary(kind, m)} ({len(changed)} lines)"
    if notes:
        msg += " · ⚠ " + "; ".join(notes)
    follow = m.get(int(pick)) if pick not in (None, "") and int(pick) in m else no_update
    return {"text": out, "message": msg}, msg, None, follow
