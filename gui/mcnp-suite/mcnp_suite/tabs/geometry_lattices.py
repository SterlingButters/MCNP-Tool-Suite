"""Geometry tab › Repeated structures: a library of units by level (pins and other
universes; lattices of them — assemblies; lattices of those — a core …; axial stacks of
any of them) and a board for the selected lattice. Elements are picked on the board
(click, Shift/Ctrl-click, or drag a box: ``assets/repgeo.js``) and filled with the unit
chosen under it. A stack shows its zones, each at its own temperature if given. Every
change is written to the deck at once (``geometry.lattices``, ``geometry.axial``); a unit
goes into the real world in a new box cell made around it (or a cell of the deck).

Materials are not set here: the pins' regions and a lattice's surroundings are written
void, and given their materials in Materials › Cell assignments (the zone copies of a
stack follow their base).
"""
from __future__ import annotations

import math
from typing import Dict, Optional

from dash import ALL, Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..geometry import axial, lattices
from ..ui import drawn, widgets
from ..ui.widgets import HIDE, card_preview, field, num, table

VIEW = "view-Geometry"            # the Geometry tab's view (app.py)

BOARD_PX = 470                 # the board's width, about (its elements share it)
MAX_PX = 40                    # an element's largest size
MAX_ELEMENTS = 4096            # larger boards aren't drawn (64 × 64)
PIN_COLUMNS = [{"name": "Outer radius (cm)", "id": "r", "type": "numeric", "editable": True},
               {"name": "Region", "id": "name", "editable": True}]
ZONE_COLUMNS = [{"name": "Zone", "id": "zone"}, {"name": "From z (cm)", "id": "lo"},
                {"name": "To z (cm)", "id": "hi", "type": "numeric", "editable": True},
                {"name": "Temperature (K)", "id": "T", "type": "numeric", "editable": True,
                 "validation": {"allow_null": True, "default": None},
                 "on_change": {"action": "coerce", "failure": "default"}},
                {"name": "Materials", "id": "swaps"}]
MIRRORS = {1: [("none", "none"), ("quarter", "quarter"), ("eighth", "eighth")],
           2: [("none", "none"), ("sixth", "sixth")]}
VOID = "#8a9097"
NEW_BOX = "new"                # rg-cell: make a box cell around the unit
ALL_LAYERS = "all"             # rg-layer: a lattice's every k layer at once


# ------------------------------------------------------------------ layout
def section():
    """The Repeated structures section of the Geometry tab."""
    return widgets.section(
        "Repeated structures",
        html.Div("Pins, lattices of them (assemblies) and lattices of those (a core), as "
                 "deep as you like. Pick a unit in the library to see it; on a lattice, "
                 "click elements (Shift / Ctrl: more) or drag a box over them, choose what "
                 "goes there and Fill. Each change goes into the deck at once; materials "
                 "are given in Materials › Cell assignments.", className="hint"),
        html.Div([html.Button("New pin", id="rg-new-pin"),
                  html.Button("New lattice", id="rg-new-lat"),
                  html.Span(className="grow"),
                  html.Span([
                      html.Button("Edit", id="rg-edit", disabled=True),
                      html.Button("Axial zones…", id="rg-axial", disabled=True),
                      html.Button("Delete", id="rg-del", disabled=True)],
                      id="rg-actions", className="row tight", style=HIDE)],
                 className="row wrap rg-toolbar"),
        html.Div([
            html.Div(html.Div(id="rg-library"), className="rg-lib"),
            html.Div([html.Div(id="rg-head", className="rg-head"),
                      html.Div(id="rg-board", className="rg-board")], className="rg-main"),
        ], className="rg-split"),
        html.Div([
            html.Div([
                html.Span([html.Span("Layer", className="muted"),
                           dcc.Dropdown(id="rg-layer", value=ALL_LAYERS, clearable=False,
                                        options=[{"label": "every layer",
                                                  "value": ALL_LAYERS}],
                                        className="rg-layer")],
                          id="rg-layer-box", className="row tight", style=HIDE),
                html.Span(id="rg-pick-count", className="muted"),
                html.Span("Fill with", className="muted"),
                dcc.Dropdown(id="rg-with", options=[], clearable=False, className="rg-with",
                             placeholder="a unit"),
                html.Button("Fill", id="rg-fill-els", className="primary", disabled=True),
                html.Button("Background", id="rg-bg-els", disabled=True),
                html.Button("Clear pick", id="rg-unpick", disabled=True),
            ], className="row wrap"),
            html.Div([
                html.Span([html.Span("Background", className="muted"),
                           dcc.Dropdown(id="rg-bg", options=[], clearable=False,
                                        className="rg-bgpick",
                                        placeholder="the default element")],
                          className="row tight"),
                html.Span([html.Span("Mirror", className="muted"),
                           dcc.RadioItems(id="rg-mirror", value="none", inline=True,
                                          className="segmented", options=[])],
                          className="row tight"),
            ], className="row wrap"),
        ], id="rg-controls", className="rg-under", style=HIDE),
        _stack_panel(),
        html.Div([
            html.Span("Put it in the world:", className="muted"),
            dcc.Dropdown(id="rg-cell", value=NEW_BOX, clearable=False,
                         options=[{"label": "a new box cell around it", "value": NEW_BOX}],
                         className="rg-cell"),
            html.Span([html.Span("half-width", className="muted"),
                       num("rg-box-half", None, "cm", "86px", min=0),
                       html.Span("z", className="muted"),
                       num("rg-box-z0", None, "bottom", "86px"),
                       html.Span("to", className="muted"),
                       num("rg-box-z1", None, "top", "86px")],
                      id="rg-box", className="row tight"),
            html.Button("Place", id="rg-fill", disabled=True),
        ], id="rg-place", className="row wrap rg-under", style=HIDE),
        html.Div(id="rg-msg", className="muted status-line"),
        html.Div(id="rg-cards"),
        html.Div([_pin_form(), _lattice_form(), _stack_form()], className="rg-forms"),
        dcc.Store(id="rg-model"), dcc.Store(id="rg-sel"), drawn.store("rg-show-drawn"),
        dcc.Store(id="rg-picked", data=[]),
        dcc.Store(id="rg-box-for"),
        dcc.Store(id="rg-pin-editing"), dcc.Store(id="rg-lat-editing"),
        dcc.Store(id="rg-stk-base"),
        id="rg-section")


def _stack_panel():
    return html.Div([
        html.Div("Zones", className="subhead"),
        table("rg-zones", ZONE_COLUMNS, fit=True, compact=True, editable=True,
              row_selectable="multi", row_deletable=True, page_action="none",
              style_cell_conditional=[{"if": {"column_id": "zone"}, "width": "10%"},
                                      {"if": {"column_id": "lo"}, "width": "17%"},
                                      {"if": {"column_id": "hi"}, "width": "17%"},
                                      {"if": {"column_id": "T"}, "width": "18%"}]),
        html.Div([html.Button("Split the ticked zones", id="rg-split"),
                  html.Span("Type a To to move a plane (on the top zone: add one); delete a "
                            "row to merge it with the zone below; type a temperature to "
                            "hold the zone's materials at it (blank: as built). Its cells "
                            "are listed in Materials › Cell assignments.", className="hint")],
                 className="row wrap top-gap"),
        html.Div([html.Span(id="rg-stale-msg", className="warn"),
                  html.Button("Rebuild the zone copies", id="rg-rebuild")],
                 id="rg-stale", className="row wrap top-gap", style=HIDE),
    ], id="rg-stack", className="rg-under", style=HIDE)


def _stack_form():
    return html.Div([
        html.Div("Axial zones", className="subhead", id="rg-stk-title"),
        html.Div([html.Span("Name", className="muted"),
                  dcc.Input(id="rg-stk-name", debounce=True, className="grow",
                            placeholder="e.g. core by height")], className="row"),
        html.Div([
            field("From z (cm)", num("rg-stk-lo", None, "bottom", "100px")),
            field("To z (cm)", num("rg-stk-hi", None, "top", "100px")),
            field("Equal zones between", num("rg-stk-n", 4, "", "80px", min=1, max=200,
                                             step=1)),
        ], className="row wrap"),
        html.Div(id="rg-stk-note", className="muted"),
        html.Div("Every zone holds the unit as it is; a zone below and one above reach to "
                 "whatever the cell holding the stack cuts off. Then tick zones and swap "
                 "their materials or densities. z is in the frame of the cell the stack "
                 "fills.", className="hint"),
        html.Div([html.Button("Add to the deck", id="rg-stk-write", className="primary"),
                  html.Button("Cancel", id="rg-stk-cancel"),
                  html.Span(id="rg-stk-msg", className="muted")], className="row top-gap"),
    ], id="rg-stk-form", className="editor-card", style=HIDE)


def _pin_form():
    return html.Div([
        html.Div("Pin", className="subhead", id="rg-pin-title"),
        html.Div([html.Span("Name", className="muted"),
                  dcc.Input(id="rg-pin-name", debounce=True, className="grow",
                            placeholder="e.g. fuel pin")], className="row"),
        html.Div([
            html.Div([
                table("rg-pin-rows", PIN_COLUMNS, fit=True, compact=True, editable=True,
                      row_deletable=True, page_action="none",
                      style_cell_conditional=[{"if": {"column_id": "r"}, "width": "45%"}]),
            ], className="lib-left"),
            html.Div(html.Div(id="rg-pin-pic", className="rg-pic"), className="lib-right"),
        ], className="lib-split rg-pin-split"),
        html.Div([html.Button("Add a ring", id="rg-pin-addrow"),
                  html.Span("Concentric cylinders from the centre out; the last row, with "
                            "no radius, fills the rest of the element. Name the regions "
                            "(fuel, gap, clad …): they are written void, and their materials "
                            "given in Materials › Cell assignments.", className="hint")],
                 className="row wrap top-gap"),
        html.Div(id="rg-pin-card"),
        html.Div([html.Button("Add to the deck", id="rg-pin-write", className="primary"),
                  html.Button("Cancel", id="rg-pin-cancel"),
                  html.Span(id="rg-pin-msg", className="muted")], className="row top-gap"),
    ], id="rg-pin-form", className="editor-card", style=HIDE)


def _lattice_form():
    return html.Div([
        html.Div("Lattice", className="subhead", id="rg-lat-title"),
        html.Div([html.Span("Name", className="muted"),
                  dcc.Input(id="rg-lat-name", debounce=True, className="grow",
                            placeholder="e.g. assembly A, core")], className="row"),
        html.Div([
            dcc.RadioItems(id="rg-lat-type", value=1, inline=True, className="segmented",
                           options=[{"label": "square", "value": 1},
                                    {"label": "hexagonal", "value": 2}]),
            html.Span([num("rg-lat-nx", 17, "across", "70px", min=1, max=99),
                       html.Span("×", className="muted"),
                       num("rg-lat-ny", 17, "up", "70px", min=1, max=99),
                       html.Span("elements", className="muted")],
                      id="rg-lat-sq", className="row tight"),
            html.Span([num("rg-lat-rings", 9, "rings", "70px", min=1, max=40),
                       html.Span("rings", className="muted"),
                       dcc.RadioItems(id="rg-lat-theta", value=0, inline=True,
                                      className="segmented",
                                      options=[{"label": "pointy (rows along x)", "value": 0},
                                               {"label": "flat (turned 30°)", "value": 30}])],
                      id="rg-lat-hex", className="row tight", style=HIDE),
        ], className="row wrap"),
        html.Div([
            field("Background (fills every element)",
                  dcc.Dropdown(id="rg-lat-bg", options=[], clearable=False,
                               placeholder="a pin or a lattice")),
            field("Pitch (cm)", num("rg-lat-pitch", None, "cm", "100px", min=0)),
            field("Layers in z", html.Span([
                num("rg-lat-nz", 1, "layers", "70px", min=1, max=99),
                html.Span("of", className="muted"),
                num("rg-lat-hz", None, "height", "86px", min=0),
                html.Span("cm", className="muted")], className="row tight")),
        ], className="row wrap top-gap"),
        html.Div(id="rg-lat-note", className="muted"),
        html.Div(id="rg-lat-card"),
        html.Div([html.Button("Add to the deck", id="rg-lat-write", className="primary"),
                  html.Button("Cancel", id="rg-lat-cancel"),
                  html.Span(id="rg-lat-msg", className="muted")], className="row top-gap"),
    ], id="rg-lat-form", className="editor-card", style=HIDE)


# ------------------------------------------------------------------ drawing
def _mat_color(colors, mat):
    return colors.get(str(mat), VOID) if mat else VOID


def _mix(a: str, b: str, t: float) -> str:
    x = [int(a[k:k + 2], 16) for k in (1, 3, 5)]
    y = [int(b[k:k + 2], 16) for k in (1, 3, 5)]
    return "#" + "".join(f"{round(p + (q - p) * t):02x}" for p, q in zip(x, y))


def _unit_colors(units):
    """A colour per lattice (and other universe): the palette's, darkened, so the pins
    dotted on it show."""
    from mcnpviz.colors import categorical
    own = [u for u in sorted(units, key=int) if units[u]["kind"] != "pin"]
    return {u: _mix(categorical((k + 4) % 8), "#2a2a30", 0.45) for k, u in enumerate(own)}


def _tags(units) -> dict:
    """A short tag per unit (what a lattice's pieces show)."""
    out, seen = {}, set()
    for u, unit in sorted(units.items(), key=lambda kv: int(kv[0])):
        words = unit["name"].split()
        tag = unit["name"] if len(unit["name"]) <= 3 else "".join(w[0] for w in words)[:3]
        tag = tag.upper() if len(unit["name"]) > 3 else tag
        base, k = tag or u, 2
        while tag in seen:
            tag, k = f"{base}{k}", k + 1
        seen.add(tag)
        out[u] = tag
    return out


def _look(u, m, half=None) -> str:
    """CSS background of unit ``u`` drawn in an element ``half`` cm from centre to flat (a
    pin's rings to scale; a lattice: its colour with its background pin dotted on it)."""
    units, colors = m["units"], m["colors"]
    unit = units.get(str(u))
    if unit is None:
        return VOID
    if unit["kind"] == "pin":
        regs = unit["regions"]
        half = half or (regs[-2]["r"] * 1.3)
        stops, a = [], 0.0

        def col(k, r):                      # void rings in alternating greys, to tell apart
            return _mat_color(colors, r["mat"]) if r["mat"] else (
                VOID if k % 2 else _mix(VOID, "#ffffff", 0.35))
        for k, r in enumerate(regs[:-1]):
            b = min(100.0, 100 * r["r"] / half)
            stops.append(f"{col(k, r)} {a:.1f}% {b:.1f}%")
            a = b
        return (f"radial-gradient(circle closest-side, {', '.join(stops)}, transparent {a:.1f}%),"
                f" {col(len(regs) - 1, regs[-1])}")
    own = _unit_colors(units).get(str(u), VOID)
    if unit["kind"] == "stack":                # its base's look, marked with an upright oval
        base = _look(unit["base"], m, half) if unit.get("base") is not None and \
            str(unit["base"]) in units else own
        return ("radial-gradient(ellipse 22% 44% at 50% 50%, rgba(255,255,255,0.92) 0 74%, "
                "rgba(20,20,28,0.85) 77% 90%, transparent 93%), " + base)
    if unit["kind"] == "lattice":
        inner = units.get(str(unit.get("background")))
        dot = own
        if inner and inner["kind"] == "pin":
            dot = _mat_color(colors, inner["regions"][0]["mat"])
        n = max(3, min(6, int((unit.get("size") or "4").split("×")[0].split()[0]) // 3))
        return (f"radial-gradient(circle, {dot} 0 32%, transparent 36%) 0 0 / "
                f"{100 / n:.2f}% {100 / n:.2f}%, {own}")
    return own


def _meta(unit) -> str:
    if unit["kind"] == "pin":
        r = unit["regions"][-2]["r"]
        return f"pin · u={unit['u']} · ⌀ {2 * r:g} cm"
    if unit["kind"] == "lattice":
        p = unit.get("pitch")
        kind = "hexagonal" if unit["lat"] == 2 else "square"
        return f"{kind} {unit.get('size', '')} · u={unit['u']}" + (f" · {p:g} cm" if p else "")
    if unit["kind"] == "stack":
        return f"axial zones · u={unit['u']} · {len(unit['zones'])} zones"
    moved = len(unit.get("moved") or [])
    return (f"universe · u={unit['u']} · {len(unit['cells'])} cells"
            + (f" ({moved} moved by TRCL or FILL (…))" if moved else ""))


def _z(v) -> str:
    return "−∞" if v is None else f"{v:.10g}"


def _swap_text(sw, mats) -> str:
    """'m3 -1 → -0.7; m1 → m4' — what a zone swaps."""
    out = []
    for m, r, m2, r2 in sw:
        if not m2:
            out.append(f"m{m} → void")
        elif m2 == m:
            out.append(f"m{m} {r:g} → {r2:g}")
        else:
            out.append(f"m{m} → m{m2}" + (f" {r2:g}" if r2 != r else ""))
    return "; ".join(out)


def stack_picture(unit, m):
    """The stack's zones as bands, top zone first (unbounded ones short, with an arrow)."""
    zones = unit["zones"]
    spans = [z["hi"] - z["lo"] for z in zones if z["lo"] is not None and z["hi"] is not None]
    unit_h = (sum(spans) / len(spans)) if spans else 1.0
    keys = []
    for z in zones:
        k = tuple(map(tuple, z["swaps"]))
        if k not in keys:
            keys.append(k)
    from mcnpviz.colors import categorical
    bands = []
    for k, z in reversed(list(enumerate(zones))):
        h = (z["hi"] - z["lo"]) / unit_h if z["lo"] is not None and z["hi"] is not None else 0.6
        sw = tuple(map(tuple, z["swaps"]))
        color = "var(--background2)" if not sw and z.get("T") is None else _mix(
            categorical(keys.index(sw) % 8), "#2a2a30", 0.35)
        if z.get("T") is not None:             # warmer zones redder
            color = _mix("#3a4a8a", "#b0402a", max(0.0, min(1.0, (z["T"] - 293.6) / 1500)))
        ends = ("↑ " if z["hi"] is None else "") + ("↓ " if z["lo"] is None else "")
        what = "; ".join(x for x in (_swap_text(z["swaps"], m["materials"]),
                                      f"{z['T']:g} K" if z.get("T") is not None else "") if x)
        bands.append(html.Div([
            html.Span(f"{ends}zone {k + 1}", className="rg-zname"),
            html.Span(f"{_z(z['lo'])} … {'+∞' if z['hi'] is None else _z(z['hi'])} cm",
                      className="rg-zrange"),
            html.Span(what or "as built", className="rg-zswap")],
            className="rg-band", style={"flexGrow": max(0.4, min(h, 6)), "background": color}))
    return html.Div(bands, className="rg-stackpic")


def library(m, sel) -> list:
    """The library of units (pins, lattices) to drag onto the board."""
    units = m["units"]
    if not units:
        return [html.Div("No universes yet: make a pin.", className="muted")]
    out = []
    levels = sorted({x["level"] for x in units.values() if not x.get("internal")})
    for lv in levels:
        out.append(html.Div(f"Level {lv}" + (" · pins and other universes" if lv == 1 else ""),
                            className="rg-level"))
        for u, unit in sorted(units.items(), key=lambda kv: int(kv[0])):
            if unit["level"] != lv or unit.get("internal"):
                continue
            out.append(html.Div([
                html.Div(className="rg-sw", style={"background": _look(u, m)}),
                html.Div([html.Div(unit["name"], className="rg-name"),
                          html.Div(_meta(unit), className="rg-meta")]),
            ], id={"type": "rg-chip", "u": int(u)},
                className="rg-chip" + (" sel" if str(sel) == u else ""), n_clicks=0,
                title=f"{unit['name']} — {_meta(unit)}. Click to show it"
                      + (" on the board." if unit["kind"] == "lattice" else ".")))
    return out


def _hex_centres(unit, positions):
    th = math.radians(unit.get("theta") or 0)
    a1 = (math.cos(th), math.sin(th))
    a2 = (math.cos(th + math.pi / 3), math.sin(th + math.pi / 3))
    return {q: (q[0] * a1[0] + q[1] * a2[0], q[0] * a1[1] + q[1] * a2[1]) for q in positions}


POINTY = "polygon(50% 0, 100% 25%, 100% 75%, 50% 100%, 0 75%, 0 25%)"
FLAT = "polygon(25% 0, 75% 0, 100% 50%, 75% 100%, 25% 100%, 0 50%)"


def layer_fill(unit, layer) -> Dict[str, Optional[int]]:
    """The elements of one layer ("i,j": universe), or of every layer (None where the
    layers differ)."""
    lays = unit.get("layers") or {}
    if layer != ALL_LAYERS and str(layer) in {str(k) for k in lays}:
        return next(v for k, v in lays.items() if str(k) == str(layer))
    if len(lays) <= 1:
        return unit["fill"]
    every = list(lays.values())
    return {q: (v if all(x[q] == v for x in every) else None)
            for q, v in every[0].items()}


def layer_options(unit) -> list:
    """The layer picker: every layer, then each from the top (k, its z range)."""
    ks = lattices.layers(unit)
    if len(ks) <= 1:
        return []
    h = unit["pitch_z"]
    z0 = lattices.height(unit)[0]
    out = [{"label": "every layer", "value": ALL_LAYERS}]
    for n, k in enumerate(sorted(ks, reverse=True)):
        lo = z0 + (len(ks) - 1 - n) * h
        out.append({"label": f"k={k}  (z {lo:g} to {lo + h:g})"
                    + ("  top" if n == 0 else "  bottom" if n == len(ks) - 1 else ""),
                    "value": k})
    return out


def board(unit, m, layer=ALL_LAYERS):
    """The lattice's elements (of a layer) as droppable squares / hexagons, top row
    first; on every layer at once, an element the layers differ in is hatched."""
    positions = lattices.shown_elements(unit)
    if not positions:
        return html.Div(f"✕ {unit.get('why') or 'nothing to show'}", className="err")
    if len(positions) > MAX_ELEMENTS:
        return html.Div(f"{len(positions):,} elements: too many to edit here (up to "
                        f"{MAX_ELEMENTS:,}); edit its fill array in the deck.", className="muted")
    fill, bg = layer_fill(unit, layer), unit.get("background")
    tags = _tags(m["units"])
    half = (unit.get("pitch") or 1) / 2
    looks = {}

    def element(q, style, cls="", px=0):
        v = fill[f"{q[0]},{q[1]}"]
        if v is None:                         # (the layers differ here)
            return html.Div(className="rg-el rg-out rg-mixed" + cls, style=style,
                            title=f"({q[0]}, {q[1]}) · differs from layer to layer",
                            **{"data-rg-pos": f"{q[0]},{q[1]}"})
        if v not in looks:
            looks[v] = _look(v, m, half)
        name = m["units"].get(str(v), {}).get("name", f"universe {v}")
        kind = m["units"].get(str(v), {}).get("kind")
        show_tag = kind != "pin" and px >= 20
        return html.Div(tags.get(str(v), "") if show_tag else None,
                        className="rg-el " + ("rg-bgel" if v == bg else "rg-out") + cls,
                        style={**style, "background": looks[v]},
                        title=f"({q[0]}, {q[1]}) · {name}" + (" (background)" if v == bg else ""),
                        **{"data-rg-pos": f"{q[0]},{q[1]}"})
    mark = {"data-rg-u": str(unit["u"]), "data-rg-edit": "1" if unit.get("editable") else "0"}

    if unit["lat"] == 1:                      # squares that share the board's width
        (i1, i2), (j1, j2), _ = unit["ranges"]
        ni, nj = i2 - i1 + 1, j2 - j1 + 1
        px = (BOARD_PX - max(ni, nj)) / max(ni, nj)
        els = [element((i, j), {}, px=px) for j in range(j2, j1 - 1, -1)
               for i in range(i1, i2 + 1)]
        return html.Div(els, className="rg-grid",
                        style={"gridTemplateColumns": f"repeat({ni}, minmax(0, 1fr))",
                               "width": f"min(100%, {ni * MAX_PX}px)"}, **mark)
    cen = _hex_centres(unit, positions)
    xs = [c[0] for c in cen.values()]
    ys = [c[1] for c in cen.values()]
    flat = (unit.get("theta") or 0) % 60 == 30
    span_x = max(xs) - min(xs) + (2 / math.sqrt(3) if flat else 1)
    span_y = max(ys) - min(ys) + (1 if flat else 2 / math.sqrt(3))
    w, h = (2 / math.sqrt(3), 1.0) if flat else (1.0, 2 / math.sqrt(3))
    gap = 0.94
    els = []                                  # placed in % of the board: it scales
    for q, (x, y) in cen.items():
        left = (x - min(xs) + w * (1 - gap) / 2) / span_x
        top = (max(ys) - y + h * (1 - gap) / 2) / span_y
        els.append(element(q, {"left": f"{100 * left:.3f}%", "top": f"{100 * top:.3f}%",
                               "width": f"{100 * w * gap / span_x:.3f}%",
                               "height": f"{100 * h * gap / span_y:.3f}%",
                               "clipPath": FLAT if flat else POINTY},
                           px=BOARD_PX / max(span_x, span_y)))
    return html.Div(els, className="rg-hexboard",
                    style={"width": f"min(100%, {span_x * MAX_PX:.0f}px)",
                           "aspectRatio": f"{span_x:.4f} / {span_y:.4f}"}, **mark)


def pin_picture(regions, colors):
    """A pin's picture: its rings in their materials' colours."""
    try:
        regs = lattices.check_regions(regions)
    except ValueError as e:
        return html.Div(f"✕ {e}", className="err")
    m = {"units": {"0": {"kind": "pin", "regions": regs, "name": "", "u": 0}},
         "colors": colors}
    return html.Div(className="rg-pinpic", style={"background": _look("0", m)})


def _opts_units(m, exclude=()):
    return [{"label": f"{x['name']} (u={u})", "value": int(u)}
            for u, x in sorted(m["units"].items(), key=lambda kv: int(kv[0]))
            if int(u) not in exclude and not x.get("internal")]


def _preview(lines):
    return card_preview(lines, limit=40, keep_end=0)


def _followed(text: str, msg: str):
    """An edit of a unit, with the axial zone copies of it brought in step and the
    largest unit kept in the automatic box (``lattices.auto_place``)."""
    out = axial.follow(text)
    msg += " · zone copies updated" if out != text else ""
    out, note = lattices.auto_place(out)
    return out, msg + (f" · {note}" if note else "")


def _without_auto_box(text: str, u=None) -> str:
    """The deck without the automatic box (only if it holds ``u``, when given)."""
    box = lattices.auto_box(text)
    return lattices.remove_box(text, box) if box and (u is None or box["u"] == u) else text


# ------------------------------------------------------------------ callbacks


@callback(Output("rg-model", "data"), State("editor", "value"),
          State("rg-model", "data"), Input(VIEW, "data"), prevent_initial_call=True)
def model(text, was, _view):
    """The units without their elements (those stay on the server: a big lattice's
    array is large); unchanged by edits that don't touch them."""
    try:
        m = lattices.light(lattices.model(text or ""))
    except Exception:                          # noqa: BLE001 - the deck mid-edit
        return no_update
    return no_update if m == was else m


@callback(Output("rg-library", "children"), Input("rg-model", "data"),
          Input("rg-sel", "data"), prevent_initial_call=True)
def lib(m, sel):
    """The unit library, the picked unit marked."""
    if not m:
        raise PreventUpdate
    return library(m, sel)


@callback(Output("rg-sel", "data"), Input({"type": "rg-chip", "u": ALL}, "n_clicks"),
          prevent_initial_call=True)
def pick(clicks):
    """A unit clicked in the library: it is shown on the board."""
    t = ctx.triggered_id
    if not t or not any(c for c in clicks or []):
        raise PreventUpdate
    if not next((c["value"] for c in ctx.triggered if c["value"]), None):
        raise PreventUpdate
    return t["u"]


def _placed(c) -> str:
    """Where a holding cell puts the unit: " (a copy of cell n, at (x, y, z))"."""
    bits = ([f"a copy of cell {c['like']}"] if c.get("like") else []) + (
        [c["at"]] if c.get("at") else [])
    return f" ({', '.join(bits)})" if bits else ""


def _swatch_opts(m, exclude=()):
    """Units as dropdown options with their swatch (what a pick is filled with)."""
    return [{"label": f"{x['name']} (u={u})", "value": int(u)}
            for u, x in sorted(m["units"].items(), key=lambda kv: int(kv[0]))
            if int(u) not in exclude and not x.get("internal")]


@callback(Output("rg-head", "children"), Output("rg-board", "children"),
          Output("rg-controls", "style"), Output("rg-bg", "options"),
          Output("rg-bg", "value"), Output("rg-mirror", "options"),
          Output("rg-actions", "style"), Output("rg-edit", "disabled"),
          Output("rg-edit", "title"), Output("rg-del", "disabled"),
          Output("rg-cell", "options"), Output("rg-cards", "children"),
          Output("rg-axial", "disabled"), Output("rg-with", "options"),
          Output("rg-place", "style"), Output("rg-layer", "options"),
          Output("rg-layer-box", "style"), Output("rg-show-drawn", "data"),
          Input("rg-model", "data"), Input("rg-sel", "data"), Input("rg-layer", "value"),
          State("editor", "value"), State("rg-show-drawn", "data"), prevent_initial_call=True)
@drawn.view
def show(m, sel, layer, text):
    """The board: the picked lattice's elements, or the pin's picture, with its controls."""
    if not m:
        raise PreventUpdate
    try:
        m = lattices.model(text or "")               # with the elements
    except Exception:                              # noqa: BLE001 - the deck mid-edit
        raise PreventUpdate from None
    unit = m["units"].get(str(sel)) if sel is not None else None
    box = lattices.auto_box(text or "") or {}
    cells = [{"label": "a new box cell around it", "value": NEW_BOX}] + [
        {"label": f"cell {c['id']}" + (f" · {c['label']}" if c["label"] else "")
         + (f" (holds u={c['fill']})" if c["fill"] else ""), "value": c["id"]}
        for c in m["real"] if c["id"] != box.get("cell") and not c.get("like")]
    # (not the automatic box, nor a LIKE n BUT copy: it holds what n does)
    if unit is None:
        return (html.Div("Pick a unit in the library (or make a pin)." if m["units"] else "",
                         className="muted"), None, HIDE, [], None, [], HIDE, True, "", True,
                cells, None, True, [], HIDE, [], HIDE)
    holders = [x["name"] for x in m["units"].values() if unit["u"] in x.get("uses", [])]
    holders += [f"the automatic box (cell {c['id']})" if c["id"] == box.get("cell")
                else f"cell {c['id']}" + _placed(c) for c in m["real"]
                if c["fill"] == unit["u"]]
    head = [html.B(unit["name"]), html.Span(" · " + _meta(unit), className="muted")]
    if holders:
        head.append(html.Div("in " + ", ".join(holders), className="muted"))
    why = lattices.rewritable(unit) if unit["kind"] == "lattice" else (
        "a universe the editor didn't make (edit it in the deck)"
        if unit["kind"] == "cells" else
        "change its zones in the table below" if unit["kind"] == "stack" else None)
    stacked = unit["kind"] == "stack"
    try:
        cards = [html.Div("In the deck", className="subhead"),
                 _preview(lattices.deck_lines(text or "", unit["u"]))]
    except ValueError:
        cards = None
    shown = {"display": "flex"}
    if unit["kind"] == "lattice":
        excl = {unit["u"], unit["lattice"]} | {
            int(u) for u, x in m["units"].items()
            if unit["u"] in x.get("inside", []) or unit["lattice"] in x.get("inside", [])}
        mir = [{"label": lab, "value": v} for v, lab in MIRRORS[unit["lat"]]]
        note = [] if unit.get("editable") else [
            html.Div(f"Read only: {unit['why']}", className="warn")]
        lay = layer_options(unit)
        return (head + note, board(unit, m, layer), {"display": "block"} if unit.get("editable")
                else HIDE, _opts_units(m, excl), unit.get("background"), mir, shown,
                bool(why), why or "", False, cells, cards, False, _swatch_opts(m, excl),
                shown, lay, {"display": "flex"} if lay else HIDE)
    pic = stack_picture(unit, m) if stacked else None
    if unit["kind"] == "pin":
        pic = html.Div([html.Div(className="rg-pinpic",
                                 style={"background": _look(str(unit["u"]), m)}),
                        html.Table([html.Tr([html.Th("r (cm)"), html.Th("region"),
                                             html.Th("material")])] + [
                            html.Tr([html.Td(f"{r['r']:g}" if r["r"] else "rest"),
                                     html.Td(r.get("name") or ""),
                                     html.Td((f"m{r['mat']} {r['rho']:g}" if r["mat"]
                                              else "void") + f" (cell {r['cell']})")])
                            for r in unit["regions"]], className="mini-table")],
            className="row")
    return (head, pic, HIDE, [], None, [], shown, bool(why), why or "", False, cells,
            cards, stacked, [], shown, [], HIDE)


@callback(Output("rg-layer", "value"), Input("rg-sel", "data"), prevent_initial_call=True)
def layer_reset(_sel):
    """Every layer, when another unit is picked."""
    return ALL_LAYERS


@callback(Output("rg-box-half", "value"), Output("rg-box-z0", "value"),
          Output("rg-box-z1", "value"), Output("rg-box-for", "data"),
          Input("rg-sel", "data"), Input("rg-model", "data"), State("rg-box-for", "data"),
          State("editor", "value"), prevent_initial_call=True)
def box_defaults(sel, m, done_for, text):
    """A box that holds the picked unit (its width; a stack's zones in z; inside the
    world), once per unit picked (sizes typed are kept while it stays picked)."""
    if sel is None or not m or str(sel) not in m.get("units", {}) or done_for == sel:
        raise PreventUpdate
    return (*lattices.default_box(m, int(sel), text or ""), sel)


@callback(Output("rg-box", "style"), Input("rg-cell", "value"))
def box_shown(cell):
    """The box's size only when a new box cell is to be made."""
    return {"display": "flex"} if cell == NEW_BOX else HIDE


@callback(Output("rg-pick-count", "children"), Output("rg-fill-els", "disabled"),
          Output("rg-bg-els", "disabled"), Output("rg-unpick", "disabled"),
          Input("rg-picked", "data"), Input("rg-with", "value"))
def pick_state(picked, with_u):
    """How many elements are picked, and whether they can be filled."""
    n = len(picked or [])
    text = (f"{n} element{'s' if n != 1 else ''} picked" if n else
            "Click elements (Shift / Ctrl: more) or drag a box over them")
    return text, not n or with_u is None, not n, not n


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("rg-msg", "children", allow_duplicate=True),
          Input("rg-fill-els", "n_clicks"), Input("rg-bg-els", "n_clicks"),
          State("rg-picked", "data"), State("rg-with", "value"), State("rg-sel", "data"),
          State("rg-mirror", "value"), State("rg-layer", "value"), State("editor", "value"),
          prevent_initial_call=True)
def fill_elements(_fill, _bg, picked, with_u, sel, mirror, layer, text):
    """The picked elements (and their mirror images) filled with the chosen unit, or with
    the lattice's background."""
    m = lattices.model(text or "")
    unit = (m or {}).get("units", {}).get(str(sel)) if sel is not None else None
    if not picked or unit is None or unit["kind"] != "lattice":
        raise PreventUpdate
    v = unit["background"] if ctx.triggered_id == "rg-bg-els" else with_u
    if v is None:
        raise PreventUpdate
    changes = {}
    try:
        for p in picked:
            i, j = (int(x) for x in p.split(","))
            for q in lattices.orbit(unit, i, j, mirror or "none"):
                changes[q] = int(v)
        name = m["units"][str(v)]["name"]
        what = (f"{name} in {len(changes)} element" + ("s" if len(changes) != 1 else "")
                + (" (the background)" if ctx.triggered_id == "rg-bg-els" else ""))
        ks = lattices.layers(unit)
        k = None if len(ks) <= 1 else ("all" if layer in (None, ALL_LAYERS) else int(layer))
        if k is not None:
            what += " of every layer" if k == "all" else f" of layer k={k}"
        out, msg = _followed(lattices.place(text or "", unit["u"], changes, k),
                             f"{unit['name']}: " + what)
    except (ValueError, KeyError) as e:
        return no_update, html.Span(f"✕ {e}", className="err")
    return {"text": out, "message": msg}, msg


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("rg-msg", "children", allow_duplicate=True),
          Input("rg-bg", "value"), State("rg-sel", "data"), State("rg-model", "data"),
          State("editor", "value"), prevent_initial_call=True)
def background(bg, sel, m, text):
    """The lattice's background unit changed."""
    unit = (m or {}).get("units", {}).get(str(sel)) if sel is not None else None
    if bg is None or unit is None or unit["kind"] != "lattice" or bg == unit["background"]:
        raise PreventUpdate
    try:
        out, msg = _followed(lattices.set_background(text or "", unit["u"], int(bg)),
                             f"{unit['name']}: background {m['units'][str(bg)]['name']}")
    except ValueError as e:
        return no_update, html.Span(f"✕ {e}", className="err")
    return {"text": out, "message": msg}, msg


@callback(Output("rg-fill", "disabled"), Input("rg-cell", "value"),
          Input("rg-sel", "data"), prevent_initial_call=True)
def fill_ready(cell, sel):
    """Whether the picked unit can be placed."""
    return cell is None or sel is None


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("rg-msg", "children", allow_duplicate=True),
          Output("rg-cell", "value"),
          Input("rg-fill", "n_clicks"), State("rg-cell", "value"), State("rg-sel", "data"),
          State("rg-box-half", "value"), State("rg-box-z0", "value"),
          State("rg-box-z1", "value"), State("rg-model", "data"), State("editor", "value"),
          prevent_initial_call=True)
def fill(_n, cell, sel, half, z0, z1, m, text):
    """Put the picked unit in the world: in a new box cell cut out of the cells around it
    (the default), or in a cell of the deck."""
    if cell is None or sel is None:
        raise PreventUpdate
    name = m["units"][str(sel)]["name"]
    text = _without_auto_box(text or "")         # placed by hand from now on
    try:
        if cell == NEW_BOX:
            out, c = lattices.fill_new_box(text or "", int(sel), half, z0, z1)
            msg = (f"{name} is in new cell {c} (a box {2 * float(half):g} cm across, z "
                   f"{float(z0):g} to {float(z1):g}), cut out of the cells around it")
            if float(half) < lattices.default_box(lattices.model(out), int(sel))[0] * 0.999:
                msg += f" · narrower than {name}: part of it is cut off"
        else:
            out = lattices.fill_cell(text or "", int(cell), int(sel))
            msg = f"Cell {cell} holds {name} (FILL={sel}; the cell is void now)"
    except ValueError as e:
        return no_update, html.Span(f"✕ {e}", className="err"), no_update
    return {"text": out, "message": msg}, msg, NEW_BOX


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("rg-msg", "children", allow_duplicate=True),
          Output("rg-sel", "data", allow_duplicate=True),
          Input("rg-del", "n_clicks"), State("rg-sel", "data"), State("rg-model", "data"),
          State("editor", "value"), prevent_initial_call=True)
def delete(_n, sel, m, text):
    """Remove the picked unit's cards."""
    if sel is None:
        raise PreventUpdate
    try:
        kind = m["units"][str(sel)]["kind"]
        out = (axial.delete if kind == "stack" else lattices.delete)(
            _without_auto_box(text or "", int(sel)), int(sel))
        out, msg = _followed(out, f"Took {m['units'][str(sel)]['name']} out of the deck")
    except ValueError as e:
        return no_update, html.Span(f"✕ {e}", className="err"), no_update
    return {"text": out, "message": msg}, msg, None


# ---- the forms: one at a time (another one opened clears the one open)
@callback(Output("rg-pin-form", "style", allow_duplicate=True),
          Output("rg-lat-form", "style", allow_duplicate=True),
          Output("rg-stk-form", "style", allow_duplicate=True),
          Input("rg-new-pin", "n_clicks"), Input("rg-new-lat", "n_clicks"),
          Input("rg-edit", "n_clicks"), Input("rg-axial", "n_clicks"),
          State("rg-sel", "data"), State("rg-model", "data"), prevent_initial_call=True)
def one_form(_p, _l, _e, _a, sel, m):
    """The form being opened stays; the others close (unfinished input is dropped)."""
    trig = ctx.triggered_id
    which = {"rg-new-pin": "pin", "rg-new-lat": "lat", "rg-axial": "stk"}.get(trig)
    if trig == "rg-edit":
        kind = (m or {}).get("units", {}).get(str(sel), {}).get("kind")
        which = {"pin": "pin", "lattice": "lat"}.get(kind)
    if which is None:
        raise PreventUpdate
    return [no_update if f == which else HIDE for f in ("pin", "lat", "stk")]


# ---- the pin form
PIN_START = [{"r": 0.4096, "name": "fuel"}, {"r": 0.418, "name": "gap"},
             {"r": 0.475, "name": "clad"}, {"r": None, "name": "coolant"}]


@callback(Output("rg-pin-form", "style"), Output("rg-pin-rows", "data",
                                                 allow_duplicate=True),
          Output("rg-pin-name", "value"), Output("rg-pin-editing", "data"),
          Output("rg-pin-write", "children"), Output("rg-pin-msg", "children",
                                                     allow_duplicate=True),
          Input("rg-new-pin", "n_clicks"), Input("rg-edit", "n_clicks"),
          Input("rg-pin-cancel", "n_clicks"), State("rg-sel", "data"),
          State("rg-model", "data"), prevent_initial_call=True)
def pin_open(_new, _edit, _cancel, sel, m):
    """Open the pin form (new, or the picked pin) or close it."""
    trig = ctx.triggered_id
    if trig == "rg-pin-cancel":
        return HIDE, no_update, no_update, None, no_update, ""
    if trig == "rg-edit":
        unit = (m or {}).get("units", {}).get(str(sel))
        if not unit or unit["kind"] != "pin":
            raise PreventUpdate
        rows = [{"r": r["r"], "name": r.get("name") or "", "mat": r["mat"], "rho": r["rho"]}
                for r in unit["regions"]]           # (materials kept, not shown)
        return {"display": "block"}, rows, unit["name"], unit["u"], "Update", ""
    return {"display": "block"}, [dict(r) for r in PIN_START], "", None, \
        "Add to the deck", ""


@callback(Output("rg-pin-rows", "data"), Input("rg-pin-addrow", "n_clicks"),
          State("rg-pin-rows", "data"), prevent_initial_call=True)
def pin_rows(_add, rows):
    """Another ring, just outside the outermost one."""
    rows = list(rows or [])
    rs = [r.get("r") for r in rows if r.get("r") not in (None, "")]
    new = {"r": round((max(rs) if rs else 0.4) * 1.15, 4), "name": ""}
    return rows[:-1] + [new] + rows[-1:] if rows else [new]


@callback(Output("rg-pin-pic", "children"), Output("rg-pin-card", "children"),
          Input("rg-pin-rows", "data"), Input("rg-pin-name", "value"),
          Input("rg-pin-form", "style"), State("rg-model", "data"),
          State("rg-pin-editing", "data"), prevent_initial_call=True)
def pin_preview(rows, name, style, m, editing):
    """The pin's picture and cards, as the form stands."""
    if style == HIDE or not m:
        raise PreventUpdate
    pic = pin_picture(rows, m["colors"])
    try:
        u = editing or "U"
        c, s = lattices.pin_cards(name or "pin", u, rows, [f"c{k + 1}" for k in range(9)],
                                  [f"s{k + 1}" for k in range(9)], "imp:…=1")
    except (ValueError, TypeError):
        return pic, None
    return pic, [html.Div("Cards (numbered when written)", className="subhead"),
                 _preview(c + s)]


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("rg-pin-msg", "children"), Output("rg-pin-form", "style",
                                                   allow_duplicate=True),
          Output("rg-sel", "data", allow_duplicate=True),
          Output("rg-msg", "children", allow_duplicate=True),
          Input("rg-pin-write", "n_clicks"), State("rg-pin-name", "value"),
          State("rg-pin-rows", "data"), State("rg-pin-editing", "data"),
          State("editor", "value"), prevent_initial_call=True)
def pin_write(_n, name, rows, editing, text):
    """Write the pin into the deck (new, or in place of the one edited)."""
    try:
        if editing:
            out, msg = _followed(lattices.update(text or "", int(editing),
                                                 {"name": name, "regions": rows}),
                                 f"Updated {name}")
            u = editing
        else:
            out, u = lattices.add_pin(text or "", name, rows)
            out, msg = _followed(out, f"Added {name} (universe {u}); give its regions "
                                      f"materials in Materials › Cell assignments "
                                      f"(universe {u})")
    except ValueError as e:
        return no_update, html.Span(f"✕ {e}", className="err"), no_update, no_update, \
            no_update
    return {"text": out, "message": msg}, "", HIDE, u, msg


# ---- the lattice form
@callback(Output("rg-lat-form", "style"), Output("rg-lat-editing", "data"),
          Output("rg-lat-name", "value"), Output("rg-lat-type", "value"),
          Output("rg-lat-nx", "value"), Output("rg-lat-ny", "value"),
          Output("rg-lat-rings", "value"), Output("rg-lat-theta", "value"),
          Output("rg-lat-bg", "value"), Output("rg-lat-pitch", "value"),
          Output("rg-lat-write", "children"), Output("rg-lat-type", "options"),
          Output("rg-lat-msg", "children", allow_duplicate=True),
          Output("rg-lat-nz", "value"), Output("rg-lat-hz", "value"),
          Input("rg-new-lat", "n_clicks"), Input("rg-edit", "n_clicks"),
          Input("rg-lat-cancel", "n_clicks"), State("rg-sel", "data"),
          State("rg-model", "data"), prevent_initial_call=True)
def lat_open(_new, _edit, _cancel, sel, m):
    """Open the lattice form (new, or the picked lattice) or close it."""
    trig = ctx.triggered_id
    types = [{"label": "square", "value": 1}, {"label": "hexagonal", "value": 2}]
    if trig == "rg-lat-cancel":
        return (HIDE, None) + (no_update,) * 10 + ("", no_update, no_update)
    unit = (m or {}).get("units", {}).get(str(sel)) if sel is not None else None
    if trig == "rg-edit":
        if not unit or unit["kind"] != "lattice":
            raise PreventUpdate
        s = lattices.spec_of(unit)
        fixed = [dict(o, disabled=o["value"] != s["lat"]) for o in types]
        return ({"display": "block"}, unit["u"], s["name"], s["lat"], s.get("nx", 17),
                s.get("ny", 17), s.get("rings", 9), s.get("theta", 0), s["background"],
                s["pitch"], "Update", fixed, "", s.get("nz") or 1, s.get("pitch_z"))
    bg = sel if unit else None
    return ({"display": "block"}, None, "", 1, 17, 17, 9, 0, bg, None, "Add to the deck",
            types, "", 1, None)


@callback(Output("rg-lat-sq", "style"), Output("rg-lat-hex", "style"),
          Input("rg-lat-type", "value"), prevent_initial_call=True)
def lat_type(t):
    """Square or hexagonal lattice: their size fields."""
    return (HIDE, None) if t == 2 else (None, HIDE)


@callback(Output("rg-lat-bg", "options"),
          Input("rg-model", "data"), Input("rg-lat-editing", "data"), prevent_initial_call=True)
def lat_opts(m, editing):
    """The units a lattice's background can be."""
    if not m:
        raise PreventUpdate
    excl = set()
    if editing:
        unit = m["units"].get(str(editing), {})
        excl = {int(editing), unit.get("lattice")} | {
            int(u) for u, x in m["units"].items() if int(editing) in x.get("inside", [])}
    return _swatch_opts(m, excl)


@callback(Output("rg-lat-pitch", "value", allow_duplicate=True),
          Output("rg-lat-theta", "value", allow_duplicate=True),
          Input("rg-lat-bg", "value"),
          State("rg-lat-pitch", "value"), State("rg-lat-editing", "data"),
          State("rg-model", "data"), prevent_initial_call=True)
def lat_defaults(bg, pitch, editing, m):
    """A lattice of lattices: the pitch of the one inside and the other hexagon
    orientation; of pins: a pitch that leaves water round the pin (1.26 × its diameter / 2
    × 2)."""
    if editing or not m:
        raise PreventUpdate
    unit = m["units"].get(str(bg))
    pitch_out = th = no_update
    if unit and unit["kind"] == "lattice":
        if unit["lat"] == 2:
            th = ((unit.get("theta") or 0) + 30) % 60
        if unit.get("width") and pitch in (None, ""):
            pitch_out = round(unit["width"], 6)
    elif unit and unit["kind"] == "pin" and pitch in (None, ""):
        pitch_out = round(2 * 1.33 * unit["regions"][-2]["r"], 4)
    return pitch_out, th

lat_inputs = [Input("rg-lat-name", "value"), Input("rg-lat-type", "value"),
              Input("rg-lat-nx", "value"), Input("rg-lat-ny", "value"),
              Input("rg-lat-rings", "value"), Input("rg-lat-theta", "value"),
              Input("rg-lat-bg", "value"), Input("rg-lat-pitch", "value"),
              Input("rg-lat-nz", "value"), Input("rg-lat-hz", "value")]


def _spec(name, t, nx, ny, rings, theta, bg, pitch, nz, hz, around=None):
    return {"name": name, "lat": t, "nx": nx, "ny": ny, "rings": rings, "theta": theta,
            "background": bg, "pitch": pitch, "nz": nz or 1, "pitch_z": hz,
            "around": around or {"mat": 0, "rho": None}}


def _around(m, editing):
    """What surrounds an edited lattice (kept: set in Materials › Cell assignments)."""
    unit = (m or {}).get("units", {}).get(str(editing)) if editing else None
    return lattices.spec_of(unit)["around"] if unit else None


@callback(Output("rg-lat-note", "children"), Output("rg-lat-card", "children"),
          *lat_inputs, Input("rg-lat-form", "style"), State("rg-model", "data"),
          State("rg-lat-editing", "data"), State("editor", "value"), prevent_initial_call=True)
def lat_preview(name, t, nx, ny, rings, theta, bg, pitch, nz, hz, style, m, editing, text):
    """The lattice's cards, as the form stands."""
    if style == HIDE or not m:
        raise PreventUpdate
    spec = _spec(name or "lattice", t, nx, ny, rings, theta, bg, pitch, nz, hz,
                 _around(m, editing))
    notes = []
    unit = m["units"].get(str(bg))
    try:
        s = lattices.check_spec(spec)
    except ValueError as e:                    # what is still missing
        return html.Span(f"{str(e)[0].upper()}{str(e)[1:]}.", className="muted"), None
    if unit:
        if unit["kind"] == "pin":
            d = 2 * unit["regions"][-2]["r"]
            half = s["pitch"] / 2
            if d / 2 > half:
                notes.append(f"⚠ {unit['name']} is {d:g} cm across: the element cuts it")
        elif unit.get("width"):
            if unit["width"] > s["pitch"] + 1e-9:
                notes.append(f"⚠ {unit['name']} is {unit['width']:g} cm across: the "
                             f"element ({s['pitch']:g} cm) cuts it")
            else:
                notes.append(f"{unit['name']} is {unit['width']:g} cm across; the gap "
                             f"between them is {s['pitch'] - unit['width']:g} cm")
    width = (s["nx"] * s["pitch"] if s["lat"] == 1 else s["rings"] * s["pitch"] * math.sqrt(3))
    notes.append(f"{name or 'It'} is {width:g} cm across" + (" (flats)" if s["lat"] == 2
                                                              else "")
                 + (f" and {s['nz'] * s['pitch_z']:g} cm tall ({s['nz']} layers)"
                    if s["nz"] > 1 else ""))
    try:
        if editing:
            out = lattices.update(text or "", int(editing), s)
            lines = lattices.deck_lines(out, int(editing))
        else:
            ranges = lattices.index_ranges(s)
            inner, pad = lattices.element_positions(s, ranges)
            ent = {q: s["background"] for q in inner}
            ent.update({q: "P" for q in pad})
            c, sf = lattices.lattice_cards(s, "L", "C", "P" if s["lat"] == 2 else None,
                                           ["c1", "c2", "c3", "c4", "c5"],
                                           [f"s{k + 1}" for k in range(
                                               (12 if s["lat"] == 2 else 8)
                                               + (4 if s["nz"] > 1 else 0))], "imp:…=1", ent)
            lines = c + sf
    except ValueError as e:
        return [html.Div(n) for n in notes] + [html.Div(f"✕ {e}", className="err")], None
    return [html.Div(n, className="warn" if n.startswith("⚠") else "") for n in notes], \
        [html.Div("Cards" + ("" if editing else " (numbered when written)"),
                  className="subhead"), _preview(lines)]


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("rg-lat-msg", "children"), Output("rg-lat-form", "style",
                                                   allow_duplicate=True),
          Output("rg-sel", "data", allow_duplicate=True),
          Output("rg-msg", "children", allow_duplicate=True),
          Input("rg-lat-write", "n_clicks"), *[State(i.component_id, i.component_property)
                                               for i in lat_inputs],
          State("rg-lat-editing", "data"), State("rg-model", "data"),
          State("editor", "value"), prevent_initial_call=True)
def lat_write(_n, name, t, nx, ny, rings, theta, bg, pitch, nz, hz, editing, m, text):
    """Write the lattice into the deck (new, or in place of the one edited)."""
    spec = _spec(name, t, nx, ny, rings, theta, bg, pitch, nz, hz, _around(m, editing))
    try:
        if editing:
            out, msg = _followed(lattices.update(text or "", int(editing), spec),
                                 f"Updated {name}")
            u = int(editing)
        else:
            out, u = lattices.add_lattice(text or "", spec)
            out, msg = _followed(out, f"Added {name} (universe {u}, its lattice {u - 1})")
    except ValueError as e:
        return no_update, html.Span(f"✕ {e}", className="err"), no_update, no_update, \
            no_update
    return {"text": out, "message": msg}, "", HIDE, u, msg


# ---- axial zones: the form, the zones, their temperatures
@callback(Output("rg-stk-form", "style"), Output("rg-stk-base", "data"),
          Output("rg-stk-name", "value"), Output("rg-stk-msg", "children",
                                                   allow_duplicate=True),
          Input("rg-axial", "n_clicks"), Input("rg-stk-cancel", "n_clicks"),
          State("rg-sel", "data"), State("rg-model", "data"), prevent_initial_call=True)
def stack_open(_open, _cancel, sel, m):
    """Open the axial-zones form for the picked unit, or close it."""
    if ctx.triggered_id == "rg-stk-cancel":
        return HIDE, None, no_update, ""
    unit = (m or {}).get("units", {}).get(str(sel)) if sel is not None else None
    if unit is None or unit["kind"] == "stack":
        raise PreventUpdate
    return {"display": "block"}, unit["u"], f"{unit['name']} by height", ""


@callback(Output("rg-stk-note", "children"), Input("rg-stk-lo", "value"),
          Input("rg-stk-hi", "value"), Input("rg-stk-n", "value"),
          Input("rg-stk-base", "data"), State("rg-model", "data"), prevent_initial_call=True)
def stack_note(lo, hi, n, base, m):
    """What the form will write: the zones and their heights."""
    if base is None:
        raise PreventUpdate
    name = (m or {}).get("units", {}).get(str(base), {}).get("name", f"universe {base}")
    try:
        lo, hi, n = float(lo), float(hi), int(n)
    except (TypeError, ValueError):
        return f"Stack {name}: give the bottom, the top and how many zones between."
    if hi <= lo or n < 1:
        return "The top must be above the bottom."
    return (f"{n + 2} zones of {name}: below {lo:g} · {n} × {(hi - lo) / n:g} cm · "
            f"above {hi:g}")


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("rg-stk-msg", "children"), Output("rg-stk-form", "style",
                                                   allow_duplicate=True),
          Output("rg-sel", "data", allow_duplicate=True),
          Output("rg-msg", "children", allow_duplicate=True),
          Input("rg-stk-write", "n_clicks"), State("rg-stk-base", "data"),
          State("rg-stk-name", "value"), State("rg-stk-lo", "value"),
          State("rg-stk-hi", "value"), State("rg-stk-n", "value"),
          State("editor", "value"), prevent_initial_call=True)
def stack_write(_n, base, name, lo, hi, n, text):
    """Write the new stack into the deck."""
    if base is None:
        raise PreventUpdate
    try:
        out, s = axial.add(text or "", int(base), name, lo, hi, n)
    except ValueError as e:
        return no_update, html.Span(f"✕ {e}", className="err"), no_update, no_update, \
            no_update
    out, msg = _followed(out, f"Added {' '.join(name.split())} (universe {s})")
    return {"text": out, "message": msg}, "", HIDE, s, msg


def _zone_rows(unit, m):
    return [{"id": k, "zone": k + 1, "lo": _z(z["lo"]),
             "hi": None if z["hi"] is None else float(f"{z['hi']:.10g}"),
             "T": z.get("T"),
             "swaps": "; ".join(x for x in (
                 _swap_text(z["swaps"], m["materials"]),
                 "at the zone's temperature" if z.get("T") is not None else "") if x)
             or "as built"}
            for k, z in enumerate(unit["zones"])]


def _stack_of(m, sel):
    unit = (m or {}).get("units", {}).get(str(sel)) if sel is not None else None
    return unit if unit and unit["kind"] == "stack" else None


@callback(Output("rg-stack", "style"), Output("rg-zones", "data"),
          Output("rg-zones", "selected_rows"), Output("rg-stale", "style"),
          Output("rg-stale-msg", "children"),
          Input("rg-model", "data"), Input("rg-sel", "data"),
          State("rg-zones", "selected_rows"), State("rg-zones", "data"),
          State("editor", "value"), prevent_initial_call=True)
def stack_view(m, sel, ticked, was, text):
    """The picked stack's zones (ticks kept while it stays picked), and whether its zone
    copies still match its base."""
    unit = _stack_of(m, sel)
    if unit is None:
        return HIDE, [], [], HIDE, ""
    rows = _zone_rows(unit, m)
    same = was and len(was) == len(rows) and ctx.triggered_id == "rg-model"
    keep = [k for k in (ticked or []) if k < len(rows)] if same else []
    stale = unit["base"] is not None and axial.stale(text or "", unit["u"])
    base = m["units"].get(str(unit["base"]), {}).get("name", f"universe {unit['base']}")
    note = (f"The zone copies don't match {base} with their swaps any more ({base} was "
            f"changed in the deck)." if stale else "")
    if unit["base"] is None:
        note, stale = ("Its header line doesn't name its base (\"… axial zones of … "
                       "(universe n)\"), so its zones can't be changed here."), True
    return {"display": "block"}, rows, keep, {"display": "flex"} if stale else HIDE, note


def _planes(unit):
    return [z["hi"] for z in unit["zones"][:-1]]


def _t(v):
    """A typed temperature (K), None when blank."""
    if v in (None, ""):
        return None
    t = float(v)
    if not 0 < t < 1e5:
        raise ValueError(f"{t:g} K: give a temperature above 0 K")
    return t


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("rg-msg", "children", allow_duplicate=True),
          Output("rg-zones", "data", allow_duplicate=True),
          Input("rg-zones", "data_timestamp"), Input("rg-split", "n_clicks"),
          State("rg-zones", "data"), State("rg-zones", "selected_rows"),
          State("rg-sel", "data"), State("rg-model", "data"), State("editor", "value"),
          prevent_initial_call=True)
def zone_edit(_ts, _split, rows, ticked, sel, light, text):
    """Planes moved (a zone's To typed), added (on the top zone, or a split) or removed (a
    zone deleted: merged with the one below)."""
    try:
        unit = _stack_of(lattices.model(text or ""), sel)
    except Exception:                              # noqa: BLE001 - the deck mid-edit
        raise PreventUpdate from None
    if unit is None:
        raise PreventUpdate
    planes = _planes(unit)
    zones = unit["zones"]
    rows = rows or []
    try:
        if ctx.triggered_id == "rg-split":
            picks = [k for k in (ticked or []) if k < len(zones)]
            if not picks:
                raise ValueError("tick the zones to split")
            bounded = [k for k in picks if zones[k]["lo"] is not None and zones[k]["hi"] is not None]
            if not bounded:
                raise ValueError("the bottom and top zones have no end to split at: type a "
                                 "To on the top zone instead")
            new = planes + [(zones[k]["lo"] + zones[k]["hi"]) / 2 for k in bounded]
            what = "split zone" + ("s " if len(bounded) > 1 else " ") + ", ".join(
                str(k + 1) for k in bounded)
        elif len(rows) < len(zones):              # a row deleted: merge it with the one below
            gone = next(k for k in range(len(zones)) if k not in {r["id"] for r in rows})
            if len(planes) == 1:
                raise ValueError("a stack keeps at least two zones (delete the stack instead)")
            new = [p for j, p in enumerate(planes) if j != max(0, gone - 1)]
            what = f"merged zone {gone + 1}"
        elif any(_t(r.get("T")) != zones[r["id"]].get("T") for r in rows
                 if r["id"] < len(zones)):     # a temperature typed (or cleared)
            r = next(r for r in rows if r["id"] < len(zones)
                     and _t(r.get("T")) != zones[r["id"]].get("T"))
            t = _t(r.get("T"))
            picks = sorted({r["id"]} | {k for k in (ticked or []) if k < len(zones)})
            out = axial.set_temperatures(text or "", unit["u"], picks, t)
            zs = ", ".join(str(k + 1) for k in picks)
            msg = (f"{unit['name']}, zone{'s' if len(picks) > 1 else ''} {zs}: "
                   + (f"{t:g} K (materials mixed between the libraries' temperatures, "
                      f"TMP {t:g} K)" if t is not None else "as built"))
            return {"text": out, "message": msg}, msg, no_update
        else:
            new = list(planes)
            what = None
            for r in rows:
                k, hi = r["id"], r.get("hi")
                if k < len(planes) and hi is not None and hi != planes[k]:
                    new[k] = float(hi)
                    what = f"zone {k + 1} now ends at {float(hi):g} cm"
                elif k == len(planes) and hi not in (None, ""):
                    new.append(float(hi))
                    what = f"a plane at {float(hi):g} cm"
            if what is None:
                raise PreventUpdate
            if any(b <= a for a, b in zip(new, new[1:])):
                raise ValueError("each zone must end above where it starts and below the "
                                 "next zone's end")
        out = axial.set_planes(text or "", unit["u"], new)
    except (ValueError, TypeError) as e:                 # the table as the deck has it
        return no_update, html.Span(f"✕ {e}", className="err"), _zone_rows(unit, light)
    msg = f"{unit['name']}: {what}"
    return {"text": out, "message": msg}, msg, no_update


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("rg-msg", "children", allow_duplicate=True),
          Input("rg-rebuild", "n_clicks"), State("rg-sel", "data"),
          State("editor", "value"), prevent_initial_call=True)
def stack_rebuild(_n, sel, text):
    """The zone copies written again from the base (after the base was edited in the
    deck)."""
    try:
        out = axial.rebuild(text or "", int(sel))
    except (ValueError, TypeError) as e:
        return no_update, html.Span(f"✕ {e}", className="err")
    msg = "Zone copies rebuilt from the base"
    return {"text": out, "message": msg}, msg
