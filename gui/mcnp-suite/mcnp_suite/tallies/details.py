"""A tally's typed modifier cards (manual §5.9): segments and segment divisors (FS, SD),
cell and surface flagging (CF, SF) — Modifiers › Other — and the print order (FQ) and the
fluctuation-chart bin (TF) — Reports — each read and written as typed, and checked against
the tally. (Special treatments, FT, are configurations: ``special``; EM / TM / CM are
library multipliers.)

    CARDS                               [(name, label, what it holds, example)]
    read(text, n) -> {name: "entries"}  write(text, n, name, "entries" | "") -> text
    check(text, n, name, value) -> (level, message)    level "" | "ok" | "warn" | "err"
    fwhm(a, b, c, E)                    GEB's FWHM = a + b·√(E + c·E²) (MeV)
    mesh_tr(text, n) / set_mesh_tr(text, n, tr | None)   an FMESH's TR= keyword
Plain Python.
"""
from __future__ import annotations

import math
import re
from typing import Dict, Optional, Tuple

from ..deck import model as dmodel
from ..deck import syntax

CARDS = [   # (name, label, what it holds, an example)
    ("FS", "Segments (FS)", "signed surfaces cutting the cells / surfaces into segments; "
     "T: a total, C: cumulative", "-5 6 T"),
    ("SD", "Segment divisors (SD)", "per cell / surface bin (and per segment): the volume, "
     "area or mass to divide by", "1 1 1"),
    ("SF", "Surface flagging (SF)", "surfaces: a track that has crossed one scores in "
     "separate bins", "5"),
    ("CF", "Cell flagging (CF)", "cells: a track that has left one scores in separate bins",
     "3 4"),
    ("FQ", "Print order (FQ)", "letters of F D U S M C E T: the last two are the rows and "
     "columns of each printed table", "F E"),
    ("TF", "Fluctuation-chart bin (TF)", "bin index for f d u s m c e t (J: default)",
     "1 J 2"),
]
NAMES = [c[0] for c in CARDS]

FQ_LETTERS = "FDUSMCET"


def fwhm(a: float, b: float, c: float, E: float) -> float:
    """GEB's full width at half maximum (MeV) at E (MeV)."""
    return a + b * math.sqrt(max(0.0, E + c * E * E))


# ----------------------------------------------------------------------- reading
def _cards(text: str, n: int) -> Dict[str, syntax.Card]:
    b = syntax.blocks(text or "")
    if b.data is None:
        return {}
    return {c.name: c for c in syntax.cards(b.lines, *b.data)
            if c.number == n and c.name in dmodel.TALLY_FAMILY}


def read(text: str, n: int) -> Dict[str, str]:
    """The entries of the tally's cards as written ('' when absent)."""
    cards = _cards(text, n)
    return {name: " ".join(cards[name].tokens) if name in cards else "" for name in NAMES}


def write(text: str, n: int, name: str, value: str) -> str:
    """The card written with ``value``'s entries ('' removes it)."""
    from .. import deck
    if name not in NAMES:
        raise ValueError(f"{name} isn't one of {' '.join(NAMES)}")
    toks = (value or "").split()
    return deck.set_tally_card(text, [n], name, toks or None)


# ----------------------------------------------------------------------- bins
def _f_bins(card: syntax.Card) -> int:
    """Cell / surface bins on the F card: a ( … ) group is one, T one more."""
    text = " ".join(card.tokens)
    depth, n, tok = 0, 0, ""
    for ch in text + " ":
        if ch == "(":
            if depth == 0:
                n += 1
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and ch.isspace():
            if tok:
                n += 1
            tok = ""
        elif depth == 0:
            tok += ch
    return n


def _segments(fs: Optional[syntax.Card]) -> int:
    if fs is None:
        return 1
    toks = [t for t in fs.tokens if t.upper() not in ("T", "C")]
    return len(toks) + 1 + (1 if any(t.upper() == "T" for t in fs.tokens) else 0)


def _ids(text: str):
    lines = (text or "").replace("\r\n", "\n").split("\n")
    cells = {c["id"] for c in syntax.cells(lines)}
    surfs = {int(s["id"]) for s in syntax.surfaces(lines)}
    return cells, surfs


def _count(values: str) -> int:
    return dmodel.bin_count(values.split())


# ----------------------------------------------------------------------- checks
def check(text: str, n: int, name: str, value: str) -> Tuple[str, str]:
    """(level, message) for the entries ``value`` of card ``name`` on tally n."""
    value = (value or "").strip()
    cards = _cards(text, n)
    f = cards.get("F")
    ttype = n % 10
    if not value:
        return "", ""
    toks = value.split()
    cells, surfs = _ids(text)
    if name == "FS":
        bad = [t for t in toks if t.upper() not in ("T", "C") and
               not (re.fullmatch(r"[-+]?\d+", t) and abs(int(t)) in surfs)]
        if bad:
            return "warn", f"not a surface of the deck: {bad[0]}"
        return "ok", f"{_segments(cards.get('FS') or _fake('FS', toks))} segments"
    if name == "SD":
        if ttype == 5 or ttype == 8:
            return "warn", "SD does not apply to F5 or F8 tallies"
        k = _f_bins(f) if f else 0
        m = _segments(cards.get("FS"))
        want = k * m
        got = _count(value)
        if got != want:
            return "warn", (f"{got} entries; {k} cell/surface bins × {m} segment"
                            f"{'s' if m > 1 else ''} = {want}")
        return "ok", f"{want} divisors ({k} bins × {m} segments)"
    if name == "CF":
        bad = [t for t in toks if not (t.isdigit() and int(t) in cells)]
        return ("warn", f"not a cell of the deck: {bad[0]}") if bad else ("ok", "cells flagged")
    if name == "SF":
        bad = [t for t in toks if not (t.lstrip("+-").isdigit() and abs(int(t)) in surfs)]
        return (("warn", f"not a surface of the deck: {bad[0]}") if bad else
                ("ok", "surfaces flagged"))
    if name == "FQ":
        letters = [t.upper() for t in toks]
        bad = [t for t in letters if len(t) != 1 or t not in FQ_LETTERS]
        if bad:
            return "err", f"{bad[0]} is not one of F D U S M C E T"
        if len(set(letters)) != len(letters):
            return "err", "a letter is given twice"
        return "ok", f"tables of {letters[-2]} by {letters[-1]}" if len(letters) >= 2 else ""
    if name == "TF":
        if len(toks) > 8:
            return "err", "at most 8 entries (f d u s m c e t)"
        bad = [t for t in toks if not re.fullmatch(r"\d*[jJ]|[1-9]\d*", t)]
        if bad:
            return "err", f"{bad[0]}: a bin number (1, 2 …) or J"
        return "ok", "fluctuation chart bin set"
    return "", ""


def _fake(name, toks):
    return syntax.Card(name, None, "", "", list(toks), 0, 0)


# ----------------------------------------------------------------------- FMESH TR
_TR_KW = re.compile(r"(?i)^tr\s*=\s*(\d*)$")


def _fmesh(text: str, n: int):
    b = syntax.blocks(text or "")
    if b.data is None:
        return b, None
    return b, next((c for c in syntax.cards(b.lines, *b.data)
                    if c.name.upper() == "FMESH" and c.number == n), None)


def mesh_tr(text: str, n: int) -> Optional[int]:
    """The transformation an FMESH tally's mesh is moved by (TR=n on its card), or None."""
    _b, c = _fmesh(text, n)
    if c is None:
        return None
    toks = list(c.tokens)
    for k, t in enumerate(toks):
        m = _TR_KW.match(t)
        if m:
            v = m.group(1) or (toks[k + 1] if k + 1 < len(toks) else "")
            return int(v) if str(v).isdigit() else None
        if t.upper() == "TR" and k + 2 < len(toks) and toks[k + 1] == "=" and \
                toks[k + 2].isdigit():
            return int(toks[k + 2])
    return None


def set_mesh_tr(text: str, n: int, tr: Optional[int]) -> str:
    """The FMESH card with TR=tr (None: without one): the mesh is moved / turned by TRtr
    (manual §5.11.1, its tr keyword)."""
    b, c = _fmesh(text, n)
    if c is None:
        raise ValueError(f"FMESH{n} isn't in the deck")
    head = (b.lines[c.start].split()[0])
    toks, k = list(c.tokens), 0
    out = []
    while k < len(toks):
        t = toks[k]
        if _TR_KW.match(t):
            k += 1 if _TR_KW.match(t).group(1) else 2
            continue
        if t.upper() == "TR" and k + 1 < len(toks) and toks[k + 1] == "=":
            k += 3
            continue
        out.append(t)
        k += 1
    if tr is not None:
        out.append(f"tr={int(tr)}")
    new = syntax.wrap(head, out, c.comment)
    lines = list(b.lines)
    lines[c.start:c.end + 1] = new
    return "\n".join(lines)
