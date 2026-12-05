"""Materials tab › Depletion & Activation.

Depletion (BURN): which materials burn (or only count for the power normalisation), the
time steps and their power fractions, the power, the burnup options and OMIT, written to
the BURN card as they change (KCODE problems only). MATMOD, SWAPB and NOSTATS are kept as
the card has them. Read and written by ``materials.burn``.

Activation (ACT): every keyword of the ACT card (delayed particles from fission and from
other reactions, their data, line threshold, delayed-neutron biasing, energy biasing,
cutoffs, sampling), read and written by ``materials.act`` one keyword at a time."""
from __future__ import annotations

from dash import Input, Output, State, callback, ctx, dcc, html
from dash.exceptions import PreventUpdate

from ..deck import cardio, syntax
from ..deck import model as dmodel
from ..materials import act as A
from ..materials import burn as B
from ..ui import drawn, widgets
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
BIAS_COLUMNS = [{"name": "Weight", "id": "w", "editable": True, "type": "numeric"},
                {"name": "Up to (MeV)", "id": "e", "editable": True, "type": "numeric"}]
ACT_IDS = ("act-fission", "act-nonfiss", "act-dn", "act-dg", "act-thresh", "act-dnbias",
           "act-nap", "act-pecut", "act-hlcut", "act-sample")
ACT_KEYS = ("FISSION", "NONFISS", "DN", "DG", "THRESH", "DNBIAS", "NAP", "PECUT", "HLCUT",
            "SAMPLE")
OPTION_IDS = ("burn-power", "burn-q", "burn-tier", "burn-order", "burn-each", "burn-models",
              "burn-af1", "burn-af2", "burn-omit")


def section():
    """The Depletion & Activation section."""
    opt = lambda label, ctl, tip=None: html.Label([html.Span(label, className="field-label"),
                                                   ctl], className="field", title=tip)
    drop = lambda id_, options, value: dcc.Dropdown(
        id=id_, value=value, clearable=False, searchable=False, className="burn-drop",
        options=[{"label": v, "value": k} for k, v in options.items()])
    return widgets.section(
        "Depletion & Activation",
        html.Div("Depletion (BURN)", className="subhead"),
        html.Div("Burnup with CINDER90 between KCODE steps (needs CINDER.dat with the nuclear "
                 "data). Pick the materials, the steps and the power; the BURN card follows.",
                 className="hint"),
        html.Div(id="burn-notes", className="status-line"), drawn.store("burn-drawn"),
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
        act_block(opt, drop),
        id="burn-section")


def act_block(opt, drop):
    """Activation (ACT): delayed particles from what the transport makes radioactive."""
    chips = lambda id_: dcc.Checklist(                                    # noqa: E731
        id=id_, value=[], inline=True, className="chips left",
        options=[{"label": A.NAMES[p], "value": p} for p in A.LETTERS])
    bias = lambda key, what: html.Div([                                   # noqa: E731
        html.Div(f"{what} energy biasing ({key})", className="subhead"),
        table(f"act-{key.lower()}", BIAS_COLUMNS, editable=True, compact=True, fit=True,
              row_deletable=True, page_action="none", style_table={"maxHeight": "200px"}),
        html.Button("Add a bin", id=f"act-{key.lower()}-add", className="wide top-gap"),
    ], className="burn-col")
    return html.Div([
        html.Div("Activation (ACT)", className="subhead top-gap"),
        html.Div("Delayed particles from the radioactive nuclides the transport makes: from "
                 "fission products and from other reactions (activation), sampled from "
                 "delay_library_v5.dat (and cindergl.dat lines for gammas). Delayed gammas "
                 "only in fixed-source problems. MCNP's defaults until a control is set.",
                 className="hint"),
        html.Div(id="act-notes", className="status-line"), drawn.store("act-drawn"),
        html.Div([html.Span("From fission", className="field-label act-lab"),
                  chips("act-fission")], className="row"),
        html.Div([html.Span("From other reactions", className="field-label act-lab"),
                  chips("act-nonfiss")], className="row"),
        html.Div([
            opt("Delayed neutrons (DN)", drop("act-dn", A.DN, "library"),
                "where delayed-neutron data come from"),
            opt("Delayed gammas (DG)", drop("act-dg", A.DG, "none"),
                "how delayed gammas are sampled (none: none made)"),
            opt("Lines kept (THRESH)", num("act-thresh", None, "0.95"),
                "the fraction of the strongest delayed-gamma lines kept"),
            opt("Gamma cutoff (PECUT, MeV)", num("act-pecut", None, "0"),
                "delayed-gamma lines below this energy are dropped"),
            opt("Half-life cutoff (HLCUT, s)", num("act-hlcut", None, "0"),
                "decay chains stop at a daughter living longer (0: no cut)"),
            opt("Delayed n per event (DNBIAS)", num("act-dnbias", None, "analog"),
                "up to this many delayed neutrons per interaction, 1–10 (not in KCODE)"),
            opt("Products stored (NAP)", num("act-nap", None, "10"),
                "activation products whose distributions are kept (NONFISS, lines)"),
            opt("Sampling (SAMPLE)", drop("act-sample", {"default": "default", **A.SAMPLE}, "default"),
                "correlated or uncorrelated"),
        ], className="row wrap top-gap"),
        html.Div([bias("DNEB", "Delayed-neutron"), bias("DGEB", "Delayed-gamma")],
                 className="burn-split top-gap"),
        html.Div("A bin runs from the last one's upper energy (the first from 0); energies "
                 "in it are sampled evenly, the bin by its weight (weights corrected). Use a "
                 "small weight (0.001), never 0.", className="hint"),
        html.Div([html.Button("Remove the ACT card", id="act-remove")],
                 className="row top-gap"),
        html.Div(id="act-card"),
    ], id="act-block")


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
          Output("burn-drawn", "data"),
          Input(VIEW, "data"), State("editor", "value"),
          State("burn-drawn", "data"),
          prevent_initial_call=True)
@drawn.view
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


# ============================================================================ ACT
def _bin_rows(card, key):
    return [{"w": A._num(w), "e": A._num(e)} for w, e in A.bins(card, key)]


@callback(*[Output(i, "value") for i in ACT_IDS], Output("act-dneb", "data"),
          Output("act-dgeb", "data"), Output("act-notes", "children"),
          Output("act-card", "children"),
          Output("act-drawn", "data"),
          Input(VIEW, "data"), State("editor", "value"),
          State("act-drawn", "data"),
          prevent_initial_call=True)
@drawn.view
def act_load(_view, text):
    """The deck's ACT card in the controls (MCNP's defaults when it has none)."""
    card = A.read(text)
    c = card or {}
    one = lambda k: (c.get(k) or [None])[0]                       # noqa: E731
    vals = [A.particles(card, "FISSION"), A.particles(card, "NONFISS"),
            (one("DN") or "library").lower(), (one("DG") or "none").lower(),
            A._num(one("THRESH")), A._num(one("DNBIAS")), A._num(one("NAP")),
            A._num(one("PECUT")), A._num(one("HLCUT")), (one("SAMPLE") or "default").lower()]
    notes = [html.Div(f"⚠ {n}", className="warn") for n in A.notes(text, card)]
    preview = (card_preview("\n".join(syntax.wrap("ACT", A.tokens(card))) or "ACT",
                            title="The card") if card is not None else
               html.Div("No ACT card: no delayed particles but fission's delayed neutrons "
                        "(MCNP's defaults).", className="muted"))
    return (*vals, _bin_rows(card, "DNEB"), _bin_rows(card, "DGEB"), notes, preview)


@callback(Output("card-edit", "data", allow_duplicate=True),
          *[Input(i, "value") for i in ACT_IDS],
          Input("act-dneb", "data_timestamp"), Input("act-dgeb", "data_timestamp"),
          Input("act-dneb-add", "n_clicks"), Input("act-dgeb-add", "n_clicks"),
          Input("act-remove", "n_clicks"),
          State("act-dneb", "data"), State("act-dgeb", "data"), State("editor", "value"),
          prevent_initial_call=True)
def act_write(*args):
    """The one control changed: its keyword rewritten, the rest of the card as it was."""
    vals = dict(zip(ACT_IDS, args[:len(ACT_IDS)]))
    dneb, dgeb, text = args[-3:]
    trig = ctx.triggered_id
    if len(ctx.triggered) != 1 or trig is None:
        raise PreventUpdate                          # (the controls loaded from the deck)
    card = A.read(text)
    before = A.tokens(card) if card is not None else None
    if trig == "act-remove":
        if card is None:
            raise PreventUpdate
        return {"text": A.write(text, None), "message": "ACT card removed"}
    if trig in ("act-fission", "act-nonfiss"):
        key = "FISSION" if trig == "act-fission" else "NONFISS"
        if card is None and sorted(vals[trig] or []) == sorted(A.DEFAULT[key]):
            raise PreventUpdate
        card = A.set_particles(card, key, vals[trig] or [])
    elif trig in ACT_IDS:
        key = ACT_KEYS[ACT_IDS.index(trig)]
        v = vals[trig]
        if isinstance(v, float):
            v = B._g(v)
        if v == "default":
            v = ""
        card = A.set_value(card, key, v)
    else:
        key = "DNEB" if "dneb" in trig else "DGEB"
        rows = [(B._g(r["w"]) if r.get("w") not in (None, "") else "",
                 B._g(r["e"]) if r.get("e") not in (None, "") else "")
                for r in (dneb if key == "DNEB" else dgeb) or []]
        if trig.endswith("-add"):
            last = A._num(rows[-1][1]) if rows else None
            rows.append(("1", B._g(last * 2) if last else ("1" if key == "DNEB" else "2")))
        card = A.set_bins(card, key, rows)
    after = A.tokens(card)
    if after == before:
        raise PreventUpdate
    return {"text": A.write(text, card), "message": "ACT " + " ".join(after)}
