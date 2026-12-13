"""The Geometry tab's Add a body and Phantoms sections.

Add a body: a macrobody as a new cell of the open document (ambient deck or phantom),
cut out of the cells it overlaps (``geometry.bodies``); written by the Geometry tab's edit
through ``dispatch``. Phantoms: the phantom library, ``phantoms/`` in the project folder:
each phantom is a deck of its own (its cells, materials and the F4 on its target with the
response there), opened as a document to be built here like any geometry, and aimed at by
the Deterministic Solve's Phantom mode.
"""
from __future__ import annotations

import os
import re

from dash import ALL, Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import deck
from ..geometry import bodies
from ..ui import documents
from ..ui.widgets import num, section

VIEW = "view-Geometry"
_NAME = re.compile(r"^[A-Za-z0-9][\w.-]*$")


def library_folder(project: str | None) -> str | None:
    """The phantom library of a project folder (None: no project folder)."""
    if not project:
        return None
    return os.path.join(os.path.abspath(os.path.expanduser(project)), documents.PHANTOMS)


def library(project: str | None) -> list[dict]:
    """[{path, name, cells, targets}] the phantoms in the project's library."""
    folder = library_folder(project)
    if not folder or not os.path.isdir(folder):
        return []
    from ..runs import deterministic as D
    out = []
    for f in sorted(os.listdir(folder)):
        p = os.path.join(folder, f)
        if not (f.lower().endswith(".i") and os.path.isfile(p)):
            continue
        try:
            text = open(p, encoding="utf-8", errors="replace").read()
            n = len(deck.parse(text)["cells"])
            t = [r for r in D.body_targets(text) if r["ok"]]
        except Exception:                                 # noqa: BLE001 - listed anyway
            n, t = None, []
        out.append({"path": p, "name": f[:-2], "cells": n, "targets": t})
    return out


# --------------------------------------------------------------------------- layout
def section_body():
    kinds = [{"label": k, "value": k} for k in bodies.KINDS]
    return section(
        "Add a body",
        html.Div("A macrobody as a new cell of the open document (the deck or a phantom), "
                 "cut out of the cells it overlaps.", className="hint"),
        html.Div([
            dcc.Dropdown(id="geo-body-kind", options=kinds, value="RPP", clearable=False,
                         searchable=False, className="unit"),
            dcc.Input(id="geo-body-params", className="grow mono", debounce=False,
                      placeholder=" ".join(bodies.KINDS["RPP"])),
        ], className="row"),
        html.Div(bodies.HINT["RPP"], id="geo-body-hint", className="muted"),
        html.Div([
            html.Span("Material", className="muted"),
            dcc.Dropdown(id="geo-body-mat", options=[{"label": "void", "value": 0}], value=0,
                         clearable=False, className="unit"),
            html.Span("Density", className="muted"),
            num("geo-body-rho", None, "g/cm³ < 0, atoms/b·cm > 0"),
            dcc.Input(id="geo-body-name", placeholder="name ($ comment)", className="grow"),
            html.Button("Add", id="geo-body-add", className="primary"),
        ], className="row wrap top-gap"),
        id="geo-body-section")


def section_library():
    return section(
        "Phantoms",
        html.Div("A phantom is a deck of its own: a vehicle, a shield, a person, with an F4 "
                 "on its target cells and the response there as DE / DF. The Deterministic "
                 "Solve's Phantom mode makes weight windows that converge what would get "
                 "into it wherever it might be in the open deck. Open one to build its "
                 "geometry here (Load geometry, Add a body); it keeps its own History.",
                 className="hint"),
        html.Div(id="geo-ph-list", className="ph-list"),
        html.Div([
            dcc.Input(id="geo-ph-name", placeholder="new phantom's name", className="grow"),
            html.Button("New phantom", id="geo-ph-new",
                        title="an empty phantom deck in the project's phantoms/ folder, opened "
                              "as a document"),
        ], className="row top-gap"),
        html.Div(id="geo-ph-msg", className="muted status-line"),
        id="geo-ph-section")


def _row(p, active=None):
    t = p["targets"]
    what = (f"{p['cells']} cells" if p["cells"] is not None else "unreadable") + " · " + (
        ", ".join(r["tally"] for r in t) + " target" + ("s" if len(t) > 1 else "")
        if t else "no target (F4) yet")
    return html.Button([html.Span("◆ ", className="doc-ph"), html.Span(p["name"], className="mono"),
                        html.Span(what, className="muted")],
                       id={"type": "geo-ph-open", "path": p["path"]},
                       className="ph-row" + (" open" if active and os.path.abspath(active)
                                             == os.path.abspath(p["path"]) else ""),
                       title=f"{p['path']}\nclick to open it as a document")


# --------------------------------------------------------------------------- callbacks
@callback(Output("geo-body-mat", "options"), Output("geo-body-params", "placeholder"),
          Output("geo-body-hint", "children"),
          Input(VIEW, "data"), Input("geo-body-kind", "value"), State("editor", "value"))
def body_form(_view, kind, text):
    """The open document's materials, and the chosen kind's parameters."""
    kind = kind or "RPP"
    mats = [{"label": "void", "value": 0}]
    if ctx.triggered_id != "geo-body-kind":
        try:
            mats += [{"label": f"M{m['id']}" + (f"  {m['name']}" if m.get("name") else ""),
                      "value": m["id"]} for m in deck.parse(text or "")["materials"]]
        except Exception:                                 # noqa: BLE001 - void only
            pass
    else:
        mats = no_update
    return mats, " ".join(bodies.KINDS[kind]), bodies.HINT[kind]


@callback(Output("geo-ph-list", "children"),
          Input(VIEW, "data"), Input("files-path", "value"), Input("geo-ph-msg", "children"),
          Input("editor-file", "data"))
def library_view(_view, project, _msg, efile):
    """The library's phantoms (again when a document is saved or switched: it may be one
    of them; the open one is marked)."""
    if not project:
        return html.Div("Set the project folder in the project browser: phantoms live in its "
                        "phantoms/ folder.", className="muted")
    rows = library(project)
    if not rows:
        return html.Div(f"No phantoms yet in {library_folder(project)}.", className="muted")
    return [_row(p, (efile or {}).get("path")) for p in rows]


@callback(Output("files-open", "data", allow_duplicate=True),
          Output("geo-ph-msg", "children"),
          Input("geo-ph-new", "n_clicks"), Input({"type": "geo-ph-open", "path": ALL}, "n_clicks"),
          State("geo-ph-name", "value"), State("files-path", "value"), State("editor", "value"),
          prevent_initial_call=True)
def library_open(_new, _clicks, name, project, text):
    """A phantom opened as a document, or a new one made from the template and opened."""
    from ..ui.project_browser import read_deck
    trig = ctx.triggered_id
    if isinstance(trig, dict):
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            raise PreventUpdate
        return {**read_deck(trig["path"]), "switch": True}, no_update
    folder = library_folder(project)
    if not folder:
        return no_update, "✕ Set the project folder in the project browser first."
    name = (name or "").strip()
    if name.lower().endswith(".i"):
        name = name[:-2]
    if not _NAME.match(name):
        return no_update, "✕ Give the phantom a name (letters, digits, - _ .)."
    path = os.path.join(folder, f"{name}.i")
    if os.path.exists(path):
        return no_update, f"✕ {name} exists already: open it from the list."
    try:
        os.makedirs(folder, exist_ok=True)
        parts = deck.parse(text or "").get("mode") or ["n"]
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(bodies.phantom_template(name, [p.lower() for p in parts]))
    except OSError as err:
        return no_update, f"✕ Could not write {path}: {err}"
    return ({**read_deck(path), "switch": True,
             "message": f"New phantom {name}: add its bodies here, then an F4 on its target"},
            f"Made {path}")
