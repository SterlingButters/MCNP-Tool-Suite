"""Sources › Decay source: the particles and energies of radionuclide decay, as the SDEF's
PAR and ERG (and, if asked, WGT). Where the particles start is the SDEF's own business
(its POS / CEL / … fields, or a "within a cell" distribution); this section leaves it
alone. The physics and the cards are ``decay.py``; this is layout and callbacks.

* Nuclides: any of the 1913 radionuclides with emission data, each with an amount (Bq, Ci,
  g or atoms).
* Cell material: the cell's material (its M card and density, natural elements expanded)
  times the cell's VOL (Geometry › Volumes and areas estimates it).
* Library material: one of the library's (e.g. made from nuclides and decayed in the
  Materials tab), a mass of it.
* Optional ageing (decay with daughter ingrowth, Bateman/CRAM-48) before the emissions
  are counted; the selected particles' lines, continua and spontaneous-fission spectra
  become PAR / ERG with SI/SP/DS cards. WGT = the total emission rate (particles/s) makes
  the tallies per second.
* The sample's mass is shown in every mode: typed for a library material, worked out
  for nuclides (the amounts' masses) and a cell (density × VOL).

Written through ``card-edit`` (so ``dispatch`` stays the editor's only writer).
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
from dash import Input, Output, State, callback, ctx, dash_table, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import deck as deckmod
from ..source import decay
from ..ui import themes, widgets
from ..ui.widgets import GRAPH_CONFIG, HIDE, TABLE_STYLE, card_preview, field, num, table
from .parameterization import deck_model

VIEW = "view-Sources"            # the Sources tab's view (app.py)

UNITS = ["Bq", "Ci", "g", "atoms"]
PARTICLE_OPTS = [{"label": "photons (γ, x-ray)", "value": "p"},
                 {"label": "neutrons (SF, delayed)", "value": "n"},
                 {"label": "electrons (β⁻, CE, Auger)", "value": "e"},
                 {"label": "positrons (β⁺)", "value": "f"},
                 {"label": "alphas", "value": "a"}]
CATALOG_COLUMNS = [{"name": "Nuclide", "id": "nuclide"}, {"name": "Half-life", "id": "hl"},
                   {"name": "Emits", "id": "emits"}]
# what a nuclide's data holds -> the symbol shown in the catalog's Emits column
EMITS = (("g", "γ"), ("x", "x"), ("b-", "β⁻"), ("ec", "β⁺/EC"), ("e", "e⁻"), ("a", "α"),
         ("n", "n"))


DEFAULT_BINNING = "Energy photon 50 log 0.01 to 10 MeV"     # (a built-in: library.py)
ACTIVE_BQ_PER_G = 1.0         # library materials below this are greyed out (natural K, U, Th
                              # in concrete and rock is ~0.1–1 Bq/g)


def section():
    """The Decay source section of the Source tab."""
    nuc_cols = [{"name": "Nuclide", "id": "nuclide", "editable": False},
                {"name": "Amount", "id": "amount", "type": "numeric", "editable": True},
                {"name": "Unit", "id": "unit", "presentation": "dropdown", "editable": True},
                {"name": "Half-life", "id": "hl", "editable": False}]
    return widgets.section(
        "Decay source",
        dcc.Checklist(id="dk-wgt", value=[], className="chips left",
                      options=[{"label": "WGT = emission rate (tallies per second)",
                                "value": "on"}]),
        html.Div([html.Span("Emitter", className="muted"),
                  dcc.RadioItems(id="dk-mode", value="nuclides", inline=True,
                                 className="segmented",
                                 options=[{"label": "Nuclides", "value": "nuclides"},
                                          {"label": "Cell material", "value": "cell"},
                                          {"label": "Library material", "value": "material"}])],
                 className="row"),
        html.Div([
            # every radionuclide with emission data on the left (filter, sort; click one to
            # add it), the source's nuclides and amounts on the right
            html.Div([
                html.Div("Radionuclides · tick the ones in the source", className="subhead lib-head"),
                table("dk-catalog", CATALOG_COLUMNS, fit=True, page_action="none",
                      filter_action="custom", filter_query="", sort_action="native",
                      row_selectable="multi",
                      selected_rows=[], selected_row_ids=[],
                      style_cell_conditional=[
                          {"if": {"column_id": c}, "width": w}
                          for c, w in (("nuclide", "28%"), ("hl", "32%"), ("emits", "40%"))]),
            ], className="lib-left"),
            html.Div([
                html.Div("In the source", className="subhead lib-head"),
                html.Div([
                    table("dk-nucs", nuc_cols, fit=True,
                          dropdown={"unit": {"options": [{"label": u, "value": u}
                                                         for u in UNITS],
                                             "clearable": False}}),
                    html.Div(id="dk-nucs-empty", className="muted")], className="lib-body"),
            ], className="lib-right"),
        ], id="dk-nuclides-box", className="lib-split lib-align"),
        # the Emits column's filter: a menu in the table's filter row (assets/tables.js)
        dcc.Store(id="dk-catalog-ddf", data={"emits": {"multi": True, "options": [
            {"label": sym, "value": sym} for sym in [s for _, s in EMITS] + ["SF n"]]}}),
        html.Div([
            # what emits, when it isn't the nuclides table: a library material or a cell;
            # then the sample's mass, typed for a library material, worked out otherwise
            field("Library material", dcc.Dropdown(
                id="dk-libmat", options=[], searchable=True,
                placeholder="a library material (greyed: no activity to speak of)"),
                  style={"flex": "0 1 380px", "minWidth": 0}, id="dk-libmat-field"),
            field("Cell", dcc.Dropdown(id="dk-cell", options=[], placeholder="pick a cell",
                                       searchable=True),
                  style={"flex": "0 1 380px", "minWidth": 0}, id="dk-cell-field"),
            field("Mass (g)", num("dk-mass", None, "g", "120px")),
        ], className="row wrap bottom dk-what"),
        html.Div([html.Div(id="dk-mass-note"), html.Div(id="dk-mat-info"),
                  html.Div(id="dk-cell-info")], className="muted"),
        html.Div([
            field("Age (decay before emission)", html.Div([
                num("dk-age", 0, "0", "90px"),
                dcc.Dropdown(id="dk-age-unit", options=list(decay.TIME_UNITS), value="d",
                             clearable=False, searchable=False, className="unit")],
                className="row"),
                  "decay with daughter ingrowth (ICRP-107 chains, CRAM-48) before the "
                  "emissions are counted; 0 = as given"),
            field("Drop lines below", html.Div(num("dk-cut", 1e-6, "1e-6", "90px"),
                                               className="row"),
                  "fraction of the particle's line emission rate (MCNP's 1 keV cut-off "
                  "always applies)"),
        ], className="row wrap top"),
        html.Div([
            field("Energy spectrum", dcc.RadioItems(
                id="dk-spectrum", value="lines", inline=True, className="segmented",
                options=[{"label": "Emission lines", "value": "lines",
                          "title": "every line at its energy (SI L), continua as their own "
                                   "histograms"},
                         {"label": "Histogram", "value": "histogram",
                          "title": "each particle's lines and continua binned together "
                                   "(SI H): fewer entries, energies spread over a bin"}]),
                  "how each particle's energies are written: lines exactly, or binned"),
            html.Div([
                field("Binning", dcc.Dropdown(id="dk-binning", options=binning_options(),
                                              value=DEFAULT_BINNING,
                                              clearable=False, searchable=True),
                      "an energy binning of Modifiers › Binning (its upper bounds, as on "
                      "an E card): each particle's lines and continua are binned on it",
                      style={"flex": "0 1 340px", "minWidth": 0}),
                html.Button("Binnings in Modifiers ›", id="dk-to-binning",
                            title="Open Modifiers › Binning to see or make energy binnings"),
            ], id="dk-bins-box", className="row bottom", style=HIDE),
        ], className="row wrap top"),
        dcc.Checklist(id="dk-particles", options=PARTICLE_OPTS, value=["p"], inline=True,
                      className="chips left"),
        html.Div(id="dk-summary", className="detail"),
        dcc.Store(id="dk-matsel"), dcc.Store(id="dk-libmass", data=1.0),
        dcc.Graph(id="dk-plot", config=GRAPH_CONFIG, style=HIDE),
        # what "Write source to the deck" writes
        html.Div(id="dk-cards"),
        html.Div([html.Button("Write particles and energies to the SDEF", id="dk-write",
                              className="primary"),
                  html.Span(id="dk-msg", className="muted")], className="row top-gap"),
        dcc.ConfirmDialog(id="dk-confirm", message=""),
        html.P("Data: emission lines UKAEA decay_2012 (FISPACT-II); chains ICRP-107; "
               "spontaneous fission MCNP 6.3.2 Listing 5.29 (as PAR=SF). β spectra are "
               "computed (allowed shape, relativistic Fermi function): forbidden transitions "
               "(e.g. Cs-137) differ — the summary shows the computed and tabulated mean "
               "energies. Only PAR and ERG (and WGT if ticked) are written: where the particles "
               "start stays as the SDEF has it — set it in the SDEF's fields or with "
               "a Distributions entry of the kind “within a cell”. Without WGT, tallies are per source "
               "particle (the total rate is in the comment above SDEF). MCNP's own "
               "PAR=SD/SP/SF sample a cell's material without ingrowth.", className="hint"),
        id="dk-section")


# --------------------------------------------------------------------------- helpers
def catalog_rows() -> list[dict]:
    """Every radionuclide with emission data (Z, A order): half-life and what it emits."""
    lines, sf = decay.line_data(), decay.sf_data()
    out = []
    for n in decay.names():
        d = lines[n]
        emits = [sym for key, sym in EMITS if d.get(key)] + (["SF n"] if n in sf else [])
        out.append({"id": n, "nuclide": n, "hl": _fmt_hl(decay.half_life(n)),
                    "emits": " ".join(emits)})
    return out


def _fmt_hl(s: float) -> str:
    if not math.isfinite(s):
        return "stable"
    for unit, k in (("y", decay.YEAR), ("d", 86400.0), ("h", 3600.0), ("min", 60.0),
                    ("s", 1.0)):
        if s >= k or unit == "s":
            return f"{s / k:.4g} {unit}"
    return f"{s:.3g} s"


def _atoms(mode, rows, text, cell, volume, mat=None):
    """atoms per nuclide, and a note on where they came from."""
    if mode == "material":
        return _material_atoms(mat or {})
    if mode == "nuclides":
        out = {}
        for r in rows or []:
            if r.get("amount") in (None, "") or not r.get("nuclide"):
                continue
            n = r["nuclide"]
            out[n] = out.get(n, 0.0) + decay.atoms_from(float(r["amount"]), r.get("unit") or "Bq", n)
        return out, None
    model = deckmod.parse(text or "")
    c = next((x for x in model.get("cells", []) if x["id"] == cell), None)
    if c is None:
        raise ValueError("pick a cell")
    if not c.get("mat"):
        raise ValueError(f"cell {cell} is void")
    if not volume:
        volume = decay.cell_volume(text or "", int(cell))
    if not volume or float(volume) <= 0:
        raise ValueError(f"cell {cell} has no VOL: estimate the volumes in Geometry › "
                         "Volumes and areas and write them (VOL ← estimate)")
    atoms = decay.material_atoms(text, c["mat"], c.get("rho"), float(volume))
    unit = "g/cm3" if (c.get("rho") or 0) < 0 else "atoms/b-cm"
    return atoms, f"cell {cell}: M{c['mat']} at {c.get('rho')} {unit}, {float(volume):.6g} cm3"


def _material_atoms(mat):
    """A library material's nuclides: a mass of it."""
    from ..materials import matdb
    m = matdb.get(mat.get("mid"))
    if m is None:
        raise ValueError("pick a library material")
    comp, mbar = [], 0.0
    for r in m["rows"]:
        n = decay.nuclide(r["zaid"])
        if n is None:
            continue                              # a natural element: nothing to emit
        mu = matdb.mass(r["zaid"]) or decay.mass_u(n)
        comp.append((n, r["a"]))
        mbar += r["a"] * mu
    if not comp or mbar <= 0:
        raise ValueError(f"{m['name']} has no nuclides to emit")
    g = float(mat.get("mass") or 0)
    if not g > 0:
        raise ValueError("give the mass of the material (g)")
    total, where = g / mbar * decay.N_A, f"{g:g} g"
    atoms = {}
    for n, a in comp:
        atoms[n] = atoms.get(n, 0.0) + a * total
    return atoms, f"{m['name']}, {where}"


def compute(mode, rows, text, cell, volume, age, age_unit, particles, cut, mat=None):
    """The source's atoms, emissions and notes for the form's mode (nuclides, a cell's material
    or a library material)."""
    atoms, note = _atoms(mode, rows, text, cell, volume, mat)
    if not atoms:
        raise ValueError("add a nuclide with an amount")
    t = float(age or 0) * decay.TIME_UNITS.get(age_unit or "s", 1.0)
    if t > 0:
        atoms = decay.age(atoms, t)
    em = decay.emissions(atoms, tuple(particles or ()), min_rate_fraction=float(cut or 0))
    return atoms, em, note, t


def figure(em: dict, spectrum: str = "lines", binning: dict | None = None) -> dict:
    """What will be written. Lines: stems at each line, continua as steps (per MeV).
    Histogram: each particle's bins as steps (per bin, the rates SP gets), the lines it
    bins faint behind them. SF Watt spectra either way; log-log, one colour per particle.
    The y range spans ten decades below the largest value."""
    traces, peak = [], 0.0
    hist = spectrum == "histogram"
    hs = {p: decay.binned(e, binning) if hist and binning else None for p, e in em.items()}
    for p, e in em.items():
        peak = max([peak] + list(e.lines.values())
                   + ([float(hs[p][1].max())] if hs[p] is not None else []))
    floor = peak * 1e-10 if peak else None
    colors = themes.particle_colors()
    for p, e in em.items():
        name = decay.PARTICLES[p]
        h = hs[p]
        if h is not None:              # steps down to the floor where a bin is empty
            edges, rates = h
            low = floor or float(rates[rates > 0].min(initial=1.0)) * 1e-3
            xs = [float(x) for x in np.repeat(edges, 2)]
            ys = [low] + [float(max(v, low)) for v in np.repeat(rates, 2)] + [low]
            traces.append({"type": "scatter", "mode": "lines", "x": xs, "y": ys,
                           "name": f"{name}: {len(rates)} bins",
                           "line": {"color": colors[p], "width": 1.6},
                           "hovertemplate": "%{x:.5g} MeV<br>%{y:.4g} /s in the bin"
                                            "<extra></extra>"})
        if e.lines:
            xs, ys = [], []
            for E, r in sorted(e.lines.items()):
                xs += [E, E, None]
                ys += [floor or r * 1e-3, r, None]
            traces.append({"type": "scatter", "mode": "lines", "x": xs, "y": ys,
                           "name": f"{name} lines" + (" (binned)" if h is not None else ""),
                           "opacity": 0.3 if h is not None else 1.0,
                           "line": {"color": colors[p], "width": 1 if h is not None else 1.5},
                           "hovertemplate": "%{x:.6g} MeV<br>%{y:.4g} /s<extra></extra>"})
        for edges, rates, lab in (e.continuum if h is None else []):
            widths = np.diff(edges)
            dens = np.where(widths > 0, rates / np.where(widths > 0, widths, 1), 0)
            traces.append({"type": "scatter", "mode": "lines", "x": list(edges[1:]),
                           "y": list(dens), "name": f"{name}: {lab} (per MeV)",
                           "line": {"color": colors[p], "shape": "vh", "dash": "dot"}})
            peak = max(peak, float(dens.max()))
        for a, b, rate, nuc in e.watt:
            E = np.geomspace(1e-3, 20, 200)
            f = np.exp(-E / a) * np.sinh(np.sqrt(b * E))
            f = f / float(np.sum(0.5 * (f[1:] + f[:-1]) * np.diff(E))) * rate
            traces.append({"type": "scatter", "mode": "lines", "x": list(E), "y": list(f),
                           "name": f"{nuc} SF neutrons (per MeV)",
                           "line": {"color": colors["n"], "dash": "dash"}})
            peak = max(peak, float(f.max()))
    yr = [math.log10(peak) - 10, math.log10(peak) + 0.5] if peak > 0 else None
    return {"data": traces, "layout": {
        "height": 320, "margin": {"l": 60, "r": 12, "t": 40, "b": 44},
        "xaxis": {"type": "log", "title": {"text": "Energy (MeV)"}},
        "yaxis": {"type": "log", "title": {"text": "/s per bin · /s/MeV" if hist else
                                                     "/s (lines) · /s/MeV"},
                  **({"range": yr} if yr else {})},
        "legend": {"orientation": "h", "x": 0, "y": 1.02, "yanchor": "bottom",
                   "font": {"size": 10}},
        **_themed()}}


def _themed() -> dict:
    from ..ui import themes
    c = themes.figure_colors()
    return {"plot_bgcolor": c["plot_bgcolor"], "paper_bgcolor": c["paper_bgcolor"],
            "font": c["font"]}


def summary(atoms, em, note, t) -> list:
    """The emissions' summary: rates per particle and where they come from."""
    rows = []
    for p, e in em.items():
        top = sorted(e.by_nuclide.items(), key=lambda kv: -kv[1])[:4]
        rows.append({"particle": decay.PARTICLES[p], "rate": f"{e.rate:.4g}",
                     "lines": len(e.lines), "from": ", ".join(f"{n} {v / e.rate:.0%}"
                                                              for n, v in top if e.rate)})
    acts = decay.activities(atoms)
    total = sum(acts.values())
    top = sorted(acts.items(), key=lambda kv: -kv[1])[:6]
    head = [html.Div(f"{note}" if note else "", className="muted")] if note else []
    head.append(html.Div(f"Activity {total:.4g} Bq ({total / 3.7e10:.4g} Ci)"
                         + (f" after {t / 86400:.4g} d" if t else "") + ": "
                         + ", ".join(f"{n} {a:.3g}" for n, a in top)))
    if "e" in em:
        checks = [n for n in acts if decay.line_data().get(n, {}).get("b-")]
        if checks:
            n = max(checks, key=lambda k: acts[k])
            c, d = decay.mean_beta_energy(n)
            head.append(html.Div(f"β⁻ mean energy {n}: computed {c * 1e3:.4g} keV, tabulated "
                                 f"{d * 1e3:.4g} keV", className="muted"))
    rates = dash_table.DataTable(data=rows, columns=[{"name": a, "id": b} for a, b in (
        ("Particle", "particle"), ("Rate (/s)", "rate"), ("Lines", "lines"),
        ("Mostly from", "from"))], **TABLE_STYLE)
    return head + ([rates] if rows else [html.Div("Nothing emitted for these particles.",
                                                  className="warn")])


def _write(mode, rows, text, cell, volume, age, age_unit, particles, cut, wgt,
           spectrum="lines", binning=None, mat=None) -> str:
    """The deck with its SDEF's particle and energy (and WGT) set to this source."""
    atoms, em, note, t = compute(mode, rows, text, cell, volume, age, age_unit, particles, cut,
                                 mat)
    what = note or ", ".join(f"{r['nuclide']} {r['amount']} {r.get('unit') or 'Bq'}"
                             for r in rows or [] if r.get("amount") not in (None, ""))
    notes = [what] + ([f"aged {age} {age_unit} (ingrowth: ICRP-107 chains)"] if t else [])
    return decay.write_source(text or "", em, notes, spectrum, _binning(binning),
                              wgt=bool(wgt))


def _binning(name):
    """The library binning of that name, for the histogram (None: none picked)."""
    from .. import library
    b = library.binnings().get(name or "")
    return {"name": name, "bounds": b["bounds"]} if b else None


def binning_options() -> list:
    """The modifier library's energy binnings."""
    from .. import library
    return [{"label": f"{name} · {len(b['bounds'])} bins", "value": name}
            for name, b in library.binnings().items() if b.get("axis") == "energy"]


@callback(Output("dk-binning", "options"), Input(VIEW, "data"), prevent_initial_call=True)
def binnings(_view):
    """The energy binnings (made in Modifiers › Binning: listed again when the tab opens)."""
    return binning_options()


@callback(Output("panel-tabs", "data", allow_duplicate=True),
          Output("mod-kind", "value", allow_duplicate=True),
          Input("dk-to-binning", "n_clicks"), prevent_initial_call=True)
def to_binnings(n):
    """Open Modifiers at its binnings."""
    if not n:
        raise PreventUpdate
    return "Modifiers", "binning"


# --------------------------------------------------------------------------- callbacks
@callback(Output("dk-catalog", "data"), Input("dk-catalog", "filter_query"))
def catalog(query):
    """The radionuclides with emission data that the filter row lets through (Emits: any
    of those picked in its menu)."""
    from .materials_cells import filtered, filters
    return filtered(_catalog(), filters(query), contains=("emits",))


@lru_cache(maxsize=1)
def _catalog():
    return catalog_rows()


@callback(Output("dk-catalog", "selected_rows"), Output("dk-catalog", "selected_row_ids"),
          Input("dk-catalog", "data"), State("dk-nucs", "data"), prevent_initial_call=True)
def ticks(shown, rows):
    """The ticks of the rows shown: the nuclides in the source (a filter hides rows but
    keeps them in the source)."""
    have = {r["nuclide"] for r in rows or []}
    pos = [i for i, r in enumerate(shown or []) if r["id"] in have]
    return pos, [shown[i]["id"] for i in pos]


@callback(Output("dk-nuclides-box", "style"), Output("dk-libmat-field", "style"),
          Output("dk-cell-field", "style"), Output("dk-mat-info", "style"),
          Output("dk-cell-info", "style"), Input("dk-mode", "value"))
def mode_boxes(mode):
    """What each mode asks for: the nuclides table, a library material or a cell."""
    pick = {"flex": "0 1 380px", "minWidth": 0}
    return ({"display": "grid"} if mode == "nuclides" else HIDE,
            pick if mode == "material" else HIDE, pick if mode == "cell" else HIDE,
            None if mode == "material" else HIDE, None if mode == "cell" else HIDE)


@callback(Output("dk-mass", "value"), Output("dk-mass", "readOnly"),
          Output("dk-mass", "className"), Output("dk-mass-note", "children"),
          Input("dk-mode", "value"), Input("dk-nucs", "data"), Input("dk-cell", "value"),
          Input(VIEW, "data"), State("dk-libmass", "data"), State("editor", "value"))
def sample_mass(mode, rows, cell, _view, libmass, text):
    """The sample's mass: typed for a library material; the nuclides' own (amounts in
    activity converted by their half-lives) or the cell's density × VOL otherwise."""
    if mode == "material":
        return libmass, False, "", "typed: the mass of the library material"
    try:
        atoms, _ = _atoms(mode, rows, text, cell, None)
    except (ValueError, TypeError) as err:
        return None, True, "readonly", str(err)
    if not atoms:
        return None, True, "readonly", "add a nuclide with an amount"
    g = decay.emitter_mass(atoms)
    how = ("the nuclides' masses summed (activities and atoms converted)" if mode == "nuclides"
           else f"the cell's density × its VOL ({decay.cell_volume(text or '', int(cell)):.6g} cm³)")
    return float(f"{g:.6g}"), True, "readonly", how


@callback(Output("dk-libmass", "data"), Input("dk-mass", "value"), State("dk-mode", "value"),
          prevent_initial_call=True)
def keep_libmass(mass, mode):
    """The mass typed for a library material (kept while another mode shows its own)."""
    if mode != "material":
        raise PreventUpdate
    return mass


@callback(Output("dk-libmat", "options"), Input("dk-mode", "value"),
          Input("lib-version", "data"), prevent_initial_call=True)
def libmat_options(mode, _v):
    """Library materials, the ones with no activity to speak of greyed out."""
    if mode != "material":
        raise PreventUpdate
    from ..materials import matdb
    out = []
    for m in matdb.materials():
        a = matdb.specific_activity(m)
        out.append({"label": f"{m['name']} · " + (f"{a:.3g} Bq/g" if a else "inactive"),
                    "value": m["id"], "disabled": a < ACTIVE_BQ_PER_G})
    out.sort(key=lambda o: o["disabled"])
    return out


@callback(Output("dk-matsel", "data"), Output("dk-mat-info", "children"),
          Input("dk-libmat", "value"), Input("dk-libmass", "data"))
def matsel(mid, mass):
    """The picked library material and its mass."""
    from ..materials import matdb
    m = matdb.get(mid)
    info = ""
    if m is not None:
        info = (f"{m['source']} · "
                + (f"{m['density']:g} g/cm³ · " if m.get("density") else "")
                + f"{matdb.specific_activity(m):.4g} Bq/g")
    return {"mid": mid, "mass": mass}, info


@callback(Output("dk-nucs", "data"), Input("dk-catalog", "selected_row_ids"),
          State("dk-catalog", "data"), State("dk-nucs", "data"), prevent_initial_call=True)
def in_source(ticked, shown, rows):
    """The radionuclides ticked in the catalog are the source's: a tick adds one (1 Ci, or
    1 g of a stable nuclide), an untick takes it out (those the filter hides stay); the
    amounts typed stay."""
    ticked = list(ticked or [])
    seen = {r["id"] for r in shown or []}
    have = {r["nuclide"]: r for r in rows or []}
    out = [have[n] for n in have if n in ticked or n not in seen]
    for n in ticked:
        if n not in have:
            out.append({"nuclide": n, "amount": 1.0,
                        "unit": "Ci" if decay.decay_constant(n) else "g",
                        "hl": _fmt_hl(decay.half_life(n))})
    if [r["nuclide"] for r in out] == [r["nuclide"] for r in rows or []]:
        raise PreventUpdate
    return out


@callback(Output("dk-nucs-empty", "children"), Input("dk-nucs", "data"))
def empty_note(rows):
    """What to do while the source has no nuclides."""
    return "" if rows else "None yet: tick radionuclides on the left."


@callback(Output("dk-cell", "options"), State("editor", "value"), State("study-preview", "value"),
Input(VIEW, "data"), prevent_initial_call=True)
def cell_options(text_, preview_, _view):
    """The deck's cells (void ones too: emitters can sit in a void)."""
    model = deck_model(text_, preview_)
    mats = {m["id"]: m for m in (model or {}).get("materials", [])}
    out = []
    for c in (model or {}).get("cells", []):
        if not c.get("mat"):
            out.append({"label": f"cell {c['id']} · void", "value": c["id"]})
            continue
        m = mats.get(c["mat"])
        lab = f"cell {c['id']} · M{c['mat']}" + (f" {m['label']}" if m and m.get("label") else "")
        out.append({"label": lab + f" · {c.get('rho')}", "value": c["id"]})
    return out


@callback(Output("dk-cell-info", "children"),
          Input("dk-cell", "value"), State("editor", "value"), prevent_initial_call=True)
def cell_info(cell, text):
    """What the picked cell's material holds."""
    if cell is None:
        raise PreventUpdate
    c = next((x for x in deckmod.parse(text or "").get("cells", []) if x["id"] == cell), {})
    if not c.get("mat"):
        return f"cell {cell} is void: nothing to emit"
    try:
        atoms = decay.material_atoms(text, c.get("mat"), c.get("rho"), 1.0)
    except ValueError as err:
        return f"✕ {err}"
    radio = [n for n in atoms if decay.decay_constant(n) > 0]
    return (f"M{c.get('mat')}: {len(atoms)} nuclides"
            + (f", radioactive: {', '.join(radio[:8])}" if radio else ", none radioactive "
               "(ageing can't create any: activation is not modelled)"))

inputs = [Input("dk-mode", "value"), Input("dk-nucs", "data"), Input("dk-matsel", "data"),
          Input("dk-cell", "value"),
          Input("dk-age", "value"), Input("dk-age-unit", "value"),
          Input("dk-particles", "value"), Input("dk-cut", "value"),
          Input("dk-spectrum", "value"), Input("dk-binning", "value"), Input(VIEW, "data")]


@callback(Output("dk-bins-box", "style"), Input("dk-spectrum", "value"), prevent_initial_call=True)
def bins_box(spectrum):
    """The binning fields, for a binned spectrum."""
    return {"display": "flex"} if spectrum == "histogram" else HIDE


@callback(Output("dk-summary", "children"), Output("dk-plot", "figure"),
          Output("dk-plot", "style"), *inputs, State("editor", "value"))
def preview(mode, rows, mat, cell, age, age_unit, particles, cut, spectrum, bins,
            _view, text):
    """The emissions' summary and spectrum."""
    try:
        atoms, em, note, t = compute(mode, rows, text, cell, None, age, age_unit, particles,
                                     cut, mat)
    except ValueError as err:
        return html.Div(str(err), className="muted"), no_update, HIDE
    if not em:
        return summary(atoms, em, note, t), no_update, HIDE
    return (summary(atoms, em, note, t), figure(em, spectrum, _binning(bins)),
            {"display": "block"})

states = [State("dk-mode", "value"), State("dk-nucs", "data"), State("dk-matsel", "data"),
          State("editor", "value"),
          State("dk-cell", "value"), State("dk-age", "value"),
          State("dk-age-unit", "value"), State("dk-particles", "value"),
          State("dk-cut", "value"), State("dk-wgt", "value"),
          State("dk-spectrum", "value"), State("dk-binning", "value")]


@callback(Output("dk-cards", "children"),
          *[Input(st.component_id, st.component_property) for st in states
            if st.component_id != "editor"], State("editor", "value"), prevent_initial_call=True)
def cards_preview(mode, rows, mat, cell, age, age_unit, particles, cut, wgt, spectrum,
                  bins, text):
    """The source cards it writes: our comment block, the SDEF and the distributions."""
    try:
        new = _write(mode, rows, text, cell, None, age, age_unit, particles, cut, wgt,
                     spectrum, bins, mat)
    except (ValueError, TypeError):
        return None
    return card_preview(decay.written_block(new), limit=14, keep_end=2,
                        title="What it writes")


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("dk-confirm", "displayed"), Output("dk-confirm", "message"),
          Output("dk-msg", "children"),
          Input("dk-write", "n_clicks"), Input("dk-confirm", "submit_n_clicks"),
          *states, prevent_initial_call=True)
def write(_go, _ok, mode, rows, mat, text, cell, age, age_unit, particles, cut, wgt,
          spectrum, bins):
    """Write PAR / ERG (and WGT) to the SDEF, after confirming over a deck's own."""
    try:
        new = _write(mode, rows, text, cell, None, age, age_unit, particles, cut, wgt,
                     spectrum, bins, mat)
    except ValueError as err:
        return no_update, False, no_update, f"✕ {err}"
    from ..source import sdefedit
    own = {k for k, v in sdefedit.pairs(text or "") if k in ("PAR", "ERG")}
    if ctx.triggered_id == "dk-write" and own and decay.TAG not in (text or ""):
        return (no_update, True,
                "Replace the SDEF's " + " and ".join(sorted(own)) + " (and the "
                "distributions only they use) with this decay source? Where particles "
                "start stays as it is.", "")
    total = next((ln for ln in decay.written_block(new) if "total emission rate" in ln), "")
    return ({"text": new, "message": "Decay source written · " + total[4:64] + "…"},
            False, no_update, "")
