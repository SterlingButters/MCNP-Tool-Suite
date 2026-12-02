"""Materials tab › Depletion (BURN): which materials burn (or only count for the power
normalisation), the time steps and their power fractions, the power, the burnup options and
OMIT, written to the BURN card as they change (KCODE problems only). MATMOD, SWAPB and
NOSTATS are kept as the card has them. Read and written by ``materials.burn``."""
from __future__ import annotations

from dash import Input, Output, State, callback, ctx, dcc, html
from dash.exceptions import PreventUpdate

from ..deck import cardio, syntax
from ..deck import model as dmodel
from ..materials import burn as B
from ..ui import widgets
from ..ui.widgets import card_preview, num, table

VIEW = "view-Materials"
ROLES = {"": "—", "burn": "burned", "heat": "heating only"}
MAT_COLUMNS = [{"name": "Material", "id": "name", "editable": False},
               {"name": "Depletion", "id": "role", "presentation": "dropdown", "editable": True},
               {"name": "MATVOL (cm³)", "id": "matvol", "editable": True}]
STEP_COLUMNS = [{"name": "Step", "id": "step", "editable": False},
                {"name": "Days", "id": "days", "editable": True, "type": "numeric"},
                {"name": "Power", "id": "pfrac", "editable": True, "type": "numeric"},
                {"name": "Ends (days)", "id": "at", "editable": False}]
OPTION_IDS = ("burn-power", "burn-q", "burn-tier", "burn-order", "burn-each", "burn-models",
              "burn-af1", "burn-af2", "burn-omit")


def section():
    """The Depletion (BURN) section."""
    opt = lambda label, ctl, tip=None: html.Label([html.Span(label, className="field-label"),
                                                   ctl], className="field", title=tip)
    drop = lambda id_, options, value: dcc.Dropdown(
        id=id_, value=value, clearable=False, searchable=False, className="burn-drop",
        options=[{"label": v, "value": k} for k, v in options.items()])
    return widgets.section(
        "Depletion (BURN)",
        html.Div("Burnup with CINDER90 between KCODE steps (needs CINDER.dat with the nuclear "
                 "data). Pick the materials, the steps and the power; the BURN card follows.",
                 className="hint"),
        html.Div(id="burn-notes", className="status-line"),
        html.Div([
            html.Div([
                html.Div("Materials", className="subhead"),
                table("burn-mats", MAT_COLUMNS, editable=True, compact=True, fit=True,
                      page_action="none", dropdown={"role": {"options": [
                          {"label": v, "value": k} for k, v in ROLES.items()],
                          "clearable": False}},
                      style_table={"maxHeight": "240px"}),
                html.Div("Burned: transmuted and counted for the power. Heating only: counted, "
                         "not transmuted. MATVOL: the total volume of every cell with the "
                         "material — needed for repeated structures and lattices (one per "
                         "listed material, or none).", className="hint"),
            ], className="burn-col"),
            html.Div([
                html.Div("Time steps", className="subhead"),
                table("burn-steps", STEP_COLUMNS, editable=True, compact=True, fit=True,
                      row_deletable=True, page_action="none", style_table={"maxHeight": "240px"}),
                html.Div([html.Button("Add a step", id="burn-add"),
                          html.Span("Power: the fraction of POWER in the step (0: decay only)",
                                    className="muted")],
                         className="row top-gap"),
            ], className="burn-col"),
        ], className="burn-split"),
        html.Div([
            opt("Power (MW)", num("burn-power", None, "1"),
                "total recoverable fission power (POWER; default 1 MW)"),
            opt("Q multiplier", num("burn-q", None, "1"), "BOPT b1"),
            opt("Fission products", drop("burn-tier", B.TIERS, 0),
                "BOPT b2: Tier 1 (default) to Tier 3 (every product with CINDER90 yields)"),
            opt("Inventory sorted by", drop("burn-order", B.ORDERS, 1), "BOPT b2"),
            opt("No tabular data", drop("burn-models", B.MODELS, -1), "BOPT b3"),
            opt("Atom fraction floor", num("burn-af1", None, "1e-10"), "AFMIN af1"),
            opt("Chain convergence", num("burn-af2", None, "1e-10"), "AFMIN af2"),
        ], className="row wrap top-gap"),
        html.Div([
            dcc.Checklist(id="burn-each", value=[], className="chips left",
                          options=[{"label": "print the inventory after every step",
                                    "value": "each"}]),
        ], className="row"),
        html.Div([
            opt("Omit from transport (OMIT)", dcc.Input(
                id="burn-omit", value="", debounce=True, className="mono grow",
                placeholder="m n target… (m = −1: every MAT material)")),
        ], className="row top-gap burn-omit"),
        html.Div([html.Button("Remove the BURN card", id="burn-remove")],
                 className="row top-gap"),
        html.Div(id="burn-card"),
        id="burn-section")


def _rows(text: str, card):
    """(material rows, step rows) for the tables."""
    mats = {m: (b, v) for m, b, v in B.materials(card)}
    out = []
    for m in dmodel.parse(text or "").get("materials", []):
        b, v = mats.pop(m["id"], (None, ""))
        name = m["card"] + (f" · {m['label']}" if m.get("label") else "")
        out.append({"id": m["id"], "name": name,
                    "role": "" if b is None else ("burn" if b else "heat"), "matvol": v})
    for m, (b, v) in mats.items():                   # on MAT, not in the deck
        out.append({"id": m, "name": f"M{m} ✕ not in the deck",
                    "role": "burn" if b else "heat", "matvol": v})
    steps, at = [], 0.0
    for i, (t, f) in enumerate(B.steps(card)):
        at += B._num(t, 0.0)
        steps.append({"id": i, "step": i + 1, "days": B._num(t), "pfrac": B._num(f),
                      "at": f"{at:g}"})
    return out, steps


@callback(Output("burn-mats", "data"), Output("burn-steps", "data"),
          *[Output(i, "value") for i in OPTION_IDS], Output("burn-notes", "children"),
          Output("burn-card", "children"),
          Input(VIEW, "data"), State("editor", "value"), prevent_initial_call=True)
def load(_view, text):
    """The deck's BURN card in the controls."""
    card = B.read(text)
    mats, steps = _rows(text, card)
    q, tier, order, each, models = B.bopt(card)
    af = (card or {}).get("AFMIN", [])
    power = (card or {}).get("POWER", [""])[0] if card and card.get("POWER") else None
    notes = [html.Div(f"⚠ {n}", className="warn") for n in B.notes(text, card)]
    if card is None and cardio.get(text or "", "KCODE") is None:
        notes = [html.Div("No KCODE card: BURN is for criticality problems.", className="muted")]
    preview = (card_preview("\n".join(syntax.wrap("BURN", B.tokens(card))), title="The card")
               if card else None)
    return (mats, steps, B._num(power), None if card is None or "BOPT" not in card else
            B._num(q), tier, order, ["each"] if each else [], models,
            B._num(af[0]) if len(af) > 0 else None, B._num(af[1]) if len(af) > 1 else None,
            " ".join((card or {}).get("OMIT", [])), notes, preview)


def _options(card, trig, power, q, tier, order, each, models, af1, af2, omit):
    if trig == "burn-power":
        return B.set_value(card, "POWER", [] if power in (None, "") else [B._g(power)])
    if trig in ("burn-q", "burn-tier", "burn-order", "burn-each", "burn-models"):
        return B.set_bopt(card, "" if q in (None, "") else B._g(q), tier, order,
                          bool(each), models)
    if trig in ("burn-af1", "burn-af2"):
        if af1 in (None, "") and af2 in (None, ""):
            return B.set_value(card, "AFMIN", [])
        return B.set_value(card, "AFMIN", [B._g(af1 if af1 not in (None, "") else 1e-10),
                                           B._g(af2 if af2 not in (None, "") else 1e-10)])
    if trig == "burn-omit":
        return B.set_value(card, "OMIT", (omit or "").split())
    return card


@callback(Output("card-edit", "data", allow_duplicate=True),
          Input("burn-mats", "data_timestamp"), Input("burn-steps", "data_timestamp"),
          Input("burn-add", "n_clicks"), Input("burn-remove", "n_clicks"),
          *[Input(i, "value") for i in OPTION_IDS],
          State("burn-mats", "data"), State("burn-steps", "data"), State("editor", "value"),
          prevent_initial_call=True)
def write(_m, _s, _add, _rm, power, q, tier, order, each, models, af1, af2, omit,
          mats, steps, text):
    """The one control changed: its keyword(s) rewritten, the rest of the card as it was."""
    trig = ctx.triggered_id
    if len(ctx.triggered) != 1 or trig is None:
        raise PreventUpdate                          # (the controls loaded from the deck)
    card = B.read(text)
    before = B.tokens(card) if card else None
    if trig == "burn-remove":
        if card is None:
            raise PreventUpdate
        return {"text": B.write(text, None), "message": "BURN card removed"}
    if trig == "burn-mats":
        rows = [(int(r["id"]), r["role"] == "burn", str(r.get("matvol") or ""))
                for r in mats or [] if r.get("role") in ("burn", "heat")]
        card = B.set_materials(card, rows)
    elif trig in ("burn-steps", "burn-add"):
        rows = [(B._g(r["days"]) if r.get("days") not in (None, "") else "",
                 B._g(r["pfrac"]) if r.get("pfrac") not in (None, "") else "1")
                for r in steps or []]
        if trig == "burn-add":
            rows.append(rows[-1] if rows else ("30", "1"))
        card = B.set_steps(card, rows)
    else:
        card = _options(card, trig, power, q, tier, order, each, models, af1, af2, omit)
    after = B.tokens(card) if card else None
    if after == before or (not after and before is None):
        raise PreventUpdate
    out = B.write(text, card)
    return {"text": out, "message": "BURN " + " ".join(after) if after else "BURN card removed"}
