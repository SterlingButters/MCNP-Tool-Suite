"""The Bateman tab: an inventory of nuclides decayed (daughters grown in) from 0 to an end
time, looked at any time in between — what is there (over time), what decayed into what
(a Sankey), what it emits and which nuclides emit it (and from which starting nuclides) —
and kept: as a decay source in the distribution library (PAR / ERG, WGT if ticked: Source ›
Distributions › Add to Deck writes it to the SDEF) or as a material in the material library.

* Inventory: radionuclides with amounts (Bq, Ci, g or atoms), a cell's material (its M card
  and density × its VOL) or a mass of a library material.
* Solve to / At: the solve runs from 0 to the end; everything else is shown at At (0 ≤ At ≤
  the end), re-solved there exactly. The physics is ``source.inventory`` (the ``bateman``
  package fed the ENDF/B-VIII.0 chains) and ``source.decay`` (emissions and their cards).
* Keep: the particles the decay source starts (several at once), as a distribution or a
  material.
* Irradiate the deck: the deck's own materials depleted through a history of irradiation
  and cooling (``source.depletion``: the S_N plan of the MCNP steps, then the steps), its
  repeated structures split per placement first (``geometry.unfold``).
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
from dash import Input, Output, State, callback, ctx, dash_table, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import deck as deckmod
from ..source import decay, inventory
from ..ui import themes, widgets
from ..ui.widgets import GRAPH_CONFIG, HIDE, TABLE_STYLE, card_preview, field, num, table
from .parameterization import deck_model

TAB = "Bateman"
VIEW = f"view-{TAB}"                 # (app.py: set while the tab is open)

UNITS = ["Bq", "Ci", "g", "atoms"]
TIME_UNITS = list(decay.TIME_UNITS)
PARTICLE_OPTS = [{"label": "photons (γ, x-ray)", "value": "p"},
                 {"label": "neutrons (SF, delayed)", "value": "n"},
                 {"label": "electrons (β⁻, CE, Auger)", "value": "e"},
                 {"label": "positrons (β⁺)", "value": "f"},
                 {"label": "alphas", "value": "a"}]
CATALOG_COLUMNS = [{"name": "Nuclide", "id": "nuclide"}, {"name": "Half-life", "id": "hl"},
                   {"name": "Emits", "id": "emits"}]
TOP_COLUMNS = [{"name": "Nuclide", "id": "nuclide"}, {"name": "Rate (/s)", "id": "rate"},
               {"name": "Share", "id": "share"}, {"name": "Half-life", "id": "hl"},
               {"name": "From (starting nuclides)", "id": "from"}]
# what a nuclide's data holds -> the symbol shown in the catalog's Emits column
EMITS = (("g", "γ"), ("x", "x"), ("b-", "β⁻"), ("ec", "β⁺/EC"), ("e", "e⁻"), ("a", "α"),
         ("n", "n"))
QUANTITY_OPTS = [{"label": "Activity (Bq)", "value": "activity"},
                 {"label": "Atoms", "value": "atoms"}, {"label": "Mass (g)", "value": "mass"}]
SANKEY_MIN = [{"label": f"below 1e-{k} of the largest", "value": 10.0 ** -k}
              for k in (3, 6, 9, 12)]
SHOWN = 8                    # nuclides drawn over time (the largest), besides the total

DEFAULT_BINNING = "Energy photon 50 log 0.01 to 10 MeV"     # (a built-in: library.py)
ACTIVE_BQ_PER_G = 1.0         # library materials below this are greyed out (natural K, U, Th
                              # in concrete and rock is ~0.1–1 Bq/g)


def panel():
    """The Bateman tab."""
    return html.Div([
        _inventory_section(),
        widgets.section(
            "Time",
            html.Div([
                field("Solve to", html.Div([
                    num("bt-end", 10, "10", "90px", min=0),
                    dcc.Dropdown(id="bt-end-unit", options=TIME_UNITS, value="y",
                                 clearable=False, searchable=False, className="unit")],
                    className="row"), "the solve runs from 0 (the inventory as given) to this"),
                field("At", html.Div([
                    num("bt-at", 1, "0", "90px", min=0),
                    dcc.Dropdown(id="bt-at-unit", options=TIME_UNITS, value="y",
                                 clearable=False, searchable=False, className="unit")],
                    className="row"), "any time from 0 to the end: what is shown below, and "
                                      "what is kept, is the inventory then"),
            ], className="row wrap top"),
            html.Div(id="bt-status", className="muted top-gap"),
            id="bt-time"),
        widgets.section(
            "Over time",
            dcc.RadioItems(id="bt-quantity", value="activity", inline=True,
                           className="segmented", options=QUANTITY_OPTS),
            dcc.Graph(id="bt-conc", config=GRAPH_CONFIG, style=HIDE),
            id="bt-over"),
        widgets.section(
            "Transitions",
            html.Div([html.Span("Hide flows", className="muted"),
                      dcc.Dropdown(id="bt-sankey-min", options=SANKEY_MIN, value=1e-6,
                                   clearable=False, searchable=False,
                                   style={"width": "220px"}),
                      dcc.Checklist(id="bt-sankey-log", value=[], className="chips left",
                                    options=[{"label": "Log widths", "value": "on"}])],
                     className="row wrap"),
            html.Div(id="bt-sankey-note", className="muted"),
            dcc.Graph(id="bt-sankey", config=GRAPH_CONFIG, style=HIDE),
            html.Div("Atoms that went from each nuclide to the next, 0 to At (blue: starting "
                     "nuclides, red: radioactive, green: stable).", className="hint"),
            id="bt-flows"),
        _emissions_section(),
        widgets.section(
            "Top contributors",
            html.Div([
                field("Particle", dcc.Dropdown(id="bt-cp", options=PARTICLE_OPTS, value="p",
                                               clearable=False, searchable=False),
                      style={"flex": "0 1 260px", "minWidth": 0}),
                field("Energy from (MeV)", num("bt-lo", 0, "0", "100px", min=0)),
                field("to (MeV)", num("bt-hi", None, "∞", "100px", min=0)),
            ], className="row wrap bottom"),
            html.Div(id="bt-top-note", className="muted"),
            table("bt-top", TOP_COLUMNS, fit=True, page_action="none",
                  style_cell_conditional=[
                      {"if": {"column_id": c}, "width": w}
                      for c, w in (("nuclide", "14%"), ("rate", "16%"), ("share", "11%"),
                                   ("hl", "17%"), ("from", "42%"))]),
            id="bt-top-section"),
        widgets.section(
            "Keep",
            field("Particles in the source", dcc.Checklist(
                id="dk-particles", options=PARTICLE_OPTS, value=["p"], inline=True,
                className="chips left"), "the emissions the decay source starts (any of them)"),
            html.Div([
                field("Name", dcc.Input(id="bt-name", debounce=True, className="grow",
                                        placeholder=""),
                      style={"flex": "1 1 320px", "minWidth": 0}),
                dcc.Checklist(id="dk-wgt", value=[], className="chips left",
                              options=[{"label": "WGT = emission rate (tallies per second)",
                                        "value": "on"}]),
            ], className="row wrap bottom"),
            html.Div(id="dk-cards"),
            html.Div([html.Button("Add to source distributions", id="bt-to-dist",
                                  className="primary"),
                      html.Button("Add to material library", id="bt-to-mat"),
                      html.Span(id="bt-msg", className="muted")], className="row wrap top-gap"),
            html.P("A decay source goes to the distribution library: Source › Distributions "
                   "› Add to Deck sets the SDEF's PAR and ERG (and WGT if ticked) from it; "
                   "where the particles start stays as the SDEF has it. A material goes to "
                   "the material library with the composition at At (no density: a cell's "
                   "is set when the material is assigned to it).", className="hint"),
            html.P("Data: emission lines UKAEA decay_2012 (FISPACT-II); chains ENDF/B-VIII.0 (decay sublibrary); "
                   "spontaneous fission MCNP 6.3.2 Listing 5.29 (as PAR=SF). β spectra are "
                   "computed (allowed shape, relativistic Fermi function): forbidden "
                   "transitions (e.g. Cs-137) differ — the summary shows the computed and "
                   "tabulated mean energies. MCNP's own PAR=SD/SP/SF sample a cell's "
                   "material without ingrowth.", className="hint"),
            id="bt-keep"),
        _deck_section(),
        dcc.Store(id="dk-matsel"), dcc.Store(id="dk-libmass", data=1.0),
    ], id=f"panel-{TAB}", className="panel", style=HIDE)


STEP_COLUMNS = [{"name": "#", "id": "k"}, {"name": "Period", "id": "period"},
                {"name": "From", "id": "start"}, {"name": "Length", "id": "length"},
                {"name": "Error", "id": "error"}, {"name": "Set by", "id": "by"},
                {"name": "Flux change", "id": "flux"}]
K_COLUMNS = [{"name": "k (S_N)", "id": "k_sn"}, {"name": "k (MCNP)", "id": "k_mc"}]
HIST_COLUMNS = [{"name": "Period", "id": "kind", "presentation": "dropdown", "editable": True},
                {"name": "Duration", "id": "time", "type": "numeric", "editable": True},
                {"name": "Unit", "id": "unit", "presentation": "dropdown", "editable": True},
                {"name": "Level (× nominal)", "id": "level", "type": "numeric",
                 "editable": True}]
HISTORY = [{"kind": "irradiate", "time": 1, "unit": "y", "level": 1}]
SOURCE_LABEL = "Source strength (particles/s)"
POWER_LABEL = "Fission power (W)"


def _deck_section():
    """The deck's materials depleted under its own source: the S_N plan of when to rerun
    MCNP, then MCNP step by step (``source.depletion``)."""
    return widgets.section(
        "Irradiate the deck",
        html.Div("The deck's material cells under its own source (SDEF at a strength, or "
                 "KCODE at a fission power) through the history below. First a plan, made "
                 "with S_N solves (the Deterministic Solve tab's mesh and groups): the times at "
                 "which to rerun MCNP so that holding a step's starting reaction rates over it "
                 f"errs by at most {depletion_tol():.0%}. Then MCNP, step by step: each step's "
                 "deck gets the cells' materials and tallies of their reaction rates; after its "
                 "run the materials are transmuted to the next step with MCNP's rates.",
                 className="hint"),
        html.Div("Isomers: capture, (n,2n) and the like split between a residual's ground "
                 "state and its isomers by ENDF/B-VIII.0's MF9 / MF10 data, which only 100 "
                 "targets have. Where it has none (e.g. Ag-109 → Ag-110m, Co-59 → Co-60m), "
                 "everything goes to the ground state: the plan lists those of the deck's "
                 "nuclides, and Data › Isomer branching shows any nuclide's.",
                 className="hint"),
        html.Div([
            field(html.Span(SOURCE_LABEL, id="bt-dep-s-label"),
                  num("bt-dep-s", None, "e.g. 1e12", "150px")),
            field("MeV per fission", num("bt-dep-q", 200, "200", "90px", min=0),
                  id="bt-dep-q-field", style=HIDE),
            field("Materials that deplete", dcc.Dropdown(
                id="bt-dep-mats", multi=True, options=[], value=[],
                placeholder="every material"), style={"flex": "1 1 300px", "minWidth": 0}),
        ], className="row wrap bottom"),
        html.Div([
            field("Zone by", dcc.Dropdown(id="bt-dep-level", options=[], value=None,
                                          clearable=False),
                  style={"flex": "1 1 360px", "minWidth": 0}),
            field("Zone tolerance (%)", num("bt-dep-ztol", 10, "10", "100px", min=0)),
        ], id="bt-dep-zones", className="row wrap bottom", style=HIDE),
        html.Div("A lattice's elements (a core's assemblies) of one design share a zone — one "
                 "material per cell of it — when their S_N reaction rates agree within the "
                 "tolerance over the whole history; step 1's deck is written zoned. Not "
                 "zoned, a cell placed several times depletes as the average of its "
                 "placements.", id="bt-dep-zones-hint", className="hint", style=HIDE),
        html.Div("History", className="subhead top-gap"),
        table("bt-dep-hist", HIST_COLUMNS, fit=True, compact=True, editable=True,
              row_deletable=True, page_action="none", data=HISTORY,
              dropdown={"kind": {"options": [{"label": "Irradiate", "value": "irradiate"},
                                             {"label": "Cool", "value": "cool"}],
                                 "clearable": False},
                        "unit": {"options": [{"label": u, "value": u} for u in TIME_UNITS],
                                 "clearable": False}},
              style_table={"maxHeight": "220px"},
              style_cell_conditional=[{"if": {"column_id": c}, "width": w} for c, w in (
                  ("kind", "30%"), ("time", "22%"), ("unit", "18%"), ("level", "30%"))]),
        html.Div([html.Button("Add a period", id="bt-dep-add"),
                  html.Button("Plan the steps in the Run tab ›", id="bt-dep-go",
                              title="The plan runs from the Run tab (What: Depletion steps)")],
                 className="row wrap top-gap"),
        html.Div(id="bt-dep-status", className="muted top-gap"),
        html.Pre(id="bt-dep-log", className="run-log", style=HIDE),
        dcc.Graph(id="bt-dep-plot", config=GRAPH_CONFIG, style=HIDE),
        table("bt-dep-steps", STEP_COLUMNS, fit=True, page_action="none",
              style_cell_conditional=[{"if": {"column_id": c}, "width": w} for c, w in (
                  ("k", "6%"), ("period", "13%"), ("start", "12%"), ("length", "12%"),
                  ("error", "9%"), ("by", "24%"), ("flux", "11%"))]),
        html.Div(id="bt-dep-notes", className="muted"),
        html.Div("MCNP steps", className="subhead top-gap"),
        html.Div(id="bt-dep-where", className="muted"),
        html.Div([
            html.Button("Write step 1's deck", id="bt-dep-start", className="primary"),
            field("MCTAL of the step's run", widgets.text_input(
                "bt-dep-mctal", "", "the run's MCTAL file"),
                  style={"flex": "1 1 320px", "minWidth": 0}),
            html.Button("Transmute to the next step", id="bt-dep-next"),
        ], className="row wrap bottom"),
        html.Div(id="bt-dep-msg", className="muted"),
        dcc.Store(id="bt-job"), dcc.Interval(id="bt-poll", interval=700, disabled=True),
        dcc.Store(id="bt-dep-plan"), dcc.Store(id="bt-dep-state"),
        id="bt-dep")


def depletion_tol() -> float:
    from ..source import depletion
    return depletion.TOL


def _inventory_section():
    nuc_cols = [{"name": "Nuclide", "id": "nuclide", "editable": False},
                {"name": "Amount", "id": "amount", "type": "numeric", "editable": True},
                {"name": "Unit", "id": "unit", "presentation": "dropdown", "editable": True},
                {"name": "Half-life", "id": "hl", "editable": False}]
    return widgets.section(
        "Inventory",
        html.Div([html.Span("Start from", className="muted"),
                  dcc.RadioItems(id="dk-mode", value="nuclides", inline=True,
                                 className="segmented",
                                 options=[{"label": "Nuclides", "value": "nuclides"},
                                          {"label": "Cell material", "value": "cell"},
                                          {"label": "Library material", "value": "material"}])],
                 className="row"),
        html.Div([
            # every radionuclide with emission data on the left (filter, sort; tick the
            # ones in the inventory), the inventory's nuclides and amounts on the right
            html.Div([
                html.Div("Radionuclides · tick the ones in the inventory",
                         className="subhead lib-head"),
                table("dk-catalog", CATALOG_COLUMNS, fit=True, page_action="none",
                      filter_action="custom", filter_query="", sort_action="native",
                      row_selectable="multi",
                      selected_rows=[], selected_row_ids=[],
                      style_cell_conditional=[
                          {"if": {"column_id": c}, "width": w}
                          for c, w in (("nuclide", "28%"), ("hl", "32%"), ("emits", "40%"))]),
            ], className="lib-left"),
            html.Div([
                html.Div("In the inventory", className="subhead lib-head"),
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
            # what is decayed, when it isn't the nuclides table: a library material or a
            # cell; then the sample's mass, typed for a library material, worked out otherwise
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
        id="dk-section")


def _emissions_section():
    return widgets.section(
        "Emissions",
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
            field("Drop lines below", html.Div(num("dk-cut", 1e-6, "1e-6", "90px"),
                                               className="row"),
                  "fraction of the particle's line emission rate (MCNP's 1 keV cut-off "
                  "always applies)"),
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
        html.Div(id="dk-summary", className="detail"),
        dcc.Graph(id="dk-plot", config=GRAPH_CONFIG, style=HIDE),
        id="bt-emissions")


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


def _seconds(value, unit) -> float:
    return float(value or 0) * decay.TIME_UNITS.get(unit or "s", 1.0)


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


def _material_rows(mat):
    """A library material's rows as (nuclide or None, atom fraction, zaid), and the mass
    (g) asked for."""
    from ..materials import matdb
    m = matdb.get((mat or {}).get("mid"))
    if m is None:
        raise ValueError("pick a library material")
    g = float((mat or {}).get("mass") or 0)
    if not g > 0:
        raise ValueError("give the mass of the material (g)")
    return m, [(decay.nuclide(r["zaid"]), r["a"], r["zaid"]) for r in m["rows"]], g


def _material_atoms(mat):
    """A library material's nuclides: a mass of it (its natural elements left out: they
    have no decay to follow; ``_inert`` keeps them for a material made from it)."""
    m, rows, g = _material_rows(mat)
    comp = [(n, a) for n, a, _ in rows if n is not None]
    mbar = _mbar(rows)
    if not comp or mbar <= 0:
        raise ValueError(f"{m['name']} has no nuclides to follow")
    total = g / mbar * decay.N_A
    atoms = {}
    for n, a in comp:
        atoms[n] = atoms.get(n, 0.0) + a * total
    return atoms, f"{m['name']}, {g:g} g"


def _mbar(rows):
    from ..materials import matdb
    return sum(a * (matdb.mass(z) or (decay.mass_u(n) if n else 0.0)) for n, a, z in rows)


def _inert(mode, mat) -> list:
    """A library material's natural-element rows as (zaid, atoms), for a material made
    from its inventory (none in the other modes: a cell's material is expanded to its
    nuclides)."""
    if mode != "material":
        return []
    _m, rows, g = _material_rows(mat)
    total = g / _mbar(rows) * decay.N_A
    return [(z, a * total) for n, a, z in rows if n is None]


def solve(mode, rows, text, cell, mat, end, end_unit):
    """(the solve, its starting atoms, a note on them) of the form's inventory."""
    atoms, note = _atoms(mode, rows, text, cell, None, mat)
    if not atoms:
        raise ValueError("add a nuclide with an amount")
    T = _seconds(end, end_unit)
    if not T > 0:
        raise ValueError("give the time to solve to (> 0)")
    return inventory.solve(atoms, [inventory.Step("decay", T)]), atoms, note


def at_time(sol, at, unit) -> float:
    t = _seconds(at, unit)
    if not 0 <= t <= sol.end * (1 + 1e-12):
        raise ValueError(f"At must be between 0 and the end ({_fmt_t(sol.end)})")
    return min(t, sol.end)


def _fmt_t(s: float) -> str:
    if s <= 0:
        return "0"
    return _fmt_hl(s)


def emissions(sol, t, particles, cut):
    """The atoms at t and what they emit."""
    atoms = sol.atoms_at(t)
    em = decay.emissions(atoms, tuple(particles or ()), min_rate_fraction=float(cut or 0))
    return atoms, em


def default_name(mode, rows, mat, cell, at, unit) -> str:
    """What is kept is called this unless the name box says otherwise."""
    if mode == "nuclides":
        nucs = [r["nuclide"] for r in rows or [] if r.get("amount") not in (None, "")]
        what = ", ".join(nucs[:3]) + (" ..." if len(nucs) > 3 else "") or "inventory"
    elif mode == "material":
        from ..materials import matdb
        m = matdb.get((mat or {}).get("mid"))
        what = m["name"] if m else "material"
    else:
        what = f"cell {cell}" if cell is not None else "cell"
    return f"{what} at {float(at or 0):g} {unit or 's'}"


def _themed() -> dict:
    c = themes.figure_colors()
    return {"plot_bgcolor": c["plot_bgcolor"], "paper_bgcolor": c["paper_bgcolor"],
            "font": c["font"]}


def _axis(**kw) -> dict:
    return {**themes.figure_colors()["_axis"], **kw}


def over_time_figure(sol, quantity: str, t: float, unit: str) -> dict:
    """The largest nuclides (and the total) from just after 0 to the end, log-log, in the
    end's unit; a line at At."""
    times, series = sol.series(quantity)
    k = decay.TIME_UNITS.get(unit or "s", 1.0)
    keep = times > 0
    x = (times[keep] / k).tolist()
    peaks = {n: float(np.max(v[keep])) for n, v in series.items()}
    top = [n for n in sorted(peaks, key=lambda n: -peaks[n]) if peaks[n] > 0][:SHOWN]
    total = np.sum([v for v in series.values()], axis=0)[keep]
    colors = themes.series()
    ink = themes.plot_colors()["ink"]
    label = {"activity": "Bq", "atoms": "atoms", "mass": "g"}[quantity]
    traces = [{"type": "scatter", "mode": "lines", "x": x, "y": total.tolist(),
               "name": "total", "line": {"color": ink, "width": 2, "dash": "dot"},
               "hovertemplate": f"%{{x:.4g}} {unit}<br>total %{{y:.4g}} {label}<extra></extra>"}]
    for i, n in enumerate(top):
        traces.append({"type": "scatter", "mode": "lines", "x": x,
                       "y": series[n][keep].tolist(), "name": n,
                       "line": {"color": colors[i % len(colors)], "width": 1.6},
                       "hovertemplate": f"%{{x:.4g}} {unit}<br>{n} %{{y:.4g}} {label}"
                                        "<extra></extra>"})
    peak = float(total.max()) if total.size else 0.0
    yr = [math.log10(peak) - 9, math.log10(peak) + 0.4] if peak > 0 else None
    shapes, notes = [], []
    if t > 0:
        shapes.append({"type": "line", "xref": "x", "yref": "paper", "x0": t / k, "x1": t / k,
                       "y0": 0, "y1": 1, "line": {"color": ink, "width": 1, "dash": "dash"}})
        notes.append({"xref": "x", "yref": "paper", "x": math.log10(t / k), "y": 1,
                      "text": "At", "showarrow": False, "yanchor": "bottom",
                      "font": {"size": 10}})
    return {"data": traces, "layout": {
        "height": 340, "margin": {"l": 64, "r": 12, "t": 36, "b": 44},
        "xaxis": _axis(type="log", title={"text": f"Time ({unit})"}),
        "yaxis": _axis(type="log", title={"text": dict(
            activity="Activity (Bq)", atoms="Atoms", mass="Mass (g)")[quantity]},
            **({"range": yr} if yr else {})),
        "shapes": shapes, "annotations": notes,
        "legend": {"orientation": "h", "x": 0, "y": 1.02, "yanchor": "bottom",
                   "font": {"size": 10}},
        **_themed()}}


def sankey_figure(sol, t: float, min_fraction: float, log: bool = False):
    """The Sankey, themed. ``log``: each link's width is 1 + log10(atoms / the smallest
    shown), so a branch many decades below its parent still shows; hovers keep the atoms."""
    fig = inventory.sankey(sol, t, min_fraction)
    if fig is None:
        return None
    link = fig.data[0].link                    # (bateman calls our chains' decays "manual")
    fig.update_traces(link={"customdata": ["decay" if p == "manual" else p
                                           for p in link.customdata]})
    if log:
        link = fig.data[0].link
        atoms = np.asarray(link.value, float)
        width = 1.0 + np.log10(atoms / atoms[atoms > 0].min())
        fig.update_traces(
            link={"value": width, "customdata": np.column_stack([np.asarray(
                link.customdata, object), atoms]).tolist(),
                  "hovertemplate": "%{source.label} → %{target.label}<br>%{customdata[0]}: "
                                   "%{customdata[1]:.3e} atoms<extra></extra>"},
            node={"hovertemplate": "%{label}<extra></extra>"})
    fig.update_layout(title=None, template=None, height=440,
                      margin={"l": 12, "r": 12, "t": 12, "b": 12}, **_themed())
    fig.update_traces(textfont={"color": themes.plot_colors()["ink"], "size": 11})
    return fig


def figure(comps: list[dict], unit: str = "/s") -> dict:
    """What a decay source writes (``decay.components``): lines as stems, a continuum's
    own bins per MeV, a binned spectrum per bin, SF Watt spectra per MeV; log-log, one
    colour per particle, ten decades below the largest value. A component may carry
    ``who`` (put before its name) and ``dash`` (its line style, for several sources in
    one figure); ``unit``: what a line's height is ("/s", "per decay")."""
    def dens(c):
        edges, rates = (np.asarray(v, float) for v in c["data"])
        if c.get("binned"):
            return edges, rates
        w = np.diff(edges)
        return edges, np.where(w > 0, rates / np.where(w > 0, w, 1), 0)

    def watt(c):
        a, b = c["data"]
        E = np.geomspace(1e-3, 20, 200)
        f = np.exp(-E / a) * np.sinh(np.sqrt(b * E))
        return E, f / float(np.sum(0.5 * (f[1:] + f[:-1]) * np.diff(E))) * c["rate"]

    peak = 0.0
    for c in comps:
        if c["kind"] == "L":
            peak = max([peak] + [r for _, r in c["data"]])
        elif c["kind"] == "H":
            peak = max(peak, float(dens(c)[1].max(initial=0)))
        else:
            peak = max(peak, float(watt(c)[1].max()))
    floor = peak * 1e-10 if peak else 1e-30
    colors = themes.particle_colors()
    traces, binned = [], False
    per = unit if unit.startswith("/") else " " + unit
    for c in comps:
        col = colors[c["particle"]]
        name = (c["who"] + " " if c.get("who") else "") + c["label"]
        if c["kind"] == "L":
            xs, ys = [], []
            for E, r in c["data"]:
                xs += [E, E, None]
                ys += [floor, r, None]
            traces.append({"type": "scatter", "mode": "lines", "x": xs, "y": ys,
                           "name": name, "line": {"color": col, "width": 1.5,
                                                  "dash": c.get("dash") or "solid"},
                           "hovertemplate": f"{name}<br>%{{x:.6g}} MeV<br>%{{y:.4g}}{per}"
                                            "<extra></extra>"})
        elif c["kind"] == "H":
            edges, v = dens(c)
            binned = binned or bool(c.get("binned"))
            xs = [float(x) for x in np.repeat(edges, 2)]
            ys = [floor] + [float(max(y, floor)) for y in np.repeat(v, 2)] + [floor]
            traces.append({"type": "scatter", "mode": "lines", "x": xs, "y": ys,
                           "name": name + ("" if c.get("binned") else " (per MeV)"),
                           "line": {"color": col, "width": 1.6,
                                    "dash": c.get("dash") or (None if c.get("binned") else "dot")},
                           "hovertemplate": "%{x:.5g} MeV<br>%{y:.4g}"
                                            + (f"{per} in the bin" if c.get("binned")
                                               else f"{per}/MeV")
                                            + "<extra></extra>"})
        else:
            E, f = watt(c)
            traces.append({"type": "scatter", "mode": "lines", "x": E.tolist(), "y": f.tolist(),
                           "name": name + " (per MeV)",
                           "line": {"color": col, "dash": c.get("dash") or "dash"}})
    yr = [math.log10(peak) - 10, math.log10(peak) + 0.5] if peak > 0 else None
    return {"data": traces, "layout": {
        "height": 320, "margin": {"l": 60, "r": 12, "t": 40, "b": 44},
        "xaxis": _axis(type="log", title={"text": "Energy (MeV)"}),
        "yaxis": _axis(type="log", title={"text": f"{per} per bin · {per}/MeV".strip()
                                                  if binned else
                                                  f"{per} (lines) · {per}/MeV".strip()},
                       **({"range": yr} if yr else {})),
        "legend": {"orientation": "h", "x": 0, "y": 1.02, "yanchor": "bottom",
                   "font": {"size": 10}},
        **_themed()}}


def summary(atoms, em, t) -> list:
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
    head = [html.Div(f"Activity at {_fmt_t(t)}: {total:.4g} Bq ({total / 3.7e10:.4g} Ci): "
                     + ", ".join(f"{n} {a:.3g}" for n, a in top))]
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
    return head + ([rates] if rows else [html.Div("Nothing emitted at At.",
                                                  className="warn")])


def source_components(sol, t, particles, cut, spectrum, binning):
    atoms, em = emissions(sol, t, particles, cut)
    return decay.components(em, spectrum, _binning(binning) if spectrum == "histogram"
                            else None)


def _notes(note, rows, t):
    what = note or ", ".join(f"{r['nuclide']} {r['amount']} {r.get('unit') or 'Bq'}"
                             for r in rows or [] if r.get("amount") not in (None, ""))
    return [what, f"at {_fmt_t(t)} (decay and ingrowth: ENDF/B-VIII.0 chains, CRAM-48)"]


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


# --------------------------------------------------------------------------- callbacks
INV = [Input("dk-mode", "value"), Input("dk-nucs", "data"), Input("dk-matsel", "data"),
       Input("dk-cell", "value"), Input("bt-end", "value"), Input("bt-end-unit", "value"),
       Input("bt-at", "value"), Input("bt-at-unit", "value"), Input(VIEW, "data")]


def _quiet(err) -> html.Div:
    return html.Div(str(err), className="muted")


@callback(Output("bt-status", "children"), *INV, State("editor", "value"))
def status(mode, rows, mat, cell, end, eu, at, au, _view, text):
    """What was solved and the activity at 0 and at At."""
    try:
        sol, atoms, note = solve(mode, rows, text, cell, mat, end, eu)
        t = at_time(sol, at, au)
    except ValueError as err:
        return str(err)
    a0 = sum(decay.activities(atoms).values())
    at_ = sum(decay.activities(sol.atoms_at(t)).values())
    return ((f"{note} · " if note else "") + f"{len(sol.names)} nuclides in the chains · "
            f"activity {a0:.4g} Bq at 0, {at_:.4g} Bq at {_fmt_t(t)}")


@callback(Output("bt-conc", "figure"), Output("bt-conc", "style"), *INV,
          Input("bt-quantity", "value"), State("editor", "value"))
def over_time(mode, rows, mat, cell, end, eu, at, au, _view, quantity, text):
    """The inventory over time."""
    try:
        sol, _, _ = solve(mode, rows, text, cell, mat, end, eu)
        t = at_time(sol, at, au)
    except ValueError:
        return no_update, HIDE
    return over_time_figure(sol, quantity or "activity", t, eu), {"display": "block"}


@callback(Output("bt-sankey", "figure"), Output("bt-sankey", "style"),
          Output("bt-sankey-note", "children"), *INV, Input("bt-sankey-min", "value"),
          Input("bt-sankey-log", "value"), State("editor", "value"))
def transitions(mode, rows, mat, cell, end, eu, at, au, _view, floor, log, text):
    """What decayed into what, 0 to At."""
    try:
        sol, _, _ = solve(mode, rows, text, cell, mat, end, eu)
        t = at_time(sol, at, au)
    except ValueError as err:
        return no_update, HIDE, str(err)
    if t <= 0:
        return no_update, HIDE, "At is 0: nothing has decayed yet."
    fig = sankey_figure(sol, t, float(floor or 1e-6), bool(log))
    if fig is None:
        return no_update, HIDE, "Nothing decayed by At."
    return fig, {"display": "block"}, ""


@callback(Output("dk-summary", "children"), Output("dk-plot", "figure"),
          Output("dk-plot", "style"), *INV,
          Input("dk-cut", "value"), Input("dk-spectrum", "value"),
          Input("dk-binning", "value"), State("editor", "value"))
def emitted(mode, rows, mat, cell, end, eu, at, au, _view, cut, spectrum, bins, text):
    """What the inventory emits at At (every particle): a summary and the spectra as they
    would be written (Keep picks the particles the source starts)."""
    try:
        sol, _, _ = solve(mode, rows, text, cell, mat, end, eu)
        t = at_time(sol, at, au)
        atoms, em = emissions(sol, t, [o["value"] for o in PARTICLE_OPTS], cut)
    except ValueError as err:
        return _quiet(err), no_update, HIDE
    if not em:
        return summary(atoms, em, t), no_update, HIDE
    try:
        comps = decay.components(em, spectrum, _binning(bins) if spectrum == "histogram"
                                 else None)
    except ValueError as err:
        return summary(atoms, em, t) + [_quiet(err)], no_update, HIDE
    return summary(atoms, em, t), figure(comps), {"display": "block"}


@callback(Output("bt-top", "data"), Output("bt-top-note", "children"), *INV,
          Input("bt-cp", "value"), Input("bt-lo", "value"), Input("bt-hi", "value"),
          State("editor", "value"))
def top(mode, rows, mat, cell, end, eu, at, au, _view, particle, lo, hi, text):
    """The nuclides emitting the particle in the energy window at At, largest first."""
    try:
        sol, _, _ = solve(mode, rows, text, cell, mat, end, eu)
        t = at_time(sol, at, au)
        lo = float(lo or 0)
        hi = float(hi) if hi not in (None, "") else math.inf
        if hi <= lo:
            raise ValueError("the window's top must be above its bottom")
        out, total = inventory.contributors(sol, t, particle or "p", lo, hi)
    except ValueError as err:
        return [], str(err)
    name = decay.PARTICLES.get(particle or "p", particle)
    window = f"{lo:g} < E ≤ {hi:g} MeV" if math.isfinite(hi) else f"E > {lo:g} MeV"
    if not out:
        return [], f"No {name} with {window} at {_fmt_t(t)}."
    return ([{"nuclide": r["nuclide"], "rate": f"{r['rate']:.4g}", "share": f"{r['share']:.2%}",
              "hl": _fmt_hl(r["hl"]), "from": r["from"]} for r in out],
            f"{name}, {window}, at {_fmt_t(t)}: {total:.4g} /s in all")


@callback(Output("bt-name", "placeholder"), Input("dk-mode", "value"),
          Input("dk-nucs", "data"), Input("dk-matsel", "data"), Input("dk-cell", "value"),
          Input("bt-at", "value"), Input("bt-at-unit", "value"))
def name_placeholder(mode, rows, mat, cell, at, au):
    """What it is called unless a name is typed."""
    return default_name(mode, rows, mat, cell, at, au)


@callback(Output("dk-cards", "children"), *INV, Input("dk-particles", "value"),
          Input("dk-cut", "value"), Input("dk-spectrum", "value"),
          Input("dk-binning", "value"), Input("dk-wgt", "value"), State("editor", "value"))
def cards_preview(mode, rows, mat, cell, end, eu, at, au, _view, particles, cut, spectrum,
                  bins, wgt, text):
    """The source cards the decay source would write (on a deck with no SDEF)."""
    try:
        sol, _, note = solve(mode, rows, text, cell, mat, end, eu)
        t = at_time(sol, at, au)
        comps = source_components(sol, t, particles, cut, spectrum, bins)
    except (ValueError, TypeError):
        return None
    new = decay.write_components("", comps, _notes(note, rows, t), bool(wgt))
    return card_preview(decay.written_block(new), limit=14, keep_end=2,
                        title="The decay source's cards")


@callback(Output("bt-msg", "children"), Output("dl-lib", "data", allow_duplicate=True),
          Output("lib-version", "data", allow_duplicate=True),
          Input("bt-to-dist", "n_clicks"), Input("bt-to-mat", "n_clicks"),
          State("dk-mode", "value"), State("dk-nucs", "data"), State("dk-matsel", "data"),
          State("dk-cell", "value"), State("bt-end", "value"), State("bt-end-unit", "value"),
          State("bt-at", "value"), State("bt-at-unit", "value"),
          State("dk-particles", "value"), State("dk-cut", "value"),
          State("dk-spectrum", "value"), State("dk-binning", "value"),
          State("dk-wgt", "value"), State("bt-name", "value"), State("editor", "value"),
          State("dl-lib", "data"), State("lib-version", "data"), prevent_initial_call=True)
def keep(_d, _m, mode, rows, mat, cell, end, eu, at, au, particles, cut, spectrum, bins,
         wgt, name, text, lib, version):
    """Add the decay source at At to the distribution library, or the inventory at At to
    the material library."""
    from .. import library
    from ..materials import matdb
    name = (name or "").strip() or default_name(mode, rows, mat, cell, at, au)
    try:
        sol, atoms, note = solve(mode, rows, text, cell, mat, end, eu)
        t = at_time(sol, at, au)
        if ctx.triggered_id == "bt-to-dist":
            comps = source_components(sol, t, particles, cut, spectrum, bins)
            saved = library.save_decay_source({"name": name, "decay": {
                "components": comps, "wgt": bool(wgt), "note": _notes(note, rows, t)}})
            total = sum(c["rate"] for c in comps)
            return (f"Added '{saved}' to the source distributions ({total:.4g} particles/s"
                    + (", WGT" if wgt else "") + "): Source › Distributions › Add to Deck "
                    "writes it to the SDEF", (lib or 0) + 1, no_update)
        at_atoms = sol.atoms_at(t)
        total = sum(at_atoms.values())
        kept = {n: f * total for n, f in inventory.material_parts(at_atoms)}
        mid = matdb.from_inventory(name, kept, _inert(mode, mat), sorted(atoms.items()), t,
                                   f"{float(at or 0):g} {au}")
        return (f"Added '{matdb.get(mid)['name']}' to the material library ({len(kept)} "
                "nuclides at At): Materials › Library", no_update, (version or 0) + 1)
    except ValueError as err:
        return html.Span(f"✕ {err}", className="err"), no_update, no_update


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


@callback(Output("dk-bins-box", "style"), Input("dk-spectrum", "value"), prevent_initial_call=True)
def bins_box(spectrum):
    """The binning fields, for a binned spectrum."""
    return {"display": "flex"} if spectrum == "histogram" else HIDE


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
    """The ticks of the rows shown: the nuclides in the inventory (a filter hides rows but
    keeps them in the inventory)."""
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
def in_inventory(ticked, shown, rows):
    """The radionuclides ticked in the catalog are the inventory's: a tick adds one (1 Ci,
    or 1 g of a stable nuclide), an untick takes it out (those the filter hides stay); the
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
    """What to do while the inventory has no nuclides."""
    return "" if rows else "None yet: tick radionuclides on the left."


@callback(Output("dk-cell", "options"), State("editor", "value"), State("study-preview", "value"),
          Input(VIEW, "data"), prevent_initial_call=True)
def cell_options(text_, preview_, _view):
    """The deck's cells (void ones too, listed as such)."""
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
        return f"cell {cell} is void: nothing to follow"
    try:
        atoms = decay.material_atoms(text, c.get("mat"), c.get("rho"), 1.0)
    except ValueError as err:
        return f"✕ {err}"
    radio = [n for n in atoms if decay.decay_constant(n) > 0]
    return (f"M{c.get('mat')}: {len(atoms)} nuclides"
            + (f", radioactive: {', '.join(radio[:8])}" if radio else ", none radioactive "
               "(decay can't create any: activation is not modelled yet)"))


# --------------------------------------------------------------------------- the deck
@callback(Output("panel-tabs", "data", allow_duplicate=True),
          Output("run-what", "value", allow_duplicate=True),
          Input("bt-dep-go", "n_clicks"), prevent_initial_call=True)
def dep_to_run(n):
    """The plan runs from the Run tab."""
    if not n:
        raise PreventUpdate
    return "Run", "plan"


def _plan_job(job, text, settings, xsdir_path, norm, history, materials, zoning=None):
    from ..runs import deterministic as D
    from ..source import depletion
    p = depletion.plan(text, settings, xsdir_path, depletion.Norm(**norm),
                       [depletion.Period(**h) for h in history], log=job.log,
                       cache=D.cache_dir(),
                       materials=materials or None, zoning=zoning)
    return p.as_dict()


def _dep_refuse(job, why):
    raise ValueError(why)


def _dep_states():
    from .deterministic import MESH_STATES
    return MESH_STATES


def history(rows) -> list[dict]:
    """The history table's periods ({kind, seconds, level}) with a duration > 0."""
    out = []
    for r in rows or []:
        sec = _seconds(r.get("time"), r.get("unit") or "s")
        if not sec > 0:
            continue
        cool = r.get("kind") == "cool"
        lv = r.get("level")
        try:
            lv = 1.0 if lv in (None, "") else float(lv)
        except (TypeError, ValueError):
            lv = 1.0
        out.append({"kind": "cool" if cool else "irradiate", "seconds": sec,
                    "level": 0.0 if cool else lv})
    return out


@callback(Output("bt-dep-s-label", "children"), Output("bt-dep-s", "placeholder"),
          Output("bt-dep-q-field", "style"), Output("bt-dep-mats", "options"),
          Input(VIEW, "data"), State("editor", "value"), prevent_initial_call=True)
def dep_deck(_view, text):
    """A KCODE deck takes a fission power (and the energy per fission), a fixed source a
    strength; the deck's materials to pick from."""
    from ..source import depletion
    kcode = depletion.is_kcode(text or "")
    mats = deckmod.parse(text or "").get("materials", [])
    opts = [{"label": f"M{m['id']}" + (f" {m['label']}" if m.get("label") else ""),
             "value": m["id"]} for m in sorted(mats, key=lambda m: m["id"])]
    return (POWER_LABEL if kcode else SOURCE_LABEL, "e.g. 1e6" if kcode else "e.g. 1e12",
            {} if kcode else HIDE, opts)


NO_ZONES = 0


@callback(Output("bt-dep-zones", "style"), Output("bt-dep-zones-hint", "style"),
          Output("bt-dep-level", "options"), Output("bt-dep-level", "value"),
          Input(VIEW, "data"), Input("bt-dep-mats", "value"), State("editor", "value"),
          State("bt-dep-level", "value"), prevent_initial_call=True)
def dep_levels(_view, mats, text, cur):
    """The lattices whose elements can be zoned (outermost first: the default)."""
    from ..geometry import unfold
    lv = unfold.levels(text or "", mats or None)
    if not lv:
        return HIDE, HIDE, [], None
    opts = [{"label": x["label"], "value": x["cell"]} for x in lv] + [
        {"label": "no zones: a cell placed several times depletes as their average",
         "value": NO_ZONES}]
    have = {o["value"] for o in opts}
    return {}, {}, opts, cur if cur in have else lv[0]["cell"]


@callback(Output("bt-dep-hist", "data"), Input("bt-dep-add", "n_clicks"),
          State("bt-dep-hist", "data"), prevent_initial_call=True)
def dep_add(n, rows):
    """One more period: cooling after an irradiation, irradiation after cooling."""
    rows = list(rows or [])
    last = rows[-1] if rows else {"kind": "cool", "unit": "y"}
    kind = "cool" if last.get("kind") != "cool" else "irradiate"
    rows.append({"kind": kind, "time": 1, "unit": last.get("unit") or "y",
                 "level": None if kind == "cool" else 1})
    return rows


@callback(Output("bt-job", "data"), Output("bt-poll", "disabled"),
          Output("bt-dep-status", "children"),
          Input("run-request", "data"), State("bt-dep-s", "value"), State("bt-dep-q", "value"),
          State("bt-dep-mats", "value"), State("bt-dep-hist", "data"),
          State("bt-dep-level", "value"), State("bt-dep-ztol", "value"),
          State("bt-dep-zones", "style"), State("editor", "value"), State("xsdir-key", "data"),
          *_dep_states(), prevent_initial_call=True)
def dep_go(request, strength, q, mats, rows, level, ztol, zstyle, text, xkey, *mesh):
    """Start the plan the Run tab asked for (Run tab › Depletion steps › Run)."""
    from .. import jobs
    from ..source import depletion
    from .deterministic import mesh_settings
    if (request or {}).get("kind") != "plan":
        raise PreventUpdate
    kcode = depletion.is_kcode(text or "")
    hist = history(rows)
    why = None
    if not xkey:
        why = "no xsdir: load one in the Materials tab"
    elif not strength or float(strength) <= 0:
        why = ("give the fission power (W)" if kcode else
               "give the source strength (particles/s)") + " in the Bateman tab"
    elif not any(h["kind"] == "irradiate" for h in hist):
        why = "give an irradiation period in the Bateman tab's history"
    elif kcode and not (q or 0) > 0:
        why = "give the energy per fission (MeV) in the Bateman tab"
    elif level and zstyle != HIDE and not (ztol is not None and float(ztol) >= 0):
        why = "give the zone tolerance (%) in the Bateman tab"
    if why:
        return jobs.start("depletion plan", _dep_refuse, why), False, ""
    norm = {"mode": "power", "value": float(strength), "q": float(q)} if kcode else \
        {"mode": "source", "value": float(strength)}
    s = mesh_settings(text, *mesh)
    zoning = {"level": int(level), "tol": float(ztol) / 100} if level and zstyle != HIDE \
        else None
    jid = jobs.start("depletion plan", _plan_job, text or "", s, xkey["path"], norm, hist,
                     list(mats or []), zoning)
    return jid, False, "Planning…"


@callback(Output("bt-dep-status", "children", allow_duplicate=True),
          Output("bt-dep-log", "children"), Output("bt-dep-log", "style"),
          Output("bt-poll", "disabled", allow_duplicate=True),
          Output("bt-dep-plan", "data"),
          Input("bt-poll", "n_intervals"), State("bt-job", "data"), prevent_initial_call=True)
def dep_poll(_n, jid):
    """The plan's progress; the steps when it is done."""
    from .. import jobs
    j = jobs.get(jid)
    if j is None:
        return "", "", HIDE, True, no_update
    log = "\n".join(j.lines[-8:])
    if j.status == "running":
        return (f"{j.lines[-1] if j.lines else 'starting'} · {j.elapsed:.0f} s (Run tab: Stop)",
                log, {"display": "block"}, False, no_update)
    if j.status == "done":
        return f"Planned in {j.elapsed:.1f} s", log, HIDE, True, j.result
    if j.status == "cancelled":
        return "Stopped", log, HIDE, True, no_update
    return html.Span(f"✕ {j.error}", className="err"), log, {"display": "block"}, True, \
        no_update


def _fmt_s(s: float) -> str:
    return _fmt_t(s) if s > 0 else "0"


def _period(s: dict) -> str:
    if s.get("kind") == "cool":
        return "cool"
    lv = s.get("level", 1.0)
    return "irradiate" + (f" × {lv:g}" if lv != 1 else "")


def plan_figure(p: dict) -> dict:
    """Each irradiation step's length against when it starts (log-log): short where the
    materials change fast, long where they don't; its colour is the step's error. A line
    per irradiation period; cooling periods are grey bands."""
    steps = p["steps"]
    irr = [s for s in steps if s.get("kind", "irradiate") != "cool"]
    first = min((s["length"] for s in irr), default=1.0)
    x0 = lambda t: max(t, first * 0.5) / 86400                   # noqa: E731 (log axis)
    runs, cur = [], []
    for k, s in enumerate(steps):
        if s.get("kind") == "cool":
            if cur:
                runs.append(cur)
            cur = []
        else:
            cur.append((k + 1, s))
    if cur:
        runs.append(cur)
    c = themes.series()
    traces = [{"type": "scatter", "mode": "lines+markers", "showlegend": False,
               "x": [x0(s["start"]) for _, s in run], "y": [s["length"] / 86400 for _, s in run],
               "marker": {"color": [100 * s["error"] for _, s in run], "size": 9,
                          "coloraxis": "coloraxis"},
               "line": {"color": c[0], "width": 1},
               "customdata": [[n, s["limited_by"], _period(s)] for n, s in run],
               "hovertemplate": "step %{customdata[0]} (%{customdata[2]}): %{y:.4g} d from "
                                "%{x:.4g} d<br>set by %{customdata[1]}<extra></extra>"}
              for run in runs]
    bands = [{"type": "rect", "xref": "x", "yref": "paper", "y0": 0, "y1": 1,
              "x0": x0(s["start"]), "x1": (s["start"] + s["length"]) / 86400,
              "line": {"width": 0}, "fillcolor": themes.plot_colors()["muted"],
              "opacity": 0.2, "layer": "below"}
             for s in steps if s.get("kind") == "cool"]
    return {"data": traces,
            "layout": {"height": 300, "margin": {"l": 60, "r": 12, "t": 16, "b": 44},
                       "xaxis": _axis(type="log", title={"text": "step starts (days)"}),
                       "yaxis": _axis(type="log", title={"text": "step length (days)"}),
                       "coloraxis": {"colorscale": "Viridis", "cmin": 0,
                                     "cmax": 100 * p["tol"],
                                     "colorbar": {"title": {"text": "error %"},
                                                  "thickness": 12}},
                       "shapes": bands, **_themed()}}


def step_rows(p: dict, st: dict | None) -> tuple[list[dict], list[dict]]:
    """The steps table's rows and columns (k columns for a KCODE plan)."""
    ks = (st or {}).get("k") or []
    rows = []
    for k, s in enumerate(p["steps"]):
        cool = s.get("kind") == "cool"
        rows.append({"k": k + 1, "period": _period(s), "start": _fmt_s(s["start"]),
                     "length": _fmt_s(s["length"]),
                     "error": "—" if cool else f"{s['error']:.2%}",
                     "by": "no transport" if cool else (s["limited_by"] or "—"),
                     "flux": "—" if cool else f"{s['flux_change']:.1%}",
                     "k_sn": f"{s['k']:.4f}" if s.get("k") else "",
                     "k_mc": f"{ks[k]:.4f}" if k < len(ks) and ks[k] else ""})
    cols = list(STEP_COLUMNS)
    if (p.get("norm") or {}).get("mode") == "power":
        cols += K_COLUMNS
    return rows, cols


@callback(Output("bt-dep-steps", "data"), Output("bt-dep-steps", "columns"),
          Output("bt-dep-plot", "figure"),
          Output("bt-dep-plot", "style"), Output("bt-dep-notes", "children"),
          Output("bt-dep-where", "children"), Output("bt-dep-next", "children"),
          Input("bt-dep-plan", "data"), Input("bt-dep-state", "data"), prevent_initial_call=True)
def dep_view(p, st):
    """The steps planned, and where the MCNP steps are."""
    if not p:
        raise PreventUpdate
    rows, cols = step_rows(p, st)
    n = len(p["steps"])
    nc = len(p["cells"])
    norm = p.get("norm") or {}
    how = (f"{norm['value']:.4g} W" if norm.get("mode") == "power" else
           f"{norm.get('value', 0):.4g} particles/s")
    notes = [f"{n} step{'s' if n != 1 else ''} to {_fmt_s(p['end'])} at {how}, {p['solves']} "
             f"S_N solves, {nc} cell{'s' if nc != 1 else ''} deplete"
             f"{'s' if nc == 1 else ''} ({', '.join(map(str, p['cells'][:12]))}"
             + ("…" if nc > 12 else "") + ")"] + p["notes"][:6]
    button = "Transmute to the next step"
    if st:
        k = st["step"]
        if k >= n:
            where = f"All {n} steps done: the deck holds the materials at the end."
        elif st["steps"][k].get("kind") == "cool":
            where = (f"Step {k + 1} of {n} (from {_fmt_s(st['steps'][k]['start'])}): cooling, "
                     "no run needed — decay to the next step.")
            button = "Decay to the next step"
        else:
            where = (f"Step {k + 1} of {n} (from {_fmt_s(st['steps'][k]['start'])}): its deck "
                     "is written. Run it (Run tab › MCNP), then transmute with its MCTAL.")
    else:
        where = "Write step 1's deck, run it, then transmute to the next step with its MCTAL."
    return (rows, cols, plan_figure(p), {"display": "block"},
            [html.Div(x) for x in notes], where, button)


def _state_path(efile) -> str | None:
    import os
    path = (efile or {}).get("path")
    return os.path.splitext(path)[0] + ".depletion.json" if path else None


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("bt-dep-state", "data"), Output("bt-dep-msg", "children"),
          Input("bt-dep-start", "n_clicks"), Input("bt-dep-next", "n_clicks"),
          State("bt-dep-plan", "data"), State("bt-dep-state", "data"),
          State("bt-dep-mctal", "value"), State("editor", "value"),
          State("xsdir-key", "data"), State("editor-file", "data"), prevent_initial_call=True)
def dep_step(_s, _n, p, st, mctal, text, xkey, efile):
    """Step 1's deck from the plan, or the next step's from the last run's MCTAL (a cooling
    step needs none)."""
    import os
    from ..nucdata import xsdir as xsd
    from ..source import depletion
    try:
        if not xkey:
            raise ValueError("no xsdir: load one in the Materials tab")
        X = xsd.load(xkey["path"])
        if ctx.triggered_id == "bt-dep-start":
            if not p:
                raise ValueError("plan the steps first (Run tab › Depletion steps)")
            new, state, notes = depletion.start(text or "", depletion.Plan.from_dict(p), X)
            msg = "Step 1's deck written"
        else:
            if not st:
                raise ValueError("write step 1's deck first")
            state = depletion.State.from_dict(st)
            k = state.step
            cool = k < len(state.steps) and state.steps[k].get("kind") == "cool"
            path = None
            if not cool:
                path = os.path.expanduser((mctal or "").strip())
                if not path or not os.path.isfile(path):
                    raise ValueError("give the MCTAL of the step's run")
            new, state, notes = depletion.advance(text or "", state, path, X)
            msg = ((f"Decayed over step {k + 1}" if cool else
                    f"Transmuted over step {k + 1} with its MCNP rates") + ": "
                   + ("the deck holds the materials at the end" if state.step >= len(
                       state.steps) else f"step {state.step + 1}'s deck written"))
    except (ValueError, KeyError, OSError) as err:
        return no_update, no_update, html.Span(f"✕ {err}", className="err")
    sp = _state_path(efile)
    if sp:
        try:
            state.save(sp)
            msg += f" · state saved in {os.path.basename(sp)}"
        except OSError:
            pass
    d = state.as_dict()
    return {"text": new, "message": msg}, d, [html.Div(msg)] + [
        html.Div(n_, className="muted") for n_ in notes[:6]]


@callback(Output("bt-dep-mctal", "value"), Input("bt-dep-state", "data"), Input(VIEW, "data"),
          State("bt-dep-mctal", "value"), State("editor-file", "data"),
          prevent_initial_call=True)
def dep_mctal(st, _view, cur, efile):
    """The newest MCTAL in the deck's folder (and its history), once a step's deck is
    written; a path typed stays."""
    import os
    from ..runs import project
    path = (efile or {}).get("path")
    if not st or not path or (cur or "").strip() and ctx.triggered_id != "bt-dep-state":
        raise PreventUpdate
    best = None
    for root, dirs, files in os.walk(os.path.dirname(path)):
        if root.count(os.sep) - os.path.dirname(path).count(os.sep) > 2:
            dirs[:] = []
            continue
        for f in files:
            p = os.path.join(root, f)
            try:
                st_ = os.stat(p)
                if project._role(p, (st_.st_mtime, st_.st_size)) == "mctal" and \
                        (best is None or st_.st_mtime > best[0]):
                    best = (st_.st_mtime, p)
            except OSError:
                continue
    if best is None:
        raise PreventUpdate
    return best[1]
