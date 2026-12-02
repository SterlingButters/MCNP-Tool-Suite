"""Source distributions (SI / SP / SB) as recipes: how the values come about, so a
distribution can be edited again, saved to the library and written to any deck.

A recipe has three parts:

SI   the variable's values: ``typed`` (a column, pasted or typed), ``spaced`` (from, to,
     count, linear or log; written out or with MCNP's ``i`` / ``ilog`` shortcut), or
     ``none`` (an MCNP function on SP needs no SI). The SI option: H (histogram bin
     edges), A (density at points), L (discrete values).
SP   the probabilities: ``typed``, ``uniform``, ``equation`` (a density p(x) from the
     equation editor: H integrates it over each bin, A and L take its values at the
     points), or ``function`` (one of MCNP's own, Table 5.15: written as SP −f a b).
SB   the bias, optional: ``typed``, ``equation`` or ``function`` (−21 / −31 only).

Whatever the parts, what is written is normalized (H and L sum to 1, A integrates to 1)
and is drawn the same way (``curves``).

    build(recipe) -> Built (si_opt, si, si_tokens, sp, sp_fn, sb, sb_fn, notes)
    cards(built, n, name) -> [SC n, SI n, SP n, SB n] lines
    from_deck(text, n) -> recipe (typed) or None
    write(text, n, lines) -> text
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import equations
from .functions import FUNCTIONS, BuiltIn

# MCNP's built-in densities (Table 5.15): (label, variables, parameters with defaults,
# the density as an equation for the editor's presets)
# equation presets: MCNP's own first, then a few common shapes
PRESETS = [(f"{v[0]} (SP {k})", v[3], v[4], dict(v[2])) for k, v in FUNCTIONS.items()] + [
    ("Uniform", r"1", "x", {}),
    ("Linear", r"x", "x", {}),
    ("Cosine (μ)", r"\mu", "mu", {}),
    ("Exponential attenuation", r"e^{-x/\lambda}", "x", {"lambda": 1.0}),
    ("Planck (photon energy, kT)", r"\frac{E^2}{e^{E/T}-1}", "E", {"T": 0.01}),
    ("Lorentzian", r"\frac{1}{1+\left(\frac{x-b}{a}\right)^2}", "x", {"a": 1.0, "b": 0.0}),
]
BINS_PER_QUAD = 8                                  # sub-intervals per bin when integrating
GAUSS = np.polynomial.legendre.leggauss(8)


class DistError(ValueError):
    pass


@dataclass
class Built:
    si_opt: str = "H"
    si: List[float] = field(default_factory=list)
    si_tokens: List[str] = field(default_factory=list)
    sp: Optional[List[float]] = None
    sp_fn: Optional[Tuple[int, List[float]]] = None
    sb: Optional[List[float]] = None
    sb_fn: Optional[Tuple[int, List[float]]] = None
    notes: List[str] = field(default_factory=list)


def blank() -> dict:
    """A new distribution's recipe (a Watt spectrum on 50 bins to 20 MeV)."""
    return {"si_from": "spaced", "si_opt": "H", "si_values": [], "lo": 0.0, "hi": 20.0,
            "count": 50, "spacing": "lin", "shortcut": False,
            "sp_from": "equation", "sp_values": [], "latex": FUNCTIONS[-3][3], "var": "E",
            "params": dict(FUNCTIONS[-3][2]), "fn": -3, "fn_params": [0.965, 2.29],
            "sb_from": "none", "sb_values": [], "sb_latex": "", "sb_var": "E",
            "sb_params": {}, "sb_fn": -21, "sb_fn_params": [1.0]}


# ============================================================================ building
def _floats(vals, what) -> List[float]:
    out = []
    for v in vals or []:
        if v in (None, ""):
            continue
        try:
            out.append(float(v))
        except (TypeError, ValueError):
            raise DistError(f"{what}: '{v}' is not a number") from None
    return out


def si_values(r: dict) -> Tuple[List[float], List[str], List[str]]:
    """(values, the tokens written on SI, notes)."""
    if r.get("si_from") == "none":
        return [], [], []
    if r.get("si_from") == "typed":
        v = _floats(r.get("si_values"), "SI")
        toks = [fmt_number(x) for x in v]
    else:
        lo, hi, n = float(r.get("lo") or 0), float(r.get("hi") or 0), int(r.get("count") or 0)
        if n < 1:
            raise DistError("give at least one bin (count ≥ 1)")
        if not hi > lo:
            raise DistError("'to' must be above 'from'")
        npts = n + 1 if r.get("si_opt", "H") == "H" else max(n, 2)
        if r.get("spacing") == "log":
            if lo <= 0:
                raise DistError("log spacing starts above 0")
            v = list(np.logspace(math.log10(lo), math.log10(hi), npts))
        else:
            v = list(np.linspace(lo, hi, npts))
        v = [float(fmt_number(x)) for x in v]
        if r.get("shortcut") and npts > 2:
            toks = [fmt_number(lo), f"{npts - 2}{'ilog' if r.get('spacing') == 'log' else 'i'}", fmt_number(hi)]
        else:
            toks = [fmt_number(x) for x in v]
    if len(v) < (2 if r.get("si_opt", "H") in ("H", "A") else 1):
        raise DistError("SI needs at least two values" if r.get("si_opt", "H") != "L"
                        else "SI needs a value")
    if r.get("si_opt", "H") in ("H", "A") and any(b <= a for a, b in zip(v, v[1:])):
        raise DistError("SI values must increase")
    return v, toks, []


def fmt_number(x: float) -> str:
    """A number for a card (6 significant digits, no '-0')."""
    s = f"{float(x):.6g}"
    return "0" if s == "-0" else s


def _equation(latex: str, var: str, params: Dict[str, float]):
    eq = equations.parse(latex)
    var = (var or "").strip()
    missing = sorted(eq.names - set(params) - {var})
    if missing:
        raise DistError(f"no value for {', '.join(missing)} (give it under Parameters, or "
                        f"make it the variable)")
    vals = {k: float(v) for k, v in params.items() if k in eq.names}

    def f(x):
        y = np.asarray(eq(**vals, **{var: np.asarray(x, float)}), float)
        return np.broadcast_to(y, np.shape(x)).astype(float)
    return f


def _integrate(f, a: float, b: float) -> float:
    edges = np.linspace(a, b, BINS_PER_QUAD + 1)
    x, w = GAUSS
    tot = 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        xs = 0.5 * (hi - lo) * x + 0.5 * (hi + lo)
        tot += 0.5 * (hi - lo) * float(np.dot(w, f(xs)))
    return tot


def _probabilities(kind, si_opt, si, latex, var, params, values, what) -> List[float]:
    if kind == "typed":
        p = _floats(values, what)
        need = len(si)
        if si_opt == "H" and len(p) == need - 1:
            p = [0.0] + p                              # the leading 0 can be left off
        if len(p) != need:
            raise DistError(f"{what} has {len(p)} values for {need} SI values")
    elif kind == "uniform":
        if si_opt == "H":
            p = [0.0] + [b - a for a, b in zip(si, si[1:])]
        else:
            p = [1.0] * len(si)
    else:
        f = _equation(latex, var, params or {})
        if si_opt == "H":
            p = [0.0] + [_integrate(f, a, b) for a, b in zip(si, si[1:])]
        else:
            p = [float(y) for y in f(np.asarray(si, float))]
    if any(not np.isfinite(x) for x in p):
        raise DistError(f"{what}: the equation is not finite on the SI range")
    if any(x < 0 for x in p):
        k = next(i for i, x in enumerate(p) if x < 0)
        raise DistError(f"{what} is negative at {si[k]:g}")
    return _normalize(p, si, si_opt, what)


def _normalize(p, si, si_opt, what) -> List[float]:
    if si_opt == "A":
        tot = float(np.trapezoid(p, si))
    else:
        tot = float(sum(p))
    if not tot > 0:
        raise DistError(f"{what} is zero everywhere")
    return [float(fmt_number(x / tot)) for x in p]


def build(r: dict) -> Built:
    """A recipe made into SI / SP / SB values, as MCNP will read them."""
    out = Built(si_opt=(r.get("si_opt") or "H").upper())
    out.si, out.si_tokens, out.notes = si_values(r)
    sp_from = r.get("sp_from") or "typed"
    if sp_from == "function":
        f = int(r.get("fn") or -3)
        if f not in FUNCTIONS:
            raise DistError(f"SP {f} is not one of MCNP's functions")
        params = _floats(r.get("fn_params"), f"SP {f}")
        out.sp_fn = (f, params)
        if out.si and out.si_opt != "H":
            raise DistError("an MCNP function on SP takes SI H bins (they truncate it)")
    else:
        if not out.si:
            raise DistError("SI values are needed (only an MCNP function goes without)")
        out.sp = _probabilities(sp_from, out.si_opt, out.si, r.get("latex"), r.get("var"),
                                r.get("params"), r.get("sp_values"), "SP")
    sb_from = r.get("sb_from") or "none"
    if sb_from == "function":
        f = int(r.get("sb_fn") or -21)
        if f not in (-21, -31):
            raise DistError("SB takes only the functions −21 and −31")
        if out.sp_fn and out.sp_fn[0] != f:
            raise DistError(f"SB {f} needs the same function on SP")
        out.sb_fn = (f, _floats(r.get("sb_fn_params"), f"SB {f}"))
    elif sb_from != "none":
        if out.sp_fn and not out.si:
            raise DistError("an SB table needs SI bins")
        out.sb = _probabilities(sb_from, out.si_opt, out.si, r.get("sb_latex"),
                                r.get("sb_var"), r.get("sb_params"), r.get("sb_values"), "SB")
    return out


# ============================================================================ the deck
def cards(b: Built, n: int, name: str = "") -> List[str]:
    """SC (the name), SI, SP and SB lines for distribution n."""
    from ..deck import syntax
    lines = []
    if name:
        lines.append(f"SC{n} {name}"[:128])
    if b.si_tokens:
        lines += syntax.wrap(f"SI{n}", [b.si_opt] + b.si_tokens)
    if b.sp_fn:
        lines += syntax.wrap(f"SP{n}", [str(b.sp_fn[0])] + [fmt_number(x) for x in b.sp_fn[1]])
    elif b.sp is not None:
        lines += syntax.wrap(f"SP{n}", ["D"] + [fmt_number(x) for x in b.sp])
    if b.sb_fn:
        lines += syntax.wrap(f"SB{n}", [str(b.sb_fn[0])] + [fmt_number(x) for x in b.sb_fn[1]])
    elif b.sb is not None:
        lines += syntax.wrap(f"SB{n}", ["D"] + [fmt_number(x) for x in b.sb])
    return lines


DIST_CARDS = ("SC", "SI", "SP", "SB")


def write(text: str, n: int, lines: List[str]) -> str:
    """The deck with distribution n's SC / SI / SP / SB cards replaced by ``lines`` (its DS
    card is kept); a new one goes after the SDEF card's distributions."""
    from .. import deck
    b = deck.syntax.ensure_data_block(text)
    cards_ = deck.syntax.cards(b.lines, *b.data)
    mine = [c for c in cards_ if c.name in DIST_CARDS and c.number == n and not c.particles]
    if mine:
        at = mine[0].start
        drop = sorted({i for c in mine for i in range(c.start, c.end + 1)})
        lines_ = list(b.lines)
        for i in reversed(drop):
            del lines_[i]
        at -= sum(1 for i in drop if i < at)
        lines_[at:at] = lines
        return "\n".join(lines_)
    near = [c for c in cards_ if c.name in DIST_CARDS + ("DS", "SDEF")]
    at = near[-1].end + 1 if near else b.data[1]
    return deck.syntax.splice(b, at, lines)


def remove(text: str, n: int) -> str:
    """The deck without distribution ``n``'s SI / SP / SB / DS cards."""
    from .. import deck
    b = deck.syntax.blocks(text)
    if b.data is None:
        return text
    drop = sorted({i for c in deck.syntax.cards(b.lines, *b.data)
                   if c.name in DIST_CARDS + ("DS",) and c.number == n and not c.particles
                   for i in range(c.start, c.end + 1)})
    lines = [ln for i, ln in enumerate(b.lines) if i not in set(drop)]
    return "\n".join(lines)


def free_number(text: str) -> int:
    """The lowest distribution number the deck doesn't use."""
    from . import sdef
    used = set(sdef.read(text or "").dists) | {int(m.group(1)) for m in re.finditer(
        r"(?i)\bd(\d+)\b", text or "")}
    return next(k for k in range(1, 1000) if k not in used)


def deck_names(text: str) -> Dict[int, str]:
    """Distribution names from SC cards."""
    out = {}
    for m in re.finditer(r"(?im)^ {0,4}sc(\d+)\s+(.*)$", text or ""):
        out[int(m.group(1))] = m.group(2).split("$")[0].strip()
    return out


def from_deck(text: str, n: int) -> Optional[dict]:
    """A deck distribution as a typed recipe (None when it can't be edited here: SI S,
    or SP V / W)."""
    from . import sdef
    src = sdef.read(text or "")
    d = src.dists.get(n)
    if d is None:
        return None
    r = blank()
    if d.si_opt == "S" or d.sp_opt in ("V", "W") or d.sp_opt == "C" or d.sb_opt == "C":
        return None
    try:
        si = [float(x) for x in d.si] if d.has_si else []
    except ValueError:
        return None                                 # cells, paths, particles: not numbers
    r.update(si_from="typed" if si else "none", si_opt=d.si_opt or "H",
             si_values=[fmt_number(x) for x in si])
    if d.sp_fn:
        r.update(sp_from="function", fn=d.sp_fn[0], fn_params=list(d.sp_fn[1]))
    else:
        r.update(sp_from="typed", sp_values=[fmt_number(x) for x in (d.sp or [])])
    if d.sb_fn:
        r.update(sb_from="function", sb_fn=d.sb_fn[0], sb_fn_params=list(d.sb_fn[1]))
    elif d.sb is not None:
        r.update(sb_from="typed", sb_values=[fmt_number(x) for x in d.sb])
    else:
        r.update(sb_from="none")
    return r


# ============================================================================ drawing
def curves(b: Built) -> List[dict]:
    """[{name, x, y, mode}] of the normalized density (and the bias), for plotting."""
    out = []
    for label, probs, fn in (("SP", b.sp, b.sp_fn), ("SB", b.sb, b.sb_fn)):
        if fn is not None:
            x, y = _function_curve(fn, b.si)
            out.append({"name": f"{label} {fn[0]} ({FUNCTIONS[fn[0]][0]})", "x": x, "y": y,
                        "mode": "lines"})
        elif probs is not None:
            out.append({"name": label, **_table_curve(b.si_opt, b.si, probs)})
    return out


def _table_curve(opt, si, p) -> dict:
    if opt == "H":
        x, y = [], []
        for a, b_, q in zip(si, si[1:], p[1:]):
            dens = q / (b_ - a) if b_ > a else 0.0
            x += [a, b_]
            y += [dens, dens]
        return {"x": x, "y": y, "mode": "lines"}
    if opt == "A":
        return {"x": list(si), "y": list(p), "mode": "lines+markers"}
    return {"x": list(si), "y": list(p), "mode": "markers"}


def _function_curve(fn, si) -> Tuple[list, list]:
    f = BuiltIn(fn[0], fn[1] or [d for _k, d in FUNCTIONS[fn[0]][2]], "ERG")
    lo, hi = (si[0], si[-1]) if si else f.full_range()
    x = np.linspace(lo, hi, 400)
    y = np.asarray(f.pdf(x), float)
    tot = float(np.trapezoid(y, x))
    y = y / tot if tot > 0 else y
    return [float(v) for v in x], [float(v) for v in y]


def describe(b: Built) -> str:
    """'H · 51 edges · SP D · SB −21' and the like, for the list."""
    if b.sp_fn:
        f = b.sp_fn[0]
        s = f"SP {f} {FUNCTIONS[f][0]}" + (f" · SI H {len(b.si)} edges" if b.si else "")
    else:
        s = f"{b.si_opt} · {len(b.si)} {'edges' if b.si_opt == 'H' else 'points'}"
    if b.sb_fn:
        s += f" · SB {b.sb_fn[0]}"
    elif b.sb is not None:
        s += " · SB"
    return s
