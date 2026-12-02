"""Surfaces and transformations: every supported surface and macrobody as a
signed function of position, facets, and TR / *TR transformations."""
from __future__ import annotations

import itertools
import math
import re
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence, Tuple

import numpy as np

from .cards import parse_floats
from .common import MCNPParseError, Unsupported

# ==========================================================================
# 3. surfaces
#    Every surface (or macrobody facet) is a function g(x, y, z) whose sign is
#    the MCNP "sense": g > 0 is the positive sense, g < 0 the negative sense.
# ==========================================================================
AXES = "xyz"


def _no_extent() -> np.ndarray:
    e = np.empty((3, 2))
    e[:, 0], e[:, 1] = -math.inf, math.inf
    return e


def _need(kind: str, p: Sequence[float], *counts: int) -> None:
    if len(p) not in counts:
        want = " or ".join(str(c) for c in counts)
        raise MCNPParseError(f"{kind.upper()} needs {want} values, got {len(p)}")


def _axis_plane(axis: int, value: float, sgn: float) -> Callable:
    def f(x, y, z):
        return sgn * ((x, y, z)[axis] - value)
    return f


def _sphere(cx, cy, cz, r) -> Callable:
    def f(x, y, z):
        return (x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2 - r * r
    return f


def _others(axis: int) -> Tuple[int, int]:
    a, b = [i for i in range(3) if i != axis]
    return a, b


def _cylinder(axis: int, a: float, b: float, r: float):
    t1, t2 = _others(axis)

    def f(x, y, z):
        c = (x, y, z)
        return (c[t1] - a) ** 2 + (c[t2] - b) ** 2 - r * r
    e = _no_extent()
    e[t1] = (a - r, a + r)
    e[t2] = (b - r, b + r)
    return f, e


def _cone(axis: int, apex: Sequence[float], t2: float, sheet: float = 0.0) -> Callable:
    """Cone sense function.  Both nappes (sheet 0): r^2 - t^2 a^2.  One sheet
    (+1 / -1, the nappe toward +axis / -axis): r - sheet * t * a, negative only
    inside that nappe; the other nappe is outside the surface."""
    t1, t3 = _others(axis)
    if sheet:
        t = math.sqrt(t2)
        sgn = 1.0 if sheet > 0 else -1.0

        def f1(x, y, z):
            c = (x, y, z)
            rad = np.sqrt((c[t1] - apex[t1]) ** 2 + (c[t3] - apex[t3]) ** 2)
            return rad - sgn * t * (c[axis] - apex[axis])
        return f1

    def f(x, y, z):
        c = (x, y, z)
        return ((c[t1] - apex[t1]) ** 2 + (c[t3] - apex[t3]) ** 2
                - t2 * (c[axis] - apex[axis]) ** 2)
    return f


def _torus(axis: int, c0: Sequence[float], A: float, B: float, C: float):
    t1, t2 = _others(axis)

    def f(x, y, z):
        c = (x, y, z)
        rad = np.sqrt((c[t1] - c0[t1]) ** 2 + (c[t2] - c0[t2]) ** 2)
        return ((c[axis] - c0[axis]) / B) ** 2 + ((rad - A) / C) ** 2 - 1.0
    e = _no_extent()
    e[axis] = (c0[axis] - B, c0[axis] + B)
    for t in (t1, t2):
        e[t] = (c0[t] - (A + C), c0[t] + (A + C))
    return f, e


def _frame(v, h):
    """Axis helpers for cylinder-like macrobodies."""
    v = np.asarray(v, float)
    h = np.asarray(h, float)
    H = float(np.linalg.norm(h))
    if H == 0.0:
        raise MCNPParseError("zero-length axis vector")
    u = h / H

    def d(x, y, z):
        return x - v[0], y - v[1], z - v[2]

    def dot(dd, w):
        return dd[0] * w[0] + dd[1] * w[1] + dd[2] * w[2]

    def axial(x, y, z):
        return dot(d(x, y, z), u)

    def radial(x, y, z):
        dd = d(x, y, z)
        a = dot(dd, u)
        return np.sqrt(np.maximum(dd[0] ** 2 + dd[1] ** 2 + dd[2] ** 2 - a * a, 0.0))

    return v, h, H, u, d, dot, axial, radial


def _round_extent(v, h, r_max) -> np.ndarray:
    """Bounding box of a cylinder-like body with end centres v, v+h, radius r_max."""
    v = np.asarray(v, float)
    h = np.asarray(h, float)
    u = h / np.linalg.norm(h)
    pad = r_max * np.sqrt(np.maximum(1.0 - u * u, 0.0))
    e = np.empty((3, 2))
    e[:, 0] = np.minimum(v, v + h) - pad
    e[:, 1] = np.maximum(v, v + h) + pad
    return e


def rodrigues(vec, axis_unit, deg):
    """``vec`` turned ``deg`` degrees about the unit vector ``axis_unit`` (Rodrigues' formula)."""
    th = math.radians(deg)
    vec = np.asarray(vec, float)
    return (vec * math.cos(th) + np.cross(axis_unit, vec) * math.sin(th)
            + axis_unit * np.dot(axis_unit, vec) * (1.0 - math.cos(th)))


def build_surface(kind: str, p: List[float]):
    """Return (pieces, facets, macro, extent) for a surface mnemonic.

    ``pieces`` are the sense functions (a macrobody has several).  ``facets`` is
    the tuple of facet numbers that may be referenced as ``n.k`` (None: none).
    """
    e = _no_extent()

    # ---- planes -----------------------------------------------------------
    if kind in ("px", "py", "pz"):
        _need(kind, p, 1)
        ax = AXES.index(kind[1])
        e[ax] = (p[0], p[0])
        return [_axis_plane(ax, p[0], 1.0)], None, False, e
    if kind == "p":
        _need(kind, p, 4)
        a, b, c, d = p
        return [lambda x, y, z: a * x + b * y + c * z - d], None, False, e

    # ---- spheres ----------------------------------------------------------
    if kind == "so":
        _need(kind, p, 1)
        r = p[0]
        e[:] = [[-r, r]] * 3
        return [_sphere(0, 0, 0, r)], None, False, e
    if kind == "s":
        _need(kind, p, 4)
        cx, cy, cz, r = p
        e[:] = [[cx - r, cx + r], [cy - r, cy + r], [cz - r, cz + r]]
        return [_sphere(cx, cy, cz, r)], None, False, e
    if kind in ("sx", "sy", "sz"):
        _need(kind, p, 2)
        ax = AXES.index(kind[1])
        c = [0.0, 0.0, 0.0]
        c[ax] = p[0]
        r = p[1]
        for i in range(3):
            e[i] = (c[i] - r, c[i] + r)
        return [_sphere(*c, r)], None, False, e

    # ---- cylinders --------------------------------------------------------
    if kind in ("cx", "cy", "cz"):
        _need(kind, p, 1)
        f, e = _cylinder(AXES.index(kind[1]), 0.0, 0.0, p[0])
        return [f], None, False, e
    if kind in ("c/x", "c/y", "c/z"):
        _need(kind, p, 3)
        f, e = _cylinder(AXES.index(kind[2]), p[0], p[1], p[2])
        return [f], None, False, e

    # ---- cones: both nappes, or one sheet with the +-1 entry --------------
    if kind in ("kx", "ky", "kz"):
        _need(kind, p, 2, 3)
        ax = AXES.index(kind[1])
        apex = [0.0, 0.0, 0.0]
        apex[ax] = p[0]
        return [_cone(ax, apex, p[1], p[2] if len(p) == 3 else 0.0)], None, False, e
    if kind in ("k/x", "k/y", "k/z"):
        _need(kind, p, 4, 5)
        return [_cone(AXES.index(kind[2]), p[:3], p[3], p[4] if len(p) == 5 else 0.0)], \
            None, False, e

    # ---- general quadrics -------------------------------------------------
    if kind == "sq":
        _need(kind, p, 10)
        A, B, C, D, E, F, G, x0, y0, z0 = p

        def sq(x, y, z):
            return (A * (x - x0) ** 2 + B * (y - y0) ** 2 + C * (z - z0) ** 2
                    + 2 * D * (x - x0) + 2 * E * (y - y0) + 2 * F * (z - z0) + G)
        return [sq], None, False, e
    if kind == "gq":
        _need(kind, p, 10)
        A, B, C, D, E, F, G, H, J, K = p

        def gq(x, y, z):
            return (A * x * x + B * y * y + C * z * z + D * x * y + E * y * z
                    + F * z * x + G * x + H * y + J * z + K)
        return [gq], None, False, e

    # ---- tori -------------------------------------------------------------
    if kind in ("tx", "ty", "tz"):
        _need(kind, p, 6)
        f, e = _torus(AXES.index(kind[1]), p[:3], p[3], p[4], p[5])
        return [f], None, False, e

    # ---- macrobodies ------------------------------------------------------
    # Macrobody pieces are listed in MCNP facet order (piece k is facet k+1) and each is
    # positive outside the body, so the body is the intersection of their negative sides.
    if kind == "rpp":
        _need(kind, p, 6)
        x0, x1, y0, y1, z0, z1 = p
        # facets (MCNP): .1/.2 xmax/xmin, .3/.4 ymax/ymin, .5/.6 zmax/zmin
        pieces = [_axis_plane(0, x1, 1.0), _axis_plane(0, x0, -1.0),
                  _axis_plane(1, y1, 1.0), _axis_plane(1, y0, -1.0),
                  _axis_plane(2, z1, 1.0), _axis_plane(2, z0, -1.0)]
        e[:] = [[x0, x1], [y0, y1], [z0, z1]]
        return pieces, (1, 2, 3, 4, 5, 6), True, e

    if kind == "sph":
        _need(kind, p, 4)
        cx, cy, cz, r = p
        e[:] = [[cx - r, cx + r], [cy - r, cy + r], [cz - r, cz + r]]
        return [_sphere(cx, cy, cz, r)], None, True, e

    if kind == "rcc":
        _need(kind, p, 7)
        v, h, H, u, d, dot, axial, radial = _frame(p[0:3], p[3:6])
        R = p[6]
        # facets (MCNP): .1 cylinder, .2 plane at the end of h, .3 plane at the beginning of h
        pieces = [lambda x, y, z: radial(x, y, z) - R,
                  lambda x, y, z: axial(x, y, z) - H,
                  lambda x, y, z: -axial(x, y, z)]
        return pieces, (1, 2, 3), True, _round_extent(v, h, R)

    if kind == "trc":
        _need(kind, p, 8)
        v, h, H, u, d, dot, axial, radial = _frame(p[0:3], p[3:6])
        R1, R2 = p[6], p[7]
        # facets (MCNP Table 5.2): .1 conical surface, .2 plane at the end of h, .3 at the beginning
        pieces = [lambda x, y, z: radial(x, y, z) - (R1 + (R2 - R1) * axial(x, y, z) / H),
                  lambda x, y, z: axial(x, y, z) - H,
                  lambda x, y, z: -axial(x, y, z)]
        return pieces, (1, 2, 3), True, _round_extent(v, h, max(R1, R2))

    if kind == "box":
        _need(kind, p, 12)
        v = np.array(p[0:3], float)
        M = np.array([p[3:6], p[6:9], p[9:12]], float).T   # columns = edge vectors
        if abs(np.linalg.det(M)) < 1e-30:
            raise MCNPParseError("BOX edge vectors are linearly dependent")
        Minv = np.linalg.inv(M)

        def coord(i):
            def f(x, y, z):
                return (Minv[i, 0] * (x - v[0]) + Minv[i, 1] * (y - v[1])
                        + Minv[i, 2] * (z - v[2]))
            return f

        def plus(i):
            c = coord(i)
            return lambda x, y, z: c(x, y, z) - 1.0

        def minus(i):
            c = coord(i)
            return lambda x, y, z: -c(x, y, z)
        # facets (MCNP): .1/.2 planes at the end/beginning of a1, .3/.4 of a2, .5/.6 of a3
        pieces = [plus(0), minus(0), plus(1), minus(1), plus(2), minus(2)]
        corners = np.array([v + M @ np.array(c) for c in itertools.product((0, 1), repeat=3)])
        e[:, 0], e[:, 1] = corners.min(axis=0), corners.max(axis=0)
        return pieces, (1, 2, 3, 4, 5, 6), True, e

    if kind in ("rhp", "hex"):
        _need(kind, p, 9, 15)
        v, h, H, u, d, dot, axial, radial = _frame(p[0:3], p[3:6])
        r = np.array(p[6:9], float)
        if np.linalg.norm(r) == 0.0:
            raise MCNPParseError("RHP facet vector has zero length")
        if len(p) == 15:
            s, t = np.array(p[9:12], float), np.array(p[12:15], float)
        else:
            s, t = rodrigues(r, u, 60.0), rodrigues(r, u, 120.0)
        # facets (MCNP Table 5.2): .1 plane at the end of r, .2 opposite, .3/.4 for s, .5/.6
        # for t, .7/.8 planes at the end/beginning of h (absent when |h| >= 1e6: infinite prism)
        pieces = []
        for w in (r, s, t):
            a = float(np.linalg.norm(w))
            wh = w / a
            pieces.append(lambda x, y, z, wh=wh, a=a: dot(d(x, y, z), wh) - a)
            pieces.append(lambda x, y, z, wh=wh, a=a: -dot(d(x, y, z), wh) - a)
        if H < 1e6:
            pieces.append(lambda x, y, z: axial(x, y, z) - H)
            pieces.append(lambda x, y, z: -axial(x, y, z))
        ext = _round_extent(v, h, float(np.linalg.norm(r)) * 2.0 / math.sqrt(3.0))
        return pieces, tuple(range(1, len(pieces) + 1)), True, ext

    if kind == "rec":
        _need(kind, p, 10, 12)
        v, h, H, u, d, dot, axial, radial = _frame(p[0:3], p[3:6])
        v1 = np.array(p[6:9], float)
        a = float(np.linalg.norm(v1))
        if a == 0.0:
            raise MCNPParseError("REC major-axis vector has zero length")
        v1h = v1 / a
        if len(p) == 12:
            v2 = np.array(p[9:12], float)
            b = float(np.linalg.norm(v2))
            v2h = v2 / b if b else v2
        else:
            b = abs(p[9])
            v2h = np.cross(u, v1h)
        if b == 0.0:
            raise MCNPParseError("REC minor axis has zero length")

        def ell(x, y, z):
            dd = d(x, y, z)
            return np.sqrt((dot(dd, v1h) / a) ** 2 + (dot(dd, v2h) / b) ** 2) - 1.0
        # facets (MCNP Table 5.2): .1 elliptical cylinder, .2 plane at the end of h, .3 at the beginning
        pieces = [ell, lambda x, y, z: axial(x, y, z) - H,
                  lambda x, y, z: -axial(x, y, z)]
        return pieces, (1, 2, 3), True, _round_extent(v, h, max(a, b))

    if kind in ("x", "y", "z"):
        raise Unsupported(f"axisymmetric surface type {kind.upper()} (by points) is not supported")
    if kind in ("ell", "wed", "arb"):
        raise Unsupported(f"macrobody {kind.upper()} is not supported")
    raise Unsupported(f"unknown surface type '{kind}'")


def facet_error(s, sid: int, facet: int) -> str:
    """Why facet ``sid.facet`` can't be used (the body has no facets, or not that one)."""
    if s.facets is None:
        return f"facet {sid}.{facet}: {s.kind.upper()} has no facets"
    return (f"facet {sid}.{facet}: {s.kind.upper()} has no facet {facet} "
            f"(its facets are .{s.facets[0]} to .{s.facets[-1]})")


@dataclass(eq=False)
class Transform:
    """r_aux = A @ r_main + b   (maps main coordinates into a surface's frame)."""
    A: np.ndarray
    b: np.ndarray

    def apply(self, x, y, z):
        A, b = self.A, self.b
        return (A[0, 0] * x + A[0, 1] * y + A[0, 2] * z + b[0],
                A[1, 0] * x + A[1, 1] * y + A[1, 2] * z + b[1],
                A[2, 0] * x + A[2, 1] * y + A[2, 2] * z + b[2])

    @property
    def is_translation(self) -> bool:
        return bool(np.allclose(self.A, np.eye(3)))

    def to_main(self, p) -> np.ndarray:
        return self.A.T @ (np.asarray(p, float) - self.b)


def _transform_values(tokens: Sequence[str], ctx: str) -> List[float]:
    """The entries of a transformation by position, a ``J`` / ``nJ`` (jump) entry left
    blank as NaN; ``nR`` / ``nI`` as anywhere else."""
    out: List[float] = []
    chunk: List[str] = []
    for t in tokens:
        m = re.fullmatch(r"(\d*)[jJ]", t)
        if m:
            out.extend(parse_floats(chunk, ctx))
            chunk = []
            out.extend([float("nan")] * int(m.group(1) or 1))
        else:
            chunk.append(t)
    out.extend(parse_floats(chunk, ctx))
    return out


def _complete_rotation(B: np.ndarray) -> np.ndarray:
    """The rotation matrix from the entries given (NaN = not given), as MCNP fills it out
    (§5.5.3, Detail 3): (a) all nine; (b) two of the three vectors, rows or columns -- the
    third by cross product; (c) one vector each way, a row and a column (5 values; the
    entry in common must be less than 1) -- the right-handed matrix they fix; (d) one
    vector -- the other two in some arbitrary way (fine for surfaces of rotation about
    it); (e) none -- the identity.  Rows are the auxiliary axes in main coordinates."""
    R = B.reshape(3, 3).copy()
    known = ~np.isnan(R)
    if known.all():
        return R
    if not known.any():
        return np.eye(3)
    rows = [i for i in range(3) if known[i].all()]
    cols = [j for j in range(3) if known[:, j].all()]

    def unit(v):
        n = float(np.linalg.norm(v))
        if n < 1e-9:
            raise MCNPParseError("a vector of the rotation matrix has zero length")
        return np.asarray(v, float) / n

    if len(rows) >= 2 or len(cols) >= 2:
        M, idx = (R, rows) if len(rows) >= 2 else (R.T.copy(), cols)
        i, j = idx[0], idx[1]
        k = 3 - i - j
        a, b = unit(M[i]), unit(M[j])
        # right-handed: row k = row (k+1) x row (k+2), indices cyclic
        M[k] = np.cross(*((a, b) if (k + 1) % 3 == i else (b, a)))
        M[i], M[j] = a, b
        out = M if len(rows) >= 2 else M.T
    elif len(rows) == 1 and len(cols) == 1:
        i, j = rows[0], cols[0]
        a, col = unit(R[i]), R[:, j].astype(float)
        c = a[j]
        if not abs(c) < 1.0 - 1e-9:
            raise MCNPParseError("one vector each way: the entry they share must be less than 1")
        if abs(col[i] - c) > 1e-6:
            raise MCNPParseError("one vector each way: the row and the column disagree "
                                 "on the entry they share")
        p, q = [r for r in range(3) if r != i]
        s = np.sqrt(1.0 - c * c)
        w = np.eye(3)[j] - c * a
        w /= np.linalg.norm(w)
        t = np.cross(a, w)
        al, be = col[p] / s, col[q] / s
        if abs(al * al + be * be - 1.0) > 1e-3:
            raise MCNPParseError("one vector each way: the column is not a unit vector")
        n_ab = np.hypot(al, be)
        al, be = al / n_ab, be / n_ab
        sp = 1.0
        sq = -1.0 if al * be > 0 else 1.0
        out = np.empty((3, 3))
        out[i] = a
        for sgn in (1.0, -1.0):
            out[p] = al * w + sgn * sp * abs(be) * t     # (sqrt(1 - al^2) = |be|, exactly)
            out[q] = be * w + sgn * sq * abs(al) * t
            if np.linalg.det(out) > 0:
                break
    elif len(rows) == 1 or len(cols) == 1:
        M = R if rows else R.T.copy()
        i = (rows or cols)[0]
        a = unit(M[i])
        e = np.eye(3)[int(np.argmin(np.abs(a)))]
        b = unit(e - (e @ a) * a)
        M = np.empty((3, 3))
        M[i], M[(i + 1) % 3], M[(i + 2) % 3] = a, b, np.cross(a, b)
        out = M if rows else M.T
    else:
        raise MCNPParseError("the rotation entries given are not one of MCNP's patterns "
                             "(all nine; two vectors; one vector each way; one vector; none)")
    if np.any(np.abs(out[known] - R[known]) > 2e-3):
        raise MCNPParseError("the rotation entries given do not agree with the matrix "
                             "they imply")
    return out


def _make_transform(vals: Sequence[float], degrees: bool = False) -> "Transform":
    """Build a transformation from TR / TRCL / FILL values.

    Layout (MCNP): ``O1 O2 O3 [B1 .. B9] [M]`` with the rotation entries in the
    order ``xx' yx' zx' xy' yy' zy' xz' yz' zz'``: B1-B3 are the cosines between
    the auxiliary x' axis and the main x, y, z axes, i.e. the x' axis written in
    main coordinates (likewise B4-B6 for y', B7-B9 for z').  So with R holding
    those triples as rows, a main point p has auxiliary coordinates
    ``R (p - O)`` when M = 1 (O = auxiliary origin in main coordinates) and
    ``R p + O`` when M = -1 (O = main origin in auxiliary coordinates).
    Entries are taken by position; blanks (``J``, NaN) and missing trailing entries
    are filled out as MCNP does (``_complete_rotation``).
    """
    n = len(vals)
    if n < 3 or n > 13:
        raise MCNPParseError(f"a transformation has 3 to 13 entries, got {n}")
    f = np.full(13, np.nan)
    f[:n] = vals
    O = np.nan_to_num(f[:3], nan=0.0)
    B = f[3:12]
    if degrees:
        B = np.cos(np.deg2rad(B))
    R = _complete_rotation(B)
    M = 1 if np.isnan(f[12]) else int(f[12])
    if not np.allclose(R @ R.T, np.eye(3), atol=2e-3):
        raise MCNPParseError("rotation matrix is not orthonormal")
    U, _, Vt = np.linalg.svd(R)          # clean up round-off in the input
    R = U @ Vt
    if M == 1:        # O = origin of the auxiliary system, in main coordinates
        return Transform(R, -R @ O)
    if M == -1:       # O = origin of the main system, in auxiliary coordinates
        return Transform(R, O)
    raise MCNPParseError(f"transformation M flag must be 1 or -1, got {M}")


@dataclass(eq=False)
class Surface:
    """A surface or macrobody card: its kind and parameters, its transformation, and its
    facets."""
    id: int
    kind: str
    params: List[float]
    tr: Optional[int] = None
    reflect: str = ""
    line: int = 0
    transform: Optional[Transform] = None
    pieces: Optional[List[Callable]] = field(default=None, repr=False)
    facets: Optional[Tuple[int, ...]] = None
    macro: bool = False
    periodic: Optional[int] = None          # n < 0 on the card: periodic with surface -n
    extent: Optional[np.ndarray] = field(default=None, repr=False)
    error: Optional[str] = None

    @property
    def supported(self) -> bool:
        return self.error is None and self.pieces is not None

    def eval_piece(self, k: int, x, y, z):
        if self.transform is not None:
            x, y, z = self.transform.apply(x, y, z)
        return self.pieces[k](x, y, z)

    def main_extent(self) -> Optional[np.ndarray]:
        """Bounding box (3x2, +-inf where unbounded) in main coordinates."""
        e = self.extent
        if e is None:
            return None
        t = self.transform
        if t is None:
            return e
        if t.is_translation:
            return e - t.b[:, None]
        if not np.isfinite(e).all():
            return None
        pts = np.array([t.to_main(c) for c in itertools.product(*e)])
        out = np.empty((3, 2))
        out[:, 0], out[:, 1] = pts.min(axis=0), pts.max(axis=0)
        return out
