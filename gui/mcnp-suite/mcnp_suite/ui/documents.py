"""Open documents: several inputs open at once in the one editor.

Every deck opened (project browser, Open, a run's deck, a phantom, a READ card's file)
becomes a document; the editor holds the active one, and every tab works on it, as before.
The others wait in ``docs`` with their text, file and saved hash; switching swaps them
through ``dispatch`` (the editor's only writer). The editor head shows them as tabs around
the active document's name (``filename-label``), and the active deck's READ files as chips
that open them.

    docs = {"active": key, "items": [{"key", "path", "name", "saved", "text"}]}

The active document's ``text`` is the editor's (kept as None in the store; its ``saved``
is ``editor-file``'s), the others' their own. A document from the phantom library
(``phantoms/`` in the project folder) is marked as a phantom.
"""
from __future__ import annotations

import os
import re
import uuid

from dash import ALL, Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

PHANTOMS = "phantoms"                 # the phantom library: <project folder>/phantoms/*.i
_READ = re.compile(r"(?im)^ {0,4}read\b.*?\bfile\s*=\s*(\S+)")


def initial(name: str, saved: str) -> dict:
    return {"active": "d0", "items": [{"key": "d0", "path": None, "name": name,
                                       "saved": saved, "text": None}]}


def is_phantom(path) -> bool:
    """A deck in a phantom library folder."""
    return bool(path) and os.path.basename(os.path.dirname(os.path.abspath(path))) == PHANTOMS


def reads(text: str) -> list:
    """The files READ cards name, in order (no duplicates)."""
    return list(dict.fromkeys(m.group(1).strip("'\"") for m in _READ.finditer(text or "")))


# --------------------------------------------------------------------------- layout
def strip():
    """The editor head's documents: the others before / after the active one's name, its
    close button, the READ chips, and what the close confirm needs."""
    return [html.Div(id="doc-before", className="doc-tabs"),
            html.Div(id="filename-label", className="filename doc-active"),
            html.Button("×", id="doc-close", className="doc-x", title="Close this document",
                        **{"aria-label": "Close this document"}),
            html.Div(id="doc-after", className="doc-tabs"),
            html.Div(id="doc-reads", className="doc-reads")]


def stores(name: str, saved: str):
    return [dcc.Store(id="docs", data=initial(name, saved)),
            dcc.Store(id="doc-close-go"),
            dcc.ConfirmDialog(id="doc-close-confirm", message="")]


def _tab(it, dirty):
    name = it["name"] + ("  ●" if dirty else "")
    return html.Button([html.Span("◆ ", className="doc-ph") if is_phantom(it["path"]) else None,
                        name], id={"type": "doc-tab", "key": it["key"]},
                       className="doc-tab" + (" phantom" if is_phantom(it["path"]) else ""),
                       title=(it["path"] or "not from the project folder")
                       + ("\nunsaved changes" if dirty else "")
                       + ("\na phantom (the phantom library)" if is_phantom(it["path"]) else ""))


# --------------------------------------------------------------------------- dispatch side
def _hash(text):
    from .project_browser import text_hash
    return text_hash(text)


def _find(docs, key=None, path=None):
    for it in docs["items"]:
        if key is not None and it["key"] == key:
            return it
        if path is not None and it["path"] and os.path.abspath(it["path"]) == os.path.abspath(path):
            return it
    return None


def _stash(docs, text, efile, name) -> dict:
    """The store with the active document's current state written into its entry."""
    docs = {"active": docs["active"], "items": [dict(it) for it in docs["items"]]}
    it = _find(docs, key=docs["active"])
    if it is None:                                    # (a store from before documents)
        it = {"key": docs["active"], "path": None, "name": name, "saved": None, "text": None}
        docs["items"].append(it)
    efile = efile or {}
    it.update(text=text, saved=efile.get("saved"), path=efile.get("path"), name=name or it["name"])
    return docs


def _activate(docs, it, message=None) -> dict:
    """dispatch's outputs showing document ``it`` (its text leaves the store)."""
    docs["active"] = it["key"]
    text = it.get("text") or ""
    it["text"] = None
    out = {"text": text, "filename": it["name"], "docs": docs,
           "file": {"path": it["path"], "saved": it["saved"]}}
    if message:
        out["message"] = message
    return out


def opened(docs, cur_text, efile, cur_name, *, text, name, path, saved, switch=False,
           message=None) -> dict:
    """A deck opened: a new document, or (same file already open) that document --
    switched to as it is (``switch``: the project browser, a phantom, a READ chip) or with
    this text (a History checkout, which writes the file)."""
    docs = _stash(docs or initial(cur_name, (efile or {}).get("saved")), cur_text, efile,
                  cur_name)
    it = _find(docs, path=path) if path else None
    if it is not None:
        if not switch:
            it.update(text=text, saved=saved, name=name)
        elif it["key"] == docs["active"]:
            it["text"] = cur_text                     # already the one shown
        return _activate(docs, it, message)
    act = _find(docs, key=docs["active"])
    # an untitled deck nobody has touched (the starter, or empty) gives way to the first
    # deck opened
    blank = (act is not None and not act["path"] and len(docs["items"]) == 1
             and (act["text"] in (None, "") or _hash(act["text"]) == act.get("saved")))
    it = {"key": uuid.uuid4().hex[:8], "path": path, "name": name, "saved": saved, "text": text}
    if blank:                                         # an empty untitled document: replaced
        docs["items"] = [it]
    else:
        docs["items"].append(it)
    return _activate(docs, it, message)


def picked(docs, cur_text, efile, cur_name, key) -> dict:
    """A document tab clicked."""
    docs = _stash(docs or initial(cur_name, (efile or {}).get("saved")), cur_text, efile,
                  cur_name)
    it = _find(docs, key=key)
    if it is None or key == docs["active"]:
        return None
    return _activate(docs, it)


def closed(docs, cur_text, efile, cur_name, key, starter) -> dict:
    """A document closed (its unsaved changes already confirmed away): the next one (or a
    fresh untitled deck) takes its place in the editor."""
    docs = _stash(docs or initial(cur_name, (efile or {}).get("saved")), cur_text, efile,
                  cur_name)
    items = docs["items"]
    k = next((i for i, it in enumerate(items) if it["key"] == key), None)
    if k is None:
        return None
    gone = items.pop(k)
    msg = f"Closed {gone['name']}"
    if gone["key"] != docs["active"]:
        return {"docs": docs, "message": msg}
    if not items:
        it = {"key": uuid.uuid4().hex[:8], "path": None, "name": "untitled.i",
              "saved": _hash(starter), "text": starter}
        items.append(it)
    else:
        it = items[min(k, len(items) - 1)]
    return _activate(docs, it, msg)


# --------------------------------------------------------------------------- callbacks
@callback(Output("doc-before", "children"), Output("doc-after", "children"),
          Output("doc-reads", "children"), Output("doc-close", "style"),
          Input("docs", "data"), Input("editor-file", "data"), State("editor", "value"))
def strip_view(docs, efile, text):
    """The other documents as tabs either side of the active one's name, and the active
    deck's READ files as chips: redrawn when documents open, switch, close or are saved
    (not at every edit: the others don't change meanwhile, and a READ card typed in shows
    its chip at the next save)."""
    docs = docs or {"active": None, "items": []}
    items = docs["items"]
    k = next((i for i, it in enumerate(items) if it["key"] == docs["active"]), len(items))
    tabs = [_tab(it, it.get("text") is not None and _hash(it["text"]) != it.get("saved"))
            for it in items]
    folder = os.path.dirname((efile or {}).get("path") or "") or None
    chips = []
    for name in reads(text)[:8]:
        full = os.path.join(folder, name) if folder and not os.path.isabs(name) else name
        chips.append(html.Button(["READ ", html.Span(os.path.basename(name), className="mono")],
                                 id={"type": "doc-read", "path": full}, className="doc-read",
                                 title=f"open {full} as a document"
                                       + ("" if os.path.exists(full) else " (not found)")))
    style = {} if len(items) > 1 else {"display": "none"}
    return tabs[:k], tabs[k + 1:], chips, style


@callback(Output("doc-close-confirm", "displayed"), Output("doc-close-confirm", "message"),
          Output("doc-close-go", "data"),
          Input("doc-close", "n_clicks"), State("editor", "value"),
          State("editor-file", "data"), State("filename", "data"), State("docs", "data"),
          prevent_initial_call=True)
def close_click(_n, text, efile, name, docs):
    """The active document closed: at once when it is saved, else after a confirm."""
    if not docs:
        raise PreventUpdate
    if _hash(text) != (efile or {}).get("saved"):
        return True, f"Close {name} and discard its unsaved changes?", no_update
    return False, no_update, {"key": docs["active"], "n": uuid.uuid4().hex}


@callback(Output("doc-close-go", "data", allow_duplicate=True),
          Input("doc-close-confirm", "submit_n_clicks"), State("docs", "data"),
          prevent_initial_call=True)
def close_confirmed(_n, docs):
    if not docs:
        raise PreventUpdate
    return {"key": docs["active"], "n": uuid.uuid4().hex}


@callback(Output("files-open", "data", allow_duplicate=True),
          Input({"type": "doc-read", "path": ALL}, "n_clicks"), prevent_initial_call=True)
def read_click(_clicks):
    """A READ chip clicked: its file as a document."""
    trig = ctx.triggered_id
    if not isinstance(trig, dict) or not ctx.triggered or not ctx.triggered[0].get("value"):
        raise PreventUpdate
    path = trig["path"]
    if not os.path.isfile(path):
        raise PreventUpdate
    from .project_browser import read_deck
    return {**read_deck(path), "switch": True}
