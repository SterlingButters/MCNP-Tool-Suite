"""Nuclide naming.

Internally every nuclide is a GNDS name (``'Mo99'``, ``'Tc99_m1'``), the same
convention OpenMC uses. :func:`name` accepts the other common spellings and
MCNP ZAIDs, including MCNP's metastable convention
``AAA' = AAA + 300 + 100*m``.
"""
from __future__ import annotations

import re

SYMBOLS = (
    'n', 'H', 'He', 'Li', 'Be', 'B', 'C', 'N', 'O', 'F', 'Ne', 'Na', 'Mg', 'Al',
    'Si', 'P', 'S', 'Cl', 'Ar', 'K', 'Ca', 'Sc', 'Ti', 'V', 'Cr', 'Mn', 'Fe',
    'Co', 'Ni', 'Cu', 'Zn', 'Ga', 'Ge', 'As', 'Se', 'Br', 'Kr', 'Rb', 'Sr', 'Y',
    'Zr', 'Nb', 'Mo', 'Tc', 'Ru', 'Rh', 'Pd', 'Ag', 'Cd', 'In', 'Sn', 'Sb', 'Te',
    'I', 'Xe', 'Cs', 'Ba', 'La', 'Ce', 'Pr', 'Nd', 'Pm', 'Sm', 'Eu', 'Gd', 'Tb',
    'Dy', 'Ho', 'Er', 'Tm', 'Yb', 'Lu', 'Hf', 'Ta', 'W', 'Re', 'Os', 'Ir', 'Pt',
    'Au', 'Hg', 'Tl', 'Pb', 'Bi', 'Po', 'At', 'Rn', 'Fr', 'Ra', 'Ac', 'Th', 'Pa',
    'U', 'Np', 'Pu', 'Am', 'Cm', 'Bk', 'Cf', 'Es', 'Fm', 'Md', 'No', 'Lr', 'Rf',
    'Db', 'Sg', 'Bh', 'Hs', 'Mt', 'Ds', 'Rg', 'Cn', 'Nh', 'Fl', 'Mc', 'Lv', 'Ts',
    'Og',
)
ATOMIC_NUMBER = {s.lower(): z for z, s in enumerate(SYMBOLS)}

# Upper mass-number bound per Z used to decode MCNP metastable ZAIDs
# (same bounding curve MontePy uses): (Z_max, A_max) pairs.
_BOUNDING_CURVE = ((17, 52), (35, 101), (54, 150), (76, 203), (96, 251), (118, 296))

_NAME_RE = re.compile(
    r'^\s*([A-Za-z]{1,2})\s*[-_ ]?\s*(\d{1,3})\s*(?:[-_ ]?\s*(m)(\d)?)?\s*$')
_ZAID_RE = re.compile(r'^\s*(\d{4,6})(?:\.\d{2,3}[a-zA-Z])?\s*$')


def gnds(z: int, a: int, m: int = 0) -> str:
    """GNDS name from (Z, A, m); ``gnds(43, 99, 1) -> 'Tc99_m1'``."""
    base = f'{SYMBOLS[z]}{a}'
    return f'{base}_m{m}' if m else base


def zam(nuclide: str) -> tuple[int, int, int]:
    """(Z, A, m) for any accepted spelling (see :func:`name`)."""
    return _parse(nuclide)


def name(nuclide) -> str:
    """Canonical GNDS name.

    Accepts ``'Tc99_m1'``, ``'Tc-99m'``, ``'tc99m1'``, ``'Mo 99'``,
    ZAIDs as int or str (``43099``, ``'43499.80c'`` -> ``'Tc99_m1'``).
    """
    return gnds(*_parse(nuclide))


def _parse(nuclide) -> tuple[int, int, int]:
    if isinstance(nuclide, (int,)) or (isinstance(nuclide, str) and _ZAID_RE.match(nuclide)):
        z, a, m = from_zaid(nuclide)
        if a == 0:
            raise ValueError(f'{nuclide!r} is a natural element, not a nuclide')
        return z, a, m
    if not isinstance(nuclide, str):
        raise TypeError(f'Cannot interpret {nuclide!r} as a nuclide')
    match = _NAME_RE.match(nuclide)
    if match is None:
        raise ValueError(f'Cannot interpret {nuclide!r} as a nuclide')
    symbol, a, has_m, m = match.groups()
    z = ATOMIC_NUMBER.get(symbol.lower())
    if z is None:
        raise ValueError(f'Unknown element symbol in {nuclide!r}')
    m = int(m) if m else (1 if has_m else 0)
    return z, int(a), m


def _max_mass_number(z: int) -> int:
    for z_lim, a_lim in _BOUNDING_CURVE:
        if z <= z_lim:
            return a_lim
    return 999


def _plausible(z: int, a: int) -> bool:
    return max(z, 1) <= a <= _max_mass_number(z)


def from_zaid(zaid) -> tuple[int, int, int]:
    """Decode a ZAID (int or ``'ZZZAAA.nnX'``) into (Z, A, m).

    Uses MCNP's metastable convention ``AAA' = AAA + 300 + 100*m``. A = 0 means
    a natural element. Note that some legacy LANL libraries swap Am-242 and
    Am-242m (95242/95642); this decoder follows the modern convention.
    """
    if isinstance(zaid, str):
        zaid = int(zaid.split('.')[0])
    z, a_prime = divmod(int(zaid), 1000)
    if a_prime == 0 or _plausible(z, a_prime):
        return z, a_prime, 0
    for m in range(1, 5):
        a = a_prime - 300 - 100 * m
        if a > 0 and _plausible(z, a):
            return z, a, m
    raise ValueError(f'ZAID {zaid} is not a valid nuclide or MCNP metastable isomer (m=1-4)')


def zaid(nuclide) -> int:
    """MCNP ZAID (metastable states encoded as AAA+300+100*m)."""
    z, a, m = _parse(nuclide)
    return 1000 * z + (a + 300 + 100 * m if m else a)


def element_number(symbol: str) -> int:
    """Atomic number of an element symbol (``'Mo' -> 42``)."""
    z = ATOMIC_NUMBER.get(symbol.strip().lower())
    if z is None:
        raise ValueError(f'Unknown element {symbol!r}')
    return z


def pretty(nuclide: str) -> str:
    """Human label: ``'Tc99_m1' -> 'Tc-99m'``, ``'Ag110_m2' -> 'Ag-110m2'``."""
    z, a, m = _parse(nuclide)
    suffix = '' if m == 0 else ('m' if m == 1 else f'm{m}')
    return f'{SYMBOLS[z]}-{a}{suffix}'
