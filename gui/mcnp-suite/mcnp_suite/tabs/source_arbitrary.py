"""Sources › Arbitrary source (RSSA): particles from variables you define, written as an
MCNP surface-source file (RSSA) for SSR. The sampling is ``source.generic`` (inverse
transform, one uniform per sampled variable from ``source.rng``), the file
``source.arbitrary`` / ``rssa``; this is layout and callbacks.

A card per variable. The nine the particle is made of (x y z, u v w, E, t, wgt) are marked
and can't be removed; any others are yours. Each is

* **Independent**: sampled from *discrete values* (value / probability rows; one row is a
  constant) or a *PDF*: an equation between two limits (numbers, or equations of other
  variables' limits R_{min}, R_{max}), divided by its integral. In the PDF the limits are
  v_{min} and v_{max}.
* **Dependent**: an equation of other variables.

A **joint table** (its own card) is an .npz file holding an array and each axis' values
(``numpy.savez(path, values=A, axis0=…, …)``): one variable per axis (an axis
with no name is integrated out), each axis a histogram, a PDF or discrete values, sampled
together by the Rosenblatt transformation (``source.joint``). Naming an axis x, E … makes
the table define that variable.

The model lives in ``ss-vars`` (a list of rows with a ``key``); cards are drawn only when a
variable is added or removed (so typing never redraws an equation box), and every field
writes back into the model (``collect``). Every change re-samples a preview: the report,
the plots and a histogram on each card. "Write file" samples the full number; "Use in deck"
swaps the deck's SDEF for the SSR cards (through ``card-edit``, after a confirmation).
"""
from __future__ import annotations

import os
import urllib.parse

import numpy as np
from dash import (ALL, MATCH, Input, Output, State, callback, clientside_callback, ctx, dcc,
                  html, no_update)
from dash.exceptions import PreventUpdate

from .. import jobs
from ..source import arbitrary as ss
from ..source import equations, generic, joint, rng
from ..ui import help as H
from ..ui import drawn, themes, widgets
from ..ui.widgets import GRAPH_CONFIG, HIDE, num, row, segmented, table, text_input

VIEW = "view-Sources"            # the Sources tab's view (app.py)

PREVIEW_N = 16_384               # a power of 2: balanced for Sobol'
MAX_N = 10_000_000_000           # (sampled and written a piece at a time)
PIECE = 1 << 20                  # particles sampled and written at a time
BIG_FILE = 50e9                  # bytes: above, the size is a warning
PARTICLES = [("n", "neutron"), ("p", "photon"), ("e", "electron"), ("f", "positron"),
             ("h", "proton"), ("d", "deuteron"), ("t", "triton"), ("s", "helion"),
             ("a", "alpha"), ("|", "muon")]
ROW_COLUMNS = [{"name": "Value", "id": "value", "type": "numeric"},
               {"name": "Probability", "id": "p", "type": "numeric"}]
NEW_NAMES = ["R", "r", r"\theta", r"\psi", r"\nu", r"\varsigma", "s", "a", "b", "c", "q",
             r"\alpha", r"\beta", r"\gamma", r"\rho", r"\tau", r"\xi", r"\eta", r"\zeta"]
AUTO_COMMANDS = ("pi theta sqrt alpha beta gamma delta epsilon zeta eta kappa lambda mu nu "
                 "xi rho sigma varsigma tau phi varphi chi psi omega")


def start_model():
    """The starting variables (an isotropic 1 MeV point source), each with a key."""
    return [dict(r, key=f"k{k}") for k, r in enumerate(generic.DEFAULTS)]


def _theme_colors() -> dict:
    c = themes.figure_colors()
    return {"plot_bgcolor": c["plot_bgcolor"], "paper_bgcolor": c["paper_bgcolor"],
            "font": {"color": c.get("font_color", "#888")}}


def _eqbox(key, field, value, cls="", id=None):
    import dashequationeditor
    return dashequationeditor.Dashequationeditor(
        id=id or {"type": "ssv", "k": key, "f": field}, value=value or "",
        className=f"dl-eq ssv-eq {cls}", autoOperatorNames=equations.AUTO_OPERATORS,
        autoCommands=AUTO_COMMANDS)


def _label(r):
    """A required variable's fixed label: name, what it is, units."""
    name = generic.name_of(r["name"])
    u = generic.UNITS.get(name, "")
    return html.Span([html.B(name, className="ssv-fixed-name"),
                      html.Span(generic.WHAT.get(name, "") + (f" ({u})" if u else ""),
                                className="muted")], className="ssv-title")


AXIS_KINDS = [("Histogram", "histogram"), ("PDF", "pdf"), ("Discrete", "discrete")]


def table_card(r):
    """A joint table's subsection: its .npz file, what its histogram entries hold, and a
    row per axis (drawn when the file is read: ``table_axes``)."""
    key = r["key"]
    head = [html.Span("table", className="ssv-badge ssv-badge-own",
                      title="variables of your own, sampled together from an array"),
            html.Span([html.B("Joint table"),
                       html.Span("an array (.npz): one variable per axis", className="muted")],
                      className="ssv-title"),
            html.Span(className="grow"),
            html.Button("✕", id={"type": "ssv-del", "k": key}, className="ssv-del",
                        title="remove this table")]
    body = [
        html.Div([html.Span("file", className="ssv-lab"),
                  text_input({"type": "ssv", "k": key, "f": "file"}, r.get("file") or "",
                             "table.npz: from the deck's folder, or a full path")],
                 className="ssv-line"),
        html.Div([html.Span("histogram axes hold", className="ssv-lab"),
                  segmented({"type": "ssv", "k": key, "f": "hist"}, r.get("hist") or "content",
                            [("each bin's content", "content"), ("a density", "density")])],
                 className="ssv-line"),
        html.Div(id={"type": "ssv-axes", "k": key}, className="ssv-axes"),
        html.Div(["The file: ", html.Code("numpy.savez(path, values=A, axis0=…, axis1=…)"),
                  ", each axis' values — n + 1 edges for a histogram axis of n entries, n "
                  "points (PDF) or values (Discrete). Name an axis to sample it; an axis "
                  "with no name is integrated out. Named x, y, z, u, v, w, E, t or wgt, the "
                  "table defines that variable. Sampled in axis order: the first from its "
                  "marginal, each next one given those before it."], className="hint")]
    foot = html.Div([html.Div(id={"type": "ssv-spark", "k": key}, className="ssv-spark"),
                     html.Div(id={"type": "ssv-msg", "k": key}, className="ssv-msg")],
                    className="ssv-foot")
    return html.Div([html.Div(head, className="ssv-head"), *body, foot],
                    className="ssv-card ssv-table", id={"type": "ssv-card", "k": key})


def axis_rows(r, shape, coords) -> list:
    """A joint table's axes: name and kind (as the model has them; the kind guessed from the
    count at first), and the values the file gives the axis (whether they suit the kind is
    said with the card's other messages)."""
    key, out = r["key"], []
    for i, (n, c) in enumerate(zip(shape, coords)):
        f = lambda name: {"type": "ssv-ax", "k": key, "i": i, "f": name}   # noqa: E731
        kind = r.get(f"a{i}.kind") or joint.default_kind(n, c)
        out.append(html.Div([
            html.Span(f"axis {i} · {n}", className="ssv-lab ssv-axis-n"),
            _eqbox(key, None, r.get(f"a{i}.name") or "", "ssv-name", id=f("name")),
            segmented(f("kind"), kind, AXIS_KINDS),
            html.Span(f"axis{i}: {joint.describe(c)}", className="muted mono",
                      title=f"from the file: {joint.describe(c)}"),
        ], className="ssv-line ssv-axis"))
    return out


def card(r):
    """One variable's subsection (or a joint table's)."""
    if r.get("kind") == "joint":
        return table_card(r)
    key, fixed = r["key"], bool(r.get("fixed"))
    try:
        name = generic.name_of(r.get("name"))
    except ValueError:
        name = "?"
    kind, dist = r.get("kind") or "independent", r.get("dist") or "discrete"
    show = lambda on: None if on else HIDE                                    # noqa: E731
    lo_hi = f"{generic.pretty(name)}_min, {generic.pretty(name)}_max"
    head = [html.Span("required" if fixed else "yours",
                      className="ssv-badge " + ("ssv-badge-req" if fixed else "ssv-badge-own"),
                      title=("what the particle is made of: always there" if fixed else
                             "a variable of your own: use it in other equations")),
            _label(r) if fixed else html.Div(_eqbox(key, "name", r.get("name"), "ssv-name"),
                                             className="ssv-title",
                                             title="the name: a letter (with a subscript), "
                                                   "a Greek letter (\\nu) or \\text{…}"),
            html.Span(className="grow")]
    if not fixed:
        head.append(html.Button("✕", id={"type": "ssv-del", "k": key}, className="ssv-del",
                                title="remove this variable"))
    modes = html.Div([
        segmented({"type": "ssv", "k": key, "f": "kind"}, kind,
                  [("Independent", "independent"), ("Dependent", "dependent")]),
        html.Div(segmented({"type": "ssv", "k": key, "f": "dist"}, dist,
                           [("Discrete", "discrete"), ("PDF", "pdf")]),
                 id={"type": "ssv-part", "k": key, "p": "distsel"},
                 style=show(kind == "independent"))], className="ssv-modes")
    lbl = lambda f, text: html.Span(text, id={"type": "ssv-lbl", "k": key, "f": f},  # noqa: E731
                                    className="ssv-lab")
    rows = [dict(x) for x in (r.get("rows") or [{"value": "0", "p": "1"}])]
    indep = html.Div([
        html.Div([
            table({"type": "ssv-rows", "k": key}, ROW_COLUMNS, compact=True, editable=True,
                  row_deletable=True, page_action="none", data=rows,
                  tooltip_header=H.column_tips("ssv-rows"), tooltip_delay=300,
                  style_table={"maxHeight": "180px", "width": "260px", "minWidth": "0"}),
            html.Button("+ value", id={"type": "ssv-addrow", "k": key}, className="ssv-small"),
            html.Span("probabilities are divided by their sum; one value is a constant",
                      className="muted")],
            id={"type": "ssv-part", "k": key, "p": "discrete"}, className="ssv-discrete",
            style=show(dist == "discrete")),
        html.Div([
            html.Div([lbl("pdf", f"p({generic.pretty(name)}) ∝"),
                      _eqbox(key, "pdf", r.get("pdf"), "grow")], className="ssv-line"),
            html.Div([html.Span("from", className="ssv-lab"), _eqbox(key, "lo", r.get("lo"),
                                                                     "ssv-lim"),
                      html.Span("to", className="ssv-lab"), _eqbox(key, "hi", r.get("hi"),
                                                                   "ssv-lim"),
                      html.Span(f"in p: {lo_hi}", className="muted ssv-lim-note",
                                id={"type": "ssv-lbl", "k": key, "f": "lims"})],
                     className="ssv-line ssv-lims"),
        ], id={"type": "ssv-part", "k": key, "p": "pdf"}, style=show(dist == "pdf")),
    ], id={"type": "ssv-part", "k": key, "p": "indep"}, style=show(kind == "independent"))
    dep = html.Div([html.Div([lbl("expr", f"{generic.pretty(name)} ="),
                              _eqbox(key, "expr", r.get("expr"), "grow")],
                             className="ssv-line")],
                   id={"type": "ssv-part", "k": key, "p": "dep"},
                   style=show(kind == "dependent"))
    chips = html.Div(id={"type": "ssv-chips", "k": key}, className="ssv-chips",
                     title="click to put a variable into the equation box you were in "
                           "(only those that don't lead back to this one; in a limit, "
                           "other variables' limits)")
    foot = html.Div([html.Div(id={"type": "ssv-spark", "k": key}, className="ssv-spark"),
                     html.Div(id={"type": "ssv-msg", "k": key}, className="ssv-msg")],
                    className="ssv-foot")
    return html.Div([html.Div(head, className="ssv-head"), modes, indep, dep, chips, foot],
                    className="ssv-card" + (" ssv-req" if fixed else ""),
                    id={"type": "ssv-card", "k": key})


def section():
    """The Arbitrary source section of the Sources tab."""
    model = start_model()
    return widgets.section(
        "Arbitrary source (RSSA)",
        html.Div(["Each variable is ", html.B("independent"), " (sampled from discrete "
                  "values, or from a PDF you write between two limits: the PDF is divided "
                  "by its integral, and the limits are v", html.Sub("min"), ", v",
                  html.Sub("max"), " inside it) or ", html.B("dependent"), " (an equation "
                  "of other variables). The nine marked ", html.I("required"), " make the "
                  "particle; add any of your own (a radius, an angle …) to build them from, "
                  "or a ", html.B("joint table"), ": an array (.npz) over several variables, "
                  "sampled together. Sampling is by inverse transform, one random number per "
                  "sampled variable."], className="hint"),
        html.Div([html.Button("+ Add a variable", id="ss-add"),      # (above both columns)
                  html.Button("+ Joint table (.npz)", id="ss-add-table"),
                  html.Button("Start again", id="ss-reset",
                              title="back to an isotropic 1 MeV point source")],
                 className="row wrap lib-toolbar"),
        html.Div([
            html.Div([html.Div("Required: the particle", className="ssv-col-title"),
                      html.Div(id="ss-req-cards", className="ssv-cards")],
                     className="ssv-col"),
            html.Div([html.Div("Yours", className="ssv-col-title"),
                      html.Div(id="ss-own-cards", className="ssv-cards")],
                     className="ssv-col"),
        ], className="ssv-columns"),
        html.Div(id="ss-order-note", className="muted status-line"),
        dcc.Store(id="ss-vars", data=model),
        dcc.Store(id="ss-drawn", data=False),     # the cards are drawn when the tab opens
        dcc.Store(id="ss-preview-of"),            # what the preview was drawn from (digest)
        html.Div([
            row("Particle", dcc.Dropdown(id="ss-par", value="n", clearable=False,
                                         searchable=False, className="grow",
                                         options=[{"label": f"{lab} ({k})", "value": k}
                                                  for k, lab in PARTICLES])),
            row("Particles", num("ss-n", 1_048_576, width="170px", min=1, max=MAX_N,
                                 step=1), id="ss-n-row", hint_id="ss-n-size"),
            row("Strength", num("ss-strength", 1, width="170px", min=0),
                "every weight × this: e.g. the source's particles / s for tallies per "
                "second"),
            row("Random numbers", dcc.Dropdown(
                id="ss-rng", value="pcg64", clearable=False, searchable=False,
                className="grow", options=[{"label": v, "value": k}
                                           for k, v in rng.GENERATORS.items()])),
            row("", text_input("ss-rng-fn", "", "module:function or path/to/file.py:function"
                                                " — function(n, d, seed) → n × d in [0, 1)"),
                id="ss-rng-fn-row", style=HIDE),
            row("Seed", num("ss-seed", None, width="170px", placeholder="random", step=1)),
            row("Bias by", segmented("ss-bias", "none", [
                ("nothing", "none"), ("the Deterministic Solve's importance", "adjoint")])),
            row("Format", segmented("ss-ver", "6.3", [("MCNP 6.2 – 6.3", "6.3"),
                                                     ("MCNP 6.0 – 6.1", "6.1"),
                                                     ("like a file", "template")])),
            row("", text_input("ss-template", "", "a WSSA your MCNP wrote (MCNPX / MCNP5 "
                                                 "too)"), id="ss-template-row", style=HIDE),
        ], className="wwg-options"),
        html.Div(id="ss-report", className="detail"),
        dcc.Graph(id="ss-plot", config=GRAPH_CONFIG, style=HIDE),
        html.Div([text_input("ss-out", placeholder="output file"),
                  html.Button("Write file", id="ss-write", className="primary"),
                  html.Button("Stop", id="ss-stop", style=HIDE)],
                 className="row top-gap"),
        dcc.Store(id="ss-job"), dcc.Interval(id="ss-poll", interval=700, disabled=True),
        html.Div(id="ss-msg", className="status-line"),
        html.Div([html.Button("Use in deck (SSR)", id="ss-use", disabled=True),
                  html.Span(id="ss-use-status", className="muted")], className="row top-gap"),
        html.Div(id="ss-run-line", className="mono run-line"),
        dcc.ConfirmDialog(id="ss-confirm", message=""),
        dcc.Store(id="ss-written"),
        html.P(["The particles go anywhere their x y z say: MCNP finds each one's cell "
                "(SSR Detail 5: a dummy surface and an identity TR). For an area or a "
                "volume, put its element in the PDF: on a sphere of radius R, ς with PDF 1 "
                "on 0 … 2π and ν with PDF cos ν on −π/2 … π/2 (a PDF of 1 for ν crowds the "
                "poles), then x = R cos ν cos ς, y = R cos ν sin ς, z = R sin ν. u, v, w "
                "are normalised to unit length, so u = −x, v = −y, w = −z points inward on "
                "any sphere. Weights are wgt × the strength; np1 = the number of particles, "
                "so tallies are per source particle × strength."], className="hint"),
        id="ss-section")


# --------------------------------------------------------------------------- helpers
def _hist(x, w, bins, log=False):
    if log:
        lo, hi = x.min(), x.max()
        edges = np.geomspace(max(lo, hi * 1e-9, 1e-300), hi, bins + 1) if hi > 0 else \
            np.linspace(0, 1, bins + 1)
    else:
        edges = np.histogram_bin_edges(x, bins)
    h, edges = np.histogram(x, edges, weights=w)
    dens = h / np.maximum(np.diff(edges), 1e-300) / max(float(np.sum(w)), 1e-300)
    return edges, dens


def spark(x, w=None) -> html.Div:
    """A small histogram of one variable's preview values (an inline SVG) and its range."""
    x = np.asarray(x, float)
    if x.size == 0:
        return html.Div()
    lo, hi = float(x.min()), float(x.max())
    if hi - lo <= 1e-12 * max(abs(lo), abs(hi), 1.0):
        return html.Div([html.Span(f"always {lo:.6g}", className="muted")])
    h, _ = np.histogram(x, 40, (lo, hi), weights=w)
    h = h / max(h.max(), 1e-300)
    W, H = 160, 34
    bw = W / len(h)
    bars = "".join(f'<rect x="{k * bw:.2f}" y="{H - v * H:.2f}" width="{bw + 0.3:.2f}" '
                   f'height="{v * H:.2f}"/>' for k, v in enumerate(h) if v > 0)
    color = themes.series()[1]
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
           f'viewBox="0 0 {W} {H}"><g fill="{color}">{bars}</g></svg>')
    src = "data:image/svg+xml;utf8," + urllib.parse.quote(svg)
    mean = float(np.average(x, weights=w)) if w is not None else float(x.mean())
    return html.Div([html.Img(src=src, width=W, height=H, className="ssv-svg"),
                     html.Span(f"{lo:.4g} … {hi:.4g} · mean {mean:.4g}", className="muted")])


def figure(smp: ss.Sample) -> dict:
    """x–y and x–z (weighted counts) and the energy spectrum (what the source emits)."""
    w = smp.weights
    traces = []
    for xa, ya, a, b in (("x", "y", smp.x, smp.y), ("x2", "y2", smp.x, smp.z)):
        H, xe, ye = np.histogram2d(a, b, bins=40, weights=w)
        traces.append({"type": "heatmap", "z": H.T.tolist(),
                       "x": list(0.5 * (xe[1:] + xe[:-1])), "y": list(0.5 * (ye[1:] + ye[:-1])),
                       "colorscale": "Blues", "showscale": False, "xaxis": xa, "yaxis": ya,
                       "hovertemplate": "%{x:.3g}, %{y:.3g}: %{z:.3g}<extra></extra>"})
    E = smp.erg
    wide = E.min() > 0 and E.max() / max(E.min(), 1e-300) > 100
    color = themes.series()[1]
    if np.ptp(E) == 0:
        traces.append({"type": "bar", "x": [float(E[0])], "y": [1.0], "xaxis": "x3",
                       "yaxis": "y3", "marker": {"color": color},
                       "width": max(abs(float(E[0])) * 0.02, 0.02), "hoverinfo": "x"})
    else:
        edges, dens = _hist(E, w, 60, wide)
        if wide:                                      # per unit lethargy on a log axis
            dens = dens * np.sqrt(edges[1:] * edges[:-1])
        traces.append({"type": "scatter", "mode": "lines", "x": list(edges[1:]),
                       "y": list(dens), "line": {"shape": "vh", "color": color},
                       "xaxis": "x3", "yaxis": "y3", "fill": "tozeroy", "hoverinfo": "skip"})
    ax = lambda t, d, **k: {"title": {"text": t, "font": {"size": 11}}, "domain": d,  # noqa
                            "tickfont": {"size": 10}, **k}
    lay = {"height": 420, "showlegend": False, "margin": {"l": 50, "r": 10, "t": 10, "b": 40},
           **_theme_colors(),
           "xaxis": ax("x (cm)", [0, 0.45]), "yaxis": ax("y (cm)", [0.58, 1]),
           "xaxis2": ax("x (cm)", [0.55, 1], anchor="y2"),
           "yaxis2": ax("z (cm)", [0.58, 1], anchor="x2"),
           "xaxis3": ax("E (MeV)" + (" · per lethargy" if wide else ""), [0, 1],
                        anchor="y3", **({"type": "log"} if wide else {})),
           "yaxis3": ax("", [0, 0.4], anchor="x3")}
    return {"data": traces, "layout": lay}


def report(smp: ss.Sample, preview: bool):
    head = (f"Preview of {len(smp):,} particles" if preview else f"{len(smp):,} particles") + \
        f" · {smp.seconds:.2f} s"
    z = (f" · x {smp.x.min():.4g} … {smp.x.max():.4g}, y {smp.y.min():.4g} … "
         f"{smp.y.max():.4g}, z {smp.z.min():.4g} … {smp.z.max():.4g} cm")
    order = "Sampled in this order: " + ", ".join(generic.pretty(n) for n in smp.order)
    return [html.Div(head + z, className="muted"), html.Div(order, className="muted")] + [
        html.Div(r, className="warn" if r.startswith("⚠") else "muted") for r in smp.report]


def default_out(efile):
    p = (efile or {}).get("path")
    stem = os.path.splitext(os.path.basename(p))[0] if p else "source"
    folder = os.path.dirname(p) if p else os.getcwd()
    return os.path.join(folder, f"{stem}.rssa")


def _seed(seed):
    return None if seed in (None, "") else int(seed)


def _folder(efile):
    """The deck's folder (a joint table's relative path starts there)."""
    p = (efile or {}).get("path")
    return os.path.dirname(p) if p else None


def _sample(model, n, par, seed, strength, rng_kind, rng_fn, text, bias=None, dx=None,
            efile=None):
    imp = None
    if bias == "adjoint":
        from ..source import adjoint
        imp = adjoint.Importance.from_store(jobs.STORE.get((dx or {}).get("imp_key")))
    return generic.sample(model, n, par or "n", rng_kind or "pcg64", _seed(seed),
                          rng_fn or "", text or "", float(strength or 1), importance=imp,
                          folder=_folder(efile))


# --------------------------------------------------------------------------- callbacks
def _new_name(model):
    taken = set()
    for r in model:
        if r.get("kind") == "joint":
            taken |= {n for n in generic.axis_names(r) if n}
            continue
        try:
            taken.add(generic.name_of(r.get("name")))
        except ValueError:
            pass
    for n in NEW_NAMES:
        if generic.name_of(n) not in taken:
            return n
    k = 1
    while f"q_{{{k}}}" in taken or f"q_{k}" in taken:
        k += 1
    return f"q_{{{k}}}"


@callback(Output("ss-req-cards", "children"), Output("ss-own-cards", "children"),
          Output("ss-vars", "data", allow_duplicate=True), Output("ss-drawn", "data"),
          Input("ss-add", "n_clicks"), Input("ss-add-table", "n_clicks"),
          Input("ss-reset", "n_clicks"),
          Input({"type": "ssv-del", "k": ALL}, "n_clicks"), Input(VIEW, "data"),
          State("ss-vars", "data"), State("ss-drawn", "data"), prevent_initial_call=True)
def structure(_a, _t, _r, _d, _view, model, drawn):
    """The cards: all of them the first time the tab opens (not with the page: forty-odd
    equation boxes), then a variable (a PDF of 1 on 0 … 1 to start) or a joint table added
    or removed, or the start again."""
    t = ctx.triggered_id
    model = list(model or [])
    if t == VIEW:
        if drawn:
            raise PreventUpdate
        return ([card(r) for r in model if r.get("fixed")],
                [card(r) for r in model if not r.get("fixed")], model, True)  # (their plots, chips)
    if t == "ss-reset":
        model = start_model()
    elif t in ("ss-add", "ss-add-table"):
        k = 1 + max([int(str(r["key"])[1:]) for r in model if str(r.get("key", ""))[1:]
                     .isdigit()] + [-1])
        model.append(dict(generic._row(_new_name(model), dist="pdf"), key=f"k{k}")
                     if t == "ss-add" else
                     {"key": f"k{k}", "kind": "joint", "file": "", "hist": "content"})
    elif isinstance(t, dict) and t.get("type") == "ssv-del":
        if not ctx.triggered[0]["value"]:
            raise PreventUpdate
        model = [r for r in model if r["key"] != t["k"] or r.get("fixed")]
    else:
        raise PreventUpdate
    req = [card(r) for r in model if r.get("fixed")] if t == "ss-reset" else no_update
    return req, [card(r) for r in model if not r.get("fixed")], model, no_update


@callback(Output("ss-vars", "data", allow_duplicate=True),
          Input({"type": "ssv", "k": ALL, "f": ALL}, "value"),
          Input({"type": "ssv-rows", "k": ALL}, "data"),
          Input({"type": "ssv-ax", "k": ALL, "i": ALL, "f": ALL}, "value"),
          State("ss-vars", "data"), prevent_initial_call=True)
def collect(values, tables, axes, model):
    """Every field of every card back into the model (a joint table's axis i field f as
    "ai.f")."""
    by = {r["key"]: dict(r) for r in model or []}
    for item in ctx.inputs_list[0]:
        k, f = item["id"]["k"], item["id"]["f"]
        if k in by and "value" in item:
            by[k][f] = item["value"]
    for item in ctx.inputs_list[2]:
        i = item["id"]
        if i["k"] in by and "value" in item:
            by[i["k"]][f"a{i['i']}.{i['f']}"] = item["value"]
    for item in ctx.inputs_list[1]:
        k = item["id"]["k"]
        if k in by and "value" in item:
            by[k]["rows"] = [{"value": "" if r.get("value") is None else str(r.get("value")),
                              "p": "" if r.get("p") is None else str(r.get("p"))}
                             for r in item["value"] or []]
    new = [by[r["key"]] for r in model or [] if r["key"] in by]
    if new == (model or []):
        raise PreventUpdate
    return new


clientside_callback(
    """function (kind, dist) {
        var on = {}, off = {display: "none"};
        return [kind === "independent" ? on : off, kind === "independent" ? on : off,
                kind === "dependent" ? on : off,
                dist === "pdf" ? off : on, dist === "pdf" ? on : off];
    }""",
    Output({"type": "ssv-part", "k": MATCH, "p": "indep"}, "style"),
    Output({"type": "ssv-part", "k": MATCH, "p": "distsel"}, "style"),
    Output({"type": "ssv-part", "k": MATCH, "p": "dep"}, "style"),
    Output({"type": "ssv-part", "k": MATCH, "p": "discrete"}, "style"),
    Output({"type": "ssv-part", "k": MATCH, "p": "pdf"}, "style"),
    Input({"type": "ssv", "k": MATCH, "f": "kind"}, "value"),
    Input({"type": "ssv", "k": MATCH, "f": "dist"}, "value"),
    prevent_initial_call=True)


@callback(Output({"type": "ssv-lbl", "k": ALL, "f": ALL}, "children"),
          Input("ss-vars", "data"), prevent_initial_call=True)
def labels(model):
    """The labels that hold a variable's name (p(R) ∝, R =, R_min …), renamed with it (an
    unreadable name leaves them as they were)."""
    names = {}
    for r in model or []:
        try:
            names[r["key"]] = generic.pretty(generic.name_of(r.get("name")))
        except (ValueError, KeyError):
            pass
    out = []
    for o in ctx.outputs_list:
        k, f = o["id"]["k"], o["id"]["f"]
        n = names.get(k)
        if n is None:
            out.append(no_update)
        else:
            out.append({"pdf": f"p({n}) ∝", "expr": f"{n} =",
                        "lims": f"in p: {n}_min, {n}_max"}[f])
    return out


@callback(Output({"type": "ssv-axes", "k": MATCH}, "children"),
          Input({"type": "ssv", "k": MATCH, "f": "file"}, "value"),
          State("ss-vars", "data"), State("editor-file", "data"))
def table_axes(path, model, efile):
    """A joint table's axes, once its file is read (again when it changes)."""
    key = ctx.outputs_list["id"]["k"]
    r = next((x for x in model or [] if x.get("key") == key), {"key": key})
    path = (path or "").strip()
    if not path:
        return html.Div("Give the table's .npz file.", className="muted")
    full = os.path.expanduser(path)
    if not os.path.isabs(full) and _folder(efile):
        full = os.path.join(_folder(efile), full)
    try:
        A, coords = joint.load(full)
    except ValueError as err:
        return html.Div(f"✕ {err}", className="err")
    shape = " × ".join(str(n) for n in A.shape)
    return [html.Div(f"{os.path.basename(full)}: {shape} ({A.size:,} entries)",
                     className="muted"), *axis_rows(dict(r, key=key), A.shape, coords)]


@callback(Output({"type": "ssv-chips", "k": ALL}, "children"),
          Input("ss-vars", "data"), prevent_initial_call=True)
def chips(model):
    """Under each card's equations: the variables they can use without a loop, as buttons
    (assets/ssv_chips.js puts a clicked one at the cursor of the box last typed in)."""
    can = generic.insertable(model or [])
    lims = generic.limit_insertable(model or [])
    out = []
    for o in ctx.outputs_list:
        k = o["id"]["k"]
        names, lnames = can.get(k, []), lims.get(k, [])
        # (equation chips while an equation is edited, limit chips — other variables'
        # limits only — while a limit is: style.css picks by the box in focus)
        out.append([html.Span("insert", className="muted ssv-chips-lab")] + [
            html.Button(label, className="ssv-chip ssv-chip-eq", **{"data-latex": latex},
                        type="button", title=f"insert {label}")
            for label, latex in names] + [
            html.Button(label, className="ssv-chip ssv-chip-lim", **{"data-latex": latex},
                        type="button", title=f"insert {label} (a limit: the same for every "
                                             "particle)")
            for label, latex in lnames] if names or lnames else [])
    return out


@callback(Output({"type": "ssv-rows", "k": MATCH}, "data", allow_duplicate=True),
          Input({"type": "ssv-addrow", "k": MATCH}, "n_clicks"),
          State({"type": "ssv-rows", "k": MATCH}, "data"), prevent_initial_call=True)
def add_value(n, rows):
    if not n:
        raise PreventUpdate
    return (rows or []) + [{"value": "", "p": "1"}]


@callback(Output("ss-template-row", "style"), Input("ss-ver", "value"), prevent_initial_call=True)
def template_row(v):
    return None if v == "template" else HIDE


@callback(Output("ss-rng-fn-row", "style"), Input("ss-rng", "value"), prevent_initial_call=True)
def rng_fn_row(v):
    return None if v == "custom" else HIDE


@callback(Output("ss-out", "value"), Input(VIEW, "data"), State("editor-file", "data"),
          State("ss-out", "value"), prevent_initial_call=True)
def out_path(_view, efile, cur):
    """A file next to the deck."""
    if cur:
        raise PreventUpdate
    return default_out(efile)


FORM = [Input("ss-vars", "data"), Input("ss-par", "value"), Input("ss-seed", "value"),
        Input("ss-strength", "value"), Input("ss-rng", "value"), Input("ss-rng-fn", "value"),
        Input("ss-bias", "value")]


@callback(Output("ss-report", "children"), Output("ss-plot", "figure"),
          Output("ss-plot", "style"), Output("ss-order-note", "children"),
          Output({"type": "ssv-spark", "k": ALL}, "children"),
          Output({"type": "ssv-msg", "k": ALL}, "children"),
          Output("ss-preview-of", "data"),
          *FORM, Input(VIEW, "data"), State("editor", "value"),
          State("panel-tabs", "data"), State("ds-result", "data"),
          State("editor-file", "data"), State("ss-preview-of", "data"),
          prevent_initial_call=True)
def preview(model, par, seed, strength, rng_kind, rng_fn, bias, _view, text, tab, dx,
            efile, was):
    """16 384 particles: the report, the plots, and each card's histogram and notes (when
    the tab opens, and on every change of the source). The deck is only the spare surface
    number of its records: an edit that leaves that (and the importances it is biased by)
    as they were draws nothing again."""
    if tab != "Sources":
        raise PreventUpdate
    of = drawn.digest([model, par, seed, strength, rng_kind, rng_fn, bias,
                       ss.dummy_surface(text) if text else None,
                       dx if bias else None, (efile or {}).get("path")])
    if ctx.triggered_id == VIEW and of == was:
        raise PreventUpdate
    return (*_preview(model, par, seed, strength, rng_kind, rng_fn, bias, text, dx, efile),
            of)


def _preview(model, par, seed, strength, rng_kind, rng_fn, bias, text, dx, efile):
    keys = [o["id"]["k"] for o in ctx.outputs_list[4]]
    names = {}
    for r in model or []:
        try:
            names[r["key"]] = generic.name_of(r.get("name"))
        except ValueError:
            pass
    try:
        smp = _sample(model, PREVIEW_N, par, seed, strength, rng_kind, rng_fn, text, bias, dx,
                      efile)
    except generic.VarError as err:
        msgs = [html.Span(f"✕ {err}", className="err") if k == err.key else "" for k in keys]
        return (html.Span(f"✕ {err}", className="err"), no_update, HIDE, "", [""] * len(keys),
                msgs)
    except (ValueError, ArithmeticError) as err:
        return (html.Span(f"✕ {err}", className="err"), no_update, HIDE, "", [""] * len(keys),
                [""] * len(keys))
    tables = {r["key"]: r for r in model or [] if r.get("kind") == "joint"}
    sparks, msgs = [], []
    for k in keys:
        if k in tables:                          # a joint table: each of its variables
            sparks.append([html.Div([html.B(generic.pretty(n), className="ssv-spark-name"),
                                     spark(smp.local[n], smp.weights)])
                           for n in generic.axis_names(tables[k]) if n and n in smp.local])
            msgs.append([html.Div(m, className="warn" if m.startswith("⚠") else "muted")
                         for m in smp.by_var.get(k, [])])
            continue
        n = names.get(k)
        x = smp.local.get(n) if n else None
        if n in ("u", "v", "w"):                         # what is written: normalised
            x = getattr(smp, n)
        sparks.append(spark(x, smp.weights) if x is not None else "")
        notes = smp.by_var.get(n, [])
        msgs.append([html.Div(m, className="warn" if m.startswith("⚠") else "muted")
                     for m in notes])
    return report(smp, True), figure(smp), {"display": "block"}, "", sparks, msgs


def file_size(n) -> int:
    """Bytes of an RSSA file of n particles (MCNP6 tracks; the header is about 1 kB)."""
    return int(n or 0) * ss.BYTES_PER_PARTICLE + 1000


def _bytes(b: float) -> str:
    for unit, k in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6), ("kB", 1e3)):
        if b >= k:
            return f"{b / k:,.3g} {unit}"
    return f"{b:,.0f} bytes"


@callback(Output("ss-n-size", "children"), Input("ss-n", "value"))
def size_estimate(n):
    """What the file will take on disk: 96 bytes a particle."""
    try:
        n = int(n or 0)
    except (TypeError, ValueError):
        return ""
    if n < 1:
        return ""
    b = file_size(n)
    note = f"≈ {_bytes(b)} on disk ({ss.BYTES_PER_PARTICLE} bytes a particle)"
    if b > BIG_FILE:
        return html.Span(f"⚠ {note}: over {_bytes(BIG_FILE)}. Check the disk has room "
                         f"(and twice that while it is written); fewer particles, more "
                         f"weight each, often do as well", className="warn")
    return note


def _write_job(job, args, n, path, ver, tmpl, title):
    """Sample and write a piece at a time (job.log between pieces: Stop works there)."""
    import time
    model, par, seed, strength, rng_kind, rng_fn, text, bias, dx, efile = args
    t0 = time.time()
    seed = _seed(seed)

    def samples():
        done, k = 0, 0
        while done < n:
            job.log(f"Sampled and written {done:,} of {n:,} particles "
                    f"({_bytes(file_size(done))}, {time.time() - t0:,.0f} s)")
            m = min(PIECE, n - done)
            yield _sample(model, m, par, None if seed is None else seed + k, strength,
                          rng_kind, rng_fn, text, bias, dx, efile)
            done += m
            k += 1
        job.log(f"Joining the header and the {n:,} particles")

    os.makedirs(os.path.dirname(path), exist_ok=True)
    ss.write_pieces(samples(), path, n, version=ver if ver != "template" else "6.3",
                    template=tmpl, title=title)
    sid = ss.dummy_surface(text or "")
    return {"path": path, "surface": sid, "n": n, "size": os.path.getsize(path),
            "seconds": time.time() - t0}


@callback(Output("ss-msg", "children"), Output("ss-job", "data"),
          Output("ss-poll", "disabled"), Output("ss-stop", "style"),
          Input("ss-write", "n_clicks"), *[State(i.component_id, i.component_property)
                                           for i in FORM],
          State("ss-n", "value"), State("ss-ver", "value"), State("ss-template", "value"),
          State("ss-out", "value"), State("editor", "value"), State("editor-file", "data"),
          State("ds-result", "data"), prevent_initial_call=True)
def write(_n, model, par, seed, strength, rng_kind, rng_fn, bias, n, ver, template, out,
          text, efile, dx):
    """Start sampling the source and writing the file (a job: a big file takes a while)."""
    try:
        if not (out or "").strip():
            raise ValueError("give the output file")
        n = int(n or 0)
        if not 1 <= n <= MAX_N:
            raise ValueError(f"particles: 1 to {MAX_N:,}")
        path = os.path.abspath(os.path.expanduser(out.strip()))
        tmpl = None
        if ver == "template":
            tmpl = os.path.expanduser((template or "").strip())
            if not tmpl:
                raise ValueError("give the file to copy the header from")
        title = os.path.basename((efile or {}).get("path") or "") or "mcnp-suite"
        sid = ss.dummy_surface(text or "")
        args = (model, par, seed, strength, rng_kind, rng_fn, text, bias, dx, efile)
        jid = jobs.start("rssa", _write_job, args, n, path, ver, tmpl,
                         f"{title}: arbitrary source (dummy surface {sid})")
    except (ValueError, OSError) as err:
        return html.Span(f"✕ {err}", className="warn"), no_update, True, HIDE
    return "Writing…", jid, False, {}


@callback(Output("ss-msg", "children", allow_duplicate=True),
          Output("ss-written", "data"), Output("ss-poll", "disabled", allow_duplicate=True),
          Output("ss-stop", "style", allow_duplicate=True),
          Input("ss-poll", "n_intervals"), Input("ss-stop", "n_clicks"),
          State("ss-job", "data"), prevent_initial_call=True)
def write_progress(_t, _stop, jid):
    """How far the file is; when done, what was written (or why not)."""
    j = jobs.get(jid)
    if j is None:
        return no_update, no_update, True, HIDE
    if ctx.triggered_id == "ss-stop":
        jobs.cancel(jid)
        return "Stopping…", no_update, no_update, no_update
    if j.status == "running":
        return (j.lines[-1] if j.lines else "Writing…"), no_update, no_update, no_update
    if j.status == "done":
        r = j.result
        msg = html.Div(f"✓ Wrote {os.path.basename(r['path'])}: {r['n']:,} particles "
                       f"({_bytes(r['size'])}, {r['seconds']:.1f} s)")
        return msg, {"path": r["path"], "surface": r["surface"], "n": r["n"]}, True, HIDE
    if j.status == "cancelled":
        return "Stopped: no file written", no_update, True, HIDE
    err = (j.error or "").split(": ", 1)[-1]
    return html.Span(f"✕ {err}", className="warn"), no_update, True, HIDE


@callback(Output("ss-use", "disabled"), Output("ss-use-status", "children"),
          Output("ss-run-line", "children"),
          Input("ss-written", "data"), State("editor", "value"),
          State("editor-file", "data"), Input(VIEW, "data"), prevent_initial_call=True)
def use_status(w, text, efile, _view):
    """Whether the deck reads the written file, and how to run with it."""
    ssr = ss.ssr_in(text or "")
    deck = f"Deck: {ssr.split('$')[0].strip()}" if ssr else "Deck: no SSR card yet"
    if not w:
        return True, deck, ""
    line = "Run with:  " + ss.run_line((efile or {}).get("path"), w["path"])
    name = os.path.basename(w["path"])
    done = bool(ssr) and f"OLD={w['surface']}" in ssr and name in (text or "")
    return done, deck + (" ✓" if done else ""), line


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("ss-confirm", "displayed"), Output("ss-confirm", "message"),
          Input("ss-use", "n_clicks"), Input("ss-confirm", "submit_n_clicks"),
          State("ss-written", "data"), State("editor", "value"),
          prevent_initial_call=True)
def use(_n, _ok, w, text):
    """Make the deck read the file (SSR, after a confirmation)."""
    if not w or text is None:
        raise PreventUpdate
    from ..source import decay
    has_sdef = any(ln.strip().lower().startswith("sdef") for ln in text.splitlines())
    if ctx.triggered_id == "ss-use" and has_sdef and not ss.ssr_in(text):
        n = len(decay.source_distributions(text))
        return (no_update, True, "Replace the deck's SDEF" +
                (f" (and the {n} distribution{'s' if n != 1 else ''} it uses)" if n else "")
                + f" with SSR OLD={w['surface']} TR=… (the arbitrary source)?")
    try:
        new, notes = ss.use_in_deck(text, w)
    except ValueError as err:
        return {"text": text, "message": f"✕ {err}"}, False, no_update
    card_ = ss.ssr_in(new).split("$")[0].strip()
    msg = f"{card_}: reads {os.path.basename(w['path'])} (rssa=)"
    if notes:
        msg += " · ⚠ " + "; ".join(notes)
    return {"text": new, "message": msg}, False, no_update
