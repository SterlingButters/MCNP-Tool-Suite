"""Multigroup cross sections for a set of materials.

Groups run from the highest energy (g = 0) to the lowest. ``sigma_s[m, l, g, g']`` is the
l-th Legendre moment of scattering from group g to group g' (so the scattering source of
moment l in g' is sum_g sigma_s[m, l, g, g'] phi_l,g); no (2l+1) factor inside.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import List, Optional

import numpy as np


@dataclass
class MGXS:
    """Multigroup cross sections per material: total, scattering moments, fission and the group
    structure."""
    sigma_t: np.ndarray                         # (M, G) total, 1/cm
    sigma_s: np.ndarray                         # (M, L+1, G, G) scattering moments g -> g'
    nu_sigma_f: Optional[np.ndarray] = None     # (M, G) fission production
    chi: Optional[np.ndarray] = None            # (M, G) fission spectrum (sums to 1)
    bounds: Optional[np.ndarray] = None         # (G+1,) group bounds, MeV, descending
    names: List[str] = field(default_factory=list)
    particles: Optional[List[str]] = None       # per group: "n" / "p" (coupled sets)
    particle_bounds: Optional[dict] = None      # particle -> its own group bounds
    heating: Optional[np.ndarray] = None        # (M, G) MeV/cm: energy deposited per unit flux
    density: Optional[np.ndarray] = None        # (M,) g/cm^3

    def __post_init__(self):
        self.sigma_t = np.atleast_2d(np.asarray(self.sigma_t, float))
        s = np.asarray(self.sigma_s, float)
        if s.ndim == 2:                         # one material, isotropic
            s = s[None, None]
        elif s.ndim == 3:                       # (M, G, G), isotropic
            s = s[:, None]
        self.sigma_s = s
        M, G = self.sigma_t.shape
        if s.shape[0] != M or s.shape[2:] != (G, G):
            raise ValueError(f"sigma_s {s.shape} does not fit sigma_t {self.sigma_t.shape}")
        for k in ("nu_sigma_f", "chi"):
            v = getattr(self, k)
            if v is not None:
                setattr(self, k, np.atleast_2d(np.asarray(v, float)))
        if not self.names:
            self.names = [f"material {i}" for i in range(M)]

    @property
    def M(self) -> int:
        return self.sigma_t.shape[0]

    @property
    def G(self) -> int:
        return self.sigma_t.shape[1]

    @property
    def L(self) -> int:
        return self.sigma_s.shape[1] - 1

    @property
    def fissile(self) -> bool:
        return self.nu_sigma_f is not None and self.chi is not None and \
            bool(np.any(self.nu_sigma_f > 0))

    @property
    def sigma_a(self) -> np.ndarray:
        """(M, G) absorption: total minus the P0 out-scatter to every group (negative
        where (n,xn) multiplies)."""
        return self.sigma_t - self.sigma_s[:, 0].sum(2)

    def transfer(self, fission: bool = True) -> np.ndarray:
        """(M, L+1, G, G) transfer g -> g' used by the solver: scattering, plus the fission
        source chi_g' nu_sigma_f_g in the isotropic moment."""
        T = self.sigma_s.copy()
        if fission and self.fissile:
            T[:, 0] += self.nu_sigma_f[:, :, None] * self.chi[:, None, :]
        return T

    def truncated(self, L: int) -> "MGXS":
        return replace(self, sigma_s=self.sigma_s[:, :L + 1], names=list(self.names))

    def transport_corrected(self) -> "MGXS":
        """Diagonal transport correction: the first Legendre moment left out by the
        truncation, sigma_s[L+1, g, g], is taken off the total and off every kept
        diagonal moment (needs one moment more than will be used: pass the result
        through ``truncated``)."""
        if self.L < 1:
            return self
        d = np.einsum("mgg->mg", self.sigma_s[:, -1])
        s = self.sigma_s[:, :-1].copy()
        idx = np.arange(self.G)
        s[:, :, idx, idx] -= d[:, None, :]
        return replace(self, sigma_t=self.sigma_t - d, sigma_s=s, names=list(self.names))

    def no_upscatter(self) -> "MGXS":
        """Upscatter folded into self-scatter (what ADVANTG does by default): the
        scattering out of each group is kept, the thermal iterations are not needed."""
        s = self.sigma_s.copy()
        G = self.G
        for g in range(G):
            up = s[:, :, g, :g].sum(2)
            s[:, :, g, :g] = 0.0
            s[:, :, g, g] += up
        return replace(self, sigma_s=s, names=list(self.names))

    def groups_of(self, particle: Optional[str] = None):
        """(group indices, that particle's G+1 bounds or None). ``particle`` None: the
        set's only particle, or neutrons in a coupled set."""
        if not self.particles or len(set(self.particles)) == 1:
            only = self.particles[0] if self.particles else None
            if particle is not None and only is not None and particle != only:
                return np.zeros(0, int), None
            b = self.bounds
            if b is None and self.particle_bounds and only:
                b = self.particle_bounds.get(only)
            return np.arange(self.G), b
        particle = particle or "n"
        idx = np.flatnonzero(np.array(self.particles) == particle)
        return idx, (self.particle_bounds or {}).get(particle)

    def mix(self, fractions, name: str = "") -> "MGXS":
        """A new set with one more material: the volume-fraction mixture
        sum_m fractions[m] * material m."""
        f = np.asarray(fractions, float)
        st = np.concatenate([self.sigma_t, (f[:, None] * self.sigma_t).sum(0)[None]])
        ss = np.concatenate([self.sigma_s, np.tensordot(f, self.sigma_s, 1)[None]])
        nf = chi = None
        if self.nu_sigma_f is not None and self.chi is not None:
            nfm = (f[:, None] * self.nu_sigma_f).sum(0)
            # the mixture's spectrum weights each chi by its production (flat flux guess)
            wt = f * self.nu_sigma_f.sum(1)
            ch = (wt[:, None] * self.chi).sum(0) / wt.sum() if wt.sum() > 0 else self.chi[0] * 0
            nf, chi = np.concatenate([self.nu_sigma_f, nfm[None]]), np.concatenate([self.chi, ch[None]])
        extra = {}
        if self.heating is not None:
            extra["heating"] = np.concatenate([self.heating, (f[:, None] * self.heating).sum(0)[None]])
        if self.density is not None:
            extra["density"] = np.concatenate([self.density, [(f * self.density).sum()]])
        return MGXS(st, ss, nf, chi, self.bounds, list(self.names) + [name or "mixture"],
                    self.particles, self.particle_bounds, **extra)


def one_group(sigma_t, c, names=None) -> MGXS:
    """One-group, isotropic materials with scattering ratio c (for tests)."""
    st = np.atleast_1d(np.asarray(sigma_t, float))
    c = np.broadcast_to(np.asarray(c, float), st.shape)
    return MGXS(st[:, None], (st * c)[:, None, None, None], names=list(names or []))
