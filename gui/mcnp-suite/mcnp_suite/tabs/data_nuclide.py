"""The Data tab's views of the nuclides ticked in Constituents (in the plotter): Decay,
Reactions, Excited states, Isomer branching, Fission yields — each for all the ticked
nuclides at once. The physics is ``nucdata.nuclide_data``; the emission lines are
``source.decay``'s."""
from __future__ import annotations

import math

from dash import Input, Output, callback, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..nucdata import nuclide_data as ND
from ..source import decay
from ..ui import plots, themes
from ..ui.widgets import GRAPH_CONFIG, HIDE, SHOW, table

MODE_COLUMNS = [{"name": "Nuclide", "id": "nuclide"}, {"name": "Jπ", "id": "jp"},
                {"name": "Half-life", "id": "hl"}, {"name": "Mode", "id": "mode"},
                {"name": "Branching", "id": "br"}, {"name": "Daughter", "id": "daughter"},
                {"name": "Q (MeV)", "id": "q"}, {"name": "Mean β, γ, α (MeV)", "id": "mean"}]
RX_COLUMNS = [{"name": "Target", "id": "target"}, {"name": "Reaction", "id": "reaction"},
              {"name": "Product", "id": "product"}, {"name": "Q (MeV)", "id": "q"},
              {"name": "Threshold (MeV)", "id": "threshold"}, {"name": "Product t½", "id": "hl"},
              {"name": "Isomers", "id": "isomers"}, {"name": "Thermal (b)", "id": "s_th"},
              {"name": "14 MeV (b)", "id": "s_14"}]
LEVEL_COLUMNS = [{"name": "State", "id": "name"}, {"name": "Energy (keV)", "id": "e"},
                 {"name": "Jπ", "id": "jp"}, {"name": "Half-life", "id": "hl"},
                 {"name": "Decays", "id": "modes"}]
YIELD_COLUMNS = [{"name": "Fissioning", "id": "fis"}, {"name": "Product", "id": "product"}]
NONE = "Tick nuclides in Constituents (Data tab) to see their data."
PARTICLE_DASH = {"photons": "solid", "electrons": "dot", "alphas": "dash", "positrons": "dashdot"}


def _w(cols):
    return [{"if": {"column_id": c}, "width": w} for c, w in cols]


def views() -> list:
    """Decay, Reactions, Excited states, Isomer branching, Fission yields (one shown)."""
    return [
        html.Div([
            html.Div(id="da-decay-head", className="muted"),
            table("da-modes", MODE_COLUMNS, fit=True, compact=True, page_action="none",
                  style_cell_conditional=_w((("nuclide", "11%"), ("jp", "7%"), ("hl", "11%"),
                                             ("mode", "11%"), ("br", "11%"),
                                             ("daughter", "13%"), ("q", "11%"),
                                             ("mean", "25%")))),
            dcc.Graph(id="da-lines", config=GRAPH_CONFIG, style=HIDE),
            html.Div("Emissions per decay of each ticked nuclide (UKAEA decay_2012 lines and "
                     "the computed β continua). Modes, Q values, spins and mean energies: "
                     "ENDF/B-VIII.0.", className="hint"),
        ], id="da-v-decay", className="da-view", style=HIDE),
        html.Div([
            html.Div([html.Span("Q calculator", className="muted"),
                      dcc.Input(id="da-rx-calc", debounce=True, className="grow mono",
                                placeholder="Li-6(n,t)He-4 · U-238(n,γ) · n + B-10 -> a + Li-7")],
                     className="row"),
            html.Div(id="da-rx-result", className="muted"),
            html.Div(id="da-rx-head", className="muted top-gap"),
            table("da-rx", RX_COLUMNS, fit=True, compact=True, page_action="none",
                  style_table={"maxHeight": "none"},
                  style_cell_conditional=_w((("target", "9%"), ("reaction", "9%"),
                                             ("product", "10%"), ("q", "10%"),
                                             ("threshold", "12%"), ("hl", "11%"),
                                             ("isomers", "19%"), ("s_th", "10%"),
                                             ("s_14", "10%")))),
            html.Div("Q from AME2020 atomic masses (an isomer's: its ground state's + its "
                     "excitation energy); the threshold is the lab-frame neutron energy, "
                     "−Q (Σm before + Σm after) / 2 m_target. Thermal, 14 MeV: the cross "
                     "section σ (barns) in the loaded xsdir's table for the nuclide, at "
                     "0.0253 eV and 14 MeV (blank: no table, or the reaction isn't in it).",
                     className="hint"),
        ], id="da-v-rx", className="da-view", style=HIDE),
        html.Div([
            dcc.Graph(id="da-levels", config=GRAPH_CONFIG, style=HIDE),
            table("da-levels-table", LEVEL_COLUMNS, fit=True, compact=True, page_action="none",
                  style_cell_conditional=_w((("name", "16%"), ("e", "16%"), ("jp", "10%"),
                                             ("hl", "18%"), ("modes", "40%")))),
            html.Div("The ground state and the isomers of each ticked nuclide's A and Z that the "
                     "ENDF/B-VIII.0 decay sublibrary has (excitation energy: MF1 ELIS; spin "
                     "and parity: MF8); IT drawn as an arrow down.", className="hint"),
        ], id="da-v-levels", className="da-view", style=HIDE),
        html.Div([
            dcc.Graph(id="da-branch", config=GRAPH_CONFIG, style=HIDE),
            html.Div(id="da-branch-note"),
            html.Div("The share of a reaction that ends in each state of its residual, by "
                     "incident energy (ENDF/B-VIII.0 incident-neutron MF9 / MF10, for 100 "
                     "targets). A reaction whose residual has a long-lived isomer but no data "
                     "here goes entirely to the ground state — in depletion too (Bateman › "
                     "Irradiate the deck).", className="hint"),
        ], id="da-v-branch", className="da-view", style=HIDE),
        html.Div([
            html.Div(id="da-yield-head", className="muted"),
            dcc.Graph(id="da-yields", config=GRAPH_CONFIG, style=HIDE),
            html.Div("Largest cumulative yields", className="subhead top-gap"),
            table("da-yield-top", YIELD_COLUMNS, fit=True, compact=True, page_action="none",
                  style_table={"maxHeight": "none"}),
            html.Div("Chain yield: the independent yields of a mass number summed (per "
                     "fission, before delayed-neutron emission); cumulative: a product made "
                     "directly or by the decay of its precursors (ENDF/B-VIII.0 NFY and SFY).",
                     className="hint"),
        ], id="da-v-yields", className="da-view", style=HIDE),
    ]


def _themed() -> dict:
    c = themes.figure_colors()
    return {"plot_bgcolor": c["plot_bgcolor"], "paper_bgcolor": c["paper_bgcolor"],
            "font": c["font"]}


def _axis(**kw) -> dict:
    return {**themes.figure_colors()["_axis"], **kw}


def _g(v, d=4):
    return "" if v is None else f"{v:.{d}g}"


def _active(view, mine):
    if view != mine:
        raise PreventUpdate


# ============================================================================ Decay
@callback(Output("da-decay-head", "children"), Output("da-modes", "data"),
          Output("da-lines", "figure"), Output("da-lines", "style"),
          Input("da-sel", "data"), Input("da-view-tab", "value"), prevent_initial_call=True)
def decay_view(sel, view):
    """The ticked nuclides' half-lives, spins, modes (branching, daughter, Q), mean energies
    and emission lines per decay."""
    _active(view, "decay")
    if not sel:
        return NONE, [], no_update, HIDE
    rows, traces = [], []
    for k, n in enumerate(sel):
        d = ND.decay_modes(n)
        st = ND.state_data().get(n) or {}
        jp = ND.jp(st.get("j"), st.get("p"))
        mean = " · ".join(f"{v:.4g}" for v in d["mean"]) if not d["stable"] else ""
        if d["stable"] or not d["modes"]:
            rows.append({"nuclide": n, "jp": jp, "hl": ND.hl_text(d["hl"]),
                         "mode": "stable" if d["stable"] else "", "br": "", "daughter": "",
                         "q": "", "mean": mean})
            continue
        for j, m in enumerate(d["modes"]):
            rows.append({"nuclide": n if j == 0 else "", "jp": jp if j == 0 else "",
                         "hl": ND.hl_text(d["hl"]) if j == 0 else "", "mode": m["mode"],
                         "br": f"{100 * m['br']:.4g} %", "daughter": m["daughter"],
                         "q": _g(m["q"], 6), "mean": mean if j == 0 else ""})
        traces += _line_traces(n, plots.SERIES[k % len(plots.SERIES)])
    head = f"{len(sel)} nuclide{'s' if len(sel) > 1 else ''}: " + ", ".join(sel[:12]) + \
        ("…" if len(sel) > 12 else "")
    if not traces:
        return head, rows, no_update, HIDE
    peak = max(max(t["y"][1::3]) for t in traces)
    fig = {"data": traces, "layout": {
        "height": 340, "margin": {"l": 60, "r": 12, "t": 40, "b": 44},
        "xaxis": _axis(type="log", title={"text": "Energy (MeV)"}),
        "yaxis": _axis(type="log", title={"text": "per decay"},
                       range=[math.log10(peak) - 8, math.log10(peak) + 0.3]),
        "legend": {"orientation": "h", "x": 0, "y": 1.02, "yanchor": "bottom",
                   "font": {"size": 10}}, **_themed()}}
    return head, rows, fig, SHOW


def _line_traces(n: str, color: str) -> list:
    """A nuclide's lines per decay as stems, one trace per particle (its colour)."""
    lam = decay.decay_constant(n)
    if lam <= 0:
        return []
    try:
        em = decay.emissions({n: 1.0 / lam}, ["p", "e", "a"])
    except (ValueError, KeyError):
        return []
    out = []
    for p, e in em.items():
        if not e.lines:
            continue
        name = decay.PARTICLES.get(p, p)
        xs, ys = [], []
        for E, r in sorted(e.lines.items()):
            xs += [E, E, None]
            ys += [1e-12, r, None]
        out.append({"type": "scatter", "mode": "lines", "x": xs, "y": ys,
                    "name": f"{n} {name}", "line": {"color": color, "width": 1.5,
                                                    "dash": PARTICLE_DASH.get(name, "solid")},
                    "hovertemplate": f"{n} {name}<br>%{{x:.6g}} MeV: %{{y:.4g}} per decay"
                                     "<extra></extra>"})
    return out


# ============================================================================ Reactions
@callback(Output("da-rx-head", "children"), Output("da-rx", "data"),
          Input("da-sel", "data"), Input("xsdir-key", "data"), Input("da-view-tab", "value"),
          prevent_initial_call=True)
def reactions_view(sel, key, view):
    """The ticked nuclides' neutron reactions: product, Q, threshold, isomers, σ."""
    _active(view, "rx")
    if not sel:
        return NONE, []
    X = None
    if key:
        from ..nucdata import xsdir
        try:
            X = xsdir.load(key["path"])
        except (OSError, ValueError):
            X = None
    rows, no_table = [], []
    for n in sel:
        rx = ND.neutron_reactions(n, X)
        if X is not None and not any(r["in_table"] for r in rx):
            no_table.append(n)
        for j, r in enumerate(rx):
            rows.append({"target": n if j == 0 else "", "reaction": r["reaction"],
                         "product": r["product"], "q": _g(r["q"], 5),
                         "threshold": "" if r["threshold"] is None else
                         ("0" if r["threshold"] == 0 else _g(r["threshold"], 5)),
                         "hl": ND.hl_text(r["product_hl"]) if r["product_hl"] is not None
                         else "", "isomers": r["isomers"], "s_th": _g(r["s_th"]),
                         "s_14": _g(r["s_14"])})
    head = "Neutrons on " + ", ".join(sel[:12]) + ("…" if len(sel) > 12 else "")
    if X is None:
        head += " · load an xsdir (Materials) for σ"
    elif no_table:
        head += " · no neutron table in the loaded xsdir for " + ", ".join(no_table[:8])
    return head, rows


@callback(Output("da-rx-result", "children"), Input("da-rx-calc", "value"),
          prevent_initial_call=True)
def q_calc(text):
    """Q and threshold of a typed reaction."""
    if not (text or "").strip():
        return ""
    try:
        r = ND.reaction(text)
    except ValueError as e:
        return html.Span(f"✕ {e}", className="err")
    kind = "exothermic" if r["q"] > 0 else "endothermic" if r["q"] < 0 else ""
    return html.Div([
        html.Span(r["text"], className="mono"),
        html.Span(f" · Q = {r['q']:.6g} MeV ({kind})" if kind else " · Q = 0"),
        html.Span(f" · threshold {r['threshold']:.6g} MeV (lab)" if r["threshold"] > 0
                  else "")])


# ============================================================================ Excited states
@callback(Output("da-levels", "figure"), Output("da-levels", "style"),
          Output("da-levels-table", "data"), Input("da-sel", "data"),
          Input("da-view-tab", "value"), prevent_initial_call=True)
def levels_view(sel, view):
    """The ground states and isomers of the ticked nuclides' A and Z: level schemes side by
    side, and their table."""
    _active(view, "levels")
    if not sel:
        return no_update, HIDE, []
    families, seen = [], set()
    for n in sel:
        sts = ND.states(n)
        key = sts[0]["name"] if sts else n
        if key not in seen:
            seen.add(key)
            families.append(sts)
    rows = [{"name": s["name"], "e": "0" if s["e"] == 0 else f"{s['e']:.6g}", "jp": s["jp"],
             "hl": ND.hl_text(s["hl"]), "modes": s["modes"]} for f in families for s in f]
    return level_figure(families[:6], set(sel)), SHOW, rows


def level_figure(families, ticked) -> dict:
    """Each family's states as levels at their energy (keV), side by side (one column per
    A and Z, its own scale); IT drawn as an arrow down."""
    pc = themes.plot_colors()
    c = plots.SERIES
    traces, notes = [], []
    n = len(families)
    for f, sts in enumerate(families):
        top = max((s["e"] for s in sts), default=0.0) or 1.0
        x0, x1 = f / n + 0.02, (f + 1) / n - 0.02
        for k, s in enumerate(sts):
            y = s["e"] / top
            col = c[1] if s["name"] in ticked else pc["ink"]
            traces.append({"type": "scatter", "mode": "lines", "x": [x0, x0 + 0.45 * (x1 - x0)],
                           "y": [y, y], "showlegend": False,
                           "line": {"color": col, "width": 3 if s["name"] in ticked else 2},
                           "hovertemplate": f"{s['name']} · {s['e']:.6g} keV · {s['jp']} · "
                                            f"{ND.hl_text(s['hl'])}<extra></extra>"})
            notes.append({"x": x0 + 0.47 * (x1 - x0), "y": y, "xanchor": "left",
                          "showarrow": False, "font": {"size": 10.5},
                          "text": f"<b>{s['name']}</b> {s['e']:.4g} keV<br>{s['jp']} · "
                                  f"{ND.hl_text(s['hl'])}"})
            if "IT" in s["modes"] and k > 0:
                xa = x0 + 0.1 * (x1 - x0) + 0.06 * (x1 - x0) * k
                notes.append({"x": xa, "y": sts[k - 1]["e"] / top, "ax": xa, "ay": y,
                              "xref": "x", "yref": "y", "axref": "x", "ayref": "y",
                              "showarrow": True, "arrowhead": 2, "arrowcolor": c[2],
                              "text": ""})
    return {"data": traces, "layout": {
        "height": 360, "margin": {"l": 20, "r": 12, "t": 12, "b": 12},
        "xaxis": _axis(visible=False, range=[0, 1]),
        "yaxis": _axis(visible=False, range=[-0.08, 1.15]),
        "annotations": notes, **_themed()}}


# ============================================================================ branching
@callback(Output("da-branch", "figure"), Output("da-branch", "style"),
          Output("da-branch-note", "children"), Input("da-sel", "data"),
          Input("da-view-tab", "value"), prevent_initial_call=True)
def branch_view(sel, view):
    """ENDF's isomeric branching of the ticked nuclides' reactions, and the gaps."""
    _active(view, "branch")
    if not sel:
        return no_update, HIDE, html.Div(NONE, className="muted")
    from bateman.reactions import CHANNELS
    traces, notes, k = [], [], 0
    for n in sel:
        gaps = ND.gaps(n)
        if gaps:
            notes.append(html.Div(
                f"{n}: no branching in ENDF/B-VIII.0 (all to the ground state) for " + "; ".join(
                    f"{g['reaction']} → {g['residual']} (not {', '.join(g['isomers'])})"
                    for g in gaps), className="warn"))
        for mt, d in sorted(ND.branching(n).items()):
            lab = ND._label(CHANNELS[mt].label) if mt in CHANNELS else f"MT {mt}"
            for prod, f in sorted(d["to"].items()):
                traces.append({"type": "scatter", "mode": "lines", "x": d["E"], "y": f,
                               "name": f"{n} {lab} → {prod}",
                               "line": {"color": plots.SERIES[k % len(plots.SERIES)],
                                        "width": 2},
                               "hovertemplate": f"{n} {lab} → {prod}<br>%{{x:.4g}} eV: "
                                                "%{y:.3f}<extra></extra>"})
                k += 1
    if not traces:
        if not notes:
            notes.append(html.Div("No reaction of these (capture, (n,2n), (n,p), (n,α), (n,np), "
                                  "(n,3n)) leads to an isomer living a minute or more.",
                                  className="muted"))
        return no_update, HIDE, notes
    fig = {"data": traces, "layout": {
        "height": 340, "margin": {"l": 60, "r": 12, "t": 40, "b": 44},
        "xaxis": _axis(type="log", title={"text": "incident neutron energy (eV)"}),
        "yaxis": _axis(title={"text": "fraction of the reaction"}, range=[0, 1.05]),
        "legend": {"orientation": "h", "x": 0, "y": 1.02, "yanchor": "bottom",
                   "font": {"size": 10}}, **_themed()}}
    return fig, SHOW, notes


# ============================================================================ yields
@callback(Output("da-yield-head", "children"), Output("da-yields", "figure"),
          Output("da-yields", "style"), Output("da-yield-top", "data"),
          Output("da-yield-top", "columns"), Input("da-sel", "data"),
          Input("da-view-tab", "value"), prevent_initial_call=True)
def yields_view(sel, view):
    """The ticked fissioning nuclides' chain yields by mass number per incident energy, and
    their largest cumulative yields."""
    _active(view, "yields")
    if not sel:
        return NONE, no_update, HIDE, [], YIELD_COLUMNS
    have = [(n, ND.fission_yields(n)) for n in sel]
    have = [(n, y) for n, y in have if y is not None]
    if not have:
        return (f"No fission yields for {', '.join(sel[:8])}: ENDF/B-VIII.0 has them for "
                + ", ".join(ND.fissioners()) + "."), no_update, HIDE, [], YIELD_COLUMNS
    traces, labels = [], []
    dash = ["solid", "dot", "dash", "dashdot"]
    for i, (n, y) in enumerate(have):
        for k, ((lab, _e), ch) in enumerate(zip(y["energies"], y["chain"])):
            labels.append(lab)
            traces.append({"type": "scatter", "mode": "lines+markers", "x": list(ch),
                           "y": [100 * v for v in ch.values()], "name": f"{n} {lab}",
                           "marker": {"size": 4},
                           "line": {"width": 1.6, "color": plots.SERIES[k % 8],
                                    "dash": dash[i % 4]},
                           "hovertemplate": f"{n} {lab}: A = %{{x}}, %{{y:.4g}} %"
                                            "<extra></extra>"})
    fig = {"data": traces, "layout": {
        "height": 360, "margin": {"l": 60, "r": 12, "t": 40, "b": 44},
        "xaxis": _axis(title={"text": "mass number A"}),
        "yaxis": _axis(type="log", title={"text": "chain yield (% per fission)"},
                       range=[-6, 1.2]),
        "legend": {"orientation": "h", "x": 0, "y": 1.02, "yanchor": "bottom"}, **_themed()}}
    labs = list(dict.fromkeys(labels))
    cols = YIELD_COLUMNS + [{"name": f"{lab} (%)", "id": f"y{k}"} for k, lab in enumerate(labs)]
    rows = []
    for n, y in have:
        lab_of = [lab for lab, _e in y["energies"]]
        for j, (p, vals) in enumerate(y["top"][:10]):
            rows.append({"fis": n if j == 0 else "", "product": p,
                         **{f"y{labs.index(lab)}": f"{100 * v:.4g}"
                            for lab, v in zip(lab_of, vals)}})
    none = [n for n in sel if n not in dict(have)]
    head = "Yields per fission of " + ", ".join(n for n, _ in have) + \
        (f" (none for {', '.join(none[:6])})" if none else "")
    return head, fig, SHOW, rows, cols
