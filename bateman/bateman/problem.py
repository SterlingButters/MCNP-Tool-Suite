"""User-facing problem definition: composition, irradiation history, run()."""
from __future__ import annotations

import re
import warnings
from dataclasses import dataclass

import numpy as np

from . import nuclides
from .data import NuclearData
from .network import Network, build_network
from .reactions import mt_of
from .result import Result
from .solver import Reduction, SOLVERS, integrate
from .spectrum import NeutronSpectrum

BARN = 1e-24  # cm²

# --------------------------------------------------------------------------- history steps
@dataclass
class Irradiate:
    """Constant-flux irradiation step.

    Parameters
    ----------
    duration : seconds
    flux : total neutron flux [n/cm²/s]
    spectrum : overrides the problem's spectrum for this step
    xs : one-group cross sections [b] that replace spectrum-collapsed values,
        ``{'Mo98': {'(n,gamma)': 0.13}}`` (keys may be ZAIDs, MTs or labels)
    rates : per-atom reaction rates [1/s] that replace everything else for that
        channel, e.g. from an MCNP tally with FM multipliers
    """
    duration: float
    flux: float = 0.0
    spectrum: NeutronSpectrum | None = None
    xs: dict | None = None
    rates: dict | None = None
    label: str = 'irradiation'

    def __post_init__(self):
        self.duration = float(self.duration)

    @classmethod
    def pulse(cls, fluence, width, **kwargs):
        """Square pulse delivering ``fluence`` [n/cm²] over ``width`` [s]."""
        width = float(width)
        return cls(width, flux=float(fluence) / width, label=kwargs.pop('label', 'pulse'), **kwargs)

    @property
    def fluence(self):
        return self.flux * self.duration


@dataclass
class Decay:
    """Cooling (no flux) step; ``duration`` in seconds."""
    duration: float
    label: str = 'decay'

    def __post_init__(self):
        self.duration = float(self.duration)


def flux_profile(times, flux, **kwargs):
    """Piecewise-constant steps from a tabulated flux shape φ(t).

    Each interval gets its average flux (trapezoid rule), so the fluence is
    preserved. Use for pulse shapes or power histories; extra keyword
    arguments (spectrum, xs, rates, label) are passed to every step.
    """
    t = np.asarray(times, dtype=float)
    f = np.asarray(flux, dtype=float)
    return [Irradiate(t[k + 1] - t[k], flux=0.5 * (f[k] + f[k + 1]), **kwargs)
            for k in range(t.size - 1)]


# --------------------------------------------------------------------------- composition
def composition(spec, units='g'):
    """Atoms of each nuclide from masses or moles.

    ``spec`` maps nuclides (``'Mo98'``) or elements (``'Mo'``, natural
    abundance) to amounts in ``units`` ('g', 'kg', 'mol' or 'atoms').

    >>> composition({'Mo': 1.0})               # 1 g natural Mo
    >>> composition({'Co59': 1e-3, 'Fe': 0.5}, units='g')
    """
    scale = {'g': 1.0, 'kg': 1e3, 'mg': 1e-3, 'ug': 1e-6, 'mol': None, 'atoms': None}
    if units not in scale:
        raise ValueError(f'unknown units {units!r}')
    out = {}
    for key, amount in spec.items():
        parts = _expand(key)
        for nuc, frac_atoms in parts:
            if units == 'atoms':
                n = amount * frac_atoms
            elif units == 'mol':
                n = amount * frac_atoms * AVOGADRO
            else:
                mean_mass = sum(f * atomic_mass(x) for x, f in parts)
                n = amount * scale[units] / mean_mass * AVOGADRO * frac_atoms
            out[nuc] = out.get(nuc, 0.0) + n
    return out


AVOGADRO = 6.02214076e23


def _expand(key):
    """[(nuclide, atom fraction)] for a nuclide or natural element."""
    s = str(key).strip()
    if re.fullmatch(r'[A-Za-z]{1,2}0?', s) or re.fullmatch(r'\d{1,3}000', s):
        z = int(s) // 1000 if s.isdigit() else nuclides.element_number(s.rstrip('0'))
        return natural_abundance(z)
    return [(nuclides.name(key), 1.0)]


def natural_abundance(z):
    """[(nuclide, atom fraction)] of a natural element (periodictable data)."""
    try:
        import periodictable
    except ImportError as err:  # pragma: no cover
        raise ImportError('natural elements need the periodictable package') from err
    el = periodictable.elements[z]
    isos = [(nuclides.gnds(z, iso.isotope), iso.abundance / 100.0)
            for iso in el if getattr(iso, 'abundance', 0) > 0]
    if not isos:
        raise ValueError(f'{nuclides.SYMBOLS[z]} has no naturally occurring isotopes')
    total = sum(f for _, f in isos)
    return [(n, f / total) for n, f in isos]


def atomic_mass(nuclide) -> float:
    """Atomic mass [g/mol]; falls back to the mass number."""
    z, a, _ = nuclides.zam(nuclide)
    try:
        import periodictable
        return float(periodictable.elements[z][a].mass)
    except Exception:
        return float(a)


# --------------------------------------------------------------------------- problem
class _Segment:
    """One history step: its matrix, reaction rates and starting state.

    The state has one column per initial nuclide (the equations are linear, so
    the columns add up to the total and tell where every atom came from).
    """

    def __init__(self, t0, t1, A, rates, reduction, start, step_fn, irradiation):
        self.t0, self.t1, self.A, self.rates = t0, t1, A, rates
        self.reduction, self.start, self.step_fn = reduction, start, step_fn
        self.irradiation = irradiation
        self._start_r = reduction.reduce_state(start) if reduction is not None else None

    def evolve(self, dt):
        if self.reduction is None:
            return self.step_fn(self.A, self.start, dt)
        red = self.reduction
        return red.expand_state(self.step_fn(red.A, self._start_r, dt), self.start.shape[0])

    def integral(self, dt):
        """∫ N dt from the start of the step to ``dt`` (atom·s, per origin column)."""
        if self.reduction is None:
            return integrate(self.step_fn, self.A, self.start, dt)
        red = self.reduction
        return red.expand_state(integrate(self.step_fn, red.A, self._start_r, dt),
                                self.start.shape[0])


def _normalize_channel_map(mapping):
    """{nuclide: {reaction: value}} or {(nuclide, reaction): value} -> {(nuc, mt): value}."""
    out = {}
    for key, val in (mapping or {}).items():
        if isinstance(key, tuple):
            out[nuclides.name(key[0]), mt_of(key[1])] = float(val)
        else:
            for rx, v in val.items():
                out[nuclides.name(key), mt_of(rx)] = float(v)
    return out


class Problem:
    """Activation / depletion problem.

    Parameters
    ----------
    data : NuclearData backend (OpenMCData, ManualData, Stack ...)
    spectrum : default NeutronSpectrum for irradiation steps
    cutoff : prune reaction paths that can carry less than this fraction of the
        initial atoms (decay chains are always followed in full)
    max_generations : limit on successive neutron reactions along a path
    track_gas : track H1/H2/H3/He3/He4 from reactions and α/p decay
    short_lived : half-life [s] below which nuclides are put in secular
        equilibrium with their parents (quasi-steady state). Not needed for
        stability with CRAM; use it to shrink very large networks.
    fission_yield_energy : incident energy [eV] used to pick tabulated fission
        yields; defaults to 0.0253 eV.
    solver : 'cram48' (default) or 'expm'
    """

    def __init__(self, data: NuclearData, spectrum: NeutronSpectrum | None = None, *,
                 cutoff=1e-25, max_generations=None, track_gas=False, short_lived=None,
                 fission_yield_energy=0.0253, solver='cram48'):
        if solver not in SOLVERS:
            raise ValueError(f'solver must be one of {list(SOLVERS)}')
        self.data = data
        self.spectrum = spectrum
        self.cutoff = cutoff
        self.max_generations = max_generations
        self.track_gas = track_gas
        self.short_lived = None if short_lived is None else float(short_lived)
        self.fission_yield_energy = fission_yield_energy
        self.solver = solver
        self._collapsed = {}

    # ----------------------------------------------------------- reaction rates
    def one_group_xs(self, nuclide, spectrum=None) -> dict:
        """{MT: σ̄ [b]} for ``nuclide`` collapsed with ``spectrum`` (cached)."""
        spectrum = spectrum or self.spectrum
        nuc = nuclides.name(nuclide)
        key = (nuc, id(spectrum))
        if key not in self._collapsed:
            out = {}
            for mt, cs in self.data.cross_sections(nuc).items():
                if spectrum is not None:
                    out[mt] = spectrum.collapse(cs)
                elif cs.xs.size and np.ptp(cs.xs) == 0:
                    out[mt] = float(cs.xs[0])          # constant: no spectrum needed
                else:
                    raise ValueError(f'{nuc} has pointwise cross sections; give the Problem '
                                     'or the Irradiate step a NeutronSpectrum')
            self._collapsed[key] = out
        return self._collapsed[key]

    def _rate_function(self, step: Irradiate):
        xs_over = _normalize_channel_map(step.xs)
        rate_over = _normalize_channel_map(step.rates)
        spectrum = step.spectrum or self.spectrum

        def rates(nuc):
            out = {}
            if step.flux > 0:
                for mt, sig in self.one_group_xs(nuc, spectrum).items():
                    out[mt] = step.flux * sig * BARN
                for (n, mt), sig in xs_over.items():
                    if n == nuc:
                        out[mt] = step.flux * sig * BARN
            for (n, mt), r in rate_over.items():
                if n == nuc:
                    out[mt] = r
            return out
        return rates

    # ----------------------------------------------------------- network
    def network(self, initial, history) -> Network:
        """Build (without solving) the network for a composition and history."""
        initial = {nuclides.name(k): float(v) for k, v in initial.items()}
        irr = [(self._rate_function(s), s.duration) for s in history
               if isinstance(s, Irradiate)]
        return build_network(initial, self.data, irr, cutoff=self.cutoff,
                             max_generations=self.max_generations, track_gas=self.track_gas,
                             fission_yield_energy=self.fission_yield_energy)

    # ----------------------------------------------------------- run
    def run(self, initial, history, times=None, *, points=100) -> Result:
        """Solve the Bateman equations over an irradiation/decay history.

        Parameters
        ----------
        initial : {nuclide: atoms} (see :func:`composition`)
        history : list of :class:`Irradiate` / :class:`Decay` steps (seconds)
        times : array of output times [s] measured from the start of the history.
            Compositions, spectra and dose are reported at exactly these times.
            Times past the end are allowed when the last step is a decay step.
            Default: ``points`` log-spaced times per step.
        """
        if isinstance(history, (Irradiate, Decay)):
            history = [history]
        initial = {nuclides.name(k): float(v) for k, v in initial.items() if v > 0}
        net = self.network(initial, history)
        if not net.terms and any(isinstance(s, Irradiate) and (s.flux > 0 or s.rates)
                                 for s in history):
            warnings.warn('irradiation requested but no reaction channels were found: check '
                          'that cross sections are available (cross_sections=..., '
                          '$OPENMC_CROSS_SECTIONS, xs=... or rates=...)')
        n = len(net)
        origins = list(initial)
        state = np.zeros((n, len(origins)))
        for k, nuc in enumerate(origins):
            state[net.index[nuc], k] = initial[nuc]

        short = None
        if self.short_lived is not None:
            short = net.half_lives < self.short_lived
            initial_short = [x for x in initial if short[net.index[x]]]
            if initial_short:
                warnings.warn('short-lived nuclides in the initial composition decay '
                              'instantly: ' + ', '.join(initial_short))

        step_fn = SOLVERS[self.solver]
        segments, steps_info, t0 = [], [], 0.0
        for step in history:
            irr = isinstance(step, Irradiate)
            rates = np.zeros(len(net.terms))
            if irr:
                rate_fn = self._rate_function(step)
                for k, term in enumerate(net.terms):
                    rates[k] = rate_fn(term.target).get(term.mt, 0.0)
                A = net.decay_matrix + net.reaction_matrix(rates)
            else:
                A = net.decay_matrix
            red = Reduction(A, short) if short is not None and short.any() else None
            seg = _Segment(t0, t0 + step.duration, A, rates, red, state, step_fn, irr)
            segments.append(seg)
            state = seg.evolve(step.duration)
            steps_info.append({'label': step.label, 'start': t0, 'end': t0 + step.duration,
                               'flux': getattr(step, 'flux', 0.0), 'irradiation': irr})
            t0 += step.duration

        if times is None:
            times = _default_times(segments, points)
        times = np.asarray(times, dtype=float).ravel()
        if np.any(times < 0):
            raise ValueError('times must be >= 0 (seconds from the start of the history)')
        by_origin = np.array([_state_at(segments, t, steps_info) for t in times])
        by_origin[by_origin < 0] = 0.0              # CRAM round-off (~1e-15 relative)
        return Result(times, by_origin, origins, initial, net, steps_info, segments)


def _default_times(segments, points):
    out = [0.0]
    for seg in segments:
        T = seg.t1 - seg.t0
        out.extend(seg.t0 + T * np.logspace(-6, 0, points))
    return np.unique(out)


def _find_segment(segments, t, steps):
    for seg in segments:
        if seg.t0 <= t <= seg.t1:
            return seg
    if steps[-1]['irradiation']:
        raise ValueError(f't = {t:g} s is past the end of the history, which ends irradiating')
    return segments[-1]


def _state_at(segments, t, steps):
    """Atoms per origin (N, K) at absolute time t."""
    seg = _find_segment(segments, t, steps)
    return seg.evolve(t - seg.t0)
