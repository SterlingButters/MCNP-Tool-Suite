"""Attenuator sets (FM card, manual §5.9.7): a tally multiplied by exp(−Σ σt,i pxᵢ), for
thin layers in a line of sight that aren't modelled in the geometry.

On the card:  c -1 m1 px1 m2 px2 …   pxᵢ = density × thickness (> 0 atoms/b·cm × cm,
< 0 g/cm³ × cm); with a multiplier set too:  ((c m R …) (c -1 m1 px1 …)), the attenuation
applying to every bin the multiplier makes.

A library attenuator (Modifiers tab) is a stack of layers, each a material from the
material library with a thickness (cm) and a density (g/cm³, the library's by default):
px = −ρ·t. Applied to a tally, each layer's material is the deck's M card of that name, or
is added to the deck from the library.

    tokens(item, numbers)        the attenuator set's entries, given the M numbers
    split_fm(tokens)             FM entries -> (multiplier part, attenuator part)
    compose_fm(mult, att)        the FM entries holding both
    with_materials(text, item)   the deck with the layers' M cards (added if missing),
                                 and their numbers
"""
from __future__ import annotations

import math
import re
from typing import List, Optional, Sequence, Tuple

THIN_MFP = 1.0          # a layer more than ~1 mean free path thick is not "thin"


def layers(item: dict) -> List[dict]:
    """An attenuator's layers (material, thickness, density)."""
    return list(item.get("layers") or [])


def px(layer: dict) -> float:
    """MCNP's px: mass density × thickness, negative (g/cm²)."""
    return -abs(float(layer["density"])) * abs(float(layer["thickness"]))


def areal_density(item: dict) -> float:
    """An attenuator's total areal density, g/cm²."""
    return sum(-px(L) for L in layers(item))


def validate(item: dict) -> None:
    """Raise ValueError unless an attenuator's layers have known materials and positive
    thicknesses and densities."""
    from ..materials import matdb
    if not layers(item):
        raise ValueError("an attenuator needs at least one layer")
    for k, L in enumerate(layers(item), 1):
        if matdb.get(L.get("material")) is None:
            raise ValueError(f"layer {k}: pick a material")
        for key, what in (("thickness", "thickness (cm)"), ("density", "density (g/cm³)")):
            try:
                v = float(L.get(key))
            except (TypeError, ValueError):
                raise ValueError(f"layer {k}: {what} is not a number") from None
            if not v > 0 or not math.isfinite(v):
                raise ValueError(f"layer {k}: {what} must be positive")
    c = float(item.get("constant", 1.0) or 1.0)
    if not math.isfinite(c) or c == 0:
        raise ValueError("the constant c must be a non-zero number")


def tokens(item: dict, numbers: Sequence[int]) -> List[str]:
    """``c -1 m1 px1 m2 px2 …`` for the layers' M numbers."""
    c = float(item.get("constant", 1.0) or 1.0)
    out = [f"{c:g}", "-1"]
    for L, m in zip(layers(item), numbers):
        out += [str(m), f"{px(L):.6g}"]
    return out


def card_preview(item: dict) -> str:
    """The FM entries with the materials named, for the Modifiers tab."""
    from ..materials import matdb
    names = [(matdb.get(L["material"]) or {}).get("name", "?") for L in layers(item)]
    toks = tokens(item, [f"m{k}" for k in range(1, len(names) + 1)])
    legend = "   ".join(f"m{k} = {n}" for k, n in enumerate(names, 1))
    return "FMn " + " ".join(toks) + "\n" + legend


# ============================================================================ FM card
def _groups(tokens: Sequence[str]):
    """The FM entries' top-level parenthesised groups and bare entries."""
    from .tallycheck import token_tree
    return token_tree(list(tokens))


def _flat(node) -> List[str]:
    out = []
    for t in node:
        out += ["("] + _flat(t) + [")"] if isinstance(t, list) else [t]
    return out


def _is_att(node) -> bool:
    bare = [t for t in node if not isinstance(t, list)]
    return len(bare) >= 4 and bare[1] == "-1" and not any(isinstance(t, list) for t in node)


def split_fm(tokens: Sequence[str]) -> Tuple[List[str], List[str]]:
    """(multiplier part, attenuator part) of FM entries this suite can recompose: a lone
    multiplier set, a lone attenuator set, or ((multiplier) (attenuator)). T / C flags
    stay with the multiplier part. Raises ValueError for anything else."""
    toks = list(tokens or [])
    flags = []
    while toks and toks[-1].upper() in ("T", "C"):
        flags.insert(0, toks.pop())
    if not toks:
        return flags, []
    root = _groups(toks)
    if all(not isinstance(t, list) for t in root):         # one set, no parentheses
        return ([], toks) if _is_att(root) else (toks + flags, [])
    if len(root) == 1 and isinstance(root[0], list):
        inner = root[0]
        if all(not isinstance(t, list) for t in inner):      # (set)
            return ([], _flat(inner)) if _is_att(inner) else (toks + flags, [])
        sets = [t for t in inner if isinstance(t, list)]
        if len(sets) == len(inner) and sets and _is_att(sets[-1]):
            mult = sets[:-1]
            if len(mult) == 1:
                return _flat(mult[0]) + flags, _flat(sets[-1])
            if not mult:
                return flags, _flat(sets[-1])
            raise ValueError("the FM card has several multiplier sets with an attenuator: "
                             "edit it in the editor")
        if not any(_is_att(s) for s in sets):
            return toks + flags, []
    if any(isinstance(t, list) and _is_att(t) for t in root):
        raise ValueError("the FM card has several bin sets with an attenuator: edit it in "
                         "the editor")
    return toks + flags, []                                   # several bin sets, no att.


def compose_fm(mult: Sequence[str], att: Sequence[str]) -> Optional[List[str]]:
    """FM entries holding a multiplier part and an attenuator part (None: no FM card),
    written as the manual does: ((c m R) (c -1 m px))."""
    mult = list(mult or [])
    flags = []
    while mult and mult[-1].upper() in ("T", "C"):
        flags.insert(0, mult.pop())
    att = list(att or [])
    if not mult and not att:
        return None
    if not att or not mult:
        return _tidy(" ".join(mult or att)).split() + flags
    m = _tidy(" ".join(mult))
    if m.startswith("(") and m.endswith(")") and _balanced(m[1:-1]):
        m = m[1:-1]                                     # "(c m R)": its own parentheses
    return _tidy(f"(({m}) ({' '.join(att)}))").split() + flags


def _tidy(s: str) -> str:
    """No space after '(' or before ')'."""
    return re.sub(r"\s+\)", ")", re.sub(r"\(\s+", "(", s)).strip()


def _balanced(s: str) -> bool:
    depth = 0
    for ch in s:
        depth += (ch == "(") - (ch == ")")
        if depth < 0:
            return False
    return depth == 0


def tag(mult_name: Optional[str], att_name: Optional[str]) -> str:
    """The $-comment that names an FM card's multiplier and attenuator ('fm=…; att=…')."""
    return "; ".join(p for p in ((f"fm={mult_name}" if mult_name else ""),
                                 (f"att={att_name}" if att_name else "")) if p)


# ============================================================================ materials
def with_materials(text: str, model: dict, item: dict) -> Tuple[str, List[int], List[int]]:
    """(deck text, the layers' M numbers, the numbers added): each layer's material is the
    deck's M card carrying the library material's name, or is added from the library."""
    from .. import deck
    from ..materials import matdb
    by_label = {}
    for m in (model or {}).get("materials", []):
        lab = (m.get("label") or "").strip().lower()
        if lab:
            by_label.setdefault(lab, m["id"])
    numbers, added = [], []
    for L in layers(item):
        lib = matdb.get(L["material"])
        if lib is None:
            raise ValueError(f"material {L['material']} isn't in the material library")
        key = lib["name"].replace("$", "").strip().lower()
        n = by_label.get(key) or by_label.get(key[:40].rstrip()) or \
            next((v for k, v in by_label.items() if key.startswith(k.rstrip(". ")) and
                  k.endswith("...")), None)
        if n is None:
            text, n = deck.add_material(text, lib)
            by_label[key] = n
            added.append(n)
        numbers.append(n)
    return text, numbers, added


def summary(item: dict) -> str:
    """An attenuator in a line: its layers and their areal densities."""
    from ..materials import matdb
    parts = []
    for L in layers(item):
        name = (matdb.get(L["material"]) or {}).get("name", "?")
        parts.append(f"{float(L['thickness']):g} cm {name}")
    return " + ".join(parts) + f" · {areal_density(item):.4g} g/cm²"


def numbers_for(model: dict, item: dict) -> List[int]:
    """The M numbers the layers will have in this deck (those to be added numbered after
    the deck's), without changing it: for checking a pick before applying it."""
    from ..materials import matdb
    by_label = {(m.get("label") or "").strip().lower(): m["id"]
                for m in (model or {}).get("materials", []) if m.get("label")}
    used = {m["id"] for m in (model or {}).get("materials", [])}
    out, nxt = [], 1
    for L in layers(item):
        lib = matdb.get(L["material"]) or {}
        n = by_label.get(lib.get("name", "").replace("$", "").strip().lower())
        if n is None:
            while nxt in used:
                nxt += 1
            n = nxt
            used.add(n)
            by_label[lib.get("name", "").strip().lower()] = n
        out.append(n)
    return out


# ============================================================================ transmission
def transmission(item: dict, key: Optional[dict]):
    """[(particle, energies, transmission)] of the stack, exp(−Σ Σt,i tᵢ), from the
    xsdir's tables (neutron, photon: whichever all the layers have); [] without one. The
    layers' materials go through the deck machinery as M cards of a scratch deck."""
    import numpy as np

    from .. import deck
    from ..materials import matdb
    from ..nucdata import xsdir, xsview
    if not key or not layers(item):
        return []
    cards = []
    for k, L in enumerate(layers(item), 1):
        lib = matdb.get(L["material"])
        if lib is None:
            return []
        cards += deck.material_card(lib, k)
    text = "t\n1 0 -1\n\n1 so 1\n\nmode n p\n" + "\n".join(cards) + "\n"
    model = deck.parse(text)
    xs = xsview.effective(xsdir.load(key["path"]), model)
    out = []
    for particle in ("neutron", "photon"):
        sig = []
        for k, L in enumerate(layers(item), 1):
            m = next((x for x in model["materials"] if x["id"] == k), None)
            leaves, _ = xsview.constituents(m, model, xs)
            N = xsview.number_densities(leaves, -abs(float(L["density"])))
            c = (xsview.neutron_curves(leaves, N, xs) if particle == "neutron"
                 else xsview.photon_curves(m, model, leaves, N, xs))
            if c.macro is None or "total" not in c.macro:
                sig = None
                break
            sig.append((c.macro["energy"], c.macro["total"], float(L["thickness"])))
        if not sig:
            continue
        lo = max(float(E[0]) for E, _, _ in sig)
        hi = min(float(E[-1]) for E, _, _ in sig)
        if not hi > lo > 0:
            continue
        grid = np.unique(np.concatenate([E[(E >= lo) & (E <= hi)] for E, _, _ in sig]))
        tau = sum(t * np.interp(np.log(grid), np.log(E), S) for E, S, t in sig)
        out.append((particle, grid, np.exp(-tau)))
    return out
