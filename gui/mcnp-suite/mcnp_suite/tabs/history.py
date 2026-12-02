"""The open deck's history, drawn in the plotter (``stage-history``): its revisions top to
bottom, branches beside the line they left, what changed from each one's parent, the
revision ``foo.i`` is, and changes not committed yet.

Its switch is in the project browser (History). Turning it on for a deck with no history
starts one (``foo.mcnph``, the deck as it is: r1). Commit takes the editor's deck as a new
revision on the checked-out one (and saves ``foo.i``); a run of a deck with a history
commits it first if it has changed and files the run's outputs under that revision
(``foo.history/<rev>/``). Clicking a revision checks it out: ``foo.i`` and the editor get
its text (changes not committed are asked about first). The card beside the drawing is
the checked-out revision: its comment, its outputs (checked against their SHA-256), what
changed from its parent and every line of it.

The model is ``history.store`` / ``history.diff``; no Dash there."""
from __future__ import annotations

import os
import time

from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..history import diff as HD
from ..history import store as HS
from ..ui.widgets import GRAPH_CONFIG, HIDE

ROW_PX = 52
LANE_COLORS = ("#2f5fd0", "#0f7a8a", "#b6228f", "#9a6700", "#1a7f37", "#b42318")


# ------------------------------------------------------------------ layout
def switch():
    """The project browser's History switch (for the deck open in the editor)."""
    return html.Div([
        dcc.Checklist(id="hist-on", value=[], inline=True, className="chips src-switch",
                      options=[{"label": "History", "value": "on",
                                "title": "the open deck's revisions, drawn in the plotter"}]),
        html.Span(id="hist-badge", className="muted files-hist-badge")],
        className="files-history row tight")


def stage():
    """The plotter's history view."""
    return html.Div([
        html.Div([
            html.Span(id="hist-status", className="hist-status"),
            html.Button("Start its history", id="hist-start", className="primary", style=HIDE),
            dcc.Input(id="hist-msg", type="text", placeholder="What changed (the commit's "
                      "message)", className="grow hist-msg", debounce=False),
            html.Button("Commit", id="hist-commit", className="primary"),
            html.Button("File outputs", id="hist-file",
                        title="outputs of this deck in its folder, filed under the "
                              "revision whose text their input echo is"),
        ], className="row hist-head"),
        html.Div([
            html.Span("foo.i has changes not committed:", id="hist-dirty-text"),
            html.Button("Commit them, then check out", id="hist-dirty-commit",
                        className="primary"),
            html.Button("Discard them", id="hist-dirty-drop"),
            html.Button("Cancel", id="hist-dirty-cancel"),
        ], id="hist-dirty", className="row hist-dirty warn", style=HIDE),
        html.Div([
            html.Div(dcc.Graph(id="hist-graph", config={**GRAPH_CONFIG,
                                                        "displayModeBar": False},
                               style={"height": "300px"}), className="hist-graph"),
            html.Div(id="hist-card", className="hist-card"),
        ], className="hist-body"),
        html.Div(id="hist-msgline", className="muted status-line"),
        dcc.Store(id="hist-state", data={"v": 0}), dcc.Store(id="hist-target"),
    ], id="stage-history", className="stage-view", style=HIDE)


# ------------------------------------------------------------------ helpers
def _path(efile):
    return (efile or {}).get("path")


def _load(efile):
    p = _path(efile)
    if not p:
        return None
    try:
        return HS.History.load(p)
    except (ValueError, OSError):
        return None


_CACHE: dict = {}


def badge(efile, text) -> str:
    """"r7", "r7 + changes" or "" (no history): what the editor head shows."""
    p = _path(efile)
    if not p:
        return ""
    hp = HS.path_for(p)
    try:
        st = os.stat(hp)
    except OSError:
        return ""
    key = (hp, st.st_mtime, st.st_size)
    h = _CACHE.get(key)
    if h is None:
        try:
            h = HS.History.load(p)
        except (ValueError, OSError):
            return ""
        _CACHE.clear()
        _CACHE[key] = h
    kind, rid = h.status(text or "")
    return {"clean": rid, "other": f"{rid} (not the head)",
            "modified": f"{rid} + changes"}[kind] if rid else ""


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")


def _opened(path, text, message):
    """What files-open takes: the editor shows ``text`` as ``path`` saved."""
    return {"path": path, "text": text, "t": time.time(), "message": message}


def _when(t) -> str:
    from ..ui.project_browser import when
    return when(t)


# ------------------------------------------------------------------ the drawing
def figure(h: HS.History, text: str):
    """The revisions top to bottom: one lane per line of work, each revision's message
    and what changed from its parent beside it; the head ringed; changes not committed
    as a hollow point under the head."""
    from ..ui import themes
    pos, edges = h.layout()
    c = themes.plot_colors()
    kind, rid_now = h.status(text)
    rows = len(h.revisions) + (1 if kind == "modified" else 0)
    lanes = max((ln for _, ln in pos.values()), default=0) + 1
    label_x = lanes - 0.4
    xs, ys = [], []
    traces = []
    for p, ch in edges:                         # the lines first
        (pr, pl), (cr, cl) = pos[p], pos[ch]
        col = LANE_COLORS[cl % len(LANE_COLORS)]
        if pl == cl:
            x, y = [pl, cl], [pr, cr]
        else:                                    # a branch: out sideways, then down
            x, y = [pl, cl, cl], [pr, pr + 0.45, cr]
        traces.append(dict(type="scatter", x=x, y=y, mode="lines", hoverinfo="skip",
                           line=dict(color=col, width=2.5), showlegend=False))
    if kind == "modified" and rid_now in pos:
        hr, hl = pos[rid_now]
        traces.append(dict(type="scatter", x=[hl, hl], y=[hr, rows - 1], mode="lines",
                           hoverinfo="skip", showlegend=False,
                           line=dict(color=c["muted"], width=2, dash="dot")))
    texts, hover, cd, colors, symbols, sizes, lines_ = [], [], [], [], [], [], []
    for r in h.revisions:
        row, lane = pos[r["id"]]
        xs.append(lane)
        ys.append(row)
        head = r["id"] == h.head
        what = HD.short(HD.summary(h.text_of(r["parent"]), h.text_of(r["id"])), 3) \
            if r.get("parent") else "the first revision"
        outs = len(r.get("outputs") or [])
        here = (f"  <span style='color:{c['ink']}'>◀ {_esc(h.data['deck'])}</span>"
                if head else "")
        texts.append(f"<b>{r['id']}</b>  {_esc(r['message'])}{here}"
                     + (f"  <span style='color:{c['muted']}'>· {outs} output"
                        f"{'s' if outs != 1 else ''}</span>" if outs else "")
                     + f"<br><span style='font-size:11px;color:{c['muted']}'>"
                     + f"{_when(r['time'])} · {_esc(what)}</span>")
        hover.append(f"{r['id']} · {_esc(r['message'])}<br>{_esc(what)}"
                     + (f"<br>{_esc(r['comment'][:200])}" if r.get("comment") else "")
                     + "<br><i>click: check it out</i>")
        cd.append(r["id"])
        colors.append(LANE_COLORS[lane % len(LANE_COLORS)])
        symbols.append("diamond" if r.get("auto") else "circle")
        sizes.append(20 if head else 13)
        lines_.append(4 if head else 0)
    traces.append(dict(type="scatter", x=xs, y=ys, mode="markers", customdata=cd,
                       hovertext=hover, hoverinfo="text", showlegend=False,
                       marker=dict(color=colors, symbol=symbols, size=sizes,
                                   line=dict(color=c["paper"], width=lines_))))
    traces.append(dict(type="scatter", x=[label_x] * len(ys), y=ys, mode="text",
                       text=texts, textposition="middle right", hoverinfo="skip",
                       customdata=cd, showlegend=False,
                       textfont=dict(color=c["ink"], size=13)))
    if kind == "modified" and rid_now in pos:
        hl = pos[rid_now][1]
        what = HD.short(HD.summary(h.text_of(rid_now), text), 3)
        traces.append(dict(type="scatter", x=[hl], y=[rows - 1], mode="markers",
                           hoverinfo="text", hovertext="the editor's deck: not committed",
                           showlegend=False,
                           marker=dict(color=c["paper"], size=14,
                                       line=dict(color=c["muted"], width=2))))
        traces.append(dict(type="scatter", x=[label_x], y=[rows - 1], mode="text",
                           textposition="middle right", hoverinfo="skip", showlegend=False,
                           text=[f"<i>not committed</i><br><span style='font-size:11px;"
                                 f"color:{c['muted']}'>{_esc(what)}</span>"],
                           textfont=dict(color=c["font"], size=13)))
    layout = dict(margin=dict(l=12, r=12, t=12, b=12), paper_bgcolor=c["paper"],
                  plot_bgcolor=c["paper"], hovermode="closest", dragmode="pan",
                  xaxis=dict(visible=False, range=[-0.6, lanes + 6.5], fixedrange=True),
                  yaxis=dict(visible=False, range=[rows - 0.4, -0.6], fixedrange=False),
                  height=max(260, rows * ROW_PX + 30), font=dict(color=c["font"]),
                  hoverlabel=dict(bgcolor=c["hover"]))
    return {"data": traces, "layout": layout}


def _esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def card(h: HS.History, text: str):
    """The checked-out revision: message, comment, outputs, what changed from its parent."""
    r = h.get(h.head)
    kids = [html.Div([html.B(r["id"]), " · ", r["message"]], className="hist-title"),
            html.Div(f"{time.strftime('%Y-%m-%d %H:%M', time.localtime(r['time']))}"
                     + (" · committed by a run" if r.get("auto") else ""), className="muted"),
            html.Div("Comment", className="subhead"),
            dcc.Textarea(id="hist-comment", value=r.get("comment") or "",
                         className="hist-comment", placeholder="Notes on this revision"),
            html.Button("Save the comment", id="hist-comment-save")]
    outs = h.check_outputs(r["id"])
    kids.append(html.Div(f"Outputs ({len(outs)})", className="subhead"))
    if outs:
        mark = {"ok": "✓", "changed": "✕ changed since filed", "missing": "✕ missing"}
        kids.append(html.Ul([html.Li([html.Span(rec["file"], className="mono"), " ",
                                      html.Span(mark[st], className="ok" if st == "ok"
                                                else "err")],
                                     title=f"SHA-256 {rec['sha256']}") for rec, st in outs],
                            className="hist-outs"))
    else:
        kids.append(html.Div("none filed", className="muted"))
    if r.get("parent"):
        a, b = h.text_of(r["parent"]), h.text_of(r["id"])
        kids += [html.Div(f"From {r['parent']}", className="subhead"),
                 html.Ul([html.Li(s) for s in HD.summary(a, b)], className="hist-sum"),
                 html.Details([html.Summary("Every line"), _lines(HD.lines(a, b))],
                              className="hist-diff")]
    kind, _ = h.status(text)
    if kind == "modified":
        a = h.text_of(h.head)
        kids += [html.Div("Not committed yet", className="subhead"),
                 html.Ul([html.Li(s) for s in HD.summary(a, text)], className="hist-sum"),
                 html.Details([html.Summary("Every line"), _lines(HD.lines(a, text))],
                              className="hist-diff")]
    return kids


def _lines(rows):
    return html.Pre([html.Span(("" if k == "@" else k) + t + "\n",
                               className={"+": "d-add", "-": "d-del", "@": "d-at"}.get(k, ""))
                     for k, t in rows[:2000]], className="hist-lines")


def status_text(h, text, path) -> str:
    name = os.path.basename(path)
    kind, rid = h.status(text)
    if kind == "clean":
        return f"{name} is {rid}"
    if kind == "other":
        return f"{name} is {rid} (the head is {h.head})"
    return f"{name}: {rid} + changes not committed"


# ------------------------------------------------------------------ callbacks
@callback(Output("stage-view", "data", allow_duplicate=True),
          Output("hist-state", "data", allow_duplicate=True),
          Output("files-open", "data", allow_duplicate=True),
          Input("hist-on", "value"), Input("hist-start", "n_clicks"),
          State("editor-file", "data"), State("editor", "value"),
          State("hist-state", "data"), prevent_initial_call=True)
def toggle(on, _start, efile, text, state):
    """The switch: the history in the plotter, or the model again. Turned on for a deck
    with no history (or Start), one is started: r1 is the deck as it is, foo.i saved."""
    v = {"v": (state or {}).get("v", 0) + 1}
    if "on" not in (on or []):
        return "model", v, no_update
    path = _path(efile)
    if path and not os.path.exists(HS.path_for(path)):
        h = HS.History.start(path, text or "")
        h.save()
        _write(path, text or "")
        return "history", v, _opened(path, text or "",
                                     f"History started: {os.path.basename(h.path)}, r1")
    return ("history" if ctx.triggered_id == "hist-on" else no_update), v, no_update


@callback(Output("hist-graph", "figure"), Output("hist-graph", "style"),
          Output("hist-status", "children"), Output("hist-card", "children"),
          Output("hist-commit", "disabled"), Output("hist-badge", "children"),
          Output("hist-start", "style"),
          Input("hist-state", "data"), Input("geo-edit", "data"),
          Input("editor-file", "data"), Input("run-status", "children"),
          Input("hist-on", "value"), State("editor", "value"))
def draw(_state, _edit, efile, _run, on, text):
    """The drawing, the status and the card, as the deck and its history stand."""
    path = _path(efile)
    h = _load(efile)
    badge_ = badge(efile, text) if h else ""
    if "on" not in (on or []) and ctx.triggered_id != "hist-on":
        return no_update, no_update, no_update, no_update, no_update, badge_, no_update
    if not path:
        return ({"data": [], "layout": {}}, {"height": "60px"},
                "Save the deck to a file first: its history goes beside it.", [], True, "",
                HIDE)
    if h is None:
        return ({"data": [], "layout": {}}, {"height": "60px"},
                f"{os.path.basename(path)} has no history yet.", [], True, "", {})
    fig = figure(h, text or "")
    kind, _ = h.status(text or "")
    return (fig, {"height": f"{fig['layout']['height']}px"}, status_text(h, text or "", path),
            card(h, text or ""), kind == "clean", badge_, HIDE)


def _commit(efile, text, message):
    h = _load(efile)
    path = _path(efile)
    if h is None or not path:
        raise PreventUpdate
    before = h.head
    rid = h.commit(text or "", message)
    if rid == before:
        return h, None
    h.save()
    _write(path, text or "")
    return h, rid


@callback(Output("files-open", "data", allow_duplicate=True),
          Output("hist-state", "data", allow_duplicate=True),
          Output("hist-msg", "value"), Output("hist-msgline", "children"),
          Input("hist-commit", "n_clicks"), State("hist-msg", "value"),
          State("editor", "value"), State("editor-file", "data"), State("hist-state", "data"),
          prevent_initial_call=True)
def commit(_n, message, text, efile, state):
    """The editor's deck as a new revision on the head; foo.i saved."""
    h, rid = _commit(efile, text, message)
    if rid is None:
        return no_update, no_update, no_update, "Nothing to commit: the deck is the head's."
    v = {"v": (state or {}).get("v", 0) + 1}
    msg = f"Committed {rid} ({os.path.basename(_path(efile))} saved)"
    return _opened(_path(efile), text or "", msg), v, "", msg


def _checkout(efile, rid, state):
    h = _load(efile)
    text = h.checkout(rid)
    h.save()
    _write(_path(efile), text)
    v = {"v": (state or {}).get("v", 0) + 1}
    return _opened(_path(efile), text, f"Checked out {rid}"), v


@callback(Output("files-open", "data", allow_duplicate=True),
          Output("hist-state", "data", allow_duplicate=True),
          Output("hist-dirty", "style"), Output("hist-target", "data"),
          Output("hist-dirty-text", "children"),
          Input("hist-graph", "clickData"), State("editor", "value"),
          State("editor-file", "data"), State("hist-state", "data"),
          prevent_initial_call=True)
def click(data, text, efile, state):
    """A revision clicked: checked out (when the editor's deck has changes not committed,
    first asked what to do with them)."""
    pts = (data or {}).get("points") or []
    rid = pts[0].get("customdata") if pts else None
    h = _load(efile)
    if not rid or h is None:
        raise PreventUpdate
    kind, _ = h.status(text or "")
    if kind == "clean" and rid == h.head:
        raise PreventUpdate
    if kind == "modified":
        name = os.path.basename(_path(efile))
        return no_update, no_update, {}, rid, \
            f"{name} has changes since {h.head} that aren't committed:"
    return (*_checkout(efile, rid, state), HIDE, None, no_update)


@callback(Output("files-open", "data", allow_duplicate=True),
          Output("hist-state", "data", allow_duplicate=True),
          Output("hist-dirty", "style", allow_duplicate=True),
          Input("hist-dirty-commit", "n_clicks"), Input("hist-dirty-drop", "n_clicks"),
          Input("hist-dirty-cancel", "n_clicks"), State("hist-target", "data"),
          State("hist-msg", "value"), State("editor", "value"),
          State("editor-file", "data"), State("hist-state", "data"),
          prevent_initial_call=True)
def dirty(_c, _d, _x, rid, message, text, efile, state):
    """Changes not committed, before a checkout: committed first, or dropped."""
    trig = ctx.triggered_id
    if trig == "hist-dirty-cancel" or not rid:
        return no_update, no_update, HIDE
    if trig == "hist-dirty-commit":
        _commit(efile, text, message or "(changes before a checkout)")
    return (*_checkout(efile, rid, state), HIDE)


@callback(Output("hist-state", "data", allow_duplicate=True),
          Output("hist-msgline", "children", allow_duplicate=True),
          Input("hist-comment-save", "n_clicks"), State("hist-comment", "value"),
          State("editor-file", "data"), State("hist-state", "data"),
          prevent_initial_call=True)
def comment(n, value, efile, state):
    """The checked-out revision's comment kept."""
    h = _load(efile)
    if not n or h is None:
        raise PreventUpdate
    h.set_comment(h.head, value or "")
    h.save()
    return {"v": (state or {}).get("v", 0) + 1}, f"Comment on {h.head} saved"


@callback(Output("hist-state", "data", allow_duplicate=True),
          Output("hist-msgline", "children", allow_duplicate=True),
          Input("hist-file", "n_clicks"), State("editor-file", "data"),
          State("hist-state", "data"), prevent_initial_call=True)
def file_outputs(_n, efile, state):
    """The deck's outputs in its folder filed under the revisions their echo matches."""
    h = _load(efile)
    if h is None:
        raise PreventUpdate
    found = HS.match_outputs(h, _path(efile))
    if not found:
        return no_update, "No output in the folder echoes one of the revisions."
    said = []
    for rid, paths in found.items():
        recs = h.file_outputs(rid, paths)
        said.append(f"{len(recs)} to {rid}")
    h.save()
    return {"v": (state or {}).get("v", 0) + 1}, "Filed " + ", ".join(said)


# ------------------------------------------------------------------ runs
def before_run(path, text) -> tuple:
    """(history or None, the revision the run is of): a deck with a history is
    committed first when it has changed (an automatic revision, "Run")."""
    if not path:
        return None, None
    try:
        h = HS.History.load(path)
    except (ValueError, OSError):
        return None, None
    if h is None:
        return None, None
    rid = h.commit(text or "", f"Run {time.strftime('%Y-%m-%d %H:%M')}", auto=True)
    h.save()
    return h, rid


def after_run(path, rid, started: float, job=None) -> list:
    """The run's outputs (written since it started) filed under its revision."""
    h = HS.History.load(path)
    if h is None or rid is None:
        return []
    paths = HS.run_outputs(path, started)
    recs = h.file_outputs(rid, paths) if paths else []
    h.save()
    if job is not None and recs:
        job.log(f"history: {len(recs)} output{'s' if len(recs) != 1 else ''} filed under "
                f"{rid} ({os.path.dirname(recs[0]['file'])})")
    return recs
