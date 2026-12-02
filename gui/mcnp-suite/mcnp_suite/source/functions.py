"""MCNP's built-in source functions (manual Table 5.15): what each is, the variables it
serves, its parameters and their defaults, its density as an equation (``FUNCTIONS``), and
each one as numbers (``BuiltIn``: density, cumulative distribution and inverse) for the
sampler. ``Tabulated`` is a piecewise-linear density sampled exactly.
"""
from __future__ import annotations

import math
from typing import List, Tuple

import numpy as np


class SourceError(ValueError):
    """The source can't be sampled (an error MCNP would stop on, or the suite can't)."""


# f: (name, the SDEF variables it serves, [(parameter, default)], density, its variable)
FUNCTIONS = {
    -2: ("Maxwell fission spectrum", "ERG", [("a", 1.2895)], r"\sqrt{E}e^{-E/a}", "E"),
    -3: ("Watt fission spectrum", "ERG", [("a", 0.965), ("b", 2.29)],
         r"e^{-E/a}\sinh\left(\sqrt{bE}\right)", "E"),
    -4: ("Gaussian fusion spectrum", "ERG", [("a", 0.05), ("b", 14.1)],
         r"e^{-\left(\frac{E-b}{a}\right)^2}", "E"),
    -5: ("Evaporation spectrum", "ERG", [("a", 1.2895)], r"Ee^{-E/a}", "E"),
    -6: ("Muir velocity Gaussian fusion spectrum", "ERG", [("a", 0.1), ("b", 14.1)],
         r"e^{-\left(\frac{\sqrt{E}-\sqrt{b}}{a}\right)^2}", "E"),
    -7: ("Exponential decay", "TME", [("a", 1.0)], r"\left(\frac{1}{2}\right)^{t/a}", "t"),
    -21: ("Power law", "DIR RAD EXT", [("a", 1.0)], r"\left|x\right|^a", "x"),
    -31: ("Exponential", "DIR EXT", [("a", 0.0)], r"e^{a\mu}", "mu"),
    -41: ("Gaussian (time or position)", "TME X Y Z", [("a", 1.0), ("b", 0.0)],
          r"e^{-\left(1.6651092\frac{x-b}{a}\right)^2}", "x"),
}


_SQ2 = math.sqrt(2.0)
_FWHM = 2.0 * math.sqrt(math.log(2.0))            # 1.6651092: exp(-(FWHM/2 / a)^2) = 1/2


def _fusion(a: float, b: float) -> Tuple[float, float]:
    """(width a, mean energy b) of the Gaussian fusion spectrum (-4): a < 0 is a temperature
    (MeV), b = -1 / -2 the D-T / D-D neutron energy. Widths from a temperature follow
    Brysk (Plasma Phys. 15, 611, 1973): FWHM = 177 √T (D-T), 82.5 √T (D-D), keV."""
    kind = "dt" if b in (-1.0, 0.0) or b > -1.5 else "dd"
    if b < 0:
        b = 14.05 if kind == "dt" else 2.45
    if a < 0:
        t_kev = -a * 1000.0
        fwhm = (177.0 if kind == "dt" else 82.5) * math.sqrt(t_kev) / 1000.0
        a = fwhm / _FWHM
    return a, b


class Tabulated:
    """A piecewise-linear density on sorted x (y >= 0), sampled exactly."""

    def __init__(self, x, y):
        self.x = np.asarray(x, float)
        self.y = np.maximum(np.asarray(y, float), 0.0)
        h = np.diff(self.x)
        self.area = 0.5 * h * (self.y[:-1] + self.y[1:])
        self.cum = np.concatenate([[0.0], np.cumsum(self.area)])

    @property
    def total(self) -> float:
        return float(self.cum[-1])

    def cdf(self, x):
        x = np.clip(np.asarray(x, float), self.x[0], self.x[-1])
        i = np.clip(np.searchsorted(self.x, x, side="right") - 1, 0, len(self.x) - 2)
        x0, h = self.x[i], self.x[i + 1] - self.x[i]
        t = np.where(h > 0, (x - x0) / np.where(h > 0, h, 1.0), 0.0)
        y0, y1 = self.y[i], self.y[i + 1]
        return self.cum[i] + h * (y0 * t + 0.5 * (y1 - y0) * t * t)

    def pdf(self, x):
        return np.interp(x, self.x, self.y, left=0.0, right=0.0)

    def inv(self, c):
        c = np.clip(np.asarray(c, float), 0.0, self.total)
        i = np.clip(np.searchsorted(self.cum, c, side="right") - 1, 0, len(self.x) - 2)
        r = c - self.cum[i]
        x0, h = self.x[i], self.x[i + 1] - self.x[i]
        y0, y1 = self.y[i], self.y[i + 1]
        dy = y1 - y0
        with np.errstate(divide="ignore", invalid="ignore"):
            lin = np.where(y0 > 0, r / np.where(y0 > 0, y0 * h, 1.0), 0.0)
            disc = np.maximum(y0 * y0 + 2.0 * dy * r / np.where(h > 0, h, 1.0), 0.0)
            quad = (np.sqrt(disc) - y0) / np.where(dy != 0, dy, 1.0)
            t = np.where(np.abs(dy) > 1e-12 * np.maximum(np.abs(y0), np.abs(y1)) + 1e-300,
                         quad, lin)
        t = np.clip(np.nan_to_num(t, nan=0.5), 0.0, 1.0)
        return x0 + t * h


class BuiltIn:
    """Built-in function ``f`` with its parameters, as a density with its cumulative
    distribution and inverse, for sampling on a range (``sample``)."""

    TABULATED = (-2, -3, -4, -5, -6)

    def __init__(self, f: int, params: List[float], var: str):
        self.f, self.var = f, var
        self.p = list(params)
        a = self.p[0]
        b = self.p[1] if len(self.p) > 1 else 0.0
        self.tab = None
        if f == -4:
            self.a, self.b = _fusion(a, b)
        elif f == -6:
            aa, bb = (a, b)
            bb = _fusion(-1.0 if aa >= 0 else aa, bb)[1] if bb < 0 else bb
            if aa < 0:
                a4 = _fusion(aa, -1.0 if bb > 5 else -2.0)[0]
                aa = math.sqrt(bb + a4) - math.sqrt(bb)
            self.a, self.b = aa, bb
        else:
            self.a, self.b = a, b
        if f in (-2, -3, -5, -7) and not self.a > 0:
            raise SourceError(f"built-in function {f}: a must be positive")
        if f == -41 and not self.a > 0:
            raise SourceError("built-in function -41: the width a must be positive")
        if f == -21 and self.a <= -1:
            raise SourceError("built-in function -21: a must be greater than -1")
        lo, hi = self.full_range()
        if f in self.TABULATED:
            self.tab = self._tabulate(lo, hi)

    # -- ranges ---------------------------------------------------------------------
    def full_range(self) -> Tuple[float, float]:
        f, a, b = self.f, self.a, self.b
        if f in (-2, -5):
            return 0.0, 90.0 * a
        if f == -3:
            return 0.0, 90.0 * a + 4.0 * a * a * b + 1.0
        if f == -4:
            return max(0.0, b - 10.0 * a), b + 10.0 * a
        if f == -6:
            v = math.sqrt(b)
            return max(0.0, v - 10.0 * a) ** 2, (v + 10.0 * a) ** 2
        if f == -7:
            return 0.0, 150.0 * a
        if f == -41:
            return b - 8.0 * a, b + 8.0 * a
        if f == -21:
            return (0.0, 1.0)
        return (-1.0, 1.0)                                     # -31

    def pdf(self, x):
        f, a, b = self.f, self.a, self.b
        x = np.asarray(x, float)
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            if f == -2:
                return np.where(x > 0, np.sqrt(np.maximum(x, 0)) * np.exp(-x / a), 0.0)
            if f == -3:
                return np.where(x > 0, np.exp(-x / a) * np.sinh(np.sqrt(np.maximum(b * x, 0))),
                                0.0)
            if f == -4:
                return np.exp(-((x - b) / a) ** 2)
            if f == -5:
                return np.where(x > 0, x * np.exp(-x / a), 0.0)
            if f == -6:
                return np.where(x >= 0, np.exp(-((np.sqrt(np.maximum(x, 0)) - math.sqrt(b))
                                                 / a) ** 2), 0.0)
            if f == -7:
                return np.where(x >= 0, np.exp(-math.log(2.0) * x / a), 0.0)
            if f == -21:
                return np.abs(x) ** a
            if f == -31:
                return np.exp(a * x - self._shift)
            if f == -41:
                return np.exp(-(_FWHM * (x - b) / a) ** 2)
        raise SourceError(f"unknown built-in function {f}")

    def _tabulate(self, lo, hi) -> Tabulated:
        x = np.linspace(lo, hi, 4001)
        y = self.pdf(x)
        c = np.concatenate([[0], np.cumsum(0.5 * np.diff(x) * (y[1:] + y[:-1]))])
        if c[-1] <= 0:
            raise SourceError(f"built-in function {self.f}: zero over its range")
        c /= c[-1]
        q = np.interp([1e-9, 1 - 1e-9], c, x)
        fine = np.linspace(max(lo, q[0] - 0.02 * (q[1] - q[0])),
                           min(hi, q[1] + 0.02 * (q[1] - q[0])), 40001)
        if self.f in (-2, -3, -5):                 # sqrt-like rise at 0
            fine = np.concatenate([fine, lo + (q[1] - lo) * np.linspace(0, 1, 2001) ** 3])
        xs = np.unique(np.concatenate([x, fine]))
        return Tabulated(xs, self.pdf(xs))

    # -- cumulative and inverse ---------------------------------------------------------
    _shift = 0.0

    def cdf(self, x):
        f, a, b = self.f, self.a, self.b
        x = np.asarray(x, float)
        if self.tab is not None:
            return self.tab.cdf(x)
        if f == -21:
            return np.sign(x) * np.abs(x) ** (a + 1.0) / (a + 1.0)
        if f == -31:
            if abs(a) < 1e-12:
                return x
            return np.exp(a * x - self._shift) / a
        if f == -7:
            lam = math.log(2.0) / a
            return -np.exp(-lam * np.maximum(x, 0.0)) / lam
        if f == -41:
            from scipy.special import ndtr
            s = a / (_FWHM * _SQ2)
            return ndtr((x - b) / s)
        raise SourceError(f"unknown built-in function {f}")

    def inv(self, c):
        f, a, b = self.f, self.a, self.b
        c = np.asarray(c, float)
        if self.tab is not None:
            return self.tab.inv(c)
        if f == -21:
            e = 1.0 / (a + 1.0)
            return np.sign(c) * np.abs(c * (a + 1.0)) ** e
        if f == -31:
            if abs(a) < 1e-12:
                return c
            return (np.log(np.maximum(c * a, 1e-300)) + self._shift) / a
        if f == -7:
            lam = math.log(2.0) / a
            return -np.log(np.maximum(-c * lam, 1e-300)) / lam
        if f == -41:
            from scipy.special import ndtri
            s = a / (_FWHM * _SQ2)
            return b + s * ndtri(np.clip(c, 1e-300, 1 - 1e-16))
        raise SourceError(f"unknown built-in function {f}")

    def set_range(self, lo, hi):
        if self.f == -31:                          # keep exp() in range on [lo, hi]
            self._shift = self.a * (hi if self.a > 0 else lo)

    def mass(self, lo, hi) -> float:
        return float(self.cdf(hi) - self.cdf(lo))

    def sample(self, lo, hi, u):
        """Values on [lo, hi] distributed as the function (u uniform on [0, 1))."""
        c0, c1 = self.cdf(lo), self.cdf(hi)
        return np.clip(self.inv(c0 + u * (c1 - c0)), lo, hi)
