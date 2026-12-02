"""Collision bins: a tally split by how many collisions the scoring track has had.

The INC treatment of a Special configuration (Modifiers › Special, ``special.py``) holds
ranges of collision counts, written ``0, 1, 2-4, 5+``. On the deck:

* an F tally gets ``FTn INC`` and ``FUn`` with the ranges' upper bounds (manual
  §5.9.18.4: the FU entries are collision counts, a bin holds the tracks with more
  collisions than the previous entry and up to its own; the last one is a very large
  number to catch every track). Ranges that leave a gap get a bin for the gap too.
* an FMESH counts one range only, with its own keyword ``INC low high`` (§5.11.2:
  ``INFINITE`` for no upper limit), so only a one-range set fits an FMESH.

Whether a secondary particle starts uncollided (default) or inherits its parent's count is
the UNC card (§5.7.11), one setting per particle for the problem: ``unc_state`` /
``set_unc`` (written as the UNC:p data card for every cell).

INC uses the tally's user bins, so it can't share a tally with another FT treatment that
does (ICD, SCD, SCX, PTT, PHL, RES, TAG, FFT) or with TALLYX bins (an FU card alone): the
configuration checks that (``special.validate`` / ``check_on``).
"""
from __future__ import annotations

import re
from collections.abc import Sequence

BIG = 1_000_000_000              # "a very large number": every track's collisions fit
Range = list[int | None]      # [low, high]; high None = no limit


# ============================================================================ ranges
def parse(text: str) -> list[Range]:
    """'0, 1, 2-4, 5+' -> [[0, 0], [1, 1], [2, 4], [5, None]]."""
    out: list[Range] = []
    for part in re.split(r"[,;]", text or ""):
        p = part.strip().replace("–", "-")
        if not p:
            continue
        m = re.fullmatch(r"(\d+)\s*(?:(\+)|-\s*(\d+|inf|infinite))?", p, re.IGNORECASE)
        if not m:
            raise ValueError(f"'{p}' is not a collision count (e.g. 0, 2-4, 5+)")
        lo = int(m.group(1))
        if m.group(2) or (m.group(3) or "").lower() in ("inf", "infinite"):
            hi = None
        else:
            hi = int(m.group(3)) if m.group(3) else lo
        out.append([lo, hi])
    validate(out)
    return out


def validate(ranges: Sequence[Range]) -> None:
    """Raise ValueError unless collision ranges are in order, without gaps or overlaps."""
    if not ranges:
        raise ValueError("give at least one range of collisions, e.g. 0, 1+")
    prev = -1
    for i, (lo, hi) in enumerate(ranges):
        if lo is None or lo < 0:
            raise ValueError("collision counts start at 0")
        if hi is not None and hi < lo:
            raise ValueError(f"{lo}-{hi}: the range ends before it starts")
        if lo <= prev:
            raise ValueError("the ranges must go up and not overlap")
        if hi is None and i != len(ranges) - 1:
            raise ValueError(f"{lo}+ has no end, so it must be the last range")
        prev = hi if hi is not None else BIG


def text(ranges: Sequence[Range]) -> str:
    """Collision ranges as text ('0, 1+')."""
    return ", ".join(_one(lo, hi) for lo, hi in ranges)


def _one(lo, hi) -> str:
    if hi is None:
        return f"{lo}+"
    return str(lo) if hi == lo else f"{lo}-{hi}"


def fu_bounds(ranges: Sequence[Range]) -> list[int]:
    """The FU entries (upper collision counts) for the ranges, a gap getting its own bin."""
    out: list[int] = []
    last = -1
    for lo, hi in ranges:
        if lo > last + 1:
            out.append(lo - 1)                    # the gap below this range
        out.append(BIG if hi is None else hi)
        last = BIG if hi is None else hi
    return out


def bins(ranges: Sequence[Range]) -> list[str]:
    """What each FU bin counts, in order (gaps included), e.g. ['0', '1', '2-4', '5+']."""
    out, last = [], -1
    for b in fu_bounds(ranges):
        lo = last + 1
        out.append(_one(lo, None if b >= BIG else b) + ("" if _is_range(ranges, lo) else
                                                        "  (gap)"))
        last = b
    return out


def _is_range(ranges, lo) -> bool:
    return any(r[0] == lo for r in ranges)


def from_fu(tokens: Sequence[str]) -> list[Range]:
    """FU entries back to ranges (NT / C flags skipped)."""
    vals = []
    for t in tokens:
        try:
            vals.append(int(float(t)))
        except ValueError:
            continue
    out, last = [], -1
    for v in vals:
        out.append([last + 1, None if v >= BIG else v])
        last = v
    return out


def fmesh_inc(ranges: Sequence[Range]) -> list[str]:
    """The FMESH keyword's entries: INC low high (one range only)."""
    if len(ranges) != 1:
        raise ValueError("an FMESH counts one range of collisions (INC low high): pick a "
                         "set with one range, e.g. 'Uncollided only'")
    lo, hi = ranges[0]
    return [str(lo), "INFINITE" if hi is None else str(hi)]


def from_inc(values: Sequence[str]) -> list[Range]:
    """The collision ranges of an FMESH INC keyword's values."""
    if not values:
        return []
    lo = int(float(values[0]))
    if len(values) < 2:
        return [[lo, lo]]
    hi = None if values[1].upper().startswith("INF") else int(float(values[1]))
    return [[lo, hi]]


def builtins() -> list[dict]:
    """The built-in collision bins (uncollided / collided and the like)."""
    src = "built-in"
    rows = [("Uncollided / collided", [[0, 0], [1, None]]),
            ("Uncollided only", [[0, 0]]),
            ("Collided only", [[1, None]]),
            ("Collisions 0 to 5+", [[0, 0], [1, 1], [2, 2], [3, 3], [4, 4], [5, None]])]
    return [{"name": n, "ranges": r, "source": src} for n, r in rows]


# ============================================================================ UNC
def unc_state(text: str, particle: str) -> str:
    """'uncollided' (the default: no UNC, or all 1), 'collided' (all 0) or 'mixed'."""
    from ..deck import cardio
    vals, _form = cardio.cell_values(text or "", f"UNC:{particle.upper()}")
    got = {(v or "1").upper().replace("J", "1") for v in vals.values()}
    if got <= {"1"}:
        return "uncollided"
    if got == {"0"}:
        return "collided"
    return "mixed"


def set_unc(text: str, particle: str, collided: bool) -> str:
    """Secondaries of ``particle`` born collided (UNC:p 0 for every cell) or uncollided
    (no UNC: MCNP's default), in the form the deck already uses for UNC:p."""
    from ..deck import cardio
    key = f"UNC:{particle.upper()}"
    vals, form = cardio.cell_values(text, key)
    if form == "cell":
        return cardio.set_cell_values(text, key, {c: ("0" if collided else "") for c in vals})
    if not collided:
        heads = [h for h in cardio.data_cards(text) if h.split(":")[0] == "UNC"
                 and particle.upper() in h.partition(":")[2].split(",")]
        for h in heads:
            text = cardio.put(text, h, None)
        return text
    n = len(cardio.cells(text))
    if not n:
        raise ValueError("the deck has no cells")
    return cardio.put(text, key, cardio.compress(["0"] * n), after=["IMP", "PHYS", "CUT"])
