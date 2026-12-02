"""First-collision source for point sources on a grid (tet meshes: ``tetfcs``, which the
three entry points here hand a TetMesh to).

A point source sends its particles along a handful of the quadrature's directions unless
the uncollided flux is treated separately ("ray effects"). Here the uncollided flux is
computed analytically, phi_u(r) = S exp(-tau) / (4 pi d^2), by tracing the straight line
from the point to each cell, and what the S_N solve gets is its first-collision source
sigma_s phi_u, with the angular moments of a beam along that line. The flux is the sum of
the two (Alcouffe et al.; what ADVANTG does for every point source and point detector).
"""
from __future__ import annotations

import math

import numpy as np
from numba import njit, prange

from .quadrature import harmonics


@njit(parallel=True, cache=True)
def _trace(x, y, z, mat, r0, pts, out):
    """out[p, m] = path length in material m on the straight line from r0 to pts[p]
    (the part of it inside the grid)."""
    nx, ny, nz = x.size - 1, y.size - 1, z.size - 1
    for ip in prange(pts.shape[0]):
        d = pts[ip] - r0
        dist = math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2)
        if dist == 0.0:
            continue
        u = d / dist
        # enter the grid if the point is outside it
        s = 0.0
        for a in range(3):
            lo = x[0] if a == 0 else (y[0] if a == 1 else z[0])
            hi = x[-1] if a == 0 else (y[-1] if a == 1 else z[-1])
            if u[a] > 0.0 and r0[a] < lo:
                s = max(s, (lo - r0[a]) / u[a])
            elif u[a] < 0.0 and r0[a] > hi:
                s = max(s, (hi - r0[a]) / u[a])
        if s >= dist:
            continue
        p = r0 + (s + 1e-12 * dist) * u
        i = min(max(np.searchsorted(x, p[0], side="right") - 1, 0), nx - 1)
        j = min(max(np.searchsorted(y, p[1], side="right") - 1, 0), ny - 1)
        k = min(max(np.searchsorted(z, p[2], side="right") - 1, 0), nz - 1)
        if p[0] < x[0] or p[0] > x[-1] or p[1] < y[0] or p[1] > y[-1] or p[2] < z[0] \
                or p[2] > z[-1]:
            continue
        while s < dist:
            tx = (x[i + 1] - r0[0]) / u[0] if u[0] > 0.0 else \
                ((x[i] - r0[0]) / u[0] if u[0] < 0.0 else 1e300)
            ty = (y[j + 1] - r0[1]) / u[1] if u[1] > 0.0 else \
                ((y[j] - r0[1]) / u[1] if u[1] < 0.0 else 1e300)
            tz = (z[k + 1] - r0[2]) / u[2] if u[2] > 0.0 else \
                ((z[k] - r0[2]) / u[2] if u[2] < 0.0 else 1e300)
            t = min(tx, min(ty, tz))
            e = min(t, dist)
            if e > s:
                out[ip, mat[(k * ny + j) * nx + i]] += e - s
                s = e
            if t >= dist:
                break
            if tx <= t:
                i += 1 if u[0] > 0.0 else -1
            if ty <= t:
                j += 1 if u[1] > 0.0 else -1
            if tz <= t:
                k += 1 if u[2] > 0.0 else -1
            if i < 0 or i >= nx or j < 0 or j >= ny or k < 0 or k >= nz:
                break


@njit(parallel=True, cache=True)
def _rays(x, y, z, mat, sig, r0, dirs, w, near, rmax, out):
    """out[g, cell] += sum over directions of w * int exp(-tau_g(s)) ds over the part of
    the ray inside each cell marked ``near`` (up to rmax): the cell-integrated uncollided
    flux times 4 pi, exact up to the angular resolution."""
    nx, ny, nz = x.size - 1, y.size - 1, z.size - 1
    G = sig.shape[1]
    nd = dirs.shape[0]
    nch = 64
    part = np.zeros((nch, G, out.shape[1]))
    for c in prange(nch):
        tau = np.zeros(G)
        for n in range(c, nd, nch):
            u = dirs[n]
            p = r0.copy()
            i = min(max(np.searchsorted(x, p[0], side="right") - 1, 0), nx - 1)
            j = min(max(np.searchsorted(y, p[1], side="right") - 1, 0), ny - 1)
            k = min(max(np.searchsorted(z, p[2], side="right") - 1, 0), nz - 1)
            # a source on a cell face or edge: start in the cell the ray goes into
            if u[0] < 0.0 and p[0] == x[i] and i > 0:
                i -= 1
            if u[1] < 0.0 and p[1] == y[j] and j > 0:
                j -= 1
            if u[2] < 0.0 and p[2] == z[k] and k > 0:
                k -= 1
            tau[:] = 0.0
            s = 0.0
            while s < rmax:
                tx = ((x[i + 1] if u[0] > 0 else x[i]) - r0[0]) / u[0] if u[0] != 0 else 1e300
                ty = ((y[j + 1] if u[1] > 0 else y[j]) - r0[1]) / u[1] if u[1] != 0 else 1e300
                tz = ((z[k + 1] if u[2] > 0 else z[k]) - r0[2]) / u[2] if u[2] != 0 else 1e300
                t = min(tx, min(ty, tz))
                L = t - s
                cell = (k * ny + j) * nx + i
                m = mat[cell]
                for g in range(G):
                    sg = sig[m, g]
                    if near[cell]:
                        a = math.exp(-tau[g])
                        part[c, g, cell] += w[n] * a * ((1.0 - math.exp(-sg * L)) / sg
                                                        if sg * L > 1e-12 else L)
                    tau[g] += sg * L
                s = t
                if tx <= t:
                    i += 1 if u[0] > 0 else -1
                if ty <= t:
                    j += 1 if u[1] > 0 else -1
                if tz <= t:
                    k += 1 if u[2] > 0 else -1
                if i < 0 or i >= nx or j < 0 or j >= ny or k < 0 or k >= nz:
                    break
    for c in range(nch):
        out += part[c]


def _sphere(n_polar: int):
    """A product set on the sphere: Gauss in mu, 2 n equally spaced azimuths; weights sum
    to 4 pi."""
    mu, wm = np.polynomial.legendre.leggauss(n_polar)
    na = 2 * n_polar
    ph = (np.arange(na) + 0.5) * 2 * math.pi / na
    M, P = np.meshgrid(mu, ph, indexing="ij")
    s = np.sqrt(1 - M ** 2)
    d = np.stack([s * np.cos(P), s * np.sin(P), M], -1).reshape(-1, 3)
    return np.ascontiguousarray(d), np.repeat(wm, na) * 2 * math.pi / na


def uncollided(grid, xs, point, strength, near: float = 3.0, sub: int = 3,
               n_polar: int = 160):
    """(G, cells) cell-average uncollided flux of an isotropic point source of
    ``strength[g]`` particles per second at ``point``.

    Cells within ``near`` cell diagonals of the point (and the cell holding it) are
    integrated by tracing rays from the point (``n_polar`` x 2 ``n_polar`` directions),
    which is exact up to the angular resolution however close the cell is, even with
    the source on a cell face; farther cells, which subtend small angles, take the
    exact point value averaged over sub^3 points (sub = 1 beyond twice ``near``)."""
    if grid.kind == "tets":
        from . import tetfcs
        return tetfcs.uncollided(grid, xs, point, strength, near, n_polar)
    r0 = np.asarray(point, float)
    S = np.asarray(strength, float)
    C = grid.centers
    diag = np.sqrt(grid.dx[None, None, :] ** 2 + grid.dy[None, :, None] ** 2
                   + grid.dz[:, None, None] ** 2).reshape(-1)
    d = np.linalg.norm(C - r0, axis=1)
    home = grid.cell_index(r0)
    close = d < near * diag
    if home >= 0:
        close[home] = True
    mid = (~close) & (d < 2 * near * diag)
    phi = np.zeros((xs.G, grid.ncell))
    if close.any():
        dirs, w = _sphere(n_polar)
        acc = np.zeros((xs.G, grid.ncell))
        rmax = float((d[close] + diag[close]).max())
        sig = np.ascontiguousarray(np.maximum(xs.sigma_t, 0.0))
        _rays(grid.x, grid.y, grid.z, grid.mat, sig, r0, dirs, w, close, rmax, acc)
        phi[:, close] = S[:, None] * acc[:, close] / (4 * math.pi * grid.volume[close])[None, :]
    k, j, i = np.unravel_index(np.arange(grid.ncell), grid.shape)
    pts, cell, wt = [C[~close & ~mid]], [np.flatnonzero(~close & ~mid)], []
    wt.append(np.ones(cell[0].size))
    if mid.any():
        off = (np.arange(sub) + 0.5) / sub - 0.5
        oz, oy, ox = (a.ravel() for a in np.meshgrid(off, off, off, indexing="ij"))
        ci = np.flatnonzero(mid)
        sp = C[ci][:, None, :] + np.stack([ox[None, :] * grid.dx[i[ci]][:, None],
                                           oy[None, :] * grid.dy[j[ci]][:, None],
                                           oz[None, :] * grid.dz[k[ci]][:, None]], 2)
        pts.append(sp.reshape(-1, 3))
        cell.append(np.repeat(ci, sub ** 3))
        wt.append(np.full(ci.size * sub ** 3, 1.0 / sub ** 3))
    pts, cell, wt = np.concatenate(pts), np.concatenate(cell), np.concatenate(wt)
    if pts.size:
        paths = np.zeros((pts.shape[0], xs.M))
        _trace(grid.x, grid.y, grid.z, grid.mat, r0, np.ascontiguousarray(pts), paths)
        dd = np.maximum(np.linalg.norm(pts - r0, axis=1), 1e-300)
        for g in range(xs.G):
            if S[g] == 0:
                continue
            v = S[g] * np.exp(-paths @ xs.sigma_t[:, g]) / (4 * math.pi * dd ** 2) * wt
            phi[g] += np.bincount(cell, weights=v, minlength=grid.ncell)
    return phi


def first_collision(grid, xs, points, strengths, pn=None, adjoint: bool = False,
                    near: float = 3.0, sub: int = 3, scheme=None):
    """Source moments and uncollided flux for point sources.

    points (P, 3), strengths (P, G). Returns (moments (G, nm, cells), uncollided (G, cells))
    to hand to ``Problem(moments=..., uncollided=...)``. For an adjoint solve (point
    detectors: strengths = the detector response per group) pass adjoint=True: the
    transfer is transposed, and the moments are those of the reversed-direction flux the
    solver works with. On a TetMesh the moments are per node of the ``scheme``."""
    if grid.kind == "tets":
        from . import tetfcs
        return tetfcs.first_collision(grid, xs, points, strengths, pn, adjoint, scheme, near)
    points = np.atleast_2d(np.asarray(points, float))
    strengths = np.atleast_2d(np.asarray(strengths, float))
    L = xs.L if pn is None else min(pn, xs.L)
    T = xs.transfer()[:, :L + 1]
    if adjoint:
        T = T.transpose(0, 1, 3, 2)
    nm = (L + 1) ** 2
    mom = np.zeros((xs.G, nm, grid.ncell))
    unc = np.zeros((xs.G, grid.ncell))
    for r0, S in zip(points, strengths):
        phi = uncollided(grid, xs, r0, S, near, sub)
        unc += phi
        v = grid.centers - r0
        n = np.linalg.norm(v, axis=1)
        v = np.where(n[:, None] > 0, v / np.maximum(n, 1e-300)[:, None], [0, 0, 1.0])
        Y, ls = harmonics(L, v)                        # (cells, nm)
        home = grid.cell_index(r0)
        if home >= 0:                                  # no net direction in the source's cell
            Y[home, 1:] = 0.0
        for gf in range(xs.G):
            if not phi[gf].any():
                continue
            for gt in range(xs.G):
                t = T[:, :, gf, gt]
                if t.any():
                    mom[gt] += (t[grid.mat][:, ls] * Y * phi[gf][:, None]).T
    return mom, unc


def direct(grid, xs, source_point, strength, detector_point):
    """(G,) uncollided flux at ``detector_point`` from an isotropic point source of
    ``strength[g]`` at ``source_point``: S exp(-tau) / (4 pi d^2), one traced line."""
    if grid.kind == "tets":
        from . import tetfcs
        return tetfcs.direct(grid, xs, source_point, strength, detector_point)
    r0, r1 = np.asarray(source_point, float), np.asarray(detector_point, float)
    d = float(np.linalg.norm(r1 - r0))
    if d == 0.0:
        raise ValueError("the detector sits on the source point")
    paths = np.zeros((1, xs.M))
    _trace(grid.x, grid.y, grid.z, grid.mat, r0, np.ascontiguousarray(r1[None]), paths)
    return np.asarray(strength, float) * np.exp(-paths[0] @ xs.sigma_t) / (4 * math.pi * d * d)


def plane_uncollided(grid, xs, point, strength, axis: int, index: int, sub: int = 2,
                     near: float = 3.0):
    """Uncollided flow of a point source through the node plane ``index`` of ``axis``, laid
    out like the sweep's surface tallies: (G, 2, 2, faces) = [group, going up / down the
    axis, current / flux x area, face cell]. Face cells within ``near`` of their own size
    from the source are sampled 3 sub x 3 sub times instead of sub x sub."""
    r0 = np.asarray(point, float)
    S = np.asarray(strength, float)
    E = (grid.x, grid.y, grid.z)
    a, b = [d for d in range(3) if d != axis]              # in-plane axes, a fastest
    ca, cb = 0.5 * (E[a][1:] + E[a][:-1]), 0.5 * (E[b][1:] + E[b][:-1])
    da, db = np.diff(E[a]), np.diff(E[b])
    B, A = np.meshgrid(np.arange(cb.size), np.arange(ca.size), indexing="ij")
    A, B = A.ravel(), B.ravel()                            # face f = B * na + A
    cen = np.zeros((A.size, 3))
    cen[:, axis], cen[:, a], cen[:, b] = E[axis][index], ca[A], cb[B]
    size = np.hypot(da[A], db[B])
    close = np.linalg.norm(cen - r0, axis=1) < near * size
    out = np.zeros((xs.G, 2, 2, A.size))
    for sel, n in ((np.flatnonzero(~close), sub), (np.flatnonzero(close), 3 * sub)):
        if not sel.size:
            continue
        off = (np.arange(n) + 0.5) / n - 0.5
        ob, oa = (v.ravel() for v in np.meshgrid(off, off, indexing="ij"))
        pts = np.repeat(cen[sel], n * n, axis=0)
        pts[:, a] += (oa[None, :] * da[A[sel]][:, None]).ravel()
        pts[:, b] += (ob[None, :] * db[B[sel]][:, None]).ravel()
        face = np.repeat(sel, n * n)
        area = np.repeat(da[A[sel]] * db[B[sel]], n * n) / (n * n)
        v = pts - r0
        r = np.linalg.norm(v, axis=1)
        ok = r > 0
        paths = np.zeros((pts.shape[0], xs.M))
        _trace(grid.x, grid.y, grid.z, grid.mat, r0, np.ascontiguousarray(pts), paths)
        r = np.where(ok, r, 1.0)
        cos = np.abs(v[:, axis]) / r
        sign = np.where(v[:, axis] >= 0, 0, 1)
        for g in np.flatnonzero(S):
            f = np.where(ok, S[g] * np.exp(-paths @ xs.sigma_t[:, g]) / (4 * math.pi * r * r), 0.0) * area
            for s in (0, 1):
                m = sign == s
                out[g, s, 0] += np.bincount(face[m], weights=(f * cos)[m], minlength=A.size)
                out[g, s, 1] += np.bincount(face[m], weights=f[m], minlength=A.size)
    return out
