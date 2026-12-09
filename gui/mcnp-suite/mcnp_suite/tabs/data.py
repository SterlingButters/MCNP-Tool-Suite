"""The Data tab: nuclear data of nuclides, picked on the chart of nuclides or found in the
deck's cells. The tab's panel holds the chart and Constituents; the views take over the
plotter (as the Manual's PDF does), one at a time.

* Chart of nuclides: two modes. *New material*: a click adds the nuclide to the material
  being built (Constituents), which goes to the material library (Add to library).
  *Deck cells*: the cells picked in Constituents show their materials' nuclides (read-only,
  by cell), outlined on the chart.
* Constituents' row ticks pick the nuclides the views show (a nuclide added from the chart,
  or a cell's, comes ticked); ticked ones are filled on the chart.
* The plotter's views: Cross sections (``data_xs``), Decay, Reactions (Q values,
  thresholds, the table's σ, a Q calculator), Excited states, Isomer branching and Fission
  yields (``data_nuclide``).

The new-material mechanics were Materials › New material's; the cross-section explorer was
the Materials tab's (Cell assignments › View in Data › opens this tab on the ticked cells).
"""
from __future__ import annotations

from dash import Input, Output, Patch, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..materials import matdb, nuclide_chart
from ..source import decay
from ..ui import widgets
from ..ui.widgets import HIDE, SHOW, card_preview, field, num, table
from . import data_libraries, data_nuclide, data_xs
from .parameterization import deck_model

TAB = "Data"
VIEW = f"view-{TAB}"

MODES = [{"label": "New material", "value": "material"},
         {"label": "Deck cells", "value": "cells"}]
PARTS_COLUMNS = [{"name": "Nuclide", "id": "nuclide", "editable": True},
                 {"name": "Fraction", "id": "f", "type": "numeric", "editable": True}]
CELL_COLUMNS = [{"name": "Cell", "id": "cell"}, {"name": "Material", "id": "mat"},
                {"name": "Nuclide", "id": "nuclide"}, {"name": "Atom %", "id": "atom"},
                {"name": "On the card", "id": "zaid"}, {"name": "Half-life", "id": "hl"}]
BLANK = {"nuclide": "", "f": None, "hl": ""}


VIEWS = [{"label": "Cross sections", "value": "xs"}, {"label": "Decay", "value": "decay"},
         {"label": "Reactions", "value": "rx"}, {"label": "Excited states", "value": "levels"},
         {"label": "Isomer branching", "value": "branch"},
         {"label": "Fission yields", "value": "yields"}]


def panel():
    """The Data tab's panel: the chart of nuclides and Constituents."""
    return html.Div([
        widgets.section(
            "Chart of nuclides",
            html.Div([
                dcc.RadioItems(id="da-scheme", value="mode", inline=True, className="segmented",
                               options=[{"label": lab, "value": v}
                                        for v, lab in nuclide_chart.SCHEMES]),
                html.Span("Z =", className="muted"),
                num("da-z", None, "", "70px", min=0, max=nuclide_chart.ZMAX),
                html.Span("N =", className="muted"),
                num("da-n", None, "", "70px", min=0, max=nuclide_chart.NMAX),
            ], className="row wrap"),
            dcc.Graph(id="da-chart", config={"displaylogo": False, "scrollZoom": True},
                      figure=nuclide_chart.figure()),
            html.Div([
                dcc.RadioItems(id="da-mode", value="material", inline=True,
                               className="segmented", options=MODES),
                html.Span("a click adds the nuclide to the material (ticked)",
                          id="da-mode-hint", className="muted"),
            ], className="row wrap"),
            html.Div("Drag to pan, scroll to zoom (names appear when zoomed in). Outlined: "
                     "the constituents; filled: the ticked ones, which the plotter shows.",
                     className="hint"),
            dcc.Store(id="da-view"), dcc.Store(id="da-sel", data=[]),
            id="da-chart-section"),
        widgets.section(
            "Constituents",
            html.Div([
                html.Div([
                    field("Name", dcc.Input(id="da-name", debounce=True, className="grow",
                                            placeholder="e.g. slurry"),
                          style={"flex": "1 1 320px", "minWidth": 0}),
                    field("Fractions", dcc.RadioItems(
                        id="da-basis", value="a", inline=True, className="segmented",
                        options=[{"label": "atom", "value": "a"},
                                 {"label": "weight", "value": "w"}])),
                ], className="row wrap bottom"),
                html.Div("Click nuclides on the chart to add them, or type one in the "
                         "table's empty last row (isomers too: Tc-99m). Fractions are "
                         "normalized. No density: a cell's is set when the material is "
                         "assigned to it. Ticked rows are shown in the plotter.",
                         className="hint"),
                table("da-parts", PARTS_COLUMNS, fit=True, compact=True,
                      editable=True, row_deletable=True, page_action="none",
                      row_selectable="multi", selected_rows=[], data=[dict(BLANK)]),
                html.Div(html.Div("No nuclides yet: click some on the chart.",
                                  className="muted"), id="da-preview", className="top-gap"),
                html.Div(id="da-card"),
                html.Div("A material as it will be after decaying (daughters grown in) is "
                         "made in the Bateman tab.", className="hint"),
                html.Div([html.Button("Add to library", id="da-add", className="primary",
                                      disabled=True),
                          html.Span(id="da-msg", className="muted")],
                         className="row top-gap"),
            ], id="da-new-box"),
            html.Div([
                field("Cells", dcc.Dropdown(id="da-cells", multi=True, options=[], value=[],
                                            placeholder="the deck's cells with a material"),
                      style={"flex": "1 1 auto", "minWidth": 0}),
                html.Div(id="da-cells-note", className="muted"),
                table("da-cellparts", CELL_COLUMNS, fit=True, compact=True,
                      page_action="none", row_selectable="multi", selected_rows=[],
                      style_cell_conditional=[{"if": {"column_id": c}, "width": w} for c, w in (
                          ("cell", "10%"), ("mat", "24%"), ("nuclide", "16%"),
                          ("atom", "14%"), ("zaid", "18%"), ("hl", "18%"))],
                      style_data_conditional=[{"if": {"filter_query": "{first} = 1"},
                                               "borderTop": "2px solid var(--line)"}]),
            ], id="da-cells-box", style=HIDE),
            id="da-constituents"),
        data_libraries.section(),
    ], id=f"panel-{TAB}", className="panel", style=HIDE)


def stage():
    """The Data tab's views in the plotter (the whole left side while the tab is open): one
    at a time, picked in its bar."""
    return html.Div([
        html.Div([dcc.RadioItems(id="da-view-tab", value="xs", inline=True,
                                 className="segmented", options=VIEWS)],
                 className="row man-tools da-tools"),
        html.Div([data_xs.view(), *data_nuclide.views()], className="da-views"),
    ], id="stage-data", className="stage-view", style=HIDE)


# ============================================================================ helpers
def _parts(rows):
    out = []
    for r in rows or []:
        n = decay.nuclide((r.get("nuclide") or "").strip()) if r.get("nuclide") else None
        if not n:
            if (r.get("nuclide") or "").strip():
                raise ValueError(f"'{r['nuclide']}' isn't a nuclide (Co-60, Tc-99m)")
            continue
        f = r.get("f")
        if f in (None, ""):
            raise ValueError(f"give {n} a fraction")
        out.append((n, float(f)))
    return out


def _hl(n):
    if nuclide_chart.no_data(n):
        return "⚠ no decay data"
    return nuclide_chart.half_life_text(decay.half_life(n))


def tidy(rows) -> list:
    """The parts as typed: each named nuclide once (its half-life filled in), then one
    empty row to type the next into."""
    out, seen = [], set()
    for r in rows or []:
        nm = (r.get("nuclide") or "").strip()
        if not nm:
            continue
        n = decay.nuclide(nm) or nm
        if n in seen:
            continue
        seen.add(n)
        out.append({"nuclide": n, "f": r.get("f"),
                    "hl": _hl(n) if decay.nuclide(nm) else "✕ not a nuclide"})
    return out + [dict(BLANK)]


def material_nuclides(rows) -> list[str]:
    return [r["nuclide"] for r in rows or [] if decay.nuclide(r.get("nuclide") or "")]


def cell_options(model: dict) -> list:
    """The deck's cells with a material: 'cell 3 · M1 water · -1 g/cm³'."""
    out = []
    labels = {m["id"]: m.get("label") or "" for m in (model or {}).get("materials", [])}
    for c in (model or {}).get("cells", []):
        if not c.get("mat"):
            continue
        rho = c.get("rho")
        dens = "" if rho is None else (f" · {-rho:g} g/cm³" if rho < 0 else f" · {rho:g} /b·cm")
        lab = labels.get(c["mat"], "")
        out.append({"label": f"cell {c['id']} · M{c['mat']}" + (f" {lab}" if lab else "") + dens,
                    "value": c["id"]})
    return out


def cell_rows(model: dict, cells) -> list:
    """The picked cells' materials, nuclide by nuclide (natural elements as they are
    written), each cell's first row marked."""
    from ..nucdata.elements import natural, symbol
    mats = {m["id"]: m for m in (model or {}).get("materials", [])}
    by_id = {c["id"]: c for c in (model or {}).get("cells", [])}
    out = []
    for cid in cells or []:
        c = by_id.get(cid)
        if not c or not c.get("mat") or c["mat"] not in mats:
            continue
        m = mats[c["mat"]]
        comps = m.get("components", [])
        atoms = []
        for comp in comps:
            f = comp.get("fraction") or 0.0
            if f < 0:                                         # weight fraction
                ms = matdb.mass(comp["za"]) or (comp["za"] % 1000) or 1.0
                atoms.append(-f / ms)
            else:
                atoms.append(f)
        tot = sum(atoms) or 1.0
        for k, (comp, a) in enumerate(zip(comps, atoms)):
            Z, A = divmod(comp["za"], 1000)
            nm = decay.nuclide(comp["za"]) if A else None
            label = nm or (f"{symbol(Z)} (natural)" if Z in natural() else f"{symbol(Z)}")
            out.append({"cell": cid if k == 0 else "", "mat": f"M{c['mat']}"
                        + (f" {m.get('label')}" if m.get("label") and k == 0 else "")
                        if k == 0 else "", "nuclide": label, "atom": f"{100 * a / tot:.4g}",
                        "zaid": comp.get("zaid", ""), "hl": _hl(nm) if nm else "",
                        "first": 1 if k == 0 else 0, "_cell": cid,
                        "_nuclides": [nm] if nm else [
                            f"{symbol(Z)}-{A_}" for A_, _f in natural().get(Z, [])]})
    return out


def cell_nuclides(rows) -> list[str]:
    out = []
    for r in rows or []:
        for n in r.get("_nuclides", []):
            if n not in out:
                out.append(n)
    return out


# ============================================================================ callbacks
@callback(Output("da-new-box", "style"), Output("da-cells-box", "style"),
          Output("da-mode-hint", "children"), Input("da-mode", "value"),
          prevent_initial_call=True)
def mode_boxes(mode):
    """New material: the editable constituents; Deck cells: the picked cells'."""
    if mode == "cells":
        return HIDE, SHOW, "pick cells in Constituents: their nuclides are outlined"
    return SHOW, HIDE, "a click adds the nuclide to the material (ticked)"


@callback(Output("da-cells", "options"), Input(VIEW, "data"), State("editor", "value"),
          State("study-preview", "value"), prevent_initial_call=True)
def cells_options(_view, text, preview):
    """The deck's material cells to pick from."""
    return cell_options(deck_model(text, preview))


@callback(Output("da-cellparts", "data"), Output("da-cells-note", "children"),
          Input("da-cells", "value"), Input(VIEW, "data"), State("editor", "value"),
          State("study-preview", "value"), prevent_initial_call=True)
def cells_table(cells, _view, text, preview):
    """The picked cells' constituents."""
    rows = cell_rows(deck_model(text, preview), cells)
    if not cells:
        return [], "Pick cells: their materials' nuclides are listed and outlined."
    return rows, ""


@callback(Output("da-parts", "data"), Input("da-chart", "clickData"),
          Input("da-parts", "data_timestamp"), State("da-parts", "data"),
          State("da-mode", "value"), prevent_initial_call=True)
def parts(click, _ts, rows, mode):
    """The new material's parts: a nuclide clicked on the chart added (New material mode);
    a typed one checked; always one empty row last."""
    trig = ctx.triggered_id
    rows = [r for r in rows or [] if (r.get("nuclide") or "").strip()]
    if trig == "da-chart":
        if mode == "cells":
            raise PreventUpdate
        n = _clicked(click)
        if not n or any(r.get("nuclide") == n for r in rows):
            raise PreventUpdate
        rows.append({"nuclide": n, "f": 1 if not rows else None})
    new = tidy(rows)
    if trig == "da-parts" and new == rows + [dict(BLANK)] and \
            all(r.get("hl") == n.get("hl") for r, n in zip(rows, new)):
        raise PreventUpdate                   # (already tidy: no loop)
    return new


def _clicked(click):
    pt = ((click or {}).get("points") or [{}])[0]
    if "x" not in pt or "y" not in pt:
        return None
    return nuclide_chart.at(int(round(pt["y"])), int(round(pt["x"])))


@callback(Output("da-parts", "selected_rows"), Input("da-parts", "data"),
          State("da-parts", "data_previous"), State("da-parts", "selected_rows"),
          prevent_initial_call=True)
def tick_parts(rows, before, sel):
    """A nuclide added to the material comes ticked; the ticks follow their nuclides."""
    was = [((before or [])[i] or {}).get("nuclide") for i in sel or [] if i < len(before or [])]
    old = {r.get("nuclide") for r in before or []}
    out = [i for i, r in enumerate(rows or []) if r.get("nuclide") and
           (r["nuclide"] in was or r["nuclide"] not in old)]
    return out


@callback(Output("da-cellparts", "selected_rows"), Input("da-cellparts", "data"),
          State("da-cellparts", "data_previous"), State("da-cellparts", "selected_rows"),
          prevent_initial_call=True)
def tick_cells(rows, before, sel):
    """A cell's nuclides come ticked when it is picked; the ticks follow their rows."""
    key = lambda r: (r.get("_cell"), r.get("zaid"))                     # noqa: E731
    was = {key((before or [])[i]) for i in sel or [] if i < len(before or [])}
    old = {key(r) for r in before or []}
    return [i for i, r in enumerate(rows or []) if key(r) in was or key(r) not in old]


@callback(Output("da-sel", "data"), Input("da-mode", "value"),
          Input("da-parts", "selected_rows"), Input("da-cellparts", "selected_rows"),
          State("da-parts", "data"), State("da-cellparts", "data"), prevent_initial_call=True)
def selection(mode, psel, csel, prows, crows):
    """The ticked nuclides (the views show them)."""
    out: list[str] = []
    if mode == "cells":
        for i in csel or []:
            if i < len(crows or []):
                out += [n for n in crows[i].get("_nuclides", []) if n not in out]
    else:
        for i in sorted(psel or []):
            if i < len(prows or []):
                n = decay.nuclide(prows[i].get("nuclide") or "")
                if n and n not in out:
                    out.append(n)
    return out


@callback(Output("da-chart", "figure"), Output("da-view", "data"),
          Input("da-scheme", "value"), Input("da-z", "value"), Input("da-n", "value"),
          Input("da-parts", "data"), Input("da-cellparts", "data"), Input("da-mode", "value"),
          Input("da-sel", "data"), Input("da-chart", "relayoutData"),
          State("da-view", "data"), prevent_initial_call=True)
def chart(scheme, Z, N, prows, crows, mode, sel, relayout, view):
    """The chart of nuclides, coloured by the picked scheme; the constituents outlined, the
    ticked ones filled."""
    trig = ctx.triggered_id
    xr, yr = (view or {}).get("x"), (view or {}).get("y")
    if trig in ("da-z", "da-n"):
        xr, yr = nuclide_chart.window(Z if Z not in (None, "") else None,
                                      N if N not in (None, "") else None)
    elif trig == "da-chart":
        r = relayout or {}
        if "xaxis.range[0]" in r:
            xr = [r["xaxis.range[0]"], r["xaxis.range[1]"]]
            yr = [r.get("yaxis.range[0]", (yr or [0, 0])[0]),
                  r.get("yaxis.range[1]", (yr or [0, 0])[1])]
        elif "xaxis.range" in r:
            xr, yr = r["xaxis.range"], r.get("yaxis.range", yr)
        elif r.get("xaxis.autorange"):
            xr = yr = None
        else:
            raise PreventUpdate
        was = (view or {}).get("x")
        wide = lambda v: v is None or (v[1] - v[0]) > nuclide_chart.ZOOM_TEXT  # noqa: E731
        if wide(was) == wide(xr):        # the names don't come or go: plotly has it
            return no_update, {**(view or {}), "x": xr, "y": yr}
    picked = material_nuclides(prows) if mode != "cells" else cell_nuclides(crows)
    scheme = scheme or "mode"
    if trig in ("da-parts", "da-cellparts", "da-mode", "da-sel") and \
            (view or {}).get("scheme") == scheme:
        out = Patch()                    # (only the outlines: not the 430 kB of squares)
        out["layout"]["shapes"] = nuclide_chart.outlines(picked, sel or [])
        return out, no_update
    return (nuclide_chart.figure(scheme, xr, yr, picked, focus=sel or []),
            {"x": xr, "y": yr, "scheme": scheme})


@callback(Output("da-preview", "children"), Output("da-card", "children"),
          Output("da-add", "disabled"),
          Input("da-parts", "data"), Input("da-basis", "value"), prevent_initial_call=True)
def preview(rows, basis):
    """The material the parts make and its M card."""
    if not any((r.get("nuclide") or "").strip() for r in rows or []):
        return html.Div("No nuclides yet: click some on the chart.", className="muted"), \
            None, True
    try:
        parts_ = _parts(rows)
        comp = matdb.decay_composition(parts_, basis or "a", 0)
    except (ValueError, KeyError) as e:
        return html.Div(f"✕ {e}", className="err"), None, True
    act = matdb.specific_activity({"rows": comp})
    nodata = [n for n, _ in parts_ if nuclide_chart.no_data(n)]
    head = f"{len(comp)} nuclides" + (f" · {act:.4g} Bq/g" if act else " · not radioactive")
    lines = ["c material preview (the number is set when it is added to a deck)"]
    lines += [f"M?   {r['zaid']:>6} {r['a']:.6e}" if i == 0 else
              f"     {r['zaid']:>6} {r['a']:.6e}" for i, r in enumerate(comp)]
    warn = (html.Div(f"⚠ {', '.join(nodata)}: " + nuclide_chart.NO_DATA, className="warn")
            if nodata else None)
    return [html.Div(head, className="muted"), warn], \
        card_preview(lines, limit=14, title="As an M card"), False


@callback(Output("da-msg", "children"), Output("lib-version", "data", allow_duplicate=True),
          Output("lib-sel", "data", allow_duplicate=True),
          Input("da-add", "n_clicks"), State("da-name", "value"), State("da-parts", "data"),
          State("da-basis", "value"), State("lib-version", "data"), prevent_initial_call=True)
def add(_n, name, rows, basis, version):
    """Save the new material to the material library."""
    try:
        mid = matdb.create(name or "", None, _parts(rows), basis or "a")
    except ValueError as e:
        return html.Span(f"✕ {e}", className="err"), no_update, no_update
    return (f"Added '{name}' to the material library (Materials › Material library)",
            (version or 0) + 1, mid)


# ---------------------------------------------------------------- from the Materials tab
@callback(Output("panel-tabs", "data", allow_duplicate=True),
          Output("da-mode", "value", allow_duplicate=True),
          Output("da-cells", "options", allow_duplicate=True),
          Output("da-cells", "value", allow_duplicate=True),
          Input("ca-to-data", "n_clicks"), Input("nm-new", "n_clicks"),
          Input("dk-new-mat", "n_clicks"),
          State("ca-table", "selected_row_ids"), State("editor", "value"),
          State("study-preview", "value"), prevent_initial_call=True)
def from_materials(_cells, _new, _bt, ids, text, preview):
    """Cell assignments › View in Data: the ticked cells in Deck cells mode (the options
    with them, so the dropdown keeps them); Material library › New material and Bateman ›
    Inventory › New material: the New material mode."""
    if not ctx.triggered or not (ctx.triggered[0].get("value")):
        raise PreventUpdate
    if ctx.triggered_id in ("nm-new", "dk-new-mat"):
        return "Data", "material", no_update, no_update
    opts = cell_options(deck_model(text, preview))
    have = {o["value"] for o in opts}
    return "Data", "cells", opts, [int(i) for i in ids or [] if int(i) in have]


@callback([Output(f"da-v-{k}", "style") for k in ("xs", "decay", "rx", "levels", "branch",
                                                  "yields")],
          Input("da-view-tab", "value"), prevent_initial_call=True)
def view_tab(view):
    """One view of the plotter's bar at a time."""
    return [SHOW if k == view else HIDE
            for k in ("xs", "decay", "rx", "levels", "branch", "yields")]
