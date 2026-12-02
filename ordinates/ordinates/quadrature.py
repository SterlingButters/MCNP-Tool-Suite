"""Angular quadrature sets on the unit sphere and the real spherical harmonics.

Every set is a ``Quadrature``: unit directions ``dirs`` (n, 3) = (mu, eta, xi) along x, y,
z and weights ``w`` that sum to 4 pi, so the scalar flux is sum(w * psi).

    level_symmetric(N)           LQ_N, N = 2 .. 16 (even): N(N+2) directions
    product(n_polar, n_azi)      Gauss-Legendre in the polar cosine x equal-weight
                                 (Chebyshev) azimuths, per octant
    octant_range(n_polar, n_azi) Gauss-Legendre in the polar cosine over (0, 1) x
                                 Gauss-Legendre in the azimuth over (0, pi/2), per octant:
                                 the quadruple-range idea (each octant integrated on its own)
    triangular(N)                T_N: the octant's triangle cut into N^2 triangles projected
                                 onto the sphere, weights = their solid angles
    lebedev(order)               Lebedev's octahedrally symmetric sets (scipy)
    make("lqn8" | "gc4x4" | "qr4x4" | "t6" | "leb17")   by name

``harmonics(L, dirs)`` gives Y_lm for l <= L, m = -l .. l, real and normalised so that
sum_m Y_lm(a) Y_lm(b) = P_l(a . b)  (Y_00 = 1). With that, the angular source is
q(Omega) = sum_lm (2l+1)/(4 pi) Y_lm(Omega) Q_lm and the flux moments are
phi_lm = sum_n w_n Y_lm(Omega_n) psi_n.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

FOUR_PI = 4.0 * math.pi

# first cosine of the level-symmetric LQ_N sets (Lewis & Miller, Table 4-1)
_LQN_MU1 = {2: 0.5773502691896257, 4: 0.3500212, 6: 0.2666355, 8: 0.2182179, 10: 0.1893213,
            12: 0.1672126, 14: 0.1519859, 16: 0.1389568}


@dataclass
class Quadrature:
    """A quadrature set: directions and weights (summing to 4π)."""
    dirs: np.ndarray            # (n, 3) unit vectors
    w: np.ndarray               # (n,) weights, sum 4 pi
    name: str = ""

    def __post_init__(self):
        self.dirs = np.ascontiguousarray(self.dirs, float)
        self.w = np.ascontiguousarray(self.w, float)

    @property
    def n(self) -> int:
        return self.w.size

    def mirror(self) -> np.ndarray:
        """(n, 3) index of the direction with component d negated, -1 if the set has none
        (a set that is not symmetric cannot be used with reflecting boundaries)."""
        key = {tuple(np.round(d, 9) + 0.0): i for i, d in enumerate(self.dirs)}
        out = np.full((self.n, 3), -1, np.int64)
        for i, d in enumerate(self.dirs):
            for a in range(3):
                m = d.copy()
                m[a] = -m[a]
                out[i, a] = key.get(tuple(np.round(m, 9) + 0.0), -1)
        return out

    def moments(self, L: int):
        """(m2d, d2m): m2d[n, lm] = (2l+1)/(4 pi) Y_lm(Omega_n) turns source moments into
        the angular source; d2m[lm, n] = w_n Y_lm(Omega_n) turns angular fluxes into
        moments."""
        Y, ls = harmonics(L, self.dirs)
        m2d = Y * ((2 * ls + 1) / FOUR_PI)[None, :]
        # a set that does not integrate Y_lm (l >= 1) to exactly zero would let the
        # anisotropic part of a source make or lose particles: take that mean out
        mean = (self.w[:, None] * m2d).sum(0) / FOUR_PI
        mean[0] = 0.0
        m2d = m2d - mean[None, :]
        d2m = (Y * self.w[:, None]).T.copy()
        return np.ascontiguousarray(m2d), np.ascontiguousarray(d2m), ls

    def orthogonality(self, L: int) -> float:
        """Largest error in sum_n w_n Y_lm Y_l'm' (2l+1)/(4 pi) = delta for l, l' <= L:
        how well the set supports P_L scattering (small = fine)."""
        Y, ls = harmonics(L, self.dirs)
        G = (Y * self.w[:, None]).T @ Y / FOUR_PI * (2 * ls + 1)[None, :]
        return float(np.abs(G - np.eye(len(ls))).max())


def _octants(d: np.ndarray, w: np.ndarray):
    """Copy first-octant directions into all eight."""
    D, W = [], []
    for sx in (1, -1):
        for sy in (1, -1):
            for sz in (1, -1):
                D.append(d * np.array([sx, sy, sz], float))
                W.append(w)
    D, W = np.concatenate(D), np.concatenate(W)
    return D, W * (FOUR_PI / W.sum())


def level_symmetric(N: int) -> Quadrature:
    """LQ_N: the same N/2 cosines on each axis, mu_i^2 = mu_1^2 + (i-1) 2(1-3 mu_1^2)/(N-2);
    the point weights follow from the level weights, which integrate the even powers of
    the cosine exactly."""
    if N not in _LQN_MU1:
        raise ValueError(f"level symmetric sets: N in {sorted(_LQN_MU1)}")
    h = N // 2
    mu1 = _LQN_MU1[N]
    mu = np.sqrt(mu1 ** 2 + np.arange(h) * (2 * (1 - 3 * mu1 ** 2) / (N - 2) if N > 2 else 0))
    # level weights: sum_i W_i mu_i^(2k) = 1/(2k+1), k = 0 .. h-1
    V = np.vander(mu ** 2, h, increasing=True).T
    W = np.linalg.solve(V, 1.0 / (2 * np.arange(h) + 1))
    pts = [(i, j, h - 1 - i - j) for i in range(h) for j in range(h - i)]
    classes = sorted({tuple(sorted(p)) for p in pts})
    A = np.zeros((h, len(classes)))
    for p in pts:                                   # points on level i sum to W_i
        A[p[0], classes.index(tuple(sorted(p)))] += 1
    cw = np.linalg.lstsq(A, W, rcond=None)[0]
    d = np.array([[mu[i], mu[j], mu[k]] for i, j, k in pts])
    w = np.array([cw[classes.index(tuple(sorted(p)))] for p in pts])
    D, Wt = _octants(d, w)
    return Quadrature(D, Wt, f"level symmetric S{N}")


def product(n_polar: int, n_azi: int) -> Quadrature:
    """Gauss-Legendre x Chebyshev product: n_polar polar cosines per hemisphere and n_azi
    equally spaced azimuths per octant."""
    x, wx = np.polynomial.legendre.leggauss(2 * n_polar)
    x, wx = x[n_polar:], wx[n_polar:]                  # the upper hemisphere
    ph = (np.arange(n_azi) + 0.5) * (math.pi / 2) / n_azi
    s = np.sqrt(1 - x ** 2)
    d = np.array([[s[i] * math.cos(p), s[i] * math.sin(p), x[i]] for i in range(n_polar)
                  for p in ph])
    w = np.repeat(wx, n_azi) / n_azi
    D, W = _octants(d, w)
    return Quadrature(D, W, f"Gauss-Chebyshev product {n_polar}x{n_azi}")


def octant_range(n_polar: int, n_azi: int) -> Quadrature:
    """Each octant integrated on its own: Gauss-Legendre in the polar angle over
    (0, pi/2) (weight sin theta) and in the azimuth over (0, pi/2). Everything that is
    smooth within an octant -- including the half-range currents |mu|, |eta|, |xi| that
    Gauss points in the polar cosine get wrong -- converges spectrally: Abu-Shumays'
    quadruple-range idea. Fluxes that jump across the coordinate planes (near sources and
    material corners) are the usual case in shielding."""
    t, wt = np.polynomial.legendre.leggauss(n_polar)
    t, wt = 0.25 * math.pi * (t + 1), 0.25 * math.pi * wt
    p, wp = np.polynomial.legendre.leggauss(n_azi)
    p, wp = 0.25 * math.pi * (p + 1), 0.25 * math.pi * wp
    d = np.array([[math.sin(th) * math.cos(a), math.sin(th) * math.sin(a), math.cos(th)]
                  for th in t for a in p])
    w = np.outer(wt * np.sin(t), wp).ravel()
    D, W = _octants(d, w)
    return Quadrature(D, W, f"octant-range product {n_polar}x{n_azi}")


def _solid_angle(a, b, c):
    """Solid angle of the spherical triangle with unit corners a, b, c (Van Oosterom &
    Strackee)."""
    num = abs(np.dot(a, np.cross(b, c)))
    den = 1 + np.dot(a, b) + np.dot(b, c) + np.dot(c, a)
    return 2 * math.atan2(num, den)


def triangular(N: int) -> Quadrature:
    """T_N (Thurgood et al.): the plane triangle x + y + z = 1 of the octant cut into N^2
    equal triangles, each projected onto the sphere; the direction is the projected
    centroid and the weight the solid angle. All weights are positive for any N (they
    vary by about 3x, smallest next to the axes), and N^2 directions per octant can be
    as many as wanted, which is what ray effects need."""
    e = np.eye(3)

    def corner(i, j):                                   # barycentric grid point
        return (i * e[0] + j * e[1] + (N - i - j) * e[2]) / N

    d, w = [], []
    for i in range(N):
        for j in range(N - i):
            tris = [(corner(i, j), corner(i + 1, j), corner(i, j + 1))]
            if i + j < N - 1:
                tris.append((corner(i + 1, j), corner(i + 1, j + 1), corner(i, j + 1)))
            for a, b, c in tris:
                u = [v / np.linalg.norm(v) for v in (a, b, c)]
                cen = u[0] + u[1] + u[2]
                d.append(cen / np.linalg.norm(cen))
                w.append(_solid_angle(*u))
    D, W = _octants(np.array(d), np.array(w))
    return Quadrature(D, W, f"triangular T{N}")


def lebedev(order: int) -> Quadrature:
    """Lebedev's set of the given algebraic order (3, 5, ..., 131): exact for spherical
    harmonics up to that degree with the fewest points. Some directions lie in the
    coordinate planes."""
    from scipy.integrate import lebedev_rule
    x, w = lebedev_rule(order)
    return Quadrature(x.T.copy(), w * (FOUR_PI / w.sum()), f"Lebedev order {order}")


def make(name: str) -> Quadrature:
    """A set by name: lqn8 / s8, gc4x4, qr4x4, t6, leb17."""
    import re
    s = name.lower().replace(" ", "")
    m = re.fullmatch(r"(lqn|s|ls)(\d+)", s)
    if m:
        return level_symmetric(int(m.group(2)))
    m = re.fullmatch(r"(gc|glc|product|qr|octant)(\d+)x(\d+)", s)
    if m:
        f = octant_range if m.group(1) in ("qr", "octant") else product
        return f(int(m.group(2)), int(m.group(3)))
    m = re.fullmatch(r"(t|tn|tri)(\d+)", s)
    if m:
        return triangular(int(m.group(2)))
    m = re.fullmatch(r"(leb|lebedev)(\d+)", s)
    if m:
        return lebedev(int(m.group(2)))
    raise ValueError(f"unknown quadrature {name!r}: lqn8, gc4x4, qr4x4, t6, leb17 ...")


def harmonics(L: int, dirs: np.ndarray):
    """Y[n, lm] for l = 0 .. L, m = -l .. l (cos for m > 0, sin for m < 0), and l of each
    column. Polar axis z."""
    dirs = np.atleast_2d(np.asarray(dirs, float))
    x = np.clip(dirs[:, 2], -1, 1)
    phi = np.arctan2(dirs[:, 1], dirs[:, 0])
    s = np.sqrt(np.maximum(0.0, 1 - x * x))
    n = x.size
    P = np.zeros((L + 1, L + 1, n))                    # P[l, m], no Condon-Shortley phase
    P[0, 0] = 1.0
    for m in range(1, L + 1):
        P[m, m] = P[m - 1, m - 1] * (2 * m - 1) * s
    for m in range(0, L):
        P[m + 1, m] = x * (2 * m + 1) * P[m, m]
    for m in range(0, L + 1):
        for l in range(m + 2, L + 1):
            P[l, m] = ((2 * l - 1) * x * P[l - 1, m] - (l + m - 1) * P[l - 2, m]) / (l - m)
    cols, ls = [], []
    for l in range(L + 1):
        for m in range(-l, l + 1):
            a = abs(m)
            if m == 0:
                y = P[l, 0]
            else:
                norm = math.sqrt(2 * math.factorial(l - a) / math.factorial(l + a))
                y = norm * P[l, a] * (np.cos(a * phi) if m > 0 else np.sin(a * phi))
            cols.append(y)
            ls.append(l)
    return np.stack(cols, 1), np.array(ls)
