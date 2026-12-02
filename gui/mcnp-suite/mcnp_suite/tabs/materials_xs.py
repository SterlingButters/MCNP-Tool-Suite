"""The cross-section explorer (Materials tab): what the ticked cells are made of.

Which materials: the cells ticked in Cell assignments, each material at the density of
its cells (a material used at two densities is two curves), so the macroscopic Σ / mean
free path λ is the one the problem sees.

Which nuclides: the Nuclides picker, in the explorer. It lists the constituents of the
plotted materials (one entry per cross-section table: the same table is the same σ in
any material), ordered by their share of a material's total Σ (averaged over lethargy),
and starts with the few that make most of it (per material: the largest, until 80 % or
four); add or remove any.

Line styles (one per reaction) are keyed under the reaction toggles; the figure's own
legend lists the nuclides by element and the materials, and a click hides one.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from dash import Input, Output, State, callback, dcc, html, no_update

from ..nucdata import ace, resolve, xsdir, xsview
from ..nucdata.elements import symbol
from ..ui import plots
from ..ui import widgets
from ..ui.widgets import GRAPH_CONFIG, HIDE, SHOW
from .parameterization import deck_model

VIEW = "view-Materials"            # the Materials tab's view (app.py)

SECONDARY = [{"label": "Σ macroscopic", "value": "sigma"},
             {"label": "λ mean free path", "value": "mfp"}]
TOP_SHARE, TOP_COUNT = 0.8, 4


def line_key(reactions) -> html.Div:
    """The reactions' line styles, drawn as the figure draws them."""
    items = []
    for r in reactions:
        dash = plots.DASH_SVG.get(plots.DASH.get(r, "solid"), "")
        items.append(html.Span([
            html.Img(src="data:image/svg+xml;utf8," + (
                "<svg xmlns='http://www.w3.org/2000/svg' width='34' height='8'>"
                "<line x1='1' y1='4' x2='33' y2='4' stroke='%23999' stroke-width='1.6'"
                + (f" stroke-dasharray='{dash}'" if dash else "") + "/></svg>"),
                     className="xs-key-line"),
            html.Span(r)], className="xs-key-item"))
    return html.Div(items, className="xs-key")


def section():
    """The Cross sections section of the Materials tab."""
    def block(kind, title, reactions):
        return html.Div([
            html.Div([html.Div(title, className="subhead"),
                      dcc.Checklist(id=f"xs-{kind}-reactions", inline=True, className="chips",
                                    options=list(reactions), value=list(reactions))],
                     className="plot-head"),
            line_key(reactions),
            dcc.Graph(id=f"xs-{kind}-plot", config=GRAPH_CONFIG),
        ], id=f"xs-{kind}-block", style=HIDE)
    return widgets.section(
        "Cross-section explorer",
        html.Div(id="xs-hint", className="hint"),
        html.Div([
            html.Span("Nuclides", className="muted"),
            dcc.Dropdown(id="xs-nuclides", multi=True, options=[], value=[],
                         placeholder="nuclides to draw (σ): none", className="xs-nuclides grow"),
        ], className="row controls"),
        html.Div([
            html.Span("Right axis", className="muted"),
            dcc.RadioItems(id="xs-secondary", options=SECONDARY, value="sigma",
                           inline=True, className="segmented"),
        ], className="row controls"),
        block("n", "Neutron", ace.NEUTRON_REACTIONS),
        block("p", "Photon", ace.PHOTON_REACTIONS),
        html.Div(id="xs-notes", className="hint"),
        dcc.Store(id="xs-plotted"),
        id="xs-section", style=HIDE, className="xs-explorer")


# ============================================================================ model
def _density_text(rho) -> str:
    return "no density" if rho is None else (f"{-rho:g} g/cm³" if rho < 0
                                             else f"{rho:g} atoms/b·cm")


def plotted(model: dict, cells) -> List[dict]:
    """The ticked cells' materials, one per (material, density): {mat, rho, cells}."""
    want = set(cells or [])
    out: Dict[tuple, dict] = {}
    for m in (model or {}).get("materials", []):
        for u in m.get("used_in", []):
            if u["cell"] in want:
                key = (m["id"], u["rho"])
                out.setdefault(key, {"mat": m["id"], "rho": u["rho"], "cells": []})
                out[key]["cells"].append(u["cell"])
    return list(out.values())


def _label(p: dict, many_densities: bool) -> Tuple[str, str]:
    """(legend name, hover detail) of a plotted material."""
    cells = p["cells"]
    where = f"cell{'s' if len(cells) > 1 else ''} " + ", ".join(map(str, cells[:6])) + \
        ("…" if len(cells) > 6 else "")
    name = f"M{p['mat']}" + (f" · {_density_text(p['rho'])}" if many_densities else "")
    return name, f"{_density_text(p['rho'])}, {where}"


def _xs(model, key):
    return xsview.effective(xsdir.load(key["path"]), model) if key else None


def _material(model, mid):
    return next((m for m in (model or {}).get("materials", []) if m["id"] == mid), None)


def _neutron(model) -> bool:
    return resolve.BY_KEY["neutron"] in resolve.needed(model.get("mode", ["n"]))


def _photon(model) -> bool:
    return resolve.BY_KEY["photon"] in resolve.needed(model.get("mode", ["n"]))


def curves(model: dict, xs, entry: dict):
    """(leaves, N, neutron Curves | None, photon Curves | None) of one plotted material."""
    m = _material(model, entry["mat"])
    if m is None:
        return [], None, None, None
    leaves, _ = xsview.constituents(m, model, xs)
    N = xsview.number_densities(leaves, entry["rho"])
    cn = xsview.neutron_curves(leaves, N, xs) if _neutron(model) else None
    cp = xsview.photon_curves(m, model, leaves, N, xs) if _photon(model) else None
    return leaves, N, cn, cp


def choices(model: dict, xs, entries: List[dict]) -> Tuple[list, Dict[tuple, list]]:
    """The Nuclides options (most of a material's Σ first) and, per material, its top
    constituents (the default picks). Keys: the neutron table's name; for a problem
    without neutrons, the element ("Z26")."""
    best: Dict[str, Tuple[float, str, list]] = {}
    tops: Dict[tuple, list] = {}
    for e in entries:
        leaves, N, cn, cp = curves(model, xs, e)
        if N is None:
            continue
        items = []
        if cn is not None:
            ids = {l.id: (l, i) for i, l in enumerate(leaves)}
            for lid, label, d in cn.micro:
                l, i = ids[lid]
                k = xsview.neutron_key(l)
                if k:
                    items.append((k, float(N[i]), d, label))
        elif cp is not None:
            NZ: Dict[str, float] = {}
            for i, l in enumerate(leaves):
                NZ[f"Z{l.za // 1000}"] = NZ.get(f"Z{l.za // 1000}", 0.0) + float(N[i])
            items = [(zid, NZ.get(zid, 0.0), d, label) for zid, label, d in cp.micro]
        share = xsview.shares([(k, n, d) for k, n, d, _ in items], loglog=cn is None)
        ranked = sorted(items, key=lambda it: -share.get(it[0], 0.0))
        picked, cum = [], 0.0
        for k, _n, _d, _label in ranked:
            if cum >= TOP_SHARE or len(picked) >= TOP_COUNT:
                break
            picked.append(k)
            cum += share.get(k, 0.0)
        tops[(e["mat"], e["rho"])] = picked
        for k, _n, _d, label in items:
            s = share.get(k, 0.0)
            if k not in best or s > best[k][0]:
                best[k] = (s, label, [])
            best[k][2].append(f"M{e['mat']}")
    labels = {}
    for k, (s, label, mats) in best.items():
        labels.setdefault(label, []).append(k)
    opts = []
    for k, (s, label, mats) in sorted(best.items(), key=lambda kv: -kv[1][0]):
        name = label if len(labels[label]) == 1 else f"{label} (.{k.split('.')[-1]})"
        where = ", ".join(dict.fromkeys(mats))
        opts.append({"label": f"{name} · {100 * s:.3g} % of Σ in {where}", "value": k,
                     "search": f"{name} {k} {where}"})
    return opts, tops


# ============================================================================ callbacks
@callback(Output("xs-nuclides", "options"), Output("xs-nuclides", "value"),
          Output("xs-plotted", "data"), Output("xs-hint", "children"),
          Output("xs-section", "style"),
          Input("ca-table", "selected_rows"), Input("ca-table", "data"),
          State("editor", "value"), State("study-preview", "value"), Input("xsdir-key", "data"),
          State("xs-nuclides", "value"), State("xs-plotted", "data"), Input(VIEW, "data"), prevent_initial_call=True)
def xs_choose(sel_rows, rows, text_, preview_, key, picked, before, _view):
    """The nuclides of the selected cells' materials to plot."""
    model = deck_model(text_, preview_)
    if not (model or {}).get("materials"):
        return [], [], [], None, HIDE
    cells = [rows[i]["cell"] for i in sel_rows or [] if i < len(rows or [])]
    entries = plotted(model, cells)
    if key is None:
        return [], [], entries, ("Load an xsdir (Cross-section data, above) to plot "
                                 "cross sections."), SHOW
    if not entries:
        hint = ("Tick cells in Cell assignments: their materials are plotted at their "
                "cells' densities." if not cells else
                "The ticked cells are void: tick cells with a material.")
        return [], [], entries, hint, SHOW
    xs = _xs(model, key)
    opts, tops = choices(model, xs, entries)
    valid = {o["value"] for o in opts}
    old = {(b["mat"], b["rho"]) for b in before or []}
    value = [k for k in picked or [] if k in valid]
    for e in entries:                        # a newly plotted material: its top ones
        if (e["mat"], e["rho"]) not in old:
            value += [k for k in tops.get((e["mat"], e["rho"]), []) if k not in value]
    return opts, value, entries, None, SHOW


@callback(Output("xs-n-block", "style"), Output("xs-n-plot", "figure"),
          Output("xs-p-block", "style"), Output("xs-p-plot", "figure"),
          Output("xs-notes", "children"),
          Input("xs-plotted", "data"), Input("xs-nuclides", "value"),
          Input("xs-n-reactions", "value"), Input("xs-p-reactions", "value"),
          Input("xs-secondary", "value"),
          State("editor", "value"), State("study-preview", "value"), State("xsdir-key", "data"), prevent_initial_call=True)
def xs_draw(entries, picked, n_rx, p_rx, secondary, text_, preview_, key):
    """The picked nuclides' cross sections (neutron and photon)."""
    model = deck_model(text_, preview_)
    if not entries or key is None or not model:
        return HIDE, no_update, HIDE, no_update, None
    xs = _xs(model, key)
    picked = set(picked or [])
    many = {}
    for e in entries:
        many[e["mat"]] = many.get(e["mat"], 0) + 1
    n_micro, n_macro, p_micro, p_macro, notes = {}, [], {}, [], []
    groups: Dict[str, str] = {}
    picked_Z = set()
    for e in entries:
        leaves, N, cn, cp = curves(model, xs, e)
        label = _label(e, many[e["mat"]] > 1)
        if N is None:
            notes.append(f"M{e['mat']}: no density, so no macroscopic curves")
        by_id = {l.id: l for l in leaves}
        if cn is not None:
            for lid, lab, d in cn.micro:
                k = xsview.neutron_key(by_id[lid])
                if k in picked:
                    n_micro.setdefault(k, (k, lab, d))
                    groups[k] = symbol(by_id[lid].za // 1000)
                    picked_Z.add(f"Z{by_id[lid].za // 1000}")
            if cn.macro is not None and N is not None:
                n_macro.append((label, cn.macro))
            notes += [f"M{e['mat']}: {n}" for n in cn.notes]
        if cp is not None:
            for zid, lab, d in cp.micro:
                if zid in picked or zid in picked_Z:
                    p_micro.setdefault(zid, (zid, lab, d))
                    groups[zid] = lab
            if cp.macro is not None and N is not None:
                p_macro.append((label, cp.macro))
            notes += [f"M{e['mat']}: {n}" for n in cp.notes]
    rev = "xs:" + ",".join(f"{e['mat']}@{e['rho']}" for e in entries)
    n_style, n_fig, p_style, p_fig = HIDE, no_update, HIDE, no_update
    if _neutron(model):
        n_fig = plots.xs_figure(list(n_micro.values()), n_macro, n_rx or [],
                                secondary, revision=rev, groups=groups)
        n_style = SHOW
    if _photon(model):
        p_fig = plots.xs_figure(list(p_micro.values()), p_macro, p_rx or [],
                                secondary, revision=rev, groups=groups)
        p_style = SHOW
    return n_style, n_fig, p_style, p_fig, " · ".join(dict.fromkeys(notes)) or None
