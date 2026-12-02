"""The cut bar shared by every vtk.js view (mcnpviz, the suite's Geometry and
Variance Reduction tabs): up to three cut planes.

Plane 1 is always on. Planes 2 and 3 are shown too, locked; their padlock unlocks
them (and locks them again). Each plane is an arbitrary normal (nx ny nz, with x / y / z / flip shortcuts)
and a slider that moves the plane along that normal across the box (0 = everything
cut away, 1 = nothing cut). What is drawn is the part of the geometry on the
negative side of every plane in use (n . x <= d), so two planes make a wedge or a
quadrant cut-away and three a corner.

    layout(prefix, fraction=1.0)   the bar (ids under ``prefix``)
    register(app, prefix)          wires it; the result is the store ``{prefix}-planes``:
                                   [{"n": [nx, ny, nz], "f": fraction, "k": 1}, ...]
                                   with only the planes in use. Views take that list
                                   wherever they took (normal, fraction).
    equations(planes)              "z ≤ 3.2  ·  0.71x + 0.71y ≤ 4" for the read-out
"""
from __future__ import annotations

DEFAULTS = {1: (0, 0, 1), 2: (1, 0, 0), 3: (0, 1, 0)}
AXES = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}

BOX = {"width": "58px"}
SMALL = {"padding": "0 6px", "minWidth": "0", "height": "24px", "fontSize": "12px"}
ROW = {"display": "flex", "alignItems": "center", "gap": "8px", "flexWrap": "wrap"}
ROW_LOCKED = {**ROW, "opacity": 0.55}
LABEL = {"minWidth": "96px", "fontSize": "13px", "display": "flex", "alignItems": "center",
         "gap": "4px"}
FLEX = {"display": "flex", "gap": "3px"}
LOCK = {"padding": "2px", "minWidth": "0", "width": "24px", "height": "24px", "border": "none",
        "background": "transparent", "cursor": "pointer", "display": "inline-flex",
        "alignItems": "center", "justifyContent": "center", "color": "inherit"}


def _svg(shackle):
    from urllib.parse import quote
    svg = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' "
           "stroke='black' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
           "<rect x='5' y='11' width='14' height='10' rx='2'/><circle cx='12' cy='16' r='1'/>"
           f"<path d='{shackle}'/></svg>")
    return f'url("data:image/svg+xml,{quote(svg)}")'


# a padlock, closed (the plane is not used) or open (it is), drawn in the text colour
PADLOCK = {False: _svg("M8 11V7a4 4 0 0 1 8 0v4"), True: _svg("M8 11V7a4 4 0 0 1 7.6-1.7")}


def padlock_style(on):
    """The padlock icon's style (locked or open)."""
    url = PADLOCK[bool(on)]
    return {"display": "inline-block", "width": "16px", "height": "16px",
            "backgroundColor": "currentColor", "maskImage": url, "WebkitMaskImage": url,
            "maskRepeat": "no-repeat", "WebkitMaskRepeat": "no-repeat",
            "maskSize": "contain", "WebkitMaskSize": "contain"}


def lock_title(k, on):
    """The padlock's hover text for plane ``k``."""
    return (f"Plane {k} is in use: click the padlock to lock it (stop cutting with it)" if on
            else f"Plane {k} is locked: click the padlock to cut with it too")


def _row(prefix, k, fraction):
    from dash import dcc, html
    p = f"{prefix}-p{k}"
    nx, ny, nz = DEFAULTS[k]
    if k == 1:   # (a blank the padlock's size, so the three rows line up)
        lock = html.Span([html.Span(style={"width": "24px", "display": "inline-block"}),
                          "Plane 1"], style=LABEL)
    else:
        lock = html.Span([html.Button(html.Span(id=f"{p}-lock-ico", style=padlock_style(False)),
                                      id=f"{p}-lock", n_clicks=0, style=LOCK,
                                      title=lock_title(k, False),
                                      **{"aria-label": f"lock or unlock plane {k}"}),
                          f"Plane {k}"], style=LABEL)
    locked = k != 1
    return html.Div([
        lock,
        # (the tooltip sits on a wrapper: dcc.Input takes no ``title`` in Dash 4)
        html.Div([html.Span(dcc.Input(id=f"{p}-{a}", type="number", value=v, step=0.1,
                                      style=BOX, disabled=locked, debounce=True),
                            title=f"normal {a}")
                  for a, v in (("nx", nx), ("ny", ny), ("nz", nz))], style=FLEX),
        html.Div([html.Button(lab, id=f"{p}-{lab}", style=SMALL, disabled=locked,
                              title=("normal along " + lab) if lab != "flip" else "reverse the normal")
                  for lab in ("x", "y", "z", "flip")], style=FLEX),
        html.Div(dcc.Slider(id=f"{p}-f", min=0, max=1, step=0.005,
                            value=fraction if k == 1 else 0.5, marks=None,
                            updatemode="drag", disabled=locked),
                 style={"flex": 1, "minWidth": "160px"}),
    ], id=f"{p}-row", style=ROW_LOCKED if locked else ROW)


def layout(prefix, fraction=1.0, extra=None):
    """The three plane rows, an equation read-out (``{prefix}-cut-eq``) and the store."""
    from dash import dcc, html
    return html.Div([
        *[_row(prefix, k, fraction) for k in (1, 2, 3)],
        html.Div([html.Span(id=f"{prefix}-cut-eq",
                            style={"fontVariantNumeric": "tabular-nums", "fontSize": "13px"}),
                  *(extra or [])], style={**ROW, "gap": "10px"}),
        dcc.Store(id=f"{prefix}-planes",
                  data=[{"n": list(DEFAULTS[1]), "f": fraction, "k": 1}]),
    ], style={"display": "flex", "flexDirection": "column", "gap": "4px"})


_PLANES_JS = """
function () {
    var a = Array.prototype.slice.call(arguments), out = [], dis = [];
    for (var k = 0; k < 3; k++) {
        var on = k === 0 || (a[4 * 3 + k - 1] || 0) % 2 === 1;      // padlock clicks
        var n = [Number(a[4 * k] || 0), Number(a[4 * k + 1] || 0), Number(a[4 * k + 2] || 0)];
        if (!n[0] && !n[1] && !n[2]) { n = k === 0 ? [0, 0, 1] : (k === 1 ? [1, 0, 0] : [0, 1, 0]); }
        var f = a[4 * k + 3];
        if (on) { out.push({n: n, f: (f === null || f === undefined) ? 1 : f, k: k + 1}); }
        if (k > 0) { dis.push(!on); }
    }
    var d1 = dis[0], d2 = dis[1];
    var row = {display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap"};
    var dim = Object.assign({}, row, {opacity: 0.55});
    var ico = __ICO__, title = __TITLE__;
    return [out, d1, d1, d1, d1, d1, d1, d1, d1, d2, d2, d2, d2, d2, d2, d2, d2,
            d1 ? dim : row, d2 ? dim : row,
            ico[d1 ? 0 : 1], ico[d2 ? 0 : 1], title[2][d1 ? 0 : 1], title[3][d2 ? 0 : 1]];
}
"""


def register(app, prefix):
    """The cut bar's callbacks for prefix ``prefix`` (``app``: a Dash app, or the dash module)."""
    from dash import ALL, Input, Output, State, ctx, no_update  # noqa: F401
    ins = []
    for k in (1, 2, 3):
        p = f"{prefix}-p{k}"
        ins += [Input(f"{p}-nx", "value"), Input(f"{p}-ny", "value"), Input(f"{p}-nz", "value"),
                Input(f"{p}-f", "value")]
    ins += [Input(f"{prefix}-p2-lock", "n_clicks"), Input(f"{prefix}-p3-lock", "n_clicks")]
    outs = [Output(f"{prefix}-planes", "data")]
    for k in (2, 3):
        p = f"{prefix}-p{k}"
        outs += [Output(f"{p}-{w}", "disabled") for w in ("nx", "ny", "nz", "f", "x", "y", "z", "flip")]
    outs += [Output(f"{prefix}-p2-row", "style"), Output(f"{prefix}-p3-row", "style")]
    outs += [Output(f"{prefix}-p{k}-lock-ico", "style") for k in (2, 3)]
    outs += [Output(f"{prefix}-p{k}-lock", "title") for k in (2, 3)]
    import json
    js = (_PLANES_JS.replace("__ICO__", json.dumps([padlock_style(False), padlock_style(True)]))
          .replace("__TITLE__", json.dumps({k: [lock_title(k, False), lock_title(k, True)]
                                            for k in (2, 3)})))
    app.clientside_callback(js, *outs, *ins)

    for k in (1, 2, 3):
        p = f"{prefix}-p{k}"

        def preset(_x, _y, _z, _flip, nx, ny, nz, _p=p):
            which = ctx.triggered_id.rsplit("-", 1)[-1] if ctx.triggered_id else None
            if which in AXES:
                return list(AXES[which])
            if which == "flip":
                return [-(float(v or 0)) for v in (nx, ny, nz)]
            return no_update, no_update, no_update

        app.callback(Output(f"{p}-nx", "value"), Output(f"{p}-ny", "value"),
                     Output(f"{p}-nz", "value"),
                     Input(f"{p}-x", "n_clicks"), Input(f"{p}-y", "n_clicks"),
                     Input(f"{p}-z", "n_clicks"), Input(f"{p}-flip", "n_clicks"),
                     State(f"{p}-nx", "value"), State(f"{p}-ny", "value"),
                     State(f"{p}-nz", "value"), prevent_initial_call=True)(preset)


def _term(c, name):
    if abs(c) < 1e-12:
        return ""
    if abs(abs(c) - 1) < 1e-12:
        return ("−" if c < 0 else "+") + name
    return ("−" if c < 0 else "+") + f"{abs(c):.3g}{name}"


def equation(n, d, unit="cm"):
    """'z ≤ 3.2 cm', '0.707x + 0.707y ≤ 4 cm' for the plane n . x = d (kept side)."""
    s = "".join(_term(float(c), a) for c, a in zip(n, "xyz")).lstrip("+")
    s = s.replace("+", " + ").replace("−", " − ").strip()
    if s.startswith("− "):
        s = "−" + s[2:]
    return f"{s} ≤ {d:.4g} {unit}"


def equations(planes, cut=True, unit="cm") -> str:
    """Read-out for the planes a view returned ([(n, d), ...])."""
    if not cut or not planes:
        return "no cut"
    return "   ·   ".join(equation(n, d, unit) for n, d in planes)


def spec_cuts(spec) -> bool:
    """Whether any plane of a cut specification cuts (is not at its far end)."""
    return any((p.get("f") if p.get("f") is not None else 1.0) < 1.0 for p in (spec or []))


def first_normal(spec):
    """The first plane's normal (z when there is none)."""
    for p in spec or []:
        return p.get("n") or [0, 0, 1]
    return [0, 0, 1]


