"""The Data tab's views of one nuclide (the chart's "Data for"): Decay, Reactions, Excited
states, Isomer branching, Fission yields. The physics is ``nucdata.nuclide_data``; the
emission spectra are the Bateman tab's (``bateman.figure``)."""
from __future__ import annotations

import math

from dash import Input, Output, State, callback, dcc, html, no_update

from ..nucdata import nuclide_data as ND
from ..source import decay
from ..ui import plots, themes, widgets
from ..ui.widgets import GRAPH_CONFIG, HIDE, SHOW, table

VIEW = "view-Data"

MODE_COLUMNS = [{"name": "Mode", "id": "mode"}, {"name": "Branching", "id": "br"},
                {"name": "Daughter", "id": "daughter"}, {"name": "Q (MeV)", "id": "q"}]
RX_COLUMNS = [{"name": "Reaction", "id": "reaction"}, {"name": "Product", "id": "product"},
              {"name": "Q (MeV)", "id": "q"}, {"name": "Threshold (MeV)", "id": "threshold"},
              {"name": "Product t½", "id": "hl"}, {"name": "Isomers", "id": "isomers"},
              {"name": "Thermal (b)", "id": "s_th"}, {"name": "14 MeV (b)", "id": "s_14"}]
LEVEL_COLUMNS = [{"name": "State", "id": "name"}, {"name": "Energy (keV)", "id": "e"},
                 {"name": "Jπ", "id": "jp"}, {"name": "Half-life", "id": "hl"},
                 {"name": "Decays", "id": "modes"}]
YIELD_COLUMNS = [{"name": "Product", "id": "product"}]           # + one per energy


def sections():
    """Decay, Reactions, Excited states, Isomer branching, Fission yields."""
    return [
        widgets.section(
            "Decay",
            html.Div(id="da-decay-head"),
            table("da-modes", MODE_COLUMNS, fit=True, compact=True, page_action="none",
                  style_cell_conditional=[{"if": {"column_id": c}, "width": w} for c, w in (
                      ("mode", "25%"), ("br", "25%"), ("daughter", "25%"), ("q", "25%"))]),
            dcc.Graph(id="da-lines", config=GRAPH_CONFIG, style=HIDE),
            html.Div("Emissions per decay (per Bq): photon and electron lines and the β "
                     "continuum (UKAEA decay_2012 lines; spectra as the Bateman tab computes "
                     "them). Modes, Q values, spins and mean energies: ENDF/B-VIII.0.",
                     className="hint"),
            id="da-decay-section"),
        widgets.section(
            "Reactions",
            html.Div(id="da-rx-head", className="muted"),
            table("da-rx", RX_COLUMNS, fit=True, compact=True, page_action="none",
                  sort_action="native",
                  style_cell_conditional=[{"if": {"column_id": c}, "width": w} for c, w in (
                      ("reaction", "10%"), ("product", "10%"), ("q", "10%"),
                      ("threshold", "14%"), ("hl", "13%"), ("isomers", "23%"),
                      ("s_th", "10%"), ("s_14", "10%"))]),
            html.Div("Q from AME2020 atomic masses (an isomer's: its ground state's + its "
                     "excitation energy); the threshold is the lab-frame neutron energy, "
                     "−Q (Σm before + Σm after) / 2 m_target. Thermal, 14 MeV: the cross "
                     "section σ (barns) in the loaded xsdir's table for the nuclide, at "
                     "0.0253 eV and 14 MeV (blank: no table, or the reaction isn't in it).",
                     className="hint"),
            html.Div("Q calculator", className="subhead top-gap"),
            html.Div([
                dcc.Input(id="da-rx-calc", debounce=True, className="grow mono",
                          placeholder="Li-6(n,t)He-4 · U-238(n,γ) · n + B-10 -> a + Li-7"),
            ], className="row"),
            html.Div(id="da-rx-result", className="muted"),
            id="da-rx-section"),
        widgets.section(
            "Excited states",
            dcc.Graph(id="da-levels", config=GRAPH_CONFIG, style=HIDE),
            table("da-levels-table", LEVEL_COLUMNS, fit=True, compact=True, page_action="none",
                  style_cell_conditional=[{"if": {"column_id": c}, "width": w} for c, w in (
                      ("name", "16%"), ("e", "16%"), ("jp", "10%"), ("hl", "18%"),
                      ("modes", "40%"))]),
            html.Div("The ground state and the isomers of the nuclide's mass and charge that "
                     "the ENDF/B-VIII.0 decay sublibrary has (excitation energy: MF1 ELIS; "
                     "spin and parity: MF8).", className="hint"),
            id="da-levels-section"),
        widgets.section(
            "Isomer branching",
            dcc.Graph(id="da-branch", config=GRAPH_CONFIG, style=HIDE),
            html.Div(id="da-branch-note"),
            html.Div("The share of a reaction that ends in each state of its residual, by "
                     "incident energy (ENDF/B-VIII.0 incident-neutron MF9 / MF10, for 100 "
                     "targets). A reaction whose residual has a long-lived isomer but no data "
                     "here goes entirely to the ground state — in depletion too (Bateman › "
                     "Irradiate the deck).", className="hint"),
            id="da-branch-section"),
        widgets.section(
            "Fission yields",
            html.Div(id="da-yield-head", className="muted"),
            dcc.Graph(id="da-yields", config=GRAPH_CONFIG, style=HIDE),
            html.Div("Largest cumulative yields", className="subhead top-gap"),
            table("da-yield-top", YIELD_COLUMNS, fit=True, compact=True, page_action="none"),
            html.Div("Chain yield: the independent yields of a mass number summed (per "
                     "fission, before delayed-neutron emission); cumulative: a product made "
                     "directly or by the decay of its precursors (ENDF/B-VIII.0 NFY and SFY).",
                     className="hint"),
            id="da-yields-section"),
    ]


def _themed() -> dict:
    c = themes.figure_colors()
    return {"plot_bgcolor": c["plot_bgcolor"], "paper_bgcolor": c["paper_bgcolor"],
            "font": c["font"]}


def _axis(**kw) -> dict:
    return {**themes.figure_colors()["_axis"], **kw}


def _g(v, d=4):
    return "" if v is None else f"{v:.{d}g}"


# ============================================================================ Decay
@callback(Output("da-decay-head", "children"), Output("da-modes", "data"),
          Output("da-lines", "figure"), Output("da-lines", "style"),
          Input("da-focus", "value"), prevent_initial_call=True)
def decay_view(n):
    """The nuclide's half-life, spin, modes (branching, daughter, Q), mean energies and
    emission spectrum per decay."""
    if not n:
        return html.Div("Click a nuclide on the chart.", className="muted"), [], no_update, HIDE
    d = ND.decay_modes(n)
    st = ND.state_data().get(n) or {}
    jp = ND.jp(st.get("j"), st.get("p"))
    if d["stable"]:
        return html.Div(f"{n} ({jp}) is stable."), [], no_update, HIDE
    light, em, heavy = d["mean"]
    head = [html.Div(f"{n} ({jp}): t½ {ND.hl_text(d['hl'])}, λ = "
                     f"{math.log(2) / d['hl']:.4g} /s"),
            html.Div(f"Mean energy per decay: {light:.4g} MeV light particles (β, e⁻), "
                     f"{em:.4g} MeV electromagnetic (γ, x), {heavy:.4g} MeV heavy (α, recoil)",
                     className="muted")]
    rows = [{"mode": m["mode"], "br": f"{100 * m['br']:.4g} %", "daughter": m["daughter"],
             "q": _g(m["q"], 6)} for m in d["modes"]]
    from .bateman import figure as lines_figure
    lam = decay.decay_constant(n)
    fig, style = no_update, HIDE
    if lam > 0:
        try:
            em_ = decay.emissions({n: 1.0 / lam}, ["p", "e", "f", "a"])
            comps = decay.components({k: v for k, v in em_.items() if v.rate > 0}, "lines")
            if comps:
                fig = lines_figure(comps)
                fig["layout"]["yaxis"]["title"] = {"text": "per decay (lines) · per decay/MeV"}
                style = SHOW
        except (ValueError, KeyError):
            pass
    return head, rows, fig, style


# ============================================================================ Reactions
@callback(Output("da-rx-head", "children"), Output("da-rx", "data"),
          Input("da-focus", "value"), Input("xsdir-key", "data"), prevent_initial_call=True)
def reactions_view(n, key):
    """The nuclide's neutron reactions: product, Q, threshold, isomers, σ."""
    if not n:
        return "", []
    X = None
    if key:
        from ..nucdata import xsdir
        try:
            X = xsdir.load(key["path"])
        except (OSError, ValueError):
            X = None
    rows = ND.neutron_reactions(n, X)
    has = any(r["in_table"] for r in rows)
    head = (f"Neutrons on {n}" + ("" if X is None else
                                   " · σ from the loaded xsdir" if has else
                                   " · no neutron table for it in the loaded xsdir"))
    return head, [{"reaction": r["reaction"], "product": r["product"], "q": _g(r["q"], 5),
                   "threshold": "" if r["threshold"] is None else
                   ("0" if r["threshold"] == 0 else _g(r["threshold"], 5)),
                   "hl": ND.hl_text(r["product_hl"]) if r["product_hl"] is not None else "",
                   "isomers": r["isomers"], "s_th": _g(r["s_th"]), "s_14": _g(r["s_14"])}
                  for r in rows]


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
          Output("da-levels-table", "data"), Input("da-focus", "value"),
          prevent_initial_call=True)
def levels_view(n):
    """The ground state and isomers: a level diagram and their table."""
    if not n:
        return no_update, HIDE, []
    sts = ND.states(n)
    rows = [{"name": s["name"], "e": "0" if s["e"] == 0 else f"{s['e']:.6g}", "jp": s["jp"],
             "hl": ND.hl_text(s["hl"]), "modes": s["modes"]} for s in sts]
    return level_figure(sts, n), SHOW, rows


def level_figure(sts, focus) -> dict:
    """Each state as a level at its energy (keV); IT drawn as an arrow down."""
    pc = themes.plot_colors()
    c = plots.SERIES
    traces, notes = [], []
    top = max((s["e"] for s in sts), default=0.0) or 1.0
    for k, s in enumerate(sts):
        col = c[1] if s["name"] == focus else pc["ink"]
        traces.append({"type": "scatter", "mode": "lines", "x": [0, 1], "y": [s["e"], s["e"]],
                       "line": {"color": col, "width": 3 if s["name"] == focus else 2},
                       "hovertemplate": f"{s['name']} · {s['e']:.6g} keV · {s['jp']} · "
                                        f"{ND.hl_text(s['hl'])}<extra></extra>",
                       "showlegend": False})
        notes.append({"x": 1.02, "y": s["e"], "xanchor": "left", "showarrow": False,
                      "text": f"<b>{s['name']}</b>  {s['e']:.4g} keV  {s['jp']}  "
                              f"{ND.hl_text(s['hl'])}", "font": {"size": 11}})
        if "IT" in s["modes"] and k > 0:
            notes.append({"x": 0.3 + 0.1 * k, "y": sts[k - 1]["e"], "ax": 0.3 + 0.1 * k,
                          "ay": s["e"], "xref": "x", "yref": "y", "axref": "x", "ayref": "y",
                          "showarrow": True, "arrowhead": 2, "arrowcolor": c[2],
                          "text": ""})
            notes.append({"x": 0.32 + 0.1 * k, "y": (s["e"] + sts[k - 1]["e"]) / 2,
                          "xanchor": "left", "showarrow": False, "text": "IT",
                          "font": {"size": 10, "color": c[2]}})
    return {"data": traces, "layout": {
        "height": 120 + 60 * len(sts), "margin": {"l": 60, "r": 260, "t": 12, "b": 12},
        "xaxis": _axis(visible=False, range=[0, 1.02]),
        "yaxis": _axis(title={"text": "excitation (keV)"}, range=[-0.06 * top, 1.1 * top],
                       zeroline=False),
        "annotations": notes, **_themed()}}


# ============================================================================ branching
@callback(Output("da-branch", "figure"), Output("da-branch", "style"),
          Output("da-branch-note", "children"), Input("da-focus", "value"),
          prevent_initial_call=True)
def branch_view(n):
    """ENDF's isomeric branching of the nuclide's reactions, and the gaps."""
    if not n:
        return no_update, HIDE, None
    br = ND.branching(n)
    gaps = ND.gaps(n)
    note = []
    if gaps:
        note.append(html.Div(
            "No branching in ENDF/B-VIII.0 (all to the ground state): " + "; ".join(
                f"{g['reaction']} → {g['residual']} (not {', '.join(g['isomers'])})"
                for g in gaps), className="warn"))
    if not br:
        if not gaps:
            note.append(html.Div(f"No reaction of {n} (capture, (n,2n), (n,p), (n,α), (n,np), "
                                 "(n,3n)) leads to an isomer living a minute or more.",
                                 className="muted"))
        return no_update, HIDE, note
    from bateman.reactions import CHANNELS
    traces, k = [], 0
    for mt, d in sorted(br.items()):
        lab = ND._label(CHANNELS[mt].label) if mt in CHANNELS else f"MT {mt}"
        for prod, f in sorted(d["to"].items()):
            traces.append({"type": "scatter", "mode": "lines", "x": d["E"], "y": f,
                           "name": f"{lab} → {prod}",
                           "line": {"color": plots.SERIES[k % len(plots.SERIES)], "width": 2},
                           "hovertemplate": f"{lab} → {prod}<br>%{{x:.4g}} eV: %{{y:.3f}}"
                                            "<extra></extra>"})
            k += 1
    fig = {"data": traces, "layout": {
        "height": 320, "margin": {"l": 60, "r": 12, "t": 36, "b": 44},
        "xaxis": _axis(type="log", title={"text": "incident neutron energy (eV)"}),
        "yaxis": _axis(title={"text": "fraction of the reaction"}, range=[0, 1.05]),
        "legend": {"orientation": "h", "x": 0, "y": 1.02, "yanchor": "bottom",
                   "font": {"size": 10}}, **_themed()}}
    return fig, SHOW, note


# ============================================================================ yields
@callback(Output("da-yield-head", "children"), Output("da-yields", "figure"),
          Output("da-yields", "style"), Output("da-yield-top", "data"),
          Output("da-yield-top", "columns"), Input("da-focus", "value"),
          prevent_initial_call=True)
def yields_view(n):
    """The nuclide's fission yields: chain yields by mass number per incident energy, and
    the largest cumulative yields."""
    if not n:
        return "", no_update, HIDE, [], YIELD_COLUMNS
    y = ND.fission_yields(n)
    if y is None:
        return (f"No fission yields for {n}: ENDF/B-VIII.0 has them for "
                + ", ".join(ND.fissioners()) + "."), no_update, HIDE, [], YIELD_COLUMNS
    traces = []
    for k, ((lab, _e), ch) in enumerate(zip(y["energies"], y["chain"])):
        traces.append({"type": "scatter", "mode": "lines+markers", "x": list(ch),
                       "y": [100 * v for v in ch.values()], "name": lab,
                       "marker": {"size": 4}, "line": {"width": 1.6,
                                                       "color": plots.SERIES[k % 8]},
                       "hovertemplate": f"{lab}: A = %{{x}}, %{{y:.4g}} %<extra></extra>"})
    fig = {"data": traces, "layout": {
        "height": 340, "margin": {"l": 60, "r": 12, "t": 36, "b": 44},
        "xaxis": _axis(title={"text": "mass number A"}),
        "yaxis": _axis(type="log", title={"text": "chain yield (% per fission)"},
                       range=[-6, 1.2]),
        "legend": {"orientation": "h", "x": 0, "y": 1.02, "yanchor": "bottom"}, **_themed()}}
    cols = YIELD_COLUMNS + [{"name": f"{lab} (%)", "id": f"y{k}"}
                            for k, (lab, _e) in enumerate(y["energies"])]
    rows = [{"product": p, **{f"y{k}": f"{100 * v:.4g}" for k, v in enumerate(vals)}}
            for p, vals in y["top"]]
    kinds = ", ".join(lab for lab, _e in y["energies"])
    return f"{n}: yields per fission at {kinds}", fig, SHOW, rows, cols
