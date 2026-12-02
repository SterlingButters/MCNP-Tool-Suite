"""The BURN card (manual §5.8.14, depletion in KCODE problems): its keywords read and
written one at a time, the rest of the card kept as written.

    read(text) -> {KEYWORD: [values]} | None        (NOSTATS: [])
    write(text, card | None) -> text
    steps(card) -> [(days, power fraction)]          set_steps(card, rows)
    materials(card) -> [(m, burned, matvol | '')]    set_materials(card, rows)
    bopt(card) -> (q, tier, order, each_step, models)   set_bopt(card, …)
    notes(text, card) -> [str]                       what MCNP will refuse or get wrong

TIME is in days per step; PFRAC defaults to 1 for every step, but a PFRAC shorter than
TIME gives the missing steps 0 (decay only) — so it is written whole or not at all. MAT:
positive burned, negative heating only. MATVOL, when given, needs one volume per MAT
entry (the total of every cell with the material, for repeated structures). Plain Python.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

from ..deck import cardio

KEYWORDS = ("TIME", "PFRAC", "POWER", "MAT", "OMIT", "AFMIN", "BOPT", "MATVOL", "MATMOD",
            "SWAPB", "NOSTATS")
TIERS = {0: "Tier 1", 10: "Tier 2", 20: "Tier 3"}
ORDERS = {1: "mass", 2: "activity", 3: "specific activity", 4: "Z, A, S"}
MODELS = {-1: "fatal error", 0: "atom fraction set to 0", 1: "models + CINDER90 groups"}
_KW = re.compile(r"^(%s)(=.*)?$" % "|".join(KEYWORDS), re.I)


def parse(tokens: Sequence[str]) -> Dict[str, List[str]]:
    """{KEYWORD: values} in card order ('TIME=1', 'TIME =1', 'TIME = 1' all read)."""
    out: Dict[str, List[str]] = {}
    key = None
    pending_eq = False
    for t in tokens:
        m = _KW.match(t)
        if m and not pending_eq:
            key = m.group(1).upper()
            out[key] = []
            rest = (m.group(2) or "")[1:]
            pending_eq = m.group(2) is None and key != "NOSTATS"
            if rest:
                out[key].append(rest)
            continue
        if key is None:
            out.setdefault("", []).append(t)
            continue
        if pending_eq:
            pending_eq = False
            if t == "=":
                continue
            if t.startswith("="):
                t = t[1:]
                if not t:
                    continue
        out[key].append(t)
    return out


def tokens(card: Dict[str, List[str]]) -> List[str]:
    out = []
    for k, vals in card.items():
        if k == "":
            out += vals
        elif k == "NOSTATS":
            out.append("NOSTATS")
        elif vals:
            out += [f"{k}={vals[0]}"] + list(vals[1:])
    return out


def read(text: str) -> Optional[Dict[str, List[str]]]:
    toks = cardio.get(text or "", "BURN")
    return None if toks is None else parse(toks)


def write(text: str, card: Optional[Dict[str, List[str]]]) -> str:
    """The BURN card as ``card`` (None or empty: no card), after KCODE when new."""
    toks = tokens(card) if card else []
    return cardio.put(text or "", "BURN", toks or None, after=["KCODE", "KSRC", "KOPTS"])


def _num(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _g(v) -> str:
    return f"{float(v):.6g}"


# ----------------------------------------------------------------------- steps
def steps(card: Optional[dict]) -> List[Tuple[str, str]]:
    """[(days, power fraction)] per step (PFRAC's default 1; missing after a short PFRAC: 0)."""
    card = card or {}
    time = cardio.expand(card.get("TIME", []))
    pf = cardio.expand(card.get("PFRAC", [])) if "PFRAC" in card else None
    out = []
    for i, t in enumerate(time):
        f = ("1" if pf is None else (pf[i] if i < len(pf) else "0"))
        out.append((t, f))
    return out


def set_steps(card: Optional[dict], rows: Sequence[Tuple[str, str]]) -> dict:
    card = dict(card or {})
    rows = [(str(t).strip(), str(f).strip() or "1") for t, f in rows if str(t).strip()]
    if not rows:
        card.pop("TIME", None)
        card.pop("PFRAC", None)
        return card
    card["TIME"] = [t for t, _ in rows]
    fr = [f for _, f in rows]
    if all(_num(f) == 1 for f in fr):
        card.pop("PFRAC", None)
    else:
        card["PFRAC"] = fr
    return card


# ----------------------------------------------------------------------- materials
def materials(card: Optional[dict]) -> List[Tuple[int, bool, str]]:
    """[(material, burned, matvol)]: burned = positive on MAT; MATVOL by position."""
    card = card or {}
    mats = card.get("MAT", [])
    vols = card.get("MATVOL", [])
    out = []
    for i, m in enumerate(mats):
        try:
            k = int(m)
        except ValueError:
            continue
        out.append((abs(k), k > 0, vols[i] if i < len(vols) else ""))
    return out


def set_materials(card: Optional[dict], rows: Sequence[Tuple[int, bool, str]]) -> dict:
    """MAT (and MATVOL when any volume is given) from (m, burned, matvol) rows."""
    card = dict(card or {})
    rows = list(rows)
    if not rows:
        card.pop("MAT", None)
        card.pop("MATVOL", None)
        return card
    card["MAT"] = [str(m if burned else -m) for m, burned, _ in rows]
    vols = [str(v).strip() for _, _, v in rows]
    if any(vols):
        card["MATVOL"] = [v or "0" for v in vols]
    else:
        card.pop("MATVOL", None)
    return card


# ----------------------------------------------------------------------- options
def bopt(card: Optional[dict]) -> Tuple[str, int, int, bool, int]:
    """(Q multiplier, tier 0/10/20, order 1–4, print every step, models −1/0/1)."""
    vals = (card or {}).get("BOPT", [])
    q = vals[0] if len(vals) > 0 else "1"
    b2 = int(_num(vals[1], 1)) if len(vals) > 1 else 1
    b3 = int(_num(vals[2], -1)) if len(vals) > 2 else -1
    each = b2 < 0
    b2 = abs(b2)
    tier = 20 if b2 >= 20 else 10 if b2 >= 10 else 0
    order = b2 - tier or 1
    return q, tier, order, each, b3


def set_bopt(card: Optional[dict], q, tier, order, each, models) -> dict:
    card = dict(card or {})
    q = str(q).strip() if q not in (None, "") else "1"
    b2 = (int(tier or 0) + int(order or 1)) * (-1 if each else 1)
    b3 = int(models if models is not None else -1)
    if _num(q) == 1 and b2 == 1 and b3 == -1:
        card.pop("BOPT", None)
    else:
        card["BOPT"] = [q, str(b2), str(b3)]
    return card


def set_value(card: Optional[dict], key: str, values: Sequence[str]) -> dict:
    card = dict(card or {})
    vals = [str(v) for v in values if str(v).strip() != ""]
    if vals:
        card[key] = vals
    else:
        card.pop(key, None)
    return card


# ----------------------------------------------------------------------- checks
def notes(text: str, card: Optional[dict]) -> List[str]:
    """What MCNP will refuse, or get wrong, about this BURN card in this deck."""
    if not card:
        return []
    out = []
    if cardio.get(text or "", "KCODE") is None:
        out.append("BURN works only in a KCODE problem: the deck has no KCODE card")
    from ..deck import model as dmodel
    have = {m["id"] for m in dmodel.parse(text or "").get("materials", [])}
    mats = materials(card)
    if not mats:
        out.append("no materials listed (MAT): pick the ones to burn")
    for m, _, _ in mats:
        if m not in have:
            out.append(f"M{m} is not in the deck")
    if mats and not any(b for _, b, _ in mats):
        out.append("every MAT entry is heating only (negative): MCNP stops")
    if "MATVOL" in card and len(card["MATVOL"]) != len(card.get("MAT", [])):
        out.append("MATVOL needs one volume per MAT entry")
    if "PFRAC" in card and len(cardio.expand(card["PFRAC"])) < len(
            cardio.expand(card.get("TIME", []))):
        out.append("PFRAC is shorter than TIME: the missing steps get power 0 (decay only)")
    if card.get(""):
        out.append("entries before the first keyword: " + " ".join(card[""]))
    return out
