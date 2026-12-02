"""Transmutation network: which nuclides, which transitions, and their matrices.

The Bateman system is dN/dt = A N with

    A = D + R_k

D holds decay (A[j, i] = λ_i·br_{i→j}, A[i, i] = -λ_i) and R_k holds reaction
rates for irradiation step k (A[p, t] = r_t·f_{t→p}, A[t, t] = -r_t, with
r_t = φ σ̄ in 1/s per atom). Columns of A sum to zero when every transition
lands on a tracked nuclide, so atoms are conserved.
"""
from __future__ import annotations

import math
import warnings
from collections import deque
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp

from . import nuclides
from .data import NuclearData
from .reactions import CHANNELS, FISSION


@dataclass
class ReactionTerm:
    """A reaction feeding the network: target, MT and products."""
    target: str
    mt: int
    products: list            # [(nuclide or None, atoms of product per reaction)]

    @property
    def label(self) -> str:
        return CHANNELS[self.mt].label if self.mt in CHANNELS else f'MT{self.mt}'


@dataclass
class Network:
    """The nuclides that take part, their decay data and the reaction terms."""
    nuclides: list
    decay: dict                                  # nuclide -> DecayData | None
    terms: list = field(default_factory=list)    # ReactionTerm
    missing_decay: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    track_gas: bool = False

    def __post_init__(self):
        self.index = {n: i for i, n in enumerate(self.nuclides)}
        n = len(self.nuclides)
        self.decay_constants = np.array(
            [self.decay[x].decay_constant if self.decay.get(x) else 0.0 for x in self.nuclides])
        self.half_lives = np.array(
            [self.decay[x].half_life if self.decay.get(x) else math.inf for x in self.nuclides])
        self.decay_matrix = self._build_decay_matrix(n)
        # Pre-assemble reaction-matrix sparsity: entry e belongs to term term_of[e]
        rows, cols, frac, term_of = [], [], [], []
        for k, term in enumerate(self.terms):
            t = self.index[term.target]
            rows.append(t); cols.append(t); frac.append(-1.0); term_of.append(k)
            for prod, f in term.products:
                if prod is not None and prod in self.index:
                    rows.append(self.index[prod]); cols.append(t); frac.append(f); term_of.append(k)
        self._r_rows = np.array(rows, dtype=int)
        self._r_cols = np.array(cols, dtype=int)
        self._r_frac = np.array(frac, dtype=float)
        self._r_term = np.array(term_of, dtype=int)

    def __len__(self):
        return len(self.nuclides)

    def __repr__(self):
        return (f'<Network {len(self.nuclides)} nuclides, {len(self.terms)} reaction '
                f'channels, {len(self.missing_decay)} without decay data>')

    def _build_decay_matrix(self, n):
        rows, cols, vals = [], [], []
        for i, nuc in enumerate(self.nuclides):
            d = self.decay.get(nuc)
            if d is None or d.stable:
                continue
            lam = d.decay_constant
            rows.append(i); cols.append(i); vals.append(-lam)
            for mode in d.modes:
                for prod, mult in _decay_products(mode, self.track_gas):
                    if prod in self.index:
                        rows.append(self.index[prod]); cols.append(i)
                        vals.append(lam * mode.branching_ratio * mult)
        return sp.csc_array((vals, (rows, cols)), shape=(n, n))

    def reaction_matrix(self, rates) -> sp.csc_array:
        """Reaction matrix for per-term rates (array aligned with ``terms``, 1/s)."""
        n = len(self.nuclides)
        rates = np.asarray(rates, dtype=float)
        vals = rates[self._r_term] * self._r_frac
        return sp.csc_array((vals, (self._r_rows, self._r_cols)), shape=(n, n))

    def describe(self, nuclide) -> str:
        """Text summary of how a nuclide is produced and destroyed in this network."""
        nuc = nuclides.name(nuclide)
        lines = [f'{nuclides.pretty(nuc)}  T1/2 = {_fmt_time(self.half_lives[self.index[nuc]])}']
        d = self.decay.get(nuc)
        if d is not None:
            for m in d.modes:
                lines.append(f'  decays ({",".join(m.modes)}) -> {m.daughter}  br={m.branching_ratio:.4g}')
        for t in self.terms:
            if t.target == nuc:
                prods = ', '.join(f'{p} ({f:.3g})' for p, f in t.products) or 'not tracked'
                lines.append(f'  {t.label} -> {prods}')
        for t in self.terms:
            if any(p == nuc for p, _ in t.products):
                lines.append(f'  made by {t.target} {t.label}')
        for other, dd in self.decay.items():
            if dd is not None and other != nuc:
                for m in dd.modes:
                    if m.daughter == nuc:
                        lines.append(f'  made by decay of {other} (br={m.branching_ratio:.4g})')
        return '\n'.join(lines)


def _decay_products(mode, track_gas):
    out = []
    if mode.daughter is not None:
        out.append((mode.daughter, 1.0))
    if track_gas:
        n_alpha = sum(1 for m in mode.modes if m == 'alpha')
        n_p = sum(1 for m in mode.modes if m == 'p')
        if n_alpha:
            out.append(('He4', float(n_alpha)))
        if n_p:
            out.append(('H1', float(n_p)))
    return out


def _fmt_time(t):
    if not math.isfinite(t):
        return 'stable'
    for unit, s in (('y', 3.15576e7), ('d', 86400), ('h', 3600), ('min', 60), ('s', 1)):
        if t >= s:
            return f'{t / s:.4g} {unit}'
    return f'{t:.3g} s'


# --------------------------------------------------------------------------- building
def build_network(initial, data: NuclearData, irradiations=(), *, cutoff=1e-25,
                  max_generations=None, track_gas=False, fission_yield_energy=0.0253,
                  extra_nuclides=()) -> Network:
    """Discover every nuclide reachable from ``initial`` by decay and reactions.

    Parameters
    ----------
    initial : {nuclide: atoms}
    irradiations : sequence of (rate_fn, duration) where ``rate_fn(nuclide)``
        returns {MT: per-atom reaction rate [1/s]} for that step.
    cutoff : prune reaction channels whose path importance (largest possible
        fraction of the initial atoms that could follow that path) is below this.
        Decay chains of every included nuclide are always followed in full.
    max_generations : limit on successive reactions along any path.
    """
    total = float(sum(initial.values())) or 1.0
    importance = {n: v / total for n, v in initial.items()}
    generation = {n: 0 for n in initial}
    for n in extra_nuclides:
        importance.setdefault(n, 0.0)
        generation.setdefault(n, 0)
    decay, terms, notes = {}, {}, []
    queue = deque(importance)
    seen = set()

    def reach(nuc, imp, gen):
        prev = importance.get(nuc)
        if prev is None:
            importance[nuc], generation[nuc] = imp, gen
            queue.append(nuc)
        elif imp > prev * (1 + 1e-9) or gen < generation[nuc]:
            importance[nuc] = max(imp, prev)
            generation[nuc] = min(gen, generation[nuc])
            queue.append(nuc)

    while queue:
        nuc = queue.popleft()
        first_visit = nuc not in seen
        seen.add(nuc)
        imp, gen = importance[nuc], generation[nuc]

        if first_visit:
            decay[nuc] = data.decay(nuc)
        d = decay[nuc]
        if d is not None and not d.stable:
            for mode in d.modes:
                for prod, _ in _decay_products(mode, track_gas):
                    reach(prod, imp * mode.branching_ratio, gen)

        if not irradiations or (max_generations is not None and gen >= max_generations):
            continue
        # Fraction of this nuclide transmuted by each channel over all irradiation steps
        fractions = {}
        for rate_fn, duration in irradiations:
            for mt, rate in rate_fn(nuc).items():
                if rate > 0:
                    fractions[mt] = fractions.get(mt, 0.0) + rate * duration
        for mt, f in fractions.items():
            path_imp = imp * min(f, 1.0)
            if path_imp < cutoff:
                continue
            key = (nuc, mt)
            if key not in terms:
                products = _reaction_products(nuc, mt, data, track_gas,
                                              fission_yield_energy, notes)
                if products is None:
                    continue
                terms[key] = ReactionTerm(nuc, mt, products)
            for prod, frac in terms[key].products:
                if prod is not None:
                    reach(prod, path_imp * min(frac, 1.0), gen + 1)

    order = sorted(decay, key=lambda n: (nuclides.zam(n), n))
    missing = [n for n in order if decay[n] is None]
    net = Network(order, decay, list(terms.values()), missing, notes, track_gas)
    if notes:
        warnings.warn('; '.join(notes[:5]) + (f' (+{len(notes) - 5} more, see network.notes)'
                                              if len(notes) > 5 else ''))
    if missing:
        warnings.warn(f'{len(missing)} nuclides have no decay data and are treated as stable: '
                      + ', '.join(missing[:10]) + (' ...' if len(missing) > 10 else ''))
    return net


def _reaction_products(nuc, mt, data, track_gas, fy_energy, notes):
    if mt == FISSION:
        yields = data.fission_yields(nuc, fy_energy)
        if not yields:
            notes.append(f'{nuc} fission: no yields, fission is a loss term only')
            return []
        return [(nuclides.name(p), y) for p, y in yields.items() if y > 0]
    custom = data.reaction_products(nuc, mt)
    if custom is not None:
        products = list(custom)
    else:
        try:
            products = [(CHANNELS[mt].residual(nuc), 1.0)]
        except ValueError as err:
            notes.append(str(err))
            return None
    if track_gas:
        gas = {}
        for g in CHANNELS[mt].light_products():
            gas[g] = gas.get(g, 0.0) + 1.0
        products += list(gas.items())
    return products
