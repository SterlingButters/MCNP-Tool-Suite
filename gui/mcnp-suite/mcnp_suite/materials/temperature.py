"""A material at a temperature between the library temperatures, by stochastic mixing
(a "pseudo-material"): each nuclide is listed twice, at the library temperatures just
below and just above, its fraction split between the two (MCNP manual §5.6.2.4, MT0).

The split is linear in √T (Conlin, Brown & Mosteller, "Temperature Corrections in MCNP for
Calculating the Doppler Defect", LA-UR-05-6225, 2005):

    f_low = (√T_high − √T) / (√T_high − √T_low),     f_high = 1 − f_low

(the manual's own example splits linearly in T; Doppler broadening widens resonances as
√T, which is why √T is used.) Outside the libraries' range the nearest table is used
alone. S(α,β) tables are mixed the same way when the xsdir lists the family at several
temperatures, the pairs written on MT0 so each S(α,β) table acts on its own temperature's
nuclide; without an xsdir the base's MT is kept, with a note.

    temps_for(za, suffix, xs) -> {suffix: K}
    weights(T, temps) -> [(suffix, w)]
    mixed(record, T, xs, nlib) -> (tokens, notes)
    ensure(text, mat, T, xs) -> (text, number)     write (or rewrite) "m{mat} at T K"
    prune(text) -> text                            drop the ones no cell uses
    KT(T) -> kT in MeV (for TMP)
"""
from __future__ import annotations

import math
import re
from typing import Dict, List, Optional, Tuple

from ..deck import cardio, edit, syntax
from ..deck.model import material_cards

K_MEV = 8.617333262e-11                      # Boltzmann constant, MeV/K
HEAD = re.compile(r"^c ---- m(\d+): m(\d+) at ([0-9.eE+-]+) K\b", re.I)
# LANL's libraries (ENDF/B-VII.1 endf71x, ENDF/B-VIII.0 Lib80x), used when no xsdir is
# loaded: library -> temperature (K)
KNOWN = {"80c": 293.6, "81c": 600.0, "82c": 900.0, "83c": 1200.0, "84c": 2500.0,
         "85c": 0.1, "86c": 250.0,
         "00c": 293.6, "01c": 600.0, "02c": 900.0, "03c": 1200.0, "04c": 2500.0,
         "05c": 0.1, "06c": 250.0}


_XSDIR = {"path": None}


def use_xsdir(path: Optional[str]) -> None:
    """The xsdir loaded in Materials › Nuclear data: what library temperatures and S(α,β)
    tables are looked up in when no xsdir is passed."""
    _XSDIR["path"] = path or None


def _xs(xs):
    if xs is not None or not _XSDIR["path"]:
        return xs
    try:
        from ..nucdata import xsdir
        return xsdir.load(_XSDIR["path"])
    except OSError:
        return None


def KT(T: float) -> float:
    """kT (MeV) for a temperature in kelvin: what TMP takes."""
    return K_MEV * float(T)


def _family(suffix: str) -> Optional[str]:
    m = re.fullmatch(r"(\d)\d([a-z])", (suffix or "").lower())
    return f"{m.group(1)}{m.group(2)}" if m else None


def temps_for(za, suffix: str, xs=None) -> Dict[str, float]:
    """The library temperatures a nuclide has in ``suffix``'s family (e.g. 80c → 80c–86c):
    from the xsdir when given, else LANL's usual set."""
    fam = _family(suffix)
    if fam is None:
        return {}
    if xs is not None:
        out = {}
        for t in xs.candidates(str(za), fam[1]):
            lib = t.lib.lower()
            if _family(lib) == fam and t.temperature_K:
                out.setdefault(lib, t.temperature_K)
        if out:
            return out
    return {s: k for s, k in KNOWN.items() if _family(s) == fam}


def weights(T: float, temps: Dict[str, float]) -> List[Tuple[str, float]]:
    """[(suffix, weight)]: the two tables around T split in √T (one table at or beyond an
    end of the range)."""
    if not temps:
        return []
    order = sorted(temps.items(), key=lambda kv: kv[1])
    if T <= order[0][1]:
        return [(order[0][0], 1.0)]
    if T >= order[-1][1]:
        return [(order[-1][0], 1.0)]
    for (s0, t0), (s1, t1) in zip(order, order[1:]):
        if t0 <= T <= t1:
            if math.isclose(T, t0, rel_tol=1e-6):
                return [(s0, 1.0)]
            if math.isclose(T, t1, rel_tol=1e-6):
                return [(s1, 1.0)]
            f0 = (math.sqrt(t1) - math.sqrt(T)) / (math.sqrt(t1) - math.sqrt(t0))
            return [(s0, f0), (s1, 1.0 - f0)]
    return [(order[-1][0], 1.0)]


def mixed(record: dict, T: float, xs=None, nlib: Optional[str] = None):
    """(the M card's items for ``record`` at T, [notes]). Nuclides with no library at other
    temperatures keep their table."""
    items, notes = [], []
    default = (record["keywords"].get("NLIB") or nlib or "80c").lower()
    for c in record["components"]:
        suffix = c["suffix"] or default
        temps = temps_for(c["za"], suffix, xs)
        w = weights(T, temps) if temps else []
        if not w:
            items.append(f"{c['target']}.{suffix} {c['fraction']:.6g}")
            notes.append(f"{c['target']}.{suffix}: no other temperatures known; kept")
            continue
        lo, hi = min(temps.values()), max(temps.values())
        if not lo <= T <= hi:
            notes.append(f"{c['target']}: {T:g} K outside {lo:g}-{hi:g} K; nearest used")
        for s, f in w:
            items.append(f"{c['target']}.{s} {c['fraction'] * f:.6g}")
    for k, v in record["keywords"].items():
        if k != "NLIB":
            items.append(f"{k}={v}")
    return items, notes


def _sab(tokens: List[str], T: float, xs=None):
    """(MT items, MT0 pairs [(sab, its temperature's suffix)], notes) for the base's S(α,β)
    tables at T."""
    if xs is None:
        return tokens, [], ["S(a,b) tables kept as the base's (no xsdir to find others)"]
    out, pairs, notes = [], [], []
    for tok in tokens:
        name, _, lib = tok.partition(".")
        fam = [t for t in xs.candidates(name.lower(), "t") if t.temperature_K]
        if len(fam) < 2:
            out.append(tok)
            notes.append(f"{tok}: one temperature only; kept")
            continue
        temps = {}
        for t in fam:
            temps.setdefault(t.lib, t.temperature_K)
        for s, _w in weights(T, temps):
            out.append(f"{name}.{s}")
            pairs.append((f"{name}.{s}", temps[s]))
    return out, pairs, notes


def _find(text: str, mat: int, T: float) -> Optional[int]:
    for ln in (text or "").splitlines():
        m = HEAD.match(ln.strip())
        if m and int(m.group(2)) == mat and math.isclose(float(m.group(3)), T, rel_tol=1e-9):
            return int(m.group(1))
    return None


def derived(text: str) -> Dict[int, Tuple[int, float]]:
    """{material: (base material, T)} for the deck's temperature copies."""
    out = {}
    for ln in (text or "").splitlines():
        m = HEAD.match(ln.strip())
        if m:
            out[int(m.group(1))] = (int(m.group(2)), float(m.group(3)))
    return out


def ensure(text: str, mat: int, T: float, xs=None) -> Tuple[str, int]:
    """The deck with material ``mat`` at ``T`` K written (rewritten from ``mat`` if it
    exists: the base may have changed), and its number."""
    xs = _xs(xs)
    _, mats = material_cards(text)
    if mat not in mats:
        raise ValueError(f"material {mat} isn't in the deck")
    rec = mats[mat][1]
    items, notes = mixed(rec, T, xs)
    sab = cardio.get(text, f"MT{mat}")
    pairs = []
    if sab:
        mt_items, pairs, n2 = _sab(sab, T, xs)
        notes += n2
    n = _find(text, mat, T)
    if n is None:
        n = edit.next_material_number(text)
    head = [f"c ---- m{n}: m{mat} at {T:g} K (stochastic mixing, weights linear in "
            f"sqrt(T))"] + [f"c      {x}"[:syntax.WIDTH] for x in notes]
    card = head + syntax.wrap(f"M{n}", items)
    text, was = _drop_material(text, n, keep_mt=True)
    b = syntax.ensure_data_block(text)
    cards = syntax.cards(b.lines, *b.data)
    if was is not None:                          # rewritten where it was
        at = was
    else:                                        # new: after its base (and the base's MT)
        after = next((c for c in cards if c.name == "M" and c.number == mat), None)
        at = (after.end + 1) if after else b.data[1]
        k = next((c for c in cards if c.name.upper() == "MT" and c.number == mat), None)
        if k is not None and k.start >= at:
            at = k.end + 1
        while at < b.data[1] and HEAD.match(b.lines[at].strip()):   # after earlier copies
            nxt = next((c for c in cards if c.start > at), None)
            if nxt is None or nxt.name.upper() not in ("M", "MT"):
                break
            at = nxt.end + 1
            k = next((c for c in cards if c.start == at and c.name.upper() == "MT"), None)
            if k is not None:
                at = k.end + 1
    text = syntax.splice(b, at, card)
    if sab:
        text = cardio.put(text, f"MT{n}", mt_items, after=[f"M{n}"])
        if pairs:
            text = _mt0(text, mat, n, pairs, rec, T, xs)
    return text, n


def _mt0(text, mat, n, pairs, rec, T, xs):
    """MT0: each S(α,β) table paired with the nuclide table at the same temperature."""
    have = cardio.get(text, "MT0") or []
    keep = list(zip(have[0::2], have[1::2]))
    bound = []
    from ..nucdata import thermal
    for sab, tk in pairs:
        za = thermal.bound(sab.split(".")[0])
        if za is None:
            continue
        comp = next((c for c in rec["components"] if c["za"] == za), None)
        if comp is None:
            continue
        suffix = comp["suffix"] or (rec["keywords"].get("NLIB") or "80c")
        temps = temps_for(za, suffix, xs)
        near = min(temps.items(), key=lambda kv: abs(kv[1] - tk))[0] if temps else suffix
        bound.append((sab, f"{comp['target']}.{near}"))
    for p in bound:
        if p not in keep:
            keep.append(p)
    return cardio.put(text, "MT0", [x for p in keep for x in p]) if keep else text


def _drop_material(text: str, n: int, keep_mt: bool = False):
    """M{n} and MT{n} out, with the header comments above M{n}; with ``keep_mt`` MT{n}
    stays and (text, the line M{n} started at or None) is returned."""
    b = syntax.blocks(text)
    if b.data is None:
        return (text, None) if keep_mt else text
    lines = list(b.lines)
    drop = []
    names = ("M",) if keep_mt else ("M", "MT")
    for c in syntax.cards(lines, *b.data):
        if c.number == n and c.name.upper() in names:
            a = c.start
            while a > 0 and syntax.COMMENT.match(lines[a - 1]) and (
                    HEAD.match(lines[a - 1].strip()) or lines[a - 1].startswith("c      ")):
                a -= 1
            drop.append((a, c.end))
    for a, z in sorted(drop, reverse=True):
        del lines[a:z + 1]
    out = "\n".join(lines)
    return (out, drop[0][0] if drop else None) if keep_mt else out


def prune(text: str) -> str:
    """Temperature copies no cell uses taken out (and their MT0 pairs)."""
    from .. import deck
    used = {c["mat"] for c in deck.parse(text)["cells"]}
    for n in derived(text):
        if n not in used:
            text = _drop_material(text, n)
    return text
