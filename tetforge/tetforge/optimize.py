"""
Final quality pass: sliver removal by vertex perturbation (fixed connectivity).

Concept
-------
Delaunay refinement guarantees well-shaped *circumspheres*, but a "sliver" -- four nearly
coplanar points spread around a circle -- has a perfectly fine circumsphere and still
almost zero volume.  Slivers survive refinement and smoothing.  A sliver has a tiny
dihedral angle and is very sensitive to the position of its vertices, so moving one
vertex slightly usually fixes it.

For every vertex of a bad tet we try a handful of random nearby positions and keep the
one that maximizes the worst dihedral angle among *all* tets around that vertex
(never accepting an inverted tet).  Vertices that share a tet are never moved in the
same sweep, so all accepted moves are independent and the mesh stays valid.  Interior
points move freely; surface points slide along the surface (moved, then projected back
onto the CAD triangles); points on sharp edges and corners stay put.
"""
from __future__ import annotations

import numpy as np

from ._kernels import neighbors_of, sliver_perturb_parallel, vertex_tets_csr
from .mesher import _min_dihedral


def improve_slivers(P, T, free, slide=None, surface=None, target=15.0, iters=12, trials=24,
                    rng=None, step=0.25):
    """Perturb vertices of tets whose min dihedral < ``target`` degrees (compiled, parallel
    over independent vertex sets).

    P (n,3) is modified in place.  ``free``: bool mask of vertices allowed to move in 3D;
    ``slide``: bool mask of vertices that may move along the surface, which needs
    ``surface`` = (TriIndex of the surface, its face normals, per-vertex normals n0, cos_ok):
    a sliding vertex is projected back onto the surface and must keep a normal within
    cos_ok of n0, so it cannot hop over a sharp edge.  Returns the number of moves."""
    rng = rng or np.random.default_rng(0)
    nv = P.shape[0]
    slide = np.zeros(nv, bool) if slide is None else np.asarray(slide, bool)
    vt_t, _, start = vertex_tets_csr(T, nv)
    md = _min_dihedral(P[T])
    if surface is None:
        slide = np.zeros(nv, bool)
        z3, z1, zi = np.zeros((1, 3)), np.zeros(1), np.zeros(1, np.int64)
        keys, tris, A, B, C, cen, rad, nrm, fid = zi, zi, z3, z3, z3, z3, z1, z3, zi
        origin, cell, fn, n0, cos_ok = np.zeros(3), 1.0, z3, np.zeros((nv, 3)), 1.0
    else:
        ix, fn, n0, cos_ok = surface
        keys, tris, A, B, C, cen, rad, nrm, fid = (ix.keys, ix.tris, ix.A, ix.B, ix.C, ix.cen,
                                                   ix.rad, ix.nrm, ix.fid)
        origin, cell = ix.origin, float(ix.cell)
    return int(sliver_perturb_parallel(
        P, T, start, vt_t, np.asarray(free, bool), slide, np.ascontiguousarray(n0, float), md,
        float(target), int(iters), int(trials), float(step), int(rng.integers(1 << 30)), keys,
        tris, A, B, C, cen, rad, nrm, fid, np.ascontiguousarray(fn, float), origin, cell,
        float(cos_ok)))


# ============================================================================ 2-3 flips
def _orient(a, b, c, d):
    return np.einsum("ij,ij->i", b - a, np.cross(c - a, d - a))


def _eligible(T, movable):
    """Tets a flip may touch: those with at least one movable vertex (all when None)."""
    if movable is None:
        return np.ones(T.shape[0], bool)
    return movable[T].any(1)


def flip_slivers(P, T, region, target=10.0, iters=4, movable=None):
    """Remove slivers with 2-3 flips: a sliver (a,b,c,d) and its neighbour (a,b,c,e) across
    face abc are replaced by the three tets (d,e,a,b), (d,e,b,c), (d,e,c,a) -- valid when
    the segment d-e pierces triangle abc.  A flat sliver lying on a region boundary (four
    surface points on one CAD face) cannot be fixed by moving its vertices, but this flip
    removes it.  The new tets join the neighbour's region; the sliver's (tiny) volume is
    all that changes hands.  Only flips that raise the worst angle are applied.
    ``movable`` (bool per vertex, MPI runs): only tets with a movable vertex may change.
    Returns (T, region, number of flips)."""
    from .mesher import _min_dihedral
    total = 0
    for _ in range(iters):
        md = _min_dihedral(P[T])
        elig = _eligible(T, movable)
        S = np.flatnonzero((md < target) & elig)
        if S.size == 0:
            break
        vt_t, _, vstart = vertex_tets_csr(T, P.shape[0])
        NS = neighbors_of(T, S, vt_t, vstart)
        best_q = np.full(S.size, -1.0)
        best = np.zeros((S.size, 3, 4), np.int64)
        best_n = np.full(S.size, -1, np.int64)
        for i in range(4):
            n = NS[:, i]
            ok = (n >= 0) & elig[np.maximum(n, 0)]
            d = T[S, i]
            face = T[S][:, [j for j in range(4) if j != i]]           # a, b, c
            Tn = T[np.maximum(n, 0)]
            e = Tn[np.arange(S.size), np.argmax(_not_in(Tn, face), axis=1)]
            a, b, c = face[:, 0], face[:, 1], face[:, 2]
            cand = np.stack([np.stack([d, e, a, b], 1), np.stack([d, e, b, c], 1),
                             np.stack([d, e, c, a], 1)], 1)           # (s,3,4)
            X = P[cand]                                               # (s,3,4,3)
            vol = np.stack([_orient(X[:, k, 0], X[:, k, 1], X[:, k, 2], X[:, k, 3]) for k in range(3)], 1)
            pos = np.all(vol > 0, 1)
            neg = np.all(vol < 0, 1)
            ok &= pos | neg
            # make all three positively oriented
            sw = neg[:, None] & np.ones((1, 3), bool)
            cand[sw] = cand[sw][:, [1, 0, 2, 3]]
            if movable is not None:
                ok &= movable[cand].any(2).all(1)
            q = np.min(np.stack([_min_dihedral(P[cand[:, k]]) for k in range(3)], 1), 1)
            old = np.minimum(md[S], md[np.maximum(n, 0)])
            ok &= q > old + 1e-3
            upd = ok & (q > best_q)
            best_q[upd] = q[upd]
            best[upd] = cand[upd]
            best_n[upd] = n[upd]
        good = np.flatnonzero(best_n >= 0)
        if good.size == 0:
            break
        # independent set: no tet used by two flips (greedy by quality gain)
        order = good[np.argsort(-best_q[good])]
        used = np.zeros(T.shape[0], bool)
        take = []
        s_t, n_t = S[order], best_n[order]
        for k in range(order.size):                       # cheap: only the few slivers
            a_, b_ = s_t[k], n_t[k]
            if not used[a_] and not used[b_]:
                used[a_] = used[b_] = True
                take.append(order[k])
        take = np.array(take, np.int64)
        old_t = np.concatenate([S[take], best_n[take]])
        new_t = best[take].reshape(-1, 4)
        new_r = np.repeat(region[best_n[take]], 3)
        keep = np.ones(T.shape[0], bool)
        keep[old_t] = False
        T = np.concatenate([T[keep], new_t])
        region = np.concatenate([region[keep], new_r])
        total += take.size
    return T, region, total


def _not_in(Tn, face):
    """Boolean (s,4): which vertex of each neighbour tet is not on the shared face."""
    return ~((Tn[:, :, None] == face[:, None, :]).any(2))


def flip32_slivers(P, T, region, target=10.0, iters=4, movable=None):
    """Edge removal (3-2 flip) for slivers: if an edge (u,v) of a sliver is surrounded by
    exactly three tets whose other vertices form a triangle (p,q,r), those three tets are
    replaced by (p,q,r,u) and (p,q,r,v) -- valid when the edge pierces that triangle.
    This is what removes flat slivers lying on a CAD face, which no vertex move or 2-3
    flip can fix.  The new tets take the region shared by the two non-sliver tets."""
    from .mesher import _min_dihedral
    total = 0
    for _ in range(iters):
        md = _min_dihedral(P[T])
        elig = _eligible(T, movable)
        S = np.flatnonzero((md < target) & elig)
        if S.size == 0:
            break
        nv = P.shape[0]
        vt_t, _, start = vertex_tets_csr(T, nv)
        E = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))
        cand_old, cand_new, cand_q, cand_reg = [], [], [], []
        for a_, b_ in E:
            u, v = T[S, a_], T[S, b_]
            cnt = start[u + 1] - start[u]
            rows = np.repeat(np.arange(S.size), cnt)
            idx = np.repeat(start[u], cnt) + (np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt))
            tt = vt_t[idx]
            has_v = np.any(T[tt] == v[rows][:, None], axis=1)
            rows, tt = rows[has_v], tt[has_v]
            ring = np.bincount(rows, minlength=S.size)
            ok3 = np.flatnonzero(ring == 3)
            if ok3.size == 0:
                continue
            m = np.isin(rows, ok3)
            rows, tt = rows[m], tt[m]
            o = np.argsort(rows, kind="stable")
            rows, tt = rows[o], tt[o]
            R3 = tt.reshape(-1, 3)                       # the three tets around the edge
            sid = rows[0::3]
            uu, vv = u[sid], v[sid]
            Tr = T[R3]                                    # (k,3,4)
            others = Tr[(Tr != uu[:, None, None]) & (Tr != vv[:, None, None])].reshape(-1, 3, 2)
            pq = np.sort(others.reshape(-1, 6), axis=1)
            # the 3 "other" pairs must form a triangle: 3 distinct vertices, each twice
            tri_ok = (pq[:, 0] == pq[:, 1]) & (pq[:, 2] == pq[:, 3]) & (pq[:, 4] == pq[:, 5]) & \
                     (pq[:, 1] != pq[:, 2]) & (pq[:, 3] != pq[:, 4])
            p_, q_, r_ = pq[:, 0], pq[:, 2], pq[:, 4]
            n1 = np.stack([p_, q_, r_, uu], 1)
            n2 = np.stack([p_, q_, r_, vv], 1)
            o1 = _orient(P[n1[:, 0]], P[n1[:, 1]], P[n1[:, 2]], P[n1[:, 3]])
            o2 = _orient(P[n2[:, 0]], P[n2[:, 1]], P[n2[:, 2]], P[n2[:, 3]])
            valid = tri_ok & (o1 * o2 < 0) & (o1 != 0) & (o2 != 0)
            sw1, sw2 = o1 < 0, o2 < 0
            n1[sw1] = n1[sw1][:, [1, 0, 2, 3]]
            n2[sw2] = n2[sw2][:, [1, 0, 2, 3]]
            q = np.minimum(_min_dihedral(P[n1]), _min_dihedral(P[n2]))
            old = md[R3].min(1)
            valid &= q > old + 1e-3
            valid &= elig[R3].all(1)
            if movable is not None:
                valid &= movable[n1].any(1) & movable[n2].any(1)
            # region: the two tets that are not the sliver must agree
            regs = region[R3]
            notsl = R3 != S[sid][:, None]
            r_other = np.where(notsl, regs, -1)
            rmax = r_other.max(1)
            rmin = np.where(notsl, regs, np.iinfo(np.int64).max).min(1)
            valid &= (rmax == rmin) & (notsl.sum(1) == 2)
            k = np.flatnonzero(valid)
            cand_old.append(R3[k])
            cand_new.append(np.stack([n1[k], n2[k]], 1))
            cand_q.append(q[k])
            cand_reg.append(rmax[k])
        if not cand_old:
            break
        old = np.concatenate(cand_old)
        new = np.concatenate(cand_new)
        qv = np.concatenate(cand_q)
        rg = np.concatenate(cand_reg)
        if old.shape[0] == 0:
            break
        order = np.argsort(-qv)
        used = np.zeros(T.shape[0], bool)
        take = []
        for kk in order:
            if not used[old[kk]].any():
                used[old[kk]] = True
                take.append(kk)
        take = np.array(take, np.int64)
        keep = np.ones(T.shape[0], bool)
        keep[old[take].ravel()] = False
        T = np.concatenate([T[keep], new[take].reshape(-1, 4)])
        region = np.concatenate([region[keep], np.repeat(rg[take], 2)])
        total += take.size
    return T, region, total
