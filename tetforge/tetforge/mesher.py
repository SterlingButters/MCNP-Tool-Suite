"""
The meshing pipeline.

How it works (Delaunay refinement over labeled regions)
-------------------------------------------------------
1. Repair   -- weld/orient every body's triangulation; detect sharp edges and corners.
2. Size     -- build the sizing field h(x) (see sizing.py).
3. Sample   -- place points: corners, then points along sharp edges, then on surfaces,
               then inside the volume.  Each point has a "personal space" of radius
               ~0.7 h; a Poisson-disk thinning keeps points apart, preferring corners >
               edges > surfaces > volume.  This spacing is what makes edges ~h long.
4. Delaunay -- tetrahedralize all points at once (delaunay.py).
5. Label    -- every tet gets the region (body) containing its centroid.  Region
               boundaries are simply the faces between tets with different labels, so
               neighbouring bodies are conformal by construction.
6. Refine   -- check the result and insert points where it is not good enough:
                 * a boundary face that strays from the CAD surface, or that touches a
                   volume point, gets the nearest surface point inserted (this is what
                   pulls the mesh boundary onto the CAD surface and its sharp edges);
                 * a tet that is too big or badly shaped gets its circumcenter inserted
                   (classic Delaunay refinement), or its projection onto the surface if
                   the circumcenter is too close to it.
7. Smooth   -- move interior points toward the "optimal Delaunay" position (the volume-
               weighted average of the circumcenters around them), re-tetrahedralize,
               and refine again.  This removes most flat "sliver" tets.
8. Clean    -- relabel tiny islands and flat slivers on boundaries, then export the tets
               with a region label.
"""
from __future__ import annotations

import copy
import time
import warnings

import numpy as np

from ._kernels import min_dihedral_x, trilinear
from .delaunay import L as _GRID_L
from .delaunay import Delaunay
from .delaunay import orient as orient_rows
from .model import Mesh
from .sizing import SizingField, distance_field, resample_polyline, surface_samples
from .spatial import AssemblyClassifier, TriIndex, mis_select
from .surface import Surface, _chain, clean_body

CORNER, FEATURE, SURFACE, VOLUME = 0, 1, 2, 3


def _min_dihedral(X):
    """Minimum dihedral angle (degrees) of tets given vertex coordinates (m,4,3)."""
    out = np.empty(X.shape[0])
    min_dihedral_x(np.ascontiguousarray(X, float), out)
    return out


ALPHA = 0.65          # Poisson-disk radius as a fraction of the target edge length h
CLEAR = 0.8           # interior points keep >= CLEAR*ALPHA*h from the surface, so surface
                      # samples always separate interior points on opposite sides


def mesh(model, h_max=None, h_min=None, curvature_angle=15.0, cells_across=2.0,
         gradation=0.3, feature_angle=35.0, surface_tol=0.1, max_radius_edge=2.0,
         min_dihedral=10.0, smooth=1, gap_tol=None, max_points=3_000_000, seed=0,
         verbose=True) -> Mesh:
    """Tetrahedralize every body of ``model``.

    Global size controls
        h_max            largest element edge length (default: model diagonal / 20)
        h_min            smallest element edge length (default: h_max / 50)
    Per-body controls live on the bodies: ``Body.size`` (interior),
    ``Body.surface_size`` (on that body's surface), and ``Body.curvature_angle`` /
    ``Body.cells_across`` (that body's own values of the options below).

    Adaptivity
        curvature_angle  max arc angle (degrees) one element may span on curved surfaces
        cells_across     minimum number of elements through thin walls
        gradation        max size growth per unit distance (0.2 smooth ... 0.5 aggressive)
        feature_angle    angle (degrees) between faces above which an edge is kept sharp

    Accuracy / quality
        surface_tol      allowed distance of mesh boundary faces from the CAD surface, as a
                         fraction of the local size
        max_radius_edge  Delaunay refinement quality bound (circumradius / shortest edge)
        min_dihedral     tets with a smaller dihedral angle (degrees) are refined/smoothed
        smooth           number of smoothing + re-tetrahedralization passes
        gap_tol          hair-line gaps/overlaps between touching bodies thinner than this are
                         closed (default: 3x the largest chordal sag of the tessellation)
        max_points       stop early (MemoryError) if the size field asks for more vertices
    """
    return Mesher(model, h_max=h_max, h_min=h_min, curvature_angle=curvature_angle,
                  cells_across=cells_across, gradation=gradation, feature_angle=feature_angle,
                  surface_tol=surface_tol, max_radius_edge=max_radius_edge,
                  min_dihedral=min_dihedral, smooth=smooth, gap_tol=gap_tol, max_points=max_points,
                  seed=seed, verbose=verbose).run()


class Mesher:
    """The meshing pipeline for a model with its options (``mesh`` runs it)."""
    def __init__(self, model, **opt):
        self.model = model
        self.opt = opt
        self.rng = np.random.default_rng(opt["seed"])
        self.verbose = opt["verbose"]
        self.timings = {}
        self.purge = set()
        self.vh = None
        self.roi = None          # (lo, hi): mesh only this box (used by the MPI driver)
        self.dt_box = None       # (lo, hi): Delaunay grid box (shared by all MPI ranks)
        self.sync_gap = None     # callable: agree on gap_tol across MPI ranks
        self.surface_only = False  # stage 1 of mesh_parts: shared surface mesh only
        self._next_uid = 0       # stable vertex ids across re-tetrahedralizations
        self._lcache = None
        self._t0 = time.time()

    # ------------------------------------------------------------------ utilities
    def log(self, msg):
        if self.verbose:
            print(f"[tetforge {time.time() - self._t0:7.2f}s] {msg}", flush=True)

    def in_roi(self, X):
        """Points inside the region of interest (everything when no ROI is set)."""
        if self.roi is None:
            return np.ones(X.shape[0], bool)
        lo, hi = self.roi
        return np.all((X >= lo) & (X <= hi), axis=1)

    def _stage(self, name, t):
        self.timings[name] = self.timings.get(name, 0.0) + time.time() - t

    def _body_pairs(self, X, pad=0.0, bodies=None):
        """Candidate (point, body) pairs whose body bounding box (grown by ``pad``) contains
        the point, found through a coarse grid of body boxes -- so the cost does not grow
        with the number of bodies.  Returns (point index, body index) arrays."""
        loc = self._locator
        c = np.clip(((X - loc["lo"]) / loc["cs"]).astype(np.int64), 0, loc["G"] - 1)
        cell = (c[:, 0] * loc["G"] + c[:, 1]) * loc["G"] + c[:, 2]
        s, e = loc["start"][cell], loc["start"][cell + 1]
        cnt = e - s
        pt = np.repeat(np.arange(X.shape[0]), cnt)
        off = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        bd = loc["bodies"][np.repeat(s, cnt) + off]
        if bodies is not None:
            m = bodies[bd]
            pt, bd = pt[m], bd[m]
        lo, hi = self.bb_lo[bd] - pad, self.bb_hi[bd] + pad
        m = np.all((X[pt] >= lo) & (X[pt] <= hi), axis=1)
        return pt[m], bd[m]

    def _build_locator(self):
        lo = self.bb_lo.min(0) - self.gap_tol
        hi = self.bb_hi.max(0) + self.gap_tol
        G = int(np.clip(np.ceil(2 * self.nb ** (1 / 3)), 1, 64))
        cs = np.maximum((hi - lo) / G, 1e-300)
        a = np.clip(((self.bb_lo - self.gap_tol - lo) / cs).astype(np.int64), 0, G - 1)
        b = np.clip(((self.bb_hi + self.gap_tol - lo) / cs).astype(np.int64), 0, G - 1)
        n = b - a + 1
        cnt = n[:, 0] * n[:, 1] * n[:, 2]
        body = np.repeat(np.arange(self.nb), cnt)
        k = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        nyz = n[body, 1] * n[body, 2]
        cx = a[body, 0] + k // nyz
        cy = a[body, 1] + (k % nyz) // n[body, 2]
        cz = a[body, 2] + k % n[body, 2]
        cell = (cx * G + cy) * G + cz
        o = np.argsort(cell, kind="stable")
        self._locator = {"lo": lo, "cs": cs, "G": G, "bodies": body[o],
                         "start": np.searchsorted(cell[o], np.arange(G ** 3 + 1))}

    def label(self, X):
        """Region (1-based body index) containing each point, 0 if outside all bodies.

        Overlaps go to the body with the higher priority.  Bodies that touch in the CAD
        model are tessellated independently, so their surfaces leave hair-thin gaps and
        overlaps (about the chordal deviation).  A point inside such a gap -- within
        ``gap_tol`` of a body while inside another body, or within ``gap_tol`` of two
        bodies -- goes to the nearby body with the highest priority, which closes the gap."""
        X = np.atleast_2d(np.asarray(X, float))
        k = X.shape[0]
        g = self.gap_tol
        pt, bd = self._body_pairs(X, g)
        pr = self.prio[bd]
        # test candidate bodies from the highest priority down; a point is settled as soon
        # as it is inside one (no lower-priority body can change its label)
        o = np.lexsort((-pr, pt))
        pt, bd, pr = pt[o], bd[o], pr[o]
        first = np.r_[True, pt[1:] != pt[:-1]] if pt.size else np.zeros(0, bool)
        grp_start = np.maximum.accumulate(np.where(first, np.arange(pt.size), 0))
        rank = np.arange(pt.size) - grp_start
        r = np.zeros(pt.size, bool)
        d = np.full(pt.size, np.inf)
        tested = np.zeros(pt.size, bool)
        settled = np.zeros(k, bool)
        for lev in range(int(rank.max()) + 1 if rank.size else 0):
            sel = np.flatnonzero((rank == lev) & ~settled[pt])
            if sel.size == 0:
                break
            r[sel], d[sel] = self.cls.inside(X[pt[sel]], bd[sel])
            tested[sel] = True
            settled[pt[sel[r[sel]]]] = True
        near = tested & (d < g)
        def best(mask):
            """Highest-priority body per point among the pairs in ``mask``."""
            lab = np.zeros(k, np.int64)
            p_, b_, q_ = pt[mask], bd[mask], pr[mask]
            o = np.lexsort((-q_, p_))
            first = np.r_[True, p_[o][1:] != p_[o][:-1]] if o.size else np.zeros(0, bool)
            lab[p_[o][first]] = b_[o][first] + 1
            return lab

        lab_in = best(r)
        lab_any = best(r | near)
        nnear = np.bincount(pt[near], minlength=k)
        return np.where((lab_in > 0) | (nnear >= 2), lab_any, lab_in)

    def _hidden(self, X, owner):
        """Points on the surface of body ``owner`` (per point) that are swallowed by a
        higher-priority body (inside it, or within gap_tol of it) -- they are not part of
        any region boundary."""
        hid = np.zeros(X.shape[0], bool)
        pt, bd = self._body_pairs(X, self.gap_tol)
        m = self.prio[bd] > self.prio[owner[pt]]
        pt, bd = pt[m], bd[m]
        r, d = self.cls.inside(X[pt], bd)
        hid[pt[r | (d < self.gap_tol)]] = True
        return hid

    def h_at(self, X, lab=None):
        h = self.S(X)
        if lab is not None:
            bs = np.concatenate([[np.inf], self.body_size])
            h = np.minimum(h, bs[lab])
        return np.maximum(h, self.h_min)

    def approx_dist(self, X):
        """Approximate distance to the CAD surface (trilinear in the distance field); good
        to a fraction of the grid spacing -- used for clearance tests only."""
        S = self.S
        out = np.empty(X.shape[0])
        trilinear(self.dfield, S.lo, float(S.sp), np.ascontiguousarray(X, float), out)
        return out

    def dist_lower_bound(self, X):
        """Cheap lower bound of the distance from X to the CAD surface."""
        S = self.S
        f = np.clip(np.rint((X - S.lo) / S.sp).astype(np.int64), 0, S.n - 1)
        node = S.lo + f * S.sp
        lb = self.dfield[f[:, 0], f[:, 1], f[:, 2]] / 1.1 - 0.8 * S.sp - np.linalg.norm(X - node, axis=1)
        outside = np.any((X < S.lo) | (X > S.lo + (S.n - 1) * S.sp), axis=1)
        lb[outside] = 0.0
        return lb

    def closest(self, X, max_dist):
        """Closest CAD-surface point; dist = inf if it is farther than max_dist (per point).
        Two grid indexes are used: a fine one for short query radii and a coarse one
        (cell ~ h_max/2) for long ones, so the number of candidate triangles stays small."""
        X = np.atleast_2d(X)
        md = np.broadcast_to(np.asarray(max_dist, float), (X.shape[0],)).copy()
        d = np.full(X.shape[0], np.inf)
        p = np.zeros((X.shape[0], 3))
        f = np.full(X.shape[0], -1, np.int64)
        if hasattr(self, "dfield"):
            md[self.dist_lower_bound(X) > md] = 0.0          # certainly farther: skip
        for index, lim in ((self.tindex, self.tindex.cell), (self.cindex, self.cindex.cell),
                           (self.cindex, 2 * self.cindex.cell)):
            sel = np.flatnonzero(~np.isfinite(d) & (md > 0))
            if sel.size == 0:
                break
            ring = 1 if lim <= index.cell else 2
            d2, p2, f2 = index.closest(X[sel], ring=ring, max_dist=md[sel])
            d[sel], p[sel], f[sel] = d2, p2, f2
            if (md[sel] <= lim).all():
                break
        far = d > md
        d[far] = np.inf
        return d, p, f

    # ------------------------------------------------------------------ pipeline
    def run(self) -> Mesh:
        self.generate()
        self._cleanup()
        return self._extract()

    def generate(self):
        """Steps 1-7: repair, sizing, sampling, Delaunay, refinement, smoothing."""
        self._prepare()
        self._sizing()
        self._initial_points()
        self._build(self.P, self.kind, self.reg)
        self._refine(rounds=12)
        if self.surface_only:
            self._fix_corners()
            return
        for it in range(self.opt["smooth"]):
            self._smooth_and_rebuild(it)
            self._refine(rounds=6)
        for _ in range(2):                  # remove interior points stuck on boundaries
            if not self.purge:
                break
            self._smooth_and_rebuild(None, move=False)
            self._refine(rounds=6)
            if len(self.purge) < 2e-4 * self.D.nv:   # a handful left: not worth a rebuild
                break

    # ------------------------------------------------------------------ 1. repair
    def _prepare(self):
        t = time.time()
        o = self.opt
        model = self.model
        self.bodies = [copy.deepcopy(b) for b in model.bodies]
        lo, hi = model.bbox
        self.diag = float(np.linalg.norm(hi - lo))
        if self.roi is not None:                 # work only around the region of interest
            lo, hi = np.maximum(lo, self.roi[0]), np.minimum(hi, self.roi[1])
        self.lo, self.hi = lo, hi
        tol = 1e-6 * self.diag
        for b in self.bodies:
            clean_body(b, tol)
            r = b.report
            if not r["watertight"]:
                warnings.warn(f"body {b.name!r} is not watertight ({r['open_edges']} open, "
                              f"{r['nonmanifold_edges']} non-manifold edges); inside tests use "
                              "majority voting and usually cope, but check the result")
        self.nb = len(self.bodies)
        self.h_max = float(o["h_max"] or self.diag / 20)
        self.h_min = float(o["h_min"] or self.h_max / 50)
        if self.h_min > self.h_max:
            raise ValueError("h_min must not exceed h_max")
        self.surf = Surface(self.bodies, tol, o["feature_angle"], o["feature_angle"])
        s = self.surf
        self.prio = np.array([b.priority if b.priority is not None else -b.volume
                              for b in self.bodies], float)
        self.bb_lo = np.array([b.vertices.min(0) for b in self.bodies]) - tol
        self.bb_hi = np.array([b.vertices.max(0) for b in self.bodies]) + tol
        # background grid (sizing field values are filled in later) and inside tests
        pad = 0.05 * self.diag
        self.S = SizingField(self.lo - pad, self.hi + pad, self.h_max, self.h_min)
        self.cls = AssemblyClassifier(self.bodies, self.S.lo, self.S.sp, self.S.n)
        # gap tolerance: a few times the largest chordal sag of the tessellation
        A_, B_, C_ = (s.V[s.F[:, i]] for i in range(3))
        ar2 = np.linalg.norm(np.cross(B_ - A_, C_ - A_), axis=1)
        le = np.maximum.reduce([np.linalg.norm(B_ - A_, axis=1), np.linalg.norm(C_ - B_, axis=1),
                                np.linalg.norm(A_ - C_, axis=1)])
        sag = s.face_curvature * (ar2 / np.maximum(le, 1e-300)) ** 2 / 8
        auto = float(np.clip(3 * sag.max(initial=0.0), 1e-6 * self.diag, 0.5 * self.h_min))
        self.gap_tol = float(o.get("gap_tol") or auto)
        self.gap_tol = min(self.gap_tol, 0.4 * self.S.sp)
        if self.sync_gap is not None:
            self.gap_tol = self.sync_gap(self.gap_tol)
        self._build_locator()
        # triangles swallowed by a higher-priority body are not region boundaries
        cen = (A_ + B_ + C_) / 3
        hidden = self._hidden(cen, s.face_body)
        self.visible = ~hidden
        self.vis_faces = np.flatnonzero(self.visible)
        # sharp edges only where they bound visible triangles
        Fv = s.F[self.visible]
        ve = np.unique(np.sort(np.concatenate([Fv[:, [0, 1]], Fv[:, [1, 2]], Fv[:, [2, 0]]]), axis=1), axis=0)
        fe = s.feature_edges
        if len(fe):
            nvv = np.int64(s.V.shape[0] + 1)
            keep = np.isin(fe[:, 0] * nvv + fe[:, 1], ve[:, 0] * nvv + ve[:, 1])
            s.feature_edges = fe[keep]
            s.corners, s.polylines = _chain(s.V, s.feature_edges, o["feature_angle"])
        # boundary faces turned further than this from the CAD surface cut across an edge
        self.cos_across = float(np.cos(np.radians(o["feature_angle"])))
        self.body_size = np.array([b.size if b.size else np.inf for b in self.bodies], float)
        self.surf_size = np.array([b.surface_size if b.surface_size else np.inf
                                   for b in self.bodies], float)
        # per-body curvature angle and cells across (the global options where not set)
        self.body_curv = np.array([getattr(b, "curvature_angle", None) or o["curvature_angle"]
                                   for b in self.bodies], float)
        self.body_across = np.array([getattr(b, "cells_across", None) or o["cells_across"]
                                     for b in self.bodies], float)
        area = 0.5 * np.linalg.norm(np.cross(s.V[s.F[:, 1]] - s.V[s.F[:, 0]],
                                             s.V[s.F[:, 2]] - s.V[s.F[:, 0]]), axis=1)
        self.face_area = area
        cmin = np.sqrt(area.sum() / 3e5)
        self.cell = max(min(self.h_max / 2, max(cmin, 2 * self.h_min)), cmin)
        Fv, fv = s.F[self.vis_faces], self.vis_faces
        self.tindex = TriIndex(s.V, Fv, self.cell, face_ids=fv)
        self.cindex = TriIndex(s.V, Fv, max(self.cell, self.h_max / 2), face_ids=fv) \
            if self.h_max / 2 > 1.5 * self.cell else self.tindex
        self.findex = TriIndex(s.V, s.feature_edges, self.cell) if len(s.feature_edges) else None
        self.log(f"{self.nb} bodies, {s.F.shape[0]} triangles ({int(hidden.sum())} inside other "
                 f"bodies), {len(s.feature_edges)} sharp edges, {len(s.corners)} corners; "
                 f"h in [{self.h_min:.4g}, {self.h_max:.4g}], gap tolerance {self.gap_tol:.3g}")
        self._stage("repair", t)

    # ------------------------------------------------------------------ 2. sizing
    def _sizing(self):
        t = time.time()
        o, s = self.opt, self.surf
        S = self.S
        # samples covering the surface (for splatting surface-borne constraints)
        sp = max(S.sp, np.sqrt(self.face_area.sum() / 4e5))
        P, fid = surface_samples(s.V, s.F, sp, self.rng, per_area=1.0)
        fb = s.face_body[fid]
        hs = np.minimum(self.surf_size[fb], self.body_size[fb])
        m = np.isfinite(hs)
        if m.any():
            S.splat(P[m], hs[m])
        # curvature: h <= angle * R
        k = s.face_curvature[fid]
        m = k > 0
        if m.any():
            S.splat(P[m], np.radians(self.body_curv[fb[m]]) / k[m])
        # thickness: rays into the body from triangle centres (+ samples on large faces)
        ncen = s.F.shape[0]                       # surface_samples appends centroids last
        nrest = P.shape[0] - ncen
        extra = self.rng.choice(nrest, min(nrest, max(0, 60000 - ncen)), replace=False)
        sel = np.concatenate([extra, np.arange(nrest, P.shape[0])])
        n = s.normals[fid[sel]]
        O = P[sel] - n * (1e-7 * self.diag)
        across = self.body_across[s.face_body[fid[sel]]]
        maxd = across * self.h_max
        # only the body's own surface counts: coincident surfaces of touching bodies
        # (e.g. a rod in a sleeve, tessellated differently) are not "thin walls"
        tt, _ = self.tindex.ray_hit(O, -n, maxd, skip_faces=fid[sel], eps=1e-5 * self.diag,
                                    ray_group=s.face_body[fid[sel]], face_group=s.face_body)
        m = np.isfinite(tt)
        if m.any():
            hth = tt[m] / across[m]
            S.splat(P[sel][m], hth)
            S.splat(P[sel][m] - n[m] * tt[m, None] / 2, hth)
        # short CAD edges: resolve small faces
        for pl in s.polylines:
            X = s.V[pl]
            L = np.linalg.norm(np.diff(X, axis=0), axis=1).sum()
            if L < self.h_max:
                S.splat(np.vstack([X, 0.5 * (X[1:] + X[:-1])]), max(L, self.h_min))
        S.grade(o["gradation"])
        self.S = S
        # approximate distance-to-surface field, to skip exact queries far from surfaces
        Pd, _ = surface_samples(s.V, s.F, S.sp * 0.7, self.rng, per_area=1.0)
        self.dfield = distance_field(S.lo, S.sp, S.n, np.vstack([Pd, s.V]))

        self.log(f"sizing field {tuple(S.n)} grid, h range [{S.h.min():.4g}, {S.h.max():.4g}]")
        self._stage("sizing", t)

    # ------------------------------------------------------------------ 3. sampling
    def _initial_points(self):
        t = time.time()
        s = self.surf
        rng = self.rng
        # corners and sharp edges
        Pc = s.V[s.corners]
        feats = []
        cset = set(s.corners.tolist())
        for pl in s.polylines:
            X = s.V[pl]
            Q = resample_polyline(X, self.S)
            if pl[0] in cset:
                Q = Q[1:]
            if pl[-1] in cset or pl[-1] == pl[0]:
                Q = Q[:-1]
            feats.append(Q)
        Pf = np.vstack(feats) if feats else np.zeros((0, 3))
        # surface candidates
        vis = self.vis_faces
        if self.roi is not None:                 # only faces touching the region of interest
            X3 = s.V[s.F[vis]]
            lo, hi = self.roi
            vis = vis[np.all((X3.max(1) >= lo) & (X3.min(1) <= hi), axis=1)]
        Fv = s.F[vis]
        A, B, C = (s.V[Fv[:, i]] for i in range(3))
        hf = np.minimum.reduce([self.S((A + B + C) / 3), self.S(A), self.S(B), self.S(C)])
        hf = np.minimum(hf, np.minimum(self.surf_size, self.body_size)[s.face_body[vis]])
        Ps, fs = surface_samples(s.V, Fv, ALPHA * hf, rng, per_area=2.5)
        # the CAD tessellation's own vertices lie exactly on the true (curved) surface:
        # offer them first so curved faces are followed as closely as possible
        fv = np.setdiff1d(np.unique(Fv), np.concatenate([s.corners, s.feature_vertices]))
        vf = np.zeros(s.V.shape[0], np.int64)
        vf[Fv.ravel()] = np.repeat(np.arange(Fv.shape[0]), 3)
        cad_first = np.concatenate([np.ones(fv.size, bool), np.zeros(Ps.shape[0], bool)])
        Ps = np.vstack([s.V[fv], Ps])
        fs = np.concatenate([vf[fv], fs])
        # volume candidates, cell by cell of the sizing grid
        S = self.S
        g = np.stack(np.meshgrid(*[np.arange(n - 1) for n in S.n], indexing="ij"), -1).reshape(-1, 3)
        cen = S.lo + (g + 0.5) * S.sp
        inb = np.all((cen >= self.lo - S.sp) & (cen <= self.hi + S.sp), axis=1)
        if self.roi is not None:
            inb &= np.all((cen >= self.roi[0] - S.sp) & (cen <= self.roi[1] + S.sp), axis=1)
        cen = cen[inb]
        hc = S(cen)
        cnt = np.floor((S.sp / (ALPHA * hc)) ** 3 * 1.2 + rng.random(cen.shape[0])).astype(np.int64)
        est = cnt.sum() * 0.3                         # rough number of mesh vertices
        if est > self.opt["max_points"]:
            raise MemoryError(f"the sizing field asks for roughly {est:,.0f} vertices "
                              f"({cnt.sum():,} candidates); raise h_min / sizes or h_max")
        if self.surface_only:                    # mesh_parts: volumes are meshed later
            cnt[:] = 0
        Pv = np.repeat(cen, cnt, axis=0) + (rng.random((cnt.sum(), 3)) - 0.5) * S.sp
        # clearance from the surface first (cheap), then which body each point is in
        far = self.approx_dist(Pv) > CLEAR * ALPHA * np.minimum(self.S(Pv), np.min(self.body_size))
        Pv = Pv[far]
        lv = self.label(Pv)
        Pv, lv = Pv[lv > 0], lv[lv > 0]
        hv = self.h_at(Pv, lv)
        far = self.approx_dist(Pv) > CLEAR * ALPHA * hv
        Pv, hv, lv = Pv[far], hv[far], lv[far]
        # Poisson-disk thinning with priorities corner > feature > surface > volume
        P = np.vstack([Pc, Pf, Ps, Pv])
        reg = np.concatenate([np.zeros(len(Pc) + len(Pf) + len(Ps), np.int64), lv])
        kind = np.concatenate([np.full(len(Pc), CORNER), np.full(len(Pf), FEATURE),
                               np.full(len(Ps), SURFACE), np.full(len(Pv), VOLUME)])
        # surface points are thinned at the size where they are, not at the smallest size
        # of the (possibly large) CAD triangle they came from: a big triangle fanning out
        # from a small hole would otherwise crowd the far sharp edges with points much
        # closer together than the points placed along those edges, and the Delaunay
        # faces would then cut across the edges (a saw-toothed, chamfered edge)
        lim = np.minimum(self.surf_size, self.body_size)[s.face_body[vis]]
        hs = np.minimum(self.S(Ps), lim[fs]) if len(Ps) else np.zeros(0)
        h = np.concatenate([self.S(Pc) if len(Pc) else np.zeros(0), self.S(Pf) if len(Pf) else np.zeros(0),
                            hs, hv])
        prio = (3 - kind) + rng.random(kind.size)
        prio[len(Pc) + len(Pf): len(Pc) + len(Pf) + len(Ps)][cad_first] += 0.5
        r = self.in_roi(P)
        P, kind, reg, h, prio = P[r], kind[r], reg[r], h[r], prio[r]
        keep = mis_select(P, ALPHA * h, prio, keep=kind == CORNER)
        self.P, self.kind, self.reg = P[keep], kind[keep], reg[keep]
        self.log(f"points: {len(Pc)} corners, {np.sum(self.kind == FEATURE)} edge, "
                 f"{np.sum(self.kind == SURFACE)} surface, {np.sum(self.kind == VOLUME)} volume")
        self._stage("sampling", t)

    # ------------------------------------------------------------------ 4/5. tetrahedralize + label
    def _uids(self, n):
        u = self._next_uid + np.arange(n, dtype=np.int64)
        self._next_uid += n
        return u

    @staticmethod
    def _tet_keys(U):
        """Order-independent key of tets given vertex uids (m,4): (hash, k0, k1)."""
        u = np.sort(U, axis=1)
        k0 = (u[:, 0] << 32) | u[:, 1]
        k1 = (u[:, 2] << 32) | u[:, 3]
        return k0 * np.int64(1000003) ^ k1, k0, k1

    def _remember_labels(self):
        """Before re-tetrahedralizing, remember the labels of tets made only of surface
        points (the expensive ones to classify).  Surface points never move, so these
        tets mostly reappear in the new triangulation and keep their label."""
        D = self.D
        idx = np.flatnonzero(D.alive[: D.nt])
        idx = idx[np.all(D.T[idx] >= 4, axis=1)]
        T = D.T[idx]
        surf_only = ~np.any(self.vkind[T] == VOLUME, axis=1) & (D.tag[idx] >= 0)
        h, k0, k1 = self._tet_keys(self.vuid[T[surf_only]])
        o = np.argsort(h)
        self._lcache = (h[o], k0[o], k1[o], D.tag[idx[surf_only]][o])

    def _build(self, P, kind, reg, uid=None, prio=None):
        t = time.time()
        if self.dt_box is not None:
            D = Delaunay(*self.dt_box, seed=self.opt["seed"])
        elif self.roi is None:
            pad = 0.1 * self.diag
            D = Delaunay(self.lo - pad, self.hi + pad, seed=self.opt["seed"])
        else:
            pad = 0.05 * float(np.max(self.roi[1] - self.roi[0]))
            D = Delaunay(self.roi[0] - pad, self.roi[1] + pad, seed=self.opt["seed"])
        ids = D.insert(P, prio=prio)
        self.D = D
        self.vkind = np.full(max(D.V.shape[0], 16), -1, np.int64)
        self.vreg = np.zeros(max(D.V.shape[0], 16), np.int64)
        self.vpos = np.zeros((max(D.V.shape[0], 16), 3))
        self.vuid = np.full(max(D.V.shape[0], 16), -1, np.int64)
        self.vh = None
        ok = ids >= 0
        self.vkind[ids[ok]] = kind[ok]
        self.vreg[ids[ok]] = reg[ok]
        self.vpos[ids[ok]] = P[ok]
        self.vuid[ids[ok]] = (uid if uid is not None else self._uids(P.shape[0]))[ok]
        self._stage("delaunay", t)
        self._label_new()
        self.log(f"Delaunay: {D.nv - 4} vertices, {D.real_tets().size} tets")

    def _add(self, P, kind, reg):
        t = time.time()
        ids = self.D.insert(P)
        if self.vkind.size < self.D.V.shape[0]:
            vk = np.full(self.D.V.shape[0], -1, np.int64)
            vk[: self.vkind.size] = self.vkind
            vr = np.zeros(self.D.V.shape[0], np.int64)
            vr[: self.vreg.size] = self.vreg
            vp = np.zeros((self.D.V.shape[0], 3))
            vp[: self.vpos.shape[0]] = self.vpos
            vu = np.full(self.D.V.shape[0], -1, np.int64)
            vu[: self.vuid.size] = self.vuid
            self.vkind, self.vreg, self.vpos, self.vuid = vk, vr, vp, vu
        ok = ids >= 0
        self.vkind[ids[ok]] = kind[ok]
        self.vreg[ids[ok]] = reg[ok]
        self.vpos[ids[ok]] = P[ok]
        self.vuid[ids[ok]] = self._uids(P.shape[0])[ok]
        self._stage("delaunay", t)
        self._label_new()
        return int(ok.sum())

    def _label_new(self):
        t = time.time()
        D = self.D
        idx = np.flatnonzero(D.alive[: D.nt] & (D.tag[: D.nt] == -1))
        T = D.T[idx]
        sup = np.any(T < 4, axis=1)
        D.tag[idx[sup]] = 0
        idx, T = idx[~sup], T[~sup]
        if idx.size:
            # a tet with interior (volume) vertices belongs to their region; only tets made
            # of surface points need an inside/outside query at their centroid
            vr = np.where(self.vkind[T] == VOLUME, self.vreg[T], 0)
            hi_ = vr.max(1)
            lo_ = np.where(vr > 0, vr, np.iinfo(np.int64).max).min(1)
            known = (hi_ > 0) & (hi_ == lo_)
            D.tag[idx[known]] = hi_[known]
            q = np.flatnonzero(~known)
            if q.size and self._lcache is not None:
                # surface-only tets seen before the last re-tetrahedralization
                ch, c0, c1, ctag = self._lcache
                so = q[~np.any(self.vkind[T[q]] == VOLUME, axis=1)]
                h, k0, k1 = self._tet_keys(self.vuid[T[so]])
                j = np.clip(np.searchsorted(ch, h), 0, max(ch.size - 1, 0))
                hit = (ch.size > 0) & (ch[j] == h) & (c0[j] == k0) & (c1[j] == k1)
                D.tag[idx[so[hit]]] = ctag[j[hit]]
                q = np.setdiff1d(q, so[hit], assume_unique=True)
            if q.size:
                if self.surface_only:
                    # restricted Delaunay: a tet belongs to the region holding its
                    # circumcenter (a Voronoi vertex), so a face lies on an interface
                    # exactly when its dual Voronoi edge crosses that interface
                    X = D.to_world(D.cc[idx[q]])
                    far = ~np.all((X > self.lo - self.diag) & (X < self.hi + self.diag), axis=1)
                    X[far] = self.lo - self.diag
                else:
                    X = D.to_world(D.V[T[q]].reshape(-1, 3)).reshape(-1, 4, 3).mean(1)
                D.tag[idx[q]] = self.label(X)
        self._stage("labeling", t)

    def _domain(self):
        D = self.D
        idx = np.flatnonzero(D.alive[: D.nt])
        return idx[D.tag[idx] > 0]

    # ------------------------------------------------------------------ 6. refinement
    def _refine(self, rounds):
        """Insert points until boundary faces follow the CAD surface and tets are good.
        Each round only re-examines tets created since the previous round (older ones
        were already fixed or could not be improved)."""
        o = self.opt
        since = -1
        for r in range(rounds):
            t = time.time()
            D = self.D
            Pw = D.points
            D.epoch += 1
            # tets created since the previous round (any label)
            alive_idx = np.flatnonzero(D.alive[: D.nt])
            fr = alive_idx[D.birth[alive_idx] > since]
            prev = since
            since = D.epoch - 1
            # ---------- boundary facets between differently labeled tets, touching a fresh tet
            Tf = D.T[fr]
            tagf = D.tag[fr]
            nb = D.N[fr]
            nbc = np.maximum(nb, 0)
            ntag = np.where(nb >= 0, D.tag[nbc], 0)
            nfresh = (nb >= 0) & (D.birth[nbc] > prev) & D.alive[nbc]
            faces = []
            for i in range(4):
                m = (ntag[:, i] != tagf) & ((tagf > 0) | (ntag[:, i] > 0))
                m &= ~nfresh[:, i] | (fr < nb[:, i])        # shared fresh faces once
                faces.append(Tf[m][:, [j for j in range(4) if j != i]])
            dom = fr[tagf > 0]
            T = D.T[dom]
            tag = D.tag[dom]
            F = np.vstack(faces)
            cands, ckind, cprio, creg, crad = [], [], [], [], []
            if F.size:
                cf = Pw[F].mean(1)
                hf = self.h_at(cf)
                bad = np.any(self.vkind[F] == VOLUME, axis=1)
                d, proj, fid = self.closest(cf, 2 * hf)
                bad |= ~(d <= o["surface_tol"] * hf)
                # a face lying across a sharp edge: close to the surface, but turned away
                # from it (the edge has no vertex there, so the face cuts the corner off).
                # Its centroid's projection lands next to the edge and is moved onto it.
                near_s = np.flatnonzero(~bad & (fid >= 0))
                if near_s.size:
                    X = Pw[F[near_s]]
                    nf = np.cross(X[:, 1] - X[:, 0], X[:, 2] - X[:, 0])
                    ln = np.linalg.norm(nf, axis=1)
                    ok = ln > 0
                    cosang = np.abs(np.einsum("ij,ij->i", nf[ok] / ln[ok, None],
                                              self.surf.normals[fid[near_s[ok]]]))
                    bad[near_s[ok]] = cosang < self.cos_across
                pb, hb = proj[bad], hf[bad]
                # facets whose centroid is far from any surface: take a vertex' projection
                good = np.isfinite(d[bad])
                pb, hb = pb[good], hb[good]
                k = np.full(pb.shape[0], SURFACE)
                if self.findex is not None and pb.size:
                    dfe, pfe, _ = self.findex.closest(pb, ring=1)
                    near = dfe < 0.5 * ALPHA * hb
                    pb[near] = pfe[near]
                    k[near] = FEATURE
                cands.append(pb)
                creg.append(np.zeros(pb.shape[0], np.int64))
                ckind.append(k)
                cprio.append(np.full(pb.shape[0], 2.0))
                crad.append(np.full(pb.shape[0], 0.3))
                nbad_f = int(bad.sum())
            else:
                nbad_f = 0
            # ---------- bad tets (fresh ones only)
            cc = D.to_world(D.cc[dom])
            R = np.sqrt(D.r2[dom]) * D.scale
            Xt = Pw[T]
            e = np.stack([np.linalg.norm(Xt[:, a] - Xt[:, b], axis=1)
                          for a, b in ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))], 1)
            lmin = e.min(1)
            ht = self.h_at(Xt.mean(1), tag)
            md = _min_dihedral(Xt)
            b_size = R > ht
            b_shape = R > o["max_radius_edge"] * lmin
            b_sliver = md < o["min_dihedral"]
            badt = b_size | b_shape | b_sliver
            if self.surface_only:
                # only small slivers matter here: in walls about one element thick, the
                # tets of this surface-only mesh are the ones the parts will get, and only
                # more surface points can fix them
                badt = b_sliver & (R < ht)
            nbad_t = int(badt.sum())
            why = f"(size {int(b_size.sum())}, shape {int((b_shape & ~b_size).sum())}, " \
                  f"sliver {int((b_sliver & ~b_shape & ~b_size).sum())})"
            if badt.any():
                c = cc[badt]
                hc = ht[badt]
                inbox = np.all((c > self.lo - self.diag) & (c < self.hi + self.diag), axis=1)
                c, hc = c[inbox], hc[inbox]
                lc = self.label(c)
                interior = (lc > 0) & (self.approx_dist(c) > CLEAR * ALPHA * hc)
                if self.surface_only:            # no interior points in this mode
                    interior[:] = False
                dc = np.full(c.shape[0], np.inf)
                pc = np.zeros_like(c)
                if (~interior).any():
                    dc[~interior], pc[~interior], _ = self.closest(c[~interior], 2 * hc[~interior])
                cands.append(c[interior])
                creg.append(lc[interior])
                ckind.append(np.full(interior.sum(), VOLUME))
                cprio.append(np.full(interior.sum(), 1.0))
                crad.append(np.full(interior.sum(), 0.5))
                near = ~interior & np.isfinite(dc)
                pn = pc[near]
                kn = np.full(pn.shape[0], SURFACE)
                if self.findex is not None and pn.size:
                    dfe, pfe, _ = self.findex.closest(pn, ring=1)
                    nf = dfe < 0.5 * ALPHA * hc[near]
                    pn[nf] = pfe[nf]
                    kn[nf] = FEATURE
                cands.append(pn)
                creg.append(np.zeros(pn.shape[0], np.int64))
                ckind.append(kn)
                cprio.append(np.full(pn.shape[0], 1.5))
                crad.append(np.full(pn.shape[0], 0.4))
            Pc = np.vstack(cands) if cands else np.zeros((0, 3))
            if Pc.shape[0] == 0:
                self._stage("refine", t)
                break
            kc = np.concatenate(ckind)
            rc = np.concatenate(creg)
            if self.roi is not None:
                r_ = self.in_roi(Pc)
                Pc, kc, rc = Pc[r_], kc[r_], rc[r_]
                crad = [np.concatenate(crad)[r_]]
                cprio = [np.concatenate(cprio)[r_]]
                if Pc.shape[0] == 0:
                    self._stage("refine", t)
                    break
            pr = np.concatenate(cprio) + self.rng.random(Pc.shape[0]) * 0.5
            # keep candidates away from existing vertices and from each other
            # sizes at existing vertices are cached (vertices do not move between rebuilds)
            if self.vh is None or self.vh.size < D.nv:
                vh = np.full(max(D.nv, 2 * (0 if self.vh is None else self.vh.size)), np.nan)
                if self.vh is not None:
                    vh[: self.vh.size] = self.vh
                self.vh = vh
            alive_v = np.flatnonzero(self.vkind[: D.nv] >= 0)
            alive_v = alive_v[alive_v >= 4]
            miss = alive_v[np.isnan(self.vh[alive_v])]
            if miss.size:
                self.vh[miss] = self.h_at(Pw[miss])
            Pe = Pw[alive_v]
            he = self.vh[alive_v]
            hc = self.h_at(Pc)
            allP = np.vstack([Pe, Pc])
            allR = np.concatenate([0.5 * he, np.concatenate(crad) * hc])
            keep = mis_select(allP, allR, np.concatenate([np.full(Pe.shape[0], np.inf), pr]),
                              keep=np.concatenate([np.ones(Pe.shape[0], bool), np.zeros(Pc.shape[0], bool)]))
            sel = keep[Pe.shape[0]:]
            self._stage("refine", t)
            n_in = self._add(Pc[sel], kc[sel], rc[sel]) if sel.any() else 0
            self.log(f"refine {r}: {nbad_f} boundary faces, {nbad_t} tets to fix {why} -> inserted {n_in}")
            if n_in == 0:
                break
        # interior points still lying on a region boundary are in the way: drop them at
        # the next re-tetrahedralization (a Delaunay mesh cannot delete points cheaply)
        D = self.D
        dom = self._domain()
        T, tag, nb = D.T[dom], D.tag[dom], D.N[dom]
        ntag = np.where(nb >= 0, D.tag[np.maximum(nb, 0)], 0)
        for i in range(4):
            m = ntag[:, i] != tag
            fv = T[m][:, [j for j in range(4) if j != i]].ravel()
            self.purge.update(fv[self.vkind[fv] == VOLUME].tolist())

    # ------------------------------------------------------------------ 7. smoothing
    def _smooth_and_rebuild(self, it, move=True):
        t = time.time()
        D = self.D
        Pw = D.points
        dom = self._domain()
        T = D.T[dom]
        X = Pw[T]
        a = X[:, 0]
        vol = np.einsum("ij,ij->i", X[:, 1] - a, np.cross(X[:, 2] - a, X[:, 3] - a)) / 6.0
        cc = D.to_world(D.cc[dom])
        nv = D.nv
        w = np.zeros(nv)
        acc = np.zeros((nv, 3))
        for j in range(4):
            np.add.at(w, T[:, j], vol)
            for c in range(3):
                np.add.at(acc[:, c], T[:, j], vol * cc[:, c])
        P = self.vpos[:nv].copy()            # exact (un-snapped) coordinates
        kind = self.vkind[:nv].copy()
        mv = (kind == VOLUME) & (w > 0) & move
        target = acc[mv] / w[mv, None]
        step = target - P[mv]
        h = self.h_at(P[mv])
        sl = np.linalg.norm(step, axis=1)
        lim = 0.3 * h
        step *= np.minimum(1.0, lim / np.maximum(sl, 1e-300))[:, None]
        P[mv] += step
        # volume points that drifted too close to the surface are dropped
        idx = np.flatnonzero(kind == VOLUME)
        hv = self.h_at(P[idx])
        drop = idx[self.approx_dist(P[idx]) < 0.6 * CLEAR * ALPHA * hv]
        if self.purge:
            drop = np.union1d(drop, np.fromiter(self.purge, np.int64))
        self.purge = set()
        kind[drop] = -1
        reg = self.vreg[:nv].copy()
        reg[idx] = self.label(P[idx])
        kind[(kind == VOLUME) & (reg == 0)] = -1
        kind[~self.in_roi(P)] = -1
        keep = np.flatnonzero(kind >= 0)
        keep = keep[keep >= 4]
        self._remember_labels()
        uid = self.vuid[:nv].copy()
        moved = np.flatnonzero(mv)
        uid[moved] = self._uids(moved.size)      # moved points are new points
        self._stage("smoothing", t)
        self._build(P[keep], kind[keep], reg[keep], uid[keep])
        self.log(f"{'smoothing pass %d' % (it + 1) if move else 'rebuild'}: moved {int(mv.sum())} "
                 f"interior points, dropped {drop.size}")

    # ------------------------------------------------------------------ 8. cleanup + export
    def _cleanup(self):
        t = time.time()
        D = self.D
        idx = np.flatnonzero(D.alive[: D.nt])
        idx = idx[np.all(D.T[idx] >= 4, axis=1)]
        Pw = D.points
        # a tet with an interior vertex took that vertex's region without a test.  On a
        # region boundary such a tet can reach clearly outside the region -- e.g. a flat
        # tet from a volume point near the surface across the void to another part's
        # surface points.  Boundary tets whose centroid lies in another region (or the
        # void), well away from any surface (so not just the chord of a curved face), are
        # labelled by their centroid instead.
        tag = D.tag
        nb = D.N[idx]
        ntag = np.where(nb >= 0, tag[np.maximum(nb, 0)], 0)
        own = tag[idx]
        bnd = (ntag != own[:, None]).any(1) & (own > 0) & np.any(self.vkind[D.T[idx]] == VOLUME, 1)
        cand = idx[bnd]
        if cand.size:
            C = Pw[D.T[cand]].mean(1)
            lab = self.label(C)
            off = np.flatnonzero(lab != tag[cand])
            if off.size:
                h = self.h_at(C[off])
                d, _, _ = self.closest(C[off], h)
                far = ~(d < 0.25 * h)
                D.tag[cand[off[far]]] = lab[off[far]]
        for _ in range(3):
            tag = D.tag
            T = D.T[idx]
            X = Pw[T]
            a = X[:, 0]
            vol = np.einsum("ij,ij->i", X[:, 1] - a, np.cross(X[:, 2] - a, X[:, 3] - a)) / 6.0
            e = np.stack([np.linalg.norm(X[:, i] - X[:, j], axis=1)
                          for i, j in ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))], 1)
            lmax = e.max(1)
            nb = D.N[idx]
            ntag = np.where(nb >= 0, tag[np.maximum(nb, 0)], 0)
            own = tag[idx]
            differs = ntag != own[:, None]
            # (a) flat tets made only of surface points sitting on a region boundary
            flat = (np.abs(vol) < 2e-3 * lmax ** 3) & np.all(self.vkind[T] != VOLUME, axis=1) & differs.any(1)
            # (b) tets mostly surrounded by another region (isolated specks)
            speck = differs.sum(1) >= 3
            fix = np.flatnonzero((flat | speck) & (own > 0) | (speck & (own == 0)))
            if fix.size == 0:
                break
            # new label: most common differing neighbour label
            nt = ntag[fix]
            dm = differs[fix]
            choice = np.where(dm, nt, -1)
            new = np.array([np.bincount(row[row >= 0]).argmax() if np.any(row >= 0) else own[f]
                            for row, f in zip(choice, fix)])
            D.tag[idx[fix]] = new
        self._stage("cleanup", t)

    def _extract(self) -> Mesh:
        P, Tm, region, _, _ = self._finish()
        return self._make_mesh(P, Tm, region)

    def _finish(self, vrank=None, rank=0, box=None):
        """Final vertex positions + sliver removal.  Returns (P, T, region, used, movable)
        where ``used`` maps output vertices to Delaunay vertex ids.

        MPI runs pass ``vrank`` (per Delaunay vertex: the rank it is interior to, or -1
        for vertices near a cut between ranks), this ``rank`` and its ``box``.  Every rank
        applies the same ownership rule to a tet: the lowest rank among its interior
        vertices, or -- with none -- the rank whose box holds its centroid.  A rank only
        moves its interior vertices that share no tet with another rank's interior vertex,
        and only changes tets containing such a vertex, so tets on the seams are identical
        on both sides and the pieces fit together."""
        D = self.D
        t0 = time.time()
        idx = np.flatnonzero(D.alive[: D.nt])
        idx = idx[np.all(D.T[idx] >= 4, axis=1) & (D.tag[idx] > 0)]
        T = D.T[idx]
        used, inv = np.unique(T, return_inverse=True)
        P = D.points[used]
        Tm = inv.reshape(T.shape)
        movable = None
        if vrank is not None:
            vr = vrank[used]
            mine = vr == rank
            foreign = (vr >= 0) & ~mine
            movable = mine.copy()
            movable[Tm[foreign[Tm].any(1)]] = False
        # Delaunay worked on coordinates snapped to its integer grid; put every vertex back
        # at its exact position (e.g. exactly on a CAD plane) unless that flips a tet
        exact = self.vpos[used]
        if movable is not None:                  # frozen vertices stay on the shared grid
            exact[~movable] = P[~movable]
        Pn = exact.copy()
        for _ in range(20):
            X = Pn[Tm]
            a = X[:, 0]
            vol = np.einsum("ij,ij->i", X[:, 1] - a, np.cross(X[:, 2] - a, X[:, 3] - a))
            bad = vol <= 0
            if not bad.any():
                break
            vb = np.unique(Tm[bad])
            Pn[vb] = P[vb]
        else:
            Pn = P
        P = Pn
        self._stage("cleanup", t0)
        # final sliver removal by vertex perturbation (connectivity fixed)
        t = time.time()
        from .optimize import flip32_slivers, flip_slivers, improve_slivers
        kind = self.vkind[used]

        # surface points may only slide within their own smooth patch: the projected point
        # must keep (nearly) the same surface normal, so it cannot hop over a sharp edge
        sv = np.flatnonzero(kind == SURFACE)
        n0 = np.zeros((P.shape[0], 3))
        if sv.size:
            _, _, f0 = self.closest(P[sv], self.h_max)
            n0[sv] = self.surf.normals[np.maximum(f0, 0)]
        cos_ok = np.cos(np.radians(0.5 * self.opt["feature_angle"]))
        tgt = self.opt["min_dihedral"]
        region = D.tag[idx].copy()
        if vrank is not None:
            # the tets this rank keeps that cannot change, and the tets the polish may
            # touch: those with a movable vertex plus everything around them
            big = np.iinfo(np.int64).max
            low = np.where(vr[Tm] >= 0, vr[Tm], big).min(1)
            cen = P[Tm].mean(1)
            inb = np.all((cen >= box[0]) & (cen < box[1]), axis=1)
            mine_t = (low == rank) | ((low == big) & inb)
            hasmv = movable[Tm].any(1)
            fixed = mine_t & ~hasmv
            T_fixed, r_fixed = Tm[fixed], region[fixed]
            near = np.zeros(P.shape[0], bool)
            near[Tm[hasmv]] = True
            work = near[Tm].any(1)
            Tm, region = Tm[work], region[work]
        before = int(np.sum(_min_dihedral(P[Tm]) < tgt))
        surface = (self.tindex, self.surf.normals, n0, cos_ok)
        mv = np.ones(P.shape[0], bool) if movable is None else movable
        free, slide = (kind == VOLUME) & mv, (kind == SURFACE) & mv
        nm = improve_slivers(P, Tm, free, slide, surface, target=max(tgt, 15.0), rng=self.rng)
        Tm, region, n32 = flip32_slivers(P, Tm, region, target=tgt, movable=movable)
        Tm, region, n23 = flip_slivers(P, Tm, region, target=tgt, movable=movable)
        if n32 + n23:
            nm += improve_slivers(P, Tm, free, slide, surface, target=max(tgt, 15.0), iters=6,
                                  rng=self.rng)
        if vrank is not None:                    # keep this rank's share of the tets
            keep = movable[Tm].any(1)
            Tm = np.concatenate([Tm[keep], T_fixed])
            region = np.concatenate([region[keep], r_fixed])
        after = int(np.sum(_min_dihedral(P[Tm]) < tgt))
        self._stage("optimize", t)
        self.log(f"sliver pass: {nm} vertex moves, {n32 + n23} flips, tets below {tgt:g} deg: "
                 f"{before} -> {after}")
        return P, Tm, region, used, movable

    def _fix_corners(self, rounds=4):
        """Surface-only mode: circumcenter labels cut corners at convex sharp edges of the
        model (a tet spanning the edge has its circumcenter outside although the tet is
        inside).  Where a face against the outside strays from the CAD surface, the
        outside tet is relabeled by its centroid: there the model is locally convex, and
        a tet spanning its surface lies inside it."""
        D = self.D
        tol = 0.25 * self.opt["surface_tol"]
        for _ in range(rounds):
            idx = np.flatnonzero(D.alive[: D.nt])
            idx = idx[np.all(D.T[idx] >= 4, axis=1)]
            tag, nb = D.tag[idx], D.N[idx]
            ntag = np.where(nb >= 0, D.tag[np.maximum(nb, 0)], 0)
            ts, fs = [], []
            for i in range(4):
                m = (tag > 0) & (ntag[:, i] == 0)          # faces against the outside
                ts.append(nb[m, i])
                fs.append(D.T[idx[m]][:, [j for j in range(4) if j != i]])
            out_t, F = np.concatenate(ts), np.vstack(fs)
            cf = D.points[F].mean(1)
            hf = self.h_at(cf)
            d, _, _ = self.closest(cf, 2 * hf)
            cand = np.unique(out_t[~(d <= tol * hf)])
            cand = cand[cand >= 0]
            cand = cand[np.all(D.T[cand] >= 4, axis=1)]
            if cand.size == 0:
                break
            new = self.label(D.points[D.T[cand]].mean(1))
            ch = new != D.tag[cand]
            if not ch.any():
                break
            D.tag[cand[ch]] = new[ch]

    def surface_mesh(self):
        """The region interfaces of the current triangulation (after ``generate`` and
        ``_cleanup``), for meshing the parts separately (``mesh_parts``).

        Returns a dict with the used vertices (exact positions ``P``, grid coordinates
        ``G``, Delaunay tie-break priorities ``prio``, ``kind``) and the interface faces
        ``F`` oriented so that region ``r_pos`` lies on the side of their normal and
        ``r_neg`` (0 = outside) on the other.  Each face also gets a *protecting ball*
        (``ball_c``, ``ball_r``): a sphere through its three vertices with no other surface
        point inside.  Any later Delaunay mesh of these points that keeps its own extra
        points out of the balls contains every one of these faces."""
        D = self.D
        idx = np.flatnonzero(D.alive[: D.nt])
        idx = idx[np.all(D.T[idx] >= 4, axis=1) & (D.tag[idx] > 0)]
        T, tag, nb = D.T[idx], D.tag[idx], D.N[idx]
        nbc = np.maximum(nb, 0)
        ntag = np.where(nb >= 0, D.tag[nbc], 0)
        Fs, rp, rn, t1, t2 = [], [], [], [], []
        for i in range(4):
            m = (ntag[:, i] != tag) & (tag > ntag[:, i])     # each face once
            Fs.append(T[m][:, [j for j in range(4) if j != i]])
            rp.append(tag[m])
            rn.append(ntag[m, i])
            t1.append(idx[m])
            t2.append(nb[m, i])
        F = np.vstack(Fs)
        rp, rn = np.concatenate(rp), np.concatenate(rn)
        t1, t2 = np.concatenate(t1), np.concatenate(t2)
        # orient: the apex of t1 (region rp) on the positive side
        TT = D.T[t1]
        apex = TT[(TT[:, :, None] != F[:, None, :]).all(2)]
        Gv = D.V
        o = orient_rows(Gv[F[:, 0]], Gv[F[:, 1]], Gv[F[:, 2]], Gv[apex])
        sw = o < 0
        F[sw] = F[sw][:, [0, 2, 1]]
        # protecting balls: the smallest sphere through the face in the pencil spanned by
        # the circumspheres of its two tets (both empty of other points)
        Pg = D.to_world(Gv[F].reshape(-1, 3)).reshape(-1, 3, 3)
        a, b, c = Pg[:, 0], Pg[:, 1], Pg[:, 2]
        ab, ac = b - a, c - a
        n = np.cross(ab, ac)
        nn = np.einsum("ij,ij->i", n, n)
        cf = a + (np.cross(n, ab) * np.einsum("ij,ij->i", ac, ac)[:, None]
                  + np.cross(ac, n) * np.einsum("ij,ij->i", ab, ab)[:, None]) / (2 * nn[:, None])
        un = n / np.sqrt(nn)[:, None]
        rf2 = np.einsum("ij,ij->i", a - cf, a - cf)
        c1 = D.to_world(D.cc[t1])
        s1 = np.einsum("ij,ij->i", c1 - cf, un)
        has2 = t2 >= 0
        s2 = np.where(has2, np.einsum("ij,ij->i", D.to_world(D.cc[np.maximum(t2, 0)]) - cf, un), s1)
        s = np.clip(0.0, np.minimum(s1, s2), np.maximum(s1, s2))
        used, inv = np.unique(F, return_inverse=True)
        return {"P": self.vpos[used], "G": Gv[used], "prio": D.prio[used], "kind": self.vkind[used],
                "F": inv.reshape(F.shape), "r_pos": rp, "r_neg": rn,
                "ball_c": cf + s[:, None] * un, "ball_r": np.sqrt(rf2 + s * s),
                "dt_box": (D.lo, D.lo + D.scale * (_GRID_L - 1)), "nv_total": int(D.nv)}

    def _nested_pairs(self):
        """(b, c) pairs of bodies where higher-priority body c sits inside body b."""
        pairs = []
        inbox = (np.all(self.bb_lo[None, :, :] >= self.bb_lo[:, None, :], axis=2)
                 & np.all(self.bb_hi[None, :, :] <= self.bb_hi[:, None, :], axis=2)
                 & (self.prio[None, :] > self.prio[:, None]))          # [b, c]: c within b
        bs, cs = np.nonzero(inbox)
        if bs.size == 0:
            return pairs
        k = 9
        pts, pb, pp = [], [], []
        for j, (b, c) in enumerate(zip(bs, cs)):
            Vc = self.bodies[c].vertices
            pts.append(Vc[np.linspace(0, Vc.shape[0] - 1, min(k, Vc.shape[0])).astype(int)])
            pb.append(np.full(pts[-1].shape[0], b))
            pp.append(np.full(pts[-1].shape[0], j))
        r = self.cls.inside(np.vstack(pts), np.concatenate(pb))[0]
        pp = np.concatenate(pp)
        frac = np.bincount(pp, weights=r, minlength=bs.size) / np.bincount(pp, minlength=bs.size)
        return [(int(b), int(c)) for b, c, f in zip(bs, cs, frac) if f > 0.5]

    def _make_mesh(self, P, Tm, region):
        mesh = Mesh(P, Tm, region, [b.name for b in self.bodies], unit=self.model.unit,
                    region_materials=[b.material for b in self.bodies],
                    region_material_ids=[b.material_id for b in self.bodies],
                    region_densities=[b.density for b in self.bodies])
        # expected region volumes: a body minus the higher-priority bodies inside it
        vols = np.array([b.volume for b in self.bodies])
        expect = vols.copy()
        for b, c in self._nested_pairs():
            expect[b] -= vols[c]
        mesh.stats = {"timings": dict(self.timings), "input": [b.report for b in self.bodies],
                      "body_volumes": [b.volume for b in self.bodies],
                      "expected_volumes": expect.tolist(),
                      "h_min": self.h_min, "h_max": self.h_max}
        self.log(f"done: {P.shape[0]} nodes, {Tm.shape[0]} tets")
        return mesh
