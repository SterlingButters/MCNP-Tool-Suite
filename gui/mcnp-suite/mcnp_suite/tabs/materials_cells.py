"""Materials tab › Cell assignments: which material each cell (and each UM pseudo-cell)
holds, and setting it for many cells at once.

Filter the cells (by the surfaces their geometry uses, their material, their universe),
tick rows or "Select all shown", and "Assign" the material picked in "Materials in the
deck" at the density given (or "Make void"). Every change goes to the deck through
``card-edit`` (``deck.set_cell_material`` on each cell card), so the editor stays the
only place the deck lives.
"""
from __future__ import annotations

import re
from collections import Counter

from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import deck
from ..ui import widgets
from ..ui.widgets import table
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


def filtered(rows: list, surfaces: str, materials, universes, kinds) -> list:
    """Rows that use every surface listed, and whose material / universe / kind is one of
    those picked (nothing picked: any)."""
    want = set(_numbers(surfaces))
    out = []
    for r in rows:
        if want and not want <= set(_numbers(r["surfaces"])):
            continue
        if materials and (VOID if not r["mat"] else f"M{r['mat']}") not in materials:
            continue
        if universes and r["universe"] not in universes:
            continue
        if kinds and r["kind"] not in kinds:
            continue
        out.append(r)
    return out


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
                 "or lattice are left out: what fills them has the materials). Filter, tick "
                 "rows (or Select all shown), then Assign the material picked in Materials "
                 "in the deck above. "
                 "Edit a Comment in place: it is the cell card's $ comment, and names the "
                 "cell in the Tallies table and the tally picker.",
                 className="muted"),
        html.Div([
            dcc.Input(id="ca-surf", className="mono", debounce=True, placeholder="uses surfaces, e.g. 5 12",
                      style={"width": "170px"}),
            dcc.Dropdown(id="ca-mat", multi=True, placeholder="any material", options=[],
                         className="ca-dd"),
            dcc.Dropdown(id="ca-u", multi=True, placeholder="any universe", options=[],
                         className="ca-dd"),
            dcc.Dropdown(id="ca-kind", multi=True, placeholder="any kind", className="ca-dd",
                         options=[{"label": k, "value": k} for k in
                                  ("cell", "UM pseudo-cell", "LIKE", "zone copy")]),
        ], className="row wrap ca-filters"),
        table("ca-table", COLUMNS, fit=True, compact=True, page_action="none",
              row_selectable="multi", selected_rows=[], selected_row_ids=[],
              sort_action="native",
              style_cell_conditional=[{"if": {"column_id": c}, "width": w} for c, w in
                                      (("cell", "9%"), ("kind", "14%"), ("material", "22%"),
                                       ("density", "14%"), ("universe", "9%"),
                                       ("surfaces", "14%"), ("comment", "18%"))]),
        html.Div([
            html.Button("Select all shown", id="ca-all"),
            html.Button("Clear", id="ca-none"),
            html.Span(id="ca-count", className="muted"),
        ], className="row top-gap"),
        html.Div([
            html.Span("Assign", className="muted"),
            html.B(id="ca-what", className="ca-what"),
            html.Span("at", className="muted"),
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
        id="ca-section")


# ============================================================================ callbacks
@callback(Output("ca-rows", "data"), Output("ca-mat", "options"),
          Output("ca-u", "options"),
          State("editor", "value"), State("panel-tabs", "data"), Input(VIEW, "data"),
          prevent_initial_call=True)
def rows(text, tab, _view):
    """The deck's cells (material, density, universe, surfaces) and the filters' choices."""
    if tab != "Materials":                      # (worked out when the tab opens)
        raise PreventUpdate
    r = cell_rows(text or "")
    # every material of the deck (and void), used or not, so a filter stays valid
    # while assignments empty or fill it
    mopts = [{"label": VOID, "value": VOID}] + [
        {"label": f"M{m['id']}" + (f" · {m['label']}" if m.get("label") else ""),
         "value": f"M{m['id']}"} for m in deck.parse(text or "")["materials"]]
    uopts = [{"label": f"universe {u}" if u else "the problem (0)", "value": u}
             for u in sorted({x["universe"] for x in r})]
    return r, mopts, uopts


@callback(Output("ca-table", "data"), Input("ca-rows", "data"),
          Input("ca-surf", "value"), Input("ca-mat", "value"), Input("ca-u", "value"),
          Input("ca-kind", "value"), prevent_initial_call=True)
def show(rows_, surf, mats, us, kinds):
    """The cells the filters let through (filled cells never: they hold no material)."""
    return filtered(_material_cells(rows_), surf, mats or [], us or [], kinds or [])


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


@callback(Output("ca-count", "children"), Output("ca-go", "disabled"),
          Output("ca-void", "disabled"), Output("ca-what", "children"),
          Input("ca-table", "selected_row_ids"), Input("ca-table", "data"),
          Input("mat-select", "data"), State("editor", "value"), State("study-preview", "value"),
          State("ca-rows", "data"), Input(VIEW, "data"),
          prevent_initial_call=True)
def status(ids, shown, mat_id, text_, preview_, rows_, _view):
    """What assigning the picked material to the selected cells would do."""
    model = deck_model(text_, preview_)
    n = len(ids or [])
    total = len(_material_cells(rows_))
    fills = len(rows_ or []) - total
    m = next((x for x in (model or {}).get("materials", []) if x["id"] == mat_id), None)
    what = (f"M{m['id']}" + (f" · {m['label']}" if m.get("label") else "")) if m else \
        "— pick a material in Materials in the deck"
    count = f"{n} selected · {len(shown or [])} of {total} shown"
    if fills:
        count += f" · {fills} filled cell{'s' if fills != 1 else ''} not listed"
    return count, not (n and m), not n, what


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
          Input("ca-table", "data_timestamp"),
          State("ca-table", "data"), State("ca-table", "data_previous"),
          State("editor", "value"), prevent_initial_call=True)
def comment(_ts, data, previous, text):
    """A Comment edited in place: the cell card's $ comment."""
    for row, old in zip(data or [], previous or []):
        if row.get("id") == old.get("id") and row.get("comment") != old.get("comment"):
            try:
                new = deck.set_card_comment(text or "", "cells", int(row["id"]),
                                            row.get("comment") or "")
            except ValueError as e:                 # (the table shows the deck again)
                return no_update, html.Span(f"✕ {e}", className="err"), cell_rows(text)
            what = (row.get("comment") or "").strip()
            msg = (f"Cell {row['id']}: $ {what}" if what
                   else f"Cell {row['id']}: comment removed")
            return {"text": new, "message": msg}, msg, no_update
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
