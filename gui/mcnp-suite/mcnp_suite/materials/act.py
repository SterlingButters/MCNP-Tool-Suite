"""The ACT card (manual §5.7.3, delayed particles from activation and fission products):
its keywords read and written one at a time, the rest of the card kept as written.

    read(text) -> {KEYWORD: [values]} | None
    write(text, card | None) -> text
    particles(card, "FISSION" | "NONFISS") -> [n, p, e, f, a]   set_particles(card, key, list)
    bins(card, "DNEB" | "DGEB") -> [(weight, upper energy MeV)]  set_bins(card, key, rows)
    notes(text, card) -> [str]       what MCNP will refuse, or ignore, in this deck

FISSION and NONFISS take particle letters (n p e f a: delayed neutrons, gammas, betas,
positrons, alphas), "all" or "none" — FISSION defaults to n, NONFISS to none. DNEB / DGEB
are weight / upper-energy pairs (the first bin starts at 0). Plain Python.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

from ..deck import cardio

KEYWORDS = ("FISSION", "NONFISS", "DN", "DG", "THRESH", "DNBIAS", "NAP", "DNEB", "DGEB",
            "PECUT", "HLCUT", "SAMPLE")
LETTERS = ("n", "p", "e", "f", "a")
NAMES = {"n": "neutrons", "p": "gammas", "e": "betas", "f": "positrons", "a": "alphas"}
DEFAULT = {"FISSION": ["n"], "NONFISS": []}
DN = {"library": "library (ACE; fission only)", "model": "model (delay_library)",
      "both": "model where no library", "prompt": "as prompt"}
DG = {"none": "none", "lines": "lines (cindergl.dat + model)", "mg": "25-group model"}
SAMPLE = {"correlate": "correlated", "nonfiss_cor": "uncorrelated"}
_KW = re.compile(r"^(%s)(=.*)?$" % "|".join(KEYWORDS), re.I)


def parse(tokens: Sequence[str]) -> Dict[str, List[str]]:
    """{KEYWORD: values} in card order ('dg=lines', 'dg = lines', 'fission = n, p')."""
    out: Dict[str, List[str]] = {}
    key, pending = None, False
    for t in tokens:
        m = _KW.match(t)
        if m and not pending:
            key = m.group(1).upper()
            out[key] = []
            rest = (m.group(2) or "")[1:]
            pending = m.group(2) is None
            t = rest
            if not t:
                continue
        elif key is None:
            out.setdefault("", []).append(t)
            continue
        elif pending:
            pending = False
            if t == "=":
                continue
            if t.startswith("="):
                t = t[1:]
        out[key] += [v for v in re.split(r"[,\s]+", t) if v]
    return out


def tokens(card: Dict[str, List[str]]) -> List[str]:
    out = []
    for k, vals in card.items():
        if k == "":
            out += vals
        elif vals:
            if k in ("FISSION", "NONFISS"):
                out.append(f"{k}={','.join(vals)}")
            else:
                out += [f"{k}={vals[0]}"] + list(vals[1:])
    return out


def read(text: str) -> Optional[Dict[str, List[str]]]:
    toks = cardio.get(text or "", "ACT")
    return None if toks is None else parse(toks)


def write(text: str, card: Optional[Dict[str, List[str]]]) -> str:
    """The ACT card as ``card`` (None: no card; {}: the card alone, MCNP's defaults)."""
    if card is None:
        return cardio.put(text or "", "ACT", None)
    return cardio.put(text or "", "ACT", tokens(card), after=["BURN", "KCODE", "SDEF", "MODE"])


def particles(card: Optional[dict], key: str) -> List[str]:
    """The delayed particles FISSION / NONFISS makes (letters; the default when unset)."""
    vals = [v.lower() for v in (card or {}).get(key, [])] or None
    if vals is None:
        return list(DEFAULT[key])
    if "all" in vals:
        return list(LETTERS)
    return [p for p in LETTERS if p in vals]


def set_particles(card: Optional[dict], key: str, letters: Sequence[str]) -> dict:
    card = dict(card or {})
    ls = [p for p in LETTERS if p in letters]
    card[key] = ["all"] if len(ls) == len(LETTERS) else (ls or ["none"])
    return card


def set_value(card: Optional[dict], key: str, value) -> dict:
    """KEY=value, or KEY left out (MCNP's default) when value is empty."""
    card = dict(card or {})
    v = "" if value is None else str(value).strip()
    if v:
        card[key] = [v]
    else:
        card.pop(key, None)
    return card


def bins(card: Optional[dict], key: str) -> List[Tuple[str, str]]:
    vals = (card or {}).get(key, [])
    return [(vals[i], vals[i + 1] if i + 1 < len(vals) else "") for i in range(0, len(vals), 2)]


def set_bins(card: Optional[dict], key: str, rows: Sequence[Tuple[str, str]]) -> dict:
    card = dict(card or {})
    vals = [x for w, e in rows for x in (str(w).strip(), str(e).strip())]
    if any(vals):
        card[key] = [v or "0" for v in vals]
    else:
        card.pop(key, None)
    return card


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def notes(text: str, card: Optional[dict]) -> List[str]:
    """What MCNP will refuse, or ignore, about this ACT card in this deck."""
    if card is None:
        return []
    out = []
    kcode = cardio.get(text or "", "KCODE") is not None
    dg = (card.get("DG") or ["none"])[0].lower()
    if dg != "none" and kcode:
        out.append("delayed gammas (DG) are for fixed-source (SDEF) problems only")
    if "DNBIAS" in card:
        n = _num(card["DNBIAS"][0])
        if kcode:
            out.append("DNBIAS is not allowed in a KCODE problem")
        if n is None or not 1 <= n <= 10 or n != int(n):
            out.append("DNBIAS: a whole number from 1 to 10")
    if "THRESH" in card:
        f = _num(card["THRESH"][0])
        if f is None or not 0 < f <= 1:
            out.append("THRESH: a fraction above 0, at most 1")
        elif f == 1:
            out.append("THRESH = 1 keeps every line: slow, and fission problems may run out "
                       "of memory")
    for key in ("DNEB", "DGEB"):
        rows = bins(card, key)
        if rows and (len(card[key]) % 2 or any(_num(w) is None or _num(e) is None
                                                for w, e in rows)):
            out.append(f"{key}: weight / upper-energy pairs of numbers")
        elif any((_num(w) or 0) <= 0 for w, _ in rows):
            out.append(f"{key}: a weight of 0 — use a small one (0.001) instead")
        elif any(_num(rows[i][1]) <= _num(rows[i - 1][1]) for i in range(1, len(rows))):
            out.append(f"{key}: the upper energies must rise")
    if "NAP" in card and not (particles(card, "NONFISS") and dg == "lines"):
        out.append("NAP is used only with NONFISS and DG = lines")
    made = set(particles(card, "FISSION")) | set(particles(card, "NONFISS"))
    if dg != "none":
        made.add("p")
    mode = [p.lower() for p in (cardio.get(text or "", "MODE") or ["n"])]
    lost = sorted(made - set(mode), key=LETTERS.index)
    if lost:
        out.append("not on MODE, so not transported: delayed "
                   + ", ".join(NAMES[p] for p in lost))
    return out
