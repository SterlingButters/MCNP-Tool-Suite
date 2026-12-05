"""Geometry tab › Volumes and areas: each cell's VOL (typed in the table, written to the
deck in the form it already uses) beside a sampled estimate ±1σ, and the AREA card per
surface. The estimate is for checking or filling VOL: MCNP needs VOL for a tallied cell it
cannot compute, and a wrong VOL silently scales an F4. Cards are written by
``geometry.volumes``."""
from __future__ import annotations

import hashlib
import math
import re

from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from ..deck import syntax
from ..geometry import volumes as V
from ..ui import drawn, widgets
from ..ui.widgets import num, table

VIEW = "view-Geometry"

VOL_COLUMNS = [{"name": "Cell", "id": "id", "editable": False},
               {"name": "Cell card", "id": "what", "editable": False},
               {"name": "VOL (cm³)", "id": "vol", "editable": True},
               {"name": "Estimate (cm³)", "id": "est", "editable": False},
               {"name": "± std. dev.", "id": "sigma", "editable": False},
               {"name": "VOL vs estimate", "id": "check", "editable": False}]
AREA_COLUMNS = [{"name": "Surface", "id": "id", "editable": False},
                {"name": "Type", "id": "type", "editable": False},
                {"name": "AREA (cm²)", "id": "area", "editable": True},
                {"name": "Comment", "id": "comment", "editable": False}]


def section():
    """The Volumes and areas section of the Geometry tab."""
    return widgets.section(
        "Volumes and areas",
        html.Div("VOL per cell: type it in the table (blank: MCNP computes it, when it can). "
                 "Estimate samples points in the box around the problem and counts those in "
                 "each real-world cell; VOL ← estimate copies it for the ticked cells.",
                 className="hint"),
        html.Div([
            html.Span("Points", className="muted", title="points sampled (σ falls as 1/√points)"),
            num("vol-n", 200000, step=1, min=1000),
            html.Button("Estimate volumes", id="vol-go"),
            html.Button("VOL ← estimate", id="vol-use", disabled=True,
                        title="the estimate written as VOL for the ticked cells"),
            html.Span(id="vol-msg", className="muted grow"),
        ], className="row wrap"),
        dcc.Loading(table("vol-table", VOL_COLUMNS, editable=True, compact=True,
                          in_view=True, row_selectable="multi", selected_rows=[], page_action="none",
                          style_table={"maxHeight": "300px"},
                          style_data_conditional=[
                              {"if": {"filter_query": "{flag} = 'off'", "column_id": "check"},
                               "color": "var(--error)"}]),
                    type="dot", delay_show=300),
        html.Div(id="vol-note", className="muted status-line"),
        html.Details([html.Summary("Surface areas (AREA)"), html.Div([
            html.Div("AREA per surface, for surface tallies (F2) MCNP cannot compute; blank: "
                     "computed.", className="hint"),
            table("area-table", AREA_COLUMNS, editable=True, compact=True, page_action="none",
                  in_view=True,
                  style_table={"maxHeight": "260px"}),
        ])], className="fill top-gap", id="area-block"),
        dcc.Store(id="vol-est"), drawn.store("vol-drawn"), drawn.store("area-drawn"),
        id="vol-section")


def geometry_key(text: str) -> str:
    """A hash of the cell and surface blocks less their vol= entries (an estimate holds
    while they do)."""
    b = syntax.blocks(text or "")
    body = re.sub(r"(?i)(^|\s)vol\s*=\s*\S+", " ",
                  "\n".join(b.lines[b.cells[0]:b.surfaces[1]]))
    body = "\n".join(" ".join(ln.split()) for ln in body.split("\n"))
    return hashlib.sha1(body.encode()).hexdigest()


def _g(v: float) -> str:
    return f"{v:.5g}"


def rows(text: str, est: dict | None) -> tuple:
    """(table rows, note): the cells (not those of zero importance), their VOL and the
    estimate when it is for this geometry."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    vols, form, no = V.read_vol(text or "")
    if est and est.get("key") != geometry_key(text):
        est = None
    cells_est = {int(k): v for k, v in (est or {}).get("cells", {}).items()}
    out = []
    for c in syntax.cells(lines):
        cid = c["id"]
        if c.get("imp0"):
            continue
        what = ("void" if not c["mat"] else f"m{c['mat']} {c['rho']:g}" if c["rho"] is not None
                else f"m{c['mat']}")
        if c.get("universe"):
            what += f" · u={c['universe']}"
        if c.get("comment"):
            what += f" · {c['comment']}"
        r = {"id": cid, "what": what, "vol": vols.get(cid, ""), "est": "", "sigma": "",
             "check": "", "flag": ""}
        e = cells_est.get(cid)
        if e is not None:
            v, s, reach = e
            r["est"] = ("≥ " if reach else "") + _g(v)
            r["sigma"] = _g(s)
            if r["vol"]:
                try:
                    given = float(r["vol"])
                    k = abs(given - v) / s if s > 0 else (0 if given == v else math.inf)
                    r["check"] = (f"{(given - v) / v * 100:+.1f}% ({k:.1f}σ)" if v > 0 else
                                  f"{k:.1f}σ")
                    r["flag"] = "off" if k > 3 and not reach else "ok"
                except ValueError:
                    r["check"], r["flag"] = "not a number", "off"
        elif est and c.get("universe"):
            r["est"] = "in a universe"
        out.append(r)
    note = []
    if no:
        note.append("VOL NO: MCNP computes no volumes; every tallied cell needs one here.")
    if form == "data":
        note.append("VOL is a data card in this deck: entries go there.")
    if est:
        note.append(f"Estimate: {est['n']:,} points in the box {_box(est)} cm.")
    return out, " ".join(note)


def _box(est) -> str:
    lo, hi = est["lo"], est["hi"]
    return " × ".join(f"[{_g(a)}, {_g(b)}]" for a, b in zip(lo, hi))


@callback(Output("vol-table", "data"), Output("vol-note", "children"),
          Output("vol-drawn", "data"),
          Input(VIEW, "data"), Input("vol-est", "data"), State("editor", "value"),
          State("vol-drawn", "data"),
          prevent_initial_call=True)
@drawn.view
def vol_rows(_view, est, text):
    """The cells' VOL and the estimate beside it."""
    return rows(text, est)


@callback(Output("vol-est", "data"), Output("vol-msg", "children"),
          Input("vol-go", "n_clicks"), State("vol-n", "value"), State("editor", "value"),
          prevent_initial_call=True, running=[(Output("vol-go", "disabled"), True, False)])
def vol_estimate(_n, n, text):
    """Sample the problem's box."""
    try:
        e = V.estimate(text or "", int(n or 200000))
    except Exception as err:                         # noqa: BLE001 - shown
        return no_update, html.Span(f"✕ {err}", className="err")
    e["cells"] = {str(k): list(v) for k, v in e["cells"].items()}
    e["key"] = geometry_key(text)
    return e, f"{len(e['cells'])} cells estimated"


@callback(Output("vol-use", "disabled"), Input("vol-table", "selected_rows"),
          Input("vol-table", "data"), prevent_initial_call=True)
def vol_use_ready(picked, data):
    return not any(i < len(data or []) and data[i]["est"] not in ("", "in a universe")
                   for i in (picked or []))


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("vol-drawn", "data", allow_duplicate=True),
          Input("vol-table", "data_timestamp"), Input("vol-use", "n_clicks"),
          State("vol-table", "data"), State("vol-table", "data_previous"),
          State("vol-table", "selected_rows"), State("vol-est", "data"),
          State("editor", "value"), prevent_initial_call=True)
def vol_write(_ts, _use, data, previous, picked, est, text):
    """A VOL typed in the table, or the estimates of the ticked cells, into the deck (a
    refused one: the table is drawn again in full at the next redraw)."""
    if ctx.triggered_id == "vol-use":
        cells = {int(k): v for k, v in (est or {}).get("cells", {}).items()}
        if not est or est.get("key") != geometry_key(text):
            raise PreventUpdate
        ids = [data[i]["id"] for i in (picked or []) if i < len(data or [])]
        values = {cid: _g(cells[cid][0]) for cid in ids if cid in cells}
        if not values:
            raise PreventUpdate
        msg = "VOL ← estimate for cell" + ("s " if len(values) > 1 else " ") + \
            ", ".join(map(str, values))
    else:
        before = {r["id"]: r["vol"] for r in previous or []}
        values = {r["id"]: str(r["vol"] or "").strip() for r in data or []
                  if r["id"] in before and str(r["vol"] or "").strip() != str(before[r["id"]] or "")}
        if not values:
            raise PreventUpdate
        bad = [v for v in values.values() if v and not _number(v)]
        if bad:
            return {"text": text, "message": f"✕ VOL must be a number, not {bad[0]!r}"}, []
        msg = "; ".join(f"cell {k}: VOL {v}" if v else f"cell {k}: VOL removed"
                        for k, v in values.items())
    out = V.set_vol(text or "", values)
    if out == text:
        raise PreventUpdate
    return {"text": out, "message": msg}, no_update


def _number(v: str) -> bool:
    try:
        return float(v) >= 0
    except ValueError:
        return False


@callback(Output("area-table", "data"), Output("area-drawn", "data"),
          Input(VIEW, "data"), State("editor", "value"),
          State("area-drawn", "data"),
          prevent_initial_call=True)
@drawn.view
def area_rows(_view, text):
    lines = (text or "").replace("\r\n", "\n").split("\n")
    areas = V.read_area(text or "")
    return [{"id": int(s["id"]), "type": s["kind"].upper(), "area": areas.get(int(s["id"]), ""),
             "comment": s["comment"]} for s in syntax.surfaces(lines)]


@callback(Output("card-edit", "data", allow_duplicate=True),
          Output("area-drawn", "data", allow_duplicate=True),
          Input("area-table", "data_timestamp"), State("area-table", "data"),
          State("area-table", "data_previous"), State("editor", "value"),
          prevent_initial_call=True)
def area_write(_ts, data, previous, text):
    """An AREA typed in the table: the AREA card rewritten (refused: the table drawn again
    in full at the next redraw)."""
    before = {r["id"]: str(r["area"] or "") for r in previous or []}
    values = {r["id"]: str(r["area"] or "").strip() for r in data or []
              if r["id"] in before and str(r["area"] or "").strip() != before[r["id"]]}
    if not values:
        raise PreventUpdate
    bad = [v for v in values.values() if v and not _number(v)]
    if bad:
        return {"text": text, "message": f"✕ AREA must be a number, not {bad[0]!r}"}, []
    out = V.set_area(text or "", values)
    if out == text:
        raise PreventUpdate
    return {"text": out, "message": "; ".join(
        f"surface {k}: AREA {v}" if v else f"surface {k}: AREA removed" for k, v in values.items())}, no_update
