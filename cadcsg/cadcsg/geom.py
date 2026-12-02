"""
Analytic surfaces shared by the CAD and CSG sides.

Each surface knows
* its canonical parameters (so equal surfaces from different faces match),
* a vectorised signed function whose sign is the MCNP sense of the card it is
  written as (negative = inside / below),
* the MCNP card it is written as (axis-aligned cards where possible; a
  rotation-only TR frame for tilted cylinders, cones and tori),
* an OpenCASCADE face covering a box, used as a splitting tool.

Units are whatever the caller uses (cadcsg works in cm).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

AXES = np.eye(3)


@dataclass(frozen=True)
class Tolerances:
    """Matching tolerances: two surfaces are the same if their parameters agree
    to ``dist`` (lengths) and ``angle`` (radians, directions)."""
    dist: float = 1e-6
    angle: float = 1e-7
    min_area: float = 1e-10           # faces smaller than this are ignored


def _unit(v) -> np.ndarray:
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    if n == 0:
        raise ValueError("zero vector")
    return v / n


def _canon_dir(a: np.ndarray, tol: float) -> np.ndarray:
    """Direction with its largest component positive (axes snap to +x/+y/+z)."""
    a = _unit(a)
    a = np.where(np.abs(a) < tol, 0.0, a)
    a = _unit(a)
    k = int(np.argmax(np.abs(a)))
    return a if a[k] > 0 else -a


def _axis_index(a: np.ndarray, tol: float) -> Optional[int]:
    for k in range(3):
        if abs(abs(a[k]) - 1.0) < tol:
            return k
    return None


def fmt(x: float, tol: float = 1e-9) -> str:
    """Shortest plain decimal that reproduces x to ``tol`` (relative to max(1, |x|));
    exponent form only for very small or very large magnitudes."""
    x = float(x)
    if abs(x) <= tol:                       # round-off (values are in cm)
        return "0"
    scale = max(1.0, abs(x))
    if 1e-5 <= abs(x) < 1e9:
        for p in range(0, 16):
            s = f"{x:.{p}f}"
            if abs(float(s) - x) <= tol * scale:
                if "." in s:
                    s = s.rstrip("0").rstrip(".")
                return "0" if s in ("-0", "") else s
    for p in range(1, 17):
        s = f"{x:.{p}e}"
        if abs(float(s) - x) <= tol * scale:
            m, e = s.split("e")
            m = m.rstrip("0").rstrip(".") if "." in m else m
            return f"{m}e{int(e)}"
    return repr(x)


def nice_outward(lo: float, hi: float, pad: float) -> Tuple[float, float]:
    """lo - pad, hi + pad rounded outward to a round step (for world boxes)."""
    step = 10.0 ** math.floor(math.log10(pad)) if pad > 0 else 1.0
    return math.floor((lo - pad) / step) * step, math.ceil((hi + pad) / step) * step


def frame_for(axis: np.ndarray) -> np.ndarray:
    """Rotation R whose rows are the auxiliary x', y', z' axes in main coordinates,
    with z' = axis (MCNP TR convention: auxiliary coordinates = R p)."""
    z = _unit(axis)
    # x' as close to the main x axis as possible (else y), so small tilts give a
    # rotation close to the identity
    ref = AXES[0] if abs(z[0]) < 0.9 else AXES[1]
    x = _unit(ref - (ref @ z) * z)
    y = np.cross(z, x)
    return np.array([x, y, z])


# --------------------------------------------------------------------------
# surfaces
# --------------------------------------------------------------------------
class Surface:
    """An analytic surface found on a CAD face (signed: negative inside)."""
    kind = "?"

    def signed(self, X, Y, Z) -> np.ndarray:                 # pragma: no cover
        raise NotImplementedError

    def key(self) -> tuple:                                  # pragma: no cover
        """Coarse hash key; equal surfaces always share it."""
        raise NotImplementedError

    def same(self, other: "Surface", tol: Tolerances) -> bool:   # pragma: no cover
        raise NotImplementedError

    def card(self, tol: Tolerances) -> Tuple[str, List[float], Optional[np.ndarray]]:
        """(mnemonic, parameters, rotation for a TR frame or None)."""
        raise NotImplementedError                            # pragma: no cover

    def describe(self) -> str:
        return self.kind


@dataclass(eq=False)
class Plane(Surface):
    """n . p = d, n canonical; positive side is n . p > d."""
    n: np.ndarray
    d: float
    kind = "plane"

    @classmethod
    def make(cls, normal, point, tol: Tolerances) -> "Plane":
        n0 = _unit(normal)
        n = _canon_dir(n0, tol.angle)
        return cls(n, float(n @ np.asarray(point, float)))

    def signed(self, X, Y, Z):
        n = self.n
        return n[0] * X + n[1] * Y + n[2] * Z - self.d

    def key(self):
        return ("plane",)

    def same(self, o, tol):
        return isinstance(o, Plane) and np.linalg.norm(self.n - o.n) < tol.angle * 10 \
            and abs(self.d - o.d) < tol.dist

    def card(self, tol):
        k = _axis_index(self.n, tol.angle)
        if k is not None:
            return "P" + "XYZ"[k], [self.d], None
        return "P", [*self.n, self.d], None

    def describe(self):
        k = _axis_index(self.n, 1e-9)
        return f"{'xyz'[k]} = {fmt(self.d)}" if k is not None else "plane"


@dataclass(eq=False)
class Cylinder(Surface):
    """Infinite circular cylinder: axis direction a (canonical), p0 = axis point
    closest to the origin, radius r.  Negative inside."""
    a: np.ndarray
    p0: np.ndarray
    r: float
    kind = "cylinder"

    @classmethod
    def make(cls, axis, point, r, tol):
        a = _canon_dir(axis, tol.angle)
        p = np.asarray(point, float)
        p0 = p - (p @ a) * a
        p0 = np.where(np.abs(p0) < tol.dist, 0.0, p0)
        return cls(a, p0, float(r))

    def signed(self, X, Y, Z):
        dx, dy, dz = X - self.p0[0], Y - self.p0[1], Z - self.p0[2]
        ax = dx * self.a[0] + dy * self.a[1] + dz * self.a[2]
        return dx * dx + dy * dy + dz * dz - ax * ax - self.r * self.r

    def key(self):
        return ("cyl", round(self.r, 4))

    def same(self, o, tol):
        return isinstance(o, Cylinder) and np.linalg.norm(self.a - o.a) < tol.angle * 10 \
            and np.linalg.norm(self.p0 - o.p0) < tol.dist and abs(self.r - o.r) < tol.dist

    def card(self, tol):
        k = _axis_index(self.a, tol.angle)
        if k is not None:
            u, v = [i for i in range(3) if i != k]
            if abs(self.p0[u]) < tol.dist and abs(self.p0[v]) < tol.dist:
                return "C" + "XYZ"[k], [self.r], None
            return "C/" + "XYZ"[k], [self.p0[u], self.p0[v], self.r], None
        R = frame_for(self.a)
        q = R @ self.p0
        return "C/Z", [q[0], q[1], self.r], R

    def describe(self):
        return f"cylinder r = {fmt(self.r)}"


@dataclass(eq=False)
class Cone(Surface):
    """Circular cone: apex v, canonical axis a, t = tan(half angle).
    sheet = +1 / -1: only the nappe toward +a / -a, negative inside it, as MCNP's
    one-sheet cone (K card with the +-1 entry, MCNP 6.3.2 manual §5.3.1).
    sheet = 0: both nappes (negative inside either).  MCNP only allows a
    one-sheet cone to be rotated by multiples of 90 degrees (§5.5.3), so a
    tilted cone is written with both nappes plus a plane through the apex."""
    v: np.ndarray
    a: np.ndarray
    t: float
    sheet: int
    kind = "cone"

    @classmethod
    def make(cls, apex, axis_toward_face, t, tol, both: bool = False):
        a0 = _unit(axis_toward_face)
        a = _canon_dir(a0, tol.angle)
        sheet = 0 if both else (1 if a0 @ a > 0 else -1)
        v = np.where(np.abs(np.asarray(apex, float)) < tol.dist, 0.0, np.asarray(apex, float))
        return cls(v, a, float(t), sheet)

    def signed(self, X, Y, Z):
        dx, dy, dz = X - self.v[0], Y - self.v[1], Z - self.v[2]
        ax = dx * self.a[0] + dy * self.a[1] + dz * self.a[2]
        rad = np.sqrt(np.maximum(dx * dx + dy * dy + dz * dz - ax * ax, 0.0))
        if self.sheet == 0:
            return rad - self.t * np.abs(ax)
        return rad - self.t * self.sheet * ax

    def key(self):
        return ("cone", round(self.t, 4))

    def same(self, o, tol):
        return isinstance(o, Cone) and self.sheet == o.sheet \
            and np.linalg.norm(self.a - o.a) < tol.angle * 10 \
            and np.linalg.norm(self.v - o.v) < tol.dist and abs(self.t - o.t) < tol.angle * 10

    def card(self, tol):
        k = _axis_index(self.a, tol.angle)
        t2 = self.t * self.t
        sh = [self.sheet] if self.sheet else []
        if k is not None:
            u, w = [i for i in range(3) if i != k]
            if abs(self.v[u]) < tol.dist and abs(self.v[w]) < tol.dist:
                return "K" + "XYZ"[k], [self.v[k], t2, *sh], None
            return "K/" + "XYZ"[k], [*self.v, t2, *sh], None
        if self.sheet:
            raise ValueError("a tilted one-sheet cone cannot be written (MCNP only rotates "
                             "one-sheet cones by multiples of 90 degrees)")
        R = frame_for(self.a)
        q = R @ self.v
        return "K/Z", [*q, t2], R

    def apex_plane(self, tol) -> "Plane":
        return Plane.make(self.a, self.v, tol)

    def describe(self):
        return f"cone tan = {fmt(self.t)}" + ("" if self.sheet else " (both nappes)")


@dataclass(eq=False)
class Sphere(Surface):
    """A sphere (centre, radius)."""
    c: np.ndarray
    r: float
    kind = "sphere"

    @classmethod
    def make(cls, centre, r, tol):
        c = np.where(np.abs(np.asarray(centre, float)) < tol.dist, 0.0, np.asarray(centre, float))
        return cls(c, float(r))

    def signed(self, X, Y, Z):
        return (X - self.c[0]) ** 2 + (Y - self.c[1]) ** 2 + (Z - self.c[2]) ** 2 - self.r ** 2

    def key(self):
        return ("sph", round(self.r, 4))

    def same(self, o, tol):
        return isinstance(o, Sphere) and np.linalg.norm(self.c - o.c) < tol.dist \
            and abs(self.r - o.r) < tol.dist

    def card(self, tol):
        nz = [i for i in range(3) if abs(self.c[i]) >= tol.dist]
        if not nz:
            return "SO", [self.r], None
        if len(nz) == 1:
            return "S" + "XYZ"[nz[0]], [self.c[nz[0]], self.r], None
        return "S", [*self.c, self.r], None

    def describe(self):
        return f"sphere r = {fmt(self.r)}"


@dataclass(eq=False)
class Torus(Surface):
    """Circular torus: centre c, canonical axis a, major R, minor r.  Negative inside the tube."""
    c: np.ndarray
    a: np.ndarray
    R: float
    r: float
    kind = "torus"

    @classmethod
    def make(cls, centre, axis, R, r, tol):
        c = np.where(np.abs(np.asarray(centre, float)) < tol.dist, 0.0, np.asarray(centre, float))
        return cls(c, _canon_dir(axis, tol.angle), float(R), float(r))

    def signed(self, X, Y, Z):
        dx, dy, dz = X - self.c[0], Y - self.c[1], Z - self.c[2]
        ax = dx * self.a[0] + dy * self.a[1] + dz * self.a[2]
        rho = np.sqrt(np.maximum(dx * dx + dy * dy + dz * dz - ax * ax, 0.0))
        return (ax / self.r) ** 2 + ((rho - self.R) / self.r) ** 2 - 1.0

    def key(self):
        return ("tor", round(self.R, 4), round(self.r, 4))

    def same(self, o, tol):
        return isinstance(o, Torus) and np.linalg.norm(self.a - o.a) < tol.angle * 10 \
            and np.linalg.norm(self.c - o.c) < tol.dist and abs(self.R - o.R) < tol.dist \
            and abs(self.r - o.r) < tol.dist

    def card(self, tol):
        k = _axis_index(self.a, tol.angle)
        if k is not None:
            return "T" + "XYZ"[k], [*self.c, self.R, self.r, self.r], None
        Rm = frame_for(self.a)
        return "TZ", [*(Rm @ self.c), self.R, self.r, self.r], Rm

    def describe(self):
        return f"torus R = {fmt(self.R)}, r = {fmt(self.r)}"


# --------------------------------------------------------------------------
# a registry of unique surfaces
# --------------------------------------------------------------------------
class SurfaceSet:
    """Unique surfaces, matched within tolerance.  Index order = first use."""

    def __init__(self, tol: Tolerances):
        self.tol = tol
        self.items: List[Surface] = []
        self._by_key: Dict[tuple, List[int]] = {}

    def add(self, s: Surface) -> int:
        bucket = self._by_key.setdefault(s.key(), [])
        for i in bucket:
            if self.items[i].same(s, self.tol):
                return i
        self.items.append(s)
        bucket.append(len(self.items) - 1)
        return len(self.items) - 1

    def __getitem__(self, i: int) -> Surface:
        return self.items[i]

    def __len__(self) -> int:
        return len(self.items)


def signs_at(surfaces: Sequence[Surface], P: np.ndarray) -> np.ndarray:
    """Sign matrix (points x surfaces) in {-1, +1}; P is (m, 3)."""
    out = np.empty((P.shape[0], len(surfaces)), np.int8)
    for j, s in enumerate(surfaces):
        v = s.signed(P[:, 0], P[:, 1], P[:, 2])
        out[:, j] = np.where(v < 0, -1, 1)
    return out


def in_frame(s: Surface, R: np.ndarray, O: np.ndarray, tol: Tolerances) -> Tuple[Surface, int]:
    """The same surface expressed in a frame with auxiliary coordinates R (p - O),
    and the sense flip (+1 / -1) between the two canonical forms."""
    O = np.asarray(O, float)
    if isinstance(s, Plane):
        n1 = R @ s.n
        d1 = s.d - s.n @ O
        q = Plane.make(n1, d1 * n1, tol)
        return q, (1 if q.n @ n1 > 0 else -1)
    if isinstance(s, Cylinder):
        return Cylinder.make(R @ s.a, R @ (s.p0 - O), s.r, tol), 1
    if isinstance(s, Cone):
        return Cone.make(R @ (s.v - O), R @ (s.a * (s.sheet or 1)), s.t, tol,
                         both=s.sheet == 0), 1
    if isinstance(s, Sphere):
        return Sphere.make(R @ (s.c - O), s.r, tol), 1
    if isinstance(s, Torus):
        return Torus.make(R @ (s.c - O), R @ s.a, s.R, s.r, tol), 1
    raise TypeError(type(s))
