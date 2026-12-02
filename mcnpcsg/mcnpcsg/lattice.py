"""Lattice cells (LAT=1 / LAT=2): which element a point is in and its local
coordinates."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, List, Tuple

import numpy as np

from .common import Unsupported
from .model import Cell
from .surfaces import facet_error

if TYPE_CHECKING:                                   # annotations only
    from .model import MCNPModel
    from .surfaces import Surface



class _Lattice:
    """Geometry of a LAT=1 / LAT=2 lattice, in the lattice cell's own frame.

    Element [0,0,0] is the region on the lattice cell card.  The element across
    the n-th listed surface is (MCNP convention)

        LAT=1:  [1,0,0] [-1,0,0] [0,1,0] [0,-1,0] [0,0,1] [0,0,-1]
        LAT=2:  [1,0,0] [-1,0,0] [0,1,0] [0,-1,0] [-1,1,0] [1,-1,0] [0,0,1] [0,0,-1]

    The translation vectors are derived from the planes themselves, so skewed
    and rotated lattices work.  For LAT=2 the 5th surface is checked to be the
    face toward [-1,1,0]; a deck whose order does not match raises an error
    instead of placing elements in the wrong spots.  The lattice cell may be
    given by planes (P, PX, PY, PZ), RPP facets, or a whole RPP (LAT=1).
    """

    def __init__(self, model: "MCNPModel", cell: Cell):
        self.cell = cell
        self.kind = cell.lat
        planes = self._planes(model, cell)
        n = len(planes)
        self.U = np.array([p[0] for p in planes])          # outward unit normals
        self.C = np.array([p[1] for p in planes])          # inside: U @ x < C
        if self.kind == 1:
            if n not in (2, 4, 6):
                raise Unsupported(f"a LAT=1 cell needs 2, 4 or 6 bounding planes, found {n}")
            pairs = [(2 * m, 2 * m + 1) for m in range(n // 2)]
        else:
            if n not in (6, 8):
                raise Unsupported(f"a LAT=2 cell needs 6 or 8 bounding planes, found {n}")
            pairs = [(0, 1), (2, 3), (4, 5)] + ([(6, 7)] if n == 8 else [])
        for a, b in pairs:
            if float(self.U[a] @ self.U[b]) > -1 + 1e-6:
                raise Unsupported(f"surfaces {a + 1} and {b + 1} of the lattice cell are not a "
                                   "pair of opposite parallel planes")
            if self.C[a] + self.C[b] <= 0:
                raise Unsupported(f"surfaces {a + 1} and {b + 1} of the lattice cell leave no room "
                                   "between them")
        self.pairs = pairs
        self.tol = 1e-9 * max(1.0, float(np.max(np.abs(self.C))))
        if self.kind == 1:
            self._init_rect()
        else:
            self._init_hex()

    # -- reading the lattice cell -------------------------------------------------------
    @staticmethod
    def _plane_of(s: "Surface", k: int, sign: int) -> Tuple[np.ndarray, float]:
        def f(x, y, z):
            return float(s.eval_piece(k, x, y, z))
        f0 = f(0.0, 0.0, 0.0)
        n = np.array([f(1.0, 0.0, 0.0) - f0, f(0.0, 1.0, 0.0) - f0, f(0.0, 0.0, 1.0) - f0])
        nn = float(np.linalg.norm(n))
        probe = np.array([2.7, -9.4, 15.3])
        if nn == 0.0 or abs(f(*probe) - (n @ probe + f0)) > 1e-7 * max(1.0, abs(f0), nn * 20):
            raise Unsupported(f"surface {s.id} is not a plane")
        return -sign * n / nn, sign * f0 / nn

    def _planes(self, model: "MCNPModel", cell: Cell) -> List[Tuple[np.ndarray, float]]:
        node = cell.ast
        refs = [node] if node[0] == "ref" else (node[1] if node[0] == "and" else None)
        if refs is None or any(r[0] != "ref" for r in refs):
            raise Unsupported("a lattice cell must be an intersection of surfaces "
                               "(no unions or complements)")
        out = []
        for _, sign, sid, facet in refs:
            s = model.surfaces.get(sid)
            if s is None:
                raise Unsupported(f"surface {sid} is not defined")
            if not s.supported:
                raise Unsupported(f"surface {sid}: {s.error}")
            if s.macro:
                if facet is None:
                    # whole body: its facets in facet order.  For RPP and BOX that is
                    # +i, -i, +j, -j, +k, -k (the LAT=1 order); for RHP/HEX it is r, -r,
                    # s, -s, t, -t, top, bottom, which is the LAT=2 order (t = s - r points
                    # to element [-1,1,0]).
                    if s.kind not in ("rpp", "box", "rhp", "hex"):
                        raise Unsupported(f"lattice cells built from a whole {s.kind.upper()} are "
                                           "not supported (use planes, an RPP, a BOX or an RHP)")
                    if sign > 0:
                        raise Unsupported(f"a lattice cell must be the inside (-) of its "
                                           f"{s.kind.upper()}")
                    out += [self._plane_of(s, k, -1) for k in range(len(s.pieces))]
                else:
                    if s.facets is None or facet not in s.facets:
                        raise Unsupported(facet_error(s, sid, facet))
                    out.append(self._plane_of(s, facet - 1, sign))   # rejects curved facets
            elif s.kind in ("p", "px", "py", "pz"):
                out.append(self._plane_of(s, 0, sign))
            else:
                raise Unsupported(f"lattice cells must be bounded by planes; surface {sid} "
                                   f"is {s.kind.upper()}")
        return out

    # -- LAT=1 ----------------------------------------------------------------------------
    def _init_rect(self) -> None:
        U, C = self.U, self.C
        self.normals = [U[a] for a, _ in self.pairs]
        self.widths = [float(C[a] + C[b]) for a, b in self.pairs]
        self.lows = [float(-C[b]) for _, b in self.pairs]
        rows = list(self.normals)
        while len(rows) < 3:                    # 1-D / 2-D lattice: complete the basis
            if len(rows) == 1:
                t = np.cross(rows[0], [1.0, 0.0, 0.0])
                if np.linalg.norm(t) < 1e-6:
                    t = np.cross(rows[0], [0.0, 1.0, 0.0])
            else:
                t = np.cross(rows[0], rows[1])
            rows.append(t / np.linalg.norm(t))
        A = np.array(rows)
        if abs(np.linalg.det(A)) < 1e-9:
            raise Unsupported("the lattice cell's plane pairs are not independent")
        vecs = []
        for m in range(3):
            rhs = np.zeros(3)
            if m < len(self.widths):
                rhs[m] = self.widths[m]
            vecs.append(np.linalg.solve(A, rhs))
        self.vectors = np.array(vecs)            # rows: translation for +1 in i, j, k

    # -- LAT=2 ----------------------------------------------------------------------------
    def _init_hex(self) -> None:
        U, C = self.U, self.C
        e = np.cross(U[0], U[2])
        if np.linalg.norm(e) < 1e-9:
            raise Unsupported("the 1st and 3rd surfaces of a hexagonal lattice cell are parallel")
        e = e / np.linalg.norm(e)
        if any(abs(float(U[k] @ e)) > 1e-6 for k in range(6)):
            raise Unsupported("the six side planes of a hexagonal lattice cell must share one axis")
        # the face toward [-1,1,0] (5th) must lie between the [0,1,0] face (3rd) and the
        # [-1,0,0] face (2nd), turning the same way as from the 1st to the 3rd
        ex = U[0] - (U[0] @ e) * e
        ex /= np.linalg.norm(ex)
        ey = np.cross(e, ex)
        d3 = math.atan2(float(U[2] @ ey), float(U[2] @ ex))
        d5 = math.atan2(float(U[4] @ ey), float(U[4] @ ex))
        if not (d3 * d5 > 0 and abs(d3) + 1e-9 < abs(d5) < math.pi - 1e-9):
            raise Unsupported("hexagonal lattice: the 5th surface is not the face toward element "
                               "[-1,1,0] (MCNP order is +i, -i, +j, -j, [-1,1,0], [1,-1,0], +k, -k); "
                               "check the surface order on the cell card")
        order = [0, 2, 4, 1, 3, 5]               # faces toward a, b, b-a, -a, -b, a-b
        V = np.array([np.linalg.solve(np.array([U[order[q]], U[order[(q + 1) % 6]], e]),
                                      [C[order[q]], C[order[(q + 1) % 6]], 0.0]) for q in range(6)])
        center = V.mean(axis=0)

        def across(p: int) -> np.ndarray:        # translation that maps element 0 across face p
            q = order.index(p)
            return 2.0 * (0.5 * (V[q - 1] + V[q]) - center)

        a, b = across(0), across(2)
        pitch = min(np.linalg.norm(a), np.linalg.norm(b))
        if np.linalg.norm(across(4) - (b - a)) > 1e-6 * pitch:
            raise Unsupported("hexagonal lattice: the 5th surface is not the face toward element "
                               "[-1,1,0] (MCNP order is +i, -i, +j, -j, [-1,1,0], [1,-1,0], +k, -k); "
                               "check the surface order on the cell card")
        for p, want in ((1, -a), (3, -b), (5, a - b)):
            if np.linalg.norm(across(p) - want) > 1e-6 * pitch:
                raise Unsupported("hexagonal lattice element is not centrally symmetric")
        cvec = np.zeros(3)
        self.axial = None
        if len(self.pairs) == 4:
            w = float(C[6] + C[7])
            cvec = np.linalg.solve(np.array([U[0], U[2], U[6]]), [0.0, 0.0, w])
            self.axial = (U[6], float(-C[7]), w)
        self.center = center
        self.vectors = np.array([a, b, cvec])
        self._inv = np.linalg.inv(np.column_stack([a, b, e]))

    # -- point location ----------------------------------------------------------------------
    def locate(self, x, y, z):
        """Element indices and element-local coordinates of points (flat arrays).

        Returns (i, j, k, lx, ly, lz, ok); ``ok`` is False where no element was
        found (only possible through round-off at a hexagon corner)."""
        P = np.stack([np.asarray(x, float).ravel(), np.asarray(y, float).ravel(),
                      np.asarray(z, float).ravel()])
        m = P.shape[1]
        ok = np.ones(m, bool)
        if self.kind == 1:
            idx = []
            for q in range(3):
                if q < len(self.normals):
                    t = (self.normals[q] @ P - self.lows[q]) / self.widths[q]
                    idx.append(np.floor(t).astype(np.int64))
                else:
                    idx.append(np.zeros(m, np.int64))
            i, j, k = idx
        else:
            if self.axial is not None:
                un, lo, w = self.axial
                k = np.floor((un @ P - lo) / w).astype(np.int64)
            else:
                k = np.zeros(m, np.int64)
            Q = P - np.outer(self.vectors[2], k)
            coef = self._inv @ (Q - self.center[:, None])
            i0 = np.floor(coef[0]).astype(np.int64)
            j0 = np.floor(coef[1]).astype(np.int64)
            i = np.zeros(m, np.int64)
            j = np.zeros(m, np.int64)
            todo = np.ones(m, bool)
            a, b = self.vectors[0], self.vectors[1]
            sides = self.U[:6], self.C[:6] + self.tol
            for di in (0, 1, -1, 2):
                for dj in (0, 1, -1, 2):
                    if not todo.any():
                        break
                    ci, cj = i0 + di, j0 + dj
                    R = Q - np.outer(a, ci) - np.outer(b, cj)
                    inside = np.all(sides[0] @ R <= sides[1][:, None], axis=0)
                    take = todo & inside
                    i[take], j[take] = ci[take], cj[take]
                    todo &= ~take
            ok = ~todo
        L = P - self.vectors.T @ np.stack([i, j, k]).astype(float)
        return i, j, k, L[0], L[1], L[2], ok

    def element_field(self, lx, ly, lz) -> np.ndarray:
        """Plane distance field of element 0 (negative inside) at element-local points."""
        L = np.stack([lx, ly, lz])
        return np.max(self.U @ L - self.C[:, None], axis=0)
