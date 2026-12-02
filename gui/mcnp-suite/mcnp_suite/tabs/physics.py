"""The Physics tab: the particles transported (MODE, as a table of every particle), the
per-cell physics parameters, and the physics cards from the catalogue (``cards``)."""
from __future__ import annotations

from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..deck import cardio, cardspec
from ..ui.widgets import HIDE, section, table
from . import cards

TAB = "Physics"
VIEW = f"view-{TAB}"                # (app.py: set while the tab is open)
MODE_COLUMNS = [{"name": "Symbol", "id": "symbol"}, {"name": "Particle", "id": "name"},
                {"name": "ipt", "id": "ipt", "type": "numeric"},
                {"name": "Mass (MeV)", "id": "mass", "type": "numeric"},
                {"name": "Default cutoff (MeV)", "id": "cut", "type": "numeric"}]


def panel():
    """The Physics tab."""
    return html.Div([
        section(
            "Particles transported (MODE)",
            html.Div("Tick the particles to transport (the MODE card; MCNP 6.3 Table 4.3). "
                     "Positrons (f) can't be on MODE: they come with electrons (e). An "
                     "anti-particle can also be written as −symbol on the card. No MODE card = "
                     "neutrons only.", className="hint"),
            table("mode-table", MODE_COLUMNS, fit=True, compact=True, row_selectable="multi",
                  selected_rows=[], page_action="none", filter_action="native",
                  sort_action="native", filter_options={"case": "insensitive"},
                  style_table={"maxHeight": "250px"},
                  style_cell_conditional=[
                      {"if": {"column_id": c}, "width": w}
                      for c, w in (("symbol", "11%"), ("name", "41%"), ("ipt", "10%"),
                                   ("mass", "19%"), ("cut", "19%"))],
                  style_data_conditional=[
                      {"if": {"filter_query": '{symbol} = "f"'}, "color": "var(--muted)",
                       "fontStyle": "italic"},
                      {"if": {"column_id": "symbol"}, "fontFamily": "var(--mono)",
                       "fontWeight": 600}]),
            html.Div(id="mode-note", className="muted status-line"),
            dcc.Store(id="mode-refresh", data=0)),
        cards.cell_section(TAB, "Cell parameters"),
        cards.card_list(TAB),
        cards.signature_store(TAB),
    ], id=f"panel-{TAB}", className="panel", style=HIDE)


def mode_rows(text: str) -> tuple[list[dict], list[int], str]:
    """(the particle table, indices of the rows on MODE, a note on what's on the card)."""
    card = cardio.get(text, "MODE")
    on = [t.lower() for t in (card or ["n"])]
    rows = [{"id": sym, "symbol": sym, "name": name, "ipt": ipt,
             "mass": None if mass != mass else mass, "cut": cut}
            for ipt, name, sym, mass, cut in cardspec.PARTICLES]
    sel = [i for i, r in enumerate(rows) if r["symbol"] in on]
    anti = [t for t in on if t.startswith("-") and len(t) > 1]
    unknown = [t for t in on if t not in {r["symbol"] for r in rows} and t not in anti]
    note = ("MODE " + " ".join(on) if card else "No MODE card: neutrons only") + (
        f" · also on the card: {' '.join(anti + unknown)}" if anti or unknown else "")
    return rows, sel, note


def mode_tokens(text: str, symbols: list[str]) -> list[str] | None:
    """The MODE card for the ticked symbols (table order); entries the table doesn't show
    (anti-particles written −x) are kept."""
    order = [p[2] for p in cardspec.PARTICLES]
    keep = [t for t in (cardio.get(text, "MODE") or []) if t.startswith("-")]
    picked = [x for x in order if x in set(symbols)]
    bad = [x for x in picked if x in cardspec.NOT_ON_MODE]
    if bad:
        raise ValueError("positrons (f) can't be on MODE: tick electrons (e), they come with them")
    toks = picked + keep
    return toks or None


@callback(*cards.outputs(TAB), Output("mode-table", "data"),
          Output("mode-table", "selected_rows"), Output("mode-note", "children"),
          State("editor", "value"), State("panel-tabs", "data"), Input("mode-refresh", "data"),
          State(f"sig-{TAB}", "data"), Input(VIEW, "data"), prevent_initial_call=True)
def draw(text, active, _refresh, sig, _view):
    """The tab's cards and tables, when it is open and they changed."""
    return (cards.draw(text, active, sig, TAB, force=ctx.triggered_id == "mode-refresh")
            + list(mode_rows(text)))


@callback(Output("card-edit", "data", allow_duplicate=True), Output("mode-refresh", "data"),
          Input("mode-table", "selected_row_ids"), State("editor", "value"),
          State("mode-refresh", "data"), prevent_initial_call=True)
def mode_edit(mode_ids, text, refresh):
    """The ticked particles as the MODE card; a refused tick snaps back."""
    if mode_ids is None or text is None:
        raise PreventUpdate
    bump = (refresh or 0) + 1                    # the table shows the deck again after
    try:
        toks = mode_tokens(text, mode_ids)
    except ValueError as err:
        return {"text": text, "message": f"✕ {err}"}, bump
    new = cardio.put(text, "MODE", toks)
    if new == text:
        return no_update, bump
    return {"text": new, "message": ("MODE " + " ".join(toks)) if toks
            else "MODE removed: neutrons only"}, no_update
