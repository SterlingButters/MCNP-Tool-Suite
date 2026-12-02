"""The theme editor: a popover from the rail's foot.

Pick a theme to preview it, or change any role's colour (hex). The page previews every
change at once: the roles are CSS variables and every tint is mixed from them in CSS.
**Use this theme** keeps the choice (``themes.json`` in the library folder) and reloads the
page, so figures, the 3-D views and the editor's syntax colours follow too.
**Save as** keeps an edited palette under a name of your own; built-ins stay read-only.
"""
from __future__ import annotations

from dash import ALL, Input, Output, State, callback, clientside_callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from . import themes
from .widgets import HIDE



def rail_button():
    """The rail's theme button (at its foot)."""
    return html.Button(html.Span(className="ico ico-theme"), id="theme-open",
                       className="rail-btn rail-foot",
                       **{"data-label": "Theme", "aria-label": "Theme"})


def _rows(palette):
    return [html.Div([
        html.Span(className="theme-swatch", id={"type": "theme-swatch", "role": k},
                  style={"background": palette[k]}),
        html.Span(label, className="theme-role", title=hint),
        dcc.Input(id={"type": "theme-hex", "role": k}, value=palette[k], debounce=True,
                  className="mono theme-hex", maxLength=7, autoComplete="off",
                  spellCheck=False),
    ], className="theme-row") for k, label, hint in themes.ROLES]


def popover():
    """The theme editor: a theme to pick, and its colours to change and save."""
    name = themes.current_name()
    pal = themes.current()
    return html.Div([
        html.Div([html.Span("Theme", className="theme-title"),
                  html.Button("×", id="theme-close", className="theme-x",
                              title="Close (the theme in use stays)")],
                 className="theme-head"),
        dcc.Dropdown(id="theme-pick", value=name, clearable=False, searchable=False,
                     options=[{"label": n, "value": n} for n in themes.all_themes()]),
        html.Div("Edit any role to preview it on the page. Figures, the 3-D views and "
                 "the editor's syntax colours follow when the theme is used.",
                 className="muted theme-hint"),
        html.Div(_rows(pal), className="theme-grid"),
        html.Ul(id="theme-checks", className="warn-list"),
        html.Div([dcc.Input(id="theme-name", placeholder="name for Save as",
                            className="grow", debounce=False, autoComplete="off"),
                  html.Button("Save as", id="theme-save"),
                  html.Button("Delete", id="theme-delete")], className="row top-gap"),
        html.Div([html.Span(id="theme-msg", className="muted grow"),
                  html.Button("Use this theme", id="theme-use", className="primary")],
                 className="row top-gap"),
        dcc.Store(id="theme-reload"), dcc.Store(id="theme-reloaded"),
    ], id="theme-pop", className="theme-pop", style=HIDE)


PREVIEW_JS = """
function (values, ids) {
    var root = document.documentElement;
    var ok = /^#[0-9a-fA-F]{6}$/;
    var out = [];
    for (var i = 0; i < ids.length; i++) {
        var v = (values[i] || "").trim();
        if (ok.test(v)) { root.style.setProperty("--" + ids[i].role, v); }
        out.push({background: ok.test(v) ? v : "transparent"});
    }
    return out;
}
"""


clientside_callback(
    """function (o, c, shown) {
        var t = dash_clientside.callback_context.triggered[0];
        if (!t) { return dash_clientside.no_update; }
        var open = t.prop_id.indexOf("theme-open") === 0 ? !shown : false;
        if (!open) {          // closing: drop the preview, back to the theme in use
            var r = document.documentElement;
            %s.forEach(function (k) { r.style.removeProperty("--" + k); });
        }
        return open;
    }""" % str(themes.ROLE_KEYS).replace("'", '"'),
    Output("theme-shown", "data"), Input("theme-open", "n_clicks"),
    Input("theme-close", "n_clicks"), State("theme-shown", "data"),
    prevent_initial_call=True)
clientside_callback(
    "function (s) { return s ? {display: 'block'} : {display: 'none'}; }",
    Output("theme-pop", "style"), Input("theme-shown", "data"))
clientside_callback(
    PREVIEW_JS, Output({"type": "theme-swatch", "role": ALL}, "style"),
    Input({"type": "theme-hex", "role": ALL}, "value"),
    State({"type": "theme-hex", "role": ALL}, "id"), prevent_initial_call=True)
clientside_callback(
    "function (r) { if (r) { window.location.reload(); } return dash_clientside.no_update; }",
    Output("theme-reloaded", "data"), Input("theme-reload", "data"),
    prevent_initial_call=True)


@callback(Output({"type": "theme-hex", "role": ALL}, "value"),
          Input("theme-pick", "value"), prevent_initial_call=True)
def pick(name):
    """A theme's colours into the editor's fields."""
    pal = themes.all_themes().get(name)
    if pal is None:
        raise PreventUpdate
    return [pal[k] for k in themes.ROLE_KEYS]


@callback(Output("theme-checks", "children"),
          Input({"type": "theme-hex", "role": ALL}, "value"))
def checks(values):
    """The colours' problems (bad values, low contrast), as they are typed."""
    pal = dict(zip(themes.ROLE_KEYS, values or []))
    bad = [themes.ROLES[i][1] for i, k in enumerate(themes.ROLE_KEYS)
           if not themes.HEX.match(str(pal.get(k, "")))]
    if bad:
        return [html.Li("Not a #rrggbb colour: " + ", ".join(bad), className="err")]
    return [html.Li(w, className="warn") for w in themes.checks(pal)]


@callback(Output("theme-pick", "options"), Output("theme-pick", "value"),
          Output("theme-msg", "children"), Output("theme-reload", "data"),
          Input("theme-save", "n_clicks"), Input("theme-delete", "n_clicks"),
          Input("theme-use", "n_clicks"),
          State("theme-name", "value"), State("theme-pick", "value"),
          State({"type": "theme-hex", "role": ALL}, "value"),
          prevent_initial_call=True)
def act(_s, _d, _u, new_name, picked, values):
    """Save, delete or use a theme."""
    pal = dict(zip(themes.ROLE_KEYS, values or []))
    opts = lambda: [{"label": n, "value": n} for n in themes.all_themes()]
    try:
        if ctx.triggered_id == "theme-save":
            name = themes.save_custom(new_name, pal)
            return opts(), name, f"Saved “{name}”", no_update
        if ctx.triggered_id == "theme-delete":
            if picked in themes.BUILTIN:
                return no_update, no_update, "Built-in themes can't be deleted", no_update
            themes.delete_custom(picked)
            return opts(), themes.current_name(), f"Deleted “{picked}”", no_update
        # Use: an edited built-in must be saved under a name first
        base = themes.all_themes().get(picked, {})
        if any(str(pal.get(k, "")).lower() != base.get(k, "").lower()
               for k in themes.ROLE_KEYS):
            if picked in themes.BUILTIN:
                return (no_update, no_update,
                        "Edited: Save as a name of your own first", no_update)
            themes.save_custom(picked, pal)
        themes.set_current(picked)
        return no_update, no_update, "Reloading…", picked
    except ValueError as e:
        return no_update, no_update, f"✕ {e}", no_update
