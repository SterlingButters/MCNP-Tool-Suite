"""The Modifiers and Responses tabs (one panel): the libraries of binnings, multipliers
(FM reactions, and EM / TM / CM per bin), attenuators, special-treatment configurations and
responses, an editor for each, and the UNC choice for collision bins. They are given to
tallies on the Tallies tab (``tally_assign``)."""
from __future__ import annotations

import json
import re

from dash import ALL, Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import deck, library
from ..materials import matdb
from ..tallies import attenuators, collisions, special, tallycheck
from ..tallies import reactions as RX
from ..tallies.units import parse as parse_units
from ..ui import plots
from ..ui.widgets import (GRAPH_CONFIG, HIDE, SHOW, TABLE_STYLE, card_preview, field, num, section,
                          segmented, table, uploaded_text)
from . import cards

TAB = "Modifiers"                # (the Responses tab shows this panel too)
VIEW = f"view-{TAB}"                # (app.py: set while the tab is open)
AXIS_GROUP = {"energy": "Energy bins", "time": "Time bins", "cosine": "Cosine bins"}
MOD_LIST_COLUMNS = {
    "binning": [{"name": "Binning", "id": "name"}, {"name": "Axis", "id": "a"},
                {"name": "Bins", "id": "b", "type": "numeric"}],
    "multiplier": [{"name": "Multiplier", "id": "name"}, {"name": "Card", "id": "a"},
                   {"name": "Formula / values", "id": "b"}, {"name": "Multiplies by", "id": "c"}],
    "response": [{"name": "Response", "id": "name"}, {"name": "Particle", "id": "a"},
                 {"name": "Units", "id": "b"}],
    "attenuator": [{"name": "Attenuator", "id": "name"}, {"name": "Layers", "id": "a"},
                   {"name": "g/cm²", "id": "b", "type": "numeric"}],
    "special": [{"name": "Configuration", "id": "name"}, {"name": "Treatments (FT, FU)", "id": "a"},
                {"name": "What they do", "id": "b"}],
}
MOD_DEF_COLUMNS = {
    "binning": [{"name": "#", "id": "i", "type": "numeric"},
                {"name": "Upper bound", "id": "x", "type": "numeric"}],
    "multiplier": [{"name": "R", "id": "r"}, {"name": "Reaction", "id": "sym"},
                   {"name": "Definition", "id": "what"}, {"name": "Units", "id": "units"}],
    "response": [{"name": "#", "id": "i", "type": "numeric"},
                 {"name": "Energy (MeV)", "id": "x", "type": "numeric"},
                 {"name": "Response", "id": "y", "type": "numeric"}],
    "attenuator": [{"name": "#", "id": "i", "type": "numeric"},
                   {"name": "Material", "id": "mat"},
                   {"name": "Thickness (cm)", "id": "t", "type": "numeric"},
                   {"name": "Density (g/cm³)", "id": "rho", "type": "numeric"},
                   {"name": "px (g/cm²)", "id": "px", "type": "numeric"}],
    "special": [{"name": "Keyword", "id": "k"}, {"name": "Parameters", "id": "p"},
                {"name": "What it does", "id": "what"}],
    "binmult": [{"name": "#", "id": "i", "type": "numeric"},
                {"name": "Upper bound", "id": "x", "type": "numeric"},
                {"name": "Multiplier", "id": "y", "type": "numeric"}],
}
SPLIT = "lib-split lib-align"     # the list | definition tables (modifier_split)
# the list's column widths per kind: special and multipliers are one table, the whole width
MOD_LIST_WIDTHS = {"special": (("name", "26%"), ("a", "32%"), ("b", "42%")),
                   "multiplier": (("name", "30%"), ("a", "12%"), ("b", "38%"), ("c", "20%"))}
MOD_LIST_STYLE = [{"if": {"filter_query": '{saved} = "yes"', "column_id": "name"},
                   "fontStyle": "italic"}]


def _mod_row(kind: str, name: str, item: dict) -> dict:
    row = {"id": name, "name": name, "saved": "yes" if item.get("origin") == "saved" else ""}
    if kind == "binning":
        unit = library.AXES[item["axis"]][1]
        row.update(a=item["axis"] + (f" ({unit})" if unit else ""), b=len(item["bounds"]))
    elif kind == "multiplier" and item.get("card"):
        row.update(a=item["card"], b=f"{len(item['values'])} values · on {item['binning']}",
                   c=f"a value per {library.BIN_CARDS[item['card']]} bin")
    elif kind == "multiplier":
        try:
            unit = str(tallycheck.multiplier_units(item)[0])
        except ValueError as err:
            unit = f"✕ {err}"
        row.update(a=f"FM · {item.get('particle', 'n')}", b=_formula(item), c=unit)
    elif kind == "special":
        row.update(a=special.text(item), b="; ".join(
            _short(special.KEYWORDS[k][1]) for k, _ in special.keywords(item)
            if k in special.KEYWORDS))
    elif kind == "attenuator":
        row.update(a=" + ".join(f"{float(L['thickness']):g} cm "
                                f"{(matdb.get(L['material']) or {}).get('name', '?')}"
                                for L in item.get("layers", [])),
                   b=float(f"{attenuators.areal_density(item):.4g}"))
    else:
        row.update(a=item.get("particle") or "any", b=item.get("units") or "")
    return row


def _short(what: str) -> str:
    """'Gaussian energy broadening: FWHM = …' -> 'Gaussian energy broadening'."""
    return re.sub(r"\s*\(.*?\)", "", what.split(":")[0]).strip()


def _mod_tip(kind: str, item: dict) -> dict:
    """The list row's tooltips: what each reaction / treatment is."""
    if kind == "multiplier" and not item.get("card"):
        lines = []
        for r in item.get("reactions", []):
            x = RX.lookup(item.get("particle", "n"), r)
            lines.append(f"{r}: {x.definition}" + (f" [{x.units}]" if x.units else "")
                         if x else f"{r}: not a known reaction number")
        return {"b": {"value": "\n".join(lines), "type": "text"}} if lines else {}
    if kind == "special":
        lines = [f"{k} (§{special.KEYWORDS[k][0]}): {special.KEYWORDS[k][1]}"
                 for k, _ in special.keywords(item) if k in special.KEYWORDS]
        return {"a": {"value": "\n".join(lines), "type": "text"},
                "b": {"value": "\n".join(lines), "type": "text"}}
    return {}


def _mod_def(kind: str, item: dict | None) -> tuple[list, list]:
    """(columns, rows) of the definition table: bin edges, the response's points, or the
    multiplier's reactions."""
    if kind == "multiplier" and item and item.get("card"):
        kind = "binmult"
    cols = [dict(c) for c in MOD_DEF_COLUMNS[kind]]
    if not item:
        return cols, []
    if kind == "binmult":
        unit = library.AXES[library.BIN_CARDS[item["card"]]][1]
        cols[1]["name"] = f"Upper bound{' (' + unit + ')' if unit else ''}"
        return cols, [{"i": i, "x": float(f"{x:.6g}"), "y": float(f"{v:.6g}")}
                      for i, (x, v) in enumerate(zip(item["bounds"], item["values"]), 1)]
    if kind == "special":
        rows = []
        for k, params in special.keywords(item):
            p = (collisions.text(item.get("ranges") or []) + "  →  FU " +
                 " ".join(str(x) for x in collisions.fu_bounds(item.get("ranges") or []))
                 if k == "INC" else " ".join(params))
            rows.append({"k": k, "p": p, "what": special.KEYWORDS.get(k, ("", "?"))[1]})
        if item.get("fu"):
            rows.append({"k": "FU", "p": item["fu"], "what": "the user bins"})
        return cols, rows
    if kind == "binning":
        unit = library.AXES[item["axis"]][1]
        cols[1]["name"] = f"Upper bound{' (' + unit + ')' if unit else ''}"
        return cols, [{"i": i, "x": float(f"{x:.6g}")} for i, x in enumerate(item["bounds"], 1)]
    if kind == "attenuator":
        return cols, [{"i": i, "mat": (matdb.get(L["material"]) or {}).get("name", "?"),
                       "t": float(L["thickness"]), "rho": float(L["density"]),
                       "px": float(f"{attenuators.px(L):.6g}")}
                      for i, L in enumerate(item.get("layers", []), 1)]
    if kind == "response":
        cols[2]["name"] = f"Response{' (' + item['units'] + ')' if item.get('units') else ''}"
        return cols, [{"i": i, "x": float(f"{e:.6g}"), "y": float(f"{v:.6g}")}
                      for i, (e, v) in enumerate(zip(item["energy"], item["values"]), 1)]
    rows = []
    particle = item.get("particle", "n")
    for r in item.get("reactions", []):
        x = RX.lookup(particle, r)
        rows.append({"r": r, "sym": x.symbol if x else "?",
                     "what": x.definition if x else f"not a known {particle} reaction number",
                     "units": (x.units or "–") if x else ""})
    return cols, rows


MOD_KINDS = [{"label": "Binning", "value": "binning"},
             {"label": "Multipliers", "value": "multiplier"},
             {"label": "Attenuators", "value": "attenuator"},
             {"label": "Special", "value": "special"},
             {"label": "Responses", "value": "response"}]
MODIFIER_KINDS = ("binning", "multiplier", "attenuator", "special")
# the "New …" editors, in the order of modifier_view's outputs, and their titles
EDITORS = {"binning": "New binning", "multiplier": "New multiplier",
           "response": "New response", "attenuator": "New attenuator",
           "special": "New special-treatment configuration"}
BIN_CARD_CHOICES = [("reactions (FM)", "FM"), ("per energy bin (EM)", "EM"),
                    ("per time bin (TM)", "TM"), ("per cosine bin (CM)", "CM")]
PARAMS = {k: ("" if spec == 0 else f"{spec} number{'s' if spec != 1 else ''}"
              if isinstance(spec, int) else
              f"{spec[0]}–{spec[1]} values" if isinstance(spec, tuple) else "values")
          for k, (_s, _w, spec) in special.KEYWORDS.items()}
N_MOD = len(MODIFIER_KINDS)


def panel():
    """The Modifiers (and Responses) tab: the library, its editor, E722 import and UNC."""
    binning = html.Div([
        html.Div([
            field("Axis", segmented("ed-b-axis", "energy", [("Energy", "energy"),
                                                            ("Time", "time"),
                                                            ("Cosine", "cosine")])),
            field("Bins", segmented("ed-b-spacing", "log", [("log", "log"), ("linear", "linear"),
                                                            ("list", "list")])),
        ], className="row wrap"),
        html.Div([
            field("From", num("ed-b-start", value=1e-9, debounce=False)),
            field("To", num("ed-b-stop", value=20, debounce=False)),
            field("Count", num("ed-b-count", value=50, min=1, step=1, debounce=False)),
        ], id="ed-b-range", className="row wrap"),
        dcc.Textarea(id="ed-b-list", placeholder="upper bounds, space or comma separated",
                     className="list", style=HIDE),
        dcc.Checklist(id="ed-b-total", options=[{"label": "total bin", "value": "total"}],
                      value=["total"], className="chips left"),
    ], id="ed-binning", style=HIDE)
    multiplier = html.Div([
        field("Multiply", segmented("ed-m-card", "FM", BIN_CARD_CHOICES)),
        html.Div([
        html.Div([
            field("Particle", segmented("ed-m-particle", "n", [("neutron", "n"), ("photon", "p"),
                                                               ("proton", "h")])),
            field("Constant C", segmented("ed-m-const", "density", [("atom density (F4)", "density"),
                                                                    ("value", "value")])),
        ], className="row wrap"),
        html.Div([
            field("C", num("ed-m-value", value=1, debounce=False)),
            field("C units", dcc.Input(id="ed-m-units", placeholder="e.g. cm³", className="num")),
        ], id="ed-m-value-row", className="row wrap", style=HIDE),
        field("Reactions R", dcc.Dropdown(id="ed-m-reactions", options=[], multi=True,
                                           searchable=True, optionHeight=40, maxHeight=320,
                                           placeholder="Search special numbers and MT reactions…")),
        field("Combine", segmented("ed-m-op", "product", [("× product", "product"),
                                                          ("+ sum", "sum")])),
        ], id="ed-m-fm"),
        html.Div([
            html.Div("A value per bin of a binning: the tally gets it as its EM / TM / CM "
                     "card, so the tally must have that binning (or one with as many bins).",
                     className="hint"),
            field("On binning", dcc.Dropdown(id="ed-m-binning", options=[], clearable=False,
                                             placeholder="a binning of that axis")),
            table("ed-m-values", MOD_DEF_COLUMNS["binmult"], editable=True, page_action="none",
                  style_table={"maxHeight": "260px", "overflowY": "auto"}),
        ], id="ed-m-bins", style=HIDE),
    ], id="ed-multiplier", style=HIDE)
    response = html.Div([
        html.Div([
            field("Units", dcc.Input(id="ed-r-units", placeholder="e.g. pSv·cm²", className="num")),
            field("Particle", segmented("ed-r-particle", "", [("neutron", "n"), ("photon", "p"),
                                                              ("electron", "e"), ("any", "")])),
        ], className="row wrap"),
    ], id="ed-response", style=HIDE)
    attenuator = html.Div([
        html.Div("Layers in a line of sight, not modelled in the geometry: the tally is "
                 "multiplied by exp(−Σ σt·px), px = density × thickness. Keep them thin (under "
                 f"{attenuators.THIN_MFP:g} mean free path: there is no buildup, what scatters "
                 "in them is lost). Each layer's material is the deck's "
                 "M card of that name, or is added from the material library when applied.",
                 className="hint"),
        table("ed-a-layers", [
            {"name": "Material", "id": "material", "presentation": "dropdown", "editable": True},
            {"name": "Thickness (cm)", "id": "thickness", "type": "numeric", "editable": True},
            {"name": "Density (g/cm³)", "id": "density", "type": "numeric", "editable": True},
            {"name": "px (g/cm²)", "id": "px", "type": "numeric", "editable": False}],
            row_deletable=True, page_action="none", editable=True,
            dropdown={"material": {"options": [], "clearable": False}},
            style_cell_conditional=[{"if": {"column_id": c}, "width": w}
                                    for c, w in (("material", "46%"), ("thickness", "18%"),
                                                 ("density", "18%"), ("px", "18%"))]),
        html.Div([html.Button("Add layer", id="ed-a-add"),
                  field("Constant c", num("ed-a-const", value=1, debounce=False))],
                 className="row wrap top-gap"),
    ], id="ed-attenuator", style=HIDE)
    rows = []
    for k, (sec, what, _spec) in special.KEYWORDS.items():
        if k == "INC":
            extra = dcc.Input(id="ed-s-ranges", value="0, 1+", debounce=True,
                              className="mono grow", placeholder="0, 1, 2-4, 5+")
        else:
            extra = dcc.Input(id={"type": "ed-s-p", "k": k}, value="", debounce=True,
                              className="mono ed-s-p", disabled=PARAMS[k] == "",
                              placeholder=PARAMS[k] or ("no parameters · user bins below"
                                                        if k in special.NEEDS_FU else
                                                        "no parameters"))
        rows.append(html.Div([
            dcc.Checklist(id={"type": "ed-s-on", "k": k}, options=[{"label": k, "value": k}],
                          value=[], className="chips left ed-s-on"),
            extra, html.Span(f"{what} (§{sec})", className="muted ed-s-what")],
            className="ed-s-row"))
    collision = html.Div([
        html.Div("Tick the treatments this configuration gives a tally (its FT card) with "
                 "their parameters. Collision bins are INC with ranges of collision counts, "
                 "lowest first (0 = uncollided, 2-4, 5+). Treatments that bin by something "
                 "else (ICD, SCD, PTT, TAG, RES …) take their bins in User bins (FU). One "
                 "such treatment per tally.", className="hint"),
        *rows,
        field("User bins (FU)", dcc.Input(id="ed-s-fu", value="", debounce=True,
                                          className="mono", placeholder="e.g. 3 4 5 (not "
                                                                        "for INC)")),
    ], id="ed-special", style=HIDE)
    unc = html.Div([
        html.Div("Secondaries (UNC, the deck's setting)", className="subhead"),
        html.Div("Whether a particle made in a collision starts uncollided (MCNP's default) "
                 "or carries its parent's collisions: it decides whether secondaries count "
                 "as uncollided in these bins. One setting per particle for the whole problem "
                 "(the UNC:p card, §5.7.11).", className="hint"),
        html.Div(id="unc-rows"),
    ], id="unc-block", className="unc-block", style=HIDE)
    return html.Div([
        section(html.Span("Modifier library", id="mod-title"), html.Div([
            dcc.RadioItems(id="mod-kind", options=MOD_KINDS[:N_MOD], value="binning", inline=True,
                           className="segmented"),
        ], id="mod-kind-wrap", className="row"),
            html.Div([
            html.Div(id="mod-count", className="muted status-line top-gap"),
            html.Div([
                # names on the left (filter / sort), the picked item's definition on the right
                # (special and multipliers: one list, the whole width; see modifier_split).
                # Each side: a head (the item's notes; none for the list), then its table
                # (lib-align: the two header rows line up)
                html.Div([
                    html.Div(className="lib-head"),
                    table("mod-list", MOD_LIST_COLUMNS["binning"], filter_action="native",
                          filter_options={"case": "insensitive"}, sort_action="native",
                          page_action="none", style_table={"maxHeight": "70vh"},
                          style_cell_conditional=[    # fit the half: names wrap
                              {"if": {"column_id": c}, "width": w, "minWidth": w,
                               "maxWidth": w, "whiteSpace": "normal"}
                              for c, w in (("name", "55%"), ("a", "25%"), ("b", "20%"))]),
                ], className="lib-left mod-left"),
                html.Div([
                    html.Div(id="mod-detail", className="detail lib-head"),
                    html.Div(table("mod-def", MOD_DEF_COLUMNS["binning"], page_action="none",
                          style_cell_conditional=[       # multiplier reactions: fit, wrap
                              {"if": {"column_id": c}, "width": w, "minWidth": w,
                               "maxWidth": w, "whiteSpace": "normal"}
                              for c, w in (("r", "12%"), ("sym", "22%"), ("what", "48%"),
                                           ("units", "18%"), ("mat", "34%"), ("t", "20%"),
                                           ("rho", "18%"), ("px", "20%"))],
                          style_table={"maxHeight": "70vh", "overflowY": "auto"}),
                             id="mod-def-wrap"),
                ], className="lib-right"),
            ], className=SPLIT, id="mod-split"),
            # New (and, for responses, Upload) under the tables, the whole width
            html.Div([
                html.Button("New", id="mod-new"),
                dcc.Upload(html.Button("Upload"), id="mod-upload",
                           accept=".csv,.txt,.dat,.json,.i,.inp", style=HIDE),
            ], className="lib-acts mod-acts"),
            # the picked item's plot: the whole width, under both tables
            dcc.Graph(id="mod-plot", config=GRAPH_CONFIG, style=HIDE, className="wide-plot"),
            # the card as it goes in the deck: last, under the plot
            html.Div(id="mod-card", className="mod-card"),
            ], id="mod-lib-body")),
        html.Div([
            html.Div(id="ed-title", className="subhead"),
            binning, multiplier, attenuator, collision, response,
            html.Div([
                dcc.Input(id="ed-name", placeholder="name", className="grow"),
                html.Button("Save to library", id="ed-save", className="primary"),
                html.Button("Discard", id="ed-discard"),
            ], className="row top-gap"),
            html.Div(id="ed-preview", className="preview"),
        ], id="ed-block", className="editor-card", style=HIDE),
        html.Details([
            html.Summary("ASTM E722 silicon damage (from your copy of the standard)"),
            html.P("ASTM's damage table is copyrighted, so it doesn't ship with the suite (MCNP's "
                   "own Appendix F.2 gives only the reference). Paste the silicon damage table "
                   "from your copy: one row per energy, energy then displacement kerma in "
                   "MeV·mb; headers and extra columns are skipped. Two responses are saved: the "
                   "kerma, and the 1-MeV(Si) equivalent (kerma ÷ the reference value), which "
                   "turns an F4 neutron tally into 1-MeV(Si) equivalent fluence.",
                   className="hint"),
            html.Div([
                field("Edition", dcc.Input(id="e722-edition", value="E722-19", className="num")),
                field("Energies in", dcc.Dropdown(id="e722-unit", options=["MeV", "keV", "eV"],
                                                   value="MeV", clearable=False,
                                                   searchable=False, className="unit")),
                field("Reference (MeV·mb)", num("e722-ref", value=95, debounce=False)),
            ], className="row wrap"),
            dcc.Textarea(id="e722-text", className="list", placeholder="1.0E-10   0.0\n…"),
            html.Button("Create E722 responses", id="e722-go", className="primary"),
        ], id="e722-box", className="fill", style=HIDE),
        html.Div(id="ed-message", className="hint"),
        unc,
        dcc.Store(id="mod-editing"),
        dcc.Store(id="mod-pick"),                      # the picked library item's name
        dcc.Store(id="mod-draft"),
        dcc.Store(id="mod-lib", data=0),               # bumped when a library changes
        dcc.Store(id="mod-saved"),
    ], id=f"panel-{TAB}", className="panel")


def _formula(item: dict) -> str:
    particle = item.get("particle", "n")
    syms = []
    for r in item.get("reactions", []):
        x = RX.lookup(particle, r)
        syms.append(f"{x.symbol if x else 'R'}({r})")
    joined = (" + " if item.get("op") == "sum" else "·").join(syms)
    if item.get("op") == "sum" and len(syms) > 1:
        joined = f"({joined})"
    c = item.get("constant", {})
    lead = "N" if c.get("mode") == "density" else (f"{c.get('value', 1):g}" if c.get("value", 1) != 1 or not syms else "")
    return "·".join(p for p in (lead, joined) if p) or "1"


@callback(Output("unc-block", "style"), Output("unc-rows", "children"),
              Input("mod-kind", "value"), State("editor", "value"), State("panel-tabs", "data"),
              Input(VIEW, "data"), prevent_initial_call=True)
def unc_rows(kind, text, tab, _view):
    """Modifiers › Special (collision bins): per MODE particle, whether its secondaries start uncollided
    (MCNP's default) or carry their parent's collisions (UNC:p 0)."""
    if tab != "Modifiers" or kind != "special":
        return HIDE, no_update
    model = deck.parse(text or "")
    rows = []
    for p in model.get("mode") or ["n"]:
        state = collisions.unc_state(text or "", p)
        name = cards.PARTICLE_NAMES.get(p.upper(), p)
        opts = [{"label": "born uncollided", "value": "uncollided"},
                {"label": "carry the parent's collisions", "value": "collided"}]
        rows.append(html.Div([
            html.Span(f"{name}s ({p})", className="label"),
            dcc.RadioItems(id={"type": "unc", "p": p}, value=None if state == "mixed" else state,
                           options=opts, inline=True, className="segmented"),
            html.Span("per cell in the deck (edit it in the editor, or pick one here for "
                      "every cell)" if state == "mixed" else "", className="muted"),
        ], className="wwg-row"))
    return {"display": "block"}, rows


@callback(Output("card-edit", "data", allow_duplicate=True),
              Input({"type": "unc", "p": ALL}, "value"), State("editor", "value"),
              prevent_initial_call=True)
def unc_set(_values, text):
    """A particle's collision counting picked: UNC written."""
    if len(ctx.triggered) != 1 or not ctx.triggered_id:
        raise PreventUpdate                      # the rows were (re)drawn, not a user pick
    p = ctx.triggered_id["p"]
    want = ctx.triggered[0]["value"]
    if want is None or collisions.unc_state(text or "", p) == want:
        raise PreventUpdate
    new = collisions.set_unc(text or "", p, want == "collided")
    msg = (f"UNC:{p} 0: {p} secondaries carry their parent's collisions" if want == "collided"
           else f"UNC:{p} removed: {p} secondaries are born uncollided (MCNP's default)")
    return {"text": new, "message": msg}


@callback(Output("mod-kind", "options"), Output("mod-kind", "value"),
              Output("mod-kind-wrap", "style"), Output("mod-title", "children"),
              Output("e722-box", "style"),
              Input("panel-tabs", "data"), State("mod-kind", "value"), prevent_initial_call=True)
def modifiers_or_responses(tab, kind):
    """One library panel, two tabs: Responses shows the response library (and the E722
    import), Modifiers the binnings and multipliers."""
    if tab == "Responses":
        return MOD_KINDS[N_MOD:], "response", HIDE, "Response library", {"display": "block"}
    if tab != "Modifiers":
        raise PreventUpdate
    return MOD_KINDS[:N_MOD], (kind if kind in MODIFIER_KINDS else "binning"), \
        {"display": "flex"}, "Modifier library", HIDE


# --------------------------------------------------------------------------
# Inputs › modifier library (binning, multipliers, responses)
# --------------------------------------------------------------------------
def _draft_binning(axis, spacing, start, stop, count, listed, total) -> dict:
    if spacing == "list":
        bounds = library.parse_numbers(listed)
    else:
        bounds = library.generate_bounds(axis, spacing, float(start or 0), float(stop or 0),
                                         int(count or 0))
    library.validate_bounds(axis, bounds)
    return {"axis": axis, "bounds": bounds, "total": "total" in (total or []), "source": "GUI"}


def _draft_attenuator(rows, const) -> dict:
    return {"constant": float(const if const not in (None, "") else 1), "source": "GUI",
            "layers": [{"material": r.get("material"), "thickness": r.get("thickness"),
                        "density": r.get("density")} for r in rows or []]}


def _no_transmission(xs_key):
    return html.Div("Load an xsdir (Data tab) to see the stack's transmission."
                    if not xs_key else "No transmission: the loaded xsdir lacks tables for "
                    "some layer's material.", className="muted")


def _transmission(item, xs_key, revision):
    try:
        curves = attenuators.transmission(item, xs_key)
    except (OSError, ValueError, KeyError):
        curves = []
    if not curves:
        return no_update, HIDE
    return plots.transmission_figure(curves, revision=f"att:{revision}"), SHOW


def _draft_special(ons, params, ranges, fu) -> dict:
    """The configuration the Special editor shows (ticks in special.ORDER's order)."""
    kws = [k for k, on in zip(special.ORDER, ons or []) if on]
    p = dict(zip([k for k in special.ORDER if k != "INC"], params or []))
    item = {"keywords": [{"k": k, "params": (p.get(k) or "") if k != "INC" else ""}
                         for k in kws], "source": "GUI"}
    if "INC" in kws:
        item["ranges"] = collisions.parse(ranges)
    elif (fu or "").strip():
        item["fu"] = fu
    special.validate(item)
    return item


def _draft_bins(card, binning, rows) -> dict:
    return library.check_bin_multiplier({"card": card, "binning": binning,
                                         "values": [r.get("y") for r in rows or []]})


def _draft_multiplier(particle, const, value, units, reactions, op) -> dict:
    if const == "density" and not reactions:
        raise ValueError("atom density needs at least one reaction")
    return {"particle": particle, "reactions": [int(r) for r in (reactions or [])],
            "op": op, "source": "GUI",
            "constant": {"mode": const, "value": float(value if value not in (None, "") else 1),
                         "units": units or ""}}


@callback(
    Output("mod-editing", "data"), Output("mod-draft", "data"), Output("mod-lib", "data"),
    Output("mod-saved", "data"), Output("ed-message", "children"), Output("ed-name", "value"),
    Output("ed-r-units", "value"), Output("ed-r-particle", "value"),
    Input("mod-new", "n_clicks"), Input("mod-upload", "contents"), Input("ed-save", "n_clicks"),
    Input("ed-discard", "n_clicks"), Input("e722-go", "n_clicks"),
    State("mod-kind", "value"), State("mod-upload", "filename"), State("mod-editing", "data"),
    State("mod-draft", "data"), State("mod-lib", "data"), State("ed-name", "value"),
    State("ed-b-axis", "value"), State("ed-b-spacing", "value"), State("ed-b-start", "value"),
    State("ed-b-stop", "value"), State("ed-b-count", "value"), State("ed-b-list", "value"),
    State("ed-b-total", "value"),
    State("ed-m-particle", "value"), State("ed-m-const", "value"), State("ed-m-value", "value"),
    State("ed-m-units", "value"), State("ed-m-reactions", "value"), State("ed-m-op", "value"),
    State("ed-r-units", "value"), State("ed-r-particle", "value"),
    State("e722-text", "value"), State("e722-edition", "value"), State("e722-unit", "value"),
    State("e722-ref", "value"), State("ed-a-layers", "data"), State("ed-a-const", "value"),
    State({"type": "ed-s-on", "k": ALL}, "value"), State({"type": "ed-s-p", "k": ALL}, "value"),
    State("ed-s-ranges", "value"), State("ed-s-fu", "value"),
    State("ed-m-card", "value"), State("ed-m-binning", "value"), State("ed-m-values", "data"),
    prevent_initial_call=True,
)
def modifiers_io(_new, upload, _save, _discard, _e722, kind, filename, editing, draft, version,
                 name, b_axis, b_spacing, b_start, b_stop, b_count, b_list, b_total,
                 m_particle, m_const, m_value, m_units, m_reactions, m_op, r_units, r_particle,
                 e722_text, e722_edition, e722_unit, e722_ref, a_layers, a_const, s_on, s_p,
                 s_ranges, s_fu, m_card, m_binning, m_values):
    """New, upload, save, discard and E722 import of library items."""
    trig = ctx.triggered_id
    keep = no_update
    try:
        if trig == "mod-new":
            return kind, None, keep, keep, None, "", "", ""
        if trig == "mod-upload" and upload:
            r = library.parse_response(uploaded_text(upload), filename or "")
            return ("response", r, keep, keep, f"Loaded {len(r['energy'])} points from {filename}",
                    r["name"], r.get("units", ""), r.get("particle", ""))
        if trig == "ed-discard":
            return None, None, keep, keep, None, "", keep, keep
        if trig == "e722-go":
            made = library.astm_e722(e722_text, (e722_edition or "E722-19").strip(),
                                     float(e722_ref or library.E722_REFERENCE), e722_unit or "MeV")
            saved = [library.save_response(r) for r in made]
            return None, None, (version or 0) + 1, {"kind": "response", "name": saved[-1]}, \
                f"Saved {' and '.join(saved)} ({len(made[0]['energy'])} energies)", "", keep, keep
        if trig == "ed-save" and editing:
            item = {"name": name or ""}
            if editing == "binning":
                saved = library.save_binning({**item, **_draft_binning(
                    b_axis, b_spacing, b_start, b_stop, b_count, b_list, b_total)})
            elif editing == "multiplier" and (m_card or "FM") != "FM":
                saved = library.save_multiplier({**_draft_bins(m_card, m_binning, m_values),
                                                 **item})
            elif editing == "multiplier":
                saved = library.save_multiplier({**item, **_draft_multiplier(
                    m_particle, m_const, m_value, m_units, m_reactions, m_op)})
            elif editing == "attenuator":
                saved = library.save_attenuator({**item, **_draft_attenuator(a_layers, a_const)})
            elif editing == "special":
                saved = library.save_special({**item, **_draft_special(s_on, s_p, s_ranges,
                                                                       s_fu)})
            else:
                if not draft:
                    raise ValueError("upload a response file first")
                saved = library.save_response({**draft, **item, "label": name or "",
                                               "units": r_units or "", "particle": r_particle or ""})
            return None, None, (version or 0) + 1, {"kind": editing, "name": saved}, \
                f"Saved {saved} to the library", "", keep, keep
    except (ValueError, KeyError, TypeError) as err:
        return keep, keep, keep, keep, str(err), keep, keep, keep
    return (keep,) * 8


@callback(Output("ed-a-layers", "data"), Output("ed-a-layers", "dropdown"),
              Input("mod-editing", "data"), Input("ed-a-add", "n_clicks"),
              Input("ed-a-layers", "data_timestamp"),
              State("ed-a-layers", "data"), State("ed-a-layers", "data_previous"), prevent_initial_call=True)
def attenuator_layers(editing, _add, _ts, rows, previous):
    """The layers being edited: a new attenuator starts with one; a material picked fills
    its library density; px = −ρ·t follows."""
    trig = ctx.triggered_id
    rows = [dict(r) for r in rows or []]
    drop = no_update
    blank = {"material": None, "thickness": 1.0, "density": None, "px": None}
    if trig == "mod-editing":
        if editing != "attenuator":
            raise PreventUpdate
        rows = [dict(blank)]
        drop = {"material": {"clearable": False, "options": [
            {"label": f"{m['name']} · {m['density']:g} g/cm³" if m.get("density")
             else m["name"], "value": m["id"]} for m in matdb.materials()]}}
    elif trig == "ed-a-add":
        rows.append(dict(blank))
    elif trig == "ed-a-layers":
        prev = {i: r for i, r in enumerate(previous or [])}
        for i, r in enumerate(rows):
            if r.get("material") and r.get("material") != prev.get(i, {}).get("material"):
                m = matdb.get(r["material"])
                if m and m.get("density"):
                    r["density"] = m["density"]
    else:
        raise PreventUpdate
    for r in rows:
        try:
            r["px"] = float(f"{attenuators.px(r):.6g}")
        except (TypeError, ValueError, KeyError):
            r["px"] = None
    return rows, drop


@callback(Output("mod-list", "data"), Output("mod-list", "columns"),
              Output("mod-pick", "data"), Output("mod-list", "active_cell"),
              Output("mod-list", "style_data_conditional"), Output("mod-count", "children"),
              Output("mod-upload", "style"), Output("mod-lib-body", "style"),
              Output("mod-list", "style_cell_conditional"), Output("mod-list", "tooltip_data"),
              Input("mod-lib", "data"), Input("mod-kind", "value"),
              Input("mod-list", "active_cell"),
              State("mod-saved", "data"), State("mod-pick", "data"))
def modifier_list(_lib, kind, cell, saved, current):
    """The library of the picked kind."""
    its = library.items(kind)
    rows = [_mod_row(kind, n, it) for n, it in its.items()]
    tips = [_mod_tip(kind, it) for it in its.values()]
    widths = [{"if": {"column_id": c}, "width": w, "minWidth": w, "maxWidth": w,
               "whiteSpace": "normal"}
              for c, w in MOD_LIST_WIDTHS.get(kind, (("name", "55%"), ("a", "25%"),
                                                      ("b", "20%")))]
    trig = ctx.triggered_id
    if trig == "mod-list" and cell:
        pick = cell.get("row_id")
    elif trig == "mod-lib" and saved and saved.get("kind") == kind and saved["name"] in its:
        pick = saved["name"]
    elif trig == "mod-kind":
        pick = None
    else:
        pick = current if current in its else None
    style = TABLE_STYLE["style_data_conditional"] + MOD_LIST_STYLE
    if pick:
        style = style + [{"if": {"filter_query": "{id} = " + json.dumps(pick)},
                          "backgroundColor": "var(--active)", "fontWeight": 600}]
    n_saved = sum(r["saved"] == "yes" for r in rows)
    noun = {"special": "configurations"}.get(kind, f"{kind}s")
    count = f"{len(rows)} {noun}" + (f" · {n_saved} yours (italic)" if n_saved else "")
    return (rows, MOD_LIST_COLUMNS[kind], pick, (no_update if trig == "mod-list" else None),
            style, count, ({"display": "inline-block"} if kind == "response" else HIDE),
            {"display": "block"}, widths, tips)


@callback(Output("mod-split", "className"), Output("mod-def-wrap", "style"),
          Input("mod-kind", "value"), Input("mod-pick", "data"), prevent_initial_call=True)
def modifier_split(kind, pick):
    """Special and multipliers: one table, the whole width (a row holds the whole item), the
    picked item's notes under it; an EM / TM / CM pick adds its values per bin there."""
    if kind not in ("special", "multiplier"):
        return SPLIT, {}
    per_bin = kind == "multiplier" and (library.multipliers().get(pick) or {}).get("card")
    return SPLIT + " lib-stack", ({} if per_bin else HIDE)


def _units_statement(item: dict) -> list:
    u, factors = tallycheck.multiplier_units(item)
    out = [html.Div([html.Span("Multiplies a tally by  "), html.B(str(u))]),
           html.Div(" × ".join(factors) or "1", className="muted")]
    if item["constant"].get("mode") == "density":
        out.append(html.Div("On F4 (1/cm²) this gives " +
                            str(tallycheck.U(cm=-2) * u) + " per source particle. "
                            "C = −1 means atom density only on F4.", className="muted"))
    return out


def _interp_text(item: dict) -> str:
    ie, iv = (item.get("interp") or ["log", "log"])[:2]
    return f"{ie}–{iv} interpolation" + (" (MCNP default)" if (ie, iv) == ("log", "log") else "")


def _bin_card(item: dict) -> str:
    """'En 0.1 1 … 20 NT' as it will be written (long lists shortened)."""
    toks = library.bin_tokens(item)
    nums, flags = toks[:len(item["bounds"])], toks[len(item["bounds"]):]
    shown = nums if len(nums) <= 9 else nums[:4] + ["…"] + nums[-2:]
    return f"{library.AXES[item['axis']][0]}n " + " ".join(shown + flags)


def _draft_view(editing, draft, xs_key, b_axis, b_spacing, b_start, b_stop, b_count, b_list,
                b_total, m_particle, m_const, m_value, m_units, m_reactions, m_op, r_units,
                a_layers, a_const, s_on, s_p, s_ranges, s_fu, m_card, m_binning, m_values):
    """The draft being edited: (figure, its style, the preview under the editor, the
    definition table's columns and rows)."""
    fig, fig_style, preview = no_update, HIDE, None
    try:
        if editing == "binning":
            d = _draft_binning(b_axis, b_spacing, b_start, b_stop, b_count, b_list, b_total)
            unit = library.AXES[d["axis"]][1]
            fig, fig_style = plots.bins_figure(d["bounds"], d["axis"], unit), SHOW
            first = (f"first bin: below {d['bounds'][0]:g} {unit}" if d["axis"] != "cosine"
                     else "first bin: from −1")
            preview = [html.Div(f"{len(d['bounds'])} upper bounds{' (' + unit + ')' if unit else ''} · {first}"
                                f" · {'with' if d['total'] else 'no'} total bin"),
                       card_preview(_bin_card(d))]
        elif editing == "attenuator":
            d = _draft_attenuator(a_layers, a_const)
            attenuators.validate(d)
            fig, fig_style = _transmission(d, xs_key, "draft")
            preview = [html.Div(attenuators.summary(d)), card_preview(attenuators.card_preview(d))]
            if fig_style is HIDE:
                preview.insert(1, _no_transmission(xs_key))
        elif editing == "special":
            d = _draft_special(s_on, s_p, s_ranges, s_fu)
            preview = [html.Div(special.text(d))]
            geb = next((p for k, p in special.keywords(d) if k == "GEB"), None)
            if geb:
                from ..tallies.details import fwhm
                a, b, c = (float(x) for x in geb)
                preview.append(html.Div("GEB: FWHM " + ", ".join(
                    f"{fwhm(a, b, c, E) * 1000:.3g} keV at {E:g} MeV"
                    for E in (0.1, 0.662, 1.332)), className="muted"))
            if "INC" in [k for k, _ in special.keywords(d)]:
                preview.append(html.Div("Collision bins: " + " · ".join(
                    collisions.bins(d["ranges"])), className="muted"))
            preview.append(card_preview(special.card_preview(d)))
        elif editing == "multiplier" and (m_card or "FM") != "FM":
            d = _draft_bins(m_card, m_binning, m_values)
            preview = [html.Div(f"{d['card']}: {len(d['values'])} values on "
                                f"{d['binning']}"),
                       card_preview(f"{d['card']}n " + " ".join(f"{v:g}" for v in
                                                                d["values"]))]
        elif editing == "multiplier":
            d = _draft_multiplier(m_particle, m_const, m_value, m_units, m_reactions, m_op)
            preview = _units_statement(d) + [card_preview("FMn " + " ".join(tallycheck.fm_tokens(d, None)).replace(" 0 ", " m ", 1)
                                                   + ("   (m = material, chosen when applied)" if d["reactions"] else ""))]
        else:
            if draft:
                fig = plots.response_figure("draft", draft["energy"], draft["values"],
                                            r_units or "", color=plots.SERIES[1])
                fig_style = SHOW
                ru, ok = parse_units(r_units or "")
                preview = [html.Div(f"{len(draft['energy'])} points · units read as {ru}"
                                    + ("" if ok else " (not understood; kept as written)")),
                           html.Div("A fluence tally (1/cm²) with this response gives "
                                    f"{tallycheck.U(cm=-2) * ru} per source particle.",
                                    className="muted")]
            else:
                preview = html.Span("Upload a two-column file, DE/DF cards or JSON.", className="muted")
    except (ValueError, TypeError) as err:
        preview = html.Span(str(err), className="err")
        d = None
    if editing == "response":
        d = {"energy": draft["energy"], "values": draft["values"],
             "units": r_units or ""} if draft else None
    if editing == "attenuator":
        d = {"layers": [L for L in _draft_attenuator(a_layers, a_const)["layers"]
                        if L["material"]]}
    cols, rows = _mod_def(editing, d)            # the draft's definition, as it stands
    return fig, fig_style, preview, cols, rows


def _item_view(kind, name, xs_key):
    """The picked library item: (its notes, figure, figure style, definition table's
    columns and rows, card preview)."""
    detail, fig, fig_style = None, no_update, HIDE
    item = library.items(kind).get(name) if name else None
    def_cols, def_rows = _mod_def(kind, item)
    card = None
    if not item:
        detail = html.Span("Pick an item in the list.", className="muted")
    if item:
        if kind == "binning":
            unit = library.AXES[item["axis"]][1]
            b = item["bounds"]
            detail = [html.Div(f"{AXIS_GROUP[item['axis']]} · {len(b)} upper bounds · "
                               f"{'with' if item.get('total', True) else 'no'} total bin · {item['origin']}")]
            card = card_preview(_bin_card(item))
            fig, fig_style = plots.bins_figure(b, item["axis"], unit, revision=name), SHOW
        elif kind == "multiplier" and item.get("card"):
            detail = [html.Div(f"{item['card']} · a value per bin of {item['binning']} · "
                               f"{item['origin']}"),
                      html.Div("The tally needs that binning (or one with "
                               f"{len(item['values'])} bins).", className="muted")]
            card = card_preview(f"{item['card']}n " + " ".join(f"{v:g}" for v in
                                                              item["values"]))
        elif kind == "multiplier":
            detail = [html.Div(f"{_formula(item)} · {item['particle']} reactions · {item['origin']}")]
            try:
                detail += _units_statement(item)
            except ValueError as err:
                detail.append(html.Div(str(err), className="err"))
            card = card_preview("FMn " + " ".join(tallycheck.fm_tokens(item, None)).replace(" 0 ", " m ", 1))
        elif kind == "special":
            try:
                fm = "FMESH: INC " + " ".join(special.for_fmesh(item))
            except ValueError:
                fm = "not for an FMESH (it takes collision counts only)"
            detail = [html.Div(f"{special.text(item)} · {item['origin']}"),
                      html.Div("F tallies: FT" + (" + FU" if special.fu_tokens(item) else "")
                               + f" · {fm}", className="muted")]
            card = card_preview(special.card_preview(item))
        elif kind == "attenuator":
            detail = [html.Div(f"{len(item.get('layers', []))} layer"
                               f"{'s' if len(item.get('layers', [])) != 1 else ''} · "
                               f"{attenuators.areal_density(item):.4g} g/cm² · {item['origin']}")]
            card = card_preview(attenuators.card_preview(item))
            fig, fig_style = _transmission(item, xs_key, name)
            if fig_style is HIDE:
                card = [_no_transmission(xs_key), card]
        else:
            ru, _ = parse_units(item.get("units", ""))
            detail = [html.Div(f"{len(item['energy'])} points · {item.get('units') or 'no units'} · "
                               f"{item.get('particle') or 'any particle'} · {item['origin']}"),
                      html.Div(f"On a fluence tally (1/cm²): {tallycheck.U(cm=-2) * ru} per source particle · "
                               f"{_interp_text(item)} · end values held outside "
                               f"{min(item['energy']):g}–{max(item['energy']):g} MeV", className="muted")]
            fig = plots.response_figure(name, item["energy"], item["values"], item.get("units", ""),
                                        revision=name)
            fig_style = SHOW
    return detail, fig, fig_style, def_cols, def_rows, card


@callback(
    Output("mod-detail", "children"), Output("mod-plot", "figure"), Output("mod-plot", "style"),
    Output("ed-block", "style"), Output("ed-title", "children"),
    Output("ed-binning", "style"), Output("ed-multiplier", "style"), Output("ed-response", "style"),
    Output("ed-attenuator", "style"), Output("ed-special", "style"),
    Output("ed-preview", "children"), Output("ed-m-reactions", "options"),
    Output("ed-b-list", "style"), Output("ed-b-range", "style"), Output("ed-m-value-row", "style"),
    Output("mod-def", "columns"), Output("mod-def", "data"), Output("mod-card", "children"),
    Input("mod-pick", "data"), Input("mod-kind", "value"), Input("mod-editing", "data"),
    Input("mod-draft", "data"),
    Input("ed-b-axis", "value"), Input("ed-b-spacing", "value"), Input("ed-b-start", "value"),
    Input("ed-b-stop", "value"), Input("ed-b-count", "value"), Input("ed-b-list", "value"),
    Input("ed-b-total", "value"),
    Input("ed-m-particle", "value"), Input("ed-m-const", "value"), Input("ed-m-value", "value"),
    Input("ed-m-units", "value"), Input("ed-m-reactions", "value"), Input("ed-m-op", "value"),
    Input("ed-r-units", "value"), Input("ed-r-particle", "value"),
    Input("ed-a-layers", "data"), Input("ed-a-const", "value"),
    Input({"type": "ed-s-on", "k": ALL}, "value"), Input({"type": "ed-s-p", "k": ALL}, "value"),
    Input("ed-s-ranges", "value"), Input("ed-s-fu", "value"),
    Input("ed-m-card", "value"), Input("ed-m-binning", "value"), Input("ed-m-values", "data"),
    State("xsdir-key", "data"),
)
def modifier_view(name, kind, editing, draft, b_axis, b_spacing, b_start, b_stop, b_count,
                  b_list, b_total, m_particle, m_const, m_value, m_units, m_reactions, m_op,
                  r_units, r_particle, a_layers, a_const, s_on, s_p, s_ranges, s_fu,
                  m_card, m_binning, m_values, xs_key):
    """The picked item (or the draft being edited): its plot, its card and the editor's fields."""
    fields = (
        [{"label": x.label, "value": x.r} for x in RX.catalog(m_particle or "n")],
        {"display": "block"} if b_spacing == "list" else HIDE,           # list of bounds
        HIDE if b_spacing == "list" else {"display": "flex"},              # or a range
        {"display": "flex"} if m_const == "value" else HIDE)                # a constant's value
    # the editor only with its own kind's library: an attenuator being made isn't shown in
    # Responses or under Binnings (it comes back with its kind, draft and all)
    if editing and editing == kind:
        fig, fig_style, preview, cols, rows = _draft_view(
            editing, draft, xs_key, b_axis, b_spacing, b_start, b_stop, b_count, b_list,
            b_total, m_particle, m_const, m_value, m_units, m_reactions, m_op, r_units,
            a_layers, a_const, s_on, s_p, s_ranges, s_fu, m_card, m_binning, m_values)
        editors = [{"display": "block"} if k == editing else HIDE for k in EDITORS]
        return (None, fig, fig_style, {"display": "block"}, EDITORS[editing], *editors,
                preview, *fields, cols, rows, None)
    detail, fig, fig_style, cols, rows, card = _item_view(kind, name, xs_key)
    return (detail, fig, fig_style, HIDE, None, *[HIDE] * len(EDITORS), None, *fields,
            cols, rows, card)


@callback(Output("ed-m-fm", "style"), Output("ed-m-bins", "style"),
          Output("ed-m-binning", "options"), Output("ed-m-binning", "value"),
          Input("ed-m-card", "value"), Input("mod-lib", "data"), State("ed-m-binning", "value"))
def multiplier_card(card, _lib, current):
    """Multipliers › New: FM's reaction fields, or a binning of the card's axis."""
    if (card or "FM") == "FM":
        return {"display": "block"}, HIDE, [], None
    axis = library.BIN_CARDS[card]
    opts = [{"label": f"{n} ({len(b['bounds'])} bins)", "value": n}
            for n, b in library.binnings().items() if b["axis"] == axis]
    keep = current if current in {o["value"] for o in opts} else (opts[0]["value"] if opts
                                                                   else None)
    return HIDE, {"display": "block"}, opts, keep


@callback(Output("ed-m-values", "data"), Output("ed-m-values", "columns"),
          Input("ed-m-binning", "value"), Input("ed-m-card", "value"),
          State("ed-m-values", "data"))
def multiplier_values(binning, card, rows):
    """A row per bin of the picked binning; values kept while the bins count stays."""
    b = library.binnings().get(binning or "")
    cols = [dict(c) for c in MOD_DEF_COLUMNS["binmult"]]
    cols[2]["editable"] = True
    if not b or (card or "FM") == "FM":
        return [], cols
    unit = library.AXES[b["axis"]][1]
    cols[1]["name"] = f"Upper bound{' (' + unit + ')' if unit else ''}"
    old = [r.get("y") for r in rows or []]
    keep = old if len(old) == len(b["bounds"]) else [1.0] * len(b["bounds"])
    return [{"i": i, "x": float(f"{x:.6g}"), "y": v}
            for i, (x, v) in enumerate(zip(b["bounds"], keep), 1)], cols
