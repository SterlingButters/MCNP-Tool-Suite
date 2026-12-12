"""What applies to each tally, as tables: on the Tallies tab under the tallies themselves
(one section per kind, so everything that applies to every tally is in view at once), and
the Reports tab's print order / fluctuation bins.

    Binning      E, T, C bins                Multipliers  FM, EM, TM, CM
    Attenuators  attenuator                  Special      special-treatment configuration
    Other cards  FS, SD, SF, CF (typed)      Responses    response (DE / DF)
    Reports      FQ, TF (typed)

A cell is picked (the library items that fit the tally, ⚠ / ✕ marked by the checker:
``tallyrows``) or typed (checked by ``details.check``: an error is refused, a warning
written and said). Or tick tallies, pick an item (a typed card: its entries) and Apply: the
ticked tallies get it. The items themselves are defined in Modifiers / Responses.

Edits reach the deck through the app's one writer (``EDIT_INPUTS`` / ``edit``); a refused
edit redraws the tables (``ta-refresh``). A redraw sends only what changed (``ui.drawn``),
and the picked sections' rows are kept by the model as they read it (``tallyrows.memo``):
most edits elsewhere in the deck cost nothing here. Ids per section ``s``: ``ta-s`` (the
table), ``ta-s-item``, ``ta-s-text`` (typed sections), ``ta-s-apply``, ``ta-s-all``,
``ta-s-none``.
"""
from __future__ import annotations

from dash import Input, Output, State, callback, ctx, dcc, html, no_update

from .. import deck, library
from ..tallies import details, tallycheck, tallyrows
from ..tallies import edit as tally_edit
from ..ui import drawn
from ..ui import help as H
from ..ui.widgets import MISSING, WARN, section, table
from .parameterization import deck_model

# section -> (title, [(column id, header, width)])
SECTIONS = {
    "binning": ("Binning", [("energy", "Energy bins (E)", "30%"),
                            ("time", "Time bins (T)", "24%"),
                            ("cosine", "Cosine bins (C)", "24%")]),
    "multiplier": ("Multipliers", [("multiplier", "FM (reactions)", "28%"), ("em", "EM", "16%"),
                                   ("tm", "TM", "12%"), ("cm", "CM", "12%")]),
    "attenuator": ("Attenuators", [("attenuator", "Attenuator (FM)", "56%")]),
    "special": ("Special treatments", [("special", "Special treatments (FT)", "84%")]),
    "other": ("Other cards", [("FS", "Segments (FS)", "22%"), ("SD", "Segment divisors (SD)", "22%"),
                              ("SF", "Surface flags (SF)", "17%"),
                              ("CF", "Cell flags (CF)", "17%")]),
    "response": ("Responses", [("response", "Response (DE / DF)", "56%")]),
    "reports": ("Per tally: print order and fluctuation chart",
                [("FQ", "Print order (FQ)", "34%"), ("TF", "Fluctuation bin (TF)", "34%")]),
}
ON_TALLIES = ("binning", "multiplier", "attenuator", "special", "other", "response")
TEXT = set(details.NAMES)                           # typed columns (FS SD SF CF FQ TF)
TYPED = {s for s, (_t, cols) in SECTIONS.items() if all(c in TEXT for c, _n, _w in cols)}
WITH_UNITS = {"multiplier", "attenuator", "response"}  # the tally's units shown too
HINTS = {
    "binning": "Pick a binning per tally (defined in Modifiers). FMESH tallies take E and T "
               "bins (EMESH / TMESH).",
    "multiplier": "FM: a reaction multiplier (its material: the tally's cell, or pick one "
                  "@ M). EM / TM / CM: a value per bin — the tally must have that binning.",
    "attenuator": "Layers on the tally's FM card (kept with its multiplier).",
    "special": "One configuration per tally: its FT card (and FU, for treatments that bin "
               "by something). An FMESH takes collision counts only.",
    "other": "Typed per tally, checked against it: FS signed surfaces (T total, C "
             "cumulative); SD one divisor per cell / surface bin × segment; SF surfaces; "
             "CF cells.",
    "response": "Pick a response per tally (DE / DF, defined in Responses).",
    "reports": "Typed per tally. FQ: the order of the bin letters F D U S M C E T in the "
               "printed tables (the last two are each table's rows and columns, e.g. F E). "
               "TF: which bin of f d u s m c e t the fluctuation chart and the statistical "
               "checks follow (J: the default).",
}


def tid(sec: str) -> str:
    return f"ta-{sec}"


def columns(sec: str) -> list:
    cols = [{"name": "Tally", "id": "tally"}]
    for cid, name, _w in SECTIONS[sec][1]:
        c = {"name": name, "id": cid, "editable": True}
        if cid not in TEXT:
            c["presentation"] = "dropdown"
        cols.append(c)
    if sec in WITH_UNITS:
        cols.append({"name": "Units", "id": "units"})
    return cols


def widths(sec: str) -> list:
    out = [{"if": {"column_id": "tally"}, "width": "84px", "minWidth": "84px"}]
    for cid, _n, w in SECTIONS[sec][1]:
        out.append({"if": {"column_id": cid}, "width": w, "minWidth": "70px"})
    return out + [{"if": {"column_id": "units"}, "fontWeight": 500}]


# ============================================================================ layout
def layout(sec: str):
    """A section: the tally table of one kind, and its bar (tick tallies, pick, Apply)."""
    t = tid(sec)
    typed = sec in TYPED
    bar = [html.Button("Select all shown", id=f"{t}-all"),
           html.Button("Clear", id=f"{t}-none"),
           dcc.Dropdown(id=f"{t}-item", clearable=True, maxHeight=360, optionHeight=34,
                        style={"flex": "0 0 190px"} if typed else
                        {"flex": "1 1 240px", "minWidth": 0},
                        placeholder="card" if typed else "an item, or a removal",
                        options=([{"label": n, "value": c} for c, n, _w in SECTIONS[sec][1]]
                                 if typed else [])),
           dcc.Input(id=f"{t}-text", className="mono", debounce=False,
                     style={"flex": "1 1 200px", "minWidth": 0},
                     placeholder="entries (blank: remove)") if typed else None,
           html.Button("Apply to the ticked tallies", id=f"{t}-apply", className="primary",
                       disabled=True)]
    body = html.Div([
        html.Div(HINTS[sec], className="hint top"),
        table(t, columns(sec), editable=True, dropdown_data=[], tooltip_data=[],
              tooltip_delay=300, tooltip_duration=None, row_selectable="multi",
              selected_rows=[], selected_row_ids=[], filter_action="native",
              sort_action="native", page_action="none", filter_options={"case": "insensitive"},
              style_table={"maxHeight": "420px", "overflowY": "auto"},
              style_cell_conditional=widths(sec),
              style_data_conditional=[
                  {"if": {"filter_query": '{units} contains "✕"', "column_id": "units"},
                   "color": MISSING},
                  {"if": {"filter_query": '{units} contains "⚠"', "column_id": "units"},
                   "color": WARN},
                  {"if": {"filter_query": '{in_deck} = "no"'}, "color": "var(--muted)",
                   "fontStyle": "italic"}]),
        html.Div([x for x in bar if x is not None], className="row top-gap ta-bar"),
    ])
    if sec == "reports":                      # (the Tallies tab's is in ``on_tallies``)
        body.children.append(drawn.store("ta-reports-drawn"))
    return section(SECTIONS[sec][0], body, info=H.SECTIONS.get(f"{t}-section"),
                   id=f"{t}-section")


def on_tallies():
    """The Tallies tab's sections (and the stores that redraw them)."""
    return [layout(s) for s in ON_TALLIES] + [dcc.Store(id="ta-refresh", data=0),
                                               drawn.store("ta-drawn")]


# ============================================================================ rows
def _context(text, preview, xs_key):
    from .tallies import _mt_checker, _with_tr
    model = _with_tr(deck_model(text, preview), text)
    return model, _mt_checker(model, xs_key)


def rows_for(sec: str, text: str, model: dict, check) -> tuple:
    """(data, dropdown_data, tooltip_data) of a section's table."""
    cols = [c for c, _n, _w in SECTIONS[sec][1]]
    drop_cols = [c for c in cols if c not in TEXT]
    typed = [c for c in cols if c in TEXT]
    rows, tips = [], []
    for t in model["tallies"]:
        r = {"id": t["key"], "tally": t["tally"], "in_deck": "yes" if t["in_deck"] else "no"}
        tip = {"tally": {"value": f"{t['kind']} on {t['on']}" + (
            "" if t["in_deck"] else " · kept out of the deck"), "type": "text"}}
        if drop_cols:
            vals = tallyrows.cell_values(t)
            r.update({c: vals[c] for c in drop_cols})
        if typed:
            have = details.read(text or "", t["id"]) if t["in_deck"] and t.get("id") else {}
            for c in typed:
                r[c] = "n/a (FMESH)" if t.get("mesh") else have.get(c, "")
                if r[c] and not t.get("mesh"):
                    lvl, msg = details.check(text or "", t["id"], c, r[c])
                    if msg:
                        tip[c] = {"value": ("✕ " if lvl == "err" else "⚠ " if lvl == "warn"
                                            else "") + msg, "type": "text"}
        if sec in WITH_UNITS:
            res = tallycheck.evaluate(t, model, check)
            r["units"] = {"error": "✕ ", "warn": "⚠ "}.get(res["level"], "") + res["units"]
            tip["units"] = {"value": res["derivation"].replace("*", "\\*") + (
                "\n\n" + "\n".join(f"- {m}" for _l, m in res["issues"]) if res["issues"]
                else ""), "type": "markdown"}
        rows.append(r)
        tips.append(tip)
    drops = (tallyrows.dropdowns(model["tallies"], model, check, drop_cols) if drop_cols
             else [{} for _ in rows])
    return rows, drops, tips


def _ticks(rows, ids) -> tuple:
    """(selected_rows, selected_row_ids) of the tallies ``ids`` still in ``rows`` (Dash
    doesn't derive the ids from rows a callback ticks: both are set)."""
    keep = set(ids or [])
    pos = [i for i, r in enumerate(rows) if r["id"] in keep]
    return pos, [rows[i]["id"] for i in pos]


def item_options(sec: str, model: dict, keys) -> list:
    """What the ticked tallies (none: any tally) could take in this section, by column."""
    tallies = [t for t in model["tallies"] if t["key"] in set(keys or [])] or model["tallies"]
    cols = SECTIONS[sec][1]
    out = []
    for cid, name, _w in cols:
        for o in tallyrows.batch_choices(cid, tallies, model):
            out.append({"label": f"{name.split(' (')[0]}: {o['label']}" if len(cols) > 1
                        else o["label"], "value": o["value"]})
    return out


# ============================================================================ callbacks
def _draw_outputs(secs) -> list:
    """Each section's table, its ticks, and (picked sections) what can be applied; then the
    view's digests (``drawn``)."""
    out = []
    for s in secs:
        t = tid(s)
        out += [Output(t, p) for p in ("data", "dropdown_data", "tooltip_data",
                                       "selected_rows", "selected_row_ids")]
        if s not in TYPED:
            out += [Output(f"{t}-item", "options"), Output(f"{t}-item", "value")]
    return out


def _draw(secs, text, preview, xs_key, selected, items, last, force) -> list:
    """The sections from one reading of the deck (ticks kept by tally), sending only what
    changed (most edits change none of it: nothing re-renders, nothing chained fires)."""
    model, check = _context(text, preview, xs_key)
    mkey = tallyrows.model_key(model)
    out = []
    for s, ids, current in zip(secs, selected, items):
        if s in TYPED:                      # (typed cards are read from the text: quick)
            rows, drops, tips = rows_for(s, text, model, check)
        else:
            rows, drops, tips = tallyrows.memo(
                (s, mkey, drawn.digest(xs_key), library.generation()),
                lambda s=s: rows_for(s, text, model, check))
        pos, keep = _ticks(rows, ids)
        out += [rows, drops, tips, pos, keep]
        if s not in TYPED:
            opts = item_options(s, model, keep)
            out += [opts, current if current in {o["value"] for o in opts} else None]
    return drawn.changed(out, last, force)


@callback(*_draw_outputs(ON_TALLIES), Output("ta-drawn", "data"),
          Input("view-Tallies", "data"), Input("mod-lib", "data"), Input("xsdir-key", "data"),
          Input("ta-refresh", "data"), State("editor", "value"), State("study-preview", "value"),
          State("panel-tabs", "data"),
          *[State(tid(s), "selected_row_ids") for s in ON_TALLIES],
          *[State(f"{tid(s)}-item", "value") for s in ON_TALLIES],
          State("ta-drawn", "data"), prevent_initial_call=True)
def draw_tallies(_view, _lib, xs_key, _refresh, text, preview, active, *rest):
    """The Tallies tab's tables (a library changed while it is closed: when it opens)."""
    if drawn.closed("Tallies", active, "view-Tallies"):
        return (no_update,) * (len(_draw_outputs(ON_TALLIES)) + 1)
    n = len(ON_TALLIES)
    return _draw(ON_TALLIES, text, preview, xs_key, rest[:n], rest[n:2 * n], rest[-1],
                 ctx.triggered_id == "ta-refresh")


@callback(*_draw_outputs(("reports",)), Output("ta-reports-drawn", "data"),
          Input("view-Reports", "data"), Input("ta-refresh", "data"),
          State("editor", "value"), State("study-preview", "value"),
          State(tid("reports"), "selected_row_ids"), State("ta-reports-drawn", "data"),
          prevent_initial_call=True)
def draw_reports(_view, _refresh, text, preview, selected, last):
    return _draw(("reports",), text, preview, None, (selected,), (None,), last,
                 ctx.triggered_id == "ta-refresh")


def _apply_label(n: int) -> str:
    return f"Apply to the {n} ticked tall{'y' if n == 1 else 'ies'}" if n else \
        "Apply to the ticked tallies"


def _register_controls(secs):
    """One callback for a page's bars: a tick or a pick updates its section's Apply button
    and (picked sections) what the ticked tallies could take."""
    outs = []
    for s in secs:
        t = tid(s)
        outs += [Output(f"{t}-apply", "disabled"), Output(f"{t}-apply", "children")]
        if s not in TYPED:
            outs += [Output(f"{t}-item", "options", allow_duplicate=True),
                     Output(f"{t}-item", "value", allow_duplicate=True)]

    @callback(*outs, *[Input(tid(s), "selected_row_ids") for s in secs],
              *[Input(f"{tid(s)}-item", "value") for s in secs],
              State("editor", "value"), State("study-preview", "value"),
              prevent_initial_call=True)
    def controls(*args):
        n = len(secs)
        fired = set(ctx.triggered_prop_ids.values())
        text, preview = args[2 * n:]
        model, out = None, []
        for s, ids, item in zip(secs, args[:n], args[n:2 * n]):
            t = tid(s)
            if t not in fired and f"{t}-item" not in fired:
                out += [no_update] * (2 if s in TYPED else 4)
                continue
            extra = []
            if s not in TYPED:
                extra = [no_update, no_update]
                if t in fired:                        # new ticks: what they could take
                    model = model or deck_model(text, preview) or {"tallies": [],
                                                                   "materials": []}
                    opts = item_options(s, model, ids)
                    keep = item if item in {o["value"] for o in opts} else None
                    extra = [opts, no_update if keep == item else keep]
                    item = keep
            k = len(ids or [])
            out += [not (k and item), _apply_label(k)] + extra
        return out


def _register_select(sec: str):
    t = tid(sec)

    @callback(Output(t, "selected_rows", allow_duplicate=True),
              Output(t, "selected_row_ids", allow_duplicate=True),
              Input(f"{t}-all", "n_clicks"), Input(f"{t}-none", "n_clicks"),
              State(t, "data"), State(t, "derived_virtual_data"), prevent_initial_call=True)
    def select(_a, _n, rows, shown):
        """Tick every tally the table's filters show, or none."""
        if ctx.triggered_id == f"{t}-none":
            return [], []
        return _ticks(rows or [], [r["id"] for r in shown or []])


for _s in SECTIONS:
    _register_select(_s)
_register_controls(ON_TALLIES)
_register_controls(("reports",))


# ============================================================================ edits
# (dispatch, the app's single writer, listens to these and calls ``edit``)
EDIT_INPUTS = ({f"ta_{s}_pick": Input(tid(s), "data_timestamp") for s in SECTIONS}
               | {f"ta_{s}_apply": Input(f"{tid(s)}-apply", "n_clicks") for s in SECTIONS})
EDIT_STATE = ({f"ta_{s}_rows": State(tid(s), "data") for s in SECTIONS}
              | {f"ta_{s}_prev": State(tid(s), "data_previous") for s in SECTIONS}
              | {f"ta_{s}_ids": State(tid(s), "selected_row_ids") for s in SECTIONS}
              | {f"ta_{s}_item": State(f"{tid(s)}-item", "value") for s in SECTIONS}
              | {f"ta_{s}_text": State(f"{tid(s)}-text", "value") for s in TYPED}
              | {"ta_refresh": State("ta-refresh", "data")})
TABLES = {tid(s): ("Reports" if s == "reports" else "Tallies") for s in SECTIONS}


def edit(trig, prop, text, v):
    """The deck after a pick, an entry or an Apply in one of these tables (None: not
    theirs). When nothing is written the tables are drawn again (a refused pick snaps
    back)."""
    if not isinstance(trig, str) or not trig.startswith("ta-"):
        return None
    sec = trig[3:].removesuffix("-apply")
    if sec not in SECTIONS:
        return None
    snap = {"refresh_ta": (v["ta_refresh"] or 0) + 1}
    try:
        if trig.endswith("-apply"):
            out = _apply(text, sec, v[f"ta_{sec}_ids"], v[f"ta_{sec}_item"],
                         v.get(f"ta_{sec}_text"))
        else:
            out = _cell_edit(text, sec, v[f"ta_{sec}_rows"], v[f"ta_{sec}_prev"])
    except ValueError as err:
        return snap | {"message": str(err)}
    return out if "text" in out else snap | out


def _apply(text, sec, keys, item, entries):
    """The picked item (typed sections: the card with its entries) on the ticked tallies."""
    if not keys or not item:
        return {}
    model = deck.parse(text)
    if sec not in TYPED:
        new, msg = tally_edit.apply_batch(text, model, list(keys), item)
        return {"text": new, "message": msg}
    tallies = {t["key"]: t for t in model["tallies"]}
    done, skipped = [], []
    for k in keys:
        t = tallies.get(k)
        if t is None:
            continue
        try:
            out = _typed(text, t, item, (entries or "").strip())
        except ValueError as err:
            skipped.append(f"{t['tally']} ({str(err).split(': ', 1)[-1]})")
            continue
        if "text" in out:
            text = out["text"]
            done.append(t["tally"])
            model = deck.parse(text)                 # (the next tally reads the new deck)
            tallies = {x["key"]: x for x in model["tallies"]}
    what = f"{item} {entries.strip()}" if (entries or "").strip() else f"no {item}"
    msg = f"{what} → {len(done)} tall{'y' if len(done) == 1 else 'ies'}" if done else \
        "nothing changed"
    if skipped:
        msg += f" · skipped {len(skipped)}: " + "; ".join(skipped[:4]) + (
            " …" if len(skipped) > 4 else "")
    return {"text": text, "message": msg} if done else {"message": msg}


def _cell_edit(text, sec, rows, prev):
    cols = [c for c, _n, _w in SECTIONS[sec][1]]
    row, col, value = tallyrows.changed_cell(rows, prev, cols)
    if col is None:
        return {}
    model = deck.parse(text)
    tally = next((t for t in model["tallies"] if t["key"] == row), None)
    if tally is None:
        return {}
    if col in TEXT:
        return _typed(text, tally, col, (value or "").strip())
    action, material = tallyrows.action_for(tally, col, value, model)
    if action is None:
        return {}
    new, msg = tally_edit.apply_action(text, model, [row], action, material)
    return {"text": new, "message": msg}


def _typed(text, tally, card, value):
    """A typed card (FS SD SF CF FQ TF) on one tally, checked first."""
    if tally.get("mesh"):
        raise ValueError(f"{card} is for F tallies")
    n = tally["id"]
    if value.startswith("n/a"):
        return {}
    out = not tally["in_deck"]
    if out:
        text = deck.unstash_tallies(text, [n])
    lvl, msg = details.check(text, n, card, value) if value else ("", "")
    if lvl == "err":
        raise ValueError(f"{tally['tally']} {card}: {msg}")
    new = details.write(text, n, card, value)
    if out:
        new = deck.stash_tallies(new, [n])
    said = f"{card}{n} {value}" if value else f"removed {card}{n}"
    return {"text": new, "message": said + (f" · ⚠ {msg}" if lvl == "warn" else
                                            f" · {msg}" if msg else "")}

