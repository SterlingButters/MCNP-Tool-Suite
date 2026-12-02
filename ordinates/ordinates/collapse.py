"""Multigroup cross sections collapsed from continuous-energy ACE tables.

For a group structure and a weighting spectrum W(E) (by default a Maxwellian at the
table's temperature, 1/E, and a fission spectrum above 0.82 MeV; 1/E for photons):

    sigma_x,g          = int_g sigma_x W dE / int_g W dE         (on the table's own grid)
    sigma_s,l(g -> g') = (1/int_g W) sum_r m_r int_g dE W sigma_r(E)
                         int_g' dE' int dmu f_r(E -> E', mu) P_l(mu_lab)

The transfer of each reaction is built from the table's own secondary distributions:

  * elastic and discrete-level inelastic scattering (law 3): exact two-body kinematics
    with the tabulated centre-of-mass angular distribution. The outgoing energy is linear
    in the CM cosine, so the group bounds map to cosines and each destination group is one
    Gauss-Legendre integral: nothing is lost between groups, for hydrogen or uranium.
  * continuum reactions (laws 4, 44 Kalbach-Mann, 61) from the tabulated outgoing
    spectra, with their angular law, moved to the laboratory frame when given in the CM;
    laws 7, 9, 11 (Maxwell, evaporation, Watt) and 66 (phase space) from their formulas.
  * (n,xn) multiplicities and tabulated yields; fission as nu sigma_f and chi.
  * photons made by neutrons (the table's photon-production data) for coupled sets.
  * photon tables: incoherent scattering as Klein-Nishina times the scattering function,
    coherent scattering with its form factor, the photoelectric effect as absorption and
    pair production as two 0.511 MeV photons.

Three things depend on the material the nuclide sits in and are options of
``collapse_neutron``:

  * resonance self-shielding: with a ``background`` cross section the flux weight
    becomes W / (sigma_t + sigma0), point by point (narrow-resonance approximation), and
    the unresolved range is shielded with the table's probability tables;
  * thermal motion: elastic scattering below 400 kT off a free gas, with upscatter;
  * bound atoms: an S(alpha, beta) table replaces free-atom elastic scattering below its
    top energy.

What is not done: delayed-neutron spectra, fluorescence and bremsstrahlung photons,
wide-resonance and spatially dependent self-shielding inside a lump (one flat flux per
material). The notes of every collapsed nuclide say what applied to it.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Dict

import numpy as np

from .ace import AceTable

MEC2 = 0.51099895
_GL_X, _GL_W = np.polynomial.legendre.leggauss(8)


def lethargy_groups(n: int, top: float = 20.0, bottom: float = 1e-11) -> np.ndarray:
    """n equal-lethargy groups between top and bottom (MeV), descending bounds."""
    return np.geomspace(top, bottom, n + 1)


def neutron_groups(n: int = 30, top: float = 20.0, thermal: float = 6.25e-7,
                   bottom: float = 1e-11, thermal_groups: int = 1) -> np.ndarray:
    """n groups in all: equal-lethargy ones from ``top`` down to the thermal cut-off
    (0.625 eV) and ``thermal_groups`` below it (equal lethargy down to 1 meV, the last
    one reaching ``bottom``). Several thermal groups are what upscatter needs to shape
    the thermal spectrum."""
    k = max(1, int(thermal_groups))
    fast = np.geomspace(top, thermal, n - k + 1)
    if k == 1:
        return np.concatenate([fast, [bottom]])
    return np.concatenate([fast, np.geomspace(thermal, 1e-9, k)[1:], [bottom]])


def photon_groups(n: int = 18, top: float = 20.0, bottom: float = 0.01) -> np.ndarray:
    """n equal-lethargy photon groups, with 0.511 MeV made a bound (pair production's
    photons then sit at the top of one group, not smeared over it)."""
    b = np.geomspace(top, bottom, n + 1)
    b[np.argmin(np.abs(np.log(b / 0.512)))] = 0.512
    return b


def standard_weight(kT: float = 2.53e-8, fission_from: float = 0.8203, theta: float = 1.4):
    """The usual smooth weighting spectrum: a Maxwellian at temperature kT (MeV) below
    4 kT, 1/E above it, and a fission spectrum sqrt(E) exp(-E/theta) above
    ``fission_from`` MeV, joined continuously."""
    ec = 4 * kT
    c_th = math.exp(4.0) / ec ** 2
    c_f = 1 / (fission_from ** 1.5 * math.exp(-fission_from / theta))

    def W(E):
        E = np.asarray(E, float)
        return np.where(E < ec, c_th * E * np.exp(-E / kT),
                        np.where(E < fission_from, 1.0 / np.maximum(E, 1e-300),
                                 c_f * np.sqrt(E) * np.exp(-E / theta)))
    return W


def flat_lethargy(E):
    """W(E) = 1/E: equal weight per unit lethargy."""
    return 1.0 / np.asarray(E, float)


@dataclass
class Micro:
    """Microscopic multigroup data of one nuclide (barns). scatter[l, g, g']."""
    name: str
    particle: str
    bounds: np.ndarray
    total: np.ndarray
    scatter: np.ndarray
    nu_fission: Optional[np.ndarray] = None
    chi: Optional[np.ndarray] = None
    production: Optional[np.ndarray] = None     # (G, Gp) photons made per neutron flux
    photon_bounds: Optional[np.ndarray] = None
    # the same by photon-production reaction (the table's MTRP identifiers, e.g. 102001 —
    # what MCNP's PIKMT card names): {identifier: (G, Gp)}, summing to ``production``
    production_by: Dict[int, np.ndarray] = field(default_factory=dict)
    awr: float = 0.0
    notes: List[str] = field(default_factory=list)
    # group-averaged response functions, barns (or MeV-barns for "heating"): neutrons by
    # reaction number ("1" total, "2" elastic, "101" disappearance, "102" capture, "18"
    # fission, "103" (n,p), ...); photons "incoherent", "coherent", "photoelectric", "pair"
    responses: Dict[str, np.ndarray] = field(default_factory=dict)

    @property
    def absorption(self):
        return self.total - self.scatter[0].sum(1)


def collapse_response(E, values, bounds, W: Optional[Callable] = None,
                      interpolation: str = "log-log") -> np.ndarray:
    """(G,) group averages of a response function given at points: a flux-to-dose
    conversion (MCNP's DE / DF cards), a detector efficiency, a dosimetry cross section.

    E ascending (MeV), bounds G + 1 descending. interpolation between the points:
    "log-log" (MCNP's default for DE / DF), "lin-lin", "log-lin" (log E, linear value) or
    "lin-log". W: the weighting spectrum inside a group (default 1/E). The response is
    held at its end values outside the table."""
    E, v = np.asarray(E, float), np.asarray(values, float)
    b = np.asarray(bounds, float)
    W = W or flat_lethargy
    out = np.zeros(b.size - 1)
    xlog, ylog = interpolation.split("-")[0] == "log", interpolation.split("-")[1] == "log"
    if ylog and (v <= 0).any():
        raise ValueError("log interpolation needs positive values")
    for g in range(b.size - 1):
        n = int(64 * max(1.0, math.log10(b[g] / b[g + 1]))) + 1
        e = np.unique(np.concatenate([np.geomspace(b[g + 1], b[g], n),
                                      E[(E > b[g + 1]) & (E < b[g])]]))
        f = np.interp(np.log(e) if xlog else e, np.log(E) if xlog else E,
                      np.log(v) if ylog else v)
        f = np.exp(f) if ylog else f
        w = W(e)
        den = np.trapezoid(w, e) if hasattr(np, "trapezoid") else np.trapz(w, e)
        num = np.trapezoid(w * f, e) if hasattr(np, "trapezoid") else np.trapz(w * f, e)
        out[g] = num / den if den > 0 else 0.0
    return out


# ============================================================================ helpers
def _legendre(L, mu):
    """P_l(mu), l = 0 .. L, stacked on a new first axis."""
    out = [np.ones_like(mu)]
    if L >= 1:
        out.append(mu)
    for l in range(2, L + 1):
        out.append(((2 * l - 1) * mu * out[-1] - (l - 1) * out[-2]) / l)
    return np.stack(out)


def _subintervals(bounds, n_log=6):
    """Incident-energy pieces of each group: equal in lethargy, plus fine ones just above
    the group's lower bound (where a heavy nucleus scatters out of the group). Returns
    (edges ascending within the whole range, group of each piece)."""
    b = np.asarray(bounds, float)
    edges, grp = [], []
    for g in range(b.size - 1):
        hi, lo = b[g], b[g + 1]
        e = set(np.geomspace(lo, hi, n_log + 1))
        for f in (0.002, 0.006, 0.02, 0.06, 0.2, 0.6):
            if lo * (1 + f) < hi:
                e.add(lo * (1 + f))
        e = np.array(sorted(e))
        edges.append(e)
        grp.append(np.full(e.size - 1, g))
    return edges, grp


def _integrals(E, sig, edges, W=None):
    """int sigma W dE over each [edges[i], edges[i+1]] (edges ascending); sigma is linear
    between the table's points and zero outside them. W None: 1/E (done in lethargy)."""
    lo, hi = max(edges[0], E[0]), min(edges[-1], E[-1])
    if hi <= lo:
        return np.zeros(edges.size - 1)
    extra = np.geomspace(lo, hi, max(2, int(40 * math.log10(hi / lo)) + 1))   # resolves W
    grid = np.unique(np.concatenate([E[(E > lo) & (E < hi)], np.clip(edges, lo, hi), extra]))
    s = np.interp(grid, E, sig)
    if W is None:
        x, f = np.log(grid), s
    else:
        x, f = grid, s * W(grid)
    cum = np.concatenate([[0.0], np.cumsum(0.5 * (f[1:] + f[:-1]) * np.diff(x))])
    return np.diff(np.interp(np.clip(edges, lo, hi), grid, cum))


def _tab(xss, at):
    """An ACE 'NR, NBT, INT, NE, x, y' table at ``at``: (x, y, next index)."""
    nr = int(xss[at])
    ne = int(xss[at + 1 + 2 * nr])
    a = at + 2 + 2 * nr
    return xss[a:a + ne], xss[a + ne:a + 2 * ne], a + 2 * ne


class _Angular:
    """Tabulated angular distribution versus incident energy (block AND or ANDP)."""

    def __init__(self, t: AceTable, base: int, loc: int):
        self.iso = loc <= 0
        if self.iso:
            return
        x = t.xss
        a = base + loc - 1
        ne = int(x[a])
        self.E = x[a + 1:a + 1 + ne].copy()
        self.tabs = []
        for lc in x[a + 1 + ne:a + 1 + 2 * ne].astype(int):
            if lc == 0:
                self.tabs.append(None)
            elif lc > 0:                                # 32 equiprobable bins
                self.tabs.append(("eq", x[base + lc - 1:base + lc + 32].copy()))
            else:
                b = base - lc - 1
                jj, n = int(x[b]), int(x[b + 1])
                self.tabs.append(("tab", jj, x[b + 2:b + 2 + n].copy(),
                                  x[b + 2 + n:b + 2 + 2 * n].copy()))

    @staticmethod
    def _one(tab, mu):
        if tab is None:
            return np.full_like(mu, 0.5)
        if tab[0] == "eq":
            c = tab[1]
            i = np.clip(np.searchsorted(c, mu, "right") - 1, 0, 31)
            return (1.0 / 32) / np.maximum(c[i + 1] - c[i], 1e-300)
        _, jj, c, p = tab
        if jj == 1:
            return p[np.clip(np.searchsorted(c, mu, "right") - 1, 0, c.size - 2)]
        return np.interp(mu, c, p)

    def pdf(self, E, mu):
        """p(mu) at incident energies E (K,) and cosines mu (K, ...)."""
        if self.iso:
            return np.full_like(mu, 0.5)
        a = np.clip(np.searchsorted(self.E, E, "right") - 1, 0, self.E.size - 1)
        b = np.minimum(a + 1, self.E.size - 1)
        r = np.where(b > a, (E - self.E[a]) / np.maximum(self.E[b] - self.E[a], 1e-300), 0.0)
        r = np.clip(r, 0.0, 1.0)
        out = np.empty_like(mu)
        for ia in np.unique(a):
            m = a == ia
            ib = b[m][0]
            sh = (-1,) + (1,) * (mu.ndim - 1)
            out[m] = (1 - r[m]).reshape(sh) * self._one(self.tabs[ia], mu[m]) \
                + r[m].reshape(sh) * self._one(self.tabs[ib], mu[m])
        return out

    def moments(self, E, L):
        """f_l(E) = int p(mu) P_l(mu) dmu, (L+1, K)."""
        x, w = np.polynomial.legendre.leggauss(64)
        mu = np.broadcast_to(x, (E.size, x.size)).copy()
        return np.einsum("lkn,kn,n->lk", _legendre(L, mu), self.pdf(E, mu), w)


def _two_body(E, ecm, awr, ang, bounds, L):
    """Transfer of a two-body reaction: incident energies E (K,), outgoing CM energy
    ecm (K,) (> 0), CM angular distribution ``ang``. Returns (K, L+1, G), each row's P0
    summing to one."""
    a = ecm + E / (awr + 1) ** 2
    b = 2 * np.sqrt(ecm * E) / (awr + 1)
    mb = np.clip((bounds[None, :] - a[:, None]) / np.maximum(b[:, None], 1e-300), -1, 1)
    mb[:, 0], mb[:, -1] = 1.0, -1.0              # whatever leaves the range stays in it
    hi, lo = mb[:, :-1], mb[:, 1:]               # CM cosines that land in each group
    half = 0.5 * (hi - lo)
    mu = 0.5 * (hi + lo)[..., None] + half[..., None] * _GL_X          # (K, G, n)
    ep = np.maximum(a[:, None, None] + b[:, None, None] * mu, 1e-300)
    mul = (mu * np.sqrt(ecm)[:, None, None] + (np.sqrt(E) / (awr + 1))[:, None, None]) \
        / np.sqrt(ep)
    p = ang.pdf(E, mu)
    out = np.einsum("lkgn,kgn,kg,n->klg", _legendre(L, np.clip(mul, -1, 1)), p, half, _GL_W)
    tot = out[:, 0].sum(1)
    return out / np.where(tot > 0, tot, 1.0)[:, None, None]


def _deposit(ep, mass, mul, bounds, L):
    """Point masses at lab energies ep with lab cosines mul -> (L+1, G)."""
    G = bounds.size - 1
    g = np.clip(G - np.searchsorted(bounds[::-1], ep, "right"), 0, G - 1)
    P = _legendre(L, np.clip(mul, -1, 1))
    out = np.zeros((L + 1, G))
    for l in range(L + 1):
        out[l] = np.bincount(g, weights=mass * P[l], minlength=G)
    return out


def _to_lab(ecm, mucm, E, awr):
    ep = np.maximum(ecm + E / (awr + 1) ** 2 + 2 * mucm * np.sqrt(ecm * E) / (awr + 1), 1e-300)
    return ep, (mucm * np.sqrt(ecm) + math.sqrt(E) / (awr + 1)) / np.sqrt(ep)


def _spread(eo, cdf, bounds):
    """Mass of a tabulated outgoing spectrum (points eo, cumulative cdf) in each group."""
    c = np.interp(bounds, eo, cdf, left=cdf[0], right=cdf[-1])
    out = c[:-1] - c[1:]
    out[-1] += c[-1] - cdf[0]                     # below the lowest bound: bottom group
    out[0] += cdf[-1] - c[0]
    return out


class _Law:
    """One energy law of a reaction: shape(E) -> (L+1, G) normalised transfer at one
    incident energy."""

    def __init__(self, t, base, law, idat, awr, cm, ang, bounds, L, notes, tag):
        self.t, self.law, self.awr, self.cm, self.ang = t, law, awr, cm, ang
        self.bounds, self.L, self.notes, self.tag = bounds, L, notes, tag
        x = t.xss
        d = base + idat - 1
        self.base = base
        if law in (4, 44, 61):
            nr = int(x[d])
            ne = int(x[d + 1 + 2 * nr])
            a = d + 2 + 2 * nr
            self.E = x[a:a + ne].copy()
            self.loc = x[a + ne:a + 2 * ne].astype(int)
            self._cache = {}
        elif law in (7, 9):
            self.E, self.theta, nxt = _tab(x, d)
            self.U = x[nxt]
        elif law == 11:
            self.E, self.a, nxt = _tab(x, d)
            self.Eb, self.b, nxt = _tab(x, nxt)
            self.U = x[nxt]
        elif law == 66:
            self.npsx, self.ap = int(x[d]), x[d + 1]
        elif law == 3:
            self.c1, self.c2 = x[d], x[d + 1]
        else:
            notes.append(f"{tag}: energy law {law} is not handled; an evaporation shape "
                         "is used in its place")

    # --- tabulated spectra -----------------------------------------------------------
    def _table(self, k):
        if k in self._cache:
            return self._cache[k]
        x = self.t.xss
        a = self.base + self.loc[k] - 1
        intt, n = int(x[a]), int(x[a + 1])
        nd, intt = intt // 10, intt % 10
        eo, pdf, cdf = (x[a + 2 + i * n:a + 2 + (i + 1) * n] for i in range(3))
        extra = None
        if self.law == 44:
            extra = (x[a + 2 + 3 * n:a + 2 + 4 * n], x[a + 2 + 4 * n:a + 2 + 5 * n])
        elif self.law == 61:
            extra = x[a + 2 + 3 * n:a + 2 + 4 * n].astype(int)
        self._cache[k] = (nd, intt, eo, pdf, cdf, extra)
        return self._cache[k]

    def _mu_nodes(self, k, i, n_mu=6):
        """CM/lab cosines and weights (pdf x Gauss weight) at outgoing point i of table k."""
        xg, wg = np.polynomial.legendre.leggauss(n_mu)
        nd, intt, eo, pdf, cdf, extra = self._table(k)
        if self.law == 44:
            R, A = extra[0][i], max(extra[1][i], 1e-8)
            p = A / (2 * math.sinh(A)) * (np.cosh(A * xg) + R * np.sinh(A * xg))
            return xg, wg * p
        if self.law == 61 and extra[i] > 0:
            x = self.t.xss
            b = self.base + extra[i] - 1
            jj, n = int(x[b]), int(x[b + 1])
            c, p = x[b + 2:b + 2 + n], x[b + 2 + n:b + 2 + 2 * n]
            return xg, wg * _Angular._one(("tab", jj, c, p), xg)
        return xg, wg * 0.5

    def _tabulated(self, E):
        a = int(np.clip(np.searchsorted(self.E, E, "right") - 1, 0, self.E.size - 1))
        b = min(a + 1, self.E.size - 1)
        r = 0.0 if b == a else float(np.clip((E - self.E[a]) / (self.E[b] - self.E[a]), 0, 1))
        out = np.zeros((self.L + 1, self.bounds.size - 1))
        plain = self.law == 4 and not self.cm
        f = self.ang.moments(np.array([E]), self.L)[:, 0] if plain else None
        for k, wk in ((a, 1 - r), (b, r)):
            if wk <= 0:
                continue
            nd, intt, eo, pdf, cdf, extra = self._table(k)
            if plain:                               # lab frame, angle independent of E'
                m = np.zeros(self.bounds.size - 1)
                if nd:
                    m += _deposit(eo[:nd], pdf[:nd], np.zeros(nd), self.bounds, 0)[0]
                if eo.size - nd > 1:
                    m += _spread(eo[nd:], cdf[nd:], self.bounds)
                out += wk * f[:, None] * m[None, :]
                continue
            if nd:
                out += wk * _deposit(eo[:nd], pdf[:nd], np.zeros(nd), self.bounds, self.L)
            for i in range(nd, eo.size - 1):        # each tabulated interval, at mid-point
                mass = cdf[i + 1] - cdf[i]
                if mass <= 0:
                    continue
                mu, w = self._mu_nodes(k, i)
                for frac in (0.25, 0.75):
                    ec = eo[i] + frac * (eo[i + 1] - eo[i])
                    if self.cm:
                        ep, ml = _to_lab(np.full_like(mu, ec), mu, E, self.awr)
                    else:
                        ep, ml = np.full_like(mu, ec), mu
                    out += wk * _deposit(ep, 0.5 * mass * w / w.sum(), ml, self.bounds, self.L)
        return out

    # --- formulas --------------------------------------------------------------------
    def _formula(self, E):
        if self.law == 66:
            emax = (self.ap - 1) / self.ap * (self.awr / (self.awr + 1) * E + self._q)
            if emax <= 0:
                return None
            e = np.linspace(0, emax, 400)
            pdf = np.sqrt(e) * (emax - e) ** (1.5 * self.npsx - 4)
        else:
            if self.law in (7, 9):
                th = float(np.interp(E, self.E, self.theta))
                top = E - self.U
            elif self.law == 11:
                aa, bb = float(np.interp(E, self.E, self.a)), float(np.interp(E, self.Eb, self.b))
                top = E - self.U
            else:                                   # stand-in for a law we do not read
                th, top = max(0.1 * math.sqrt(E), 1e-9), E
            if top <= 0:
                return None
            e = np.linspace(0, math.sqrt(top), 400) ** 2
            if self.law == 7:
                pdf = np.sqrt(e) * np.exp(-e / th)
            elif self.law == 11:
                pdf = np.exp(-e / aa) * np.sinh(np.sqrt(bb * e))
            else:
                pdf = e * np.exp(-e / th)
        cdf = np.concatenate([[0.0], np.cumsum(0.5 * (pdf[1:] + pdf[:-1]) * np.diff(e))])
        if cdf[-1] <= 0:
            return None
        cdf /= cdf[-1]
        out = np.zeros((self.L + 1, self.bounds.size - 1))
        if self.law == 66 and self.cm:
            mid = 0.5 * (e[1:] + e[:-1])
            xg, wg = np.polynomial.legendre.leggauss(6)
            for m_, ec in zip(np.diff(cdf), mid):
                ep, ml = _to_lab(np.full_like(xg, ec), xg, E, self.awr)
                out += _deposit(ep, m_ * wg / 2, ml, self.bounds, self.L)
        else:
            out[0] = _spread(e, cdf, self.bounds)
        return out

    def shape(self, E):
        if self.law in (4, 44, 61):
            out = self._tabulated(E)
        else:
            out = self._formula(E)
            if out is None:
                return None
        tot = out[0].sum()
        return out / tot if tot > 0 else None


# ============================================================================ weights
class _Weights:
    """Reaction rates int sigma(E) W(E) dE over the incident-energy pieces of every group,
    on one master grid: the table's points, every piece edge, a regular log grid (so the
    weighting spectrum is resolved) and any extra points (the resonances of the other
    nuclides of a mixture)."""

    def __init__(self, E, bounds, n_log, W, extra=None, factor=None):
        self.E = E
        edges, grp = _subintervals(bounds, n_log)
        self.grp = np.concatenate(grp)
        lo = np.concatenate([e[:-1] for e in edges])
        hi = np.concatenate([e[1:] for e in edges])
        self.mid = np.sqrt(lo * hi)
        a, b = E[0], E[-1]
        lo, hi = np.clip(lo, a, b), np.clip(hi, a, b)
        parts = [E, lo, hi, np.geomspace(a, b, int(40 * math.log10(b / a)) + 2)]
        if extra is not None:
            parts.append(extra[(extra > a) & (extra < b)])
        self.grid = g = np.unique(np.concatenate(parts))
        self.ilo, self.ihi = np.searchsorted(g, lo), np.searchsorted(g, hi)
        self.W = W(g) * (1.0 if factor is None else factor(g))
        self.G = len(edges)
        self.flux = self.rate(np.ones(E.size))
        phi = np.bincount(self.grp, weights=self.flux, minlength=self.G)
        self.live = phi > 0
        self.den = np.where(self.live, phi, 1.0)

    def _cum(self, f):
        g = self.grid
        return np.concatenate([[0.0], np.cumsum(0.5 * (f[1:] + f[:-1]) * np.diff(g))])

    def rate(self, sig, rep: bool = False, E=None):
        """Rates per piece; with ``rep`` also the rate-weighted mean energy of each piece
        (the energy that stands for it: above a threshold that lies inside it). ``E``:
        the grid ``sig`` is given on, if not the table's (zero outside it)."""
        s = np.interp(self.grid, self.E if E is None else E, sig, left=0.0, right=0.0)
        c = self._cum(s * self.W)
        w = c[self.ihi] - c[self.ilo]
        if not rep:
            return w
        c = self._cum(s * self.W * self.grid)
        we = c[self.ihi] - c[self.ilo]
        return w, np.where(w > 0, we / np.where(w > 0, w, 1.0), self.mid)

    def group(self, w):
        """Pieces summed into groups and divided by the group flux."""
        return np.bincount(self.grp, weights=w, minlength=self.G) / self.den


# ============================================================================ thermal
def free_gas_density(E, Ep, awr, kT):
    """The free-gas scattering kernel sigma(E -> E') / sigma_free per unit E' for a
    constant free-atom cross section and isotropic CM scattering:

        (eta^2 / 2E) { exp(e - e') [erf(eta sqrt(e) - rho sqrt(e')) -/+ erf(eta sqrt(e) + rho sqrt(e'))]
                       + erf(eta sqrt(e') - rho sqrt(e)) +/- erf(eta sqrt(e') + rho sqrt(e)) }

    with e = E/kT, eta = (A+1)/(2 sqrt A), rho = (A-1)/(2 sqrt A), upper signs for
    E' < E. For A = 1 this is Wigner and Wilkins' proton-gas kernel. The downscatter
    branch is written with scaled complementary error functions so that it does not
    overflow at E >> kT."""
    from scipy.special import erf, erfcx
    eta, rho = (awr + 1) / (2 * math.sqrt(awr)), (awr - 1) / (2 * math.sqrt(awr))
    se, sp = np.sqrt(E / kT), np.sqrt(np.maximum(Ep, 0.0) / kT)
    y1, y2 = eta * sp - rho * se, eta * sp + rho * se
    x1, x2 = eta * se - rho * sp, eta * se + rho * sp
    down = Ep < E
    xs1 = np.where(down, x1, 1.0)                       # (erfcx only where x1 > 0)
    dn = -(np.exp(-(rho * se - eta * sp) ** 2) * erfcx(xs1)
           - np.exp(-(rho * se + eta * sp) ** 2) * erfcx(x2)) + erf(y1) + erf(y2)
    up = np.exp(np.minimum((E - Ep) / kT, 0.0)) * (erf(x1) + erf(x2)) + erf(y1) - erf(y2)
    return eta ** 2 / (2 * E) * np.maximum(np.where(down, dn, up), 0.0)


def _free_gas_p0(E, awr, kT, bounds):
    """Group-to-group part of the free-gas kernel from incident energy E: (G,), sum 1."""
    x, w = np.polynomial.legendre.leggauss(12)
    cuts = np.unique(np.concatenate([bounds, [min(max(E, bounds[-1]), bounds[0])]]))
    lo, hi = np.sqrt(cuts[:-1]), np.sqrt(cuts[1:])               # integrate in sqrt(E')
    s = 0.5 * (hi + lo)[:, None] + 0.5 * (hi - lo)[:, None] * x[None, :]
    val = (free_gas_density(E, s * s, awr, kT) * 2 * s * w[None, :]).sum(1) * 0.5 * (hi - lo)
    G = bounds.size - 1
    g = np.clip(G - np.searchsorted(bounds[::-1], 0.5 * (cuts[:-1] + cuts[1:]), "right"), 0, G - 1)
    out = np.bincount(g, weights=val, minlength=G)
    if out.sum() <= 0:                    # everything lands outside the groups: nearest one
        out[0 if E >= bounds[0] else G - 1] = 1.0
    return out / out.sum()


def free_gas(E, awr, kT, bounds, L, n=(10, 10, 12, 6)):
    """Transfer of elastic scattering off a free gas at temperature kT: (K, L+1, G), each
    row's P0 summing to one, upscatter included.

    The energy transfer (P0) is the analytic kernel integrated over each group. The
    angular moments come from a direct quadrature of the collision: Maxwellian target
    speed, isotropic target direction, rate proportional to the relative speed, isotropic
    scattering in the centre of mass; the mean P_l of what lands in each group is applied
    to the analytic P0."""
    from scipy.special import roots_genlaguerre
    E = np.atleast_1d(np.asarray(E, float))
    G = bounds.size - 1
    out = np.zeros((E.size, L + 1, G))
    for k in range(E.size):
        out[k, 0] = _free_gas_p0(E[k], awr, kT, bounds)
    if L == 0:
        return out
    y, wy = roots_genlaguerre(n[0], 0.5)                       # y = A V^2 / (2 kT)
    mt, wmt = np.polynomial.legendre.leggauss(n[1])
    mc, wmc = np.polynomial.legendre.leggauss(n[2])
    ph = (np.arange(n[3]) + 0.5) * math.pi / n[3]
    v = np.sqrt(2 * E)[:, None, None, None, None]
    V = np.sqrt(2 * kT * y / awr)[None, :, None, None, None]
    mt_, mc_ = mt[None, None, :, None, None], mc[None, None, None, :, None]
    ph_ = ph[None, None, None, None, :]
    st = np.sqrt(1 - mt_ ** 2)
    g = np.sqrt(np.maximum(v * v + V * V - 2 * v * V * mt_, 0.0))        # relative speed
    ux, uz = awr * V * st / (awr + 1), (v + awr * V * mt_) / (awr + 1)   # CM velocity
    c = awr * g / (awr + 1)
    sc = np.sqrt(1 - mc_ ** 2)
    vx, vy, vz = ux + c * sc * np.cos(ph_), c * sc * np.sin(ph_), uz + c * mc_
    sp2 = np.maximum(vx * vx + vy * vy + vz * vz, 1e-300)
    wt = (wy[None, :, None, None, None] * wmt[None, None, :, None, None]
          * wmc[None, None, None, :, None] * g) * np.ones_like(sp2)
    for k in range(E.size):
        o = _deposit(0.5 * sp2[k].ravel(), wt[k].ravel(), (vz[k] / np.sqrt(sp2[k])).ravel(),
                     bounds, L)
        ratio = np.where(o[0] > 0, o[1:] / np.where(o[0] > 0, o[0], 1.0), 0.0)
        out[k, 1:] = np.clip(ratio, -1, 1) * out[k, 0]
    return out


class Thermal:
    """An S(alpha, beta) table (ACE class t): the bound-atom inelastic cross section and
    its outgoing energy-angle distributions, and coherent (Bragg) or incoherent elastic
    scattering."""

    def __init__(self, t: AceTable):
        x, nx, jx = t.xss, t.nxs, t.jxs
        self.t, self.kT = t, t.temperature
        self.nil, self.nieb, self.ifeng = int(nx[3]), int(nx[4]), int(nx[7])
        ne = int(x[jx[1]])
        self.E = x[jx[1] + 1:jx[1] + 1 + ne].copy()
        self.sig = x[jx[1] + 1 + ne:jx[1] + 1 + 2 * ne].copy()
        self.emax = float(self.E[-1])
        self.notes = []
        self.el = None
        if jx[4]:
            n2 = int(x[jx[4]])
            e2, p2 = x[jx[4] + 1:jx[4] + 1 + n2].copy(), x[jx[4] + 1 + n2:jx[4] + 1 + 2 * n2].copy()
            mode = int(nx[5])
            if mode == 4 or (mode == 5 and int(nx[6]) < 0):
                self.el = ("coherent", e2, p2)
                if mode == 5:
                    self.notes.append("mixed elastic: only the coherent part is used")
            else:
                ncl = int(nx[6]) + 1
                mu = x[jx[6]:jx[6] + n2 * ncl].reshape(n2, ncl).copy() if jx[6] else None
                self.el = ("incoherent", e2, p2, mu)

    # --- inelastic -------------------------------------------------------------------
    def _records(self, i):
        """(E', mass, cosines (n, m)) of the outgoing distribution at incident energy i."""
        x, jx = self.t.xss, self.t.jxs
        ne = self.E.size
        if self.ifeng == 2:
            loc, n = int(x[jx[3] + i]), int(x[jx[3] + ne + i])
            rec = x[loc + 1:loc + 1 + n * (self.nil + 2)].reshape(n, self.nil + 2)
            eo, cdf, mu = rec[:, 0], rec[:, 2], rec[:, 3:]
            self._cdf = cdf
            mass = np.diff(cdf, prepend=0.0)                  # mass up to each point
            mass = 0.5 * (mass + np.append(mass[1:], 0.0))    # shared between neighbours
            return eo, mass / mass.sum(), mu
        n = self.nieb
        rec = x[jx[3] + i * n * (self.nil + 2):jx[3] + (i + 1) * n * (self.nil + 2)]
        rec = rec.reshape(n, self.nil + 2)
        w = np.ones(n)
        if self.ifeng == 1 and n >= 4:                        # skewed: 1, 4, 10 ... 10, 4, 1
            w[:] = 10.0
            w[[0, -1]], w[[1, -2]] = 1.0, 4.0
        return rec[:, 0], w / w.sum(), rec[:, 1:]

    def shape(self, E, bounds, L):
        """(L+1, G) normalised transfer of inelastic scattering at incident energy E."""
        a = int(np.clip(np.searchsorted(self.E, E, "right") - 1, 0, self.E.size - 1))
        b = min(a + 1, self.E.size - 1)
        r = 0.0 if b == a else float(np.clip((E - self.E[a]) / (self.E[b] - self.E[a]), 0, 1))
        out = np.zeros((L + 1, bounds.size - 1))
        for i, wi in ((a, 1 - r), (b, r)):
            if wi <= 0:
                continue
            eo, mass, mu = self._records(i)
            m = mu.shape[1]
            part = _deposit(np.repeat(eo, m), np.repeat(mass / m, m), mu.ravel(), bounds, L)
            if self.ifeng == 2 and eo.size > 1:       # a continuous spectrum: spread it
                p0 = _spread(eo, self._cdf, bounds)
                p0 = p0 / p0.sum()
                ratio = np.where(part[0] > 0, part / np.where(part[0] > 0, part[0], 1.0), 0.0)
                near = np.where(part[0] > 0)[0]       # groups the points missed: neighbour's
                if near.size:
                    fill = near[np.argmin(np.abs(np.arange(p0.size)[:, None] - near[None, :]), 1)]
                    ratio = ratio[:, fill]
                part = ratio * p0[None, :]
            out += wi * part
        return out / out[0].sum()

    # --- elastic ---------------------------------------------------------------------
    def elastic(self, E):
        """Elastic cross section at energies E (barns)."""
        if self.el is None:
            return np.zeros_like(E)
        if self.el[0] == "coherent":
            _, e2, p2 = self.el
            k = np.searchsorted(e2, E, "right") - 1
            return np.where((k >= 0) & (E <= self.emax), p2[np.clip(k, 0, None)] / E, 0.0)
        return np.where(E <= self.emax, np.interp(E, self.el[1], self.el[2]), 0.0)

    def elastic_moments(self, E, L):
        """f_l (L+1,) of elastic scattering at one energy (no energy change)."""
        if self.el[0] == "coherent":
            _, e2, p2 = self.el
            k = int(np.searchsorted(e2, E, "right"))
            if k == 0:
                return np.eye(L + 1)[0]
            dp = np.diff(p2[:k], prepend=0.0)
            return _legendre(L, np.clip(1 - 2 * e2[:k] / E, -1, 1)) @ dp / p2[k - 1]
        mu = self.el[3]
        if mu is None:
            return np.eye(L + 1)[0]
        i = int(np.clip(np.searchsorted(self.el[1], E), 0, mu.shape[0] - 1))
        return _legendre(L, mu[i]).mean(1)


# ============================================================================ URR
def urr_factors(t: AceTable, E, s_tot, s_el, s_fis, s_cap, sigma0):
    """Self-shielding factors in the unresolved-resonance range from the table's
    probability tables: (energies, f_total, f_elastic, f_fission), or None.

    At each tabulated energy the cross section takes value sigma_k with probability p_k.
    With a background sigma0 (barns per atom) the flux in band k goes as
    1 / (sigma_t,k + sigma0), so the effective cross section is
    sum p_k sigma_x,k / (sigma_t,k + sigma0)  /  sum p_k / (sigma_t,k + sigma0)."""
    x, k0 = t.xss, int(t.jxs[23])
    if k0 <= 0:
        return None
    N, M, iff = int(x[k0]), int(x[k0 + 1]), int(x[k0 + 5])
    Eu = x[k0 + 6:k0 + 6 + N]
    tab = x[k0 + 6 + N:k0 + 6 + N + 6 * N * M].reshape(N, 6, M)
    smooth = [np.interp(Eu, E, s) for s in (s_tot, s_el, s_fis, s_cap)]
    s0 = np.broadcast_to(np.asarray(sigma0(Eu) if callable(sigma0) else sigma0, float), (N,))
    f = np.ones((3, N))
    for i in range(N):
        p = np.diff(tab[i, 0], prepend=0.0)
        el, fis, cap = tab[i, 2], tab[i, 3], tab[i, 4]
        if iff == 1:                                    # factors on the smooth values
            el, fis, cap = el * smooth[1][i], fis * smooth[2][i], cap * smooth[3][i]
        other = max(smooth[0][i] - smooth[1][i] - smooth[2][i] - smooth[3][i], 0.0)
        tot = el + fis + cap + other
        wgt = p / (tot + s0[i])
        for j, sx in enumerate((tot, el, fis)):
            dil = (p * sx).sum()
            if dil > 0:
                f[j, i] = (wgt * sx).sum() / wgt.sum() / dil
    return Eu, f[0], f[1], f[2]


# ============================================================================ neutrons
def collapse_neutron(t: AceTable, bounds, L: int = 3, W: Optional[Callable] = None,
                     photon_bounds=None, n_log: int = 6, background=None,
                     thermal: str = "free_gas", sab: Optional[AceTable] = None) -> Micro:
    """Multigroup data of a continuous-energy neutron table.

    bounds: G+1 group bounds in MeV, descending.  photon_bounds: also build the neutron
    -> photon production matrix onto those photon groups.
    background: None (infinite dilution) or (E, sigma0): the cross section per atom of
        this nuclide of everything else the neutron can hit -- the other nuclides of
        the material and, for a lump, the escape cross section. The flux is then
        weighted by 1 / (sigma_t(E) + sigma0(E)) (narrow-resonance self-shielding), and
        the unresolved range uses the probability tables.
    thermal: "rest" (targets at rest, no upscatter) or "free_gas" (elastic scattering
        below 400 kT off a Maxwellian gas).  sab: a thermal S(alpha, beta) table that
        replaces free-atom elastic scattering below its top energy."""
    bounds = np.asarray(bounds, float)
    G = bounds.size - 1
    x, nx, jx = t.xss, t.nxs, t.jxs
    nes, ntr, nr = int(nx[3]), int(nx[4]), int(nx[5])
    awr = t.awr
    kT = max(t.temperature, 1e-12)
    if W is None:
        W = standard_weight(max(t.temperature, 2.53e-8))
    E = x[jx[1]:jx[1] + nes]
    s_tot = x[jx[1] + nes:jx[1] + 2 * nes].copy()
    s_el = x[jx[1] + 3 * nes:jx[1] + 4 * nes].copy()
    notes: List[str] = []
    mts = x[jx[3]:jx[3] + ntr].astype(int)
    qs = x[jx[4]:jx[4] + ntr]
    tys = x[jx[5]:jx[5] + ntr].astype(int)

    def reaction_xs(i):
        a = jx[7] + int(x[jx[6] + i]) - 1
        ie, ne = int(x[a]), int(x[a + 1])
        s = np.zeros(nes)
        s[ie - 1:ie - 1 + ne] = x[a + 2:a + 2 + ne]
        return s

    fis_idx = [i for i in range(nr) if tys[i] == 19]
    s_fis = sum((reaction_xs(i) for i in fis_idx), np.zeros(nes))
    scale = {}                                       # reaction index -> factor array (URR)
    factor = extra = None
    if background is not None:
        eb, s0 = np.asarray(background[0], float), np.asarray(background[1], float)
        extra = eb

        def sigma0(e):
            return np.interp(e, eb, s0)

        cap = reaction_xs(int(np.flatnonzero(mts == 102)[0])) if (mts == 102).any() \
            else np.zeros(nes)
        u = urr_factors(t, E, s_tot, s_el, s_fis, cap, sigma0)
        if u is not None:
            eu, ft, fe, ff = u
            inside = (E >= eu[0]) & (E <= eu[-1])
            s_tot[inside] *= np.interp(E[inside], eu, ft)
            s_el[inside] *= np.interp(E[inside], eu, fe)
            fa = np.ones(nes)
            fa[inside] = np.interp(E[inside], eu, ff)
            for i in fis_idx:
                scale[i] = fa
            s_fis = s_fis * fa
            notes.append(f"unresolved resonances ({eu[0] * 1e3:.3g} - {eu[-1] * 1e3:.3g} keV)"
                         f" shielded with the probability tables: total x "
                         f"{ft.min():.3f} - {ft.max():.3f}")
        st_shielded = s_tot

        def factor(e):
            return 1.0 / np.maximum(np.interp(e, E, st_shielded) + sigma0(e), 1e-30)

    wts = _Weights(E, bounds, n_log, W, extra, factor)
    grp, den = wts.grp, wts.den
    if not wts.live.all():
        notes.append(f"{int((~wts.live).sum())} groups lie outside the table's energies "
                     f"({E[0]:.3g} - {E[-1]:.3g} MeV): left empty")
    total = wts.group(wts.rate(s_tot))
    scatter = np.zeros((L + 1, G, G))

    def add(shape, w, mult=1.0):
        np.add.at(scatter, (slice(None), grp), np.moveaxis(shape * (w * mult)[:, None, None], 0, 1))

    # ---- elastic: bound atoms (S(alpha, beta)), free gas, or at rest
    th = Thermal(sab) if sab is not None else None
    e_sab = th.emax if th is not None else 0.0
    if th is not None:
        notes += [f"{sab.name}: {n}" for n in th.notes]
        free = np.where(E <= e_sab, 0.0, s_el)
        # the total changes with the scattering it contains
        d_el = wts.rate(s_el - free)
        w_in, Ein = wts.rate(th.sig, True, th.E)
        on = np.flatnonzero(w_in > 0)
        sh = np.zeros((wts.mid.size, L + 1, G))
        for k in on:
            sh[k] = th.shape(Ein[k], bounds, L)
        add(sh, w_in)
        w_te, Ete = wts.rate(th.elastic(wts.grid), True, wts.grid)
        if (w_te > 0).any():
            fl = np.zeros((wts.mid.size, L + 1))
            for k in np.flatnonzero(w_te > 0):
                fl[k] = th.elastic_moments(Ete[k], L)
            for l in range(L + 1):
                scatter[l][np.arange(G), np.arange(G)] += np.bincount(
                    grp, weights=w_te * fl[:, l], minlength=G)
        total = total + wts.group(w_in + w_te - d_el)
        notes.append(f"bound-atom scattering below {e_sab * 1e6:.3g} eV from {sab.name}")
    else:
        free = s_el
    ang_el = _Angular(t, jx[9], int(x[jx[8]]))
    w, Ek = wts.rate(free, True)
    on = w > 0
    e_fg = 400 * kT if thermal == "free_gas" else 0.0
    if on.any():
        sh = np.zeros((Ek.size, L + 1, G))
        hot = on & (Ek >= e_fg)
        cold = on & (Ek < e_fg)
        if hot.any():
            sh[hot] = _two_body(Ek[hot], Ek[hot] * (awr / (awr + 1)) ** 2, awr, ang_el, bounds, L)
        if cold.any():
            sh[cold] = free_gas(Ek[cold], awr, kT, bounds, L)
            notes.append(f"free-gas scattering below {e_fg * 1e6:.3g} eV")
        add(sh, w)
    elif thermal != "free_gas" and E[0] < 5 * kT < bounds[0] and th is None:
        pass
    if thermal != "free_gas" and th is None and E[0] < 5 * kT < bounds[0]:
        notes.append("targets at rest: no upscatter (groups below "
                     f"~{5 * kT * 1e6:.2g} eV are approximate)")

    nu_fission = chi = None
    for i in range(nr):
        mt, ty = int(mts[i]), int(tys[i])
        tag = f"MT{mt}"
        sig = reaction_xs(i)
        if i in scale:
            sig = sig * scale[i]
        w, Ek = wts.rate(sig, True)
        on = np.flatnonzero(w > 0)
        if not on.size or ty == 0 or ty == 19:
            continue
        cm = ty < 0
        if abs(ty) > 100:                           # tabulated yield
            ey, yy, _ = _tab(x, jx[11] + abs(ty) - 101)
            mult = np.interp(Ek, ey, yy)
        else:
            mult = np.full(Ek.size, float(abs(ty)))
        ang = _Angular(t, jx[9], int(x[jx[8] + i + 1]))
        addr = jx[11] + int(x[jx[10] + i]) - 1
        laws = []
        while True:                                 # the chain of energy laws
            lnw, law, idat = int(x[addr]), int(x[addr + 1]), int(x[addr + 2])
            ev, pv, _ = _tab(x, addr + 3)
            lw = _Law(t, jx[11], law, idat, awr, cm, ang, bounds, L, notes, tag)
            lw._q = float(qs[i])
            laws.append((lw, ev.copy(), pv.copy()))
            if lnw == 0:
                break
            addr = jx[11] + lnw - 1
        sh = np.zeros((Ek.size, L + 1, G))
        for lw, ev, pv in laws:
            pk = np.interp(Ek[on], ev, pv, left=0.0, right=pv[-1]) if ev.size else np.ones(on.size)
            if len(laws) == 1:
                pk = np.ones(on.size)
            if lw.law == 3:
                ecm = lw.c2 * (Ek[on] - lw.c1)
                ok = ecm > 0
                part = np.zeros((on.size, L + 1, G))
                if ok.any():
                    part[ok] = _two_body(Ek[on][ok], ecm[ok], awr, ang, bounds, L)
                sh[on] += pk[:, None, None] * part
            else:
                for j, k in enumerate(on):
                    if pk[j] > 0:
                        s_ = lw.shape(Ek[k])
                        if s_ is not None:
                            sh[k] += pk[j] * s_
        norm = sh[:, 0].sum(1)
        lost = w[on][norm[on] <= 0].sum() / max(w[on].sum(), 1e-300)
        if lost > 1e-3:
            notes.append(f"{tag}: no outgoing spectrum for {100 * lost:.2g} % of the "
                         "reaction rate (near threshold): treated as absorption")
        sh /= np.where(norm > 0, norm, 1.0)[:, None, None]
        add(sh, w, mult)

    # ---- fission: nu sigma_f and chi
    if fis_idx and jx[2] > 0:
        nu = _nubar(t, E)
        wf = wts.rate(s_fis * nu)
        nu_fission = wts.group(wf)
        chi = np.zeros(G)
        i = fis_idx[0]
        addr = jx[11] + int(x[jx[10] + i]) - 1
        lw = _Law(t, jx[11], int(x[addr + 1]), int(x[addr + 2]), awr, False,
                  _Angular(t, jx[9], 0), bounds, 0, notes, "fission")
        lw._q = 0.0
        wg = np.bincount(grp, weights=wf, minlength=G)
        for g in np.flatnonzero(wg > 0):            # (the spectrum changes slowly with E)
            s_ = lw.shape(math.sqrt(bounds[g] * bounds[g + 1]))
            if s_ is not None:
                chi += wg[g] * s_[0]
        chi = chi / chi.sum() if chi.sum() > 0 else None
        if len(fis_idx) > 1 or int(x[addr]) != 0:
            notes.append("fission: the spectrum of the first fission reaction/law is used "
                         "for all of it")
        notes.append("fission: prompt spectrum with total nu (no delayed-neutron spectrum)")

    scatter /= den[None, :, None]
    out = Micro(t.name, "n", bounds, total, scatter, nu_fission, chi, awr=awr, notes=notes)
    # response functions for tallies: every reaction of the table, and the energy
    # deposited (the table's heating numbers, MeV per collision, times the total)
    grab = wts.group
    out.responses = {"1": total, "2": grab(wts.rate(s_el)),
                     "101": grab(wts.rate(x[jx[1] + 2 * nes:jx[1] + 3 * nes])),
                     "heating": grab(wts.rate(s_tot * x[jx[1] + 4 * nes:jx[1] + 5 * nes]))}
    for i in range(ntr):
        r = reaction_xs(i) if i not in scale else reaction_xs(i) * scale[i]
        out.responses[str(int(mts[i]))] = grab(wts.rate(r))
    if fis_idx:
        out.responses["18"] = grab(wts.rate(s_fis))
    if photon_bounds is not None:
        out.photon_bounds = np.asarray(photon_bounds, float)
        out.production, out.production_by = _photon_production(
            t, wts, bounds, out.photon_bounds, notes, reaction_xs, mts)
    return out


def _nubar(t: AceTable, E):
    x, k = t.xss, int(t.jxs[2])
    if x[k] < 0:                                    # prompt and total: take the total
        k = k + int(abs(x[k])) + 1
    if int(x[k]) == 1:
        nc = int(x[k + 1])
        return np.polyval(x[k + 2:k + 2 + nc][::-1], E)
    ex, nu, _ = _tab(x, k + 1)
    return np.interp(E, ex, nu)


def _photon_production(t, wts, bounds, pb, notes, reaction_xs, mts):
    """(G, Gp) photons per unit neutron flux (barns x multiplicity), isotropic; and the
    same per photon-production reaction {MTRP identifier: (G, Gp)}."""
    x, nx, jx = t.xss, t.nxs, t.jxs
    ntrp = int(nx[6])
    G, Gp = bounds.size - 1, pb.size - 1
    out = np.zeros((G, Gp))
    by: Dict[int, np.ndarray] = {}
    if ntrp == 0 or jx[13] == 0:
        return out, by
    E, grp = wts.E, wts.grp
    nes = E.size
    mt_index = {int(m): i for i, m in enumerate(mts)}
    skipped = 0
    for i in range(ntrp):
        mtp = int(x[jx[13] + i])
        a = jx[15] + int(x[jx[14] + i]) - 1
        mftype = int(x[a])
        if mftype == 13:
            ie, ne = int(x[a + 1]), int(x[a + 2])
            sig = np.zeros(nes)
            sig[ie - 1:ie - 1 + ne] = x[a + 3:a + 3 + ne]
        else:                                        # yield x a reaction's cross section
            mtm = int(x[a + 1])
            ey, yy, _ = _tab(x, a + 2)
            if mtm in mt_index:
                base = reaction_xs(mt_index[mtm])
            elif mtm == 2:
                base = x[jx[1] + 3 * nes:jx[1] + 4 * nes]
            elif mtm == 1:
                base = x[jx[1] + nes:jx[1] + 2 * nes]
            else:
                skipped += 1
                continue
            sig = base * np.interp(E, ey, yy, left=0.0)
        w, Ek = wts.rate(sig, True)
        on = np.flatnonzero(w > 0)
        if not on.size:
            continue
        addr = jx[19] + int(x[jx[18] + i]) - 1
        law, idat = int(x[addr + 1]), int(x[addr + 2])
        d = jx[19] + idat - 1
        mine = np.zeros((G, Gp))
        if law == 2:                                 # one line
            lp, eg = int(x[d]), x[d + 1]
            ep = eg + (t.awr / (t.awr + 1)) * Ek[on] if lp == 2 else np.full(on.size, eg)
            g = np.clip(Gp - np.searchsorted(pb[::-1], ep, "right"), 0, Gp - 1)
            np.add.at(mine, (grp[on], g), w[on])
        elif law == 4:
            lw = _Law(t, jx[19], 4, idat, t.awr, False, _Angular(t, 0, 0), pb, 0, notes,
                      f"photons of MT{mtp // 1000}")
            for k in on:
                s_ = lw.shape(Ek[k])
                if s_ is not None:
                    mine[grp[k]] += w[k] * s_[0]
        else:
            skipped += 1
            continue
        out += mine
        mine = mine / wts.den[:, None]
        by[mtp] = by[mtp] + mine if mtp in by else mine
    if skipped:
        notes.append(f"photon production: {skipped} reactions with data this reader "
                     "does not handle were left out")
    return out / wts.den[:, None], by


# ============================================================================ photons
_V_INC = np.array([0, .005, .01, .05, .1, .15, .2, .3, .4, .5, .6, .7, .8, .9, 1., 1.5, 2.,
                   3., 4., 5., 8.])
_V_COH = np.array([0., .01, .02, .03, .04, .05, .06, .08, .10, .12, .15, .18, .20, .25, .30,
                   .35, .40, .45, .50, .55, .60, .70, .80, .90, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5,
                   1.6, 1.7, 1.8, 1.9, 2.0, 2.2, 2.4, 2.6, 2.8, 3.0, 3.2, 3.4, 3.6, 3.8, 4.0,
                   4.2, 4.4, 4.6, 4.8, 5.0, 5.2, 5.4, 5.6, 5.8, 6.0])
_KV = 1.0 / 0.012398420                              # E (MeV) -> 1/wavelength (1/Angstrom)


def _form_factors(t: AceTable):
    """((v, S(v)) incoherent, (v, F(v)) coherent), v = sin(theta/2)/lambda in 1/Angstrom,
    from either table layout."""
    x, jx = t.xss, t.jxs
    ninc, ncoh = int(jx[3] - jx[2]), int(jx[4] - jx[3])
    if ninc == 21 and ncoh == 110:
        return (_V_INC, x[jx[2]:jx[2] + 21]), (_V_COH, x[jx[3] + 55:jx[3] + 110])
    n, m = ninc // 2, ncoh // 3                       # the grids are stored with the data
    return (x[jx[2]:jx[2] + n], x[jx[2] + n:jx[2] + 2 * n]), \
        (x[jx[3]:jx[3] + m], x[jx[3] + 2 * m:jx[3] + 3 * m])


def collapse_photon(t: AceTable, bounds, L: int = 3, W: Optional[Callable] = None,
                    n_log: int = 6) -> Micro:
    """Multigroup data of a photoatomic table (barns per atom)."""
    bounds = np.asarray(bounds, float)
    G = bounds.size - 1
    x, jx = t.xss, t.jxs
    nes, Z = int(t.nxs[3]), int(t.nxs[2])
    W = W or flat_lethargy
    E = np.exp(x[jx[1]:jx[1] + nes])
    col = [np.where(x[jx[1] + k * nes:jx[1] + (k + 1) * nes] != 0,
                    np.exp(x[jx[1] + k * nes:jx[1] + (k + 1) * nes]), 0.0) for k in range(1, 5)]
    s_inc, s_coh, s_pe, s_pp = col
    notes: List[str] = ["photoelectric absorption deposits locally (no fluorescence); "
                        "pair production makes two 0.511 MeV photons; no bremsstrahlung"]
    wts = _Weights(E, bounds, n_log, W)
    grp, den, Ek, weights = wts.grp, wts.den, wts.mid, wts.rate
    total = wts.group(weights(s_inc + s_coh + s_pe + s_pp))
    scatter = np.zeros((L + 1, G, G))
    (vi, Si), (vc, Fc) = _form_factors(t)
    # incoherent: Klein-Nishina x S(v); E' = E / (1 + k (1 - mu)) is monotonic in mu
    k_ = Ek / MEC2
    mb = np.clip(1 - (Ek[:, None] / bounds[None, :] - 1) / k_[:, None], -1, 1)
    mb[:, -1] = -1.0
    mb = np.minimum.accumulate(mb, axis=1)
    hi, lo = mb[:, :-1], mb[:, 1:]
    half = 0.5 * (hi - lo)
    mu = 0.5 * (hi + lo)[..., None] + half[..., None] * _GL_X
    r = 1.0 / (1 + k_[:, None, None] * (1 - mu))                       # E'/E
    kn = r * r * (r + 1 / r - 1 + mu * mu)
    v = _KV * Ek[:, None, None] * np.sqrt(np.maximum(0.5 * (1 - mu), 0.0))
    S = np.interp(v, vi, Si, right=Si[-1]) / max(Z, 1)
    sh = np.einsum("lkgn,kgn,kg,n->klg", _legendre(L, mu), kn * S, half, _GL_W)
    norm = sh[:, 0].sum(1)
    sh /= np.where(norm > 0, norm, 1.0)[:, None, None]
    w = weights(s_inc)
    np.add.at(scatter, (slice(None), grp), np.moveaxis(sh * w[:, None, None], 0, 1))
    # coherent: stays in the group; Thomson x F(v)^2
    xg, wg = np.polynomial.legendre.leggauss(96)
    # forward peaked: put the nodes in v^2 ~ (1 - mu), denser near mu = 1
    u = 0.5 * (xg + 1)
    muc = 1 - 2 * u ** 3
    wmu = wg * 0.5 * 6 * u ** 2
    vv = _KV * Ek[:, None] * np.sqrt(np.maximum(0.5 * (1 - muc[None, :]), 0.0))
    F2 = np.interp(vv, vc, Fc, right=0.0) ** 2 * (1 + muc[None, :] ** 2)
    fl = np.einsum("ln,kn,n->kl", _legendre(L, muc), F2, wmu)
    fl /= np.where(fl[:, :1] > 0, fl[:, :1], 1.0)
    w = weights(s_coh)
    for l in range(L + 1):
        scatter[l][np.arange(G), np.arange(G)] += np.bincount(grp, weights=w * fl[:, l], minlength=G)
    # pair production: two annihilation photons
    w = weights(s_pp)
    g511 = int(np.clip(G - np.searchsorted(bounds[::-1], MEC2, "right"), 0, G - 1))
    scatter[0][:, g511] += 2 * np.bincount(grp, weights=w, minlength=G)
    scatter /= den[None, :, None]
    out = Micro(t.name, "p", bounds, total, scatter, awr=t.awr, notes=notes)
    out.responses = {"1": total, "incoherent": wts.group(weights(s_inc)),
                     "coherent": wts.group(weights(s_coh)),
                     "photoelectric": wts.group(weights(s_pe)),
                     "pair": wts.group(weights(s_pp))}
    if jx[5] > 0:                       # average heating numbers, MeV per collision
        H = x[jx[5]:jx[5] + nes]
        out.responses["heating"] = wts.group(weights((s_inc + s_coh + s_pe + s_pp) * H))
    return out
