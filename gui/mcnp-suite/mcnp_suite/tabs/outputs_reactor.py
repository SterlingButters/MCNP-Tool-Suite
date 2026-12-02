"""Outputs tab › Reactor (KCODE runs): the tallies at a power, and the core's buckling —
geometric (its shape, read from the run's deck) next to material (its homogenized one-
and two-group constants, from the core tallies the suite adds to the deck). The physics
and the formulas: ``runs.reactor``.

"Per second at this power" multiplies every tally the Outputs tab shows (list, plot,
values) and the plotter's FMESH / EEOUT results by the source rate S = P ν̄ / (Q keff);
pulse-height tallies (F8) stay per source neutron.
"""
from __future__ import annotations

import math

from dash import Input, Output, State, callback, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import jobs
from ..runs import reactor, runfiles
from ..ui import widgets
from ..ui.widgets import HIDE, field, num, row, segmented

POWER_UNITS = {"W": 1.0, "kW": 1e3, "MW": 1e6}
SHAPES = [("cylinder", "cylinder"), ("box", "box"), ("sphere", "sphere"), ("slab", "slab")]
DIMS = {"cylinder": ("Radius (cm)", "Height (cm)", None),
        "box": ("x side (cm)", "y side (cm)", "z side (cm)"),
        "sphere": ("Radius (cm)", None, None), "slab": ("Thickness (cm)", None, None)}
KEYS = {"cylinder": ("r", "h", None), "box": ("a", "b", "c"), "sphere": ("r", None, None),
        "slab": ("a", None, None)}


def section():
    """The Reactor section of the Outputs tab (shown for KCODE runs)."""
    dims = [html.Label([html.Span("", id=f"rx-d{k}-l", className="field-label"),
                        num(f"rx-d{k}", None, "", "130px", min=0)],
                       id=f"rx-d{k}-f", className="field") for k in (1, 2, 3)]
    return widgets.section(
        "Reactor",
        html.Div("This KCODE run at a power, and its core's buckling.", className="muted"),
        html.Div("Power", className="subhead"),
        html.Div([
            field("Thermal power", html.Div([
                num("rx-power", None, "power", "140px", min=0),
                segmented("rx-power-unit", "MW", [(u, u) for u in POWER_UNITS])],
                className="row tight")),
            field("Energy per fission (MeV)", num("rx-q", 200, "", "120px", min=1),
                  title="recoverable energy per fission; about 200 MeV for U-235"),
            field("Neutrons per fission", num("rx-nubar", None, "ν̄", "150px", min=0),
                  title="ν̄: from the core tallies when the run has them"),
        ], className="row wrap"),
        html.Div(id="rx-rate", className="status-line"),
        row("Tallies shown", segmented("rx-mode", "source", [
            ("per source neutron", "source"), ("per second at this power", "second")])),
        html.Div("Buckling", className="subhead"),
        html.Div([html.Span(id="rx-none-msg"),
                  html.Button("Add the core tallies to the deck in the editor", id="rx-add")],
                 id="rx-none", className="row wrap", style=HIDE),
        html.Div([
            field("Core shape", dcc.Dropdown(id="rx-shape", clearable=False, searchable=False,
                                             options=[{"label": a, "value": b}
                                                      for a, b in SHAPES],
                                             style={"width": "130px"})),
            *dims,
            field("Extrapolation distance (cm)", num("rx-extra", None, "auto", "130px",
                                                     min=0),
                  title="empty: 2.1312 D of the one-group constants (0.7104 λtr)"),
        ], id="rx-shape-row", className="row wrap", style=HIDE),
        html.Div(id="rx-shape-note", className="muted"),
        html.Div(id="rx-results"),
        dcc.Store(id="rx-data"), dcc.Store(id="out-scale"),
        id="rx-section", style=HIDE)


def _keff(m):
    fin = m.kcode.final() if m.kcode is not None and m.kcode.data.size else {}
    for k in ("avg keff (col/abs/trk-len)", "avg keff (track length)", "keff (track length)"):
        if fin.get(k):
            return float(fin[k])
    return None


def _deck(d) -> tuple:
    """The run's deck text (its input file, else the listing in OUTP) and where it is."""
    r = runfiles.Run(d["folder"], d["name"], dict(d["files"]), d.get("title", ""),
                     list(d.get("notes", [])))
    for src in ("input", "outp"):
        text, origin = r.geometry(src)
        if text:
            return text, origin
    return None, ""


@callback(Output("rx-section", "style"), Output("rx-data", "data"),
          Output("rx-nubar", "value"), Output("rx-none", "style"),
          Output("rx-none-msg", "children"), Output("rx-shape-row", "style"),
          Output("rx-shape", "value"), Output("rx-d1", "value"), Output("rx-d2", "value"),
          Output("rx-d3", "value"), Output("rx-shape-note", "children"),
          Input("out-mctal", "data"), State("out-run", "value"), State("out-runs", "data"), prevent_initial_call=True)
def load(key, run_value, runs_data):
    """A KCODE run picked: its keff, its core tallies (if any) and its core's shape."""
    m = jobs.STORE.get(key) if key else None
    if m is None or m.kcode is None or not m.kcode.data.size:
        return (HIDE, None) + (no_update,) * 9
    data = {"keff": _keff(m), "rates": None}
    try:
        r = reactor.rates(m)
    except ValueError as e:
        r, why = None, f"✕ {e}"
    else:
        why = ("This run has no core tallies (they give the material buckling and ν̄). "
               "Add them, then run the deck again.")
    if r is None:
        return ({"display": "block"}, data, no_update, {"display": "flex"}, why, HIDE,
                no_update, no_update, no_update, no_update, "")
    data["rates"] = {k: (list(map(float, v)) if hasattr(v, "__len__") else v)
                     for k, v in r.items()}
    nubar = r["nf"][2] / r["f"][2] if r["f"][2] else None
    d = runfiles.pick(runs_data, run_value)
    text, origin = _deck(d) if d else (None, "")
    sh = reactor.shape(text) if text else {"kind": None, "why": "the run's deck wasn't found"}
    kind = sh.get("kind") or "cylinder"
    vals = [sh.get(k) if k else None for k in KEYS[kind]]
    note = (f"Shape from {origin}" + (f" ({sh['note']})" if sh.get("note") else "")
            if sh.get("kind") else f"⚠ {sh.get('why')}")
    return ({"display": "block"}, data, round(nubar, 5) if nubar else no_update, HIDE, "",
            {"display": "flex"}, kind, *vals, note)


@callback(Output("rx-d1-f", "style"), Output("rx-d2-f", "style"), Output("rx-d3-f", "style"),
          Output("rx-d1-l", "children"), Output("rx-d2-l", "children"),
          Output("rx-d3-l", "children"), Input("rx-shape", "value"))
def shape_fields(kind):
    """The dimensions the shape takes (an empty one: infinite)."""
    labels = DIMS.get(kind or "cylinder")
    return (*[None if lab else HIDE for lab in labels], *[lab or "" for lab in labels])


@callback(Output("rx-rate", "children"), Output("out-scale", "data"),
          Input("rx-power", "value"), Input("rx-power-unit", "value"),
          Input("rx-q", "value"), Input("rx-nubar", "value"), Input("rx-mode", "value"),
          Input("rx-data", "data"), prevent_initial_call=True)
def rate(power, unit, q, nubar, mode, data):
    """The source rate at the power, and the scale the tallies are shown at."""
    if not data:
        return "", None
    keff = data.get("keff")
    if not power:
        return ("Give the power to have the tallies per second" + (
            f" (keff {keff:.5f})" if keff else "") + ".", None)
    try:
        p = float(power) * POWER_UNITS.get(unit or "MW", 1e6)
        s = reactor.source_rate(p, float(q or 0), float(nubar or 0), float(keff or 0))
    except (TypeError, ValueError) as e:
        return html.Span(f"✕ {e}", className="err"), None
    text = (f"S = P ν̄ / (Q keff) = {s:.4e} neutrons/s  (keff {keff:.5f}"
            f"{', ν̄ from the core tallies' if data.get('rates') else ''})")
    scale = {"factor": s, "unit": f"per second at {power:g} {unit}"} \
        if mode == "second" else None
    return text, scale


def _n(v, digits=4) -> str:
    """A number for LaTeX: 0.01234 → 0.01234, 1.2e-05 → 1.2\\times10^{-5}."""
    if v is None or not math.isfinite(v):
        return r"\text{—}"
    if v != 0 and not 1e-3 <= abs(v) < 1e5:
        m, e = f"{v:.{digits - 1}e}".split("e")
        return rf"{m}\times10^{{{int(e)}}}"
    return f"{v:.{digits}g}"


def equations(out: dict, sh, auto_d: bool) -> str:
    """The formulas behind the buckling tables, each with this run's numbers in it
    (Markdown with MathJax). Groups: 1 fast (> 0.625 eV), 2 thermal."""
    sig, D, phi = out["sigma"], out["D"], out["phi"]
    one, two, mc, Bg2, d = out["one"], out["two"], out.get("mcnp"), out["Bg2"], out["d"]
    L = []
    L.append("**Core constants.** Rates from the core tallies (FM bins on F4 in the core's "
             "cells) over its flux, per group $g$ and over all energies:")
    L.append(r"$$\Sigma_x = \frac{\int_{\rm core}\Sigma_x\,\phi\,dV}{\int_{\rm core}"
             r"\phi\,dV},\qquad D = \frac{1}{3\,(\Sigma_t - \bar\mu\Sigma_s)},\qquad "
             r"\bar\mu\Sigma_s = \sum_i \frac{2}{3A_i}\,\Sigma_{s,i}$$")
    L.append(rf"$$D = \frac{{1}}{{3\,({_n(sig['t'][2])} - {_n(sig['tr'][2])})}} = "
             rf"{_n(D[2])}\ \mathrm{{cm}}$$")
    # geometric buckling
    L.append("**Geometric buckling** of the bare core, its sizes extrapolated by " +
             (r"$d = 2.1312\,D$" if auto_d else "$d$") + ":")
    if Bg2 is None:
        L.append("*No shape given: no geometric buckling, and the two-group "
                 r"$\Sigma_{12}$ is the infinite medium's ($B_g^2 = 0$).*")
    else:
        k = sh["kind"]
        if auto_d:
            L.append(rf"$$d = 2.1312\times{_n(D[2])} = {_n(d)}\ \mathrm{{cm}}$$")
        if k == "cylinder":
            terms = [r"\left(\frac{2.405}{R+d}\right)^2",
                     r"\left(\frac{\pi}{H+2d}\right)^2" if sh.get("h") else None]
            nums = [rf"\left(\frac{{2.405}}{{{_n(sh['r'] + d)}}}\right)^2",
                    rf"\left(\frac{{\pi}}{{{_n(sh['h'] + 2 * d)}}}\right)^2"
                    if sh.get("h") else None]
        elif k == "sphere":
            terms = [r"\left(\frac{\pi}{R+d}\right)^2"]
            nums = [rf"\left(\frac{{\pi}}{{{_n(sh['r'] + d)}}}\right)^2"]
        else:
            sides = [(x, sh[x]) for x in ("a", "b", "c") if sh.get(x)]
            terms = [rf"\left(\frac{{\pi}}{{{x}+2d}}\right)^2" for x, _ in sides]
            nums = [rf"\left(\frac{{\pi}}{{{_n(v + 2 * d)}}}\right)^2" for _, v in sides]
        terms, nums = [t for t in terms if t], [t for t in nums if t]
        L.append(rf"$$B_g^2 = {' + '.join(terms)} = {' + '.join(nums)} = "
                 rf"{_n(Bg2)}\ \mathrm{{cm^{{-2}}}}$$")
    # one group
    L.append("**One group** (all energies):")
    L.append(rf"$$k_\infty = \frac{{\nu\Sigma_f}}{{\Sigma_a}} = "
             rf"\frac{{{_n(sig['nf'][2])}}}{{{_n(sig['a'][2])}}} = {_n(one['kinf'], 5)},\qquad "
             rf"L^2 = \frac{{D}}{{\Sigma_a}} = \frac{{{_n(D[2])}}}{{{_n(sig['a'][2])}}} = "
             rf"{_n(one['L2'])}\ \mathrm{{cm^2}}$$")
    L.append(rf"$$B_m^2 = \frac{{k_\infty - 1}}{{L^2}} = \frac{{{_n(one['kinf'], 5)} - 1}}"
             rf"{{{_n(one['L2'])}}} = {_n(one['Bm2'])}\ \mathrm{{cm^{{-2}}}}$$")
    if Bg2 is not None:
        L.append(rf"$$k_{{\rm eff}} = \frac{{k_\infty}}{{1 + L^2B_g^2}} = "
                 rf"\frac{{{_n(one['kinf'], 5)}}}{{1 + {_n(one['L2'])}\times{_n(Bg2)}}} = "
                 rf"{_n(one['keff'], 5)},\qquad P_{{NL}} = \frac{{1}}{{1 + L^2B_g^2}} = "
                 rf"{_n(one['PNL'])}$$")
    # two groups
    B = Bg2 or 0.0
    L.append("**Two groups** (1 fast, 2 thermal; the thermal group's balance in the "
             "fundamental mode gives the slowing-down cross section):")
    L.append(rf"$$\Sigma_{{12}} = (\Sigma_{{a2}} + D_2B_g^2)\,\frac{{\phi_2}}{{\phi_1}} = "
             rf"({_n(sig['a'][1])} + {_n(D[1])}\times{_n(B)})\times"
             rf"\frac{{{_n(phi[1])}}}{{{_n(phi[0])}}} = {_n(two['S12'])}$$")
    L.append(rf"$$\Sigma_{{r1}} = \Sigma_{{a1}} + \Sigma_{{12}} = {_n(sig['a'][0])} + "
             rf"{_n(two['S12'])} = {_n(two['Sr1'])}$$")
    L.append(rf"$$k_\infty = \frac{{\nu\Sigma_{{f1}} + \nu\Sigma_{{f2}}\,\Sigma_{{12}}/"
             rf"\Sigma_{{a2}}}}{{\Sigma_{{r1}}}} = \frac{{{_n(sig['nf'][0])} + "
             rf"{_n(sig['nf'][1])}\times{_n(two['S12'])}/{_n(sig['a'][1])}}}"
             rf"{{{_n(two['Sr1'])}}} = {_n(two['kinf'], 5)}$$")
    L.append(rf"$$L_1^2 = \frac{{D_1}}{{\Sigma_{{r1}}}} = {_n(two['L1'])},\qquad "
             rf"L_2^2 = \frac{{D_2}}{{\Sigma_{{a2}}}} = {_n(two['L2'])},\qquad "
             rf"M^2 = L_1^2 + L_2^2 = {_n(two['M2'])}\ \mathrm{{cm^2}}$$")
    L.append(r"$$(1 + L_1^2B_m^2)(1 + L_2^2B_m^2) = k_\infty\ \Rightarrow\ "
             r"B_m^2 = \frac{-M^2 + \sqrt{M^4 + 4L_1^2L_2^2\,(k_\infty - 1)}}"
             rf"{{2L_1^2L_2^2}} = {_n(two['Bm2'])}\ \mathrm{{cm^{{-2}}}}$$")
    if Bg2 is not None:
        L.append(rf"$$k_{{\rm eff}} = \frac{{k_\infty}}{{(1 + L_1^2B_g^2)(1 + L_2^2B_g^2)}}"
                 rf" = {_n(two['keff'], 5)}$$")
    if mc:
        L.append("**From MCNP's keff**, with the one-group constants:")
        L.append(rf"$$P_{{NL}} = \frac{{k_{{\rm eff}}}}{{k_\infty}} = \frac{{{_n(mc['keff'], 5)}}}"
                 rf"{{{_n(one['kinf'], 5)}}} = {_n(mc['PNL'])},\qquad B^2 = "
                 rf"\frac{{k_\infty/k_{{\rm eff}} - 1}}{{L^2}} = {_n(mc['Beff2'])}\ "
                 rf"\mathrm{{cm^{{-2}}}}$$")
    import re
    # display style: full-size fractions (MathJax sets $$ … $$ in a paragraph smaller)
    return re.sub(r"\$\$(.+?)\$\$", lambda m: "$$\\displaystyle " + m.group(1) + "$$",
                  "\n\n".join(L), flags=re.S)


def _g(v, digits=5):
    if v is None or not math.isfinite(v):
        return "—"
    return f"{v:.{digits}g}"


@callback(Output("rx-results", "children"), Input("rx-data", "data"),
          Input("rx-shape", "value"), Input("rx-d1", "value"), Input("rx-d2", "value"),
          Input("rx-d3", "value"), Input("rx-extra", "value"), prevent_initial_call=True)
def buckling(data, kind, d1, d2, d3, extra):
    """Group constants, material and geometric buckling, and the diffusion keff next to
    MCNP's."""
    if not data or not data.get("rates"):
        raise PreventUpdate
    import numpy as np
    r = {k: (np.array(v, float) if isinstance(v, list) else v)
         for k, v in data["rates"].items()}
    sh = {"kind": kind}
    for key, v in zip(KEYS.get(kind or "cylinder", ()), (d1, d2, d3)):
        if key:
            sh[key] = float(v) if v not in (None, "") else None
    if not any(sh.get(k) for k in ("r", "a", "b", "c")):
        sh = None
    out = reactor.analyse(r, data.get("keff"), sh, None if extra in (None, "") else extra)
    one, two, mc = out["one"], out["two"], out.get("mcnp", {})
    Bg2 = out["Bg2"]

    def tr(label, a, b, c, title=""):
        return html.Tr([html.Th(label, title=title), html.Td(a), html.Td(b), html.Td(c)])

    rows = [
        html.Tr([html.Th(""), html.Th("one group"), html.Th("two groups"), html.Th("MCNP")]),
        tr("k∞", _g(one["kinf"]), _g(two["kinf"]), "—"),
        tr("L² / M² (cm²)", _g(one["L2"]), _g(two["M2"]), "—",
           "one group: L² = D/Σa; two groups: M² = L1² + L2²"),
        tr("material buckling B_m² (1/cm²)", _g(one["Bm2"]), _g(two["Bm2"]), "—"),
        tr("geometric buckling B_g² (1/cm²)", _g(Bg2), _g(Bg2), "—",
           f"the shape extrapolated by d = {out['d']:.3g} cm"),
        tr("keff", _g(one.get("keff")), _g(two.get("keff")), _g(mc.get("keff")),
           "diffusion: k∞ / non-leakage; MCNP: its col/abs/track-length average"),
        tr("non-leakage probability", _g(one.get("PNL")), _g(
            two["kinf"] and two.get("keff") and two["keff"] / two["kinf"]), _g(mc.get("PNL")),
           "MCNP: keff / k∞ of the core's own rates"),
        tr("buckling for MCNP's keff (1/cm²)", "", "", _g(mc.get("Beff2")),
           "(k∞ / keff − 1) / L²: the buckling that gives MCNP's keff with the core's "
           "one-group constants"),
    ]
    verdict = ""
    if Bg2 and one["Bm2"]:
        verdict = ("B_m² > B_g²: supercritical as a bare core" if one["Bm2"] > Bg2 else
                   "B_m² < B_g²: subcritical as a bare core") + \
            f" (one group: B_m² / B_g² = {one['Bm2'] / Bg2:.3f})"
    sig, D = out["sigma"], out["D"]
    g = [html.Tr([html.Th("group"), html.Th("flux share"), html.Th("Σt"), html.Th("Σa"),
                  html.Th("νΣf"), html.Th("D (cm)")])]
    phi = out["phi"]
    for k, name in ((0, "fast (> 0.625 eV)"), (1, "thermal"), (2, "all")):
        g.append(html.Tr([html.Th(name), html.Td(f"{phi[k] / phi[2]:.3f}"),
                          html.Td(_g(sig["t"][k], 4)), html.Td(_g(sig["a"][k], 4)),
                          html.Td(_g(sig["nf"][k], 4)), html.Td(_g(D[k], 4))]))
    d_note = (f"Extrapolated by d = {out['d']:.4g} cm" + (
        " (2.1312 D)" if extra in (None, "") else "")) if Bg2 else \
        "No geometric buckling: give the core's dimensions."
    eqs = equations(out, sh, extra in (None, ""))
    return [html.Div(d_note, className="muted"),
            html.Table(rows, className="mini-table rx-table"),
            html.Div(verdict, className="status-line"),
            html.Div("Homogenized over the core (1/cm)", className="subhead"),
            html.Table(g, className="mini-table rx-table"),
            html.Div(f"Statistics: the core tallies' relative errors are at most "
                     f"{out['worst']:.2%}. D = 1 / (3 (Σt − μ̄Σs)) with μ̄ = 2/(3A) per "
                     f"nuclide and free-atom scattering (MCNP's FM leaves S(α,β) out); two "
                     f"groups: Σ12 from the thermal balance in the fundamental mode.",
                     className="hint"),
            html.Div("The equations, with this run's numbers", className="subhead"),
            dcc.Markdown(eqs, mathjax=True, id="rx-equations", className="rx-eq")]


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("rx-none-msg", "children", allow_duplicate=True),
          Input("rx-add", "n_clicks"), State("editor", "value"), prevent_initial_call=True)
def add(_n, text):
    """The core tallies written into the editor's deck."""
    try:
        out = reactor.tallies(text or "")
    except ValueError as e:
        return no_update, html.Span(f"✕ {e}", className="err")
    msg = "Core tallies added to the deck in the editor; run it again to see the buckling."
    return {"text": out, "message": msg}, msg
