"""Materials › New material: nuclides picked on the chart of nuclides (``nuclide_chart``),
their fractions, an optional decay time (daughters grown in, ``matdb.create``), saved to
the user's material library — where the Source tab's decay source can use its spectra.
"""
from __future__ import annotations

from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..materials import matdb, nuclide_chart
from ..source import decay
from ..ui.widgets import HIDE, card_preview, num, table

VIEW = "view-Materials"            # the Materials tab's view (app.py)

PARTS_COLUMNS = [{"name": "Nuclide", "id": "nuclide", "editable": True},
                 {"name": "Fraction", "id": "f", "type": "numeric", "editable": True},
                 {"name": "Half-life", "id": "hl", "editable": False}]


def editor():
    """The new-material form: the chart of nuclides to pick from, the parts, and how it is
    made."""
    return html.Div([
        html.Div("New material", className="subhead"),
        html.Div([
            html.Span("Name", className="muted"),
            dcc.Input(id="nm-name", debounce=True, className="grow",
                      placeholder="e.g. slurry 10 days"),
            html.Span("Density", className="muted"), num("nm-rho", None, "g/cm³", "90px"),
            html.Span("g/cm³", className="muted"),
        ], className="row"),
        html.Div("Click nuclides on the chart to add them (stable ones too); drag to pan, "
                 "scroll to zoom — names appear when zoomed in. Isomers: type them in the "
                 "table (Tc-99m).", className="hint"),
        html.Div([
            dcc.RadioItems(id="nm-scheme", value="mode", inline=True, className="segmented",
                           options=[{"label": lab, "value": v}
                                    for v, lab in nuclide_chart.SCHEMES]),
            html.Span("Z =", className="muted"), num("nm-z", None, "", "70px", min=0, max=100),
            html.Span("N =", className="muted"), num("nm-n", None, "", "70px", min=0, max=160),
        ], className="row wrap"),
        dcc.Graph(id="nm-chart", config={"displaylogo": False, "scrollZoom": True},
                  figure=nuclide_chart.figure()),
        html.Div([
            html.Div([
                html.Div(className="lib-head"),
                table("nm-parts", PARTS_COLUMNS, fit=True, compact=True, editable=True,
                      row_deletable=True, page_action="none"),
            ], className="lib-left"),
            html.Div(id="nm-preview", className="lib-right"),   # [head, body]
        ], className="lib-split lib-align"),
        html.Div([
            html.Div([
                dcc.RadioItems(id="nm-basis", value="a", inline=True, className="segmented",
                               options=[{"label": "atom fractions", "value": "a"},
                                        {"label": "weight fractions", "value": "w"}]),
                html.Span("(normalized)", className="muted"),
            ], className="row"),
            html.Div([
                html.Span("Decay for", className="muted"), num("nm-age", 0, "0", "80px", min=0),
                dcc.Dropdown(id="nm-age-unit", options=list(decay.TIME_UNITS), value="d",
                             clearable=False, searchable=False, className="unit"),
                html.Span("daughters grown in (ICRP-107 chains, CRAM-48); 0 = as given",
                          className="muted"),
            ], className="row wrap top-gap"),
        ], className="lib-under"),
        html.Div(id="nm-card"),
        html.Div([html.Button("Create", id="nm-create", className="primary"),
                  html.Button("Cancel", id="nm-cancel"),
                  html.Span(id="nm-msg", className="muted")], className="row top-gap"),
        dcc.Store(id="nm-view"),
    ], id="nm-editor", className="editor-card", style=HIDE)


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


def _seconds(age, unit):
    return float(age or 0) * decay.TIME_UNITS.get(unit or "s", 1.0)


def _hl(n):
    s = decay.half_life(n)
    return nuclide_chart.half_life_text(s)


@callback(Output("nm-editor", "style"), Output("nm-parts", "data", allow_duplicate=True),
          Output("nm-name", "value"), Output("nm-msg", "children", allow_duplicate=True),
          Input("nm-new", "n_clicks"), Input("nm-cancel", "n_clicks"),
          prevent_initial_call=True)
def open_close(_new, _cancel):
    """Open the new-material form or close it."""
    if ctx.triggered_id == "nm-cancel":
        return HIDE, no_update, no_update, ""
    return {"display": "block"}, [], "", ""


@callback(Output("nm-chart", "figure"), Output("nm-view", "data"),
          Input("nm-scheme", "value"), Input("nm-z", "value"), Input("nm-n", "value"),
          Input("nm-parts", "data"), Input("nm-chart", "relayoutData"),
          State("nm-view", "data"), prevent_initial_call=True)
def chart(scheme, Z, N, rows, relayout, view):
    """The chart of nuclides, coloured by the picked scheme, the parts marked."""
    trig = ctx.triggered_id
    xr, yr = (view or {}).get("x"), (view or {}).get("y")
    if trig in ("nm-z", "nm-n"):
        xr, yr = nuclide_chart.window(Z if Z not in (None, "") else None,
                                      N if N not in (None, "") else None)
    elif trig == "nm-chart":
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
            return no_update, {"x": xr, "y": yr}
    picked = [r.get("nuclide") for r in rows or [] if r.get("nuclide")]
    return nuclide_chart.figure(scheme or "mode", xr, yr, picked), {"x": xr, "y": yr}


@callback(Output("nm-parts", "data"), Input("nm-chart", "clickData"),
          State("nm-parts", "data"), prevent_initial_call=True)
def add(click, rows):
    """A nuclide clicked on the chart: added to the parts."""
    pt = ((click or {}).get("points") or [{}])[0]
    if "x" not in pt or "y" not in pt:
        raise PreventUpdate
    name = nuclide_chart.at(int(round(pt["y"])), int(round(pt["x"])))
    rows = list(rows or [])
    if not name or any(r.get("nuclide") == name for r in rows):
        raise PreventUpdate
    return rows + [{"nuclide": name, "f": 1 if not rows else None, "hl": _hl(name)}]


@callback(Output("nm-preview", "children"), Output("nm-card", "children"),
          Output("nm-create", "disabled"),
          Input("nm-parts", "data"), Input("nm-basis", "value"),
          Input("nm-age", "value"), Input("nm-age-unit", "value"),
          Input("nm-rho", "value"), Input("nm-editor", "style"))
def preview(rows, basis, age, unit, rho, style):
    """The material the parts make (after decay, if asked) and its M card."""
    if style == HIDE or not rows:
        return html.Div("No nuclides yet: click some on the chart.", className="muted"), \
            None, True
    try:
        parts = _parts(rows)
        t = _seconds(age, unit)
        comp = matdb.decay_composition(parts, basis or "a", t)
    except (ValueError, KeyError) as e:
        return html.Div(f"✕ {e}", className="err"), None, True
    m = {"rows": comp}
    act = matdb.specific_activity(m)
    top = sorted(comp, key=lambda r: -r["a"])[:12]
    head = (f"{len(comp)} nuclides" + (f" after {age:g} {unit}" if t else "")
            + (f" · {act:.4g} Bq/g" if act else " · not radioactive")
            + (f" · {act * float(rho):.4g} Bq/cm³" if act and rho else ""))
    body = html.Table([html.Tr([html.Th("Nuclide"), html.Th("atom fraction")])] + [
        html.Tr([html.Td(matdb.label(r["zaid"])), html.Td(f"{r['a']:.4e}")]) for r in top],
        className="mini-table")
    lines = ["c " + "material preview (the number is set when it is added to a deck)"]
    lines += [f"M?   {r['zaid']:>6} {r['a']:.6e}" if i == 0 else
              f"     {r['zaid']:>6} {r['a']:.6e}" for i, r in enumerate(comp)]
    return [html.Div(head, className="muted"), body], \
        card_preview(lines, limit=14, title="As an M card"), False


@callback(Output("nm-msg", "children"), Output("lib-version", "data",
                                               allow_duplicate=True),
          Output("nm-editor", "style", allow_duplicate=True),
          Output("lib-sel", "data", allow_duplicate=True),
          Input("nm-create", "n_clicks"), State("nm-name", "value"),
          State("nm-rho", "value"), State("nm-parts", "data"),
          State("nm-basis", "value"), State("nm-age", "value"),
          State("nm-age-unit", "value"), State("lib-version", "data"),
          prevent_initial_call=True)
def create(_n, name, rho, rows, basis, age, unit, version):
    """Save the new material to the library."""
    try:
        t = _seconds(age, unit)
        mid = matdb.create(name or "", rho, _parts(rows), basis or "a", t,
                           f"{age:g} {unit}" if t else "")
    except ValueError as e:
        return html.Span(f"✕ {e}", className="err"), no_update, no_update, no_update
    return f"Created '{name}'", (version or 0) + 1, HIDE, mid
