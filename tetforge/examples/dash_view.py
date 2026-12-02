"""
Dash + vtk.js mesh viewer: cut the mesh with a plane and look inside.

    python examples/dash_view.py                      # meshes the example pin cell
    python examples/dash_view.py mesh.npz             # a saved mesh (Mesh.save)
    python examples/dash_view.py model.3mf h_max=3    # mesh a CAD file first

Then open http://127.0.0.1:8050.  The three boxes are the plane normal (nx, ny, nz); the
slider moves the plane along that normal.  Tets beyond the plane are hidden, so the cut
shows the elements inside.  Click a part in the legend to hide or show it; double-click
to show only that part (again to show everything).  A material entry does the same for
all of its parts.  "Export HTML" downloads the current view as one standalone
file (vtk.js bundled in, works offline).
"""
import os
import sys

import dash
from dash import Input, Output, State, dcc, html

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import tetforge as tf                                    # noqa: E402
from tetforge.vtkview import THEME, MeshView             # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def load_mesh(argv):
    if len(argv) > 1 and argv[1].endswith(".npz"):
        return tf.Mesh.load(argv[1])
    path = argv[1] if len(argv) > 1 else os.path.join(HERE, "data", "pincell.3mf")
    opts = dict(a.split("=") for a in argv[2:])
    return tf.mesh(tf.load(path), **{k: float(v) for k, v in opts.items()})


mesh = load_mesh(sys.argv)
view = MeshView(mesh)

FONT = {"fontFamily": THEME["family"], "color": THEME["font"], "fontSize": "14px"}
BOX = {"width": "70px", "marginRight": "8px", "padding": "4px 6px", "fontSize": "14px",
       "border": "1px solid #c8d4e3", "borderRadius": "4px", "color": THEME["font"]}

app = dash.Dash(__name__, title="tetforge")
app.layout = html.Div(style={**FONT, "height": "100vh", "display": "flex",
                             "flexDirection": "column", "margin": 0}, children=[
    html.Div(style={"display": "flex", "alignItems": "center", "gap": "16px",
                    "padding": "10px 16px", "borderBottom": "1px solid #e5ecf6"}, children=[
        html.Div([html.Span("Plane normal", style={"marginRight": "10px"}),
                  dcc.Input(id="nx", type="number", value=0, step=0.1, style=BOX),
                  dcc.Input(id="ny", type="number", value=0, step=0.1, style=BOX),
                  dcc.Input(id="nz", type="number", value=1, step=0.1, style=BOX)]),
        html.Div(style={"flex": 1, "minWidth": "200px"}, children=[
            dcc.Slider(id="offset", min=0, max=1, step=0.005, value=0.5, marks=None,
                       updatemode="drag")]),
        html.Span(id="equation", style={"minWidth": "260px", "fontVariantNumeric": "tabular-nums"}),
        html.Button("Export HTML", id="export", style={**BOX, "width": "auto", "cursor": "pointer",
                                                       "background": "white"}),
        dcc.Download(id="download"),
    ]),
    html.Div(style={"flex": 1, "position": "relative"},
             children=[view.component(id="view", normal=(0, 0, 1), fraction=0.5)]),
])


def _normal(nx, ny, nz):
    n = [float(v or 0) for v in (nx, ny, nz)]
    return n if any(n) else [0.0, 0.0, 1.0]


view.register_legend(app, "view")                 # click legend entries to hide / show parts


@app.callback(Output("view-mesh", "state"), Output("equation", "children"),
              Input("offset", "value"), Input("nx", "value"), Input("ny", "value"),
              Input("nz", "value"), Input("view-hidden", "data"))
def cut(fraction, nx, ny, nz, hidden):
    normal = _normal(nx, ny, nz)
    n, d, _, _ = view.plane(normal, fraction)
    eq = f"{n[0]:.3f} x + {n[1]:.3f} y + {n[2]:.3f} z = {d:.3f} {mesh.unit}"
    return view.state(normal, fraction, hidden or []), eq


@app.callback(Output("view", "cameraPosition"), Input("nx", "value"), Input("ny", "value"),
              Input("nz", "value"), prevent_initial_call=True)
def aim(nx, ny, nz):
    """Turn the camera toward the cut face when the plane's orientation changes."""
    return view.camera_for(_normal(nx, ny, nz))


@app.callback(Output("download", "data"), Input("export", "n_clicks"),
              State("offset", "value"), State("nx", "value"), State("ny", "value"),
              State("nz", "value"), State("view-hidden", "data"), prevent_initial_call=True)
def export(_, fraction, nx, ny, nz, hidden):
    return dcc.send_string(view.html(_normal(nx, ny, nz), fraction, hidden=hidden or []),
                           "tetforge_view.html")


if __name__ == "__main__":
    app.run(debug=False, port=8051)
