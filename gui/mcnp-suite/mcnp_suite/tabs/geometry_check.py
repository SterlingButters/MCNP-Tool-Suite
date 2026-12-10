"""Geometry tab › Overlaps and gaps: lines traced through the deck's geometry find where it
puts a point in two cells or in none (``geometry.check``), in seconds. Meanwhile the full
check (``geometry.certcheck``: all of space, box by box, no lines) runs in a process of
its own; when it is done its findings are merged in (``certcheck.merge``) and what the
lines missed is said. The problems are listed largest first and drawn in the plotter over
the deck, which turns see-through (``geometry_regions.fade``): each one's shape where the
grid can show it (a translucent shell), and the pieces of line inside it with a cross at
each (the thin ones show only so); picking one cuts the view through it."""
from __future__ import annotations

import hashlib

import numpy as np
from dash import Input, Output, State, callback, dcc, html, no_update, set_props
from dash.exceptions import PreventUpdate

from .. import jobs
from ..geometry import certcheck, check
from ..ui import widgets
from ..ui.widgets import HIDE, num, table

VIEW_ID = "geo-view"
LAYER_KEY = "chk"
COLORS = {"overlap": (255, 45, 85), "gap": (245, 166, 35), "lattice": (245, 166, 35),
          "missing": (245, 166, 35)}
COLUMNS = [{"name": "Problem", "id": "title"}, {"name": "≈ Volume (cm³)", "id": "volume"},
           {"name": "Thinnest (cm)", "id": "thin"}, {"name": "Found by", "id": "by"},
           {"name": "A point in it (x, y, z)", "id": "where"}]
RESULTS = jobs.Store(4)
FULL_BUDGET = 600.0            # s: the full check stops then with what it found


def section():
    """The Overlaps and gaps section of the Geometry tab."""
    return widgets.section(
        "Overlaps and gaps",
        html.Div("Straight lines through the geometry, followed the way particles go "
                 "(fills, lattices and transformations too), find problems in seconds: "
                 "each line is cut at every surface of the cells around it, so a problem "
                 "it crosses is found however thin. Meanwhile the full check covers all "
                 "of space, box by box, without lines, and says what the lines missed. "
                 "What is found is drawn in the plotter inside the see-through cells: "
                 "overlaps red, gaps amber — its shape where it is thick enough to show, "
                 "and the pieces of line in it.", className="hint"),
        html.Div([html.Span("Lines", className="muted"),
                  num("chk-lines", 2000, "lines", "90px", min=10, max=200000),
                  html.Button("Check", id="chk-go", className="primary"),
                  html.Button("Stop", id="chk-stop", style=HIDE),
                  html.Span(id="chk-status", className="muted status-line grow")],
                 className="row wrap"),
        html.Div(id="chk-summary"),
        html.Div(id="chk-full-status", className="muted"),
        html.Div(table("chk-table", COLUMNS, compact=True, row_selectable="single",
                       selected_rows=[], page_action="none",
                       style_table={"maxHeight": "260px"}), id="chk-table-box", style=HIDE),
        dcc.Store(id="chk-job"), dcc.Store(id="chk-result"),
        dcc.Interval(id="chk-poll", interval=600, disabled=True),
        id="chk-section")


SHELL_KEY = "chkshell"


def layers():
    """The plotter's layers of what the check found: the pieces of line, the shapes."""
    from mcnpviz.scene import LayerSpec, surface_property
    return [LayerSpec(LAYER_KEY, "lines", {"lineWidth": 3, "lighting": False, "ambient": 1.0,
                                           "diffuse": 0.0}, actor={"pickable": False}),
            LayerSpec(SHELL_KEY, "polys", surface_property(0.6, 0.5, 0.1, opacity=0.55),
                      actor={"pickable": False})]


def _hash(text) -> str:
    return hashlib.sha1((text or "").encode()).hexdigest()


def _work(job, text, n):
    def progress(done, total, found):
        job.log(f"{done:,} of {total:,} lines · {found} problem"
                f"{'s' if found != 1 else ''} so far")
    rep = check.check(text, lines=n, budget=120.0, progress=progress,
                      cancel=lambda: job._cancel.is_set())
    return RESULTS.put(rep)


def _jobs(data) -> dict:
    return data if isinstance(data, dict) else {"lines": data}


@callback(Output("chk-job", "data"), Output("chk-poll", "disabled"),
          Output("chk-status", "children"), Output("chk-stop", "style"),
          Output("chk-full-status", "children"),
          Input("chk-go", "n_clicks"), State("editor", "value"), State("chk-lines", "value"),
          State("chk-job", "data"), prevent_initial_call=True)
def go(_n, text, n, old):
    """Start both checks of the deck as it is: the lines (in a thread) and the full check
    (in a process of its own)."""
    old = _jobs(old)
    jobs.cancel(old.get("lines"))
    jobs.cancel(old.get("full"))
    try:
        n = int(n or 2000)
    except (TypeError, ValueError):
        n = 2000
    text = text or ""
    jid = jobs.start("check", _work, text, max(10, n))
    fid = jobs.start_process("check", "mcnp_suite.geometry.certcheck:run", text, FULL_BUDGET)
    return ({"lines": jid, "full": fid, "hash": _hash(text)}, False, "Tracing lines…", {},
            _full_line(jobs.get(fid)))


@callback(Output("chk-status", "children", allow_duplicate=True),
          Input("chk-stop", "n_clicks"), State("chk-job", "data"), prevent_initial_call=True)
def stop(_n, data):
    """Stop both checks: what was found by then is shown."""
    data = _jobs(data)
    jobs.cancel(data.get("lines"))
    jobs.cancel(data.get("full"))
    return "Stopping…"


def _fmt(v: float) -> str:
    return f"{v:.3g}" if v >= 1e-3 else f"{v:.2e}"


def _full_line(f):
    """The full check's line under the summary while it runs (or why it didn't finish)."""
    if f is None or f.status == "done":
        return ""
    if f.status == "running":
        return ("Full check (all of space, no lines) running: "
                f"{f.lines[-1] if f.lines else 'starting'}…")
    if f.status == "cancelled":
        return "Full check stopped: only what the lines found is listed."
    return html.Span(f"✕ The full check failed: {f.error}", className="err")


@callback(Output("chk-status", "children", allow_duplicate=True),
          Output("chk-result", "data"), Output("chk-poll", "disabled", allow_duplicate=True),
          Output("chk-stop", "style", allow_duplicate=True),
          Output("chk-full-status", "children", allow_duplicate=True),
          Input("chk-poll", "n_intervals"), State("chk-job", "data"),
          State("chk-result", "data"), prevent_initial_call=True)
def poll(_n, data, res):
    """Both checks' progress: the lines' result when they are done (or stopped), then the
    full check's merged in when it is done."""
    data = _jobs(data)
    j, f = jobs.get(data.get("lines")), jobs.get(data.get("full"))
    if j is None:
        return no_update, no_update, True, HIDE, ""
    if j.status == "running":                    # (stopping: wait for its last chunk)
        msg = "Stopping…" if j._cancel.is_set() else (j.lines[-1] if j.lines else
                                                      "Tracing lines…")
        return msg, no_update, False, {}, _full_line(f)
    if j.status != "done":
        jobs.cancel(data.get("full"))
        return (html.Span(f"✕ {j.error or 'stopped'}", className="err"), None, True, HIDE,
                "")
    if j._cancel.is_set():                       # stopped: no full check either
        jobs.cancel(data.get("full"))
    out = status = no_update                     # (the status line may say something else
    if (res or {}).get("jid") != j.id:           #  by now: Look's cut)
        out = res = {"key": j.result, "hash": data.get("hash"), "jid": j.id}
        status = ""                              # the lines' result, once
    if res.get("full"):
        return status, out, True, HIDE, ""
    if f is not None and f.status == "done":     # the full check's, merged in
        quick = RESULTS.get(j.result)
        if quick is not None and isinstance(f.result, check.Report):
            merged, _new = certcheck.merge(quick, f.result)
            out = {**res, "key": RESULTS.put(merged), "full": True}
        return status, out, True, HIDE, ""
    running = f is not None and f.status == "running"
    return status, out, not running, ({} if running else HIDE), _full_line(f)


def _report(res):
    return RESULTS.get((res or {}).get("key"))


def _plural(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _by(p) -> str:
    """The table's Found by: the lines (how many crossed it), the full check, or both."""
    if p.found == "full":
        return "full check only"
    return _plural(p.lines, "line") + (" + full check" if p.found == "both" else "")


def verdict(rep) -> list:
    """What the full check said beside the lines (nothing before it is done): what they
    missed, or that they missed nothing; and the spots it could not settle."""
    if rep.method != "both":
        return []
    out = []
    new = [p for p in rep.problems if p.key in set(rep.new)]
    if new:
        names = "; ".join(f"{p.title()} ({_fmt(p.volume)} cm³)" for p in new[:3])
        more = f" and {len(new) - 3} more" if len(new) > 3 else ""
        it = "it" if len(new) == 1 else "them"
        out.append(html.Div(f"⚠ The lines missed {_plural(len(new), 'problem')}; the full "
                            f"check found {it} in the meantime: {names}{more}. Listed "
                            "below as found by the full check only.", className="warn"))
    elif rep.full_stopped:
        out.append(html.Div(f"The full check {rep.full_stopped} before it covered all of "
                            "space; up to then it found nothing the lines missed.",
                            className="muted"))
    elif rep.problems:
        out.append(html.Div("✓ The full check found nothing the lines missed (the volumes "
                            "are its).", className="ok"))
    if rep.unresolved_n:
        at = ", ".join(f"{v:.4g}" for v in rep.unresolved_at) if rep.unresolved_at else ""
        out.append(html.Div(
            f"◌ {_plural(rep.unresolved_n, 'spot')} the full check couldn't settle, "
            f"{_fmt(rep.unresolved)} cm³ in all{f' (one at {at})' if at else ''}: where "
            "surfaces touch or many meet. A problem there would be smaller than that.",
            className="muted"))
    return out


@callback(Output("chk-summary", "children"), Output("chk-table", "data"),
          Output("chk-table", "selected_rows"), Output("chk-table-box", "style"),
          Input("chk-result", "data"), Input("geo-edit", "data"), State("editor", "value"),
          prevent_initial_call=True)
def show(res, _edit, text):
    """What the checks found, largest first (and whether the deck changed since)."""
    from dash import ctx
    rep = _report(res)
    if rep is None:
        raise PreventUpdate
    stale = res.get("hash") != _hash(text)
    head = (f"{rep.lines:,} lines · {rep.pieces:,} pieces checked in {rep.seconds:.1f} s"
            + (f" ({rep.stopped}, of {rep.asked:,})" if rep.stopped else ""))
    if rep.method == "both":
        head += (f"; the full check: {rep.full_seconds:.1f} s"
                 + ("" if rep.full_stopped else ", all of space"))
    out = [html.Div(head, className="muted")]
    if stale:
        out.append(html.Div("The deck has changed since: Check again.", className="warn"))
    if rep.skipped:
        ids = ", ".join(map(str, list(rep.skipped)[:6]))
        out.append(html.Div(f"⚠ Not checked: cells {ids} (their surfaces can't be read here)",
                            className="warn"))
    if not rep.problems:
        if rep.method == "both" and not rep.full_stopped:
            done = ("✓ No overlaps or gaps: the full check covered all of space."
                    if not rep.unresolved_n else "✓ No overlaps or gaps found.")
            out.append(html.Div(done, className="ok"))
        else:
            out.append(html.Div("✓ No overlaps or gaps where the lines went.",
                                className="ok"))
        return out + verdict(rep), [], [], HIDE
    out += verdict(rep)
    rows = [{"title": p.title(), "volume": _fmt(p.volume), "thin": _fmt(p.thinnest),
             "by": _by(p), "where": ", ".join(f"{v:.4g}" for v in p.where)}
            for p in rep.problems]
    n = len(rep.problems)
    out.append(html.Div(f"{_plural(n, 'problem')}: pick one to cut the view through it.",
                        className="warn"))
    fresh = ctx.triggered_id == "chk-result"     # (the rows' order may have changed)
    return out, rows, ([] if stale or fresh else no_update), {}


def payload_for(rep, planes=None, size: float = 1.0):
    """The layer payload: each problem's pieces of line and a cross at the middle of each
    (a piece can be far too thin to see), coloured by kind, kept where the cut keeps them."""
    from mcnpviz.scene import payload
    P, cols, segs = [], [], []
    h = size / 2
    jack = np.array([[-h, 0, 0], [h, 0, 0], [0, -h, 0], [0, h, 0], [0, 0, -h], [0, 0, h]])
    for p in rep.problems:
        c = COLORS.get(p.kind, COLORS["gap"])
        for a, b in p.pieces:
            a, b = np.asarray(a), np.asarray(b)
            m = (a + b) / 2
            if any(float(np.dot(n, m)) > d + 1e-9 for n, d in planes or []):
                continue
            k = len(P)
            P += [a, b, *(m + jack)]
            segs += [[k, k + 1], [k + 2, k + 3], [k + 4, k + 5], [k + 6, k + 7]]
            cols += [c] * 4
    if not segs:
        return None
    return payload(np.array(P), [np.array(segs)], "lines", colors=np.array(cols, np.uint8))


def shells_for(rep, planes=None):
    """The layer payload of the problems' shapes (those with one), coloured by kind, the
    triangles kept where the cut keeps them."""
    from mcnpviz.scene import payload
    P, tris, cols, n = [], [], [], 0
    for p in rep.problems:
        if p.shell is None:
            continue
        V, F = p.shell
        if planes:
            mid = V[F].mean(1)
            keep = np.ones(len(F), bool)
            for nrm, d in planes:
                keep &= mid @ np.asarray(nrm, float) <= d + 1e-9
            F = F[keep]
        if not len(F):
            continue
        P.append(V)
        tris.append(F + n)
        cols.append(np.tile(COLORS.get(p.kind, COLORS["gap"]), (len(F), 1)))
        n += len(V)
    if not tris:
        return None
    return payload(np.concatenate(P), [np.concatenate(tris)], "polys",
                   colors=np.concatenate(cols).astype(np.uint8))


@callback(Output(f"{VIEW_ID}-{LAYER_KEY}-mesh", "state"),
          Output(f"{VIEW_ID}-{SHELL_KEY}-mesh", "state"),
          Input("chk-result", "data"), Input("geo-edit", "data"), Input("geo-planes", "data"),
          Input("geo-view-key", "data"), State("editor", "value"), State("geo-show", "value"))
def markers(res, _edit, planes, vkey, text, show):
    """The problems over the deck (none for an older deck, or the CAD file / a mesh): their
    shapes and pieces of line (the solids are see-through meanwhile: geometry_regions)."""
    from dash import ctx
    from mcnpviz.scene import empty_payload, state_from_payload
    from mcnpviz.cutbar import spec_cuts
    rep = _report(res)
    if rep is None and ctx.triggered_id != "chk-result":
        raise PreventUpdate
    v = jobs.STORE.get(vkey)
    if v is None or getattr(v, "slices", False):
        raise PreventUpdate                       # (no 3-D view on screen)
    fresh = rep is not None and res.get("hash") == _hash(text) and show == "deck"
    pl = v.scene.planes(planes) if planes and spec_cuts(planes) else None
    p = payload_for(rep, pl, 0.025 * float(np.linalg.norm(v.scene.hi - v.scene.lo))) \
        if fresh else None
    q = shells_for(rep, pl) if fresh else None
    return (state_from_payload(p or empty_payload("lines", v.scene.center)),
            state_from_payload(q or empty_payload("polys", v.scene.center)))


@callback(Output("chk-status", "children", allow_duplicate=True),
          Input("chk-table", "selected_rows"), State("chk-result", "data"),
          State("geo-view-key", "data"), prevent_initial_call=True)
def look(sel, res, vkey):
    """Cut the view through the picked problem: plane 1 across z, just above its point."""
    rep, v = _report(res), jobs.STORE.get(vkey)
    if not sel or rep is None or sel[0] >= len(rep.problems):
        raise PreventUpdate
    p = rep.problems[sel[0]]
    if v is None:
        return f"{p.title()} at ({', '.join(f'{x:.4g}' for x in p.where)})"
    _n, d0, _a, _b = v.scene.plane([0, 0, 1], 0.0)
    _n, d1, _a, _b = v.scene.plane([0, 0, 1], 1.0)
    z = p.where[2] + 1e-3 * abs(d1 - d0)
    f = float(np.clip((z - d0) / (d1 - d0), 0.0, 1.0)) if d1 != d0 else 1.0
    for a, val in (("nx", 0), ("ny", 0), ("nz", 1), ("f", round(f, 4))):
        set_props(f"geo-p1-{a}", {"value": val})
    return f"The view is cut at z = {p.where[2]:.4g}: {p.title()}"
