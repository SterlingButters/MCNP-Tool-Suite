"""Edit some of the SDEF's keywords and leave the rest alone.

The decay source sets the particle and energy (PAR, ERG, WGT) and the cell sampling sets
the position (POS, RAD, EXT, AXS, X, Y, Z, CEL); each replaces only its own keywords, the
distributions those used (when nothing else uses them) and its own comment block, so the
two (and anything typed by hand) can be combined.

    pairs(text) -> [(KEY, "value tokens")]             the SDEF's keywords as written
    set_keywords(text, drop, add, dists, header, tag) -> new text
    free_numbers(text, n) -> [n numbers no distribution card uses]
"""
from __future__ import annotations

import re
from typing import List, Optional, Sequence, Tuple

from .sdef import VARS

_DREF = re.compile(r"(?i)\bD(\d+)\b")


def _sdef_card(text: str):
    from .. import deck
    b = deck.syntax.blocks(text or "")
    if b.data is None:
        return b, None, []
    cards = deck.syntax.cards(b.lines, *b.data)
    return b, next((c for c in cards if c.name == "SDEF"), None), cards


def _split(tokens: Sequence[str]) -> List[Tuple[str, str]]:
    """SDEF tokens to (KEY, value) pairs, ``=`` dropped (``ERG=D1``, ``erg = d1`` and
    ``erg d1`` alike)."""
    s = re.sub(r"\s*=\s*", "=", " ".join(tokens))
    words = s.split()
    out: List[Tuple[str, List[str]]] = []
    for w in words:
        head, _, rest = w.partition("=")
        if head.upper() in VARS:
            out.append((head.upper(), [rest] if rest else []))
        elif out:
            out[-1][1].append(w)
    return [(k, " ".join(v)) for k, v in out]


def pairs(text: str) -> List[Tuple[str, str]]:
    _, sdef, _ = _sdef_card(text)
    return _split(sdef.tokens) if sdef is not None else []


def _closure(nums, by) -> set:
    """Distribution numbers plus those their S-type lists name, recursively."""
    seen, todo = set(), list(nums)
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        for name in ("SI", "DS"):
            c = by.get((name, n))
            if c and c.tokens and c.tokens[0].upper() == "S":
                todo += [int(t) for t in c.tokens[1:] if t.isdigit()]
    return seen


def free_numbers(text: str, n: int) -> List[int]:
    used = {int(m.group(2)) for m in
            re.finditer(r"(?im)^ {0,4}(si|sp|sb|ds|sc)(\d+)\b", text or "")}
    for k, v in pairs(text):
        used |= {int(x) for x in _DREF.findall(v)}
    out, k = [], 1
    while len(out) < n:
        if k not in used:
            out.append(k)
        k += 1
    return out


def set_keywords(text: str, drop: Sequence[str], add: Sequence[Tuple[str, str]],
                 dists: Sequence[str] = (), header: Optional[List[str]] = None,
                 tag: str = "") -> str:
    """The deck with the SDEF's ``drop`` keywords removed (and the distributions only they
    used), ``add`` keywords put in, ``dists`` (cards) written after the SDEF and
    ``header`` (comment lines: ``c ---- tag …`` then ``c   …``) above it, replacing an
    earlier header that holds ``tag``.
    A deck without an SDEF gets one at the end of its data block."""
    from .. import deck
    drop = {k.upper() for k in drop} | {k.upper() for k, _ in add}
    b, sdef, cards = _sdef_card(text)
    old = pairs(text)
    keep = [(k, v) for k, v in old if k not in drop]
    gone = [(k, v) for k, v in old if k in drop]
    by = {(c.name, c.number): c for c in cards if c.name in ("SI", "SP", "SB", "DS", "SC")}
    kept_refs = _closure({int(x) for _, v in keep for x in _DREF.findall(v)}, by)
    old_refs = _closure({int(x) for _, v in gone for x in _DREF.findall(v)}, by)
    dead = old_refs - kept_refs
    if dead:
        text = deck.drop_cards(text, {"SI", "SP", "SB", "DS", "SC"}, dead)
    b = deck.syntax.ensure_data_block(text)
    lines = list(b.lines)
    cards = deck.syntax.cards(lines, *b.data)
    sdef = next((c for c in cards if c.name == "SDEF"), None)
    toks = [f"{k}={v}" if v else k for k, v in keep + list(add)]
    new = deck.syntax.wrap("SDEF", toks) + list(dists)
    if sdef is not None:
        start, end = sdef.start, sdef.end
        if tag:                          # our earlier header above the SDEF goes
            k = start - 1
            while k >= b.data[0] and re.match(r"(?i)^ {0,4}c( |$)", lines[k]):
                if tag in lines[k]:
                    j = k                        # its own lines: "c   …" under "c ---- tag"
                    while j + 1 < start and re.match(r"(?i)^ {0,4}c   ", lines[j + 1]):
                        j += 1
                    del lines[k:j + 1]
                    start -= j + 1 - k
                    end -= j + 1 - k
                    break
                k -= 1
        lines[start:end + 1] = list(header or []) + new
    else:
        at = b.data[1]
        while at > b.data[0] and not lines[at - 1].strip():
            at -= 1
        lines[at:at] = list(header or []) + new
    return "\n".join(lines)
