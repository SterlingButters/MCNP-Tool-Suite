"""
Ray tracing of an MCNP deck's CSG geometry (the same cells ``mcnpviz.csg`` evaluates).

Nothing is meshed and nothing is flattened: each ray is tracked from cell to cell the way
a particle is, through FILLs, lattices (LAT=1 / LAT=2), TRCL and surface transformations,
and stops at the first cell that is drawn.  The cost follows the picture size and the
number of boundaries a ray crosses, not the number of pins in the model.

    tr = Tracer(model)                         # model: csg.MCNPModel
    tr.locate(x, y, z)                         # innermost cell id at a point (or csg.GAP)
    tr.segments(origin, direction, tmax)       # (t0, t1, cell id, instance) along one ray
    fr = tr.render(camera, width, height, box=(lo, hi), planes=[(n, d), ...],
                   visible=..., hide=...)      # Frame: per pixel depth, cell, surface, normal

    img = shade(fr, colours)                   # Shaded: colour, depth and kind per pixel
    png_rgb(img.rgb)                           # PNG bytes (no extra dependency)

How it works
------------
* ``compile``: every surface piece becomes one of four primitives, written in its
  universe's own coordinates (surface TR and the TRCL of the cell that uses it folded in):
  plane, general quadric (spheres, cylinders, two-sheet cones, SQ, GQ, elliptical
  cylinders), one-sheet cone (K* with the +-1 entry, TRC) and torus.  A cell is a postfix
  program over "this primitive's positive side" with AND / OR / NOT; ``#n`` is inlined.
* ``_locate``: from the real world down: find the cell of the current universe that holds
  the point, note the distance along the ray to each of its surfaces, move the point into
  the universe that fills it (or into the lattice element, by index arithmetic), repeat.
  The nearest of the noted distances is where anything can change; the ray jumps there
  (plus a hair) and is located again from the top.  That is all there is to the tracking.
* The kernel is numba (``nogil``); rows are traced in a thread pool.  Without numba the
  same code runs as plain Python: correct, but only usable for a handful of rays.

Showing the picture is ``mcnpviz.rtview``'s job: it is drawn into the dash-vtk View's own
WebGL canvas, depth-tested per pixel against whatever vtk.js drew.
"""
from __future__ import annotations

import math
import os
import struct
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from . import csg

try:                                                    # pragma: no cover - import guard
    from numba import njit
    HAVE_NUMBA = True
except Exception:                                       # noqa: BLE001 - numba is optional
    HAVE_NUMBA = False

    def njit(*args, **kw):                              # type: ignore[misc]
        if args and callable(args[0]):
            return args[0]
        return lambda f: f

INF = 1.0e300
MAXLEV = 32                    # universe nesting the kernel follows
P_PLANE, P_QUAD, P_CONE, P_TORUS = 0, 1, 2, 3
T_AND, T_OR, T_NOT = -1, -2, -3
# cinfo columns
C_PROG, C_NPROG, C_SURF, C_NSURF, C_FILL, C_TR, C_FILLU, C_FILLTR, C_UNIV, C_BAD = range(10)
FILL_NONE, FILL_UNIVERSE, FILL_LATTICE = 0, 1, 2
ENT_OWN, ENT_MISSING = -1, -2
# lati columns
L_KIND, L_NPL, L_NDIM, L_AXIAL, L_ARRAY, L_I0, L_I1, L_J0, L_J1, L_K0, L_K1, L_ENT = range(12)
# latf offsets
F_U, F_C, F_VEC, F_NRM, F_LOW, F_WID, F_CEN, F_INV, F_AXN, F_AXLO, F_AXW, F_TOL, F_SIZE = (
    0, 24, 32, 41, 50, 53, 56, 59, 68, 71, 72, 73, 74)
# surface codes of a hit (Frame.code): >= 0 primitive; CODE_PLANE - k: entered through the
# k-th clip plane (the box faces, then the cut planes); CODE_LATTICE - n: a lattice face
CODE_NONE, CODE_PLANE, CODE_LATTICE = -1, -2, -1000


# =============================================================================== primitives
def _plane(n, d):
    q = np.zeros(10)
    q[:3], q[3] = n, d
    return P_PLANE, q


def _quadric(Q, g, k):
    """x^T Q x + g . x + k  (Q symmetric) as the ten GQ coefficients."""
    Q = np.asarray(Q, float)
    return P_QUAD, np.array([Q[0, 0], Q[1, 1], Q[2, 2], 2 * Q[0, 1], 2 * Q[1, 2], 2 * Q[0, 2],
                             g[0], g[1], g[2], k], float)


def _quad_parts(q):
    A, B, C, D, E, F, G, H, J, K = q
    return (np.array([[A, D / 2, F / 2], [D / 2, B, E / 2], [F / 2, E / 2, C]]),
            np.array([G, H, J]), K)


def _round_about(v, u, r2):
    """|x - v|^2 - ((x - v) . u)^2 - r2: a circular cylinder about the line (v, u)."""
    v, u = np.asarray(v, float), np.asarray(u, float)
    Q = np.eye(3) - np.outer(u, u)
    return _quadric(Q, -2 * Q @ v, float(v @ Q @ v) - r2)


def _cone1(v, u, r0, k):
    q = np.zeros(10)
    q[:3], q[3:6], q[6], q[7] = v, u, r0, k
    return P_CONE, q


def _torus(c, u, A, B, C):
    q = np.zeros(10)
    q[:3], q[3:6], q[6], q[7], q[8] = c, u, A, B, C
    return P_TORUS, q


def _axis(i):
    e = np.zeros(3)
    e[i] = 1.0
    return e


def surface_pieces(kind: str, p: Sequence[float]) -> List[Tuple[int, np.ndarray]]:
    """The primitives of a surface, in ``csg.build_surface``'s piece order and with its signs
    (piece > 0 is the positive sense; a macrobody's pieces are positive outside)."""
    AX = "xyz"
    p = [float(v) for v in p]
    if kind in ("px", "py", "pz"):
        return [_plane(_axis(AX.index(kind[1])), p[0])]
    if kind == "p":
        return [_plane(p[:3], p[3])]
    if kind in ("so", "s", "sx", "sy", "sz", "sph"):
        if kind == "so":
            c, r = np.zeros(3), p[0]
        elif kind in ("s", "sph"):
            c, r = np.array(p[:3]), p[3]
        else:
            c, r = _axis(AX.index(kind[1])) * p[0], p[1]
        return [_quadric(np.eye(3), -2 * c, float(c @ c) - r * r)]
    if kind in ("cx", "cy", "cz", "c/x", "c/y", "c/z"):
        ax = AX.index(kind[-1])
        t1, t2 = [i for i in range(3) if i != ax]
        v = np.zeros(3)
        if "/" in kind:
            v[t1], v[t2], r = p[0], p[1], p[2]
        else:
            r = p[0]
        return [_round_about(v, _axis(ax), r * r)]
    if kind in ("kx", "ky", "kz", "k/x", "k/y", "k/z"):
        ax = AX.index(kind[-1])
        if "/" in kind:
            apex, t2, sheet = np.array(p[:3]), p[3], (p[4] if len(p) == 5 else 0.0)
        else:
            apex, t2, sheet = _axis(ax) * p[0], p[1], (p[2] if len(p) == 3 else 0.0)
        u = _axis(ax)
        if sheet:
            return [_cone1(apex, u, 0.0, (1.0 if sheet > 0 else -1.0) * math.sqrt(t2))]
        Q = np.eye(3) - (1.0 + t2) * np.outer(u, u)
        return [_quadric(Q, -2 * Q @ apex, float(apex @ Q @ apex))]
    if kind == "sq":
        A, B, C, D, E, F, G, x0, y0, z0 = p
        Q, c, lin = np.diag([A, B, C]), np.array([x0, y0, z0]), np.array([D, E, F])
        return [_quadric(Q, -2 * Q @ c + 2 * lin, float(c @ Q @ c) - 2 * float(lin @ c) + G)]
    if kind == "gq":
        return [(P_QUAD, np.array(p, float))]
    if kind in ("tx", "ty", "tz"):
        return [_torus(p[:3], _axis(AX.index(kind[1])), p[3], p[4], p[5])]
    if kind == "rpp":
        x0, x1, y0, y1, z0, z1 = p
        return [_plane(_axis(0), x1), _plane(-_axis(0), -x0), _plane(_axis(1), y1),
                _plane(-_axis(1), -y0), _plane(_axis(2), z1), _plane(-_axis(2), -z0)]
    if kind in ("rcc", "trc", "rec", "rhp", "hex"):
        v, h = np.array(p[0:3]), np.array(p[3:6])
        H = float(np.linalg.norm(h))
        u = h / H
        ends = [_plane(u, float(u @ v) + H), _plane(-u, -float(u @ v))]
        if kind == "rcc":
            return [_round_about(v, u, p[6] ** 2)] + ends
        if kind == "trc":
            return [_cone1(v, u, p[6], (p[7] - p[6]) / H)] + ends
        if kind == "rec":
            v1 = np.array(p[6:9])
            a = float(np.linalg.norm(v1))
            v1h = v1 / a
            if len(p) == 12:
                v2 = np.array(p[9:12])
                b = float(np.linalg.norm(v2))
                v2h = v2 / b if b else v2
            else:
                b, v2h = abs(p[9]), np.cross(u, v1h)
            Q = np.outer(v1h, v1h) / (a * a) + np.outer(v2h, v2h) / (b * b)
            return [_quadric(Q, -2 * Q @ v, float(v @ Q @ v) - 1.0)] + ends
        r = np.array(p[6:9])
        if len(p) == 15:
            s, t = np.array(p[9:12]), np.array(p[12:15])
        else:
            s, t = csg.rodrigues(r, u, 60.0), csg.rodrigues(r, u, 120.0)
        out = []
        for w in (r, s, t):
            a = float(np.linalg.norm(w))
            wh = w / a
            out += [_plane(wh, float(wh @ v) + a), _plane(-wh, -float(wh @ v) + a)]
        return out + (ends if H < 1e6 else [])
    if kind == "box":
        v = np.array(p[0:3])
        Minv = np.linalg.inv(np.array([p[3:6], p[6:9], p[9:12]], float).T)
        out = []
        for i in range(3):
            out += [_plane(Minv[i], float(Minv[i] @ v) + 1.0), _plane(-Minv[i], -float(Minv[i] @ v))]
        return out
    raise csg.Unsupported(f"surface type '{kind}' cannot be ray traced")


def transform_piece(kind: int, q: np.ndarray, A: np.ndarray, b: np.ndarray):
    """The primitive seen from main coordinates x, when it is defined in x' = A x + b."""
    if kind == P_PLANE:
        n = q[:3]
        return _plane(A.T @ n, q[3] - float(n @ b))
    if kind == P_QUAD:
        Q, g, k = _quad_parts(q)
        return _quadric(A.T @ Q @ A, A.T @ (2 * Q @ b + g), float(b @ Q @ b + g @ b) + k)
    out = q.copy()
    out[:3] = A.T @ (q[:3] - b)
    out[3:6] = A.T @ q[3:6]
    return kind, out


def _compose(inner, outer):
    """x -> inner(outer(x)) for transforms given as (A, b) or None."""
    if inner is None:
        return outer
    if outer is None:
        return inner
    return inner[0] @ outer[0], inner[0] @ outer[1] + inner[1]


def _ab(T):
    return None if T is None else (np.asarray(T.A, float), np.asarray(T.b, float))


# =============================================================================== compile
class Compiled:
    """The model as flat arrays (see the column constants at the top of the module)."""

    def arrays(self):
        return (self.ptype, self.pdata, self.cinfo, self.prog, self.csurf, self.ustart,
                self.ulen, self.ucells, self.trA, self.trb, self.trrot, self.lati, self.latf,
                self.ent_univ, self.ent_tr)


def compile_model(model: "csg.MCNPModel") -> Compiled:
    """A deck's geometry as flat arrays for the ray-tracing kernel: surfaces, cells as postfix
    programs, universes and lattices."""
    out = Compiled()
    ptype: List[int] = []
    pdata: List[np.ndarray] = []
    psrc: List[Tuple[int, int]] = []
    pkey: Dict[tuple, int] = {}
    pieces: Dict[int, List[Tuple[int, np.ndarray]]] = {}
    trs: List[Tuple[np.ndarray, np.ndarray]] = []
    trkey: Dict[int, int] = {}
    skipped: Dict[int, str] = {}
    depth = [1]

    def surface(sid):
        s = model.surfaces.get(sid)
        if s is None:
            raise csg.Unsupported(f"surface {sid} is not defined")
        if not s.supported:
            raise csg.Unsupported(f"surface {sid}: {s.error}")
        if sid not in pieces:
            pieces[sid] = surface_pieces(s.kind, s.params)
            if len(pieces[sid]) != len(s.pieces):
                raise csg.Unsupported(f"surface {sid}: {s.kind.upper()} pieces do not match")
        return s

    def prim(s, k, T):
        kind, q = pieces[s.id][k]
        full = _compose(_ab(s.transform), T)
        if full is not None:
            kind, q = transform_piece(kind, q, full[0], full[1])
        key = (kind,) + tuple(np.round(q, 12).tolist())
        i = pkey.get(key)
        if i is None:
            i = pkey[key] = len(ptype)
            ptype.append(kind)
            pdata.append(q)
            psrc.append((s.id, k + 1 if s.facets else 0))
        return i

    def emit(node, T, stack):
        t = node[0]
        if t == "ref":
            _, sign, sid, facet = node
            s = surface(sid)
            if not s.macro:
                if facet is not None:
                    raise csg.Unsupported(f"surface {sid} is not a macrobody, so '.{facet}' "
                                           "is invalid")
                toks = [prim(s, 0, T)]
            elif facet is None:
                toks = []
                for k in range(len(s.pieces)):
                    toks.append(prim(s, k, T))
                    if k:
                        toks.append(T_OR)
            else:
                if s.facets is None or facet not in s.facets:
                    raise csg.Unsupported(csg.facet_error(s, sid, facet))
                toks = [prim(s, facet - 1, T)]
            return toks + ([T_NOT] if sign < 0 else [])
        if t in ("and", "or"):
            toks = []
            for i, child in enumerate(node[1]):
                toks += emit(child, T, stack)
                if i:
                    toks.append(T_AND if t == "and" else T_OR)
            return toks
        if t == "not":
            return emit(node[1], T, stack) + [T_NOT]
        if t == "cell":
            cid = node[1]
            if cid in stack:
                raise csg.Unsupported(f"cell {cid} is complemented inside its own definition")
            other = model.cells.get(cid)
            if other is None:
                raise csg.Unsupported(f"complement of undefined cell {cid}")
            if other.error or other.ast is None:
                raise csg.Unsupported(f"cell {cid}: {other.error}")
            return emit(other.ast, _compose(_ab(other.trcl), T), stack + (cid,))
        raise AssertionError(f"bad node {t}")

    def transform(T) -> int:
        if T is None:
            return -1
        i = trkey.get(id(T))
        if i is None:
            i = trkey[id(T)] = len(trs)
            trs.append(_ab(T))
        return i

    cells = list(model.cells.values())
    cindex = {c.id: i for i, c in enumerate(cells)}
    uids = list(model.universes)
    uindex = {u: i for i, u in enumerate(uids)}
    cinfo = np.zeros((max(len(cells), 1), 10), np.int32)
    cinfo[:, C_TR] = cinfo[:, C_FILLTR] = -1
    prog: List[int] = []
    csurf: List[int] = []
    lati: List[List[int]] = []
    latf: List[np.ndarray] = []
    ent_univ: List[int] = []
    ent_tr: List[int] = []
    for ci, c in enumerate(cells):
        row = cinfo[ci]
        row[C_UNIV] = uindex[c.universe]
        if c.error or c.ast is None:
            row[C_BAD] = 1
            skipped[c.id] = f"cell {c.id}: {c.error}"
            continue
        if c.lattice is None:
            try:
                toks = emit(c.ast, _ab(c.trcl), (c.id,))
            except csg.Unsupported as e:
                row[C_BAD] = 1
                skipped[c.id] = str(e)
                continue
            d = m = 0
            for tk in toks:
                d += 1 if tk >= 0 else (-1 if tk in (T_AND, T_OR) else 0)
                m = max(m, d)
            depth[0] = max(depth[0], m)
            row[C_PROG], row[C_NPROG] = len(prog), len(toks)
            prog += toks
            uniq = sorted({tk for tk in toks if tk >= 0})
            row[C_SURF], row[C_NSURF] = len(csurf), len(uniq)
            csurf += uniq
        if c.fill_spec is None:
            continue
        if c.trcl is not None:                               # contents move with the cell
            row[C_TR] = transform(c.trcl)
        if c.lattice is None:
            v, T = c.fill_spec.entries[0]
            row[C_FILL], row[C_FILLU], row[C_FILLTR] = FILL_UNIVERSE, uindex[v], transform(T)
            continue
        lat, spec = c.lattice, c.fill_spec
        f = np.zeros(F_SIZE)
        n = len(lat.C)
        f[F_U:F_U + 3 * n] = np.asarray(lat.U, float).reshape(-1)
        f[F_C:F_C + n] = lat.C
        f[F_VEC:F_VEC + 9] = np.asarray(lat.vectors, float).reshape(-1)
        f[F_TOL] = lat.tol
        li = [0] * 12
        li[L_KIND], li[L_NPL] = lat.kind, n
        if lat.kind == 1:
            nd = len(lat.normals)
            li[L_NDIM] = nd
            f[F_NRM:F_NRM + 3 * nd] = np.asarray(lat.normals, float).reshape(-1)
            f[F_LOW:F_LOW + nd] = lat.lows
            f[F_WID:F_WID + nd] = lat.widths
        else:
            f[F_CEN:F_CEN + 3] = lat.center
            f[F_INV:F_INV + 9] = np.asarray(lat._inv, float).reshape(-1)
            if lat.axial is not None:
                li[L_AXIAL] = 1
                f[F_AXN:F_AXN + 3], f[F_AXLO], f[F_AXW] = lat.axial
        if spec.ranges is not None:
            li[L_ARRAY] = 1
            (li[L_I0], li[L_I1]), (li[L_J0], li[L_J1]), (li[L_K0], li[L_K1]) = spec.ranges
        li[L_ENT] = len(ent_univ)
        for v, T in spec.entries:
            ent_univ.append(ENT_OWN if v in (0, c.universe) else
                            (uindex[v] if v in model.universes else ENT_MISSING))
            ent_tr.append(transform(T))
        row[C_FILL], row[C_FILLU] = FILL_LATTICE, len(lati)
        lati.append(li)
        latf.append(f)

    out.cells, out.cindex, out.uids, out.uindex = cells, cindex, uids, uindex
    out.cid = np.array([c.id for c in cells], np.int64)
    out.ptype = np.array(ptype or [0], np.int32)
    out.pdata = np.array(pdata, float).reshape(-1, 10) if pdata else np.zeros((1, 10))
    out.psrc = psrc
    out.cinfo = cinfo
    out.prog = np.array(prog or [0], np.int32)
    out.csurf = np.array(csurf or [0], np.int32)
    ustart, ulen, ucells = [], [], []
    for u in uids:
        ustart.append(len(ucells))
        members = [cindex[c.id] for c in model.universes[u]]
        ulen.append(len(members))
        ucells += members
    out.ustart = np.array(ustart, np.int32)
    out.ulen = np.array(ulen, np.int32)
    out.ucells = np.array(ucells or [0], np.int32)
    out.trA = np.array([t[0] for t in trs], float).reshape(-1, 3, 3) if trs else np.zeros((1, 3, 3))
    out.trb = np.array([t[1] for t in trs], float).reshape(-1, 3) if trs else np.zeros((1, 3))
    out.trrot = np.array([0 if np.allclose(t[0], np.eye(3), atol=1e-14) else 1 for t in trs]
                         or [0], np.int32)
    out.lati = np.array(lati or [[0] * 12], np.int32)
    out.latf = np.array(latf, float).reshape(-1, F_SIZE) if latf else np.zeros((1, F_SIZE))
    out.ent_univ = np.array(ent_univ or [0], np.int32)
    out.ent_tr = np.array(ent_tr or [-1], np.int32)
    out.root = uindex[0]
    out.stack = depth[0] + 4
    out.skipped = skipped
    return out


# =============================================================================== kernel
@njit(cache=True, nogil=True)
def _pval(kind, q, x, y, z):
    """Sense function of a primitive (> 0: positive side)."""
    if kind == 0:
        return q[0] * x + q[1] * y + q[2] * z - q[3]
    if kind == 1:
        return (q[0] * x * x + q[1] * y * y + q[2] * z * z + q[3] * x * y + q[4] * y * z
                + q[5] * z * x + q[6] * x + q[7] * y + q[8] * z + q[9])
    wx, wy, wz = x - q[0], y - q[1], z - q[2]
    a = wx * q[3] + wy * q[4] + wz * q[5]
    r2 = wx * wx + wy * wy + wz * wz - a * a
    rad = math.sqrt(r2) if r2 > 0.0 else 0.0
    if kind == 2:
        return rad - (q[6] + q[7] * a)
    return (a / q[7]) ** 2 + ((rad - q[6]) / q[8]) ** 2 - 1.0


@njit(cache=True, nogil=True)
def _pgrad(kind, q, x, y, z):
    """Gradient of the sense function (not normalised)."""
    if kind == 0:
        return q[0], q[1], q[2]
    if kind == 1:
        return (2 * q[0] * x + q[3] * y + q[5] * z + q[6],
                2 * q[1] * y + q[3] * x + q[4] * z + q[7],
                2 * q[2] * z + q[4] * y + q[5] * x + q[8])
    wx, wy, wz = x - q[0], y - q[1], z - q[2]
    a = wx * q[3] + wy * q[4] + wz * q[5]
    px, py, pz = wx - a * q[3], wy - a * q[4], wz - a * q[5]
    rad = math.sqrt(px * px + py * py + pz * pz)
    if rad > 1e-300:
        px, py, pz = px / rad, py / rad, pz / rad
    if kind == 2:
        return px - q[7] * q[3], py - q[7] * q[4], pz - q[7] * q[5]
    ca = 2.0 * a / (q[7] * q[7])
    cr = 2.0 * (rad - q[6]) / (q[8] * q[8])
    return ca * q[3] + cr * px, ca * q[4] + cr * py, ca * q[5] + cr * pz


@njit(cache=True, nogil=True)
def _roots2(a, b, c):
    """Real roots of a t^2 + b t + c, ascending: (count, t1, t2)."""
    if a == 0.0:
        if b == 0.0:
            return 0, INF, INF
        return 1, -c / b, INF
    disc = b * b - 4.0 * a * c
    if disc < 0.0:
        return 0, INF, INF
    s = math.sqrt(disc)
    qq = -0.5 * (b + s) if b >= 0.0 else -0.5 * (b - s)
    t1 = qq / a
    t2 = c / qq if qq != 0.0 else t1
    if t1 > t2:
        t1, t2 = t2, t1
    return 2, t1, t2


@njit(cache=True, nogil=True)
def _phit(kind, q, ox, oy, oz, dx, dy, dz):
    """Smallest t > 0 where the ray o + t d meets the primitive (INF: never)."""
    if kind == 0:
        s = q[0] * dx + q[1] * dy + q[2] * dz
        if s == 0.0:
            return INF
        t = (q[3] - (q[0] * ox + q[1] * oy + q[2] * oz)) / s
        return t if t > 0.0 else INF
    if kind == 1:
        a = (q[0] * dx * dx + q[1] * dy * dy + q[2] * dz * dz + q[3] * dx * dy
             + q[4] * dy * dz + q[5] * dz * dx)
        b = (2.0 * (q[0] * ox * dx + q[1] * oy * dy + q[2] * oz * dz)
             + q[3] * (ox * dy + oy * dx) + q[4] * (oy * dz + oz * dy)
             + q[5] * (oz * dx + ox * dz) + q[6] * dx + q[7] * dy + q[8] * dz)
        c = (q[0] * ox * ox + q[1] * oy * oy + q[2] * oz * oz + q[3] * ox * oy
             + q[4] * oy * oz + q[5] * oz * ox + q[6] * ox + q[7] * oy + q[8] * oz + q[9])
        n, t1, t2 = _roots2(a, b, c)
        if n >= 1 and t1 > 0.0:
            return t1
        if n == 2 and t2 > 0.0:
            return t2
        return INF
    wx, wy, wz = ox - q[0], oy - q[1], oz - q[2]
    a0 = wx * q[3] + wy * q[4] + wz * q[5]
    ad = dx * q[3] + dy * q[4] + dz * q[5]
    ww = wx * wx + wy * wy + wz * wz
    wd = wx * dx + wy * dy + wz * dz
    dd = dx * dx + dy * dy + dz * dz
    if kind == 2:
        k = q[7]
        ra = q[6] + k * a0
        n, t1, t2 = _roots2(dd - ad * ad - k * k * ad * ad,
                            2.0 * (wd - a0 * ad - k * ad * ra), ww - a0 * a0 - ra * ra)
        tol = -1e-9 * (abs(q[6]) + 1.0)
        if n >= 1 and t1 > 0.0 and ra + k * ad * t1 >= tol:
            return t1
        if n == 2 and t2 > 0.0 and ra + k * ad * t2 >= tol:
            return t2
        return INF
    # torus: the axial coordinate scaled by C / B makes the tube circular (radius C)
    A, B, C = q[6], q[7], q[8]
    s2 = (C / B) ** 2
    wp2 = ww - a0 * a0                       # squared distances from the axis
    dp2 = dd - ad * ad
    wpdp = wd - a0 * ad
    al = dp2 + s2 * ad * ad
    be = 2.0 * (wpdp + s2 * a0 * ad)
    ga = wp2 + s2 * a0 * a0
    K = ga + A * A - C * C
    coef = np.empty(5, np.complex128)        # (numba's roots keeps the input's domain)
    coef[0] = al * al
    coef[1] = 2.0 * al * be
    coef[2] = be * be + 2.0 * al * K - 4.0 * A * A * dp2
    coef[3] = 2.0 * be * K - 8.0 * A * A * wpdp
    coef[4] = K * K - 4.0 * A * A * wp2
    if al == 0.0:
        return INF
    best = INF
    roots = np.roots(coef)
    for i in range(roots.shape[0]):
        r = roots[i]
        if abs(r.imag) > 1e-6 * (1.0 + abs(r.real)):
            continue
        t = r.real
        for _ in range(3):                   # polish on the sense function itself
            f = _pval(3, q, ox + t * dx, oy + t * dy, oz + t * dz)
            gx, gy, gz = _pgrad(3, q, ox + t * dx, oy + t * dy, oz + t * dz)
            df = gx * dx + gy * dy + gz * dz
            if df == 0.0:
                break
            t -= f / df
        if t > 0.0 and t < best and abs(_pval(3, q, ox + t * dx, oy + t * dy, oz + t * dz)) < 1e-7:
            best = t
    return best


@njit(cache=True, nogil=True)
def _inside(c, x, y, z, ptype, pdata, cinfo, prog, stk):
    """Is the point in cell c's own region?  (A lattice fills its whole universe.)"""
    if cinfo[c, 9] != 0:
        return False
    if cinfo[c, 4] == 2:
        return True
    start, n = cinfo[c, 0], cinfo[c, 1]
    if n == 0:
        return False
    sp = 0
    for i in range(start, start + n):
        tok = prog[i]
        if tok >= 0:
            stk[sp] = _pval(ptype[tok], pdata[tok], x, y, z) > 0.0
            sp += 1
        elif tok == -1:
            sp -= 1
            stk[sp - 1] = stk[sp - 1] and stk[sp]
        elif tok == -2:
            sp -= 1
            stk[sp - 1] = stk[sp - 1] or stk[sp]
        else:
            stk[sp - 1] = not stk[sp - 1]
    return stk[0]


@njit(cache=True, nogil=True)
def _lat_locate(li, f, x, y, z):
    """Lattice element (i, j, k) of a point and the point in element [0,0,0]'s frame."""
    i = j = k = 0
    ok = True
    if li[0] == 1:
        idx0 = idx1 = idx2 = 0
        for q in range(li[2]):
            t = (f[41 + 3 * q] * x + f[42 + 3 * q] * y + f[43 + 3 * q] * z - f[50 + q]) / f[53 + q]
            v = int(math.floor(t))
            if q == 0:
                idx0 = v
            elif q == 1:
                idx1 = v
            else:
                idx2 = v
        i, j, k = idx0, idx1, idx2
    else:
        if li[3] != 0:
            k = int(math.floor((f[68] * x + f[69] * y + f[70] * z - f[71]) / f[72]))
        qx = x - f[38] * k
        qy = y - f[39] * k
        qz = z - f[40] * k
        rx, ry, rz = qx - f[56], qy - f[57], qz - f[58]
        c0 = f[59] * rx + f[60] * ry + f[61] * rz
        c1 = f[62] * rx + f[63] * ry + f[64] * rz
        i0, j0 = int(math.floor(c0)), int(math.floor(c1))
        ok = False
        for a in range(4):
            di = 0 if a == 0 else (1 if a == 1 else (-1 if a == 2 else 2))
            for b in range(4):
                dj = 0 if b == 0 else (1 if b == 1 else (-1 if b == 2 else 2))
                ci, cj = i0 + di, j0 + dj
                ex = qx - f[32] * ci - f[35] * cj
                ey = qy - f[33] * ci - f[36] * cj
                ez = qz - f[34] * ci - f[37] * cj
                good = True
                for m in range(6):
                    if f[3 * m] * ex + f[3 * m + 1] * ey + f[3 * m + 2] * ez > f[24 + m] + f[73]:
                        good = False
                        break
                if good:
                    i, j, ok = ci, cj, True
                    break
            if ok:
                break
    lx = x - f[32] * i - f[35] * j - f[38] * k
    ly = y - f[33] * i - f[36] * j - f[39] * k
    lz = z - f[34] * i - f[37] * j - f[40] * k
    return i, j, k, lx, ly, lz, ok


@njit(cache=True, nogil=True)
def _locate(px, py, pz, dx, dy, dz, root, ptype, pdata, cinfo, prog, csurf, ustart, ulen,
            ucells, trA, trb, trrot, lati, latf, ent_univ, ent_tr, hide, nbr, stk, path, work):
    """The innermost cell at a point, and how far along (dx, dy, dz) its nearest boundary is.

    ``path`` holds the cells found by the previous call, level by level (-1 from the first
    unused level on); they are tried first, then the cells that followed them before
    (``nbr``), then the whole universe.  ``work`` is float scratch (30); with work[29]
    set the distance is to the nearest surface of any cell of every universe on the way
    down, not only of the cells the point is in (a geometry check: between two such
    boundaries no cell of those universes starts or ends).

    Returns (leaf cell index or -1, hidden, distance, surface code, nx, ny, nz, instance):
    hidden: a cell on the way down hides its contents; the normal is the boundary's, in
    real-world coordinates.
    """
    u = root
    rot = False                          # work[0:9]: rotation real world -> current frame
    best = INF
    code = -1
    brot = False                         # work[9:18] rotation, work[18:24] point + direction
    bkind = -1                           # of the level that owns the nearest boundary
    hidden = False
    inst = 0
    leaf = -1
    lev = 0
    while lev < 32:
        # ---- the cell of universe u that holds the point
        c = -1
        prev = path[lev]
        if prev >= 0 and cinfo[prev, 8] == u:
            if _inside(prev, px, py, pz, ptype, pdata, cinfo, prog, stk):
                c = prev
            else:
                for s in range(nbr.shape[1]):
                    cand = nbr[prev, s]
                    if cand < 0:
                        break
                    if _inside(cand, px, py, pz, ptype, pdata, cinfo, prog, stk):
                        c = cand
                        break
        if c < 0:
            for m in range(ustart[u], ustart[u] + ulen[u]):
                cand = ucells[m]
                if cand != prev and _inside(cand, px, py, pz, ptype, pdata, cinfo, prog, stk):
                    c = cand
                    break
            if c >= 0 and prev >= 0 and cinfo[prev, 8] == u:     # remember what follows prev
                for s in range(nbr.shape[1] - 1, 0, -1):
                    nbr[prev, s] = nbr[prev, s - 1]
                nbr[prev, 0] = c
        if c < 0:
            # no cell here: the next thing that can change is any surface of this universe
            for m in range(ustart[u], ustart[u] + ulen[u]):
                cand = ucells[m]
                for s in range(cinfo[cand, 2], cinfo[cand, 2] + cinfo[cand, 3]):
                    pi = csurf[s]
                    t = _phit(ptype[pi], pdata[pi], px, py, pz, dx, dy, dz)
                    if t < best:
                        best, code, bkind, brot = t, pi, 0, rot
                        for a in range(9):
                            work[9 + a] = work[a]
                        work[18], work[19], work[20] = px, py, pz
                        work[21], work[22], work[23] = dx, dy, dz
            for a in range(lev, 32):
                path[a] = -1
            break
        path[lev] = c
        if hide[c] != 0:
            hidden = True
        fill = cinfo[c, 4]
        if work[29] != 0.0:                  # every cell of this universe: its surfaces
            for m in range(ustart[u], ustart[u] + ulen[u]):
                cand = ucells[m]
                if cand == c or cinfo[cand, 4] == 2:
                    continue
                for s in range(cinfo[cand, 2], cinfo[cand, 2] + cinfo[cand, 3]):
                    pi = csurf[s]
                    t = _phit(ptype[pi], pdata[pi], px, py, pz, dx, dy, dz)
                    if t < best:
                        best, code, bkind, brot = t, pi, 0, rot
                        for a in range(9):
                            work[9 + a] = work[a]
                        work[18], work[19], work[20] = px, py, pz
                        work[21], work[22], work[23] = dx, dy, dz
        if fill != 2:
            for s in range(cinfo[c, 2], cinfo[c, 2] + cinfo[c, 3]):
                pi = csurf[s]
                t = _phit(ptype[pi], pdata[pi], px, py, pz, dx, dy, dz)
                if t < best:
                    best, code, bkind, brot = t, pi, 0, rot
                    for a in range(9):
                        work[9 + a] = work[a]
                    work[18], work[19], work[20] = px, py, pz
                    work[21], work[22], work[23] = dx, dy, dz
        if fill == 0:
            leaf = c
            for a in range(lev + 1, 32):
                path[a] = -1
            break
        # ---- into what fills it: TRCL first (contents move with the cell)
        for which in range(2):
            ti = cinfo[c, 5] if which == 0 else (cinfo[c, 7] if fill == 1 else -1)
            if ti < 0:
                continue
            A, b = trA[ti], trb[ti]
            nx_ = A[0, 0] * px + A[0, 1] * py + A[0, 2] * pz + b[0]
            ny_ = A[1, 0] * px + A[1, 1] * py + A[1, 2] * pz + b[1]
            nz_ = A[2, 0] * px + A[2, 1] * py + A[2, 2] * pz + b[2]
            px, py, pz = nx_, ny_, nz_
            if trrot[ti] != 0:
                nx_ = A[0, 0] * dx + A[0, 1] * dy + A[0, 2] * dz
                ny_ = A[1, 0] * dx + A[1, 1] * dy + A[1, 2] * dz
                nz_ = A[2, 0] * dx + A[2, 1] * dy + A[2, 2] * dz
                dx, dy, dz = nx_, ny_, nz_
                if not rot:
                    for a in range(9):
                        work[a] = 0.0
                    work[0] = work[4] = work[8] = 1.0
                    rot = True
                for col in range(3):
                    r0, r1, r2 = work[col], work[3 + col], work[6 + col]
                    work[col] = A[0, 0] * r0 + A[0, 1] * r1 + A[0, 2] * r2
                    work[3 + col] = A[1, 0] * r0 + A[1, 1] * r1 + A[1, 2] * r2
                    work[6 + col] = A[2, 0] * r0 + A[2, 1] * r1 + A[2, 2] * r2
        if fill == 1:
            inst = (inst * 1000003 + c + 1) & 0x3FFFFFFFFFFFFFFF
            u = cinfo[c, 6]
            lev += 1
            continue
        # ---- lattice: the element by index arithmetic, its faces as boundaries
        L = cinfo[c, 6]
        li, f = lati[L], latf[L]
        i, j, k, lx, ly, lz, ok = _lat_locate(li, f, px, py, pz)
        for m in range(li[1]):
            s = f[3 * m] * dx + f[3 * m + 1] * dy + f[3 * m + 2] * dz
            if s > 1e-14:
                t = (f[24 + m] - (f[3 * m] * lx + f[3 * m + 1] * ly + f[3 * m + 2] * lz)) / s
                if t < 0.0:
                    t = 0.0
                if t < best:
                    best, code, bkind, brot = t, -1000 - (8 * L + m), 1, rot
                    for a in range(9):
                        work[9 + a] = work[a]
                    work[18], work[19], work[20] = f[3 * m], f[3 * m + 1], f[3 * m + 2]
        inst = (inst * 1000003 + c + 1) & 0x3FFFFFFFFFFFFFFF
        inst = ((inst * 1000003 + i) * 1000003 + j * 7919 + k) & 0x3FFFFFFFFFFFFFFF
        e = -1
        if ok:
            if li[4] == 0:
                e = 0
            elif (li[5] <= i <= li[6]) and (li[7] <= j <= li[8]) and (li[9] <= k <= li[10]):
                e = (i - li[5]) + (li[6] - li[5] + 1) * ((j - li[7]) + (li[8] - li[7] + 1) * (k - li[9]))
        for a in range(lev + 1, 32):
            path[a] = -1
        if e < 0:
            break                                    # outside the fill array: nothing there
        v = ent_univ[li[11] + e]
        if v == -1:
            leaf = c                                 # the lattice cell's own material
            break
        if v < 0:
            break                                    # filled with a universe that has no cells
        px, py, pz = lx, ly, lz
        ti = ent_tr[li[11] + e]
        if ti >= 0:
            A, b = trA[ti], trb[ti]
            nx_ = A[0, 0] * px + A[0, 1] * py + A[0, 2] * pz + b[0]
            ny_ = A[1, 0] * px + A[1, 1] * py + A[1, 2] * pz + b[1]
            nz_ = A[2, 0] * px + A[2, 1] * py + A[2, 2] * pz + b[2]
            px, py, pz = nx_, ny_, nz_
            if trrot[ti] != 0:
                nx_ = A[0, 0] * dx + A[0, 1] * dy + A[0, 2] * dz
                ny_ = A[1, 0] * dx + A[1, 1] * dy + A[1, 2] * dz
                nz_ = A[2, 0] * dx + A[2, 1] * dy + A[2, 2] * dz
                dx, dy, dz = nx_, ny_, nz_
                if not rot:
                    for a in range(9):
                        work[a] = 0.0
                    work[0] = work[4] = work[8] = 1.0
                    rot = True
                for col in range(3):
                    r0, r1, r2 = work[col], work[3 + col], work[6 + col]
                    work[col] = A[0, 0] * r0 + A[0, 1] * r1 + A[0, 2] * r2
                    work[3 + col] = A[1, 0] * r0 + A[1, 1] * r1 + A[1, 2] * r2
                    work[6 + col] = A[2, 0] * r0 + A[2, 1] * r1 + A[2, 2] * r2
        u = v
        lev += 1
    # ---- the nearest boundary's normal, in real-world coordinates
    nx = ny = nz = 0.0
    if bkind == 0:
        gx, gy, gz = _pgrad(ptype[code], pdata[code], work[18] + best * work[21],
                            work[19] + best * work[22], work[20] + best * work[23])
    elif bkind == 1:
        gx, gy, gz = work[18], work[19], work[20]
    else:
        gx = gy = gz = 0.0
    if bkind >= 0:
        if brot:
            nx = work[9] * gx + work[12] * gy + work[15] * gz
            ny = work[10] * gx + work[13] * gy + work[16] * gz
            nz = work[11] * gx + work[14] * gy + work[17] * gz
        else:
            nx, ny, nz = gx, gy, gz
        nn = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nn > 0.0:
            nx, ny, nz = nx / nn, ny / nn, nz / nn
    return leaf, hidden, best, code, nx, ny, nz, inst


@njit(cache=True, nogil=True)
def _trace_rows(r0, r1, W, H, cam, planes, visible, hide, bump, max_steps, root, ptype, pdata,
                cinfo, prog, csurf, ustart, ulen, ucells, trA, trb, trrot, lati, latf,
                ent_univ, ent_tr, nbr, nstack, out_t, out_cell, out_inst, out_code, out_n):
    """Rows r0..r1 of the picture: for every pixel the first drawn cell along its ray.

    cam: position (3), forward (3), right and up scaled to the half picture (3 + 3), then
    1 for perspective / 0 for parallel.  planes (k, 4): what is kept is n . x <= d of every
    plane.  Returns the number of boundary crossings (for timing notes)."""
    stk = np.zeros(nstack, np.bool_)
    work = np.zeros(30)
    path = np.full(32, -1, np.int32)
    start = np.full(32, -1, np.int32)
    steps = 0
    persp = cam[12] != 0.0
    for i in range(r0, r1):
        y = 1.0 - 2.0 * (i + 0.5) / H
        for j in range(W):
            x = 2.0 * (j + 0.5) / W - 1.0
            if persp:
                ox, oy, oz = cam[0], cam[1], cam[2]
                dx = cam[3] + x * cam[6] + y * cam[9]
                dy = cam[4] + x * cam[7] + y * cam[10]
                dz = cam[5] + x * cam[8] + y * cam[11]
                dn = math.sqrt(dx * dx + dy * dy + dz * dz)
                dx, dy, dz = dx / dn, dy / dn, dz / dn
            else:
                ox = cam[0] + x * cam[6] + y * cam[9]
                oy = cam[1] + x * cam[7] + y * cam[10]
                oz = cam[2] + x * cam[8] + y * cam[11]
                dx, dy, dz = cam[3], cam[4], cam[5]
            out_cell[i, j] = -1
            out_code[i, j] = -1
            out_t[i, j] = 0.0
            # ---- the stretch of the ray inside every kept half-space
            t0, t1, entry = 0.0, INF, -1
            miss = False
            for k in range(planes.shape[0]):
                s = planes[k, 0] * dx + planes[k, 1] * dy + planes[k, 2] * dz
                v = planes[k, 0] * ox + planes[k, 1] * oy + planes[k, 2] * oz - planes[k, 3]
                if abs(s) < 1e-300:
                    if v > 0.0:
                        miss = True
                        break
                    continue
                tt = -v / s
                if s < 0.0:
                    if tt > t0:
                        t0, entry = tt, k
                elif tt < t1:
                    t1 = tt
            if miss or t0 >= t1:
                continue
            tb = t0                                  # the boundary the ray stands on
            code = -1 if entry < 0 else -2 - entry
            nx = ny = nz = 0.0
            if entry >= 0:
                nx, ny, nz = planes[entry, 0], planes[entry, 1], planes[entry, 2]
            for a in range(32):
                path[a] = start[a]
            first = True
            for _ in range(max_steps):
                t = tb + bump
                if t >= t1:
                    break
                leaf, hidden, dist, c2, n2x, n2y, n2z, inst = _locate(
                    ox + t * dx, oy + t * dy, oz + t * dz, dx, dy, dz, root, ptype, pdata,
                    cinfo, prog, csurf, ustart, ulen, ucells, trA, trb, trrot, lati, latf,
                    ent_univ, ent_tr, hide, nbr, stk, path, work)
                steps += 1
                if first:
                    for a in range(32):
                        start[a] = path[a]
                # the cell the camera itself is in is never drawn (it would hide all)
                if leaf >= 0 and not hidden and visible[leaf] != 0 and not (first and entry < 0):
                    out_t[i, j] = tb
                    out_cell[i, j] = leaf
                    out_inst[i, j] = inst
                    out_code[i, j] = code
                    if nx * dx + ny * dy + nz * dz > 0.0:
                        nx, ny, nz = -nx, -ny, -nz
                    out_n[i, j, 0], out_n[i, j, 1], out_n[i, j, 2] = nx, ny, nz
                    break
                first = False
                tb = t + dist
                code, nx, ny, nz = c2, n2x, n2y, n2z
    return steps


@njit(cache=True, nogil=True)
def _walk(ox, oy, oz, dx, dy, dz, tmax, bump, root, ptype, pdata, cinfo, prog, csurf, ustart,
          ulen, ucells, trA, trb, trrot, lati, latf, ent_univ, ent_tr, hide, nbr, nstack,
          seg_t, seg_cell, seg_inst, every):
    """Every cell along one ray: boundary positions seg_t[0..n], cells seg_cell[0..n-1]
    (``every``: a step at every surface of the universes on the way, work[29])."""
    stk = np.zeros(nstack, np.bool_)
    work = np.zeros(30)
    work[29] = 1.0 if every else 0.0
    path = np.full(32, -1, np.int32)
    n = 0
    tb = 0.0
    seg_t[0] = 0.0
    cap = seg_cell.shape[0]
    while n < cap:
        t = tb + bump
        if t >= tmax:
            break
        leaf, hidden, dist, c2, n2x, n2y, n2z, inst = _locate(
            ox + t * dx, oy + t * dy, oz + t * dz, dx, dy, dz, root, ptype, pdata, cinfo,
            prog, csurf, ustart, ulen, ucells, trA, trb, trrot, lati, latf, ent_univ, ent_tr,
            hide, nbr, stk, path, work)
        tb = t + dist
        seg_cell[n] = leaf
        seg_inst[n] = inst
        n += 1
        seg_t[n] = tb if tb < tmax else tmax
    return n


@njit(cache=True, nogil=True)
def _locate_points(P, root, ptype, pdata, cinfo, prog, csurf, ustart, ulen, ucells, trA, trb,
                   trrot, lati, latf, ent_univ, ent_tr, hide, nbr, nstack, out):
    stk = np.zeros(nstack, np.bool_)
    work = np.zeros(30)
    path = np.full(32, -1, np.int32)
    for i in range(P.shape[0]):
        leaf, hidden, dist, c2, n2x, n2y, n2z, inst = _locate(
            P[i, 0], P[i, 1], P[i, 2], 0.0, 0.0, 1.0, root, ptype, pdata, cinfo, prog, csurf,
            ustart, ulen, ucells, trA, trb, trrot, lati, latf, ent_univ, ent_tr, hide, nbr,
            stk, path, work)
        out[i] = leaf


LOCATE_CHUNK = 8192                    # points located per task (several threads)


# =============================================================================== camera
@dataclass
class Camera:
    """A vtk.js camera: where it is, what it looks at, and its opening.

    ``view_angle`` is the full vertical angle in degrees (vtk's default 30); with
    ``parallel`` the picture is ``2 * parallel_scale`` world units high instead."""
    position: Sequence[float]
    focal_point: Sequence[float]
    view_up: Sequence[float] = (0.0, 0.0, 1.0)
    view_angle: float = 30.0
    parallel: bool = False
    parallel_scale: float = 1.0

    @classmethod
    def from_dict(cls, d: dict) -> "Camera":
        return cls(d["position"], d["focalPoint"], d.get("viewUp", (0, 0, 1)),
                   float(d.get("viewAngle", 30.0)), bool(d.get("parallel", False)),
                   float(d.get("parallelScale", 1.0)))

    def basis(self, aspect: float):
        """(position, forward, right, up): right and up reach the picture's edges (at unit
        distance along forward for a perspective camera)."""
        pos = np.asarray(self.position, float)
        fwd = np.asarray(self.focal_point, float) - pos
        n = np.linalg.norm(fwd)
        if n == 0:
            raise ValueError("the camera's position and focal point coincide")
        fwd = fwd / n
        right = np.cross(fwd, np.asarray(self.view_up, float))
        if np.linalg.norm(right) < 1e-12:                       # looking along view-up
            right = np.cross(fwd, [1.0, 0.0, 0.0] if abs(fwd[0]) < 0.9 else [0.0, 1.0, 0.0])
        right = right / np.linalg.norm(right)
        up = np.cross(right, fwd)
        half = self.parallel_scale if self.parallel else math.tan(math.radians(self.view_angle) / 2)
        return pos, fwd, right * half * aspect, up * half

    def array(self, aspect: float) -> np.ndarray:
        pos, fwd, right, up = self.basis(aspect)
        return np.concatenate([pos, fwd, right, up, [0.0 if self.parallel else 1.0]])

    def rays(self, width: int, height: int):
        """Origins and unit directions of the pixel centres, (H, W, 3) each."""
        pos, fwd, right, up = self.basis(width / height)
        x = 2.0 * (np.arange(width) + 0.5) / width - 1.0
        y = 1.0 - 2.0 * (np.arange(height) + 0.5) / height
        off = x[None, :, None] * right + y[:, None, None] * up
        if self.parallel:
            return pos + off, np.broadcast_to(fwd, off.shape).copy()
        d = fwd + off
        return np.broadcast_to(pos, d.shape).copy(), d / np.linalg.norm(d, axis=-1, keepdims=True)


@dataclass
class Frame:
    """One traced picture.  ``cell`` is -1 where nothing is drawn; ``t`` the distance along
    the ray; ``code`` what was hit (primitive index, or CODE_PLANE - k for clip plane k, or
    CODE_LATTICE - n for a lattice face); ``normal`` faces the viewer."""
    width: int
    height: int
    camera: Camera
    t: np.ndarray
    cell: np.ndarray           # cell ids (not indices)
    index: np.ndarray          # cell indices into the tracer's cell list
    inst: np.ndarray
    code: np.ndarray
    normal: np.ndarray
    steps: int = 0
    seconds: float = 0.0

    @property
    def hit(self) -> np.ndarray:
        return self.index >= 0


class Cancelled(Exception):
    """A trace stopped before it finished."""
    pass


_WARM = threading.Lock()


class Tracer:
    """Ray tracing of one parsed deck."""

    def __init__(self, model: "csg.MCNPModel"):
        self.model = model
        self.c = compile_model(model)
        self.skipped: Dict[int, str] = dict(self.c.skipped)
        n = len(self.c.cells)
        self._nbr = np.full((max(n, 1), 4), -1, np.int32)
        self._none = np.zeros(max(n, 1), np.uint8)

    # ---------------------------------------------------------------- what is drawn
    def leaves(self) -> List[int]:
        """Ids of the cells a ray can end in: reachable from the real world, not filled
        (or a lattice with elements of its own material), in deck order.  Cells of zero
        importance are left out: they are never drawn."""
        m, used = self.model, self.model.used_universes()
        out = []
        for c in m.cells.values():
            if c.universe not in used or c.error or c.dead:
                continue
            if c.fill_spec is None or (c.lattice is not None and any(
                    v in (0, c.universe) for v, _ in c.fill_spec.entries)):
                out.append(c.id)
        return out

    def flags(self, hidden: Iterable[int] = (), show_void: bool = False,
              hide_dead: bool = True) -> Tuple[np.ndarray, np.ndarray]:
        """(visible, hide) per cell: ``visible`` cells stop a ray; a ``hide`` cell is
        skipped together with whatever fills it (zero importance, as the mesh view)."""
        cells = self.c.cells
        hid = {int(h) for h in hidden}
        vis = np.array([0 if (c.id in hid or (c.is_void and not show_void)) else 1
                        for c in cells] or [0], np.uint8)
        hide = np.array([1 if (hide_dead and c.dead) else 0 for c in cells] or [0], np.uint8)
        return vis, hide

    def bump(self, scale: float) -> float:
        return 1e-9 * max(float(scale), 1e-6)

    # ---------------------------------------------------------------- queries
    def locate(self, x, y=None, z=None, threads: Optional[int] = None) -> np.ndarray:
        """Innermost cell id at each point (``csg.GAP`` where there is none). Many points
        are located in chunks on several threads (the kernel holds no GIL; the neighbour
        hints it shares are only hints, as in ``render``)."""
        P = np.asarray(x, float).reshape(-1, 3) if y is None else \
            np.stack([np.ravel(x), np.ravel(y), np.ravel(z)], 1).astype(float)
        P = np.ascontiguousarray(P)
        out = np.full(P.shape[0], -1, np.int64)
        c = self.c
        args = (c.root, *c.arrays(), self._none, self._nbr, c.stack)
        nthreads = max(1, threads or (os.cpu_count() or 1)) if HAVE_NUMBA else 1
        if nthreads == 1 or P.shape[0] < 2 * LOCATE_CHUNK:
            _locate_points(P, *args, out)
        else:
            with _WARM:                                  # compile once, not once per thread
                _locate_points(P[:1], *args, out[:1])
            edges = range(0, P.shape[0], LOCATE_CHUNK)
            with ThreadPoolExecutor(nthreads) as pool:
                list(pool.map(lambda i: _locate_points(P[i:i + LOCATE_CHUNK], *args,
                                                       out[i:i + LOCATE_CHUNK]), edges))
        return np.where(out >= 0, c.cid[np.maximum(out, 0)], csg.GAP)

    def segments(self, origin, direction, tmax: float, scale: Optional[float] = None,
                 capacity: int = 100000, every: bool = False):
        """Cells along one ray: (t0, t1, cell id, instance) arrays, ``csg.GAP`` for no cell.
        ``every``: a new segment at every surface of any cell of the universes the ray is
        in (not only of the cells it is in), so along each segment no cell of those
        universes starts or ends: one point of it says what all of it is in."""
        o = np.asarray(origin, float)
        d = np.asarray(direction, float)
        d = d / np.linalg.norm(d)
        seg_t = np.zeros(capacity + 1)
        seg_cell = np.zeros(capacity, np.int64)
        seg_inst = np.zeros(capacity, np.int64)
        c = self.c
        n = _walk(o[0], o[1], o[2], d[0], d[1], d[2], float(tmax),
                  self.bump(tmax if scale is None else scale), c.root, *c.arrays(), self._none,
                  self._nbr, c.stack, seg_t, seg_cell, seg_inst, bool(every))
        ids = np.where(seg_cell[:n] >= 0, c.cid[np.maximum(seg_cell[:n], 0)], csg.GAP)
        return seg_t[:n], seg_t[1:n + 1], ids, seg_inst[:n]

    # ---------------------------------------------------------------- pictures
    def render(self, camera: Camera, width: int, height: int, box=None,
               planes: Sequence[Tuple[Sequence[float], float]] = (),
               visible: Optional[np.ndarray] = None, hide: Optional[np.ndarray] = None,
               threads: Optional[int] = None, cancel: Optional[Callable[[], bool]] = None,
               max_steps: int = 20000) -> Frame:
        """Trace ``width`` x ``height`` rays.  ``box`` = (lo, hi) limits the rays to the
        scene; ``planes`` [(n, d)] cut away n . x > d.  Clip planes are numbered box faces
        first (x-, x+, y-, y+, z-, z+), then ``planes``."""
        t_start = time.perf_counter()
        width, height = max(int(width), 1), max(int(height), 1)
        c = self.c
        if visible is None or hide is None:
            v, h = self.flags()
            visible = v if visible is None else visible
            hide = h if hide is None else hide
        pl = []
        scale = 1.0
        if box is not None:
            lo, hi = np.asarray(box[0], float), np.asarray(box[1], float)
            scale = float(np.linalg.norm(hi - lo))
            for a in range(3):
                e = np.zeros(3)
                e[a] = 1.0
                pl += [np.concatenate([-e, [-lo[a]]]), np.concatenate([e, [hi[a]]])]
        for n, d in planes:
            n = np.asarray(n, float)
            ln = float(np.linalg.norm(n))
            pl.append(np.concatenate([n / ln, [float(d) / ln]]))
        P = np.array(pl, float).reshape(-1, 4)
        cam = camera.array(width / height)
        out_t = np.zeros((height, width))
        out_cell = np.full((height, width), -1, np.int32)
        out_inst = np.zeros((height, width), np.int64)
        out_code = np.full((height, width), -1, np.int32)
        out_n = np.zeros((height, width, 3), np.float32)
        args = (width, height, cam, P, np.ascontiguousarray(visible, np.uint8),
                np.ascontiguousarray(hide, np.uint8), self.bump(scale), int(max_steps), c.root,
                *c.arrays(), self._nbr, c.stack, out_t, out_cell, out_inst, out_code, out_n)
        nthreads = max(1, threads or (os.cpu_count() or 1)) if HAVE_NUMBA else 1
        rows = max(1, min(16, height // (4 * nthreads) or 1))
        blocks = [(r, min(r + rows, height)) for r in range(0, height, rows)]
        steps = 0

        def run(b):
            if cancel is not None and cancel():
                raise Cancelled()
            return _trace_rows(b[0], b[1], *args)

        if HAVE_NUMBA:
            with _WARM:                                  # compile once, not once per thread
                _trace_rows(0, 0, *args)
        if nthreads == 1:
            for b in blocks:
                steps += run(b)
        else:
            with ThreadPoolExecutor(nthreads) as pool:
                for s in pool.map(run, blocks):
                    steps += s
        ids = np.where(out_cell >= 0, c.cid[np.maximum(out_cell, 0)], -1)
        return Frame(width, height, camera, out_t, ids, out_cell, out_inst, out_code, out_n,
                     int(steps), time.perf_counter() - t_start)


def warm_up() -> float:
    """Compile the kernel (first use: several seconds; afterwards read from numba's cache).
    Returns the seconds it took."""
    t = time.perf_counter()
    m = csg.MCNPModel.from_string("warm\n1 0 -1 imp:n=1\n2 0 1 imp:n=0\n\n1 so 1\n\nnps 1\n")
    tr = Tracer(m)
    v, h = tr.flags(show_void=True)
    fr = tr.render(Camera((0, -5, 0), (0, 0, 0)), 4, 4, box=((-2, -2, -2), (2, 2, 2)),
                   visible=v, hide=h, threads=1)
    shade(fr, np.zeros((len(tr.c.cells), 3), np.uint8), threads=1)
    tr.locate([[0.0, 0.0, 0.0]])
    tr.segments((0, -5, 0), (0, 1, 0), 10.0)
    return time.perf_counter() - t


# =============================================================================== pictures
N_BOX = 6                                              # clip planes 0-5 are the box faces
EDGE_CELL, EDGE_COPY, EDGE_CREASE = 0.9, 0.35, 0.45    # outline strength by what changes


@dataclass
class Shaded:
    """A frame as the browser draws it: ``rgb`` (H, W, 3) uint8, ``alpha`` (H, W) uint8
    (0 = nothing there), ``z`` (H, W) the depth along the camera's axis -- what vtk.js's
    depth buffer measures -- and whether it hides what is behind (``solid``)."""
    rgb: np.ndarray
    alpha: np.ndarray
    z: np.ndarray
    solid: bool = True

    def aux(self) -> Tuple[np.ndarray, float, float]:
        """(H, W, 3) uint8: depth high byte, depth low byte, alpha -- and the depths
        (z0, z1) the 16 bits span (nearest and farthest drawn pixel)."""
        hit = self.alpha > 0
        if not hit.any():
            z0, z1 = 0.0, 1.0
            q = np.zeros(self.z.shape, np.uint16)
        else:
            z0, z1 = float(self.z[hit].min()), float(self.z[hit].max())
            if z1 - z0 < 1e-12 * max(abs(z1), 1.0):
                z1 = z0 + 1e-9 * max(abs(z0), 1.0)
            q = np.where(hit, np.clip(np.rint((self.z - z0) / (z1 - z0) * 65535.0), 0, 65535),
                         0).astype(np.uint16)
        return np.dstack([(q >> 8).astype(np.uint8), (q & 255).astype(np.uint8),
                          self.alpha]), z0, z1

    def halved(self) -> "Shaded":
        """Every 2 x 2 block as one pixel (a frame traced at twice the size: smooth edges).
        Colour is averaged by alpha, alpha by area, and the depth is the nearest one."""
        H, W = self.alpha.shape
        h, w = H // 2, W // 2
        a = self.alpha[:2 * h, :2 * w].reshape(h, 2, w, 2).astype(np.float64)
        c = self.rgb[:2 * h, :2 * w].reshape(h, 2, w, 2, 3).astype(np.float64)
        z = np.where(self.alpha > 0, self.z, np.inf)[:2 * h, :2 * w].reshape(h, 2, w, 2)
        asum = a.sum((1, 3))
        rgb = (c * a[..., None]).sum((1, 3)) / np.maximum(asum, 1e-9)[..., None]
        alpha = np.rint(asum / 4.0)
        alpha = np.where((asum > 0) & (alpha < 1), 1, alpha)          # never lose a sliver
        zmin = z.min((1, 3))
        return Shaded(np.clip(np.rint(rgb), 0, 255).astype(np.uint8), alpha.astype(np.uint8),
                      np.where(asum > 0, zmin, 0.0), self.solid)


@njit(cache=True, nogil=True)
def _edge_rows(r0, r1, index, inst, code, t, out):
    """Outline strength per pixel.  Of two neighbouring pixels that differ, the nearer one
    carries the line: EDGE_CELL where the cell changes (or nothing is behind), EDGE_COPY
    between copies of one cell (lattice elements), EDGE_CREASE where the same cell's
    surface changes."""
    H, W = index.shape
    for i in range(r0, r1):
        for j in range(W):
            c = index[i, j]
            a = 0.0
            if c >= 0:
                tt = t[i, j]
                for k in range(4):
                    ii, jj, first = i, j, True
                    if k == 0:
                        jj, first = j - 1, False
                    elif k == 1:
                        jj = j + 1
                    elif k == 2:
                        ii, first = i - 1, False
                    else:
                        ii = i + 1
                    if ii < 0 or ii >= H or jj < 0 or jj >= W:
                        continue
                    c2 = index[ii, jj]
                    if c2 < 0:
                        s = EDGE_CELL
                    else:
                        t2 = t[ii, jj]
                        if tt > t2 or (tt == t2 and not first):
                            continue                     # the other pixel carries it
                        if c2 != c:
                            s = EDGE_CELL
                        elif inst[ii, jj] != inst[i, j]:
                            s = EDGE_COPY
                        elif code[ii, jj] != code[i, j]:
                            s = EDGE_CREASE
                        else:
                            continue
                    if s > a:
                        a = s
            out[i, j] = a


@njit(cache=True, nogil=True)
def _paint_rows(r0, r1, index, code, t, normal, edge, colors, cam, opts, rgb, alpha, z):
    """Colour, alpha and view depth of rows r0..r1.

    opts: [overlay (0 / 1), line width (pixels), alpha of a cut face, of a face, of an
    outline, flat r, g, b (overlay faces), outline r, g, b]."""
    H, W = index.shape
    persp = cam[12] != 0.0
    overlay = opts[0] != 0.0
    width = int(opts[1])
    a_cut, a_face, a_edge = opts[2], opts[3], opts[4]
    for i in range(r0, r1):
        y = 1.0 - 2.0 * (i + 0.5) / H
        for j in range(W):
            c = index[i, j]
            if c < 0:
                alpha[i, j] = 0
                z[i, j] = 0.0
                rgb[i, j, 0] = rgb[i, j, 1] = rgb[i, j, 2] = 0
                continue
            if persp:
                x = 2.0 * (j + 0.5) / W - 1.0
                dx = cam[3] + x * cam[6] + y * cam[9]
                dy = cam[4] + x * cam[7] + y * cam[10]
                dz = cam[5] + x * cam[8] + y * cam[11]
                dn = math.sqrt(dx * dx + dy * dy + dz * dz)
                dx, dy, dz = dx / dn, dy / dn, dz / dn
            else:
                dx, dy, dz = cam[3], cam[4], cam[5]
            z[i, j] = t[i, j] * (dx * cam[3] + dy * cam[4] + dz * cam[5])
            ndv = abs(normal[i, j, 0] * dx + normal[i, j, 1] * dy + normal[i, j, 2] * dz)
            cd = code[i, j]
            clip = cd <= CODE_PLANE and cd > CODE_LATTICE
            cut = clip and cd <= CODE_PLANE - N_BOX       # past the box faces: a cut plane
            if overlay:
                inten = 0.75 + 0.25 * ndv
                br, bg, bb = opts[5], opts[6], opts[7]
            else:
                inten = 0.6 + 0.45 * ndv if clip else 0.25 + 0.8 * ndv
                br, bg, bb = colors[c, 0], colors[c, 1], colors[c, 2]
            if inten > 1.0:
                inten = 1.0
            # outline: widened onto this cell's own pixels, faded where lines are packed
            e = 0.0
            for di in range(width):
                for dj in range(width):
                    ii, jj = i - di, j - dj
                    if ii >= 0 and jj >= 0 and index[ii, jj] == c and edge[ii, jj] > e:
                        e = edge[ii, jj]
            if e > 0.0:
                cnt = 0
                for di in range(-1, 2):
                    for dj in range(-1, 2):
                        ii, jj = i + di, j + dj
                        if 0 <= ii < H and 0 <= jj < W and edge[ii, jj] > 0.0:
                            cnt += 1
                fade = 1.9 - 2.2 * cnt / 9.0
                e *= 1.0 if fade > 1.0 else (0.12 if fade < 0.12 else fade)
            af = a_cut if cut else a_face
            we, wf = e * a_edge, (1.0 - e) * af
            al = we + wf
            if al <= 0.0:
                alpha[i, j] = 0
                rgb[i, j, 0] = rgb[i, j, 1] = rgb[i, j, 2] = 0
                continue
            rgb[i, j, 0] = min(255, int((opts[8] * we + br * inten * wf) / al + 0.5))
            rgb[i, j, 1] = min(255, int((opts[9] * we + bg * inten * wf) / al + 0.5))
            rgb[i, j, 2] = min(255, int((opts[10] * we + bb * inten * wf) / al + 0.5))
            alpha[i, j] = max(1, min(255, int(al * 255.0 + 0.5)))


def _in_rows(fn, height: int, args: tuple, threads: Optional[int] = None) -> None:
    """Run a row kernel ``fn(r0, r1, *args)`` over all rows, in a thread pool."""
    n = max(1, threads or (os.cpu_count() or 1)) if HAVE_NUMBA else 1
    rows = max(1, -(-height // (4 * n)))
    blocks = [(r, min(r + rows, height)) for r in range(0, height, rows)]
    if n == 1:
        for b in blocks:
            fn(b[0], b[1], *args)
        return
    with ThreadPoolExecutor(n) as pool:
        list(pool.map(lambda b: fn(b[0], b[1], *args), blocks))


GHOST_ALPHA = 0.5          # opacity of geometry faces shown with fog ("ghost")


def shade(frame: Frame, colors: np.ndarray, style: str = "solid",
          outline: Sequence[int] = (51, 65, 92), flat: Sequence[int] = (138, 148, 166),
          width: int = 1, alphas: Optional[Sequence[float]] = None,
          threads: Optional[int] = None) -> Shaded:
    """Colour a frame.  ``colors`` (n cells, 3) uint8 by cell index.

    Faces are lit from the camera (as vtk.js lights its meshes): 0.25 + 0.8 |n . v|; cut
    and box faces flatter (0.6 + 0.45 |n . v|), so a cut reads as a section.  Outlines
    (``width`` pixels): dark where the cell changes, lighter between copies of one cell (a
    lattice's elements) and where one cell's surface changes.  Where outlines are packed
    closer than the pixels (a core seen from afar) they fade instead of blackening the
    picture.

    ``style`` "overlay" is reference geometry drawn over results: faces see-through in the
    one colour ``flat``, cut faces clear, outlines opaque.  "ghost" is solid geometry
    shown with fog (volume rendering): lit as "solid" but in grey (each colour's
    luminance), faces and cut faces half see-through, outlines opaque.  ``alphas`` = (cut
    face, face, outline) overrides the opacities of any style."""
    overlay = style == "overlay"
    if style == "ghost":
        c = np.asarray(colors, np.float64)
        lum = c[:, 0] * 0.2126 + c[:, 1] * 0.7152 + c[:, 2] * 0.0722
        lum = 70.0 + 0.75 * lum                            # (lifted: dark greys hide the fog)
        colors = np.repeat(lum[:, None], 3, axis=1)
    if alphas is None:
        alphas = {"overlay": (0.0, 0.22, 1.0), "ghost": (GHOST_ALPHA, GHOST_ALPHA, 1.0)}.get(
            style, (1.0, 1.0, 1.0))
    H, W = frame.height, frame.width
    cam = frame.camera.array(W / H)
    t = np.ascontiguousarray(frame.t, np.float64)
    edge = np.zeros((H, W), np.float32)
    _in_rows(_edge_rows, H, (frame.index, frame.inst, frame.code, t, edge), threads)
    opts = np.array([1.0 if overlay else 0.0, max(1, int(width)), *alphas, *flat, *outline],
                    np.float64)
    rgb = np.zeros((H, W, 3), np.uint8)
    alpha = np.zeros((H, W), np.uint8)
    z = np.zeros((H, W), np.float64)
    _in_rows(_paint_rows, H, (frame.index, frame.code, t, frame.normal, edge,
                              np.ascontiguousarray(colors, np.float64), cam, opts, rgb, alpha, z),
             threads)
    return Shaded(rgb, alpha, z, solid=min(alphas) >= 1.0)


def png_rgb(a: np.ndarray, level: int = 1) -> bytes:
    """An (H, W, 3) uint8 array as an 8-bit RGB PNG (rows filtered with "Sub")."""
    a = np.ascontiguousarray(a, np.uint8)
    h, w = a.shape[:2]
    rows = a.reshape(h, w * 3)
    sub = rows.copy()
    sub[:, 3:] = rows[:, 3:] - rows[:, :-3]              # wraps modulo 256, as PNG wants
    raw = np.concatenate([np.ones((h, 1), np.uint8), sub], axis=1).tobytes()

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + \
            struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, level)) + chunk(b"IEND", b""))
