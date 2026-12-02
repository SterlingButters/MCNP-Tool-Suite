"""A small analog multigroup Monte Carlo on a grid, independent of the S_N code, to check
the forward mode's tallies. Isotropic scattering, vacuum boundaries, isotropic point
source. Tallies: track-length flux in a box of cells (F4), crossings of a node plane x = xsurf
(F1, both ways) and surface flux there (F2, 1/|mu| with MCNP's cut at |mu| < 0.1 using
the plain 1/|mu| capped at 1/0.001), optionally only inside a
window of y and z, and a next-event point detector (F5)."""
import math

import numpy as np
from numba import njit, prange


@njit(cache=True)
def _tau(x, y, z, mat, sig, p, u, dist):
    """Optical depth along p + s u, 0 <= s <= dist, for the cross sections sig[m]."""
    nx, ny, nz = x.size - 1, y.size - 1, z.size - 1
    i = min(max(np.searchsorted(x, p[0]) - 1, 0), nx - 1)
    j = min(max(np.searchsorted(y, p[1]) - 1, 0), ny - 1)
    k = min(max(np.searchsorted(z, p[2]) - 1, 0), nz - 1)
    s, tau = 0.0, 0.0
    while s < dist:
        tx = ((x[i + 1] if u[0] > 0 else x[i]) - p[0]) / u[0] if u[0] != 0 else 1e300
        ty = ((y[j + 1] if u[1] > 0 else y[j]) - p[1]) / u[1] if u[1] != 0 else 1e300
        tz = ((z[k + 1] if u[2] > 0 else z[k]) - p[2]) / u[2] if u[2] != 0 else 1e300
        t = min(tx, ty, tz, dist)
        tau += sig[mat[(k * ny + j) * nx + i]] * (t - s)
        s = t
        if s >= dist:
            break
        if tx <= t:
            i += 1 if u[0] > 0 else -1
        if ty <= t:
            j += 1 if u[1] > 0 else -1
        if tz <= t:
            k += 1 if u[2] > 0 else -1
        if i < 0 or i >= nx or j < 0 or j >= ny or k < 0 or k >= nz:
            break
    return tau


@njit(parallel=True, cache=True)
def _run(x, y, z, mat, st, ss, r0, spec, n, seed, box, xsurf, win, det, out):
    """out[chunk, quantity, group]: 0 cell flux x volume, 1 crossings +, 2 crossings -,
    3 surface flux x area, 4 point detector, 5 leakage."""
    nx, ny, nz = x.size - 1, y.size - 1, z.size - 1
    G = st.shape[1]
    nch = out.shape[0]
    cs = np.cumsum(spec)
    for c in prange(nch):
        np.random.seed(seed + c)
        for h in range(n // nch):
            p = r0.copy()
            g = np.searchsorted(cs, np.random.random() * cs[-1])
            # uncollided detector contribution is added analytically outside
            while True:
                mu = 2 * np.random.random() - 1
                ph = 2 * math.pi * np.random.random()
                sn = math.sqrt(1 - mu * mu)
                u = np.array([sn * math.cos(ph), sn * math.sin(ph), mu])
                tau = -math.log(1 - np.random.random())
                i = min(max(np.searchsorted(x, p[0]) - 1, 0), nx - 1)
                j = min(max(np.searchsorted(y, p[1]) - 1, 0), ny - 1)
                k = min(max(np.searchsorted(z, p[2]) - 1, 0), nz - 1)
                escaped = False
                while True:
                    m = mat[(k * ny + j) * nx + i]
                    sg = st[m, g]
                    tx = ((x[i + 1] if u[0] > 0 else x[i]) - p[0]) / u[0] if u[0] != 0 else 1e300
                    ty = ((y[j + 1] if u[1] > 0 else y[j]) - p[1]) / u[1] if u[1] != 0 else 1e300
                    tz = ((z[k + 1] if u[2] > 0 else z[k]) - p[2]) / u[2] if u[2] != 0 else 1e300
                    t = min(tx, ty, tz)
                    d = tau / sg if sg > 0 else 1e300
                    step = min(t, d)
                    if box[0] <= i < box[1] and box[2] <= j < box[3] and box[4] <= k < box[5]:
                        out[c, 0, g] += step
                    p = p + step * u
                    if d <= t:
                        break
                    tau -= sg * t
                    if tx <= t:
                        if (x[i + 1] if u[0] > 0 else x[i]) == xsurf and \
                                win[0] <= p[1] <= win[1] and win[2] <= p[2] <= win[3]:
                            out[c, 1 if u[0] > 0 else 2, g] += 1.0
                            out[c, 3, g] += 1.0 / max(abs(u[0]), 1e-3)
                        i += 1 if u[0] > 0 else -1
                    if ty <= t:
                        j += 1 if u[1] > 0 else -1
                    if tz <= t:
                        k += 1 if u[2] > 0 else -1
                    if i < 0 or i >= nx or j < 0 or j >= ny or k < 0 or k >= nz:
                        escaped = True
                        out[c, 5, g] += 1.0
                        break
                if escaped:
                    break
                # collision in material m, group g: next-event estimate, then the outcome
                sgt = st[m, g]
                v = det - p
                R = math.sqrt((v * v).sum())
                w = v / R
                for g2 in range(G):
                    if ss[m, g, g2] > 0:
                        tt = _tau(x, y, z, mat, st[:, g2], p, w, R)
                        out[c, 4, g2] += ss[m, g, g2] / sgt * math.exp(-tt) / (4 * math.pi * R * R)
                r = np.random.random() * sgt
                acc = 0.0
                new = -1
                for g2 in range(G):
                    acc += ss[m, g, g2]
                    if r < acc:
                        new = g2
                        break
                if new < 0:
                    break
                g = new


def run(grid, xs, point, spectrum, n, box, xsurf, det, win=(-1e30, 1e30, -1e30, 1e30),
        seed=1, chunks=64):
    """Per source particle: (cell flux (G,), crossings + (G,), crossings - (G,), surface
    flux (G,), detector collided (G,)) and their relative standard errors."""
    out = np.zeros((chunks, 6, xs.G))
    _run(grid.x, grid.y, grid.z, grid.mat, xs.sigma_t, np.ascontiguousarray(xs.sigma_s[:, 0]),
         np.asarray(point, float), np.asarray(spectrum, float), n, seed, np.asarray(box),
         float(xsurf), np.asarray(win, float), np.asarray(det, float), out)
    per = out / (n // chunks)
    mean = per.mean(0)
    err = per.std(0, ddof=1) / math.sqrt(chunks)
    return mean, err
