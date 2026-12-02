"""S(α,β) thermal scattering tables (MT cards, manual §5.6.2): which nuclide a table binds,
which of the xsdir's tables suit a material, and which one fits its chemistry best.

A table replaces free-gas scattering of one nuclide below a few eV by that of the nuclide
bound in a molecule or a crystal: H in water is not H in polyethylene, though both are
H-1. So the suggestion reads the material's other constituents:

    H + O (no C, no Zr)  water (lwtr / h-h2o)         H + C   polyethylene (poly / h-poly)
    H + Zr               zirconium hydride (h-zrh)    D + O   heavy water (hwtr / d-d2o)
    C alone              graphite (grph / c-graphite) Be      metal (be / be-met), BeO
    U + O                uranium dioxide (o-uo2, u-uo2)

    bound(name) -> ZA or None          tables(xs) -> [Table]   (the xsdir's thermal tables)
    for_material(zas, xs) -> (suggested [Table], usable [Table], note)
"""
from __future__ import annotations

import re
from typing import Iterable, List, Optional, Tuple

# table families -> the nuclide (ZA) they bind; ZA % 1000 == 0: any isotope of the element
SAB_TARGETS = [(r"^(lwtr|h-h2o|hh2o|poly|h-poly|hpoly|benz|h-benz|lmeth|smeth|h-ice|h-zrh|"
                r"h-yh2|h-luci|h-c5o2h8)", 1001),
               (r"^(hwtr|d-d2o|dd2o|o-d2o)", 1002),
               (r"^(grph|c-graphite|graph|c-sic|c-grph)", 6000),
               (r"^(be|be-met|bebeo|be-beo|be-be2c)", 4009),
               (r"^(o2-u|o-uo2|ouo2|o-beo|obeo|o-ice|o-h2o)", 8016),
               (r"^(u-uo2|uuo2)", 92238),
               (r"^(zr-zrh|zrzrh|zr-h)", 40000),
               (r"^(al27|al-27|al-met)", 13027),
               (r"^(fe56|fe-56|fe-met)", 26056)]

# chemistry -> the families that fit it (in order of preference)
_FITS = [("water", r"^(lwtr|h-h2o|hh2o)"), ("polyethylene", r"^(poly|h-poly|hpoly)"),
         ("zirconium hydride", r"^(h-zrh|zr-zrh|zrzrh|zr-h)"),
         ("heavy water", r"^(hwtr|d-d2o|dd2o|o-d2o)"),
         ("graphite", r"^(grph|c-graphite|graph|c-grph)"),
         ("beryllium metal", r"^(be|be-met)"), ("beryllium oxide", r"^(bebeo|be-beo|obeo|o-beo)"),
         ("uranium dioxide", r"^(o2-u|o-uo2|ouo2|u-uo2|uuo2)")]


def bound(name: str) -> Optional[int]:
    """The ZA a table binds ('lwtr.20t' → 1001), None when the family is unknown."""
    low = name.lower()
    for pat, za in SAB_TARGETS:
        if re.match(pat, low):
            return za
    return None


def _has(zas: Iterable[int], za: int) -> bool:
    return any(z == za or (za % 1000 == 0 and z // 1000 == za // 1000) or
               (z % 1000 == 0 and z // 1000 == za // 1000) for z in zas)


def chemistry(zas: Iterable[int]) -> List[str]:
    """What the composition looks like, by elements present (see the module docstring)."""
    zas = list(zas)
    h, d = _has(zas, 1001), _has(zas, 1002)
    c, o, zr = _has(zas, 6000), _has(zas, 8000), _has(zas, 40000)
    be, u = _has(zas, 4000), _has(zas, 92000)
    out = []
    if h and o and not c and not zr:
        out.append("water")
    if h and c:
        out.append("polyethylene")
    if h and zr:
        out.append("zirconium hydride")
    if d and o:
        out.append("heavy water")
    if c and not h:
        out.append("graphite")
    if be and not o:
        out.append("beryllium metal")
    if be and o:
        out.append("beryllium oxide")
    if u and o:
        out.append("uranium dioxide")
    return out


def tables(xs) -> list:
    """The xsdir's thermal (S(α,β)) tables, in directory order."""
    return [t for t in getattr(xs, "tables", []) if t.cls in ("t", "nt")]


def for_material(zas: Iterable[int], xs) -> Tuple[list, list, str]:
    """(suggested tables, every usable table, a note): usable = a table binding a nuclide
    the material has; suggested = those fitting its chemistry, one per family, the table
    nearest room temperature first."""
    zas = list(zas)
    usable = [t for t in tables(xs) if bound(t.za) is not None and _has(zas, bound(t.za))]
    kinds = chemistry(zas)
    picked, seen = [], set()
    for kind in kinds:
        pat = dict(_FITS)[kind]
        fam = [t for t in usable if re.match(pat, t.za.lower())]
        # one per bound nuclide: the table nearest 293.6 K, then directory order
        for t in sorted(fam, key=lambda t: (abs((t.temperature_K or 293.6) - 293.6), t.order)):
            b = bound(t.za)
            if b not in seen:
                picked.append(t)
                seen.add(b)
    note = ""
    if kinds and not picked:
        note = (f"Looks like {' / '.join(kinds)}, but the xsdir has no table for it: "
                "bound atoms are treated as free gas.")
    elif not kinds and usable:
        note = "Tables for its nuclides exist; none clearly fits its composition."
    elif kinds:
        note = f"Looks like {' / '.join(kinds)}."
    return picked, usable, note
