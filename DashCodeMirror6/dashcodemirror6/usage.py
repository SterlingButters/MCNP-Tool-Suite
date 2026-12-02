"""Example app for the Dashcodemirror component (CodeMirror 6).

Before running, build and install the component package (see README.md).
Run from this folder after `npm run build` (or `pip install -e .`).

"""
import dash
from dash import Input, Output, dcc, html

from dashcodemirror6 import Dashcodemirror6 as Dashcodemirror

SAMPLE = """\
Water sphere with a 14.1 MeV point source
c ---------- cell cards ----------
1  1  -1.0  -1   imp:n=1   $ water sphere
2  0          1   imp:n=0   $ outside world

c ---------- surface cards ----------
1  so  10.0

c ---------- data cards ----------
mode n
m1  1001.80c 2  8016.80c 1
mt1 lwtr.10t
sdef pos=0 0 0 erg=14.1
f4:n 1
nps 100000
"""

app = dash.Dash(__name__)

app.layout = html.Div(
    [
        dcc.RadioItems(
            id="theme",
            options=[
                {"label": "Dark", "value": "one-dark"},
                {"label": "Light", "value": "one-light"},
            ],
            value="one-dark",
            inline=True,
        ),
        Dashcodemirror(
            id="editor",
            value=SAMPLE,
            language="mcnp",
            theme="one-dark",
            height="420px",
            maxColumns=128,
        ),
        html.Button("Reset", id="reset"),
        html.H4("Problems"),
        html.Pre(id="problems"),
        html.Pre(id="summary"),
    ],
    style={"maxWidth": "860px", "margin": "2rem auto"},
)


@app.callback(Output("editor", "theme"), Input("theme", "value"))
def set_theme(theme):
    return theme


@app.callback(Output("summary", "children"), Input("editor", "value"))
def summarize(text):
    text = text or ""
    return f"{len(text.splitlines())} lines, {len(text)} characters"


@app.callback(Output("problems", "children"), Input("editor", "diagnostics"))
def show_problems(diagnostics):
    if not diagnostics:
        return "No problems found."
    return "\n".join(
        f"line {d['line']}:{d['column']}  {d['severity']:<7}  {d['message']}"
        for d in diagnostics
    )


@app.callback(Output("editor", "value"), Input("reset", "n_clicks"), prevent_initial_call=True)
def reset(_):
    return SAMPLE


if __name__ == "__main__":
    app.run(debug=True)
