"""What changed between two revisions of a deck, said the way MCNP users say it.

    summary(a, b) -> ["+2 cells", "F4 energy bins changed", "NPS 1e6 → 1e7", …]
    lines(a, b) -> [(kind, text)]   a unified line diff: kind " ", "+", "-" or "@"

Cards are compared by what they are: cells and surfaces by number, data cards by name and
number (a tally's modifier cards under its tally), each by its entries (spacing, case of
keywords, comments and line breaks don't count). A short card that changed shows its old
and new values.
"""
from __future__ import annotations

import difflib
import re
from typing import Dict, List, Tuple

TALLY_MODS = {"E": "energy bins", "T": "time bins", "C": "cosine bins", "FS": "segments",
              "SD": "divisors", "FM": "multiplier", "DE": "dose function",
              "DF": "dose function", "EM": "energy multipliers", "TM": "time multipliers",
              "CM": "cosine multipliers", "CF": "cell flags", "SF": "surface flags",
              "FT": "special treatments", "FU": "user bins", "TF": "fluctuation bins",
              "FQ": "print order", "FC": "comment", "PERT": "perturbation"}
SOURCE = {"SDEF", "SI", "SP", "SB", "DS", "SC", "KSRC", "SSR", "SSW"}
SHORT = 28                     # a changed card shows "old → new" when both fit this


def _cards(text: str) -> Tuple[str, Dict[int, str], Dict[int, str], Dict[str, str]]:
    """(title, cells by number, surfaces by number, data cards by "NAME[n][:p]") with each
    card's entries as one normalised string."""
    from ..deck import syntax
    lines = (text or "").replace("\r\n", "\n").split("\n")
    b = syntax.blocks_of(lines)
    title = lines[0].strip() if lines else ""
    cells: Dict[int, str] = {}
    surfs: Dict[int, str] = {}
    data: Dict[str, str] = {}

    def norm(c) -> str:
        return " ".join(t.lower() for t in c.tokens)

    for c in syntax.cards(lines, *b.cells):
        if c.name.isdigit():
            cells[int(c.name)] = norm(c)
    for c in syntax.cards(lines, *b.surfaces):
        if c.name.isdigit():
            surfs[int(c.name)] = (c.prefix or "") + " " + norm(c)
    if b.data is not None:
        for c in syntax.cards(lines, *b.data):
            key = (c.prefix or "") + c.name.upper() + (str(c.number) if c.number is not None
                                                       else "")
            if getattr(c, "particles", None):
                key += ":" + ",".join(c.particles).upper()
            k, n = key, 2
            while k in data:                     # a card given twice: both kept
                k = f"{key}#{n}"
                n += 1
            data[k] = norm(c)
    return title, cells, surfs, data


def _ids(ids) -> str:
    ids = sorted(ids)
    return ", ".join(map(str, ids[:4])) + (f" … ({len(ids)})" if len(ids) > 4 else "")


def _changes(word: str, a: dict, b: dict) -> List[str]:
    add, gone = set(b) - set(a), set(a) - set(b)
    changed = {k for k in set(a) & set(b) if a[k] != b[k]}
    out = []
    plural = lambda n: word + ("s" if n != 1 else "")        # noqa: E731
    if add:
        out.append(f"+{len(add)} {plural(len(add))}" + (f" ({_ids(add)})" if len(add) <= 4
                                                          else ""))
    if gone:
        out.append(f"−{len(gone)} {plural(len(gone))}" + (f" ({_ids(gone)})" if len(gone) <= 4
                                                            else ""))
    if changed:
        out.append(f"{plural(len(changed))} {_ids(changed)} changed" if len(changed) <= 4
                   else f"{len(changed)} {plural(len(changed))} changed")
    return out


def _name_num(key: str) -> Tuple[str, str]:
    m = re.match(r"^\*?([A-Z]+)(\d*)", key)
    return (m.group(1), m.group(2)) if m else (key, "")


def summary(a: str, b: str) -> List[str]:
    """The changes from deck ``a`` to deck ``b``, most telling first."""
    ta, ca, sa, da = _cards(a)
    tb, cb, sb, db = _cards(b)
    out: List[str] = []
    if ta != tb:
        out.append("title changed")
    out += _changes("cell", ca, cb)
    out += _changes("surface", sa, sb)
    keys = sorted(set(da) | set(db))
    tallies: Dict[str, List[str]] = {}
    source = False
    mats: Dict[str, str] = {}
    other: List[str] = []
    for k in keys:
        va, vb = da.get(k), db.get(k)
        if va == vb:
            continue
        name, num = _name_num(k.lstrip("*"))
        if name in ("F", "FMESH") or (name in TALLY_MODS and num):
            tag = f"{'FMESH' if name == 'FMESH' else 'F'}{num}"
            if name in ("F", "FMESH"):
                what = "added" if va is None else "removed" if vb is None else "changed"
            else:
                what = (f"{TALLY_MODS[name]} " + ("added" if va is None else "removed"
                                                  if vb is None else "changed"))
            tallies.setdefault(tag, []).append(what)
        elif name in SOURCE:
            source = True
        elif name in ("M", "MT", "MX", "MPN") and num:
            mats[f"M{num}"] = "added" if va is None and name == "M" else \
                "removed" if vb is None and name == "M" else "changed"
        else:
            label = k.split("#")[0]
            if va is None:
                other.append(f"+{label}")
            elif vb is None:
                other.append(f"−{label}")
            else:
                oa, ob = va, vb                      # (entries: the name isn't in them)
                other.append(f"{label} {oa} → {ob}" if len(oa) <= SHORT and len(ob) <= SHORT
                             else f"{label} changed")
    for tag, whats in tallies.items():
        if "added" in whats:
            out.append(f"+{tag}")
        elif "removed" in whats:
            out.append(f"−{tag}")
        else:
            out.append(f"{tag} " + ", ".join(w.replace(" changed", "") for w in whats)
                       + " changed" if whats != ["changed"] else f"{tag} changed")
    for m, what in mats.items():
        out.append({"added": f"+{m}", "removed": f"−{m}"}.get(what, f"{m} changed"))
    if source:
        out.append("source changed")
    out += other
    if not out and a != b:
        out.append("comments or spacing only")
    return out


def short(items: List[str], n: int = 4) -> str:
    """The summary on one line: the first ``n`` items, then how many more."""
    if not items:
        return "no change"
    return " · ".join(items[:n]) + (f" · +{len(items) - n} more" if len(items) > n else "")


def lines(a: str, b: str, context: int = 3) -> List[Tuple[str, str]]:
    """A unified line diff of two decks."""
    out = []
    for ln in difflib.unified_diff((a or "").splitlines(), (b or "").splitlines(), "", "",
                                   n=context, lineterm=""):
        if ln.startswith(("---", "+++")):
            continue
        out.append((ln[0] if ln[:1] in "+-@" else " ", ln[1:] if ln[:1] in "+- " else ln))
    return out
