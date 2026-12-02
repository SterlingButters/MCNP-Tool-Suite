"""Dependent source distributions (DS, manual §5.8.5): a source variable whose value or
distribution depends on the value sampled for another, set on SDEF as ``var=Fother=Dn``
(e.g. ``ERG=FPOS=D2``: the energy depends on the position).

A recipe {"kind": "ds", "form", "on", "for", "rows": [{"when", "then"}]}:

    S   a distribution per bin of ``on``'s distribution: then = n (Dn)      DSn S n1 n2 …
    Q   a distribution per range of ``on``'s values: when = v (up to, and
        including), then = n (0: MCNP's default)                           DSn Q v1 n1 …
    H   a value range per bin of ``on``'s histogram (one more entry than bins:
        the dependent value is interpolated as the independent one is)     DSn H j1 j2 …
    L   a value per bin / discrete value of ``on``                         DSn L j1 j2 …
    T   for discrete values of ``on``: when = its value, then = this one
        (other values: MCNP's default)                                     DSn T i1 j1 …

    cards(recipe, n, name) -> lines        describe(recipe) -> "S on POS: D3 D4"
    from_deck(text, n) -> recipe | None     check(recipe, text, n) -> [problems]
    link(text, var, on, n) -> text          SDEF var=Fon=Dn
"""
from __future__ import annotations

import re
from typing import List, Optional

from ..deck import cardio, syntax

FORMS = {"S": "a distribution per bin of it", "Q": "a distribution per range of its value",
         "H": "a value range per bin of it (interpolated)",
         "L": "a value per bin / value of it", "T": "a value for some of its values"}
DIST_FORMS = ("S", "Q")
# SDEF variables a DS can depend on / serve (manual Table 5.13)
VARIABLES = ("POS", "CEL", "SUR", "ERG", "TME", "DIR", "VEC", "NRM", "RAD", "EXT", "AXS",
             "X", "Y", "Z", "CCC", "ARA", "WGT", "TR", "PAR")
_NUM = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")


def blank() -> dict:
    return {"kind": "ds", "form": "S", "on": "POS", "for": "ERG",
            "rows": [{"when": "", "then": ""}]}


def _rows(recipe):
    return [r for r in recipe.get("rows") or []
            if str(r.get("when") or "").strip() or str(r.get("then") or "").strip()]


def tokens(recipe) -> List[str]:
    form = (recipe.get("form") or "S").upper()
    rows = _rows(recipe)
    out = [form]
    for r in rows:
        w, t = str(r.get("when") or "").strip(), str(r.get("then") or "").strip()
        t = t[1:] if form in DIST_FORMS and t.upper().startswith("D") else t
        if form in ("Q", "T"):
            out += [w, t]
        else:
            out.append(t)
    return out


def cards(recipe, n: int, name: str = "") -> List[str]:
    """SCn (the name) and DSn."""
    out = [f"SC{n} {name}"[:80]] if name else []
    return out + syntax.wrap(f"DS{n}", tokens(recipe))


def describe(recipe) -> str:
    form = (recipe.get("form") or "S").upper()
    rows = _rows(recipe)
    on = recipe.get("on") or "?"
    if form in DIST_FORMS:
        what = " ".join(f"D{str(r.get('then')).lstrip('Dd')}" for r in rows)
    else:
        what = f"{len(rows)} value{'s' if len(rows) != 1 else ''}"
    return f"DS {form} on {on}: {what}"


def check(recipe, text: str, n: Optional[int] = None) -> List[str]:
    """What MCNP would refuse (or the editor can't write)."""
    from . import sdef
    probs = []
    form = (recipe.get("form") or "S").upper()
    if form not in FORMS:
        probs.append(f"form {form}: S, Q, H, L or T")
    rows = _rows(recipe)
    if not rows:
        probs.append("add at least one row")
    try:
        have = set(sdef.read(text or "").dists)
    except Exception:                                    # noqa: BLE001 - mid-edit
        have = set()
    vals = []
    for k, r in enumerate(rows, 1):
        w, t = str(r.get("when") or "").strip(), str(r.get("then") or "").strip()
        if form in DIST_FORMS:
            m = re.fullmatch(r"(?i)D?(\d+)", t)
            if not m:
                probs.append(f"row {k}: a distribution (Dn) of the deck")
            elif int(m.group(1)) and int(m.group(1)) not in have:
                probs.append(f"row {k}: D{m.group(1)} isn't in the deck")
            elif n is not None and int(m.group(1)) == n:
                probs.append(f"row {k}: a distribution can't depend on itself")
        elif not t:
            probs.append(f"row {k}: give the value")
        if form in ("Q", "T"):
            if not _NUM.match(w):
                probs.append(f"row {k}: '{w}' — the value of {recipe.get('on')} (a number)")
            else:
                vals.append(float(w))
    if form == "Q" and any(b <= a for a, b in zip(vals, vals[1:])):
        probs.append("Q: the values must rise (each range ends at its value)")
    if form == "Q" and (recipe.get("on") or "").upper() in ("CEL", "SUR", "TR"):
        probs.append("Q can't use cells, surfaces or transformations (§5.8.5 note 3): "
                     "use T")
    return probs


def from_deck(text: str, n: int) -> Optional[dict]:
    """The DS card n as a recipe (with the SDEF variable it serves), or None."""
    from . import sdef
    toks = cardio.get(text or "", f"DS{n}")
    if toks is None:
        return None
    form = "H"
    if toks and toks[0].upper() in FORMS:
        form, toks = toks[0].upper(), toks[1:]
    rows = []
    if form in ("Q", "T"):
        for a, b in zip(toks[0::2], toks[1::2]):
            rows.append({"when": a, "then": (f"D{b}" if form == "Q" else b)})
    else:
        for k, t in enumerate(toks, 1):
            rows.append({"when": str(k), "then": (f"D{t}" if form == "S" else t)})
    on, var = "POS", None
    try:
        for k, v in sdef.read(text).vars.items():
            m = re.fullmatch(rf"(?i)F(\w+)\s*=\s*D{n}", str(v).strip())
            if m:
                var, on = k.upper(), m.group(1).upper()
    except Exception:                                    # noqa: BLE001 - mid-edit
        pass
    return {"kind": "ds", "form": form, "on": on, "for": var or "ERG", "rows": rows}


def link(text: str, var: str, on: str, n: int) -> str:
    """SDEF with ``var=Fon=Dn`` (the variable now depends on ``on``)."""
    var, on = var.upper(), on.upper()
    if var == on:
        raise ValueError(f"{var} can't depend on itself")
    toks = cardio.get(text, "SDEF") or []
    vals, lead = cardio.read_keywords(toks)
    vals = {k.upper(): v for k, v in vals.items()}
    vals[var] = f"F{on}=D{n}"
    return cardio.put(text, "SDEF", cardio.write_keywords(vals, lead))
