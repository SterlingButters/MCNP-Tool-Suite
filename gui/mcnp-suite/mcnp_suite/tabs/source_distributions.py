"""Source tab › Distributions: the deck's and the library's SI / SP / SB distributions
side by side (names and types on the left, the picked one's values on the right, its
normalized curve and its cards underneath), and an editor that defines one by typed or
pasted columns, spaced values (written out or as i / ilog), an equation (the equation
editor, with presets) or one of MCNP's functions, separately for SP and SB (``dists``).
"""
from __future__ import annotations

import dashequationeditor  # noqa: F401  (registers its component with Dash before the page is built)
from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import library
from ..source import dependent, distributions, equations, functions, sdef
from ..ui import drawn, widgets
from ..ui.widgets import GRAPH_CONFIG, HIDE, card_preview, num, segmented, table

VIEW = "view-Sources"            # the Sources tab's view (app.py)

LIST_COLUMNS = [{"name": "Distribution", "id": "name"}, {"name": "Type", "id": "type"},
                {"name": "Used by", "id": "used"}]
FN_OPTIONS = [{"label": f"{k}  {v[0]}", "value": k} for k, v in functions.FUNCTIONS.items()]
SB_FN_OPTIONS = [o for o in FN_OPTIONS if o["value"] in (-21, -31)]
PRESET_OPTIONS = [{"label": p[0], "value": i} for i, p in enumerate(distributions.PRESETS)]


def _row(label, *comp, id=None, style=None):
    kw = {"id": id} if id else {}
    return html.Div([html.Span(label, className="label"), html.Div(list(comp), className="row wrap tight")],
                    className="dl-row", style=style, **kw)


def _equation(prefix):
    return html.Div([
        html.Div([
            dcc.Dropdown(id=f"{prefix}-preset", options=PRESET_OPTIONS, placeholder="presets",
                         clearable=True, searchable=True, className="dl-preset"),
            html.Span("variable", className="muted"),
            dcc.Input(id=f"{prefix}-var", value="E", debounce=True, className="num mono",
                      style={"width": "70px"}),
        ], className="row wrap tight"),
        dashequationeditor.Dashequationeditor(
            id=f"{prefix}-eq", value=functions.FUNCTIONS[-3][3], className="dl-eq",
            autoOperatorNames=equations.AUTO_OPERATORS,
            autoCommands="pi theta sqrt alpha beta gamma mu lambda sigma tau phi omega rho"),
        html.Div("Parameters: every other name in the equation", className="muted"),
        table(f"{prefix}-params", [{"name": "Name", "id": "name", "editable": False},
                                   {"name": "Value", "id": "value", "type": "numeric",
                                    "editable": True}],
              fit=True, compact=True, editable=True, page_action="none",
              style_table={"maxHeight": "160px"}),
    ], id=f"{prefix}-eqbox", className="dl-eqbox")


DS_FORM_OPTIONS = [(f"{k} · {v}", k) for k, v in dependent.FORMS.items()]
DS_VARS = [{"label": v, "value": v} for v in dependent.VARIABLES]


def _ds_block():
    """The editor's DS part: what it depends on, what it serves, its form and its rows."""
    return html.Div([
        _row("Depends on", dcc.Dropdown(id="dl-ds-on", options=DS_VARS, value="POS",
                                        clearable=False, className="dl-ds-var"),
             html.Span("used for", className="muted"),
             dcc.Dropdown(id="dl-ds-for", options=DS_VARS, value="ERG", clearable=False,
                          className="dl-ds-var"),
             html.Span(id="dl-ds-sdef", className="muted mono")),
        _row("Form", dcc.RadioItems(
            id="dl-ds-form", value="S", className="segmented dl-ds-form",
            options=[{"label": lab, "value": v} for lab, v in DS_FORM_OPTIONS])),
        html.Div([html.Button("Add a row", id="dl-ds-addrow")], className="row top-gap"),
        table("dl-ds-rows", [{"name": "When", "id": "when", "editable": True},
                             {"name": "Then", "id": "then", "editable": True,
                              "presentation": "dropdown"}],
              fit=True, compact=True, editable=True, row_deletable=True, page_action="none",
              data=[{"when": "1", "then": ""}], dropdown={}),
        html.Div(id="dl-ds-note", className="hint"),
        dcc.Store(id="dl-ds-recipe"),
    ], id="dl-ds-block", style=HIDE)


def section():
    """The Distributions section of the Source tab."""
    return widgets.section(
        "Distributions",
        html.Div("SDEF entries use these as Dn (ERG=D1). The deck's are listed first, then "
                 "your library's (kept even when no deck uses them). Pick one to see its "
                 "values and curve; New or Edit to define one.", className="hint"),
        html.Div([
            html.Div([
                html.Div(className="lib-head"),
                table("dl-list", LIST_COLUMNS, fit=True, page_action="none",
                      filter_action="native", filter_options={"case": "insensitive"},
                      row_selectable="single", selected_rows=[], selected_row_ids=[],
                      style_cell_conditional=[{"if": {"column_id": "name"}, "width": "42%"},
                                              {"if": {"column_id": "used"}, "width": "18%"}],
                      style_data_conditional=[{"if": {"filter_query": '{origin} = "library"'},
                                               "fontStyle": "italic"}]),
            ], className="lib-left"),
            html.Div([
                html.Div(id="dl-detail", className="muted status-line lib-head"),
                html.Div([
                    table("dl-values", [{"name": "#", "id": "i"}, {"name": "SI", "id": "si"},
                                        {"name": "SP", "id": "sp"}, {"name": "SB", "id": "sb"}],
                          fit=True, compact=True, page_action="none", editable=True,
                          style_cell_conditional=[{"if": {"column_id": "i"}, "width": "12%"}]),
                    html.Div("Paste columns into the table (click the first cell, then paste); "
                             "rows are added as needed.", id="dl-paste-hint", className="hint",
                             style=HIDE)], className="lib-body"),
            ], className="lib-right"),
        ], className="lib-split lib-align"),
        # what to do with the distribution picked on the left: under both tables
        html.Div([
            html.Div([html.Button("Edit", id="dl-edit", disabled=True),
                      html.Button("Add to Deck", id="dl-add", disabled=True),
                      html.Button("Delete", id="dl-del", disabled=True)],
                     className="lib-acts"),
            html.Button("New distribution", id="dl-new", className="lib-new"),
        ], className="lib-actions"),
        # ------------------------------------------------------------- the editor
        html.Div([
            html.Div(id="dl-ed-title", className="subhead"),
            _row("Name", dcc.Input(id="dl-name", debounce=True, className="grow",
                                   placeholder="e.g. Watt U-235 thermal")),
            _row("Kind", segmented("dl-kind", "indep", [("independent (SI / SP / SB)", "indep"),
                                                   ("depends on another variable (DS)",
                                                    "ds"),
                                                   ("within a cell", "cell")])),
            html.Div([
                html.Div("Positions spread uniformly over a cell's volume, sampled the way "
                         "MCNP samples that shape exactly (a ball or shell: POS + RAD with "
                         "p(r) ∝ r²; a cylinder or annulus: POS + AXS + RAD + EXT with "
                         "p(r) ∝ r; a box: X, Y, Z), or for any other cell uniformly in a "
                         "box around it with CEL keeping what falls inside. Writing sets "
                         "the SDEF's position keywords to these distributions.",
                         className="hint"),
                _row("Cell", dcc.Dropdown(id="dl-cell", options=[], searchable=True,
                                          placeholder="pick a cell", className="grow")),
                html.Div(id="dl-cell-plan", className="muted"),
                html.Div(id="dl-cell-cards"), drawn.store("dl-cell-drawn"),
            ], id="dl-cell-block", style=HIDE),
            _ds_block(),
            html.Div([
            html.Div("Variable values (SI)", className="dl-part"),
            _row("From", segmented("dl-si-from", "spaced", [("typed", "typed"), ("spaced", "spaced"),
                                                      ("none", "none")])),
            _row("SI is", segmented("dl-si-opt", "H", [("H histogram", "H"), ("A density", "A"),
                                                 ("L discrete", "L")]), id="dl-si-opt-row"),
            _row("Spaced", num("dl-lo", 0, "from", "90px"), html.Span("to", className="muted"),
                 num("dl-hi", 20, "to", "90px"), html.Span("in", className="muted"),
                 num("dl-count", 50, "count", "70px"),
                 html.Span("bins", id="dl-count-unit", className="muted"),
                 segmented("dl-spacing", "lin", [("linear", "lin"), ("log", "log")]),
                 dcc.Checklist(id="dl-shortcut", value=[], className="chips left",
                               options=[{"label": "write with i / ilog", "value": "on"}]),
                 id="dl-spaced-row"),
            html.Div("Probabilities (SP)", className="dl-part"),
            _row("From", segmented("dl-sp-from", "equation", [("typed", "typed"),
                                                        ("uniform", "uniform"),
                                                        ("equation", "equation"),
                                                        ("MCNP function", "function")])),
            _row("Function", dcc.Dropdown(id="dl-fn", options=FN_OPTIONS, value=-3,
                                          clearable=False, className="grow"),
                 id="dl-fn-row"),
            html.Div(_equation("dl-sp"), id="dl-sp-eq-row"),
            html.Div("Bias (SB)", className="dl-part"),
            _row("From", segmented("dl-sb-from", "none", [("none", "none"), ("typed", "typed"),
                                                    ("equation", "equation"),
                                                    ("MCNP function", "function")])),
            _row("Function", dcc.Dropdown(id="dl-sb-fn", options=SB_FN_OPTIONS, value=-21,
                                          clearable=False, className="grow"),
                 id="dl-sb-fn-row", style=HIDE),
            html.Div(_equation("dl-sb"), id="dl-sb-eq-row", style=HIDE),
            ], id="dl-indep-block"),
            html.Div(id="dl-err", className="status-line"),
            html.Div([html.Button("Write to the deck", id="dl-write", className="primary"),
                      html.Button("Save to library", id="dl-save"),
                      html.Button("Close", id="dl-close"),
                      html.Span(id="dl-msg", className="muted")], className="row wrap top-gap"),
        ], id="dl-editor", className="editor-card", style=HIDE),
        dcc.Graph(id="dl-plot", config=GRAPH_CONFIG, style=HIDE,
                  className="wide-plot"),
        html.Div(id="dl-card"),
        html.Datalist(id="dl-names"),          # SDEF fields offer these
        dcc.ConfirmDialog(id="dl-confirm", message=""),
        dcc.Store(id="dl-sel"), dcc.Store(id="dl-recipe"), dcc.Store(id="dl-editing"),
        dcc.Store(id="dl-lib", data=0),
        id="dl-section")


# ============================================================================ helpers
def _rows(text, _lib):
    src = sdef.read(text or "")
    names = distributions.deck_names(text)
    rows = []
    for n in sorted(src.dists):
        d = src.dists[n]
        r = distributions.from_deck(text, n)
        try:
            typ = distributions.describe(distributions.build(r)) if r else \
                _raw_type(d, text, n)
        except distributions.DistError:
            typ = _raw_type(d, text, n)
        rows.append({"id": f"deck:{n}", "name": f"D{n}" + (f" · {names[n]}" if n in names else ""),
                     "type": typ, "used": src.serves.get(n, ""), "origin": "deck"})
    for name, it in library.items("distribution").items():
        try:
            typ = (_decay_type(it["decay"]) if "decay" in it else
                   distributions.describe(distributions.build(it["recipe"])))
        except (distributions.DistError, KeyError, equations.EquationError):
            typ = "?"
        rows.append({"id": f"lib:{name}", "name": name, "type": typ, "used": "library",
                     "origin": "library"})
    return rows


def _decay_type(d) -> str:
    """A decay source's row: its particles and rate (and WGT)."""
    from ..source import decay
    ps = list(dict.fromkeys(decay.PARTICLES[c["particle"]] for c in d["components"]))
    return (f"decay source · {', '.join(ps)} · {d['total']:.3g} /s"
            + (" · WGT" if d.get("wgt") else ""))


def _decay_of(sel):
    """The picked row's decay source (a library item from the Bateman tab), or None."""
    kind, _, key = (sel or "").partition(":")
    if kind != "lib":
        return None
    return (library.items("distribution").get(key) or {}).get("decay")


DECAY_COLUMNS = [{"name": "#", "id": "i"}, {"name": "Particle", "id": "particle"},
                 {"name": "Spectrum", "id": "label"}, {"name": "Rate (/s)", "id": "rate"}]


def _decay_view(d):
    """A decay source's spectra as rows, a description, its figure and its cards."""
    from ..source import decay
    from .bateman import figure
    comps = d["components"]
    rows = [{"i": i + 1, "particle": decay.PARTICLES[c["particle"]], "label": c["label"],
             "rate": f"{c['rate']:.4g}"} for i, c in enumerate(comps)]
    detail = (f"{_decay_type(d)} · " + "; ".join(d.get("note") or [])
              + " · Add to Deck sets the SDEF's PAR and ERG" + (" and WGT" if d.get("wgt")
                                                                 else ""))
    cards = decay.written_block(decay.write_components("", comps, d.get("note"),
                                                       bool(d.get("wgt"))))
    return rows, detail, figure(comps), card_preview(cards, limit=14, keep_end=2,
                                                     title="Its cards (as Add to Deck "
                                                           "writes them)")


def _raw_type(d, text="", n=None) -> str:
    if n is not None:
        ds = dependent.from_deck(text, n)
        if ds is not None:
            return dependent.describe(ds)
    s = f"{d.si_opt or '—'}" + (f" · SP {d.sp_fn[0]}" if d.sp_fn else
                                (f" · SP {d.sp_opt}" if d.sp_opt else ""))
    return s + (" · DS" if d.has_ds else "")


def _recipe_of(sel, text):
    """(recipe, name, editable why-not) of the picked row."""
    if not sel:
        return None, "", "pick one"
    kind, _, key = sel.partition(":")
    if kind == "deck":
        r = distributions.from_deck(text, int(key))
        name = distributions.deck_names(text).get(int(key), "")
        return r, name, (None if r else "SI S, cells or particles, SP C / V / W, or DS: "
                                        "edit it in the editor")
    it = library.items("distribution").get(key)
    return (it or {}).get("recipe"), key, None if it else "gone"


AXIS_TITLES = {"ERG": "energy (MeV)", "TME": "time (shakes)", "RAD": "radius (cm)",
               "EXT": "extent (cm)", "DIR": "μ (cosine)", "X": "x (cm)", "Y": "y (cm)",
               "Z": "z (cm)", "WGT": "weight", "ARA": "area (cm²)"}


def _figure(b: distributions.Built, var: str = ""):
    from ..ui import plots
    xs = [x for c in distributions.curves(b) for x in c["x"]]
    log_x = bool(xs) and min(xs) > 0 and max(xs) / min(xs) > 1e3
    return plots.distribution_figure(distributions.curves(b), AXIS_TITLES.get(var, var or "value"),
                                     log_x)


def _value_rows(r: dict, b: distributions.Built | None, editing: bool = False):
    si = (r.get("si_values") if r.get("si_from") == "typed" else
          [distributions.fmt_number(x) for x in (b.si if b else [])])
    sp = r.get("sp_values") if r.get("sp_from") == "typed" else (
        [distributions.fmt_number(x) for x in b.sp] if b and b.sp is not None else [])
    sb = r.get("sb_values") if r.get("sb_from") == "typed" else (
        [distributions.fmt_number(x) for x in b.sb] if b and b.sb is not None else [])
    n = max(len(si or []), len(sp or []), len(sb or []))
    if editing and "typed" in (r.get("si_from"), r.get("sp_from"), r.get("sb_from")):
        n += 1                                      # a blank row to type into
    out = []
    for i in range(n):
        out.append({"i": i + 1, "si": (si or [])[i] if i < len(si or []) else "",
                    "sp": (sp or [])[i] if i < len(sp or []) else "",
                    "sb": (sb or [])[i] if i < len(sb or []) else ""})
    return out


def _value_columns(r: dict | None, editing: bool):
    def col(name, cid, typed):
        return {"name": name + (" (typed)" if editing and typed else ""), "id": cid,
                "editable": bool(editing and typed)}
    r = r or {}
    return [{"name": "#", "id": "i", "editable": False},
            col("SI", "si", r.get("si_from") == "typed"),
            col("SP", "sp", r.get("sp_from") == "typed"),
            col("SB", "sb", r.get("sb_from") == "typed")]


def _params(latex, var, rows):
    """Parameter rows for the names in the equation other than the variable (values kept)."""
    have = {r["name"]: r.get("value") for r in rows or []}
    try:
        names = sorted(equations.parse(latex).names - {var})
    except equations.EquationError:
        return rows or []
    return [{"name": n, "value": have.get(n)} for n in names]


# ============================================================================ callbacks
@callback(Output("dl-list", "data"), State("editor", "value"), Input("dl-lib", "data"),
          State("panel-tabs", "data"), Input(VIEW, "data"), prevent_initial_call=True)
def list_rows(text, lib, tab, _view):
    """The deck's distributions, then the library's (a library change is listed even while
    the tab is closed: the Bateman tab adds decay sources from elsewhere)."""
    if tab != "Sources" and ctx.triggered_id != "dl-lib":
        raise PreventUpdate
    return _rows(text, lib)


@callback(Output("dl-names", "children"), Input("dl-list", "data"), prevent_initial_call=True)
def names(rows):
    """The distributions the SDEF fields offer: the deck's only (a library one is added to
    the deck first, with "Add to Deck")."""
    return [html.Option(value=r["name"].split(" · ")[0], label=f"{r['name']} · {r['type']}")
            for r in rows or [] if r["origin"] == "deck"]


@callback(Output("dl-sel", "data"), Output("dl-edit", "disabled"),
          Output("dl-add", "disabled"), Output("dl-del", "disabled"),
          Output("dl-list", "selected_rows"),
          Input("dl-list", "selected_row_ids"), Input("dl-list", "data"),
          State("dl-sel", "data"), prevent_initial_call=True)
def select(picked, rows, sel):
    """The distribution picked by its row's radio button (the right-hand table shows it),
    and what can be done with it; the radio follows it when the list changes."""
    if ctx.triggered[0]["prop_id"].endswith("selected_row_ids"):
        sel = (picked or [None])[0]
    rows = rows or []
    ids = [r["id"] for r in rows]
    if sel not in ids:
        sel = None
    lib = bool(sel and sel.startswith("lib:"))
    pos = [ids.index(sel)] if sel else []
    return sel, not sel or _decay_of(sel) is not None, not lib, not sel, pos

# ---- opening the editor: its fields from a recipe
fields = ["dl-name", "dl-si-from", "dl-si-opt", "dl-lo", "dl-hi", "dl-count", "dl-spacing",
          "dl-shortcut", "dl-sp-from", "dl-sp-eq", "dl-sp-var", "dl-fn", "dl-sb-from",
          "dl-sb-eq", "dl-sb-var", "dl-sb-fn"]


def _fn_rows(fn, values=None, have=None):
    """The parameter rows of MCNP function ``fn``: its parameters (a, b …) with ``values``
    in order, else the ones in ``have`` by name, else their defaults."""
    spec = functions.FUNCTIONS.get(int(fn), ("", "", [], "", ""))[2] if fn is not None else []
    have = have or {}
    vals = list(values or [])
    return [{"name": k, "value": vals[i] if i < len(vals) and vals[i] is not None
             else have.get(k, d)} for i, (k, d) in enumerate(spec)]


@callback(*[Output(f, "value") for f in fields],
          Output("dl-sp-params", "data"), Output("dl-sb-params", "data"),
          Output("dl-editing", "data"), Output("dl-editor", "style"),
          Output("dl-ed-title", "children"),
          Output("dl-kind", "value"), Output("dl-ds-on", "value"),
          Output("dl-ds-for", "value"), Output("dl-ds-form", "value"),
          Output("dl-ds-rows", "data", allow_duplicate=True),
          Input("dl-new", "n_clicks"), Input("dl-edit", "n_clicks"),
          Input("dl-close", "n_clicks"),
          State("dl-sel", "data"), State("editor", "value"),
          prevent_initial_call=True)
def open_editor(_new, _edit, _close, sel, text):
    """Open the distribution editor (new, or the picked one: a DS opens as one) or close
    it."""
    trig = ctx.triggered_id
    ds_keep = [no_update] * 5
    if trig == "dl-close":
        return [no_update] * len(fields) + [no_update, no_update, None, HIDE, None] + ds_keep
    kind, _, key = (sel or "").partition(":")
    ds = dependent.from_deck(text, int(key)) if trig == "dl-edit" and kind == "deck" else None
    if ds is not None:
        name = distributions.deck_names(text).get(int(key), "")
        r = distributions.blank()
        vals = [name, r["si_from"], r["si_opt"], r["lo"], r["hi"], r["count"], r["spacing"],
                [], r["sp_from"], "", "x", r.get("fn", -3), r["sb_from"], "", "x",
                r.get("sb_fn", -21)]
        return vals + [[], [], {"kind": "deck", "key": key, "recipe0": r, "ds": True},
                       {"display": "block"}, f"Editing D{key} (DS)", "ds", ds["on"],
                       ds["for"], ds["form"], ds["rows"]]
    if trig == "dl-new":
        r, name, origin = distributions.blank(), "", {"kind": "new"}
    else:
        r, name, why = _recipe_of(sel, text)
        if r is None:
            raise PreventUpdate
        r = {**distributions.blank(), **r}
        kind, _, key = sel.partition(":")
        origin = {"kind": kind, "key": key}
    fn, sb_fn = r.get("fn", -3), r.get("sb_fn", -21)
    sp_fn = r["sp_from"] == "function"
    sbf = r["sb_from"] == "function"
    vals = [name, r["si_from"], r["si_opt"], r["lo"], r["hi"], r["count"], r["spacing"],
            ["on"] if r.get("shortcut") else [], r["sp_from"],
            functions.FUNCTIONS[int(fn)][3] if sp_fn else (r.get("latex") or ""),
            functions.FUNCTIONS[int(fn)][4] if sp_fn else (r.get("var") or "x"), fn,
            r["sb_from"],
            functions.FUNCTIONS[int(sb_fn)][3] if sbf else (r.get("sb_latex") or ""),
            functions.FUNCTIONS[int(sb_fn)][4] if sbf else (r.get("sb_var") or "x"), sb_fn]
    sp_par = (_fn_rows(fn, r.get("fn_params")) if sp_fn else
              [{"name": k, "value": v} for k, v in (r.get("params") or {}).items()])
    sb_par = (_fn_rows(sb_fn, r.get("sb_fn_params")) if sbf else
              [{"name": k, "value": v} for k, v in (r.get("sb_params") or {}).items()])
    title = ("New distribution" if origin["kind"] == "new" else
             f"Editing D{origin['key']}" if origin["kind"] == "deck" else
             f"Editing {origin['key']}")
    return vals + [sp_par, sb_par, {**origin, "recipe0": r}, {"display": "block"}, title,
                   "indep", no_update, no_update, no_update, no_update]


# ---- DS: a distribution that depends on another variable
@callback(Output("dl-ds-block", "style"), Output("dl-indep-block", "style"),
          Output("dl-cell-block", "style"), Output("dl-save", "disabled"),
          Input("dl-kind", "value"))
def ds_kind(kind):
    """Independent (SI / SP / SB), dependent (DS) or within a cell; a DS names the deck's
    other distributions and a cell's sampling is the deck's cell, so neither is saved to
    the library."""
    return (None if kind == "ds" else HIDE), (None if kind == "indep" else HIDE), \
        (None if kind == "cell" else HIDE), kind in ("ds", "cell")


@callback(Output("dl-ds-rows", "columns"), Output("dl-ds-rows", "dropdown"),
          Output("dl-ds-rows", "data", allow_duplicate=True),
          Input("dl-ds-form", "value"), Input("dl-ds-on", "value"),
          Input("dl-ds-addrow", "n_clicks"), Input("dl-ds-rows", "data_timestamp"),
          State("dl-ds-rows", "data"), State("editor", "value"), State("dl-editing", "data"),
          prevent_initial_call=True)
def ds_table(form, on, _add, _ts, rows, text, editing):
    """The rows as the form wants them: a bin number (S, H, L), a value of the variable it
    depends on (Q: up to it; T: equal to it), then a distribution of the deck (S, Q) or a
    value (H, L, T)."""
    rows = [dict(r) for r in rows or []]
    if ctx.triggered_id == "dl-ds-addrow":
        rows.append({"when": "", "then": ""})
    numbered = form in ("S", "H", "L")
    if numbered:
        for k, r in enumerate(rows, 1):
            r["when"] = str(k)
    when = {"S": f"{on} bin", "H": f"{on} bin", "L": f"{on} bin / value",
            "Q": f"{on} up to", "T": f"{on} equal to"}[form]
    then = {"S": "Distribution", "Q": "Distribution", "H": "Value", "L": "Value",
            "T": "Value"}[form]
    dist = form in dependent.DIST_FORMS
    cols = [{"name": when, "id": "when", "editable": not numbered},
            {"name": then, "id": "then", "editable": True,
             **({"presentation": "dropdown"} if dist else {})}]
    own = int(editing["key"]) if editing and editing.get("kind") == "deck" else None
    names = distributions.deck_names(text)
    try:
        have = sorted(sdef.read(text or "").dists)
    except Exception:                                    # noqa: BLE001 - mid-edit
        have = []
    opts = ([{"label": "D0 · MCNP's default", "value": "D0"}] if form == "Q" else []) + [
        {"label": f"D{k}" + (f" · {names[k]}" if k in names else ""), "value": f"D{k}"}
        for k in have if k != own]
    return cols, ({"then": {"options": opts, "clearable": False}} if dist else {}), \
        (rows if numbered or ctx.triggered_id == "dl-ds-addrow" else no_update)


@callback(Output("dl-ds-recipe", "data"), Output("dl-ds-note", "children"),
          Output("dl-ds-sdef", "children"),
          Input("dl-ds-form", "value"), Input("dl-ds-on", "value"),
          Input("dl-ds-for", "value"), Input("dl-ds-rows", "data"),
          Input("dl-kind", "value"), State("editor", "value"), State("dl-editing", "data"), prevent_initial_call=True)
def ds_recipe(form, on, var, rows, kind, text, editing):
    """The DS recipe, what is wrong with it, and how SDEF will name it."""
    if kind != "ds":
        return None, "", ""
    r = {"kind": "ds", "form": form, "on": on, "for": var, "rows": rows or []}
    n = _target_n(editing, None, text)
    probs = dependent.check(r, text, n)
    if var == on:
        probs.append(f"{var} can't depend on itself")
    note = (html.Div([html.Div(f"✕ {p}", className="err") for p in probs]) if probs else
            f"MCNP samples {on} first, then {var} " + {
                "S": f"from the distribution given for {on}'s bin",
                "Q": f"from the distribution of the first range {on} falls in",
                "H": f"between the values given for {on}'s bin (interpolated like {on})",
                "L": f"as the value given for {on}'s bin",
                "T": f"as the value given for that {on} (else its default)"}[form] + ".")
    return r, note, f"SDEF {var}=F{on}=D{n}"


@callback(Output("dl-sp-eq", "value", allow_duplicate=True),
          Output("dl-sp-var", "value", allow_duplicate=True),
          Output("dl-sp-params", "data", allow_duplicate=True),
          Output("dl-fn", "value", allow_duplicate=True),
          Input("dl-sp-preset", "value"), prevent_initial_call=True)
def preset(i):
    """An equation preset into the SP equation."""
    if i is None:
        raise PreventUpdate
    label, latex, var, params = distributions.PRESETS[int(i)]
    fn = next((k for k, v in functions.FUNCTIONS.items() if v[3] == latex), no_update)
    return latex, var, [{"name": k, "value": v} for k, v in params.items()], fn


@callback(Output("dl-sb-eq", "value", allow_duplicate=True),
          Output("dl-sb-var", "value", allow_duplicate=True),
          Output("dl-sb-params", "data", allow_duplicate=True),
          Input("dl-sb-preset", "value"), prevent_initial_call=True)
def sb_preset(i):
    """An equation preset into the SB (bias) equation."""
    if i is None:
        raise PreventUpdate
    label, latex, var, params = distributions.PRESETS[int(i)]
    return latex, var, [{"name": k, "value": v} for k, v in params.items()]


@callback(Output("dl-sp-eq", "value", allow_duplicate=True),
          Output("dl-sp-var", "value", allow_duplicate=True),
          Output("dl-sp-params", "data", allow_duplicate=True),
          Input("dl-fn", "value"), Input("dl-sp-from", "value"), State("dl-editing", "data"),
          prevent_initial_call=True)
def fn_defaults(f, frm, editing):
    """An MCNP function picked: its density in the equation box (to read) and its
    parameters, at their defaults, in the parameter table."""
    if f is None or frm != "function" or not editing:
        raise PreventUpdate
    r0 = (editing or {}).get("recipe0") or {}
    if r0.get("sp_from") == "function" and r0.get("fn") == f and \
            ctx.triggered_id == "dl-sp-from":
        raise PreventUpdate                     # the editor just opened with its own
    _n, _v, _p, latex, var = functions.FUNCTIONS[int(f)]
    return latex, var, _fn_rows(f)


@callback(Output("dl-sb-eq", "value", allow_duplicate=True),
          Output("dl-sb-var", "value", allow_duplicate=True),
          Output("dl-sb-params", "data", allow_duplicate=True),
          Input("dl-sb-fn", "value"), Input("dl-sb-from", "value"),
          State("dl-editing", "data"), prevent_initial_call=True)
def sb_fn_defaults(f, frm, editing):
    """The same for the bias (SB) function."""
    if f is None or frm != "function" or not editing:
        raise PreventUpdate
    r0 = (editing or {}).get("recipe0") or {}
    if r0.get("sb_from") == "function" and r0.get("sb_fn") == f and \
            ctx.triggered_id == "dl-sb-from":
        raise PreventUpdate
    _n, _v, _p, latex, var = functions.FUNCTIONS[int(f)]
    return latex, var, _fn_rows(f)


# ---- the recipe from the fields (and the typed table columns)
@callback(Output("dl-recipe", "data"), Output("dl-sp-params", "data", allow_duplicate=True),
          Output("dl-sb-params", "data", allow_duplicate=True),
          Output("dl-spaced-row", "style"), Output("dl-si-opt-row", "style"),
          Output("dl-sp-eq-row", "style"), Output("dl-fn-row", "style"),
          Output("dl-sb-eq-row", "style"), Output("dl-sb-fn-row", "style"),
          Output("dl-count-unit", "children"), Output("dl-sp-eqbox", "className"),
          Output("dl-sb-eqbox", "className"),
          *[Input(f, "value") for f in fields[1:]],
          Input("dl-sp-params", "data"), Input("dl-sb-params", "data"),
          Input("dl-values", "data_timestamp"), Input("dl-editing", "data"),
          State("dl-values", "data"), State("dl-recipe", "data"),
          prevent_initial_call=True)
def recipe(si_from, si_opt, lo, hi, count, spacing, shortcut, sp_from, sp_eq, sp_var, fn,
           sb_from, sb_eq, sb_var, sb_fn, sp_par, sb_par, _ts, editing, table, old):
    """The recipe the editor's fields make (an MCNP function's parameters come from the
    parameter table, like an equation's)."""
    if not editing:
        return (None,) + (no_update,) * 2 + (HIDE,) * 6 + ("bins", no_update, no_update)
    by_sp = {p["name"]: p.get("value") for p in sp_par or []}
    by_sb = {p["name"]: p.get("value") for p in sb_par or []}
    fa = [by_sp.get(k, d) for k, d in functions.FUNCTIONS[int(fn)][2]] if fn is not None \
        else []
    sba = [by_sb.get(k, d) for k, d in functions.FUNCTIONS[int(sb_fn)][2]] \
        if sb_fn is not None else []
    r = {**distributions.blank(), **(old or editing.get("recipe0") or {})}
    r.update(si_from=si_from, si_opt=si_opt, lo=lo, hi=hi, count=count, spacing=spacing,
             shortcut=bool(shortcut), sp_from=sp_from, latex=sp_eq or "",
             var=(sp_var or "").strip(), fn=fn, fn_params=[x for x in fa
                                                           if x not in (None, "")],
             sb_from=sb_from, sb_latex=sb_eq or "", sb_var=(sb_var or "").strip(),
             sb_fn=sb_fn, sb_fn_params=[x for x in sba if x not in (None, "")])
    prev = old or editing.get("recipe0") or {}
    for key, frm, attr in (("si_values", "si_from", "si"), ("sp_values", "sp_from", "sp"),
                           ("sb_values", "sb_from", "sb")):
        if r.get(frm) == "typed" and prev.get(frm) != "typed" and not r.get(key):
            try:                                # start from what it was
                got = getattr(distributions.build(prev), attr) or []
                r[key] = [distributions.fmt_number(x) for x in got]
            except (distributions.DistError, equations.EquationError, ValueError, TypeError):
                pass
    if ctx.triggered_id == "dl-values" and table is not None:
        for col, key, frm in (("si", "si_values", "si_from"), ("sp", "sp_values", "sp_from"),
                              ("sb", "sb_values", "sb_from")):
            if r.get(frm) == "typed":
                r[key] = [str(row.get(col)).strip() for row in table
                          if str(row.get(col) or "").strip() != ""]
    sp_rows = (_params(r["latex"], r["var"], sp_par) if sp_from == "equation" else
               _fn_rows(fn, None, by_sp) if sp_from == "function" else sp_par)
    sb_rows = (_params(r["sb_latex"], r["sb_var"], sb_par) if sb_from == "equation" else
               _fn_rows(sb_fn, None, by_sb) if sb_from == "function" else sb_par)
    if sp_from == "equation":
        r["params"] = {p["name"]: p["value"] for p in sp_rows or []
                       if p.get("value") not in (None, "")}
    if sb_from == "equation":
        r["sb_params"] = {p["name"]: p["value"] for p in sb_rows or []
                          if p.get("value") not in (None, "")}
    show = lambda on: None if on else HIDE           # noqa: E731
    box = lambda f: "dl-eqbox" + (" dl-fnmode" if f == "function" else "")   # noqa: E731
    return (r, sp_rows if sp_rows != sp_par else no_update,
            sb_rows if sb_rows != sb_par else no_update,
            show(si_from == "spaced"), show(si_from != "none"),
            show(sp_from in ("equation", "function")), show(sp_from == "function"),
            show(sb_from in ("equation", "function")), show(sb_from == "function"),
            "bins" if si_opt == "H" else "points", box(sp_from), box(sb_from))


# ---- what the right side, the plot and the card show
@callback(Output("dl-values", "data"), Output("dl-values", "columns"),
          Output("dl-detail", "children"), Output("dl-plot", "figure"),
          Output("dl-plot", "style"), Output("dl-card", "children"),
          Output("dl-err", "children"), Output("dl-write", "children"),
          Output("dl-paste-hint", "style"),
          Input("dl-sel", "data"), Input("dl-recipe", "data"), State("editor", "value"),
          State("dl-editing", "data"), State("dl-name", "value"), Input(VIEW, "data"),
          Input("dl-ds-recipe", "data"), Input("dl-kind", "value"), prevent_initial_call=True)
def view(sel, rec, text, editing, name, _view, ds, kind):
    """The picked distribution (or the recipe being edited): its values, curve and cards
    (a DS: its cards and what it does; within a cell: its own block says)."""
    if editing and kind == "cell":
        return ([], _value_columns(None, False), "", no_update, HIDE, None, None,
                "Write to the deck", HIDE)
    if editing and kind == "ds" and ds:
        n = _target_n(editing, sel, text)
        return ([], _value_columns(None, False), dependent.describe(ds), no_update, HIDE,
                card_preview(dependent.cards(ds, n, name or ""), limit=14,
                             title="Its cards (as written)"), None,
                f"Write to the deck as D{n}", HIDE)
    kind_, _, key = (sel or "").partition(":")
    dk = None if editing else _decay_of(sel)
    if dk is not None:
        rows, detail, fig, card = _decay_view(dk)
        return (rows, DECAY_COLUMNS, detail, fig, {"display": "block"}, card, None,
                no_update, HIDE)
    if not editing and kind_ == "deck":
        d = dependent.from_deck(text, int(key))
        if d is not None:
            return ([], _value_columns(None, False), dependent.describe(d), no_update, HIDE,
                    _card(_deck_lines(text, int(key))), None, no_update, HIDE)
    if editing and rec:
        r, nm = rec, name or ""
    else:
        r, nm, why = _recipe_of(sel, text)
        if r is None:
            if sel and sel.startswith("deck:"):
                n = int(sel.split(":")[1])
                lines = _deck_lines(text, n)
                return ([], _value_columns(None, False), why, no_update, HIDE,
                        _card(lines), None, no_update, HIDE)
            return [], _value_columns(None, False), "Pick a distribution, or New.", \
                no_update, HIDE, None, None, no_update, HIDE
    n = _target_n(editing, sel, text)
    try:
        b = distributions.build(r)
        err = None
    except (distributions.DistError, equations.EquationError, ValueError, TypeError) as e:
        b, err = None, html.Span(f"✕ {e}", className="err")
    rows = _value_rows(r, b, bool(editing))
    cols = _value_columns(r, bool(editing))
    if b is None:
        return rows, cols, None, no_update, HIDE, None, err, f"Write to the deck as D{n}", \
            (None if editing else HIDE)
    detail = distributions.describe(b) + (" · normalized" if b.sp is not None else "")
    card = distributions.cards(b, n, nm)
    typed = r.get("si_from") == "typed" or r.get("sp_from") == "typed" or \
        r.get("sb_from") == "typed"
    used = _used(text).get(n) if not (editing and editing.get("kind") != "deck") else ""
    var = used or (r.get("var") if r.get("sp_from") == "equation" else "")
    return (rows, cols, detail, _figure(b, var), {"display": "block"},
            card_preview(card, limit=14, title="Its cards" + (" (as written)" if editing else "")),
            err, f"Write to the deck as D{n}", (None if editing and typed else HIDE))


def _target_n(editing, sel, text):
    if editing and editing.get("kind") == "deck":
        return int(editing["key"])
    if not editing and sel and sel.startswith("deck:"):
        return int(sel.split(":")[1])
    return distributions.free_number(text)


# ---- writing and saving
@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("dl-msg", "children"), Output("dl-lib", "data"),
          Output("dl-editing", "data", allow_duplicate=True),
          Input("dl-write", "n_clicks"), Input("dl-save", "n_clicks"),
          Input("dl-add", "n_clicks"), Input("dl-del", "n_clicks"),
          Input("dl-confirm", "submit_n_clicks"),
          State("dl-recipe", "data"), State("dl-editing", "data"),
          State("dl-name", "value"), State("dl-sel", "data"), State("editor", "value"),
          State("dl-lib", "data"), State("dl-ds-recipe", "data"), State("dl-kind", "value"),
          State("dl-cell", "value"), prevent_initial_call=True)
def act(_w, _s, _a, _d, _ok, rec, editing, name, sel, text, lib, ds_rec, kind, cell):
    """Write the distribution to the deck, save it to the library, add the picked one, or
    delete it."""
    trig = ctx.triggered_id
    text = text or ""
    try:
        if trig == "dl-del":
            if not sel:
                raise PreventUpdate
            kind, _, key = sel.partition(":")
            if kind == "lib":
                library.delete("distribution", key)
                return no_update, f"Deleted {key} from the library", (lib or 0) + 1, no_update
            n = int(key)
            used = sdef.read(text).serves.get(n)
            if used:
                raise ValueError(f"D{n} is used by {used}: change that first")
            return {"text": distributions.remove(text, n), "message": f"Removed D{n}"}, \
                f"Removed D{n}", no_update, no_update
        if trig in ("dl-add", "dl-confirm") and _decay_of(sel) is not None:
            return _add_decay(trig, sel, text) + (no_update, no_update)
        if trig == "dl-add":
            r, nm, _why = _recipe_of(sel, text)
            if r is None:
                raise PreventUpdate
            n = distributions.free_number(text)
            new = distributions.write(text, n, distributions.cards(distributions.build(r), n, nm))
            return {"text": new, "message": f"{nm} → D{n}"}, f"Added as D{n}", no_update, \
                no_update
        if kind == "cell" and trig == "dl-write" and editing:
            from ..source import cellsample
            if cell is None:
                raise ValueError("pick a cell")
            new, p = cellsample.write(text, int(cell), name or f"cell {cell}")
            nums = cellsample.numbers(new)
            return ({"text": new, "message": f"Positions uniform in cell {cell} ({p.shape}): "
                     + ", ".join(f"D{n}" for n in nums)},
                    "Written as " + ", ".join(f"D{n}" for n in nums), no_update,
                    {**editing, "kind": "deck", "key": str(nums[0])} if nums else no_update)
        if ds_rec and kind == "ds" and trig == "dl-write":
            n = _target_n(editing, sel, text)
            probs = dependent.check(ds_rec, text, n)
            if ds_rec.get("for") == ds_rec.get("on"):
                probs.append("a variable can't depend on itself")
            if probs:
                raise ValueError(probs[0])
            new = distributions.write(distributions.remove(text, n), n,
                                      dependent.cards(ds_rec, n, name or ""))
            new = dependent.link(new, ds_rec["for"], ds_rec["on"], n)
            return {"text": new, "message": f"D{n} (DS) written; SDEF {ds_rec['for']}="
                                            f"F{ds_rec['on']}=D{n}"}, \
                f"Written as D{n}", no_update, {**editing, "kind": "deck", "key": str(n)}
        if not rec:
            raise PreventUpdate
        b = distributions.build(rec)
        if trig == "dl-save":
            saved = library.save_distribution({"name": name, "recipe": rec})
            return no_update, f"Saved {saved} to the library", (lib or 0) + 1, \
                {**editing, "kind": "lib", "key": saved}
        n = _target_n(editing, sel, text)
        new = distributions.write(text, n, distributions.cards(b, n, name or ""))
        return {"text": new, "message": f"D{n} written" + (f" ({name})" if name else "")}, \
            f"Written as D{n}", no_update, {**editing, "kind": "deck", "key": str(n)}
    except (ValueError, KeyError, equations.EquationError) as e:
        return no_update, html.Span(f"✕ {e}", className="err"), no_update, no_update


def _add_decay(trig, sel, text):
    """(card-edit, message) for Add to Deck of a decay source: the SDEF's PAR and ERG (and
    WGT) set from it, after asking (set_props: the dialog) when the SDEF has its own."""
    from dash import set_props
    from ..source import decay, sdefedit
    d, key = _decay_of(sel), sel.partition(":")[2]
    own = {k for k, _v in sdefedit.pairs(text) if k in ("PAR", "ERG")}
    if trig == "dl-add" and own and decay.TAG not in text:
        set_props("dl-confirm", {"displayed": True, "message":
                  f"Replace the SDEF's {' and '.join(sorted(own))} (and the distributions "
                  f"only they use) with the decay source {key}? Where particles start "
                  "stays as it is."})
        return no_update, ""
    new = decay.write_components(text, d["components"], d.get("note"), bool(d.get("wgt")))
    return ({"text": new, "message": f"Decay source {key} written to the SDEF"},
            f"{key}: PAR, ERG" + (", WGT" if d.get("wgt") else "") + " set on the SDEF")


def _used(text):
    try:
        return sdef.read(text or "").serves
    except Exception:                               # noqa: BLE001 - mid-edit
        return {}


def _deck_lines(text, n):
    from .. import deck
    b = deck.syntax.blocks(text or "")
    if b.data is None:
        return []
    rows = sorted({i for c in deck.syntax.cards(b.lines, *b.data)
                   if c.name in distributions.DIST_CARDS + ("DS",) and c.number == n and not c.particles
                   for i in range(c.start, c.end + 1)})
    return [b.lines[i] for i in rows]


def _card(lines):
    return card_preview(lines, title="Its cards") if lines else None


# ============================================================================ uniform in a cell
@callback(Output("dl-cell", "options"), Output("dl-cell-drawn", "data"),
          State("editor", "value"), Input(VIEW, "data"), Input("dl-kind", "value"),
          State("dl-cell-drawn", "data"), prevent_initial_call=True)
@drawn.view
def cell_options(text, _view, _kind):
    """The deck's real-world cells (a cell inside a universe has its universe's
    coordinates), the graveyard (importance 0) left out."""
    from .. import deck
    out = []
    for c in deck.parse(text or "").get("cells", []):
        if c.get("universe") or c.get("imp0"):
            continue
        lab = f"cell {c['id']} · " + (f"M{c['mat']}" if c.get("mat") else "void")
        if c.get("comment"):
            lab += f" · {c['comment']}"
        out.append({"label": lab, "value": c["id"]})
    return out


@callback(Output("dl-cell-plan", "children"), Output("dl-cell-cards", "children"),
          Input("dl-cell", "value"), Input("dl-name", "value"), State("editor", "value"),
          prevent_initial_call=True)
def cell_plan(cell, name, text):
    """How the picked cell is sampled, and the cards."""
    from ..source import cellsample
    if cell is None:
        return "", None
    try:
        new, p = cellsample.write(text or "", int(cell), name or f"cell {cell}")
    except ValueError as err:
        return html.Span(f"✕ {err}", className="err"), None
    lines = [ln for ln in _written(new, cellsample.TAG)]
    info = [html.Div(p.note[:1].upper() + p.note[1:] + ".")]
    if p.volume:
        info.append(html.Div(f"Volume {p.volume:.6g} cm³"
                             + ("" if p.shape != "cell" else " (estimated from the geometry)")
                             + (f" · {100 * p.efficiency:.3g} % of the sampled box is the "
                                "cell" if p.shape == "cell" and p.efficiency else "")))
    return info, card_preview(lines, limit=10, keep_end=2, title="What it writes")


def _written(text, tag):
    import re
    lines = text.splitlines()
    k = next((i for i, ln in enumerate(lines) if tag in ln), None)
    if k is None:
        return []
    j = k + 1
    while j < len(lines) and (re.match(r"(?i)^ {0,4}c   ", lines[j])
                              or re.match(r"(?i)^ {0,4}sdef\b", lines[j])
                              or re.match(r"(?i)^ {0,4}(si|sp|sb|ds|sc)\d+\b", lines[j])
                              or re.match(r"^ {5}", lines[j])):
        j += 1
    return lines[k:j]
