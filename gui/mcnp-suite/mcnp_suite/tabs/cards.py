"""The card blocks and per-cell tables the Source, Physics, Variance Reduction and
Reports tabs share.

Each of those tabs draws its cards from the editor text with the catalogue in
``deck/cardspec.py``: one block per card (an "in deck" switch, the fields, the manual
reference, the card as written), and Physics and Variance Reduction a per-cell table
(importances and the other cell parameters). Every change goes back as text through
``card-edit``, which the app's dispatch writes into the editor, so the editor stays the
one state.

A tab redraws only while it is open and only when the cards it shows changed (a signature
per tab), so typing elsewhere in the deck doesn't redraw it. The tab modules
(``source``, ``physics``, ``variance_reduction``, ``reports``) lay their panels out with
``card_list`` / ``cell_section`` and draw them with ``draw``.
"""
from __future__ import annotations

import json
import re

from dash import ALL, Input, Output, State, callback, ctx, dcc, html
from dash.exceptions import PreventUpdate

from ..ui import help as H
from ..ui import widgets
from ..deck import cardio, cardspec
from ..ui.widgets import section, table

CELL_TABS = ("Physics", "VR")          # the tabs with a per-cell table


# ------------------------------------------------------------------ reading
def _mode(text: str) -> list[str]:
    m = cardio.get(text, "MODE")
    return [t.upper() for t in m] if m else ["N"]


def card_state(text: str, head: str, spec: cardspec.Card) -> dict:
    """{present, values: {field: value}, extra: str} for one card."""
    toks = cardio.get(text, head)
    names = [f.name for f in spec.fields]
    if spec.style == "positional":
        vals, extra = cardio.read_positional(toks, len(names))
        values = {n: v for n, v in zip(names, vals) if n != "J"}
        extra_txt = " ".join(extra)
    elif spec.style == "keyword":
        kw, lead = cardio.read_keywords(toks)
        known = {n.upper() for n in names}
        values = {n: kw.get(n.upper(), "") for n in names if n != "_lead"}
        if "_lead" in names:
            values["_lead"] = lead
        extra_txt = " ".join(f"{k}={v}" for k, v in kw.items() if k not in known)
        if lead and "_lead" not in names:
            extra_txt = (lead + " " + extra_txt).strip()
    else:
        values = {names[0]: " ".join(toks or [])} if names else {}
        extra_txt = ""
    return {"present": toks is not None, "values": values, "extra": extra_txt,
            "lines": card_lines(text, head), "mode": _mode(text)}


def card_lines(text: str, head: str) -> str:
    """The card as the deck has it (its lines, continuation lines included), or ''."""
    c = cardio.data_cards(text).get(cardio.norm_head(head))
    if c is None:
        return ""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    return "\n".join(lines[c.start:c.end + 1])


def build_tokens(text: str, head: str, spec: cardspec.Card, values: dict) -> list[str]:
    """Card entries from field values; whatever the catalogue doesn't know is kept."""
    toks = cardio.get(text, head)
    names = [f.name for f in spec.fields]
    if spec.style == "positional":
        cur, extra = cardio.read_positional(toks, len(names))
        out = [(cur[i] if n == "J" else (values.get(n) or "")) for i, n in enumerate(names)]
        out = ["" if n == "J" and not cur[i] else out[i] for i, n in enumerate(names)]
        return cardio.write_positional(out, extra)
    if spec.style == "keyword":
        kw, lead = cardio.read_keywords(toks)
        fields = {n.upper(): (values.get(n) or "") for n in names if n != "_lead"}
        merged = {k: (fields[k] if k in fields else v) for k, v in kw.items()}   # deck's order
        merged.update({k: v for k, v in fields.items() if k not in merged})
        lead = values.get("_lead", lead) if "_lead" in names else lead
        return cardio.write_keywords(merged, lead or "")
    v = values.get(names[0], "") if names else ""
    return str(v or "").split()


# ---------------------------------------------------------------- rendering
def particle_options(mode, value: str = "") -> list:
    """The particles of the deck's MODE card, as the Physics tab names them ("n ·
    neutron"), and anything else the value holds (a distribution Dn, SF …) kept."""
    names = {sym.upper(): name for _i, name, sym, _m, _c in cardspec.PARTICLES}
    opts = [{"label": f"{m.lower()} · {names.get(m, m)}", "value": m.lower()}
            for m in mode]
    for t in (value or "").split():
        if t.lower() not in [o["value"] for o in opts]:
            opts.append({"label": t + (" · a distribution of particles"
                                       if re.fullmatch(r"(?i)d\d+", t) else ""),
                         "value": t.lower()})
    return opts


def _control(head: str, f: cardspec.F, value: str, mode=("N",)):
    fid = {"type": "card-f", "card": head, "f": f.name}
    ph = f"default {f.default}" if f.default else "default"
    if head == "SDEF" and f.name == "PAR":          # the MODE particles (as on MODE)
        return dcc.Dropdown(id=fid, options=particle_options(mode, value),
                            value=[t.lower() for t in (value or "").split()], multi=True,
                            placeholder=ph, clearable=True, searchable=False,
                            className="card-dd")
    if f.options:
        opts = [{"label": lab, "value": v} for v, lab in f.options]
        if value and value not in [o["value"] for o in opts]:
            opts.append({"label": value, "value": value})
        return dcc.Dropdown(id=fid, options=opts, value=value or None, placeholder=ph,
                            clearable=True, searchable=False, className="card-dd")
    if head == "SDEF" and f.name in cardspec.DIST_VARS:   # a value, or a distribution
        return dcc.Input(id=fid, value=value, placeholder=ph, debounce=True,
                         className="card-in", list="dl-names", autoComplete="off")
    if cardspec.numeric(cardspec.find(head) or cardspec.find(head.split(":")[0]), f):
        return dcc.Input(id=fid, value=value, placeholder=ph, debounce=True,
                         className="card-in", inputMode="decimal", autoComplete="off",
                         pattern=widgets.nums_pattern(1))
    return dcc.Input(id=fid, value=value, placeholder=ph, debounce=True, className="card-in")


def field_tip(spec: cardspec.Card, f) -> str:
    """A card field's tooltip: the manual's entry name, what it is, how to write it and
    MCNP's default (what a blank field means)."""
    lines = [f"{f.name}" + (f" — {f.label}" if f.label and f.label != f.name else "")]
    extra = f.help or H.field_help(spec.key, f.name)
    if extra:
        lines.append(extra)
    if f.options:
        lines.append("Choices: " + "; ".join(lab for _v, lab in f.options[:8])
                     + (" …" if len(f.options) > 8 else ""))
    if f.default:
        lines.append(f"Blank: MCNP's default ({f.default}).")
    return "\n".join(lines)


def card_block(head: str, spec: cardspec.Card, st: dict, force_open: bool = False,
               extra=None, open_in_deck: bool = True):
    """A card's block: its 'in deck' switch, its fields, the manual reference and the card as
    the deck has it (open when the card is in the deck, unless not ``open_in_deck``);
    ``extra`` under them. Once opened or closed by hand, a block stays so when it is
    drawn again (assets/sections.js)."""
    fields = [f for f in spec.fields if f.name != "J"]
    on = st["present"]
    grid = []
    for f in fields:
        tip = field_tip(spec, f)
        grid += [html.Label(f.label or f.name, title=tip),
                 html.Span(_control(head, f, st["values"].get(f.name, ""),
                                    st.get("mode", ("N",))), title=tip,
                           className="tip-wrap")]
    about = H.CARDS.get(spec.key, "")
    about = (f"{head} — {spec.title} ({spec.ref}).\n\n{about}" if about
             else f"{head} — {spec.title} ({spec.ref}).")
    if on:
        about += "\n\n● in the deck."
    return html.Details([
        html.Summary([html.Span("●" if on else "○", className="card-dot" + (" on" if on else "")),
                      html.Span(head, className="mono card-head"),
                      html.Span(spec.title, className="card-title"),
                      html.Span(spec.ref, className="muted card-ref")], title=about),
        html.Div([
            dcc.Checklist(id={"type": "card-on", "card": head},
                          options=[{"label": " in deck", "value": "on"}],
                          value=["on"] if on else [], className="card-on"),
            html.Div(spec.note, className="muted") if spec.note else None,
            html.Div(grid, className="card-grid"),
            html.Div(f"Also on the card (kept as written): {st['extra']}", className="muted mono")
            if st["extra"] else None,
            # the card as it is in the deck (what the fields above write)
            html.Pre(st["lines"], className="card-preview") if st.get("lines") else None,
            extra,
        ], className="card-body"),
    ], open=(on and open_in_deck) or force_open,
        className="card-block" + (" lead" if spec.lead else ""))


# cards a tab edits elsewhere: MODE is the Physics tab's particle table; KSRC is edited in
# the KCODE card's block (with the search for points in the fuel); ACT in Materials ›
# Depletion & Activation
OWN_SECTION = {"Physics": {"MODE", "ACT"}, "Sources": {"KSRC"}}
# more in a card's block: head -> function(deck text) -> component (``source_ksrc``)
EXTRAS: dict = {}


# tabs whose cards start closed even when in the deck (the Sources tab: SDEF's block is
# long, and the sections under it are what the tab is opened for)
CLOSED_TABS = {"Sources"}


def render_cards(text: str, tab: str, lead: bool = False):
    """The tab's cards under their group headings: the lead cards (NPS, CTME: shown at the
    top of the VR tab) or the rest."""
    mode = _mode(text)
    blocks, group = [], None
    for head, spec in cardspec.instances(tab, mode):
        if head in OWN_SECTION.get(tab, ()) or spec.lead != lead:
            continue
        if spec.group != group:
            group = spec.group
            blocks.append(html.H4(group, className="card-group"))
        first_lead = lead and not any(b.__class__.__name__ == "Details" for b in blocks)
        extra = EXTRAS[head](text) if head in EXTRAS else None
        blocks.append(card_block(head, spec, card_state(text, head, spec), first_lead, extra,
                                 open_in_deck=tab not in CLOSED_TABS))
    return blocks


def cell_columns(text: str, tab: str) -> list[str]:
    """The cell table's columns of a tab: its cell parameters, per MODE particle where they
    take one (some only when the deck uses what they serve)."""
    mode = _mode(text)
    cols = []
    for key, per, _label, _d, where, _ref in cardspec.CELL_PARAMS:
        if where != tab:
            continue
        if key == "PWT" and not {"N", "P"} <= set(mode):
            continue
        if key == "DXC1" and not any(k.startswith("DXT") for k in cardio.data_cards(text)):
            continue
        if key == "PD5" and not any(k.startswith("F5") for k in cardio.data_cards(text)):
            continue
        if key in ("COSY", "BFLCL") and not any(k.startswith(("COSYP", "BFLD"))
                                                for k in cardio.data_cards(text)):
            continue
        if per:
            allowed = cardspec.VR_PARTICLES.get(key)
            cols += [f"{key}:{p}" for p in mode if not allowed or p in allowed]
        else:
            cols.append(key)
    return cols


PARTICLE_NAMES = {p[2].upper(): p[1] for p in cardspec.PARTICLES}


def header_hints(cols: list[str]) -> dict:
    """tooltip_header for the cell table: what each parameter is and what to type."""
    out = {"cell": "The cell's number (cell card)."}
    for c in cols:
        key, _, par = c.partition(":")
        hint = cardspec.CELL_HINTS.get(key)
        if hint:
            who = f"For {PARTICLE_NAMES.get(par, par)}s. " if par else ""
            if par:                         # the hint's generic ":p" is this column's particle
                hint = re.sub(r"\b([A-Z]+):p\b", lambda m, par=par: f"{m.group(1)}:{par}", hint)
            out[c] = {"value": who + hint, "type": "text"}
    return out


def cell_rows(text: str, cols: list[str]) -> tuple[list[dict], list[str]]:
    """(a row per cell with its parameters' values, the columns given on data cards)."""
    rows = {c["id"]: {"id": c["id"], "cell": c["id"]} for c in cardio.cells(text)}
    forms = []
    for col in cols:
        vals, form = cardio.cell_values(text, col)
        for cid, v in vals.items():
            if cid in rows:
                rows[cid][col] = v
        if form == "data":
            forms.append(col)
    return list(rows.values()), forms


def _signature(text: str, tab: str) -> str:
    mode = _mode(text)
    heads = [h for h, _ in cardspec.instances(tab, mode)]
    dc = cardio.data_cards(text)
    sig = {"mode": mode, "mode_card": cardio.get(text, "MODE"),
           "cards": {h: dc[cardio.norm_head(h)].tokens if cardio.norm_head(h) in dc else None
                     for h in heads}}
    if tab in ("VR", "Physics"):
        cols = cell_columns(text, tab)
        sig["cells"] = cell_rows(text, cols)[0]
        sig["cols"] = cols
    return json.dumps(sig, sort_keys=True, default=str)


# ------------------------------------------------------------------- layout
def card_list(tab: str, lead: bool = False):
    """Where a tab's card blocks go (``lead``: the run-length cards the Variance Reduction
    tab shows first)."""
    if lead:
        return html.Div(id=f"cards-lead-{tab}", className="card-list lead-list")
    return html.Div(id=f"cards-{tab}", className="card-list")


def cell_section(tab: str, title: str):
    """The per-cell table of a tab (``CELL_TABS``): a column per cell parameter."""
    return section(
        title,
        html.Div(id=f"cells-note-{tab}", className="muted status-line"),
        table(f"cells-{tab}", [], editable=True, page_action="none", in_view=True,
              tooltip_header={},
              tooltip_delay=250, tooltip_duration=None))


def signature_store(tab: str):
    """What the tab last drew (``draw`` compares)."""
    return dcc.Store(id=f"sig-{tab}")


# ------------------------------------------------------------------ drawing
def outputs(tab: str) -> list:
    """What ``draw`` returns, as callback outputs."""
    out = [Output(f"cards-{tab}", "children"), Output(f"sig-{tab}", "data")]
    if tab in CELL_TABS:
        out += [Output(f"cells-{tab}", "data"), Output(f"cells-{tab}", "columns"),
                Output(f"cells-note-{tab}", "children"), Output(f"cells-{tab}", "tooltip_header")]
    return out


def draw(text, active, sig, tab: str, force: bool = False) -> list:
    """The tab's card blocks and signature (and its cell table: rows, columns, note,
    header hints), when the tab is open and what it shows changed (or ``force``)."""
    if active != tab or text is None:
        raise PreventUpdate
    new_sig = _signature(text, tab)
    if new_sig == sig and not force:
        raise PreventUpdate
    out = [render_cards(text, tab), new_sig]
    if tab in CELL_TABS:
        cols = cell_columns(text, tab)
        rows, forms = cell_rows(text, cols)
        columns = ([{"name": "Cell", "id": "cell", "editable": False}]
                   + [{"name": c, "id": c} for c in cols])
        note = ("Edits go on the cell cards" + (f"; {', '.join(forms)} are edited on their "
                                                "data cards" if forms else "")
                + ". Blank = MCNP's default. Hover over a column's name for what it is "
                  "and what to type.")
        out += [rows, columns, note, header_hints(cols)]
    return out


# ------------------------------------------------------------------ editing
@callback(Output("card-edit", "data"),
          Input({"type": "card-f", "card": ALL, "f": ALL}, "value"),
          Input({"type": "card-on", "card": ALL}, "value"),
          Input("cells-VR", "data_timestamp"), Input("cells-Physics", "data_timestamp"),
          State("editor", "value"),
          State("cells-VR", "data"), State("cells-VR", "data_previous"),
          State("cells-Physics", "data"), State("cells-Physics", "data_previous"),
          prevent_initial_call=True)
def card_edit(_fields, _ons, _t1, _t2, text, vr, vr_prev, ph, ph_prev):
    """A card's field or switch, or a cell table's value, changed: the deck with it."""
    if len(ctx.triggered) != 1 or text is None:
        raise PreventUpdate                      # components (re)created, not a user edit
    try:
        new, msg = _apply(ctx.triggered_id, text, vr, vr_prev, ph, ph_prev)
    except ValueError as err:
        return {"text": text, "message": f"✕ {err}"}
    if new == text:
        raise PreventUpdate
    return {"text": new, "message": msg}


def _field_values(head: str) -> dict:
    vals = {}
    for group in ctx.inputs_list[:1]:
        for item in group:
            if item["id"].get("card") == head:
                v = item.get("value")             # (a multi dropdown: PAR's particles)
                vals[item["id"]["f"]] = " ".join(v) if isinstance(v, list) else v
    return vals


def _deck_dists_only(text: str, vals: dict) -> None:
    """SDEF fields may name only distributions the deck has (Dn, or Fvar=Dn for one that
    depends on another variable): a library one is added in Distributions first."""
    from ..source import sdef
    try:
        have = set(sdef.read(text).dists)
    except Exception:                                  # noqa: BLE001 - mid-edit: let it be
        return
    for k, v in vals.items():
        if k not in cardspec.DIST_VARS or not str(v or "").strip():
            continue
        for n in re.findall(r"(?i)(?:^|=|\s)D(\d+)\b", str(v)):
            if int(n) not in have:
                raise ValueError(f"SDEF {k}: D{n} isn't in the deck — add it in "
                                 f"Distributions (Write to the deck, or Add to the deck) "
                                 f"first; the deck is unchanged")


# cell parameters that are one number per cell (EXT, FCL … with letters are let through)
NUMERIC_CELL = {"IMP", "PWT", "VOL", "TMP", "ELPT", "NONU", "UNC", "DXC", "PD", "WWN",
                "COSY", "BFLCL"}


def _apply(trig, text, vr, vr_prev, ph, ph_prev):
    if isinstance(trig, dict) and trig.get("type") == "card-f":
        head = trig["card"]
        spec = cardspec.find(head)
        vals = _field_values(head)
        f = next((x for x in spec.fields if x.name == trig.get("f")), None)
        v = vals.get(trig.get("f"))
        if f is not None and str(v or "").strip() and cardspec.numeric(spec, f) and not (
                widgets.is_number(v) or (head == "SDEF" and f.name in cardspec.DIST_VARS)):
            raise ValueError(f"{head} {f.name}: “{v}” isn't a number (e.g. 1000, 2.5, 1e6); "
                             f"the deck is unchanged")
        note = ""
        if head == "SDEF":                         # only distributions in the deck
            _deck_dists_only(text, vals)
        toks = build_tokens(text, head, spec, vals)
        return (cardio.put(text, head, toks, after=list(spec.after) or None),
                f"{head} updated" + note)
    if isinstance(trig, dict) and trig.get("type") == "card-on":
        head = trig["card"]
        spec = cardspec.find(head)
        on = bool(ctx.triggered[0]["value"])
        if on:
            if cardio.get(text, head) is not None:
                return text, ""
            return cardio.put(text, head, build_tokens(text, head, spec, {})), f"{head} added"
        return cardio.put(text, head, None), f"{head} removed"
    if trig in ("cells-VR", "cells-Physics"):
        data, prev = (vr, vr_prev) if trig == "cells-VR" else (ph, ph_prev)
        before = {r["id"]: r for r in prev or []}
        for r in data or []:
            for k, v in r.items():
                if k in ("id", "cell"):
                    continue
                if str(v or "") != str(before.get(r["id"], {}).get(k) or ""):
                    base = re.split(r"[:\d]", k.upper(), 1)[0]
                    if base in NUMERIC_CELL and str(v or "").strip() and not \
                            widgets.is_number(v):
                        raise ValueError(f"cell {r['id']}: {k} takes a number, not “{v}”; "
                                         f"the deck is unchanged")
                    return (cardio.set_cell_values(text, k, {int(r["id"]): str(v or "").strip()}),
                            f"cell {r['id']}: {k} = {v or 'default'}")
        return text, ""
    raise PreventUpdate
