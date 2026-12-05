"""One nuclide's nuclear data, for the Data tab (no Dash):

    states(n)              its ground state and isomers: excitation energy, spin and parity,
                           half-life, decay modes with Q (ENDF/B-VIII.0 decay sublibrary)
    decay_modes(n)         each mode's branching, daughter and Q; mean energies per decay
    neutron_reactions(n)   (n,γ), (n,2n), (n,p) …: residual, Q from AME2020 masses, threshold,
                           the residual's half-life, isomeric branching (ENDF MF9/MF10, or
                           none: all to the ground state) and the loaded table's σ
    reaction(text)         Q and threshold of any reaction written "Li-6(n,t)He-4" (the
                           residual may be left out) or "n + Li-6 -> H-3 + He-4"
    branching(n)           ENDF's isomeric branching of its reactions; gaps(n): reactions
                           to a residual with an isomer that ENDF gives no branching for
    fission_yields(n, at)  yields per incident energy (and spontaneous; interpolated at `at`)

Q = (Σ masses before − Σ masses after) c², atomic masses (the electrons balance), an isomer's
mass its ground state's plus its excitation energy. The lab threshold of an endothermic
reaction is −Q (Σ m before + Σ m after) / (2 m_target) (relativistic, exact).
"""
from __future__ import annotations

import gzip
import json
import math
import re
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

from ..source import decay

U_MEV = 931.49410242                 # MeV per u (CODATA 2018)
M_NEUTRON = 1.00866491595            # u
# light particles: (Z, A); "g" a photon
LIGHT = {"n": (0, 1), "p": (1, 1), "d": (1, 2), "t": (1, 3), "h": (2, 3), "a": (2, 4),
         "g": (0, 0)}
LIGHT_NAME = {"n": "n", "p": "p", "d": "d", "t": "t", "h": "³He", "a": "α", "g": "γ"}
ISOMER_MIN_HL = 60.0                 # s: shorter isomers don't matter for branching gaps
SHOWN_MTS = (102, 16, 17, 37, 4, 103, 104, 105, 106, 107, 28, 22, 32, 33, 108, 111, 112)


# ============================================================================ data
@lru_cache(maxsize=1)
def state_data() -> dict:
    """{nuclide: {e (eV above the ground state), j, p, q [[mode, Q eV, branching]], E
    [mean light, electromagnetic, heavy energy per decay, eV]}}."""
    path = decay.DATA / "states.json.gz"
    if not path.exists():
        return {}
    with gzip.open(path, "rt") as fh:
        return json.load(fh)["nuclides"]


@lru_cache(maxsize=1)
def spontaneous_yields() -> dict:
    path = decay.DATA / "yields.json.gz"
    if not path.exists():
        return {}
    with gzip.open(path, "rt") as fh:
        return json.load(fh).get("spontaneous", {})


@lru_cache(maxsize=1)
def _masses() -> Dict[Tuple[int, int], float]:
    from ..materials.matdb import isotope_masses
    return isotope_masses()


def za(n: str) -> Tuple[int, int, str]:
    """(Z, A, isomer suffix '' / 'm' / 'n') of a nuclide name."""
    Z, A = decay.nuclide_za(n)
    m = re.search(r"\d+([mn]\d?)$", n)
    return Z, A, (m.group(1) if m else "")


def name(Z: int, A: int, iso: str = "") -> str:
    from .elements import SYMBOLS
    return f"{SYMBOLS[Z]}-{A}{iso}"


def excitation(n: str) -> float:
    """eV above the ground state (0 for a ground state or one ENDF doesn't have)."""
    return float((state_data().get(n) or {}).get("e") or 0.0)


def mass(n_or_za, A: Optional[int] = None, e_ev: float = 0.0) -> Optional[float]:
    """Atomic mass (u) of a nuclide name, or of (Z, A) (+ an excitation in eV)."""
    if A is None:
        Z, A, _ = za(n_or_za)
        e_ev = excitation(n_or_za)
    else:
        Z = n_or_za
    if (Z, A) == (0, 1):
        return M_NEUTRON
    if (Z, A) == (0, 0):
        return 0.0
    m = _masses().get((Z, A))
    return None if m is None else m + e_ev * 1e-6 / U_MEV


def jp(j, p) -> str:
    """Spin and parity as written on a level scheme ('7/2−', '0+'); '?' when unknown."""
    if j is None:
        return "?"
    s = f"{int(round(2 * j))}/2" if abs(2 * j - round(2 * j)) < 1e-6 and round(2 * j) % 2 else \
        f"{int(round(j))}"
    return s + ("+" if (p or 1) > 0 else "−")


def hl_text(s: float) -> str:
    from ..materials.nuclide_chart import half_life_text
    if s is None or (isinstance(s, float) and math.isnan(s)):
        return "—"
    return half_life_text(s)


# ============================================================================ states, decay
def _family(n: str) -> List[str]:
    Z, A, _ = za(n)
    base = name(Z, A)
    out = [base] + [base + s for s in ("m", "n", "m3", "m4")
                    if base + s in decay.chain_data() or base + s in state_data()]
    return out


def states(n: str) -> List[dict]:
    """The ground state and isomers of n's (Z, A), lowest first: {name, e (keV), jp, hl,
    modes ('IT 99.5 %, α 0.46 %')}."""
    out = []
    for s in _family(n):
        st = state_data().get(s) or {}
        hl = decay.half_life(s)
        modes = ", ".join(f"{m} {_pct(br)}" for m, _q, br in st.get("q", [])) or (
            "stable" if not math.isfinite(hl) else "")
        out.append({"name": s, "e": float(st.get("e") or 0.0) / 1e3,
                    "jp": jp(st.get("j"), st.get("p")), "hl": hl, "modes": modes})
    return sorted(out, key=lambda r: r["e"])


def _pct(br: float) -> str:
    v = 100 * br
    return f"{v:.3g} %" if v >= 0.01 else f"{v:.2e} %"


_STEP = {"β-": (1, 0), "β+": (-1, 0), "EC": (-1, 0), "α": (-2, -4), "n": (0, -1),
         "p": (-1, -1), "IT": (0, 0)}


def daughter(n: str, mode: str) -> Optional[str]:
    """The daughter of a decay mode ('β- n' → Z+1, A−1); IT: the ground state (or the lower
    isomer); SF: none (its products are the yields)."""
    if "SF" in mode or mode == "?":
        return None
    Z, A, iso = za(n)
    toks = mode.replace("β+ & EC", "β+").split()
    if toks == ["IT"]:
        lower = {"m": "", "n": "m"}.get(iso, "")
        cand = name(Z, A, lower)
        return cand if cand in decay.chain_data() or not lower else name(Z, A)
    for t in toks:
        dz, da = _STEP.get(t, (0, 0))
        Z, A = Z + dz, A + da
    return name(Z, A) if Z >= 0 and A > 0 else None


def decay_modes(n: str) -> dict:
    """{hl, stable, modes [{mode, br, daughter, q (MeV)}], mean [light, em, heavy MeV]}."""
    st = state_data().get(n) or {}
    hl = decay.half_life(n)
    rows = [{"mode": m, "br": br, "daughter": daughter(n, m) or ("fission products"
                                                                 if "SF" in m else "—"),
             "q": q / 1e6} for m, q, br in st.get("q", [])]
    return {"hl": hl, "stable": not math.isfinite(hl), "modes": rows,
            "mean": [v / 1e6 for v in st.get("E", [0, 0, 0])]}


# ============================================================================ reactions
def q_value(before: List[str], after: List[str]) -> Optional[float]:
    """Q (MeV) of a reaction between nuclides / light particles (names or n p d t h a g)."""
    def m(x):
        if x in LIGHT:
            Z, A = LIGHT[x]
            return mass(Z, A) if A else 0.0
        return mass(x)
    mb, ma = [m(x) for x in before], [m(x) for x in after]
    if any(v is None for v in mb + ma):
        return None
    return (sum(mb) - sum(ma)) * U_MEV


def threshold(q: float, before: List[str], after: List[str]) -> float:
    """Lab-frame threshold (MeV) of the projectile (before[0]) on the target (before[1]): 0
    when exothermic."""
    if q is None or q >= 0:
        return 0.0
    def m(x):
        if x in LIGHT:
            Z, A = LIGHT[x]
            return (mass(Z, A) or 0.0) if A else 0.0
        return mass(x) or 0.0
    mi = sum(m(x) for x in before) * U_MEV
    mf = sum(m(x) for x in after) * U_MEV
    mt = m(before[1]) * U_MEV
    return -q * (mi + mf) / (2 * mt)


def _ejectiles(s: str) -> List[str]:
    """'2n' -> [n, n]; 'np' -> [n, p]; 'nα' / '3He' handled; 'g' / 'γ' -> photon."""
    s = s.replace("γ", "g").replace("α", "a").replace("3He", "h").replace("He3", "h")
    out, k = [], 0
    while k < len(s):
        mnum = re.match(r"(\d+)([npdthag])", s[k:])
        if mnum:
            out += [mnum.group(2)] * int(mnum.group(1))
            k += len(mnum.group(0))
            continue
        if s[k] in LIGHT:
            out.append(s[k])
            k += 1
            continue
        raise ValueError(f"can't read '{s}' (light particles: n p d t 3He α γ)")
    return out


def _part(tok: str) -> List[str]:
    tok = tok.strip()
    if not tok:
        return []
    try:
        return _ejectiles(tok)
    except ValueError:
        n = decay.nuclide(tok)
        if not n:
            raise ValueError(f"'{tok}' isn't a nuclide or a light particle") from None
        return [n]


def _balance(before: List[str], after: List[str]) -> Tuple[int, int]:
    def zs(x):
        return LIGHT[x] if x in LIGHT else za(x)[:2]
    return (sum(zs(x)[0] for x in before) - sum(zs(x)[0] for x in after),
            sum(zs(x)[1] for x in before) - sum(zs(x)[1] for x in after))


def reaction(text: str) -> dict:
    """A reaction written 'Li-6(n,t)He-4', 'U-238(n,γ)' (residual worked out) or
    'n + Li-6 -> t + He-4': {before, after, q (MeV), threshold (MeV), text}."""
    t = text.strip()
    m = re.fullmatch(r"([A-Za-z]{1,2}-?\d+[mn]?\d?)\s*\(\s*([^,]+?)\s*,\s*([^)]+?)\s*\)\s*"
                     r"([A-Za-z]{1,2}-?\d+[mn]?\d?)?", t)
    if m:
        target = decay.nuclide(m.group(1))
        if not target:
            raise ValueError(f"'{m.group(1)}' isn't a nuclide")
        before = _part(m.group(2)) + [target]
        after = _part(m.group(3))
        if m.group(4):
            after += _part(m.group(4))
        else:
            dz, da = _balance(before, after)
            if dz < 0 or da <= 0 or da < dz:
                raise ValueError("no residual nucleus balances that")
            if (dz, da) != (0, 0):
                after.append(name(dz, da) if dz > 0 else "n")
        before = [before[0]] + before[1:]
    elif "->" in t or "→" in t:
        lhs, rhs = re.split(r"->|→", t, maxsplit=1)
        before = [x for tok in lhs.split("+") for x in _part(tok)]
        after = [x for tok in rhs.split("+") for x in _part(tok)]
        # the projectile first, then the target (the heavier)
        before = sorted(before, key=lambda x: (mass(*LIGHT[x]) or 0) if x in LIGHT
                        else (mass(x) or 0))
    else:
        raise ValueError("write it as Li-6(n,t)He-4, U-238(n,γ) or n + Li-6 -> t + He-4")
    dz, da = _balance(before, after)
    if (dz, da) != (0, 0):
        raise ValueError(f"charge or nucleons don't balance (ΔZ = {dz}, ΔA = {da})")
    q = q_value(before, after)
    if q is None:
        raise ValueError("no mass for one of them (AME2020)")
    th = threshold(q, before, after) if len(before) == 2 else 0.0
    show = lambda xs: " + ".join(LIGHT_NAME.get(x, x) for x in xs)    # noqa: E731
    return {"before": before, "after": after, "q": q, "threshold": th,
            "text": f"{show(before)} → {show(after)}"}


def _sigma(n: str, xs_dir) -> Tuple[Optional[set], Dict[int, Tuple[float, float]]]:
    """(the MTs of n's neutron table, {mt: (σ thermal, σ 14 MeV) b}) from the loaded xsdir."""
    if xs_dir is None:
        return None, {}
    Z, A, iso = za(n)
    cand = xs_dir.candidates(Z * 1000 + A + {"": 0, "m": 400, "n": 500}.get(iso, 400), ("c",))
    if not cand:
        return None, {}
    from . import ace
    t = cand[0]
    try:
        tab = ace.read(str(xs_dir.file_path(t)), t.address, t.name)
    except (OSError, ValueError):
        return None, {}
    mts = set(ace.reaction_mts(tab))
    return mts, _sigmas(tab)


def _sigmas(tab) -> Dict[int, Tuple[float, float]]:
    import numpy as np
    from . import ace
    n = int(tab.nxs[3])
    E = tab.block(int(tab.jxs[1]), n)
    sig = ace._sig(tab, n)
    out = {}
    for mt, s in sig.items():
        out[mt] = tuple(float(np.interp(e, E, s, left=0.0, right=0.0)) for e in (2.53e-8, 14.0))
    return out


def neutron_reactions(n: str, xs_dir=None) -> List[dict]:
    """n's neutron reactions (the common ones, and any its table has): {mt, reaction,
    product, q, threshold, product_hl, isomers, in_table, s_th, s_14}."""
    from bateman.reactions import CHANNELS
    mts_table, sig = _sigma(n, xs_dir)
    gnds = _gnds(n)
    out = []
    wanted = list(SHOWN_MTS) + sorted((mts_table or set()) - set(SHOWN_MTS))
    br = decay.branching_data().get(n, {})
    for mt in wanted:
        ch = CHANNELS.get(mt)
        if ch is None or mt == 18:
            continue
        try:
            res = _ours(ch.residual(gnds))
        except ValueError:
            continue
        ej = list(ch.ejectiles) or ["g"]
        if mt == 4:
            res, ej = n, ["n"]
        before, after = ["n", n], ej + [res]
        q = 0.0 if mt == 4 else q_value(before, after)
        if q is None:
            continue
        iso = _isomers(res)
        if mt == 4:
            iso = _isomers(name(*za(n)[:2]))
        if str(mt) in br:
            to = br[str(mt)]["to"]
            what = "ENDF: " + ", ".join(sorted(to))
        elif iso:
            what = "none in ENDF (all to ground)"
        else:
            what = ""
        if mt == 4 and not str(mt) in br:
            continue                                       # (n,n') leaves it as it is
        out.append({"mt": mt, "reaction": _label(ch.label), "product": res, "q": q,
                    "threshold": threshold(q, before, after),
                    "product_hl": decay.half_life(res), "isomers": what,
                    "in_table": None if mts_table is None else mt in mts_table,
                    "s_th": sig.get(mt, (None, None))[0], "s_14": sig.get(mt, (None, None))[1]})
    if mts_table and (18 in mts_table or 19 in mts_table):
        out.append({"mt": 18, "reaction": "(n,f)", "product": "fission products", "q": None,
                    "threshold": None, "product_hl": None, "isomers": "",
                    "in_table": True, "s_th": sig.get(18, (None, None))[0],
                    "s_14": sig.get(18, (None, None))[1]})
    return out


def _label(lab: str) -> str:
    return lab.replace("gamma", "γ").replace("(n,a)", "(n,α)").replace("na)", "nα)") \
        .replace("2a)", "2α)").replace("3a)", "3α)").replace("pa)", "pα)")


def _gnds(n: str) -> str:
    Z, A, iso = za(n)
    from .elements import SYMBOLS
    return f"{SYMBOLS[Z]}{A}" + {"": "", "m": "_m1", "n": "_m2"}.get(iso, "")


def _ours(g: str) -> str:
    return decay._ours(g)


def _isomers(ground: str, min_hl: float = ISOMER_MIN_HL) -> List[str]:
    """The isomers of a ground state with decay data, half-life ≥ ``min_hl`` s."""
    out = []
    for s in ("m", "n"):
        hl = decay.chain_data().get(ground + s, {}).get("hl")
        if hl is not None and (not math.isfinite(hl) or hl >= min_hl):
            out.append(ground + s)
    return out


# ============================================================================ branching
def branching(n: str) -> Dict[int, dict]:
    """ENDF's isomeric branching of n's reactions: {mt: {E (eV), to {product: fractions}}}."""
    return {int(k): v for k, v in decay.branching_data().get(n, {}).items()}


GAP_MTS = (102, 16, 103, 107, 28, 17)


def gaps(n: str) -> List[dict]:
    """n's reactions (capture, (n,2n), (n,p), (n,α), (n,np), (n,3n)) whose residual has an
    isomer living ≥ a minute that ENDF/B-VIII.0 gives no branching for: everything goes to
    the ground state. [{mt, reaction, residual, isomers}]."""
    from bateman.reactions import CHANNELS
    have = decay.branching_data().get(n, {})
    out = []
    for mt in GAP_MTS:
        if str(mt) in have:
            continue
        ch = CHANNELS.get(mt)
        try:
            res = _ours(ch.residual(_gnds(n)))
        except (ValueError, AttributeError):
            continue
        iso = _isomers(res)
        if iso:
            out.append({"mt": mt, "reaction": _label(ch.label), "residual": res,
                        "isomers": iso})
    return out


def gap_text(nuclides) -> str:
    """One line naming the isomers ENDF gives no branching to, for these nuclides."""
    parts = []
    for n in nuclides:
        for g in gaps(n):
            parts.append(f"{n} {g['reaction']} → {', '.join(g['isomers'])}")
    if not parts:
        return ""
    return ("No isomeric branching in ENDF/B-VIII.0 (all to the ground state): "
            + "; ".join(parts[:8]) + (f"; and {len(parts) - 8} more" if len(parts) > 8 else ""))


# ============================================================================ fission yields
def fission_yields(n: str, at=()) -> Optional[dict]:
    """{sets: [{label, E (eV; None: spontaneous), interp, ind, cum, chain}]} for a nuclide
    with neutron-induced or spontaneous yields, else None. ind / cum: {product: yield per
    fission}; chain: {A: Σ independent yields of that A}. ``at``: incident energies (eV)
    to interpolate the neutron-induced yields at, linearly in energy between the two
    tabulated energies around it (held at the end ones outside them)."""
    d = decay.yield_data().get(n)
    sets = []
    if d:
        for k, e in enumerate(d["energies"]):
            sets.append({"label": _energy_label(e), "E": e, "interp": False,
                         "ind": d["independent"][k], "cum": d["cumulative"][k]})
        tab = list(sets)
        for E in at:
            sets.append({"label": _energy_label(E) + " (interp.)", "E": float(E),
                         "interp": True, **_interpolate(tab, float(E))})
    s = spontaneous_yields().get(n)
    if s:
        for k, _e in enumerate(s["energies"]):
            sets.append({"label": "spontaneous", "E": None, "interp": False,
                         "ind": s["independent"][k], "cum": s["cumulative"][k]})
    if not sets:
        return None
    for st in sets:
        by: Dict[int, float] = {}
        for p, y in st["ind"].items():
            A = za(p)[1]
            by[A] = by.get(A, 0.0) + y
        st["chain"] = dict(sorted(by.items()))
    return {"sets": sets}


def _interpolate(tab: list, E: float) -> dict:
    """ind / cum at E, linear in energy between the tabulated sets around it."""
    tab = sorted(tab, key=lambda t: t["E"])
    if E <= tab[0]["E"] or len(tab) == 1:
        return {"ind": dict(tab[0]["ind"]), "cum": dict(tab[0]["cum"])}
    if E >= tab[-1]["E"]:
        return {"ind": dict(tab[-1]["ind"]), "cum": dict(tab[-1]["cum"])}
    k = next(i for i in range(1, len(tab)) if tab[i]["E"] >= E)
    lo, hi = tab[k - 1], tab[k]
    w = (E - lo["E"]) / (hi["E"] - lo["E"])
    out = {}
    for key in ("ind", "cum"):
        a, b = lo[key], hi[key]
        out[key] = {p: (1 - w) * a.get(p, 0.0) + w * b.get(p, 0.0) for p in set(a) | set(b)}
    return out


def _energy_label(e: float) -> str:
    if e < 0.1:
        return "thermal" if abs(e - 0.0253) < 1e-3 else f"{e:g} eV"
    if e < 1e3:
        return f"{e:g} eV"
    if e < 1e6:
        return f"{e / 1e3:g} keV"
    return f"{e / 1e6:g} MeV"


def fissioners() -> List[str]:
    """Every nuclide with fission yields (neutron-induced or spontaneous)."""
    return sorted(set(decay.yield_data()) | set(spontaneous_yields()),
                  key=lambda n: za(n)[:2])
