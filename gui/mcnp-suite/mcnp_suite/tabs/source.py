"""The Source tab: the SDEF and KCODE cards (from the catalogue, ``cards``; KSRC inside
KCODE's block), then their distributions, the decay source, and the arbitrary (RSSA) source
at the bottom; each section in its own ``source_*`` module."""
from __future__ import annotations

from dash import Input, State, callback, html

from ..ui.widgets import HIDE
from . import cards, source_arbitrary, source_decay, source_distributions, source_ksrc

TAB = "Sources"
VIEW = f"view-{TAB}"                # (app.py: set while the tab is open)


def panel():
    """The Source tab."""
    return html.Div([
        cards.card_list(TAB),
        source_distributions.section(),
        source_ksrc.stores(),
        source_decay.section(),
        source_arbitrary.section(),
        cards.signature_store(TAB),
    ], id=f"panel-{TAB}", className="panel", style=HIDE)


@callback(*cards.outputs(TAB), State("editor", "value"), State("panel-tabs", "data"),
          State(f"sig-{TAB}", "data"), Input(VIEW, "data"), prevent_initial_call=True)
def draw(text, active, sig, _view):
    """The tab's cards, when it is open and they changed."""
    return cards.draw(text, active, sig, TAB)
