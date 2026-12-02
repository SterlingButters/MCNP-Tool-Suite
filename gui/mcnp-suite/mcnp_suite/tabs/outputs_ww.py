"""Outputs tab › Weight windows: FMESH results of the open run -> a ``.ww`` (wwinp) file.

Pick the run's mesh tallies (one per particle, same mesh; from MESHTAL or the runtape),
set the MAGIC options, Generate. The file is written next to the run, opened in the
plotter's Weight windows view and put in the Variance Reduction tab's file field, where
the deck is linked to it (WWP … SWITCHN = −1). The method and options: ``wwgen``.
"""
from __future__ import annotations

import os
import traceback

from dash import Input, Output, State, callback, html, no_update
from dash.exceptions import PreventUpdate

from ..runs import runfiles, wwgen
from ..ui import widgets
from ..ui.widgets import HIDE, num, row, segmented, table, text_input

SRC_COLUMNS = [{"name": "Tally", "id": "tally"}, {"name": "Particle", "id": "particle"},
               {"name": "Mesh", "id": "mesh"}, {"name": "Groups", "id": "groups"},
               {"name": "Scored", "id": "scored"}, {"name": "From", "id": "file"}]
STAT_COLUMNS = [{"name": "Particle", "id": "particle"}, {"name": "Group", "id": "group"},
                {"name": "Coverage", "id": "coverage"}, {"name": "Filled", "id": "filled"},
                {"name": "Lower bounds", "id": "range"}, {"name": "Decades", "id": "decades"},
                {"name": "Max neighbour ratio", "id": "ratio"},
                {"name": "At source", "id": "source"}]
_CACHE: dict = {}


def _tallies(path):
    """Parsed FMESH tallies of a file, cached on (path, mtime, size)."""
    st = os.stat(path)
    key = (path, st.st_mtime_ns, st.st_size)
    if key not in _CACHE:
        if len(_CACHE) > 8:
            _CACHE.clear()
        _CACHE[key] = wwgen.tallies_in(path)
    return _CACHE[key]


def section():
    """The Weight windows from FMESH section of the Outputs tab."""
    return widgets.section(
        "Weight windows from FMESH",
        html.Div("Turns this run's mesh-tally flux into mesh-based weight windows (MAGIC): "
                 "lower bounds ∝ flux, so particles split where it falls. One mesh per "
                 "particle, all on the same mesh.", className="muted"),
        table("wwg-src", SRC_COLUMNS, row_selectable="multi", selected_rows=[],
              page_action="none", style_table={"maxHeight": "220px", "overflowY": "auto"}),
        html.Div(id="wwg-src-note", className="muted status-line"),
        html.Div([
            row("Groups", segmented("wwg-groups", "total", [("total only", "total"),
                                                           ("every energy / time group", "all")])),
            row("Power", num("wwg-power", 0.7, min=0.05, max=2),
                "w ∝ φ^p — below 1 flattens the windows"),
            row("Max rel. error", num("wwg-err", 0.5, min=0.01, max=1),
                "voxels above it get no window"),
            row("Normalise at", segmented("wwg-norm", "source", [("source", "source"),
                                                                ("maximum flux", "max")])),
            row("", html.Span(id="wwg-src-point", className="muted")),
            row("Holes", segmented("wwg-holes", "analogue", [("analogue", "analogue"),
                                                            ("fill from neighbours", "fill"),
                                                            ("previous file", "previous")])),
            row("", text_input("wwg-prev", placeholder="the last iteration's .ww / wwout"),
                id="wwg-prev-row", style=HIDE),
            row("Neighbour ratio cap", num("wwg-ratio", None, min=1.5, placeholder="off"),
                "raise bounds more than R× below a neighbour"),
            row("Scale", num("wwg-scale", 1, min=1e-6),
                "multiplies every bound"),
        ], className="wwg-options"),
        html.Div([
            text_input("wwg-out", placeholder="output file (.ww)"),
            html.Button("Generate", id="wwg-go", className="primary"),
        ], className="row top-gap"),
        html.Div(id="wwg-msg", className="status-line"),
        table("wwg-stats", STAT_COLUMNS, page_action="none"),
        html.Ul(id="wwg-warn", className="warn-list"),
        html.Button("Link it in Variance Reduction →", id="wwg-to-vr", style=HIDE),
        id="wwg-section")


def _rows(run):
    """FMESH rows of a run: MESHTAL first, then the runtape."""
    rows, notes = [], []
    files = (run or {}).get("files", {})
    for role in ("meshtal", "runtape"):
        p = files.get(role)
        if not p:
            continue
        try:
            for mt in _tallies(p).values():
                r = wwgen.describe(mt)
                r["file"] = os.path.basename(p)
                r["key"] = f"{p}|{mt.id}"
                r["id"] = r["key"]
                rows.append(r)
        except (ValueError, OSError, KeyError) as e:
            notes.append(f"{os.path.basename(p)}: {e}")
    return rows, notes


def _default_out(run):
    files = (run or {}).get("files", {})
    stem = (os.path.splitext(os.path.basename(files["input"]))[0] if files.get("input")
            else (run or {}).get("name") or "wwinp").rstrip(".")
    return os.path.join((run or {}).get("folder") or ".", f"{stem}.ww")


def _deck_text(run, editor):
    files = (run or {}).get("files", {})
    if files.get("input"):
        try:
            with open(files["input"], "r", errors="replace") as fh:
                return fh.read(), os.path.basename(files["input"])
        except OSError:
            pass
    return editor or "", "the editor's deck"


@callback(Output("wwg-src", "data"), Output("wwg-src", "selected_rows"),
          Output("wwg-src-note", "children"), Output("wwg-out", "value"),
          Output("wwg-src-point", "children"),
          Input("out-run", "value"), State("out-runs", "data"), State("editor", "value"),
          prevent_initial_call=True)
def sources(value, runs_data, editor):
    """The run's FMESH tallies to make windows from."""
    run = runfiles.pick(runs_data, value)
    if run is None:
        raise PreventUpdate
    rows, notes = _rows(run)
    if not rows:
        notes.insert(0, "This run has no FMESH results (a MESHTAL file, or a runtape with "
                        "out=xdmf meshes).")
    seen, sel = set(), []
    for i, r in enumerate(rows):                    # first mesh of each particle
        if r["particle"] not in seen and (not sel or r["mesh"] == rows[sel[0]]["mesh"]):
            seen.add(r["particle"])
            sel.append(i)
    text, where = _deck_text(run, editor)
    pt = wwgen.source_point(text)
    point = (f"source point ({pt[0]:g}, {pt[1]:g}, {pt[2]:g}) from SDEF in {where}" if pt
             else f"no fixed SDEF POS in {where}: normalised at the maximum")
    return rows, sel, " · ".join(notes), _default_out(run), point


@callback(Output("wwg-prev-row", "style"), Input("wwg-holes", "value"), prevent_initial_call=True)
def prev_row(holes):
    """The previous file's row, for holes filled from it."""
    return {"display": "grid"} if holes == "previous" else HIDE


@callback(Output("wwg-msg", "children"), Output("wwg-stats", "data"),
          Output("wwg-warn", "children"), Output("wwg-to-vr", "style"),
          Output("ww-path", "value"),
          Output("vw-request", "data", allow_duplicate=True),
          Output("stage-view", "data", allow_duplicate=True),
          Input("wwg-go", "n_clicks"),
          State("wwg-src", "data"), State("wwg-src", "selected_rows"),
          State("wwg-groups", "value"), State("wwg-power", "value"),
          State("wwg-err", "value"), State("wwg-norm", "value"),
          State("wwg-holes", "value"), State("wwg-prev", "value"),
          State("wwg-ratio", "value"), State("wwg-scale", "value"),
          State("wwg-out", "value"), State("out-run", "value"),
          State("out-runs", "data"), State("editor", "value"),
          State("ww-overlay", "value"), prevent_initial_call=True)
def generate(_n, rows, sel, groups, power, err, norm, holes, prev, ratio, scale, out,
             value, runs_data, editor, overlay):
    """Make the weight windows and write them."""
    fail = lambda m: (html.Span(f"✕ {m}", className="err"), [], [], HIDE, no_update,
                      no_update, no_update)
    picked = [rows[i] for i in (sel or []) if i < len(rows or [])]
    if not picked:
        return fail("tick at least one FMESH tally")
    if not (out or "").strip():
        return fail("give the output file")
    run = runfiles.pick(runs_data, value)
    text, _ = _deck_text(run, editor)
    try:
        tallies = []
        for r in picked:
            path, tid = r["key"].rsplit("|", 1)
            tallies.append(_tallies(path)[int(tid)])
        s = wwgen.Settings(
            power=float(power if power is not None else 0.7),
            max_error=float(err if err is not None else 0.5), groups=groups,
            normalize=norm, source=wwgen.source_point(text), holes=holes,
            previous=(prev or "").strip() or None,
            max_ratio=float(ratio) if ratio not in (None, "") else None,
            scale=float(scale if scale not in (None, "") else 1.0))
        mesh, rep = wwgen.generate(tallies, s, probid=(run or {}).get("title", "")[:19],
                                   deck_text=text)
        path = wwgen.write(mesh, out.strip())
    except (ValueError, OSError, KeyError) as e:
        return fail(e)
    except Exception as e:                       # noqa: BLE001 - shown, logged
        traceback.print_exc()
        return fail(f"{type(e).__name__}: {e}")
    parts = " + ".join(f"FMESH{t.id}" for t in tallies)
    msg = html.Span([f"Wrote {os.path.basename(path)} from {parts} · ",
                     html.Span(os.path.dirname(path), className="mono muted")])
    warns = [html.Li(w, className="warn") for w in rep.warnings]
    warns += [html.Li(n, className="muted") for n in rep.notes[:12]]
    req = None
    try:
        from mcnpviz import app as mv
        req = {"path": path, "deck": mv.deck_token(editor) if (overlay and editor) else None}
    except Exception:                            # noqa: BLE001
        pass
    return (msg, rep.rows(), warns, {"display": "inline-block"}, path,
            req if req else no_update, "ww" if req else no_update)


@callback(Output("panel-tabs", "data", allow_duplicate=True),
          Input("wwg-to-vr", "n_clicks"), prevent_initial_call=True)
def to_vr(n):
    """Open Variance Reduction (the file is in its path)."""
    if not n:
        raise PreventUpdate
    return "VR"
