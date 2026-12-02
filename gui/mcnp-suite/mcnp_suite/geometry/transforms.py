"""Coordinate transformations (manual §5.5.3 TR, §5.5.4 TRCL, §5.2 LIKE n BUT): a
displacement and rotations about the global x, y and z axes, the 3×3 matrix they make,
and the cards that carry them.

The rotation is Q = Rz(γ) · Ry(β) · Rx(α): about x by α, then about y by β, then about z
by γ, all about the fixed global axes. Q's columns are the moved axes x', y', z' written
in global coordinates. MCNP's B1..B9 (``xx' yx' zx' xy' yy' zy' xz' yz' zz'``) are the
cosines between those axes and the global ones, column by column: B = Qᵀ flattened. With
``*`` the entries are the angles (degrees) instead of their cosines. A cell with TRCL is
its card's cell rotated by Q and then moved by the displacement d (M = 1: d is the moved
origin in global coordinates).

    rotation(ax, ay, az) -> Q            angles(Q) -> (ax, ay, az)     (degrees)
    entries(d, Q) -> ["dx", "dy", "dz", B1 … B9 in degrees]   (no rotation: three)
    read(text) -> {"cells": {id: …}, "trs": {n: …}}
    set_trcl(text, cell, d, Q)    TRCL on a cell (identity: removed)
    set_fill(text, cell, d, Q)    the transformation of a cell's FILL=u (…) (identity: none)
    set_tr(text, n, d, Q)         a TRn card (identity: removed if nothing uses it)
    copy_moved(text, cell, d, Q) -> (text, new cell)     n LIKE cell BUT *TRCL=(…)
    problems(text, cell) -> [str]     what MCNP refuses about a TRCL on this cell

Plain Python (numpy; mcnpcsg reads existing transformations when it is there).
"""
from __future__ import annotations

import math
import re
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from ..deck import syntax

AXES = ("x", "y", "z")
_TRCL = re.compile(r"^(\*?)trcl(=|$)", re.I)
_FILL = re.compile(r"^(\*?)fill(=|$)", re.I)


# ----------------------------------------------------------------------- the math
def _rx(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], float)


def _ry(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], float)


def _rz(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)


def rotation(ax: float = 0.0, ay: float = 0.0, az: float = 0.0) -> np.ndarray:
    """Q = Rz·Ry·Rx for rotations (degrees) about the global x, then y, then z axes."""
    r = math.radians
    return _rz(r(az or 0)) @ _ry(r(ay or 0)) @ _rx(r(ax or 0))


def angles(Q: np.ndarray) -> Tuple[float, float, float]:
    """(about x, about y, about z) in degrees with Q = Rz·Ry·Rx (about y within ±90°;
    at ±90° the x and z rotations share an axis: all of it is put on z)."""
    Q = np.asarray(Q, float)
    s = -Q[2, 0]
    if abs(s) > 1 - 1e-12:
        ay = math.copysign(90.0, s)
        az = math.degrees(math.atan2(-Q[0, 1], Q[1, 1]))
        return 0.0, ay, _tidy(az)
    ax = math.degrees(math.atan2(Q[2, 1], Q[2, 2]))
    ay = math.degrees(math.asin(max(-1.0, min(1.0, s))))
    az = math.degrees(math.atan2(Q[1, 0], Q[0, 0]))
    return _tidy(ax), _tidy(ay), _tidy(az)


def _tidy(v: float) -> float:
    v = round(v, 9)
    return 0.0 if v == 0 else (180.0 if v == -180.0 else v)


def num(v: float) -> str:
    """A card entry: rounded to 1e-7, no trailing zeros ('30', '-1.5', '0')."""
    v = round(float(v), 7)
    return "0" if v == 0 else f"{v:.12g}"


def is_identity(d: Sequence[float], Q: np.ndarray) -> bool:
    return bool(np.allclose(d, 0, atol=1e-9) and np.allclose(Q, np.eye(3), atol=1e-9))


def entries(d: Sequence[float], Q: np.ndarray) -> List[str]:
    """``O1 O2 O3 B1 … B9`` with the B's as angles in degrees (for ``*TR`` / ``*TRCL``);
    just the displacement when there is no rotation."""
    out = [num(v) for v in d]
    if not np.allclose(Q, np.eye(3), atol=1e-12):
        B = np.clip(np.asarray(Q, float).T.reshape(-1), -1.0, 1.0)
        out += [num(math.degrees(math.acos(b))) for b in B]
    return out


def card_text(d, Q) -> str:
    """What a cell's TRCL becomes: ``*TRCL=(…)`` (or ``TRCL=(dx dy dz)``)."""
    e = entries(d, Q)
    return (f"*TRCL=({' '.join(e)})" if len(e) > 3 else f"TRCL=({' '.join(e)})")


def decompose(values: Sequence[float], degrees: bool) -> Tuple[np.ndarray, np.ndarray]:
    """(d, Q) of a TR / TRCL's entries (blanks NaN, M = -1 allowed) as M = 1: d = the moved
    origin in global coordinates, Q's columns the moved axes."""
    from ..siblings import ensure_path
    ensure_path()
    from mcnpcsg.surfaces import _make_transform
    t = _make_transform(list(values), degrees=degrees)
    return t.to_main([0.0, 0.0, 0.0]), np.asarray(t.A, float).T.copy()


def _values(tokens: Sequence[str]) -> List[float]:
    from ..siblings import ensure_path
    ensure_path()
    from mcnpcsg.surfaces import _transform_values
    return _transform_values(list(tokens), "TR")


# ----------------------------------------------------------------------- the deck
def _cell_cards(lines):
    out = {}
    for c in syntax.cards(lines, *syntax.blocks_of(lines).cells):
        if c.name.isdigit():
            out[int(c.name)] = c
    return out


def _trcl_tokens(tokens: Sequence[str]) -> Tuple[List[int], str, str]:
    """(token indexes of the cell's TRCL parameter, '*' or '', its value text)."""
    for i, tok in enumerate(tokens):
        m = _TRCL.match(tok)
        if not m:
            continue
        star = m.group(1)
        idx, text = [i], tok.split("=", 1)[1] if "=" in tok else ""
        j = i + 1
        if "=" not in tok:                         # 'trcl' '=' …  or 'trcl' '=(…'
            if j < len(tokens) and tokens[j].startswith("="):
                idx.append(j)
                text = tokens[j][1:]
                j += 1
        if not text and j < len(tokens):           # 'trcl=' '(…'
            idx.append(j)
            text = tokens[j]
            j += 1
        if text.startswith("(") and ")" not in text:
            while j < len(tokens):
                idx.append(j)
                text += " " + tokens[j]
                j += 1
                if ")" in tokens[j - 1]:
                    break
        return idx, star, text.strip()
    return [], "", ""


def _fill_tokens(tokens: Sequence[str]) -> Tuple[List[int], str, str]:
    """(token indexes of the cell's FILL parameter, '*' or '', its value text)."""
    for i, tok in enumerate(tokens):
        m = _FILL.match(tok)
        if not m:
            continue
        idx, parts = [i], [tok.split("=", 1)[1] if "=" in tok else ""]
        j, depth = i + 1, parts[0].count("(") - parts[0].count(")")
        while j < len(tokens):
            t = tokens[j]
            if depth <= 0 and syntax.PARAM_START.match(t) and not (
                    j == i + 1 and "=" not in tok):
                break
            idx.append(j)
            parts.append(t.lstrip("=") if j == i + 1 and "=" not in tok else t)
            depth += t.count("(") - t.count(")")
            j += 1
        return idx, m.group(1), " ".join(x for x in parts if x).strip()
    return [], "", ""


_SINGLE = re.compile(r"^(\d+)\s*(?:\((.*)\))?\s*$", re.S)


def _parse_fill(star: str, text: str) -> dict:
    """A FILL's universe and transformation: {"u", "kind": "none" | "tr" | "inline" |
    "array", "tr", "d", "Q", "star", "error"}."""
    rec = {"u": None, "kind": "array", "tr": None, "d": np.zeros(3), "Q": np.eye(3),
           "star": bool(star), "error": ""}
    m = _SINGLE.match(text)
    if not m:
        return rec                             # a fill array (its own (…) per element)
    rec.update(u=int(m.group(1)), kind="none")
    inner = m.group(2)
    if inner is None:
        return rec
    toks = inner.split()
    try:
        if len(toks) == 1 and re.fullmatch(r"\d+", toks[0]):
            rec.update(kind="tr", tr=int(toks[0]))
        else:
            rec["kind"] = "inline"
            rec["d"], rec["Q"] = decompose(_values(toks), bool(star))
    except Exception as e:                       # noqa: BLE001 - shown, not raised
        rec["error"] = str(e)
    return rec


def _parse_value(star: str, text: str):
    """('tr', n) | ('inline', [values], degrees) | None."""
    body = text.strip()
    if body.startswith("("):
        body = body.strip("()").strip()
        toks = body.split()
        if len(toks) == 1 and re.fullmatch(r"\d+", toks[0]):
            return ("tr", int(toks[0]))
        return ("inline", _values(toks), bool(star))
    if re.fullmatch(r"\d+", body):
        return ("tr", int(body))
    return None


def _tr_cards(lines):
    b = syntax.blocks_of(lines)
    if b.data is None:
        return {}
    return {c.number: c for c in syntax.cards(lines, *b.data)
            if c.name == "TR" and c.number is not None}


def read(text: str) -> Dict[str, dict]:
    """The deck's transformations.

    cells: {id: {"kind": "none" | "inline" | "tr" | "data", "tr": n, "d", "Q", "like":
    base cell or None, "filled": bool, "error": str, "fill": {"u", "kind", "tr", "d",
    "Q", "error"} when its card has FILL}}; trs: {n: {"d", "Q", "star",
    "surfaces": [ids], "cells": [ids with TRCL=n], "fills": [ids with FILL … (n)],
    "error": str}}."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    trs: Dict[int, dict] = {}
    for n, c in _tr_cards(lines).items():
        rec = {"star": c.prefix == "*", "surfaces": [], "cells": [], "fills": [],
               "d": np.zeros(3), "Q": np.eye(3), "error": ""}
        try:
            rec["d"], rec["Q"] = decompose(_values(c.tokens), c.prefix == "*")
        except Exception as e:                       # noqa: BLE001 - shown, not raised
            rec["error"] = str(e)
        trs[n] = rec
    data_trcl = False
    b = syntax.blocks_of(lines)
    if b.data is not None:
        data_trcl = any(c.name == "TRCL" and c.number is None
                        for c in syntax.cards(lines, *b.data))
    cells: Dict[int, dict] = {}
    for cid, c in _cell_cards(lines).items():
        t = c.tokens
        like = int(t[1]) if len(t) > 1 and t[0].upper() == "LIKE" and t[1].isdigit() else None
        joined = " ".join(t)
        rec = {"kind": "data" if data_trcl else "none", "tr": None, "d": np.zeros(3),
               "Q": np.eye(3), "like": like, "error": "",
               "filled": bool(re.search(r"(?i)(^|\s)\*?fill\s*=", joined)),
               "star": False}
        fidx, fstar, fval = _fill_tokens(t)
        if fidx:
            f = _parse_fill(fstar, fval)
            if f["kind"] == "tr":
                if f["tr"] in trs and not trs[f["tr"]]["error"]:
                    f["d"], f["Q"] = trs[f["tr"]]["d"], trs[f["tr"]]["Q"]
                elif f["tr"] not in trs:
                    f["error"] = f"TR{f['tr']} is not in the deck"
            rec["fill"] = f
        idx, star, val = _trcl_tokens(t)
        if idx:
            try:
                v = _parse_value(star, val)
                if v is None:
                    raise ValueError(f"TRCL={val} is not a TR number or (…) entries")
                if v[0] == "tr":
                    rec.update(kind="tr", tr=v[1])
                    if v[1] in trs and not trs[v[1]]["error"]:
                        rec["d"], rec["Q"] = trs[v[1]]["d"], trs[v[1]]["Q"]
                    trs.setdefault(v[1], {"star": False, "surfaces": [], "cells": [],
                                          "fills": [], "d": np.zeros(3), "Q": np.eye(3),
                                          "error": f"TR{v[1]} is not in the deck"})
                    trs[v[1]]["cells"].append(cid)
                else:
                    rec.update(kind="inline", star=v[2])
                    rec["d"], rec["Q"] = decompose(v[1], v[2])
            except Exception as e:                   # noqa: BLE001
                rec.update(kind="inline", error=str(e))
        for m in re.finditer(r"(?i)\*?fill\s*=\s*[^=]*?\(\s*(\d+)\s*\)", joined):
            n = int(m.group(1))
            if n in trs:
                trs[n]["fills"].append(cid)
        cells[cid] = rec
    for c in syntax.cards(lines, *b.surfaces):
        m = re.match(r"^\s*[*+]?(\d+)\s+(\d+)\s+[A-Za-z]", lines[c.start].split("$")[0])
        if m and int(m.group(2)) in trs:
            trs[int(m.group(2))]["surfaces"].append(int(m.group(1)))
    return {"cells": cells, "trs": trs}


def _remove_tokens(lines: List[str], card: syntax.Card, idx: Sequence[int]) -> None:
    for i in sorted(idx, reverse=True):
        ln, c0, c1 = card.spans[i]
        rest = lines[ln][c1:]
        lines[ln] = (lines[ln][:c0].rstrip() + (" " + rest.lstrip() if rest.strip() else ""))


def _append(lines: List[str], card: syntax.Card, keep: Sequence[int], item: str) -> None:
    """``item`` after the last kept entry of a card (a continuation line when it would
    pass column 80); the $-comment stays at the end of its line."""
    ln = card.spans[keep[-1]][0] if keep else card.start
    body, dollar, comment = lines[ln].partition("$")
    tail = (" " + dollar + comment) if dollar else ""
    if len(body.rstrip()) + 1 + len(item) > syntax.WIDTH:
        items = item.split()
        lines[ln] = body.rstrip() + tail
        lines[ln + 1:ln + 1] = syntax.wrap(syntax.CONT + items[0], items[1:])
    else:
        lines[ln] = body.rstrip() + " " + item + tail


def set_trcl(text: str, cell: int, d, Q) -> str:
    """The cell's TRCL set to (d, Q) as ``*TRCL=(…)`` in its own card (a TRCL=n there is
    replaced: the TR card stays for whatever else uses it); no move: TRCL removed."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    card = _cell_cards(lines).get(int(cell))
    if card is None:
        raise ValueError(f"cell {cell} is not in the deck")
    idx, _star, _val = _trcl_tokens(card.tokens)
    _remove_tokens(lines, card, idx)
    if not is_identity(d, Q):
        card = _cell_cards(lines)[int(cell)]          # spans after the removal
        _append(lines, card, list(range(len(card.tokens))), card_text(d, Q))
    return "\n".join(lines)


def fill_text(u: int, d, Q) -> str:
    """A FILL of one universe with a transformation: ``FILL=u (dx dy dz)``, ``*FILL=u
    (… angles)`` when it rotates, ``FILL=u`` when it doesn't move."""
    if is_identity(d, Q):
        return f"FILL={int(u)}"
    e = entries(d, Q)
    return f"{'*' if len(e) > 3 else ''}FILL={int(u)} ({' '.join(e)})"


def set_fill(text: str, cell: int, d, Q) -> str:
    """The cell's FILL=u given the transformation (d, Q) of its universe in the cell
    (d: where the universe's origin is; Q's columns: its axes). A TR number there is
    replaced (the TR card stays for whatever else uses it)."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    card = _cell_cards(lines).get(int(cell))
    if card is None:
        raise ValueError(f"cell {cell} is not in the deck")
    idx, star, val = _fill_tokens(card.tokens)
    if not idx:
        raise ValueError(f"cell {cell} isn't filled")
    f = _parse_fill(star, val)
    if f["u"] is None:
        raise ValueError(f"cell {cell} holds a lattice's fill array: move the lattice's "
                         "container instead")
    _remove_tokens(lines, card, idx)
    card = _cell_cards(lines)[int(cell)]          # spans after the removal
    _append(lines, card, list(range(len(card.tokens))), fill_text(f["u"], d, Q))
    return "\n".join(lines)


def set_tr(text: str, n: int, d, Q) -> str:
    """The TRn card set to (d, Q) (``*TRn`` with angles when it rotates); a new card goes
    after the last TR card (or at the end of the data block). No move: the card is
    removed when nothing uses it."""
    from ..deck import cardio
    lines = (text or "").replace("\r\n", "\n").split("\n")
    cur = _tr_cards(lines).get(int(n))
    if is_identity(d, Q):
        rec = read(text)["trs"].get(int(n)) or {}
        if not (rec.get("surfaces") or rec.get("cells") or rec.get("fills")):
            if cur is None:
                return text
            return syntax.splice(syntax.blocks_of(lines), cur.start, [],
                                 drop=(cur.start, cur.end))
    e = entries(d, Q)
    head = f"{'*' if len(e) > 3 else ''}TR{int(n)}"
    if cur is not None:
        b = syntax.blocks_of(lines)
        return syntax.splice(b, cur.start, syntax.wrap(head, e, cur.comment),
                             drop=(cur.start, cur.end))
    return cardio.put(text, head, e, after=["TR"])


def next_tr(text: str) -> int:
    """The lowest TR number not in the deck (1 … 999)."""
    have = set(read(text)["trs"])
    return next(n for n in range(1, 1000) if n not in have)


def next_cell(text: str) -> int:
    lines = (text or "").replace("\r\n", "\n").split("\n")
    ids = list(_cell_cards(lines))
    return (max(ids) + 1) if ids else 1


def copy_moved(text: str, cell: int, d, Q, new: Optional[int] = None) -> Tuple[str, int]:
    """A new cell ``new LIKE cell BUT *TRCL=(…)`` right after the cell's card. (The copy
    overlaps whatever cell is where it lands: that cell must exclude it, e.g. ``#new``.)"""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    card = _cell_cards(lines).get(int(cell))
    if card is None:
        raise ValueError(f"cell {cell} is not in the deck")
    new = int(new or next_cell(text))
    if new in _cell_cards(lines):
        raise ValueError(f"cell {new} is already in the deck")
    lines[card.end + 1:card.end + 1] = syntax.wrap(f"{new} LIKE {int(cell)} BUT",
                                                   card_text(d, Q).split())
    return "\n".join(lines), new


def problems(text: str, cell: int) -> List[str]:
    """What MCNP will not take about a TRCL on this cell (§5.5.4): its surfaces get new
    numbers 1000·cell + s, so the cell must be at most 999,999 and its surfaces at most
    999; a TRCL data card in the deck rules out TRCL on cell cards."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    card = _cell_cards(lines).get(int(cell))
    if card is None:
        return [f"cell {cell} is not in the deck"]
    out = []
    if int(cell) > 999999:
        out.append("a cell with TRCL must be numbered 999,999 or less")
    rec = next((c for c in syntax.cells(lines) if c["id"] == int(cell)), {})
    big = sorted({int(float(s)) for s in rec.get("surfaces", []) if float(s) > 999})
    if big:
        out.append("surfaces above 999 (" + ", ".join(map(str, big[:5])) +
                   ") cannot be moved by TRCL: MCNP numbers the moved copies 1000·cell + s")
    if read(text)["cells"].get(int(cell), {}).get("kind") == "data":
        out.append("the deck gives TRCL as a data card: edit that card instead")
    return out
