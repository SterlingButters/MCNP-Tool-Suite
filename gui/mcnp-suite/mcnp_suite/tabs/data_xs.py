"""The cross-section explorer (Data tab): what the material or the cells are made of.

Which materials: in New material mode, the material being built (at the density given here,
for Σ and λ; without one, σ only); in Deck cells mode, the picked cells' materials, each
at the density of its cells (a material used at two densities is two curves), so the
macroscopic Σ / mean free path λ is the one the problem sees.

Which nuclides: the Nuclides picker. It lists the constituents of the plotted materials (one
entry per cross-section table: the same table is the same σ in any material), ordered by
their share of a material's total Σ (averaged over lethargy). A new material plots all of
its nuclides; cells start with the few that make most of each material's Σ (the largest,
until 80 % or four) and the "Data for" nuclide; add or remove any.

Line styles (one per reaction) are keyed under the reaction toggles; the figure's own
legend lists the nuclides by element and the materials, and a click hides one.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from dash import Input, Output, State, callback, dcc, html, no_update

from .. import deck
from ..source import decay

from ..nucdata import ace, resolve, xsdir, xsview
from ..nucdata.elements import symbol
from ..ui import plots
from ..ui import widgets
from ..ui.widgets import GRAPH_CONFIG, HIDE, SHOW, num
from .parameterization import deck_model

VIEW = "view-Data"                 # the Data tab's view (app.py)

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
    """The Cross sections section of the Data tab."""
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
            html.Span([html.Span("Density (g/cm³)", className="muted"),
                       num("da-rho", None, "for Σ, λ", "110px", min=0)],
                      id="da-rho-box", className="row", style=HIDE),
        ], className="row wrap controls"),
        block("n", "Neutron", ace.NEUTRON_REACTIONS),
        block("p", "Photon", ace.PHOTON_REACTIONS),
        html.Div(id="xs-notes", className="hint"),
        dcc.Store(id="xs-plotted"),
        id="xs-section")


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
    zas: Dict[str, int] = {}
    for e in entries:
        leaves, N, cn, cp = curves(model, xs, e)
        items = []
        if cn is not None:
            ids = {l.id: (l, i) for i, l in enumerate(leaves)}
            for lid, label, d in cn.micro:
                l, i = ids[lid]
                k = xsview.neutron_key(l)
                if k:
                    items.append((k, float(N[i]) if N is not None else 1.0, d, label))
                    zas[k] = l.za
        elif cp is not None:
            NZ: Dict[str, float] = {}
            for i, l in enumerate(leaves):
                NZ[f"Z{l.za // 1000}"] = NZ.get(f"Z{l.za // 1000}", 0.0) + (
                    float(N[i]) if N is not None else l.atom_frac)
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
    return opts, tops, zas


# ============================================================================ the material
def material_text(rows, basis: str, rho, mode_line: str):
    """(a one-cell deck holding the new material as M1, at ``rho`` g/cm³ when given; whether
    every nuclide has a fraction — without, each counts the same: σ only, no Σ)."""
    from ..materials import matdb
    parts, complete = [], True
    for r in rows or []:
        n = decay.nuclide((r.get("nuclide") or "").strip())
        if not n:
            continue
        f = r.get("f")
        try:
            f = float(f) if f not in (None, "") and float(f) > 0 else None
        except (TypeError, ValueError):
            f = None
        complete = complete and f is not None
        parts.append((n, f))
    if not parts:
        raise ValueError("no nuclides")
    if complete:
        comp = matdb.decay_composition(parts, basis or "a", 0)
    else:
        comp = [{"zaid": matdb.zaid_of(n), "a": 1.0 / len(parts)} for n, _f in parts]
    rho_txt = f"-{float(rho):g}" if rho not in (None, "") and float(rho) > 0 else "-1"
    card = ["m1"] + [f"     {r['zaid']} {r['a']:.6e}" for r in comp]
    return "\n".join(["new material", f"1 1 {rho_txt} -1", "2 0 1", "", "1 so 1", "",
                      mode_line] + card) + "\n", complete


def _mode_line(text: str) -> str:
    m = deck.parse(text or "").get("mode") or ["n"]
    return "mode " + " ".join(m)


def _focus_za(n: str) -> int | None:
    from ..nucdata import nuclide_data
    try:
        Z, A, iso = nuclide_data.za(n)
    except (AttributeError, ValueError):
        return None
    return Z * 1000 + A + {"": 0, "m": 400, "n": 500}.get(iso, 400)


# ============================================================================ callbacks
@callback(Output("xs-nuclides", "options"), Output("xs-nuclides", "value"),
          Output("xs-plotted", "data"), Output("xs-hint", "children"),
          Output("xs-section", "style"), Output("da-rho-box", "style"),
          Input("da-mode", "value"), Input("da-parts", "data"), Input("da-basis", "value"),
          Input("da-rho", "value"), Input("da-cells", "value"), Input("da-focus", "value"),
          Input("xsdir-key", "data"), Input(VIEW, "data"),
          State("editor", "value"), State("study-preview", "value"),
          State("xs-nuclides", "value"), State("xs-plotted", "data"), prevent_initial_call=True)
def xs_choose(mode, prows, basis, rho, cells, focus, key, _view, text_, preview_, picked,
              before):
    """The materials to plot (the new one, or the picked cells') and their nuclides."""
    rho_box = SHOW if mode != "cells" else HIDE
    synth = None
    if mode != "cells":
        if not any((r.get("nuclide") or "").strip() for r in prows or []):
            return [], [], None, "Add nuclides (chart or table) to plot their σ.", SHOW, rho_box
        try:
            synth, complete = material_text(prows, basis, rho, _mode_line(text_))
        except (ValueError, KeyError) as e:
            return [], [], None, f"✕ {e}", SHOW, rho_box
        model = deck.parse(synth)
        has_rho = complete and rho not in (None, "") and float(rho) > 0
        entries = [{"mat": 1, "rho": -float(rho) if has_rho else None, "cells": [1]}]
    else:
        model = deck_model(text_, preview_)
        entries = plotted(model, cells)
    if key is None:
        return [], [], None, ("Load an xsdir (Materials › Nuclear data) to plot cross "
                              "sections."), SHOW, rho_box
    if not entries:
        hint = ("Pick cells in Constituents: their materials are plotted at their cells' "
                "densities." if not cells else "The picked cells are void.")
        return [], [], None, hint, SHOW, rho_box
    xs = _xs(model, key)
    opts, tops, zas = choices(model, xs, entries)
    valid = {o["value"] for o in opts}
    if mode != "cells":
        value = [o["value"] for o in opts][:12]
    else:
        prev = (before or {}).get("entries") or []
        old = {(b["mat"], b["rho"]) for b in prev}
        value = [k for k in picked or [] if k in valid]
        for e in entries:                      # a newly plotted material: its top ones
            if (e["mat"], e["rho"]) not in old:
                value += [k for k in tops.get((e["mat"], e["rho"]), []) if k not in value]
        fz = _focus_za(focus) if focus else None
        value += [k for k, z in zas.items() if z == fz and k not in value]
    hint = None
    if mode != "cells":
        if not complete:
            hint = "σ of the material's nuclides; give each a fraction for its Σ."
        elif rho in (None, ""):
            hint = "σ of the material's nuclides; give a density for its Σ and mean free path."
    return opts, value, {"entries": entries, "synth": synth}, hint, SHOW, rho_box


@callback(Output("xs-n-block", "style"), Output("xs-n-plot", "figure"),
          Output("xs-p-block", "style"), Output("xs-p-plot", "figure"),
          Output("xs-notes", "children"),
          Input("xs-plotted", "data"), Input("xs-nuclides", "value"),
          Input("xs-n-reactions", "value"), Input("xs-p-reactions", "value"),
          Input("xs-secondary", "value"),
          State("editor", "value"), State("study-preview", "value"), State("xsdir-key", "data"),
          prevent_initial_call=True)
def xs_draw(plotted_, picked, n_rx, p_rx, secondary, text_, preview_, key):
    """The picked nuclides' cross sections (neutron and photon)."""
    entries = (plotted_ or {}).get("entries")
    synth = (plotted_ or {}).get("synth")
    model = deck.parse(synth) if synth else deck_model(text_, preview_)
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
        label = ("new material", "") if synth else _label(e, many[e["mat"]] > 1)
        if N is None and not synth:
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
            notes += [f"{'new material' if synth else 'M' + str(e['mat'])}: {n}"
                      for n in cn.notes]
        if cp is not None:
            for zid, lab, d in cp.micro:
                if zid in picked or zid in picked_Z:
                    p_micro.setdefault(zid, (zid, lab, d))
                    groups[zid] = lab
            if cp.macro is not None and N is not None:
                p_macro.append((label, cp.macro))
            notes += [f"{'new material' if synth else 'M' + str(e['mat'])}: {n}"
                      for n in cp.notes]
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
