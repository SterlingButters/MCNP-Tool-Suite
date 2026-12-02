"""The Variance Reduction tab: the run's length first (NPS, CTME: every choice is judged
per history), importances and the other per-cell parameters, the variance-reduction
cards from the catalogue (``cards``), and a weight-window mesh file to look at in the
plotter (its Weight windows view, mcnpviz's viewer) or link into the deck."""
from __future__ import annotations

import os

import dash
from dash import Input, Output, State, callback, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import siblings
from ..deck import cardio
from ..runs import wwgen
from ..ui.widgets import HIDE, section, text_input
from . import cards

try:
    from mcnpviz import app as mv
except Exception:                                    # noqa: BLE001 - noted where it's shown
    mv = None

TAB = "VR"
VIEW = f"view-{TAB}"                # (app.py: set while the tab is open)


def panel():
    """The Variance Reduction tab."""
    return html.Div([
        cards.card_list(TAB, lead=True),
        cards.cell_section(TAB, "Importances and cell parameters"),
        cards.card_list(TAB),
        section(
            "Weight-window mesh",
            html.Div([
                text_input("ww-path",
                           placeholder="WWOUT / WWINP / WWONE file, or the run's folder"),
                dcc.Checklist(id="ww-overlay", value=["deck"], inline=True,
                              options=[{"label": " deck geometry", "value": "deck"}]),
                html.Button("Open", id="ww-open", className="primary"),
            ], className="row"),
            html.Div(id="ww-mesh-summary", className="muted"),
            html.Div(id="ww-note", className="muted status-line"),
            html.Div("Opens in the plotter (Weight windows view). Make one from a run's FMESH "
                     "results in Outputs › Weight windows.", className="hint"),
            html.Div([html.Button("Use this file in the deck", id="ww-link"),
                      html.Span(id="ww-link-status", className="muted")],
                     className="row top-gap"),
            html.Div(id="ww-run-line", className="mono run-line")),
        cards.signature_store(TAB),
    ], id=f"panel-{TAB}", className="panel", style=HIDE)


WWP = "vw"           # mcnpviz id prefix ("ww-…" ids belong to this tab's own file bar)
WW_NAMES = ("wwout", "wwone", "wwinp")


def find_ww(path: str):
    """A weight-window file from a file path or a run folder (MCNP's names first, then any
    file whose content matches). Returns (path or None, message)."""
    from mcnpviz import wwio
    path = os.path.expanduser((path or "").strip())
    if not path:
        return None, "Give a WWOUT / WWINP / WWONE file or the run's folder."
    if os.path.isdir(path):
        names = sorted(os.listdir(path))
        ranked = [n for w in WW_NAMES for n in names if n.lower() == w or n.lower().endswith(w)]
        for n in ranked + [n for n in names if n not in ranked]:
            f = os.path.join(path, n)
            if os.path.isfile(f) and wwio.is_ww(f):
                return f, f"{n} in {path}"
        return None, f"✕ no mesh-based weight-window file in {path}"
    if not os.path.isfile(path):
        return None, f"✕ {path}: no such file"
    if not wwio.is_ww(path):
        return None, (f"✕ {os.path.basename(path)} doesn't start like a mesh-based weight-window "
                      "file (Appendix A: 'if iv ni nr probid', nr = 10 or 16)")
    return path, ""


def ww_stage():
    """The plotter's Weight windows view."""
    return html.Div(_ww_viewer(), id="stage-ww", className="stage-view", style=HIDE)


def _ww_viewer():
    """mcnpviz's viewer (prefix WWP), as in Outputs: the cut bar with up to three planes,
    particle / energy / time / colour controls, legend and axes."""
    if mv is None:
        return html.Div(siblings.missing().get("view") or "mcnpviz is not available",
                        className="placeholder muted")
    return mv.layout(WWP, file_bar=False)


def _ww_hints(text: str) -> list[str]:
    """Where this deck's mesh windows come from or go (§5.12.3–5.12.4)."""
    out = []
    for head, c in cardio.data_cards(text).items():
        if c.name == "WWP":
            vals, _ = cardio.read_positional(list(c.tokens), 5)
            try:
                if vals[4] and float(vals[4]) < 0:
                    out.append(f"{head}: switchn < 0, so MCNP reads the windows from a WWINP file")
            except ValueError:
                pass
    if cardio.get(text, "WWG") is not None:
        out.append("WWG: the generator writes its windows to WWOUT (WWONE: one energy group)")
    return out


def _mesh_summary(text: str) -> str:
    hints = _ww_hints(text)
    s = _mesh_summary_only(text)
    return " · ".join([s] + hints)


def _mesh_summary_only(text: str) -> str:
    kw, _ = cardio.read_keywords(cardio.get(text, "MESH"))
    if not kw:
        return "No MESH card: the generator (WWG) would be cell-based."

    def count(ints, mesh):
        n = sum(int(float(x)) for x in kw.get(ints, "").split()) if kw.get(ints) else \
            len(kw.get(mesh, "").split())
        return n or 1
    i, j, k = count("IINTS", "IMESH"), count("JINTS", "JMESH"), count("KINTS", "KMESH")
    return f"MESH {kw.get('GEOM', 'XYZ')}: {i} × {j} × {k} = {i * j * k} fine meshes"


@callback(*cards.outputs(TAB), Output("ww-mesh-summary", "children"),
          Output(f"cards-lead-{TAB}", "children"),
          State("editor", "value"), State("panel-tabs", "data"), State(f"sig-{TAB}", "data"),
          Input(VIEW, "data"), prevent_initial_call=True)
def draw(text, active, sig, _view):
    """The tab's cards and tables, when it is open and they changed."""
    return cards.draw(text, active, sig, TAB) + [_mesh_summary(text),
                                                 cards.render_cards(text, TAB, lead=True)]


if mv is not None:
    mv.register(dash, WWP, boot=False)    # (global callbacks, like ours)

    @callback(Output(f"{WWP}-request", "data"), Output("ww-note", "children"),
              Output("stage-view", "data", allow_duplicate=True),
              Input("ww-open", "n_clicks"), Input("ww-path", "n_submit"),
              State("ww-path", "value"), State("ww-overlay", "value"),
              State("editor", "value"), prevent_initial_call=True)
    def ww_open(_n, _s, path, overlay, text):
        found, note = find_ww(path)
        if found is None:
            return no_update, note, no_update
        deck_arg = mv.deck_token(text) if (overlay and text) else None
        return {"path": found, "deck": deck_arg}, note, "ww"


@callback(Output("ww-link-status", "children"), Output("ww-run-line", "children"),
          Output("ww-link", "disabled"),
          Input("ww-path", "value"), State("editor", "value"),
          State("editor-file", "data"), Input(VIEW, "data"), prevent_initial_call=True)
def ww_link_status(path, text, efile, _view):
    """Whether the deck reads the file's windows, and how to run with it."""
    found, _ = find_ww(path) if (path or "").strip() else (None, "")
    on = set(wwgen.linked(text or ""))
    linked = ("Deck: WWP:" + ", ".join(sorted(on)) + " read the wwinp file"
              if on else "Deck: no WWP card reads a wwinp file yet")
    if not found:
        return linked, "", True
    try:
        parts = [wwgen.particle_symbol(p) for p in wwgen.file_particles(found)]
    except (OSError, ValueError, IndexError):
        parts = []
    todo = [p for p in parts if p not in on]
    state = (f"File: {', '.join(parts) or 'no particle'} · " + linked
             + (" ✓" if parts and not todo else ""))
    line = "Run with:  " + wwgen.run_line((efile or {}).get("path"), found)
    return state, line, not todo


@callback(Output("card-edit", "data", allow_duplicate=True),
          Input("ww-link", "n_clicks"), State("ww-path", "value"),
          State("editor", "value"), prevent_initial_call=True)
def ww_link(n, path, text):
    """Make the deck read the file's windows (WWP with SWITCHN = −1)."""
    found, note = find_ww(path)
    if not n or found is None or text is None:
        raise PreventUpdate
    parts = wwgen.file_particles(found)
    new, notes = wwgen.link(text, parts)
    heads = ", ".join(f"WWP:{wwgen.particle_symbol(p)}" for p in parts)
    msg = f"{heads}: lower bounds from the wwinp file (SWITCHN = −1)"
    if notes:
        msg += " · ⚠ " + "; ".join(notes)
    return {"text": new, "message": msg}

