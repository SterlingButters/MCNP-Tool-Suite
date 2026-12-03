"""
Reference geometry for vtk.js: what is drawn over tally results, and the 3-D view of an
MCNP deck's CSG geometry (``mcnpviz.csg``, formerly mcnp_plotly).

    geo = CSGGeometry(model, bounds=None, resolution=80)     # CSG cells of an input deck
    geo = UMGeometry("model.eeout.h5")                        # pseudo-cells of a UM model
    geo.surfaces(n, d, hidden)      surfaces on the kept side -> (points, tris, cell per tri)
    geo.outlines(n, d, hidden)      where the plane cuts them -> segments (s, 2, 3), cell
    geo.caps(n, d, hidden, ...)     (CSG) the cut face filled per cell (pixel runs) -> quads

CSG: each innermost cell's closed surface is computed once (marching cubes on the CSG
pseudo-distance field, as ``csg.plot_3d`` does), following FILLs, lattices and TRCL, so
every copy of a repeated cell is part of one mesh.  UM (the "CAD" geometry of an unstructured-mesh model): the
faces between different pseudo-cells and on the outside of the mesh, exactly as meshed.
Either way a cut only clips those triangles against the plane, exactly, so moving the plane
is fast; the triangles the plane crosses give the outline, one segment per triangle.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np

from . import csg
from .cells import as_planes, clip_segments, clip_soup, plane_basis
from .colors import categorical, OTHER


class TriangleGeometry:
    """Cell surfaces as one indexed triangle mesh: V (n, 3), F (m, 3), owner (m,) cell."""
    V: np.ndarray
    F: np.ndarray
    owner: np.ndarray
    lo: np.ndarray
    hi: np.ndarray
    skipped: Dict[int, str]

    def _mask(self, hidden):
        if not hidden:
            return np.ones(self.F.shape[0], bool)
        return ~np.isin(self.owner, np.asarray(sorted(hidden), np.int64))

    def surfaces(self, n, d=None, hidden=()):
        """Cell surfaces on the kept side (n . x <= d, or of every plane when ``n`` is a
        list of (n, d) and ``d`` None).  Returns (points, tris, owner): untouched
        triangles stay indexed; clipped ones are appended."""
        planes = as_planes(n, d)
        live = self._mask(hidden)
        F, own = self.F[live], self.owner[live]
        if not F.size:
            return np.zeros((0, 3)), np.zeros((0, 3), np.int64), np.zeros(0, np.int64)
        inside = np.ones(F.shape[0], bool)
        gone = np.zeros(F.shape[0], bool)
        for pn, pd in planes:
            sv = (self.V @ pn - pd)[F]
            inside &= sv.max(1) <= 0
            gone |= sv.min(1) >= 0
        gone &= ~inside
        crossing = ~inside & ~gone
        sub = self.V[F[crossing]]
        tri, row = clip_soup(sub, planes)
        base = self.V.shape[0]
        P = np.concatenate([self.V, tri.reshape(-1, 3)])
        T = np.concatenate([F[inside], base + np.arange(tri.shape[0] * 3).reshape(-1, 3)])
        O = np.concatenate([own[inside], own[crossing][row]])
        return P, T, O

    def outlines(self, n, d=None, hidden=()):
        """Where the plane(s) cut the cell surfaces: segments (s, 2, 3) and their cells.
        With several planes each one's segments are clipped by the others."""
        planes = as_planes(n, d)
        if len(planes) > 1:
            segs, owns = [], []
            for i, (pn, pd) in enumerate(planes):
                sg, ow = self.outlines(pn, pd, hidden)
                sg, r = clip_segments(sg, [pl for j, pl in enumerate(planes) if j != i])
                segs.append(sg)
                owns.append(ow[r])
            return np.concatenate(segs), np.concatenate(owns)
        n, d = planes[0]
        live = self._mask(hidden)
        F, own = self.F[live], self.owner[live]
        if not F.size:
            return np.zeros((0, 2, 3)), np.zeros(0, np.int64)
        sv = (self.V @ n - d)[F]
        neg = sv < 0
        cnt = neg.sum(1)
        sel = (cnt == 1) | (cnt == 2)
        T, S = self.V[F[sel]], sv[sel]
        odd = np.where(cnt[sel] == 1, np.argmax(neg[sel], 1), np.argmin(neg[sel], 1))
        k = np.arange(T.shape[0])
        a, b, c = odd, (odd + 1) % 3, (odd + 2) % 3
        Pa, Pb, Pc = T[k, a], T[k, b], T[k, c]
        sa, sb, sc = S[k, a], S[k, b], S[k, c]
        I1 = Pa + (sa / (sa - sb))[:, None] * (Pb - Pa)
        I2 = Pa + (sa / (sa - sc))[:, None] * (Pc - Pa)
        return np.stack([I1, I2], 1), own[sel]


    def section_caps(self, n, d=None, hidden=(), max_slabs: int = 2000):
        """The cut face(s) filled, part by part: triangles (t, 3, 3) and their owners.

        Each closed part's surface cut by the plane gives closed loops (``outlines``);
        what lies inside them (even-odd, so a hollow part keeps its hole) is filled by
        a trapezoid sweep across the plane, with breaks at every loop vertex, so the fill
        follows the loops exactly.  With several planes, each plane's face is clipped by
        the others.  Parts whose surface is not closed get whatever even-odd makes of it."""
        planes = as_planes(n, d)
        tris, owns = [], []
        for i, (pn, pd) in enumerate(planes):
            S, own = TriangleGeometry.outlines(self, pn, pd, hidden)
            if not S.shape[0]:
                continue
            u, v = plane_basis(pn)
            origin = pd * np.asarray(pn, float) / float(np.dot(pn, pn))
            for c in np.unique(own):
                seg = S[own == c]
                T2 = _fill_loops(np.stack([seg @ u, seg @ v], -1), max_slabs)
                if not T2.shape[0]:
                    continue
                T3 = origin + T2[..., :1] * u + T2[..., 1:] * v
                others = [pl for j, pl in enumerate(planes) if j != i]
                if others:
                    T3, _ = clip_soup(T3, others)
                tris.append(T3)
                owns.append(np.full(T3.shape[0], c, np.int64))
        if not tris:
            return np.zeros((0, 3, 3)), np.zeros(0, np.int64)
        return np.concatenate(tris), np.concatenate(owns)


def _fill_loops(seg: np.ndarray, max_slabs: int = 2000) -> np.ndarray:
    """Triangles (t, 3, 2) filling the inside (even-odd) of closed loops given as 2-D
    segments (m, 2, 2).  The plane is cut into slabs between consecutive vertex heights
    (v): inside a slab no loop vertex lies, so every segment crossing it is one straight
    edge and the inside is a run of trapezoids between pairs of edges, sorted along u.
    Beyond ``max_slabs`` distinct heights the slabs are evenly spaced instead (edges
    are then taken as straight across a slab: a loop vertex inside it is cut off)."""
    if not seg.shape[0]:
        return np.zeros((0, 3, 2))
    ua, va, ub, vb = seg[:, 0, 0], seg[:, 0, 1], seg[:, 1, 0], seg[:, 1, 1]
    keep = va != vb                                   # (level edges add no crossing)
    ua, va, ub, vb = ua[keep], va[keep], ub[keep], vb[keep]
    if not ua.size:
        return np.zeros((0, 3, 2))
    lo, hi = np.minimum(va, vb), np.maximum(va, vb)
    span = float(hi.max() - lo.min()) or 1.0
    levels = np.unique(np.round(np.concatenate([va, vb]) / (1e-9 * span)) * (1e-9 * span))
    if levels.size > max_slabs + 1:
        levels = np.linspace(levels[0], levels[-1], max_slabs + 1)
    slope = (ub - ua) / (vb - va)
    out = []
    for v0, v1 in zip(levels[:-1], levels[1:]):
        if v1 - v0 <= 1e-12 * span:
            continue
        vm = 0.5 * (v0 + v1)
        k = np.flatnonzero((lo < vm) & (hi > vm))
        if k.size < 2:
            continue
        um = ua[k] + (vm - va[k]) * slope[k]
        k = k[np.argsort(um, kind="stable")]
        if k.size % 2:                                  # an open loop: drop the last edge
            k = k[:-1]
        a0 = ua[k] + (v0 - va[k]) * slope[k]
        a1 = ua[k] + (v1 - va[k]) * slope[k]
        l0, r0, l1, r1 = a0[0::2], a0[1::2], a1[0::2], a1[1::2]
        y0, y1 = np.full(l0.size, v0), np.full(l0.size, v1)
        p00, p10 = np.stack([l0, y0], -1), np.stack([r0, y0], -1)
        p01, p11 = np.stack([l1, y1], -1), np.stack([r1, y1], -1)
        out.append(np.stack([p00, p10, p11], 1))
        out.append(np.stack([p00, p11, p01], 1))
    if not out:
        return np.zeros((0, 3, 2))
    T = np.concatenate(out)
    area = 0.5 * np.abs((T[:, 1, 0] - T[:, 0, 0]) * (T[:, 2, 1] - T[:, 0, 1])
                        - (T[:, 2, 0] - T[:, 0, 0]) * (T[:, 1, 1] - T[:, 0, 1]))
    return T[area > 1e-14 * span * span]


class CSGGeometry(TriangleGeometry):
    """A deck's cells as triangle surfaces (marching cubes on the evaluator's fields, once) for
    the vtk.js view."""
    def __init__(self, model: "csg.MCNPModel", bounds=None, resolution: int = 80,
                 cells: Optional[Iterable[int]] = None, include_void: bool = True,
                 hide_zero_importance: bool = True, cache_mb: float = 256.0):
        self.model = model
        b = model.guess_bounds() if bounds is None else tuple(float(x) for x in bounds)
        self.bounds = b
        self.lo = np.array(b[0::2], float)
        self.hi = np.array(b[1::2], float)
        grid = csg._make_grid3d(model, b, resolution, cache_mb)
        self.surf: Dict[int, Tuple[np.ndarray, np.ndarray]] = {}
        # one field per innermost cell, through FILLs, lattices and TRCL (every copy of a
        # repeated cell in one mesh, in real-world coordinates)
        walker = csg._FieldWalker(model, grid, key="cell", cache_mb=cache_mb,
                                  hide_dead=hide_zero_importance,
                                  explicit=None if cells is None else set(cells)).run()
        self.skipped: Dict[int, str] = dict(walker.skipped)
        order = list(model.cells)
        for cid in sorted(walker.fields, key=order.index):
            c = model.cells[cid]
            if cells is None and c.is_void and not include_void:
                continue
            m = csg._mesh_for(grid, walker.fields[cid], None)
            if m is not None:
                v, f = m
                self.surf[cid] = (v.astype(np.float64), f.astype(np.int64))
        # one big indexed mesh for vectorized clipping
        vs, fs, owner, base = [], [], [], 0
        for cid, (v, f) in self.surf.items():
            vs.append(v)
            fs.append(f + base)
            owner.append(np.full(f.shape[0], cid, np.int64))
            base += v.shape[0]
        self.V = np.concatenate(vs) if vs else np.zeros((0, 3))
        self.F = np.concatenate(fs) if fs else np.zeros((0, 3), np.int64)
        self.owner = np.concatenate(owner) if owner else np.zeros(0, np.int64)
        mats = sorted({c.mat for c in model.cells.values() if c.mat > 0})
        self.mat_color = {m: categorical(i) for i, m in enumerate(mats)}
        # cells a ray can end in that the grid is too coarse to mesh (thin clad in a whole
        # core): no surface here, but listed in the legend so a traced view can hide them
        self.unmeshed: List[int] = []

    # ------------------------------------------------------------------ queries
    @property
    def cell_ids(self) -> List[int]:
        return list(self.surf)

    @property
    def legend_cells(self) -> List[int]:
        order = list(self.model.cells)
        return sorted(set(self.surf) | set(self.unmeshed), key=order.index)

    def cell_label(self, cid):
        c = self.model.cells[cid]
        if c.mat == 0:
            return f"cell {cid} (void)"
        rho = "" if c.density is None else (f", {-c.density:g} g/cm³" if c.density < 0
                                            else f", {c.density:g} atoms/b·cm")
        return f"cell {cid}, {self.model.material_label(c.mat, 'mat {}')}{rho}"

    def color(self, cid) -> str:
        c = self.model.cells[cid]
        return "#e1e0d9" if c.mat == 0 else self.mat_color.get(c.mat, OTHER)

    def legend_groups(self):
        """Cells grouped by material (void last), for ``scene.Legend``."""
        groups = {}
        for cid in self.legend_cells:
            m = self.model.cells[cid].mat
            groups.setdefault(m, []).append(cid)
        out = []
        for m in sorted(groups, key=lambda x: (x == 0, x)):
            name = "void" if m == 0 else self.model.material_label(m, "mat {}")
            col = "#e1e0d9" if m == 0 else self.mat_color.get(m, OTHER)
            out.append((name, col, [(str(c), f"cell {c}", col) for c in groups[m]]))
        return out

    def which_cell(self, p) -> Optional[int]:
        """The innermost drawn cell containing point p (through fills), or None."""
        P = np.asarray(p, float).reshape(1, 3)
        try:
            cid = int(csg.Classifier(self.model).run(P[:, 0], P[:, 1], P[:, 2])[0][0])
        except csg.Unsupported:
            return None
        return cid if cid in self.surf else None

    # ------------------------------------------------------------------ cuts
    def caps(self, n, d=None, hidden=(), resolution=320):
        """The cut face filled cell by cell, as horizontal pixel runs (quads) in the plane;
        only where the plane is inside the geometry box.  Returns (quads (q, 4, 3), cell).
        With several planes, every plane gets its face, without the pixels beyond the
        other planes."""
        planes = as_planes(n, d)
        if len(planes) > 1:
            qs, os_ = [], []
            for i, (pn, pd) in enumerate(planes):
                q, o = self._caps(pn, pd, hidden, resolution,
                                  [pl for j, pl in enumerate(planes) if j != i])
                qs.append(q)
                os_.append(o)
            return np.concatenate(qs), np.concatenate(os_)
        return self._caps(*planes[0], hidden, resolution, [])

    def _caps(self, n, d, hidden, resolution, others):
        n = np.asarray(n, float)
        u, v = plane_basis(n)
        corners = np.array([[x, y, z] for x in (self.lo[0], self.hi[0])
                            for y in (self.lo[1], self.hi[1]) for z in (self.lo[2], self.hi[2])])
        pu, pv = corners @ u, corners @ v
        umin, umax, vmin, vmax = pu.min(), pu.max(), pv.min(), pv.max()
        span = max(umax - umin, vmax - vmin)
        h = span / resolution
        nu = max(2, int(np.ceil((umax - umin) / h)))
        nv = max(2, int(np.ceil((vmax - vmin) / h)))
        us = umin + (np.arange(nu) + 0.5) * (umax - umin) / nu
        vs = vmin + (np.arange(nv) + 0.5) * (vmax - vmin) / nv
        UU, VV = np.meshgrid(us, vs)
        P = d * n + UU[..., None] * u + VV[..., None] * v
        inbox = np.all((P >= self.lo - 1e-9) & (P <= self.hi + 1e-9), axis=-1)
        for on, od in others:                        # pixels the other planes cut away
            inbox &= P @ on <= od + 1e-9
        X, Y, Z = P[..., 0], P[..., 1], P[..., 2]
        lab = np.full(X.shape, -1, np.int64)
        try:                                         # innermost cell per pixel, through fills
            ids = csg.Classifier(self.model).run(X.ravel(), Y.ravel(), Z.ravel())[0]
            ids = np.asarray(ids, np.int64).reshape(X.shape)
        except csg.Unsupported:
            ids = lab
        keep = np.isin(ids, np.array([c for c in self.surf if c not in
                                      {int(h) for h in hidden}], np.int64)) & inbox
        lab[keep] = ids[keep]
        # runs of equal labels along u, per row
        du, dv = (umax - umin) / nu, (vmax - vmin) / nv
        quads, owner = [], []
        for r in range(nv):
            row = lab[r]
            change = np.flatnonzero(np.diff(row)) + 1
            starts = np.concatenate([[0], change])
            ends = np.concatenate([change, [nu]])
            for s0, s1 in zip(starts, ends):
                c = row[s0]
                if c < 0:
                    continue
                u0, u1 = umin + s0 * du, umin + s1 * du
                v0, v1 = vmin + r * dv, vmin + (r + 1) * dv
                quads.append([[u0, v0], [u1, v0], [u1, v1], [u0, v1]])
                owner.append(c)
        if not quads:
            return np.zeros((0, 4, 3)), np.zeros(0, np.int64)
        Q = np.asarray(quads)
        Q3 = d * n + Q[..., 0:1] * u + Q[..., 1:2] * v
        return Q3, np.asarray(owner, np.int64)


class UMGeometry(TriangleGeometry):
    """The pseudo-cells of an unstructured-mesh model (an EEOUT / UM HDF5 file) as
    reference geometry: faces on the outside of the mesh and between different
    pseudo-cells.  A face between cells A and B is kept twice (once per cell), so hiding
    one cell in the legend still leaves the other closed."""

    def __init__(self, path):
        from . import h5io
        from .cells import UnstructuredCells, _reverse
        um = h5io.read_um(path)
        self.um = um
        self.path = path
        cells = UnstructuredCells(um.nodes, um.elem_type, um.conn)
        self.cells = cells
        g = np.asarray(um.elem_cell, np.int64)
        t0, t1 = cells.t0, cells.t1
        other = np.where(t1 >= 0, g[np.maximum(t1, 0)], -1)
        outer = t1 < 0
        iface = ~outer & (g[t0] != other)
        Fq = np.concatenate([cells.F[outer], cells.F[iface], _reverse(cells.F[iface])])
        own = np.concatenate([g[t0[outer]], g[t0[iface]], other[iface]])
        quad = Fq[:, 3] >= 0
        tri = np.concatenate([Fq[~quad, :3], Fq[quad][:, [0, 1, 2]], Fq[quad][:, [0, 2, 3]]])
        owner = np.concatenate([own[~quad], own[quad], own[quad]])
        self.V, self.F, self.owner = cells.points, tri.astype(np.int64), owner
        self.lo, self.hi = cells.lo, cells.hi
        self.skipped = {}
        mats = sorted(set(um.cell_material))
        self.mat_color = {m: categorical(i) for i, m in enumerate(mats)}

    @property
    def cell_ids(self) -> List[int]:
        return list(range(len(self.um.cell_names)))

    def cell_label(self, c):
        u = self.um
        return f"{u.cell_names[c]} (cell {u.cell_ids[c]}, mat {u.cell_material[c]})"

    def color(self, c) -> str:
        return self.mat_color.get(self.um.cell_material[c], OTHER)

    def legend_groups(self):
        u = self.um
        out = []
        for m in sorted(set(u.cell_material)):
            col = self.mat_color.get(m, OTHER)
            items = [(str(c), f"{u.cell_names[c]} (cell {u.cell_ids[c]})", col)
                     for c in self.cell_ids if u.cell_material[c] == m]
            out.append((f"mat {m}", col, items))
        return out

    def which_cell(self, p) -> Optional[int]:
        el = self.cells.locate(p)
        if el is None:
            return None
        P = np.asarray(p, float)
        if np.any(P < self.lo - 1e-9) or np.any(P > self.hi + 1e-9):
            return None
        return int(self.um.elem_cell[el])
