"""Tally tables (the Tallies tab's tallies and per-tally tables, and Reports'): what each
row shows in its dropdown columns, what each dropdown offers, and which deck
action a pick means. No Dash here, so it is tested on its own.

A dropdown cell's value is what the deck says (a binning / multiplier / response name, or
"5 bins", "E0 · 5", raw FM entries for definitions that aren't in the library); its
options are that value, "—" (remove) and the matching definitions from the Modifiers tab.
Picking an option is the one way to assign or remove a definition; app.dispatch turns
the pick into a ``tallycheck`` action and refuses anything the checker calls an error.
"""
from __future__ import annotations

from collections import OrderedDict

from .. import library
from . import tallycheck

NONE = "—"
STAR = "×E"

# column id -> (card letter / action name, library kind)
COLUMNS = {
    "energy": ("E", "binning"),
    "time": ("T", "binning"),
    "cosine": ("C", "binning"),
    "multiplier": ("FM", "multiplier"),
    "em": ("EM", "binmult"),             # a multiplier per bin (EM / TM / CM)
    "tm": ("TM", "binmult"),
    "cm": ("CM", "binmult"),
    "attenuator": ("ATT", "attenuator"),
    "response": ("DE", "response"),
    "special": ("FT", "special"),        # special treatments (collision bins among them)
    "star": ("star", None),
    "tr": ("TR", None),                  # an FMESH's TR= (F tallies take none)
}
MARK_BUDGET = 4000        # max checker runs per render for the ⚠ / ✕ option marks


def cell_values(t: dict) -> dict:
    """The dropdown columns' values for one tally (a deck.parse() row)."""
    out = {c: (t.get(c) or NONE) for c in ("energy", "time", "cosine", "multiplier", "em",
                                           "tm", "cm", "attenuator", "response", "special")}
    out["star"] = STAR if t.get("prefix") == "*" else NONE
    out["tr"] = f"TR{t['tr']}" if t.get("tr") else NONE
    return out


def _inherited(t: dict, col: str) -> bool:
    letter = COLUMNS[col][0]
    return bool((t.get("slots", {}).get(letter) or {}).get("inherited"))


def choices(t: dict, col: str, model: dict) -> list[tuple[str, str | None, str]]:
    """[(value, action, label)] for one cell; action None = leave as it is."""
    letter, kind = COLUMNS[col]
    current = cell_values(t)[col]
    out: list[tuple[str, str | None, str]] = []
    if col == "star":
        return [(NONE, "remove:star", "—"),
                (STAR, "star:on", "×E  (*F: every score × energy)")]
    if col == "tr":
        if not t.get("mesh"):
            return [(NONE, None, "n/a  (F tallies take no TR; FMESH does)")]
        trs = [(f"TR{n}", f"tr:{n}", f"TR{n}") for n in model.get("trs", [])]
        return ([(current, None, current), (NONE, "remove:TR", "—  (remove)")]
                if current != NONE else [(NONE, None, "—")]) + \
            [x for x in trs if x[0] != current]
    if col == "cosine" and t.get("mesh"):
        return [(NONE, None, "n/a  (FMESH has no cosine bins)")]
    if col == "attenuator" and t.get("mesh"):
        return [(NONE, None, "n/a  (attenuators are for F tallies)")]
    if kind == "binmult" and t.get("mesh"):
        return [(NONE, None, f"n/a  (FMESH takes no {letter})")]
    if current != NONE:
        out.append((current, None, current))
    if not _inherited(t, col) and current != NONE:
        out.append((NONE, f"remove:{letter}", "—  (remove)"))
    elif current == NONE:
        out.append((NONE, None, "—"))
    if kind == "binning":
        for name, b in library.binnings().items():
            if b["axis"] == col and name != current:
                out.append((name, f"binning:{name}", name))
    elif kind == "multiplier":
        mats = [m["id"] for m in model.get("materials", [])]
        for name, item in library.fm_multipliers().items():
            # a reaction rate is of one particle's cross sections: only on its tallies
            if item.get("reactions") and not for_particles(t, item.get("particle")):
                continue
            if name != current:
                out.append((name, f"multiplier:{name}", name))
            if item.get("reactions"):                       # material-dependent: any M too
                out += [(f"{name} @ M{m}", f"multiplier:{name}@{m}", f"{name} @ M{m}")
                        for m in mats]
    elif kind == "attenuator":
        # exp(−Σ σt px) uses the tally particle's total cross sections: neutrons, photons
        if any(for_particles(t, p) for p in ATTENUATED):
            for name in library.attenuators():
                if name != current:
                    out.append((name, f"attenuator:{name}", name))
        elif current == NONE:
            out[:] = [(NONE, None, "n/a  (neutron and photon tallies only)")]
    elif kind == "response":
        for name, r in library.responses().items():
            if name != current and for_particles(t, r.get("particle")):
                out.append((name, f"response:{name}", name))
    elif kind == "binmult":
        for name, item in library.bin_multipliers(letter).items():
            if name != current:
                out.append((name, f"binmult:{name}", name))
    elif kind == "special":
        from . import special
        for name, c in library.specials().items():
            if name == current:
                continue
            if t.get("mesh"):                         # an FMESH counts one range (INC)
                try:
                    special.for_fmesh(c)
                except ValueError:
                    continue
            out.append((name, f"special:{name}", name))
    return out


ATTENUATED = ("n", "p")


def for_particles(t: dict, particle) -> bool:
    """Whether a definition for ``particle`` (None / "": any) fits the tally's particles
    (a tally with none listed takes anything)."""
    parts = {p.lower() for p in (t.get("particles") or [])}
    return not particle or not parts or str(particle).lower() in parts


def split_action(action: str) -> tuple[str, str]:
    """'multiplier:name@3' -> ('multiplier:name', '3'); others -> (action, 'cell')."""
    if action.startswith("multiplier:"):
        head, _, m = action.rpartition("@")
        if head and m.isdigit():
            return head, m
    return action, "cell"


def action_for(t: dict, col: str, value: str, model: dict) -> tuple[str | None, str]:
    """(action, material) a pick means; action None = nothing to write."""
    for v, action, _label in choices(t, col, model):
        if v == value:
            return split_action(action) if action else (None, "cell")
    return None, "cell"


def _level(t: dict, action: str, model: dict, check) -> str:
    act, material = split_action(action)
    hyp, err = tallycheck.with_action(t, act, model, material)
    if err:
        return "error"
    return tallycheck.evaluate(hyp, model, check)["level"]


def dropdowns(tallies: list[dict], model: dict, check=None, columns=None) -> list[dict]:
    """DataTable dropdown_data: per row, per column (``columns``: those of one table),
    options marked ⚠ / ✕ by the checker (the marks are skipped once a deck would need more
    than MARK_BUDGET checks)."""
    cols = [c for c in (columns or COLUMNS) if c in COLUMNS]
    rows = [{col: choices(t, col, model) for col in cols} for t in tallies]
    runs = sum(1 for r in rows for opts in r.values() for _v, a, _l in opts
               if a and not a.startswith("remove:"))
    mark = runs <= MARK_BUDGET
    out = []
    for t, r in zip(tallies, rows):
        cells = {}
        for col, opts in r.items():
            options = []
            for value, action, label in opts:
                if mark and action and not action.startswith(("remove:", "tr:")):
                    label += {"error": "  ✕", "warn": "  ⚠"}.get(_level(t, action, model, check), "")
                options.append({"label": label, "value": value})
            cells[col] = {"options": options, "clearable": False}
        out.append(cells)
    return out


_MEMO: OrderedDict = OrderedDict()


def model_key(model: dict) -> str:
    """The deck model as the tally tables read it: where each tally's card is written is
    left out (a line added above it changes nothing they show)."""
    from ..ui.drawn import digest
    return digest({**model, "tallies": [{**t, "line": None} for t in model["tallies"]]})


def memo(key, compute):
    """``compute()`` once per ``key`` (the last 32 kept): a big deck's tally tables take
    hundreds of ms (every library item checked against every tally) and most edits leave
    the model, so the tables, as they were. ``key`` must be hashable (digest a dict).
    Shared: read only."""
    if key in _MEMO:
        _MEMO.move_to_end(key)
        return _MEMO[key]
    _MEMO[key] = value = compute()
    while len(_MEMO) > 32:
        _MEMO.popitem(last=False)
    return value


def changed_cell(data, previous, columns=None) -> tuple[int | None, str | None, str | None]:
    """(tally id, column, new value) of the first cell that differs (``columns``: which to
    look at; default the dropdown columns)."""
    for row, old in zip(data or [], previous or []):
        if row.get("id") != old.get("id"):
            continue
        for col in columns or COLUMNS:
            if row.get(col) != old.get(col):
                return row["id"], col, row.get(col)
    return None, None, None


def batch_choices(column: str, tallies: list[dict], model: dict) -> list[dict]:
    """Options for the batch bar: everything any of ``tallies`` could take in ``column``
    (value = the action), plus removal."""
    if column not in COLUMNS:
        return []
    letter, _kind = COLUMNS[column]
    seen, out = set(), []
    if column == "star":
        return [{"label": "×E  (*F: every score × energy)", "value": "star:on"},
                {"label": "—  remove ×E", "value": "remove:star"}]
    out.append({"label": "—  remove", "value": f"remove:{letter}"})
    probe = tallies or [{"particles": [], "slots": {}, "type": 4}]
    for t in probe:
        for value, action, label in choices({**t, column: NONE, "energy": NONE, "time": NONE,
                                             "cosine": NONE, "multiplier": NONE, "em": NONE,
                                             "tm": NONE, "cm": NONE, "attenuator": NONE,
                                             "response": NONE, "special": NONE},
                                            column, model):
            if action and not action.startswith("remove:") and action not in seen:
                seen.add(action)
                out.append({"label": label, "value": action})
    return out
