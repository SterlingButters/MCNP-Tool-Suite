"""The Parameterization tab: placeholders ``{name}`` in the deck, groups of values that
change together, and the decks generated for every case (``deck/study.py``)."""
from __future__ import annotations

from dash import Input, Output, State, callback, ctx, dcc, html, no_update

from .. import deck
from ..deck import study
from ..ui.widgets import GLYPH, HIDE, MISSING, SHOW, WARN, field, num, section, table

TAB = "Parameterization"
VIEW = f"view-{TAB}"                # (app.py: set while the tab is open)


def panel():
    """The Parameterization tab."""
    return html.Div([
        section("Placeholders", table(
            "ph-table", row_selectable="single", selected_rows=[],
            columns=[{"name": "Name", "id": "label"}, {"name": "Lines", "id": "lines"},
                     {"name": "Defined as", "id": "defined"}],
            style_data_conditional=[
                {"if": {"filter_query": '{defined} contains "✕"', "column_id": "defined"},
                 "color": MISSING},
                {"if": {"filter_query": '{defined} contains "⚠"', "column_id": "defined"},
                 "color": WARN}]),
            html.Div([
                dcc.Dropdown(id="ph-where", value="new", clearable=False,
                             options=[{"label": "new group", "value": "new"},
                                      {"label": "derived value (expression)",
                                       "value": "derived"}],
                             searchable=False, className="grow"),
                dcc.Input(id="ph-expr", placeholder="expression, e.g. 4/3*pi*{r}**3",
                          className="grow mono", style=HIDE),
                html.Button("Define", id="ph-define", className="primary", disabled=True),
                html.Button("Remove", id="ph-undefine", disabled=True),
            ], className="row top-gap"),
            html.P("Type {name} anywhere in the deck to make a placeholder; {name:.4e} formats a "
                   "number. Parameters in one group change together, row by row; groups "
                   "combine as all permutations.", className="hint")),
        section("Group", html.Div([
            dcc.Dropdown(id="grp-select", options=[], clearable=False, searchable=False,
                         className="grow", placeholder="no groups yet"),
            html.Button("Add row", id="grp-add-row"),
        ], className="row"),
            table("grp-table", editable=True, row_deletable=True, columns=[],
                  style_cell_conditional=[{"if": {"column_id": "case"}, "fontWeight": 500}]),
            html.Details([
                html.Summary("Fill a column"),
                html.Div([
                    dcc.Dropdown(id="grp-fill-param", options=[], clearable=False,
                                 searchable=False, className="material"),
                    dcc.RadioItems(id="grp-fill-spacing", inline=True, className="segmented",
                                   options=[{"label": "linear", "value": "linear"},
                                            {"label": "log", "value": "log"},
                                            {"label": "list", "value": "list"}], value="linear"),
                ], className="row wrap top-gap"),
                html.Div([
                    field("From", num("grp-fill-start", debounce=False)),
                    field("To", num("grp-fill-stop", debounce=False)),
                    field("Count", num("grp-fill-count", min=1, step=1, value=5, debounce=False)),
                ], id="grp-fill-range", className="row wrap"),
                dcc.Input(id="grp-fill-list", placeholder="values, space or comma separated",
                          className="grow mono full", style=HIDE),
                html.Button("Fill", id="grp-fill-go", className="top-gap"),
            ], className="fill"),
            id="grp-section", style=HIDE),
        section("Decks", html.Div(id="study-summary"),
                dcc.Dropdown(id="study-preview", options=[], clearable=False, searchable=True,
                             placeholder="Preview case", className="top-gap"),
                html.Div(id="study-changes"),
                html.Div([
                    field("File names", dcc.Input(id="study-pattern", debounce=False,
                                                   className="mono pattern",
                                                   placeholder=study.DEFAULT_PATTERN)),
                    html.Button("Generate decks", id="study-generate", className="primary",
                                disabled=True),
                ], className="row bottom top-gap"),
                html.Div(id="study-gen-message", className="hint"),
                id="study-decks", style=HIDE),
        dcc.Store(id="study-focus"),                 # the group an edit made or changed
        dcc.Download(id="download-study"),
    ], id=f"panel-{TAB}", className="panel")


def rendered(text: str, preview) -> str:
    """The deck as case ``preview`` renders it (the text itself when there is no study)."""
    if "{" not in text:
        return text
    values, _ = _case_values(text, preview)
    return study.render(text, values)[0]


def deck_model(text, preview) -> dict:
    """The deck as the tabs read it: case ``preview`` rendered and parsed (``deck.parse``:
    once per text; shared, so read only). Edits always go to the template text."""
    return deck.parse(rendered(text or "", preview))


# --------------------------------------------------------------------------- edits
# (dispatch, the app's single writer, listens to these for this tab and calls ``edit``)
EDIT_INPUTS = dict(ph_define=Input("ph-define", "n_clicks"),
                   ph_undefine=Input("ph-undefine", "n_clicks"),
                   grp_edit=Input("grp-table", "data_timestamp"),
                   grp_add=Input("grp-add-row", "n_clicks"),
                   grp_fill=Input("grp-fill-go", "n_clicks"),
                   pattern_go=Input("study-pattern", "n_submit"))
EDIT_STATE = dict(ph_sel=State("ph-table", "selected_row_ids"), ph_where=State("ph-where", "value"),
                  ph_expr=State("ph-expr", "value"), grp=State("grp-select", "value"),
                  grp_rows=State("grp-table", "data"), fill_param=State("grp-fill-param", "value"),
                  fill_spacing=State("grp-fill-spacing", "value"),
                  fill_start=State("grp-fill-start", "value"),
                  fill_stop=State("grp-fill-stop", "value"),
                  fill_count=State("grp-fill-count", "value"),
                  fill_list=State("grp-fill-list", "value"), pattern=State("study-pattern", "value"))


def edit(trig, prop, text, v):
    """The deck after this tab's edit ``trig`` (dispatch's outputs, by name), or None
    when the edit isn't this tab's."""
    if trig not in STUDY_TRIGGERS:
        return None
    new, msg, focus = study_edit(text, trig, v)
    return {"text": new, "message": msg} | ({"focus": focus} if focus else {})


def study_edit(text: str, trig: str, s: dict) -> tuple[str, str, str | None]:
    """(new text, message, group to focus)."""
    name = (s["ph_sel"] or [None])[0]
    if trig == "ph-define":
        if not name:
            raise ValueError("select a placeholder first")
        new, focus = study.define(text, name, s["ph_where"] or "new", s["ph_expr"] or "")
        where = {"new": "a new group", "derived": "a derived value"}.get(s["ph_where"], s["ph_where"])
        return new, f"{{{name}}} → {where}", focus
    if trig == "ph-undefine":
        if not name:
            raise ValueError("select a placeholder first")
        return study.undefine(text, name), f"removed the definition of {{{name}}}", None
    group = s["grp"]
    if trig == "grp-table":
        return study.set_rows(text, group, s["grp_rows"] or []), f"{group} updated", None
    if trig == "grp-add-row":
        return study.add_row(text, group), f"{group}: row added", None
    if trig == "grp-fill-go":
        new = study.fill(text, group, s["fill_param"], s["fill_spacing"], s["fill_start"],
                         s["fill_stop"], s["fill_count"], s["fill_list"])
        return new, f"{group}: filled {{{s['fill_param']}}}", None
    if trig == "study-pattern":
        return study.set_pattern(text, s["pattern"]), "file-name pattern set", None
    raise ValueError(f"unknown study action {trig}")


STUDY_TRIGGERS = {"ph-define", "ph-undefine", "grp-table", "grp-add-row", "grp-fill-go",
                  "study-pattern"}


def _case_values(text: str, n) -> tuple[dict, "study.Case | None"]:
    st = study.parse(text)
    if not st.groups:
        return {}, None
    n = n if isinstance(n, int) and 1 <= n <= st.count() else 1
    cs = study.cases(st, limit=n)
    return (cs[-1].values, cs[-1]) if cs else ({}, None)


def _defined_as(st: "study.Study", name: str) -> str:
    g = st.group_of(name)
    if g:
        return f"{g.name} · {len(g.rows)} row{'s' if len(g.rows) != 1 else ''}"
    expr = dict(st.derived).get(name)
    return f"= {expr}" if expr is not None else ""


@callback(
    Output("ph-table", "data"), Output("ph-table", "selected_rows"),
    Output("ph-where", "options"),
    Output("grp-select", "options"), Output("grp-select", "value"), Output("grp-section", "style"),
    Output("study-summary", "children"), Output("study-decks", "style"),
    Output("study-pattern", "value"), Output("study-generate", "disabled"),
    State("editor", "value"), Input("study-focus", "data"),
    State("ph-table", "selected_row_ids"), State("grp-select", "value"), Input(VIEW, "data"),
    prevent_initial_call=True)
def study_overview(text, focus, ph_sel, grp, _view):
    """The placeholders, groups and cases of the deck's study."""
    text = text or ""
    st = study.parse(text)
    found = study.placeholders(text)
    names = list(dict.fromkeys(list(found) + st.names))
    rows = []
    for n in names:
        lines = found.get(n, [])
        defined = _defined_as(st, n)
        if not lines:
            defined = f"⚠ {defined} (not used in the deck)"
        elif not defined:
            defined = "✕ no values yet"
        shown = ", ".join(map(str, lines[:6])) + (" …" if len(lines) > 6 else "")
        rows.append({"id": n, "label": "{" + n + "}", "lines": shown, "defined": defined})
    where = ([{"label": "new group", "value": "new"}]
             + [{"label": f"add to {g.name}  ({', '.join(g.params)})", "value": g.name} for g in st.groups]
             + [{"label": "derived value (expression)", "value": "derived"}])
    groups = [g.name for g in st.groups]
    if ctx.triggered_id == "study-focus" and focus in groups:
        grp_value = focus
    else:
        grp_value = grp if grp in groups else (groups[0] if groups else None)

    total = st.count()
    summary, has_errors = None, False
    if st.groups:
        sizes = " × ".join(f"{len(g.rows)}" for g in st.groups)
        cs = study.cases(st, limit=2000)
        bad = sum(1 for c in cs if c.errors)
        undefined = [n for n in found if n not in st.names]
        bits = [html.B(f"{total:,} deck{'s' if total != 1 else ''}"), html.Span(f"  = {sizes}")]
        if undefined:
            bits.append(html.Div("✕ no values for " + ", ".join("{" + u + "}" for u in undefined), className="err"))
        if bad:
            bits.append(html.Div(f"✕ {bad} case{'s' if bad != 1 else ''} with problems — see the preview", className="err"))
        if total > study.MAX_DECKS:
            bits.append(html.Div(f"✕ over the {study.MAX_DECKS:,}-deck limit", className="err"))
        summary = bits
        has_errors = bool(undefined or bad)
    keep = set(ph_sel or [])
    sel = [i for i, r in enumerate(rows) if r["id"] in keep]
    blocked = not st.groups or total == 0 or total > study.MAX_DECKS or has_errors
    pattern = st.pattern if st.pattern != study.DEFAULT_PATTERN else ""
    return (rows, sel, where, [{"label": g, "value": g} for g in groups], grp_value,
            SHOW if groups else HIDE, summary, SHOW if st.groups else HIDE, pattern, blocked)


def study_cases(text, preview, shown) -> tuple:
    """The cases to preview and the one previewed, kept up to date whether or not the tab
    is open (the preview case decides what every other tab shows): ``no_update`` for each
    that is as it was. (Called by ``app.deck_changed`` on every edit.)"""
    st = study.parse(text or "")
    cs = study.cases(st, limit=2000) if st.groups else []
    opts = []
    for c in cs:
        vals = " ".join(f"{k}={v}" for k, v in c.values.items())
        opts.append({"label": f"{c.n} · {c.label} · {vals}"[:140], "value": c.n})
    pv = preview if isinstance(preview, int) and 1 <= preview <= len(cs) else (1 if cs else None)
    return (no_update if opts == (shown or []) else opts), (no_update if pv == preview else pv)


@callback(Output("ph-expr", "style"), Output("ph-define", "disabled"),
              Output("ph-undefine", "disabled"),
              Input("ph-where", "value"), Input("ph-table", "selected_row_ids"),
              State("editor", "value"), Input(VIEW, "data"), prevent_initial_call=True)
def study_define_state(where, sel, text, _view):
    """What the Define and Remove buttons can do for the picked placeholder (again after
    each edit: Define makes Remove possible)."""
    name = (sel or [None])[0]
    defined = bool(name) and name in study.parse(text or "").names
    return ({"display": "block"} if where == "derived" else HIDE), not name, not defined


@callback(
    Output("grp-table", "data"), Output("grp-table", "columns"),
    Output("grp-fill-param", "options"), Output("grp-fill-param", "value"),
    Input("grp-select", "value"), State("editor", "value"), State("grp-fill-param", "value"),
    Input(VIEW, "data"),
    prevent_initial_call=True)
def group_table(grp, text, fill_param, _view):
    """The picked group's rows."""
    g = next((g for g in study.parse(text or "").groups if g.name == grp), None)
    if g is None:
        return [], [], [], None
    cols = [{"name": "case", "id": "case"}] + [{"name": "{" + p + "}", "id": p} for p in g.params]
    opts = [{"label": "{" + p + "}", "value": p} for p in g.params]
    return [dict(r) for r in g.rows], cols, opts, (fill_param if fill_param in g.params else g.params[0])


@callback(Output("grp-fill-range", "style"), Output("grp-fill-list", "style"),
              Input("grp-fill-spacing", "value"))
def fill_mode(spacing):
    """Fill a column from a range or a list."""
    return (HIDE, {"display": "block"}) if spacing == "list" else ({"display": "flex"}, HIDE)


@callback(Output("study-changes", "children"), Output("preview-indicator", "children"),
              Input("study-preview", "value"), State("editor", "value"), Input(VIEW, "data"), prevent_initial_call=True)
def study_case_view(n, text, _view):
    """The lines the preview case changes, and its problems."""
    text = text or ""
    values, case = _case_values(text, n)
    if case is None:
        return None, None
    body, problems = study.render(text, values)
    lines = [(i, l) for i, l in enumerate(study.template_body(text).split("\n"), start=1)
             if study.PLACEHOLDER.search(l)]
    rendered = body.split("\n")
    shown = "\n".join(f"{i:>4}  {rendered[i - 1] if i - 1 < len(rendered) else ''}" for i, _ in lines[:14])
    if len(lines) > 14:
        shown += f"\n      … {len(lines) - 14} more lines"
    issues = [("error", e) for e in case.errors + problems] + study.check_deck(body)
    out = [html.Pre(shown, className="card-preview")]
    if issues:
        out.append(html.Ul([html.Li(f"{GLYPH[l]} {m}", className={"error": "err", "warn": "warn"}.get(l, "muted"))
                            for l, m in issues[:8]], className="rx-list"))
    st = study.parse(text)
    indicator = f"previewing case {case.n} of {st.count():,} · {case.label}"
    return out, indicator


@callback(Output("download-study", "data"), Output("study-gen-message", "children"),
              Input("study-generate", "n_clicks"), State("editor", "value"),
              State("filename", "data"), prevent_initial_call=True)
def study_generate(_n, text, fname):
    """Every case's deck, in a zip file."""
    try:
        gen = study.generate(text or "")
    except ValueError as err:
        return no_update, str(err)
    stem = (fname or "study").rsplit(".", 1)[0]
    errs = {n: next(m for l, m in v if l == "error") for n, v in gen.issues.items()
            if any(l == "error" for l, _ in v)}
    if errs:
        n, first = next(iter(errs.items()))
        return no_update, (f"✕ {len(errs)} deck{'s' if len(errs) != 1 else ''} with errors, nothing "
                           f"written. First: case {n}: {first}")
    warns = len(gen.issues)
    msg = f"{len(gen.files)} decks + manifest.csv → {stem}-decks.zip"
    if warns:
        msg += f" · ⚠ {warns} with warnings"
    return dcc.send_bytes(study.zip_bytes(gen), f"{stem}-decks.zip"), msg
