"""The free-field half: a point source in a large thin medium. S_N (first-collision source)
gives the emission density; the angular flux at any point and direction is rebuilt along
the ray from it (no ray effects at the point) and folded with a vehicle response function
A(E, Omega). Monte Carlo folds the same A directly (track length x A(g, direction))."""
import math

import numpy as np
from numba import njit, prange

import xsdata as X

H = 20.0
E = np.arange(0, 620 + H, H)
SOURCE = np.array([310.0, 310.0, 310.0])
SPEC = np.array([0.7, 0.2, 0.1, 0.0])


@njit(cache=True)
def _ray(x, y, z, mat, st, eta, p, u):
    """psi_g(p, u) = integral over s of eta(p - s u) exp(-tau): back along -u to the edge."""
    nx, ny, nz = x.size - 1, y.size - 1, z.size - 1
    G = st.shape[1]
    out = np.zeros(G)
    tau = np.zeros(G)
    v = -u
    i = min(max(np.searchsorted(x, p[0], side="right") - 1, 0), nx - 1)
    j = min(max(np.searchsorted(y, p[1], side="right") - 1, 0), ny - 1)
    k = min(max(np.searchsorted(z, p[2], side="right") - 1, 0), nz - 1)
    px, py, pz = p[0], p[1], p[2]
    while True:
        tx = ((x[i + 1] if v[0] > 0 else x[i]) - px) / v[0] if v[0] != 0 else 1e300
        ty = ((y[j + 1] if v[1] > 0 else y[j]) - py) / v[1] if v[1] != 0 else 1e300
        tz = ((z[k + 1] if v[2] > 0 else z[k]) - pz) / v[2] if v[2] != 0 else 1e300
        t = max(0.0, min(tx, ty, tz))
        c = (k * ny + j) * nx + i
        m = mat[c]
        for g in range(G):
            s = st[m, g]
            if s * t > 1e-10:
                seg = (1.0 - math.exp(-s * t)) / s
            else:
                seg = t
            out[g] += eta[g, c] * math.exp(-tau[g]) * seg
            tau[g] += s * t
        px += t * v[0]; py += t * v[1]; pz += t * v[2]
        if tx <= t:
            i += 1 if v[0] > 0 else -1
        if ty <= t:
            j += 1 if v[1] > 0 else -1
        if tz <= t:
            k += 1 if v[2] > 0 else -1
        if i < 0 or i >= nx or j < 0 or j >= ny or k < 0 or k >= nz:
            return out


@njit(parallel=True, cache=True)
def _fold(x, y, z, mat, st, eta, pts, dirs, w, Atab, adirs, out):
    """out[p, g] = sum_k w_k psi_g(p, dir_k) A_g(nearest ordinate of dir_k)."""
    G = st.shape[1]
    for q in prange(pts.shape[0]):
        for kk in range(dirs.shape[0]):
            u = dirs[kk]
            best, nb = -2.0, 0
            for n in range(adirs.shape[0]):
                c = adirs[n, 0] * u[0] + adirs[n, 1] * u[1] + adirs[n, 2] * u[2]
                if c > best:
                    best, nb = c, n
            psi = _ray(x, y, z, mat, st, eta, pts[q], u)
            for g in range(G):
                out[q, g] += w[kk] * psi[g] * Atab[g, nb]


def sn_fold(Atab, adirs, points, half=None, quad="qr8x8", fine="qr16x16"):
    """Folded response at each point (and the scalar flux), averaged over the 27 points of a
    cell-sized box around it."""
    import ordinates as od
    xs = X.mgxs()
    n = E.size - 1
    mat = np.full(n ** 3, X.AIR, np.int64)
    grid = od.Grid(E, E, E, mat)
    fwd = od.forward(grid, xs, [od.point_source(SOURCE, SPEC)], [], quad=quad,
                     normalize=False, tol=1e-7)
    phi = fwd.solution.scalar()                               # with the uncollided part
    eta = np.einsum("cgh,gc->hc", X.ss[mat], phi) / (4 * np.pi)   # emission per steradian
    fq = od.quadrature.make(fine)
    half = H / 2 if half is None else half
    off = np.array([(a, b, c) for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1)]) * half * 2 / 3
    res, flux = [], []
    for p in points:
        pts = np.asarray(p, float)[None] + off
        out = np.zeros((len(pts), X.G))
        _fold(E, E, E, mat, X.st, np.ascontiguousarray(eta), pts, fq.dirs, fq.w, Atab, adirs, out)
        coll = out.mean(0)
        # uncollided: the exact point-source beam, averaged over the same points
        unc = np.zeros(X.G)
        for q in pts:
            dvec = q - SOURCE
            r = np.linalg.norm(dvec)
            u = dvec / r
            nb = np.argmax(adirs @ u)
            unc += SPEC * np.exp(-X.st[X.AIR] * r) / (4 * np.pi * r * r) * Atab[:, nb]
        unc /= len(pts)
        res.append((unc, coll))
        c = grid.cell_index(p)
        flux.append(phi[:, c])
    return res, np.array(flux), fwd.solution


@njit(parallel=True, cache=True)
def _mc(x, mat, st, sst, sscum, r0, spec, boxes, Atab, adirs, nper, seed, out):
    n = x.size - 1
    G = st.shape[1]
    nb = out.shape[0]
    cs = np.cumsum(spec)
    for b in prange(nb):
        np.random.seed(seed + 7577 * b)
        for h in range(nper):
            g = min(np.searchsorted(cs, np.random.random() * cs[-1]), G - 1)
            px, py, pz = r0[0], r0[1], r0[2]
            mu = 2 * np.random.random() - 1; ph = 2 * math.pi * np.random.random()
            s = math.sqrt(1 - mu * mu)
            ux, uy, uz = s * math.cos(ph), s * math.sin(ph), mu
            w = 1.0
            i = min(np.searchsorted(x, px, side="right") - 1, n - 1)
            j = min(np.searchsorted(x, py, side="right") - 1, n - 1)
            k = min(np.searchsorted(x, pz, side="right") - 1, n - 1)
            alive = True
            while alive:
                tau = -math.log(1.0 - np.random.random())
                coll = False
                # nearest ordinate of this direction (for the fold)
                best, nbest = -2.0, 0
                for q in range(adirs.shape[0]):
                    c = adirs[q, 0] * ux + adirs[q, 1] * uy + adirs[q, 2] * uz
                    if c > best:
                        best, nbest = c, q
                while True:
                    sg = st[mat, g]
                    tx = ((x[i + 1] if ux > 0 else x[i]) - px) / ux if ux != 0 else 1e300
                    ty = ((x[j + 1] if uy > 0 else x[j]) - py) / uy if uy != 0 else 1e300
                    tz = ((x[k + 1] if uz > 0 else x[k]) - pz) / uz if uz != 0 else 1e300
                    t = max(0.0, min(tx, ty, tz))
                    dc = tau / sg
                    step = min(t, dc)
                    for q in range(boxes.shape[0]):
                        if i == boxes[q, 0] and j == boxes[q, 1] and k == boxes[q, 2]:
                            out[b, q, 0, g] += w * step
                            out[b, q, 1, g] += w * step * Atab[g, nbest]
                    px += step * ux; py += step * uy; pz += step * uz
                    if dc <= t:
                        coll = True
                        break
                    tau -= sg * t
                    if tx <= t:
                        i += 1 if ux > 0 else -1
                    if ty <= t:
                        j += 1 if uy > 0 else -1
                    if tz <= t:
                        k += 1 if uz > 0 else -1
                    if i < 0 or i >= n or j < 0 or j >= n or k < 0 or k >= n:
                        alive = False
                        break
                if not coll:
                    break
                w *= sst[g] / st[mat, g]
                xi = np.random.random() * sst[g]
                gn = G - 1
                for gg in range(G):
                    if xi < sscum[g, gg]:
                        gn = gg
                        break
                g = gn
                mu = 2 * np.random.random() - 1; ph = 2 * math.pi * np.random.random()
                s = math.sqrt(1 - mu * mu)
                ux, uy, uz = s * math.cos(ph), s * math.sin(ph), mu
                if w < 0.05:
                    if np.random.random() < 0.25:
                        w *= 4.0
                    else:
                        alive = False


def mc_fold(Atab, adirs, points, nper=200_000, batches=32, seed=3):
    boxes = np.array([[int(v // H) for v in p] for p in points], np.int64)
    out = np.zeros((batches, len(points), 2, X.G))
    _mc(E, X.AIR, X.st, X.ss[X.AIR].sum(1), np.cumsum(X.ss[X.AIR], 1), SOURCE, SPEC,
        boxes, Atab, adirs, nper, seed, out)
    out /= nper * H ** 3
    return out
