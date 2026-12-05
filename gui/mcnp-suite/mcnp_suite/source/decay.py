"""Decay sources: what a nuclide (or a cell's material) emits, and the MCNP source cards
for it. No Dash here.

Data (data/decay/, written by tools/build_decay.py):
    lines.json.gz   emissions per decay, UKAEA decay_2012 (FISPACT-II), 1913 nuclides:
                    g gamma, x x-ray (incl. 511 keV annihilation photons), e discrete
                    electrons (conversion, Auger), b- beta end points, ec EC/beta+
                    transition energies, a alphas, n neutrons (delayed-neutron emitters)
    chains.json.gz  ENDF/B-VIII.0 half-lives, daughters, branchings (incl. SF)
    yields.json.gz  ENDF/B-VIII.0 neutron-induced fission product yields
    sf.json         MCNP 6.3.2 manual Listing 5.29: Watt a, b, SF neutron yield (n/s/g), ν̄

Pieces:
    nuclide("Co60") / nuclide(27060)        -> "Co-60"
    age(atoms, seconds)                       decay with ingrowth: the user's bateman package
                                              (CRAM-48), fed the ENDF/B-VIII.0 chains
    activities(atoms)                         Bq per nuclide
    emissions(atoms, particles)               {particle: Emission} (rates per second)
    cell_atoms(text, cell, volume)            atoms per nuclide in a cell, from its M card
                                              and density (natural elements expanded)
    binned(emission, binning)                lines + continua as one histogram on a library binning
    write_source(text, emissions, …)          the SDEF's PAR / ERG (and WGT) + SI/SP/DS
                                              cards (lines or histogram); the rest of the
                                              SDEF (position, direction) is left alone

Beta (and positron) continua are not tabulated in the data, only end points: their shapes
are the allowed shape N(W) ∝ F(Z, W) p W (W0 − W)² with the relativistic point-nucleus
Fermi function (finite-size factor (2pR)^(2γ−2)); mean energies agree with the data's to a
few per cent for allowed transitions (unique / non-unique forbidden shapes differ).
Positron yield per decay comes from the data's 511 keV annihilation intensity (÷ 2), shared
among the EC/β+ branches with enough energy (> 1.022 MeV) by their intensity.
Spontaneous-fission neutrons follow MCNP's own data (Listing 5.29): rate = mass × yield,
Watt spectrum per nuclide — the same nuclides and parameters as SDEF PAR=SF.
"""
from __future__ import annotations

import gzip
import json
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from typing import Dict, Optional

import numpy as np

DATA = Path(__file__).resolve().parents[2] / "data" / "decay"
N_A = 6.02214076e23
ME = 0.51099895                        # electron rest energy (MeV)
ALPHA = 1 / 137.035999
LAMBDA_E = 386.15926796                # reduced Compton wavelength of the electron (fm)
YEAR = 365.25 * 86400.0
PARTICLES = {"p": "photons", "n": "neutrons", "e": "electrons", "f": "positrons",
             "a": "alphas"}
TIME_UNITS = {"s": 1.0, "min": 60.0, "h": 3600.0, "d": 86400.0, "y": YEAR}


# ---------------------------------------------------------------- data
@lru_cache(maxsize=1)
def line_data() -> dict:
    """Every radionuclide's emission lines and spectra (decay_2012)."""
    with gzip.open(DATA / "lines.json.gz", "rt") as fh:
        return json.load(fh)["nuclides"]


@lru_cache(maxsize=1)
def chain_data() -> dict:
    """Every nuclide's half-life and daughters (ENDF/B-VIII.0 decay sublibrary)."""
    with gzip.open(DATA / "chains.json.gz", "rt") as fh:
        return json.load(fh)["nuclides"]


@lru_cache(maxsize=1)
def yield_data() -> dict:
    """Fission product yields per fissioning nuclide (ENDF/B-VIII.0 NFY): {nuclide:
    {energies (eV), independent [{product: yield}], cumulative [...]}}."""
    path = DATA / "yields.json.gz"
    if not path.exists():
        return {}
    with gzip.open(path, "rt") as fh:
        return json.load(fh)["nuclides"]


@lru_cache(maxsize=1)
def branching_data() -> dict:
    """Isomeric branching of reactions (ENDF/B-VIII.0 neutron sublibrary, MF 8/9/10):
    {target: {MT: {"E": eV, "to": {product: fractions on E}}}}."""
    path = DATA / "branching.json.gz"
    if not path.exists():
        return {}
    with gzip.open(path, "rt") as fh:
        return json.load(fh)["nuclides"]


def interpolate_yields(sets: list, E: float, keys=("ind", "cum")) -> dict:
    """Yields at incident energy E (eV) from tabulated sets [{E, ind, cum …}]: linear in
    energy between the two sets around E, held at the end sets outside them (the Data
    tab's Yields view and the depletion use this one rule)."""
    tab = sorted(sets, key=lambda t: t["E"])
    if E <= tab[0]["E"] or len(tab) == 1:
        return {k: dict(tab[0][k]) for k in keys}
    if E >= tab[-1]["E"]:
        return {k: dict(tab[-1][k]) for k in keys}
    j = next(i for i in range(1, len(tab)) if tab[i]["E"] >= E)
    lo, hi = tab[j - 1], tab[j]
    w = (E - lo["E"]) / (hi["E"] - lo["E"])
    return {k: {p: (1 - w) * lo[k].get(p, 0.0) + w * hi[k].get(p, 0.0)
                for p in set(lo[k]) | set(hi[k])} for k in keys}


def yields_at(nuclide: str, E: float) -> Optional[Dict[str, float]]:
    """A nuclide's independent fission yields at incident energy E (eV), interpolated
    (``interpolate_yields``); None: no neutron-induced yields."""
    y = yield_data().get(nuclide)
    if not y or not y["independent"]:
        return None
    sets = [{"E": e, "ind": ind} for e, ind in zip(y["energies"], y["independent"])]
    return interpolate_yields(sets, E, ("ind",))["ind"]


def fission_energy(bounds_ev, group_rates) -> Optional[float]:
    """The fission-rate-weighted mean incident energy (eV) of a spectrum given as the fission
    rate per group (groups between ``bounds_ev``, G + 1 edges in either order); a group
    stands at the geometric mean of its edges (the lower one at least 1e-5 eV)."""
    b = np.asarray(bounds_ev, float)
    r = np.asarray(group_rates, float)
    if len(b) != len(r) + 1:
        raise ValueError("bounds: G + 1 edges")
    mid = np.sqrt(np.maximum(b[:-1], 1e-5) * np.maximum(b[1:], 1e-5))
    tot = float(r.sum())
    return float((r * mid).sum() / tot) if tot > 0 else None


def branch(target: str, mt: int, bounds_ev, group_rates) -> Optional[Dict[str, float]]:
    """The products of ``target``'s reaction ``mt`` and their shares for a spectrum given
    as the reaction's rate per energy group (``group_rates``, groups between ``bounds_ev``,
    G + 1 edges in either order): each group's fractions are the tabulated ones averaged
    over the group in lethargy, weighted by its rate. None: no branching data (all to the
    residual's ground state)."""
    d = branching_data().get(target, {}).get(str(mt))
    if not d:
        return None
    E = np.asarray(d["E"], float)
    b = np.sort(np.asarray(bounds_ev, float))
    r = np.asarray(group_rates, float)
    if b[0] > b[-1] or len(b) != len(r) + 1:
        raise ValueError("bounds: G + 1 edges")
    if np.asarray(bounds_ev)[0] > np.asarray(bounds_ev)[-1]:
        r = r[::-1]                                       # (rates follow the bounds' order)
    lo = np.log(np.maximum(b[:-1], 1e-5))
    hi = np.log(np.maximum(b[1:], 1e-5))
    u = np.linspace(0, 1, 9)[None, :]
    pts = np.exp(lo[:, None] + (hi - lo)[:, None] * u)     # 9 points per group in lethargy
    tot = r.sum()
    if tot <= 0:
        r, tot = np.ones_like(r), float(len(r))
    out = {}
    for p, f in d["to"].items():
        fg = np.interp(np.log(pts), np.log(E), np.asarray(f, float)).mean(1)
        out[p] = float((fg * r).sum() / tot)
    s = sum(out.values())
    return {p: v / s for p, v in out.items() if v > 0} if s > 0 else None


@lru_cache(maxsize=1)
def sf_data() -> dict:
    """Spontaneous-fission branching and neutron yields (MCNP 6.3.2 Listing 5.29)."""
    return json.loads((DATA / "sf.json").read_text())["nuclides"]


def names() -> list[str]:
    """Every radionuclide with emission data, in Z, A order."""
    return sorted(line_data(), key=lambda n: line_data()[n]["zai"])


NUCLIDE_NAME = re.compile(r"^\s*([A-Za-z]{1,2})-?(\d{1,3})\s*([mMnN]\d?)?\s*$")


def nuclide(x) -> str | None:
    """'Co60', 'co-60', 'Am242m', 'Tc-99m1', ZAID 27060 / 95242, SZAID 1043099 -> 'Co-60'…"""
    from ..nucdata.elements import SYMBOLS
    from ..nucdata.ident import decode_zaid
    if isinstance(x, str) and not x.strip().isdigit():
        m = NUCLIDE_NAME.match(x)
        if not m:
            return None
        sym = m.group(1).capitalize()
        if sym not in SYMBOLS:
            return None
        iso = (m.group(3) or "").lower()
        iso = {"m1": "m", "m2": "n", "n1": "n"}.get(iso, iso)
        return f"{sym}-{int(m.group(2))}{iso}"
    z = int(x)
    if z >= 1_000_000:                                        # SZAID
        S, za = divmod(z, 1_000_000)
        Z, A = divmod(za, 1000)
    else:
        Z, A, S = decode_zaid(z)
    if A == 0:
        return None
    return f"{SYMBOLS[Z]}-{A}" + {0: "", 1: "m", 2: "n"}.get(S, f"m{S}")


def nuclide_za(n: str) -> tuple[int, int]:
    """(Z, A) of a nuclide name ('Co-60' → (27, 60))."""
    from ..nucdata.elements import SYMBOLS
    m = NUCLIDE_NAME.match(n)
    return SYMBOLS.index(m.group(1)), int(m.group(2))


def half_life(n: str) -> float:
    """Seconds (inf for stable / unknown)."""
    c = chain_data().get(n)
    if c is not None:
        return c["hl"]
    rec = line_data().get(n)
    return rec["hl"] if rec else math.inf


def decay_constant(n: str) -> float:
    """A nuclide's decay constant (1/s; 0 for stable)."""
    hl = half_life(n)
    return 0.0 if not math.isfinite(hl) or hl <= 0 else math.log(2) / hl


def mass_u(n: str) -> float:
    """Atomic mass (u), AME2020 where known."""
    from ..materials.matdb import isotope_masses
    Z, A = nuclide_za(n)
    return isotope_masses().get((Z, A), float(A))


def daughters(n: str) -> list[tuple[str, float]]:
    """A nuclide's daughters and branching fractions."""
    c = chain_data().get(n)
    return [(d, b) for d, b in c["d"]] if c else []


# ---------------------------------------------------------------- Bateman
# Ageing runs on the user's ``bateman`` package (MCNP Tool Suite/bateman: network building
# and CRAM-48), fed with this module's ENDF/B-VIII.0 chains through ``bateman.ManualData``, so
# the half-lives and branchings stay the ones the emissions are computed with.

def _bt():
    try:
        import bateman
    except ImportError as e:                       # pragma: no cover - shown in the panel
        raise ImportError("decay ageing needs the bateman package (MCNP Tool Suite/bateman "
                          "or pip install -e ../../bateman)") from e
    return bateman


def _gnds(n: str) -> str:
    """'Tc-99m' -> 'Tc99_m1' (bateman's names); 'Xx-NNNn' is the second isomer."""
    m = NUCLIDE_NAME.match(n)
    iso = (m.group(3) or "").lower()
    meta = {"": 0, "m": 1, "n": 2}.get(iso, int(iso[1:]) if iso[1:].isdigit() else 1)
    return m.group(1) + m.group(2) + (f"_m{meta}" if meta else "")


def chain_of(start) -> list[str]:
    """Every nuclide reachable by decay from ``start`` (SF ends a chain)."""
    seen, todo = [], list(start)
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.append(n)
        todo += [d for d, _ in daughters(n) if d != "SF" and d not in seen]
    return seen


def _ours(g: str) -> str:
    """bateman's 'Tc99_m1' -> 'Tc-99m' ('_m2': 'n')."""
    m = re.fullmatch(r"([A-Z][a-z]?)(\d+)(?:_m(\d))?", g)
    if m is None:
        return g
    iso = {None: "", "1": "m", "2": "n"}.get(m.group(3), f"m{m.group(3)}")
    return f"{m.group(1)}-{int(m.group(2))}{iso}"


@lru_cache(maxsize=1)
def _suite_data():
    bt = _bt()
    from bateman.data import DecayData, DecayMode

    class SuiteData(bt.NuclearData):
        """bateman's nuclear data from the suite's files: decay from the ENDF/B-VIII.0
        chains, fission yields from ENDF/B-VIII.0 (independent yields, the tabulated
        incident energy nearest the one asked for; the decay chains then do the rest).
        Read lazily, nuclide by nuclide, as bateman's network reaches them."""

        def __init__(self):
            self._cache = {}

        def decay(self, nuclide):
            if nuclide in self._cache:
                return self._cache[nuclide]
            c = chain_data().get(_ours(nuclide))
            out = None
            if c is not None:
                hl = c["hl"]
                if not math.isfinite(hl) or hl <= 0:
                    out = DecayData(nuclide, math.inf)
                else:
                    out = DecayData(nuclide, hl, [
                        DecayMode(("decay",), None if d == "SF" else _gnds(d), b)
                        for d, b in c["d"]])
            self._cache[nuclide] = out
            return out

        def fission_yields(self, nuclide, energy):
            y = yields_at(_ours(nuclide), float(energy))
            return None if y is None else {_gnds(p): v for p, v in y.items()}

    return SuiteData()


def bateman_data(nucs=None):
    """bateman's nuclear data for the suite: the ENDF/B-VIII.0 decay chains and fission
    yields (``SuiteData``, read as the network reaches each nuclide; ``nucs`` is not
    needed and kept for callers that pass it)."""
    return _suite_data()


def age(atoms: dict[str, float], seconds: float) -> dict[str, float]:
    """Atoms after ``seconds`` of decay, daughters grown in (ENDF/B-VIII.0 chains, solved by
    bateman: ``Problem(...).run(initial, [Decay(seconds)], [seconds])``)."""
    if seconds <= 0:
        return dict(atoms)
    bt = _bt()
    nucs = chain_of(atoms)
    back = {_gnds(n): n for n in nucs}
    res = bt.Problem(bateman_data(nucs)).run(
        {_gnds(n): v for n, v in atoms.items() if v > 0}, [bt.Decay(float(seconds))],
        [float(seconds)])
    names = res.network.nuclides
    out = {}
    for name, v in zip(names, res.atoms[-1]):
        if v > 0 and name in back:
            out[back[name]] = float(v)
    return out


def activities(atoms: dict[str, float]) -> dict[str, float]:
    """Activities (Bq) of the radioactive ones among numbers of atoms."""
    return {n: decay_constant(n) * N for n, N in atoms.items() if decay_constant(n) > 0}


def atoms_from(amount: float, unit: str, n: str) -> float:
    """Atoms of nuclide n in an amount given as Bq, Ci, g or atoms."""
    lam = decay_constant(n)
    if unit == "atoms":
        return amount
    if unit == "g":
        return amount / mass_u(n) * N_A
    if unit in ("Bq", "Ci"):
        if lam == 0:
            raise ValueError(f"{n} is stable: give grams or atoms")
        return amount * (3.7e10 if unit == "Ci" else 1.0) / lam
    raise ValueError(f"unknown unit {unit}")


# ---------------------------------------------------------------- spectra
def _fermi(Z: int, W: np.ndarray, A: int) -> np.ndarray:
    """Relativistic point-nucleus Fermi function with the (2pR)^(2γ−2) size factor;
    Z < 0 for positrons."""
    from scipy.special import loggamma
    aZ = ALPHA * Z
    g = math.sqrt(max(1.0 - aZ * aZ, 1e-6))
    p = np.sqrt(np.maximum(W * W - 1.0, 1e-30))
    eta = aZ * W / p
    R = 1.2 * A ** (1 / 3) / LAMBDA_E
    lg = loggamma(g + 1j * eta)
    val = (2 * (1 + g) * (2 * p * R) ** (2 * g - 2) * np.exp(math.pi * eta)
           * np.exp(2 * np.real(lg)) / math.exp(2 * float(np.real(loggamma(2 * g + 1)))))
    return val


def beta_shape(E0: float, Z_daughter: int, A: int, positron: bool = False,
               n: int = 120) -> tuple[np.ndarray, np.ndarray]:
    """Allowed beta spectrum: bin edges (MeV, 0 … E0) and bin probabilities (sum 1)."""
    edges = np.linspace(0.0, E0, n + 1)
    T = 0.5 * (edges[1:] + edges[:-1])
    W = 1 + T / ME
    W0 = 1 + E0 / ME
    p = np.sqrt(W * W - 1)
    shape = _fermi(-Z_daughter if positron else Z_daughter, W, A) * p * W * (W0 - W) ** 2
    shape = np.where(np.isfinite(shape) & (shape > 0), shape, 0.0)
    s = shape.sum()
    return edges, (shape / s if s > 0 else shape)


@dataclass
class Emission:
    """What one kind of particle is emitted with, in particles per second."""
    particle: str
    lines: dict[float, float] = field(default_factory=dict)          # E (MeV) -> rate
    continuum: list = field(default_factory=list)                    # [(edges, rates, label)]
    watt: list = field(default_factory=list)                         # [(a, b, rate, nuclide)]
    by_nuclide: dict[str, float] = field(default_factory=dict)

    @property
    def rate(self) -> float:
        return (sum(self.lines.values()) + sum(float(np.sum(r)) for _, r, _ in self.continuum)
                + sum(w[2] for w in self.watt))

    def add_line(self, E, rate):
        self.lines[E] = self.lines.get(E, 0.0) + rate


def _merge_continuum(parts, n_bins=80):
    """Sum histograms with different edges onto one log-spaced grid."""
    if not parts:
        return None
    lo = min(e[1] for e, _, _ in parts if len(e) > 1)
    hi = max(e[-1] for e, _, _ in parts)
    lo = max(min(lo, 1e-3), 1e-4)
    grid = np.concatenate([[0.0], np.geomspace(lo, hi, n_bins)])
    out = np.zeros(len(grid) - 1)
    for edges, rates, _ in parts:
        cum = np.concatenate([[0.0], np.cumsum(rates)])
        out += np.diff(np.interp(grid, edges, cum))
    return grid, out


def bin_edges(binning: dict) -> np.ndarray:
    """A binning of the modifier library (``library.binnings``: upper bounds in MeV, as
    on an E card) as histogram edges: 0, then its bounds."""
    b = sorted(float(x) for x in (binning or {}).get("bounds") or [])
    if not b:
        raise ValueError("the binning has no bounds")
    return np.array(([0.0] if b[0] > 0 else []) + b)


def binned(em: Emission, binning: dict):
    """The particle's lines and continua as one histogram on a library ``binning``:
    (edges MeV, rates /s per bin), the empty bins at both ends left out. A line counts in
    the bin it falls in; a continuum is shared out as if uniform within each of its own
    bins (what MCNP samples from SI H). Whatever lies above the binning's top goes into
    its last bin. None if there is nothing to bin (SF Watt spectra stay analytic)."""
    grid = bin_edges(binning)
    n = len(grid) - 1
    out = np.zeros(n)
    if em.lines:
        E = np.array(list(em.lines))
        R = np.array(list(em.lines.values()))
        k = np.clip(np.searchsorted(grid, E, side="right") - 1, 0, n - 1)
        np.add.at(out, k, R)
    for edges, rates, _ in em.continuum:
        cum = np.concatenate([[0.0], np.cumsum(rates)])
        at = np.interp(grid, edges, cum)
        out += np.diff(at)
        out[0] += at[0]                       # below the first edge
        out[-1] += cum[-1] - at[-1]           # above the last
    on = np.flatnonzero(out > 0)
    if not len(on):
        return None
    lo, hi = on[0], on[-1] + 1
    return grid[lo:hi + 1], out[lo:hi]


def above(em: Emission, binning: dict) -> float:
    """The share of the particle's emission rate above the binning's top."""
    top = bin_edges(binning)[-1]
    r = sum(v for E, v in em.lines.items() if E > top)
    for edges, rates, _ in em.continuum:
        cum = np.concatenate([[0.0], np.cumsum(rates)])
        r += cum[-1] - float(np.interp(top, edges, cum))
    return r / em.rate if em.rate else 0.0


def emissions(atoms: dict[str, float], particles=("p",), positron_annihilation: bool = True,
              min_rate_fraction: float = 0.0, e_min: float = 0.001) -> dict[str, Emission]:
    """Emission rates (per second) of the selected particles from these atoms.

    Photons: gamma + x-rays (511 keV annihilation photons included unless positrons are
    started as source particles too — MCNP makes those itself). Electrons: beta⁻ continua
    + discrete conversion / Auger lines. Positrons: β⁺ continua. Alphas: lines. Neutrons:
    spontaneous fission (MCNP's Watt data) + delayed-neutron lines."""
    L = line_data()
    sf = sf_data()
    acts = activities(atoms)
    out = {p: Emission(p) for p in particles}
    drop_511 = "f" in particles
    beta_parts, pos_parts = [], []
    for n, A in acts.items():
        rec = L.get(n)
        Z, Anum = nuclide_za(n)
        if "p" in out and rec:
            for key in ("g", "x"):
                for E, I in rec.get(key, []):
                    if drop_511 and abs(E - 0.511) < 0.0005 and key == "x":
                        continue
                    out["p"].add_line(E, A * I)
                    out["p"].by_nuclide[n] = out["p"].by_nuclide.get(n, 0) + A * I
        if "a" in out and rec:
            for E, I in rec.get("a", []):
                out["a"].add_line(E, A * I)
                out["a"].by_nuclide[n] = out["a"].by_nuclide.get(n, 0) + A * I
        if "e" in out and rec:
            for E, I in rec.get("e", []):
                out["e"].add_line(E, A * I)
                out["e"].by_nuclide[n] = out["e"].by_nuclide.get(n, 0) + A * I
            for E0, I in rec.get("b-", []):
                if E0 <= 0:
                    continue
                edges, prob = beta_shape(E0, Z + 1, Anum)
                beta_parts.append((edges, prob * A * I, n))
                out["e"].by_nuclide[n] = out["e"].by_nuclide.get(n, 0) + A * I
        if "f" in out and rec:
            yield511 = sum(I for E, I in rec.get("x", []) if abs(E - 0.511) < 0.0005) / 2
            branches = [(E - 2 * ME, I) for E, I in rec.get("ec", []) if E > 2 * ME + 1e-3]
            tot = sum(I for _, I in branches)
            for E0, I in branches:
                share = yield511 * I / tot if tot else 0.0
                if share > 0:
                    edges, prob = beta_shape(E0, Z - 1, Anum, positron=True)
                    pos_parts.append((edges, prob * A * share, n))
                    out["f"].by_nuclide[n] = out["f"].by_nuclide.get(n, 0) + A * share
        if "n" in out:
            if rec:
                for E, I in rec.get("n", []):
                    out["n"].add_line(E, A * I)
                    out["n"].by_nuclide[n] = out["n"].by_nuclide.get(n, 0) + A * I
            s = sf.get(n)
            if s:
                grams = atoms[n] * mass_u(n) / N_A
                rate = grams * s["yield_n_s_g"]
                if rate > 0:
                    out["n"].watt.append((s["watt_a"], s["watt_b"], rate, n))
                    out["n"].by_nuclide[n] = out["n"].by_nuclide.get(n, 0) + rate
    if "e" in out and beta_parts:
        g, r = _merge_continuum(beta_parts)
        out["e"].continuum.append((g, r, "beta"))
    if "f" in out and pos_parts:
        g, r = _merge_continuum(pos_parts)
        out["f"].continuum.append((g, r, "beta+"))
    for em in out.values():          # below MCNP's default cut-off (1 keV) a source particle dies
        em.lines = {E: r for E, r in em.lines.items() if E >= e_min}
        cut = max(min_rate_fraction, 1e-12)
        if em.lines:
            total = sum(em.lines.values())
            em.lines = {E: r for E, r in em.lines.items() if r >= cut * total}
        if em.watt:                  # SF from trace daughters (e.g. U-236 in a Cf source)
            total = sum(w[2] for w in em.watt) + sum(em.lines.values())
            em.watt = [w for w in em.watt if w[2] >= cut * total]
    return {p: e for p, e in out.items() if e.rate > 0}


def mean_beta_energy(n: str) -> tuple[float, float]:
    """(computed, data) mean beta⁻ energy per decay (MeV), for checking the shapes."""
    rec = line_data().get(n, {})
    Z, A = nuclide_za(n)
    calc = 0.0
    for E0, I in rec.get("b-", []):
        edges, prob = beta_shape(E0, Z + 1, A)
        calc += I * float(np.sum(prob * 0.5 * (edges[1:] + edges[:-1])))
    return calc, rec.get("b-mean", float("nan"))


# ---------------------------------------------------------------- materials
def material_atoms(text: str, mat_id: int, rho: float, volume: float) -> dict[str, float]:
    """Atoms per nuclide of material ``mat_id`` at density ``rho`` (MCNP sign: < 0 g/cm³,
    > 0 atoms/b·cm) in ``volume`` cm³. Natural elements are expanded (IUPAC 2016)."""
    from .. import deck
    from ..materials.matdb import mass as zaid_mass
    from ..materials.matdb import natural
    m = next((x for x in deck.parse(text)["materials"] if x["id"] == mat_id), None)
    if m is None:
        raise ValueError(f"M{mat_id} is not in the deck")
    from ..materials.matdb import element_mass
    rows = []                                       # (nuclide, relative atoms, mass u)
    weight = None
    for c in m["components"]:
        f = c.get("fraction")
        if f is None:
            continue
        weight = f < 0 if weight is None else weight
        if c["za"] % 1000 == 0:                     # natural element: IUPAC 2016 abundances
            Z = c["za"] // 1000
            per = abs(f) / (element_mass(Z) or 1.0) if f < 0 else abs(f)
            for Ai, af in natural().get(Z, []):
                n = nuclide(Z * 1000 + Ai)
                rows.append((n, per * af, mass_u(n)))
            continue
        n = nuclide(c["za"])
        mu = zaid_mass(c["za"]) or mass_u(n)
        rows.append((n, abs(f) / mu if f < 0 else abs(f), mu))
    if not rows:
        raise ValueError(f"M{mat_id} has no components")
    s = sum(r[1] for r in rows)
    a = [r[1] / s for r in rows]                    # atom fractions
    mbar = sum(ai * r[2] for ai, r in zip(a, rows))
    if rho is None or rho == 0:
        raise ValueError("the cell has no density")
    n_total = (-rho * N_A / mbar) if rho < 0 else rho * 1e24        # atoms/cm³
    out: dict[str, float] = {}
    for ai, (n, _, _) in zip(a, rows):
        out[n] = out.get(n, 0.0) + ai * n_total * volume
    return out


def cell_volume(text: str, cell: int) -> float | None:
    """VOL of a cell from the deck (cell parameter or VOL data card), else None."""
    from ..deck import cardio
    try:
        vals, _ = cardio.cell_values(text, "VOL")
        v = vals.get(cell)
        return float(v) if v not in (None, "", "J", "j") else None
    except (ValueError, KeyError):
        return None


# ---------------------------------------------------------------- MCNP cards
def _fmt(x: float) -> str:
    return f"{x:.6g}"


def used_distributions(text: str) -> set[int]:
    """The distribution numbers the deck's SI / SP / SB / DS cards use."""
    return {int(m.group(2)) for m in re.finditer(r"(?im)^ {0,4}(si|sp|sb|ds)(\d+)\b", text)}


TAG = "---- decay source"            # the first line of the comment block we write


def components(em: dict[str, "Emission"], spectrum: str = "lines",
               binning: dict | None = None) -> list[dict]:
    """What a decay source writes, one entry per spectrum: {particle, rate /s, kind L | H |
    W, data, label, binned}, in JSON-able form (a distribution library item keeps them).
    data: L [[E, rate]…], H [edges, rates], W [a, b]; binned: an H of lines and continua
    binned together (rather than a continuum's own bins)."""
    if spectrum == "histogram" and not binning:
        raise ValueError("pick the binning for the histogram")
    comps = []

    def add(p, rate, kind, data, label, binned=False):
        comps.append({"particle": p, "rate": float(rate), "kind": kind, "data": data,
                      "label": label, "binned": binned})

    for p in ("p", "n", "e", "f", "a"):
        e = em.get(p)
        if e is None:
            continue
        h = binned(e, binning) if spectrum == "histogram" else None
        if h is not None:
            out = above(e, binning)
            add(p, float(np.sum(h[1])), "H", [[float(x) for x in h[0]], [float(x) for x in h[1]]],
                f"{PARTICLES[p]}: {len(h[1])}-bin histogram ({binning['name']}) "
                f"of {len(e.lines)} lines" + (" + continuum" if e.continuum else "")
                + (f"; {100 * out:.2g} % above its top, in its last bin" if out > 1e-6 else ""),
                binned=True)
        elif e.lines:
            add(p, sum(e.lines.values()), "L", [[float(E), float(r)] for E, r in
                                                sorted(e.lines.items())],
                f"{PARTICLES[p]}: {len(e.lines)} lines")
        for edges, rates, lab in (e.continuum if h is None else []):
            add(p, float(np.sum(rates)), "H", [[float(x) for x in edges],
                                               [float(x) for x in rates]],
                f"{PARTICLES[p]}: {lab} continuum")
        for a, b, rate, nuc in e.watt:
            add(p, rate, "W", [float(a), float(b)], f"neutrons: {nuc} spontaneous fission (Watt)")
    if not comps:
        raise ValueError("nothing is emitted (check the particles and the amounts)")
    return comps


def component_cards(comps: list[dict], numbers):
    """The SDEF keywords for particle and energy and the distribution cards for
    ``components``: ([(KEY, value)], [card lines]). ``numbers``: free distribution numbers,
    in order (``n_for`` says how many). Several spectra become entries of one particle
    distribution (PAR=Dn, ERG=FPAR=Dm), weighted by their emission rates."""
    from ..deck import syntax
    numbers = list(numbers)

    def erg(c, n):
        kind, data = c["kind"], c["data"]
        if kind == "L":
            return (syntax.wrap(f"SI{n}", ["L"] + [_fmt(E) for E, _ in data])
                    + syntax.wrap(f"SP{n}", [_fmt(r) for _, r in data]))
        if kind == "H":
            edges, rates = data
            return (syntax.wrap(f"SI{n}", ["H"] + [_fmt(E) for E in edges])
                    + syntax.wrap(f"SP{n}", ["D", "0"] + [_fmt(r) for r in rates]))
        return syntax.wrap(f"SP{n}", ["-3", _fmt(data[0]), _fmt(data[1])])

    if len(comps) == 1:
        n = numbers[0]
        return [("PAR", comps[0]["particle"].upper()), ("ERG", f"D{n}")], erg(comps[0], n)
    par, dep, subs = numbers[0], numbers[1], numbers[2:2 + len(comps)]
    kws = [("PAR", f"D{par}"), ("ERG", f"FPAR=D{dep}")]
    cards = syntax.wrap(f"SI{par}", ["L"] + [c["particle"].upper() for c in comps])
    cards += syntax.wrap(f"SP{par}", [_fmt(c["rate"]) for c in comps])
    cards += syntax.wrap(f"DS{dep}", ["S"] + [str(x) for x in subs])
    for c, x in zip(comps, subs):
        cards += erg(c, x)
    return kws, cards


def n_for(comps: list[dict]) -> int:
    return 1 if len(comps) == 1 else 2 + len(comps)


def energy_cards(em: dict[str, "Emission"], numbers, spectrum: str = "lines",
                 binning: dict | None = None):
    """``component_cards`` of the emissions ``em``, and [(label, rate)] per spectrum."""
    comps = components(em, spectrum, binning)
    kws, cards = component_cards(comps, numbers)
    return kws, cards, [(c["label"], c["rate"]) for c in comps]


def n_needed(em, spectrum="lines", binning=None) -> int:
    return n_for(components(em, spectrum, binning))


def write_components(text: str, comps: list[dict], note: list[str] | None = None,
                     wgt: bool = False) -> str:
    """The deck with its SDEF's particle and energy (PAR, ERG; WGT when ``wgt``) set to the
    decay source ``comps`` (``components``) and the distributions they used replaced;
    everything else on the SDEF (where particles start, their directions, …) is left as it
    was. With ``wgt`` the source weight is the total emission rate, so tallies come out
    per second."""
    from . import sdefedit
    drop = ["PAR", "ERG"] + (["WGT"] if wgt else [])
    base = sdefedit.set_keywords(text, drop, [], tag=TAG)
    nums = sdefedit.free_numbers(base, n_for(comps))
    kws, cards = component_cards(comps, nums)
    total = sum(c["rate"] for c in comps)
    if wgt:
        kws.append(("WGT", _fmt(total)))
    head = [f"c {TAG} (written by the MCNP suite) ----"]
    for ln in (note or []):                     # MCNP input stays ASCII
        head.append("c   " + ln.encode("ascii", "replace").decode())
    head.append(f"c   total emission rate {total:.6g} particles/s: " +
                ("WGT carries it, so tallies are per second" if wgt else
                 "tallies are per source particle; multiply by it for per second"))
    for c in comps:
        head.append(f"c   {c['label'].encode('ascii', 'replace').decode()}: {c['rate']:.6g} /s")
    return sdefedit.set_keywords(base, [], kws, cards, head, tag=TAG)


def write_source(text: str, em: dict[str, "Emission"], note: list[str] | None = None,
                 spectrum: str = "lines", binning: dict | None = None,
                 wgt: bool = False) -> str:
    """``write_components`` of the emissions ``em``."""
    return write_components(text, components(em, spectrum, binning), note, wgt)


def written_block(text: str) -> list[str]:
    """What ``write_source`` put in: our comment block, the SDEF and the distribution
    cards after it (for a preview)."""
    lines = (text or "").splitlines()
    k = next((i for i, ln in enumerate(lines) if TAG in ln), None)
    if k is None:
        return []
    j = k + 1
    while j < len(lines) and (re.match(r"(?i)^ {0,4}c   ", lines[j])
                              or re.match(r"(?i)^ {0,4}sdef\b", lines[j])
                              or re.match(r"(?i)^ {0,4}(si|sp|sb|ds)\d+\b", lines[j])
                              or re.match(r"^ {5}", lines[j])):
        j += 1
    return lines[k:j]


def emitter_mass(atoms: dict[str, float]) -> float:
    """Grams of these atoms."""
    return sum(N * mass_u(n) for n, N in atoms.items()) / N_A


def cell_geometry(text: str, cell: int, resolution: int = 64):
    """(bounding box ((x0,x1),(y0,y1),(z0,z1)), estimated volume cm³) of a cell, from the
    deck's CSG on a grid (mcnpviz.csg); the box is padded by one grid step so CEL rejection
    never misses a corner. None when mcnpviz is missing or the cell can't be drawn."""
    try:
        from mcnpviz import csg
    except Exception:                                    # noqa: BLE001
        return None
    try:
        model = csg.MCNPModel.from_string(text)
        b = model.guess_bounds(pad=0.02)
        mesh = csg.cell_mesh(model, int(cell), bounds=b, resolution=resolution)
    except Exception:                                    # noqa: BLE001
        return None
    if mesh is None:
        return None
    V, F = np.asarray(mesh[0], float), np.asarray(mesh[1], int)
    if not len(V):
        return None
    step = max(b[1] - b[0], b[3] - b[2], b[5] - b[4]) / resolution
    lo, hi = V.min(0) - step, V.max(0) + step
    tri = V[F]
    vol = abs(float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum()) / 6)
    box = tuple((float(f"{a:.6g}"), float(f"{c:.6g}")) for a, c in zip(lo, hi))
    return box, vol


def source_distributions(text: str) -> set[int]:
    """Distribution numbers the deck's SDEF uses (directly or through S-type lists)."""
    from .. import deck
    b = deck.syntax.blocks(text)
    if b.data is None:
        return set()
    cards = deck.syntax.cards(b.lines, *b.data)
    sdef = next((c for c in cards if c.name == "SDEF"), None)
    if sdef is None:
        return set()
    by = {(c.name, c.number): c for c in cards if c.name in ("SI", "SP", "SB", "DS")}
    todo = [int(n) for n in re.findall(r"(?i)\bD(\d+)\b", " ".join(sdef.tokens))]
    seen: set[int] = set()
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        for name in ("SI", "DS"):
            c = by.get((name, n))
            if c and c.tokens and c.tokens[0].upper() == "S":
                todo += [int(t) for t in c.tokens[1:] if t.isdigit()]
    return seen


def replace_source(text: str, new_lines: list[str]) -> str:
    """The deck with its SDEF (and the distributions it uses, and a previous decay-source
    comment block) replaced by ``new_lines``; added at the end of the data block if the
    deck has no SDEF."""
    from .. import deck
    old = source_distributions(text)
    if old:
        text = deck.drop_cards(text, {"SI", "SP", "SB", "DS"}, old)
    b = deck.syntax.ensure_data_block(text)
    lines = list(b.lines)
    cards = deck.syntax.cards(lines, *b.data)
    sdef = next((c for c in cards if c.name == "SDEF"), None)
    if sdef is not None:
        start, end = sdef.start, sdef.end
        k = start - 1                                     # our own header comment, if any
        while k >= b.data[0] and re.match(r"(?i)^ {0,4}c ", lines[k]):
            if "decay source (written by the MCNP suite)" in lines[k]:
                start = k
                break
            k -= 1
        lines[start:end + 1] = new_lines
    else:
        at = b.data[1]
        while at > b.data[0] and not lines[at - 1].strip():
            at -= 1
        lines[at:at] = new_lines
    return "\n".join(lines)
