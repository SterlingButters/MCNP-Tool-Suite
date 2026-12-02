"""
Surface-first meshing: one shared surface mesh, then every part's volume on its own.

    mesh = tf.mesh_parts(model, h_max=3, h_min=0.5, workers=8)

The result is a conformal (contiguous) mesh like ``tf.mesh`` gives: neighbouring parts
share the very same nodes and triangles on their interfaces.  The difference is how it is
built -- the volumes of the parts are meshed independently, in parallel processes, which
is what makes assemblies with thousands of parts tractable and lets a single part be
re-meshed without touching the others.

How it works
------------
1. Shared surface.  The normal pipeline runs with surface points only: corners, sharp
   edges and surface samples, tetrahedralized together and refined until the faces follow
   the CAD.  Each tet is labeled by the region holding its *circumcenter*.  The faces
   between differently labeled tets then form the *restricted Delaunay triangulation*
   of the region interfaces: a face is kept exactly when its dual Voronoi edge crosses an
   interface.  Every region's boundary comes out closed, and touching parts share one
   set of triangles.

2. Protecting balls.  Each interface face was a face of that Delaunay mesh, so there is a
   sphere through its three vertices with no other surface point inside (the smallest one
   between the circumspheres of its two tets).  This is the key to the next step.

3. One part at a time.  A part's volume is meshed from its own boundary vertices plus
   interior points that stay out of all protecting balls.  A face whose ball holds no other
   point is a face of *every* Delaunay mesh of those points.  The Delaunay predicates are
   exact, and ties between cospherical points are broken by stable vertex ids.  So every
   boundary triangle reappears exactly: no constrained-boundary repair is needed, only a
   check.  Interior refinement, smoothing and sliver removal never move a boundary vertex
   and never put a point inside a ball.  The part's tets are then found by flooding
   outward from the boundary faces, without any inside/outside tests.

4. Assembly.  The parts are joined on their shared node ids.  Boundary nodes are put back
   at their exact CAD positions, and a last sliver pass runs on the whole mesh.  That pass
   may slide boundary nodes along their surface, since it now sees both sides of every
   interface.
"""
from __future__ import annotations

import os
import time

import numpy as np

from ._kernels import ball_grid, balls_empty, flood_fill, in_balls
from .delaunay import Delaunay, orient
from .mesher import ALPHA, SURFACE, Mesher, _min_dihedral
from .model import Body
from .spatial import AssemblyClassifier, mis_select

_SH = {}                         # per-process shared data (sizing field, grid box, options)
_OFF = np.int64(1) << 40         # tie-break priorities of interior points start here
PART_CLEAR = 0.3                 # interior points keep >= PART_CLEAR * h from the boundary


def _init_worker(shared, threads):
    _SH.clear()
    _SH.update(shared)
    if threads:
        import numba
        numba.set_num_threads(max(1, min(threads, numba.config.NUMBA_NUM_THREADS)))


class _Balls:
    """Fast 'is this point inside any protecting ball' queries."""

    def __init__(self, C, R, pad):
        R = R * (1 + 1e-3) + pad
        self.C, self.R2 = np.ascontiguousarray(C, float), R * R
        if C.shape[0] == 0:
            self.n = None
            return
        lo, hi = (C - R[:, None]).min(0), (C + R[:, None]).max(0)
        cs = max(2.0 * float(np.median(R)), float(np.max(hi - lo)) / 128.0, 1e-12)
        n = (np.floor((hi - lo) / cs).astype(np.int64) + 1)
        self.lo, self.cs, self.n = lo, cs, n
        self.start, self.items = ball_grid(self.C, R, lo, cs, n)

    def __call__(self, Q):
        out = np.zeros(Q.shape[0], np.bool_)
        if self.n is not None and Q.shape[0]:
            in_balls(np.ascontiguousarray(Q, float), self.C, self.R2, self.lo, self.cs, self.n,
                     self.start, self.items, out)
        return out


def _face_keys(F):
    s = np.sort(F, axis=1)
    k0 = (s[:, 0] << 31) | s[:, 1]
    k1 = s[:, 2]
    return k0 * np.int64(1000003) ^ k1, k0, k1


class _Part:
    """Volume mesh of one region inside its fixed boundary triangulation."""

    def __init__(self, job):
        sh = _SH
        self.S, self.o, self.h_min = sh["S"], sh["opts"], sh["h_min"]
        self.region = job["region"]
        self.hb = job["body_size"]
        self.Ps, self.prio_s, self.F = job["P"], job["prio"], job["F"]
        self.rng = np.random.default_rng(self.o["seed"] + 7919 * self.region)
        self.dt_box = sh["dt_box"]
        scale = float(np.max(self.dt_box[1] - self.dt_box[0])) / ((1 << 17) - 1)
        lo, hi = self.Ps.min(0), self.Ps.max(0)
        self.lo, self.hi = lo, hi
        hs = self.h(self.Ps)
        bc, br = self._shift_balls(job["ball_c"], job["ball_r"], hs, scale)
        self.balls = _Balls(bc, br, 2.0 * scale)
        sp = max(1.1 * PART_CLEAR * float(hs.max()), float(np.max(hi - lo)) / 150.0)
        n = np.ceil((hi - lo) / sp).astype(np.int64) + 7
        self.cls = AssemblyClassifier([Body(f"r{self.region}", self.Ps, self.F)], lo - 3 * sp, sp, n)
        self.n_int = 0
        self.timings = {}

    # ---------------------------------------------------------------- helpers
    def _shift_balls(self, C0, R0, hs, scale):
        """Protecting balls that reach as little as possible into this part.

        The shared balls are empty of *every* surface point.  This part only needs them
        empty of its own points, so each ball's center can move outward (into the
        neighbour) along the face normal: the cap left inside the part gets thinner while
        the ball grows on the far side.  A shifted ball is kept only if it is verified to
        hold none of this part's boundary vertices; otherwise the shared ball is used."""
        P, F = self.Ps, self.F
        a, b, c = P[F[:, 0]], P[F[:, 1]], P[F[:, 2]]
        n = np.cross(b - a, c - a)
        n /= np.maximum(np.linalg.norm(n, axis=1), 1e-300)[:, None]       # outward
        ab, ac = b - a, c - a
        nn = np.cross(ab, ac)
        cf = a + (np.cross(nn, ab) * np.einsum("ij,ij->i", ac, ac)[:, None]
                  + np.cross(ac, nn) * np.einsum("ij,ij->i", ab, ab)[:, None]) \
            / (2 * np.einsum("ij,ij->i", nn, nn))[:, None]
        rf2 = np.einsum("ij,ij->i", a - cf, a - cf)
        rf = np.sqrt(rf2)
        s0 = np.einsum("ij,ij->i", C0 - cf, n)                 # current (safe) offset
        t = 0.25 * rf                                           # target cap height inside
        s1 = (rf2 - t * t) / (2 * t)
        try_ = s1 > s0
        C, R = C0.copy(), R0.copy()
        if not try_.any():
            return C, R
        Cn = cf[try_] + s1[try_, None] * n[try_]
        R2n = (rf2[try_] + s1[try_] ** 2) * (1 + 1e-6) + (4 * scale) ** 2
        cs = max(float(np.median(hs)), 1e-12)
        glo = P.min(0) - cs
        gn = np.floor((P.max(0) + cs - glo) / cs).astype(np.int64) + 1
        start, items = ball_grid(np.ascontiguousarray(P), np.zeros(P.shape[0]), glo, cs, gn)
        ok = np.zeros(Cn.shape[0], np.bool_)
        balls_empty(np.ascontiguousarray(P), glo, cs, gn, start, items, Cn, R2n,
                    np.ascontiguousarray(F[try_]), ok)
        idx = np.flatnonzero(try_)[ok]
        C[idx] = Cn[ok]
        R[idx] = np.sqrt(rf2[idx] + s1[idx] ** 2)
        return C, R

    def h(self, X):
        return np.maximum(np.minimum(self.S(X), self.hb), self.h_min)

    def _ok_interior(self, X):
        """Candidate interior points: inside the region, clear of the boundary, and outside
        every protecting ball."""
        if X.shape[0] == 0:
            return np.zeros(0, bool)
        ins, d = self.cls.inside(X, np.zeros(X.shape[0], np.int64))
        ok = ins & (d > PART_CLEAR * self.h(X))
        ok[ok] = ~self.balls(X[ok])
        return ok

    def _new_prio(self, k):
        p = _OFF + self.n_int + np.arange(k, dtype=np.int64)
        self.n_int += k
        return p

    # ---------------------------------------------------------------- triangulation
    def _build(self, Pi, prio_i):
        D = Delaunay(*self.dt_box, seed=self.o["seed"])
        ids = D.insert(np.vstack([self.Ps, Pi]), prio=np.concatenate([self.prio_s, prio_i]))
        ns = self.Ps.shape[0]
        if np.any(ids[:ns] < 0):
            raise RuntimeError(f"region {self.region}: boundary vertices merged on the grid")
        self.D = D
        self.sid = ids[:ns]                       # boundary vertex -> Delaunay id
        self.Fd = self.sid[self.F]
        cap = D.V.shape[0]
        self.is_surf = np.zeros(cap, bool)
        self.is_surf[self.sid] = True
        self.vpos = np.zeros((cap, 3))
        self.vpos[self.sid] = self.Ps
        ok = ids[ns:] >= 0
        self.vpos[ids[ns:][ok]] = Pi[ok]
        return self._fill()

    def _add(self, X):
        D = self.D
        ids = D.insert(X, prio=self._new_prio(X.shape[0]))
        if self.vpos.shape[0] < D.V.shape[0]:
            vp = np.zeros((D.V.shape[0], 3))
            vp[: self.vpos.shape[0]] = self.vpos
            su = np.zeros(D.V.shape[0], bool)
            su[: self.is_surf.size] = self.is_surf
            self.vpos, self.is_surf = vp, su
        ok = ids >= 0
        self.vpos[ids[ok]] = X[ok]
        return int(ok.sum())

    def _fill(self):
        """Find the boundary faces in the triangulation and flood the region's tets.
        Returns the boundary faces that are missing (normally none)."""
        D = self.D
        idx = np.flatnonzero(D.alive[: D.nt])
        T = D.T[idx]
        cand = self.is_surf[T].sum(1) >= 3
        idx, T = idx[cand], T[cand]
        hF, f0, f1 = _face_keys(self.Fd)
        o = np.argsort(hF)
        hF, f0, f1 = hF[o], f0[o], f1[o]
        blocked = np.zeros((D.T.shape[0], 4), np.bool_)
        found = np.zeros(self.Fd.shape[0], bool)
        seeds = []
        for i in range(4):
            fc = T[:, [j for j in range(4) if j != i]]
            h, k0, k1 = _face_keys(fc)
            j = np.clip(np.searchsorted(hF, h), 0, hF.size - 1)
            hit = (hF[j] == h) & (f0[j] == k0) & (f1[j] == k1)
            req = o[j[hit]]
            tt = idx[hit]
            blocked[tt, i] = True
            found[req] = True
            Fr = self.Fd[req]                      # outward-oriented face
            ap = D.T[tt, i]
            s = orient(D.V[Fr[:, 0]], D.V[Fr[:, 1]], D.V[Fr[:, 2]], D.V[ap])
            seeds.append(tt[s < 0])
        self.inside = np.zeros(D.T.shape[0], np.bool_)
        seeds = np.concatenate(seeds) if seeds else np.zeros(0, np.int64)
        leak_free = flood_fill(D.T, D.N, D.alive, blocked, seeds.astype(np.int64), self.inside)
        missing = np.flatnonzero(~found)
        if missing.size == 0 and not leak_free:
            missing = np.array([-1])
        return missing

    def _build_checked(self, Pi):
        for attempt in range(4):
            miss = self._build(Pi, self._new_prio(Pi.shape[0]))
            if miss.size == 0:
                return Pi
            # should not happen (every boundary face has an empty ball); drop the interior
            # points around the missing faces and try again
            if miss[0] < 0 or attempt == 3:
                break
            Fm = self.Ps[self.F[miss]]
            c = Fm.mean(1)
            r = np.linalg.norm(Fm - c[:, None], axis=2).max(1)
            near = _Balls(c, 3.0 * r, 0.0)(Pi)
            Pi = Pi[~near]
        raise RuntimeError(f"region {self.region}: {miss.size} boundary faces could not be "
                           "recovered")

    # ---------------------------------------------------------------- pipeline
    def run(self):
        t0 = time.time()
        o, S = self.o, self.S
        # interior candidates, cell by cell of the sizing grid
        i0 = np.clip(np.floor((self.lo - S.lo) / S.sp).astype(np.int64) - 1, 0, S.n - 2)
        i1 = np.clip(np.ceil((self.hi - S.lo) / S.sp).astype(np.int64) + 1, 0, S.n - 2)
        g = np.stack(np.meshgrid(*[np.arange(a, b + 1) for a, b in zip(i0, i1)], indexing="ij"),
                     -1).reshape(-1, 3)
        cen = S.lo + (g + 0.5) * S.sp
        hc = self.h(cen)
        cnt = np.floor((S.sp / (ALPHA * hc)) ** 3 * 1.2 + self.rng.random(cen.shape[0])).astype(np.int64)
        Pv = np.repeat(cen, cnt, axis=0) + (self.rng.random((cnt.sum(), 3)) - 0.5) * S.sp
        Pv = Pv[self._ok_interior(Pv)]
        # Poisson-disk thinning; boundary vertices are fixed
        ns = self.Ps.shape[0]
        P = np.vstack([self.Ps, Pv])
        hp = self.h(P)
        pr = np.concatenate([np.full(ns, np.inf), self.rng.random(Pv.shape[0])])
        keep = mis_select(P, ALPHA * hp, pr, keep=np.arange(P.shape[0]) < ns)
        Pi = Pv[keep[ns:]]
        self._stage("sampling", t0)
        t = time.time()
        Pi = self._build_checked(Pi)
        self._stage("delaunay", t)
        self._refine(10)
        for _ in range(int(o["smooth"])):
            t = time.time()
            Pi = self._smoothed()
            Pi = self._build_checked(Pi)
            self._stage("smoothing", t)
            self._refine(5)
        return self._extract()

    def _stage(self, name, t):
        self.timings[name] = self.timings.get(name, 0.0) + time.time() - t

    def _refine(self, rounds):
        o = self.o
        D = self.D
        since = -1
        for _ in range(rounds):
            t = time.time()
            D.epoch += 1
            idx = np.flatnonzero(D.alive[: D.nt] & self.inside[: D.nt])
            idx = idx[D.birth[idx] > since]
            since = D.epoch - 1
            T = D.T[idx]
            X = D.points[T]
            e = np.stack([np.linalg.norm(X[:, a] - X[:, b], axis=1)
                          for a, b in ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))], 1)
            R = np.sqrt(D.r2[idx]) * D.scale
            ht = self.h(X.mean(1))
            bad = (R > ht) | (R > o["max_radius_edge"] * e.min(1)) | \
                  (_min_dihedral(X) < o["min_dihedral"])
            c = D.to_world(D.cc[idx[bad]])
            c = c[self._ok_interior(c)]
            if c.shape[0] == 0:
                self._stage("refine", t)
                break
            # keep candidates apart from existing vertices and from each other
            vv = np.unique(D.T[np.flatnonzero(D.alive[: D.nt] & self.inside[: D.nt])])
            Pe = D.points[vv]
            P = np.vstack([Pe, c])
            hp = self.h(P)
            pr = np.concatenate([np.full(Pe.shape[0], np.inf), self.rng.random(c.shape[0])])
            keep = mis_select(P, 0.5 * hp, pr, keep=np.arange(P.shape[0]) < Pe.shape[0])
            c = c[keep[Pe.shape[0]:]]
            self._stage("refine", t)
            t = time.time()
            n_in = self._add(c) if c.shape[0] else 0
            miss = self._fill()
            self._stage("delaunay", t)
            if miss.size:
                raise RuntimeError(f"region {self.region}: refinement lost a boundary face")
            if n_in == 0:
                break

    def _interior_ids(self):
        D = self.D
        T = D.T[np.flatnonzero(D.alive[: D.nt] & self.inside[: D.nt])]
        v = np.unique(T)
        return T, v[~self.is_surf[v]]

    def _smoothed(self):
        """Move interior points to the volume-weighted average of the circumcenters
        around them ("optimal Delaunay" smoothing); returns the new interior points."""
        D = self.D
        idx = np.flatnonzero(D.alive[: D.nt] & self.inside[: D.nt])
        T = D.T[idx]
        X = self.vpos[T]
        a = X[:, 0]
        vol = np.abs(np.einsum("ij,ij->i", X[:, 1] - a, np.cross(X[:, 2] - a, X[:, 3] - a)))
        cc = D.to_world(D.cc[idx])
        nv = D.nv
        w = np.zeros(nv)
        acc = np.zeros((nv, 3))
        for j in range(4):
            np.add.at(w, T[:, j], vol)
            for k in range(3):
                np.add.at(acc[:, k], T[:, j], vol * cc[:, k])
        _, iv = self._interior_ids()
        P = self.vpos[iv].copy()
        m = w[iv] > 0
        step = acc[iv[m]] / w[iv[m], None] - P[m]
        lim = 0.3 * self.h(P[m])
        sl = np.linalg.norm(step, axis=1)
        P[m] += step * np.minimum(1.0, lim / np.maximum(sl, 1e-300))[:, None]
        return P[self._ok_interior(P)]

    def _extract(self):
        t = time.time()
        from .optimize import flip32_slivers, flip_slivers, improve_slivers
        D = self.D
        o = self.o
        T = D.T[np.flatnonzero(D.alive[: D.nt] & self.inside[: D.nt])]
        used, inv = np.unique(T, return_inverse=True)
        Tm = inv.reshape(T.shape)
        Psnap = D.points[used]
        mov = ~self.is_surf[used]
        # interior vertices back at their exact positions where that inverts nothing;
        # boundary vertices stay on the shared grid (they are restored after assembly)
        P = Psnap.copy()
        P[mov] = self.vpos[used][mov]
        for _ in range(20):
            X = P[Tm]
            a = X[:, 0]
            bad = np.einsum("ij,ij->i", X[:, 1] - a, np.cross(X[:, 2] - a, X[:, 3] - a)) <= 0
            if not bad.any():
                break
            vb = np.unique(Tm[bad])
            P[vb] = Psnap[vb]
        else:
            P = Psnap.copy()
        tgt = o["min_dihedral"]
        reg = np.full(Tm.shape[0], self.region, np.int64)
        nm = improve_slivers(P, Tm, mov, None, None, target=max(tgt, 15.0), rng=self.rng)
        Tm, reg, n32 = flip32_slivers(P, Tm, reg, target=tgt, movable=mov)
        Tm, reg, n23 = flip_slivers(P, Tm, reg, target=tgt, movable=mov)
        if n32 + n23:
            nm += improve_slivers(P, Tm, mov, None, None, target=max(tgt, 15.0), iters=6,
                                  rng=self.rng)
        self._stage("optimize", t)
        # output ids: boundary vertices by their shared id, interior ones as -(1 + k)
        loc = np.full(D.nv, -1, np.int64)
        loc[self.sid] = np.arange(self.sid.size)
        sur = self.is_surf[used]
        out = np.empty(used.size, np.int64)
        out[sur] = self.gid_of_local[loc[used[sur]]]
        k = np.cumsum(~sur) - 1
        out[~sur] = -(1 + k[~sur])
        return {"region": self.region, "T": out[Tm], "P_int": P[~sur],
                "timings": self.timings, "moves": int(nm), "flips": int(n32 + n23)}


def _mesh_region(job):
    t = time.time()
    p = _Part(job)
    p.gid_of_local = job["gid"]
    res = p.run()
    res["time"] = time.time() - t
    return res


def mesh_parts(model, workers=None, verbose=True, **opts):
    """Conformal mesh of ``model`` built part by part: one shared surface mesh, then each
    part's volume meshed independently (``workers`` processes; default: all cores).
    Accepts the options of :func:`tetforge.mesh`; per-part sizes come from the bodies.

    When ``workers`` > 1 the part meshing runs in fresh processes, so scripts calling this
    must sit under ``if __name__ == "__main__":`` (as for any multiprocessing code)."""
    import multiprocessing as mp
    defaults = dict(h_max=None, h_min=None, curvature_angle=15.0, cells_across=2.0,
                    gradation=0.3, feature_angle=35.0, surface_tol=0.1, max_radius_edge=2.0,
                    min_dihedral=10.0, smooth=1, gap_tol=None, max_points=3_000_000, seed=0,
                    verbose=verbose)
    unknown = set(opts) - set(defaults)
    if unknown:
        raise TypeError(f"unknown options: {sorted(unknown)}")
    o = {**defaults, **opts}
    t0 = time.time()

    def log(msg):
        if verbose:
            print(f"[tetforge-parts {time.time() - t0:7.2f}s] {msg}", flush=True)

    # 1. shared surface mesh ---------------------------------------------------------
    M = Mesher(model, **o)
    M.surface_only = True
    M.generate()
    SM = M.surface_mesh()
    F, rp, rn = SM["F"], SM["r_pos"], SM["r_neg"]
    ns = SM["P"].shape[0]
    log(f"shared surface: {ns} nodes, {F.shape[0]} triangles")
    t_surf = time.time() - t0

    # 2. one job per region -------------------------------------------------------------
    jobs = []
    for r in range(1, M.nb + 1):
        a, b = rp == r, rn == r
        sel = a | b
        if not sel.any():
            continue
        Fr = F[sel].copy()
        Fr[a[sel]] = Fr[a[sel]][:, [0, 2, 1]]         # outward normals
        used, inv = np.unique(Fr, return_inverse=True)
        h = M.S(SM["P"][used])
        est = sel.sum() + abs(M.bodies[r - 1].volume) / (ALPHA * float(np.median(h))) ** 3
        jobs.append({"region": r, "P": SM["P"][used], "prio": SM["prio"][used], "gid": used,
                     "F": inv.reshape(Fr.shape), "ball_c": SM["ball_c"][sel],
                     "ball_r": SM["ball_r"][sel], "body_size": float(M.body_size[r - 1]),
                     "est": float(est)})
    jobs.sort(key=lambda j: -j["est"])               # biggest first (better packing)
    shared = {"S": M.S, "dt_box": SM["dt_box"], "opts": o, "h_min": M.h_min}
    workers = int(workers or os.cpu_count() or 1)
    workers = max(1, min(workers, len(jobs)))
    if workers > 1:
        import sys
        main = getattr(sys.modules.get("__main__"), "__file__", None)
        if main is not None and not os.path.exists(main):
            # fresh worker processes re-import the main script, which a script read from
            # stdin (or similar) cannot provide
            import warnings
            warnings.warn("mesh_parts: worker processes need the calling script on disk; "
                          "meshing the parts in this process instead")
            workers = 1
    t1 = time.time()
    if workers == 1:
        _init_worker(shared, None)
        results = [_mesh_region(j) for j in jobs]
    else:
        threads = max(1, (os.cpu_count() or 1) // workers)
        ctx = mp.get_context("spawn")
        with ctx.Pool(workers, initializer=_init_worker, initargs=(shared, threads)) as pool:
            results = list(pool.imap_unordered(_mesh_region, jobs))
    t_parts = time.time() - t1
    log(f"{len(results)} parts meshed in {t_parts:.1f}s with {workers} worker(s); slowest "
        f"part {max(r['time'] for r in results):.1f}s")

    # 3. assemble ---------------------------------------------------------------------
    t2 = time.time()
    Psurf = M.D.to_world(SM["G"])
    Ps, Ts, regs = [Psurf], [], []
    off = ns
    for res in results:
        T = res["T"]
        T = np.where(T >= 0, T, off + (-T - 1))
        Ts.append(T)
        regs.append(np.full(T.shape[0], res["region"], np.int64))
        Ps.append(res["P_int"])
        off += res["P_int"].shape[0]
    P = np.vstack(Ps)
    T = np.vstack(Ts)
    region = np.concatenate(regs)
    used = np.zeros(P.shape[0], bool)
    used[T.ravel()] = True
    if not used.all():                                 # boundary nodes no part kept
        remap = np.cumsum(used) - 1
        P, T = P[used], remap[T]
        kind = SM["kind"][used[:ns]]
        nsk = int(used[:ns].sum())
        exact = SM["P"][used[:ns]]
    else:
        kind, nsk, exact = SM["kind"], ns, SM["P"]
    # boundary nodes back at their exact positions where that inverts nothing
    snap = P.copy()
    P[:nsk] = exact
    for _ in range(20):
        X = P[T]
        a = X[:, 0]
        bad = np.einsum("ij,ij->i", X[:, 1] - a, np.cross(X[:, 2] - a, X[:, 3] - a)) <= 0
        if not bad.any():
            break
        vb = np.unique(T[bad])
        P[vb] = snap[vb]
    else:
        P = snap
    # 4. final sliver pass over the whole mesh: boundary nodes may now slide along their
    # surface, since both sides of every interface are present
    from .optimize import flip32_slivers, flip_slivers, improve_slivers
    def region_volumes():
        X = P[T]
        a = X[:, 0]
        v = np.einsum("ij,ij->i", X[:, 1] - a, np.cross(X[:, 2] - a, X[:, 3] - a)) / 6
        return np.bincount(region - 1, weights=v, minlength=M.nb)
    v_before = region_volumes()
    vkind = np.concatenate([kind, np.full(P.shape[0] - nsk, 3)])
    tgt = o["min_dihedral"]
    before = int(np.sum(_min_dihedral(P[T]) < tgt))
    sv = np.flatnonzero(vkind == SURFACE)
    n0 = np.zeros((P.shape[0], 3))
    flat = np.zeros(P.shape[0], bool)
    if sv.size:
        _, _, f0 = M.closest(P[sv], M.h_max)
        n0[sv] = M.surf.normals[np.maximum(f0, 0)]
        flat[sv] = (f0 >= 0) & (M.surf.face_curvature[np.maximum(f0, 0)] == 0)
        # nodes sitting on a CAD tessellation vertex are exactly on the true (curved)
        # surface; nodes elsewhere already lie on the flat facets and can slide on them
        cadv = np.ascontiguousarray(M.surf.V).view([("", float)] * 3).ravel()
        mine = np.ascontiguousarray(P[sv]).view([("", float)] * 3).ravel()
        flat[sv] |= ~np.isin(mine, cadv)
    cos_ok = np.cos(np.radians(0.5 * o["feature_angle"]))
    surface = (M.tindex, M.surf.normals, n0, cos_ok)
    # interior nodes were already polished part by part; here boundary nodes may slide
    # too, except those on CAD vertices of curved faces (moving them onto a facet would
    # move them off the true surface and nibble at the volume)
    free, slide = vkind == 3, (vkind == SURFACE) & flat
    nm = improve_slivers(P, T, free, slide, surface, target=tgt, iters=6,
                         rng=np.random.default_rng(o["seed"]))
    T, region, n32 = flip32_slivers(P, T, region, target=tgt)
    T, region, n23 = flip_slivers(P, T, region, target=tgt)
    after = int(np.sum(_min_dihedral(P[T]) < tgt))
    v_after = region_volumes()
    if verbose:
        rel = np.abs(v_after - v_before) / np.maximum(np.abs(v_before), 1e-300)
        log(f"final pass changed region volumes by at most {100 * rel.max():.3f}%")
    log(f"assembled: {P.shape[0]} nodes, {T.shape[0]} tets; final pass {nm} moves, "
        f"{n32 + n23} flips, tets below {tgt:g} deg: {before} -> {after} "
        f"({time.time() - t2:.1f}s)")
    M.verbose = False
    mesh = M._make_mesh(P, T, region)
    tim = {}
    for res in results:
        for k, v in res["timings"].items():
            tim[k] = tim.get(k, 0.0) + v
    mesh.stats["parts"] = {"workers": workers, "time_surface": round(t_surf, 2),
                           "time_parts": round(t_parts, 2),
                           "time_assemble": round(time.time() - t2, 2),
                           "part_times": {int(r["region"]): round(r["time"], 2) for r in results},
                           "part_stage_totals": {k: round(v, 2) for k, v in tim.items()}}
    return mesh
