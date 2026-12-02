"""Results: inventories, photon spectra, dose, contributors, origins and flows.

All times are seconds from the start of the irradiation history. All photon
energies are eV.
"""
from __future__ import annotations

import math

import numpy as np

from . import nuclides
from .response import Response, broaden, spectrum_grid

_trapezoid = getattr(np, 'trapezoid', None) or np.trapz
QUANTITIES = ('emission', 'flux', 'dose')


class Result:
    """Solution of a :class:`~bateman.Problem` run.

    Attributes
    ----------
    times : (T,) output times [s]
    atoms : (T, N) atoms of each nuclide
    atoms_by_origin : (T, N, K) atoms of each nuclide that came from each
        initial nuclide (the K ``origins``); sums to ``atoms`` over K
    nuclides : N GNDS names;  origins : K initial nuclides
    initial : {origin: atoms at t=0};  initial_mass : {origin: grams}
    network : the solved :class:`~bateman.network.Network`
    steps : list of dicts (label, start, end, flux, irradiation)
    eoi : end of the last irradiation step [s] (None if never irradiated)
    """

    def __init__(self, times, by_origin, origins, initial, network, steps, segments):
        from .problem import AVOGADRO, atomic_mass
        self.times = np.asarray(times, float)
        self.atoms_by_origin = np.asarray(by_origin, float)
        self.atoms = self.atoms_by_origin.sum(axis=2)
        self.origins = list(origins)
        self.initial = dict(initial)
        self.initial_mass = {o: initial[o] * atomic_mass(o) / AVOGADRO for o in origins}
        self.network = network
        self.nuclides = list(network.nuclides)
        self.index_of = dict(network.index)
        self.steps = steps
        self._segments = segments
        irr = [s['end'] for s in steps if s['irradiation']]
        self.eoi = max(irr) if irr else None
        self._lam = network.decay_constants

    def __repr__(self):
        return (f'<Result {len(self.nuclides)} nuclides, {self.times.size} times '
                f'({self.times.min():.3g}-{self.times.max():.3g} s), '
                f'{len(self.origins)} initial nuclides>')

    # ================================================================ inventory
    def __getitem__(self, nuclide):
        return self.atoms[:, self.index_of[nuclides.name(nuclide)]]

    def activity(self, nuclide=None):
        """Activity [Bq]: (T, N), or (T,) for one nuclide."""
        if nuclide is None:
            return self.atoms * self._lam
        i = self.index_of[nuclides.name(nuclide)]
        return self.atoms[:, i] * self._lam[i]

    def total_activity(self):
        return self.activity().sum(axis=1)

    def mass(self, nuclide=None):
        """Mass [g]: (T, N), or (T,) for one nuclide."""
        m = self._molar_masses()
        from .problem import AVOGADRO
        if nuclide is None:
            return self.atoms * m / AVOGADRO
        i = self.index_of[nuclides.name(nuclide)]
        return self.atoms[:, i] * m[i] / AVOGADRO

    def _molar_masses(self):
        if not hasattr(self, '_m'):
            from .problem import atomic_mass
            self._m = np.array([atomic_mass(n) for n in self.nuclides])
        return self._m

    def quantity(self, name):
        name = name.lower()
        if name == 'atoms':
            return self.atoms
        if name == 'activity':
            return self.activity()
        if name == 'mass':
            return self.mass()
        raise ValueError("quantity must be 'atoms', 'activity' or 'mass'")

    def state(self, t, by_origin=False):
        """Atoms at exactly ``t`` [s], re-solved (not interpolated): (N,) or (N, K)."""
        from .problem import _state_at
        out = np.asarray(_state_at(self._segments, float(t), self.steps), float).copy()
        out[out < 0] = 0.0
        return out if by_origin else out.sum(axis=1)

    def inventory(self, t, quantity='activity', min_value=0.0):
        """pandas Series of atoms / activity [Bq] / mass [g] at ``t``, largest first."""
        import pandas as pd
        from .problem import AVOGADRO
        n = self.state(t)
        v = {'atoms': n, 'activity': n * self._lam,
             'mass': n * self._molar_masses() / AVOGADRO}[quantity]
        ser = pd.Series(v, index=[nuclides.pretty(x) for x in self.nuclides], name=quantity)
        return ser[ser > min_value].sort_values(ascending=False)

    def to_dataframe(self, quantity='atoms', columns=None):
        """Wide table: one row per output time, one column per nuclide."""
        import pandas as pd
        q = self.quantity(quantity)
        cols = self.nuclides if columns is None else [nuclides.name(c) for c in columns]
        df = pd.DataFrame(q[:, [self.index_of[c] for c in cols]], columns=cols)
        df.insert(0, 'time_s', self.times)
        return df

    # ================================================================ photon weights
    def _activities(self, times=None, by_origin=False):
        """Activities (T, N) or (T, N, K) at the result times or at ``times``."""
        if times is None:
            n = self.atoms_by_origin if by_origin else self.atoms
            t = self.times
        else:
            t = np.atleast_1d(np.asarray(times, float))
            n = np.array([self.state(x, by_origin=by_origin) for x in t])
        lam = self._lam[None, :, None] if by_origin else self._lam[None, :]
        return t, n * lam

    def _per_decay(self, lo=0.0, hi=math.inf, response=None):
        """Photons (or response-weighted photons) per decay with lo < E <= hi, per nuclide."""
        out = np.zeros(len(self.nuclides))
        for i, nuc in enumerate(self.nuclides):
            d = self.network.decay.get(nuc)
            if d is None or d.stable:
                continue
            e, inten = d.line_energy, d.line_intensity
            sel = (e > lo) & (e <= hi)
            w = inten[sel] * (response(e[sel]) if response is not None else 1.0)
            val = float(np.sum(w))
            for c in d.continua:
                val += _continuum_integral(c, lo, hi, response)
            out[i] = val
        return out

    @staticmethod
    def _geometry(quantity, distance, response):
        if quantity not in QUANTITIES:
            raise ValueError(f'quantity must be one of {QUANTITIES}')
        if quantity == 'dose' and response is None:
            raise ValueError("quantity='dose' needs a response")
        if quantity == 'flux' and distance is None:
            raise ValueError("quantity='flux' needs a distance [cm]")
        return 1.0 if distance is None else 1.0 / (4 * math.pi * float(distance) ** 2)

    # ================================================================ photon outputs
    def photon_lines(self, t, min_rate=0.0):
        """Discrete photon lines at ``t`` [s]: DataFrame sorted by emission rate.

        Columns: nuclide, energy_eV, rate [photons/s], kind, intensity (per decay).
        """
        import pandas as pd
        act = self.state(t) * self._lam
        rows = []
        for i, nuc in enumerate(self.nuclides):
            d = self.network.decay.get(nuc)
            if d is None or act[i] <= 0:
                continue
            for e, inten, kind in zip(d.line_energy, d.line_intensity, d.line_kind):
                if act[i] * inten > min_rate:
                    rows.append((nuclides.pretty(nuc), e, act[i] * inten, kind, inten))
        df = pd.DataFrame(rows, columns=['nuclide', 'energy_eV', 'rate', 'kind', 'intensity'])
        return df.sort_values('rate', ascending=False, ignore_index=True)

    def spectrum(self, times=None, *, fwhm=0.0025, grid=None, e_min=1e3, e_max=None,
                 distance=None):
        """Broadened photon emission spectrum.

        Lines are Gaussians (``fwhm`` = fraction of E, or a callable such as
        :func:`bateman.geb`); tabulated continua are added as they are.

        Returns (times, energy_eV (G,), density (T, G)) in photons/s/eV, or
        photons/cm²/s/eV at ``distance`` [cm].
        """
        t, act = self._activities(times)
        tops = [d.line_energy.max() for d in self.network.decay.values()
                if d is not None and d.line_energy.size]
        if grid is None:
            grid = spectrum_grid(e_min, e_max or 1.05 * max(tops, default=3e6), fwhm)
        grid = np.asarray(grid, float)
        per = np.zeros((len(self.nuclides), grid.size))
        for i, nuc in enumerate(self.nuclides):
            d = self.network.decay.get(nuc)
            if d is None or d.stable or not (d.line_energy.size or d.continua):
                continue
            per[i] = broaden(d.line_energy, d.line_intensity, grid, fwhm)
            for c in d.continua:
                per[i] += _continuum_density(c, grid)
        geo = 1.0 if distance is None else 1.0 / (4 * math.pi * distance ** 2)
        return t, grid, act @ per * geo

    def histogram(self, upper_edges, times=None, *, quantity='emission', response=None,
                  distance=None):
        """Binned photon output; bins are (previous edge, upper edge], first from 0.

        ``upper_edges`` [eV] work like an MCNP E card. Lines are binned exactly
        (no broadening); continua are integrated over each bin.

        quantity: 'emission' photons/s; 'flux' photons/cm²/s at ``distance``;
        'dose' response-weighted (e.g. Gy·cm²/s, or Gy/s at ``distance``).

        Returns (times, upper_edges (B,), values (T, B)).
        """
        upper = np.asarray(upper_edges, float)
        if np.any(np.diff(upper) <= 0):
            raise ValueError('upper_edges must be strictly increasing')
        geo = self._geometry(quantity, distance, response)
        lower = np.concatenate([[0.0], upper[:-1]])
        W = np.column_stack([self._per_decay(lo, hi, response if quantity == 'dose' else None)
                             for lo, hi in zip(lower, upper)])
        t, act = self._activities(times)
        return t, upper, act @ W * geo

    def dose_rate(self, response: Response, times=None, distance=None, by=None):
        """Point-source dose rate in vacuum, Σ S·R(E) / 4πr², per second.

        ``distance`` [cm]; None gives Σ S·R (e.g. Gy·cm²/s). ``by``: None -> (T,),
        'nuclide' -> (T, N), 'origin' -> (T, K). Returns (times, values).
        """
        geo = 1.0 if distance is None else 1.0 / (4 * math.pi * float(distance) ** 2)
        w = self._per_decay(response=response) * geo
        if by == 'origin':
            t, act = self._activities(times, by_origin=True)
            return t, np.einsum('tnk,n->tk', act, w)
        t, act = self._activities(times)
        contrib = act * w
        return (t, contrib) if by == 'nuclide' else (t, contrib.sum(axis=1))

    # ================================================================ contributors
    def contributors(self, t, *, quantity='emission', energy=None, response=None,
                     distance=None, top=None):
        """Rank nuclides by their share of emission / flux / dose at ``t`` [s].

        ``energy``: (lo, hi] window in eV, or None for all energies. Each row
        also names the initial constituents its atoms came from.
        """
        import pandas as pd
        value, by_nuc_origin = self._contrib_matrix(t, quantity, energy, response, distance)
        total = value.sum()
        rows = []
        for i in np.argsort(value)[::-1]:
            if value[i] <= 0:
                break
            shares = by_nuc_origin[i] / value[i]
            lead = np.argsort(shares)[::-1][:3]
            origin_txt = ', '.join(f'{nuclides.pretty(self.origins[k])} {shares[k]:.1%}'
                                   for k in lead if shares[k] > 1e-4)
            rows.append((nuclides.pretty(self.nuclides[i]), value[i], value[i] / total,
                         self.network.half_lives[i], origin_txt))
        df = pd.DataFrame(rows, columns=['nuclide', 'value', 'fraction', 'half_life_s',
                                         'from_initial'])
        return df.head(top) if top else df

    def origins_of(self, t, *, quantity='emission', energy=None, response=None,
                   distance=None, group='nuclide'):
        """Which initial constituents produce the emission / flux / dose at ``t``.

        Exact attribution: the equations are linear, so each initial nuclide's
        atoms are propagated separately. ``group='element'`` sums isotopes.
        Columns: origin, initial_mass_g, value, fraction, value_per_gram.
        """
        import pandas as pd
        value, by_nuc_origin = self._contrib_matrix(t, quantity, energy, response, distance)
        per_origin = by_nuc_origin.sum(axis=0)
        keys = self._origin_keys(group)
        agg, mass = {}, {}
        for k, o in enumerate(self.origins):
            agg[keys[k]] = agg.get(keys[k], 0.0) + per_origin[k]
            mass[keys[k]] = mass.get(keys[k], 0.0) + self.initial_mass[o]
        total = sum(agg.values()) or 1.0
        df = pd.DataFrame([(key, mass[key], v, v / total, v / mass[key] if mass[key] else 0.0)
                           for key, v in agg.items()],
                          columns=['origin', 'initial_mass_g', 'value', 'fraction',
                                   'value_per_gram'])
        return df.sort_values('value', ascending=False, ignore_index=True)

    def _origin_keys(self, group):
        if group == 'element':
            return [nuclides.SYMBOLS[nuclides.zam(o)[0]] for o in self.origins]
        return [nuclides.pretty(o) for o in self.origins]

    def _contrib_matrix(self, t, quantity, energy, response, distance):
        geo = self._geometry(quantity, distance, response)
        lo, hi = energy if energy is not None else (0.0, math.inf)
        w = self._per_decay(lo, hi, response if quantity == 'dose' else None) * geo
        n_origin = self.state(t, by_origin=True)                     # (N, K)
        by_nuc_origin = n_origin * (self._lam * w)[:, None]          # (N, K)
        return by_nuc_origin.sum(axis=1), by_nuc_origin

    # ================================================================ flows
    def flows(self, t=None):
        """Integrated transitions from 0 to ``t`` [s] (default: last output time).

        DataFrame: source, target, process, atoms — the number of atoms that
        went from source to target by decay or reaction. Targets 'lost (...)'
        are untracked products (e.g. spontaneous fission without yields).
        """
        import pandas as pd
        from .network import _decay_products
        t = float(self.times.max() if t is None else t)
        totals = {}

        def add(src, dst, proc, val):
            if val > 0:
                key = (src, dst, proc)
                totals[key] = totals.get(key, 0.0) + val

        for seg in self._segments:
            if seg.t0 >= t:
                break
            extrapolate = seg is self._segments[-1] and not seg.irradiation
            dt = (t - seg.t0) if extrapolate else min(t, seg.t1) - seg.t0
            integ = seg.integral(dt).sum(axis=1)                     # atom·s per nuclide
            for i, nuc in enumerate(self.nuclides):
                d = self.network.decay.get(nuc)
                if d is None or d.stable or integ[i] <= 0:
                    continue
                lam = d.decay_constant
                for mode in d.modes:
                    proc = ','.join(mode.modes)
                    prods = _decay_products(mode, self.network.track_gas)
                    if not prods:
                        add(nuc, f'lost ({proc})', proc, lam * mode.branching_ratio * integ[i])
                    for prod, mult in prods:
                        add(nuc, prod, proc, lam * mode.branching_ratio * mult * integ[i])
            if seg.irradiation:
                for k, term in enumerate(self.network.terms):
                    rate = seg.rates[k]
                    i = self.index_of[term.target]
                    if rate <= 0 or integ[i] <= 0:
                        continue
                    tracked = [(p, f) for p, f in term.products if p is not None]
                    if not tracked:
                        add(term.target, f'lost ({term.label})', term.label, rate * integ[i])
                    for prod, frac in tracked:
                        add(term.target, prod, term.label, rate * frac * integ[i])
        rows = [(s, d, p, v) for (s, d, p), v in totals.items()]
        df = pd.DataFrame(rows, columns=['source', 'target', 'process', 'atoms'])
        return df.sort_values('atoms', ascending=False, ignore_index=True)

    # ================================================================ plots
    def plot_concentration(self, quantity='atoms', **kwargs):
        from .plotting import plot_concentration
        return plot_concentration(self, quantity, **kwargs)

    def plot_lines(self, t, **kwargs):
        from .plotting import plot_lines
        return plot_lines(self, t, **kwargs)

    def plot_spectrum(self, times=None, **kwargs):
        from .plotting import plot_spectrum
        return plot_spectrum(self, times, **kwargs)

    def plot_histogram(self, upper_edges, times=None, **kwargs):
        from .plotting import plot_histogram
        return plot_histogram(self, upper_edges, times, **kwargs)

    def plot_dose_rate(self, response, **kwargs):
        from .plotting import plot_dose_rate
        return plot_dose_rate(self, response, **kwargs)

    def plot_contributors(self, t, **kwargs):
        from .plotting import plot_contributors
        return plot_contributors(self, t, **kwargs)

    def plot_sankey(self, t=None, **kwargs):
        from .plotting import plot_sankey
        return plot_sankey(self, t, **kwargs)


# ==================================================================== continua
def _continuum_density(c, grid):
    """Per-decay density of a tabulated continuum on ``grid`` (per eV)."""
    if c.interpolation == 'histogram':
        j = np.searchsorted(c.energy, grid, side='right') - 1
        ok = (j >= 0) & (j < c.energy.size - 1)
        out = np.zeros_like(grid)
        out[ok] = c.density[j[ok]]
        return out
    return np.interp(grid, c.energy, c.density, left=0.0, right=0.0)


def _continuum_integral(c, lo, hi, response=None):
    """Photons per decay of a continuum in (lo, hi], optionally response-weighted."""
    a, b = max(lo, c.energy[0]), min(hi, c.energy[-1])
    if b <= a:
        return 0.0
    inner = c.energy[(c.energy > a) & (c.energy < b)]
    pts = np.unique(np.concatenate([[a, b], inner, np.geomspace(max(a, 1e-3), b, 400)]))
    pts = pts[(pts >= a) & (pts <= b)]
    if c.interpolation == 'histogram':
        # exact for the histogram itself: evaluate on interval midpoints
        mid = 0.5 * (pts[1:] + pts[:-1])
        dens = _continuum_density(c, mid)
        weight = response(mid) if response is not None else 1.0
        return float(np.sum(dens * weight * np.diff(pts)))
    dens = _continuum_density(c, pts)
    weight = response(pts) if response is not None else 1.0
    return float(_trapezoid(dens * weight, pts))
