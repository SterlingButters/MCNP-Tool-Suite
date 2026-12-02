"""What a material is made of, which tables it loads, and its cross sections.

constituents()  one row per table MCNP would load for neutrons ("leaves"):
                nuclide ZAIDs as written; a natural element (ZZZ000) as its
                elemental table when xsdir has one, otherwise broken out into
                its natural isotopes (IUPAC 2016 abundances), each resolved
                with the element's own suffix / NLIB / M0 / first-in-xsdir.
curves()        microscopic σ per leaf and reaction (barns), and the mixture's
                macroscopic Σ per reaction (1/cm) for a given cell density.

Number densities
  atom fractions a_i from the card: positive fractions = atom, negative = weight
  (a_i ∝ w_i / AWR_i); a breakout isotope gets a_element × abundance.
  density ρ < 0 (g/cm³):  N = |ρ| · 0.59703109 / Σ a_i AWR_i
      (MCNP's own constant: Avogadro's number per neutron mass, manual §4.1)
  density ρ > 0:          N = ρ  (atoms / b·cm)
  N_i = a_i N;   Σ_r(E) = Σ_i N_i σ_i,r(E);   λ_r = 1 / Σ_r
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import ace
from .elements import natural, nuclide_label, symbol
from .ident import decode_zaid
from .resolve import BY_KEY, mx_entry, needed, resolve_component
from .xsdir import Xsdir

# MCNP's constants (manual §4.1): AWR is relative to a neutron mass of
# 1.008664967 u, and Avogadro's number is 0.59703109e24 per neutron mass.
N_A_PER_NEUTRON_MASS = 0.59703109      # ×1e24, so atoms/b·cm directly
M_N = 1.008664967                      # u


@dataclass
class Leaf:
    id: str                    # "c0" or "c1:8016"
    component: int
    za: int
    label: str
    on_card: str               # ZAID as written on the M card
    origin: str                # "card" | "elemental" | "natural"
    awr: float | None
    atom_frac: float = 0.0
    weight_frac: float = 0.0
    neutron: dict = field(default_factory=dict)


_AWTAB: dict[str, float] = {}


def _awr(xs: Xsdir, za: int) -> float | None:
    """AWTAB card first (it overrides xsdir and tables, §5.6.8), then xsdir."""
    return _AWTAB.get(str(za)) or xs.atomic_weight_ratio(za)


def effective(xs: Xsdir, model: dict) -> Xsdir:
    """The directory MCNP would search: xsdir plus the deck's XS cards (§5.6.9)."""
    return xs.with_tables(model.get("xs_cards") or [])


def _element_awr(xs: Xsdir, Z: int) -> float:
    a = _awr(xs, Z * 1000)
    if a:
        return a
    return sum(f * (_awr(xs, Z * 1000 + A) or A / M_N) for A, f in natural().get(Z, []))


def constituents(mat: dict, model: dict, xs: Xsdir) -> tuple[list[Leaf], list[str]]:
    """A material's nuclides (natural elements expanded where the tables are per nuclide), each
    with the tables it loads; and notes."""
    _AWTAB.clear()
    _AWTAB.update(model.get("awtab") or {})
    notes: list[str] = []
    m0 = model.get("m0", {})
    want_n = BY_KEY["neutron"] in needed(model.get("mode", ["n"]))
    nc = BY_KEY["neutron"]
    comps = mat["components"]

    # component atom fractions
    awr = []
    for c in comps:
        Z, A = divmod(c["za"], 1000)
        awr.append(_element_awr(xs, Z) if A == 0
                   else (_awr(xs, c["za"]) or decode_zaid(c["za"])[1] / M_N))
    f = np.array([c["fraction"] if c["fraction"] is not None else np.nan for c in comps], float)
    if np.isnan(f).any() or not len(f):
        return [], ["unreadable fraction on the M card"]
    if np.all(f < 0):
        a = -f / np.array(awr)
    elif np.all(f > 0):
        a = f.copy()
    else:
        return [], ["mixed atom (+) and weight (−) fractions on one M card"]
    a /= a.sum()

    leaves: list[Leaf] = []
    for i, (c, ai) in enumerate(zip(comps, a)):
        Z, A = divmod(c["za"], 1000)
        res = (resolve_component(c, nc, mat["id"], mat["keywords"], m0, xs, mx_entry(mat, nc, i))
               if want_n else {})
        if A != 0 or not want_n or res.get("status") in ("ok", "model"):
            origin = "elemental" if A == 0 else "card"
            leaves.append(Leaf(f"c{i}", i, c["za"], nuclide_label(c["za"]), c["zaid"], origin,
                               awr[i], ai, neutron=res))
            continue
        isotopes = natural().get(Z, [])
        if not isotopes:
            notes.append(f"{c['zaid']}: no elemental table and no natural isotopes")
            leaves.append(Leaf(f"c{i}", i, c["za"], nuclide_label(c["za"]), c["zaid"],
                               "elemental", awr[i], ai, neutron=res))
            continue
        for Aiso, ab in isotopes:
            za = Z * 1000 + Aiso
            r = resolve_component({**c, "za": za, "zaid": c["zaid"]}, nc, mat["id"],
                                  mat["keywords"], m0, xs)
            leaves.append(Leaf(f"c{i}:{za}", i, za, nuclide_label(za), c["zaid"], "natural",
                               _awr(xs, za) or Aiso / M_N, ai * ab, neutron=r))

    wa = np.array([l.atom_frac * (l.awr or 0.0) for l in leaves])
    for l, w in zip(leaves, wa / wa.sum() if wa.sum() else wa):
        l.weight_frac = float(w)
    return leaves, notes


def number_densities(leaves: list[Leaf], rho: float | None) -> np.ndarray | None:
    """Atom densities (atoms/b·cm) of a material's nuclides at density ``rho`` (< 0: g/cm³), or
    None for no density."""
    if rho is None or rho == 0:
        return None
    a = np.array([l.atom_frac for l in leaves])
    if rho > 0:
        return a * rho
    mean_awr = float(np.sum(a * np.array([l.awr or 0.0 for l in leaves])))
    return a * (-rho) * N_A_PER_NEUTRON_MASS / mean_awr


# ------------------------------------------------------------- interpolation
def _interp(grid: np.ndarray, E: np.ndarray, s: np.ndarray, loglog: bool) -> np.ndarray:
    E = np.asarray(E, float).copy()
    s = np.asarray(s, float)
    dup = np.where(np.diff(E) == 0)[0]
    E[dup] *= 1 - 1e-9                      # keep both sides of an edge
    if not loglog:
        return np.interp(grid, E, s, left=0.0, right=0.0)
    out = np.zeros_like(grid)
    pos = s > 0
    if pos.sum() < 2:
        return out
    Ep, sp = E[pos], s[pos]
    inside = (grid >= Ep[0]) & (grid <= Ep[-1])
    out[inside] = np.exp(np.interp(np.log(grid[inside]), np.log(Ep), np.log(sp)))
    return out


def _mixture(items, reactions, loglog):
    """items: [(N_i, {energy, reaction...})] -> {energy, reaction: Σ}"""
    lo = max(float(d["energy"][0]) for _, d in items)
    hi = min(float(d["energy"][-1]) for _, d in items)
    grid = np.unique(np.concatenate([d["energy"] for _, d in items]))
    grid = grid[(grid >= lo) & (grid <= hi)]
    out = {"energy": grid}
    for r in reactions:
        if not any(r in d for _, d in items):
            continue
        out[r] = sum(N * _interp(grid, d["energy"], d[r], loglog) for N, d in items if r in d)
    return out


# --------------------------------------------------------------------- curves
@dataclass
class Curves:
    micro: list[tuple[str, str, dict]]      # (id, label, {energy, reaction: σ})
    macro: dict | None                      # {energy, reaction: Σ}
    notes: list[str]


def _table(xs: Xsdir, t):
    return ace.read(str(xs.file_path(t)), t.address, t.name)


def neutron_curves(leaves: list[Leaf], N: np.ndarray | None, xs: Xsdir) -> Curves:
    """Microscopic (and with ``N`` macroscopic) neutron cross sections of the nuclides from
    their ACE tables, with notes on what couldn't be read."""
    micro, items, notes, missing = [], [], [], []
    for i, l in enumerate(leaves):
        t = l.neutron.get("_table")
        if l.neutron.get("status") == "model":
            notes.append(f"{l.label}: physics models (MX MODEL), no table to plot")
            continue
        if t is None:
            missing.append(l)
            continue
        try:
            d = ace.neutron(_table(xs, t))
        except (OSError, ValueError) as err:
            notes.append(f"{t.name}: {err}")
            missing.append(l)
            continue
        micro.append((l.id, l.label, d))
        if N is not None:
            items.append((float(N[i]), d))
    if missing:
        pct = 100 * sum(l.atom_frac for l in missing)
        notes.append("no neutron table for " + ", ".join(l.label for l in missing)
                     + (f" — Σ excludes {pct:.3g} at.%" if N is not None else ""))
    macro = _mixture(items, ace.NEUTRON_REACTIONS, loglog=False) if items else None
    return Curves(micro, macro, notes)


def photon_curves(mat: dict, model: dict, leaves: list[Leaf], N: np.ndarray | None,
                  xs: Xsdir) -> Curves:
    """Photoatomic data are per element: one curve set per Z, N summed over its leaves."""
    pc = BY_KEY["photon"]
    by_Z: dict[int, float] = {}
    for i, l in enumerate(leaves):
        by_Z[l.za // 1000] = by_Z.get(l.za // 1000, 0.0) + (float(N[i]) if N is not None else 0.0)
    resolved = {}
    for c in mat["components"]:
        r = resolve_component(c, pc, mat["id"], mat["keywords"], model.get("m0", {}), xs)
        resolved.setdefault(c["za"] // 1000, r)
    micro, items, notes, missing = [], [], [], []
    for Z, Nz in by_Z.items():
        r = resolved.get(Z, {})
        t = r.get("_table")
        if t is None:
            missing.append(f"{symbol(Z)} ({r.get('lib') or 'none'})")
            continue
        try:
            d = ace.photoatomic(_table(xs, t))
        except (OSError, ValueError) as err:
            notes.append(f"{t.name}: {err}")
            continue
        micro.append((f"Z{Z}", symbol(Z), d))
        if N is not None:
            items.append((Nz, d))
    if missing:
        notes.append("no photon table for " + ", ".join(missing))
    macro = _mixture(items, ace.PHOTON_REACTIONS, loglog=True) if items else None
    return Curves(micro, macro, notes)


def photon_tables(mat: dict, model: dict, xs: Xsdir) -> dict[int, dict]:
    """Z -> resolved photon row (for the isotope table's photon column)."""
    pc = BY_KEY["photon"]
    out = {}
    for c in mat["components"]:
        out.setdefault(c["za"] // 1000,
                       resolve_component(c, pc, mat["id"], mat["keywords"], model.get("m0", {}), xs))
    return out


def missing_reactions(mat: dict, model: dict, xs: Xsdir, mts: list[int]) -> list[tuple[str, int]]:
    """(table, MT) pairs where a positive FM reaction isn't in the nuclide's table.
    Uses the tables MCNP would load (suffix / NLIB / M0 / first in xsdir)."""
    if not mts:
        return []
    nc = BY_KEY["neutron"]
    out = []
    for c in mat["components"]:
        r = resolve_component(c, nc, mat["id"], mat["keywords"], model.get("m0", {}), xs,
                              mx_entry(mat, nc, c["index"]))
        t = r.get("_table")
        if t is None:
            out += [(f"{c['zaid']} (no table)", mt) for mt in mts]
            continue
        try:
            have = ace.reaction_mts(_table(xs, t))
        except (OSError, ValueError):
            continue
        out += [(t.name, mt) for mt in mts if mt not in have]
    return out


# ------------------------------------------------------------ several materials
def neutron_key(leaf: Leaf) -> str | None:
    """A nuclide's identity across materials: its neutron table (same table, same σ)."""
    t = leaf.neutron.get("_table") if leaf.neutron else None
    return t.name if t is not None else None


def shares(items: list[tuple[str, float, dict]], reaction: str = "total",
           loglog: bool = False, points: int = 400) -> dict[str, float]:
    """Each constituent's share of the mixture's macroscopic σ for ``reaction``, averaged
    over lethargy across the energies every table covers. items: [(key, N, data)]."""
    items = [(k, N, d) for k, N, d in items if reaction in d and N > 0]
    if not items:
        return {}
    lo = max(float(d["energy"][0]) for _, _, d in items)
    hi = min(float(d["energy"][-1]) for _, _, d in items)
    if not hi > lo > 0:
        return {}
    grid = np.geomspace(lo, hi, points)
    parts = {k: N * _interp(grid, d["energy"], d[reaction], loglog) for k, N, d in items}
    total = sum(parts.values())
    ok = total > 0
    return {k: float(np.mean(v[ok] / total[ok])) if ok.any() else 0.0
            for k, v in parts.items()}
