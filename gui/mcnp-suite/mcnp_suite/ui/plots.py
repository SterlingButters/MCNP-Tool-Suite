"""Figure builders. Return plain Plotly figure dicts (what dcc.Graph renders).

Cross-section figures:
  left axis   microscopic σ (b) per constituent and reaction
              color = constituent (fixed categorical order by position in the
              material, never cycled; past 8 the rest are gray), dash = reaction
  right axis  mixture macroscopic Σ (1/cm) or mean free path λ = 1/Σ (cm),
              drawn in ink at heavier weight so it can't be read against the left axis
The legend is a key only (clicks disabled); constituents and reactions are
chosen with the panel controls.
"""
from __future__ import annotations

import numpy as np

SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
OTHER = "#a3a7ac"
INK = "#23262a"
MUTED = "#8a9097"
GRID = "#eef0f2"
AXIS = "#d5d9dd"
DASH = {"total": "solid", "elastic": "dash", "coherent": "dash", "inelastic": "dashdot",
        "incoherent": "dashdot", "absorption": "dot", "photoelectric": "dot",
        "fission": "longdash", "pair": "longdash"}
FONT = dict(family="Inter, system-ui, -apple-system, sans-serif", size=11, color="#3b3f45")
PAPER = "#ffffff"
HOVER = "#ffffff"


def use_theme(palette: dict) -> None:
    """Take the suite theme's colours (themes.apply calls this on every page load)."""
    from . import themes
    global SERIES, OTHER, INK, MUTED, GRID, AXIS, FONT, PAPER, HOVER
    c = themes.plot_colors(palette)
    SERIES = themes.series(palette)
    INK, MUTED, GRID, AXIS = c["ink"], c["muted"], c["grid"], c["axis"]
    OTHER = c["muted"]
    PAPER, HOVER = c["paper"], c["hover"]
    FONT = dict(FONT, color=c["font"])


def color_for(position: int) -> str:
    """The data colour of series ``position``."""
    return SERIES[position] if position < len(SERIES) else OTHER


# ------------------------------------------------------------------ helpers
def decimate(E: np.ndarray, y: np.ndarray, bins: int = 700):
    """Keep the min and max of each log-energy bin so resonances survive."""
    E, y = np.asarray(E, float), np.asarray(y, float)
    keep = (E > 0) & (y > 0)
    E, y = E[keep], y[keep]
    if len(E) <= 2 * bins:
        return E, y
    edges = np.searchsorted(np.log(E), np.linspace(np.log(E[0]), np.log(E[-1]), bins + 1))
    idx = [0, len(E) - 1]
    for a, b in zip(edges[:-1], edges[1:]):
        if b > a:
            seg = y[a:b]
            idx += [a + int(np.argmin(seg)), a + int(np.argmax(seg))]
    idx = np.unique(idx)
    return E[idx], y[idx]


def _axis(title: str, **extra) -> dict:
    ax = dict(type="log", title=dict(text=title, standoff=6), showgrid=True, gridcolor=GRID,
              linecolor=AXIS, ticks="outside", tickcolor=AXIS, exponentformat="power",
              zeroline=False)
    ax.update(extra)
    return ax


def _layout(height: int, y_title: str, y2_title: str | None, revision) -> dict:
    lay = dict(
        height=height, margin=dict(l=58, r=62 if y2_title else 14, t=10, b=40),
        paper_bgcolor=PAPER, plot_bgcolor=PAPER, font=FONT,
        hovermode="closest", hoverlabel=dict(bgcolor=HOVER, bordercolor=AXIS, font=FONT),
        xaxis=_axis("Energy (MeV)", showspikes=True, spikemode="across", spikethickness=1,
                    spikecolor=AXIS, spikedash="solid"),
        yaxis=_axis(y_title),
        legend=dict(orientation="h", x=0, y=-0.22, yanchor="top", itemclick=False,
                    itemdoubleclick=False, font=dict(size=10.5), tracegroupgap=4),
        uirevision=revision,
    )
    if y2_title:
        lay["yaxis2"] = _axis(y2_title, overlaying="y", side="right", showgrid=False)
    return lay


def _floats(a: np.ndarray) -> list:
    return [float(v) for v in a]


# --------------------------------------------------------------- xs figure
def _shade(color: str, t: float) -> str:
    """``color`` mixed with white (t = 0: as is, 1: white)."""
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return "#{:02x}{:02x}{:02x}".format(*(round(c + (255 - c) * t) for c in (r, g, b)))


# Plotly's dash patterns (line width ~1.4), as SVG stroke-dasharray: for keys drawn
# outside the figure (the cross-section explorer's line key)
DASH_SVG = {"solid": "", "dot": "3,3", "dash": "9,9", "longdash": "15,15",
            "dashdot": "9,3,3,3", "longdashdot": "15,6,3,6"}


def xs_figure(micro, macros, reactions, secondary="sigma", revision=None, height=360,
              groups=None) -> dict:
    """Microscopic σ of nuclides (left axis) and the macroscopic Σ (or λ) of materials
    (right axis), one line style per reaction (keyed outside the figure: DASH).

    micro: [(key, label, {energy, reaction: σ})], the nuclides to draw; groups: key ->
    element symbol: a nuclide wears its element's colour (its isotopes lighter shades of
    it), and the legend lists nuclides under their element (a click hides the element).
    macros: [((name, detail), {energy, reaction: Σ})], one per material, thick lines
    (detail: shown on hover).
    secondary: "sigma" (Σ, 1/cm) | "mfp" (λ, cm) | None (no right axis).
    The legend's entries are the curves themselves (each nuclide's / material's first)."""
    groups = groups or {}
    have = [r for r in reactions if any(r in d for _, _, d in micro)
            or any(r in d for _, d in macros)]
    reactions = sorted(have, key=lambda r: (r != "total", reactions.index(r)))  # total first
    y2 = None
    if macros and secondary:
        y2 = "Σ macroscopic (cm⁻¹)" if secondary == "sigma" else "λ mean free path (cm)"
    traces = []
    order = list(dict.fromkeys(groups.get(k, label) for k, label, _ in micro))
    members: dict = {}
    for k, label, _d in micro:
        members.setdefault(groups.get(k, label), []).append(k)
    titled = set()
    for k, label, d in micro:
        el = groups.get(k, label)
        i = order.index(el)
        base = SERIES[i] if i < len(SERIES) else OTHER
        sibs = members[el]
        color = _shade(base, 0.55 * sibs.index(k) / max(len(sibs) - 1, 1)) if len(sibs) > 1 \
            else base
        first = True
        for r in reactions:
            if r not in d:
                continue
            E, y = decimate(d["energy"], d[r])
            tr = dict(
                type="scatter", x=_floats(E), y=_floats(y), mode="lines",
                name=label if first else f"{label} · {r}", showlegend=first,
                legendgroup=el, legendrank=1 + i * 1000 + sibs.index(k),
                line=dict(color=color, dash=DASH.get(r, "solid"), width=1.4),
                meta=f"{label} · {r}",
                hovertemplate="<b>%{meta}</b><br>%{x:.4g} MeV<br>σ = %{y:.4g} b<extra></extra>")
            if first and el not in titled:
                tr["legendgrouptitle"] = dict(text=el, font=dict(size=11, color=INK))
                titled.add(el)
            traces.append(tr)
            first = False
    if y2:
        unit = "cm⁻¹" if secondary == "sigma" else "cm"
        sym = "Σ" if secondary == "sigma" else "λ"
        palette = [INK] + list(reversed(SERIES))
        for j, (label, d) in enumerate(macros):
            label, detail = label if isinstance(label, tuple) else (label, "")
            color = palette[j % len(palette)]
            first = True
            for r in reactions:
                if r not in d:
                    continue
                v = np.asarray(d[r], float)
                v = v if secondary == "sigma" else np.divide(1.0, v, out=np.zeros_like(v),
                                                             where=v > 0)
                E, y = decimate(d["energy"], v)
                traces.append(dict(
                    type="scatter", x=_floats(E), y=_floats(y), mode="lines", yaxis="y2",
                    name=label if first else f"{label} · {r}",
                    showlegend=first, legendgroup=f"material {j}",
                    legendrank=100000 + j,
                    meta=f"{label} · {r}" + (f" ({detail})" if detail else ""),
                    line=dict(color=color, dash=DASH.get(r, "solid"), width=2.4),
                    hovertemplate=f"<b>%{{meta}}</b><br>%{{x:.4g}} MeV<br>{sym} = "
                                  f"%{{y:.4g}} {unit}<extra></extra>"))
                if first:
                    traces[-1]["legendgrouptitle"] = dict(
                        text=f"Materials ({sym}, right)" if j == 0 else "",
                        font=dict(size=11, color=INK))
                first = False
    lay = _layout(height, "σ microscopic (b)", y2, revision)
    # a vertical legend on the right, grouped by element; it scrolls when long
    # (placed against the figure's right edge, past the right axis's ticks and title)
    lay["legend"] = dict(orientation="v", xref="container", x=1, xanchor="right",
                         y=1, yanchor="top", itemclick="toggle",
                         itemdoubleclick="toggleothers", groupclick="togglegroup",
                         font=dict(size=10.5), tracegroupgap=8,
                         bgcolor="rgba(255,255,255,0)", itemwidth=30)
    lay["showlegend"] = bool(traces)
    longest = max([len(t["name"]) for t in traces if t.get("showlegend")] + [14])
    lay["margin"]["r"] = (66 if y2 else 14) + int(min(260, 46 + 6.4 * longest))
    return {"data": traces, "layout": lay}


def transmission_figure(curves, revision=None, height=300) -> dict:
    """Transmission exp(−Σ Σt·t) of an attenuator against energy: [(particle, E, T)]."""
    traces = []
    for i, (particle, E, T) in enumerate(curves):
        Ed, Td = decimate(np.asarray(E, float), np.maximum(np.asarray(T, float), 1e-13))
        traces.append(dict(type="scatter", x=_floats(Ed), y=_floats(Td), mode="lines",
                           name=particle, line=dict(color=color_for(i), width=1.8),
                           hovertemplate=f"<b>{particle}</b><br>%{{x:.4g}} MeV<br>"
                                         "transmission %{y:.4g}<extra></extra>"))
    lay = _layout(height, "transmission exp(−Σ Σt·t)", None, revision)
    # below 1e-12 nothing gets through anyway (and a "thin" attenuator shouldn't go there)
    lo = min([min(t["y"]) for t in traces if t["y"]] + [1.0])
    lay["yaxis"]["range"] = [max(np.log10(max(lo, 1e-12)) - 0.2, -12.2), 0.15]
    lay["showlegend"] = len(traces) > 1
    lay["legend"] = dict(orientation="h", x=1, xanchor="right", y=1.02, yanchor="bottom",
                         bgcolor="rgba(0,0,0,0)")
    return {"data": traces, "layout": lay}


def response_figure(name: str, energy, values, units: str, color: str = SERIES[0],
                    revision=None, height=280) -> dict:
    """A response function on log-log axes."""
    E, v = np.asarray(energy, float), np.asarray(values, float)
    lay = _layout(height, units or "response", None, revision)
    lay["margin"]["b"] = 40
    lay["showlegend"] = False
    trace = dict(type="scatter", x=_floats(E), y=_floats(v), mode="lines+markers", name=name,
                 line=dict(color=color, width=2), marker=dict(size=8, color=color, line=dict(color=PAPER, width=2)),
                 hovertemplate="%{x:.4g} MeV<br>%{y:.4g}<extra></extra>")
    if np.any(v <= 0):
        lay["yaxis"]["type"] = "linear"
    return {"data": [trace], "layout": lay}


def _rgba(color: str, a: float) -> str:
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},{a})"


def convergence_figure(nps, mean, error, fom, vov=None, revision=None) -> dict:
    """A tally fluctuation chart in stacked panels against histories: the mean with
    ±1σ, the relative error with a 1/√N line through its last point, the variance of the
    variance (when known) with MCNP's 0.1, and the figure of merit. The last half of the
    run, where MCNP's checks look, is shaded."""
    n = np.asarray(nps, float)
    m, e, f = (np.asarray(a, float) for a in (mean, error, fom))
    rows = [("mean ± 1σ", "mean"), ("rel. error", "error")]
    if vov is not None:
        rows.append(("VOV", "vov"))
    rows.append(("FOM", "fom"))
    k = len(rows)
    gap = 0.035
    h = (1 - gap * (k - 1)) / k
    lay = _layout(150 * k + 40, "", None, revision)
    lay["showlegend"] = False
    lay["margin"].update(t=8, b=40, l=64)
    lay.pop("yaxis")
    lay["xaxis"].update(type="log", title=dict(text="histories"), anchor=f"y{k}")
    data = []
    shapes = []
    for i, (title, key) in enumerate(rows):
        ax = "" if i == 0 else str(i + 1)
        top = 1 - i * (h + gap)
        y = _axis(title)
        y.update(domain=[top - h, top], title=dict(text=title, font=dict(size=11)),
                 type="log" if key == "error" else "linear")
        lay[f"yaxis{ax}"] = y
        if i:
            lay[f"xaxis{ax}"] = dict(lay["xaxis"], matches="x", showticklabels=i == k - 1,
                                     title=dict(text="histories" if i == k - 1 else ""),
                                     anchor=f"y{ax}")
        xa, ya = f"x{ax}", f"y{ax}"
        shapes.append(dict(type="rect", xref=xa, yref=f"{ya} domain", x0=float(n[-1]) / 2,
                           x1=float(n[-1]), y0=0, y1=1, fillcolor=MUTED, opacity=0.08,
                           line=dict(width=0), layer="below"))
        line = dict(color=SERIES[0], width=2)
        mk = dict(size=6, color=SERIES[0])
        hov = "%{x:.3s} histories<br>%{y:.4g}<extra></extra>"
        if key == "mean":
            lo, hi = m * (1 - e), m * (1 + e)
            data += [dict(type="scatter", x=_floats(n), y=_floats(hi), mode="lines",
                          line=dict(width=0), xaxis=xa, yaxis=ya, hoverinfo="skip"),
                     dict(type="scatter", x=_floats(n), y=_floats(lo), mode="lines",
                          line=dict(width=0), fill="tonexty", fillcolor=_rgba(SERIES[0], 0.22),
                          xaxis=xa, yaxis=ya, hoverinfo="skip"),
                     dict(type="scatter", x=_floats(n), y=_floats(m), mode="lines+markers",
                          line=line, marker=mk, xaxis=xa, yaxis=ya, hovertemplate=hov)]
        elif key == "error":
            ref = e[-1] * np.sqrt(n[-1] / n)
            data += [dict(type="scatter", x=_floats(n), y=_floats(e), mode="lines+markers",
                          line=line, marker=mk, xaxis=xa, yaxis=ya, hovertemplate=hov),
                     dict(type="scatter", x=_floats(n), y=_floats(ref), mode="lines",
                          line=dict(color=MUTED, width=1.4, dash="dot"), xaxis=xa, yaxis=ya,
                          hoverinfo="skip")]
        elif key == "vov":
            v = np.asarray(vov, float)
            data.append(dict(type="scatter", x=_floats(n), y=_floats(v), mode="lines+markers",
                             line=line, marker=mk, xaxis=xa, yaxis=ya, hovertemplate=hov))
            shapes.append(dict(type="line", xref=f"{xa} domain", yref=ya, x0=0, x1=1, y0=0.1,
                               y1=0.1, line=dict(color=MUTED, width=1.2, dash="dash")))
        else:
            data.append(dict(type="scatter", x=_floats(n), y=_floats(f), mode="lines+markers",
                             line=line, marker=mk, xaxis=xa, yaxis=ya, hovertemplate=hov))
    lay["shapes"] = shapes
    return {"data": data, "layout": lay}


def bins_figure(bounds, axis: str, unit: str, revision=None, height=150) -> dict:
    """Bin bounds as a rug on the axis they live on (log for energy/time)."""
    b = np.asarray(bounds, float)
    lay = _layout(height, "", None, revision)
    log = axis in ("energy", "time") and np.all(b > 0)
    lay["xaxis"]["type"] = "log" if log else "linear"
    lay["xaxis"]["title"]["text"] = {"energy": "Energy (MeV)", "time": "Time (shakes)",
                                     "cosine": "cosine"}.get(axis, unit)
    lay["yaxis"].update(visible=False, type="linear", range=[-1, 1], showgrid=False)
    lay["margin"].update(t=6, b=40, l=20)
    lay["showlegend"] = False
    lay["hovermode"] = "closest"
    edges = dict(type="scatter", x=_floats(b), y=[0.0] * len(b), mode="markers",
                 marker=dict(symbol="line-ns", size=18, line=dict(width=1.6, color=SERIES[0])),
                 hovertemplate=f"upper bound %{{x:.5g}} {unit}<extra></extra>")
    return {"data": [edges], "layout": lay}


# --------------------------------------------------------------- MCTAL tallies
AXIS_TITLES = {"e": "Energy (MeV)", "t": "Time (shakes)", "c": "Cosine",
               "f": "Cell / surface / detector", "d": "Total / direct · flagged",
               "u": "User bin", "s": "Segment", "m": "Multiplier"}


def _num_or_none(a) -> list:
    return [float(v) if np.isfinite(v) else None for v in np.asarray(a, float)]


def tally_figure(series, axis: str, y_title: str, log_y: bool = True, revision=None,
                 height=320, ghosts=()) -> dict:
    """One MCTAL tally along one axis.

    series: [(label, x, values, relerr)].  For e / t / c, ``x`` is (lower, upper) bin
    edges and the line is a histogram (step); for the other axes ``x`` is the bin labels
    and the figure is grouped bars.  Error bars are 1 σ (value × relative error).  Log x
    for energy / time when every edge is positive."""
    lay = _layout(height, y_title, None, revision)
    lay["legend"].update(itemclick="toggle", itemdoubleclick="toggleothers")
    lay["showlegend"] = len(series) > 1 or bool(ghosts)
    lay["xaxis"]["title"]["text"] = AXIS_TITLES.get(axis, axis)
    data = []
    binned = axis in ("e", "t", "c")
    pos = [v for _, _, vals, _ in series for v in np.asarray(vals, float) if np.isfinite(v)]
    if not log_y or not pos or min(pos) <= 0:
        lay["yaxis"]["type"] = "linear"
    if binned:
        # energy: log when every upper edge is > 0 (MCNP's first bin starts at 0, drawn from
        # its marker); time: log only when every finite edge is > 0 (a 0 - 10 sh bin is real)
        if axis == "e":
            logx = all(np.all(np.asarray(up, float) > 0) for _, (lo, up), _, _ in series)
        elif axis == "t":
            logx = all(np.all(e[np.isfinite(e)] > 0) for e in
                       (np.r_[np.asarray(lo, float), np.asarray(up, float)]
                        for _, (lo, up), _, _ in series))
        else:
            logx = False
        lay["xaxis"]["type"] = "log" if logx else "linear"
        unit = {"e": "MeV", "t": "sh", "c": ""}[axis]
        for i, ((lo, up), v) in enumerate(ghosts):     # rebinned: the fine bins, faint
            lo, up, v = np.asarray(lo, float), np.asarray(up, float), np.asarray(v, float)
            first = lo[0] if np.isfinite(lo[0]) and (lay["xaxis"]["type"] == "linear" or lo[0] > 0) \
                else None
            data.append(dict(type="scatter", x=_num_or_none(([first] if first is not None else [])
                                                            + list(up)),
                             y=_num_or_none(([v[0]] if first is not None else []) + list(v)),
                             mode="lines", name="fine bins", showlegend=i == 0,
                             legendgroup="fine", hoverinfo="skip", opacity=0.35,
                             line=dict(color=color_for(i), width=1, shape="vh")))
        for i, (label, (lo, up), v, err) in enumerate(series):
            lo, up, v = np.asarray(lo, float), np.asarray(up, float), np.asarray(v, float)
            first = lo[0] if np.isfinite(lo[0]) and (lay["xaxis"]["type"] == "linear" or lo[0] > 0) \
                else None
            xs = ([first] if first is not None else []) + list(up)
            ys = ([v[0]] if first is not None else []) + list(v)
            data.append(dict(type="scatter", x=_num_or_none(xs), y=_num_or_none(ys),
                             mode="lines", name=str(label),
                             line=dict(color=color_for(i), width=2, shape="vh"), hoverinfo="skip",
                             legendgroup=str(i)))
            mid = np.where(np.isfinite(lo) & (lo > 0), np.sqrt(np.abs(lo * up)), up) \
                if lay["xaxis"]["type"] == "log" else np.where(np.isfinite(lo), (lo + up) / 2, up)
            data.append(dict(type="scatter", x=_num_or_none(mid), y=_num_or_none(v), mode="markers",
                             marker=dict(size=4, color=color_for(i)), showlegend=False,
                             legendgroup=str(i), name=str(label),
                             error_y=dict(type="data", array=_num_or_none(v * np.asarray(err, float)),
                                          thickness=1, width=0, color=color_for(i)),
                             customdata=[[a, b, e] for a, b, e in zip(_num_or_none(lo), _num_or_none(up),
                                                                         _num_or_none(err))],
                             hovertemplate=(f"<b>{label}</b><br>%{{customdata[0]:.4g}} – "
                                            f"%{{customdata[1]:.4g}} {unit}<br>%{{y:.5e}} "
                                            "± %{customdata[2]:.4f}<extra></extra>")))
    else:
        lay["xaxis"].update(type="category", showspikes=False)
        lay["barmode"] = "group"
        for i, (label, cats, v, err) in enumerate(series):
            v = np.asarray(v, float)
            data.append(dict(type="bar", x=[str(c) for c in cats], y=_num_or_none(v), name=str(label),
                             marker=dict(color=color_for(i)),
                             error_y=dict(type="data", array=_num_or_none(v * np.asarray(err, float)),
                                          thickness=1, width=3, color=INK),
                             customdata=_num_or_none(err),
                             hovertemplate=(f"<b>{label}</b><br>%{{x}}<br>%{{y:.5e}} "
                                            "± %{customdata:.4f}<extra></extra>")))
    return {"data": data, "layout": lay}


def kcode_figure(columns, settle: int, revision=None, height=240) -> dict:
    """keff per cycle: columns = [(name, values)]; the settle (inactive) cycles shaded."""
    lay = _layout(height, "keff", None, revision)
    lay["xaxis"].update(type="linear", title=dict(text="cycle", standoff=6))
    lay["yaxis"]["type"] = "linear"
    lay["legend"].update(itemclick="toggle", itemdoubleclick="toggleothers")
    n = max((len(v) for _, v in columns), default=0)
    if settle:
        lay["shapes"] = [dict(type="rect", xref="x", yref="paper", x0=0.5, x1=settle + 0.5,
                              y0=0, y1=1, fillcolor=GRID, line=dict(width=0), layer="below")]
    data = [dict(type="scatter", x=list(range(1, n + 1)), y=_num_or_none(v), mode="lines",
                 name=name, line=dict(color=color_for(i), width=1.8),
                 hovertemplate=f"{name}<br>cycle %{{x}}: %{{y:.5f}}<extra></extra>")
            for i, (name, v) in enumerate(columns)]
    return {"data": data, "layout": lay}


def distribution_figure(curves, x_title: str = "value", log_x: bool = False, revision=None,
                        height=280) -> dict:
    """A source distribution's normalized density (and its bias, dashed)."""
    lay = _layout(height, "density (normalized)", None, revision)
    lay["xaxis"] = _axis(x_title, type="log" if log_x else "linear")
    lay["yaxis"]["type"] = "linear"
    lay["legend"]["y"] = -0.25
    data = []
    for k, c in enumerate(curves):
        col = SERIES[k % len(SERIES)]
        data.append(dict(type="scatter", x=c["x"], y=c["y"], mode=c["mode"], name=c["name"],
                         line=dict(color=col, width=2, dash="dash" if c["name"].startswith("SB")
                                   else "solid"),
                         marker=dict(size=7, color=col),
                         hovertemplate="%{x:.4g}<br>%{y:.4g}<extra></extra>"))
    return {"data": data, "layout": lay}
