"""
Surface preparation: repair the CAD triangulation and find its features.

Concepts
--------
Welding
    STL stores every triangle separately, so shared corners are repeated.  Welding merges
    vertices closer than a tolerance so triangles become connected.

Watertight / manifold
    A closed solid's surface has every edge shared by exactly two triangles.  "Open" edges
    (one triangle) mean holes; "non-manifold" edges (3+) usually mean bodies touching or a
    bad export.  Inside/outside tests here are parity based and survive small defects.

Orientation
    Triangle winding (counter-clockwise seen from outside) defines the outward normal.
    Neighbouring triangles must traverse their shared edge in opposite directions; we flip
    triangles to make that true, then flip whole shells so outer skins point out and
    internal voids point in.

Features
    Sharp edges are where the angle between neighbouring normals exceeds ``feature_angle``
    (CAD edges between faces).  They are preserved exactly in the tet mesh by placing
    vertices along them first.  Corners are where feature edges meet or turn sharply.

Curvature
    Across a smooth (non-feature) edge, angle-between-normals / distance-between-centres
    estimates the curvature 1/R.  The sizing field uses it so curved surfaces get enough
    elements per arc.
"""
from __future__ import annotations

import numpy as np


# ======================================================================== topology
def half_edges(F):
    """Directed half-edges of triangles.  Returns (E (3m,2), face index (3m,),
    undirected edge id per half-edge (3m,), unique undirected edges (k,2), counts (k,))."""
    E = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    fo = np.tile(np.arange(F.shape[0]), 3)
    key = np.sort(E, axis=1)
    uniq, eid, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    return E, fo, eid.ravel(), uniq, cnt


def manifold_pairs(F):
    """Pairs of faces sharing a manifold edge: (f1, f2, same_direction, edge (v0,v1))."""
    E, fo, eid, uniq, cnt = half_edges(F)
    m = cnt[eid] == 2
    h = np.flatnonzero(m)
    h = h[np.argsort(eid[h], kind="stable")]
    h1, h2 = h[0::2], h[1::2]
    same = E[h1, 0] == E[h2, 0]
    return fo[h1], fo[h2], same, E[h1]


def face_normals(V, F, unit=True):
    """Triangle normals (unit, unless ``unit`` is False)."""
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    if unit:
        n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
    return n


def components(nf, f1, f2):
    """Connected components of faces linked by (f1, f2) pairs (label propagation)."""
    lab = np.arange(nf)
    while True:
        m = np.minimum(lab[f1], lab[f2])
        new = lab.copy()
        np.minimum.at(new, f1, m)
        np.minimum.at(new, f2, m)
        new = new[new]                       # pointer jumping speeds up convergence
        if np.array_equal(new, lab):
            break
        lab = new
    _, comp = np.unique(lab, return_inverse=True)
    return comp.ravel()


# ======================================================================== repair
def clean_body(body, tol):
    """Weld, drop degenerate/duplicate triangles, orient consistently and outward.
    Updates ``body`` in place and fills ``body.report``."""
    V, F = np.asarray(body.vertices, float), np.asarray(body.faces, np.int64)
    rep = {"input_triangles": int(F.shape[0])}
    # --- weld vertices on a tolerance grid
    key = np.rint(V / tol).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    V = V[first]
    F = inv.ravel()[F]
    # --- degenerate and duplicate triangles
    deg = (F[:, 0] == F[:, 1]) | (F[:, 1] == F[:, 2]) | (F[:, 2] == F[:, 0])
    area2 = np.linalg.norm(face_normals(V, F, unit=False), axis=1)
    deg |= area2 <= tol * tol
    F = F[~deg]
    _, ui = np.unique(np.sort(F, axis=1), axis=0, return_index=True)
    rep["removed_degenerate"] = int(deg.sum())
    rep["removed_duplicate"] = int(F.shape[0] - ui.size)
    F = F[np.sort(ui)]
    # --- consistent winding: BFS sign propagation over manifold edges
    f1, f2, same, _ = manifold_pairs(F)
    comp = components(F.shape[0], f1, f2)
    ncomp = comp.max() + 1 if comp.size else 0
    flip = np.full(F.shape[0], -1, np.int64)
    seeds = np.unique(comp, return_index=True)[1]
    flip[seeds] = 0
    # adjacency in both directions
    a = np.concatenate([f1, f2])
    b = np.concatenate([f2, f1])
    s = np.concatenate([same, same]).astype(np.int64)
    order = np.argsort(a, kind="stable")
    a, b, s = a[order], b[order], s[order]
    start = np.searchsorted(a, np.arange(F.shape[0] + 1))
    frontier = seeds
    conflicts = 0
    while frontier.size:
        cnt = start[frontier + 1] - start[frontier]
        idx = np.repeat(start[frontier], cnt) + (np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt))
        src = np.repeat(frontier, cnt)
        nb = b[idx]
        want = flip[src] ^ s[idx]
        known = flip[nb] >= 0
        conflicts += int(np.sum(known & (flip[nb] != want)))
        nb, want = nb[~known], want[~known]
        nb, ui = np.unique(nb, return_index=True)
        flip[nb] = want[ui]
        frontier = nb
    flip[flip < 0] = 0
    F[flip == 1] = F[flip == 1][:, ::-1]
    rep["non_orientable_edges"] = conflicts // 2
    # --- outward: each shell positive, shells nested an odd number of times negative
    vol = np.einsum("ij,ij->i", V[F[:, 0]], np.cross(V[F[:, 1]], V[F[:, 2]])) / 6.0
    cv = np.bincount(comp, weights=vol, minlength=ncomp)
    neg = cv < 0
    F[neg[comp]] = F[neg[comp]][:, ::-1]
    if 1 < ncomp <= 200:
        from .spatial import inside_parity
        depth = np.zeros(ncomp, int)
        for i in range(ncomp):
            p = V[F[comp == i][0]].mean(0)       # a point on shell i
            for j in range(ncomp):
                if i != j and abs(cv[j]) > abs(cv[i]):
                    depth[i] += int(inside_parity(p[None], V, F[comp == j])[0])
        inner = depth % 2 == 1
        F[inner[comp]] = F[inner[comp]][:, ::-1]
    # --- watertightness report
    _, _, _, uniq, cnt = half_edges(F)
    rep["shells"] = int(ncomp)
    rep["open_edges"] = int(np.sum(cnt == 1))
    rep["nonmanifold_edges"] = int(np.sum(cnt > 2))
    rep["watertight"] = rep["open_edges"] == 0 and rep["nonmanifold_edges"] == 0
    used = np.unique(F)
    remap = np.full(V.shape[0], -1, np.int64)
    remap[used] = np.arange(used.size)
    body.vertices, body.faces = V[used], remap[F]
    rep["triangles"] = int(F.shape[0])
    rep["volume"] = float(body.volume)
    body.report = rep
    return body


# ======================================================================== combined surface
class Surface:
    """All bodies' triangles in one welded vertex array, plus features and curvature.

    Attributes
        V (n,3), F (m,3), face_body (m,) body index, normals (m,3)
        feature_edges (k,2) vertex pairs, corners (c,) vertex ids, polylines: list of
        vertex-id arrays (closed loops repeat their first vertex at the end)
        curvature (n,) per-vertex 1/R estimate (smooth edges only)
        face_curvature (m,) largest 1/R across the smooth edges of each triangle
    """

    def __init__(self, bodies, tol, feature_angle=30.0, corner_angle=30.0):
        Vs, Fs, fb, off = [], [], [], 0
        for i, b in enumerate(bodies):
            Vs.append(b.vertices)
            Fs.append(b.faces + off)
            fb.append(np.full(b.faces.shape[0], i))
            off += b.vertices.shape[0]
        V = np.vstack(Vs)
        F = np.vstack(Fs)
        key = np.rint(V / tol).astype(np.int64)
        _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
        self.V = V[first]
        self.F = inv.ravel()[F]
        self.face_body = np.concatenate(fb)
        self.nbodies = len(bodies)
        self.normals = face_normals(self.V, self.F)
        self.tol = tol
        self._features(feature_angle, corner_angle)

    # ------------------------------------------------------------------ features
    def _features(self, feature_angle, corner_angle):
        V, F = self.V, self.F
        feats = []
        kappa = np.zeros(V.shape[0])
        kface = np.zeros(F.shape[0])
        cos_t = np.cos(np.radians(feature_angle))
        for bi in range(self.nbodies):
            fidx = np.flatnonzero(self.face_body == bi)
            Fb = F[fidx]
            E, fo, eid, uniq, cnt = half_edges(Fb)
            feats.append(uniq[cnt != 2])                            # open / non-manifold
            f1, f2, same, ev = manifold_pairs(Fb)
            n1, n2 = self.normals[fidx[f1]], self.normals[fidx[f2]]
            c = np.clip(np.einsum("ij,ij->i", n1, n2), -1, 1)
            sharp = c < cos_t
            feats.append(np.sort(ev[sharp], axis=1))
            # curvature across smooth edges: angle / distance between triangle centres
            sm = ~sharp
            # distance across the edge: mean width of the two triangles measured
            # perpendicular to the edge (long CAD strips are narrow across, long along)
            a0 = V[ev[sm][:, 0]]
            e = V[ev[sm][:, 1]] - a0
            e /= np.maximum(np.linalg.norm(e, axis=1, keepdims=True), 1e-300)

            def width(fl):
                X = V[Fb[fl]] - a0[:, None, :]
                X -= np.einsum("ikj,ij->ik", X, e)[:, :, None] * e[:, None, :]
                return np.linalg.norm(X, axis=2).max(1)
            d = 0.5 * (width(f1[sm]) + width(f2[sm]))
            k = np.arccos(c[sm]) / np.maximum(d, 1e-300)
            for col in (0, 1):
                np.maximum.at(kappa, ev[sm][:, col], k)
            np.maximum.at(kface, fidx[f1[sm]], k)
            np.maximum.at(kface, fidx[f2[sm]], k)
        E = np.vstack(feats) if feats else np.zeros((0, 2), np.int64)
        E = np.unique(np.sort(E, axis=1), axis=0) if E.size else E.reshape(0, 2)
        self.feature_edges = E
        self.curvature = kappa
        self.face_curvature = kface
        self.corners, self.polylines = _chain(V, E, corner_angle)

    # ------------------------------------------------------------------ convenience
    @property
    def feature_vertices(self):
        return np.unique(self.feature_edges)


def _chain(V, E, corner_angle):
    """Split the feature-edge graph into polylines between corners."""
    if E.shape[0] == 0:
        return np.zeros(0, np.int64), []
    nv = V.shape[0]
    deg = np.bincount(E.ravel(), minlength=nv)
    adj = [[] for _ in range(nv)]
    for a, b in E:
        adj[a].append(b)
        adj[b].append(a)
    corner = (deg > 0) & (deg != 2)
    cos_c = np.cos(np.radians(180.0 - corner_angle))
    for v in np.flatnonzero(deg == 2):
        a, b = adj[v]
        u, w = V[a] - V[v], V[b] - V[v]
        cang = np.dot(u, w) / max(np.linalg.norm(u) * np.linalg.norm(w), 1e-300)
        if cang > cos_c:            # angle between the two edges below 180-corner_angle
            corner[v] = True
    used = set()
    polylines = []

    def walk(s, n):
        line = [s, n]
        used.add((min(s, n), max(s, n)))
        prev, cur = s, n
        while not corner[cur]:
            nxt = adj[cur][0] if adj[cur][0] != prev else adj[cur][1]
            e = (min(cur, nxt), max(cur, nxt))
            if e in used:
                break
            used.add(e)
            line.append(nxt)
            prev, cur = cur, nxt
        return np.array(line, np.int64)

    for c in np.flatnonzero(corner):
        for n in adj[c]:
            if (min(c, n), max(c, n)) not in used:
                polylines.append(walk(c, n))
    # loops without corners (e.g. a circular edge): start anywhere
    for a, b in E:
        if (min(a, b), max(a, b)) not in used:
            line = walk(a, b)
            polylines.append(line)
    return np.flatnonzero(corner), polylines
