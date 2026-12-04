"""Bateman solves for the Bateman tab: an inventory's history, its state at any time in it,
what it emits then and which nuclides (and which of the starting ones) emit it. No Dash.

The solve is the user's ``bateman`` package (network + CRAM-48) fed the ENDF/B-VIII.0 chains
(``decay.bateman_data``), so the half-lives and branchings are those the emissions use.

    solve(atoms, steps) -> Solve                 cached on its inputs
        steps: [Step("decay", seconds)] today. An irradiation step (Step("irradiate",
        seconds, rates=...)) is where an FMESH flux will come in: per-region reaction
        rates (flux interpolated from the FMESH × one-group cross sections) on
        ``bateman.Irradiate(rates=...)`` — see docs/design-notes.md, "Bateman tab".
    Solve.atoms_at(t)            {nuclide: atoms} at t (re-solved, not interpolated)
    Solve.series(quantity)       (times, {nuclide: values}) for atoms / activity / mass
    contributors(sol, t, particle, lo, hi)     rows: nuclide, rate, share, half-life, from
    sankey(sol, t)               bateman's Sankey of every transition from 0 to t
    material_parts(atoms, inert) the atoms at t as material rows (atom fractions)
"""
from __future__ import annotations

import math
import threading
import warnings
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import decay

POINTS = 160                       # output times (log-spaced) of the series
QUANTITIES = ("activity", "atoms", "mass")


@dataclass(frozen=True)
class Step:
    """One step of the history: "decay" for ``seconds``. ("irradiate" steps, with reaction
    rates per nuclide from an FMESH flux, come later: bateman.Irradiate(rates=...).)"""
    kind: str
    seconds: float
    rates: Tuple = ()                 # ((nuclide, reaction, 1/s), ...) for "irradiate"


@dataclass
class Solve:
    result: object                    # bateman.Result
    back: Dict[str, str]              # bateman's names -> ours ('Tc99_m1' -> 'Tc-99m')
    origins: List[str]                # the starting nuclides (ours)
    end: float                        # seconds
    times: np.ndarray = field(default=None)
    memo: dict = field(default_factory=dict, repr=False)      # (kind, t) -> state

    @property
    def names(self) -> List[str]:
        return [self.back.get(n) or decay._ours(n) for n in self.result.nuclides]

    def _check(self, t: float) -> float:
        t = float(t)
        if not 0 <= t <= self.end * (1 + 1e-12):
            raise ValueError(f"the time must be between 0 and the end ({self.end:g} s)")
        return min(t, self.end)

    def _state(self, t: float) -> np.ndarray:
        """(N, K) atoms of each nuclide from each starting nuclide at t (kept: the views
        of one time share it)."""
        t = self._check(t)
        if t not in self.memo:
            with _Quiet():
                self.memo[t] = np.asarray(self.result.state(t, by_origin=True), float)
            while len(self.memo) > 8:
                self.memo.pop(next(iter(self.memo)))
        return self.memo[t]

    def atoms_at(self, t: float) -> Dict[str, float]:
        n = self._state(t).sum(axis=1)
        return {name: float(v) for name, v in zip(self.names, n) if v > 0}

    def by_origin(self, t: float) -> np.ndarray:
        """(N, K) atoms of each nuclide from each starting nuclide at t."""
        return self._state(t)

    def series(self, quantity: str = "activity"):
        q = self.result.quantity(quantity)
        return self.result.times, {name: q[:, i] for i, name in enumerate(self.names)}


class _Quiet:
    """CRAM's shifted solves of long chains (U-238's) are ill-conditioned by design; the
    answers are fine and the warnings noise."""
    def __enter__(self):
        self.w = warnings.catch_warnings()
        self.w.__enter__()
        warnings.simplefilter("ignore")

    def __exit__(self, *a):
        return self.w.__exit__(*a)


_CACHE: "OrderedDict[tuple, Solve]" = OrderedDict()
_LOCK = threading.Lock()           # the tab's views ask for the same solve at once: one solves


def _gnds(n: str) -> str:
    return decay._gnds(n)


def solve(atoms: Dict[str, float], steps: List[Step]) -> Solve:
    """The inventory ``atoms`` through ``steps`` (cached on both)."""
    atoms = {n: float(v) for n, v in atoms.items() if v and v > 0}
    if not atoms:
        raise ValueError("nothing to solve: give the inventory")
    if not steps or sum(s.seconds for s in steps) <= 0:
        raise ValueError("give the time to solve to (> 0)")
    key = (tuple(sorted(atoms.items())), tuple(steps))
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
        sol = _solve(atoms, steps)
        _CACHE[key] = sol
        while len(_CACHE) > 6:
            _CACHE.popitem(last=False)
        return sol


def _solve(atoms: Dict[str, float], steps: List[Step]) -> Solve:
    bt = decay._bt()
    nucs = decay.chain_of(atoms)
    back = {_gnds(n): n for n in nucs}
    history = []
    for s in steps:
        if s.kind == "decay":
            history.append(bt.Decay(float(s.seconds)))
        elif s.kind == "irradiate":                    # (reaction rates: per nuclide, 1/s)
            rates: Dict[str, Dict[str, float]] = {}
            for nuc, rx, r in s.rates:
                rates.setdefault(_gnds(nuc), {})[rx] = float(r)
            history.append(bt.Irradiate(float(s.seconds), rates=rates))
        else:
            raise ValueError(f"unknown step {s.kind!r}")
    end = float(sum(s.seconds for s in steps))
    times = np.unique(np.concatenate([[0.0], np.geomspace(max(end * 1e-6, 1e-6), end,
                                                          POINTS)]))
    with _Quiet():
        res = bt.Problem(decay.bateman_data(nucs)).run(
            {_gnds(n): v for n, v in atoms.items()}, history, times)
    return Solve(res, back, [back.get(o) or decay._ours(o) for o in res.origins], end, times)


# ---------------------------------------------------------------- who emits what
@lru_cache(maxsize=4096)
def _per_atom(n: str, particle: str):
    """What one atom of ``n`` emits per second as ``particle``: (lines [(E, rate)],
    continua [(edges, rates)], watt [(a, b, rate)])."""
    em = decay.emissions({n: 1.0}, (particle,), min_rate_fraction=0.0).get(particle)
    if em is None:
        return (), (), ()
    return (tuple(em.lines.items()), tuple((np.asarray(e), np.asarray(r))
                                           for e, r, _ in em.continuum),
            tuple((a, b, r) for a, b, r, _ in em.watt))


def _watt_share(a: float, b: float, lo: float, hi: float) -> float:
    E = np.geomspace(1e-4, 30.0, 600)
    f = np.exp(-E / a) * np.sinh(np.sqrt(b * E))
    cum = np.concatenate([[0.0], np.cumsum(0.5 * (f[1:] + f[:-1]) * np.diff(E))])
    cum /= cum[-1]
    return float(np.interp(min(hi, 30.0), E, cum) - np.interp(max(lo, 1e-4), E, cum))


def rate_in_window(n: str, particle: str, lo: float = 0.0, hi: float = math.inf) -> float:
    """Particles per second one atom of ``n`` emits with lo < E ≤ hi (MeV)."""
    lines, cont, watt = _per_atom(n, particle)
    r = sum(v for E, v in lines if lo < E <= hi)
    for edges, rates in cont:
        cum = np.concatenate([[0.0], np.cumsum(rates)])
        r += float(np.interp(min(hi, edges[-1]), edges, cum)
                   - np.interp(max(lo, edges[0]), edges, cum))
    for a, b, rate in watt:
        r += rate * _watt_share(a, b, lo, hi)
    return float(r)


def contributors(sol: Solve, t: float, particle: str = "p", lo: float = 0.0,
                 hi: float = math.inf, top: int = 15) -> Tuple[List[dict], float]:
    """The nuclides emitting ``particle`` with lo < E ≤ hi (MeV) at t, largest first, each
    with the starting nuclides its atoms came from (exact: the equations are linear, so
    every starting nuclide's atoms are followed on their own); and the total rate."""
    N = sol.by_origin(t)                                  # (N, K)
    names = sol.names
    per = np.array([rate_in_window(n, particle, lo, hi) if n in decay.line_data() or
                    n in decay.sf_data() else 0.0 for n in names])
    by = N * per[:, None]                                 # /s per nuclide per origin
    value = by.sum(axis=1)
    total = float(value.sum())
    rows = []
    for i in np.argsort(value)[::-1][:top]:
        if value[i] <= 0:
            break
        shares = by[i] / value[i]
        lead = [k for k in np.argsort(shares)[::-1][:3] if shares[k] > 1e-4]
        rows.append({"nuclide": names[i], "rate": float(value[i]),
                     "share": float(value[i] / total) if total else 0.0,
                     "hl": float(decay.half_life(names[i])),
                     "from": ", ".join(f"{sol.origins[k]} {shares[k]:.0%}" for k in lead)})
    return rows, total


# ---------------------------------------------------------------- flows
def sankey(sol: Solve, t: float, min_fraction: float = 1e-6):
    """bateman's Sankey of the transitions from 0 to t, with our names, or None (none)."""
    from bateman.plotting import plot_sankey
    t = sol._check(t)
    if t <= 0:
        return None
    with _Quiet():
        fig = plot_sankey(sol.result, t, min_fraction=min_fraction)
    if not fig.data:
        return None
    return fig


# ---------------------------------------------------------------- into a material
def material_parts(atoms: Dict[str, float], floor: float = 1e-14) -> List[Tuple[str, float]]:
    """(nuclide, atom fraction) of an inventory, the ones below ``floor`` of the atoms
    dropped unless their share of the activity is above it (a material keeps what is
    there and what is active)."""
    total = sum(atoms.values())
    if total <= 0:
        raise ValueError("the inventory is empty at that time")
    act = decay.activities(atoms)
    a_tot = sum(act.values())
    out = []
    for n, v in sorted(atoms.items(), key=lambda kv: -kv[1]):
        if v / total >= floor or (a_tot > 0 and act.get(n, 0) / a_tot >= floor):
            out.append((n, v / total))
    return out
