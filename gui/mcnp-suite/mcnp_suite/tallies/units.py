"""Tiny unit algebra for tally bookkeeping.

A Unit is a mapping symbol -> exponent. Symbols are kept as written (cm, b, MeV,
g, pSv, ...); the only conversions are the ones needed to cancel what MCNP
cancels for you: b with b, and cm with cm. Anything we can't parse becomes an
opaque bracketed symbol so it still shows up in the result.
"""
from __future__ import annotations

import re
from collections import Counter

SUP = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")
UNSUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")
_TOKEN = re.compile(r"^([A-Za-zµμ°%_\[\]()*]+?)(?:\^?(-?\d+))?$")


class Unit:
    def __init__(self, parts: dict[str, int] | None = None):
        self.p = Counter({k: v for k, v in (parts or {}).items() if v})

    # algebra
    def __mul__(self, other: "Unit") -> "Unit":
        c = Counter(self.p)
        c.update(other.p)
        return Unit(c)

    def inv(self) -> "Unit":
        return Unit({k: -v for k, v in self.p.items()})

    def __eq__(self, other) -> bool:
        return isinstance(other, Unit) and +self.p == +other.p

    def __hash__(self):
        return hash(frozenset(self.p.items()))

    @property
    def dimensionless(self) -> bool:
        return not +self.p

    # display
    def __str__(self) -> str:
        num = [(k, v) for k, v in sorted(self.p.items()) if v > 0]
        den = [(k, -v) for k, v in sorted(self.p.items()) if v < 0]
        fmt = lambda k, v: k if v == 1 else f"{k}{str(v).translate(SUP)}"
        top = "·".join(fmt(k, v) for k, v in num) or "1"
        if not den:
            return top if num else "–"
        bottom = "·".join(fmt(k, v) for k, v in den)
        return f"{top}/{bottom}" if len(den) == 1 else f"{top}/({bottom})"

    __repr__ = __str__


ONE = Unit()


def U(**parts: int) -> Unit:
    """A unit from exponents (U(cm=-2) is 1/cm²)."""
    return Unit(parts)


def parse(text: str) -> tuple[Unit, bool]:
    """'pSv·cm²', 'rem cm2', 'Gy/(n/cm2)', 'MeV/g' -> (Unit, parsed_ok)."""
    s = (text or "").strip().translate(UNSUP)
    if not s or s in ("-", "–", "1"):
        return ONE, True
    s = s.replace("per ", "/ ").replace("×", "·").replace("*", "·")
    try:
        return _expr(s), True
    except ValueError:
        return Unit({f"[{text.strip()}]": 1}), False


def _expr(s: str) -> Unit:
    # split on top-level '/', respecting parentheses
    depth, parts, cur = 0, [], ""
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "/" and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    result = _product(parts[0])
    for p in parts[1:]:
        result = result * _product(p).inv()
    return result


def _product(s: str) -> Unit:
    s = s.strip()
    if s.startswith("(") and s.endswith(")") and s.count("(") == 1:
        return _expr(s[1:-1])
    if "(" in s:
        raise ValueError(s)
    out = ONE
    for tok in re.split(r"[·\s.]+", s):
        if not tok or tok == "1":
            continue
        m = _TOKEN.match(tok)
        if not m:
            raise ValueError(tok)
        sym, exp = m.group(1), int(m.group(2) or 1)
        if sym in ("n", "p", "particle", "particles", "#"):     # a count, not a unit
            continue
        out = out * Unit({sym: exp})
    return out
