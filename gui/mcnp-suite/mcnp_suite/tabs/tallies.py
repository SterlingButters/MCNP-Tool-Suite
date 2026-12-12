"""The Tallies tab: a table of the deck's tallies (kept-out ones too: the tally, its cells
or surfaces, names, units, ×E and an FMESH's TR), and new tallies and FMESH. What modifies
a tally is picked in the tables under the tallies (``tally_assign``: binning,
multipliers, attenuators, special treatments, other cards, responses)."""
from __future__ import annotations

from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..ui import help as H
from .. import deck, library
from ..nucdata import xsdir, xsview
from ..tallies import edit as tally_edit
from ..tallies import chains
from ..tallies import details as tdetails
from ..tallies import definitions, tallycheck, tallyrows
from ..ui import drawn, widgets
from ..ui.widgets import GLYPH, HIDE, MISSING, WARN, card_preview, section, table
from . import tally_assign
from .parameterization import deck_model

TAB = "Tallies"
VIEW = f"view-{TAB}"                # (app.py: set while the tab is open)
TALLY_PARTICLES = ["n", "p", "e", "h", "d", "t", "s", "a", "|", "/", "*"]
# Grouped header: the modifiers by what they do (merged into one band per group)
TABLE_COLUMNS = [
    {"name": "Tally", "id": "tally"},
    {"name": "Cells / surfaces", "id": "on", "editable": True},
    {"name": "Names", "id": "names"},
    {"name": "Units", "id": "units"},
    {"name": "×E", "id": "star", "presentation": "dropdown", "editable": True},
    {"name": "TR", "id": "tr", "presentation": "dropdown", "editable": True}]
OWN = ["star", "tr"]                # the dropdown columns of this table

# the first two cells of every row (the tick, the tally) stay at the left edge
SELECT_W = 68                 # style.css: the "In deck" column
STICKY_CSS = [
    {"selector": "tr > *:first-child",
     "rule": "position: sticky !important; left: 0; z-index: 10"},
    {"selector": "tr > *:nth-child(2)",
     "rule": f"position: sticky !important; left: {SELECT_W}px; z-index: 10; "
             "box-shadow: 1px 0 0 var(--divider)"},
    # opaque (cells are transparent inline), in the panel's colour
    {"selector": "td.dash-cell:nth-child(2)", "rule": "background-color: var(--bg) !important"},
    {"selector": "td.dash-select-cell", "rule": "background-color: var(--bg) !important"},
    # (above the dropdown cells' values, which react-select positions)
    {"selector": "th:nth-child(-n+2)", "rule": "z-index: 12 !important"},
]

def _xyz_input(id, value, placeholder):
    n = len(placeholder.split())
    return dcc.Input(id=id, value=value, placeholder=placeholder, debounce=True,
                     className="mono xyz", autoComplete="off", spellCheck=False,
                     pattern=widgets.nums_pattern(n))


RS_LEVELS = 4                 # levels of a repeated-structure chain the builder offers


def _chain_builder():
    """New tally › inside repeated structures: the cells tallied, then the cells holding
    them level by level (lattice elements in brackets), as one F-card bin."""
    rows = []
    for k in range(RS_LEVELS):
        rows.append(html.Div([
            html.Span("Tally in" if k == 0 else "< inside", className="rs-what"),
            dcc.Dropdown(id=f"rs-{k}", multi=True, options=[], value=[],
                         placeholder="cells in a universe" if k == 0 else "cells holding them",
                         className="grow", maxHeight=300),
            dcc.Input(id=f"rs-el-{k}", value="", debounce=True, placeholder="elements: i j k",
                      className="mono rs-el", autoComplete="off", spellCheck=False,
                      style=HIDE),
            dcc.Checklist(id=f"rs-u-{k}", options=[{"label": "one bin", "value": "u"}],
                          value=[], className="rs-union"),
        ], id=f"rs-row-{k}", className="row rs-row", style=None if k == 0 else HIDE))
    return html.Div([
        html.Div("The cells to tally (they sit in a universe), then the cell or lattice "
                 "holding them, and so on out: a score counts only on that path. Several "
                 "cells in a level make a bin each (\"one bin\": their union); a lattice's "
                 "elements narrow it to those elements.", className="hint"),
        *rows,
        html.Div([html.Span("Bin", className="muted"),
                  html.Code(id="rs-preview", className="rs-preview"),
                  html.Span(id="rs-count", className="muted")], className="row wrap"),
        dcc.Store(id="rs-chain", data=""),
    ], id="rs-builder", className="rs-builder", style=HIDE)


def panel():
    """The Tallies tab."""
    kinds = []
    for k, v in deck.TALLY_KINDS.items():
        _, u, word = tallycheck.base_units(k, "")
        kinds.append({"label": f"F{k} · {v[0]} · {tallycheck.show(u, word)}", "value": k})
    kinds.append({"label": "FMESH · mesh tally (track-length fluence) · 1/cm²", "value": "mesh"})
    mesh_fields = html.Div([
        html.Div([
            html.Span("Mesh", className="label"),
            dcc.RadioItems(id="mesh-geom", value="xyz", inline=True, className="segmented",
                           options=[{"label": "rectangular", "value": "xyz"},
                                    {"label": "cylindrical", "value": "cyl"}]),
        ], className="row"),
        html.Div([
            html.Label([html.Span("Lower corner (x y z)", className="field-label"),
                        _xyz_input("mesh-lo", "-10 -10 -10", "x y z")], className="field"),
            html.Label([html.Span("Upper corner (x y z)", className="field-label"),
                        _xyz_input("mesh-hi", "10 10 10", "x y z")], className="field"),
        ], id="mesh-xyz", className="row wrap"),
        html.Div([
            html.Label([html.Span("Bottom centre (x y z)", className="field-label"),
                        _xyz_input("mesh-origin", "0 0 -10", "x y z")], className="field"),
            html.Label([html.Span("Axis (u v w)", className="field-label"),
                        _xyz_input("mesh-axis", "0 0 1", "u v w")], className="field"),
            html.Label([html.Span("Radius, height", className="field-label"),
                        _xyz_input("mesh-rh", "10 20", "R H")], className="field"),
        ], id="mesh-cyl", className="row wrap", style=HIDE),
        html.Label([html.Span("Intervals", className="field-label"),
                    _xyz_input("mesh-ints", "10 10 10", "i j k")], className="field",
                   id="mesh-ints-field"),
        html.Div("Energy and time bins are picked in Binning below like any tally's "
                 "(written as EMESH / TMESH on the FMESH card).", className="hint"),
    ], id="mesh-fields", style=HIDE)
    return html.Div([
        section("New tally", html.Div([
            dcc.Dropdown(id="tally-type", options=kinds, value=4, clearable=False,
                         className="grow", maxHeight=400),
            dcc.Dropdown(id="tally-particle", value="p", clearable=False,
                         options=[{"label": p, "value": p} for p in TALLY_PARTICLES],
                         className="narrow"),
            dcc.Dropdown(id="tally-on", multi=True, options=[], value=[], placeholder="cells",
                         className="grow tally-on", maxHeight=400, optionHeight=30),
            dcc.Input(id="tally-at", placeholder="x y z R0", className="grow mono",
                      style=HIDE, pattern=widgets.nums_pattern(4)),
            html.Button("Add tally", id="add-tally", className="primary"),
        ], className="row"),
            html.Div([html.Span("On", className="muted"),
                      dcc.RadioItems(id="rs-mode", value="plain", inline=True,
                                     className="segmented",
                                     options=[{"label": "cells / surfaces", "value": "plain"},
                                              {"label": "inside repeated structures",
                                               "value": "chain"}])],
                     id="rs-mode-row", className="row tight top-gap"),
            html.Div(id="tally-on-note", className="muted status-line"), _chain_builder(),
            mesh_fields,
            # what the picked kind scores and estimates (manual Table 2.2)
            html.Div(_math(4), id="tally-math", className="tally-math")),
        section("Tallies", html.Div([
            html.Div(["Tick ", html.B("In deck"), " to put a tally in the deck; unticked tallies "
                      "stay here (as c ~ comment cards) for later. Edit Cells / surfaces in "
                      "place. What applies to each tally (binnings, multipliers, special "
                      "treatments, other cards, responses) is in the tables below: pick per "
                      "tally, or tick tallies and Apply. ⚠ / ✕ in Units: what the unit "
                      "checker warns about / refuses. Header row: filter (e.g. F4, contains "
                      "MeV); click a column name to sort."], className="hint top"),
            table(
            "tally-table", row_selectable="multi", selected_rows=[], tooltip_data=[],
            tooltip_delay=300, tooltip_duration=None, editable=False, dropdown_data=[],
            filter_action="native", sort_action="native", sort_mode="multi",
            page_action="none", filter_options={"case": "insensitive"},
            columns=TABLE_COLUMNS,
            # the tick and the tally stay put (sticky) if the panel is narrow. Not Dash's
            # fixed_columns: its frozen half lies over the whole table and takes the clicks.
            css=STICKY_CSS,
            style_table={"minWidth": "100%", "overflowX": "auto"},
            style_cell_conditional=[
                {"if": {"column_id": c}, "minWidth": w, "width": w, "maxWidth": w}
                for c, w in (("tally", "84px"), ("on", "150px"), ("names", "150px"),
                             ("units", "130px"), ("star", "64px"), ("tr", "80px"))],
            style_data_conditional=[
                {"if": {"filter_query": '{units} contains "✕"', "column_id": "units"},
                 "color": MISSING},
                {"if": {"filter_query": '{units} contains "⚠"', "column_id": "units"},
                 "color": WARN},
                {"if": {"filter_query": '{on} contains "⚠"', "column_id": "on"},
                 "color": WARN},
                {"if": {"filter_query": '{in_deck} = "no"'}, "color": "var(--muted)",
                 "fontStyle": "italic"},
                {"if": {"column_id": "units"}, "fontWeight": 500}]),
            # the clicked tally's cards, as the deck has them
            html.Div(id="tally-cards")],
            className="tally-block"),
            aside=html.Span(id="selection-count", className="muted"),
            info=H.SECTIONS["tally-section"]),
        *tally_assign.on_tallies(),
        dcc.Store(id="tally-refresh", data=0), dcc.Store(id="tally-base"),
        drawn.store("tally-drawn"),
    ], id=f"panel-{TAB}", className="panel")


def _floats(text, n: int, what: str) -> list[float]:
    try:
        v = [float(x) for x in (text or "").replace(",", " ").split()]
    except ValueError:
        raise ValueError(f"{what}: give {n} numbers") from None
    if len(v) != n:
        raise ValueError(f"{what}: give {n} numbers")
    return v


def _mesh_spec(mesh: dict) -> dict:
    if (mesh.get("geom") or "xyz") == "xyz":
        return {"lo": _floats(mesh.get("lo"), 3, "lower corner"),
                "hi": _floats(mesh.get("hi"), 3, "upper corner"),
                "ints": _floats(mesh.get("ints"), 3, "intervals")}
    rh = _floats(mesh.get("rh"), 2, "radius, height")
    return {"origin": _floats(mesh.get("origin"), 3, "bottom centre"),
            "axis": _floats(mesh.get("axis"), 3, "axis"), "radius": [rh[0]],
            "height": [rh[1]], "ints": _floats(mesh.get("ints"), 3, "intervals")}


def _changed_on(rows, previous):
    """(row key, new text) when the user edited a Cells / surfaces cell."""
    for row, old in zip(rows or [], previous or []):
        if row.get("id") == old.get("id") and row.get("on") != old.get("on"):
            return row["id"], row.get("on") or ""
    return None


def _edit_entities(text, model, key, value):
    """A tally's cells / surfaces typed in the table."""
    tally = next((t for t in model["tallies"] if t["key"] == key), None)
    if tally is None:
        return {}
    if tally.get("mesh"):
        return {"message": "the mesh is set on the FMESH card: edit it in the editor"}
    n = abs(key)
    if not tally["in_deck"]:
        new = deck.stash_tallies(deck.set_tally_entities(deck.unstash_tallies(text, [n]), n, value), [n])
    else:
        new = deck.set_tally_entities(text, n, value)
    return {"text": new, "message": f"{tally['tally']} on {' '.join(value.split())}"}


def _in_deck_toggle(text, model, ticked):
    """Row checkboxes = In deck: ticked rows go into the deck, unticked ones out."""
    ticked = set(ticked or [])
    rows = model["tallies"]
    put_in = [t for t in rows if not t["in_deck"] and t["key"] in ticked]
    take_out = [t for t in rows if t["in_deck"] and t["key"] not in ticked]
    if not put_in and not take_out:
        return {}
    new = text
    if take_out:
        new = deck.stash_tallies(new, [t["id"] for t in take_out])
    if put_in:
        new = deck.unstash_tallies(new, [t["id"] for t in put_in])
    parts = ([f"kept out: {', '.join(t['tally'] for t in take_out)}"] if take_out else []) + \
            ([f"back in the deck: {', '.join(t['tally'] for t in put_in)}"] if put_in else [])
    return {"text": new, "message": " · ".join(parts)}


def _mt_checker(model, key):
    """FM reaction availability against the loaded xsdir, or None."""
    if not key:
        return None
    xs = xsview.effective(xsdir.load(key["path"]), model)       # xsdir + XS cards
    mats = {m["id"]: m for m in model.get("materials", [])}

    def check(m_id, mts):
        m = mats.get(m_id)
        return xsview.missing_reactions(m, model, xs, mts) if m else []
    return check


def _with_tr(model, text):
    """The parsed deck (shared: not changed) with each FMESH's TR and the deck's TR
    numbers, for the TR column."""
    model = model or {"tallies": [], "materials": [], "ok": False}
    from ..geometry import transforms
    try:
        trs = sorted(transforms.read(text or "")["trs"])
    except Exception:                                    # noqa: BLE001 - the deck mid-edit
        trs = []
    tallies = [dict(t, tr=tdetails.mesh_tr(text or "", t["id"]))
               if t.get("mesh") and t.get("id") is not None else t
               for t in model["tallies"]]
    return dict(model, tallies=tallies, trs=trs)


def _issue_md(issues) -> str:
    return "\n".join(f"- {GLYPH[l]} {msg}" for l, msg in issues)


@callback(
    Output("tally-table", "data"), Output("tally-table", "selected_rows"),
    Output("tally-table", "tooltip_data"), Output("tally-table", "dropdown_data"),
    Output("tally-cards", "children"),
    Output("tally-on", "options"), Output("tally-on", "value", allow_duplicate=True),
    Output("tally-on", "placeholder"), Output("tally-on", "style"),
    Output("tally-at", "style"), Output("mesh-fields", "style"),
    Output("tally-on-note", "children"), Output("tally-drawn", "data"),
    Input(VIEW, "data"), Input("mod-lib", "data"), Input("xsdir-key", "data"),
    Input("tally-refresh", "data"), Input("tally-table", "active_cell"),
    Input("tally-type", "value"), Input("grid-exact", "data"),
    State("editor", "value"), State("study-preview", "value"), State("tally-on", "value"),
    State("rs-mode", "value"), State("panel-tabs", "data"), State("tally-drawn", "data"),
    prevent_initial_call=True)
def draw(_view, _lib, key, _refresh, cell, ttype, _exact, text, preview, picked, rs_mode,
         active, last):
    """The tab's views: the tallies table, the clicked tally's cards and the new tally's
    cells or surfaces. A click redraws its own part; an edit all of it, sending only what
    changed (``drawn``)."""
    if drawn.closed("Tallies", active, VIEW):
        return (no_update,) * 13
    fired = set(ctx.triggered_prop_ids)
    if fired == {"grid-exact.data"}:             # an FMESH's exact share: its warning only
        return drawn.changed([*_table(deck_model(text, preview), text, key),
                              *[no_update] * 8], last)
    whole = bool(fired - {"tally-table.active_cell", "tally-type.value"})   # an edit
    model = deck_model(text, preview)
    out = [*(_table(model, text, key) if whole else [no_update] * 4),
           _cards(cell, text) if whole or "tally-table.active_cell" in fired else no_update,
           *(_entities(model, ttype, picked, rs_mode)
             if whole or "tally-type.value" in fired else [no_update] * 7)]
    return drawn.changed(out, last, force="tally-refresh.data" in fired)


def _table(model, text, key) -> list:
    """The table shows the deck: a row per tally (kept-out ones too); ticked = in the deck.
    Hover help only on Tally and Units (dropdown cells stay clear for their menus); an
    FMESH reaching beyond the geometry is marked ⚠ in On, with how much on hover."""
    model = _with_tr(model, text)
    out = tallyrows.memo(("tallies", tallyrows.model_key(model), drawn.digest(key),
                          library.generation()), lambda: _table_rows(model, key))
    return _mesh_warnings(out, text)


def _mesh_warnings(out, text) -> list:
    """The table with each FMESH that reaches beyond the geometry marked (geometry.grids;
    the memoized rows are left as they are)."""
    rows, ticked, tips, *rest = out
    if not any(str(r.get("tally", "")).upper().startswith("FMESH") for r in rows):
        return out
    from ..geometry import grids
    from .geometry_grids import watch
    warn = {g.name.upper(): g.warning for g in grids.from_deck(text or "")
            if g.kind == "fmesh" and g.warning}
    watch(text)                                  # (the exact shares, when worked out)
    if not warn:
        return out
    rows, tips = [dict(r) for r in rows], [dict(t) for t in tips]
    for r, t in zip(rows, tips):
        w = warn.get(str(r.get("tally", "")).upper())
        if w:
            r["on"] = f"⚠ {r.get('on', '')}"
            t["on"] = {"value": f"⚠ {w}", "type": "text"}
    return [rows, ticked, tips, *rest]


def _table_rows(model, key) -> list:
    check = _mt_checker(model, key)
    rows, tips, ticked = [], [], []
    for i, t in enumerate(model["tallies"]):
        res = tallycheck.evaluate(t, model, check)
        mark = {"error": "✕ ", "warn": "⚠ "}.get(res["level"], "")
        rows.append({"id": t["key"], "tally": t["tally"], "on": t["on"],
                     "names": deck.entity_names(model, t),
                     "in_deck": "yes" if t["in_deck"] else "no"}
                    | {c: v for c, v in tallyrows.cell_values(t).items() if c in OWN}
                    | {"units": mark + res["units"]})
        if t["in_deck"]:
            ticked.append(i)
        tip = f"**{t['tally'].replace('*', chr(92) + '*')}** · {t['kind']}\n\n{res['derivation'].replace('*', chr(92) + '*')}"
        if res["issues"]:
            tip += "\n\n" + _issue_md(res["issues"])
        where = ("the mesh: edit the FMESH card in the editor" if t.get("mesh")
                 else f"{t['kind']} on {t['on']}")
        state = "" if t["in_deck"] else " · kept out of the deck (c ~ comment cards)"
        tips.append({"units": {"value": tip, "type": "markdown"},
                     "tally": {"value": where + state, "type": "text"}})
    return [rows, ticked, tips, tallyrows.dropdowns(model["tallies"], model, check, OWN)]


def summary(model) -> str:
    """The status bar's count of the deck's tallies and materials (drawn at every edit,
    whichever tab is open: ``app.deck_changed``)."""
    if not model["ok"]:
        return "No data block yet"
    nt, nm = len(model["tallies"]), len(model["materials"])
    out = sum(1 for t in model["tallies"] if not t["in_deck"])
    return (f"{nt} tall{'y' if nt == 1 else 'ies'}" + (f" ({out} kept out)" if out else "")
            + f" · {nm} material{'' if nm == 1 else 's'}")


def _cards(cell, text):
    """The cards of the tally whose row was last clicked."""
    key = (cell or {}).get("row_id")
    if key is None:
        return html.Div("Click a tally's row to see its cards.", className="muted top-gap")
    lines = deck.tally_lines(text or "", int(key))
    if not lines:
        return None
    return card_preview(lines, title="Its cards" if int(key) > 0
                        else "Its cards, kept out of the deck")


@callback(Output("selection-count", "children"), Input("tally-table", "data"),
              Input("tally-table", "derived_virtual_data"))
def selection_count(rows, shown):
    """How many tallies are in the deck, and how many are shown."""
    rows, shown = rows or [], shown if shown is not None else (rows or [])
    n_in = sum(1 for r in rows if r.get("in_deck") == "yes")
    msg = f"{n_in} of {len(rows)} in the deck" if rows else ""
    if rows and len(shown) != len(rows):
        msg += f" · {len(shown)} shown"
    return msg


def _entities(model, ttype, picked, rs_mode) -> list:
    """The new tally's cells or surfaces: only those the deck defines, and of those only
    the ones in the geometry can be picked (the others are shown, greyed, with why)."""
    if ttype == "mesh":
        return [[], [], "", HIDE, HIDE, {"display": "block"}, ""]
    what = deck.TALLY_KINDS.get(int(ttype or 4), ("", "cells"))[1]
    if what not in ("cells", "surfaces"):                       # F5: a point and a radius
        return [[], [], "", HIDE, None, HIDE, "The detector's point x y z and its exclusion "
                                              "radius R0 (> 0 cm, < 0 mean free paths)."]
    opts = deck.tally_targets(model or {}, what)
    ok = {o["value"] for o in opts if not o["disabled"]}
    keep = [v for v in (picked or []) if v in ok]
    out = [{"label": o["label"], "value": o["value"], "disabled": o["disabled"],
            "search": o.get("search", o["label"])} for o in opts]
    n_off = len(opts) - len(ok)
    note = ("The deck has no " + what + " yet." if not opts else
            f"{len(ok)} {what} to pick from" + (
                f" · {n_off} greyed: " + ("a universe nothing fills" if what == "cells"
                                          else "on no cell, so nothing would cross them")
                if n_off else ""))
    return [out, keep, what, HIDE if rs_mode == "chain" else None, HIDE, HIDE, note]


def stray_modifiers(text, base) -> tuple:
    """(card edit, message, tally-base) after an edit: a tally renumbered in the editor
    (F4 -> F14) leaves its E4, FM4, DE4 … behind; they follow it, and the status bar says
    so; strays that can't be placed are named once. ``tally-base`` keeps the tally numbers
    of the last deck with no stray, written only when they change. (Called by
    ``app.deck_changed`` on every edit: most edits change nothing here.)"""
    text, base = text or "", base or {}
    if not deck.stray_modifiers(text):
        seq = deck.tally_sequence(text)
        if base.get("seq") == seq and not base.get("left"):
            return no_update, no_update, no_update
        return no_update, no_update, {"seq": seq, "left": []}
    new, moved, left = deck.reassign_strays(base.get("seq") or [], text)
    if moved:
        msg = (f"⚠ The tally was renumbered in the editor: {', '.join(moved)} followed it"
               + (f" · {', '.join(left)} still have no tally" if left else ""))
        return {"text": new, "message": msg}, no_update, no_update
    if left != base.get("left"):
        return (no_update, f"⚠ {', '.join(left)}: no tally of that number in the deck",
                {**base, "left": left})
    return no_update, no_update, no_update


@callback(Output("mesh-xyz", "style"), Output("mesh-cyl", "style"),
              Output("mesh-ints", "placeholder"), Input("mesh-geom", "value"))
def mesh_geom(geom):
    """The new FMESH's fields for its geometry (box or cylinder)."""
    if geom == "cyl":
        return HIDE, {"display": "flex"}, "r z θ"
    return {"display": "flex"}, HIDE, "i j k"


# --------------------------------------------------------------------------- edits
# (dispatch, the app's single writer, listens to these for this tab and calls ``edit``)
EDIT_INPUTS = dict(add_tally=Input("add-tally", "n_clicks"),
                   tally_pick=Input("tally-table", "data_timestamp"),
                   in_deck=Input("tally-table", "selected_row_ids"))
EDIT_STATE = dict(ttype=State("tally-type", "value"), particle=State("tally-particle", "value"),
                  on=State("tally-on", "value"), at=State("tally-at", "value"),
                  mesh=dict(geom=State("mesh-geom", "value"), lo=State("mesh-lo", "value"),
                            hi=State("mesh-hi", "value"), origin=State("mesh-origin", "value"),
                            axis=State("mesh-axis", "value"), rh=State("mesh-rh", "value"),
                            ints=State("mesh-ints", "value")),
                  rs_mode=State("rs-mode", "value"), rs_chain=State("rs-chain", "data"),
                  t_rows=State("tally-table", "data"), t_prev=State("tally-table", "data_previous"),
                  refresh=State("tally-refresh", "data"))


def edit(trig, prop, text, v):
    """The deck after this tab's edit ``trig`` (dispatch's outputs, by name), or None
    when the edit isn't this tab's."""
    if trig == "add-tally" and v["ttype"] == "mesh":
        mesh = v["mesh"]
        new, n = deck.add_fmesh(text, v["particle"], mesh.get("geom") or "xyz", _mesh_spec(mesh))
        return {"text": new, "message": f"Added FMESH{n}:{v['particle']}"}
    if trig == "add-tally":
        # cells / surfaces come from the picker (only what the deck's geometry has); a
        # point detector's point is typed
        what = v["at"] if int(v["ttype"]) == 5 else " ".join(v["on"] or [])
        if v.get("rs_mode") == "chain" and int(v["ttype"]) != 5:
            if not v.get("rs_chain"):
                raise ValueError("pick the cells to tally (and the cells holding them)")
            what = v["rs_chain"]
        new, n = deck.add_tally(text, int(v["ttype"]), v["particle"], what or "")
        return {"text": new, "message": f"Added F{n}:{v['particle']}", "tally_on": []}
    if trig != "tally-table":
        return None
    # when nothing is written the table is drawn again (a refused pick or tick snaps back);
    # a written edit redraws it with the deck
    snap = {"refresh": (v["refresh"] or 0) + 1}
    try:
        out = _table_edit(text, prop, v)
    except ValueError as err:
        return snap | {"message": str(err)}
    return out if "text" in out else snap | out


def _table_edit(text, prop, v):
    model = deck.parse(text)
    if prop.endswith("selected_row_ids"):
        return _in_deck_toggle(text, model, v["in_deck"])
    edited = _changed_on(v["t_rows"], v["t_prev"])
    if edited:
        return _edit_entities(text, model, *edited)
    row, col, value = tallyrows.changed_cell(v["t_rows"], v["t_prev"], OWN)
    model = _with_tr(model, text)
    tally = next((t for t in model["tallies"] if t["key"] == row), None)
    if tally is None:
        return {}
    action, material = tallyrows.action_for(tally, col, value, model)
    if action is None:
        return {}
    if action.startswith("tr:") or action == "remove:TR":      # an FMESH's TR=
        tr = int(action[3:]) if action.startswith("tr:") else None
        new = tdetails.set_mesh_tr(text, tally["id"], tr)
        return {"text": new, "message": f"FMESH{tally['number']}: " +
                (f"mesh moved by TR{tr}" if tr else "no TR")}
    new, msg = tally_edit.apply_action(text, model, [row], action, material)
    return {"text": new, "message": msg}


# --------------------------------------------------------------------------- chains
@callback(Output("rs-builder", "style"), Output("tally-on", "style", allow_duplicate=True),
          Output("rs-mode-row", "style"),
          Input("rs-mode", "value"), Input("tally-type", "value"), prevent_initial_call=True)
def chain_mode(mode, ttype):
    """Cells / surfaces picked plainly, or a chain through repeated structures (types 1, 2,
    4, 6, 7, 8)."""
    ok = ttype not in ("mesh", 5, "5")
    if not ok:
        return HIDE, no_update, HIDE
    chain = mode == "chain"
    return ({"display": "block"} if chain else HIDE), (HIDE if chain else None), None


@callback(*[Output(f"rs-{k}", "options") for k in range(RS_LEVELS)],
          *[Output(f"rs-row-{k}", "style") for k in range(RS_LEVELS)],
          *[Output(f"rs-el-{k}", "style") for k in range(RS_LEVELS)],
          Output("rs-chain", "data"), Output("rs-preview", "children"),
          Output("rs-count", "children"),
          *[Input(f"rs-{k}", "value") for k in range(RS_LEVELS)],
          *[Input(f"rs-u-{k}", "value") for k in range(RS_LEVELS)],
          *[Input(f"rs-el-{k}", "value") for k in range(RS_LEVELS)],
          Input("rs-mode", "value"), State("editor", "value"), prevent_initial_call=True)
def chain_levels(*args):
    """Each level offers the cells that hold the level before; the bin as written."""
    picks = args[:RS_LEVELS]
    unions = args[RS_LEVELS:2 * RS_LEVELS]
    elems = args[2 * RS_LEVELS:3 * RS_LEVELS]
    mode, text = args[3 * RS_LEVELS:]
    if mode != "chain":
        raise PreventUpdate
    st = chains.structure(text or "")
    inner = [c for c, x in sorted(st["cells"].items()) if x["u"] != 0]
    opts, rows, els, levels = [], [], [], []
    prev = None
    for k in range(RS_LEVELS):
        cand = inner if k == 0 else chains.parents(st, prev or [])
        shown = k == 0 or bool(prev and cand)
        opts.append([{"label": chains.label(st, c), "value": c} for c in cand])
        rows.append(None if shown else HIDE)
        chosen = [c for c in (picks[k] or []) if c in cand] if shown else []
        lat = any(st["cells"].get(c, {}).get("lat") for c in chosen) and k > 0
        els.append(None if lat else HIDE)
        if chosen:
            levels.append({"cells": chosen, "union": bool(unions[k]),
                           "elements": elems[k] if lat else ""})
        prev = chosen
        if not chosen:
            prev = None
    bad = next((chains.check_elements(lv["elements"]) for lv in levels
                if chains.check_elements(lv["elements"])), "")
    text_ = chains.chain(levels, st)
    if not levels:
        note = "Pick the cells to tally." if inner else "The deck has no universe yet (U=)."
    elif bad:
        note, text_ = f"✕ {bad}", ""
    else:
        n = chains.bins(levels)
        top = st["cells"].get(levels[-1]["cells"][0], {}).get("u", 0)
        note = f"{n} bin{'s' if n != 1 else ''}" + (
            "" if top == 0 else " · the last level isn't in the real world yet: add the "
                                "cell holding it")
    return (*opts, *rows, *els, text_, text_ or "—", note)


@callback(Output("tally-math", "children"), Input("tally-type", "value"),
          prevent_initial_call=True)
def tally_math(kind):
    """The picked tally kind's score and the quantity it estimates (Table 2.2)."""
    return _math(kind)


def _math(kind):
    # a new Markdown per kind (its own id): MathJax typesets a fresh one, it doesn't
    # mix the last kind's formulas into this one's
    return dcc.Markdown(definitions.definition(kind), mathjax=True,
                        id={"type": "tally-math-md", "kind": str(kind)})
