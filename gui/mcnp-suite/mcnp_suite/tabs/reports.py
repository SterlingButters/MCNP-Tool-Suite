"""The Reports tab: the print tables (tick the tables the run writes to its output file),
then the output-control cards from the catalogue (``cards``).

Under them, a table of the tallies with their print order (FQ) and fluctuation-chart bin
(TF), typed per tally (``tally_assign``).

The ticks are the PRINT card (``reports``): the table writes the shortest card giving
exactly the ticked set, through ``card-edit``, so the editor stays the one place the deck
lives. Basic tables are always printed (ticked and locked); 161 / 162 follow 160 and 87
brings 85, as MCNP does. The output-control cards (PRDMP, TALNP, LOST, DBCN …) follow
below, from the card catalogue.
"""
from __future__ import annotations

from dash import Input, Output, State, callback, ctx, html, no_update
from dash.exceptions import PreventUpdate

from ..deck import cardio, reports
from ..ui.widgets import HIDE, section, table
from . import cards, tally_assign

TAB = "Reports"
VIEW = f"view-{TAB}"                # (app.py: set while the tab is open)

TYPE_LABEL = {"basic": "always", "default": "default", "optional": "on request",
              "shorten": "short by default"}
COLUMNS = [{"name": "#", "id": "n", "type": "numeric"},
           {"name": "Printed", "id": "kind"},
           {"name": "Table", "id": "table"}]
ROWS = [{"id": n, "n": n, "kind": TYPE_LABEL[t], "table": d} for n, t, d in reports.TABLES]
ORDER = [n for n, _, _ in reports.TABLES]


def current(text: str):
    """The PRINT card's tokens (None: no card) and the tables it prints (basic included)."""
    tokens = cardio.get(text or "", "PRINT")
    return tokens, reports.printed(tokens) | reports.BASIC


def selected_rows(shown):
    """The table's rows of the printed tables."""
    return [i for i, n in enumerate(ORDER) if n in shown]


def wanted_from(rows):
    """The controllable tables of the ticked rows."""
    return {ORDER[i] for i in rows or []} & reports.CONTROLLABLE


def panel():
    """The Reports tab."""
    return html.Div([
        section(
            "Print tables",
            html.Div("Tick the tables the output file should carry (the PRINT card, Table "
                     "5.27). “always” tables can't be turned off; 161 / 162 go with 160, and "
                     "87 needs 85. Ticking 175 prints the keff table for every cycle.",
                     className="hint"),
            table("rp-table", COLUMNS, fit=True, data=ROWS, row_selectable="multi",
                  selected_rows=[], page_action="none", filter_action="native",
                  sort_action="native", filter_options={"case": "insensitive"},
                  style_data_conditional=[
                      {"if": {"filter_query": '{kind} = "always"'}, "opacity": 0.6}],
                  style_table={"maxHeight": "360px"},
                  style_cell_conditional=[{"if": {"column_id": c}, "width": w}
                                          for c, w in (("n", "9%"), ("kind", "20%"))]),
            html.Div([html.Button("Select shown", id="rp-all"),
                      html.Button("Clear shown", id="rp-none"),
                      html.Button("Defaults", id="rp-default"),
                      html.Button("Everything", id="rp-every")], className="row top-gap"),
            html.Div(id="rp-card", className="mono run-line")),
        tally_assign.layout("reports"),
        cards.card_list(TAB),
        cards.signature_store(TAB),
    ], id=f"panel-{TAB}", className="panel", style=HIDE)


@callback(*cards.outputs(TAB), State("editor", "value"), State("panel-tabs", "data"),
          State(f"sig-{TAB}", "data"), Input(VIEW, "data"), prevent_initial_call=True)
def draw(text, active, sig, _view):
    """The tab's cards, when it is open and they changed."""
    return cards.draw(text, active, sig, TAB)


@callback(Output("rp-table", "selected_rows"), Output("rp-card", "children"),
          State("editor", "value"), State("panel-tabs", "data"), Input(VIEW, "data"), prevent_initial_call=True)
def show(text, active, _view):
    """The print tables ticked as the deck prints them, and its PRINT card."""
    if active != "Reports" or text is None:
        raise PreventUpdate
    tokens, shown = current(text)
    return selected_rows(shown), reports.describe(tokens)


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("rp-table", "selected_rows", allow_duplicate=True),
          Input("rp-table", "selected_rows"), Input("rp-all", "n_clicks"),
          Input("rp-none", "n_clicks"), Input("rp-default", "n_clicks"),
          Input("rp-every", "n_clicks"),
          State("rp-table", "derived_virtual_row_ids"), State("editor", "value"),
          State("panel-tabs", "data"), prevent_initial_call=True)
def write(rows, _a, _n, _d, _e, visible, text, active):
    """The ticked tables (or a shortcut: shown, none, defaults, everything) as the PRINT card."""
    if active != "Reports" or text is None:
        raise PreventUpdate
    tokens, shown = current(text)
    trig = ctx.triggered_id
    visible = set(visible or [])
    if trig == "rp-all":
        wanted = shown | visible
    elif trig == "rp-none":
        wanted = shown - visible
    elif trig == "rp-default":
        wanted = set(reports.DEFAULT)
    elif trig == "rp-every":
        wanted = set(reports.EVERYTHING)
    else:
        wanted = wanted_from(rows)
        # what was unticked wins over the links (unticking 85 drops 87 too)
        if 85 not in wanted:
            wanted.discard(87)
    wanted &= reports.CONTROLLABLE
    new = reports.card(wanted)
    target = selected_rows(reports.normalise(wanted) | reports.BASIC)
    ticks = no_update if sorted(rows or []) == target else target   # locked / linked rows
    if reports.normalise(wanted) == reports.printed(tokens):
        if ticks is no_update:
            raise PreventUpdate                       # a re-draw: nothing to write
        return no_update, ticks
    msg = "PRINT card removed" if new is None else reports.describe(new)
    return {"text": cardio.put(text, "PRINT", new), "message": msg}, ticks
