"""Editor adapter — the one place the DashCodeMirror6 component is wired in.

Contract the rest of the app relies on: a component with ``id`` and a two-way ``value``
(str) prop, plus ``diagnostics`` (read by the status bar; always [] for the fallback).

The component is ``dashcodemirror6.Dashcodemirror6`` (the ``DashCodeMirror6`` folder of
the MCNP Tool Suite: Lezer MCNP grammar, highlighting, completion, hover docs, deck
checks, 128-column ruler).  It is used when installed or when its built package is found
next to the GUI (``siblings.py``).  Without it a plain textarea with the same contract
stands in so the app still runs; ``EDITOR`` says which one is in use.
"""
from dash import dcc

try:
    from dashcodemirror6 import Dashcodemirror6 as _CM6
    EDITOR = "codemirror"
except Exception:  # pragma: no cover - ImportError, or a folder without the built bundle
    _CM6 = None
    EDITOR = "textarea"


# The editor tells the app its text once typing has paused this long: every report sets off
# the open tab's redraw (and the plotter's, when the geometry changed), so a report at
# every short pause between words would keep the browser busy while someone types.
DEBOUNCE_MS = 500


def Editor(id: str, value: str, dark: bool = False):
    """The deck editor: DashCodeMirror6 when it is there (MCNP highlighting and checks), else a
    plain text area with the same props."""
    if _CM6 is not None:
        return _CM6(id=id, value=value, language="mcnp", theme="one-dark" if dark else "one-light",
                    height="100%", width="100%", maxColumns=128, debounce=DEBOUNCE_MS,
                    className="editor editor-cm6")
    return dcc.Textarea(id=id, value=value, spellCheck=False,
                        className="editor editor-fallback")
