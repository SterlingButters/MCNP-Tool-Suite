"""
Compiled (Numba) kernels for the hot loops -- written as plain loops, which is how these
algorithms are naturally expressed:

* ``dt_insert``               Bowyer-Watson insertion, one point at a time (delaunay.py)
* ``closest_batch``           closest point on a triangle/segment grid index, parallel
* ``poisson_thin``            priority-ordered Poisson-disk thinning (spatial.mis_select)
* ``sliver_perturb_parallel`` sliver removal by vertex perturbation (optimize.py)
* ``trilinear``, ``min_dihedral_x``, ``vertex_tets_csr``, ``neighbors_of``  small helpers
* ``_insphere_exact``         exact in-sphere test with symbolic tie-breaking
* ``cross_owner_drop``        seam thinning for the MPI driver
* ``ball_grid``, ``in_balls``, ``balls_empty``, ``flood_fill``  for ``mesh_parts``

"""
from __future__ import annotations

import math

import numpy as np

from ._jit import njit, prange

_OFF = 1048576


# ============================================================================ helpers
@njit(cache=True)
def _orient_v(V, a, b, c, d):
    """Exact orientation of vertices a,b,c,d of the int64 coordinate array V."""
    ux = V[b, 0] - V[a, 0]
    uy = V[b, 1] - V[a, 1]
    uz = V[b, 2] - V[a, 2]
    vx = V[c, 0] - V[a, 0]
    vy = V[c, 1] - V[a, 1]
    vz = V[c, 2] - V[a, 2]
    wx = V[d, 0] - V[a, 0]
    wy = V[d, 1] - V[a, 1]
    wz = V[d, 2] - V[a, 2]
    return ux * (vy * wz - vz * wy) - uy * (vx * wz - vz * wx) + uz * (vx * wy - vy * wx)


@njit(cache=True)
def _orient_rep(V, T, t, i, p):
    """Orientation of tet t with its local vertex i replaced by vertex p."""
    a = T[t, 0]
    b = T[t, 1]
    c = T[t, 2]
    d = T[t, 3]
    if i == 0:
        a = p
    elif i == 1:
        b = p
    elif i == 2:
        c = p
    else:
        d = p
    return _orient_v(V, a, b, c, d)


@njit(cache=True)
def _set_circum(V, T, s, cc, r2):
    a = T[s, 0]
    b = T[s, 1]
    c = T[s, 2]
    d = T[s, 3]
    ax, ay, az = float(V[a, 0]), float(V[a, 1]), float(V[a, 2])
    ux, uy, uz = V[b, 0] - ax, V[b, 1] - ay, V[b, 2] - az
    vx, vy, vz = V[c, 0] - ax, V[c, 1] - ay, V[c, 2] - az
    wx, wy, wz = V[d, 0] - ax, V[d, 1] - ay, V[d, 2] - az
    den = 2.0 * float(_orient_v(V, a, b, c, d))
    if den == 0.0:
        cc[s, 0] = 1e30
        cc[s, 1] = 1e30
        cc[s, 2] = 1e30
        r2[s] = 1e60
        return
    uu = ux * ux + uy * uy + uz * uz
    vv = vx * vx + vy * vy + vz * vz
    ww = wx * wx + wy * wy + wz * wz
    ox = (uu * (vy * wz - vz * wy) + vv * (wy * uz - wz * uy) + ww * (uy * vz - uz * vy)) / den
    oy = (uu * (vz * wx - vx * wz) + vv * (wz * ux - wx * uz) + ww * (uz * vx - ux * vz)) / den
    oz = (uu * (vx * wy - vy * wx) + vv * (wx * uy - wy * ux) + ww * (ux * vy - uy * vx)) / den
    cc[s, 0] = ax + ox
    cc[s, 1] = ay + oy
    cc[s, 2] = az + oz
    r2[s] = ox * ox + oy * oy + oz * oz


@njit(cache=True)
def _mul_acc(L, w, m, s):
    """L += s * w * m exactly, in base-2^21 limbs (w >= 0, w < 2^42, |m| < 2^63)."""
    if m < 0:
        m = -m
        s = -s
    M = np.int64(0x1FFFFF)
    w0 = w & M
    w1 = w >> 21
    m0 = m & M
    m1 = (m >> 21) & M
    m2 = m >> 42
    L[0] += s * (w0 * m0)
    L[1] += s * (w0 * m1 + w1 * m0)
    L[2] += s * (w0 * m2 + w1 * m1)
    L[3] += s * (w1 * m2)


@njit(cache=True)
def _sq_dist(V, i, e):
    dx = V[i, 0] - V[e, 0]
    dy = V[i, 1] - V[e, 1]
    dz = V[i, 2] - V[e, 2]
    return dx * dx + dy * dy + dz * dz


@njit(cache=True)
def _insphere_exact(V, a, b, c, d, e, prio):
    """Is vertex e inside the circumsphere of the positively oriented tet (a,b,c,d)?

    Exact: the lifted 4x4 determinant D = -w_a O(e,b,c,d) + w_b O(e,a,c,d)
    - w_c O(e,a,b,d) + w_d O(e,a,b,c) (w = squared distance to e, O = exact orientation) is
    summed in 128-bit-equivalent integer limbs; D < 0 means inside.  Ties (e exactly on
    the sphere) are broken by *symbolic perturbation*: every vertex's lifted height gets
    an infinitesimal bump that is larger for lower ``prio``, so the vertex with the lowest
    priority whose cofactor is nonzero decides.  Every process that sees the same points
    with the same priorities therefore builds the very same triangulation."""
    L = np.zeros(8, np.int64)
    _mul_acc(L, _sq_dist(V, a, e), _orient_v(V, e, b, c, d), -1)
    _mul_acc(L, _sq_dist(V, b, e), _orient_v(V, e, a, c, d), 1)
    _mul_acc(L, _sq_dist(V, c, e), _orient_v(V, e, a, b, d), -1)
    _mul_acc(L, _sq_dist(V, d, e), _orient_v(V, e, a, b, c), 1)
    for i in range(7):
        cy = L[i] >> 21
        L[i] -= cy << 21
        L[i + 1] += cy
    if L[7] < 0:
        return True
    nz = False
    for i in range(7):
        if L[i] != 0:
            nz = True
    if L[7] > 0 or nz:
        return False
    # exactly cospherical: symbolic perturbation, lowest priority first
    vs = (a, b, c, d, e)
    used = np.zeros(5, np.bool_)
    for _ in range(5):
        best = -1
        for i in range(5):
            if not used[i] and (best < 0 or prio[vs[i]] < prio[vs[best]]):
                best = i
        used[best] = True
        if best == 0:
            cof = _orient_v(V, b, c, d, e)
        elif best == 1:
            cof = -_orient_v(V, a, c, d, e)
        elif best == 2:
            cof = _orient_v(V, a, b, d, e)
        elif best == 3:
            cof = -_orient_v(V, a, b, c, e)
        else:
            cof = _orient_v(V, a, b, c, d)
        if cof != 0:
            return cof < 0
    return False


@njit(cache=True)
def _grow1(a, n):
    b = np.empty(max(n, 2 * a.shape[0]), a.dtype)
    b[: a.shape[0]] = a
    return b


# ============================================================================ Delaunay
@njit(cache=True)
def dt_insert(V, pts, out, start, T, N, alive, cc, r2, tag, birth, epoch, mark, vmark,
              v2t, free, state, prio):
    """Insert vertices ``pts[start:]`` (rows of V, already holding their grid coordinates)
    one at a time.  ``out[k]`` becomes the vertex id, or -1 if the point was a duplicate
    or numerically impossible.  ``state`` = [nt, nfree, hint, stamp].  Returns the index
    of the first point NOT processed (== len(pts) when done; earlier when the tet arrays
    need to grow -- the caller grows them and calls again)."""
    nt = state[0]
    nfree = state[1]
    hint = state[2]
    stamp = state[3]
    cap = T.shape[0]
    NV = np.int64(V.shape[0] + 1)
    cav = np.empty(64, np.int64)
    stack = np.empty(64, np.int64)
    bt = np.empty(256, np.int64)
    bi = np.empty(256, np.int64)
    bn = np.empty(256, np.int64)
    newid = np.empty(256, np.int64)
    hsize = 1024
    hkey = np.full(hsize, -1, np.int64)
    h1 = np.empty(hsize, np.int64)
    h2 = np.empty(hsize, np.int64)
    hc = np.zeros(hsize, np.int64)
    used = np.empty(hsize, np.int64)
    k = start
    while k < pts.shape[0]:
        if nfree + (cap - nt) < 4096:
            break
        p = pts[k]
        # ---------------- locate (stochastic visibility walk)
        t = hint
        if t < 0 or t >= nt or not alive[t]:
            t = 0
            while not alive[t]:
                t += 1
        steps = 0
        rot = 0
        while True:
            moved = False
            rot = (rot * 1103515245 + 12345 + steps) & 0x7FFFFFFF
            r0 = rot & 3
            for jj in range(4):
                i = (r0 + jj) & 3
                if _orient_rep(V, T, t, i, p) < 0:
                    t = N[t, i]
                    moved = True
                    break
            if not moved:
                break
            steps += 1
        # ---------------- duplicate?
        dup = False
        for i in range(4):
            v = T[t, i]
            if V[v, 0] == V[p, 0] and V[v, 1] == V[p, 1] and V[v, 2] == V[p, 2]:
                dup = True
        if dup:
            out[k] = -1
            k += 1
            continue
        stamp += 1
        IN = 2 * stamp
        OUT = IN + 1
        px = float(V[p, 0])
        py = float(V[p, 1])
        pz = float(V[p, 2])
        # ---------------- cavity: tets whose circumsphere contains p (depth-first)
        nc = 0
        ns = 0
        mark[t] = IN
        cav[0] = t
        nc = 1
        stack[0] = t
        ns = 1
        while ns > 0:
            ns -= 1
            u = stack[ns]
            for i in range(4):
                n = N[u, i]
                if n < 0:
                    continue
                m = mark[n]
                if m == IN or m == OUT:
                    continue
                dx = px - cc[n, 0]
                dy = py - cc[n, 1]
                dz = pz - cc[n, 2]
                d2 = dx * dx + dy * dy + dz * dz
                if abs(d2 - r2[n]) > 1e-9 * (d2 + r2[n]):     # clear-cut: floating point
                    inside = d2 < r2[n]
                else:                                       # close call: exact + tie-break
                    inside = _insphere_exact(V, T[n, 0], T[n, 1], T[n, 2], T[n, 3], p, prio)
                if inside:
                    mark[n] = IN
                    if nc >= cav.shape[0]:
                        cav = _grow1(cav, nc + 1)
                    cav[nc] = n
                    nc += 1
                    if ns >= stack.shape[0]:
                        stack = _grow1(stack, ns + 1)
                    stack[ns] = n
                    ns += 1
                else:
                    mark[n] = OUT
        # ---------------- boundary faces; repair until every one is visible from p
        ok = True
        repaired = False
        nb = 0
        for rep in range(64):
            nb = 0
            nviol = 0
            for c in range(nc):
                u = cav[c]
                for i in range(4):
                    n = N[u, i]
                    if n >= 0 and mark[n] == IN:
                        continue
                    if _orient_rep(V, T, u, i, p) <= 0:
                        if n < 0:
                            ok = False
                        else:
                            mark[n] = IN
                            if nc >= cav.shape[0]:
                                cav = _grow1(cav, nc + 1)
                            cav[nc] = n
                            nc += 1
                            nviol += 1
                    else:
                        if nb >= bt.shape[0]:
                            bt = _grow1(bt, nb + 1)
                            bi = _grow1(bi, nb + 1)
                            bn = _grow1(bn, nb + 1)
                        bt[nb] = u
                        bi[nb] = i
                        bn[nb] = n
                        nb += 1
            if not ok or nviol == 0:
                break
            repaired = True
            if rep == 63:
                ok = False
        if not ok:
            out[k] = -1
            k += 1
            continue
        # ---------------- topology: closed sphere, no vertex swallowed (a cavity that needed
        # no repair is a ball by construction; edge pairing below double-checks anyway)
        if repaired:
            nvc = 0
            for c in range(nc):
                u = cav[c]
                for j in range(4):
                    v = T[u, j]
                    if vmark[v] != OUT:
                        vmark[v] = OUT
                        nvc += 1
            nvb = 0
            for f in range(nb):
                u = bt[f]
                for j in range(4):
                    if j == bi[f]:
                        continue
                    v = T[u, j]
                    if vmark[v] != IN:
                        vmark[v] = IN
                        nvb += 1
            if nvb != nvc or 2 * nvb - nb != 4:
                out[k] = -1
                k += 1
                continue
        # ---------------- pair up the faces of the new tets that contain p
        need = 4
        while need < 6 * nb:
            need *= 2
        if need > hsize:
            hsize = need
            hkey = np.full(hsize, -1, np.int64)
            h1 = np.empty(hsize, np.int64)
            h2 = np.empty(hsize, np.int64)
            hc = np.zeros(hsize, np.int64)
            used = np.empty(hsize, np.int64)
        mask = hsize - 1
        nused = 0
        for f in range(nb):
            u = bt[f]
            ii = bi[f]
            for s in range(4):
                if s == ii:
                    continue
                va = -1
                vb = -1
                for j in range(4):
                    if j != ii and j != s:
                        if va < 0:
                            va = T[u, j]
                        else:
                            vb = T[u, j]
                if va > vb:
                    va, vb = vb, va
                key = va * NV + vb
                h = ((key * 2654435761) >> 7) & mask
                while hkey[h] != -1 and hkey[h] != key:
                    h = (h + 1) & mask
                if hkey[h] == -1:
                    hkey[h] = key
                    h1[h] = f * 4 + s
                    hc[h] = 1
                    used[nused] = h
                    nused += 1
                else:
                    if hc[h] == 1:
                        h2[h] = f * 4 + s
                    hc[h] += 1
        good = True
        for q in range(nused):
            if hc[used[q]] != 2:
                good = False
        if not good:
            for q in range(nused):
                hkey[used[q]] = -1
                hc[used[q]] = 0
            out[k] = -1
            k += 1
            continue
        # ---------------- commit
        if nb > newid.shape[0]:
            newid = np.empty(2 * nb, np.int64)
        for f in range(nb):
            if nfree > 0:
                nfree -= 1
                s = free[nfree]
            else:
                s = nt
                nt += 1
            newid[f] = s
        for f in range(nb):
            u = bt[f]
            ii = bi[f]
            n = bn[f]
            s = newid[f]
            for j in range(4):
                T[s, j] = T[u, j]
                N[s, j] = -1
            T[s, ii] = p
            N[s, ii] = n
            if n >= 0:
                for j in range(4):
                    if N[n, j] == u:
                        N[n, j] = s
                        break
        for q in range(nused):
            h = used[q]
            a = h1[h]
            b = h2[h]
            N[newid[a // 4], a % 4] = newid[b // 4]
            N[newid[b // 4], b % 4] = newid[a // 4]
            hkey[h] = -1
            hc[h] = 0
        for c in range(nc):
            u = cav[c]
            alive[u] = False
            tag[u] = -1
            free[nfree] = u
            nfree += 1
        for f in range(nb):
            s = newid[f]
            alive[s] = True
            tag[s] = -1
            birth[s] = epoch
            _set_circum(V, T, s, cc, r2)
            for j in range(4):
                v2t[T[s, j]] = s
        hint = newid[nb - 1]
        out[k] = p
        k += 1
    state[0] = nt
    state[1] = nfree
    state[2] = hint
    state[3] = stamp
    return k


# ============================================================================ closest point
@njit(cache=True)
def _closest_tri(px, py, pz, ax, ay, az, bx, by, bz, cx, cy, cz):
    abx, aby, abz = bx - ax, by - ay, bz - az
    acx, acy, acz = cx - ax, cy - ay, cz - az
    apx, apy, apz = px - ax, py - ay, pz - az
    d1 = abx * apx + aby * apy + abz * apz
    d2 = acx * apx + acy * apy + acz * apz
    if d1 <= 0.0 and d2 <= 0.0:
        return ax, ay, az
    bpx, bpy, bpz = px - bx, py - by, pz - bz
    d3 = abx * bpx + aby * bpy + abz * bpz
    d4 = acx * bpx + acy * bpy + acz * bpz
    if d3 >= 0.0 and d4 <= d3:
        return bx, by, bz
    vc = d1 * d4 - d3 * d2
    if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        v = d1 / (d1 - d3)
        return ax + v * abx, ay + v * aby, az + v * abz
    cpx, cpy, cpz = px - cx, py - cy, pz - cz
    d5 = abx * cpx + aby * cpy + abz * cpz
    d6 = acx * cpx + acy * cpy + acz * cpz
    if d6 >= 0.0 and d5 <= d6:
        return cx, cy, cz
    vb = d5 * d2 - d1 * d6
    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        w = d2 / (d2 - d6)
        return ax + w * acx, ay + w * acy, az + w * acz
    va = d3 * d6 - d5 * d4
    if va <= 0.0 and (d4 - d3) >= 0.0 and (d5 - d6) >= 0.0:
        w = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        return bx + w * (cx - bx), by + w * (cy - by), bz + w * (cz - bz)
    den = va + vb + vc
    if den == 0.0:
        return ax, ay, az
    v = vb / den
    w = vc / den
    return ax + abx * v + acx * w, ay + aby * v + acy * w, az + abz * v + acz * w


@njit(cache=True)
def _closest_seg(px, py, pz, ax, ay, az, bx, by, bz):
    dx, dy, dz = bx - ax, by - ay, bz - az
    L2 = dx * dx + dy * dy + dz * dz
    t = 0.0
    if L2 > 0.0:
        t = ((px - ax) * dx + (py - ay) * dy + (pz - az) * dz) / L2
        t = min(1.0, max(0.0, t))
    return ax + t * dx, ay + t * dy, az + t * dz


@njit(cache=True)
def _bsearch(keys, key, right):
    lo = 0
    hi = keys.shape[0]
    while lo < hi:
        mid = (lo + hi) >> 1
        if keys[mid] < key or (right and keys[mid] == key):
            lo = mid + 1
        else:
            hi = mid
    return lo


@njit(cache=True)
def _closest_one(px, py, pz, lim, keys, tris, A, B, C, cen, rad, nrm, ox, oy, oz, cell, ring,
                 segments):
    """Closest point among indexed triangles within distance < lim.  Returns
    (dist, qx, qy, qz, sub-triangle index or -1)."""
    best = lim
    bt = -1
    qx = 0.0
    qy = 0.0
    qz = 0.0
    cx0 = int(math.floor((px - ox) / cell))
    cy0 = int(math.floor((py - oy) / cell))
    cz0 = int(math.floor((pz - oz) / cell))
    for dx in range(-ring, ring + 1):
        for dy in range(-ring, ring + 1):
            for dz in range(-ring, ring + 1):
                key = ((cx0 + dx + _OFF) << 42) | ((cy0 + dy + _OFF) << 21) | (cz0 + dz + _OFF)
                lo = _bsearch(keys, key, False)
                hi = _bsearch(keys, key, True)
                for j in range(lo, hi):
                    t = tris[j]
                    ex = px - cen[t, 0]
                    ey = py - cen[t, 1]
                    ez = pz - cen[t, 2]
                    lb = math.sqrt(ex * ex + ey * ey + ez * ez) - rad[t]
                    if not segments:
                        pd = abs((px - A[t, 0]) * nrm[t, 0] + (py - A[t, 1]) * nrm[t, 1]
                                 + (pz - A[t, 2]) * nrm[t, 2])
                        if pd > lb:
                            lb = pd
                    if lb >= best:
                        continue
                    if segments:
                        x, y, z = _closest_seg(px, py, pz, A[t, 0], A[t, 1], A[t, 2],
                                               B[t, 0], B[t, 1], B[t, 2])
                    else:
                        x, y, z = _closest_tri(px, py, pz, A[t, 0], A[t, 1], A[t, 2],
                                               B[t, 0], B[t, 1], B[t, 2], C[t, 0], C[t, 1], C[t, 2])
                    d = math.sqrt((x - px) ** 2 + (y - py) ** 2 + (z - pz) ** 2)
                    if d < best:
                        best = d
                        bt = t
                        qx, qy, qz = x, y, z
    return best, qx, qy, qz, bt


@njit(cache=True)
def _closest_one_g(px, py, pz, lim, grp, tgrp, keys, tris, A, B, C, cen, rad, nrm, ox, oy, oz,
                   cell, ring):
    """``_closest_one`` restricted to triangles whose group (body) equals ``grp``."""
    best = lim
    bt = -1
    qx = 0.0
    qy = 0.0
    qz = 0.0
    cx0 = int(math.floor((px - ox) / cell))
    cy0 = int(math.floor((py - oy) / cell))
    cz0 = int(math.floor((pz - oz) / cell))
    for dx in range(-ring, ring + 1):
        for dy in range(-ring, ring + 1):
            for dz in range(-ring, ring + 1):
                key = ((cx0 + dx + _OFF) << 42) | ((cy0 + dy + _OFF) << 21) | (cz0 + dz + _OFF)
                lo = _bsearch(keys, key, False)
                hi = _bsearch(keys, key, True)
                # entries of one cell are sorted by group: narrow to this group's run
                a = lo
                b = hi
                while a < b:
                    mid = (a + b) >> 1
                    if tgrp[tris[mid]] < grp:
                        a = mid + 1
                    else:
                        b = mid
                lo = a
                b = hi
                while a < b:
                    mid = (a + b) >> 1
                    if tgrp[tris[mid]] <= grp:
                        a = mid + 1
                    else:
                        b = mid
                hi = a
                for j in range(lo, hi):
                    t = tris[j]
                    ex = px - cen[t, 0]
                    ey = py - cen[t, 1]
                    ez = pz - cen[t, 2]
                    lb = math.sqrt(ex * ex + ey * ey + ez * ez) - rad[t]
                    pd = abs((px - A[t, 0]) * nrm[t, 0] + (py - A[t, 1]) * nrm[t, 1]
                             + (pz - A[t, 2]) * nrm[t, 2])
                    if pd > lb:
                        lb = pd
                    if lb >= best:
                        continue
                    x, y, z = _closest_tri(px, py, pz, A[t, 0], A[t, 1], A[t, 2],
                                           B[t, 0], B[t, 1], B[t, 2], C[t, 0], C[t, 1], C[t, 2])
                    d = math.sqrt((x - px) ** 2 + (y - py) ** 2 + (z - pz) ** 2)
                    if d < best:
                        best = d
                        bt = t
                        qx, qy, qz = x, y, z
    return best, qx, qy, qz, bt


@njit(cache=True, parallel=True)
def closest_batch_grouped(Q, qgrp, lim, tgrp, keys, tris, A, B, C, cen, rad, nrm, origin, cell,
                          ring, out_d, out_p, out_t):
    """Closest point per query among the triangles of the query's own group (body)."""
    for q in prange(Q.shape[0]):
        d, x, y, z, t = _closest_one_g(Q[q, 0], Q[q, 1], Q[q, 2], lim[q], qgrp[q], tgrp, keys,
                                       tris, A, B, C, cen, rad, nrm, origin[0], origin[1],
                                       origin[2], cell, ring)
        if t >= 0:
            out_d[q] = d
            out_p[q, 0] = x
            out_p[q, 1] = y
            out_p[q, 2] = z
            out_t[q] = t
        else:
            out_d[q] = np.inf
            out_t[q] = -1


@njit(cache=True, parallel=True)
def closest_batch(Q, lim, keys, tris, A, B, C, cen, rad, nrm, origin, cell, ring, segments,
                  out_d, out_p, out_t):
    """For each query point, the closest point on the triangles within its limit (distance,
    point, triangle), in parallel."""
    for q in prange(Q.shape[0]):
        d, x, y, z, t = _closest_one(Q[q, 0], Q[q, 1], Q[q, 2], lim[q], keys, tris, A, B, C,
                                     cen, rad, nrm, origin[0], origin[1], origin[2], cell,
                                     ring, segments)
        if t >= 0:
            out_d[q] = d
            out_p[q, 0] = x
            out_p[q, 1] = y
            out_p[q, 2] = z
            out_t[q] = t
        else:
            out_d[q] = np.inf
            out_t[q] = -1


# ============================================================================ Poisson thinning
@njit(cache=True)
def poisson_thin(P, R, order, keep, r0):
    """Accept points in ``order`` unless an already accepted point lies closer than
    min(R_i, R_j).  ``keep`` points are always accepted (processed first by the caller).
    Accepted points are stored in one hash table per radius octave (cell = 2 * r0 * 2^L),
    so strongly graded radii stay fast."""
    n = P.shape[0]
    acc = np.zeros(n, np.bool_)
    if n == 0:
        return acc
    ox = P[:, 0].min()
    oy = P[:, 1].min()
    oz = P[:, 2].min()
    lev = np.empty(n, np.int64)
    maxl = 0
    for i in range(n):
        L = 0
        if R[i] > r0:
            L = int(math.floor(math.log2(R[i] / r0)))
        lev[i] = L
        if L > maxl:
            maxl = L
    count = np.zeros(maxl + 1, np.int64)
    size = 16
    while size < 2 * n:
        size *= 2
    mask = size - 1
    kl = np.full(size, -1, np.int64)
    kx = np.empty(size, np.int64)
    ky = np.empty(size, np.int64)
    kz = np.empty(size, np.int64)
    head = np.full(size, -1, np.int64)
    nxt = np.full(n, -1, np.int64)
    for oi in range(order.shape[0]):
        i = order[oi]
        if not keep[i]:
            conflict = False
            for L in range(maxl + 1):
                if count[L] == 0:
                    continue
                cs = r0 * 2.0 ** (L + 1)
                cx0 = int(math.floor((P[i, 0] - ox) / cs))
                cy0 = int(math.floor((P[i, 1] - oy) / cs))
                cz0 = int(math.floor((P[i, 2] - oz) / cs))
                for dx in range(-1, 2):
                    for dy in range(-1, 2):
                        for dz in range(-1, 2):
                            x = cx0 + dx
                            y = cy0 + dy
                            z = cz0 + dz
                            h = ((((L * 73856093) ^ (x * 19349663) ^ (y * 83492791) ^ (z * 2654435761))
                                  >> 3) & mask)
                            while kl[h] != -1 and not (kl[h] == L and kx[h] == x and ky[h] == y and kz[h] == z):
                                h = (h + 1) & mask
                            if kl[h] == -1:
                                continue
                            j = head[h]
                            while j >= 0:
                                ddx = P[i, 0] - P[j, 0]
                                ddy = P[i, 1] - P[j, 1]
                                ddz = P[i, 2] - P[j, 2]
                                rr = min(R[i], R[j])
                                if ddx * ddx + ddy * ddy + ddz * ddz < rr * rr:
                                    conflict = True
                                    break
                                j = nxt[j]
                            if conflict:
                                break
                        if conflict:
                            break
                    if conflict:
                        break
                if conflict:
                    break
            if conflict:
                continue
        acc[i] = True
        L = lev[i]
        cs = r0 * 2.0 ** (L + 1)
        x = int(math.floor((P[i, 0] - ox) / cs))
        y = int(math.floor((P[i, 1] - oy) / cs))
        z = int(math.floor((P[i, 2] - oz) / cs))
        h = ((((L * 73856093) ^ (x * 19349663) ^ (y * 83492791) ^ (z * 2654435761)) >> 3) & mask)
        while kl[h] != -1 and not (kl[h] == L and kx[h] == x and ky[h] == y and kz[h] == z):
            h = (h + 1) & mask
        if kl[h] == -1:
            kl[h] = L
            kx[h] = x
            ky[h] = y
            kz[h] = z
        nxt[i] = head[h]
        head[h] = i
        count[L] += 1
    return acc


# ============================================================================ sliver removal
@njit(cache=True)
def _unit_normal(ax, ay, az, bx, by, bz, cx, cy, cz):
    ex, ey, ez = bx - ax, by - ay, bz - az
    gx, gy, gz = cx - ax, cy - ay, cz - az
    nx = ey * gz - ez * gy
    ny = ez * gx - ex * gz
    nz = ex * gy - ey * gx
    ln = math.sqrt(nx * nx + ny * ny + nz * nz)
    if ln < 1e-300:
        ln = 1e-300
    return nx / ln, ny / ln, nz / ln


@njit(cache=True)
def _dih(ax, ay, az, bx, by, bz):
    c = ax * bx + ay * by + az * bz
    c = min(1.0, max(-1.0, c))
    return 180.0 - math.degrees(math.acos(c))


@njit(cache=True)
def _tet_quality(P, a, b, c, d):
    """(6 * signed volume, min dihedral angle in degrees) of tet a,b,c,d."""
    x0, y0, z0 = P[a, 0], P[a, 1], P[a, 2]
    x1, y1, z1 = P[b, 0], P[b, 1], P[b, 2]
    x2, y2, z2 = P[c, 0], P[c, 1], P[c, 2]
    x3, y3, z3 = P[d, 0], P[d, 1], P[d, 2]
    ux, uy, uz = x1 - x0, y1 - y0, z1 - z0
    vx, vy, vz = x2 - x0, y2 - y0, z2 - z0
    wx, wy, wz = x3 - x0, y3 - y0, z3 - z0
    vol = ux * (vy * wz - vz * wy) - uy * (vx * wz - vz * wx) + uz * (vx * wy - vy * wx)
    # faces opposite vertices 0..3, oriented outward for a positive tet
    n0x, n0y, n0z = _unit_normal(x1, y1, z1, x2, y2, z2, x3, y3, z3)
    n1x, n1y, n1z = _unit_normal(x0, y0, z0, x3, y3, z3, x2, y2, z2)
    n2x, n2y, n2z = _unit_normal(x0, y0, z0, x1, y1, z1, x3, y3, z3)
    n3x, n3y, n3z = _unit_normal(x0, y0, z0, x2, y2, z2, x1, y1, z1)
    md = _dih(n0x, n0y, n0z, n1x, n1y, n1z)
    md = min(md, _dih(n0x, n0y, n0z, n2x, n2y, n2z))
    md = min(md, _dih(n0x, n0y, n0z, n3x, n3y, n3z))
    md = min(md, _dih(n1x, n1y, n1z, n2x, n2y, n2z))
    md = min(md, _dih(n1x, n1y, n1z, n3x, n3y, n3z))
    md = min(md, _dih(n2x, n2y, n2z, n3x, n3y, n3z))
    return vol, md


@njit(cache=True, parallel=True)
def min_dihedral_x(X, out):
    """Min dihedral angle (degrees) of tets given their corner coordinates X (m,4,3)."""
    for t in prange(X.shape[0]):
        out[t] = _tet_quality(X[t], 0, 1, 2, 3)[1]


# ============================================================================ misc helpers
@njit(cache=True)
def vertex_tets_csr(T, nv):
    """Counting sort of tets by vertex: (tets, local slots, start) like optimize._vertex_tets."""
    cnt = np.zeros(nv + 1, np.int64)
    m = T.shape[0]
    for t in range(m):
        for j in range(4):
            cnt[T[t, j] + 1] += 1
    for v in range(nv):
        cnt[v + 1] += cnt[v]
    start = cnt.copy()
    pos = cnt[:-1].copy()
    tets = np.empty(4 * m, np.int64)
    slots = np.empty(4 * m, np.int64)
    for t in range(m):
        for j in range(4):
            v = T[t, j]
            tets[pos[v]] = t
            slots[pos[v]] = j
            pos[v] += 1
    return tets, slots, start


@njit(cache=True)
def neighbors_of(T, S, vt_t, start):
    """Face neighbours (m,4) of the tets S (-1 = none), found through vertex->tet lists."""
    out = np.full((S.shape[0], 4), -1, np.int64)
    for k in range(S.shape[0]):
        t = S[k]
        for i in range(4):
            a = T[t, (i + 1) % 4]
            b = T[t, (i + 2) % 4]
            c = T[t, (i + 3) % 4]
            for q in range(start[a], start[a + 1]):
                u = vt_t[q]
                if u == t:
                    continue
                hb = False
                hc = False
                for j in range(4):
                    if T[u, j] == b:
                        hb = True
                    elif T[u, j] == c:
                        hc = True
                if hb and hc:
                    out[k, i] = u
                    break
    return out


@njit(cache=True, parallel=True)
def trilinear(h, lo, sp, X, out):
    """A grid's values at points, trilinearly interpolated, in parallel."""
    nx, ny, nz = h.shape
    for q in prange(X.shape[0]):
        fx = (X[q, 0] - lo[0]) / sp
        fy = (X[q, 1] - lo[1]) / sp
        fz = (X[q, 2] - lo[2]) / sp
        ix = min(max(int(math.floor(fx)), 0), nx - 2)
        iy = min(max(int(math.floor(fy)), 0), ny - 2)
        iz = min(max(int(math.floor(fz)), 0), nz - 2)
        tx = min(max(fx - ix, 0.0), 1.0)
        ty = min(max(fy - iy, 0.0), 1.0)
        tz = min(max(fz - iz, 0.0), 1.0)
        v = 0.0
        for dx in range(2):
            wx = tx if dx else 1.0 - tx
            for dy in range(2):
                wy = ty if dy else 1.0 - ty
                for dz in range(2):
                    wz = tz if dz else 1.0 - tz
                    v += wx * wy * wz * h[ix + dx, iy + dy, iz + dz]
        out[q] = v


@njit(cache=True, parallel=True)
def _perturb_trials(P, T, vsel, vt_start, vt_tets, free, slide, n0, cur, scale, rnd, step,
                    keys, tris, A, B, C, cen, rad, nrm, fid, fnormals, origin, cell, cos_ok,
                    best_q, best_p):
    """Evaluate random moves for an independent set of vertices (no two share a tet), in
    parallel.  Writes the best worst-angle and position found for each vertex."""
    for k in prange(vsel.shape[0]):
        v = vsel[k]
        s0 = vt_start[v]
        s1 = vt_start[v + 1]
        x0, y0, z0 = P[v, 0], P[v, 1], P[v, 2]
        best = cur[k]
        bx, by, bz = x0, y0, z0
        Q = np.empty((4, 4, 3))
        for tr in range(rnd.shape[1]):
            gx = rnd[k, tr, 0]
            gy = rnd[k, tr, 1]
            gz = rnd[k, tr, 2]
            gl = math.sqrt(gx * gx + gy * gy + gz * gz) + 1e-300
            r = step * scale[k] * rnd[k, tr, 3] ** (1.0 / 3.0)
            qx, qy, qz = x0 + gx / gl * r, y0 + gy / gl * r, z0 + gz / gl * r
            if slide[v] and not free[v]:
                d, sx, sy, sz, st = _closest_one(qx, qy, qz, 2.0 * cell, keys, tris, A, B, C,
                                                 cen, rad, nrm, origin[0], origin[1], origin[2],
                                                 cell, 1, False)
                if st < 0:
                    continue
                f = fid[st]
                if (fnormals[f, 0] * n0[v, 0] + fnormals[f, 1] * n0[v, 1]
                        + fnormals[f, 2] * n0[v, 2]) <= cos_ok:
                    continue
                qx, qy, qz = sx, sy, sz
            worst = 180.0
            for q in range(s0, s1):
                t = vt_tets[q]
                for j in range(4):
                    u = T[t, j]
                    if u == v:
                        Q[0, j, 0], Q[0, j, 1], Q[0, j, 2] = qx, qy, qz
                    else:
                        Q[0, j, 0], Q[0, j, 1], Q[0, j, 2] = P[u, 0], P[u, 1], P[u, 2]
                vol, m = _tet_quality(Q[0], 0, 1, 2, 3)
                if vol <= 0.0:
                    worst = -1.0
                    break
                if m < worst:
                    worst = m
                    if worst <= best + 1e-6:     # cannot beat the best move found so far
                        break
            if worst > best + 1e-6:
                best = worst
                bx, by, bz = qx, qy, qz
        best_q[k] = best
        best_p[k, 0] = bx
        best_p[k, 1] = by
        best_p[k, 2] = bz


@njit(cache=True)
def _independent(T, cand, vt_start, vt_tets, used):
    """Greedy independent set of candidate vertices (no two share a tet)."""
    out = np.empty(cand.shape[0], np.int64)
    n = 0
    for c in range(cand.shape[0]):
        v = cand[c]
        ok = True
        for q in range(vt_start[v], vt_start[v + 1]):
            if used[vt_tets[q]]:
                ok = False
                break
        if not ok:
            continue
        for q in range(vt_start[v], vt_start[v + 1]):
            used[vt_tets[q]] = True
        out[n] = v
        n += 1
    for c in range(n):
        v = out[c]
        for q in range(vt_start[v], vt_start[v + 1]):
            used[vt_tets[q]] = False
    return out[:n]


@njit(cache=True)
def _vertex_stats(P, T, vsel, vt_start, vt_tets, md):
    cur = np.empty(vsel.shape[0])
    scale = np.empty(vsel.shape[0])
    for k in range(vsel.shape[0]):
        v = vsel[k]
        c = 180.0
        s = 1e300
        for q in range(vt_start[v], vt_start[v + 1]):
            t = vt_tets[q]
            if md[t] < c:
                c = md[t]
            for a in range(4):
                for b in range(a + 1, 4):
                    ia = T[t, a]
                    ib = T[t, b]
                    e = math.sqrt((P[ia, 0] - P[ib, 0]) ** 2 + (P[ia, 1] - P[ib, 1]) ** 2
                                  + (P[ia, 2] - P[ib, 2]) ** 2)
                    if e < s:
                        s = e
        cur[k] = c
        scale[k] = s
    return cur, scale


@njit(cache=True)
def _apply_moves(P, T, vsel, vt_start, vt_tets, md, cur, best_q, best_p, gain):
    moves = 0
    for k in range(vsel.shape[0]):
        if best_q[k] > cur[k] + gain:
            v = vsel[k]
            P[v, 0], P[v, 1], P[v, 2] = best_p[k, 0], best_p[k, 1], best_p[k, 2]
            for q in range(vt_start[v], vt_start[v + 1]):
                t = vt_tets[q]
                md[t] = _tet_quality(P, T[t, 0], T[t, 1], T[t, 2], T[t, 3])[1]
            moves += 1
    return moves


def sliver_perturb_parallel(P, T, vt_start, vt_tets, free, slide, n0, md, target, iters, trials,
                            step, seed, keys, tris, A, B, C, cen, rad, nrm, fid, fnormals,
                            origin, cell, cos_ok):
    """Parallel version of ``sliver_perturb``: each sweep picks an independent set of the
    vertices of bad tets and evaluates their random moves concurrently."""
    rng = np.random.default_rng(seed)
    used = np.zeros(T.shape[0], np.bool_)
    movable = (free | slide).copy()
    fails = np.zeros(P.shape[0], np.int64)
    moves = 0
    stall = 0
    for it in range(8 * iters):
        bad = np.flatnonzero(md < target)
        if bad.size == 0:
            break
        cand = np.unique(T[bad].ravel())
        cand = cand[movable[cand]]
        if cand.size == 0:
            break
        cand = cand[rng.permutation(cand.size)]
        vsel = _independent(T, cand, vt_start, vt_tets, used)
        cur, scale = _vertex_stats(P, T, vsel, vt_start, vt_tets, md)
        best_q = np.empty(vsel.size)
        best_p = np.empty((vsel.size, 3))
        rnd = rng.standard_normal((vsel.size, trials, 4))
        rnd[:, :, 3] = rng.random((vsel.size, trials))
        _perturb_trials(P, T, vsel, vt_start, vt_tets, free, slide, n0, cur, scale, rnd, step,
                        keys, tris, A, B, C, cen, rad, nrm, fid, fnormals, origin, cell, cos_ok,
                        best_q, best_p)
        gain = 0.25                      # degrees: tiny improvements are not worth a sweep
        m = _apply_moves(P, T, vsel, vt_start, vt_tets, md, cur, best_q, best_p, gain)
        moves += m
        # vertices that found nothing twice are left alone (stuck between fixed points)
        nomove = vsel[best_q <= cur + gain]
        fails[nomove] += 1
        movable[nomove[fails[nomove] >= 2]] = False
        # stop once sweeps no longer help (a vertex gets ~iters attempts on average)
        stall = stall + 1 if m < 0.02 * vsel.size else 0
        if stall >= 3:
            break
    return moves


# ============================================================================ MPI seams
@njit(cache=True)
def cross_owner_drop(P, R, owner, kind, drop):
    """Points from different MPI ranks closer than min(R_i, R_j): drop the one of lower
    priority (kind: corner < feature < surface < volume), ties going to the lower rank.
    The rule looks only at pairs, so every rank holding both points decides the same."""
    n = P.shape[0]
    if n == 0:
        return
    cs = R.max()
    lo = np.empty(3)
    for a in range(3):
        lo[a] = P[:, a].min()
    ny = np.int64((P[:, 1].max() - lo[1]) / cs) + 3
    nz = np.int64((P[:, 2].max() - lo[2]) / cs) + 3
    key = np.empty(n, np.int64)
    ci = np.empty((n, 3), np.int64)
    for i in range(n):
        for a in range(3):
            ci[i, a] = np.int64((P[i, a] - lo[a]) / cs) + 1
        key[i] = (ci[i, 0] * ny + ci[i, 1]) * nz + ci[i, 2]
    order = np.argsort(key)
    sk = key[order]
    for i in range(n):
        for dx in range(-1, 2):
            for dy in range(-1, 2):
                for dz in range(-1, 2):
                    kk = ((ci[i, 0] + dx) * ny + ci[i, 1] + dy) * nz + ci[i, 2] + dz
                    s = np.searchsorted(sk, kk)
                    while s < n and sk[s] == kk:
                        j = order[s]
                        s += 1
                        if j <= i or owner[j] == owner[i]:
                            continue
                        r = min(R[i], R[j])
                        d2 = 0.0
                        for a in range(3):
                            d2 += (P[i, a] - P[j, a]) ** 2
                        if d2 >= r * r:
                            continue
                        if kind[i] > kind[j] or (kind[i] == kind[j] and owner[i] > owner[j]):
                            drop[i] = True
                        else:
                            drop[j] = True


# ============================================================================ mesh_parts
@njit(cache=True)
def ball_grid(C, R, lo, cs, n):
    """Cell lists (CSR) of balls (centers C, radii R) on a grid (lo, cell size cs, n cells
    per axis); each ball is listed in every cell its bounding box touches."""
    nb = C.shape[0]
    ncell = n[0] * n[1] * n[2]
    cnt = np.zeros(ncell + 1, np.int64)
    items = np.empty(0, np.int64)
    fill = np.zeros(ncell, np.int64)
    for p in range(2):
        for b in range(nb):
            i0 = max(np.int64((C[b, 0] - R[b] - lo[0]) / cs), 0)
            i1 = min(np.int64((C[b, 0] + R[b] - lo[0]) / cs), n[0] - 1)
            j0 = max(np.int64((C[b, 1] - R[b] - lo[1]) / cs), 0)
            j1 = min(np.int64((C[b, 1] + R[b] - lo[1]) / cs), n[1] - 1)
            k0 = max(np.int64((C[b, 2] - R[b] - lo[2]) / cs), 0)
            k1 = min(np.int64((C[b, 2] + R[b] - lo[2]) / cs), n[2] - 1)
            for i in range(i0, i1 + 1):
                for j in range(j0, j1 + 1):
                    for k in range(k0, k1 + 1):
                        c = (i * n[1] + j) * n[2] + k
                        if p == 0:
                            cnt[c + 1] += 1
                        else:
                            items[fill[c]] = b
                            fill[c] += 1
        if p == 0:
            for c in range(ncell):
                cnt[c + 1] += cnt[c]
            items = np.empty(cnt[ncell], np.int64)
            fill = cnt[:ncell].copy()
    return cnt, items


@njit(cache=True, parallel=True)
def in_balls(Q, C, R2, lo, cs, n, start, items, out):
    """out[q] = True if point q lies inside any ball (squared radii R2)."""
    for q in prange(Q.shape[0]):
        i = np.int64((Q[q, 0] - lo[0]) / cs)
        j = np.int64((Q[q, 1] - lo[1]) / cs)
        k = np.int64((Q[q, 2] - lo[2]) / cs)
        hit = False
        if 0 <= i < n[0] and 0 <= j < n[1] and 0 <= k < n[2]:
            c = (i * n[1] + j) * n[2] + k
            for s in range(start[c], start[c + 1]):
                b = items[s]
                d = 0.0
                for a in range(3):
                    d += (Q[q, a] - C[b, a]) ** 2
                if d < R2[b]:
                    hit = True
                    break
        out[q] = hit


@njit(cache=True)
def flood_fill(T, N, alive, blocked, seeds, inside):
    """Mark the tets reachable from ``seeds`` without crossing a blocked face.  Returns
    False if the fill leaked into the super tetrahedron (a boundary face is missing)."""
    stack = np.empty(max(seeds.shape[0], 16), np.int64)
    ns = 0
    for s in seeds:
        if not inside[s]:
            inside[s] = True
            if ns >= stack.shape[0]:
                stack = _grow1(stack, ns + 1)
            stack[ns] = s
            ns += 1
    ok = True
    while ns > 0:
        ns -= 1
        t = stack[ns]
        if T[t, 0] < 4 or T[t, 1] < 4 or T[t, 2] < 4 or T[t, 3] < 4:
            ok = False
            continue
        for i in range(4):
            if blocked[t, i]:
                continue
            n = N[t, i]
            if n < 0 or inside[n] or not alive[n]:
                continue
            inside[n] = True
            if ns >= stack.shape[0]:
                stack = _grow1(stack, ns + 1)
            stack[ns] = n
            ns += 1
    return ok


@njit(cache=True, parallel=True)
def balls_empty(P, lo, cs, n, start, items, C, R2, F, out):
    """out[b] = True if no point of P (hashed on the grid lo/cs/n with CSR start/items)
    lies inside ball b (center C[b], squared radius R2[b]), ignoring the face's own three
    vertices F[b]."""
    for b in prange(C.shape[0]):
        r = math.sqrt(R2[b])
        i0 = max(np.int64((C[b, 0] - r - lo[0]) / cs), 0)
        i1 = min(np.int64((C[b, 0] + r - lo[0]) / cs), n[0] - 1)
        j0 = max(np.int64((C[b, 1] - r - lo[1]) / cs), 0)
        j1 = min(np.int64((C[b, 1] + r - lo[1]) / cs), n[1] - 1)
        k0 = max(np.int64((C[b, 2] - r - lo[2]) / cs), 0)
        k1 = min(np.int64((C[b, 2] + r - lo[2]) / cs), n[2] - 1)
        ok = True
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                for k in range(k0, k1 + 1):
                    c = (i * n[1] + j) * n[2] + k
                    for s in range(start[c], start[c + 1]):
                        p = items[s]
                        if p == F[b, 0] or p == F[b, 1] or p == F[b, 2]:
                            continue
                        d = 0.0
                        for a in range(3):
                            d += (P[p, a] - C[b, a]) ** 2
                        if d < R2[b]:
                            ok = False
                            break
                    if not ok:
                        break
                if not ok:
                    break
            if not ok:
                break
        out[b] = ok
