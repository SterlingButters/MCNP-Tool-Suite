"""Depletion / activation of a deck's materials under its own source: when to stop and
redo the transport, and the transmuted materials between MCNP runs. No Dash.

Two phases (docs/design-notes.md, "Depletion steps"):

1. **Plan** (``plan``): the S_N solve stands in for MCNP to find the time steps. Each step:
   S_N at the start composition -> one-group rates per region, nuclide and reaction ->
   Bateman over the step (the *predictor*, what an MCNP step does: rates held at the
   start) -> S_N at the predicted end -> Bateman again with the start and end rates
   averaged (the *corrector*). The predictor-corrector difference is the predictor's error;
   the step is kept if no nuclide that matters is off by more than ``tol`` (5 %), and the
   next step is sized from it (h·0.9·√(tol/err), between 0.2 h and 4 h; a step over tol is
   redone shorter). "Matters": at least ``SIGNIFICANT`` of its region's interaction rate or
   activity. The schedule is the output; the S_N inventories are only a guide.
2. **MCNP steps** (``rate_tallies`` / ``transmute``): the deck of step k gets one F4 per
   region with FM bins for every nuclide's transmuting reactions (single-nuclide materials,
   so MCNP's own continuous-energy rates); after its run, ``transmute`` reads the MCTAL,
   runs Bateman over the step with those rates held constant (no corrector: MCNP is the
   truth, the plan sized the step for it), and writes the next deck: the regions' materials
   as explicit M cards. The whole inventory (nuclides without transport tables too) is kept
   in the state (``State``, saved beside the deck as JSON).

Regions are the deck's material cells that own voxels of the S_N mesh (each cell
everywhere it appears: repeated structures are not split per instance). Units: atoms/cm³
for compositions, 1/s for per-atom rates, the source strength in particles/s.
"""
from __future__ import annotations

import json
import math
import time
import warnings
from dataclasses import dataclass, field, asdict
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from . import decay

TOL = 0.05                    # step error limit (relative, on the nuclides that matter)
SIGNIFICANT = 1e-3            # share of a region's interaction rate or activity that matters
GROW, SHRINK, SAFETY = 4.0, 0.2, 0.9
MAX_STEPS = 400
TAG = "depletion materials (written by the MCNP suite)"
END = "end of depletion materials"
TALLY_TAG = "depletion rate tallies (written by the MCNP suite)"
TALLY_END = "end of depletion rate tallies"
BARN = 1e-24


# ============================================================================ regions
@dataclass
class Region:
    cell: int
    mat: int                          # the material it had in the deck
    rho: float                        # its density in the deck (MCNP sign)
    volume: float                     # cm³ of S_N voxels it owns (for inventories)
    atoms: Dict[str, float]           # atoms/cm³ by nuclide
    lib: str = ""                     # neutron library suffix its tables come from


def _cells_on_mesh(built) -> Dict[int, float]:
    """cm³ of the mesh each deck cell owns (majority cell per voxel)."""
    vol = np.asarray(built.grid.volume, float)
    out: Dict[int, float] = {}
    for c, v in zip(built.cell_of, vol):
        out[int(c)] = out.get(int(c), 0.0) + float(v)
    return out


def initial_regions(text: str, built, xs_dir) -> Tuple[List[Region], List[str]]:
    """The deck's material cells on the S_N mesh, with their compositions."""
    from .. import deck
    from ..nucdata import resolve
    parsed = deck.parse(text)
    mats = {m["id"]: m for m in parsed["materials"]}
    owned = _cells_on_mesh(built)
    out, notes = [], []
    for c in parsed["cells"]:
        if not c.get("mat") or c["id"] not in owned:
            if c.get("mat") and c["id"] not in owned:
                notes.append(f"cell {c['id']} owns no voxel of the mesh: not depleted "
                             "(refine the mesh)")
            continue
        atoms = decay.material_atoms(text, c["mat"], c.get("rho"), 1.0)
        rows = resolve.resolve_material(mats[c["mat"]], parsed["m0"], ["n"], xs_dir)["neutron"]
        libs = [r["lib"] for r in rows if r.get("lib")]
        lib = max(set(libs), key=libs.count) if libs else ""
        out.append(Region(int(c["id"]), int(c["mat"]), float(c["rho"]), owned[c["id"]],
                          atoms, lib))
    return out, notes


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
    """New material numbers for the regions (the next free thousand)."""
    from .. import deck
    used = {m["id"] for m in deck.parse(_drop_block(text, TAG, END))["materials"]}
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
        items = [f"{t} {v / tot:.6e}" for t, v in rows]
        lines += syntax.wrap(f"M{numbers[r.cell]}", items, f"cell {r.cell}")
        for n, why in list(left.items())[:3]:
            notes.append(f"cell {r.cell}: {n} {why}")
    lines.append(f"c ---- {END} ----")
    b = syntax.ensure_data_block(text)
    cards = syntax.cards(b.lines, *b.data)
    mats = [c for c in cards if c.name == "M"]
    at = (mats[-1].end + 1) if mats else b.data[1]
    text = syntax.splice(b, at, lines)
    for r in regions:
        text = deck.set_cell_material(text, r.cell, numbers[r.cell], float(f"{dens[r.cell]:.6e}"))
    return text, notes


# ============================================================================ S_N rates
@dataclass
class Rates:
    """One-group per-atom rates (1/s) by region cell -> nuclide -> MT (and "1": total)."""
    by_cell: Dict[int, Dict[str, Dict[int, float]]]
    flux: Dict[int, float]            # region total flux (n/cm²/s)


def sn_rates(text: str, settings: dict, xsdir_path: str, strength: float, regions,
             numbers, samples=None, cache=None, log: Callable = print):
    """S_N one-group rates of every region for the deck as written (its region M cards)."""
    import ordinates as od
    from ..runs import deterministic as D
    from bateman.reactions import CHANNELS
    b = D.build(text, settings, xsdir_path, log=lambda m: None, cache=cache, samples=samples)
    opts = dict(quad=settings["quadrature"], pn=int(settings["pn"]), scheme=settings["scheme"],
                solver=settings["solver"], accel=settings.get("accel") or None,
                tol=float(settings["tol"]), fission=bool(settings.get("fission", True)),
                groups="krylov" if settings["solver"] != "si" else "gs")
    f = od.forward(b.grid, b.xs, b.sources, [], **opts)
    phi = f.solution.scalar() / f.source_rate * float(strength)          # (G, voxels)
    vol = np.asarray(b.grid.volume, float)
    Gn = int(sum(1 for p in (b.xs.particles or ["n"] * b.xs.G) if p == "n"))
    mat_of = {int(k[1]): i for i, k in enumerate(b.combos)}
    by_cell, flux = {}, {}
    for r in regions:
        sel = b.cell_of == r.cell
        w = vol[sel]
        if not w.sum():
            continue
        pg = (phi[:Gn, sel] * w).sum(1) / w.sum()                       # (Gn,)
        flux[r.cell] = float(pg.sum())
        mm = b.od_mats[mat_of[numbers[r.cell]]]
        out: Dict[str, Dict[int, float]] = {}
        for tab, _n, micro in b.lib.nuclides(mm):
            za = int(tab.split(".")[0])
            per: Dict[int, float] = {}
            for key, sig in micro.responses.items():
                if not key.isdigit():
                    continue
                mt = int(key)
                if mt in CHANNELS or mt == 1:
                    v = float(np.dot(sig[:Gn], pg)) * BARN
                    if v > 0:
                        per[mt] = v
            names = _nuclides_of(za, r.atoms)
            for n in names:
                out[n] = per
        by_cell[r.cell] = out
    return Rates(by_cell, flux), b.samples


def _nuclides_of(za: int, atoms: Dict[str, float]) -> List[str]:
    """The tracked nuclides a table stands for: itself, or a natural element's isotopes."""
    if za % 1000:
        n = decay.nuclide(za)
        return [n] if n else []
    Z = za // 1000
    return [n for n in atoms if decay.nuclide_za(n)[0] == Z]


# ============================================================================ Bateman
def _quiet():
    w = warnings.catch_warnings()
    w.__enter__()
    warnings.simplefilter("ignore")
    return w


def transmute(atoms: Dict[str, float], rates: Dict[str, Dict[int, float]],
              seconds: float) -> Dict[str, float]:
    """A region's atoms after ``seconds`` at constant per-atom rates (and decay)."""
    bt = decay._bt()
    rr = {decay._gnds(n): {mt: v for mt, v in per.items() if mt != 1}
          for n, per in rates.items() if n in atoms}
    rr = {k: v for k, v in rr.items() if v}
    init = {decay._gnds(n): v for n, v in atoms.items() if v > 0}
    w = _quiet()
    try:
        res = bt.Problem(decay.bateman_data()).run(
            init, [bt.Irradiate(float(seconds), rates=rr)], [float(seconds)])
    finally:
        w.__exit__(None, None, None)
    out = {}
    for g, v in zip(res.nuclides, res.atoms[-1]):
        if v > 0:
            out[decay._ours(g)] = float(v)
    return out


def _average(a: Dict[str, Dict[int, float]], b: Dict[str, Dict[int, float]]):
    out = {}
    for n in set(a) | set(b):
        pa, pb = a.get(n, {}), b.get(n, {})
        out[n] = {mt: 0.5 * (pa.get(mt, 0.0) + pb.get(mt, 0.0)) for mt in set(pa) | set(pb)}
    return out


def step_error(pred: Dict[str, float], corr: Dict[str, float],
               rates: Dict[str, Dict[int, float]]) -> Tuple[float, str]:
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


@dataclass
class Plan:
    steps: List[Step] = field(default_factory=list)
    end: float = 0.0
    strength: float = 0.0
    tol: float = TOL
    cells: List[int] = field(default_factory=list)
    numbers: Dict[int, int] = field(default_factory=dict)
    libs: Dict[int, str] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)
    solves: int = 0
    seconds: float = 0.0
    # the S_N inventories at each step's start (a guide: MCNP decides), cell -> atoms/cm³
    guide: List[Dict[int, Dict[str, float]]] = field(default_factory=list)

    def times(self) -> List[float]:
        return [s.start for s in self.steps] + [self.end]

    def as_dict(self) -> dict:
        d = asdict(self)
        d["numbers"] = {str(k): v for k, v in self.numbers.items()}
        d["libs"] = {str(k): v for k, v in self.libs.items()}
        d["guide"] = [{str(c): a for c, a in g.items()} for g in self.guide]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Plan":
        return cls(**{**d, "steps": [Step(**s) for s in d["steps"]],
                      "numbers": {int(k): v for k, v in d["numbers"].items()},
                      "libs": {int(k): v for k, v in d["libs"].items()},
                      "guide": [{int(c): a for c, a in g.items()} for g in d["guide"]]})


def plan(text: str, settings: dict, xsdir_path: str, strength: float, end: float,
         tol: float = TOL, first: Optional[float] = None, log: Callable = print,
         cancelled: Callable[[], bool] = lambda: False, cache: Optional[str] = None) -> Plan:
    """The time steps from 0 to ``end`` (s) at which to run MCNP, so that holding each
    step's start rates over it errs by at most ``tol`` (see the module's docstring)."""
    from ..nucdata import xsdir as xsd
    from ..runs import deterministic as D
    if not strength > 0:
        raise ValueError("give the source strength (particles/s)")
    if not end > 0:
        raise ValueError("give the irradiation time (> 0)")
    t0 = time.time()
    xs_dir = xsd.load(xsdir_path)
    log("S_N mesh and the deck's materials")
    b0 = D.build(text, settings, xsdir_path, log=lambda m: None, cache=cache)
    regions, notes = initial_regions(text, b0, xs_dir)
    regions = [r for r in regions if r.cell in set(int(c) for c in b0.cell_of)]
    if not regions:
        raise ValueError("no material cell owns a voxel of the S_N mesh")
    numbers = material_numbers(text, [r.cell for r in regions])
    samples = b0.samples
    out = Plan(end=float(end), strength=float(strength), tol=tol,
               cells=[r.cell for r in regions], numbers=numbers,
               libs={r.cell: r.lib for r in regions}, notes=notes)

    def rates_of(rs, when):
        nonlocal samples
        deck_k, _ = write_materials(text, rs, numbers, xs_dir, when)
        log(f"S_N solve ({when})")
        rt, samples = sn_rates(deck_k, settings, xsdir_path, strength, rs, numbers,
                               samples, cache)
        out.solves += 1
        return rt

    t = 0.0
    h = float(first) if first else max(min(end, end * 1e-3), 1.0)
    state = regions
    r0 = rates_of(state, "t = 0")
    while t < end * (1 - 1e-9) and len(out.steps) < MAX_STEPS:
        if cancelled():
            out.notes.append("stopped before the end")
            break
        h = min(h, end - t)
        redone = 0
        while True:
            pred = [Region(r.cell, r.mat, r.rho, r.volume,
                           transmute(r.atoms, r0.by_cell.get(r.cell, {}), h), r.lib)
                    for r in state]
            r1 = rates_of(pred, f"predicted end of step {len(out.steps) + 1}")
            corr, err, who = [], 0.0, ""
            for r, p in zip(state, pred):
                avg = _average(r0.by_cell.get(r.cell, {}), r1.by_cell.get(r.cell, {}))
                c = transmute(r.atoms, avg, h)
                corr.append(Region(r.cell, r.mat, r.rho, r.volume, c, r.lib))
                e, n = step_error(p.atoms, c, r1.by_cell.get(r.cell, {}))
                if e > err:
                    err, who = e, f"cell {r.cell}: {n}"
            if err <= tol or h <= end * 1e-9 or cancelled():
                break
            redone += 1
            h *= max(SHRINK, SAFETY * math.sqrt(tol / err))
            log(f"step {len(out.steps) + 1}: error {err:.1%} ({who}) over {tol:.0%}: "
                f"shorter, {h:.4g} s")
        fc = max((abs(r1.flux.get(c, 0.0) - f) / f for c, f in r0.flux.items() if f > 0),
                 default=0.0)
        out.guide.append({r.cell: dict(r.atoms) for r in state})
        out.steps.append(Step(t, h, err, who, redone, fc))
        log(f"step {len(out.steps)}: {h:.4g} s from {t:.4g} s, error {err:.2%} ({who})")
        t += h
        state = corr
        if t < end * (1 - 1e-9):
            r0 = rates_of(state, f"start of step {len(out.steps) + 1}")
        grow = GROW if err <= 0 else min(GROW, max(SHRINK, SAFETY * math.sqrt(tol / err)))
        h *= grow
    out.guide.append({r.cell: dict(r.atoms) for r in state})
    out.seconds = time.time() - t0
    return out


# ============================================================================ MCNP steps
@dataclass
class State:
    """What the MCNP phase keeps between runs (saved beside the deck as JSON)."""
    times: List[float]                              # step boundaries (s), from the plan
    strength: float                                 # source particles/s
    numbers: Dict[int, int]                         # region cell -> its M number
    libs: Dict[int, str]
    step: int = 0                                   # the step whose deck is written
    inventories: List[Dict[int, Dict[str, float]]] = field(default_factory=list)
    tally: int = 0                                  # first rate tally number
    bins: Dict[int, List[Tuple[str, int]]] = field(default_factory=dict)  # cell -> FM bins

    def as_dict(self) -> dict:
        d = asdict(self)
        d["numbers"] = {str(k): v for k, v in self.numbers.items()}
        d["libs"] = {str(k): v for k, v in self.libs.items()}
        d["inventories"] = [{str(c): a for c, a in inv.items()} for inv in self.inventories]
        d["bins"] = {str(k): v for k, v in self.bins.items()}
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "State":
        return cls(d["times"], d["strength"], {int(k): v for k, v in d["numbers"].items()},
                   {int(k): v for k, v in d["libs"].items()}, d["step"],
                   [{int(c): a for c, a in inv.items()} for inv in d["inventories"]],
                   d["tally"], {int(k): [tuple(x) for x in v] for k, v in d["bins"].items()})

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
    """Step 0's deck (the regions' materials at t = 0 and the rate tallies) and the state
    the MCNP steps carry."""
    st = State(p.times(), p.strength, dict(p.numbers), dict(p.libs), 0,
               [{c: dict(a) for c, a in p.guide[0].items()}])
    return step_deck(text, st, xs_dir)


def step_deck(text: str, st: State, xs_dir) -> Tuple[str, State, List[str]]:
    """The deck for step ``st.step``: the regions' materials then, and the rate tallies."""
    regions = [Region(c, 0, 0.0, 0.0, st.inventories[-1][c], st.libs.get(c, ""))
               for c in sorted(st.numbers)]
    t = st.times[st.step]
    text = _drop_block(text, TALLY_TAG, TALLY_END)
    new, notes = write_materials(text, regions, st.numbers, xs_dir,
                                 f"step {st.step + 1} of {len(st.times) - 1}, t = {t:.6g} s")
    new = rate_tallies(new, st, xs_dir, lambda tab: transmuting_mts(tab, xs_dir))
    return new, st, notes


def advance(text: str, st: State, mctal_path: str, xs_dir) -> Tuple[str, State, List[str]]:
    """After MCNP ran step ``st.step``'s deck: its rates held over the step (Bateman, no
    corrector), the next step's deck and state."""
    if st.step >= len(st.times) - 1:
        raise ValueError("the last step is done")
    rates, worst = read_rates(mctal_path, st)
    h = st.times[st.step + 1] - st.times[st.step]
    inv = {}
    for c, atoms in st.inventories[-1].items():
        inv[c] = _prune(transmute(atoms, rates.get(c, {}), h))
    st.inventories.append(inv)
    st.step += 1
    notes = []
    if worst[0] > 0.1:
        notes.append(f"the rate of {worst[1]} has a {worst[0]:.0%} relative error in this run: "
                     "more histories would make the step's transmutation surer")
    if st.step == len(st.times) - 1:
        regions = [Region(c, 0, 0.0, 0.0, inv[c], st.libs.get(c, "")) for c in sorted(inv)]
        new, n2 = write_materials(_drop_block(text, TALLY_TAG, TALLY_END), regions, st.numbers,
                                  xs_dir, f"end, t = {st.times[-1]:.6g} s")
        return new, st, notes + n2
    new, st, n2 = step_deck(text, st, xs_dir)
    return new, st, notes + n2


def rate_tallies(text: str, st: State, xs_dir, mts_of: Callable[[str], List[int]]) -> str:
    """The deck with one F4 per region and FM bins for every transported nuclide's
    transmuting reactions, each through a single-nuclide material: MCNP's own per-atom
    reaction rates (per source particle; ×1e-24 × strength for 1/s)."""
    from .. import deck
    syntax = deck.syntax
    text = _drop_block(text, TALLY_TAG, TALLY_END)
    parsed = deck.parse(text)
    used_m = {m["id"] for m in parsed["materials"]}
    used_t = {int(t["id"]) for t in parsed.get("tallies") or []}
    nmat = max(used_m, default=0) + 1
    tables: Dict[str, int] = {}
    lines = [f"c ---- {TALLY_TAG} ----"]
    n = st.tally or (max([t for t in used_t if t % 10 == 4] + [0]) // 10 + 1) * 10 + 4
    if not st.tally:
        while any(x in used_t for x in range(n, n + 10 * len(st.numbers), 10)):
            n += 10
    st.tally = n
    bins: Dict[int, List[Tuple[str, int]]] = {}
    mlines = []
    inv = st.inventories[-1]
    for k, (cell, mnum) in enumerate(sorted(st.numbers.items())):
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
        bins[cell] = cb
    st.bins = bins
    lines += mlines + [f"c ---- {TALLY_END} ----"]
    b = syntax.ensure_data_block(text)
    return syntax.splice(b, b.data[1], lines)


def read_rates(mctal_path: str, st: State):
    """Per-atom rates (1/s) by region, nuclide and MT from a run of the step's deck, and
    the largest relative error among the rates that count (value, "cell: nuclide MT")."""
    from ..runs import mctal as M
    mc = M.read(mctal_path)
    out: Dict[int, Dict[str, Dict[int, float]]] = {}
    worst = (0.0, "")
    for k, (cell, mnum) in enumerate(sorted(st.numbers.items())):
        cb = st.bins.get(cell)
        if not cb:
            continue
        t = mc.tallies.get(st.tally + 10 * k)
        if t is None:
            raise ValueError(f"the MCTAL has no tally {st.tally + 10 * k}: is it the run of "
                             f"step {st.step + 1}'s deck?")
        vals, errs = t.line("m")
        if vals.size != len(cb):
            raise ValueError(f"tally {st.tally + 10 * k}: {vals.size} FM bins, expected "
                             f"{len(cb)} (is it the run of step {st.step + 1}'s deck?)")
        per: Dict[str, Dict[int, float]] = {}
        atoms = st.inventories[-1][cell]
        for (tab, mt), v, e in zip(cb, vals, errs):
            r = float(v) * BARN * st.strength
            for nuc in _nuclides_of(int(tab.split(".")[0]), atoms):
                per.setdefault(nuc, {})[mt] = r
                if r * atoms.get(nuc, 0.0) > 0 and e > worst[0]:
                    worst = (float(e), f"cell {cell}: {nuc} MT {mt}")
        out[cell] = per
    return out, worst
