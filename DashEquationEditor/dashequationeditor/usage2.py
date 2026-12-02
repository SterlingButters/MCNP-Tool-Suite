"""Interactive curve fitting for a DataFrame: type an equation, fit it, get the model back.

    fitter = EquationFitter(df, func=lambda x, a=1.0, b=1.0: a * np.exp(-b * x))
    model = fitter.run()   # opens the browser; click the x (top right) when done
    model(x_array)         # a functools.partial: the fitted parameters are bound

Every symbol in the equation gets a row in the browser. Pick a data column for it to make it an
independent variable (at most two), or leave the column empty and type a value: that is a fit
parameter. Everything is drawn on one figure: "raw data", "manual fit" (your parameters) and
"scipy fit" (curve_fit started from them). One independent variable gives a scatter plot with two
lines. Two give a 2D plot (heatmap, contour or surface; the left-most column is the x axis).

    pip install dash pandas numpy scipy sympy latex2sympy2

The equation is compiled with sympy's lambdify (eval): run this locally only.
"""
import inspect
import logging
import operator
import re
import threading
import warnings
import webbrowser
from functools import lru_cache, partial
from unittest import mock

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import sympy as sp
from dash import ALL, MATCH, Dash, Input, Output, State, dash_table, dcc, html, no_update
from dash.exceptions import PreventUpdate
from latex2sympy2 import latex2sympy
from scipy.interpolate import griddata
from scipy.optimize import OptimizeWarning, curve_fit
from werkzeug.serving import make_server

import dashequationeditor

DEFAULT_LATEX = r"ax+b"
COLORS = ("#2a78d6", "#eb6834", "#1baf7a")  # raw data, manual fit, scipy fit

# ---- page styling
FONT = "system-ui, -apple-system, 'Segoe UI', sans-serif"
INK, MUTED, LINE, SURFACE = "#1f2328", "#52514e", "#e1e0d9", "#fcfcfb"
LABEL = {"fontSize": "13px", "fontWeight": 600, "color": MUTED, "margin": "14px 0 4px"}
NOTICE = {"background": SURFACE, "padding": "20px 28px", "borderRadius": "8px", "textAlign": "center",
          "maxWidth": "420px", "lineHeight": 1.5}
OVERLAY = {  # greys out the whole screen once the x has been clicked
    "position": "fixed", "top": 0, "left": 0, "width": "100%", "height": "100%", "zIndex": 1000,
    "display": "flex", "alignItems": "center", "justifyContent": "center",
    "background": "rgba(70, 70, 68, 0.6)",
    "backdropFilter": "grayscale(1) blur(2px)", "WebkitBackdropFilter": "grayscale(1) blur(2px)",
}


def label(text, hint=None):
    return html.Div([text, html.Span(f" - {hint}", style={"fontWeight": 400}) if hint else ""], style=LABEL)


def section(title, *children):
    return html.Section(
        [html.H2(title, style={"fontSize": "18px", "margin": "14px 0 0"}), *children],
        style={"border": f"1px solid {LINE}", "borderRadius": "8px", "background": SURFACE,
               "padding": "0 16px 16px", "marginBottom": "16px"},
    )


# ---- model helpers
FUNCTION_BRACES = re.compile(r"\\(?:(?:arc)?(?:sin|cos|tan|cot|sec|csc)h?|ln|log)(?:\^\{[^{}]*\})?\{$")


def paren_functions(latex):
    """sympy writes sin{\\left(x \\right)}; latex2sympy2 lets such a function swallow whatever follows it
    (cos{(a)} \\cdot x is read as cos(a x)). Write the form the editor itself produces: sin\\left(x \\right)."""
    out, is_function, pos = "", [], 0
    for m in re.finditer(r"\\left\(|\\right\)", latex):
        chunk, pos = latex[pos:m.start()], m.end()
        if m.group() == "\\left(":
            is_function.append(FUNCTION_BRACES.search(chunk) is not None)
            chunk = chunk[:-1] if is_function[-1] else chunk  # drop the "{" before \left(
        elif is_function.pop() and latex[pos:pos + 1] == "}":
            pos += 1  # ... and the "}" after \right)
        out += chunk + m.group()
    return out + latex[pos:]


def func_to_latex(func):
    """LaTeX of a python function: call it with sympy symbols. numpy ufuncs (np.exp, ...)
    are routed to sympy for the duration of the call."""
    ops = dict(add=operator.add, subtract=operator.sub, multiply=operator.mul, divide=operator.truediv,
               true_divide=operator.truediv, power=operator.pow, negative=operator.neg, square=lambda x: x**2,
               arcsin=sp.asin, arccos=sp.acos, arctan=sp.atan, absolute=sp.Abs,
               log10=lambda x: sp.log(x, 10), log2=lambda x: sp.log(x, 2))

    def ufunc(self, ufunc, method, *inputs, **kwargs):
        inputs = [i.item() if isinstance(i, np.generic) else i for i in inputs]  # numpy scalars -> python numbers
        return (ops.get(ufunc.__name__) or getattr(sp, ufunc.__name__))(*inputs)  # AttributeError: not supported

    with mock.patch.object(sp.Expr, "__array_ufunc__", ufunc, create=True):
        expr = func(*(sp.Symbol(n, real=True) for n in inspect.signature(func).parameters))  # data are real
    # latex2sympy2 reads \log as base 10 and has no \operatorname{asin}: write \ln and \arcsin instead
    return paren_functions(sp.latex(sp.sympify(expr), mul_symbol="dot", ln_notation=True, inv_trig_style="full"))


@lru_cache(maxsize=64)
def parse(latex):
    """LaTeX -> sympy expression ('y = ...' keeps the right-hand side)."""
    try:
        expr = latex2sympy((latex or "").replace("\\ ", " "))
        if isinstance(expr, sp.Eq):
            expr = expr.rhs
        expr = expr.doit().subs(sp.Symbol("e"), sp.E)  # e is Euler's number
    except Exception as exc:  # the parser raises many different error types
        raise ValueError((str(exc).splitlines() or ["cannot parse"])[0][:200]) from exc
    if not expr.free_symbols:
        raise ValueError("the expression needs at least one symbol")
    return expr


def names(latex):
    return sorted(str(s) for s in parse(latex).free_symbols)


def make_function(latex, args):
    """Plain numpy function f(*args) of the expression; args are symbol names."""
    expr = parse(latex)
    by_name = {str(s): s for s in expr.free_symbols}
    return sp.lambdify([by_name[a] for a in args], expr, "numpy")


def compile_model(latex, args):
    """f(X, *params) -> y, where X has one row per independent variable."""
    f = make_function(latex, args)

    def evaluate(X, *p):
        with np.errstate(all="ignore"):
            return np.broadcast_to(np.asarray(f(*X, *p), dtype=float), X.shape[1:]).copy()

    return evaluate


def fit(f, X, y, p0):
    if not np.isfinite(f(X, *p0)).all():  # curve_fit would silently return p0
        raise ValueError("the model is not finite at every data point with the manual parameters")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", OptimizeWarning)
        return curve_fit(f, X, y, p0=p0, maxfev=20000)  # popt, pcov


def r2(y, y_hat):
    return 1 - np.sum((y - y_hat) ** 2) / np.sum((y - y.mean()) ** 2)


def lock_flags(values):
    """Once two columns are chosen, lock the dropdowns that are still empty."""
    full = sum(v is not None for v in values) >= 2
    return [full and v is None for v in values]


def show_if_2d(values):
    """The 2D plot options only matter once two symbols are mapped to columns."""
    return {} if sum(v is not None for v in values) == 2 else {"display": "none"}


def draw(X, y, labels, kind, models):
    """One figure: the raw data plus a line/surface per (name, f, params) model."""
    if len(X) == 1:
        fig = go.Figure(go.Scatter(x=X[0], y=y, mode="markers", name="raw data", marker_color=COLORS[0]))
        grid = np.linspace(X[0].min(), X[0].max(), 300)
        for (name, f, p), color in zip(models, COLORS[1:]):
            fig.add_scatter(x=grid, y=f(grid[None], *p), mode="lines", name=name, line_color=color)
    else:  # 2D: put the data and the models on the same 40x40 grid
        ux, uy = (np.linspace(v.min(), v.max(), 40) for v in X)
        GX, GY = np.meshgrid(ux, uy)
        raw = griddata((X[0], X[1]), y, (GX, GY), method="linear")
        grids = []  # every model evaluated on the meshgrid (non-finite values become gaps)
        for _, f, p in models:
            z = f(np.vstack([GX.ravel(), GY.ravel()]), *p).reshape(GX.shape)
            grids.append(np.where(np.isfinite(z), z, np.nan))
        # contour levels shared by every trace: the data's spacing, stretched to cover the fits too
        # (so a manual fit far from the data still shows lines), with at most ~25 levels
        both = np.concatenate([g[np.isfinite(g)] for g in [raw, *grids]])
        data_span = np.nanmax(raw) - np.nanmin(raw)
        size = max(data_span / 10, np.ptp(both) / 25, 1e-9)
        levels = dict(coloring="lines", start=both.min(), end=both.max(), size=size)
        flat = lambda c: [[0, c], [1, c]]  # single-colour scale
        fig = go.Figure()

        def lines(z, name, color):
            fig.add_contour(x=ux, y=uy, z=z, name=name, colorscale=flat(color), contours=levels,
                            line_width=2, showscale=False, showlegend=True)

        if kind == "surface":
            fig.add_scatter3d(x=X[0], y=X[1], z=y, mode="markers", name="raw data",
                              marker=dict(size=3, color=COLORS[0]))
        elif kind == "heatmap":
            fig.add_heatmap(x=ux, y=uy, z=raw, name="raw data", colorscale="Greys",
                            showscale=False, showlegend=True)
        else:
            lines(raw, "raw data", COLORS[0])
        for (name, _, _), z, color in zip(models, grids, COLORS[1:]):
            if kind == "surface":
                fig.add_surface(x=ux, y=uy, z=z, name=name, colorscale=flat(color), opacity=0.6,
                                showscale=False, showlegend=True)
            else:
                lines(z, name, color)
    return fig.update_layout(
        template="plotly_white", legend=dict(orientation="h"), height=560,
        margin=dict(l=50, r=10, t=20, b=40), xaxis_title=labels[0], yaxis_title=labels[1],
        scene=dict(xaxis_title=labels[0], yaxis_title=labels[1], zaxis_title=labels[-1]),
    )


class EquationFitter:
    """Dash app that fits an equation, typed in LaTeX, to the numeric columns of a DataFrame.

    func: optional python function f(x, a, b, ...) shown as the starting equation. Arguments named
    like a column become independent variables, the others fit parameters, and their default values
    are the initial parameter values. numpy functions (np.exp, ...) are fine.

    run() returns functools.partial(model, *values) with the scipy-fitted values (the manual ones if
    the fit failed), to be called with the independent variables. It also sets .params (dict),
    .variables (the arguments the model takes) and .expression (sympy). None if nothing was fitted.
    """

    def __init__(self, df, func=None, port=8050):
        self.df = df.copy()
        self.df.columns = [str(c) for c in self.df.columns]
        self.columns = [c for c in self.df if pd.api.types.is_numeric_dtype(self.df[c])
                        and not pd.api.types.is_bool_dtype(self.df[c])]
        if len(self.columns) < 2:
            raise ValueError("the DataFrame needs at least two numeric columns")
        self.port, self.defaults, self.latex = port, {}, DEFAULT_LATEX
        if func is not None:
            self.defaults = {n: p.default for n, p in inspect.signature(func).parameters.items()
                             if p.default is not p.empty}
            try:
                self.latex = func_to_latex(func)
            except Exception as exc:
                warnings.warn(f"could not convert func to LaTeX ({exc}); starting from {DEFAULT_LATEX}")
        self.model = self.params = self.variables = self.expression = None  # set by run()
        self._last, self._server = None, None  # latest valid model; the running server
        self.app = Dash(__name__, title="Equation Fitter", suppress_callback_exceptions=True)
        self.app.layout = self._layout()
        self._register_callbacks()

    # ---- running
    def run(self, open_browser=True):
        """Serve until the x is clicked (or Ctrl-C), then return the fitted model."""
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        self._server = make_server("127.0.0.1", self.port, self.app.server, threaded=True)
        url = f"http://127.0.0.1:{self.port}"
        print(f"Equation fitter at {url} - click the x (top right) when done.")
        if open_browser:
            webbrowser.open(url)
        try:
            self._server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            self._server.server_close()
        if self._last is None:
            return None
        s = self._last
        self.expression, self.variables = parse(s["latex"]), s["indep"]
        self.params = dict(zip(s["params"], s["values"]))
        self.model = partial(make_function(s["latex"], s["params"] + s["indep"]), *s["values"])
        return self.model

    def close(self, _clicks):
        """The x: grey out the screen and, after this response has gone out, stop the server."""
        if self._server is None:  # the app is being served some other way than run()
            words = ("Not stopped", "This app was not started by run(): stop it from the terminal (Ctrl-C).")
        else:
            threading.Timer(0.5, self._server.shutdown).start()
            fate = "The fitted model was returned to Python." if self._last else "Nothing was fitted, so run() returns None."
            words = ("Stopped", f"{fate} You can close this tab.")
        return [html.B(words[0]), html.Div(words[1])], OVERLAY

    # ---- layout
    def _layout(self):
        target = "y" if "y" in self.columns else self.columns[-1]
        shape = f"{len(self.df)} rows × {len(self.df.columns)} columns"
        return html.Div(
            [
                html.Button("×", id="close", title="Stop the server and return the fitted model",
                            style={"position": "fixed", "top": "6px", "right": "12px", "border": "none",
                                   "background": "none", "fontSize": "28px", "cursor": "pointer"}),
                html.Div(html.Div(id="closed-msg", style=NOTICE), id="closed", style={"display": "none"}),
                html.H1("Equation Fitter", style={"fontSize": "26px", "margin": "0 0 4px"}),
                html.P("Type an equation, map its symbols to data columns, and fit it.",
                       style={"color": MUTED, "margin": "0 0 16px"}),
                section(
                    "Equation",
                    label("Equation editor"),
                    dashequationeditor.Dashequationeditor(id="expr", value=self.latex),
                    html.Div(id="status", style={"color": MUTED, "marginTop": "8px"}),
                ),
                section(
                    "Fitting",
                    html.Div(
                        [
                            html.Div(
                                [
                                    label("Fit target (column)"),
                                    dcc.Dropdown(id="target", options=self.columns, value=target, clearable=False),
                                    label("Symbols", "choose a data column (max 2) or enter a value"),
                                    html.Div(id="rows"),
                                    html.Div(
                                        [label("2D plot type"),
                                         dcc.Dropdown(id="kind", options=["heatmap", "contour", "surface"],
                                                      value="heatmap", clearable=False)],
                                        id="kind-box", style={"display": "none"},  # shown by show_if_2d
                                    ),
                                    label("Results"),
                                    html.Pre(id="results", style={"margin": 0, "fontSize": "13px", "overflowX": "auto"}),
                                ],
                                style={"width": "400px"},
                            ),
                            html.Div([label("Figure"), dcc.Graph(id="plot")], style={"flex": 1, "minWidth": 0}),
                        ],
                        style={"display": "flex", "gap": "24px"},
                    ),
                ),
                section(
                    "Data",
                    label(f"Data table ({shape})"),
                    dash_table.DataTable(
                        data=self.df.to_dict("records"),
                        columns=[{"name": c, "id": c} for c in self.df.columns],
                        page_action="none", fixed_rows={"headers": True}, virtualization=True,  # scroll, don't paginate
                        style_table={"maxHeight": "320px", "overflowY": "auto"}, style_header={"fontWeight": 600},
                    ),
                ),
            ],
            style={"padding": "16px", "fontFamily": FONT, "color": INK, "maxWidth": "1400px", "margin": "0 auto"},
        )

    # ---- callbacks
    def _register_callbacks(self):
        cb = self.app.callback
        cb(Output("rows", "children"), Output("status", "children"), Input("expr", "value"),
           State({"type": "col", "name": ALL}, "id"), State({"type": "col", "name": ALL}, "value"),
           State({"type": "par", "name": ALL}, "id"), State({"type": "par", "name": ALL}, "value"),
           )(self.build_rows)
        cb(Output({"type": "col", "name": ALL}, "disabled"),
           Input({"type": "col", "name": ALL}, "value"))(lock_flags)
        cb(Output({"type": "par", "name": MATCH}, "disabled"),
           Input({"type": "col", "name": MATCH}, "value"))(self.toggle_parameter)
        cb(Output("kind-box", "style"), Input({"type": "col", "name": ALL}, "value"))(show_if_2d)
        cb(Output("plot", "figure"), Output("results", "children"),
           Input("rows", "children"),  # fires after the rows are rebuilt
           Input({"type": "col", "name": ALL}, "value"), Input({"type": "par", "name": ALL}, "value"),
           Input("target", "value"), Input("kind", "value"),
           State({"type": "col", "name": ALL}, "id"), State({"type": "par", "name": ALL}, "id"),
           State("expr", "value"))(self.update_plot)
        cb(Output("closed-msg", "children"), Output("closed", "style"),
           Input("close", "n_clicks"), prevent_initial_call=True)(self.close)

    def toggle_parameter(self, column):
        return column is not None  # a mapped symbol is data, not a parameter

    def build_rows(self, latex, col_ids, col_vals, par_ids, par_vals):
        """A row per symbol: [column dropdown] [parameter input]."""
        try:
            syms = names(latex)
        except ValueError as exc:  # e.g. half-typed input: keep the last valid rows
            return no_update, f"⚠ {exc} (keeping the last valid equation)"
        old_col = {i["name"]: v for i, v in zip(col_ids, col_vals)}  # keep earlier entries
        old_par = {i["name"]: v for i, v in zip(par_ids, par_vals)}
        cols = {n: old_col[n] for n in syms if n in old_col}
        for n in syms:  # new symbols named like a column start mapped to it (max 2)
            if n not in cols:
                cols[n] = n if n in self.columns and sum(v is not None for v in cols.values()) < 2 else None
        locked = dict(zip(syms, lock_flags([cols[n] for n in syms])))
        rows = [
            html.Div(
                [
                    html.B(n, style={"width": "40px"}),
                    dcc.Dropdown(
                        id={"type": "col", "name": n}, options=self.columns, value=cols[n],
                        placeholder="parameter", disabled=locked[n], style={"width": "180px"},
                    ),
                    dcc.Input(
                        id={"type": "par", "name": n}, type="number", step="any", debounce=True,
                        value=self.defaults.get(n, 1.0) if old_par.get(n) is None else old_par[n],
                        disabled=cols[n] is not None, style={"width": "100px"},
                    ),
                ],
                style={"display": "flex", "gap": "8px", "alignItems": "center", "marginBottom": "4px"},
            )
            for n in syms
        ]
        return rows, f"Interpreted as: {parse(latex)}"

    def update_plot(self, _rows, col_vals, par_vals, target, kind, col_ids, par_ids, latex):
        try:
            syms = names(latex)
        except ValueError:
            raise PreventUpdate
        cols = {i["name"]: v for i, v in zip(col_ids, col_vals)}
        par = {i["name"]: v for i, v in zip(par_ids, par_vals)}
        if set(cols) != set(syms):
            raise PreventUpdate  # rows are being rebuilt; another call follows
        indep = sorted((n for n in syms if cols[n] is not None), key=lambda n: self.columns.index(cols[n]))
        params = [n for n in syms if cols[n] is None]  # indep: the left-most column is the x axis
        if not 1 <= len(indep) <= 2 or target is None:
            return no_update, "Choose a target and a column for 1 or 2 symbols."

        labels = [cols[n] for n in indep] + [target]
        if target in labels[:-1]:
            return no_update, f"⚠ The fit target ({target}) is also mapped to a symbol: choose another target."
        data = self.df[labels].dropna().to_numpy(float)
        X, y = data[:, :-1].T, data[:, -1]  # X: one row per independent variable
        p0 = [par[n] for n in params]
        head = f"fitting {target} = f({', '.join(labels[:-1])}) to {len(y)} points"
        models, out = [], []  # models stay empty (data only) if the model cannot be drawn
        try:
            if None in p0:
                raise ValueError("Enter a value for every parameter.")
            f = compile_model(latex, indep + params)
            models = [("manual fit", f, p0)]
            self._last = dict(latex=latex, indep=indep, params=params, values=[float(v) for v in p0])
            out = [f"R² manual fit = {r2(y, f(X, *p0)):.4f}"]
            if params:
                popt, pcov = fit(f, X, y, p0)
                models.append(("scipy fit", f, popt))
                self._last["values"] = [float(v) for v in popt]
                with np.errstate(invalid="ignore"):
                    err = np.sqrt(np.diag(pcov))
                out = [f"{n}: manual {a:.4g} -> scipy {b:.4g} ± {c:.2g}" for n, a, b, c in zip(params, p0, popt, err)]
                out += [f"R² manual fit {r2(y, f(X, *p0)):.4f}   scipy fit {r2(y, f(X, *popt)):.4f}",
                        f"covariance ({', '.join(params)}):", np.array2string(pcov, formatter={"float_kind": "{:.3e}".format})]
        except Exception as exc:  # unknown function, no convergence, ...
            out = [f"⚠ {exc}"]
        try:
            return draw(X, y, labels, kind, models), "\n".join([head] + out)
        except Exception as exc:  # e.g. the two columns do not span a 2D area
            return no_update, f"⚠ {exc}"


if __name__ == "__main__":  # demo: y depends on x and t (delete the t term for a 1D fit)
    rng = np.random.default_rng(0)
    gx, gt = np.meshgrid(np.linspace(0, 1, 12), np.linspace(0, 2, 12))
    x, t = gx.ravel(), gt.ravel()
    demo = pd.DataFrame({"x": x, "t": t, "y": 2 * np.exp(-3 * x) + 0.4 * t + 0.5 + rng.normal(0, 0.05, x.size)}).round(4)
    model = EquationFitter(demo, lambda x, t, a=1.0, b=1.0, c=0.0, d=0.0: a * np.exp(-b * x) + c * t + d).run()
    print("fitted model:", model and model(np.array([0.0, 0.5, 1.0]), np.array([0.0, 1.0, 2.0])))  # model(x, t)