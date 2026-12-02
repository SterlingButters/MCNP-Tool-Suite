"""Boundary conditions on surface cards (manual §2.2.3.3–2.2.3.5 and §5.3, "j n A list"):

    *j          specular (mirror) reflection
    +j          white: reflected with a cosine distribution, p(µ) = µ
    j -k A ...  periodic with surface k (and k's card says -j): a particle leaving one plane
                re-enters through the other

    read(text)                      the surface cards with their boundary conditions, and
                                    which bound the problem (a zero-importance cell uses them)
    set_boundary(text, ids, kind)   kind "none" | "specular" | "white" | "periodic" (a pair)

Periodic needs two planes (PX / PY / PZ / P) without a TR. What the manual warns about
(detectors and DXTRAN with any of these; a periodic plane without a zero-importance cell
on one side; a reflecting surface inside the problem) comes back as notes. Plain Python.
"""
from __future__ import annotations

import re
from typing import Dict, List, Sequence, Tuple

from ..deck import syntax

KINDS = ("none", "specular", "white", "periodic")
MARK = {"none": "", "specular": "*", "white": "+"}
LABEL = {"none": "none", "specular": "specular (*)", "white": "white (+)",
         "periodic": "periodic"}
PLANES = {"px", "py", "pz", "p"}
_HEAD = re.compile(r"^(\s*)([*+]?)(\d+)(\s+)(?:([+-]?\d+)(\s+))?([A-Za-z]\S*)")


def _cards(text: str):
    """(lines, [(card, head match)]) of the surface block: each card's first line matched
    as "[*+]j [n] A"."""
    b = syntax.blocks(text or "")
    lines = b.lines
    out = []
    for c in syntax.cards(lines, *b.surfaces):
        m = _HEAD.match(lines[c.start].split("$")[0])
        if m:
            out.append((c, m))
    return lines, out


def _outer(text: str) -> Dict[int, List[int]]:
    """{surface: zero-importance cells using it} (the problem's outer boundary)."""
    try:
        from . import csg_model
        from mcnpcsg.expr import ast_refs
    except ImportError:
        return {}
    try:
        m = csg_model(text)
    except Exception:                                    # noqa: BLE001 - no notes then
        return {}
    out: Dict[int, List[int]] = {}
    for c in m.cells.values():
        if not c.dead or c.ast is None or c.universe:
            continue
        surfs: set = set()
        ast_refs(c.ast, surfs, set())
        for s in surfs:
            out.setdefault(int(s), []).append(c.id)
    return out


def read(text: str) -> List[dict]:
    """The surface cards: id, mnemonic, boundary ("none" | "specular" | "white" |
    "periodic"), its periodic partner, TR number, whether a zero-importance cell uses it
    (``outer``), whether it is a macrobody, and the $-comment."""
    lines, cards = _cards(text)
    outer = _outer(text)
    rows = []
    for c, m in cards:
        mark, sid, n, kind = m.group(2), int(m.group(3)), m.group(5), m.group(7).lower()
        n = int(n) if n is not None else None
        bc = "periodic" if n is not None and n < 0 else \
            {"": "none", "*": "specular", "+": "white"}[mark]
        rows.append({"id": sid, "kind": kind, "bc": bc,
                     "partner": -n if n is not None and n < 0 else None,
                     "tr": n if n is not None and n > 0 else None,
                     "outer": sid in outer, "dead": outer.get(sid, []),
                     "macro": kind.lower() in syntax.MACROBODY_FACETS,
                     "comment": c.comment})
    return rows


def _rewrite(lines: List[str], c, m, mark: str, n) -> None:
    """Card ``c``'s head rewritten as "{mark}{j} [n] A", the rest of the line and the
    spacing before the mnemonic kept (so setting and clearing a boundary round-trips)."""
    line = lines[c.start]
    head = f"{m.group(1)}{mark}{m.group(3)}" + (f" {n}" if n is not None else "")
    gap = m.group(6) if m.group(5) is not None else m.group(4)
    lines[c.start] = head + gap + line[m.start(7):]


def set_boundary(text: str, ids: Sequence[int], kind: str) -> Tuple[str, List[str]]:
    """The deck with surfaces ``ids`` given boundary ``kind``, and notes. A surface that
    was periodic loses its partner too (the partner's card is cleared); "periodic" pairs
    exactly two planes. Raises ValueError for what MCNP refuses."""
    if kind not in KINDS:
        raise ValueError(f"unknown boundary {kind!r}")
    ids = [int(i) for i in ids]
    if not ids:
        raise ValueError("pick the surfaces first")
    lines, cards = _cards(text)
    by = {int(m.group(3)): (c, m) for c, m in cards}
    rows = {r["id"]: r for r in read(text)}
    missing = [i for i in ids if i not in by]
    if missing:
        raise ValueError(f"no surface card {missing[0]}")
    notes: List[str] = []
    if kind == "periodic":
        if len(ids) != 2 or ids[0] == ids[1]:
            raise ValueError("periodic boundaries come in pairs: pick two planes")
        for i in ids:
            r = rows[i]
            if r["kind"] not in PLANES:
                raise ValueError(f"surface {i} is {r['kind'].upper()}: periodic surfaces must "
                                 "be planes (PX, PY, PZ or P)")
            if r["tr"]:
                raise ValueError(f"surface {i} has transformation TR{r['tr']}: periodic planes "
                                 "cannot have one")
    # what each card becomes: {surface: (mark, n)}
    new: Dict[int, Tuple[str, object]] = {}
    for i in ids:
        r = rows[i]
        p = r["partner"]
        if p is not None and p in by and (kind != "periodic" or p not in ids):
            pr = rows.get(p, {})
            if pr.get("partner") == i:                   # the old partner is plain again
                new[p] = ("", None)
                notes.append(f"surface {p} is no longer periodic (it was paired with {i})")
        if kind == "periodic":
            other = ids[1] if i == ids[0] else ids[0]
            new[i] = ("", -other)
        else:
            new[i] = (MARK[kind], r["tr"])
            if kind != "none" and r["macro"]:
                notes.append(f"surface {i} is a macrobody ({r['kind'].upper()}): every facet "
                             f"of it is {kind}")
    for i, (mark, n) in new.items():
        c, m = by[i]
        _rewrite(lines, c, m, mark, n)
    out = "\n".join(lines)
    notes += _warnings(out, [i for i, (mark, n) in new.items() if mark or n])
    return out, notes


def _warnings(text: str, changed: Sequence[int]) -> List[str]:
    """What the manual warns about for the surfaces just given a boundary."""
    if not changed:
        return []
    notes = []
    rows = {r["id"]: r for r in read(text)}
    p = re.compile(r"^ {0,4}(f\d*5[xyz]?|fir\d*|fic\d*|dxt)", re.I | re.M)
    b = syntax.blocks(text)
    data = "\n".join(b.lines[b.data[0]:b.data[1]]) if b.data else ""
    if p.search(data):
        notes.append("the deck has point detectors or DXTRAN: with reflecting, white or "
                     "periodic surfaces they give wrong answers (manual §2.5.6.4.2)")
    for i in changed:
        r = rows.get(i)
        if r is None:
            continue
        if r["bc"] == "periodic" and len(r["dead"]) != 1:
            notes.append(f"surface {i}: a single zero-importance cell must be on one side of "
                         f"each periodic plane (the manual, surface cards note 2e); "
                         + ("none is" if not r["dead"] else
                            f"cells {', '.join(map(str, r['dead']))} are"))
        elif r["bc"] in ("specular", "white") and not r["outer"]:
            notes.append(f"surface {i} is inside the problem (no zero-importance cell uses it): "
                         "particles meet it from both sides")
    return notes
