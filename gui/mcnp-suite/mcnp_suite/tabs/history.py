"""The open deck's history, drawn in the plotter (``stage-history``): revisions top to
bottom (vertical: fundamental changes; a fork is a parallel line of development), each
revision's configurations along its row (lateral: the same revision set up another way —
named variants, a parameter study's cases, depletion steps), what changed, the record
``foo.i`` is, and changes not committed yet.

Its switch is in the project browser (History). Turning it on for a deck with no history
starts one (``foo.mcnph``, the deck as it is: r1). The editor's deck is committed with a
name either as a **new revision** (under what is checked out) or as a **configuration**
of the checked-out revision (beside it); either saves ``foo.i``. A run of a deck with
changes not committed asks the same question first (Run tab); its outputs are filed under
what it ran (``foo.history/<id>/``). A study's cases (Parameterization) are drawn from the
revision's study block without being stored: clicking one commits it as a configuration
and checks it out. Depletion steps (Bateman) arrive as configurations one at a time.
Clicking a revision or configuration checks it out: ``foo.i`` and the editor get its text
(changes not committed are asked about first). The card beside the drawing is the
checked-out record: its comment, its outputs (checked against their SHA-256), what changed
from its revision (or parent) and every line of it.

The model is ``history.store`` / ``history.diff``; no Dash there."""
from __future__ import annotations

import os
import time

from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..history import diff as HD
from ..history import store as HS
from ..ui.widgets import GRAPH_CONFIG, HIDE

LANE_COLORS = ("#2f5fd0", "#0f7a8a", "#b6228f", "#9a6700", "#1a7f37", "#b42318")
KIND_COLORS = {"manual": "#1594a8", "case": "#2f9e44", "step": "#c98a00"}
X0, LANE_W = 18, 24                     # px: lane 0's x, lane spacing
ITEM_W, MEMBER_W = 104, 78              # px: a configuration's room, a group member's
NAME_CHARS, MEMBER_CHARS = 14, 10
LABEL_H, LINE_H = 44, 40                # px: a revision's two label lines, a line of items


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
            dcc.Input(id="hist-msg", type="text", placeholder="Name (what changed)",
                      className="grow hist-msg", debounce=False),
            html.Button("New revision ↓", id="hist-commit", className="primary",
                        title="a fundamental change: a new revision under the checked-out "
                              "one"),
            html.Button("Configuration →", id="hist-commit-cfg",
                        title="the same revision set up another way (rods in / rods out): "
                              "beside it, in its row; it needs a name"),
            html.Button("File outputs", id="hist-file",
                        title="outputs in the deck's folder, filed under the revision or "
                              "configuration (or study case) whose text their input echo is"),
        ], className="row hist-head"),
        html.Div([
            html.Span("foo.i has changes not committed:", id="hist-dirty-text"),
            html.Button("Revision, then check out", id="hist-dirty-commit",
                        className="primary"),
            html.Button("Configuration, then check out", id="hist-dirty-cfg"),
            html.Button("Discard them", id="hist-dirty-drop"),
            html.Button("Cancel", id="hist-dirty-cancel"),
        ], id="hist-dirty", className="row hist-dirty warn", style=HIDE),
        html.Div([html.Span("revisions ↓ · configurations → "),
                  *[html.Span([html.Span("■", style={"color": KIND_COLORS[k]}), f" {t}"],
                              className="hist-key-item")
                    for k, t in (("manual", "named"), ("case", "study case"),
                                 ("step", "depletion step"))],
                  html.Span("· filled: has outputs · hollow: none yet · ringed: checked out")],
                 className="hist-key muted"),
        html.Div([
            html.Div(dcc.Graph(id="hist-graph", config={**GRAPH_CONFIG,
                                                        "displayModeBar": False,
                                                        "responsive": False},
                               style={"height": "300px"}), className="hist-graph"),
            html.Div(id="hist-card", className="hist-card"),
        ], className="hist-body"),
        html.Div(id="hist-msgline", className="muted status-line"),
        dcc.Store(id="hist-state", data={"v": 0}), dcc.Store(id="hist-target"),
        dcc.Store(id="hist-width"),                  # the drawing's room (history_width.js)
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
    """"r7", "r7.2 (rods out) + changes" or "" (no history): what the editor head shows."""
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
    if not rid:
        return ""
    return {"clean": h.label(rid), "other": f"{h.label(rid)} (not the head)",
            "modified": f"{h.label(rid)} + changes"}[kind]


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")


def _opened(path, text, message):
    """What files-open takes: the editor shows ``text`` as ``path`` saved."""
    return {"path": path, "text": text, "t": time.time(), "message": message}


def _when(t) -> str:
    from ..ui.project_browser import when
    return when(t)


def _bump(state, **kw) -> dict:
    """hist-state with its version moved on (what's open in the drawing kept)."""
    return {**(state or {}), "v": (state or {}).get("v", 0) + 1, **kw}


def _esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _cut(s: str, n: int) -> str:
    s = s or ""
    return s if len(s) <= n else s[:n - 1] + "…"


def summary(h: HS.History, text: str, n: int = 2) -> str:
    """What the editor's deck changes from the head, in a line (a revision's default
    name)."""
    if not h.head:
        return ""
    return HD.short(HD.summary(h.text_of(h.head), text), n)


def human_seconds(t: float) -> str:
    """30 d, 2.5 h, 12 s …"""
    for unit, sec in (("y", 31557600), ("d", 86400), ("h", 3600), ("min", 60)):
        if abs(t) >= sec:
            return f"{t / sec:.3g} {unit}"
    return f"{t:.3g} s"


# ------------------------------------------------------------------ the drawing
def _source(r: dict) -> str:
    """A configuration's source: "manual", "case" or "step"."""
    return (r.get("source") or {}).get("kind") or "manual"


def _items(h: HS.History, rid: str, flip) -> list:
    """What goes along a revision's row, in order: named configurations, and groups
    (a study's cases: closed unless flipped open; a depletion run's steps: open unless
    flipped shut) as a chip followed, when open, by their members. Each item:
    (what, key, payload) — ("cfg", cid, None), ("chip", key, (kind, label, members, open)),
    ("member", cid or "case:nid:n", (kind, name, record or Case))."""
    out, placed = [], set()
    cfgs = [h.get(c) for c in h.configs_of(rid)]
    groups: dict = {}

    def study_group(nid):
        cases = h.cases(nid)
        members = []
        for c in cases:
            members.append(("member", c.cid or f"case:{nid}:{c.n}", ("case", c.label or f"#{c.n}", c)))
        return members

    def add_group(key, kind, label, members):
        if key in placed:
            return
        placed.add(key)
        open_ = (key in flip) != (kind == "step")
        out.append(("chip", "grp:" + key, (kind, label, members, open_)))
        if open_:
            out.extend(members)

    for r in cfgs:
        src = _source(r)
        if src == "manual":
            out.append(("cfg", r["id"], None))
        elif src == "case":
            nid = r.get("from") or rid
            key = f"study:{nid}"
            if key not in groups:
                groups[key] = study_group(nid) if h._has(nid) else []
            n = len(groups[key])
            add_group(key, "case", f"{n} case{'s' if n != 1 else ''}", groups[key])
        else:
            run = (r.get("source") or {}).get("run") or rid
            key = f"steps:{run}"
            if key not in groups:
                steps = [x for x in cfgs if _source(x) == "step"
                         and ((x.get("source") or {}).get("run") or rid) == run]
                groups[key] = [("member", x["id"], ("step", "step {}".format(
                    (x.get("source") or {}).get("step", "?")), x)) for x in steps]
            n = len(groups[key])
            add_group(key, "step", f"{n} step{'s' if n != 1 else ''}", groups[key])
    for nid in [rid] + [r["id"] for r in cfgs if _source(r) != "case"]:
        key = f"study:{nid}"
        if key in placed:
            continue
        members = study_group(nid)
        if members:
            n = len(members)
            add_group(key, "case", f"{n} case{'s' if n != 1 else ''}"
                      + ("" if nid == rid else f" of {nid}"), members)
    return out


def figure(h: HS.History, text: str, flip=(), width: int = 0):
    """Revisions top to bottom, one lane per line of development: each one's point, name,
    when and what changed; under its name, its configurations left to right in lines as
    wide as the view (``width`` px) allows — named variants, study cases, depletion steps:
    filled once outputs are filed, hollow before, faint for a study case not committed
    yet. The checked-out record ringed; changes not committed as a hollow point at the
    bottom. Drawn in pixels."""
    from ..ui import themes
    c = themes.plot_colors()
    flip = set(flip or ())
    lay = h.layout()
    kind_, now = h.status(text)
    order = sorted(lay.rev, key=lambda r: lay.rev[r][0])
    label_x = X0 + (lay.lanes - 1) * LANE_W + 16
    W = max(int(width or 0), label_x + 2 * ITEM_W + 24, 360)
    item_x0 = label_x + 10
    # where every row's items go: lines of (x, item), wrapped at the view's width
    placed, ys, y = {}, {}, 8
    for rid in order:
        lines_, x, line, group = [], item_x0, [], False
        for it in _items(h, rid, flip):
            w = MEMBER_W if it[0] == "member" else ITEM_W
            opens = it[0] == "chip" and it[2][3]
            # an open group on lines of its own; wrapped at the view's width
            if line and (x + w > W - 4 or opens or (group and it[0] != "member")):
                lines_.append(line)
                line, x = [], item_x0
            group = opens or (group and it[0] == "member")
            line.append((x + 18, it))
            x += w
        if line:
            lines_.append(line)
        placed[rid] = lines_
        ys[rid] = y + 10
        y = ys[rid] + LABEL_H + len(lines_) * LINE_H + 6
    bottom_y = None
    if kind_ == "modified" and now and h.revision_of(now) in ys:
        bottom_y = y + 10
        y = bottom_y + LABEL_H
    H = y + 8
    xs_lane = {rid: X0 + lay.rev[rid][1] * LANE_W for rid in order}
    traces = []

    def lines(x, y_, color, width_=2.5, dash=None):
        traces.append(dict(type="scatter", x=x, y=y_, mode="lines", hoverinfo="skip",
                           showlegend=False, line=dict(color=color, width=width_, dash=dash)))

    for p, ch in lay.edges:                     # the lines between revisions
        pr = h.revision_of(p)
        px, py, cx, cy = xs_lane[pr], ys[pr], xs_lane[ch], ys[ch]
        col = LANE_COLORS[lay.rev[ch][1] % len(LANE_COLORS)]
        if px == cx:
            lines([px, cx], [py, cy], col)
        else:                                    # a fork: out sideways, then down
            lines([px, cx, cx], [py, py + 26, cy], col)
    if bottom_y is not None:
        rev = h.revision_of(now)
        lines([xs_lane[rev]] * 2, [ys[rev], bottom_y], c["muted"], 2, "dot")

    pts = {"x": [], "y": [], "cd": [], "hover": [], "color": [], "symbol": [], "size": [],
           "opacity": [], "lw": []}
    names = {"x": [], "y": [], "text": [], "pos": []}
    ring = None
    for rid in order:
        r = h.get(rid)
        x0, y0 = xs_lane[rid], ys[rid]
        lane = lay.rev[rid][1]
        head = rid == h.head
        p = r.get("parent")
        what = HD.short(HD.summary(h.text_of(p), h.text_of(rid)), 2) if p else \
            "the first revision"
        frm = f"from {_esc(h.label(p))} · " if p and p != h.revision_of(p) else ""
        outs = len(r.get("outputs") or [])
        mark = ""
        if head:
            mark = f"  <span style='color:{c['ink']}'>◀ {_esc(h.data['deck'])}</span>"
        elif h.head and h.revision_of(h.head) == rid:
            mark = (f"  <span style='color:{c['ink']}'>◀ {_esc(h.data['deck'])} is "
                    f"{_esc(h.head)}</span>")
        room = max(24, (W - label_x) // 7)
        names["x"].append(label_x)
        names["y"].append(y0 - 9)
        names["pos"].append("bottom right")
        names["text"].append(
            f"<b>{rid}</b>  {_esc(_cut(r['message'], room - 8))}{mark}"
            + (f"  <span style='color:{c['muted']}'>· {outs} output{'s' if outs != 1 else ''}"
               f"</span>" if outs else "")
            + f"<br><span style='font-size:11px;color:{c['muted']}'>"
            + _esc(_cut(f"{_when(r['time'])} · {frm}{what}", room + 6)) + "</span>")
        pts["x"].append(x0)
        pts["y"].append(y0)
        pts["cd"].append(rid)
        pts["hover"].append(f"{rid} · {_esc(r['message'])}<br>{_esc(what)}"
                            + (f"<br>{_esc(r['comment'][:200])}" if r.get("comment") else "")
                            + "<br><i>click: check it out</i>")
        pts["color"].append(LANE_COLORS[lane % len(LANE_COLORS)])
        pts["symbol"].append("diamond" if r.get("auto") else "circle")
        pts["size"].append(15)
        pts["opacity"].append(1)
        pts["lw"].append(0)
        if head:
            ring = (x0, y0, "circle-open", 25)
        for k, line in enumerate(placed[rid]):
            yl = y0 + LABEL_H + k * LINE_H + 8
            lines([x0, line[-1][0]], [yl, yl], c["border"], 1.5, "dot")
            for x, (what_, key, payload) in line:
                if what_ == "cfg":
                    rec = h.get(key)
                    _cfg_point(pts, names, c, x, yl, key, rec, "manual", rec["message"], h)
                elif what_ == "chip":
                    kind, label, members, open_ = payload
                    col = KIND_COLORS[kind]
                    for dx, dy in ((5, -5), (0, 0)):           # a stack
                        pts["x"].append(x + dx)
                        pts["y"].append(yl + dy)
                        pts["cd"].append(key)
                        pts["hover"].append(f"{_esc(label)}"
                                            + (" (depletion)" if kind == "step" else
                                               " (the study's)") + "<br><i>click: "
                                            f"{'hide' if open_ else 'show'} them</i>")
                        pts["color"].append(col)
                        pts["symbol"].append("square")
                        pts["size"].append(13)
                        pts["opacity"].append(0.45 if dx else 1)
                        pts["lw"].append(1.5 if not dx else 0)
                    names["x"].append(x)
                    names["y"].append(yl - 13)
                    names["pos"].append("top center")
                    names["text"].append(f"{_esc(label)} {'▾' if open_ else '▸'}")
                elif isinstance(payload[2], HS.Case):
                    _, name, case = payload
                    rec = h.get(case.cid) if case.cid else None
                    tip = (f"case {case.n}: {_esc(case.label)}<br>"
                           + _esc(" ".join(f"{k_}={v}" for k_, v in case.values.items())))
                    _cfg_point(pts, names, c, x, yl, key, rec, "case", name, h, hover=tip,
                               chars=MEMBER_CHARS)
                else:
                    kind, name, rec = payload
                    _cfg_point(pts, names, c, x, yl, key, rec, kind, name, h,
                               chars=MEMBER_CHARS)
                if key == h.head:
                    ring = (x, yl, "square-open", 24)
    traces.append(dict(type="scatter", x=pts["x"], y=pts["y"], mode="markers",
                       customdata=pts["cd"], hovertext=pts["hover"], hoverinfo="text",
                       showlegend=False,
                       marker=dict(color=pts["color"], symbol=pts["symbol"], size=pts["size"],
                                   opacity=pts["opacity"],
                                   line=dict(color=c["paper"], width=pts["lw"]))))
    if ring:
        rx, ry, sym, size = ring
        traces.append(dict(type="scatter", x=[rx], y=[ry], mode="markers", hoverinfo="skip",
                           showlegend=False, marker=dict(symbol=sym, size=size, color=c["ink"],
                                                         line=dict(width=2.5, color=c["ink"]))))
    traces.append(dict(type="scatter", x=names["x"], y=names["y"], mode="text",
                       text=names["text"], textposition=names["pos"], hoverinfo="skip",
                       showlegend=False, textfont=dict(color=c["ink"], size=12)))
    if bottom_y is not None:
        rev = h.revision_of(now)
        traces.append(dict(type="scatter", x=[xs_lane[rev]], y=[bottom_y], mode="markers",
                           hoverinfo="text", hovertext="the editor's deck: not committed",
                           showlegend=False,
                           marker=dict(color=c["paper"], size=14,
                                       line=dict(color=c["muted"], width=2))))
        traces.append(dict(type="scatter", x=[label_x], y=[bottom_y - 9], mode="text",
                           textposition="bottom right", hoverinfo="skip", showlegend=False,
                           text=[f"<i>not committed</i><br><span style='font-size:11px;"
                                 f"color:{c['muted']}'>"
                                 + _esc(_cut(f"changes from {h.label(now)}: "
                                             f"{summary(h, text, 3)}",
                                             max(30, (W - label_x) // 7)))
                                 + "</span>"],
                           textfont=dict(color=c["font"], size=12)))
    layout = dict(margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor=c["paper"],
                  plot_bgcolor=c["paper"], hovermode="closest", dragmode=False,
                  autosize=False, width=W, height=H,
                  xaxis=dict(visible=False, range=[0, W], fixedrange=True),
                  yaxis=dict(visible=False, range=[H, 0], fixedrange=True),
                  font=dict(color=c["font"]), hoverlabel=dict(bgcolor=c["hover"]))
    return {"data": traces, "layout": layout}


def _cfg_point(pts, names, c, x, y, key, rec, kind, name, h, hover=None,
               chars=NAME_CHARS):
    """A configuration (or a study case not committed yet: ``rec`` None) on its line."""
    col = KIND_COLORS[kind]
    run = bool(rec and rec.get("outputs"))
    pts["x"].append(x)
    pts["y"].append(y)
    pts["cd"].append(key)
    if rec is None:
        tip = f"{hover}<br>not committed yet<br><i>click: commit it as a configuration " \
              f"and check it out</i>"
    else:
        what = HD.short(HD.summary(h.text_of(rec["parent"]), h.text_of(rec["id"])), 2)
        frm = f" (from {rec['from']})" if rec.get("from") else ""
        tip = (f"{rec['id']} · {_esc(rec['message'])}{frm}<br>"
               + (f"{hover}<br>" if hover else "") + _esc(what)
               + (f"<br>{len(rec['outputs'])} output(s) filed" if run else "")
               + (f"<br>{_esc(rec['comment'][:200])}" if rec.get("comment") else "")
               + "<br><i>click: check it out</i>")
    pts["hover"].append(tip)
    pts["color"].append(col)
    pts["symbol"].append("square" if run else "square-open")
    pts["size"].append(15 if run else 14)
    pts["opacity"].append(0.5 if rec is None else 1)
    pts["lw"].append(0 if run else 2.5)
    names["x"].append(x)
    names["y"].append(y - 13)
    names["pos"].append("top center")
    bold = rec is not None and rec["id"] == h.head
    t = _esc(_cut(name, chars))
    names["text"].append(f"<b>{t}</b>" if bold else t)


def card(h: HS.History, text: str):
    """The checked-out record: name, what it is, comment, outputs, what changed from its
    revision (a configuration) or its parent (a revision)."""
    r = h.get(h.head)
    cfg = HS.kind(r) == "config"
    when = time.strftime('%Y-%m-%d %H:%M', time.localtime(r['time']))
    kids = [html.Div([html.B(r["id"]), " · ", r["message"]], className="hist-title")]
    if cfg:
        src = r.get("source") or {}
        what = f"Configuration of {r['of']}"
        if r.get("from"):
            what += f", from {h.label(r['from'])}"
        if src.get("kind") == "case":
            what += f" · case {src.get('case')} of the study" + (
                ": " + " ".join(f"{k}={v}" for k, v in (src.get("values") or {}).items())
                if src.get("values") else "")
        elif src.get("kind") == "step":
            what += f" · depletion step {src.get('step')}" + (
                f" of {src['of_steps']}" if src.get("of_steps") else "")
        kids.append(html.Div(what, className="hist-kind"))
    else:
        kids.append(html.Div("Revision" + (f", from {h.label(r['parent'])}"
                                           if r.get("parent") else ""), className="hist-kind"))
    kids += [html.Div(when + (" · committed by a run" if r.get("auto") else ""),
                      className="muted"),
             html.Div("Comment", className="subhead"),
             dcc.Textarea(id="hist-comment", value=r.get("comment") or "",
                          className="hist-comment", placeholder="Notes on this " +
                          ("configuration" if cfg else "revision")),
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
        kids += [html.Div(f"From {h.label(r['parent'])}", className="subhead"),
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
        return f"{name} is {h.label(rid)}"
    if kind == "other":
        return f"{name} is {h.label(rid)} (the head is {h.head})"
    return f"{name}: {h.label(rid)} + changes not committed"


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
    v = _bump(state)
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
          Output("hist-commit", "disabled"), Output("hist-commit-cfg", "disabled"),
          Output("hist-commit-cfg", "children"), Output("hist-msg", "placeholder"),
          Output("hist-badge", "children"), Output("hist-start", "style"),
          Input("hist-state", "data"), Input("geo-edit", "data"),
          Input("editor-file", "data"), Input("run-status", "children"),
          Input("hist-on", "value"), Input("hist-width", "data"), State("editor", "value"))
def draw(state, _edit, efile, _run, on, width, text):
    """The drawing, the status, the card and the commit buttons, as the deck and its
    history stand."""
    path = _path(efile)
    h = _load(efile)
    badge_ = badge(efile, text) if h else ""
    if "on" not in (on or []) and ctx.triggered_id != "hist-on":
        return (no_update,) * 8 + (badge_, no_update)
    if not path or h is None:
        why = ("Save the deck to a file first: its history goes beside it." if not path
               else f"{os.path.basename(path)} has no history yet.")
        return ({"data": [], "layout": {}}, {"height": "60px"}, why, [], True, True,
                "Configuration →", "Name (what changed)", "", HIDE if not path else {})
    fig = figure(h, text or "", (state or {}).get("flip"), width or 0)
    kind, _ = h.status(text or "")
    rev = h.revision_of(h.head) if h.head else None
    lay = fig["layout"]
    return (fig, {"height": f"{lay['height']}px", "width": f"{lay['width']}px"},
            status_text(h, text or "", path), card(h, text or ""), kind == "clean",
            kind == "clean" or not rev, f"Configuration of {rev} →" if rev else
            "Configuration →",
            (f"Name (blank: “{_cut(summary(h, text or ''), 60)}”)" if kind == "modified"
             else "Name (what changed)"), badge_, HIDE)


def _commit(efile, text, name, config=False):
    """(history, the new record or None when nothing changed). ValueError: a
    configuration without a name."""
    h = _load(efile)
    path = _path(efile)
    if h is None or not path:
        raise PreventUpdate
    before = h.head
    name = (name or "").strip()
    if not config and not name:
        name = summary(h, text or "") or "(no message)"
    rid = h.commit(text or "", name, config=config)
    if rid == before:
        return h, None
    h.save()
    _write(path, text or "")
    return h, rid


@callback(Output("files-open", "data", allow_duplicate=True),
          Output("hist-state", "data", allow_duplicate=True),
          Output("hist-msg", "value"), Output("hist-msgline", "children"),
          Input("hist-commit", "n_clicks"), Input("hist-commit-cfg", "n_clicks"),
          State("hist-msg", "value"), State("editor", "value"),
          State("editor-file", "data"), State("hist-state", "data"),
          prevent_initial_call=True)
def commit(_rev, _cfg, name, text, efile, state):
    """The editor's deck committed as a new revision (under what is checked out) or a
    configuration of the checked-out revision; foo.i saved."""
    try:
        h, rid = _commit(efile, text, name, ctx.triggered_id == "hist-commit-cfg")
    except ValueError as e:
        return no_update, no_update, no_update, html.Span(f"✕ {e}", className="err")
    if rid is None:
        return no_update, no_update, no_update, "Nothing to commit: the deck is the head's."
    what = "configuration" if HS.kind(h.get(rid)) == "config" else "revision"
    msg = f"Committed {h.label(rid)}, a {what} ({os.path.basename(_path(efile))} saved)"
    return _opened(_path(efile), text or "", msg), _bump(state), "", msg


def _checkout(efile, target, state):
    """``target``: a record, or "case:<record>:<n>" (a study case, committed first)."""
    h = _load(efile)
    if target.startswith("case:"):
        _, nid, n = target.split(":")
        rid = h.case(nid, int(n))
        text = h.text_of(rid)
    else:
        rid, text = target, h.checkout(target)
    h.save()
    _write(_path(efile), text)
    return _opened(_path(efile), text, f"Checked out {h.label(rid)}"), _bump(state)


@callback(Output("files-open", "data", allow_duplicate=True),
          Output("hist-state", "data", allow_duplicate=True),
          Output("hist-dirty", "style"), Output("hist-target", "data"),
          Output("hist-dirty-text", "children"),
          Input("hist-graph", "clickData"), State("editor", "value"),
          State("editor-file", "data"), State("hist-state", "data"),
          prevent_initial_call=True)
def click(data, text, efile, state):
    """A revision or configuration clicked: checked out (when the editor's deck has
    changes not committed, first asked what to do with them); a study case: committed
    as a configuration, then checked out; a group: its members shown or hidden."""
    pts = (data or {}).get("points") or []
    target = pts[0].get("customdata") if pts else None
    h = _load(efile)
    if not target or h is None:
        raise PreventUpdate
    if target.startswith("grp:"):
        flip = set((state or {}).get("flip") or [])
        flip ^= {target[4:]}
        return no_update, _bump(state, flip=sorted(flip)), no_update, no_update, no_update
    kind, _ = h.status(text or "")
    if kind == "clean" and target == h.head:
        raise PreventUpdate
    if kind == "modified":
        name = os.path.basename(_path(efile))
        return no_update, no_update, {}, target, \
            f"{name} has changes since {h.label(h.head)} that aren't committed " \
            f"(name them above):"
    return (*_checkout(efile, target, state), HIDE, None, no_update)


@callback(Output("files-open", "data", allow_duplicate=True),
          Output("hist-state", "data", allow_duplicate=True),
          Output("hist-dirty", "style", allow_duplicate=True),
          Output("hist-msgline", "children", allow_duplicate=True),
          Input("hist-dirty-commit", "n_clicks"), Input("hist-dirty-cfg", "n_clicks"),
          Input("hist-dirty-drop", "n_clicks"), Input("hist-dirty-cancel", "n_clicks"),
          State("hist-target", "data"), State("hist-msg", "value"), State("editor", "value"),
          State("editor-file", "data"), State("hist-state", "data"),
          prevent_initial_call=True)
def dirty(_c, _g, _d, _x, target, name, text, efile, state):
    """Changes not committed, before a checkout: committed first (a revision or a
    configuration), or dropped."""
    trig = ctx.triggered_id
    if trig == "hist-dirty-cancel" or not target:
        return no_update, no_update, HIDE, no_update
    if trig in ("hist-dirty-commit", "hist-dirty-cfg"):
        try:
            _commit(efile, text, name, trig == "hist-dirty-cfg")
        except ValueError as e:
            return no_update, no_update, no_update, html.Span(f"✕ {e}", className="err")
    return (*_checkout(efile, target, state), HIDE, "")


@callback(Output("hist-state", "data", allow_duplicate=True),
          Output("hist-msgline", "children", allow_duplicate=True),
          Input("hist-comment-save", "n_clicks"), State("hist-comment", "value"),
          State("editor-file", "data"), State("hist-state", "data"),
          prevent_initial_call=True)
def comment(n, value, efile, state):
    """The checked-out record's comment kept."""
    h = _load(efile)
    if not n or h is None:
        raise PreventUpdate
    h.set_comment(h.head, value or "")
    h.save()
    return _bump(state), f"Comment on {h.head} saved"


@callback(Output("hist-state", "data", allow_duplicate=True),
          Output("hist-msgline", "children", allow_duplicate=True),
          Input("hist-file", "n_clicks"), State("editor-file", "data"),
          State("hist-state", "data"), prevent_initial_call=True)
def file_outputs(_n, efile, state):
    """The outputs in the deck's folder filed under the records (or study cases) their
    echo matches."""
    h = _load(efile)
    if h is None:
        raise PreventUpdate
    found = HS.match_outputs(h, _path(efile))
    if not found:
        return no_update, "No output in the folder echoes one of the revisions or cases."
    said = []
    for rid, paths in found.items():
        recs = h.file_outputs(rid, paths)
        said.append(f"{len(recs)} to {rid}")
    h.save()
    return _bump(state), "Filed " + ", ".join(said)


# ------------------------------------------------------------------ runs
def run_question(path, text):
    """None when a run can go ahead as the deck is (no history, or the deck is one of its
    records); else (the head's label, its revision, what changed) for the question: a
    new revision, or a configuration of the revision?"""
    if not path:
        return None
    try:
        h = HS.History.load(path)
    except (ValueError, OSError):
        return None
    if h is None or not h.head:
        return None
    kind, _ = h.status(text or "")
    if kind != "modified" or h.find_case(text or ""):
        return None
    return h.label(h.head), h.revision_of(h.head), summary(h, text or "", 3)


def commit_for_run(path, text, name, config: bool) -> str:
    """The deck committed before a run, as the user chose; ValueError: a configuration
    without a name."""
    h = HS.History.load(path)
    name = (name or "").strip()
    if not config and not name:
        name = summary(h, text or "") or "(no message)"
    rid = h.commit(text or "", name, config=config)
    h.save()
    return rid


def before_run(path, text) -> tuple:
    """(history or None, the record the run is of): the deck's record (checked out if it
    isn't the head), a study case of the checked-out revision (committed as a
    configuration), or, a deck changed since the run was asked for, an automatic
    revision ("Run")."""
    if not path:
        return None, None
    try:
        h = HS.History.load(path)
    except (ValueError, OSError):
        return None, None
    if h is None:
        return None, None
    kind, rid = h.status(text or "")
    if kind == "other":
        h.data["head"] = rid
    elif kind == "modified":
        hit = h.find_case(text or "")
        rid = h.case(*hit) if hit else \
            h.commit(text or "", f"Run {time.strftime('%Y-%m-%d %H:%M')}", auto=True)
    h.save()
    return h, rid


def after_run(path, rid, started: float, job=None) -> list:
    """The run's outputs (written since it started) filed under its record."""
    h = HS.History.load(path)
    if h is None or rid is None:
        return []
    paths = HS.run_outputs(path, started)
    recs = h.file_outputs(rid, paths) if paths else []
    h.save()
    if job is not None and recs:
        job.log(f"history: {len(recs)} output{'s' if len(recs) != 1 else ''} filed under "
                f"{h.label(rid)} ({os.path.dirname(recs[0]['file'])})")
    return recs


# ------------------------------------------------------------------ depletion steps
def commit_step(path, text, state_hist: dict, step: int, steps: int, name: str):
    """A depletion step's deck committed as a configuration (``source`` step) of the
    revision checked out when depletion started, from the step before; foo.i written.
    ``state_hist`` ({} at step 1) is what the depletion state keeps: the run and the last
    step's record. Returns (record, the updated state_hist), or (None, {}) for a deck with
    no history. ValueError: step 1 from a deck with changes not committed."""
    try:
        h = HS.History.load(path) if path else None
    except (ValueError, OSError):
        h = None
    if h is None:
        return None, {}
    if not state_hist:
        return None, {}
    base = state_hist.get("last") or state_hist["base"]
    if not h._has(base):
        raise ValueError(f"{base} is no longer in the history")
    rid = h.commit(text, name, config=True, base=base,
                   source={"kind": "step", "step": step, "of_steps": steps,
                           "run": state_hist["run"]})
    h.save()
    _write(path, text)
    return rid, {**state_hist, "last": rid}


def depletion_base(path, text) -> dict:
    """At step 1: {} (no history) or what the steps hang from — the record the editor's
    deck is (ValueError when it has changes not committed)."""
    try:
        h = HS.History.load(path) if path else None
    except (ValueError, OSError):
        h = None
    if h is None:
        return {}
    kind, rid = h.status(text or "")
    if kind == "modified":
        raise ValueError(f"{os.path.basename(path)} has changes not committed: commit them "
                         "(History) first — the depletion steps are configurations of a "
                         "revision")
    return {"base": rid, "run": f"dep-{time.strftime('%Y%m%d-%H%M%S')}"}
