"""Joint distributions given as an array (a .npz file holding it and its axes' values):
several variables sampled together by the Rosenblatt transformation.

The file (``numpy.savez``, no pickle) holds ``values`` (the array, d dimensions) and
``axis0`` … ``axis{d-1}``: each axis' values — n + 1 edges for a histogram axis of n
entries, n points or values for a pdf or discrete one::

    np.savez("spectrum.npz", values=A, axis0=E_edges, axis1=mu_points)

An array A (any number of dimensions, non-negative) is a joint distribution over its axes,
one variable per axis. Each axis is one of

* **discrete**: its n entries are probabilities at n values (point masses);
* **histogram**: its n entries are bins between n + 1 edges, the variable uniform inside a
  bin. The array holds either each bin's *content* (a count or a probability, what
  ``numpy.histogramdd`` returns) or a *density* (content / bin width) — said once for the
  array, since it is the same for every histogram axis;
* **pdf**: its n entries are a density at n points (n ≥ 2), linear in between (multilinear
  across several pdf axes).

So the joint density is f(x) = A interpolated as each axis says (over discrete axes it is a
mass). An axis with no variable is integrated out: summed (discrete, histogram content),
summed × bin widths (histogram density) or by the trapezoid rule (pdf, exact for the linear
interpolant).

**Sampling.** The first variable from its marginal, the second from its distribution given
the first, … (the Rosenblatt transformation), each by the exact inverse of its CDF with one
uniform number. With w_j each axis' integration weights, the marginal of the first k axes is
M_k = A contracted with w_j over the axes after k. f is linear in each pdf axis and constant
inside each histogram bin, so M_k is too, and the distribution of axis k given the earlier
ones is M_k's slice at their values (interpolated between the two neighbouring pdf points):
every step is the exact conditional of the density above, with no binning of its own.
Inverting: a discrete axis picks its value; a histogram axis its bin, then the position in
it (the rest of the same uniform number: uniform in the bin); a pdf axis solves the
quadratic CDF of its linear piece.

    Axis(name, kind, coords)          coords: n values | n + 1 edges | n points
    Joint(values, axes, density)      checked; .names, .sample(U), .notes()
    load(path) -> (values, [coords])  the .npz (allow_pickle off)
    fits(kind, n, coords)             why an axis' values don't suit its kind, or None
    describe(coords)                  "41 values, 0.01 … 14"
"""
from __future__ import annotations

import itertools
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, List, Optional

import numpy as np

KINDS = ("histogram", "pdf", "discrete")
WHAT = {"histogram": "bins", "pdf": "points", "discrete": "values"}
CHUNK = 4_000_000                       # floats per gathered (particles × axis) block


@dataclass
class Axis:
    name: Optional[str]                 # the variable; None: integrated out
    kind: str                           # "histogram" | "pdf" | "discrete"
    coords: np.ndarray                  # n values | n + 1 edges | n points

    def weights(self, density: bool) -> np.ndarray:
        """How the axis is integrated out: the mass of each entry per unit of the array."""
        c = np.asarray(self.coords, float)
        if self.kind == "discrete":
            return np.ones(len(c))
        if self.kind == "histogram":
            return np.diff(c) if density else np.ones(len(c) - 1)
        h = np.diff(c)                                  # pdf: the trapezoid rule
        w = np.zeros(len(c))
        w[:-1] += 0.5 * h
        w[1:] += 0.5 * h
        return w


def needed(kind: str, n: int) -> int:
    """How many coordinates an axis of n entries takes."""
    return n + 1 if kind == "histogram" else n


def fits(kind: str, n: int, c) -> Optional[str]:
    """Why values c don't suit an axis of n entries of this kind (None: they do)."""
    if kind not in KINDS:
        return f"a histogram, a pdf or discrete values, not '{kind}'"
    c = np.asarray(c, float)
    k = needed(kind, n)
    if len(c) != k:
        want = {"histogram": f"{n + 1} edges", "pdf": f"{n} points",
                "discrete": f"{n} values"}[kind]
        other = (" (n + 1 values: Histogram)" if len(c) == n + 1 else
                 " (n values: PDF or Discrete)" if len(c) == n else "")
        return f"a {kind} axis of {n} entries takes {want}; the file has {len(c)}{other}"
    if not np.isfinite(c).all():
        return "its values must be finite"
    if kind != "discrete" and not (np.diff(c) > 0).all():
        return f"its {'edges' if kind == 'histogram' else 'points'} must increase"
    return None


def default_kind(n: int, c) -> str:
    """What an axis is taken for until said otherwise: n + 1 values are edges."""
    return "histogram" if len(c) == n + 1 else "pdf"


def describe(c) -> str:
    c = np.asarray(c, float)
    return f"{len(c)} value{'s' if len(c) != 1 else ''}" + (
        f", {c[0]:.4g} … {c[-1]:.4g}" if len(c) else "")


@lru_cache(maxsize=8)
def _load(path: str, stamp: tuple):
    z = np.load(path, allow_pickle=False)
    if not hasattr(z, "files"):
        raise ValueError("one array: a table is an .npz (numpy.savez) holding values, "
                         "axis0, axis1 …")
    with z:
        if "values" not in z.files:
            raise ValueError("no array named values (numpy.savez(..., values=A, "
                             "axis0=..., ...))")
        a = z["values"]
        if a.dtype.kind not in "biuf":
            raise ValueError(f"values holds {a.dtype}, not numbers")
        if a.ndim == 0:
            raise ValueError("values has no axes")
        missing = [f"axis{i}" for i in range(a.ndim) if f"axis{i}" not in z.files]
        if missing:
            raise ValueError(f"values has {a.ndim} axes; no {', '.join(missing)} in the file")
        axes = []
        for i in range(a.ndim):
            c = z[f"axis{i}"]
            if c.ndim != 1 or c.dtype.kind not in "biuf":
                raise ValueError(f"axis{i} must be a 1-D array of numbers")
            c = np.asarray(c, float)
            c.setflags(write=False)
            axes.append(c)
    a = np.asarray(a, float)
    a.setflags(write=False)
    return a, axes


def load(path: str):
    """(values, [each axis' values]) from an .npz (read once per change of the file; read
    only)."""
    p = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(p):
        raise ValueError(f"no file {path}")
    st = os.stat(p)
    try:
        return _load(p, (st.st_mtime_ns, st.st_size))
    except (OSError, ValueError, KeyError) as e:
        raise ValueError(f"{os.path.basename(p)}: {e}") from None


class Joint:
    """A joint distribution: the array, its axes, and whether histogram entries are
    densities (else contents). Checked on creation."""

    def __init__(self, values, axes: List[Axis], density: bool = False):
        A = np.asarray(values, float)
        if A.ndim == 0:
            raise ValueError("the array has no axes")
        if len(axes) != A.ndim:
            raise ValueError(f"the array has {A.ndim} axes, not {len(axes)}")
        if not np.isfinite(A).all():
            raise ValueError("the array holds values that are not finite")
        if (A < 0).any():
            raise ValueError("the array holds negative values")
        for k, (ax, n) in enumerate(zip(axes, A.shape)):
            if ax.kind not in KINDS:
                raise ValueError(f"axis {k}: a histogram, a pdf or discrete values")
            if ax.kind == "pdf" and n < 2:
                raise ValueError(f"axis {k}: a pdf takes at least 2 points")
            c = np.asarray(ax.coords, float)
            if len(c) != needed(ax.kind, n):
                raise ValueError(f"axis {k}: {needed(ax.kind, n)} coordinates for {n} "
                                 f"entries, not {len(c)}")
            if ax.kind != "discrete" and not (np.diff(c) > 0).all():
                raise ValueError(f"axis {k}: the coordinates must increase")
        names = [a.name for a in axes if a.name]
        if not names:
            raise ValueError("give at least one axis a variable")
        dup = sorted({x for x in names if names.count(x) > 1})
        if dup:
            raise ValueError(f"{dup[0]} is on two axes")
        self.values, self.axes, self.density = A, list(axes), bool(density)
        # integrate out the axes with no variable (last first: the others keep their place)
        for k in reversed(range(A.ndim)):
            if not axes[k].name:
                A = np.tensordot(A, axes[k].weights(density), axes=([k], [0]))
        self.kept = [a for a in axes if a.name]
        self.w = [a.weights(density) for a in self.kept]
        # M[k]: the marginal of the first k + 1 kept axes (the later ones integrated out)
        M = [None] * len(self.kept)
        M[-1] = np.asarray(A, float)
        for k in range(len(self.kept) - 2, -1, -1):
            M[k] = np.tensordot(M[k + 1], self.w[k + 1], axes=([k + 1], [0]))
        self.M = M
        self.total = float(M[0] @ self.w[0])
        if not self.total > 0:
            raise ValueError("the array's total (over the axes with a variable) is 0")

    @property
    def names(self) -> List[str]:
        """The variables, in axis order (the order they are sampled in)."""
        return [a.name for a in self.kept]

    def notes(self, label=str) -> List[str]:
        """What the table is and how it is sampled (``label``: how a name is shown)."""
        parts = []
        for k, a in enumerate(self.axes):
            c = np.asarray(a.coords, float)
            n = self.values.shape[k]
            what = {"histogram": f"histogram, {n} bins {c[0]:.4g} … {c[-1]:.4g}",
                    "pdf": f"pdf at {n} points {c[0]:.4g} … {c[-1]:.4g}",
                    "discrete": f"{n} discrete values"}[a.kind]
            parts.append(f"{label(a.name) if a.name else 'integrated out'}: {what}")
        shape = " × ".join(str(s) for s in self.values.shape)
        return [f"joint table {shape} ({'densities' if self.density else 'contents'} in "
                f"its histogram bins): " + "; ".join(parts),
                "sampled in axis order by the Rosenblatt transformation: "
                + " → ".join(label(n) for n in self.names)]

    # ---------------------------------------------------------------------- sampling
    def sample(self, U) -> Dict[str, np.ndarray]:
        """The variables for each row of U (n × one column per variable, in axis order):
        exact inverse transforms of the marginal, then of each conditional."""
        U = np.asarray(U, float)
        d = len(self.kept)
        if U.ndim != 2 or U.shape[1] != d:
            raise ValueError(f"{d} uniform numbers per particle, one per variable")
        n = U.shape[0]
        out = {a.name: np.empty(n) for a in self.kept}
        self.fallbacks = 0
        widest = max(m.shape[-1] for m in self.M)
        step = max(1, CHUNK // (widest * 2 ** sum(a.kind == "pdf" for a in self.kept)))
        for c0 in range(0, n, step):
            c1 = min(n, c0 + step)
            for name, x in self._chunk(U[c0:c1]).items():
                out[name][c0:c1] = x
        return out

    def _chunk(self, U):
        c = U.shape[0]
        rows = np.arange(c)
        state = []                       # per sampled axis: [(index array, weight array)]
        out = {}
        for k, ax in enumerate(self.kept):
            P = np.zeros((c, self.M[k].shape[-1]))
            for corner in itertools.product(*state):
                idx = tuple(i for i, _w in corner)
                wt = np.prod([w for _i, w in corner], axis=0) if corner else 1.0
                P += np.asarray(wt)[..., None] * self.M[k][idx] if corner else self.M[k]
            P = self._guard(P, k, state)
            x, st = _invert(ax, P, self.w[k], U[:, k], rows)
            out[ax.name] = x
            state.append(st)
        return out

    def _guard(self, P, k, state):
        """Rows whose conditional has no mass (the earlier values fell exactly where the
        density is 0: a quasi-random 0, say): the marginal of axis k instead (counted)."""
        bad = ~(P @ self.w[k] > 0)
        if bad.any():
            self.fallbacks = getattr(self, "fallbacks", 0) + int(bad.sum())
            marg = self.M[k]
            for j in range(k):
                marg = np.tensordot(self.w[j], marg, axes=([0], [0]))
            P[bad] = marg
        return P


def _invert(ax: Axis, P, w, u, rows):
    """Axis values from per-row profiles P (rows × entries): (values, the state the later
    axes are conditioned on: [(index, weight)] — two neighbours for a pdf axis)."""
    c = np.asarray(ax.coords, float)
    K = P.shape[1]
    last = K - 1 - np.argmax(P[:, ::-1] > 0, axis=1)  # the last entry with mass
    if ax.kind in ("discrete", "histogram"):
        mass = P * w[None, :]
        C = np.cumsum(mass, axis=1)
        t = u * C[:, -1]
        j = np.minimum((C <= t[:, None]).sum(1), last)
        if ax.kind == "discrete":
            return c[j], [(j, np.ones(len(j)))]
        before = np.where(j > 0, C[rows, np.maximum(j - 1, 0)], 0.0)
        s = np.clip((t - before) / np.where(mass[rows, j] > 0, mass[rows, j], 1.0), 0, 1)
        return c[j] + s * (c[j + 1] - c[j]), [(j, np.ones(len(j)))]
    # pdf: piecewise-linear density on the points; the CDF is quadratic on each piece
    h = np.diff(c)
    m = 0.5 * (P[:, :-1] + P[:, 1:]) * h[None, :]
    C = np.cumsum(m, axis=1)
    t = u * C[:, -1]
    i = np.minimum((C <= t[:, None]).sum(1), np.minimum(last, K - 2))  # the last piece with mass
    before = np.where(i > 0, C[rows, np.maximum(i - 1, 0)], 0.0)
    rem = np.clip(t - before, 0.0, None)
    f0, f1, hh = P[rows, i], P[rows, i + 1], h[i]
    a = 0.5 * (f1 - f0) * hh
    b = f0 * hh
    den = b + np.sqrt(np.maximum(b * b + 4 * a * rem, 0.0))
    s = np.clip(np.where(den > 0, 2 * rem / np.where(den > 0, den, 1.0), 0.0), 0.0, 1.0)
    return c[i] + s * hh, [(i, 1.0 - s), (i + 1, s)]
