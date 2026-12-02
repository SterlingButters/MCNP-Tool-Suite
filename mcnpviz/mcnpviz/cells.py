"""
Cut engines: which faces of a cell set are visible after a plane cut.

Both engines answer the same question as tetforge's MeshView: keep the cells whose
centroid lies on the negative side of the plane (n . x <= d), and draw the boundary of
what is kept -- outer faces plus the exposed faces on the cut -- each face labelled with
the cell it belongs to, so it can be coloured by that cell's value.

* ``StructuredCells``: FMESH voxels.  Cartesian (x, y, z) or cylindrical (r, z, theta).
  Neighbours are implicit, so a cut is a few array shifts.  Cylindrical voxels are drawn
  as curved sectors: each theta bin is split into facets of at most ``max_facet_deg``
  degrees (the colour is still the one voxel's); r = 0 has no inner face, and a full
  revolution wraps around in theta.
* ``UnstructuredCells``: UM elements (tets, wedges, hexes; quadratic ones by their corner
  nodes).  Face adjacency is computed once by sorting.

Each ``visible(kept)`` returns ``Faces``: points, triangle and quad blocks, and the owning
cell of every face.  ``kept`` may also be integer *labels* (-1 = not kept): then the faces
between kept cells of different labels are returned too, with the cell on their other side
in ``Faces.other``.  The views label cells by their error mask over all time bins, so the
faces between cells that are coloured and cells that are greyed (in any frame) exist, and
the grey cells can be drawn see-through.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np


def _labels(kept) -> np.ndarray:
    """bool kept -> labels 0 / -1; integer labels pass through."""
    k = np.asarray(kept)
    if k.dtype == bool:
        return np.where(k, 0, -1).astype(np.int64)
    return k.astype(np.int64)


@dataclass
class Faces:
    """A cut cell's faces: triangles and quads into shared points."""
    points: np.ndarray            # (n, 3)
    tris: np.ndarray              # (a, 3) into points
    quads: np.ndarray             # (b, 4)
    owner: np.ndarray             # (a + b,) cell index (tris first, then quads)
    edges: Optional[np.ndarray] = None     # (e, 2) cell edges on the visible faces
    other: Optional[np.ndarray] = None     # (a + b,) kept cell on the other side, or -1

    @property
    def n(self):
        return self.tris.shape[0] + self.quads.shape[0]


# =============================================================================== structured
class StructuredCells:
    """FMESH voxels on edges (ei, ej, ek): Cartesian x, y, z or cylindrical r, z, theta
    (theta in revolutions, z and r measured from ``origin``)."""

    def __init__(self, geometry, edges, origin=(0, 0, 0), axis=(0, 0, 1), vector=(1, 0, 0),
                 transform=None, max_facet_deg=6.0):
        self.cyl = geometry == "cyl"
        ei, ej, ek = (np.asarray(e, float) for e in edges)
        self.edges = (ei, ej, ek)
        self.shape = (ei.size - 1, ej.size - 1, ek.size - 1)
        ni, nj, nk = self.shape
        if self.cyl:
            dth = np.diff(ek) * 360.0
            m = np.maximum(1, np.ceil(dth / max_facet_deg - 1e-9)).astype(np.int64)
            self.full_turn = abs((ek[-1] - ek[0]) - 1.0) < 1e-9
            self.axis_at_zero = ei[0] <= 1e-12
        else:
            m = np.ones(nk, np.int64)
            self.full_turn = False
            self.axis_at_zero = False
        self.seg = m
        self.seg_start = np.concatenate([[0], np.cumsum(m)])
        nf = int(self.seg_start[-1])
        self.nf = nf
        # fine "k" node coordinates
        kf = np.concatenate([np.linspace(ek[k], ek[k + 1], m[k] + 1)[:-1] for k in range(nk)]
                            + [ek[-1:]])
        self.origin = np.asarray(origin, float)
        a = np.asarray(axis, float)
        self.axis = a / np.linalg.norm(a)
        v = np.asarray(vector, float)
        v = v - v @ self.axis * self.axis
        self.vector = v / np.linalg.norm(v)
        self.cross = np.cross(self.axis, self.vector)
        self.transform = transform
        # (r, z, theta) is a left-handed frame (r x z = -theta), and a TR may reflect: the
        # faces below are wound for a right-handed (i, j, k), so flip them when needed
        hand = -1.0 if self.cyl else 1.0
        if transform is not None:
            hand *= float(np.sign(np.linalg.det(np.asarray(transform[0], float))) or 1.0)
        self.flip = hand < 0
        I, J, K = np.meshgrid(ei, ej, kf, indexing="ij")
        self.points = self._to_main(self._local_to_xyz(I.ravel(), J.ravel(), K.ravel()))
        # centroids (for the cut) at the voxel's mid coordinates
        ci, cj, ck = (0.5 * (e[1:] + e[:-1]) for e in (ei, ej, ek))
        CI, CJ, CK = np.meshgrid(ci, cj, ck, indexing="ij")
        self.centroids = self._to_main(self._local_to_xyz(CI.ravel(), CJ.ravel(),
                                                          CK.ravel())).astype(np.float32)
        self.lo = self.points.min(0)
        self.hi = self.points.max(0)

    # -- coordinates -------------------------------------------------------------------
    def _local_to_xyz(self, i, j, k):
        if not self.cyl:
            return np.stack([i, j, k], 1)
        th = 2 * np.pi * k
        return (self.origin + j[:, None] * self.axis
                + i[:, None] * (np.cos(th)[:, None] * self.vector + np.sin(th)[:, None] * self.cross))

    def _to_main(self, p):
        if self.transform is None:
            return p
        R, O = self.transform                       # rows of R = auxiliary axes
        return p @ R + O

    def locate(self, p) -> Optional[Tuple[int, int, int]]:
        """Voxel (i, j, k) containing main-coordinate point p, or None."""
        p = np.asarray(p, float)
        if self.transform is not None:
            R, O = self.transform
            p = R @ (p - O)
        if self.cyl:
            d = p - self.origin
            z = d @ self.axis
            x, y = d @ self.vector, d @ self.cross
            q = (np.hypot(x, y), z, (np.arctan2(y, x) / (2 * np.pi)) % 1.0)
        else:
            q = p
        idx = []
        for a in range(3):
            e = self.edges[a]
            v = q[a]
            if a == 2 and self.cyl and self.full_turn:
                v = e[0] + (v - e[0]) % 1.0
            k = int(np.searchsorted(e, v, side="right") - 1)
            if k < 0 or k >= e.size - 1:
                if np.isclose(v, e[-1]):
                    k = e.size - 2
                elif np.isclose(v, e[0]):
                    k = 0
                else:
                    return None
            idx.append(k)
        return tuple(idx)

    @property
    def n_cells(self):
        return int(np.prod(self.shape))

    def flat(self, i, j, k):
        ni, nj, nk = self.shape
        return (np.asarray(i) * nj + np.asarray(j)) * nk + np.asarray(k)

    def _nid(self, i, j, s):
        nj = self.shape[1]
        return (np.asarray(i, np.int64) * (nj + 1) + np.asarray(j, np.int64)) * (self.nf + 1) \
            + np.asarray(s, np.int64)

    # -- exact cuts ----------------------------------------------------------------------
    def corner_range(self, n, d):
        """Per voxel: min and max of n . x - d over its (facet) corners."""
        ni, nj, nk = self.shape
        s = (self.points @ np.asarray(n, float) - d).reshape(ni + 1, nj + 1, self.nf + 1)
        out = []
        for red in (np.minimum, np.maximum):
            a = red(s[:-1], s[1:])
            a = red(a[:, :-1], a[:, 1:])                       # (ni, nj, nf + 1)
            st = self.seg_start
            b = red.reduceat(a, st[:-1], axis=2)              # over [st_k, st_k+1)
            b = red(b, a[:, :, st[1:]])                        # and the closing node
            out.append(b.reshape(-1))
        return out[0], out[1]

    def pieces(self, idx):
        """Convex pieces (one hex per facet) of voxels ``idx``: [(corners, edges, owner)]."""
        idx = np.asarray(idx, np.int64)
        ni, nj, nk = self.shape
        i, rem = np.divmod(idx, nj * nk)
        j, k = np.divmod(rem, nk)
        cnt = self.seg[k]
        rep = np.repeat(np.arange(idx.size), cnt)
        off = np.concatenate([[0], np.cumsum(cnt)[:-1]])
        s = self.seg_start[k][rep] + (np.arange(rep.size) - off[rep])
        i, j = i[rep], j[rep]
        ids = np.stack([self._nid(i, j, s), self._nid(i + 1, j, s), self._nid(i + 1, j + 1, s),
                        self._nid(i, j + 1, s), self._nid(i, j, s + 1), self._nid(i + 1, j, s + 1),
                        self._nid(i + 1, j + 1, s + 1), self._nid(i, j + 1, s + 1)], 1)
        return [(self.points[ids], HEX_EDGES, idx[rep])]

    # -- visible faces -----------------------------------------------------------------
    def _exposed(self, L, a, side):
        """Faces on side (+1 / -1) of axis a to draw, for labels L (-1 = not kept): kept
        cells whose neighbour there has another label (or is outside).  A face between two
        kept cells is reported once, from the cell below it (side +1).  Returns (cells
        (m, 3), flat index of the kept neighbour or -1)."""
        ni, nj, nk = self.shape
        nb = np.full_like(L, -1)
        sl_dst = [slice(None)] * 3
        sl_src = [slice(None)] * 3
        if side > 0:
            sl_dst[a], sl_src[a] = slice(0, -1), slice(1, None)
            nb[tuple(sl_dst)] = L[tuple(sl_src)]
            if a == 2 and self.full_turn:
                nb[:, :, -1] = L[:, :, 0]
        else:
            sl_dst[a], sl_src[a] = slice(1, None), slice(0, -1)
            nb[tuple(sl_dst)] = L[tuple(sl_src)]
            if a == 2 and self.full_turn:
                nb[:, :, 0] = L[:, :, -1]
            if a == 0 and self.axis_at_zero:
                nb[0, :, :] = L[0, :, :]                # r = 0: no inner face
        show = (L >= 0) & (nb != L)
        if side < 0:
            show &= nb < 0                              # shared faces come from below
        ijk = np.argwhere(show)
        if not ijk.size:
            return ijk, np.zeros(0, np.int64)
        i, j, k = ijk[:, 0].copy(), ijk[:, 1].copy(), ijk[:, 2].copy()
        has = nb[i, j, k] >= 0
        idx = [i, j, k]
        idx[a] = idx[a] + side
        if a == 2 and self.full_turn:
            idx[2] = idx[2] % nk
        other = np.where(has, self.flat(*[np.clip(x, 0, n - 1) for x, n in
                                          zip(idx, self.shape)]), -1)
        return ijk, other.astype(np.int64)

    def visible(self, kept: np.ndarray, with_edges: bool = False) -> Faces:
        L = _labels(kept).reshape(self.shape)
        quads, owners, others, edges = [], [], [], []
        for a in range(3):
            for side in (-1, 1):
                ijk, oth = self._exposed(L, a, side)
                if not ijk.size:
                    continue
                i, j, k = ijk[:, 0], ijk[:, 1], ijk[:, 2]
                own = self.flat(i, j, k)
                if a == 2:                              # theta (or z) faces: one quad each
                    s = self.seg_start[k + (side > 0)]
                    q = np.stack([self._nid(i, j, s), self._nid(i + 1, j, s),
                                  self._nid(i + 1, j + 1, s), self._nid(i, j + 1, s)], 1)
                    if side < 0:                        # (i x j) points to +k
                        q = q[:, ::-1]
                    quads.append(q)
                    owners.append(own)
                    others.append(oth)
                    if with_edges:
                        edges.append(np.stack([q, np.roll(q, -1, 1)], 2).reshape(-1, 2))
                    continue
                # faces spanning the k direction: split into the fine k segments
                cnt = self.seg[k]
                rep = np.repeat(np.arange(k.size), cnt)
                off = np.concatenate([[0], np.cumsum(cnt)[:-1]])
                s = self.seg_start[k][rep] + (np.arange(rep.size) - off[rep])
                ii, jj = i[rep], j[rep]
                if a == 0:
                    ia = ii + (side > 0)
                    q = np.stack([self._nid(ia, jj, s), self._nid(ia, jj + 1, s),
                                  self._nid(ia, jj + 1, s + 1), self._nid(ia, jj, s + 1)], 1)
                else:
                    ja = jj + (side > 0)
                    q = np.stack([self._nid(ii, ja, s), self._nid(ii, ja, s + 1),
                                  self._nid(ii + 1, ja, s + 1), self._nid(ii + 1, ja, s)], 1)
                if with_edges:
                    # voxel outline only: the two edges along k on every facet, and the two
                    # across k on the first (at s) / last (at s + 1) facet of each voxel face
                    first = s == self.seg_start[k][rep]
                    last = s + 1 == self.seg_start[k + 1][rep]
                    if a == 0:      # q = (j, s) (j+1, s) (j+1, s+1) (j, s+1)
                        along = [q[:, [0, 3]], q[:, [1, 2]]]
                        at_s, at_s1 = q[:, [0, 1]], q[:, [3, 2]]
                    else:           # q = (i, s) (i, s+1) (i+1, s+1) (i+1, s)
                        along = [q[:, [0, 1]], q[:, [3, 2]]]
                        at_s, at_s1 = q[:, [0, 3]], q[:, [1, 2]]
                    edges += along + [at_s[first], at_s1[last]]
                if side < 0:
                    q = q[:, ::-1]
                quads.append(q)
                owners.append(own[rep])
                others.append(oth[rep])
        if quads:
            Q = np.concatenate(quads)
            own = np.concatenate(owners)
            oth = np.concatenate(others)
            if self.flip:
                Q = Q[:, ::-1]
        else:
            Q = np.zeros((0, 4), np.int64)
            own = oth = np.zeros(0, np.int64)
        E = None
        if with_edges:
            E = np.concatenate(edges) if edges else np.zeros((0, 2), np.int64)
            E = np.unique(np.sort(E, 1), axis=0) if E.size else E
            E = E[E[:, 0] != E[:, 1]] if E.size else E
            if E.size:                                   # drop zero-length (r = 0) edges
                d = np.linalg.norm(self.points[E[:, 0]] - self.points[E[:, 1]], axis=1)
                E = E[d > 1e-12 * (float(np.ptp(self.points)) + 1.0)]
        return Faces(points=self.points, tris=np.zeros((0, 3), np.int64), quads=Q, owner=own,
                     edges=E, other=oth)


# =============================================================================== unstructured
# corner-node faces per element type (VTK / XDMF ordering)
_TET = ((1, 2, 3), (0, 3, 2), (0, 1, 3), (0, 2, 1))
_WEDGE = ((0, 1, 2), (3, 5, 4), (0, 3, 4, 1), (1, 4, 5, 2), (2, 5, 3, 0))
_HEX = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))
_FACES = {"tet": _TET, "wedge": _WEDGE, "hex": _HEX}
_KIND = {6: "tet", 38: "tet", 8: "wedge", 40: "wedge", 9: "hex", 48: "hex"}
_NCORNER = {"tet": 4, "wedge": 6, "hex": 8}


class UnstructuredCells:
    """Mixed linear elements (quadratic ones by their corners).  conn: (m, 8) -1 padded."""

    def __init__(self, nodes, elem_type, conn):
        P = np.asarray(nodes, float)
        conn = np.asarray(conn, np.int64)
        types = np.asarray(elem_type, np.int64)
        self.points = P
        self.conn = conn
        self.types = types
        m = conn.shape[0]
        kinds = np.array([_KIND.get(int(t), "") for t in types]) if m else np.zeros(0, str)
        if m and (kinds == "").any():
            bad = sorted(set(types[kinds == ""].tolist()))
            raise ValueError(f"unsupported element types {bad}")
        ncorner = np.array([_NCORNER[k] for k in kinds]) if m else np.zeros(0, int)
        cmask = np.arange(8)[None, :] < ncorner[:, None] if m else np.zeros((0, 8), bool)
        sums = np.where(cmask, P[np.maximum(conn, 0)].transpose(2, 0, 1), 0.0).sum(-1) \
            if m else np.zeros((3, 0))
        self.centroids = (sums / np.maximum(ncorner, 1)).T.astype(np.float32) if m \
            else np.zeros((0, 3), np.float32)
        F, owner = [], []
        for kind, faces in _FACES.items():
            sel = np.flatnonzero(kinds == kind)
            if not sel.size:
                continue
            for f in faces:
                q = np.full((sel.size, 4), -1, np.int64)
                q[:, :len(f)] = conn[sel][:, list(f)]
                F.append(q)
                owner.append(sel)
        F = np.concatenate(F) if F else np.zeros((0, 4), np.int64)
        owner = np.concatenate(owner) if owner else np.zeros(0, np.int64)
        # orient every face outward from its owner
        if F.shape[0]:
            a, b, c = P[F[:, 0]], P[F[:, 1]], P[F[:, 2]]
            nrm = np.cross(b - a, c - a)
            quad = F[:, 3] >= 0
            d = P[np.where(quad, F[:, 3], F[:, 0])]
            nrm[quad] = np.cross(c[quad] - a[quad], d[quad] - b[quad])
            fc = np.where(quad[:, None], (a + b + c + d) / 4, (a + b + c) / 3)
            flip = np.einsum("ij,ij->i", nrm, fc - self.centroids[owner]) < 0
            F[flip & ~quad, :3] = F[flip & ~quad][:, [0, 2, 1]]
            F[flip & quad] = F[flip & quad][:, [0, 3, 2, 1]]
        key = np.sort(F, 1)
        order = np.lexsort(key.T[::-1])
        ks = key[order]
        dup = np.zeros(order.size, bool)
        if order.size > 1:
            dup[1:] = np.all(ks[1:] == ks[:-1], axis=1)
        first = order[~dup]
        partner = np.full(order.size, -1, np.int64)
        partner[np.flatnonzero(dup) - 1] = owner[order[dup]]
        self.F = F[first]
        self.t0 = owner[first]
        self.t1 = partner[~dup]
        self.lo = P.min(0) if P.size else np.zeros(3)
        self.hi = P.max(0) if P.size else np.ones(3)

    @property
    def n_cells(self):
        return self.conn.shape[0]

    def corner_range(self, n, d):
        s = self.points @ np.asarray(n, float) - d
        sv = s[np.maximum(self.conn, 0)]
        pad = self.conn < 0
        return np.where(pad, np.inf, sv).min(1), np.where(pad, -np.inf, sv).max(1)

    def pieces(self, idx):
        idx = np.asarray(idx, np.int64)
        out = []
        kinds = np.array([_KIND[int(t)] for t in self.types[idx]]) if idx.size else np.zeros(0, str)
        for kind, nc, E in (("tet", 4, TET_EDGES), ("wedge", 6, WEDGE_EDGES), ("hex", 8, HEX_EDGES)):
            sel = idx[kinds == kind]
            if sel.size:
                out.append((self.points[self.conn[sel, :nc]], E, sel))
        return out

    def visible(self, kept: np.ndarray, with_edges: bool = False) -> Faces:
        L = _labels(kept)
        L0 = L[self.t0]
        L1 = np.where(self.t1 >= 0, L[np.maximum(self.t1, 0)], -1)
        diff = L0 != L1
        a = diff & (L0 >= 0)                    # as stored, outward from t0
        b = diff & (L0 < 0)                     # only t1 is kept: reverse
        F = np.concatenate([self.F[a], _reverse(self.F[b])])
        own = np.concatenate([self.t0[a], self.t1[b]])
        oth = np.concatenate([np.where(L1[a] >= 0, self.t1[a], -1),
                              np.full(int(b.sum()), -1, np.int64)])
        quad = F[:, 3] >= 0
        tris, quads = F[~quad, :3], F[quad]
        owner = np.concatenate([own[~quad], own[quad]])
        other = np.concatenate([oth[~quad], oth[quad]])
        E = None
        if with_edges:
            e = [np.stack([tris, np.roll(tris, -1, 1)], 2).reshape(-1, 2),
                 np.stack([quads, np.roll(quads, -1, 1)], 2).reshape(-1, 2)]
            E = np.concatenate(e)
            E = np.unique(np.sort(E, 1), axis=0) if E.size else E
        return Faces(points=self.points, tris=tris, quads=quads, owner=owner, edges=E,
                     other=other)

    def boundary_edges(self, faces: Faces, group: np.ndarray) -> np.ndarray:
        """Edges of the visible surface where faces of different groups (pseudo-cells)
        meet: the outlines of the regions on the drawn surface."""
        tri_e = np.stack([faces.tris, np.roll(faces.tris, -1, 1)], 2).reshape(-1, 2)
        quad_e = np.stack([faces.quads, np.roll(faces.quads, -1, 1)], 2).reshape(-1, 2)
        nt = faces.tris.shape[0]
        g = np.asarray(group)[faces.owner]
        gid = np.concatenate([np.repeat(g[:nt], 3), np.repeat(g[nt:], 4)])
        E = np.sort(np.concatenate([tri_e, quad_e]), 1)
        if not E.size:
            return np.zeros((0, 2), np.int64)
        order = np.lexsort((gid, E[:, 1], E[:, 0]))
        Es, gs = E[order], gid[order]
        same_edge = np.all(Es[1:] == Es[:-1], axis=1)
        diff = same_edge & (gs[1:] != gs[:-1])
        return Es[1:][diff]

    def locate(self, p, ray=None) -> Optional[int]:
        """Element containing point p (nearest centroids first, exact for tets)."""
        p = np.asarray(p, float)
        if self.n_cells == 0:
            return None
        d2 = ((self.centroids - p.astype(np.float32)) ** 2).sum(1)
        k = min(64, d2.size)
        cand = np.argpartition(d2, k - 1)[:k]
        cand = cand[np.argsort(d2[cand])]
        for c in cand:
            if _KIND[int(self.types[c])] == "tet":
                if _in_tet(self.points[self.conn[c, :4]], p):
                    return int(c)
            else:
                return int(c)
        return int(cand[0])


def _reverse(F):
    out = F.copy()
    quad = F[:, 3] >= 0
    out[~quad, :3] = F[~quad][:, [0, 2, 1]]
    out[quad] = F[quad][:, [0, 3, 2, 1]]
    return out


def _in_tet(T, p, tol=1e-6):
    M = np.stack([T[1] - T[0], T[2] - T[0], T[3] - T[0]], 1)
    try:
        lam = np.linalg.solve(M, p - T[0])
    except np.linalg.LinAlgError:
        return False
    return bool((lam >= -tol).all() and lam.sum() <= 1 + tol)


def cut_mask(centroids, n, d, show=None):
    """The elements kept by a cut (centroids on the kept side of n·x = d), and only those
    shown."""
    kept = centroids @ np.asarray(n, np.float32) <= d
    if show is not None:
        kept &= show
    return kept


# =============================================================================== exact cuts
HEX_EDGES = np.array([(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4),
                      (0, 4), (1, 5), (2, 6), (3, 7)])
WEDGE_EDGES = np.array([(0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3), (0, 3), (1, 4), (2, 5)])
TET_EDGES = np.array([(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)])


def plane_basis(n):
    """Two unit vectors spanning the plane with normal ``n``."""
    n = np.asarray(n, float)
    a = np.array([1.0, 0, 0]) if abs(n[0]) < 0.9 else np.array([0, 1.0, 0])
    u = np.cross(n, a)
    u /= np.linalg.norm(u)
    return u, np.cross(n, u)


def _snap(s, tol):
    """Signed distances within ``tol`` of the plane count as on it (exactly 0), so a plane
    through mesh nodes -- the usual case: a cut at a voxel boundary -- is not split by
    round-off into slivers."""
    return np.where(np.abs(s) <= tol, 0.0, s) if tol > 0 else s


def clip_polys(P, polys, n, d, tol=0.0):
    """Keep the part of each convex polygon (m, k) with n . x <= d.  Returns a triangle
    soup (t, 3, 3) and, for each triangle, the row of ``polys`` it came from."""
    polys = np.asarray(polys, np.int64)
    m, k = polys.shape
    if m == 0:
        return np.zeros((0, 3, 3)), np.zeros(0, np.int64)
    V = P[polys]                                        # (m, k, 3)
    s = _snap(V @ n - d, tol)
    nxt = np.roll(np.arange(k), -1)
    Vn, sn = V[:, nxt], s[:, nxt]
    keep_v = s <= 0
    cross = (s <= 0) != (sn <= 0)
    t = np.where(cross, s / np.where(cross, s - sn, 1.0), 0.0)
    I = V + t[..., None] * (Vn - V)
    # per edge: [vertex if inside, intersection if crossing]  -> (m, 2k) candidates
    cand = np.stack([V, I], 2).reshape(m, 2 * k, 3)
    ok = np.stack([keep_v, cross], 2).reshape(m, 2 * k)
    cnt = ok.sum(1)
    order = np.argsort(~ok, axis=1, kind="stable")      # valid candidates first, in order
    Q = np.take_along_axis(cand, order[..., None], 1)
    tris, rows = [], []
    for j in range(1, 2 * k - 1):
        sel = cnt >= j + 2
        if not sel.any():
            break
        tris.append(np.stack([Q[sel, 0], Q[sel, j], Q[sel, j + 1]], 1))
        rows.append(np.flatnonzero(sel))
    if not tris:
        return np.zeros((0, 3, 3)), np.zeros(0, np.int64)
    return np.concatenate(tris), np.concatenate(rows)


def slice_convex(C, edges, n, d, tol=0.0):
    """Cross-sections of convex cells with corners C (m, c, 3) by the plane n . x = d.
    Returns a triangle soup (t, 3, 3) and the cell row of each triangle."""
    m = C.shape[0]
    if m == 0:
        return np.zeros((0, 3, 3)), np.zeros(0, np.int64)
    s = _snap(C @ n - d, tol)
    a, b = edges[:, 0], edges[:, 1]
    sa, sb = s[:, a], s[:, b]
    cross = (sa < 0) != (sb < 0)
    t = np.where(cross, sa / np.where(cross, sa - sb, 1.0), 0.0)
    I = C[:, a] + t[..., None] * (C[:, b] - C[:, a])   # (m, ne, 3)
    cnt = cross.sum(1)
    u, v = plane_basis(n)
    w = np.where(cross[..., None], I, 0.0)
    cen = w.sum(1) / np.maximum(cnt, 1)[:, None]
    rel = I - cen[:, None]
    ang = np.arctan2(rel @ v, rel @ u)
    ang = np.where(cross, ang, np.inf)
    order = np.argsort(ang, axis=1)
    Q = np.take_along_axis(I, order[..., None], 1)
    tris, rows = [], []
    for j in range(1, edges.shape[0] - 1):
        sel = cnt >= j + 2
        if not sel.any():
            break
        tris.append(np.stack([Q[sel, 0], Q[sel, j], Q[sel, j + 1]], 1))
        rows.append(np.flatnonzero(sel))
    if not tris:
        return np.zeros((0, 3, 3)), np.zeros(0, np.int64)
    return np.concatenate(tris), np.concatenate(rows)


@dataclass
class Cut:
    """What a plane cut shows: intact faces (into ``points``) + triangles made by the cut
    (clipped faces and cross-sections), each labelled with its cell."""
    points: np.ndarray
    tris: np.ndarray
    quads: np.ndarray
    owner: np.ndarray              # per tri then quad
    soup: np.ndarray               # (t, 3, 3) cut-made triangles
    soup_owner: np.ndarray
    n_slice: int = 0               # how many soup triangles lie on the cut plane
    other: Optional[np.ndarray] = None        # per tri then quad: kept cell beyond, or -1
    soup_other: Optional[np.ndarray] = None

    @property
    def n_faces(self):
        return self.tris.shape[0] + self.quads.shape[0] + self.soup.shape[0]

    def merged(self):
        """(points, tris, quads, owner) with the soup appended as triangles."""
        P = np.concatenate([self.points, self.soup.reshape(-1, 3)])
        base = self.points.shape[0]
        st = base + np.arange(self.soup.shape[0] * 3).reshape(-1, 3)
        tris = np.concatenate([self.tris, st])
        owner = np.concatenate([self.owner[:self.tris.shape[0]], self.soup_owner,
                                self.owner[self.tris.shape[0]:]])
        return P, tris, self.quads, owner

    def merged_other(self):
        """The ``other`` side of every face of ``merged()``, in the same order."""
        nt = self.tris.shape[0]
        o = self.other if self.other is not None else np.full(self.owner.size, -1, np.int64)
        so = self.soup_other if self.soup_other is not None else \
            np.full(self.soup_owner.size, -1, np.int64)
        return np.concatenate([o[:nt], so, o[nt:]])


def as_planes(n, d=None):
    """(n, d) or [(n, d), ...] -> [(unit n, d), ...]."""
    pl = [(n, d)] if d is not None else list(n)
    out = []
    for nn, dd in pl:
        nn = np.asarray(nn, float)
        out.append((nn / (np.linalg.norm(nn) or 1.0), float(dd)))
    return out


def clip_soup(soup, planes, tol=0.0):
    """Clip a triangle soup (t, 3, 3) to n . x <= d for every plane.
    Returns (soup, row of the input triangle each output triangle came from)."""
    rows = np.arange(soup.shape[0])
    for n, d in planes:
        if not soup.shape[0]:
            break
        s = _snap(soup @ n - d, tol)
        inside = s.max(1) <= 0
        cross = ~inside & (s.min(1) < 0)
        keep, keep_rows = [soup[inside]], [rows[inside]]
        if cross.any():
            P = soup[cross].reshape(-1, 3)
            polys = np.arange(P.shape[0]).reshape(-1, 3)
            tri, r = clip_polys(P, polys, n, d, tol)
            keep.append(tri)
            keep_rows.append(rows[cross][r])
        soup, rows = np.concatenate(keep), np.concatenate(keep_rows)
    return soup, rows


def clip_segments(seg, planes, tol=0.0):
    """Clip segments (s, 2, 3) to n . x <= d for every plane. Returns (seg, row)."""
    rows = np.arange(seg.shape[0])
    seg = np.array(seg, float)
    for n, d in planes:
        if not seg.shape[0]:
            break
        s = _snap(seg @ n - d, tol)
        out = (s > 0).all(1)
        seg, s, rows = seg[~out], s[~out], rows[~out]
        cross = (s > 0).any(1)
        if cross.any():
            a, b = seg[cross, 0], seg[cross, 1]
            sa, sb = s[cross, 0], s[cross, 1]
            t = (sa / (sa - sb))[:, None]
            I = a + t * (b - a)
            new = np.where((sa > 0)[:, None, None], np.stack([I, b], 1), np.stack([a, I], 1))
            seg[cross] = new
    return seg, rows


def exact_cut(cells, n, d=None, show=None, labels=None) -> Cut:
    """Cut ``cells`` (Structured- or UnstructuredCells) exactly by one plane n . x = d, or by
    several (``n`` a list of (n, d), ``d`` None): what is kept is the part of every cell on
    the negative side of all planes. Cells wholly beyond any plane go, cells a plane crosses
    are clipped by all planes, and each plane's cross-sections (clipped by the others) fill
    the cut faces. ``show``: per-cell mask (hidden cells are left out entirely). ``labels``:
    per-cell integers; faces between kept cells of different labels are kept as well
    (see ``visible``), with the cell beyond them in ``Cut.other``."""
    planes = as_planes(n, d)
    tol = 1e-9 * (float(np.linalg.norm(np.asarray(cells.hi) - np.asarray(cells.lo))) + 1.0)
    alive = np.ones(cells.n_cells, bool) if show is None else np.asarray(show, bool)
    kept = alive.copy()
    crossed = []                                   # per plane: cells it straddles
    for pn, pd in planes:
        smin, smax = cells.corner_range(pn, pd)
        kept &= (smin < -tol) | (smax <= tol)      # some part on the kept side
        crossed.append((smin < -tol) & (smax > tol))
    straddle_any = np.zeros(cells.n_cells, bool)
    crossed = [kept & c for c in crossed]
    for c in crossed:
        straddle_any |= c
    lab = np.zeros(cells.n_cells, np.int64) if labels is None else \
        np.asarray(labels, np.int64)
    F = cells.visible(np.where(kept, lab, -1))
    P = F.points
    nt = F.tris.shape[0]
    soups, sowners, sothers = [], [], []
    keep_t = np.ones(nt, bool)
    keep_q = np.ones(F.quads.shape[0], bool)
    if straddle_any.any():
        # faces of crossed cells that any plane crosses: clip them by all planes
        for blk, keep, off in ((F.tris, keep_t, 0), (F.quads, keep_q, nt)):
            if not blk.shape[0]:
                continue
            own = F.owner[off:off + blk.shape[0]]
            oth = F.other[off:off + blk.shape[0]]
            crossing = np.zeros(blk.shape[0], bool)
            gone = np.zeros(blk.shape[0], bool)
            for i, (pn, pd) in enumerate(planes):
                sv = _snap(P[blk] @ pn - pd, tol)
                crossing |= (sv.max(1) > 0) & (sv.min(1) < 0)
                gone |= (sv.min(1) > 0) | (crossed[i][own] & (sv.min(1) >= 0))
            crossing &= ~gone
            keep &= ~crossing & ~gone
            if crossing.any():
                # triangulate the crossing faces (fans), then clip by every plane
                sub = blk[crossing]
                k = sub.shape[1]
                tri = np.concatenate([P[sub[:, [0, j, j + 1]]] for j in range(1, k - 1)])
                row = np.tile(np.arange(sub.shape[0]), k - 2)
                tri, r2 = clip_soup(tri, planes, tol)
                soups.append(tri)
                rows = np.flatnonzero(crossing)[row[r2]]
                sowners.append(own[rows])
                sothers.append(oth[rows])
    n_clip = sum(s.shape[0] for s in soups)
    n_slice = 0
    for i, (pn, pd) in enumerate(planes):
        if not crossed[i].any():
            continue
        others = [pl for j, pl in enumerate(planes) if j != i]
        for C, E, own in cells.pieces(np.flatnonzero(crossed[i])):
            tri, row = slice_convex(C, E, pn, pd, tol)
            if others:
                tri, r2 = clip_soup(tri, others, tol)
                row = row[r2]
            soups.append(tri)
            sowners.append(own[row])
            sothers.append(np.full(row.size, -1, np.int64))
            n_slice += tri.shape[0]
    soup = np.concatenate(soups) if soups else np.zeros((0, 3, 3))
    sown = np.concatenate(sowners) if sowners else np.zeros(0, np.int64)
    soth = np.concatenate(sothers) if sothers else np.zeros(0, np.int64)
    owner = np.concatenate([F.owner[:nt][keep_t], F.owner[nt:][keep_q]])
    other = np.concatenate([F.other[:nt][keep_t], F.other[nt:][keep_q]])
    cut = Cut(points=P, tris=F.tris[keep_t], quads=F.quads[keep_q], owner=owner,
              soup=soup, soup_owner=sown, n_slice=n_slice, other=other, soup_other=soth)
    cut.n_clip = n_clip
    return cut


def cell_edges(points, tris, quads, owner, tol=None, crease_deg=25.0, owners=False):
    """Edges to outline cells on the drawn surface: where faces of different cells meet,
    where faces of the same cell meet at a crease (a voxel's or tet's corner; the facets of
    a curved voxel face meet at a few degrees and stay unlined), and the rim (edges used by
    one face only).  Points are welded by position first, so faces made separately
    (cross-sections, clipped faces, curved-voxel facets) still find their neighbours."""
    if tol is None:
        tol = 1e-7 * (float(np.ptp(points)) + 1.0)
    if not (tris.size or quads.size):
        z = np.zeros((0, 2), np.int64)
        return (z, z.copy()) if owners else z
    q = np.round(points / tol).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    nt = tris.shape[0]
    P = np.asarray(points, float)

    def normals(F):
        if not F.size:
            return np.zeros((0, 3))
        k = F.shape[1]
        c = P[F].mean(1)
        nrm = np.zeros((F.shape[0], 3))
        for j in range(k):                                  # Newell-like sum, any polygon
            nrm += np.cross(P[F[:, j]] - c, P[F[:, (j + 1) % k]] - c)
        return nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-300)

    e = [np.stack([tris, np.roll(tris, -1, 1)], 2).reshape(-1, 2),
         np.stack([quads, np.roll(quads, -1, 1)], 2).reshape(-1, 2)]
    E_orig = np.concatenate(e)
    E = inv[E_orig]
    own = np.concatenate([np.repeat(owner[:nt], 3), np.repeat(owner[nt:], 4)])
    nrm = np.concatenate([np.repeat(normals(tris), 3, 0), np.repeat(normals(quads), 4, 0)])
    E_s = np.sort(E, 1)
    good = E_s[:, 0] != E_s[:, 1]
    E_s, own, E_orig, nrm = E_s[good], own[good], E_orig[good], nrm[good]
    if not E_s.size:
        z = np.zeros((0, 2), np.int64)
        return (z, z.copy()) if owners else z
    order = np.lexsort((own, E_s[:, 1], E_s[:, 0]))
    Es, os_, Eo, Ns = E_s[order], own[order], E_orig[order], nrm[order]
    start = np.ones(Es.shape[0], bool)
    start[1:] = np.any(Es[1:] != Es[:-1], axis=1)
    gid = np.cumsum(start) - 1
    n_in = np.bincount(gid)
    first = np.flatnonzero(start)
    diff = np.zeros(gid.max() + 1, bool)
    np.logical_or.at(diff, gid, os_ != os_[first][gid])
    cos = np.einsum("ij,ij->i", Ns, Ns[first][gid])
    crease = np.zeros(gid.max() + 1, bool)
    np.logical_or.at(crease, gid, cos < np.cos(np.deg2rad(crease_deg)))
    draw = (n_in == 1) | diff | crease
    if not owners:
        return Eo[first][draw]
    last = np.r_[first[1:], Es.shape[0]] - 1        # groups are sorted by owner
    return Eo[first][draw], np.stack([os_[first][draw], os_[last][draw]], 1)


# =============================================================================== fog grids
# Volume rendering (vtk.js) needs values on a regular grid: each grid point takes the value
# of the cell it lies in (or none).  The grid is fixed per mesh; values come per frame.
_TET_OF = {"tet": ((0, 1, 2, 3),),
           "wedge": ((0, 1, 2, 5), (0, 1, 5, 4), (0, 4, 5, 3)),
           "hex": ((0, 1, 2, 6), (0, 2, 3, 6), (0, 3, 7, 6), (0, 7, 4, 6), (0, 4, 5, 6),
                   (0, 5, 1, 6))}


def fog_grid(lo, hi, n_points):
    """A regular grid of about ``n_points`` cell-centred samples over the box:
    (dims (3,), origin (3,), spacing (3,))."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    span = np.maximum(hi - lo, 1e-12)
    h = (float(np.prod(span)) / max(int(n_points), 8)) ** (1 / 3)
    dims = np.maximum(2, np.round(span / h)).astype(np.int64)
    spacing = span / dims
    return dims, lo + 0.5 * spacing, spacing


def grid_points(dims, origin, spacing):
    """Grid point coordinates in vtk order (x fastest, then y, then z)."""
    nx, ny, nz = (int(v) for v in dims)
    k, j, i = np.meshgrid(np.arange(nz), np.arange(ny), np.arange(nx), indexing="ij")
    ijk = np.stack([i.ravel(), j.ravel(), k.ravel()], 1)
    return origin + ijk * spacing


def _structured_cell_of(cells: "StructuredCells", P):
    """Flat voxel index of every point (n, 3), -1 outside the mesh (vectorized locate)."""
    P = np.asarray(P, float)
    if cells.transform is not None:
        R, O = cells.transform
        P = (P - O) @ R.T
    if cells.cyl:
        d = P - cells.origin
        q = np.stack([np.hypot(d @ cells.vector, d @ cells.cross), d @ cells.axis,
                      (np.arctan2(d @ cells.cross, d @ cells.vector) / (2 * np.pi)) % 1.0], 1)
    else:
        q = P
    out = np.zeros(P.shape[0], np.int64)
    ok = np.ones(P.shape[0], bool)
    stride = (cells.shape[1] * cells.shape[2], cells.shape[2], 1)
    for a in range(3):
        e = cells.edges[a]
        v = q[:, a]
        if a == 2 and cells.cyl and cells.full_turn:
            v = e[0] + (v - e[0]) % 1.0
        k = np.searchsorted(e, v, side="right") - 1
        k = np.where(np.isclose(v, e[-1]), e.size - 2, k)
        ok &= (k >= 0) & (k < e.size - 1)
        out += np.clip(k, 0, e.size - 2) * stride[a]
    return np.where(ok, out, -1)


def _unstructured_cell_of_grid(cells: "UnstructuredCells", dims, origin, spacing,
                               chunk=4_000_000):
    """Element of every grid point, -1 outside: each element (split into tets) marks the
    grid points inside it, found among the points of its bounding box."""
    dims = np.asarray(dims, np.int64)
    out = np.full(int(np.prod(dims)), -1, np.int64)
    kinds = np.array([_KIND[int(t)] for t in cells.types]) if cells.n_cells else np.zeros(0, str)
    tets, elem = [], []
    for kind, split in _TET_OF.items():
        sel = np.flatnonzero(kinds == kind)
        for t in split:
            if sel.size:
                tets.append(cells.conn[sel][:, list(t)])
                elem.append(sel)
    if not tets:
        return out
    T = cells.points[np.concatenate(tets)]                   # (m, 4, 3)
    elem = np.concatenate(elem)
    M = (T[:, 1:] - T[:, :1]).transpose(0, 2, 1)             # columns: edges from vertex 0
    det = np.linalg.det(M)
    good = np.abs(det) > 1e-14 * (np.abs(M).max(axis=(1, 2)) ** 3 + 1e-300)
    T, M, elem = T[good], M[good], elem[good]
    Minv = np.linalg.inv(M)
    lo = np.ceil((T.min(1) - origin) / spacing - 1e-9).astype(np.int64)
    hi = np.floor((T.max(1) - origin) / spacing + 1e-9).astype(np.int64)
    lo = np.maximum(lo, 0)
    hi = np.minimum(hi, dims - 1)
    ext = np.maximum(hi - lo + 1, 0)
    cnt = ext.prod(1)
    has = np.flatnonzero(cnt > 0)
    csum = np.cumsum(cnt[has])
    start = 0
    while start < has.size:
        base = csum[start - 1] if start else 0
        stop = int(np.searchsorted(csum, base + chunk, side="right"))
        stop = max(stop, start + 1)
        ids = has[start:stop]
        c = cnt[ids]
        rep = np.repeat(np.arange(ids.size), c)
        off = np.arange(rep.size) - np.repeat(np.cumsum(c) - c, c)
        e = ext[ids][rep]
        i = off % e[:, 0]
        j = (off // e[:, 0]) % e[:, 1]
        k = off // (e[:, 0] * e[:, 1])
        g = lo[ids][rep] + np.stack([i, j, k], 1)
        p = origin + g * spacing
        lam = np.einsum("nij,nj->ni", Minv[ids][rep], p - T[ids][rep, 0])
        inside = (lam >= -1e-9).all(1) & (lam.sum(1) <= 1 + 1e-9)
        flat = g[:, 0] + dims[0] * (g[:, 1] + dims[1] * g[:, 2])
        out[flat[inside]] = elem[ids][rep[inside]]
        start = stop
    return out


def cell_of_grid(cells, dims, origin, spacing):
    """Cell index (or -1) of every point of a fog grid, in vtk order."""
    if isinstance(cells, StructuredCells):
        return _structured_cell_of(cells, grid_points(dims, origin, spacing))
    return _unstructured_cell_of_grid(cells, dims, origin, spacing)
