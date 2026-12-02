"""The project browser, a drawer over the left half (opened from the editor head): a folder's MCNP decks (``*.i``), each
with the outputs MCNP wrote for it and when, plus the folder's other files.

Only ``*.i`` decks are buttons: clicking one opens it in the editor (through ``dispatch``,
the editor's only writer; ``files-open`` store). Outputs and other files are listed greyed
out and do nothing. Unsaved edits are never dropped silently: switching decks asks first.
The folder is polled every few seconds, so outputs appear while MCNP writes them.
The model (which output belongs to which deck) is ``project.py``.
"""
from __future__ import annotations

import hashlib
import os
import time

from dash import ALL, Input, Output, State, callback, clientside_callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..runs import project

POLL_MS = 3000


def text_hash(text) -> str:
    """A deck text's hash (the unsaved-changes mark compares them)."""
    return hashlib.sha1((text or "").encode("utf-8", "replace")).hexdigest()


def when(t: float, now: float | None = None) -> str:
    """'18:42' today, 'Nov 10 18:42' this year, '2025-11-10' before."""
    now = now or time.time()
    lt, ln = time.localtime(t), time.localtime(now)
    if lt[:3] == ln[:3]:
        return time.strftime("%H:%M", lt)
    if lt.tm_year == ln.tm_year:
        return time.strftime("%b %d %H:%M", lt).replace(" 0", " ")
    return time.strftime("%Y-%m-%d", lt)


def _full(t: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def _after(out: dict, deck: dict) -> str:
    dt = out["mtime"] - deck["mtime"]
    if dt < 0:
        return "written before the deck was last saved (the deck has changed since this run)"
    m = dt / 60
    span = f"{m:.0f} min" if m < 90 else f"{m / 60:.1f} h" if m < 48 * 60 else f"{m / 1440:.0f} days"
    return f"written {span} after the deck was last saved"


# --------------------------------------------------------------------------- layout
def panel():
    """The project browser drawer: a folder, its decks and their runs."""
    return html.Aside([
        html.Div([
            html.Div([html.Span("Project", className="files-title"),
                      html.Div(className="spacer"),
                      html.Button("«", id="files-fold", className="files-fold",
                                  title="Hide the project browser")],
                     className="files-head"),
            dcc.Input(id="files-path", type="text", debounce=True, className="mono files-path",
                      placeholder="Project folder (e.g. ~/runs/core)", autoComplete="off",
                      spellCheck=False, persistence=True, persistence_type="local"),
            _history_switch(),
            html.Div(id="files-tree", className="files-tree"),
            html.Div(id="files-note", className="muted files-note"),
        ], className="files-body"),
        dcc.Store(id="files-sig"),
        dcc.Store(id="files-open"),
        dcc.Store(id="files-pending"),
        dcc.ConfirmDialog(id="files-confirm", message=""),
        dcc.Interval(id="files-poll", interval=POLL_MS, disabled=True),
    ], id="files", className="files folded")


def _history_switch():
    from ..tabs import history                 # (the tabs import this module)
    return history.switch()


def opener():
    """The editor head's folder button: opens / closes the browser drawer."""
    return html.Button(html.Span(className="ico ico-files"), id="files-strip",
                       className="files-open-btn", title="Project browser",
                       **{"aria-label": "Show the project browser"})


def _deck(d: dict, current: str | None, now: float):
    out_rows = []
    for o in d["outputs"]:
        title = (f"{o['name']} · {project.label(o['role'])} · {_size(o['size'])} · "
                 f"{_full(o['mtime'])}\n{_after(o, d)}"
                 + ("\n(MCNP's default file name; matched by the run's title)"
                    if o.get("default_name") else ""))
        out_rows.append(html.Li([
            html.Span(project.label(o["role"]), className="files-role"),
            html.Span(o["name"], className="files-name"),
            html.Span(when(o["mtime"], now), className="files-when"),
        ], className="files-out" + (" stale" if o.get("stale") else ""), title=title))
    is_open = current is not None and os.path.abspath(current) == d["path"]
    return html.Div([
        html.Button([
            html.Span(className="ico ico-deck"),
            html.Span(d["name"], className="files-name"),
            html.Span(when(d["mtime"], now), className="files-when"),
        ], id={"type": "files-deck", "path": d["path"]},
            className="files-deck" + (" open" if is_open else ""),
            title=f"{d['path']}\nsaved {_full(d['mtime'])} · {_size(d['size'])}"
                  + ("\n(open in the editor)" if is_open else "\nclick to open in the editor")),
        html.Ul(out_rows, className="files-outs") if out_rows else None,
    ], className="files-group")


def _other(files, now):
    if not files:
        return None
    rows = [html.Li([html.Span(project.label(f.get("role")) if f.get("role") else "",
                               className="files-role"),
                     html.Span(f["name"], className="files-name"),
                     html.Span(when(f["mtime"], now), className="files-when")],
                    className="files-out", title=f"{f['name']} · {_size(f['size'])} · "
                                                 f"{_full(f['mtime'])}")
            for f in files]
    return html.Details([html.Summary(f"Other files ({len(files)})"),
                         html.Ul(rows, className="files-outs")], className="files-other")


def render(t: dict, current: str | None, now: float | None = None, top: bool = True):
    """A folder's tree as the drawer's entries (``current``: the deck open in the editor)."""
    now = now or time.time()
    kids = [_deck(d, current, now) for d in t["decks"]]
    for sub in t["folders"]:
        kids.append(html.Details([html.Summary(sub["name"] + "/"),
                                  html.Div(render(sub, current, now, top=False),
                                           className="files-sub")],
                                 className="files-folder",
                                 open=any(current and os.path.abspath(current) == d["path"]
                                          for d in sub["decks"])))
    kids.append(_other(t["other"], now))
    if top and not t["decks"] and not t["folders"]:
        kids.insert(0, html.Div("No *.i decks here.", className="muted"))
    return kids


# --------------------------------------------------------------------------- callbacks
@callback(Output("files-tree", "children"), Output("files-sig", "data"),
          Output("files-note", "children"), Output("files-poll", "disabled"),
          Input("files-path", "value"), Input("files-poll", "n_intervals"),
          Input("editor-file", "data"), State("files-sig", "data"))
def files_refresh(path, _n, efile, sig):
    """The tree, rebuilt when the folder changes on disk (or another deck is opened)."""
    path = (path or "").strip()
    if not path:
        return (html.Div("Type a project folder to see its decks and their outputs.",
                         className="muted"), None, "", True)
    folder = os.path.abspath(os.path.expanduser(path))
    if not os.path.isdir(folder):
        return [], None, f"✕ no such folder: {folder}", True
    cur = (efile or {}).get("path")
    new = {"files": project.signature(folder), "open": cur}
    if ctx.triggered_id == "files-poll" and new == sig:
        raise PreventUpdate
    t = project.tree(folder)
    n = len(t["decks"]) + sum(len(s["decks"]) for s in t["folders"])
    note = f"{n} deck{'s' if n != 1 else ''} · only *.i files open in the editor"
    return render(t, cur), new, note, False


@callback(Output("files-open", "data"), Output("files-confirm", "displayed"),
          Output("files-confirm", "message"), Output("files-pending", "data"),
          Input({"type": "files-deck", "path": ALL}, "n_clicks"),
          State("editor", "value"), State("editor-file", "data"),
          State("filename", "data"), prevent_initial_call=True)
def files_click(_clicks, text, efile, name):
    """A deck clicked: opened, or first confirmed when the editor has unsaved changes."""
    trig = ctx.triggered_id
    if not isinstance(trig, dict) or not ctx.triggered or not ctx.triggered[0].get("value"):
        raise PreventUpdate                   # buttons (re)rendered, not clicked
    path = trig["path"]
    if not project.is_deck(path):
        raise PreventUpdate                   # only *.i decks open
    efile = efile or {}
    dirty = text_hash(text) != efile.get("saved")
    if efile.get("path") == path and not dirty:
        raise PreventUpdate                   # already open
    if dirty:
        msg = (f"Your edits to {name or 'the open deck'} are not saved.\n\n"
               f"Open {os.path.basename(path)} and discard them?")
        return no_update, True, msg, path
    return read_deck(path), False, no_update, None


@callback(Output("files-open", "data", allow_duplicate=True),
          Input("files-confirm", "submit_n_clicks"), State("files-pending", "data"),
          prevent_initial_call=True)
def files_confirmed(_ok, path):
    """Open the deck once its replacing unsaved changes is confirmed."""
    if not path:
        raise PreventUpdate
    return read_deck(path)

clientside_callback(
    """function (a, b, cls) {
        var folded = (cls || "").indexOf("folded") >= 0;
        return folded ? "files" : "files folded";
    }""", Output("files", "className"), Input("files-strip", "n_clicks"),
    Input("files-fold", "n_clicks"), State("files", "className"),
    prevent_initial_call=True)


def read_deck(path: str) -> dict:
    """A deck file's text, for the editor."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return {"path": path, "text": fh.read(), "t": time.time()}
