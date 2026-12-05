"""The chart of nuclides (Z up, N across) as a Plotly heatmap, for picking a material's
nuclides: every nuclide with decay data (ENDF/B-VIII.0 decay sublibrary, ground states and isomers
listed with their ground state's square), every stable nuclide (IUPAC 2016 natural
abundances) and, past the decay data (roentgenium, Z = 111), AME2020's nuclides (no decay data: greyed, kept as given).

Colour schemes:
    mode        the main decay mode (stable, β⁻, β⁺/EC, α, IT, SF)
    half-life   log10 of the half-life in seconds (stable nuclides black)
    abundance   natural abundance (%) of the stable and primordial nuclides

    cells()                      [{Z, N, A, name, hl, modes, abundance}]
    figure(scheme, xr, yr)       the heatmap (names written in the squares when zoomed in)
    window(Z=None, N=None)       axis ranges centred on a Z and / or N
    at(Z, N) -> nuclide name     (the ground state)
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

from ..nucdata.elements import SYMBOLS, natural
from ..source import decay
from ..ui import plots

MODES = ["stable", "β⁻", "β⁺/EC", "α", "IT", "SF", "no data"]
MODE_COLORS = ["#1d1d1f", "#3f7fe0", "#e0533f", "#e8b20e", "#2bb3a3", "#9b59d0", "#8a9097"]
NO_DATA = ("no decay data (ENDF/B-VIII.0's decay sublibrary ends below it): it can be "
           "put in a material, but it is kept as given — it won't decay")
_MODE_OF = {"β-": "β⁻", "β+ & EC": "β⁺/EC", "EC": "β⁺/EC", "α": "α", "IT": "IT", "SF": "SF",
            "p": "β⁺/EC", "n": "β⁻"}      # (proton / neutron emitters: the side they sit on)
SCHEMES = [("mode", "decay mode"), ("half-life", "half-life"), ("abundance", "abundance")]
ZOOM_TEXT = 32                  # names in the squares when the view is narrower than this (N)


@lru_cache(maxsize=1)
def cells() -> Tuple[dict, ...]:
    """One record per (Z, N): the ground state (isomers noted)."""
    by: Dict[Tuple[int, int], dict] = {}
    abund = {(Z, A): f for Z, iso in natural().items() for A, f in iso}
    for name, rec in decay.chain_data().items():
        Z, A = decay.nuclide_za(name)
        iso = name[len(name.rstrip("mn")):] if name[-1] in "mn" else ""
        key = (Z, A - Z)
        if iso:
            by.setdefault(key, {"Z": Z, "N": A - Z, "A": A, "name": name[:-len(iso)],
                                "hl": math.inf, "modes": [], "isomers": []})
            by[key]["isomers"].append(name)
            continue
        cur = by.get(key, {"isomers": []})
        by[key] = {"Z": Z, "N": A - Z, "A": A, "name": name, "hl": rec["hl"],
                   "modes": list(rec.get("modes") or []), "isomers": cur["isomers"]}
    for (Z, A), f in abund.items():
        key = (Z, A - Z)
        c = by.setdefault(key, {"Z": Z, "N": A - Z, "A": A, "name": f"{SYMBOLS[Z]}-{A}",
                                "hl": math.inf, "modes": [], "isomers": []})
        c["abundance"] = f
    # past the decay data's heaviest element, the nuclides of AME2020 (no decay data:
    # shown greyed, kept as given)
    from ..materials.matdb import isotope_masses
    zdata = max((Z for Z, _ in by), default=0)
    for Z, A in isotope_masses():
        if Z > zdata and Z < len(SYMBOLS) and (Z, A - Z) not in by:
            by[(Z, A - Z)] = {"Z": Z, "N": A - Z, "A": A, "name": f"{SYMBOLS[Z]}-{A}",
                              "hl": math.nan, "modes": [], "isomers": [], "nodata": True}
    out = []
    for c in by.values():
        c.setdefault("abundance", 0.0)
        c["mode"] = ("no data" if c.get("nodata") else
                     "stable" if not math.isfinite(c["hl"]) else
                     _MODE_OF.get(c["modes"][0].split(" ")[0] if c["modes"][0] != "β+ & EC"
                                  else c["modes"][0], "β⁻") if c["modes"] else "stable")
        out.append(c)
    return tuple(sorted(out, key=lambda c: (c["Z"], c["N"])))


def at(Z: int, N: int) -> Optional[str]:
    """The nuclide at (Z, N) on the chart, or None."""
    for c in cells():
        if c["Z"] == Z and c["N"] == N:
            return c["name"]
    return None


def no_data(name: str) -> bool:
    """Whether a nuclide is on the chart without decay data (past fermium)."""
    return name in {c["name"] for c in cells() if c.get("nodata")}


def half_life_text(s: float) -> str:
    """A half-life in seconds as text in a fitting unit ('stable' for infinite)."""
    if not math.isfinite(s):
        return "stable"
    for unit, size in (("y", decay.YEAR), ("d", 86400.0), ("h", 3600.0), ("min", 60.0),
                       ("s", 1.0), ("ms", 1e-3), ("µs", 1e-6), ("ns", 1e-9)):
        if s >= size:
            return f"{s / size:.3g} {unit}"
    return f"{s:.3g} s"


def window(Z: Optional[int] = None, N: Optional[int] = None, half: int = 9):
    """(x range, y range) centred on Z and / or N; the other axis follows the valley of
    stability (N ≈ Z + 0.006 Z²)."""
    if Z is None and N is None:
        return None, None
    if Z is None:
        Z = max((c["Z"] for c in cells() if c["N"] == N and c["mode"] == "stable"),
                default=round(N / 1.3))
    if N is None:
        N = round(Z + 0.0064 * Z * Z)
    return [N - half - 0.5, N + half + 0.5], [Z - half * 0.6 - 0.5, Z + half * 0.6 + 0.5]


# the chart's extent: every element (Og, Z = 118) and the heaviest N there (N = 177).
# above the decay data's heaviest element the nuclides are AME2020's, without decay data
ZMAX, NMAX = 118, 177


def _grid(value, empty=None):
    g = [[empty] * (NMAX + 1) for _ in range(ZMAX + 1)]
    for c in cells():
        if c["Z"] <= ZMAX and c["N"] <= NMAX:
            g[c["Z"]][c["N"]] = value(c)
    return g


def _stepped(colors):
    k = len(colors)
    out = []
    for i, col in enumerate(colors):
        out += [[i / k, col], [(i + 1) / k, col]]
    return out


def outlines(picked=None, focus=None) -> list:
    """The squares outlined (``picked``: the material's) and filled (``focus``: the ones
    shown in the plotter), as the layout's shapes."""
    shapes = []
    want = set(picked or [])
    for c in cells():
        if c["name"] in want or any(i in want for i in c["isomers"]):
            shapes.append(dict(type="rect", x0=c["N"] - 0.5, x1=c["N"] + 0.5, y0=c["Z"] - 0.5,
                               y1=c["Z"] + 0.5, line=dict(color=plots.SERIES[3], width=2.5)))
    filled = set([focus] if isinstance(focus, str) else (focus or []))
    for f in cells():
        if f["name"] in filled or any(i in filled for i in f["isomers"]):
            shapes.append(dict(type="rect", x0=f["N"] - 0.5, x1=f["N"] + 0.5, y0=f["Z"] - 0.5,
                               y1=f["Z"] + 0.5, fillcolor=plots.SERIES[1], opacity=0.55,
                               line=dict(color=plots.SERIES[1], width=3)))
    return shapes


def figure(scheme: str = "mode", xr=None, yr=None, picked: Optional[List[str]] = None,
           height: int = 520, focus=None) -> dict:
    """The chart as heatmaps over (N, Z). ``xr`` / ``yr``: the view (each square gets its
    symbol and A when it is narrow); ``picked``: nuclides outlined (the material's);
    ``focus``: nuclides filled (another colour: the ones shown in the plotter)."""
    zoomed = xr is not None and (xr[1] - xr[0]) <= ZOOM_TEXT
    hover = _grid(lambda c: f"{c['name']}<br>Z = {c['Z']}, N = {c['N']}<br>"
                  + ("⚠ " + NO_DATA.replace(": ", ":<br>") if c.get("nodata") else
                     half_life_text(c["hl"]))
                  + (f" · {', '.join(c['modes'])}" if c["modes"] else "")
                  + (f"<br>abundance {100 * c['abundance']:.4g} %" if c["abundance"] else "")
                  + (f"<br>isomers: {', '.join(c['isomers'])}" if c["isomers"] else ""))
    label = _grid(lambda c: f"{SYMBOLS[c['Z']]}{c['A']}", "") if zoomed else None
    base = dict(type="heatmap", x=list(range(NMAX + 1)), y=list(range(ZMAX + 1)),
                customdata=hover, hovertemplate="%{customdata}<extra></extra>", xgap=1, ygap=1,
                hoverongaps=False)
    if zoomed:
        base.update(text=label, texttemplate="%{text}", textfont=dict(size=10))
    traces = []
    if scheme == "half-life":
        z = _grid(lambda c: math.log10(c["hl"]) if math.isfinite(c["hl"]) and c["hl"] > 0
                  else None)
        traces.append(dict(base, z=z, colorscale="Viridis", zmin=-6, zmax=18,
                           colorbar=dict(title=dict(text="log₁₀ t½ (s)", side="right"),
                                         thickness=12, len=0.8)))
        for mode, col in (("stable", "#1d1d1f"), ("no data", MODE_COLORS[-1])):
            zs = _grid(lambda c: 1 if c["mode"] == mode else None)
            over = dict(base, z=zs, colorscale=[[0, col], [1, col]], showscale=False)
            if zoomed:          # its names only on its own squares (not over the others')
                over["text"] = _grid(lambda c: f"{SYMBOLS[c['Z']]}{c['A']}"
                                     if c["mode"] == mode else "", "")
            traces.append(over)
    elif scheme == "abundance":
        z = _grid(lambda c: 100 * c["abundance"] if c["abundance"] else
                  (-1 if not math.isfinite(c["hl"]) else -1))
        traces.append(dict(base, z=z, zmin=-1, zmax=100,
                           colorscale=[[0, "#8a9097"], [0.0099, "#8a9097"], [0.01, "#dbe9fb"],
                                       [1, "#08306b"]],
                           colorbar=dict(title=dict(text="abundance %", side="right"),
                                         thickness=12, len=0.8)))
    else:
        z = _grid(lambda c: MODES.index(c["mode"]))
        traces.append(dict(base, z=z, zmin=-0.5, zmax=len(MODES) - 0.5,
                           colorscale=_stepped(MODE_COLORS), showscale=False))
        for m, col in zip(MODES, MODE_COLORS):         # a legend for the modes
            traces.append(dict(type="scatter", x=[None], y=[None], mode="markers",
                               marker=dict(symbol="square", size=10, color=col), name=m,
                               showlegend=True, hoverinfo="skip"))
    shapes = outlines(picked, focus)
    lay = dict(height=height, margin=dict(l=48, r=10, t=36, b=40),
               paper_bgcolor=plots.PAPER, plot_bgcolor=plots.PAPER, font=plots.FONT,
               # (zooming / panning stops at the chart's edges)
               xaxis=dict(title="N (neutrons)", range=xr or [-0.5, NMAX + 0.5], zeroline=False,
                          showgrid=False, constrain="range", minallowed=-0.5,
                          maxallowed=NMAX + 0.5),
               yaxis=dict(title="Z (protons)", range=yr or [-0.5, ZMAX + 0.5], zeroline=False,
                          showgrid=False, scaleanchor="x", scaleratio=1, constrain="range",
                          minallowed=-0.5,
                          maxallowed=ZMAX + 0.5),
               legend=dict(orientation="h", y=1.01, x=0, yanchor="bottom", font=dict(size=10.5)),
               shapes=shapes, dragmode="pan", hovermode="closest")
    return {"data": traces, "layout": lay}
