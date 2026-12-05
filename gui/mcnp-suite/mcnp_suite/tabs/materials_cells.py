"""Materials tab › Cell assignments: which material each cell (and each UM pseudo-cell)
holds, and setting it for many cells at once.

Filter the cells in the table's own filter row (``filters``: any of the materials,
universes or kinds typed, every surface typed), tick rows or "Select all shown", and
"Assign" the material picked in "Materials in the deck" at the density given (or "Make
void"). Every change goes to the deck through
``card-edit`` (``deck.set_cell_material`` on each cell card), so the editor stays the
only place the deck lives.
"""
from __future__ import annotations

import re
from collections import Counter

from dash import Input, Output, State, callback, clientside_callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import deck
from ..ui import drawn, widgets
from ..ui.widgets import HIDE, SHOW, table
from .parameterization import deck_model

VIEW = "view-Materials"            # the Materials tab's view (app.py)

COLUMNS = [{"name": "Cell", "id": "cell", "type": "numeric"},
           {"name": "Kind", "id": "kind"},
           {"name": "Material", "id": "material"},
           {"name": "Density", "id": "density"},
           {"name": "Universe", "id": "universe", "type": "numeric"},
           {"name": "Surfaces", "id": "surfaces"},
           {"name": "Comment", "id": "comment", "editable": True}]
VOID = "void"


# ============================================================================ the cells
def _cell_cards(text: str):
    b = deck.syntax.blocks(text or "")
    return deck.syntax.cards(b.lines, *b.cells)


def embedded_universes(text: str) -> set:
    """Universes that hold an unstructured mesh (EMBEDn cards)."""
    return {int(m.group(1)) for m in re.finditer(r"(?im)^ {0,4}embed(\d+)\b", text or "")}


def cell_rows(text: str) -> list:
    """One row per cell card: material, density, universe, the surfaces its geometry uses
    and what kind of cell it is (cell / UM pseudo-cell / fill / LIKE)."""
    if not (text or "").strip():
        return []
    try:
        from mcnpviz import csg

        from ..geometry import csg_model
        model = csg_model(text)
    except Exception:                                        # noqa: BLE001 - mid-edit
        model = None
    parsed = deck.parse(text)
    mats = {m["id"]: m for m in parsed["materials"]}
    cells = {c["id"]: c for c in parsed["cells"]}
    comments = {}
    likes = set()
    for c in _cell_cards(text):
        try:
            cid = int(c.name)
        except ValueError:
            continue
        comments[cid] = c.comment or ""
        if c.tokens and c.tokens[0].upper() == "LIKE":
            likes.add(cid)
    um = embedded_universes(text)
    copies = {int(m.group(1)) for m in re.finditer(
        r"(?im)^c ---- .*universe (\d+) is a copy of universe \d+", text or "")}
    rows = []
    for cid, c in cells.items():
        mc = model.cells.get(cid) if model is not None else None
        surfs, u, fill = set(), 0, False
        if mc is not None:
            if mc.ast is not None:
                cs: set = set()
                csg.ast_refs(mc.ast, surfs, cs)
                surfs.discard(0)                    # a UM pseudo-cell's "0" geometry
            u = int(mc.universe or 0)
            fill = mc.is_filled
        kind = ("fill" if fill else "UM pseudo-cell" if (u in um and not surfs)
                else "LIKE" if cid in likes else "zone copy" if u in copies else "cell")
        m = mats.get(c["mat"])
        if c["mat"]:
            label = (m or {}).get("label") or ""
            material = f"M{c['mat']}" + (f" · {label}" if label else "")
        else:
            material = VOID
        rho = c["rho"]
        dens = "" if rho is None else (f"{-rho:g} g/cm³" if rho < 0 else f"{rho:g} at/b·cm")
        rows.append({"id": cid, "cell": cid, "kind": kind, "material": material,
                     "mat": c["mat"], "density": dens, "universe": u,
                     "surfaces": " ".join(str(s) for s in sorted(surfs)),
                     "comment": comments.get(cid, "")})
    return rows


def _numbers(s: str) -> list:
    return [int(abs(float(x))) for x in re.findall(r"[-+]?\d+", s or "")]


# one clause of the table's filter_query: {column} op value (Dash writes the value in
# quotes when it holds spaces; op carries an s / i prefix for the case)
_CLAUSE = re.compile(r'\{(\w+)\}\s+[si]?(contains|datestartswith|>=|<=|!=|=|>|<)\s+'
                     r'("(?:[^"\\]|\\.)*"|\S+)')


def filters(query: str) -> dict:
    """{column: (op, text)} of what is typed in the table's filter row."""
    out = {}
    for col, op, val in _CLAUSE.findall(query or ""):
        if val.startswith('"'):
            val = re.sub(r'\\(.)', r"\1", val[1:-1])
        out[col] = (op, val.strip())
    return out


def _in_numbers(x, op: str, text: str) -> bool:
    """A number against what is typed: "5", "1, 3", "10-20" (any of them), or "> 10"."""
    if op in (">", "<", ">=", "<=", "!="):
        try:
            v = float(text)
        except ValueError:
            return True
        return {">": x > v, "<": x < v, ">=": x >= v, "<=": x <= v, "!=": x != v}[op]
    for part in re.split(r"[,\s]+", text.strip()):
        m = re.fullmatch(r"(-?\d+)\s*-\s*(-?\d+)", part)
        if m and int(m.group(1)) <= x <= int(m.group(2)):
            return True
        if re.fullmatch(r"-?\d+", part) and x == int(part):
            return True
    return not text.strip()


def _word_test(rows: list, col: str, word: str):
    """Does a row's ``col`` match one typed word: a material by its number ("M1"), a
    value the column holds by itself ("cell" is not "UM pseudo-cell"), else a part of
    the value ("water")."""
    w = word.strip().lower()
    if col == "material" and re.fullmatch(r"m\d+", w):
        return lambda r: r["mat"] == int(w[1:])
    if w in {str(r.get(col) or "").lower() for r in rows}:
        return lambda r: str(r.get(col) or "").lower() == w
    return lambda r: w in str(r.get(col) or "").lower()


def filtered(rows: list, flt: dict, contains=()) -> list:
    """Rows that pass every column's filter (``filters``): Cell and Universe any of the
    numbers or ranges typed (or > n …); Surfaces every surface typed; the other columns
    any of the words typed (comma-separated, case ignored: "M1, void", "pseudo"); in the
    ``contains`` columns a word is found anywhere in the value (the decay catalog's Emits:
    "γ β⁻ n")."""
    tests = []
    for col, (op, text) in flt.items():
        if not text.strip():
            continue
        if col in ("cell", "universe"):
            tests.append(lambda r, c=col, o=op, t=text: _in_numbers(int(r[c] or 0), o, t))
        elif col == "surfaces":
            want = set(_numbers(text))
            tests.append(lambda r, w=want: w <= set(_numbers(r["surfaces"])))
        elif col in contains:
            words = [w.strip().lower() for w in text.split(",") if w.strip()]
            tests.append(lambda r, c=col, ws=words: any(w in str(r.get(c) or "").lower()
                                                        for w in ws))
        else:
            words = [_word_test(rows, col, w) for w in text.split(",") if w.strip()]
            tests.append(lambda r, ws=words: any(t(r) for t in ws))
    return [r for r in rows if all(t(r) for t in tests)]


def assign(text: str, cells, mat: int, rho) -> tuple:
    """(new text, message): every cell given gets material ``mat`` at ``rho`` (0: void).
    Filled cells are left alone (they hold a universe, not a material)."""
    rows = {r["id"]: r for r in cell_rows(text)}
    done, skipped, copies = [], [], []
    for cid in cells:
        r = rows.get(cid)
        if r is None or r["kind"] == "fill":
            skipped.append(cid)
            continue
        if r["kind"] == "zone copy":
            copies.append(cid)
            continue
        text = deck.set_cell_material(text, int(cid), int(mat), rho)
        done.append(cid)
    if done:                                # axial zones of what changed follow it
        from ..geometry import axial
        text = axial.follow(text)
    what = "void" if not mat else f"M{mat} at " + (f"{-rho:g} g/cm³" if rho < 0
                                                    else f"{rho:g} atoms/b·cm")
    msg = f"{len(done)} cell{'s' if len(done) != 1 else ''} → {what}"
    if skipped:
        msg += f" · {len(skipped)} filled cell{'s' if len(skipped) != 1 else ''} left alone"
    if copies:
        msg += (f" · {len(copies)} axial-zone cop{'ies' if len(copies) != 1 else 'y'} left "
                f"alone (give the base unit's cells the material: the zones follow)")
    return text, msg


def default_density(model: dict, mat_id) -> tuple:
    """(value, unit) to offer for a material: what most of its cells use, else the
    library material's density."""
    m = next((x for x in (model or {}).get("materials", []) if x["id"] == mat_id), None)
    if m is None:
        return None, "g"
    used = [u["rho"] for u in m.get("used_in", []) if u.get("rho") is not None]
    if used:
        rho = Counter(used).most_common(1)[0][0]
        return (abs(rho), "g" if rho < 0 else "a")
    if m.get("library"):
        from ..materials import matdb
        item = matdb.get(m["library"])
        if item and item.get("density"):
            return item["density"], "g"
    return None, "g"


# ============================================================================ layout
def section():
    """The Cells and materials section of the Materials tab."""
    return widgets.section(
        "Cell assignments",
        html.Div("Every cell card that holds a material (cells filled with a universe "
                 "or lattice are left out: what fills them has the materials). Filter in the "
                 "table's header row: pick materials, kinds or universes in their menus, or "
                 "type surfaces (\"5 12\": the cells using both) or cells (\"1-20\", "
                 "\"> 10\"). Tick rows (or Select all shown), then Assign the material picked "
                 "in Materials in the deck above. Edit a Comment in place: it is the cell "
                 "card's $ comment, and names the cell in the Tallies table and the tally "
                 "picker.", className="muted"),
        table("ca-table", COLUMNS, fit=True, compact=True, page_action="none", in_view=True,
              row_selectable="multi", selected_rows=[], selected_row_ids=[],
              sort_action="native", filter_action="custom", filter_query="",
              style_cell_conditional=[{"if": {"column_id": c}, "width": w} for c, w in
                                      (("cell", "9%"), ("kind", "14%"), ("material", "22%"),
                                       ("density", "14%"), ("universe", "9%"),
                                       ("surfaces", "14%"), ("comment", "18%"))]),
        html.Div(id="ca-count", className="muted fine"),
        html.Div([
            html.Button("Select all shown", id="ca-all"),
            html.Button("Clear", id="ca-none"),
            html.Button("View in Data ›", id="ca-to-data",
                        title="The ticked cells' nuclides, cross sections and nuclear data "
                              "in the Data tab"),
        ], className="row top-gap"),
        html.Div([
            html.Span("Density", className="muted"),
            dcc.Input(id="ca-rho", type="number", min=0, step="any", debounce=True,
                      className="num", placeholder="density"),
            dcc.RadioItems(id="ca-unit", value="g", inline=True, className="segmented",
                           options=[{"label": "g/cm³", "value": "g"},
                                    {"label": "atoms/b·cm", "value": "a"}]),
            html.Span(className="grow"),
            html.Button("Make void", id="ca-void", disabled=True),
            html.Button("Assign", id="ca-go", className="primary", disabled=True),
        ], className="row top-gap ca-assign"),
        html.Div(id="ca-msg", className="muted status-line"),
        dcc.Store(id="ca-rows"),
        dcc.Store(id="ca-table-ddf"),        # the filter row's menus (assets/tables.js)
        *[drawn.store(i) for i in ("ca-rows-drawn", "ca-show-drawn", "ca-banner-drawn",
                                   "ca-count-drawn")],
        id="ca-section")


def banner():
    """The material picked for assigning and the cells ticked, kept at the bottom of the
    pane however far it is scrolled; a click goes to Cell assignments."""
    return html.Div(id="ca-banner", className="ca-banner", style=HIDE, n_clicks=0,
                    title="Cell assignments: assign it")


@callback(Output("ca-banner", "children"), Output("ca-banner", "style"),
          Output("ca-banner-drawn", "data"),
          Input("mat-select", "data"), Input("ca-table", "selected_row_ids"),
          State("editor", "value"), State("study-preview", "value"), Input(VIEW, "data"),
          State("ca-banner-drawn", "data"),
          prevent_initial_call=True)
@drawn.view
def banner_text(mat_id, ids, text_, preview_, _view):
    """"M3 · fuel selected for assignment … to cells 1, 2, 5"."""
    from .materials import material_name
    model = deck_model(text_, preview_)
    m = next((x for x in (model or {}).get("materials", []) if x["id"] == mat_id), None)
    if m is None:
        return None, HIDE
    n = len(ids or [])
    to = (f"to cell{'s' if n != 1 else ''} {_cell_list(ids)}" if n else
          "tick the cells in Cell assignments")
    return [html.B(material_name(m)), html.Span(" selected for assignment · "),
            html.Span(to, className="ca-banner-cells")], SHOW


clientside_callback(
    """function(n) {
        if (n) { const s = document.getElementById("ca-section");
                 if (s) { s.scrollIntoView({behavior: "smooth", block: "start"}); } }
        return window.dash_clientside.no_update;
    }""",
    Output("ca-banner", "title"), Input("ca-banner", "n_clicks"), prevent_initial_call=True)


# ============================================================================ callbacks
@callback(Output("ca-rows", "data"), Output("ca-table-ddf", "data"),
          Output("ca-rows-drawn", "data"),
          State("editor", "value"), State("panel-tabs", "data"), Input(VIEW, "data"),
          State("ca-rows-drawn", "data"),
          prevent_initial_call=True)
@drawn.view
def rows(text, tab, _view):
    """The deck's cells (material, density, universe, surfaces), and the choices of the
    filter row's menus."""
    if tab != "Materials":                      # (worked out when the tab opens)
        raise PreventUpdate
    r = cell_rows(text or "")
    # every material of the deck (and void), used or not, so a filter stays valid while
    # assignments empty or fill it
    mats = [{"label": VOID, "value": VOID}] + [
        {"label": f"M{m['id']}" + (f" · {m['label']}" if m.get("label") else ""),
         "value": f"M{m['id']}"} for m in deck.parse(text or "")["materials"]]
    us = [{"label": f"{u}" + (" (the problem)" if not u else ""), "value": str(u)}
          for u in sorted({x["universe"] for x in r})]
    kinds = [{"label": k, "value": k} for k in ("cell", "UM pseudo-cell", "LIKE", "zone copy")
             if any(x["kind"] == k for x in r)]
    menus = {"material": {"multi": True, "options": mats},
             "universe": {"multi": True, "options": us},
             "kind": {"multi": True, "options": kinds}}
    return r, menus


@callback(Output("ca-table", "data"), Output("ca-show-drawn", "data"),
          Input("ca-rows", "data"),
          Input("ca-table", "filter_query"), State("ca-show-drawn", "data"),
          prevent_initial_call=True)
@drawn.view
def show(rows_, query):
    """The cells the filter row lets through (filled cells never: they hold no
    material)."""
    return filtered(_material_cells(rows_), filters(query))


def _material_cells(rows_) -> list:
    return [r for r in rows_ or [] if r["kind"] != "fill"]


@callback(Output("ca-table", "selected_rows"), Output("ca-table", "selected_row_ids"),
          Input("ca-all", "n_clicks"), Input("ca-none", "n_clicks"),
          Input("ca-table", "data"), State("ca-table", "selected_row_ids"),
          State("ca-table", "derived_virtual_indices"),
          prevent_initial_call=True)
def select(_a, _n, data, ids, _order):
    """Select all or none of the cells shown."""
    data = data or []
    if ctx.triggered_id == "ca-all":
        return list(range(len(data))), [r["id"] for r in data]
    if ctx.triggered_id == "ca-none":
        return [], []
    keep = set(ids or [])                  # the filter changed: keep what is still shown
    pos = [i for i, r in enumerate(data) if r["id"] in keep]
    return pos, [data[i]["id"] for i in pos]


def _cell_list(ids) -> str:
    ids = sorted(ids)
    return ", ".join(str(i) for i in ids[:12]) + (f" … ({len(ids)})" if len(ids) > 12 else "")


@callback(Output("ca-count", "children"), Output("ca-go", "disabled"),
          Output("ca-void", "disabled"),
          Output("ca-count-drawn", "data"),
          Input("ca-table", "selected_row_ids"), Input("ca-table", "data"),
          Input("mat-select", "data"), State("editor", "value"), State("study-preview", "value"),
          State("ca-rows", "data"), Input(VIEW, "data"),
          State("ca-count-drawn", "data"),
          prevent_initial_call=True)
@drawn.view
def status(ids, shown, mat_id, text_, preview_, rows_, _view):
    """What assigning the picked material to the selected cells would do."""
    from .materials import material_name
    model = deck_model(text_, preview_)
    n = len(ids or [])
    total = len(_material_cells(rows_))
    fills = len(rows_ or []) - total
    m = next((x for x in (model or {}).get("materials", []) if x["id"] == mat_id), None)
    what = material_name(m) if m else "— (pick a material in Materials in the deck)"
    count = (f"You have selected {'cells' if n != 1 else 'cell'} {_cell_list(ids)} to be "
             f"assigned {what}" if n else "Tick the cells to give a material")
    count += f" · {len(shown or [])} of {total} cells shown"
    if fills:
        count += f" · {fills} filled cell{'s' if fills != 1 else ''} not listed"
    return count, not (n and m), not n


@callback(Output("ca-rho", "value"), Output("ca-unit", "value"),
          Input("mat-select", "data"), State("editor", "value"), State("study-preview", "value"),
          prevent_initial_call=True)
def density(mat_id, text_, preview_):
    """The picked material's density, for the cells it goes into."""
    model = deck_model(text_, preview_)
    v, unit = default_density(model, mat_id)
    return v, unit


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("ca-msg", "children", allow_duplicate=True),
          Output("ca-rows", "data", allow_duplicate=True),
          Output("ca-show-drawn", "data", allow_duplicate=True),
          Input("ca-table", "data_timestamp"),
          State("ca-table", "data"), State("ca-table", "data_previous"),
          State("editor", "value"), prevent_initial_call=True)
def comment(_ts, data, previous, text):
    """A Comment edited in place: the cell card's $ comment (refused: the table drawn again
    as the deck has it)."""
    for row, old in zip(data or [], previous or []):
        if row.get("id") == old.get("id") and row.get("comment") != old.get("comment"):
            try:
                new = deck.set_card_comment(text or "", "cells", int(row["id"]),
                                            row.get("comment") or "")
            except ValueError as e:                 # (the table shows the deck again)
                return no_update, html.Span(f"✕ {e}", className="err"), cell_rows(text), []
            what = (row.get("comment") or "").strip()
            msg = (f"Cell {row['id']}: $ {what}" if what
                   else f"Cell {row['id']}: comment removed")
            return {"text": new, "message": msg}, msg, no_update, no_update
    raise PreventUpdate


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("ca-msg", "children"),
          Input("ca-go", "n_clicks"), Input("ca-void", "n_clicks"),
          State("ca-table", "selected_row_ids"), State("mat-select", "data"),
          State("ca-rho", "value"), State("ca-unit", "value"), State("editor", "value"),
          prevent_initial_call=True)
def write(_go, _void, ids, mat_id, rho, unit, text):
    """Give the selected cells the material (or make them void)."""
    if not ids:
        raise PreventUpdate
    if ctx.triggered_id == "ca-void":
        mat, r = 0, None
    else:
        if mat_id is None:
            return no_update, html.Span("✕ Pick a material in Materials in the deck",
                                        className="err")
        if rho in (None, "") or float(rho) <= 0:
            return no_update, html.Span("✕ Give the density", className="err")
        mat, r = int(mat_id), (-float(rho) if unit == "g" else float(rho))
    try:
        new, msg = assign(text or "", ids, mat, r)
    except ValueError as e:
        return no_update, html.Span(f"✕ {e}", className="err")
    return {"text": new, "message": msg}, msg
