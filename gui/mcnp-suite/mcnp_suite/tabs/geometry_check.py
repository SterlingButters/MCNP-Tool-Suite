"""Geometry tab › Overlaps and gaps: lines traced through the deck's geometry find where it
puts a point in two cells or in none (``geometry.check``). The problems are listed largest
first and drawn in the plotter over the deck, which turns see-through
(``geometry_regions.fade``): each one's shape where the grid can show it (a translucent
shell), and the pieces of line inside it with a cross at each (the thin ones show only so);
picking one cuts the view through it."""
from __future__ import annotations

import hashlib

import numpy as np
from dash import Input, Output, State, callback, dcc, html, no_update, set_props
from dash.exceptions import PreventUpdate

from .. import jobs
from ..geometry import check
from ..ui import widgets
from ..ui.widgets import HIDE, num, table

VIEW_ID = "geo-view"
LAYER_KEY = "chk"
COLORS = {"overlap": (255, 45, 85), "gap": (245, 166, 35), "lattice": (245, 166, 35),
          "missing": (245, 166, 35)}
COLUMNS = [{"name": "Problem", "id": "title"}, {"name": "≈ Volume (cm³)", "id": "volume"},
           {"name": "Thinnest (cm)", "id": "thin"}, {"name": "Lines", "id": "lines"},
           {"name": "A point in it (x, y, z)", "id": "where"}]
RESULTS = jobs.Store(4)


def section():
    """The Overlaps and gaps section of the Geometry tab."""
    return widgets.section(
        "Overlaps and gaps",
        html.Div("Straight lines through the geometry, followed the way particles go "
                 "(fills, lattices and transformations too). Each line is cut at every "
                 "surface of the cells around it, so a problem it crosses is found however "
                 "thin. More lines find smaller ones. What is found is drawn in the plotter "
                 "inside the see-through cells: overlaps red, gaps amber — its shape where "
                 "it is thick enough to show, and the pieces of line in it.",
                 className="hint"),
        html.Div([html.Span("Lines", className="muted"),
                  num("chk-lines", 2000, "lines", "90px", min=10, max=200000),
                  html.Button("Check", id="chk-go", className="primary"),
                  html.Button("Stop", id="chk-stop", style=HIDE),
                  html.Span(id="chk-status", className="muted status-line grow")],
                 className="row wrap"),
        html.Div(id="chk-summary"),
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


@callback(Output("chk-job", "data"), Output("chk-poll", "disabled"),
          Output("chk-status", "children"), Output("chk-stop", "style"),
          Input("chk-go", "n_clicks"), State("editor", "value"), State("chk-lines", "value"),
          State("chk-job", "data"), prevent_initial_call=True)
def go(_n, text, n, old):
    """Start the check of the deck as it is."""
    jobs.cancel(old)
    try:
        n = int(n or 2000)
    except (TypeError, ValueError):
        n = 2000
    jid = jobs.start("check", _work, text or "", max(10, n))
    return jid, False, "Tracing lines…", {}


@callback(Output("chk-status", "children", allow_duplicate=True),
          Input("chk-stop", "n_clicks"), State("chk-job", "data"), prevent_initial_call=True)
def stop(_n, jid):
    """Stop the check: what was found by then is shown."""
    jobs.cancel(jid)
    return "Stopping…"


def _fmt(v: float) -> str:
    return f"{v:.3g}" if v >= 1e-3 else f"{v:.2e}"


@callback(Output("chk-status", "children", allow_duplicate=True),
          Output("chk-result", "data"), Output("chk-poll", "disabled", allow_duplicate=True),
          Output("chk-stop", "style", allow_duplicate=True),
          Input("chk-poll", "n_intervals"), State("chk-job", "data"), State("editor", "value"),
          prevent_initial_call=True)
def poll(_n, jid, text):
    """The check's progress; its result when done (or stopped)."""
    j = jobs.get(jid)
    if j is None:
        return no_update, no_update, True, HIDE
    if j.status == "running" and not j._cancel.is_set():
        return (j.lines[-1] if j.lines else "Tracing lines…"), no_update, False, {}
    if j.status == "running":                    # stopping: wait for its last chunk
        return "Stopping…", no_update, False, {}
    if j.status != "done":
        return html.Span(f"✕ {j.error or 'stopped'}", className="err"), None, True, HIDE
    return "", {"key": j.result, "hash": _hash(text)}, True, HIDE


def _report(res):
    return RESULTS.get((res or {}).get("key"))


@callback(Output("chk-summary", "children"), Output("chk-table", "data"),
          Output("chk-table", "selected_rows"), Output("chk-table-box", "style"),
          Input("chk-result", "data"), Input("geo-edit", "data"), State("editor", "value"),
          prevent_initial_call=True)
def show(res, _edit, text):
    """What the check found, largest first (and whether the deck changed since)."""
    rep = _report(res)
    if rep is None:
        raise PreventUpdate
    stale = res.get("hash") != _hash(text)
    head = (f"{rep.lines:,} lines · {rep.pieces:,} pieces checked in {rep.seconds:.1f} s"
            + (f" ({rep.stopped}, of {rep.asked:,})" if rep.stopped else ""))
    out = [html.Div(head, className="muted")]
    if stale:
        out.append(html.Div("The deck has changed since: Check again.", className="warn"))
    if rep.skipped:
        ids = ", ".join(map(str, list(rep.skipped)[:6]))
        out.append(html.Div(f"⚠ Not checked: cells {ids} (their surfaces can't be read here)",
                            className="warn"))
    if not rep.problems:
        out.append(html.Div("✓ No overlaps or gaps where the lines went.", className="ok"))
        return out, [], [], HIDE
    rows = [{"title": p.title(), "volume": _fmt(p.volume), "thin": _fmt(p.thinnest),
             "lines": p.lines, "where": ", ".join(f"{v:.4g}" for v in p.where)}
            for p in rep.problems]
    n = len(rep.problems)
    out.append(html.Div(f"{n} problem{'s' if n != 1 else ''}: pick one to cut the view "
                        "through it.", className="warn"))
    return out, rows, ([] if stale else no_update), {}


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
