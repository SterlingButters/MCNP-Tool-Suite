"""Repeated-structure tally bins (manual §5.9.1.5): a chain of levels from the cells
tallied, through the cells holding them, out to the real world,

    (10 11 < 20[0 0 0] < 1)        cells 10 and 11, when in lattice element [0 0 0] of
                                   cell 20, when that is in cell 1

each level its cells (or U=u: every cell filled by universe u), several of them giving a
bin each (or one bin for their union, in parentheses), a lattice cell after the first
``<`` optionally narrowed to some of its elements in brackets.

    structure(text) -> {"cells": {id: {u, fills, lat, label}}, "holders": {u: [ids]}}
    parents(st, cells) -> [ids]        cells that hold the universe(s) of ``cells``
    level_text(cells, union, elements, st) -> "(10 11)" / "20[0 0 0]"
    chain(levels, st) -> "(… < … < …)"  bins(levels) -> how many bins it makes
    check_elements("0 0 0") -> message or ""
Plain Python.
"""
from __future__ import annotations

import re
from typing import List, Sequence

from ..geometry import lattices as L


def structure(text: str) -> dict:
    """The deck's cells with their universe and what they hold, and by universe the cells
    that hold it (a FILL= or a lattice's array)."""
    try:
        lines, (c0, c1), _ = L._blocks(text or "")
        cells = L._cells(lines, c0, c1)
    except Exception:                                    # noqa: BLE001 - the deck mid-edit
        return {"cells": {}, "holders": {}}
    out, holders = {}, {}
    for c in cells:
        fills = list(L._fills_of(c))
        out[c["id"]] = {"u": c["u"] or 0, "fills": fills, "lat": bool(c["lat"]),
                        "label": (c.get("label") or "").strip()}
        for u in fills:
            if u != (c["u"] or 0):                      # (a lattice's own universe)
                holders.setdefault(u, []).append(c["id"])
    return {"cells": out, "holders": holders}


def parents(st: dict, cells: Sequence[int]) -> List[int]:
    """The cells that hold the universe of any of ``cells`` (the next level out)."""
    us = {st["cells"][c]["u"] for c in cells if c in st["cells"]}
    out: List[int] = []
    for u in sorted(us):
        if u == 0:
            continue
        for h in st["holders"].get(u, []):
            if h not in out:
                out.append(h)
    return out


_EL_ONE = r"-?\d+"
_EL_RANGE = rf"{_EL_ONE}:{_EL_ONE}"


def check_elements(s: str) -> str:
    """'' when ``s`` is a lattice-element list MCNP reads (i1 · i1:i2 i3:i4 i5:i6 · i j k,
    i j k …), else what is wrong."""
    s = " ".join((s or "").split())
    if not s:
        return ""
    if re.fullmatch(_EL_ONE, s):
        return ""
    if re.fullmatch(rf"{_EL_RANGE} {_EL_RANGE} {_EL_RANGE}", s):
        return ""
    parts = [p.strip() for p in s.split(",")]
    if all(re.fullmatch(rf"{_EL_ONE} {_EL_ONE} {_EL_ONE}", p) for p in parts):
        return ""
    return ("lattice elements: i (the n-th), i1:i2 j1:j2 k1:k2 (a range), or i j k, i j k "
            "(single elements)")


def level_text(cells: Sequence, union: bool, elements: str, st: dict, first: bool) -> str:
    items = []
    for c in cells:
        t = str(c)
        if elements and not first and st["cells"].get(int(c), {}).get("lat"):
            t += f"[{' '.join(elements.split())}]"
        items.append(t)
    if union and len(items) > 1:
        return "(" + " ".join(items) + ")"
    return " ".join(items)


def chain(levels: Sequence[dict], st: dict) -> str:
    """The bin as the F card takes it: levels [{cells, union, elements}] innermost first."""
    parts = [level_text(lv["cells"], lv.get("union"), lv.get("elements", ""), st, k == 0)
             for k, lv in enumerate(levels) if lv.get("cells")]
    return "(" + " < ".join(parts) + ")" if parts else ""


def bins(levels: Sequence[dict]) -> int:
    """How many tally bins the chain makes: the product of each level's entries (a union
    counts one)."""
    n = 1
    for lv in levels:
        if lv.get("cells"):
            n *= 1 if lv.get("union") else len(lv["cells"])
    return n


def label(st: dict, c: int) -> str:
    x = st["cells"].get(c, {})
    what = "lattice" if x.get("lat") else (f"holds u={x['fills'][0]}" if x.get("fills")
                                           else "")
    bits = [f"cell {c}", f"u={x.get('u', 0)}"] + ([what] if what else []) + \
        ([x["label"]] if x.get("label") else [])
    return " · ".join(bits)
