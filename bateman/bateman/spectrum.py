"""Neutron spectra and flux-weighted (one-group) cross sections."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

_ENERGY_SCALE = {'eV': 1.0, 'keV': 1e3, 'MeV': 1e6}


@dataclass
class CrossSection:
    """Pointwise cross section: energy [eV], xs [b].

    ``interpolation`` follows ENDF codes (2 = lin-lin, 5 = log-log, ...). Only
    lin-lin is integrated exactly; other schemes are refined through ``func``.
    """
    energy: np.ndarray
    xs: np.ndarray
    interpolation: int = 2
    func: object = None          # callable(E) used to refine non-lin-lin data

    def __post_init__(self):
        self.energy = np.asarray(self.energy, dtype=float)
        self.xs = np.asarray(self.xs, dtype=float)


class NeutronSpectrum:
    """Group-wise neutron spectrum used to collapse pointwise cross sections.

    Parameters
    ----------
    edges : array, G+1 group boundaries (ascending)
    values : array, G group values whose meaning is set by ``kind``
    energy_units : 'eV' | 'keV' | 'MeV' (units of ``edges``)
    kind : 'flux'        group-integrated flux or fraction per group (default)
           'per_energy'  dφ/dE (multiplied by group width)
           'per_lethargy' dφ/du (multiplied by ln(E_hi/E_lo))
    within_group : 'flat' (constant per unit energy, the histogram the data
           describe) or '1/E' (constant per unit lethargy).

    Only the shape matters; the magnitude of the flux is given per irradiation
    step.
    """

    def __init__(self, edges, values, *, energy_units='eV', kind='flux',
                 within_group='flat', name=None):
        edges = np.asarray(edges, dtype=float) * _ENERGY_SCALE[energy_units]
        values = np.asarray(values, dtype=float)
        if edges.ndim != 1 or values.shape != (edges.size - 1,):
            raise ValueError('need G+1 edges and G values')
        if np.any(np.diff(edges) <= 0):
            raise ValueError('edges must be strictly ascending')
        if np.any(values < 0):
            raise ValueError('spectrum values must be non-negative')
        if kind == 'per_energy':
            values = values * np.diff(edges)
        elif kind == 'per_lethargy':
            values = values * np.log(edges[1:] / edges[:-1])
        elif kind != 'flux':
            raise ValueError(f'unknown kind {kind!r}')
        if within_group not in ('flat', '1/E'):
            raise ValueError("within_group must be 'flat' or '1/E'")
        self.edges = edges
        self.group_flux = values / values.sum()
        self.within_group = within_group
        self.name = name
        self.monoenergetic_energy = None

    @classmethod
    def monoenergetic(cls, energy, energy_units='eV'):
        """Delta-function spectrum, e.g. 14.1 MeV D-T neutrons."""
        e = float(energy) * _ENERGY_SCALE[energy_units]
        spec = cls([e * (1 - 1e-9), e * (1 + 1e-9)], [1.0], name=f'{e:g} eV')
        spec.monoenergetic_energy = e
        return spec

    @classmethod
    def from_csv(cls, path, *, lower='lower', upper='upper', value='value', **kwargs):
        """Read a spectrum table with lower/upper bounds per group (pandas-readable)."""
        import pandas as pd
        df = pd.read_csv(path, sep=None, engine='python')
        cols = {c.lower(): c for c in df.columns}

        def pick(key):
            for c_low, c in cols.items():
                if key.lower() in c_low:
                    return df[c].to_numpy(float)
            raise KeyError(f'no column matching {key!r} in {list(df.columns)}')

        lo, hi, val = pick(lower), pick(upper), pick(value)
        if not np.allclose(lo[1:], hi[:-1], rtol=1e-6):
            raise ValueError('groups are not contiguous')
        return cls(np.append(lo, hi[-1]), val, name=Path(path).stem, **kwargs)

    @property
    def mean_energy(self) -> float:
        """Flux-weighted mean energy [eV]."""
        if self.monoenergetic_energy is not None:
            return self.monoenergetic_energy
        lo, hi = self.edges[:-1], self.edges[1:]
        if self.within_group == 'flat':
            mid = 0.5 * (lo + hi)
        else:
            mid = (hi - lo) / np.log(hi / lo)
        return float(np.sum(self.group_flux * mid))

    # ------------------------------------------------------------------ collapse
    def collapse(self, xs: CrossSection) -> float:
        """Flux-weighted cross section [b] = Σ φ_g σ_g / Σ φ_g.

        σ_g is the exact average of the pointwise (lin-lin) data over group g,
        weighted flat or 1/E inside the group. Data that start at thermal
        energies (≤ 1 eV) are extended below their first point as 1/v; threshold
        reactions are zero below their first point and everything is zero above
        the last point.
        """
        e, s = _as_linlin(xs)
        if e.size == 0:
            return 0.0
        if self.monoenergetic_energy is not None:
            return float(_interp_with_1v(self.monoenergetic_energy, e, s))
        group_avg = group_average(e, s, self.edges, self.within_group)
        return float(np.dot(self.group_flux, group_avg))

    def __repr__(self):
        return (f'<NeutronSpectrum {self.name or ""} {self.edges.size - 1} groups, '
                f'{self.edges[0]:.3g}-{self.edges[-1]:.3g} eV>')


# Data that start above this energy belong to a threshold reaction: zero below.
_ONE_OVER_V_MAX_START = 1.0  # eV


def _interp_with_1v(energy, e, s):
    if energy < e[0]:
        if s[0] > 0 and e[0] <= _ONE_OVER_V_MAX_START:
            return s[0] * np.sqrt(e[0] / energy)
        return 0.0
    if energy > e[-1]:
        return 0.0
    return np.interp(energy, e, s)


def _as_linlin(xs: CrossSection):
    """Return (energy, xs) on which lin-lin interpolation is accurate."""
    e, s = xs.energy, xs.xs
    keep = np.isfinite(e) & np.isfinite(s) & (e > 0)
    e, s = e[keep], s[keep]
    if xs.interpolation == 2 or xs.func is None or e.size < 2:
        return e, s
    # Refine other interpolation laws (e.g. log-log) with 20 log points per interval
    t = np.linspace(0.0, 1.0, 21)[:-1]
    lo, hi = e[:-1], e[1:]
    ratio = np.where(lo > 0, hi / lo, 1.0)
    fine = (lo[:, None] * ratio[:, None] ** t[None, :]).ravel()
    fine = np.append(fine, e[-1])
    return fine, np.asarray(xs.func(fine), dtype=float)


def group_average(energy, xs, edges, within_group='flat'):
    """Exact group averages of lin-lin pointwise data.

    Duplicate energies (discontinuities) are allowed. Returns one value per
    group.
    """
    energy = np.asarray(energy, dtype=float)
    xs = np.asarray(xs, dtype=float)
    edges = np.asarray(edges, dtype=float)
    n_groups = edges.size - 1

    # Insert the group edges that fall inside the data range
    inside = edges[(edges > energy[0]) & (edges < energy[-1])]
    e = np.concatenate([energy, inside])
    s = np.concatenate([xs, np.interp(inside, energy, xs)])
    order = np.argsort(e, kind='stable')
    e, s = e[order], s[order]

    e1, e2, s1, s2 = e[:-1], e[1:], s[:-1], s[1:]
    de = e2 - e1
    ok = de > 0
    e1, e2, s1, s2, de = e1[ok], e2[ok], s1[ok], s2[ok], de[ok]
    if within_group == 'flat':
        seg = 0.5 * (s1 + s2) * de                     # ∫ σ dE
    else:
        slope = (s2 - s1) / de
        seg = (s1 - slope * e1) * np.log(e2 / e1) + slope * de   # ∫ σ/E dE
    mid = 0.5 * (e1 + e2)
    g = np.searchsorted(edges, mid, side='right') - 1
    valid = (g >= 0) & (g < n_groups)
    integral = np.bincount(g[valid], weights=seg[valid], minlength=n_groups).astype(float)

    # 1/v extension below the first tabulated energy (not for threshold reactions)
    if xs[0] > 0 and energy[0] <= _ONE_OVER_V_MAX_START:
        e0, s0 = energy[0], xs[0]
        lo = np.minimum(edges[:-1], e0)
        hi = np.minimum(edges[1:], e0)
        below = hi > lo
        c = s0 * np.sqrt(e0)
        if within_group == 'flat':
            add = 2 * c * (np.sqrt(hi) - np.sqrt(lo))
        else:
            with np.errstate(divide='ignore'):
                add = 2 * c * (1 / np.sqrt(lo) - 1 / np.sqrt(hi))
        integral[below] += add[below]

    lo, hi = edges[:-1], edges[1:]
    norm = (hi - lo) if within_group == 'flat' else np.log(hi / lo)
    return integral / norm

