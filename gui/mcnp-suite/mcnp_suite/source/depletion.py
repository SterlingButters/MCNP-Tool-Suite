"""Depletion / activation of a deck's materials under its own source (fixed source, or a
KCODE deck at a power): when to stop and redo the transport, and the transmuted materials
between MCNP runs. No Dash.

Two phases (docs/design-notes.md, "Depletion steps"):

1. **Plan** (``plan``): the S_N solve stands in for MCNP to find the time steps of each
   irradiation period. Each step: S_N at the start composition -> one-group rates per
   region, nuclide and reaction (and the isomeric branching for that spectrum) -> Bateman
   over the step (the *predictor*, what an MCNP step does: rates held at the start) -> S_N
   at the predicted end -> Bateman again with the start and end rates averaged (the
   *corrector*). The predictor-corrector difference is the predictor's error; the step is
   kept if no nuclide that matters is off by more than ``tol`` (5 %), and the next step is
   sized from it (h·0.9·√(tol/err), 0.2 h to 4 h; a step over tol is redone shorter).
   "Matters": at least ``SIGNIFICANT`` of its region's interaction rate or activity.
   Cooling periods are one decay step each (no transport). The schedule is the output;
   the S_N inventories are only a guide.
2. **MCNP steps** (``start`` / ``advance``): step k's deck gets the regions' materials and
   one F4 per region with FM bins for every transported nuclide's transmuting reactions
   (single-nuclide materials: MCNP's own continuous-energy rates) and E bins on the S_N
   groups (the spectrum the isomeric branching is averaged over); after its run,
   ``advance`` reads the MCTAL, runs Bateman over the step with those rates held (no
   corrector: MCNP is the truth, the plan sized the step for it), and writes the next
   deck. A cooling step needs no run. The whole inventory (nuclides without transport
   tables too) is kept in the state (``State``, saved beside the deck as JSON).

Normalisation: a fixed source at a strength (particles/s; MCNP's tallies are per source
particle); a KCODE deck at a power (W): the flux is scaled so that the regions' fissions ×
the energy per fission (``Norm.q``, MeV) give the power — in the plan from the S_N
k-eigenvalue flux shape, in the MCNP steps from the run's own fission rates (FM MT 18).

Regions are the deck's cells of the materials that deplete (all by default), each
wherever the S_N sample points find it (cells smaller than a voxel too), with the deck's
VOL (× its placements) or else its sampled volume (all placements). A cell placed several
times (a universe's) is one region, the average of its placements: MCNP's F4 of it sums
the placements over one placement's volume, so its rates are divided by their number.

Zones (``zoned_plan``): the elements of a lattice (the assemblies of a core) are planned one
by one, then grouped — one design per zone, S_N rates within ``ZONE_TOL`` (10 %) over the
whole history — and the deck is written with one copy of each element's universes per zone
(``geometry.unfold.unfold_zones``), so a core's deck grows with its zones, not its pins.
Fission yields: each region's fissioning nuclides get their yields interpolated
(``decay.yields_at``, as Data › Fission yields) at their fission-rate-weighted mean incident
energy (``decay.fission_energy``) — from the S_N group rates in the plan, from the MT 18
FM bin's E bins in the MCNP steps.
Units: atoms/cm³ for compositions, 1/s for per-atom rates.
The developer README ("Depletion: planning, zones and the MCNP steps") has the whole scheme.
"""
from __future__ import annotations

import json
import math
import re
import time
import warnings
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import decay

TOL = 0.05                    # step error limit (relative, on the nuclides that matter)
SIGNIFICANT = 1e-3            # share of a region's interaction rate or activity that matters
ZONE_TOL = 0.10               # elements whose S_N rates agree this well share a zone
GROW, SHRINK, SAFETY = 4.0, 0.2, 0.9
MAX_STEPS = 400
TAG = "depletion materials (written by the MCNP suite)"
END = "end of depletion materials"
TALLY_TAG = "depletion rate tallies (written by the MCNP suite)"
TALLY_END = "end of depletion rate tallies"
BARN = 1e-24
MEV = 1.602176634e-13         # J


# ============================================================================ inputs
@dataclass(frozen=True)
class Period:
    """A part of the history: "irradiate" (source on, at ``level`` × the nominal strength
    or power) or "cool" (off), for ``seconds``."""
    kind: str
    seconds: float
    level: float = 1.0


@dataclass(frozen=True)
class Norm:
    """How the flux is scaled: "source" (``value`` particles/s) or "power" (``value`` W
    of fission power, ``q`` MeV per fission; a KCODE deck)."""
    mode: str
    value: float
    q: float = 200.0


def is_kcode(text: str) -> bool:
    from ..deck import cardio
    return cardio.get(text or "", "KCODE") is not None


# ============================================================================ regions
@dataclass
class Region:
    cell: int
    volume: float                     # cm³ (the deck's VOL, else sampled in the mesh box)
    atoms: Dict[str, float]           # atoms/cm³ by nuclide
    lib: str = ""                     # neutron library suffix its tables come from


def _weights(built) -> Dict[int, Tuple[np.ndarray, np.ndarray]]:
    """Each deck cell's voxels and their cm³ in it, from the sample points (a cell smaller
    than a voxel gets the voxels it sits in)."""
    smp = np.asarray(built.samples)
    vol = np.asarray(built.grid.volume, float) / smp.shape[1]
    out: Dict[int, Tuple[list, list]] = {}
    for v in range(smp.shape[0]):
        cells, counts = np.unique(smp[v], return_counts=True)
        for c, n in zip(cells, counts):
            if c > 0:
                a = out.setdefault(int(c), ([], []))
                a[0].append(v)
                a[1].append(n * vol[v])
    return {c: (np.asarray(v, int), np.asarray(w, float)) for c, (v, w) in out.items()}


def box_volumes(text: str, built, n: int = 1_000_000, seed: int = 1) -> Dict[int, float]:
    """Each deck cell's volume, all its placements together, sampled with ``n`` random
    points in the problem's box (±1σ ≈ V·√(1/hits))."""
    from mcnpviz import csg, raytrace
    model = csg.MCNPModel.from_string(text)
    try:                                           # the whole problem (cells may leave the mesh)
        b = model.guess_bounds(pad=0.0)
        lo, hi = np.array(b[0::2], float), np.array(b[1::2], float)
    except Exception:                              # noqa: BLE001 - the mesh box instead
        g = built.grid
        if not all(hasattr(g, a) for a in ("x", "y", "z", "dx", "dy", "dz")):
            return {}
        lo = np.array([g.x[0], g.y[0], g.z[0]], float)
        hi = np.array([g.x[-1] + g.dx[-1], g.y[-1] + g.dy[-1], g.z[-1] + g.dz[-1]], float)
    tracer = raytrace.Tracer(model)
    rng = np.random.default_rng(seed)
    counts: Dict[int, int] = {}
    done = 0
    while done < n:
        k = min(100_000, n - done)
        cells = tracer.locate(lo + (hi - lo) * rng.random((k, 3)))
        for c, m in zip(*np.unique(cells, return_counts=True)):
            if c > 0:
                counts[int(c)] = counts.get(int(c), 0) + int(m)
        done += k
    box = float(np.prod(hi - lo))
    return {c: box * m / n for c, m in counts.items()}


def initial_regions(text: str, built, xs_dir,
                    materials: Optional[Sequence[int]] = None) -> Tuple[List[Region], List[str]]:
    """The deck's cells of ``materials`` (None: every material) the S_N samples find, with
    their compositions."""
    from .. import deck
    from ..nucdata import resolve
    parsed = deck.parse(text)
    mats = {m["id"]: m for m in parsed["materials"]}
    found = _weights(built)
    out, notes = [], []
    sampled = mult = None
    for c in parsed["cells"]:
        if not c.get("mat") or materials is not None and c["mat"] not in materials:
            continue
        if c["id"] not in found:
            notes.append(f"cell {c['id']}: no S_N sample point falls in it, so it is not "
                         "depleted (a finer mesh or more samples per voxel)")
            continue
        atoms = decay.material_atoms(text, c["mat"], c.get("rho"), 1.0)
        rows = resolve.resolve_material(mats[c["mat"]], parsed["m0"], ["n"], xs_dir)["neutron"]
        libs = [r["lib"] for r in rows if r.get("lib")]
        lib = max(set(libs), key=libs.count) if libs else ""
        vol = decay.cell_volume(text, int(c["id"]))       # VOL when the deck gives it
        if vol and vol > 0:                                # (one placement's: all of them)
            if mult is None:
                from ..geometry import unfold
                mult = unfold.multiplicity(text)
            vol *= max(1, mult.get(int(c["id"]), 1))
        else:
            if sampled is None:
                sampled = box_volumes(text, built)
            vol = sampled.get(int(c["id"])) or float(found[c["id"]][1].sum())
        out.append(Region(int(c["id"]), float(vol), atoms, lib))
    return out, notes


def check_cells(text: str, materials: Optional[Sequence[int]], norm: Norm) -> None:
    """Refuse what can't be depleted as asked: for a power, fissile material that doesn't
    deplete (the power counts the fissions of the depleting cells only)."""
    from .. import deck
    if norm.mode != "power" or materials is None:
        return
    from ..materials.matdb import zaid_of
    for c in deck.parse(text)["cells"]:
        m = c.get("mat")
        if not m or m in materials:
            continue
        try:
            atoms = decay.material_atoms(text, m, c.get("rho"), 1.0)
        except ValueError:
            continue
        heavy = []
        for n in atoms:
            try:
                if zaid_of(n) // 1000 >= 90:
                    heavy.append(n)
            except ValueError:
                pass
        if heavy:
            raise ValueError(f"M{m} (cell {c['id']}) holds {', '.join(heavy[:3])} but doesn't "
                             "deplete: the power counts the depleting cells' fissions, so "
                             "every fissile material must deplete")


# ============================================================================ deck writing
def _table_for(za: int, lib: str, xs_dir) -> Optional[str]:
    """The neutron table MCNP would load for ZA with the region's library, else any."""
    if lib and xs_dir.by_name.get(f"{za}.{lib}"):
        return f"{za}.{lib}"
    c = xs_dir.candidates(za, ("c",))
    return c[0].name if c else None


def transport_rows(atoms: Dict[str, float], lib: str, xs_dir,
                   floor: float = 1e-12) -> Tuple[List[Tuple[str, float]], Dict[str, str]]:
    """M-card rows (table, atoms/cm³) of a composition: each nuclide with a table at the
    region's library, the rest folded into their natural element's table when it has one,
    and the ones left (no table) out of transport. Nuclides below ``floor`` of the atoms
    are left out (Bateman keeps them). Returns the rows and why each left-out one is."""
    from ..materials.matdb import zaid_of
    total = sum(atoms.values()) or 1.0
    rows: Dict[str, float] = {}
    out: Dict[str, str] = {}
    for n, v in sorted(atoms.items()):
        if v <= 0 or v / total < floor:
            continue
        try:
            za = zaid_of(n)
        except ValueError:
            out[n] = "not a nuclide MCNP names"
            continue
        tab = _table_for(za, lib, xs_dir)
        if tab is None:
            Z = za // 1000
            tab = _table_for(Z * 1000, lib, xs_dir)
            if tab is not None:
                out[n] = f"in {Z * 1000} (no table of its own)"
        if tab is None:
            out[n] = "no transport table (kept in the inventory only)"
            continue
        rows[tab] = rows.get(tab, 0.0) + v
    return sorted(rows.items(), key=lambda kv: -kv[1]), out


def _drop_block(text: str, tag: str, end: str) -> str:
    lines = text.split("\n")
    i = next((k for k, ln in enumerate(lines) if tag in ln), None)
    if i is None:
        return text
    j = next((k for k in range(i, len(lines)) if end in lines[k]), i)
    del lines[i:j + 1]
    return "\n".join(lines)


def material_numbers(text: str, cells: List[int]) -> Dict[int, int]:
    """New material numbers for the regions (from the next free thousand)."""
    from .. import deck
    clean = _drop_block(_drop_block(text, TAG, END), TALLY_TAG, TALLY_END)
    used = {m["id"] for m in deck.parse(clean)["materials"]}
    base = (max(used, default=0) // 1000 + 1) * 1000
    return {c: base + k + 1 for k, c in enumerate(cells)}


def write_materials(text: str, regions: List[Region], numbers: Dict[int, int], xs_dir,
                    when: str = "") -> Tuple[str, List[str]]:
    """The deck with each region's composition as its own M card (atom densities, the
    cell's density the total in atoms/b·cm), replacing an earlier depletion block."""
    from .. import deck
    syntax = deck.syntax
    text = _drop_block(text, TAG, END)
    lines = [f"c ---- {TAG}" + (f": {when}" if when else "") + " ----"]
    notes, dens = [], {}
    for r in regions:
        rows, left = transport_rows(r.atoms, r.lib, xs_dir)
        if not rows:
            raise ValueError(f"cell {r.cell}: nothing left with a transport table")
        tot = sum(v for _, v in rows)
        dens[r.cell] = tot * BARN
        lines += syntax.wrap(f"M{numbers[r.cell]}", [f"{t} {v / tot:.6e}" for t, v in rows],
                             f"cell {r.cell}")
        for n, why in list(left.items())[:3]:
            notes.append(f"cell {r.cell}: {n} {why}")
    lines.append(f"c ---- {END} ----")
    b = syntax.ensure_data_block(text)
    cards = syntax.cards(b.lines, *b.data)
    mats = [c for c in cards if c.name == "M"]
    at = (mats[-1].end + 1) if mats else b.data[1]
    text = syntax.splice(b, at, lines)
    for r in regions:
        text = deck.set_cell_material(text, r.cell, numbers[r.cell],
                                      float(f"{dens[r.cell]:.6e}"))
    return text, notes


# ============================================================================ S_N rates
Per = Dict[str, Dict[int, float]]                       # nuclide -> MT -> 1/s per atom
Prods = Dict[str, Dict[int, Dict[str, float]]]          # nuclide -> MT -> product -> share


@dataclass
class Rates:
    """One-group per-atom rates (1/s) by region cell -> nuclide -> MT (MT 1: total), the
    isomeric branching by cell -> nuclide -> MT -> product, each region's flux, and k."""
    by_cell: Dict[int, Per]
    products: Dict[int, Prods]
    flux: Dict[int, float]
    k: Optional[float] = None
    shape: Optional[np.ndarray] = None                  # (a KCODE warm start)
    # cell -> fissioning nuclide -> its fission-rate-weighted mean incident energy (eV),
    # where its fission yields are interpolated
    yield_e: Dict[int, Dict[str, float]] = field(default_factory=dict)


def _branches(nuc: str, mt: int, bounds_ev, group_rates) -> Optional[Dict[str, float]]:
    return decay.branch(nuc, mt, bounds_ev, group_rates)


def sn_rates(text: str, settings: dict, xsdir_path: str, norm: Norm, level: float, regions,
             numbers, samples=None, cache=None, guess=None):
    """S_N one-group rates of every region for the deck as written (its region M cards),
    at ``level`` × the nominal strength or power."""
    import ordinates as od
    from bateman.reactions import CHANNELS
    from ..runs import deterministic as D
    kcode = norm.mode == "power"
    s = {**settings, "source": "eigenvalue" if kcode else settings.get("source", "sdef")}
    b = D.build(text, s, xsdir_path, log=lambda m: None, cache=cache, samples=samples)
    opts = dict(quad=settings["quadrature"], pn=int(settings["pn"]), scheme=settings["scheme"],
                solver=settings["solver"], accel=settings.get("accel") or None,
                tol=float(settings["tol"]),
                groups="krylov" if settings["solver"] != "si" else "gs")
    k = None
    if kcode:
        e = od.eigenvalue(b.grid, b.xs, k0=(guess or {}).get("k", 1.0),
                          phi0=(guess or {}).get("shape"), **opts)
        phi, k = e.solution.scalar(), e.k
    else:
        f = od.forward(b.grid, b.xs, b.sources, [], fission=bool(settings.get("fission", True)),
                       **opts)
        phi = f.solution.scalar() / f.source_rate * float(norm.value) * level
    Gn = int(sum(1 for p in (b.xs.particles or ["n"] * b.xs.G) if p == "n"))
    bounds = np.asarray((b.xs.particle_bounds or {}).get("n", b.xs.bounds), float) * 1e6
    mat_of = {int(c[1]): i for i, c in enumerate(b.combos)}
    w = _weights(b)
    by_cell, prods, flux, groups, yield_e = {}, {}, {}, {}, {}
    for r in regions:
        if r.cell not in w:
            continue
        vox, wt = w[r.cell]
        pg = (phi[:Gn, vox] * wt).sum(1) / wt.sum()                     # (Gn,)
        mm = b.od_mats[mat_of[numbers[r.cell]]]
        out, pr, grp = {}, {}, {}
        for tab, _n, micro in b.lib.nuclides(mm):
            per = {}
            for key, sig in micro.responses.items():
                if not key.isdigit() or not (int(key) in CHANNELS or key == "1"):
                    continue
                mt = int(key)
                rg = np.asarray(sig[:Gn], float) * pg * BARN
                if rg.sum() > 0:
                    per[mt] = float(rg.sum())
                    grp[(tab, mt)] = rg
            for n in _nuclides_of(int(tab.split(".")[0]), r.atoms):
                out[n] = per
                if 18 in per:
                    e = decay.fission_energy(bounds, grp[(tab, 18)])
                    if e is not None:
                        yield_e.setdefault(r.cell, {})[n] = e
                for mt in per:
                    if mt != 1:
                        bb = _branches(n, mt, bounds, grp[(tab, mt)])
                        if bb:
                            pr.setdefault(n, {})[mt] = bb
        by_cell[r.cell], prods[r.cell], flux[r.cell], groups[r.cell] = out, pr, float(pg.sum()), 0
    if kcode:                         # scale the flux shape to the power
        fis = sum(r.volume * sum(v * by_cell[r.cell].get(n, {}).get(18, 0.0)
                                 for n, v in r.atoms.items())
                  for r in regions if r.cell in by_cell)
        if not fis > 0:
            raise ValueError("no fission in the depleting cells: the power can't be set")
        c = float(norm.value) * level / (norm.q * MEV * fis)
        for cell in by_cell:
            by_cell[cell] = {n: {mt: v * c for mt, v in per.items()}
                             for n, per in by_cell[cell].items()}
            flux[cell] *= c
    return Rates(by_cell, prods, flux, k, phi if kcode else None, yield_e), b.samples, bounds


def _nuclides_of(za: int, atoms: Dict[str, float]) -> List[str]:
    """The tracked nuclides a table stands for: itself, or a natural element's isotopes."""
    if za % 1000:
        n = decay.nuclide(za)
        return [n] if n else []
    Z = za // 1000
    return [n for n in atoms if decay.nuclide_za(n)[0] == Z]


# ============================================================================ Bateman
class _Quiet:
    def __enter__(self):
        self.w = warnings.catch_warnings()
        self.w.__enter__()
        warnings.simplefilter("ignore")

    def __exit__(self, *a):
        return self.w.__exit__(*a)


def transmute(atoms: Dict[str, float], rates: Per, seconds: float,
              products: Optional[Prods] = None,
              yield_e: Optional[Dict[str, float]] = None) -> Dict[str, float]:
    """A region's atoms after ``seconds`` at constant per-atom rates (and decay); with
    ``products``, the reactions' isomeric branching (else each goes to the residual's
    ground state); with ``yield_e`` {fissioning nuclide: eV}, its fission yields
    interpolated at that energy (``decay.yields_at``; else at 0.0253 eV)."""
    bt = decay._bt()
    rr = {decay._gnds(n): {mt: v for mt, v in per.items() if mt != 1}
          for n, per in rates.items() if n in atoms}
    rr = {k: v for k, v in rr.items() if v}
    init = {decay._gnds(n): v for n, v in atoms.items() if v > 0}
    data = decay.bateman_data()
    if products or yield_e:
        from bateman.data import ManualData, Stack
        over = ManualData()
        for n, per in (products or {}).items():
            for mt, to in per.items():
                over.set_products(decay._gnds(n), mt,
                                  {decay._gnds(p): f for p, f in to.items()})
        for n, e in (yield_e or {}).items():
            y = decay.yields_at(n, e) if n in atoms else None
            if y:
                over.add_fission_yields(decay._gnds(n), {decay._gnds(p): v
                                                         for p, v in y.items()})
        data = Stack(over, data)
    hist = [bt.Irradiate(float(seconds), rates=rr)] if rr else [bt.Decay(float(seconds))]
    with _Quiet():
        res = bt.Problem(data).run(init, hist, [float(seconds)])
    return {decay._ours(g): float(v) for g, v in zip(res.nuclides, res.atoms[-1]) if v > 0}


def _mean_energies(a: Dict[str, float], b: Dict[str, float]) -> Dict[str, float]:
    return {n: 0.5 * (a[n] + b[n]) if n in a and n in b else a.get(n, b.get(n))
            for n in set(a) | set(b)}


def _average(a: Per, b: Per) -> Per:
    out = {}
    for n in set(a) | set(b):
        pa, pb = a.get(n, {}), b.get(n, {})
        out[n] = {mt: 0.5 * (pa.get(mt, 0.0) + pb.get(mt, 0.0)) for mt in set(pa) | set(pb)}
    return out


def _mean_products(a: Prods, b: Prods) -> Prods:
    out: Prods = {}
    for n in set(a) | set(b):
        for mt in set(a.get(n, {})) | set(b.get(n, {})):
            pa, pb = a.get(n, {}).get(mt), b.get(n, {}).get(mt)
            if pa and pb:
                out.setdefault(n, {})[mt] = {p: 0.5 * (pa.get(p, 0.0) + pb.get(p, 0.0))
                                             for p in set(pa) | set(pb)}
            else:
                out.setdefault(n, {})[mt] = pa or pb
    return out


def step_error(pred: Dict[str, float], corr: Dict[str, float], rates: Per) -> Tuple[float, str]:
    """Largest relative predictor-corrector difference among the nuclides that matter
    (≥ SIGNIFICANT of the region's interaction rate or activity at the end), and which."""
    react = {n: v * rates.get(n, {}).get(1, 0.0) for n, v in corr.items()}
    act = {n: v * decay.decay_constant(n) for n, v in corr.items()}
    rt, at = sum(react.values()), sum(act.values())
    worst, who = 0.0, ""
    for n, v in corr.items():
        if v <= 0:
            continue
        if not ((rt > 0 and react[n] / rt >= SIGNIFICANT) or
                (at > 0 and act[n] / at >= SIGNIFICANT)):
            continue
        e = abs(pred.get(n, 0.0) - v) / v
        if e > worst:
            worst, who = e, n
    return worst, who


# ============================================================================ the plan
@dataclass
class Step:
    start: float                      # s
    length: float                     # s
    error: float                      # the predictor's error over the step (relative)
    limited_by: str                   # "cell 2: He-3"
    redone: int                       # how many times it was shortened
    flux_change: float                # largest relative change of a region's flux over it
    kind: str = "irradiate"           # or "cool" (no transport)
    level: float = 1.0
    k: Optional[float] = None         # KCODE: the S_N k at its start


@dataclass
class Plan:
    steps: List[Step] = field(default_factory=list)
    end: float = 0.0
    norm: dict = field(default_factory=dict)
    tol: float = TOL
    cells: List[int] = field(default_factory=list)
    numbers: Dict[int, int] = field(default_factory=dict)
    libs: Dict[int, str] = field(default_factory=dict)
    volumes: Dict[int, float] = field(default_factory=dict)
    bounds: List[float] = field(default_factory=list)   # S_N neutron group bounds (eV)
    notes: List[str] = field(default_factory=list)
    solves: int = 0
    seconds: float = 0.0
    # the S_N inventories at each step's start, then the end (a guide: MCNP decides)
    guide: List[Dict[int, Dict[str, float]]] = field(default_factory=list)
    # zones of a lattice's elements: {level, tol, materials, zone_of {element: zone},
    # zones {zone: {design, elements [[i, j, k]…]}}, hash (of the deck planned)}
    zoning: dict = field(default_factory=dict)

    def times(self) -> List[float]:
        return [s.start for s in self.steps] + [self.end]

    def as_dict(self) -> dict:
        d = asdict(self)
        for key in ("numbers", "libs", "volumes"):
            d[key] = {str(k): v for k, v in getattr(self, key).items()}
        d["guide"] = [{str(c): a for c, a in g.items()} for g in self.guide]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Plan":
        d = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**{**d, "steps": [Step(**s) for s in d["steps"]],
                      "numbers": {int(k): v for k, v in d["numbers"].items()},
                      "libs": {int(k): v for k, v in d["libs"].items()},
                      "volumes": {int(k): v for k, v in d.get("volumes", {}).items()},
                      "guide": [{int(c): a for c, a in g.items()} for g in d["guide"]]})


def plan(text: str, settings: dict, xsdir_path: str, norm: Norm, history: List[Period],
         tol: float = TOL, first: Optional[float] = None, log: Callable = print,
         cancelled: Callable[[], bool] = lambda: False, cache: Optional[str] = None,
         materials: Optional[Sequence[int]] = None, zoning: Optional[dict] = None) -> Plan:
    """The time steps of ``history`` at which to run MCNP, so that holding each step's
    start rates over it errs by at most ``tol`` (see the module's docstring). The cells of
    ``materials`` deplete (None: every material cell). ``zoning`` {"level": a lattice cell,
    "tol": 0.10}: that lattice's elements are grouped into zones (``zoned_plan``); without,
    a cell placed several times depletes as the average of its placements."""
    if not norm.value > 0:
        raise ValueError("give the " + ("power (W)" if norm.mode == "power" else
                                        "source strength (particles/s)"))
    history = [p for p in history if p.seconds > 0]
    if not any(p.kind == "irradiate" for p in history):
        raise ValueError("give an irradiation period (> 0)")
    if norm.mode == "power" and not is_kcode(text):
        raise ValueError("a power needs a KCODE deck; a fixed source takes a strength")
    materials = sorted(set(materials)) if materials else None
    check_cells(text, materials, norm)
    if zoning and zoning.get("level"):
        return zoned_plan(text, settings, xsdir_path, norm, history, int(zoning["level"]),
                          float(zoning.get("tol", ZONE_TOL)), tol, first, log, cancelled,
                          cache, materials)
    p = _plan(text, settings, xsdir_path, norm, history, tol, first, log, cancelled, cache,
              materials)
    from ..geometry import unfold
    many = {c: n for c, n in unfold.multiplicity(text).items() if n > 1 and c in p.cells}
    if many:
        p.notes.append(f"cell{'s' if len(many) > 1 else ''} "
                       f"{', '.join(map(str, list(many)[:8]))} placed "
                       f"{max(many.values())} times at most: each depletes as the average "
                       "of its placements (zones: Zone by)")
    return p


def _plan(text: str, settings: dict, xsdir_path: str, norm: Norm, history: List[Period],
          tol: float, first: Optional[float], log: Callable, cancelled: Callable[[], bool],
          cache: Optional[str], materials, record: bool = False) -> Plan:
    from ..nucdata import xsdir as xsd
    from ..runs import deterministic as D
    t0 = time.time()
    xs_dir = xsd.load(xsdir_path)
    log("S_N mesh and the deck's materials")
    s0 = {**settings, "source": "eigenvalue" if norm.mode == "power" else
          settings.get("source", "sdef")}
    b0 = D.build(text, s0, xsdir_path, log=lambda m: None, cache=cache)
    regions, notes = initial_regions(text, b0, xs_dir, materials)
    if not regions:
        raise ValueError("no material cell is found by the S_N mesh's sample points")
    from ..nucdata.nuclide_data import gap_text
    gap = gap_text(sorted({n for r in regions for n in r.atoms},
                          key=lambda n: decay.nuclide_za(n)))
    if gap:
        notes.append(gap + " (Data › Isomer branching)")
    numbers = material_numbers(text, [r.cell for r in regions])
    samples = b0.samples
    out = Plan(end=float(sum(p.seconds for p in history)), norm=asdict(norm), tol=tol,
               cells=[r.cell for r in regions], numbers=numbers,
               libs={r.cell: r.lib for r in regions},
               volumes={r.cell: r.volume for r in regions}, notes=notes)
    guess: dict = {}

    out.voxels = {c: len(v[0]) for c, v in _weights(b0).items()}
    out.records = []

    def rates_of(rs, when, level):
        nonlocal samples
        deck_k, _ = write_materials(text, rs, numbers, xs_dir, when)
        log(f"S_N solve ({when})")
        rt, samples, bounds = sn_rates(deck_k, settings, xsdir_path, norm, level, rs, numbers,
                                       samples, cache, guess)
        out.bounds = [float(x) for x in bounds]
        if rt.k is not None:
            guess.update(k=rt.k, shape=rt.shape)
        out.solves += 1
        if record:
            out.records.append(_compact(rs, rt))
        return rt

    def advance_with(rs, rates, h, prods=None, ye=None):
        return [Region(r.cell, r.volume, transmute(r.atoms, rates.get(r.cell, {}), h,
                                                   (prods or {}).get(r.cell),
                                                   (ye or {}).get(r.cell)), r.lib)
                for r in rs]

    t, state = 0.0, regions
    h = float(first) if first else None
    for per in history:
        t_end = t + per.seconds
        if per.kind == "cool":
            if cancelled():
                break
            out.guide.append({r.cell: dict(r.atoms) for r in state})
            out.steps.append(Step(t, per.seconds, 0.0, "", 0, 0.0, "cool", 0.0))
            log(f"cooling {per.seconds:.4g} s from {t:.4g} s")
            state = advance_with(state, {}, per.seconds)
            t = t_end
            continue
        if h is None:
            h = max(min(per.seconds, per.seconds * 1e-3), 1.0)
        r0 = rates_of(state, f"t = {t:.4g} s", per.level)
        if not any("fission yields at" in n for n in out.notes):
            note = yield_note(r0.yield_e)
            if note:
                out.notes.append(note)
        while t < t_end * (1 - 1e-12) and len(out.steps) < MAX_STEPS:
            if cancelled():
                out.notes.append("stopped before the end")
                break
            h = min(h, t_end - t)
            redone = 0
            while True:
                pred = advance_with(state, r0.by_cell, h, r0.products, r0.yield_e)
                r1 = rates_of(pred, f"predicted end of step {len(out.steps) + 1}", per.level)
                corr, err, who = [], 0.0, ""
                for r, p in zip(state, pred):
                    avg = _average(r0.by_cell.get(r.cell, {}), r1.by_cell.get(r.cell, {}))
                    pr = _mean_products(r0.products.get(r.cell, {}),
                                        r1.products.get(r.cell, {}))
                    ye = _mean_energies(r0.yield_e.get(r.cell, {}),
                                        r1.yield_e.get(r.cell, {}))
                    c = transmute(r.atoms, avg, h, pr, ye)
                    corr.append(Region(r.cell, r.volume, c, r.lib))
                    e, n = step_error(p.atoms, c, r1.by_cell.get(r.cell, {}))
                    if e > err:
                        err, who = e, f"cell {r.cell}: {n}"
                if err <= tol or h <= per.seconds * 1e-9 or cancelled():
                    break
                redone += 1
                h *= max(SHRINK, SAFETY * math.sqrt(tol / err))
                log(f"step {len(out.steps) + 1}: error {err:.1%} ({who}) over {tol:.0%}: "
                    f"shorter, {h:.4g} s")
            fc = max((abs(r1.flux.get(c, 0.0) - f) / f for c, f in r0.flux.items() if f > 0),
                     default=0.0)
            out.guide.append({r.cell: dict(r.atoms) for r in state})
            out.steps.append(Step(t, h, err, who, redone, fc, "irradiate", per.level, r0.k))
            log(f"step {len(out.steps)}: {h:.4g} s from {t:.4g} s, error {err:.2%} ({who})")
            t += h
            state = corr
            if t < t_end * (1 - 1e-12):
                r0 = rates_of(state, f"start of step {len(out.steps) + 1}", per.level)
            h *= GROW if err <= 0 else min(GROW, max(SHRINK, SAFETY * math.sqrt(tol / err)))
        t = t_end
    out.guide.append({r.cell: dict(r.atoms) for r in state})
    out.seconds = time.time() - t0
    return out


def yield_note(yield_e: Dict[int, Dict[str, float]]) -> str:
    """What energies the fission yields are interpolated at (over the regions)."""
    by: Dict[str, List[float]] = {}
    for per in yield_e.values():
        for n, e in per.items():
            if decay.yield_data().get(n):
                by.setdefault(n, []).append(e)
    if not by:
        return ""
    def ev(x):
        return f"{x:.3g} eV" if x < 1e3 else f"{x / 1e3:.3g} keV" if x < 1e6 else \
            f"{x / 1e6:.3g} MeV"
    parts = [f"{n} {ev(min(v))}" + (f"–{ev(max(v))}" if max(v) > min(v) * 1.001 else "")
             for n, v in sorted(by.items(), key=lambda kv: decay.nuclide_za(kv[0]))[:6]]
    return ("fission yields at each region's fission-weighted mean energy, interpolated "
            "(Data › Fission yields): " + ", ".join(parts) + " at the start")


def _compact(rs, rt) -> Dict[int, Dict[str, float]]:
    """Per region: its one-group flux and the per-atom rates of the reactions that matter
    (≥ SIGNIFICANT of its interaction rate) — what zones are compared by."""
    out = {}
    for r in rs:
        rates = rt.by_cell.get(r.cell, {})
        tot = sum(a * rates.get(n, {}).get(1, 0.0) for n, a in r.atoms.items())
        d = {"flux": float(rt.flux.get(r.cell, 0.0))}
        for n, a in r.atoms.items():
            for mt, v in rates.get(n, {}).items():
                if mt != 1 and tot > 0 and a * v >= SIGNIFICANT * tot:
                    d[f"{n} {mt}"] = float(v)
        out[r.cell] = d
    return out


def _difference(a: List[Dict[int, Dict[str, float]]], b) -> float:
    """The largest relative difference of two elements' rates (lists over the S_N solves of
    {original cell: {flux / "nuclide MT": rate}}), over what both have."""
    worst = 0.0
    for ra, rb in zip(a, b):
        for o, da in ra.items():
            db = rb.get(o)
            if not db:
                continue
            for k, x in da.items():
                y = db.get(k)
                if y is None:
                    continue
                m = max(abs(x), abs(y))
                if m > 0:
                    worst = max(worst, abs(x - y) / m)
    return worst


def zoned_plan(text: str, settings: dict, xsdir_path: str, norm: Norm, history, level: int,
               ztol: float, tol: float, first, log, cancelled, cache, materials) -> Plan:
    """The elements of lattice cell ``level`` grouped into zones: plan with every element on
    its own (``geometry.unfold.unfold_zones``, the cells below an element copied once for
    it), group the elements of one design whose S_N rates (one-group flux and the per-atom
    rates that matter, every region of the element, every S_N solve) agree within ``ztol``,
    then the plan of the zoned deck: the steps as planned, each zone's cells the volume-
    weighted average of its elements'."""
    import hashlib
    from ..geometry import unfold
    per_text, per = unfold.unfold_zones(text, level, None, materials)
    elements = per["elements"]
    if not elements:
        raise ValueError(f"lattice cell {level} has no element with a depleting material")
    log(f"zones: {len(elements)} elements of lattice cell {level}, planned one by one")
    p = _plan(per_text, settings, xsdir_path, norm, history, tol, first, log, cancelled, cache,
              materials, record=True)
    regions = set(p.cells)
    src = per["source"]
    cell_of: Dict[int, Dict[int, int]] = {}         # element -> {original cell: its cell}
    where: Dict[int, Tuple[int, int]] = {}          # its cell -> (element, original)
    for n, cells in per["zones"].items():
        cell_of[n] = {src.get(c, c): c for c in cells if c in regions}
        for o, c in cell_of[n].items():
            where[c] = (n, o)
    vec = {n: [{o: rec.get(c, {}) for o, c in cell_of[n].items()} for rec in p.records]
           for n in elements}
    # group: one design per zone; an element joins the zone it differs least from, if it is
    # within ztol of every element already there
    order = sorted(elements, key=lambda n: -sum(
        r.get("flux", 0.0) for rec in vec[n][:1] for r in rec.values()))
    zones: List[dict] = []
    for n in order:
        best, best_d = None, None
        for z in zones:
            if z["design"] != elements[n]["design"]:
                continue
            d = max(_difference(vec[n], vec[m]) for m in z["members"])
            if d <= ztol and (best_d is None or d < best_d):
                best, best_d = z, d
        if best is None:
            zones.append({"design": elements[n]["design"], "members": [n], "spread": 0.0})
        else:
            best["members"].append(n)
            best["spread"] = max(best["spread"], best_d)
    zones.sort(key=lambda z: min(z["members"]))
    zone_of = {n: k for k, z in enumerate(zones) for n in z["members"]}
    zoned_text, zr = unfold.unfold_zones(text, level, lambda n: zone_of[n], materials)
    zsrc = zr["source"]
    # the zoned deck's regions: each zone's cells (their elements' cells together), and
    # the cells outside the lattice as they were planned
    members: Dict[int, List[int]] = {}
    for k, cells in zr["zones"].items():
        for zc in cells:
            o = zsrc.get(zc, zc)
            m = [cell_of[n][o] for n in zones[k]["members"] if o in cell_of[n]]
            if m:
                members[zc] = m
    inside = {c for cs in per["zones"].values() for c in cs}
    for c in p.cells:
        if c not in inside:
            members[c] = [c]
    cells = sorted(members)
    vol = {zc: sum(p.volumes[c] for c in m) for zc, m in members.items()}
    guide = []
    for g in p.guide:
        row = {}
        for zc, m in members.items():
            atoms: Dict[str, float] = {}
            for c in m:
                for nuc, v in g.get(c, {}).items():
                    atoms[nuc] = atoms.get(nuc, 0.0) + v * p.volumes[c]
            row[zc] = {nuc: v / vol[zc] for nuc, v in atoms.items()} if vol[zc] > 0 else atoms
        guide.append(row)

    def relabel(s_: str) -> str:
        m = re.match(r"cell (\d+): (.*)", s_ or "")
        if not m or int(m.group(1)) not in where:
            return s_
        n, o = where[int(m.group(1))]
        i, j, k = elements[n]["index"]
        return f"cell {o} in [{i} {j} {k}]: {m.group(2)}"
    steps = [Step(**{**asdict(s_), "limited_by": relabel(s_.limited_by)}) for s_ in p.steps]
    vox = sorted(sum(p.voxels.get(c, 0) for c in cell_of[n].values()) for n in elements)
    notes = [f"Zones: {len(elements)} elements of lattice cell {level} "
             f"({len({e['design'] for e in elements.values()})} designs) → {len(zones)} zones; "
             f"the largest difference inside a zone {max(z['spread'] for z in zones):.1%} "
             f"(tolerance {ztol:.0%})"]
    if vox and vox[len(vox) // 2] < 4:
        notes.append(f"the S_N mesh puts a median of {vox[len(vox) // 2]} voxels in an element: "
                     "too coarse to tell neighbouring elements apart (a finer mesh)")
    for n_ in p.notes:                              # (the per-element deck's cell numbers)
        m = re.match(r"cell (\d+): (.*)", n_)
        if m and int(m.group(1)) in inside:
            c = int(m.group(1))
            n = next((k for k, cs in per["zones"].items() if c in cs), None)
            i, j, k = elements[n]["index"] if n in elements else ("?", "?", "?")
            n_ = f"cell {src.get(c, c)} in [{i} {j} {k}]: {m.group(2)}"
        notes.append(n_)
    out = Plan(steps=steps, end=p.end, norm=p.norm, tol=p.tol, cells=cells,
               numbers=material_numbers(zoned_text, cells),
               libs={zc: p.libs[members[zc][0]] for zc in cells}, volumes=vol,
               bounds=p.bounds, notes=notes, solves=p.solves, seconds=p.seconds, guide=guide,
               zoning={"level": level, "tol": ztol, "materials": materials,
                       "zone_of": {str(n): z for n, z in zone_of.items()},
                       "zones": [{"design": z["design"], "spread": z["spread"],
                                  "elements": [list(elements[n]["index"])
                                               for n in sorted(z["members"])]}
                                 for z in zones],
                       "hash": hashlib.sha1(text.encode()).hexdigest()})
    return out


def zoned_deck(text: str, p: "Plan") -> str:
    """The deck as the plan zoned it (the same deck it was planned on, refused otherwise)."""
    import hashlib
    from ..geometry import unfold
    z = p.zoning
    if not z:
        return text
    if hashlib.sha1(text.encode()).hexdigest() != z.get("hash"):
        raise ValueError("the deck changed since the plan: plan the steps again")
    zone_of = {int(n): k for n, k in z["zone_of"].items()}
    return unfold.unfold_zones(text, z["level"], lambda n: zone_of[n], z.get("materials"))[0]


# ============================================================================ MCNP steps
@dataclass
class State:
    """What the MCNP phase keeps between runs (saved beside the deck as JSON)."""
    steps: List[dict]                               # the plan's steps (start, length, kind…)
    norm: dict
    numbers: Dict[int, int]                         # region cell -> its M number
    libs: Dict[int, str]
    volumes: Dict[int, float]
    bounds: List[float]                             # E bins of the rate tallies (eV)
    step: int = 0                                   # the step whose deck is written
    inventories: List[Dict[int, Dict[str, float]]] = field(default_factory=list)
    tally: int = 0                                  # first rate tally number
    bins: Dict[int, List[Tuple[str, int]]] = field(default_factory=dict)  # cell -> FM bins
    k: List[Optional[float]] = field(default_factory=list)   # KCODE: each run's k
    counts: Dict[int, int] = field(default_factory=dict)      # region cell -> placements
    history: dict = field(default_factory=dict)     # the deck's history: base, run, last step

    @property
    def times(self) -> List[float]:
        return [s["start"] for s in self.steps] + \
            [self.steps[-1]["start"] + self.steps[-1]["length"]]

    def as_dict(self) -> dict:
        d = asdict(self)
        for key in ("numbers", "libs", "volumes", "bins", "counts"):
            d[key] = {str(k): v for k, v in getattr(self, key).items()}
        d["inventories"] = [{str(c): a for c, a in inv.items()} for inv in self.inventories]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "State":
        i = lambda m: {int(k): v for k, v in m.items()}            # noqa: E731
        return cls(d["steps"], d["norm"], i(d["numbers"]), i(d["libs"]), i(d["volumes"]),
                   d["bounds"], d["step"], [i(inv) for inv in d["inventories"]], d["tally"],
                   {int(k): [tuple(x) for x in v] for k, v in d["bins"].items()},
                   d.get("k", []), i(d.get("counts", {})), d.get("history") or {})

    def save(self, path) -> None:
        with open(path, "w") as fh:
            json.dump(self.as_dict(), fh)

    @classmethod
    def load(cls, path) -> "State":
        with open(path) as fh:
            return cls.from_dict(json.load(fh))


def transmuting_mts(tab: str, xs_dir) -> List[int]:
    """The MTs a table has (its ACE reaction list) that transmute, for FM bins."""
    from bateman.reactions import CHANNELS
    from ..nucdata import ace
    t = xs_dir.by_name.get(tab.lower()) or xs_dir.by_name.get(tab)
    if t is None:
        return []
    have = ace.reaction_mts(ace.read(str(xs_dir.file_path(t)), t.address, t.name))
    return [mt for mt in sorted(have) if mt in CHANNELS]


def _prune(atoms: Dict[str, float], floor: float = 1e-20) -> Dict[str, float]:
    tot = sum(atoms.values()) or 1.0
    return {n: v for n, v in atoms.items() if v / tot >= floor}


def start(text: str, p: Plan, xs_dir) -> Tuple[str, State, List[str]]:
    """Step 1's deck (zoned as planned; the regions' materials at t = 0 and the rate
    tallies) and the state the MCNP steps carry."""
    from ..geometry import unfold
    text = zoned_deck(text, p)
    mult = unfold.multiplicity(text)
    st = State([asdict(s) for s in p.steps], dict(p.norm), dict(p.numbers), dict(p.libs),
               dict(p.volumes), list(p.bounds), 0,
               [{c: dict(a) for c, a in p.guide[0].items()}],
               counts={c: mult.get(c, 1) for c in p.numbers if mult.get(c, 1) > 1})
    return step_deck(text, st, xs_dir)


def _label(st: State) -> str:
    s = st.steps[st.step]
    what = "cooling" if s["kind"] == "cool" else (
        f"irradiation at {s['level']:g} × nominal" if s["level"] != 1 else "irradiation")
    return f"step {st.step + 1} of {len(st.steps)}, t = {s['start']:.6g} s, {what}"


def step_deck(text: str, st: State, xs_dir) -> Tuple[str, State, List[str]]:
    """The deck for step ``st.step``: the regions' materials then, and (an irradiation
    step) the rate tallies."""
    regions = [Region(c, st.volumes.get(c, 0.0), st.inventories[-1][c], st.libs.get(c, ""))
               for c in sorted(st.numbers)]
    text = _drop_block(text, TALLY_TAG, TALLY_END)
    new, notes = write_materials(text, regions, st.numbers, xs_dir, _label(st))
    if st.steps[st.step]["kind"] != "cool":
        new = rate_tallies(new, st, xs_dir, lambda tab: transmuting_mts(tab, xs_dir))
    return new, st, notes


def advance(text: str, st: State, mctal_path: Optional[str], xs_dir) -> Tuple[str, State, List[str]]:
    """After MCNP ran step ``st.step``'s deck (or, a cooling step, without a run): the
    step's rates held over it (Bateman, no corrector), the next step's deck and state."""
    if st.step >= len(st.steps):
        raise ValueError("the last step is done")
    s = st.steps[st.step]
    notes = []
    if s["kind"] == "cool":
        inv = {c: _prune(transmute(a, {}, s["length"])) for c, a in st.inventories[-1].items()}
        st.k.append(None)
    else:
        if not mctal_path:
            raise ValueError(f"step {st.step + 1} is an irradiation: give its run's MCTAL")
        rates, prods, worst, k, ye = read_rates(mctal_path, st)
        st.k.append(k)
        inv = {c: _prune(transmute(a, rates.get(c, {}), s["length"], prods.get(c),
                                   ye.get(c)))
               for c, a in st.inventories[-1].items()}
        if worst[0] > 0.1:
            notes.append(f"the rate of {worst[1]} has a {worst[0]:.0%} relative error in "
                         "this run: more histories would make the step's transmutation surer")
    st.inventories.append(inv)
    st.step += 1
    if st.step == len(st.steps):
        regions = [Region(c, st.volumes.get(c, 0.0), inv[c], st.libs.get(c, ""))
                   for c in sorted(inv)]
        new, n2 = write_materials(_drop_block(text, TALLY_TAG, TALLY_END), regions,
                                  st.numbers, xs_dir, f"end, t = {st.times[-1]:.6g} s")
        return new, st, notes + n2
    new, st, n2 = step_deck(text, st, xs_dir)
    return new, st, notes + n2


def rate_tallies(text: str, st: State, xs_dir, mts_of: Callable[[str], List[int]]) -> str:
    """The deck with one F4 per region, FM bins for every transported nuclide's
    transmuting reactions, each through a single-nuclide material (MCNP's own per-atom
    rates, per source particle), and E bins on the S_N groups (for the branching)."""
    from .. import deck
    syntax = deck.syntax
    text = _drop_block(text, TALLY_TAG, TALLY_END)
    parsed = deck.parse(text)
    used_m = {m["id"] for m in parsed["materials"]}
    used_t = {int(t["id"]) for t in parsed.get("tallies") or []}
    nmat = max(used_m, default=0) + 1
    if not st.tally:
        n = (max([t for t in used_t if t % 10 == 4] + [0]) // 10 + 1) * 10 + 4
        while any(x in used_t for x in range(n, n + 10 * len(st.numbers), 10)):
            n += 10
        st.tally = n
    n = st.tally
    tables: Dict[str, int] = {}
    lines = [f"c ---- {TALLY_TAG} ----"]
    ebins = [f"{e / 1e6:.6g}" for e in sorted(st.bounds)[1:]] if st.bounds else []
    bins: Dict[int, List[Tuple[str, int]]] = {}
    mlines = []
    inv = st.inventories[-1]
    for k, cell in enumerate(sorted(st.numbers)):
        rows, _ = transport_rows(inv[cell], st.libs.get(cell, ""), xs_dir)
        fm, cb = [], []
        for tab, _v in rows:
            for mt in mts_of(tab):
                if tab not in tables:
                    tables[tab] = nmat
                    mlines += syntax.wrap(f"M{nmat}", [f"{tab} 1"], "rate tally nuclide")
                    nmat += 1
                fm.append(f"(1 {tables[tab]} {mt})")
                cb.append((tab, mt))
        if not fm:
            continue
        tn = n + 10 * k
        lines += syntax.wrap(f"F{tn}:n", [str(cell)], f"rates in cell {cell}")
        lines += syntax.wrap(f"FM{tn}", fm)
        if ebins:
            lines += syntax.wrap(f"E{tn}", ebins)
        bins[cell] = cb
    st.bins = bins
    lines += mlines + [f"c ---- {TALLY_END} ----"]
    b = syntax.ensure_data_block(text)
    return syntax.splice(b, b.data[1], lines)


def read_rates(mctal_path: str, st: State):
    """From a run of the step's deck: per-atom rates (1/s) by region, nuclide and MT, the
    isomeric branching (its group rates averaged over the branching data), the largest
    relative error among the rates that count (value, "cell: nuclide MT"), k (KCODE),
    and each fissioning nuclide's fission-weighted mean energy (eV) by region (its fission
    rate's E bins), where its yields are interpolated."""
    from ..runs import mctal as M
    mc = M.read(mctal_path)
    raw: Dict[int, Dict[str, Dict[int, float]]] = {}
    prods: Dict[int, Prods] = {}
    yield_e: Dict[int, Dict[str, float]] = {}
    worst = (0.0, "")
    norm = Norm(**st.norm)
    for k, cell in enumerate(sorted(st.numbers)):
        cb = st.bins.get(cell)
        if not cb:
            continue
        t = mc.tallies.get(st.tally + 10 * k)
        if t is None:
            raise ValueError(f"the MCTAL has no tally {st.tally + 10 * k}: is it the run of "
                             f"step {st.step + 1}'s deck?")
        tot = {"e": -1} if t.axes["e"].has_total else None     # (the E bins' total)
        vals, errs = t.line("m", tot)
        if vals.size != len(cb):
            raise ValueError(f"tally {st.tally + 10 * k}: {vals.size} FM bins, expected "
                             f"{len(cb)} (is it the run of step {st.step + 1}'s deck?)")
        atoms = st.inventories[-1][cell]
        # MCNP's F4 of a cell placed n times sums its placements over one placement's
        # volume (manual §5.9.1.5.5): / n is their average
        vals = vals / max(1, st.counts.get(cell, 1))
        per: Dict[str, Dict[int, float]] = {}
        for j, ((tab, mt), v, e) in enumerate(zip(cb, vals, errs)):
            for nuc in _nuclides_of(int(tab.split(".")[0]), atoms):
                per.setdefault(nuc, {})[mt] = float(v) * BARN
                if v * atoms.get(nuc, 0.0) > 0 and e > worst[0]:
                    worst = (float(e), f"cell {cell}: {nuc} MT {mt}")
                if st.bounds:
                    g, _ = t.line("e", {"m": j})             # (E bins rising, as written)
                    if g.size != len(st.bounds) - 1:
                        continue
                    if mt == 18:
                        fe = decay.fission_energy(sorted(st.bounds), g)
                        if fe is not None:
                            yield_e.setdefault(cell, {})[nuc] = fe
                        continue
                    bb = decay.branch(nuc, mt, sorted(st.bounds), g)
                    if bb:
                        prods.setdefault(cell, {}).setdefault(nuc, {})[mt] = bb
        raw[cell] = per
    keff = None
    if norm.mode == "power":
        fis = sum(st.volumes.get(c, 0.0) * sum(v * raw.get(c, {}).get(n, {}).get(18, 0.0)
                                               for n, v in st.inventories[-1][c].items())
                  for c in raw)
        if not fis > 0:
            raise ValueError("no fission in the run's rate tallies: the power can't be set")
        level = st.steps[st.step]["level"]
        scale = norm.value * level / (norm.q * MEV * fis)
        keff = _keff(mctal_path)
    else:
        scale = norm.value * st.steps[st.step]["level"]
    rates = {c: {n: {mt: v * scale for mt, v in per.items()} for n, per in p.items()}
             for c, p in raw.items()}
    return rates, prods, worst, keff, yield_e


def _keff(mctal_path: str) -> Optional[float]:
    """The run's combined k (MCTAL's KCODE block), when it has one."""
    try:
        from ..runs import mctal as M
        kc = M.read(mctal_path).kcode
        f = kc.final() if kc is not None else {}
        k = f.get("avg keff (col/abs/trk-len)") or f.get("keff (col/abs/trk-len)")
        return float(k) if k else None
    except (AttributeError, ValueError, OSError):
        return None
