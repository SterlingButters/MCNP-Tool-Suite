"""Photon response functions (fluence -> dose) and detector broadening."""
from __future__ import annotations

from pathlib import Path

import numpy as np

MEV_TO_J = 1.602176634e-13
_SCALE = {'eV': 1.0, 'keV': 1e3, 'MeV': 1e6}


class Response:
    """R(E): response per unit photon fluence (e.g. Gy·cm² or Sv·cm²).

    Interpolated log-log; zero outside the tabulated range.
    """

    def __init__(self, energy, values, *, energy_units='eV', units='', name=''):
        e = np.asarray(energy, dtype=float) * _SCALE[energy_units]
        v = np.asarray(values, dtype=float)
        order = np.argsort(e)
        self.energy, self.values = e[order], v[order]
        self.units, self.name = units, name

    def __call__(self, energy_ev):
        e = np.atleast_1d(np.asarray(energy_ev, dtype=float))
        out = np.zeros_like(e)
        ok = (e >= self.energy[0]) & (e <= self.energy[-1]) & (e > 0)
        pos = (self.energy > 0) & (self.values > 0)
        if pos.sum() >= 2:
            out[ok] = np.exp(np.interp(np.log(e[ok]), np.log(self.energy[pos]),
                                       np.log(self.values[pos])))
        else:
            out[ok] = np.interp(e[ok], self.energy, self.values)
        return out if np.ndim(energy_ev) else float(out[0])

    def __repr__(self):
        return f'<Response {self.name} [{self.units}], {self.energy.size} points>'

    @classmethod
    def from_mu_en(cls, energy, mu_en_rho, *, energy_units='MeV', name='kerma'):
        """Kerma per fluence from μen/ρ [cm²/g]: R = E·μen/ρ  ->  Gy·cm² per photon."""
        e = np.asarray(energy, dtype=float) * _SCALE[energy_units]
        r = (e / 1e6) * np.asarray(mu_en_rho, float) * MEV_TO_J * 1e3
        return cls(e, r, units='Gy·cm²', name=name)

    @classmethod
    def from_file(cls, path, *, kind='mu_en', energy_units='MeV', energy_col=0,
                  value_col=-1, units='', name=None):
        """Read a 2+ column text/CSV table.

        kind='mu_en'    values are μen/ρ [cm²/g] (NIST tables) -> kerma, Gy·cm²
        kind='e_mu_en'  values are E·μen/ρ [MeV·cm²/g] -> kerma, Gy·cm²
        kind='kerma_rad' values are E·μen/ρ already in rad·cm² (the ``photon_xs``
                        tables; prefer :meth:`from_xs` for those) -> Gy·cm²
        kind='fluence'  values already are fluence-to-dose factors (give ``units``)
        """
        rows = []
        for line in Path(path).read_text().splitlines():
            parts = line.replace(',', ' ').split()
            try:
                rows.append([float(p) for p in parts])
            except ValueError:
                continue
        data = np.array([r for r in rows if len(r) > max(energy_col, abs(value_col) - 1)])
        e, v = data[:, energy_col], data[:, value_col]
        name = name or Path(path).stem
        if kind == 'mu_en':
            return cls.from_mu_en(e, v, energy_units=energy_units, name=name)
        if kind == 'e_mu_en':
            return cls(e, v * MEV_TO_J * 1e3, energy_units=energy_units, units='Gy·cm²',
                       name=name)
        if kind == 'kerma_rad':
            return cls(e, v * 1e-2, energy_units=energy_units, units='Gy·cm²', name=name)
        if kind == 'fluence':
            return cls(e, v, energy_units=energy_units, units=units, name=name)
        raise ValueError("kind must be 'mu_en', 'e_mu_en', 'kerma_rad' or 'fluence'")

    @classmethod
    def from_xs(cls, material, directory=None, name=None):
        """Kerma response from a ``photon_xs`` table: ``'Tissue'``, ``'Pb'``, ``82``.

        Element files (``Z.xs``) have 10 columns: E [MeV], coherent,
        incoherent, photoelectric, pair (nuclear), pair (electron), total with
        and without coherent, μen/ρ, and the fluence-to-kerma factor
        E·μen/ρ in rad·cm². Material files (``Tissue.xs``) have 4: E, μ/ρ,
        μen/ρ, E·μen/ρ [rad·cm²]. The last column is used, converted to Gy·cm².
        """
        from .paths import PHOTON_XS_DIR
        from . import nuclides
        directory = Path(directory) if directory is not None else PHOTON_XS_DIR
        key = str(material)
        if not key.isdigit() and key.lower() in nuclides.ATOMIC_NUMBER and key.lower() != 'n':
            key = str(nuclides.ATOMIC_NUMBER[key.lower()])
        path = directory / f'{key}.xs'
        if not path.exists():
            matches = [p for p in directory.glob('*.xs') if p.stem.lower() == key.lower()]
            if not matches:
                raise FileNotFoundError(f'no {key}.xs in {directory}')
            path = matches[0]
        data = np.loadtxt(path, delimiter=',', ndmin=2)
        e, rad_cm2 = data[:, 0], data[:, -1]
        # merge duplicate (absorption-edge) energies: keep the value just above the edge
        e = e * (1 + 1e-9 * (np.arange(e.size) - np.searchsorted(e, e)))
        stem = Path(path).stem
        label = nuclides.SYMBOLS[int(stem)] if stem.isdigit() and int(stem) < len(nuclides.SYMBOLS) else stem
        return cls(e, rad_cm2 * 1e-2, energy_units='MeV', units='Gy·cm²',
                   name=name or label)

    @staticmethod
    def available(directory=None):
        """Names of the response tables in the ``photon_xs`` folder."""
        from .paths import PHOTON_XS_DIR
        d = Path(directory) if directory is not None else PHOTON_XS_DIR
        return sorted((p.stem for p in d.glob('*.xs')),
                      key=lambda s: (not s.isdigit(), int(s) if s.isdigit() else s))

    @classmethod
    def icrp116(cls, geometry='AP', quantity='effective'):
        """ICRP-116 photon fluence-to-dose coefficients via OpenMC, in Sv·cm²."""
        import openmc.data
        kwargs = {} if quantity == 'effective' else {'dose_quantity': quantity}
        e, c = openmc.data.dose_coefficients('photon', geometry=geometry, **kwargs)
        return cls(e, np.asarray(c) * 1e-12, units='Sv·cm²', name=f'ICRP-116 {geometry}')


# --------------------------------------------------------------------------- broadening
def geb(a, b, c=0.0):
    """MCNP GEB-style resolution: FWHM[MeV] = a + b·sqrt(E + c·E²), E in MeV.

    Returns a callable FWHM(E_eV) -> eV for :meth:`Result.photon_spectrum`.
    """
    def fwhm(e_ev):
        e = np.asarray(e_ev, float) / 1e6
        return (a + b * np.sqrt(e + c * e * e)) * 1e6
    return fwhm


def _fwhm_function(fwhm):
    if callable(fwhm):
        return fwhm
    frac = float(fwhm)
    return lambda e: frac * np.asarray(e, float)


def broaden(energies, rates, grid, fwhm=0.0025):
    """Sum of unit-area Gaussians: returns d(rate)/dE on ``grid`` (per eV).

    ``fwhm``: fraction of E, or callable FWHM(E_eV) in eV.
    """
    energies = np.asarray(energies, float)
    rates = np.asarray(rates, float)
    grid = np.asarray(grid, float)
    out = np.zeros_like(grid)
    if energies.size == 0:
        return out
    sigma = _fwhm_function(fwhm)(energies) / (2 * np.sqrt(2 * np.log(2)))
    sigma = np.maximum(sigma, 1e-6)
    for e0, r0, s0 in zip(energies, rates, sigma):
        lo, hi = np.searchsorted(grid, [e0 - 6 * s0, e0 + 6 * s0])
        x = grid[lo:hi]
        out[lo:hi] += r0 / (s0 * np.sqrt(2 * np.pi)) * np.exp(-0.5 * ((x - e0) / s0) ** 2)
    return out


def spectrum_grid(e_min, e_max, fwhm=0.0025, points_per_fwhm=6, max_points=200_000):
    """Log grid fine enough to resolve the resolution function everywhere."""
    f = _fwhm_function(fwhm)
    probe = np.geomspace(e_min, e_max, 200)
    rel = np.min(np.maximum(f(probe), 1e-12) / probe)
    n = int(np.ceil(np.log(e_max / e_min) / (rel / points_per_fwhm))) + 1
    return np.geomspace(e_min, e_max, min(max(n, 200), max_points))
