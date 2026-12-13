"""MCNP suite — the Dash app's shell: the editor, the plotter, the tab panels and the rail.

Data flows one way, through one writer::

    tab edits ──► dispatch() ──► editor.value ──► deck-model (its revision) ──► view-<tab>
                      ▲                                                            │
    typing ───────────┘                                the open tab's views ◄──────┘

``dispatch`` is the only callback that writes the editor. Tabs hold no deck state of their
own: an open tab's views redraw from the whole deck (the editor text, parsed once per text
on the server: ``parameterization.deck_model``) whenever its revision changes; a hidden tab
does no work and catches up when it opens (``view-<tab>``). Tabs send their edits either
through dispatch's own inputs (``tabs.WRITERS``: their ``edit()``) or as text through the
``card-edit`` store. Edits made inside tables arrive through ``data_timestamp`` (user edits
only), which keeps the callback graph acyclic, and are refused when the table was drawn
from an older revision. The libraries (responses, binnings, materials …) are files, not
the deck; Outputs reads a run's files and never writes the editor except when asked to
open a deck.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from dash import ALL, Dash, Input, Output, State, callback, clientside_callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from . import tabs
from .tabs import geometry, outputs, parameterization, tallies, variance_reduction
from .ui import help as help_texts
from .ui import documents, project_browser, theme_editor, themes
from .ui.editor import EDITOR, Editor
from .ui.widgets import uploaded_text

STARTER = """Skeleton deck
1  1 -0.998207  -1      imp:n,p=1   $ water sphere
2  0             1 -2   imp:n,p=1
3  0             2      imp:n,p=0

1  so  10
2  so  50

mode n p
sdef pos=0 0 0 erg=0.662 par=p
m1   1001 2  8016 1   $ light water
F4:p 1
E0   0.01 0.1 0.5 1 2
nps  1e6
"""

PANELS = [tab for tab, _, _ in tabs.RAIL]                    # the rail, top to bottom
PANEL_LABELS = {tab: label for tab, label, _ in tabs.RAIL if label != tab}
PANEL_DIVS = {tab: m.TAB for tab, _, m in tabs.RAIL if m.TAB != tab}   # tab -> its panel
PANEL_IDS = list(dict.fromkeys(m.TAB for _, _, m in tabs.RAIL))


# --------------------------------------------------------------------------- layout
def editor_pane():
    """The editor pane: the project browser button, the deck's name, Open / Save, the editor
    and the status bar."""
    return html.Div([
        html.Div([
            project_browser.opener(),
            html.Div("MCNP", className="brand"),
            *documents.strip(),
            html.Div(className="spacer"),
            dcc.Upload(html.Button("Open"), id="open", accept=".i,.inp,.txt,.mcnp"),
            html.Button("Save", id="save"),
        ], className="editor-head"),
        Editor("editor", STARTER, dark=themes.is_dark(themes.current())),
        html.Div([html.Span(id="summary"), html.Span(id="diag-summary", className="diag"),
                  html.Span(id="preview-indicator", className="indicator"),
                  html.Span(id="message", className="message")],
                 className="statusbar"),
    ], className="editor-pane")


def _splitter(id, var, axis, label):
    """A drag handle: ``axis`` x sizes the left half (--left-w), y the editor's height
    (--editor-h); assets/splitter.js does the dragging."""
    return html.Div(html.Div(className="grip"), id=id, className=f"splitter splitter-{axis}",
                    role="separator", tabIndex="0", title="Drag to resize (double-click: reset)",
                    **{"data-var": var, "data-axis": axis,
                       "aria-orientation": "vertical" if axis == "x" else "horizontal",
                       "aria-label": label})


def stage():
    """The plotter, always on screen: the model (the editor's deck, a CAD file being
    loaded, or the last mesh), a run's 3-D results, or a weight-window mesh. Which one
    follows the open tab (``stage-view``): Outputs shows the picked run's 3-D results,
    Variance Reduction the weight windows it opened, every other tab the model."""
    return html.Section([
        html.Div(geometry.stage_tools(), id="stage-head", className="stage-head"),
        dcc.Store(id="stage-view", data="model"),
        geometry.stage(), outputs.stage(), variance_reduction.ww_stage(), tabs.manual.stage(),
        tabs.history.stage(), tabs.data.stage(),
    ], className="stage")


def rail():
    """One icon per tab; the name shows on hover. Clicking the open tab folds the panel."""
    return html.Nav([
        html.Button(html.Span(className=f"ico ico-{p.lower()}"),
                    id={"type": "rail", "tab": p}, className="rail-btn",
                    **{"data-label": PANEL_LABELS.get(p, p),
                       "aria-label": PANEL_LABELS.get(p, p)})
        for p in PANELS] + [theme_editor.rail_button()], className="rail")


def side():
    """The open tab's panel (one panel per module: Responses shows the Modifiers one)."""
    modules = list(dict.fromkeys(m for _, _, m in tabs.RAIL))
    return html.Aside([html.Div(id="side-title", className="side-title"),
                       *[m.panel() for m in modules],
                       dcc.Store(id="card-edit")], className="side")


def layout():
    """The page: the editor, the plotter, the tab panels and the rail."""
    themes.apply()                        # (a page load picks up the theme in use)
    return help_texts.apply_tables(html.Div([
        dcc.Store(id="deck-model"),
        dcc.Store(id="filename", data="untitled.i"),
        # the editor's file on disk (None: not from the project browser) and the hash of
        # the text as last opened / saved, for the unsaved-changes mark and guard
        dcc.Store(id="editor-file", data={"path": None,
                                          "saved": project_browser.text_hash(STARTER)}),
        *documents.stores("untitled.i", project_browser.text_hash(STARTER)),
        dcc.Store(id="panel-tabs", data="Tallies"),       # the open tab, None = folded
        # each tab's view: the deck revision it is drawn from, set only while it is open
        *[dcc.Store(id=f"view-{p}") for p in PANEL_IDS],
        dcc.Download(id="download"),
        # three panes: editor (top left), plotter (bottom left), tab panel (right half);
        # with the panel folded the plotter takes the right half. One grid: only the
        # grid areas change, so the plotter's vtk.js view is never re-mounted.
        html.Main([
            editor_pane(),
            _splitter("h-splitter", "--editor-h", "y", "Resize editor and plotter"),
            stage(),
            _splitter("v-splitter", "--left-w", "x", "Resize the left and right halves"),
            side(),
            rail(),
            project_browser.panel(),
            theme_editor.popover(),
        ], id="workspace", className="workspace"),
        dcc.Store(id="theme-shown", data=False),
    ], className="app"))      # (every table's column headers explain themselves)


# the Geometry view's vtk.js scene is rebuilt per geometry, so its components come and go
app = Dash(__name__, title="MCNP", suppress_callback_exceptions=True,
           external_stylesheets=["/theme.css"])        # the colours: ui/themes.py
app.layout = layout

if os.environ.get("MCNP_SUITE_PROFILE"):
    # each callback's server time on stderr ("profile 0.123 s  output…"), for finding slow
    # views (MCNP_SUITE_PROFILE=1 python -m mcnp_suite.app)
    import sys as _sys
    import time as _time

    from flask import g as _g, request as _request

    @app.server.before_request
    def _t0():
        _g.t0 = _time.perf_counter()

    @app.server.after_request
    def _t1(resp):
        if _request.path.endswith("_dash-update-component"):
            out = (_request.get_json(silent=True) or {}).get("output", "")
            print(f"profile {_time.perf_counter() - _g.t0:7.3f} s  {out[:110]}",
                  file=_sys.stderr, flush=True)
        return resp


@app.server.route("/_suite/manual.pdf")
def manual_pdf():
    """The MCNP manual's PDF, for the Manual tab's viewer (tabs/manual.py finds it)."""
    from flask import abort, send_file
    p = tabs.manual.pdf_path()
    if p is None:
        abort(404)
    return send_file(p, mimetype="application/pdf", conditional=True)


@app.server.route("/_suite/pdfjs/<name>")
def pdfjs(name):
    """pdf.js (static/pdfjs) for the Manual tab's viewer, as JavaScript modules whatever the
    system's MIME table says about .mjs."""
    from flask import abort, send_from_directory
    if name not in ("pdf.min.mjs", "pdf.worker.min.mjs"):
        abort(404)
    return send_from_directory(Path(__file__).parent / "static" / "pdfjs", name,
                               mimetype="text/javascript", max_age=86400)


@app.server.route("/_suite/help.json")
def help_json():
    """The controls' tooltips (ui/help.py), for assets/help_tips.js."""
    from flask import Response
    return Response(help_texts.payload(), mimetype="application/json")


@app.server.route("/theme.css")
def theme_css():
    """The theme in use as CSS variables (re-read on every page load)."""
    from flask import Response
    return Response(themes.css(), mimetype="text/css",
                    headers={"Cache-Control": "no-store"})


# --------------------------------------------------------------------------- the writer
OUTPUTS = dict(text=Output("editor", "value"), filename=Output("filename", "data"),
               message=Output("message", "children"), tally_on=Output("tally-on", "value"),
               focus=Output("study-focus", "data"), refresh=Output("tally-refresh", "data"),
               refresh_ta=Output("ta-refresh", "data"),
               file=Output("editor-file", "data"), docs=Output("docs", "data"))
OPEN_INPUTS = dict(files_open=Input("files-open", "data"), upload=Input("open", "contents"),
                   run_deck=Input("out-to-editor", "data"), card_edit=Input("card-edit", "data"),
                   doc_pick=Input({"type": "doc-tab", "key": ALL}, "n_clicks"),
                   doc_close=Input("doc-close-go", "data"))
# edits made in a table, by the tab that draws it: refused when the table was drawn from
# another revision of the deck than the one the edit would go to
TABLES = {"tally-table": "Tallies", "iso-table": "Materials", "xs-libs": "Materials",
          "grp-table": "Parameterization", **tabs.tally_assign.TABLES}


def _merged(part):
    out = {}
    for t in tabs.WRITERS:
        clash = set(out) & set(getattr(t, part))
        assert not clash, f"{t.__name__}.{part}: {clash} taken"
        out.update(getattr(t, part))
    return out


@callback(output=OUTPUTS,
          inputs=dict(**OPEN_INPUTS, **_merged("EDIT_INPUTS")),
          state=dict(text=State("editor", "value"), upload_name=State("open", "filename"),
                     preview=State("study-preview", "value"), docs=State("docs", "data"),
                     efile=State("editor-file", "data"), cur_name=State("filename", "data"),
                     views={t: State(f"view-{t}", "data") for t in set(TABLES.values())},
                     **_merged("EDIT_STATE")),
          prevent_initial_call=True)
def dispatch(**v):
    """The deck after any edit: a deck opened, a tab's text edit (``card-edit``), or the
    edit of a writing tab (its ``edit``). A ValueError's text goes to the status bar."""
    text = v["text"] or ""
    trig = ctx.triggered_id
    prop = ctx.triggered[0]["prop_id"] if ctx.triggered else ""
    if isinstance(trig, str) and trig in TABLES \
            and v["views"][TABLES[trig]] != revision(text, v["preview"]):
        # (its redraw is on its way, and puts the table back as the deck has it)
        return {k: no_update for k in OUTPUTS} | {
            "message": "⚠ Nothing changed: the table was still being redrawn from the deck. "
                       "Make the change again."}
    try:
        out = _opened(trig, v)
        if out is None and trig == "card-edit" and v["card_edit"]:
            out = {"text": v["card_edit"]["text"], "message": v["card_edit"].get("message")}
        for t in tabs.WRITERS:
            if out is None:
                out = t.edit(trig, prop, text, v)
    except ValueError as err:
        out = {"message": str(err)}
    if out and "file" in out:            # READ cards: read relative to the deck's folder
        _read_folder(out["file"].get("path"))
    return {k: no_update for k in OUTPUTS} | (out or {})


def _read_folder(path):
    """Where READ cards' files are looked for (mcnpcsg.reads.FOLDER): the open deck's
    folder (none: the working directory). Set before the new text reaches any view."""
    from mcnpcsg import reads
    reads.FOLDER = os.path.dirname(os.path.abspath(os.path.expanduser(path))) if path else None


def _opened(trig, v):
    """A deck from the project browser, the Open button, or a run in Outputs (each a
    document, ``ui.documents``), or a document tab clicked or closed."""
    cur = (v["docs"], v["text"] or "", v["efile"], v["cur_name"])
    h = project_browser.text_hash
    if trig == "files-open" and v["files_open"]:
        f = v["files_open"]
        return documents.opened(*cur, text=f["text"], name=os.path.basename(f["path"]),
                                path=f["path"], saved=h(f["text"]),
                                switch=bool(f.get("switch")),
                                message=f.get("message") or f"Opened {f['path']}")
    if trig == "open" and v["upload"]:
        new, name = uploaded_text(v["upload"]), v["upload_name"]
        return documents.opened(*cur, text=new, name=name or "untitled.i", path=None,
                                saved=h(new),
                                message=f"Opened {name} (a copy: Save downloads it)")
    if trig == "out-to-editor" and v["run_deck"]:
        r = v["run_deck"]
        return documents.opened(*cur, text=r["text"], name=r["name"], path=r.get("path"),
                                saved=h(r["text"]),
                                message=f"Opened {r['origin']} in the editor")
    if isinstance(trig, dict) and trig.get("type") == "doc-tab":
        if not ctx.triggered or not ctx.triggered[0].get("value"):
            return {}                                  # (tabs redrawn, not clicked)
        return documents.picked(*cur, trig["key"]) or {}
    if trig == "doc-close-go" and v["doc_close"]:
        return documents.closed(*cur, v["doc_close"]["key"], STARTER) or {}
    return None


# --------------------------------------------------------------------------- the deck
def revision(text, preview) -> str:
    """The deck's revision: what the tabs are drawn from (the text and the preview case)."""
    return hashlib.blake2b(f"{preview}\0{text or ''}".encode(), digest_size=8).hexdigest()


@callback(Output("deck-model", "data"), Output("filename-label", "children"),
          Output("filename-label", "title"), Output("study-preview", "options"),
          Output("study-preview", "value"), Output("card-edit", "data", allow_duplicate=True),
          Output("message", "children", allow_duplicate=True), Output("tally-base", "data"),
          Output("summary", "children"),
          Input("editor", "value"), Input("study-preview", "value"),
          Input("filename", "data"), Input("editor-file", "data"),
          State("filename-label", "children"), State("filename-label", "title"),
          State("study-preview", "options"), State("tally-base", "data"),
          State("summary", "children"), prevent_initial_call="initial_duplicate")
def deck_changed(text, preview, name, efile, label, title, cases, tally_base, counted):
    """Everything an edit changes outside the open tab, in one callback (each callback an
    edit sets off costs the browser, and while one that can reach the editor is in flight
    the browser rechecks everything downstream of it):

    - the deck's revision, which the open tab's views are drawn from (the model itself
      stays on the server, ``parameterization.deck_model``, parsed here once per text);
    - its name, with ● while the editor holds unsaved changes;
    - the study's cases to preview (``parameterization.study_cases``);
    - modifier cards left behind by a tally renumbered in the editor
      (``tallies.stray_modifiers``);
    - the status bar's count of tallies and materials (``tallies.summary``).

    Whatever is as it was comes back as ``no_update``."""
    efile = efile or {}
    dirty = project_browser.text_hash(text) != efile.get("saved")
    where = efile.get("path") or "not from the project folder: Save downloads a copy"
    rev = tabs.history.badge(efile, text)
    shown = (f"{name}{'  ●' if dirty else ''}{f'  · {rev}' if rev else ''}",
             where + ("\nunsaved changes" if dirty else "")
             + (f"\nhistory: {rev}" if rev else ""))
    shown = [no_update if a == b else a for a, b in zip(shown, (label, title))]
    fired = set(ctx.triggered_prop_ids)
    if fired and not fired & {"editor.value", "study-preview.value"}:
        return no_update, *shown, *[no_update] * 6      # only the name or the file changed
    opts, pv = no_update, no_update
    strays = (no_update,) * 3
    if not fired or "editor.value" in fired:
        opts, pv = parameterization.study_cases(text, preview, cases)
        strays = tallies.stray_modifiers(text, tally_base)
    preview = preview if pv is no_update else pv
    count = tallies.summary(parameterization.deck_model(text, preview))
    return ({"rev": revision(text, preview)}, *shown, opts, pv, *strays,
            no_update if count == counted else count)


# A tab draws only while it is open: its views take ``view-<tab>`` as their trigger (and
# the deck as State), and it is set here, in the browser, to the deck's revision when the
# tab is open and was drawn from another one. A hidden tab costs nothing per edit and is
# brought up to date, from the whole deck, when it opens. While a view redraws, its
# components are dimmed and take no clicks (style.css: data-dash-is-loading), so nothing
# is edited from a picture of an older deck.
clientside_callback(
    """function (model, active) {
        var ids = %s, divs = %s, shown = divs[active] || active;
        var rev = model && model.rev, views = Array.prototype.slice.call(arguments, 2);
        return ids.map(function (p, k) {
            return (p === shown && rev && views[k] !== rev) ? rev : dash_clientside.no_update;
        });
    }""" % tuple(json.dumps(x) for x in (PANEL_IDS, PANEL_DIVS)),
    *[Output(f"view-{p}", "data") for p in PANEL_IDS],
    Input("deck-model", "data"), Input("panel-tabs", "data"),
    *[State(f"view-{p}", "data") for p in PANEL_IDS])


if EDITOR == "codemirror":
    @callback(Output("diag-summary", "children"), Output("diag-summary", "title"),
              Input("editor", "diagnostics"))
    def diag_summary(diags):
        """Errors / warnings from the editor's own deck checks (info notes left out)."""
        diags = diags or []
        err = [d for d in diags if d.get("severity") == "error"]
        warn = [d for d in diags if d.get("severity") == "warning"]
        if not err and not warn:
            return "", ""
        parts = ([f"{len(err)} error{'s' if len(err) != 1 else ''}"] if err else []) + \
                ([f"{len(warn)} warning{'s' if len(warn) != 1 else ''}"] if warn else [])
        first = (err + warn)[:8]
        tip = "\n".join(f"line {d.get('line')}: {d.get('message')}" for d in first)
        return " · ".join(parts), tip + ("\n…" if len(err) + len(warn) > 8 else "")


@callback(Output("download", "data"), Output("editor-file", "data", allow_duplicate=True),
          Output("message", "children", allow_duplicate=True),
          Input("save", "n_clicks"), State("editor", "value"), State("filename", "data"),
          State("editor-file", "data"), prevent_initial_call=True)
def save(_n, text, name, efile):
    """A deck opened from the project browser is written back to its file; anything else
    is downloaded."""
    path = (efile or {}).get("path")
    if not path:
        return dict(content=text or "", filename=name or "untitled.i"), no_update, \
            f"Downloaded {name or 'untitled.i'}"
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text or "")
    except OSError as err:
        return no_update, no_update, f"✕ could not save {path}: {err}"
    _read_folder(path)
    return no_update, {"path": path, "saved": project_browser.text_hash(text)}, f"Saved {path}"


# --------------------------------------------------------------------------- tabs and plotter
# Tab switching runs in the browser: the panel shows / folds at once, with no round trip
# (assets/stage-resize.js then re-fits the plotter and the editor to their new boxes).
clientside_callback(
    """function (_clicks, current) {
        var t = (dash_clientside.callback_context.triggered || [])[0];
        if (!t || !t.value) { return dash_clientside.no_update; }   // drawn, not clicked
        var tab = JSON.parse(t.prop_id.slice(0, t.prop_id.lastIndexOf("."))).tab;
        return tab === current ? null : tab;                       // the open tab folds
    }""", Output("panel-tabs", "data"), Input({"type": "rail", "tab": ALL}, "n_clicks"),
    State("panel-tabs", "data"), prevent_initial_call=True)

clientside_callback(
    """function (active) {
        var ids = %s, tabs = %s, divs = %s, labels = %s;
        var shown = divs[active] || active;
        var out = ids.map(function (p) { return {display: p === shown ? "flex" : "none"}; });
        out.push(tabs.map(function (p) { return p === active ? "rail-btn active" : "rail-btn"; }));
        // the Manual's PDF and the Data tab's views take the whole left half (the editor
        // steps aside)
        out.push(active ? (active === "Manual" || active === "Data" ? "workspace manual"
                                                                    : "workspace")
                        : "workspace folded");
        out.push(active ? (labels[active] || active) : "");
        return out;
    }""" % tuple(json.dumps(x) for x in (PANEL_IDS, PANELS, PANEL_DIVS, PANEL_LABELS)),
    *[Output(f"panel-{p}", "style") for p in PANEL_IDS],
    Output({"type": "rail", "tab": ALL}, "className"),
    Output("workspace", "className"), Output("side-title", "children"),
    Input("panel-tabs", "data"))


@callback(Output("stage-model", "style"), Output("stage-results", "style"),
          Output("stage-ww", "style"), Output("stage-manual", "style"),
          Output("stage-history", "style"), Output("stage-data", "style"),
          Output("stage-head", "style"),
          Input("stage-view", "data"))
def switch_stage(view):
    """Show the plotter's view the open tab wants (model, results, weight windows, the
    manual, the Data tab's views) or the deck's history (its switch in the project
    browser)."""
    return [{"display": "flex" if v == view else "none"}
            for v in ("model", "results", "ww", "manual", "history", "data")] \
        + [{"display": "flex" if view == "model" else "none"}]


@callback(Output("stage-view", "data", allow_duplicate=True),
          Input("panel-tabs", "data"), State("out-3d-results", "options"),
          State("stage-view", "data"), State("hist-on", "value"),
          # (the weight-window viewer is mcnpviz's: without it there is nothing to show)
          *([State(f"{variance_reduction.WWP}-request", "data")]
            if variance_reduction.mv is not None else []),
          prevent_initial_call=True)
def follow_tab(tab, results, view, hist, ww=None):
    """The plotter follows the open tab: Outputs → the run's 3-D results (once a run with
    any is picked), Variance Reduction → the weight windows it opened, anything else → the
    model (the Manual and Data tabs their own views). Folding the panel keeps what is
    shown."""
    if not tab or "on" in (hist or []):       # (the history stays till it's switched off)
        raise PreventUpdate
    want = "model"
    if tab == "Outputs" and any(o.get("value") for o in results or []):
        want = "results"
    elif tab == "Manual":
        want = "manual"
    elif tab == "Data":
        want = "data"
    elif tab == "VR" and (ww or {}).get("path"):
        want = "ww"
    if want == view:
        raise PreventUpdate
    return want


def main(argv=None):
    """``python -m mcnp_suite.app [--port N] [--debug]``. --debug adds Dash's developer
    tools (the error / callback bar at the bottom right) and reloads on code changes."""
    import argparse
    ap = argparse.ArgumentParser(prog="python -m mcnp_suite.app")
    ap.add_argument("--port", type=int, default=8051)
    ap.add_argument("--debug", action="store_true")
    a = ap.parse_args(argv)
    app.run(debug=a.debug, port=a.port)


if __name__ == "__main__":
    main()
