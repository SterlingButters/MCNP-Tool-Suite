"""The Materials tab: the material library (PNNL compendium and your own), the deck's
materials with their nuclides and cross-section tables, and its sections (cells and
materials, a new material, the cross-section explorer)."""
from __future__ import annotations


from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import deck
from ..materials import matdb
from ..deck import cardio
from ..nucdata import resolve, thermal, xsdir, xsview
from ..nucdata.elements import symbol
from ..ui import drawn
from ..ui.widgets import HIDE, MISSING, SHOW, TABLE_STYLE, card_preview, section, table
from . import materials_burn, materials_cells
from .parameterization import deck_model

TAB = "Materials"
VIEW = f"view-{TAB}"                # (app.py: set while the tab is open)
DEFAULT = "default"          # dropdown value meaning "no suffix / no keyword"


ISO_COLUMNS = [
    {"name": "Nuclide", "id": "label"},
    {"name": "ZAID", "id": "on_card"},
    {"name": "Atom %", "id": "atom_pct", "type": "numeric"},
    {"name": "Wt %", "id": "wt_pct", "type": "numeric"},
    {"name": "Neutron table", "id": "pick", "presentation": "dropdown", "editable": True},
    {"name": "Photon", "id": "ptable"},
]
MAT_LIST_COLUMNS = [{"name": "M", "id": "card"},
                    {"name": "Name", "id": "label", "editable": True},
                    {"name": "ρ g/cm³", "id": "used"}, {"name": "MT", "id": "sab"}]
KWLIB_COLUMNS = [{"name": "Tables", "id": "label"}, {"name": "M-card keyword", "id": "kw"},
                 {"name": "Library", "id": "pick", "presentation": "dropdown", "editable": True}]


# names and densities of your own materials are edited in the table; built-ins are read-only
LIB_LIST_COLUMNS = [{"name": "Material", "id": "name", "editable": True},
                    {"name": "ρ g/cm³", "id": "rho", "type": "numeric", "editable": True}]
LIB_COMP_COLUMNS = [{"name": "Nuclide", "id": "nuclide", "editable": True},    # (the last row)
                    {"name": "ZAID", "id": "zaid", "editable": False},
                    {"name": "Weight frac.", "id": "w", "editable": True},
                    {"name": "Atom frac.", "id": "a", "editable": True}]
LIB_LIST_STYLE = [{"if": {"filter_query": '{user} = "yes"'}, "fontStyle": "italic"},
                  {"if": {"filter_query": '{user} = "no"'}, "background": "var(--tinted)"}]


def _frac(x: float) -> str:
    return f"{x:.6f}" if x >= 1e-4 or x == 0 else f"{x:.4e}"


def material_library_section():
    """The material library section: search, the materials, the picked one's composition and
    its editing."""
    n = len(matdb.materials())
    return section(
        "Material library",
        dcc.Input(id="lib-filter", className="mono", debounce=True,
                  placeholder="Composition filter, e.g.  Fe >= 0.5, B-10 > 1e-3 atom, Gd > 0"),
        html.Div(f"{n} materials", id="lib-filter-msg", className="muted status-line"),
        html.Div([
            # the library on the left (click a row to see it, tick rows to act on them;
            # edit your own materials' names and densities in place), the composition of
            # the one clicked on the right
            html.Div([html.Div(className="lib-head"),
                      table("lib-list", LIB_LIST_COLUMNS, fit=True, filter_action="native",
                            filter_options={"case": "insensitive"}, sort_action="native",
                            page_action="none", in_view=True, editable=True,
                            row_selectable="multi",
                            selected_rows=[], selected_row_ids=[],
                            style_cell_conditional=[{"if": {"column_id": "rho"},
                                                     "width": "28%"}],
                            style_data_conditional=LIB_LIST_STYLE)], className="lib-left"),
            html.Div([
                html.Div(id="lib-source", className="muted status-line lib-head"),
                html.Div([
                    table("lib-comp", LIB_COMP_COLUMNS, fit=True, compact=True, editable=False,
                          row_deletable=False, page_action="none",
                          style_data_conditional=[
                              {"if": {"filter_query": '{kind} = "element"'}, "fontWeight": 600},
                              {"if": {"filter_query": '{kind} = "isotope"',
                                      "column_id": "nuclide"}, "paddingLeft": "22px"},
                              {"if": {"filter_query": '{kind} = "new"'},
                               "background": "var(--tinted)"}]),
                    html.Div(id="lib-notes", className="hint"),
                    html.Details([html.Summary("Source"),
                                  html.Div(id="lib-about", className="muted source")],
                                 id="lib-about-box", style=HIDE)], className="lib-body"),
            ], className="lib-right"),
        ], className="lib-split lib-align"),
        # the material shown on the right as the deck would get it: under both tables
        html.Div(id="lib-card"),
        # what to do with the materials ticked on the left: always here, under both tables
        html.Div([
            html.Div("Tick materials in the list to duplicate, delete or add them",
                     id="lib-picked", className="muted fine"),
            html.Div([
                html.Button("Duplicate", id="lib-dup", disabled=True,
                            title="Copy the ticked materials into your own, to edit"),
                html.Button("Delete", id="lib-del", disabled=True,
                            title="Delete the ticked materials that are your own"),
                html.Button("Add to Deck", id="lib-select", disabled=True, className="primary",
                            title="Write the ticked library materials as the deck's next M "
                                  "cards"),
            ], className="lib-acts"),
            html.Button("New material ›", id="nm-new", className="lib-new",
                        title="Build your own material from the chart of nuclides in the "
                              "Data tab"),
        ], className="lib-actions"),
        html.Div(id="lib-msg", className="muted status-line"),
        dcc.Store(id="lib-sel"), dcc.Store(id="lib-version", data=0),
    )


def panel():
    """The Materials tab."""
    return html.Div([
        section("Nuclear data", html.Div([
            dcc.Input(id="xsdir-path", value=xsdir.default_path(), placeholder="path to xsdir",
                      className="grow mono", debounce=True),
            html.Button("Load", id="xsdir-load"),
        ], className="row"), html.Div(id="xsdir-status", className="muted status-line")),
        material_library_section(),
        section(
            "Materials in the deck",
            html.Div([
                html.Div([html.Div(className="lib-head"), html.Div([
                          table("mat-list", MAT_LIST_COLUMNS, fit=True, page_action="none",
                                filter_action="native", sort_action="native",
                                row_selectable="single", selected_rows=[],
                                selected_row_ids=[], editable=True,
                                style_cell_conditional=[
                                    {"if": {"column_id": c}, "width": w}
                                    for c, w in (("card", "15%"), ("label", "37%"),
                                                 ("used", "24%"), ("sab", "24%"))]),
                          html.Div(id="mat-picked", className="muted fine")])],
                         className="lib-left mat-left"),
                html.Div([
                    html.Div(html.Span(id="mat-meta", className="muted"),
                             className="meta-row lib-head"),
                    html.Div([html.Div(id="mat-hint", className="hint"),
                    html.Div([
                        table("iso-table", fit=True, compact=True,
                              editable=False, filter_action="native",
                              sort_action="native", page_action="none",
                              dropdown_data=[], tooltip_data=[], tooltip_delay=300,
                              tooltip_duration=None, columns=ISO_COLUMNS,
                              style_cell_conditional=[
                                  {"if": {"column_id": c}, "width": w}
                                  for c, w in (("label", "15%"), ("on_card", "13%"),
                                               ("atom_pct", "13%"), ("wt_pct", "13%"),
                                               ("pick", "27%"), ("ptable", "19%"))],
                              style_data_conditional=[
                                  {"if": {"filter_query": "{status} = missing", "column_id": "pick"},
                                   "color": MISSING},
                                  {"if": {"filter_query": "{pstatus} = missing", "column_id": "ptable"},
                                   "color": MISSING},
                                  {"if": {"filter_query": "{origin} = natural", "column_id": "label"},
                                   "paddingLeft": "22px"}]),
                        html.Div("Neutron tables are picked per nuclide (the ZAID's suffix on "
                                 "the M card). Cross sections are plotted in the Data tab "
                                 "(Cell assignments › View in Data).", className="hint"),
                    ], id="iso-block", style=HIDE)], className="lib-body"),
                ], className="lib-right"),
            ], className="lib-split lib-align"),
            # (the libraries and S(α,β) of the picked material: under both tables)
            html.Div([
                html.Div([
                    html.Div("Photon and electron libraries", className="subhead"),
                    html.Div("These tables are per element, so the library is chosen "
                             "for the whole material with an M-card keyword (PLIB=, "
                             "ELIB=, …); default: the deck's or xsdir's first match.",
                             className="hint"),
                    table("xs-libs", KWLIB_COLUMNS, fit=True, compact=True,
                          editable=False, dropdown_data=[],
                          style_table={"maxHeight": "120px"},
                          style_cell_conditional=[
                              {"if": {"column_id": "pick"}, "width": "45%"}]),
                ], id="xs-libs-block", className="libs", style=HIDE),
                html.Div([
                    html.Div("Thermal scattering (MT card)", className="subhead"),
                    html.Div("S(α,β) tables replace free-gas scattering of a bound "
                             "nuclide below a few eV (H in water is not H in "
                             "polyethylene). Suggested tables fit the material's "
                             "composition; the list holds every table of the xsdir "
                             "for a nuclide it has.", className="hint"),
                    dcc.Dropdown(id="mat-mt", multi=True, value=[], options=[],
                                 placeholder="none: free gas",
                                 className="mono"),
                    html.Div(id="mat-mt-note", className="muted status-line"),
                ], id="mat-mt-block", className="libs", style=HIDE),
            ], className="lib-under"),
            dcc.Store(id="mat-select"),
        ),
        materials_cells.section(),
        materials_burn.section(),                 # (depletion last: it uses all of the above)
        *[drawn.store(i) for i in ("mat-list-drawn", "mat-mt-drawn", "iso-drawn", "lib-drawn",
                                   "lib-picked-drawn")],
        dcc.Store(id="xsdir-key"),                    # the loaded xsdir: {path, n}
        materials_cells.banner(),                 # (kept in view at the pane's bottom)
    ], id=f"panel-{TAB}", className="panel")


# --------------------------------------------------------------------------
# The single writer
# --------------------------------------------------------------------------
def _changed_pick(data, previous):
    """(row_id, new_value) of the one row whose 'pick' the user just changed."""
    for row, old in zip(data or [], previous or []):
        if row.get("pick") != old.get("pick"):
            return row["id"], row.get("pick")
    return None, None


# --------------------------------------------------------------------------
# Inputs › materials and nuclear data
# --------------------------------------------------------------------------
@callback(Output("xsdir-key", "data"), Output("xsdir-status", "children"),
              Input("xsdir-load", "n_clicks"), Input("xsdir-path", "value"))
def load_xsdir(_n, path):
    """Read the xsdir (its tables decide which nuclides and libraries MCNP can load)."""
    if not path:
        return None, "No xsdir. Set $DATAPATH or enter a path."
    try:
        xs = xsdir.load(path)
    except OSError as err:
        return None, f"Can't read xsdir: {err.strerror or err}"
    from ..materials import temperature
    temperature.use_xsdir(path)           # (axial zones at a temperature look tables up here)
    n_lib = len({t.lib for t in xs.tables})
    status = f"{len(xs.tables):,} tables · {n_lib} libraries · data in {xs.datapath or 'xsdir folder'}"
    if xs.warnings:
        status += f" · {len(xs.warnings)} lines skipped"
    return {"path": path, "n": len(xs.tables)}, status


def _material_row(m: dict, text: str = "") -> dict:
    # the density it's used at (a cell's, in g/cm³ when given so); several: "varies"
    rhos = {u["rho"] for u in m.get("used_in", []) if u.get("rho") is not None}
    if not m.get("used_in"):
        where = "unused"
    elif len(rhos) == 1:
        rho = rhos.pop()
        where = f"{-rho:g}" if rho < 0 else f"{rho:g} at/b·cm"
    else:
        where = "varies"
    mt = cardio.get(text or "", f"MT{m['id']}") or []
    return {"id": m["id"], "card": m["card"], "label": m.get("label") or "", "used": where,
            "sab": " ".join(mt)}


def material_name(m: dict) -> str:
    """'M1 · light water' (the M card and its name, when it has one)."""
    return m["card"] + (f" · {m['label']}" if m.get("label") else "")


@callback(Output("mat-list", "data"), Output("mat-select", "data"),
          Output("mat-list", "selected_rows"), Output("mat-list", "selected_row_ids"),
          Output("mat-list", "style_data_conditional"), Output("mat-picked", "children"),
          Output("mat-list-drawn", "data"),
          State("editor", "value"), State("study-preview", "value"),
          Input("mat-list", "selected_row_ids"),
          State("mat-select", "data"), State("mat-list", "data"), Input(VIEW, "data"),
          State("mat-list-drawn", "data"),
          prevent_initial_call=True)
@drawn.view("selected_rows", "selected_row_ids")
def material_list(text_, preview_, ticked, current, before, _view):
    """The deck's materials; the one ticked is picked (the right half shows it, Cell
    assignments gives it to cells). Keeps the pick; a material that just appeared (Add,
    or typed) is picked."""
    model = deck_model(text_, preview_)
    mats = (model or {}).get("materials", [])
    ids = [m["id"] for m in mats]
    if ctx.triggered_id == "mat-list" and ticked and ticked[0] in ids:
        current = ticked[0]
    else:
        new = [i for i in ids if i not in {r["id"] for r in before or []}]
        if before and len(new) == 1:
            current = new[0]
    current = current if current in ids else (ids[0] if ids else None)
    style = TABLE_STYLE["style_data_conditional"] + (
        [{"if": {"filter_query": f"{{id}} = {current}"}, "background": "var(--selected)",
          "fontWeight": 500}] if current is not None else [])
    rows = [_material_row(m, text_) for m in mats]
    pos = [i for i, r in enumerate(rows) if r["id"] == current]
    m = next((x for x in mats if x["id"] == current), None)
    picked = (f"You have selected {material_name(m)} for the cell assignments below"
              if m else "No materials in the deck yet: add some from the library above")
    return rows, current, pos, ([current] if pos else []), style, picked


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("mat-list-drawn", "data", allow_duplicate=True),
          Input("mat-list", "data_timestamp"), State("mat-list", "data"),
          State("mat-list", "data_previous"), State("editor", "value"),
          prevent_initial_call=True)
def rename(_ts, data, previous, text):
    """A Name typed in the list: the M card's $ comment (empty: removed; refused: the list
    drawn again in full at the next redraw)."""
    for row, old in zip(data or [], previous or []):
        if row.get("id") == old.get("id") and row.get("label") != old.get("label"):
            name = (row.get("label") or "").strip()
            try:
                new = deck.set_card_comment(text or "", "materials", int(row["id"]), name)
            except ValueError as e:
                return {"text": text, "message": f"✕ {e}"}, []
            return {"text": new, "message": (f"M{row['id']}: $ {name}" if name
                                              else f"M{row['id']}: name removed")}, no_update
    raise PreventUpdate


def _zas(m: dict) -> list:
    """The ZA of each component of a parsed material (natural elements as Z000)."""
    out = []
    for c in m.get("components", []):
        za = c.get("za")
        try:
            out.append(int(za))
        except (TypeError, ValueError):
            pass
    return out


@callback(Output("mat-mt", "options"), Output("mat-mt", "value"),
          Output("mat-mt-note", "children"), Output("mat-mt-block", "style"),
          Output("mat-mt-drawn", "data"),
          State("editor", "value"), State("study-preview", "value"),
          Input("mat-select", "data"), Input("xsdir-key", "data"), Input(VIEW, "data"),
          State("mat-mt-drawn", "data"),
          prevent_initial_call=True)
@drawn.view
def thermal_tables(text_, preview_, mat_id, key, _view):
    """The picked material's MT card, and the thermal tables that could go on it (those
    fitting its composition first, marked)."""
    model = deck_model(text_, preview_)
    m, xs = _selected(model, mat_id, key)
    if m is None or xs is None:
        return [], [], "", HIDE
    current = cardio.get(text_ or "", f"MT{m['id']}") or []
    picked, usable, note = thermal.for_material(_zas(m), xs)
    seen, opts = set(), []
    for t in picked + usable:
        if t.name in seen:
            continue
        seen.add(t.name)
        temp = f" · {t.temperature_K:.0f} K" if t.temperature_K else ""
        mark = "  ★ suggested" if t in picked else ""
        opts.append({"label": f"{t.name}{temp}{mark}", "value": t.name})
    for name in current:                       # on the card but not in the xsdir
        if name not in seen:
            opts.append({"label": f"{name}  ✕ not in the xsdir", "value": name})
    if picked and not current:
        note = (note + " Suggested: " + ", ".join(t.name for t in picked) + ".").strip()
    return opts, current, note, ({} if opts else HIDE)


@callback(Output("card-edit", "data", allow_duplicate=True),
          Input("mat-mt", "value"), State("mat-select", "data"), State("editor", "value"),
          prevent_initial_call=True)
def thermal_write(value, mat_id, text):
    """The MT card written as picked (none: removed)."""
    if mat_id is None:
        raise PreventUpdate
    value = list(value or [])
    if value == (cardio.get(text or "", f"MT{mat_id}") or []):
        raise PreventUpdate                    # (the pick shown, not a change)
    out = cardio.put(text or "", f"MT{mat_id}", value or None, after=[f"M{mat_id}", f"MX{mat_id}"])
    msg = (f"MT{mat_id} {' '.join(value)}" if value else f"MT{mat_id} removed")
    return {"text": out, "message": msg}


def _density_label(u: dict) -> str:
    rho = u["rho"]
    if rho is None:
        return f"cell {u['cell']}"
    return f"cell {u['cell']} · " + (f"{-rho:g} g/cm³" if rho < 0 else f"{rho:g} atoms/b·cm")


def _selected(model, mat_id, key):
    m = next((x for x in (model or {}).get("materials", []) if x["id"] == mat_id), None)
    xs = xsview.effective(xsdir.load(key["path"]), model) if key else None   # xsdir + XS cards
    return m, xs


def _lib_option(lib: str, xs: xsdir.Xsdir, za) -> dict:
    t = xs.by_name.get(f"{za}.{lib}")
    temp = f" · {t.temperature_K:.1f} K" if t and t.temperature_K and t.cls == "c" else ""
    return {"label": f"{lib}{temp}", "value": lib}


@callback(
    Output("iso-table", "data"), Output("iso-table", "columns"),
    Output("iso-table", "dropdown_data"), Output("iso-table", "tooltip_data"),
    Output("xs-libs", "data"), Output("xs-libs", "dropdown_data"), Output("xs-libs-block", "style"),
    Output("iso-block", "style"), Output("mat-meta", "children"), Output("mat-hint", "children"),
    Output("iso-drawn", "data"),
    State("editor", "value"), State("study-preview", "value"),
    Input("mat-select", "data"), Input("xsdir-key", "data"), Input(VIEW, "data"),
    State("iso-drawn", "data"),
          prevent_initial_call=True)
@drawn.view
def render_material(text_, preview_, mat_id, key, _view):
    """The picked deck material's nuclides, each with the table MCNP loads and the choices, and
    its library keywords."""
    model = deck_model(text_, preview_)
    empty = ([], ISO_COLUMNS, [], [], [], [], HIDE, HIDE, None, None)
    m, xs = _selected(model, mat_id, key)
    if m is None:
        return empty[:9] + ("No materials in the deck yet.",)

    used = m.get("used_in", [])
    meta = ("not used in any cell" if not used else
            "in " + " · ".join(_density_label(u) for u in used[:6])
            + (f" · {len(used) - 6} more" if len(used) > 6 else ""))
    if xs is None:
        return empty[:8] + (meta, "Load an xsdir to see the tables this material uses.")

    leaves, notes = xsview.constituents(m, model, xs)
    want_n = resolve.BY_KEY["neutron"] in resolve.needed(model.get("mode", ["n"]))
    want_p = resolve.BY_KEY["photon"] in resolve.needed(model.get("mode", ["n"]))
    photon = xsview.photon_tables(m, model, xs) if want_p else {}
    rows, drops, tips = [], [], []
    for l in leaves:
        comp = m["components"][l.component]
        r = l.neutron
        pr = photon.get(l.za // 1000, {})
        rows.append({
            "id": l.id, "label": l.label, "origin": l.origin,
            "on_card": l.on_card if l.origin != "natural" else f"{l.on_card} (nat)",
            "atom_pct": float(f"{100 * l.atom_frac:.4g}"),
            "wt_pct": float(f"{100 * l.weight_frac:.4g}"),
            "pick": resolve.neutron_suffix(comp) or DEFAULT,
            "table": ("physics models (MX)" if r.get("status") == "model"
                      else (r.get("table") or f"— {r.get('lib') or 'none'}")) if r else "",
            "status": r.get("status", ""),
            "ptable": (pr.get("table") or f"— {pr.get('lib') or 'none'}") if pr else "",
            "pstatus": pr.get("status", ""),
        })
        if r:
            nc = resolve.BY_KEY["neutron"]
            inherit = resolve.resolve_component(
                {**comp, "za": l.za, "suffix": ""}, nc, m["id"], m["keywords"], model.get("m0", {}),
                xs, resolve.mx_entry(m, nc, l.component) if l.origin != "natural" else None)
            loads = ("models" if inherit.get("status") == "model"
                     else inherit["lib"] if inherit.get("table") else f"{inherit['lib'] or 'none'} ✕")
            options = [{"label": f"inherit → {loads}", "value": DEFAULT}]
            options += [_lib_option(lib, xs, l.za) for lib in dict.fromkeys(r["options"])]
            drops.append({"pick": {"options": options, "clearable": False}})
        else:
            drops.append({"pick": {"options": [{"label": "—", "value": DEFAULT}], "clearable": False}})
        tip = {}
        if r.get("rule"):
            extra = " · library set on the element ZAID" if l.origin == "natural" else ""
            tip["on_card"] = {"value": f"loads {rows[-1]['table']}: {r['rule']}{extra}",
                              "type": "text"}
        if pr.get("rule"):
            tip["ptable"] = {"value": pr["rule"], "type": "text"}
        tips.append(tip)

    columns = [c for c in ISO_COLUMNS
               if (want_n or c["id"] not in ("pick", "table")) and (want_p or c["id"] != "ptable")]

    lib_rows, lib_drops = [], []
    for dc in resolve.needed(model.get("mode", ["n"])):
        if not dc.per_element:
            continue
        res = resolve.resolve_material(m, model.get("m0", {}), model.get("mode", ["n"]), xs)[dc.key]
        libs = resolve.element_libraries(res, xs, dc)
        first = next((r["lib"] for r in res if r["lib"]), "none")
        lib_rows.append({"id": dc.key, "label": dc.key.title(), "kw": f"{dc.keyword.upper()}=",
                         "pick": m["keywords"].get(dc.keyword, DEFAULT)})
        lib_drops.append({"pick": {"options": [{"label": f"default → {first}", "value": DEFAULT}]
                                   + [{"label": lib, "value": lib} for lib in libs],
                                   "clearable": False}})

    natural = [l for l in leaves if l.origin == "natural"]
    hint = " · ".join(notes) if notes else None
    if natural:
        els = sorted({symbol(l.za // 1000) for l in natural})
        hint = (("" if not hint else hint + " · ")
                + f"{', '.join(els)}: no elemental table in xsdir, so MCNP stops with an error "
                  f"(§2.3.1). Shown as natural isotopes (IUPAC 2016) for reference; "
                  f"list the isotopes on the M card to run")
    return (rows, columns, drops, tips, lib_rows, lib_drops,
            SHOW if lib_rows else HIDE, SHOW, meta, hint)


# --------------------------------------------------------------------------
# Inputs › material library
# --------------------------------------------------------------------------
@callback(Output("lib-list", "data"), Output("lib-filter-msg", "children"),
              Output("lib-filter", "className"),
              Input("lib-filter", "value"), Input("lib-version", "data"))
def library_list(query, _version):
    """Left table. The composition filter runs here; name/density filters and sorting
    are the table's own (type in its header row: 'steel', '> 7')."""
    mats = matdb.materials()
    try:
        terms = matdb.parse_filter(query or "")
    except ValueError as err:
        return no_update, str(err), "mono invalid"
    shown = [m for m in mats if matdb.matches(m, terms)] if terms else mats
    rows = [{"id": m["id"], "name": m["name"], "rho": m["density"],
             "user": "no" if m["builtin"] else "yes"} for m in shown]
    msg = (f"{len(shown)} of {len(mats)} materials match" if terms
           else f"{len(mats)} materials · built-in ones grey (read-only), yours in italics "
                "(edit name and density in place) · filter in the table header (e.g. steel, > 7)")
    return rows, msg, "mono"


NEW_ROW = {"key": "new", "kind": "new", "nuclide": "", "zaid": "", "w": "", "a": ""}


def _changed_row(data, previous):
    """What the user did in the composition table: ("removed", key), ("edit", key,
    (column, value)), ("new", nuclide, (basis, value)) (the empty last row filled in:
    None while it lacks a nuclide or a fraction) or None (nothing that changes it)."""
    prev = {r["key"]: r for r in previous or []}
    now = {r["key"]: r for r in data or []}
    gone = [k for k in prev if k not in now and k != "new"]
    if gone:
        return ("removed", gone[0], None)
    r = now.get("new")
    if r is not None and any(str(r.get(c) or "") != str((prev.get("new") or {}).get(c) or "")
                             for c in ("nuclide", "w", "a")):
        nuc = (r.get("nuclide") or "").strip()
        col = next((c for c in ("w", "a") if str(r.get(c) or "").strip()), None)
        return ("new", nuc, (col, r.get(col))) if nuc and col else ("new", None, None)
    for k, r in now.items():
        for col in ("w", "a"):
            if k in prev and k != "new" and str(r.get(col)) != str(prev[k].get(col)):
                return ("edit", k, (col, r.get(col)))
    return None


def _changed_lib_row(data, previous):
    """(material id, column, new value) of the one name / density the user typed."""
    prev = {r["id"]: r for r in previous or []}
    for r in data or []:
        p = prev.get(r["id"])
        if p is None:
            continue
        for col in ("name", "rho"):
            if str(r.get(col)) != str(p.get(col)):
                return r["id"], col, r.get(col)
    return None


def _list_edited() -> bool:
    """A name / density typed in the library list (Enter also moves the active cell, so
    both can arrive together)."""
    return any(t["prop_id"] == "lib-list.data_timestamp" for t in ctx.triggered or [])


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n != 1 else ''}"


def library_edit(trig, cell, sel, version, list_data, list_prev, data, previous, ticked):
    """The one writer of the library: the material shown (a clicked row), duplicate and
    delete (of the ticked rows), rename and density (typed in the list) and composition
    edits (cell edits, row deletes and the empty last row filled in). Saving is
    immediate. Returns (shown material, version, message); raises PreventUpdate when
    nothing changed."""
    bump = (version or 0) + 1
    m = matdb.get(sel)
    try:
        if trig == "lib-list" and _list_edited():
            change = _changed_lib_row(list_data, list_prev)
            if change is None:
                raise PreventUpdate
            key, col, value = change
            item = matdb.get(key)
            if item is None:
                raise PreventUpdate
            if item["builtin"]:
                return key, bump, (f"'{item['name']}' is built in, so it can't be edited: "
                                   "Duplicate it and edit the copy")
            if col == "name":
                value = (value or "").strip()
                if not value:
                    return key, bump, "✕ A material needs a name"
                matdb.update(key, name=value)
                return key, bump, f"Renamed to '{value}'"
            rho = float(value)
            if not rho > 0:
                return key, bump, "✕ The density must be > 0"
            matdb.update(key, density=rho)
            return key, bump, f"'{item['name']}': ρ = {rho:g} g/cm³"
        if trig == "lib-list":
            if not cell or not cell.get("row_id") or cell["row_id"] == sel:
                raise PreventUpdate
            return cell["row_id"], no_update, ""
        items = [x for x in (matdb.get(i) for i in ticked or []) if x]
        if trig == "lib-dup" and items:
            new = [matdb.duplicate(x["id"]) for x in items]
            names = ", ".join(f"'{matdb.get(i)['name']}'" for i in new)
            return new[-1], bump, f"Duplicated as {names}: yours to edit"
        if trig == "lib-del" and items:
            own = [x for x in items if not x["builtin"]]
            for x in own:
                matdb.delete(x["id"])
            msg = "Deleted " + ", ".join(f"'{x['name']}'" for x in own)
            if len(own) < len(items):
                msg += f" · {_plural(len(items) - len(own), 'built-in material')} kept"
            return (None if sel in {x["id"] for x in own} else sel), bump, msg
        if m is None or m["builtin"]:
            raise PreventUpdate                      # a built-in's composition: read-only
        if trig == "lib-comp":
            change = _changed_row(data, previous)
            if change is None:
                return no_update, bump, no_update    # (a typed nuclide name: put back)
            kind, key, val = change
            if kind == "new":
                if key is None:
                    raise PreventUpdate              # half typed: wait for the rest
                col, raw = val
                rows = matdb.insert(m["rows"], key, float(raw), col)
                matdb.update(sel, rows=rows)
                return no_update, bump, (f"Added {key}; the rest was scaled to "
                                         f"{1 - float(raw):g}" if m["rows"] else f"Added {key}")
            if kind == "removed":
                rows = matdb.remove(m["rows"], int(key))
                msg = f"Removed {matdb.label(int(key))}"
            else:
                col, raw = val
                rows = matdb.set_fraction(m["rows"], int(key), float(raw), col)
                msg = "Set; the other constituents were scaled so the fractions sum to 1"
            matdb.update(sel, rows=rows)
            return no_update, bump, msg
    except (TypeError, ValueError) as err:
        return no_update, bump, f"✕ {err}"           # bump re-renders, undoing the bad edit
    raise PreventUpdate


@callback(Output("lib-sel", "data"), Output("lib-version", "data"), Output("lib-msg", "children"),
              Output("lib-source", "children"), Output("lib-comp", "data"),
              Output("lib-comp", "editable"), Output("lib-comp", "row_deletable"),
              Output("lib-notes", "children"), Output("lib-card", "children"),
              Output("lib-about", "children"), Output("lib-about-box", "style"),
              Output("lib-list", "style_data_conditional"),
              Output("lib-drawn", "data"),
              Input("lib-list", "active_cell"), Input("lib-list", "data_timestamp"),
              Input("lib-dup", "n_clicks"), Input("lib-del", "n_clicks"),
              Input("lib-comp", "data_timestamp"), State("editor", "value"),
              State("study-preview", "value"),
              State("lib-sel", "data"), State("lib-version", "data"),
              State("lib-list", "data"), State("lib-list", "data_previous"),
              State("lib-comp", "data"), State("lib-comp", "data_previous"),
              State("lib-list", "selected_row_ids"), Input(VIEW, "data"),
              State("lib-drawn", "data"),
          prevent_initial_call=True)
@drawn.view("lib-version.data", "lib-comp.data")   # (an edit there: as rescaled)
def material_library(cell, _list_ts, _dup, _del, _ts, text_, preview_, sel, version, list_data,
                     list_prev, data, previous, ticked, _view):
    """Edits and the right-hand view in one callback (the material shown is both shown and
    changed here)."""
    model = deck_model(text_, preview_)
    trig = ctx.triggered_id
    out_sel, out_ver, msg = sel, no_update, no_update
    if trig not in (None, "deck-model"):
        try:
            out_sel, out_ver, msg = library_edit(trig, cell, sel, version, list_data, list_prev,
                                                 data, previous, ticked)
        except PreventUpdate:
            if trig == "lib-comp" or (trig == "lib-list" and _list_edited()):
                raise
        out_sel = sel if out_sel is no_update else out_sel
    return (out_sel, out_ver, msg) + library_detail(out_sel, model)


def _next_numbers(model, k: int) -> list:
    """The k material numbers Add to Deck would use."""
    ids = {x["id"] for x in (model or {}).get("materials", [])} | {0}
    out, n = [], 1
    while len(out) < k:
        if n not in ids:
            out.append(n)
        n += 1
    return out


def library_detail(sel, model):
    """The shown library material's composition and where it comes from."""
    base_style = TABLE_STYLE["style_data_conditional"] + LIB_LIST_STYLE
    m = matdb.get(sel)
    if m is None:
        return (html.Span("Click a material in the table on the left to see it.",
                          className="muted"),
                [], False, False, None, None, None, HIDE, base_style)
    model = model or {}
    own = not m["builtin"]
    rows = [{**r, "w": _frac(r["w"]), "a": _frac(r["a"])} for r in matdb.element_rows(m)]
    if own:
        rows.append(dict(NEW_ROW))                   # type a nuclide here to add it
    n = _next_numbers(model, 1)[0]
    taken = [x for x in model.get("materials", []) if x.get("library") == m["id"]]
    facts = [html.B(m["name"]),
             f"{m['density']:g} g/cm³" if m.get("density") else None,
             m["source"] + ("" if own else " · built in (read-only): duplicate to edit"),
             f"{m['formula']}" if m.get("formula") else None,
             f"{m['atom_density']:.4e} atoms/b·cm" if m.get("atom_density") else None,
             f"M = {m['mol_weight']:g} g/mol" if m.get("mol_weight") else None,
             f"CAS {m['cas']}" if m.get("cas") else None]
    facts = [x for x in facts if x]
    source = [part for i, x in enumerate(facts) for part in ((" · ",) if i else ()) + (x,)]
    notes = []
    if m["expanded"]:
        notes.append("Natural " + ", ".join(matdb.symbol(Z) for Z in m["expanded"])
                     + " expanded into isotopes (IUPAC 2016 abundances, AME2020 masses).")
    if m["elemental"]:
        notes.append(", ".join(matdb.symbol(Z) for Z in m["elemental"])
                     + " has no natural isotopic composition, so it stays elemental.")
    if abs(m["reported_sum_w"] - 1) > 1e-3:
        notes.append(f"The report's weight fractions sum to {m['reported_sum_w']:.4f}; "
                     "shown normalized.")
    if own:
        notes.append("Edit a weight or atom fraction (an element's row scales its isotopes); "
                     "the others are rescaled so everything sums to 1. ✕ removes a row. Add "
                     "a nuclide in the empty last row: its name (B-10, 5010, or B for the "
                     "natural element), then a weight or atom fraction. Name and density: "
                     "edit them in the list.")
    if taken:
        notes.append("Already in the deck as " + ", ".join(f"M{x['id']}" for x in taken) + ".")
    about = " ".join(x for x in (m.get("notes"), m.get("comments")) if x)
    sel_style = base_style + [{"if": {"filter_query": f'{{id}} = "{m["id"]}"'},
                               "background": "var(--active)", "fontWeight": 500}]
    return (source, rows, own, own, " ".join(notes) or None,
            card_preview("\n".join(deck.material_card(m, n))),
            about or None, {"display": "block"} if about else HIDE, sel_style)


@callback(Output("lib-list", "selected_rows"), Output("lib-list", "selected_row_ids"),
          Input("lib-list", "data"), State("lib-list", "selected_row_ids"),
          prevent_initial_call=True)
def keep_ticks(data, ids):
    """The list changed (filter, edit, delete): the ticks stay on the same materials."""
    keep = set(ids or [])
    pos = [i for i, r in enumerate(data or []) if r["id"] in keep]
    return pos, [data[i]["id"] for i in pos]


@callback(Output("lib-picked", "children"), Output("lib-dup", "disabled"),
          Output("lib-del", "disabled"), Output("lib-select", "disabled"),
          Output("lib-select", "children"),
          Output("lib-picked-drawn", "data"),
          Input("lib-list", "selected_row_ids"), Input("lib-version", "data"),
          State("editor", "value"), State("study-preview", "value"), Input(VIEW, "data"),
          State("lib-picked-drawn", "data"),
          prevent_initial_call=True)
@drawn.view
def ticked(ids, _version, text_, preview_, _view):
    """What the buttons under the library would act on: the ticked materials."""
    items = [x for x in (matdb.get(i) for i in ids or []) if x]
    if not items:
        return ("Tick materials in the list to duplicate, delete or add them",
                True, True, True, "Add to Deck")
    nums = _next_numbers(deck_model(text_, preview_), len(items))
    names = ", ".join(x["name"] for x in items[:4]) + (f" and {len(items) - 4} more"
                                                         if len(items) > 4 else "")
    own = [x for x in items if not x["builtin"]]
    label = (f"Add to Deck as M{nums[0]}" if len(nums) == 1 else
             f"Add {len(nums)} to Deck (M{nums[0]}–M{nums[-1]})")
    return (f"You have ticked {_plural(len(items), 'material')}: {names}",
            False, not own, False, label)


# --------------------------------------------------------------------------- edits
# (dispatch, the app's single writer, listens to these for this tab and calls ``edit``)
EDIT_INPUTS = dict(add_mat=Input("lib-select", "n_clicks"),
                   pick_n=Input("iso-table", "data_timestamp"),
                   pick_lib=Input("xs-libs", "data_timestamp"))
EDIT_STATE = dict(mats=State("lib-list", "selected_row_ids"), mat_id=State("mat-select", "data"),
                  n_rows=State("iso-table", "data"), n_prev=State("iso-table", "data_previous"),
                  l_rows=State("xs-libs", "data"), l_prev=State("xs-libs", "data_previous"))


def edit(trig, prop, text, v):
    """The deck after this tab's edit ``trig`` (dispatch's outputs, by name), or None
    when the edit isn't this tab's."""
    if trig == "lib-select" and v["mats"]:
        added = []
        for mid in v["mats"]:
            item = matdb.get(mid)
            if item is not None:
                text, n = deck.add_material(text, item)
                added.append(f"M{n} · {item['name']}")
        return {"text": text, "message": "Added " + ", ".join(added)} if added else {}
    if trig not in ("iso-table", "xs-libs"):
        return None
    mat_id = v["mat_id"]
    m = next((x for x in deck.parse(text)["materials"] if x["id"] == mat_id), None)
    if m is None:
        return {}
    if trig == "iso-table":                       # a nuclide's table suffix
        row, pick = _changed_pick(v["n_rows"], v["n_prev"])
        if row is None:
            return {}
        ci = int(row.split(":")[0][1:])           # "c1:8016" -> component 1
        comp = m["components"][ci]
        suffix = "" if pick in (None, DEFAULT) else pick
        if suffix == resolve.neutron_suffix(comp):
            return {}
        new = deck.set_zaid_suffix(text, mat_id, ci, suffix)
        note = f" (all {symbol(comp['za'] // 1000)} isotopes)" if ":" in row else ""
        return {"text": new,
                "message": f"M{mat_id}: {comp['za']}{'.' + suffix if suffix else ''}{note}"}
    row, pick = _changed_pick(v["l_rows"], v["l_prev"])   # a library keyword (NLIB= …)
    if row is None:
        return {}
    kw = resolve.BY_KEY[row].keyword
    value = None if pick in (None, DEFAULT) else pick
    if value == m["keywords"].get(kw):
        return {}
    new = deck.set_material_keyword(text, mat_id, kw, value)
    label = f"{kw.lower()}={value}" if value else f"removed {kw.lower()}"
    return {"text": new, "message": f"M{mat_id}: {label}"}
