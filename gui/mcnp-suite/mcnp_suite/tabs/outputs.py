"""The Outputs view: one MCNP run — its tallies (MCTAL) and its 3-D results (FMESH from
the runtape, EEOUT, PTRAC; drawn by mcnpviz) with the problem's geometry.

* Run bar: a folder, or any file of a run (input, OUTP, MCTAL, runtape .h5, EEOUT,
  PTRAC); ``runs.find_runs`` finds the rest.  Several runs in one folder: pick one.
* Tallies: every MCTAL tally; plot one along any axis with more than one bin (energy,
  time, cosine, cells / surfaces, user, segment, multiplier, ...), the other axes at a
  chosen bin (default: MCNP's TFC bin), several cells / surfaces as series; per bin, per
  unit (per MeV, per shake) or per lethargy; perturbations; TFC convergence; KCODE keff;
  per second at a reactor's power (``outputs_reactor``: the ``out-scale`` store).
* 3-D: mcnpviz's viewer (cut plane, error threshold, time player, legend, axes) on the
  run's runtape / EEOUT / PTRAC, with the geometry from the run's input deck, the input
  listing in OUTP, the Inputs editor, or another deck file.
"""
from __future__ import annotations

import os
import traceback

import dash
import numpy as np
from dash import ALL, Input, Output, State, callback, dash_table, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..ui import help as H
from .. import jobs, library, siblings
from ..runs import convergence, mctal, reactor, runfiles
from ..tallies import rebin
from ..ui import plots
from ..ui.widgets import GRAPH_CONFIG, HIDE, SHOW, TABLE_STYLE, section, table
from . import outputs_reactor, outputs_ww

TAB = "Outputs"

VP = "ov"                                  # mcnpviz id prefix inside the suite
NORMS = [{"label": "per bin", "value": "bin"}, {"label": "per unit", "value": "width"},
         {"label": "per lethargy", "value": "lethargy"}]
GEO_LABELS = {"editor": "deck in the Inputs editor", "file": "another deck file…",
              "none": "no geometry"}
MAX_SERIES = 8


try:
    from mcnpviz import app as mv
except Exception:                                        # noqa: BLE001 - noted where it's shown
    mv = None


# =============================================================================== layout
def panel():
    """The Outputs tab: open a run, its tallies (MCTAL), convergence, KCODE, the reactor
    section (``outputs_reactor``: power, buckling) and weight windows from its FMESH
    (``outputs_ww``). The run's 3-D results are drawn in the plotter
    (``stage``)."""
    run_bar = html.Div([
        dcc.Input(id="out-path", type="text", debounce=True, list="out-recent",
                  className="mono out-path", autoComplete="off", spellCheck=False,
                  placeholder="A run's folder, or any of its files: input, OUTP, MCTAL, "
                              "runtape .h5, EEOUT, PTRAC"),
        html.Datalist(id="out-recent"),
        html.Button("Open", id="out-open", className="primary"),
        html.Div(dcc.Dropdown(id="out-run", options=[], clearable=False, searchable=False),
                 id="out-run-wrap", className="out-run", style=HIDE),
    ], className="outputs-head")
    tallies = html.Div([
        html.Div([
            section("Tallies", table(
                "out-tallies", row_selectable="single", selected_rows=[],
                columns=[{"name": "Tally", "id": "tally"}, {"name": "Kind", "id": "kind"},
                         {"name": "Bins", "id": "bins"}, {"name": "Value", "id": "value"},
                         {"name": "Rel. err", "id": "err"}],
                tooltip_delay=300, tooltip_duration=None),
                info=H.SECTIONS["out-tallies-section"]),
            html.Div(id="out-mctal-info", className="muted hint"),
        ], className="outputs-list"),
        html.Div([
            section("Tally", html.Div(id="out-tally-head", className="tally-head"),
                    html.Div([
                        html.Div([html.Span("Along", className="label"),
                                  dcc.Dropdown(id="out-axis", options=[], clearable=False,
                                               searchable=False, className="out-axis")],
                                 className="field-inline"),
                        dcc.RadioItems(id="out-norm", options=NORMS, value="bin",
                                       className="segmented", inline=True),
                        dcc.RadioItems(id="out-ylog", options=["log", "linear"], value="log",
                                       className="segmented", inline=True),
                        html.Div([html.Span("Rebin", className="label"),
                                  dcc.Dropdown(id="out-rebin", options=[], value=None,
                                               placeholder="as tallied", clearable=True,
                                               searchable=True, className="out-rebin")],
                                 id="out-rebin-wrap", className="field-inline", style=HIDE,
                                 title="Show the tally on a binning from the Modifiers tab's "
                                       "binning library (merging and / or splitting bins)"),
                        html.Div([html.Span("Perturbation", className="label"),
                                  dcc.Dropdown(id="out-pert", value=0, clearable=False,
                                               searchable=False,
                                               options=[{"label": "unperturbed", "value": 0}])],
                                 id="out-pert-wrap", className="field-inline", style=HIDE),
                    ], className="row out-controls"),
                    html.Div(id="out-bins", className="out-bins"),
                    dcc.Graph(id="out-graph", config=GRAPH_CONFIG, style=HIDE),
                    html.Div([html.Div([html.Div(id="out-rebin-note", className="muted"),
                                        html.Div(id="out-rebin-warn", className="warn")],
                                       className="grow"),
                              html.Button("Add as a tally", id="out-rebin-add",
                                          title="A copy of this tally on this binning, added "
                                                "to the editor's deck: the next run scores it "
                                                "with exact errors")],
                             id="out-rebin-row", className="row out-rebin-row", style=HIDE),
                    html.Details([html.Summary("Values"),
                                  dash_table.DataTable(id="out-values", data=[], columns=[],
                                                       page_size=40, **TABLE_STYLE)],
                                 id="out-values-box", style=HIDE, className="out-values"),
                    id="out-tally-section"),
            section("Convergence",
                    html.Div(id="out-tfc-summary", className="muted"),
                    html.Div(table("out-checks", CHECK_COLUMNS, fit=True, compact=True,
                                   data=[], tooltip_data=[], tooltip_delay=300,
                                   tooltip_duration=None,
                                   style_data_conditional=CHECK_STYLES),
                             id="out-checks-box", style=HIDE),
                    dcc.Graph(id="out-tfc", config=GRAPH_CONFIG, style=HIDE),
                    id="out-tfc-section"),
            section("KCODE", dcc.Graph(id="out-kcode", config=GRAPH_CONFIG),
                    html.Div(id="out-kcode-summary", className="muted"),
                    id="out-kcode-section", style=HIDE),
        ], className="outputs-detail"),
    ], id="out-pane-Tallies", className="outputs-body")
    return html.Div([
        run_bar,
        html.Div(id="out-summary", className="run-summary"),
        tallies,
        outputs_reactor.section(),
        outputs_ww.section(),
        dcc.Store(id="out-runs"), dcc.Store(id="out-mctal"), dcc.Store(id="out-to-editor"),
        dcc.Store(id="out-recent-list", storage_type="local"),
    ], id=f"panel-{TAB}", className="panel outputs")


def stage():
    """The plotter's Results view: the run's FMESH / EEOUT / PTRAC in mcnpviz, with the
    geometry it is drawn against."""
    three_d = (mv.layout(VP, file_bar=False) if mv is not None else
               html.Div(siblings.missing().get("view") or "mcnpviz is not available",
                        className="placeholder muted"))
    return html.Div([
        html.Div([
            html.Div([html.Span("Results", className="label"),
                      dcc.Dropdown(id="out-3d-results", options=[], clearable=False,
                                   searchable=False, className="out-wide")],
                     className="field-inline"),
            html.Div([html.Span("Geometry", className="label"),
                      dcc.Dropdown(id="out-3d-geo", options=[], clearable=False,
                                   searchable=False, className="out-wide")],
                     className="field-inline"),
            dcc.Input(id="out-3d-file", type="text", debounce=True, className="mono out-path",
                      placeholder="path of an input deck (CSG) or a UM .h5", style=HIDE),
            html.Button("Open deck in editor", id="out-3d-to-editor", disabled=True),
        ], className="row out-3d-bar"),
        html.Div([html.Span(id="out-3d-note"), html.Span(id="out-3d-vstatus")],
                 className="muted out-3d-note"),
        html.Div(three_d, className="out-3d-stage"),
    ], id="stage-results", className="stage-view out-3d", style=HIDE)


CHECK_COLUMNS = [{"name": "Check", "id": "label"}, {"name": "Wanted", "id": "desired"},
                 {"name": "Seen", "id": "observed"}, {"name": "", "id": "mark"}]
CHECK_STYLES = [
    {"if": {"filter_query": '{mark} = "✓"', "column_id": "mark"}, "color": "var(--success)"},
    {"if": {"filter_query": '{mark} = "✕"'}, "color": "var(--error)"},
    {"if": {"column_id": "mark"}, "width": "36px", "textAlign": "center"}]


# =============================================================================== helpers
def _run_dict(r: runfiles.Run) -> dict:
    return {"folder": r.folder, "name": r.name, "files": r.files, "title": r.title,
            "notes": list(r.notes), "label": r.label}


def _run(d: dict) -> runfiles.Run:
    return runfiles.Run(d["folder"], d["name"], dict(d["files"]), d.get("title", ""),
                        list(d.get("notes", [])))


def _mctal(key):
    return jobs.STORE.get(key) if key else None


def _tally(sel_rows, data, key):
    """The selected tally, from the selected row index + the table data (the row-id
    selection prop is not updated when a callback sets the selection)."""
    m = _mctal(key)
    if m is None or not sel_rows or not data or sel_rows[0] >= len(data):
        return None
    return m.tallies.get(data[sel_rows[0]]["id"])


def _series_label(t, fb, flabels) -> str:
    if fb is None:
        return t.name
    return f"{'cell / surface' if t.id % 10 in (1, 2, 4, 6, 7, 8) else 'bin'} {flabels[fb]}"


def _binning_options(axis):
    """The binning library's structures for this axis."""
    name = rebin.AXIS_NAME.get(axis)
    return [{"label": k, "value": k} for k, b in library.binnings().items()
            if b.get("axis") == name]


def _rebin_rows(r: rebin.Remap):
    what = {"same": "as tallied", "merged": "merged", "split": "split",
            "mixed": "merged + split", "outside": "outside the tally"}
    return [{"bin": f"{mctal.fmt(a)} – {mctal.fmt(b)}", "value": _fmt(v),
             "err": f"{e:.4f}" if np.isfinite(e) else "—", "how": what[k]}
            for a, b, v, e, k in zip(r.lo, r.up, r.value, r.rel, r.kind)]


def _fmt(v: float) -> str:
    return f"{v:.5e}" if np.isfinite(v) else "—"


def _summary(d: dict):
    r = _run(d)
    chips = [html.Span([html.B(role), f" {name}" + (f" · {det}" if det else "")],
                       className="chip") for role, name, det in runfiles.describe(r)]
    title = html.Span(r.title or "(no title)", className="run-title")
    notes = [html.Div(f"⚠ {n}", className="warn") for n in r.notes]
    return [html.Div([title, html.Span(r.folder, className="muted mono")], className="run-line"),
            html.Div(chips, className="chips")] + notes


def _tally_rows(m: mctal.Mctal, factor: float = 1.0):
    """The tally list's rows (values × ``factor`` where they scale: per second)."""
    rows, tips = [], []
    for tid in m.tally_ids or sorted(m.tallies):
        t = m.tallies.get(tid)
        if t is None:
            continue
        v, e = t.value()
        v = v * (factor if reactor.scalable(tid) else 1.0)
        rows.append({"id": tid, "tally": t.name, "kind": t.kind, "bins": t.summary(),
                     "value": _fmt(v), "err": f"{e:.4f}"})
        tips.append({"tally": {"value": "\n".join(t.comment) or t.name, "type": "text"}})
    return rows, tips


def _default_axis(t: mctal.Tally) -> str:
    var = t.varying()
    for k in ("e", "t", "c", "f", "u", "s", "m", "d"):
        if k in var:
            return k
    return "f"


def _axis_options(t: mctal.Tally):
    var = t.varying() or ["f"]
    return [{"label": f"{t.axes[k].name} ({t.axes[k].n_regular})", "value": k} for k in var]


# =============================================================================== callbacks


# ------------------------------------------------------------------ open a run
@callback(Output("out-runs", "data"), Output("out-run", "options"),
          Output("out-run", "value"), Output("out-run-wrap", "style"),
          Output("out-summary", "children", allow_duplicate=True),
          Output("out-recent-list", "data"),
          Input("out-open", "n_clicks"), Input("out-path", "n_submit"),
          State("out-path", "value"), State("out-recent-list", "data"),
          prevent_initial_call=True)
def open_run(_, __, path, recent):
    """Find the runs at a path (a folder, or any of a run's files)."""
    if not (path or "").strip():
        return no_update, no_update, no_update, no_update, \
            html.Div("Give a folder or a file of an MCNP run.", className="warn"), no_update
    try:
        found = runfiles.find_runs(path)
    except (FileNotFoundError, ValueError, OSError) as e:
        return None, [], None, HIDE, html.Div(f"✕ {e}", className="err"), no_update
    if not found:
        return None, [], None, HIDE, html.Div("✕ no MCNP files there", className="err"), \
            no_update
    data = []
    for i, r in enumerate(found):
        d = _run_dict(r)
        d["key"] = f"{i}:{r.name}"
        data.append(d)
    opts = [{"label": f"{d['label']} — {d['title'] or 'untitled'}", "value": d["key"]}
            for d in data]
    recent = [p for p in (recent or []) if p != path.strip()]
    recent = [path.strip()] + recent[:9]
    return data, opts, data[0]["key"], (SHOW if len(data) > 1 else HIDE), no_update, recent


@callback(Output("out-recent", "children"), Input("out-recent-list", "data"))
def recent_list(recent):
    """Recently opened paths, offered as the path is typed."""
    return [html.Option(value=p) for p in (recent or [])]


# ------------------------------------------------------------------ pick a run
@callback(Output("out-summary", "children"), Output("out-mctal", "data"),
          Output("out-tallies", "data"), Output("out-tallies", "tooltip_data"),
          Output("out-tallies", "selected_rows"), Output("out-mctal-info", "children"),
          Output("out-kcode-section", "style"), Output("out-kcode", "figure"),
          Output("out-kcode-summary", "children"),
          Output("out-3d-results", "options"), Output("out-3d-results", "value"),
          Output("out-3d-geo", "options"), Output("out-3d-geo", "value"),
          Output("stage-view", "data", allow_duplicate=True),
          Input("out-run", "value"), State("out-runs", "data"),
          prevent_initial_call=True)
def pick_run(value, runs_data):
    """The picked run: its summary and its MCTAL's tallies."""
    d = runfiles.pick(runs_data, value)
    if d is None:
        raise PreventUpdate
    r = _run(d)
    summary = _summary(d)
    key, rows, tips, info = None, [], [], ""
    kstyle, kfig, ksum = HIDE, no_update, ""
    if r.files.get("mctal"):
        try:
            m = mctal.read(r.files["mctal"])
            key = jobs.STORE.put(m)
            rows, tips = _tally_rows(m)
            info = (f"{m.code} {m.version} · dump {m.dump} · nps {m.nps:,} · "
                    f"{len(m.tallies)} tall{'y' if len(m.tallies) == 1 else 'ies'}"
                    + (f" · {m.npert} perturbation(s)" if m.npert else ""))
            if m.warnings:
                info += " · ⚠ " + "; ".join(m.warnings)
            if m.kcode is not None and m.kcode.data.size:
                k = m.kcode
                cols = [(n, k.column(n)) for n in ("keff (collision)", "keff (absorption)",
                                                    "keff (track length)")]
                kfig = plots.kcode_figure(cols, k.settle, revision=key)
                fin = k.final()
                kk = fin.get("avg keff (col/abs/trk-len)")
                ks = fin.get("avg keff (col/abs/trk-len) std")
                ksum = (f"keff {kk:.5f} ± {ks:.5f} (col/abs/trk-len average) · "
                        f"{k.cycles} cycles, {k.settle} inactive" if kk is not None else "")
                kstyle = SHOW
        except (ValueError, OSError) as e:
            traceback.print_exc()
            info = f"✕ MCTAL: {e}"
    else:
        info = "This run has no MCTAL file (tallies come from MCTAL; PRDMP's 3rd entry "\
               "turns it on)."
    res = [{"label": lab, "value": p} for p, lab in r.results()]
    res.append({"label": "geometry only", "value": ""})
    geo = [{"label": lab, "value": s} for s, lab in r.geometry_sources()]
    geo += [{"label": GEO_LABELS[s], "value": s} for s in ("editor", "file", "none")]
    tab = "results" if res[:-1] else no_update   # 3-D results: show them in the plotter
    return (summary, key, rows, tips, [0] if rows else [], info, kstyle, kfig, ksum,
            res, res[0]["value"], geo, geo[0]["value"], tab)


# ------------------------------------------------------------------ one tally
@callback(Output("out-axis", "options"), Output("out-axis", "value"),
          Output("out-pert", "options"), Output("out-pert", "value"),
          Output("out-pert-wrap", "style"), Output("out-tally-head", "children"),
          Input("out-tallies", "selected_rows"), State("out-tallies", "data"),
          State("out-mctal", "data"), prevent_initial_call=True)
def pick_tally(sel, data, key):
    """The picked tally's axes and perturbations."""
    t = _tally(sel, data, key)
    if t is None:
        return [], None, [], 0, HIDE, ""
    perts = [{"label": "unperturbed" if p == 0 else f"pert {p}", "value": p}
             for p in t.perturbations]
    head = [html.B(t.name), f" · {t.kind}"] + \
        ([html.Div(" / ".join(t.comment), className="muted")] if t.comment else [])
    return (_axis_options(t), _default_axis(t), perts, 0,
            {"display": "flex"} if len(perts) > 1 else HIDE, head)


@callback(Output("out-bins", "children"), Output("out-norm", "options"),
          Output("out-norm", "value"), Output("out-rebin-wrap", "style"),
          Output("out-rebin", "value"), Output("out-rebin", "options"),
          Input("out-axis", "value"), State("out-tallies", "selected_rows"),
          State("out-tallies", "data"), State("out-mctal", "data"),
          State("out-norm", "value"), prevent_initial_call=True)
def bin_pickers(axis, sel, data, key, norm):
    """The other axes' bin pickers, the normalisations and binnings that fit the axis."""
    t = _tally(sel, data, key)
    if t is None or axis is None:
        return [], NORMS, "bin", HIDE, None, []
    can = axis in rebin.AXIS_CARD and t.axes[axis].listed.size and t.axes[axis].n_regular > 1
    rb = {"display": "flex"} if can else HIDE
    tfc = t.tfc_bins()
    kids = []
    for k in mctal.AXES:
        a = t.axes[k]
        if k == axis or a.n < 2:
            continue
        labels = a.labels()
        opts = [{"label": lab, "value": i} for i, lab in enumerate(labels)]
        multi = k == "f"
        val = [tfc[k]] if multi else tfc[k]
        kids.append(html.Div([
            html.Span(a.name + (" (series)" if multi else ""), className="label"),
            dcc.Dropdown(id={"type": "out-bin", "axis": k}, options=opts, value=val,
                         multi=multi, clearable=False, searchable=len(opts) > 12)],
            className="field-inline"))
    unit = {"e": "per MeV", "t": "per shake", "c": "per unit cosine"}.get(axis)
    opts = [{"label": "per bin", "value": "bin"}]
    if unit:
        opts.append({"label": unit, "value": "width"})
    if axis == "e":
        opts.append({"label": "per lethargy", "value": "lethargy"})
    if norm not in [o["value"] for o in opts]:
        norm = "bin"
    return kids, opts, norm, rb, None, _binning_options(axis) if can else []


@callback(Output("out-tallies", "data", allow_duplicate=True),
          Input("out-scale", "data"), State("out-mctal", "data"), prevent_initial_call=True)
def scaled_list(scale, key):
    """The tally list per second, or per source particle again."""
    m = _mctal(key)
    if m is None:
        raise PreventUpdate
    return _tally_rows(m, scale["factor"] if scale else 1.0)[0]


@callback(Output("out-graph", "figure"), Output("out-graph", "style"),
          Output("out-values", "data"), Output("out-values", "columns"),
          Output("out-values-box", "style"),
          Output("out-rebin-note", "children"), Output("out-rebin-warn", "children"),
          Output("out-rebin-row", "style"),
          Input("out-axis", "value"), Input("out-norm", "value"),
          Input("out-ylog", "value"), Input("out-pert", "value"),
          Input({"type": "out-bin", "axis": ALL}, "value"),
          Input("out-rebin", "value"), Input("out-scale", "data"),
          State({"type": "out-bin", "axis": ALL}, "id"),
          State("out-tallies", "selected_rows"), State("out-tallies", "data"),
          State("out-mctal", "data"), prevent_initial_call=True)
def plot_tally(axis, norm, ylog, pert, bin_values, spec, scale, bin_ids, sel, data, key):
    """The tally along the picked axis: plot, values; rebinned when asked; per second
    when the Reactor section says so (``out-scale``)."""
    t = _tally(sel, data, key)
    if t is None or axis is None or axis not in t.axes:
        return no_update, HIDE, [], [], HIDE, "", "", HIDE
    k = scale["factor"] if scale and reactor.scalable(t.id) else 1.0
    pert = pert if pert in t.perturbations else 0
    at = {i["axis"]: v for i, v in zip(bin_ids or [], bin_values or [])}
    f_bins = at.pop("f", None)
    if axis == "f":
        f_bins = [None]
    elif not f_bins:
        f_bins = [t.tfc_bins(pert)["f"]]
    flabels = t.axes["f"].labels()
    series, rows, ghosts = [], [], []
    ax = t.axes[axis]
    target, note, warn, rb_style = None, "", "", HIDE
    if spec and axis in rebin.AXIS_CARD and ax.listed.size:
        target = library.binnings().get(spec)
        if target is None:
            note, rb_style = html.Span(f"✕ no binning “{spec}”", className="err"), \
                {"display": "flex"}
    for fb in list(f_bins)[:MAX_SERIES]:
        where = dict(at)
        if fb is not None:
            where["f"] = fb
        v, e = t.line(axis, at=where, pert=pert)
        v = v * k
        if target is not None:
            r = rebin.remap(v, e, *ax.bounds(), axis, target["bounds"])
            if not rows:
                note, changed = rebin.describe(r, v.size)
                warn = rebin.WARNING if changed else ""
                rb_style = {"display": "flex"}
                rows = _rebin_rows(r)
            fv, _ = mctal.normalise(t, axis, v, e, norm or "bin")
            ghosts.append((ax.bounds(), fv))
            cv = rebin.per_unit(r.value, r.lo, r.up, norm or "bin", axis)
            series.append((_series_label(t, fb, flabels), (r.lo, r.up), cv, r.rel))
            continue
        v, e = mctal.normalise(t, axis, v, e, norm or "bin")
        label = _series_label(t, fb, flabels)
        if axis in ("e", "t", "c") and ax.listed.size:
            series.append((label, ax.bounds(), v, e))
        else:
            series.append((label, ax.labels()[:ax.n_regular], v, e))
        if not rows:
            labs = ax.labels()[:ax.n_regular]
            rows = [{"bin": lab, "value": _fmt(x), "err": f"{y:.4f}"}
                    for lab, x, y in zip(labs, v, e)]
            if ax.has_total:
                tv, te = t.line(axis, at=where, pert=pert, with_total=True)
                rows.append({"bin": "total", "value": _fmt(tv[-1] * k),
                             "err": f"{te[-1]:.4f}"})
    if len(f_bins) > MAX_SERIES:
        series = series[:MAX_SERIES]
    ytitle = {"bin": "tally / bin", "width": {"e": "tally / MeV", "t": "tally / shake",
                                              "c": "tally / unit cosine"}.get(axis, "tally"),
              "lethargy": "tally / unit lethargy"}.get(norm or "bin", "tally")
    if k != 1.0:
        ytitle += f" · {scale['unit']}"
    fig = plots.tally_figure(series, axis, ytitle, log_y=ylog != "linear",
                             revision=f"{key}:{t.id}:{axis}", ghosts=ghosts)
    cols = [{"name": ax.name.capitalize(), "id": "bin"}, {"name": "Value", "id": "value"},
            {"name": "Rel. err", "id": "err"}]
    if target is not None:
        cols.append({"name": "Bin", "id": "how"})
    return fig, SHOW, rows, cols, SHOW, note, warn, rb_style


@callback(Output("out-tfc", "figure"), Output("out-tfc", "style"),
          Output("out-tfc-summary", "children"), Output("out-checks", "data"),
          Output("out-checks", "tooltip_data"), Output("out-checks-box", "style"),
          Input("out-tallies", "selected_rows"), Input("out-pert", "value"),
          State("out-tallies", "data"), State("out-mctal", "data"),
          State("out-run", "value"), State("out-runs", "data"), prevent_initial_call=True)
def show_convergence(sel, pert, data, key, run, runs):
    """The picked tally's fluctuation chart and MCNP's ten statistical checks: from the
    run's OUTP when it has the tally's chart (MCNP's own verdicts), else from MCTAL's
    chart, the checks it allows worked out here."""
    t = _tally(sel, data, key)
    if t is None:
        return no_update, HIDE, "", [], [], HIDE
    pert = pert if pert in t.perturbations else 0
    chart, verdicts, src = None, None, "MCTAL"
    d = runfiles.pick(runs, run) if runs else None
    outp = d and d.get("files", {}).get("outp")
    if outp and not pert:
        try:
            chart, verdicts = convergence.read_outp(outp).get(t.id, (None, None))
        except Exception:                               # noqa: BLE001 - an odd OUTP
            chart, verdicts = None, None
        src = "OUTP" if chart is not None or verdicts else src
    if chart is None:
        chart = convergence.chart_from_mctal(t.tfc(pert))
    if chart is None:
        return no_update, HIDE, "No fluctuation chart for this tally in the run's files.", \
            [], [], HIDE
    point = t.id % 10 == 5
    cs = verdicts or convergence.checks(chart, point=point)
    b = t.tfc_bins(pert)
    where = ", ".join(f"{k} {t.axes[k].labels()[b[k]]}" for k in mctal.AXES
                      if t.axes[k].n > 1)
    summary = (f"TFC bin ({where or 'the only bin'}): {chart.mean[-1]:.5e} ± "
               f"{chart.error[-1]:.4f} at {int(chart.nps[-1]):,} histories · FOM "
               f"{chart.fom[-1]:.3g} · {convergence.verdict(cs)} "
               + ("(MCNP's verdicts, from OUTP)" if verdicts else
                  f"(worked out from the {chart.source} chart; MCNP's own verdicts are "
                  "in its OUTP)"))
    rows = [{"label": c.label, "desired": c.desired, "observed": c.observed or "—",
             "mark": {True: "✓", False: "✕", None: "–"}[c.passed]} for c in cs]
    tips = [{"label": {"value": c.how or "", "type": "text"}} for c in cs]
    fig = plots.convergence_figure(chart.nps, chart.mean, chart.error, chart.fom,
                                   chart.vov, revision=f"{key}:{t.id}")
    return fig, SHOW, summary, rows, tips, SHOW


@callback(Output("out-rebin", "options", allow_duplicate=True),
          Input("panel-tabs", "data"), State("out-axis", "value"),
          State("out-tallies", "selected_rows"), State("out-tallies", "data"),
          State("out-mctal", "data"), prevent_initial_call=True)
def binning_list(active, axis, sel, data, key):
    """The binnings the tally can be put onto."""
    t = _tally(sel, data, key)
    if active != "Outputs" or t is None or axis not in rebin.AXIS_CARD:
        raise PreventUpdate
    return _binning_options(axis)


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("out-rebin-note", "children", allow_duplicate=True),
          Input("out-rebin-add", "n_clicks"), State("out-rebin", "value"),
          State("out-axis", "value"), State("out-tallies", "selected_rows"),
          State("out-tallies", "data"), State("out-mctal", "data"),
          State("editor", "value"), prevent_initial_call=True)
def rebin_to_deck(_, spec, axis, sel, data, key, text):
    """Add the tally on the picked binning to the deck."""
    t = _tally(sel, data, key)
    if t is None or not spec or axis not in rebin.AXIS_CARD:
        raise PreventUpdate
    target = library.binnings().get(spec)
    try:
        if target is None:
            raise ValueError(f"no binning “{spec}”")
        new, n = rebin.copy_tally(text or "", t.id, axis, library.bin_tokens(target))
    except ValueError as err:
        return no_update, html.Span(f"✕ {err}", className="err")
    msg = f"F{n} added to the deck: F{t.id} on “{spec}” (exact errors next run)"
    return {"text": new, "message": msg}, msg


# ------------------------------------------------------------------ 3-D
@callback(Output("out-3d-file", "style"), Output("out-3d-to-editor", "disabled"),
          Input("out-3d-geo", "value"), prevent_initial_call=True)
def geo_choice(src):
    """Which geometry the 3-D results are drawn against."""
    return ({"display": "block"} if src == "file" else HIDE,
            src not in ("input", "outp"))


@callback(Output(f"{VP}-request", "data"), Output("out-3d-note", "children"),
          Input("stage-view", "data"), Input("out-3d-results", "value"),
          Input("out-3d-geo", "value"), Input("out-3d-file", "value"),
          Input("out-scale", "data"),
          State("out-run", "value"), State("out-runs", "data"),
          State("editor", "value"), State(f"{VP}-request", "data"),
          prevent_initial_call=True)
def open_3d(tab, results, src, other, scale, run_value, runs_data, editor_text, current):
    """Open the run's 3-D results in the plotter."""
    if tab != "results" or mv is None:
        raise PreventUpdate
    d = runfiles.pick(runs_data, run_value)
    if d is None:
        raise PreventUpdate
    r = _run(d)
    deck, note = None, ""
    try:
        if src in ("input", "outp"):
            text, origin = r.geometry(src)
            if text:
                deck = r.files["input"] if src == "input" else mv.deck_token(text)
                note = f"Geometry: {origin}"
            else:
                note = f"⚠ {origin or 'no geometry there'}"
        elif src == "editor":
            if (editor_text or "").strip():
                deck = mv.deck_token(editor_text)
                t = runfiles.deck_title(editor_text)
                note = "Geometry: the deck in the Inputs editor" + (
                    f" · ⚠ its title ({t!r}) is not the run's ({r.title!r})"
                    if r.title and not runfiles.same_title(t, r.title) else "")
            else:
                note = "⚠ the editor is empty"
        elif src == "file":
            p = os.path.expanduser((other or "").strip())
            if p and os.path.isfile(p):
                deck, note = p, f"Geometry: {os.path.basename(p)}"
            elif p:
                note = f"⚠ no such file: {p}"
            else:
                note = "Give the path of a deck (or a UM .h5)."
    except (OSError, ValueError) as e:
        note = f"✕ {e}"
    req = {"path": results or None, "deck": deck,
           "scale": scale or {"factor": 1.0, "unit": ""}}
    if not req["path"] and not req["deck"]:
        return no_update, note or "Nothing to draw: no results file and no geometry."
    if current and all(current.get(k) == req[k] for k in ("path", "deck", "scale")):
        return no_update, note
    return req, note


@callback(Output("out-3d-vstatus", "children"), Input(f"{VP}-status", "children"),
          prevent_initial_call=True)
def mirror_status(s):
    """The 3-D viewer's status, beside the results picker."""
    return f" · {s}" if s else ""


@callback(Output("out-to-editor", "data"), Input("out-3d-to-editor", "n_clicks"),
          State("out-3d-geo", "value"), State("out-run", "value"),
          State("out-runs", "data"), prevent_initial_call=True)
def deck_to_editor(_, src, run_value, runs_data):
    """Open the run's deck in the editor."""
    d = runfiles.pick(runs_data, run_value)
    if d is None or src not in ("input", "outp"):
        raise PreventUpdate
    r = _run(d)
    text, origin = r.geometry(src)
    if not text:
        raise PreventUpdate
    name = os.path.basename(r.files["input"]) if src == "input" else (r.name or "run") + ".i"
    path = r.files["input"] if src == "input" and name.lower().endswith(".i") else None
    return {"text": text, "name": name, "origin": origin, "path": path}

if mv is not None:
    mv.register(dash, VP, boot=False)    # (global callbacks, like ours)
