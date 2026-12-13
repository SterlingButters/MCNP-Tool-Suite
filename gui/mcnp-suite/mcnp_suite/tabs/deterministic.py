"""Deterministic Solve tab: the editor's deck solved with the S_N package ``ordinates``.

Forward: the deck's tallies estimated per source particle, in seconds to minutes and with
no statistics (the error is the mesh's, the directions' and the groups'). CADIS /
FW-CADIS: an adjoint solve aimed at the picked tallies, written as a ``.ww`` file next to
the deck; "Open in Variance Reduction" puts it in that tab's file field and shows it in
the plotter, where the deck is linked to it. Coupled neutron-photon decks also get the
secondary photons' side (``deterministic.secondaries``): where the response's photons are
born, how much of the neutron importance goes through them (maps on the slice), and
PIKMT weights, written into a copy of the deck to run against the original. The work is
``deterministic``; every choice and its hint come from ``ordinates.options``.
"""
from __future__ import annotations

import os
import traceback

import numpy as np
from dash import ALL, MATCH, Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..ui import help as H
from .. import jobs
from ..runs import deterministic as D
from ..ui.widgets import (GRAPH_CONFIG, HIDE, SHOW, card_preview, num, row, section,
                          segmented, table)

TAB = "Deterministic"
VIEW = f"view-{TAB}"                # (app.py: set while the tab is open)

QUADS = [("qr2x2", "Octant range 2×2 (32 directions)"), ("qr4x4", "Octant range 4×4 (128)"),
         ("qr6x6", "Octant range 6×6 (288)"), ("qr8x8", "Octant range 8×8 (512)"),
         ("s4", "Level symmetric S4 (24)"), ("s8", "Level symmetric S8 (80)"),
         ("s12", "Level symmetric S12 (168)"), ("s16", "Level symmetric S16 (288)"),
         ("gc8x8", "Gauss–Chebyshev 8×8 (512)"), ("t8", "Triangular T8 (512)"),
         ("leb29", "Lebedev order 29 (302)")]
TALLY_COLUMNS = [{"name": "Tally", "id": "tally"}, {"name": "On", "id": "on"},
                 {"name": "Usable", "id": "why"}]
RESULT_COLUMNS = [{"name": "Tally", "id": "tally"}, {"name": "Type", "id": "kind"},
                  {"name": "Per source particle", "id": "value"},
                  {"name": "Discretisation ±", "id": "error"}]
BIRTH_COLUMNS = [{"name": "Born in", "id": "what"}, {"name": "Share", "id": "share"},
                 {"name": "PIKMT pmt", "id": "pmt"}]
FIELDS = [("importance", "importance"), ("through photons", "via"),
          ("photon worth per collision", "per_collision"), ("photon births", "births"),
          ("forward flux", "forward")]


def _opt(key):
    from ordinates import options
    return options.OPTIONS[key]


def _choices(key):
    return [{"label": c["label"], "value": "none" if c["value"] is None else c["value"]}
            for c in _opt(key)["choices"]]


def _hint_of(key, value):
    o = _opt(key)
    for c in o.get("choices", []):
        if c["value"] == value or (value == "none" and c["value"] is None):
            return c["hint"]
    return o["hint"]


def _tally_note(rows, picked):
    if not rows:
        return "The deck has no tallies."
    n_ok = sum(r["ok"] == "yes" for r in rows)
    return f"{len(picked)} of {n_ok} usable tall{'y' if n_ok == 1 else 'ies'} ticked"


def _pick(key, value, label=None, options=None):
    """A dropdown with the option's hint under the label and the choice's hint beside it."""
    return row(label or _opt(key)["label"],
               dcc.Dropdown(id={"type": "ds-opt", "key": key}, value=value, clearable=False,
                            options=options or _choices(key), className="ds-dd"),
               hint_id={"type": "ds-hint", "key": key}, hint=_hint_of(key, value))


def panel():
    """The Deterministic Solve tab: what to compute, tallies, mesh, cross sections, solver,
    run, result."""
    s = D.defaults()
    box = []
    for k, a in enumerate("xyz"):
        box.append(html.Div([
            html.Span(a, className="ds-axis"),
            num(f"ds-lo-{a}", s["lo"][k]),
            html.Span("to", className="muted"),
            num(f"ds-hi-{a}", s["hi"][k]),
            html.Span("cm in", className="muted"),
            num(f"ds-n-{a}", s["cells"][k], min=1, max=400, step=1),
            html.Span("voxels", className="muted")], className="ds-axis-row"))
    return html.Div([
        dcc.Store(id="ds-job"), dcc.Store(id="ds-result"),
        dcc.Store(id="ds-fitted"),          # the deck the mesh was fitted to, in this page
        dcc.Store(id="ds-geom-seen"),       # the deck whose tet mesh was picked, in this page
        dcc.Interval(id="ds-poll", interval=500, disabled=True),
        section(
            "What to compute",
            dcc.RadioItems(id="ds-mode", value="cadis", inline=True, className="segmented",
                           options=[{"label": c["label"].split(":")[0], "value": c["value"]}
                                    for c in _opt("mode")["choices"]]),
            html.Div(_hint_of("mode", "cadis"), id="ds-mode-hint", className="muted top-gap"),
            html.Div([html.Span("Source", className="label"),
                      dcc.RadioItems(id="ds-source", value="sdef", inline=True,
                                     className="segmented",
                                     options=[{"label": "the deck's SDEF", "value": "sdef"},
                                              {"label": "the arbitrary source (Sources tab)",
                                               "value": "arbitrary"}])],
                     className="wwg-row top-gap"),
        ),
        _phantom_section(),
        section(
            "Tallies",
            html.Div("The deck's tallies the solve estimates (forward) or aims at (CADIS: "
                     "one; FW-CADIS: several, or an FMESH).", className="muted"),
            table("ds-tallies", TALLY_COLUMNS, fit=True, compact=True, page_action="none",
                  row_selectable="multi", selected_rows=[],
                  style_cell_conditional=[{"if": {"column_id": "tally"}, "width": "18%"},
                                          {"if": {"column_id": "on"}, "width": "42%"}],
                  style_data_conditional=[{"if": {"filter_query": '{ok} = "no"'},
                                           "color": "var(--muted)", "fontStyle": "italic"}]),
            html.Div([html.Button("Select all", id="ds-tally-all"),
                      html.Span(id="ds-tally-note", className="muted")], className="row"),
            info=H.SECTIONS["ds-tallies"], id="ds-tallies-section"),
        section(
            "Mesh",
            dcc.RadioItems(id="ds-geom", value="voxels", inline=True, className="segmented",
                           options=GEOMETRIES),
            html.Div(MESH_HINT["voxels"], id="ds-mesh-hint", className="muted top-gap"),
            *box,
            html.Div([html.Button("Fit to the deck's materials", id="ds-fit"),
                      html.Span([html.Span("samples per voxel edge", className="muted"),
                                 num("ds-sample", 2, min=1, max=5, step=1)],
                                id="ds-sample-box", className="row tight"),
                      html.Span(id="ds-mesh-note", className="muted")],
                     className="row top-gap"),
        ),
        section(
            "Cross sections",
            html.Div(html.Span("✕ No xsdir: load one in the Data tab (Nuclear data libraries).", className="err"),
                     id="ds-xsdir", className="muted"),
            row("Neutron groups", num("ds-gn", s["groups_n"], min=1, max=400, step=1),
                hint="equal-lethargy groups from 20 MeV to the thermal cut-off"),
            row("of them thermal", num("ds-gth", s["thermal_groups"], min=1, max=40, step=1),
                hint="below 0.625 eV (they carry upscatter)"),
            row("Photon groups", num("ds-gp", s["groups_p"], min=1, max=200, step=1),
                hint="used when MODE has P"),
            row("Scattering order", num("ds-pn", s["pn"], min=0, max=7, step=1),
                hint=_opt("pn")["hint"]),
            _pick("self_shielding", s["self_shielding"]),
            _pick("thermal", s["thermal"]),
        ),
        section(
            "Solver",
            _pick("quadrature", s["quadrature"], options=[{"label": l, "value": v}
                                                          for v, l in QUADS]),
            html.Div(_pick("scheme_grid", s["scheme"]), id="ds-scheme-grid"),
            html.Div(_pick("scheme_tets", s["scheme_tets"]), id="ds-scheme-tets", style=HIDE),
            _pick("solver", s["solver"]),
            _pick("accel", "none"),
            row("Tolerance", num("ds-tol", s["tol"], min=1e-10, max=0.1),
                hint=_opt("tol")["hint"]),
            html.Div(row("Extrapolate", dcc.Checklist(
                id="ds-extrap", value=[], options=[{"label": "solve again with halved voxels",
                                                    "value": "on"}]),
                         hint=_opt("extrapolate")["hint"]), id="ds-extrap-row"),
            html.Div([
                row("Window ratio", num("ds-ratio", 5.0, min=1.5), hint=_opt("ww_ratio")["hint"]),
                row(_opt("ww_bins")["label"], num("ds-wwbins", None, "every group", min=1,
                                                  step=1), hint=_opt("ww_bins")["hint"]),
                row(_opt("secondaries")["label"], dcc.Checklist(
                    id="ds-sec-on", value=["on"], options=[{"label": "analyse (MODE N P decks)",
                                                            "value": "on"}]),
                    hint=_opt("secondaries")["hint"]),
            ], id="ds-ratio-row"),
        ),
        section(
            "Run",
            html.Div([html.Button("Solve in the Run tab →", id="ds-go", className="primary",
                                  title="Solves run from the Run tab, here or on a cluster, "
                                        "with the settings above"),
                      html.Span(id="ds-status", className="status-line")], className="row"),
            html.Pre(id="ds-log", className="ds-log", style=HIDE),
            info=H.SECTIONS["ds-run"]),
        section(
            "Result",
            html.Div("Nothing solved yet.", id="ds-summary"),
            html.Div(table("ds-table", RESULT_COLUMNS, page_action="none",
                           row_selectable="single", selected_rows=[]), id="ds-table-box",
                     style=HIDE),
            dcc.Graph(id="ds-spectrum", config=GRAPH_CONFIG, style=HIDE),
            _phantom_results(),
            html.Div([
                html.Button("Open in Variance Reduction →", id="ds-to-vr",
                            className="primary"),
                html.Button("Bias the deck's source (SB)", id="ds-bias",
                            title="SB cards on the SDEF's distributions from these windows' "
                                  "importance; for an arbitrary source (RSSA), pick 'by the "
                                  "Deterministic Solve' there"),
                html.Div(id="ds-bias-msg", className="muted status-line")],
                id="ds-cadis-actions", className="row wrap", style=HIDE),
            _secondary_block(),
            html.Div(row("Map", dcc.Dropdown(id="ds-field", value="importance",
                                             clearable=False, searchable=False,
                                             options=[{"label": a, "value": b}
                                                      for a, b in FIELDS],
                                             style={"minWidth": "240px"}),
                         hint="what the slice shows (a coupled solve: the secondary photons "
                              "too; Phantom: each phantom's would-be response)"),
                     id="ds-field-box", className="top-gap", style=HIDE),
            html.Div([
                dcc.RadioItems(id="ds-plane", value="z", inline=True, className="segmented",
                               options=[{"label": f"{a} slice", "value": a} for a in "xyz"]),
                html.Div(dcc.Slider(id="ds-at", min=0, max=1, step=1, value=0, marks=None,
                                    updatemode="drag"), style={"flex": 1, "minWidth": "160px"}),
            ], id="ds-slice-bar", className="row top-gap", style=HIDE),
            dcc.Graph(id="ds-slice", config=GRAPH_CONFIG, style=HIDE),
            html.Ul(id="ds-notes", className="warn-list"),
            id="ds-result-section"),
    ], id=f"panel-{TAB}", className="panel")


GEOMETRIES = [{"label": "Voxels sampled from the deck", "value": "voxels"},
              {"label": "The deck's tet mesh (EMBED)", "value": "tets", "disabled": True}]
MESH_HINT = {
    "voxels": "A rectangular mesh over the deck: each voxel is sampled at s³ points; a voxel "
              "holding several cells gets the mixture of their materials, importance-0 cells "
              "absorb everything. The weight windows are written on this mesh.",
    "tets": "The deck's embedded tet mesh, solved as it is: each tet has the material of "
            "the cell its mesh cell is mapped to (MATCELL); around the mesh is vacuum. The "
            "box below is where the flux maps, FMESH tallies and weight windows go. Solved "
            "here, not on a cluster (MPI shares out directions, which a tet mesh couples)."}


PH_COLUMNS = [{"name": "Phantom", "id": "name"}, {"name": "Target", "id": "target"},
              {"name": "Response", "id": "response"}]
ASSUMPTIONS = [
    "The phantom doesn't change the field around it (nothing it scatters back comes back), "
    "and the field is uniform over it: a phantom small against its distance to the sources "
    "and against a mean free path of what surrounds it. Air, yes; water, no.",
    "Any orientation: its response is averaged over directions, so a phantom always facing "
    "one way is weighted as if it could face any.",
    "Its response function comes from its own deck, buildup and all: its accuracy is the "
    "S_N's on that deck (first collisions traced exactly, the rest first order in the "
    "voxel size: refine the phantom mesh to check).",
    "The would-be-response map is an estimate within these assumptions; the weight windows "
    "only steer MCNP, which still gives the answers.",
]


def _phantom_section():
    """What to compute › Phantom: the phantoms (decks of the phantom library) and their
    targets, where they could be, and their own mesh."""
    return section(
        "Phantoms",
        html.Div("Weight windows that converge what would get into each phantom wherever "
                 "it might be in this deck. A phantom is a deck of the phantom library "
                 "(Geometry › Phantoms) with an F4 on its target.", className="muted"),
        html.Div([
            dcc.Dropdown(id="ds-ph-pick", placeholder="phantom", className="grow",
                         options=[]),
            dcc.Dropdown(id="ds-ph-target", placeholder="its target (F4)", className="grow",
                         options=[]),
            html.Button("Add", id="ds-ph-add"),
        ], className="row top-gap"),
        table("ds-ph-table", PH_COLUMNS, fit=True, compact=True, page_action="none",
              row_selectable="multi", selected_rows=[]),
        html.Div([html.Button("Remove", id="ds-ph-remove"),
                  html.Span(id="ds-ph-note", className="muted")], className="row"),
        row("Where it could be", dcc.Dropdown(id="ds-ph-region", multi=True, options=[],
                                              placeholder="anywhere (every cell)"),
            hint="the deck's cells it could be in (none picked: every cell of the problem)"),
        row("Phantom mesh", html.Div([num("ds-ph-cells", 40, min=4, max=200, step=1),
                                      html.Span("voxels across its longest side",
                                                className="muted")],
                                     className="ds-axis-row ds-ph-num"),
            hint="its own voxel mesh, fitted around its cells with material (vacuum around "
                 "it)"),
        row("Its samples", html.Div([num("ds-ph-sample", 2, min=1, max=5, step=1),
                                     html.Span("per voxel edge", className="muted")],
                                    className="ds-axis-row ds-ph-num"),
            hint="s³ points in each of its voxels find its cells"),
        row("Its directions", dcc.Dropdown(id="ds-ph-quad", value="qr8x8", clearable=False,
                                           options=[{"label": l, "value": v} for v, l in QUADS]),
            hint="its response is read in each of these directions: finer resolves sharper "
                 "features (portholes, ducts)"),
        html.Div("Assumes", className="subhead top-gap"),
        html.Ul([html.Li(a) for a in ASSUMPTIONS], className="hint"),
        id="ds-ph-section", style=HIDE)


def _phantom_results():
    """Result › each phantom's response function: averaged over directions (energy) and by
    direction (one group)."""
    return html.Div([
        html.Div("Phantoms", className="subhead"),
        html.Div(id="ds-ph-summary"),
        dcc.Graph(id="ds-ph-abar", config=GRAPH_CONFIG),
        html.Div([
            dcc.Dropdown(id="ds-ph-show", clearable=False, className="grow", options=[]),
            dcc.Dropdown(id="ds-ph-group", clearable=False, className="grow", options=[]),
        ], className="row"),
        dcc.Graph(id="ds-ph-angle", config=GRAPH_CONFIG),
    ], id="ds-ph-results", className="top-gap", style=HIDE)


def _secondary_block():
    """Result › Secondary photons (coupled problems)."""
    return html.Div([
        html.Div("Secondary photons", className="subhead"),
        html.Div(id="ds-sec-summary"),
        html.Div(segmented("ds-sec-by", "reaction", [("by reaction", "reaction"),
                                                     ("by material", "material"),
                                                     ("by cell", "cell")]),
                 className="top-gap"),
        table("ds-sec-table", BIRTH_COLUMNS, fit=True, compact=True, page_action="none",
              style_cell_conditional=[{"if": {"column_id": "what"}, "width": "60%"}]),
        dcc.Graph(id="ds-sec-energy", config=GRAPH_CONFIG),
        html.Div("PIKMT from the importance", className="subhead"),
        html.Div("Each nuclide's photon-production reactions sampled in proportion to the "
                 "mean importance of the photons they make where the problem's neutrons make "
                 "them (pmt, best = 1, none below 0.001 so every reaction stays possible and "
                 "MCNP's weight correction keeps the game fair). Nuclides it doesn't bias are "
                 "listed with 0 (MCNP makes no photons from a nuclide the card leaves out). "
                 "PWT and SPABI aren't written: MCNP ignores PWT when photon weight windows "
                 "are on, and SPABI would split or roulette at birth what the photon windows "
                 "already do.", className="hint"),
        html.Div(id="ds-pikmt"),
        html.Div([html.Button("Write a copy of the deck with PIKMT", id="ds-pikmt-copy"),
                  html.Span(id="ds-pikmt-msg", className="muted")], className="row top-gap"),
    ], id="ds-sec", className="top-gap", style=HIDE)


# ============================================================================ callbacks
def _settings(mode, tallies, lo, hi, n, sample, gn, gth, gp, pn, opts, tol, extrap, ratio,
              ww_bins=None, sec=("on",), source="sdef", arbitrary=None, geometry="voxels",
              folder=None, phantoms=None):
    o = {k["key"]: v for k, v in opts}
    ph = phantoms or {}
    return {"mode": mode, "tallies": list(tallies or []), "lo": [float(v) for v in lo],
            "bodies": [{"path": r["path"], "name": r["name"], "tally": int(r["tally"])}
                       for r in ph.get("rows") or []],
            "region": [int(c) for c in ph.get("region") or []],
            "body_cells": int(ph.get("cells") or 40), "body_sample": int(ph.get("sample") or 2),
            "body_quadrature": ph.get("quad") or "qr8x8",
            "geometry": geometry or "voxels", "folder": folder,
            "scheme_tets": o.get("scheme_tets") or "ld",
            "source": source or "sdef",
            **({"arbitrary": arbitrary} if source == "arbitrary" else {}),
            "hi": [float(v) for v in hi], "cells": [int(v) for v in n],
            "sample": int(sample or 2), "groups_n": int(gn or 27),
            "thermal_groups": int(gth or 1), "groups_p": int(gp or 12), "pn": int(pn or 0),
            "quadrature": o["quadrature"], "scheme": o["scheme_grid"], "solver": o["solver"],
            "accel": None if o["accel"] in (None, "none") else o["accel"],
            "tol": float(tol or 1e-4), "self_shielding": o["self_shielding"],
            "thermal": o["thermal"], "fission": True, "extrapolate": bool(extrap),
            "ratio": float(ratio or 5.0), "ww_bins": int(ww_bins) if ww_bins else None,
            "secondaries": bool(sec)}


def _job(job, text, settings, xsdir_path, ww_path, cfg=None, name="dx"):
    """Build here (cross sections from this computer's tables), solve here or, with
    cluster settings ``cfg``, on the cluster under MPI (runs.dxsolve there)."""
    from ..runs import dxsolve
    from ..runs.dxsolve import size_text
    b = D.build(text, settings, xsdir_path, log=job.log, cache=D.cache_dir())
    job.log(f"mesh {size_text(b)}, {b.xs.M} materials, {b.xs.G} groups; source: "
            f"{b.sdef_text}")
    if settings["mode"] == "phantom":
        bodies = []
        for it in settings["bodies"]:
            try:
                with open(it["path"], encoding="utf-8", errors="replace") as fh:
                    btext = fh.read()
            except OSError as err:
                raise ValueError(f"phantom {it['name']}: {err}") from None
            job.log(f"{it['name']}: cross sections and its mesh")
            bb = D.build_body(btext, it["tally"], settings, xsdir_path, b.mode, log=job.log,
                              cache=D.cache_dir())
            bodies.append((it["name"], bb, D.body_provenance(it["path"], btext)))
        r = dxsolve.phantom(b, bodies, D.placement(b, settings.get("region")), settings,
                            log=job.log, ww_path=ww_path)
        for o in r["bodies"]:
            o["A_key"] = jobs.STORE.put({k: o.pop(k) for k in ("A", "dirs", "weights")})
    elif cfg is None:
        r = D.run(b, settings, log=job.log, ww_path=ww_path)
    else:
        r = _on_cluster(job, b, settings, ww_path, cfg, name)
    r["build_seconds"] = sum(b.timings.values())
    r["mesh"] = size_text(b)
    r["groups"] = b.xs.G
    phi = r.pop("phi")
    r["phi_key"] = jobs.STORE.put(phi)
    imp = r.pop("imp", None)                 # the importance map stays here too
    r["imp_key"] = jobs.STORE.put(imp) if imp else None
    return r


def _refuse(job, why):
    raise ValueError(why)


def _on_cluster(job, b, settings, ww_path, cfg, name):
    """The solve as a cluster job: the problem pickled with dxsolve.py; the result (and the
    .ww file) copied back."""
    import pickle
    import shutil
    import tempfile
    from ..runs import cluster, dxsolve
    from .run import cluster_command
    here = tempfile.mkdtemp(prefix="mcnp-suite-dx-")
    ww_name = os.path.basename(ww_path) if ww_path else None
    with open(os.path.join(here, "dx_job.pkl"), "wb") as fh:
        pickle.dump(dxsolve.job(b, settings, ww_name), fh)
    back = os.path.join(here, "back")
    cluster.run(job, cfg, name, {"dx_job.pkl": os.path.join(here, "dx_job.pkl"),
                                 "dxsolve.py": dxsolve.__file__},
                cluster_command("dx", cfg), ["dx_result.pkl", "*.ww"], back)
    with open(os.path.join(back, "dx_result.pkl"), "rb") as fh:
        r = pickle.load(fh)
    if ww_path and ww_name and os.path.exists(os.path.join(back, ww_name)):
        shutil.move(os.path.join(back, ww_name), ww_path)
        r["path"] = ww_path
    job.log(f"solved on the cluster on {r.get('ranks', '?')} rank(s)")
    return r


def _paper():
    from ..ui import themes
    c = themes.figure_colors()
    return {"plot_bgcolor": c["plot_bgcolor"], "paper_bgcolor": c["paper_bgcolor"],
            "font": c["font"]}


def _primary():
    from ..ui import themes
    return themes.current()["primary"]


def _fmt(v):
    return "—" if v is None else f"{v:.4e}"


@callback(Output({"type": "ds-hint", "key": MATCH}, "children"),
          Input({"type": "ds-opt", "key": MATCH}, "value"),
          State({"type": "ds-opt", "key": MATCH}, "id"), prevent_initial_call=True)
def hint(value, id_):
    """The hint beside an option: what the chosen value does."""
    if id_["key"] == "quadrature":
        return _opt("quadrature")["hint"]
    return _hint_of(id_["key"], value)


@callback(Output("ds-mode-hint", "children"), Output("ds-extrap-row", "style"),
          Output("ds-ratio-row", "style"), Output("ds-ph-section", "style"),
          Output("ds-tallies-section", "style"),
          *[Output({"type": "ds-opt", "key": k}, "value") for k in
            ("quadrature", "scheme_grid", "thermal")],
          Output("ds-pn", "value"), Output("ds-tol", "value"),
          Output("ds-extrap", "value"),
          Input("ds-mode", "value"), prevent_initial_call=True)
def mode(m):
    """A mode's preset settings (forward, CADIS, FW-CADIS) and which rows it shows."""
    p = D.apply_preset(D.defaults(), m)
    fw = m == "forward"
    ph = m == "phantom"
    return (_hint_of("mode", m), SHOW if fw else HIDE, HIDE if fw else SHOW,
            {} if ph else HIDE, HIDE if ph else {},
            p["quadrature"], p["scheme"], p["thermal"], p["pn"], p["tol"],
            ["on"] if p.get("extrapolate") else [])


@callback(Output("ds-tallies", "data"), Output("ds-tallies", "selected_rows"),
          Output("ds-tally-note", "children"),
          State("editor", "value"), State("panel-tabs", "data"),
          Input("ds-tally-all", "n_clicks"), Input("ds-tallies", "selected_rows"),
          State("ds-tallies", "data"), Input(VIEW, "data"), prevent_initial_call=True)
def tallies(text, tab, _all, picked, shown, _view):
    """The deck's tallies as rows (those the solve can't use greyed, with why); the
    ticks are kept by tally across edits, Select all ticks every usable one, and a
    tick on an unusable row is taken back."""
    trig = ctx.triggered_id
    if trig in ("ds-tally-all", "ds-tallies"):
        rows = shown or []
        ok = [i for i, r in enumerate(rows) if r["ok"] == "yes"]
        if trig == "ds-tally-all":
            return no_update, ok, _tally_note(rows, ok)
        keep = [i for i in (picked or []) if i in ok]
        return no_update, (no_update if keep == picked else keep), _tally_note(rows, keep)
    if tab != "Deterministic":                  # (worked out when the tab opens)
        raise PreventUpdate
    try:
        ch = D.tally_choices(text or "")
    except Exception as e:                      # noqa: BLE001 - the deck mid-edit
        return [], [], f"✕ {e}"
    was = {(shown or [])[i]["id"] for i in (picked or []) if i < len(shown or [])}
    rows = [{"id": c["value"], "tally": c["tally"], "on": c["on"],
             "why": "yes" if c["ok"] else c["why"], "ok": "yes" if c["ok"] else "no"}
            for c in ch]
    ok = [i for i, r in enumerate(rows) if r["ok"] == "yes"]
    keep = [i for i in ok if rows[i]["id"] in was] or ok[:1]
    return rows, keep, _tally_note(rows, keep)


def _deck_key(efile) -> str:
    """Which deck the editor holds (its file; any untitled deck is one)."""
    return (efile or {}).get("path") or "untitled"


@callback(*[Output(f"ds-{w}-{a}", "value") for w in ("lo", "hi", "n") for a in "xyz"],
          Output("ds-mesh-note", "children"), Output("ds-fitted", "data"),
          Input("ds-fit", "n_clicks"), Input(VIEW, "data"),
          State("editor", "value"), State("editor-file", "data"), State("ds-fitted", "data"),
          prevent_initial_call=True)
def fit(_n, _view, text, efile, fitted):
    """Fits the mesh when the tab opens on a deck it wasn't fitted to (the first time, or
    another document since), and on the button."""
    key = _deck_key(efile)
    if ctx.triggered_id == VIEW and fitted == key:
        raise PreventUpdate
    s = D.defaults(text or "")
    return (*s["lo"], *s["hi"], *s["cells"],
            f"{int(np.prod(s['cells'])):,} voxels", key)


@callback(Output("ds-geom", "options"), Output("ds-geom", "value"),
          Output("ds-geom-seen", "data"),
          Input(VIEW, "data"), State("editor", "value"), State("ds-geom", "value"),
          State("editor-file", "data"), State("ds-geom-seen", "data"),
          prevent_initial_call=True)
def geometries(_view, text, geom, efile, seen):
    """The deck's tet mesh can be solved on when it embeds one (picked when it does): when
    the tab opens on a deck it hasn't seen, and at each edit while it is open."""
    tets = D.has_tets(text or "")
    key = _deck_key(efile)
    opts = [dict(o, disabled=o["value"] == "tets" and not tets) for o in GEOMETRIES]
    value = "tets" if tets and seen != key else (
        "voxels" if geom == "tets" and not tets else no_update)
    return opts, value, key if tets else no_update


@callback(Output("ds-mesh-hint", "children"), Output("ds-sample-box", "style"),
          Output("ds-scheme-grid", "style"), Output("ds-scheme-tets", "style"),
          Input("ds-geom", "value"), prevent_initial_call=True)
def geometry(geom):
    """Voxels or the deck's tet mesh: what the box means, and the schemes for each."""
    tets = geom == "tets"
    return MESH_HINT[geom or "voxels"], (HIDE if tets else {}), (HIDE if tets else {}), \
        ({} if tets else HIDE)


@callback(Output("ds-xsdir", "children"), Input("xsdir-key", "data"),
          prevent_initial_call=True)
def xsdir_line(key):
    """Which xsdir the cross sections come from (the Data tab's)."""
    if not key:
        return html.Span("✕ No xsdir: load one in the Data tab (Nuclear data libraries).", className="err")
    return f"Tables from {key['path']} (the deck's M, MX, NLIB and MT cards pick them, as " \
           f"in MCNP); collapsed tables are cached."

# (the ticks as rows: Dash doesn't derive selected_row_ids from ticks a callback set)
states = [State("ds-mode", "value"), State("ds-tallies", "selected_rows"),
          State("ds-tallies", "data"),
          *[State(f"ds-{w}-{a}", "value") for w in ("lo", "hi", "n") for a in "xyz"],
          State("ds-sample", "value"), State("ds-gn", "value"), State("ds-gth", "value"),
          State("ds-gp", "value"), State("ds-pn", "value"),
          State({"type": "ds-opt", "key": ALL}, "value"),
          State({"type": "ds-opt", "key": ALL}, "id"),
          State("ds-tol", "value"), State("ds-extrap", "value"), State("ds-ratio", "value"),
          State("ds-wwbins", "value"), State("ds-sec-on", "value"),
          State("editor", "value"), State("xsdir-key", "data"), State("editor-file", "data"),
          State("files-path", "value"), State("ds-job", "data"),
          # the source: the deck's SDEF, or the Sources tab's arbitrary source
          State("ds-source", "value"), State("ss-vars", "data"), State("ss-par", "value"),
          State("ss-rng", "value"), State("ss-rng-fn", "value"), State("ss-seed", "value"),
          State("ds-geom", "value"),
          # the phantoms (Phantom mode)
          State("ds-ph-table", "data"), State("ds-ph-region", "value"),
          State("ds-ph-cells", "value"), State("ds-ph-sample", "value"),
          State("ds-ph-quad", "value")]


# the mesh, groups and solver options alone: what another tab's S_N solves use (the
# Bateman tab's depletion plan), so they are set in one place, here
MESH_STATES = [*[State(f"ds-{w}-{a}", "value") for w in ("lo", "hi", "n") for a in "xyz"],
               State("ds-sample", "value"), State("ds-gn", "value"), State("ds-gth", "value"),
               State("ds-gp", "value"), State("ds-pn", "value"),
               State({"type": "ds-opt", "key": ALL}, "value"),
               State({"type": "ds-opt", "key": ALL}, "id"), State("ds-tol", "value"),
               State("ds-geom", "value")]


def mesh_settings(text, lx, ly, lz, hx, hy, hz, nx, ny, nz, sample, gn, gth, gp, pn, ov, oid,
                  tol, geom) -> dict:
    """Forward-solve settings from this tab's mesh, groups and options (the deck's
    defaults where a field is still empty: the tab not opened yet)."""
    base = D.apply_preset(D.defaults(text or ""), "forward")
    try:
        s = _settings("forward", [], (lx, ly, lz), (hx, hy, hz), (nx, ny, nz), sample, gn,
                      gth, gp, pn, list(zip(oid or [], ov or [])), tol, False, None,
                      geometry=geom)
    except (TypeError, ValueError, KeyError):
        return base
    return {**base, **s}


@callback(Output("panel-tabs", "data", allow_duplicate=True),
          Output("run-what", "value", allow_duplicate=True),
          Input("ds-go", "n_clicks"), prevent_initial_call=True)
def to_run(n):
    """Solves run from the Run tab (here or on a cluster)."""
    if not n:
        raise PreventUpdate
    return "Run", "dx"


@callback(Output("ds-job", "data"), Output("ds-poll", "disabled"),
          Output("ds-status", "children"),
          Input("run-request", "data"), *states,
          prevent_initial_call=True)
def go(request, mode_, picked, rows, lx, ly, lz, hx, hy, hz, nx, ny, nz, sample, gn,
       gth, gp, pn, ov, oid, tol, extrap, ratio, ww_bins, sec, text, xkey, efile, folder, jid,
       source, ss_vars, ss_par, ss_rng, ss_fn, ss_seed, geom, ph_rows, ph_region, ph_cells,
       ph_sample, ph_quad):
    """Start the solve the Run tab asked for (Run tab › Deterministic Solve › Run)."""
    if (request or {}).get("kind") != "dx":
        raise PreventUpdate
    j = jobs.get(jid)
    if j is not None and j.status == "running":
        raise PreventUpdate
    rows = rows or []
    tallies_ = [rows[i]["id"] for i in (picked or []) if i < len(rows)]
    why = None
    try:
        deck_path = (efile or {}).get("path")
        arb = {"model": ss_vars, "particle": ss_par or "n", "rng": ss_rng or "pcg64",
               "rng_fn": ss_fn or "", "seed": None if ss_seed in (None, "") else int(ss_seed),
               "folder": os.path.dirname(deck_path) if deck_path else None}
        s = _settings(mode_, tallies_, (lx, ly, lz), (hx, hy, hz), (nx, ny, nz), sample,
                      gn, gth, gp, pn, list(zip(oid, ov)), tol, extrap, ratio, ww_bins, sec,
                      source, arb, geom, arb["folder"],
                      {"rows": ph_rows, "region": ph_region, "cells": ph_cells,
                       "sample": ph_sample, "quad": ph_quad})
    except (TypeError, ValueError):
        why = "fill in every mesh field in the Deterministic Solve tab"
    phantom = why is None and s["mode"] == "phantom"
    if phantom and request.get("cluster"):
        why = "a phantom solve runs here, not on a cluster (its phantoms' solves come first)"
    if phantom and geom == "tets":
        why = "a phantom solve needs the voxel mesh"
    if phantom and not s["bodies"]:
        why = "add a phantom in the Deterministic Solve tab (Phantoms)"
    if why is None and geom == "tets" and request.get("cluster"):
        why = ("a tet mesh is solved here, not on a cluster (MPI shares out directions, "
               "which a tet mesh's sweeps couple)")
    if why is None and not xkey:
        why = "no xsdir: load one in the Data tab (Nuclear data libraries)"
    if why is None and not s["tallies"] and not phantom:
        why = "tick a tally in the Deterministic Solve tab"
    if why:                     # a job that fails at once, so the Run tab shows why too
        return jobs.start("deterministic", _refuse, why), False, ""
    ww = None if s["mode"] == "forward" else D.ww_path_for(
        (efile or {}).get("path"),
        os.path.expanduser(folder) if folder and os.path.isdir(os.path.expanduser(folder))
        else None, s["mode"])
    new = jobs.start("deterministic", _job, text or "", s, xkey["path"], ww,
                     request.get("cluster"), request.get("name") or "dx")
    return new, False, "Starting…" + (" (on the cluster)" if request.get("cluster") else "")


@callback(Output("ds-status", "children", allow_duplicate=True),
          Output("ds-log", "children"), Output("ds-log", "style"),
          Output("ds-poll", "disabled", allow_duplicate=True),
          Output("ds-result", "data"), Output("ds-go", "disabled"),
          Input("ds-poll", "n_intervals"), State("ds-job", "data"),
          prevent_initial_call=True)
def poll(_n, jid):
    """The solve's progress and log; its result when done."""
    j = jobs.get(jid)
    if j is None:
        return "", "", HIDE, True, no_update, False
    log = "\n".join(j.lines[-12:])
    if j.status == "running":
        last = j.lines[-1] if j.lines else "starting"
        return f"{last} · {j.elapsed:.0f} s (Run tab: Stop)", log, SHOW, False, no_update, \
            True
    if j.status == "done":
        r = j.result
        return (f"Done in {j.elapsed:.1f} s", log, HIDE, True, r, False)
    if j.status == "cancelled":
        return "Stopped", log, HIDE, True, no_update, False
    return html.Span(f"✕ {j.error}", className="err"), log, SHOW, True, no_update, False


@callback(Output("ds-summary", "children"), Output("ds-table", "data"),
          Output("ds-table-box", "style"), Output("ds-table", "selected_rows"),
          Output("ds-cadis-actions", "style"), Output("ds-notes", "children"),
          Output("ds-slice-bar", "style"), Output("ds-slice", "style"),
          Output("ds-at", "max"), Output("ds-at", "value"),
          Input("ds-result", "data"), Input("ds-plane", "value"),
          prevent_initial_call=True)
def show(r, plane):
    """The result: summary, the tallies' estimates, and whether its windows can go to Variance
    Reduction."""
    if not r:
        return ("Nothing solved yet.", [], HIDE, [], HIDE, [], HIDE, HIDE, 1, 0)
    phi = jobs.STORE.get(r.get("phi_key"))
    nmax = 0
    if phi is not None:
        nmax = {"x": phi["shape"][2], "y": phi["shape"][1], "z": phi["shape"][0]}[plane] - 1
    notes = [html.Li(n, className="muted") for n in dict.fromkeys(r.get("notes") or [])][:30]
    head = (f"{r['mesh']} × {r['groups']} groups · {r['sweeps']} sweeps · "
            f"cross sections and mesh {r.get('build_seconds', 0):.1f} s, solve "
            f"{r['seconds']:.1f} s · balance {r['balance']:.1e}"
            + ("" if r.get("converged") else " · not converged"))
    slice_on = SHOW if phi is not None else HIDE
    mid = nmax // 2
    if r["mode"] == "forward":
        rows = [{"tally": t["tally"], "kind": t["kind"], "value": _fmt(t["value"]),
                 "error": _fmt(t.get("error"))} for t in r["tallies"]]
        return (html.Div(head, className="muted"), rows, SHOW, [0] if rows else [], HIDE,
                notes, {"display": "flex"} if phi is not None else HIDE, slice_on, nmax, mid)
    rng = r.get("range")
    if r["mode"] == "phantom":
        est = (f"lower bounds {rng[0]:.2e} – {rng[1]:.2e} · windows in "
               f"{100 * r['covered']:.0f} % of voxel-groups") if rng else \
            "No windows (the phantoms see no importance)"
        summary = html.Div([
            html.Div([f"Weight windows for {', '.join(r['estimate_of'])} anywhere in "
                      f"{r['region']:,} voxels, written to ",
                      html.Span(r["path"] or "(not written)", className="mono")]),
            html.Div(est), html.Div(head, className="muted")])
        return (summary, [], HIDE, [], {"display": "flex"} if r.get("path") else HIDE,
                notes, {"display": "flex"} if phi is not None else HIDE, slice_on, nmax, mid)
    summary = html.Div([
        html.Div([f"Weight windows for {', '.join(r['estimate_of'])} written to ",
                  html.Span(r["path"] or "(not written)", className="mono")]),
        html.Div(f"Response from the adjoint: {r['estimate']:.4e} per source particle · "
                 f"lower bounds {rng[0]:.2e} – {rng[1]:.2e} · windows in "
                 f"{100 * r['covered']:.0f} % of voxel-groups" if rng else
                 "No windows (the tallies see no importance)"),
        html.Div(head, className="muted")])
    return (summary, [], HIDE, [], {"display": "flex"} if r.get("path") else HIDE,
            notes, {"display": "flex"} if phi is not None else HIDE, slice_on, nmax, mid)


@callback(Output("ds-spectrum", "figure"), Output("ds-spectrum", "style"),
          Input("ds-table", "selected_rows"), State("ds-result", "data"),
          prevent_initial_call=True)
def spectrum(sel, r):
    """The picked tally's spectrum."""
    import plotly.graph_objects as go
    if not r or r["mode"] != "forward" or not sel:
        return no_update, HIDE
    t = r["tallies"][sel[0]]
    if not t.get("edges") or len(t["bins"]) < 2:
        return no_update, HIDE
    e = np.asarray(t["edges"])
    v = np.asarray(t["bins"])
    lo = np.maximum(e[:-1], 1e-11)
    x = np.repeat(np.concatenate([lo[:1], e[1:]]), 2)[1:-1]
    y = np.repeat(v / np.log(e[1:] / lo), 2)          # per unit lethargy
    fig = go.Figure(go.Scatter(x=x, y=y, mode="lines", line={"shape": "linear",
                                                              "color": _primary()}))
    fig.update_layout(height=260, margin=dict(l=60, r=10, t=30, b=40),
                      title=dict(text=f"{t['tally']} per unit lethargy", font={"size": 12}),
                      xaxis=dict(type="log", title="energy (MeV)"),
                      yaxis=dict(type="log", title="per source particle"),
                      **_paper())
    return fig, SHOW


@callback(Output("ds-slice", "figure"), Input("ds-at", "value"),
          Input("ds-plane", "value"), Input("ds-field", "value"), Input("ds-result", "data"),
          prevent_initial_call=True)
def slice_(at, plane, field, r):
    """The flux (or importance, or one of the secondary-photon maps) on a plane through the
    mesh."""
    import plotly.graph_objects as go
    phi = jobs.STORE.get((r or {}).get("phi_key"))
    if phi is None:
        raise PreventUpdate
    fields = phi.get("fields") or {}
    field = field if field in fields else "importance"
    v = np.asarray(fields[field] if field in fields else phi["values"], float).reshape(
        phi["shape"])
    x, y, z = (np.asarray(phi[a]) for a in "xyz")
    c = lambda e: 0.5 * (e[1:] + e[:-1])
    at = int(at or 0)
    if plane == "z":
        at = min(at, v.shape[0] - 1)
        img, hx, hy, lab, pos = v[at], c(x), c(y), ("x", "y"), c(z)[at]
    elif plane == "y":
        at = min(at, v.shape[1] - 1)
        img, hx, hy, lab, pos = v[:, at, :], c(x), c(z), ("x", "z"), c(y)[at]
    else:
        at = min(at, v.shape[2] - 1)
        img, hx, hy, lab, pos = v[:, :, at], c(y), c(z), ("y", "z"), c(x)[at]
    linear = field == "via"
    with np.errstate(divide="ignore"):
        z = img if linear else np.where(img > 0, np.log10(np.maximum(img, 1e-300)), np.nan)
    what = {"via": "share of the neutron importance that goes through photons",
            "per_collision": "importance of the photons one neutron collision makes",
            "births": "where the response's photons are born (per cm³)",
            "forward": "flux per source particle (all groups)"}.get(
        field, "importance (adjoint flux)" if phi["adjoint"] else "flux per source particle")
    if field.startswith("phantom:"):
        what = f"{field[8:]}'s response if it were here (any orientation)"
    fig = go.Figure(go.Heatmap(x=hx, y=hy, z=z, colorscale="Viridis",
                               zmin=0 if linear else None, zmax=1 if linear else None,
                               colorbar=dict(title="" if linear else "log₁₀", thickness=12),
                               hovertemplate=f"{lab[0]} %{{x:.3g}}, {lab[1]} %{{y:.3g}}"
                                             + ("<br>%{z:.3f}" if linear else
                                                "<br>log₁₀ %{z:.3f}") + "<extra></extra>"))
    fig.update_layout(height=340, margin=dict(l=50, r=10, t=30, b=40),
                      title=dict(text=f"{what}{'' if field in fields else ', all groups'} · "
                                      f"{plane} = {pos:.3g} cm", font={"size": 12}),
                      xaxis=dict(title=f"{lab[0]} (cm)", scaleanchor="y", constrain="domain"),
                      yaxis=dict(title=f"{lab[1]} (cm)"), **_paper())
    return fig


@callback(Output("ww-path", "value", allow_duplicate=True),
          Output("vw-request", "data", allow_duplicate=True),
          Output("stage-view", "data", allow_duplicate=True),
          Output("panel-tabs", "data", allow_duplicate=True),
          Input("ds-to-vr", "n_clicks"), State("ds-result", "data"),
          State("editor", "value"), State("ww-overlay", "value"),
          prevent_initial_call=True)
def to_vr(n, r, text, overlay):
    """Open the solve's weight windows in Variance Reduction."""
    if not n or not (r or {}).get("path"):
        raise PreventUpdate
    path = r["path"]
    req = None
    try:
        from mcnpviz import app as mv
        req = {"path": path, "deck": mv.deck_token(text) if (overlay and text) else None}
    except Exception:                              # noqa: BLE001 - no viewer: path only
        traceback.print_exc()
    return path, req if req else no_update, "ww" if req else no_update, "VR"


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("ds-bias-msg", "children"),
          Input("ds-bias", "n_clicks"), State("ds-result", "data"), State("editor", "value"),
          prevent_initial_call=True)
def bias_source(n, r, text):
    """SB cards on the deck's SDEF from the solve's importance (``source.adjoint``)."""
    from ..source import adjoint
    if not n:
        raise PreventUpdate
    try:
        imp = adjoint.Importance.from_store(jobs.STORE.get((r or {}).get("imp_key")))
        new, rep = adjoint.bias_sdef(text or "", imp)
    except Exception as err:                       # noqa: BLE001 - shown, not raised
        if not isinstance(err, ValueError):
            traceback.print_exc()
        return no_update, html.Span(f"✕ {err}", className="err")
    return ({"text": new, "message": "Biased the source: SB cards from the importance"},
            html.Ul([html.Li(x) for x in rep]))


# ---- secondary photons
@callback(Output("ds-sec", "style"), Output("ds-sec-summary", "children"),
          Output("ds-pikmt", "children"), Output("ds-field-box", "style"),
          Output("ds-field", "value"), Output("ds-pikmt-msg", "children"),
          Output("ds-field", "options"),
          Input("ds-result", "data"), prevent_initial_call=True)
def secondary_view(r):
    """The secondary-photon side of a coupled solve: how the response splits between
    photons the neutrons make and neutrons themselves, and the PIKMT card (a phantom
    solve: its maps instead)."""
    sec = (r or {}).get("secondary")
    if (r or {}).get("mode") == "phantom":
        names = [o["name"] for o in r.get("bodies") or []]
        opts = [{"label": f"{n}: response if it were here", "value": f"phantom:{n}"}
                for n in names] + [{"label": "importance", "value": "importance"},
                                   {"label": "forward flux", "value": "forward"}]
        return (HIDE, "", None, {"display": "block"},
                f"phantom:{names[0]}" if names else "importance", "", opts)
    opts = [{"label": a, "value": b} for a, b in FIELDS]
    if not sec:
        return HIDE, "", None, HIDE, "importance", "", opts
    pp, npart = sec.get("photon_part", 0.0), sec.get("neutron_part", 0.0)
    tot = pp + npart
    lines = []
    if tot > 0:
        lines.append(html.Div(
            f"The response: {100 * pp / tot:.1f} % from photons the neutrons make, "
            f"{100 * npart / tot:.1f} % from neutrons directly. Below: where those photons "
            f"are born, and from which neutron energies."))
    lines += [html.Div(n, className="warn") for n in sec.get("notes", [])]
    card = card_preview(_wrap_pikmt(sec.get("pikmt") or []), limit=12, keep_end=0) \
        if sec.get("pikmt") else html.Div("No photon-production data to bias.", className="muted")
    return {"display": "block"}, lines, card, {"display": "block"}, "importance", "", opts


def _wrap_pikmt(tokens):
    from ..deck import syntax
    return syntax.wrap("PIKMT", tokens)


@callback(Output("ds-sec-table", "data"), Output("ds-sec-table", "columns"),
          Input("ds-sec-by", "value"), Input("ds-result", "data"), prevent_initial_call=True)
def secondary_table(by, r):
    """Where the response's photons are born: by nuclide reaction (with its pmt), material
    or cell."""
    sec = (r or {}).get("secondary") or {}
    rows = sec.get(f"by_{by}") or []
    cols = BIRTH_COLUMNS if by == "reaction" else BIRTH_COLUMNS[:2]
    return [{"what": x["what"], "share": f"{100 * x['share']:.2f} %",
             "pmt": "" if x.get("pmt") is None else f"{x['pmt']:.3g}"} for x in rows], cols


@callback(Output("ds-sec-energy", "figure"), Input("ds-result", "data"),
          prevent_initial_call=True)
def secondary_energy(r):
    """The response's photons by the energy of the neutron that made them."""
    import plotly.graph_objects as go
    sec = (r or {}).get("secondary") or {}
    if not sec.get("by_n"):
        raise PreventUpdate
    edges = np.maximum(np.asarray(sec["groups_n"], float)[::-1], 1e-11)   # rising
    per = np.asarray(sec["by_n"], float)[::-1] / np.log(edges[1:] / edges[:-1])
    x, y = np.repeat(edges, 2)[1:-1], np.repeat(per, 2)
    fig = go.Figure(go.Scatter(x=x, y=y, mode="lines", line={"color": _primary()},
                               fill="tozeroy"))
    fig.update_layout(height=220, margin=dict(l=60, r=10, t=30, b=40),
                      title=dict(text="share of the response's photons per unit lethargy of "
                                      "the parent neutron", font={"size": 12}),
                      xaxis=dict(type="log", title="neutron energy (MeV)"),
                      yaxis=dict(title="share / unit lethargy"), **_paper())
    return fig


@callback(Output("ds-pikmt-msg", "children", allow_duplicate=True),
          Input("ds-pikmt-copy", "n_clicks"), State("ds-result", "data"),
          State("editor", "value"), State("editor-file", "data"), prevent_initial_call=True)
def pikmt_copy(_n, r, text, efile):
    """A copy of the deck with the PIKMT card, next to it: run the two with the same weight
    windows and compare the photon tally's figure of merit."""
    from ..deck import cardio
    tokens = ((r or {}).get("secondary") or {}).get("pikmt")
    path = (efile or {}).get("path")
    if not tokens:
        raise PreventUpdate
    if not path:
        return html.Span("✕ Save the deck to a file first: the copy goes next to it",
                         className="err")
    stem, ext = os.path.splitext(path)
    out = f"{stem}-pikmt{ext or '.i'}"
    try:
        with open(out, "w") as fh:
            fh.write(cardio.put(text or "", "PIKMT", list(tokens)))
    except OSError as e:
        return html.Span(f"✕ {e}", className="err")
    return (f"Wrote {os.path.basename(out)}: run it and {os.path.basename(path)} with the same "
            f"weight windows and compare the photon tally's figure of merit.")


# ---- phantoms
@callback(Output("ds-ph-pick", "options"), Output("ds-ph-region", "options"),
          Input(VIEW, "data"), Input("files-path", "value"), State("editor", "value"),
          prevent_initial_call=True)
def phantom_choices(_view, project, text):
    """The phantom library's decks, and this deck's cells (where a phantom could be)."""
    from . import geometry_phantoms
    from .. import deck
    lib = [{"label": p["name"], "value": p["path"]}
           for p in geometry_phantoms.library(project)]
    try:
        cells = [{"label": f"{c['id']}" + (f"  {c['name']}" if c.get("name") else ""),
                  "value": c["id"]} for c in deck.parse(text or "")["cells"]
                 if not c.get("imp0")]
    except Exception:                                   # noqa: BLE001 - the deck mid-edit
        cells = []
    return lib, cells


@callback(Output("ds-ph-target", "options"), Output("ds-ph-target", "value"),
          Input("ds-ph-pick", "value"), prevent_initial_call=True)
def phantom_targets(path):
    """The picked phantom's tallies (only an F4 can be the target)."""
    if not path:
        return [], None
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            rows = D.body_targets(fh.read())
    except OSError:
        return [], None
    opts = [{"label": r["label"] if r["ok"] else f"{r['tally']}: {r['why']}",
             "value": r["value"], "disabled": not r["ok"]} for r in rows]
    ok = [r["value"] for r in rows if r["ok"]]
    return opts, (ok[0] if ok else None)


@callback(Output("ds-ph-table", "data"), Output("ds-ph-table", "selected_rows"),
          Output("ds-ph-note", "children"),
          Input("ds-ph-add", "n_clicks"), Input("ds-ph-remove", "n_clicks"),
          State("ds-ph-pick", "value"), State("ds-ph-target", "value"),
          State("ds-ph-target", "options"), State("ds-ph-table", "data"),
          State("ds-ph-table", "selected_rows"), prevent_initial_call=True)
def phantom_rows(_add, _rm, path, tally, opts, rows, sel):
    """Phantoms added (one row each: the same deck with another target is another row)
    and removed."""
    rows = list(rows or [])
    if ctx.triggered_id == "ds-ph-remove":
        keep = [r for i, r in enumerate(rows) if i not in set(sel or [])]
        return keep, [], ""
    if not path or tally is None:
        return no_update, no_update, "Pick a phantom and its target first."
    lab = next((o["label"] for o in opts or [] if o["value"] == tally), str(tally))
    name = os.path.splitext(os.path.basename(path))[0]
    if any(r["path"] == path and int(r["tally"]) == int(tally) for r in rows):
        return no_update, no_update, f"{name} with that target is in already."
    base, k = name, 2
    while any(r["name"] == name for r in rows):
        name, k = f"{base} ({k})", k + 1
    parts = lab.split(" · ")
    rows.append({"path": path, "name": name, "tally": int(tally),
                 "target": " · ".join(parts[:2]), "response": parts[-1] if len(parts) > 2 else ""})
    return rows, sel or [], ""


@callback(Output("ds-ph-results", "style"), Output("ds-ph-summary", "children"),
          Output("ds-ph-abar", "figure"), Output("ds-ph-show", "options"),
          Output("ds-ph-show", "value"), Input("ds-result", "data"), prevent_initial_call=True)
def phantom_view(r):
    """Each phantom's response function averaged over directions: what the windows aim
    at, per unit fluence and energy."""
    import plotly.graph_objects as go
    if (r or {}).get("mode") != "phantom":
        return HIDE, "", no_update, [], None
    fig = go.Figure()
    rows = []
    for o in r["bodies"]:
        e = np.maximum(np.asarray(o["bounds"], float), 1e-11)        # descending
        a = np.asarray(o["abar"], float)
        x = np.repeat(e[::-1], 2)[1:-1]
        y = np.repeat(a[::-1], 2)
        fig.add_trace(go.Scatter(x=x, y=y, mode="lines", name=o["name"]))
        prov = o.get("provenance") or {}
        rev = prov.get("revision") or f"text {prov.get('sha', '?')} (no History)"
        rows.append(html.Li([html.B(o["name"]), f" · target {o['target']} · "
                             f"{o['volume']:.4g} cm³ · {o['mesh']} · {rev} · "
                             f"largest would-be response here {o.get('max', 0):.3e} per source "
                             f"particle"], title=prov.get("path") or ""))
    fig.update_layout(height=260, margin=dict(l=60, r=10, t=30, b=40),
                      title=dict(text="response per unit fluence, any orientation (Ā)",
                                 font={"size": 12}),
                      xaxis=dict(type="log", title="energy (MeV)"),
                      yaxis=dict(type="log", title="response × cm²"),
                      legend=dict(orientation="h", y=-0.3), **_paper())
    opts = [{"label": o["name"], "value": k} for k, o in enumerate(r["bodies"])]
    return {"display": "block"}, html.Ul(rows, className="plain"), fig, opts, 0


@callback(Output("ds-ph-group", "options"), Output("ds-ph-group", "value"),
          Input("ds-ph-show", "value"), State("ds-result", "data"), prevent_initial_call=True)
def phantom_groups(k, r):
    if (r or {}).get("mode") != "phantom" or k is None:
        raise PreventUpdate
    o = r["bodies"][int(k)]
    e = np.asarray(o["bounds"], float)
    a = np.asarray(o["abar"], float)
    opts = [{"label": f"group {g + 1}: {e[g + 1]:.3g} – {e[g]:.3g} MeV", "value": g}
            for g in range(len(a))]
    return opts, int(np.argmax(a)) if a.size else 0


@callback(Output("ds-ph-angle", "figure"), Input("ds-ph-group", "value"),
          State("ds-ph-show", "value"), State("ds-result", "data"), prevent_initial_call=True)
def phantom_angle(g, k, r):
    """The phantom's response by the direction the radiation travels, one group: where it
    lets radiation in (each dot a direction of its solve)."""
    import plotly.graph_objects as go
    if (r or {}).get("mode") != "phantom" or k is None or g is None:
        raise PreventUpdate
    o = r["bodies"][int(k)]
    d = jobs.STORE.get(o.get("A_key"))
    if d is None:
        raise PreventUpdate
    dirs, A = np.asarray(d["dirs"], float), np.asarray(d["A"], float)[int(g)]
    # where the radiation comes from: the opposite of its travel direction
    src = -dirs
    az = np.degrees(np.arctan2(src[:, 1], src[:, 0]))
    el = np.degrees(np.arcsin(np.clip(src[:, 2], -1, 1)))
    with np.errstate(divide="ignore"):
        z = np.where(A > 0, np.log10(np.maximum(A, 1e-300)), np.nan)
    fig = go.Figure(go.Scatter(
        x=az, y=el, mode="markers",
        marker=dict(color=z, colorscale="Viridis", size=7,
                    colorbar=dict(title="log₁₀", thickness=12)),
        customdata=A, hovertemplate="from azimuth %{x:.0f}°, elevation %{y:.0f}°"
                                    "<br>%{customdata:.3e} per unit fluence<extra></extra>"))
    fig.update_layout(height=300, margin=dict(l=60, r=10, t=30, b=40),
                      title=dict(text=f"{o['name']}: response per unit fluence by where the "
                                      f"radiation comes from", font={"size": 12}),
                      xaxis=dict(title="azimuth (°, from +x towards +y)", range=[-180, 180],
                                 dtick=90),
                      yaxis=dict(title="elevation (°)", range=[-90, 90], dtick=45),
                      **_paper())
    return fig
