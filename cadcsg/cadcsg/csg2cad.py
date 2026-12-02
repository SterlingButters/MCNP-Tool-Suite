"""
MCNP CSG -> CAD.

Every cell becomes an OpenCASCADE solid built with Boolean operations from
finite pieces of its surfaces' half-spaces (each clipped to a box around the
model), then written to STEP with the cell's ``$`` comment (or "cell n") as the
solid's name and one colour per material.

Repeated structures are flattened: a filled cell gets the cells of its
universe (moved by FILL / TRCL transformations) clipped to it; a lattice gets
one copy per element inside its container.  The contents of a lattice element
are built once and copied, so large lattices stay affordable.

Supported: P PX PY PZ, SO S SX SY SZ, CX CY CZ C/X C/Y C/Z, KX KY KZ K/X K/Y
K/Z (one or both sheets), TX TY TZ (circular and elliptical), the macrobodies
RPP BOX SPH RCC TRC RHP/HEX REC and their facets, TR on surfaces, TRCL on
cells, U / FILL / LAT=1 / LAT=2.  Not supported (reported per cell): SQ, GQ,
X Y Z, ELL, WED, ARB.

The solids are checked against the CSG evaluator at random points.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace,
                                BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeWire,
                                BRepBuilderAPI_Transform)
from OCP.BRepPrimAPI import (BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder,
                             BRepPrimAPI_MakePrism,
                             BRepPrimAPI_MakeRevol, BRepPrimAPI_MakeSphere,
                             BRepPrimAPI_MakeTorus)
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Elips, gp_Pnt, gp_Trsf, gp_Vec
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

from . import occ

__all__ = ["CadOptions", "CadSolid", "CadResult", "TooManySolids", "csg_to_cad"]


@dataclass
class CadOptions:
    """How a deck is built as CAD: the box that clips infinite cells, which cells, tolerances."""
    bounds: Optional[Sequence[float]] = None   # box (cm) that clips infinite cells; default: guessed
    include_dead: bool = False                # zero-importance cells (usually the outside world)
    include_void: bool = True                 # void (material 0) cells
    unify: bool = True                        # merge faces that lie on one surface
    verify: int = 20000                       # check points (0 = no check)
    seed: int = 1
    max_solids: int = 200000
    progress: Optional[object] = None         # callable(str), called once per top-level cell


@dataclass
class CadSolid:
    """A cell built as a solid: its name, cell and material."""
    name: str
    cell: int
    mat: int
    density: Optional[float]
    path: Tuple[tuple, ...]                   # ((cell, lattice index or None), ...) outermost first
    shape: object
    volume: float = 0.0


@dataclass
class CadResult:
    """A deck built as CAD: the solids, the box, and warnings."""
    solids: List[CadSolid]
    bounds: np.ndarray
    warnings: List[str] = field(default_factory=list)
    report: Dict[str, object] = field(default_factory=dict)
    skipped: Dict[int, str] = field(default_factory=dict)

    def write_step(self, path: str, colors: bool = True) -> None:
        cols = _material_colors(sorted({s.mat for s in self.solids})) if colors else None
        occ.write_step([(s.name, s.shape) for s in self.solids], path, scale=10.0,
                       colors=[cols[s.mat] for s in self.solids] if cols else None)


class _Unsupported(Exception):
    pass


class TooManySolids(RuntimeError):
    """The deck would make more than ``CadOptions.max_solids`` solids. Raised before a
    lattice is built when its elements (those in the container's box, an upper bound) times
    what fills them would pass the limit, so a caller can stop early and draw another way."""

    def __init__(self, estimate: int, limit: int):
        super().__init__(f"about {estimate:,} solids, more than {limit:,}")
        self.estimate, self.limit = estimate, limit


# --------------------------------------------------------------------------
# small OCC helpers
# --------------------------------------------------------------------------
def _trsf(M: np.ndarray, t: np.ndarray) -> gp_Trsf:
    """x -> M x + t (M orthonormal)."""
    T = gp_Trsf()
    T.SetValues(*M[0], t[0], *M[1], t[1], *M[2], t[2])
    return T


@dataclass(eq=False)
class _Map:
    """Rigid map x -> M x + t, composable; the OCC transform is made on demand."""
    M: np.ndarray
    t: np.ndarray

    @staticmethod
    def identity() -> "_Map":
        return _Map(np.eye(3), np.zeros(3))

    @staticmethod
    def inverse_of(T) -> "_Map":
        """Inverse of the evaluator's Transform (aux = A main + b): main = A^T (aux - b)."""
        return _Map(T.A.T.copy(), -T.A.T @ T.b)

    @staticmethod
    def shift(w: np.ndarray) -> "_Map":
        return _Map(np.eye(3), np.asarray(w, float))

    def then(self, other: "_Map") -> "_Map":
        """First self, then other."""
        return _Map(other.M @ self.M, other.M @ self.t + other.t)

    def inv(self) -> "_Map":
        return _Map(self.M.T.copy(), -self.M.T @ self.t)

    def apply(self, P: np.ndarray) -> np.ndarray:
        return P @ self.M.T + self.t

    @property
    def is_identity(self) -> bool:
        return bool(np.allclose(self.M, np.eye(3)) and np.allclose(self.t, 0))

    def shape(self, s):
        if s is None or self.is_identity:
            return s
        return BRepBuilderAPI_Transform(s, _trsf(self.M, self.t), True).Shape()


def _corners(B: np.ndarray) -> np.ndarray:
    return np.array([[x, y, z] for x in B[0:2] for y in B[2:4] for z in B[4:6]])


def _box_through(m: _Map, B: np.ndarray) -> np.ndarray:
    """Axis-aligned box around box B after the map m."""
    P = m.apply(_corners(B))
    lo, hi = P.min(axis=0), P.max(axis=0)
    return np.array([lo[0], hi[0], lo[1], hi[1], lo[2], hi[2]])


def _nsolids(s) -> int:
    return 0 if s is None else len(occ.solids_of(s))


def _clean(s):
    return s if s is not None and _nsolids(s) else None


def _common(a, b):
    if a is None or b is None:
        return None
    return _clean(BRepAlgoAPI_Common(a, b).Shape())


def _fuse(a, b):
    if a is None:
        return b
    if b is None:
        return a
    return _clean(BRepAlgoAPI_Fuse(a, b).Shape())


def _cut(a, b):
    if a is None:
        return None
    if b is None:
        return a
    return _clean(BRepAlgoAPI_Cut(a, b).Shape())


def _unify(s):
    """Merge faces lying on one surface (fewer, cleaner faces in the STEP file).
    Kept only if the result is still a valid solid of the same volume and
    tolerance: the tool can damage solids with a cone apex."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepCheck import BRepCheck_Analyzer
    try:
        # on a copy: the tool changes tolerances of the sub-shapes it shares with its input
        u = ShapeUpgrade_UnifySameDomain(BRepBuilderAPI_Copy(s).Shape(), True, True, True)
        u.Build()
        r = u.Shape()
    except Exception:                                       # noqa: BLE001 - cosmetic only
        return s
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance
    v0 = occ.volume(s)
    t0 = ShapeAnalysis_ShapeTolerance().Tolerance(s, 1)
    t1 = ShapeAnalysis_ShapeTolerance().Tolerance(r, 1)
    if BRepCheck_Analyzer(r).IsValid() and abs(occ.volume(r) - v0) <= 1e-7 * max(abs(v0), 1e-12) \
            and t1 <= max(10 * t0, 1e-5):          # it can also inflate tolerances (to cm!)
        return r
    return s


def _frame_rows(z: np.ndarray, x_hint: Optional[np.ndarray] = None) -> np.ndarray:
    z = z / np.linalg.norm(z)
    if x_hint is not None and np.linalg.norm(x_hint - (x_hint @ z) * z) > 1e-9:
        x = x_hint - (x_hint @ z) * z
    else:
        x = np.eye(3)[0] if abs(z[0]) < 0.9 else np.eye(3)[1]
        x = x - (x @ z) * z
    x = x / np.linalg.norm(x)
    return np.array([x, np.cross(z, x), z])


def _local(shape, origin, rows: np.ndarray):
    """Place a shape built in a local frame (rows = local axes in global coordinates)."""
    return _Map(rows.T.copy(), np.asarray(origin, float)).shape(shape)


def _span_along(B: np.ndarray, p0: np.ndarray, d: np.ndarray, pad: float) -> Tuple[float, float]:
    t = (_corners(B) - p0) @ d
    return float(t.min()) - pad, float(t.max()) + pad


# --------------------------------------------------------------------------
# primitives: the negative side of a surface (or facet), covering box B
# --------------------------------------------------------------------------
def _halfspace(n: np.ndarray, c: float, B: np.ndarray, pad: float):
    """{x : n . x < c} within box B, as a finite box-shaped solid.  (Infinite
    half-space solids from BRepPrimAPI_MakeHalfSpace can leave results whose point
    classification fails.)"""
    n = np.asarray(n, float)
    k = float(np.linalg.norm(n))
    n, c = n / k, c / k
    rows = _frame_rows(n)                        # z' = n
    P = _corners(B)
    L = (P - n * c) @ rows.T                     # box corners in the plane's frame
    lo, hi = L.min(axis=0) - pad, L.max(axis=0) + pad
    if hi[2] <= 0:                               # the whole box is on the negative side
        top = hi[2]
    else:
        top = 0.0
    if lo[2] >= 0:
        return None                              # no part of the box is on the negative side
    box = BRepPrimAPI_MakeBox(gp_Pnt(lo[0], lo[1], lo[2]), gp_Pnt(hi[0], hi[1], top)).Shape()
    return _local(box, n * c, rows)


def _cylinder(p0, a, r, B, pad):
    a = np.asarray(a, float) / np.linalg.norm(a)
    t0, t1 = _span_along(B, np.asarray(p0, float), a, pad)
    base = np.asarray(p0, float) + t0 * a
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*base), gp_Dir(*a)), r, t1 - t0).Shape()


def _cone(v, d, t, B, pad):
    """Inside one nappe (toward unit direction d) of a cone with apex v, slope t."""
    v = np.asarray(v, float)
    d = np.asarray(d, float) / np.linalg.norm(d)
    reach = float(np.max((_corners(B) - v) @ d))
    if reach <= 0:
        return None
    reach += pad
    return BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(*v), gp_Dir(*d)), 0.0, t * reach, reach).Shape()


def _torus(c, axis, A, Bax, C):
    """Elliptical torus: ring radius A, semi-axes Bax (along the axis) and C (radial)."""
    rows = _frame_rows(np.asarray(axis, float))
    if abs(Bax - C) < 1e-12 * max(1.0, C):
        s = BRepPrimAPI_MakeTorus(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), A, C).Shape()
    else:
        if C >= A:
            raise _Unsupported("degenerate elliptical torus (radial semi-axis >= ring radius)")
        big, small = max(Bax, C), min(Bax, C)
        xdir = (1, 0, 0) if C >= Bax else (0, 0, 1)
        el = gp_Elips(gp_Ax2(gp_Pnt(A, 0, 0), gp_Dir(0, 1, 0), gp_Dir(*xdir)), big, small)
        wire = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(el).Edge()).Wire()
        face = BRepBuilderAPI_MakeFace(wire).Face()
        s = BRepPrimAPI_MakeRevol(face, gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)),
                                  2 * math.pi).Shape()
    return _local(s, c, rows)


def _prism(poly: np.ndarray, h: np.ndarray):
    mk = BRepBuilderAPI_MakePolygon()
    for p in poly:
        mk.Add(gp_Pnt(*p))
    mk.Close()
    face = BRepBuilderAPI_MakeFace(mk.Wire()).Face()
    return BRepPrimAPI_MakePrism(face, gp_Vec(*h)).Shape()


def _ellipse_prism(base, h, u1, a, u2, b):
    """Elliptic cylinder: base centre, height vector h, semi-axes a along u1, b along u2."""
    hn = h / np.linalg.norm(h)
    if a >= b:
        ax2 = gp_Ax2(gp_Pnt(*base), gp_Dir(*hn), gp_Dir(*u1))
        el = gp_Elips(ax2, a, b)
    else:
        ax2 = gp_Ax2(gp_Pnt(*base), gp_Dir(*hn), gp_Dir(*u2))
        el = gp_Elips(ax2, b, a)
    wire = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(el).Edge()).Wire()
    face = BRepBuilderAPI_MakeFace(wire).Face()
    return BRepPrimAPI_MakePrism(face, gp_Vec(*h)).Shape()


def _piece_plane(f) -> Tuple[np.ndarray, float]:
    """(n, c) with f(x) = n . x - c, for a linear piece function; error otherwise."""
    f0 = float(f(0.0, 0.0, 0.0))
    n = np.array([float(f(1.0, 0.0, 0.0)) - f0, float(f(0.0, 1.0, 0.0)) - f0,
                  float(f(0.0, 0.0, 1.0)) - f0])
    probe = np.array([2.7, -9.4, 15.3])
    if np.linalg.norm(n) == 0 or abs(float(f(*probe)) - (n @ probe + f0)) > \
            1e-7 * max(1.0, abs(f0), float(np.linalg.norm(n)) * 20):
        raise ValueError("not a plane")
    return n, -f0


def _hex_polygon(v, u, r, s, t):
    """Corners of the hexagon with facet vectors r, s, t (and their opposites) about axis u."""
    vecs = [r, s, t, -r, -s, -t]
    rows = _frame_rows(u, r)
    ang = [math.atan2(float(w @ rows[1]), float(w @ rows[0])) for w in vecs]
    order = np.argsort(ang)
    vecs = [vecs[i] for i in order]
    pts = []
    for q in range(6):
        w1, w2 = vecs[q], vecs[(q + 1) % 6]
        A = np.array([w1 / np.linalg.norm(w1), w2 / np.linalg.norm(w2), u])
        rhs = np.array([np.linalg.norm(w1), np.linalg.norm(w2), 0.0])
        pts.append(v + np.linalg.solve(A, rhs))
    return np.array(pts)


def _primitive(s, facet: Optional[int], B: np.ndarray):
    """Finite solid equal to the negative side of surface s (facet, or whole body)
    inside box B, in the surface's own coordinates."""
    k, p = s.kind, [float(x) for x in s.params]
    size = float(np.linalg.norm(B[1::2] - B[0::2]))
    pad = 0.05 * size + 1e-3
    ax = {"x": 0, "y": 1, "z": 2}
    E = np.eye(3)
    if facet is not None or k in ("p", "px", "py", "pz"):
        if facet is not None and k in ("rcc", "trc", "rec") and facet == 1:
            pass                                   # curved facet, handled below
        else:
            idx = 0 if facet is None else facet - 1
            try:
                n, c = _piece_plane(s.pieces[idx])
            except (ValueError, IndexError):
                raise _Unsupported(f"facet {s.id}.{facet} of {k.upper()} is not available")
            return _halfspace(n, c, B, pad)
    if k in ("so", "s", "sx", "sy", "sz", "sph"):
        if k == "so":
            c, r = np.zeros(3), p[0]
        elif k in ("s", "sph"):
            c, r = np.array(p[:3]), p[3]
        else:
            c = np.zeros(3)
            c[ax[k[1]]] = p[0]
            r = p[1]
        return BRepPrimAPI_MakeSphere(gp_Pnt(*c), r).Shape()
    if k in ("cx", "cy", "cz", "c/x", "c/y", "c/z"):
        a = ax[k[-1]]
        p0 = np.zeros(3)
        if "/" in k:
            u, w = [i for i in range(3) if i != a]
            p0[u], p0[w] = p[0], p[1]
        return _cylinder(p0, E[a], p[-1], B, pad)
    if k in ("kx", "ky", "kz", "k/x", "k/y", "k/z"):
        a = ax[k[-1]]
        if "/" in k:
            v, t2, rest = np.array(p[:3]), p[3], p[4:]
        else:
            v = np.zeros(3)
            v[a] = p[0]
            t2, rest = p[1], p[2:]
        t = math.sqrt(t2)
        sheet = rest[0] if rest else 0.0
        parts = [_cone(v, E[a] * sg, t, B, pad) for sg in ((1, -1) if not sheet else
                                                            (1 if sheet > 0 else -1,))]
        out = None
        for q in parts:
            out = _fuse(out, q)
        return out
    if k in ("tx", "ty", "tz"):
        return _torus(np.array(p[:3]), E[ax[k[1]]], p[3], p[4], p[5])
    if k == "rpp":
        x0, x1, y0, y1, z0, z1 = p
        if not (x1 > x0 and y1 > y0 and z1 > z0):
            raise _Unsupported("infinite RPP")
        return BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), gp_Pnt(x1, y1, z1)).Shape()
    if k == "box":
        if len(p) < 12:
            raise _Unsupported("infinite BOX")
        v = np.array(p[0:3])
        a1, a2, a3 = np.array(p[3:6]), np.array(p[6:9]), np.array(p[9:12])
        poly = np.array([v, v + a1, v + a1 + a2, v + a2])
        return _prism(poly, a3)
    if k in ("rcc", "trc", "rec", "rhp", "hex"):
        v, h = np.array(p[0:3]), np.array(p[3:6])
        H = float(np.linalg.norm(h))
        u = h / H
        if k == "rcc":
            if facet == 1:
                return _cylinder(v, u, p[6], B, pad)
            return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*v), gp_Dir(*u)), p[6], H).Shape()
        if k == "trc":
            r1, r2 = p[6], p[7]
            if facet == 1:
                if abs(r2 - r1) < 1e-12 * max(r1, r2):
                    return _cylinder(v, u, r1, B, pad)
                slope = (r2 - r1) / H
                apex = v - (r1 / slope) * u
                return _cone(apex, u if slope > 0 else -u, abs(slope), B, pad)
            return BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(*v), gp_Dir(*u)), r1, r2, H).Shape()
        if k == "rec":
            v1 = np.array(p[6:9])
            a = float(np.linalg.norm(v1))
            u1 = v1 / a
            if len(p) >= 12:
                v2 = np.array(p[9:12])
                b = float(np.linalg.norm(v2))
                u2 = v2 / b
            else:
                b, u2 = abs(p[9]), np.cross(u, u1)
            if facet == 1:
                t0, t1 = _span_along(B, v, u, pad)
                return _ellipse_prism(v + t0 * u, (t1 - t0) * u, u1, a, u2, b)
            return _ellipse_prism(v, h, u1, a, u2, b)
        # rhp / hex
        r = np.array(p[6:9])
        if len(p) >= 15:
            s_, t_ = np.array(p[9:12]), np.array(p[12:15])
        else:
            from mcnpcsg import rodrigues                # the evaluator's own
            s_, t_ = rodrigues(r, u, 60.0), rodrigues(r, u, 120.0)
        base, hh = v, h
        if H >= 1e6:
            t0, t1 = _span_along(B, v, u, pad)
            base, hh = v + t0 * u, (t1 - t0) * u
        return _prism(_hex_polygon(base, u, r, s_, t_), hh)
    if k in ("sq", "gq"):
        if k == "sq":
            A, Bq, C, D, Eq, F, G, x0, y0, z0 = p
            c0 = np.array([x0, y0, z0])
            Q = np.diag([A, Bq, C])
            g = 2 * np.array([D, Eq, F]) - 2 * Q @ c0
            K = G + c0 @ Q @ c0 - 2 * np.array([D, Eq, F]) @ c0
        else:
            A, Bq, C, D, Eq, F, G, H, J, K = p
            Q = np.array([[A, D / 2, F / 2], [D / 2, Bq, Eq / 2], [F / 2, Eq / 2, C]])
            g = np.array([G, H, J])
        return _quadric(Q, g, K, B, pad)
    raise _Unsupported(f"surface type {k.upper()} cannot be converted to CAD")


def _quadric(Q: np.ndarray, g: np.ndarray, K: float, B: np.ndarray, pad: float):
    """Negative side of x.Q.x + g.x + K inside box B, for the quadrics that occur in
    practice: sphere / ellipsoid, circular or elliptic cylinder, circular cone (both
    sheets).  Others (hyperboloids, paraboloids, elliptic cones) are reported."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_GTransform
    from OCP.gp import gp_GTrsf, gp_Mat, gp_XYZ
    lam, V = np.linalg.eigh(Q)
    big = float(np.max(np.abs(lam)))
    if big == 0:
        raise _Unsupported("GQ / SQ with no quadratic terms (use a plane)")
    null = np.abs(lam) < 1e-9 * big
    x0 = -0.5 * np.linalg.pinv(Q, rcond=1e-9) @ g
    if np.any(null) and np.max(np.abs(g @ V[:, null])) > 1e-9 * max(1.0, float(np.linalg.norm(g))):
        raise _Unsupported("paraboloid GQ / SQ")
    Kc = float(K + 0.5 * g @ x0)                 # value at the centre
    nz = ~null
    sgn = 1.0
    if np.all(lam[nz] < 0) or (Kc > 0 and np.sum(lam[nz] > 0) < np.sum(lam[nz] < 0)):
        lam, Kc, sgn = -lam, -Kc, -1.0           # same surface; inside/outside swap below
    pos, neg = lam > 1e-9 * big, lam < -1e-9 * big
    box = occ.make_box(B)

    def result(solid):                           # the region where the original form < 0
        return solid if sgn > 0 else _cut(box, solid)

    tol = 1e-9 * max(1.0, abs(Kc))
    if pos.sum() == 3 and Kc < 0:                # ellipsoid
        ax = np.sqrt(-Kc / lam)
        if np.ptp(ax) < 1e-12 * ax.max():
            return result(BRepPrimAPI_MakeSphere(gp_Pnt(*x0), float(ax[0])).Shape())
        M = V @ np.diag(ax)
        gt = gp_GTrsf()
        gt.SetVectorialPart(gp_Mat(*M[0], *M[1], *M[2]))
        gt.SetTranslationPart(gp_XYZ(*x0))
        unit = BRepPrimAPI_MakeSphere(gp_Pnt(0, 0, 0), 1.0).Shape()
        return result(BRepBuilderAPI_GTransform(unit, gt, True).Shape())
    if pos.sum() == 2 and null.sum() == 1 and Kc < 0:      # cylinder
        a = V[:, null][:, 0]
        i1, i2 = np.nonzero(pos)[0]
        r1, r2 = math.sqrt(-Kc / lam[i1]), math.sqrt(-Kc / lam[i2])
        if abs(r1 - r2) < 1e-12 * max(r1, r2):
            return result(_cylinder(x0, a, r1, B, pad))
        t0, t1 = _span_along(B, x0, a, pad)
        return result(_ellipse_prism(x0 + t0 * a, (t1 - t0) * a, V[:, i1], r1, V[:, i2], r2))
    if pos.sum() == 2 and neg.sum() == 1 and abs(Kc) <= tol:  # cone
        i1, i2 = np.nonzero(pos)[0]
        if abs(lam[i1] - lam[i2]) > 1e-9 * big:
            raise _Unsupported("elliptic cone GQ")
        a = V[:, neg][:, 0]
        t = math.sqrt(-lam[neg][0] / lam[i1])
        out = None
        for d in (a, -a):
            out = _fuse(out, _cone(x0, d, t, B, pad))
        return result(out)
    raise _Unsupported("GQ / SQ that is not a sphere, ellipsoid, cylinder or circular cone")


# --------------------------------------------------------------------------
# building cells
# --------------------------------------------------------------------------
class _Builder:
    def __init__(self, model):
        self.m = model
        self._box_cache: Dict[tuple, object] = {}

    def box(self, B: np.ndarray):
        key = tuple(np.round(B, 12))
        if key not in self._box_cache:
            self._box_cache[key] = occ.make_box(B)
        return self._box_cache[key]

    def inside(self, sid: int, facet: Optional[int], B: np.ndarray):
        s = self.m.surfaces.get(sid)
        if s is None:
            raise _Unsupported(f"surface {sid} is not defined")
        if not s.supported:
            raise _Unsupported(f"surface {sid}: {s.error}")
        if facet is not None and (s.facets is None or facet not in s.facets):
            raise _Unsupported(f"surface {sid} has no facet {facet}")
        if s.transform is not None:
            to_s = _Map(s.transform.A, s.transform.b)
            prim = _primitive(s, facet, _box_through(to_s, B))
            prim = to_s.inv().shape(prim)
        else:
            prim = _primitive(s, facet, B)
        return _common(prim, self.box(B))

    def region(self, node, B: np.ndarray, stack: Tuple[int, ...] = ()):
        t = node[0]
        if t == "ref":
            _, sign, sid, facet = node
            ins = self.inside(sid, facet, B)
            return ins if sign < 0 else _cut(self.box(B), ins)
        if t == "and":
            # intersect the "inside" operands first, then cut away the "outside" ones
            # (positive senses, complements): one Boolean each, no box-minus-x step
            ins = [x for x in node[1] if not self._is_outside(x)]
            outs = [x for x in node[1] if self._is_outside(x)]
            out = self.box(B)
            for x in sorted(ins, key=lambda x: 0 if x[0] == "ref" else 1):
                out = _common(out, self.region(x, B, stack))
                if out is None:
                    return None
            for x in outs:
                out = _cut(out, self._outside_of(x, B, stack))
                if out is None:
                    return None
            return out
        if t == "or":
            out = None
            for x in node[1]:
                out = _fuse(out, self.region(x, B, stack))
            return out
        if t == "not":
            inner = node[1]
            if inner[0] == "cell":
                cid = inner[1]
                if cid in stack:
                    raise _Unsupported(f"cell {cid} complements itself")
                c = self.m.cells.get(cid)
                if c is None:
                    raise _Unsupported(f"cell {cid} is not defined")
                return _cut(self.box(B), self.cell_region(c, B, stack))
            return _cut(self.box(B), self.region(inner, B, stack))
        raise _Unsupported(f"unexpected geometry node {t}")

    @staticmethod
    def _is_outside(x) -> bool:
        return (x[0] == "ref" and x[1] > 0) or x[0] == "not"

    def _outside_of(self, x, B, stack):
        """For a positive-sense reference or a complement: the region it excludes."""
        if x[0] == "ref":
            return self.inside(x[2], x[3], B)
        inner = x[1]
        if inner[0] == "cell":
            c = self.m.cells.get(inner[1])
            if c is None:
                raise _Unsupported(f"cell {inner[1]} is not defined")
            if inner[1] in stack:
                raise _Unsupported(f"cell {inner[1]} complements itself")
            return self.cell_region(c, B, stack)
        return self.region(inner, B, stack)

    def cell_region(self, cell, B: np.ndarray, stack: Tuple[int, ...] = ()):
        """The cell's own region (with its TRCL) inside box B, in its universe's coordinates."""
        if cell.error or cell.ast is None:
            raise _Unsupported(f"cell {cell.id}: {cell.error}")
        if cell.trcl is None:
            return self.region(cell.ast, B, stack + (cell.id,))
        to_aux = _Map(cell.trcl.A, cell.trcl.b)
        r = self.region(cell.ast, _box_through(to_aux, B), stack + (cell.id,))
        return _common(to_aux.inv().shape(r), self.box(B))


def _bbox_or(B, s) -> np.ndarray:
    try:
        return occ.bbox(s)
    except Exception:                                       # noqa: BLE001
        return B


class _Walker:
    """Flatten universes: lists of (path, cell, shape) in a given frame."""

    def __init__(self, model, builder: _Builder, opts: CadOptions, skipped: Dict[int, str],
                 warnings: List[str]):
        self.m, self.b, self.opts = model, builder, opts
        self.skipped, self.warnings = skipped, warnings
        self._lattice_cache: Dict[tuple, list] = {}
        self.count = 0

    def universe(self, u: int, clip, to_frame: _Map, depth: int, top: bool = False) -> list:
        """Cells of universe u clipped to ``clip`` (a shape in the target frame);
        ``to_frame`` maps universe-u coordinates to that frame."""
        if depth > 64:
            raise RuntimeError("universe nesting deeper than 64 levels")
        out = []
        Bf = occ.bbox(clip)
        Bu = _box_through(to_frame.inv(), Bf)
        for cell in self.m.universes.get(u, []):
            if top and cell.dead and not self.opts.include_dead:
                continue
            if top and self.opts.progress:
                self.opts.progress(f"cell {cell.id}")
            try:
                if cell.lattice is not None:
                    out += self.lattice(cell, clip, to_frame, depth)
                    continue
                r = self.b.cell_region(cell, Bu)
                piece = _common(to_frame.shape(r), clip)
            except _Unsupported as e:
                self.skipped.setdefault(cell.id, str(e))
                continue
            if piece is None:
                continue
            if cell.is_filled:
                v, T = cell.fill_spec.entries[0]
                m = to_frame
                if cell.trcl is not None:
                    m = _Map.inverse_of(cell.trcl).then(m)
                if T is not None:
                    m = _Map.inverse_of(T).then(m)
                if v == 0 or v == cell.universe or v not in self.m.universes:
                    self.skipped.setdefault(cell.id, f"cell {cell.id}: universe {v} not found")
                    continue
                out += [(((cell.id, None),) + path, c, s) for path, c, s in
                        self.universe(v, piece, m, depth + 1)]
            else:
                if not self.opts.include_void and cell.mat == 0:
                    continue
                out.append((((cell.id, None),), cell, piece))
                self.count += 1
                if self.count > self.opts.max_solids:
                    raise TooManySolids(self.count, self.opts.max_solids)
        return out

    def _filled(self, cell, v, T, e0, depth) -> list:
        """What fills one element with universe v (transformation T): built once."""
        key = (cell.id, v, id(T))
        if key not in self._lattice_cache:
            m = _Map.identity() if T is None else _Map.inverse_of(T)
            self._lattice_cache[key] = self.universe(v, e0, m, depth + 1)
        return self._lattice_cache[key]

    def _check(self, cell, spec, rng, e0, depth) -> None:
        """Stop before building a lattice whose solids would pass ``max_solids``: its
        elements in index range ``rng`` (those meeting the container's box: an upper bound)
        times the solids filling each."""
        axes = [np.arange(a, b + 1) for a, b in rng]
        I, J, K = np.meshgrid(*axes, indexing="ij")
        ents = np.asarray(spec.index(I, J, K)).ravel()
        ents, n = np.unique(ents[ents >= 0], return_counts=True)
        est = 0
        for e, c in zip(ents, n):
            v, T = spec.entries[int(e)]
            if v == 0 or v == cell.universe or v not in self.m.universes:
                est += int(c)
            else:
                est += int(c) * len(self._filled(cell, v, T, e0, depth))
        if self.count + est > self.opts.max_solids:
            raise TooManySolids(self.count + est, self.opts.max_solids)

    def lattice(self, cell, clip, to_frame: _Map, depth: int) -> list:
        lat, spec = cell.lattice, cell.fill_spec
        lat_to_u = _Map.identity() if cell.trcl is None else _Map.inverse_of(cell.trcl)
        lat_to_f = lat_to_u.then(to_frame)
        Bf = occ.bbox(clip)
        Bl = _box_through(lat_to_f.inv(), Bf)           # the container, in lattice coordinates
        V = np.asarray(lat.vectors, float)               # rows: +1 in i, j, k
        # element index range that can meet the container
        live = [q for q in range(3) if np.linalg.norm(V[q]) > 0]
        rng = [(0, 0)] * 3
        if live:
            basis = np.array([V[q] for q in live]).T
            coef = np.linalg.lstsq(basis, (_corners(Bl)).T, rcond=None)[0]
            for qi, q in enumerate(live):
                rng[q] = (int(math.floor(coef[qi].min())) - 1, int(math.ceil(coef[qi].max())) + 1)
        if spec.is_array:
            rng = [(max(a, r0), min(b, r1)) for (a, b), (r0, r1) in zip(rng, spec.ranges)]
        # element [0,0,0] in lattice coordinates, in a box that every element's share of
        # the container fits in once moved back to the origin
        reach = sum(np.abs(V[q]) * max(abs(rng[q][0]), abs(rng[q][1])) for q in range(3))
        Be = Bl.copy()
        Be[0::2] -= reach
        Be[1::2] += reach
        e0 = self.b.region(cell.ast, Be, (cell.id,))
        if e0 is None:
            return []
        v0 = occ.volume(e0)
        self._check(cell, spec, rng, e0, depth)
        out = []
        for k in range(rng[2][0], rng[2][1] + 1):
            for j in range(rng[1][0], rng[1][1] + 1):
                for i in range(rng[0][0], rng[0][1] + 1):
                    ent = int(spec.index(np.array(i), np.array(j), np.array(k)))
                    if ent < 0:
                        continue
                    v, T = spec.entries[ent]
                    w = V.T @ np.array([i, j, k], float)
                    place = _Map.shift(w).then(lat_to_f)
                    elem = place.shape(e0)
                    piece = _common(elem, clip)
                    if piece is None:
                        continue
                    full = abs(occ.volume(piece) - v0) <= 1e-7 * v0
                    here = ((cell.id, (i, j, k)),)
                    if v == 0 or v == cell.universe:
                        out.append((here, cell, piece))
                        continue
                    if v not in self.m.universes:
                        self.skipped.setdefault(cell.id, f"lattice {cell.id}: universe {v} not found")
                        continue
                    for path, c, s in self._filled(cell, v, T, e0, depth):
                        s2 = place.shape(s)
                        if not full:
                            s2 = _common(s2, clip)
                            if s2 is None:
                                continue
                        out.append((here + path, c, s2))
                        self.count += 1
                    if self.count > self.opts.max_solids:
                        raise TooManySolids(self.count, self.opts.max_solids)
        return out


# --------------------------------------------------------------------------
# names, colours
# --------------------------------------------------------------------------
_CELL_START = re.compile(r"^ {0,4}(\d+)\s")


def _cell_comments(text: str) -> Dict[int, str]:
    """The first ``$`` comment on each cell card (cell block only)."""
    from mcnpcsg import split_input              # the evaluator's block splitting
    try:
        _, cells, _, _ = split_input(text)
    except Exception:                           # noqa: BLE001
        return {}
    out: Dict[int, str] = {}
    cur = None
    for _, raw in cells:
        if re.match(r"^ {0,4}[cC](\s|$)", raw):
            continue
        m = _CELL_START.match(raw)
        if m and not raw.startswith("     "):
            cur = int(m.group(1))
        if cur is not None and "$" in raw and cur not in out:
            c = raw.split("$", 1)[1].strip()
            if c:
                out[cur] = c
    return out


def _material_colors(mats: Sequence[int]) -> Dict[int, Tuple[float, float, float]]:
    pal = ["#2a6fdb", "#e0612f", "#2e9e5b", "#c9405f", "#8a5cd6", "#c29a12", "#1f9bb0", "#6b7a8f"]
    out = {}
    for i, m in enumerate(mats):
        if m == 0:
            out[m] = (0.85, 0.85, 0.85)
            continue
        h = pal[i % len(pal)]
        out[m] = tuple(int(h[k:k + 2], 16) / 255 for k in (1, 3, 5))
    return out


def _name(cell, comments: Dict[int, str], path) -> str:
    base = comments.get(cell.id) or f"cell {cell.id}"
    outer = [f"{c}{'' if ijk is None else '[' + ','.join(map(str, ijk)) + ']'}" for c, ijk in path[:-1]]
    return base if not outer else f"{base} (in {' < '.join(reversed(outer))})"


# --------------------------------------------------------------------------
# verification
# --------------------------------------------------------------------------
def _verify(model, res: CadResult, opts: CadOptions) -> Dict[str, object]:
    """Random points: (1) every real-world cell that is not filled, point by point
    against the evaluator's own region of that cell; (2) the whole model: the cell
    the evaluator finds at a point (through all fills) against the solid there."""
    from . import csg
    rng = np.random.default_rng(opts.seed)
    B = res.bounds
    P = B[0::2] + rng.random((opts.verify, 3)) * (B[1::2] - B[0::2])
    got = np.full(P.shape[0], -9, np.int64)             # -9: in no solid
    many = np.zeros(P.shape[0], bool)
    per_cell: Dict[int, int] = {}
    for s in res.solids:
        bb = occ.bbox(s.shape)
        sel = np.all((P >= bb[0::2] - 1e-9) & (P <= bb[1::2] + 1e-9), axis=1)
        st = np.zeros(P.shape[0], np.int8)
        if sel.any():
            st[sel] = occ.Classifier(s.shape).states(P[sel])
        idx = np.nonzero(st == 1)[0]
        many[idx[got[idx] != -9]] = True
        got[idx] = s.cell
        if len(s.path) == 1:
            want = csg.cell_inside(model, s.cell, P)
            # a point "on" the boundary counts as a miss: random points practically never
            # are, so many of them means the solid cannot be classified (a broken solid)
            per_cell[s.cell] = int(np.count_nonzero(want != (st == 1)))
    want = csg.classify(model, P)
    deck_overlap = want == csg.OVERLAP
    dead = {c.id for c in model.cells.values() if c.dead and not opts.include_dead}
    left_out = set(res.skipped) | dead
    if not opts.include_void:
        left_out |= {c.id for c in model.cells.values() if c.mat == 0}
    expect = np.where(np.isin(want, list(left_out)) | (want < 0), -9, want)
    bad = ((got != expect) | many) & ~deck_overlap
    return {"points": int(P.shape[0]), "mismatch": int(bad.sum()),
            "cell_mismatch": int(sum(per_cell.values())),
            "worst_cells": sorted(((n, c) for c, n in per_cell.items() if n), reverse=True)[:5],
            "deck_overlap_points": int(deck_overlap.sum()), "backend": csg.backend}


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------
def csg_to_cad(source: Union[str, object], out: Optional[str] = None,
               options: Optional[CadOptions] = None) -> CadResult:
    """MCNP deck (path, text or parsed model) -> CadResult; ``out`` writes STEP (mm)."""
    from . import csg
    opts = options or CadOptions()
    occ.silence()
    text = None
    if isinstance(source, str):
        if "\n" in source:
            text = source
        else:
            with open(source, errors="replace") as fh:
                text = fh.read()
        model = csg.MCNPModel.from_string(text)
    else:
        model = source
    comments = _cell_comments(text) if text else {}
    B = np.asarray(opts.bounds if opts.bounds is not None else model.guess_bounds(pad=0.02), float)
    builder = _Builder(model)
    res = CadResult([], B)
    walker = _Walker(model, builder, opts, res.skipped, res.warnings)
    items = walker.universe(0, builder.box(B), _Map.identity(), 0, top=True)
    for path, cell, shape in items:
        s = _unify(shape) if opts.unify else shape
        res.solids.append(CadSolid(_name(cell, comments, path), cell.id, cell.mat, cell.density,
                                   path, s, occ.volume(s)))
    for cid, why in sorted(res.skipped.items()):
        res.warnings.append(f"cell {cid} not converted: {why}")
    if opts.verify:
        res.report = _verify(model, res, opts)
    if out:
        res.write_step(out)
    return res
