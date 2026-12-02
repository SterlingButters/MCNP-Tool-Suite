"""Target and table identifiers (MCNP 6.3.2 manual §1.2.2–1.2.3).

Target formats (all interchangeable; MCNP matches on Z, A, S — §2.3.1):
    ZAID   Z×1000 + A + (S>0)×300 + S×100        e.g. 47510 = Ag-110m1
    SZAID  S×1000000 + Z×1000 + A                e.g. 1043099 = Tc-99m1
    name   Nn-AAAmS, hyphen optional, m = m1     e.g. Tc-99m, U238, C-0
Historical quirk: Am-242 and Am-242m1 are swapped in ZAID/SZAID form
(Am-242 = 95642 / 1095242, Am-242m1 = 95242).

Table identifiers:
    integer library   [target].[digits][physics]        92238.80c, 1001.810h
    string library    [target].[library].[physics]      U-238.Lib80x-293.6K.c
Physics identifiers (Table B.1): t c d m g p u y e h o r s a.

Internally every nuclear/atomic target is keyed by its ZAID integer, the form
xsdir has always used, so all three formats meet in one key.
"""
from __future__ import annotations

import re

from .elements import SYMBOLS

_NAME = re.compile(r"^([a-zA-Z]{1,2})-?([0-9]{1,3})(m[1-4]?)?$")
_SYM = {s.lower(): z for z, s in enumerate(SYMBOLS) if z > 0}
PHYSICS = set("tcdmgpuyehorsa")


def zaid_from(Z: int, A: int, S: int) -> int:
    """Physical (Z, A, S) -> ZAID, honouring the Am-242 swap."""
    if Z == 95 and A == 242:
        S = 1 - S if S in (0, 1) else S
    return Z * 1000 + A + ((300 + 100 * S) if S > 0 else 0)


def decode_zaid(zaid: int) -> tuple[int, int, int]:
    """ZAID -> physical (Z, A, S). Metastable fields are A + 300 + 100·S; the S
    that gives a plausible mass number for Z is chosen (ZAIDs are not unique in
    general, e.g. 47510 could be read as A=10, S=2)."""
    Z, field = divmod(zaid, 1000)
    if Z == 95 and field == 642:
        return 95, 242, 0
    if Z == 95 and field == 242:
        return 95, 242, 1
    if field < 400:
        return Z, field, 0
    best = None
    for S in range(1, 5):
        A = field - 300 - 100 * S
        if A <= 0:
            break
        if Z <= A <= 3 * Z + 12:
            best = (Z, A, S)
            break
    return best or (Z, field - 400, 1)


def target_key(text: str) -> int | None:
    """Any target identifier -> ZAID key, or None if it isn't a nuclide/element."""
    t = text.strip()
    if t.isdigit():
        n = int(t)
        if n >= 1_000_000:                              # SZAID: same swap as ZAID
            S, rest = divmod(n, 1_000_000)
            Z, A = divmod(rest, 1000)
            return Z * 1000 + A + ((300 + 100 * S) if S > 0 else 0)
        return n
    m = _NAME.match(t)
    if not m or m.group(1).lower() not in _SYM:
        return None
    Z, A = _SYM[m.group(1).lower()], int(m.group(2))
    S = 0
    if m.group(3):
        S = int(m.group(3)[1:] or 1)
    return zaid_from(Z, A, S)


def split_table(token: str) -> tuple[str, str]:
    """'92238.80c' -> ('92238', '80c');  'U-238.Lib80x-293.6K.c' -> ('U-238', 'Lib80x-293.6K.c');
    '1001' -> ('1001', '')."""
    target, dot, lib = token.partition(".")
    return target, lib if dot else ""


def physics_id(lib: str) -> str:
    """Physics letter of a library string: '80c' -> 'c', 'lib80x-293.6k.c' -> 'c', '80' -> ''."""
    s = (lib or "").strip().lower()
    m = re.fullmatch(r"\d+([a-z]+)", s)
    if m:
        return m.group(1)
    if "." in s:
        tail = s.rsplit(".", 1)[1]
        return tail if tail and all(ch in PHYSICS for ch in tail) else ""
    return ""


def normalize_lib(value: str, letter: str) -> str:
    """xLIB values may omit the leading period and/or the physics identifier
    (§5.6.1: '.70c' or '70' both allowed)."""
    v = (value or "").strip().lower().lstrip(".")
    if not v or physics_id(v):
        return v
    return f"{v}{letter}" if v.isdigit() else f"{v}.{letter}"


