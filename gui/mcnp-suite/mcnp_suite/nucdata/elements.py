"""Element symbols and natural isotopic abundances.

Abundances: IUPAC 2016 representative isotopic compositions, as published in
NIST "Atomic Weights and Isotopic Compositions" (288 isotopes, 84 elements;
file abundance_iupac2016.txt, columns Z A atom-fraction).

xsdir carries atomic weight ratios but not abundances, so natural-element
breakouts use this table and then check xsdir for each isotope's table.
"""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from pathlib import Path

SYMBOLS = (
    "n H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn "
    "Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce "
    "Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn "
    "Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc "
    "Lv Ts Og"
).split()


def symbol(Z: int) -> str:
    """An element's symbol (the number itself when unknown)."""
    return SYMBOLS[Z] if 0 < Z < len(SYMBOLS) else str(Z)


def nuclide_label(za: int) -> str:
    """ZAID key -> name-format label: 1001 -> H-1, 8000 -> O (nat), 47510 -> Ag-110m1,
    95642 -> Am-242 (MCNP's Am swap; manual §1.2.2)."""
    from .ident import decode_zaid
    Z, A, S = decode_zaid(za)
    if A == 0:
        return f"{symbol(Z)} (nat)"
    return f"{symbol(Z)}-{A}" + (f"m{S}" if S else "")


@lru_cache
def natural() -> dict[int, list[tuple[int, float]]]:
    """Z -> [(A, atom fraction), ...] in mass-number order."""
    out: dict[int, list[tuple[int, float]]] = defaultdict(list)
    path = Path(__file__).with_name("abundance_iupac2016.txt")
    for line in path.read_text().splitlines():
        if line.strip():
            z, a, f = line.split()
            out[int(z)].append((int(a), float(f)))
    return dict(out)
