"""The Data tab's views of the nuclides ticked in Constituents (in the plotter): Decay,
Reactions, Excited states, Isomer branching, Fission yields — each for all the ticked
nuclides at once. The physics is ``nucdata.nuclide_data``; the emission lines are
``source.decay``'s. Every table filters and sorts in a callback (``ui.tablequery``): rows
keep the numbers behind their text as ``_column``."""
from __future__ import annotations

import math

from dash import Input, Output, callback, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..nucdata import nuclide_data as ND
from ..source import decay
from ..ui import plots, tablequery as TQ, themes
from ..ui.widgets import GRAPH_CONFIG, HIDE, SHOW, table
from .bateman import PARTICLE_OPTS, figure as spectrum_figure

MODE_COLUMNS = [{"name": "Nuclide", "id": "nuclide"}, {"name": "Jπ", "id": "jp"},
                {"name": "Half-life", "id": "hl"}, {"name": "Mode", "id": "mode"},
                {"name": "Branching (%)", "id": "br"}, {"name": "Daughter", "id": "daughter"},
                {"name": "Q (MeV)", "id": "q"}, {"name": "β (MeV)", "id": "e_l"},
                {"name": "γ (MeV)", "id": "e_g"}, {"name": "α (MeV)", "id": "e_h"}]
RX_COLUMNS = [{"name": "Target", "id": "target"}, {"name": "Reaction", "id": "reaction"},
              {"name": "Product", "id": "product"}, {"name": "Q (MeV)", "id": "q"},
              {"name": "Threshold (MeV)", "id": "threshold"}, {"name": "Product t½", "id": "hl"},
              {"name": "Isomers", "id": "isomers"}, {"name": "Thermal (b)", "id": "s_th"},
              {"name": "14 MeV (b)", "id": "s_14"}]
LEVEL_COLUMNS = [{"name": "State", "id": "name"}, {"name": "Energy (keV)", "id": "e"},
                 {"name": "Jπ", "id": "jp"}, {"name": "Half-life", "id": "hl"},
                 {"name": "Decays", "id": "modes"}]
YIELD_KINDS = [{"label": "Chain (by A)", "value": "chain"},
               {"label": "Cumulative", "value": "cum"},
               {"label": "Independent", "value": "ind"}]
YIELD_PAGE = 100
NONE = "Tick nuclides in Constituents (Data tab) to see their data."
DASHES = ["solid", "dot", "dash", "dashdot", "longdash", "longdashdot"]
# how each table's columns filter and sort (tablequery)
QUERY = {
    "da-modes": dict(numbers=("br", "q", "e_l", "e_g", "e_h"), times=("hl",),
                     menus=("nuclide", "mode")),
    "da-rx": dict(numbers=("q", "threshold", "s_th", "s_14"), times=("hl",),
                  menus=("target", "reaction")),
    "da-levels-table": dict(numbers=("e",), times=("hl",), menus=("name",)),
}


def _w(cols):
    return [{"if": {"column_id": c}, "width": w} for c, w in cols]


def _qtable(id, columns, widths, **kw):
    """A table that filters and sorts in a callback, its menu filters' store, its rows'."""
    return html.Div([
        table(id, columns, fit=True, compact=True, page_action="none",
              filter_action="custom", filter_query="", sort_action="custom", sort_by=[],
              style_table={"maxHeight": "none"}, style_cell_conditional=_w(widths), **kw),
        dcc.Store(id=f"{id}-ddf"), dcc.Store(id=f"{id}-rows")])


def views() -> list:
    """Decay, Reactions, Excited states, Isomer branching, Fission yields (one shown)."""
    return [
        html.Div([
            _qtable("da-modes", MODE_COLUMNS, (
                ("nuclide", "10%"), ("jp", "6%"), ("hl", "12%"), ("mode", "9%"), ("br", "13%"),
                ("daughter", "14%"), ("q", "9%"), ("e_l", "9%"), ("e_g", "9%"),
                ("e_h", "9%"))),
            dcc.Checklist(id="da-particles", options=PARTICLE_OPTS, value=["p", "e", "f", "a"],
                          inline=True, className="chips left"),
            dcc.Graph(id="da-lines", config=GRAPH_CONFIG, style=HIDE),
            html.Div("What one decay of each ticked nuclide emits: lines as stems, β continua "
                     "per MeV (UKAEA decay_2012 lines and the computed continua); one colour "
                     "per particle, one line style per nuclide. Modes, Q values, spins and "
                     "mean energies: ENDF/B-VIII.0.", className="hint"),
        ], id="da-v-decay", className="da-view", style=HIDE),
        html.Div([
            html.Div([html.Span("Q calculator", className="muted"),
                      dcc.Input(id="da-rx-calc", debounce=True, className="grow mono",
                                placeholder="Li-6(n,t)He-4 · U-238(n,γ) · n + B-10 -> a + Li-7")],
                     className="row"),
            html.Div(id="da-rx-result", className="muted"),
            html.Div(id="da-rx-head", className="muted top-gap"),
            _qtable("da-rx", RX_COLUMNS, (
                ("target", "9%"), ("reaction", "9%"), ("product", "10%"), ("q", "10%"),
                ("threshold", "12%"), ("hl", "11%"), ("isomers", "19%"), ("s_th", "10%"),
                ("s_14", "10%"))),
            html.Div("Q from AME2020 atomic masses (an isomer's: its ground state's + its "
                     "excitation energy); the threshold is the lab-frame neutron energy, "
                     "−Q (Σm before + Σm after) / 2 m_target. Thermal, 14 MeV: the cross "
                     "section σ (barns) in the loaded xsdir's table for the nuclide, at "
                     "0.0253 eV and 14 MeV (blank: no table, or the reaction isn't in it).",
                     className="hint"),
        ], id="da-v-rx", className="da-view", style=HIDE),
        html.Div([
            dcc.Graph(id="da-levels", config=GRAPH_CONFIG, style=HIDE),
            _qtable("da-levels-table", LEVEL_COLUMNS, (
                ("name", "16%"), ("e", "16%"), ("jp", "10%"), ("hl", "18%"), ("modes", "40%"))),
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
            html.Div([
                dcc.RadioItems(id="da-yield-kind", options=YIELD_KINDS, value="chain",
                               inline=True, className="segmented"),
                html.Span("Interpolate at (MeV)", className="muted"),
                dcc.Input(id="da-yield-at", debounce=True, className="mono",
                          style={"width": "200px"}, placeholder="e.g. 2, 6.5"),
            ], className="row wrap"),
            html.Div(id="da-yield-head", className="muted"),
            dcc.Graph(id="da-yields", config=GRAPH_CONFIG, style=HIDE),
            table("da-yield-table", [], fit=True, compact=True, page_action="custom",
                  page_current=0, page_size=YIELD_PAGE, filter_action="custom",
                  filter_query="", sort_action="custom", sort_by=[],
                  style_table={"maxHeight": "none"}),
            dcc.Store(id="da-yield-table-ddf"),
            html.Div("Chain yield: the independent yields of a mass number summed (per "
                     "fission, before delayed-neutron emission); cumulative: a product made "
                     "directly or by the decay of its precursors; independent: made directly "
                     "(ENDF/B-VIII.0 NFY and SFY). Interpolated: linear in incident energy "
                     "between the tabulated energies around it (the end ones' outside them). "
                     "The table holds every point plotted: one row per mass number (chain) "
                     "or product, one column per energy. The depletion (Bateman › Irradiate "
                     "the deck) interpolates each region's yields the same way, at its "
                     "fissions' mean incident energy.", className="hint"),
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
@callback(Output("da-modes-rows", "data"), Output("da-lines", "figure"),
          Output("da-lines", "style"), Input("da-sel", "data"),
          Input("da-particles", "value"), Input("da-view-tab", "value"),
          prevent_initial_call=True)
def decay_view(sel, parts, view):
    """The ticked nuclides' half-lives, spins, modes (branching, daughter, Q), mean energies,
    and what one decay emits."""
    _active(view, "decay")
    if not sel:
        return [], no_update, HIDE
    rows, comps = [], []
    for k, n in enumerate(sel):
        d = ND.decay_modes(n)
        st = ND.state_data().get(n) or {}
        base = {"nuclide": n, "jp": ND.jp(st.get("j"), st.get("p")),
                "hl": ND.hl_text(d["hl"]), "_hl": d["hl"] if not d["stable"] else 1e300}
        if not d["stable"]:
            base.update({f"e_{x}": _g(v) for x, v in zip("lgh", d["mean"])})
        if d["stable"] or not d["modes"]:
            rows.append({**base, "mode": "stable" if d["stable"] else ""})
            continue
        for m in d["modes"]:
            rows.append({**base, "mode": m["mode"], "br": f"{100 * m['br']:.4g}",
                         "_br": 100 * m["br"], "daughter": m["daughter"], "q": _g(m["q"], 6)})
        for c in _components(n, parts or []):
            comps.append({**c, "who": n, "dash": DASHES[k % len(DASHES)]})
    if not comps:
        return rows, no_update, HIDE
    fig = spectrum_figure(comps, unit="per decay")
    fig["layout"]["height"] = 360
    return rows, fig, SHOW


def _components(n: str, parts) -> list:
    """What one decay of n emits of these particles (``decay.components``, lines as lines)."""
    lam = decay.decay_constant(n)
    if lam <= 0 or not parts:
        return []
    try:
        return decay.components(decay.emissions({n: 1.0 / lam}, list(parts)), "lines")
    except (ValueError, KeyError):
        return []


# ============================================================================ Reactions
@callback(Output("da-rx-head", "children"), Output("da-rx-rows", "data"),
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
        for r in rx:
            hl = r["product_hl"]
            rows.append({"target": n, "reaction": r["reaction"],
                         "product": r["product"], "q": _g(r["q"], 5),
                         "threshold": "" if r["threshold"] is None else
                         ("0" if r["threshold"] == 0 else _g(r["threshold"], 5)),
                         "hl": ND.hl_text(hl) if hl is not None else "",
                         "_hl": None if hl is None else (hl if math.isfinite(hl) else 1e300),
                         "isomers": r["isomers"], "s_th": _g(r["s_th"]),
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
          Output("da-levels-table-rows", "data"), Input("da-sel", "data"),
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
             "hl": ND.hl_text(s["hl"]), "_hl": s["hl"] if math.isfinite(s["hl"]) else 1e300,
             "modes": s["modes"]} for f in families for s in f]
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
def _at(text) -> tuple:
    """The energies (eV) typed in MeV, and what couldn't be read."""
    out, bad = [], []
    for t in (text or "").replace(";", ",").split(","):
        t = t.strip()
        if not t:
            continue
        try:
            v = float(t)
        except ValueError:
            bad.append(t)
            continue
        if v > 0:
            out.append(v * 1e6)
        else:
            bad.append(t)
    return out, bad


def yield_data(sel, kind, at):
    """(head, [(fissioner, sets)], rows, columns) of the ticked nuclides' yields."""
    E, bad = _at(at)
    have = [(n, ND.fission_yields(n, E)) for n in sel or []]
    have = [(n, y["sets"]) for n, y in have if y is not None]
    if not have:
        return (f"No fission yields for {', '.join((sel or [])[:8])}: ENDF/B-VIII.0 has them "
                "for " + ", ".join(ND.fissioners()) + "."), [], [], []
    labs = list(dict.fromkeys(st["label"] for _n, sets in have for st in sets))
    ycols = [{"name": f"{lab} (%)", "id": f"y{k}"} for k, lab in enumerate(labs)]
    rows = []
    for n, sets in have:
        if kind == "chain":
            keys = sorted({A for st in sets for A in st["chain"]})
            for A in keys:
                r = {"fis": n, "A": A}
                for st in sets:
                    if A in st["chain"]:
                        k = labs.index(st["label"])
                        r[f"y{k}"] = f"{100 * st['chain'][A]:.4g}"
                        r[f"_y{k}"] = 100 * st["chain"][A]
                rows.append(r)
        else:
            keys = sorted({p for st in sets for p in st[kind]}, key=lambda p: ND.za(p)[1::-1])
            for p in keys:
                r = {"fis": n, "product": p, "A": ND.za(p)[1]}
                for st in sets:
                    v = st[kind].get(p)
                    if v:
                        k = labs.index(st["label"])
                        r[f"y{k}"] = f"{100 * v:.4g}"
                        r[f"_y{k}"] = 100 * v
                if any(c.startswith("_y") for c in r):
                    rows.append(r)
    cols = ([{"name": "Fissioning", "id": "fis"}]
            + ([] if kind == "chain" else [{"name": "Product", "id": "product"}])
            + [{"name": "A", "id": "A"}] + ycols)
    none = [n for n in sel if n not in dict(have)]
    head = "Yields per fission of " + ", ".join(n for n, _ in have) + \
        (f" (none for {', '.join(none[:6])})" if none else "")
    if E and all(st["E"] is None for _n, sets in have for st in sets):
        head += " · spontaneous only: nothing to interpolate"
    if bad:
        head += f" · not read: {', '.join(bad)} (energies in MeV, comma-separated)"
    return head, have, rows, cols


@callback(Output("da-yield-head", "children"), Output("da-yields", "figure"),
          Output("da-yields", "style"), Input("da-sel", "data"),
          Input("da-yield-kind", "value"), Input("da-yield-at", "value"),
          Input("da-view-tab", "value"), prevent_initial_call=True)
def yields_view(sel, kind, at, view):
    """The ticked fissioning nuclides' yields by mass number per incident energy (and at the
    energies typed, interpolated)."""
    _active(view, "yields")
    if not sel:
        return NONE, no_update, HIDE
    head, have, _rows, _cols = yield_data(sel, kind, at)
    if not have:
        return head, no_update, HIDE
    traces, k = [], 0
    for i, (n, sets) in enumerate(have):
        for st in sets:
            col = plots.SERIES[k % len(plots.SERIES)]
            k += 1
            name = f"{n} {st['label']}"
            if kind == "chain":
                x, y, text = list(st["chain"]), [100 * v for v in st["chain"].values()], None
            else:
                items = sorted(st[kind].items(), key=lambda kv: ND.za(kv[0])[1])
                items = [(p, v) for p, v in items if v > 0]
                x = [ND.za(p)[1] for p, _v in items]
                y = [100 * v for _p, v in items]
                text = [p for p, _v in items]
            traces.append({
                "type": "scatter", "mode": "lines+markers" if kind == "chain" else "markers",
                "x": x, "y": y, "name": name, "text": text,
                "marker": {"size": 4 if kind == "chain" else 5, "color": col},
                "line": {"width": 1.6, "color": col, "dash": DASHES[i % len(DASHES)]},
                "hovertemplate": f"{name}: " + ("A = %{x}" if kind == "chain" else "%{text}")
                                 + ", %{y:.4g} %<extra></extra>"})
    what = {"chain": "chain yield", "cum": "cumulative yield", "ind": "independent yield"}[kind]
    fig = {"data": traces, "layout": {
        "height": 380, "margin": {"l": 60, "r": 12, "t": 40, "b": 44},
        "xaxis": _axis(title={"text": "mass number A"}),
        "yaxis": _axis(type="log", title={"text": f"{what} (% per fission)"},
                       range=[-6, 1.2]),
        "legend": {"orientation": "h", "x": 0, "y": 1.02, "yanchor": "bottom",
                   "font": {"size": 10}}, **_themed()}}
    return head, fig, SHOW


@callback(Output("da-yield-table", "data"), Output("da-yield-table", "columns"),
          Output("da-yield-table", "page_count"), Output("da-yield-table-ddf", "data"),
          Input("da-sel", "data"), Input("da-yield-kind", "value"),
          Input("da-yield-at", "value"), Input("da-yield-table", "filter_query"),
          Input("da-yield-table", "sort_by"), Input("da-yield-table", "page_current"),
          Input("da-view-tab", "value"), prevent_initial_call=True)
def yields_table(sel, kind, at, fq, sort_by, page, view):
    """Every point of the yields plot: a row per mass number (chain) or product, a column
    per energy; filtered, sorted and paged here."""
    _active(view, "yields")
    _head, _have, rows, cols = yield_data(sel, kind, at)
    nums = [c["id"] for c in cols if c["id"].startswith("y")] + ["A"]
    shown, pages = TQ.query(rows, fq, sort_by, numbers=nums, menus=("fis",), page=page,
                            size=YIELD_PAGE)
    return shown, cols, pages, {"fis": TQ.menu(rows, "fis")}


# ============================================================================ the tables
def _query_callback(id, numbers=(), times=(), menus=()):
    @callback(Output(id, "data"), Output(f"{id}-ddf", "data"), Input(f"{id}-rows", "data"),
              Input(id, "filter_query"), Input(id, "sort_by"), prevent_initial_call=True)
    def _query(rows, fq, sort_by):
        rows = rows or []
        return (TQ.query(rows, fq, sort_by, numbers, times, menus)[0],
                {c: TQ.menu(rows, c) for c in menus})
    return _query


for _id, _q in QUERY.items():
    _query_callback(_id, **_q)
