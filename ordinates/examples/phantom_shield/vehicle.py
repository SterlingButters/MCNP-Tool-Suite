"""The vehicle half of a two-geometry (free field + vehicle) calculation: the vehicle's
response function A(E, Omega) -- its response inside per unit fluence of a plane wave
travelling in direction Omega at energy E -- from one adjoint S_N solve, and an
independent Monte Carlo of the same vehicle for plane waves and for a free field.

The test vehicle: a 60 x 40 x 40 cm box with a 2 cm steel skin, a steel engine block at one
end, a steel floor, a 10 x 10 cm porthole in the +y skin, and a 6 cm silicon-like target
(concrete-like scatterer) in line with the porthole. 2 cm cells.

S_N:  A(g, Omega_n) for every ordinate from the per-direction leakage of the adjoint
      (the adjoint flux leaving the hull in direction -Omega is the importance of a
      particle entering it travelling along Omega).
      Variant "fcs": the target's uncollided adjoint exactly (ray tracing, any direction)
      plus the collided part from an S_N solve with the first-collision source.
"""
import math

import numpy as np
from numba import get_num_threads, njit, prange

import xsdata as X

H = 2.0
xe = np.arange(0, 60 + H, H); ye = np.arange(0, 40 + H, H); ze = np.arange(0, 40 + H, H)
BOX = np.array([0, 60, 0, 40, 0, 40], float)
TARGET = ((38, 44), (16, 22), (18, 24))
PORTHOLE = ((36, 46), (38, 40), (16, 26))
R_SI = np.array([1.0, 0.3, 0.1, 0.05])          # silicon-dose-like weights per unit flux


def materials(porthole=True):
    cx, cy, cz = (0.5 * (e[1:] + e[:-1]) for e in (xe, ye, ze))
    Z, Y, Xc = np.meshgrid(cz, cy, cx, indexing="ij")
    m = np.full(Xc.shape, X.VOID, np.int64)
    skin = (Xc < 2) | (Xc > 58) | (Y < 2) | (Y > 38) | (Z < 2) | (Z > 38)
    m[skin] = X.STEEL
    if porthole:
        (a, b), (c, d), (e, f) = PORTHOLE
        m[(Xc > a) & (Xc < b) & (Y > c) & (Y < d) & (Z > e) & (Z < f)] = X.VOID
    m[(Xc > 4) & (Xc < 20) & (Y > 2) & (Y < 38) & (Z > 2) & (Z < 30)] = X.STEEL     # engine
    m[(Xc > 20) & (Xc < 58) & (Y > 2) & (Y < 38) & (Z > 2) & (Z < 4)] = X.STEEL     # floor
    (a, b), (c, d), (e, f) = TARGET
    tgt = (Xc > a) & (Xc < b) & (Y > c) & (Y < d) & (Z > e) & (Z < f)
    m[tgt] = X.CONCRETE
    return m.ravel(), tgt.ravel()


# ----------------------------------------------------------------------------- S_N side
def _final_flows(sol, ext_user):
    """Per-direction leakage (n_dirs, 6 faces) of each solver group's final sweep,
    recomputed from the converged adjoint flux. Returns (G, n_dirs) summed over faces, in
    the user's (fast-first) group order, indexed by the solver's directions (those of the
    reversed-direction adjoint flux: leaving the hull along Omega_n)."""
    from ordinates import grid as gmod
    p = sol.problem
    mesh, xs, quad = p.mesh, p.xs, p.quad
    G = xs.G
    setup = mesh.prepare(quad, 0, p.scheme or mesh.default_scheme, p.fixup)
    Ts = xs.sigma_s[:, :1].transpose(0, 1, 3, 2)[:, :, ::-1, ::-1]     # adjoint, solver order
    sig = xs.sigma_t[:, ::-1]
    phi_s = sol.phi[::-1]                                               # (G, 1, cells)
    ext = ext_user[::-1]
    out = np.zeros((G, quad.n))
    nb = max(1, get_num_threads())
    for gs in range(G):
        Q = ext[gs].copy()
        for gf in range(G):
            t = Ts[:, 0, gf, gs]
            if t.any():
                Q[0] += t[mesh.mat] * phi_s[gf, 0]
        phi = np.empty_like(Q)
        flows = np.zeros((quad.n, 12))
        P = [np.zeros((nb, 0, 2, 2, 1))] * 3
        gmod._sweep(setup["scheme"], setup["fixup"], mesh.nx, mesh.ny, mesh.nz, mesh.dx,
                    mesh.dy, mesh.dz, np.ascontiguousarray(sig[mesh.mat, gs]), Q, setup["m2d"],
                    setup["d2m"], quad.dirs, setup["order"], setup["ptr"], np.zeros(6),
                    mesh.refl, mesh.active, setup["mirror"], setup["Rx"], setup["Ry"],
                    setup["Rz"], phi, flows, nb, quad.w, gmod._NO_PLANES[0], gmod._NO_PLANES[1],
                    gmod._NO_PLANES[2], P[0], P[1], P[2])
        out[G - 1 - gs] = flows[:, :6].sum(1)
    # the solver's adjoint source emits q/(4 pi) per steradian, so its angular flux is the
    # importance per particle divided by 4 pi
    return 4 * math.pi * out


def sn_response(quad_name="qr8x8", fcs=False, porthole=True, fcs_points=4, tol=1e-7):
    """A[g, n]: response per unit fluence of a plane wave travelling along -dirs[n]
    (i.e. entering the hull against the n-th ordinate) -- returned as (dirs_travel, A)
    with dirs_travel = -dirs. fcs: collided part only (add uncollided() for the rest)."""
    import ordinates as od
    from ordinates import fcs as F
    mat, tgt = materials(porthole)
    grid = od.Grid(xe, ye, ze, mat)
    xs = X.mgxs()
    quad = od.quadrature.make(quad_name)
    q = np.zeros((X.G, grid.ncell))
    q[:, tgt] = R_SI[:, None]                       # <q, phi> = integral of r phi over target
    if not fcs:
        sol = od.solve(od.Problem(grid, xs, quad, source=q), adjoint=True, tol=tol)
        ext = np.zeros((X.G, 1, grid.ncell)); ext[:, 0] = q
    else:
        (a, b), (c, d), (e, f) = TARGET
        k = fcs_points
        t = (np.arange(k) + 0.5) / k
        pts = np.array([(a + (b - a) * u, c + (d - c) * v, e + (f - e) * w)
                        for u in t for v in t for w in t])
        V = (b - a) * (d - c) * (f - e)
        S = np.repeat((R_SI * V / len(pts))[None, :], len(pts), 0)
        mom, unc = F.first_collision(grid, xs, pts, S, 0, adjoint=True)
        sol = od.solve(od.Problem(grid, xs, quad, moments=mom, uncollided=unc), adjoint=True,
                       tol=tol)
        ext = mom
    A = _final_flows(sol, ext)
    return -quad.dirs, quad.w, A, sol


@njit(cache=True)
def _tau_to_hull(x, y, z, mat, st, p, u):
    """Optical depth per group from p to the box boundary along u."""
    nx, ny, nz = x.size - 1, y.size - 1, z.size - 1
    G = st.shape[1]
    tau = np.zeros(G)
    i = min(max(np.searchsorted(x, p[0]) - 1, 0), nx - 1)
    j = min(max(np.searchsorted(y, p[1]) - 1, 0), ny - 1)
    k = min(max(np.searchsorted(z, p[2]) - 1, 0), nz - 1)
    px, py, pz = p[0], p[1], p[2]
    while True:
        tx = ((x[i + 1] if u[0] > 0 else x[i]) - px) / u[0] if u[0] != 0 else 1e300
        ty = ((y[j + 1] if u[1] > 0 else y[j]) - py) / u[1] if u[1] != 0 else 1e300
        tz = ((z[k + 1] if u[2] > 0 else z[k]) - pz) / u[2] if u[2] != 0 else 1e300
        t = min(tx, ty, tz)
        m = mat[(k * ny + j) * nx + i]
        for g in range(G):
            tau[g] += st[m, g] * t
        px += t * u[0]; py += t * u[1]; pz += t * u[2]
        if tx <= t:
            i += 1 if u[0] > 0 else -1
        if ty <= t:
            j += 1 if u[1] > 0 else -1
        if tz <= t:
            k += 1 if u[2] > 0 else -1
        if i < 0 or i >= nx or j < 0 or j >= ny or k < 0 or k >= nz:
            return tau


@njit(parallel=True, cache=True)
def _unc(x, y, z, mat, st, pts, dirs, r, out):
    G = st.shape[1]
    for n in prange(dirs.shape[0]):
        back = -dirs[n]
        for p in range(pts.shape[0]):
            tau = _tau_to_hull(x, y, z, mat, st, pts[p], back)
            for g in range(G):
                out[g, n] += r[g] * math.exp(-tau[g])


def uncollided(dirs, porthole=True, k=24):
    """A_unc[g, n]: the uncollided part of the response for plane waves travelling along
    dirs[n]: integral over the target of r_g exp(-tau) (target self-attenuation included)."""
    mat, _ = materials(porthole)
    (a, b), (c, d), (e, f) = TARGET
    t = (np.arange(k) + 0.5) / k
    pts = np.array([(a + (b - a) * u, c + (d - c) * v, e + (f - e) * w)
                    for u in t for v in t for w in t])
    V = (b - a) * (d - c) * (f - e)
    out = np.zeros((X.G, len(dirs)))
    _unc(xe, ye, ze, mat, X.st, pts, np.ascontiguousarray(dirs, float), R_SI, out)
    return out * V / len(pts)


# ----------------------------------------------------------------------- Monte Carlo side
@njit(cache=True)
def _vmf(kappa):
    """Cosine of a von Mises-Fisher direction about its mean."""
    xi = np.random.random()
    return 1.0 + math.log(xi + (1.0 - xi) * math.exp(-2.0 * kappa)) / kappa


@njit(cache=True)
def _rotate(m, cth, phi):
    """Direction at cosine cth and azimuth phi about unit vector m."""
    if abs(m[2]) < 0.9:
        a = np.array([0.0, 0.0, 1.0])
    else:
        a = np.array([1.0, 0.0, 0.0])
    e1 = np.cross(m, a); e1 /= np.linalg.norm(e1)
    e2 = np.cross(m, e1)
    s = math.sqrt(max(0.0, 1 - cth * cth))
    return cth * m + s * (math.cos(phi) * e1 + math.sin(phi) * e2)


@njit(parallel=True, cache=True)
def _mc(x, y, z, mat, st, sst, sscum, tgt, r, box, comp_p, comp_spec, comp_kind, msrc, kappa,
        nper, seed, out):
    """comp_kind: 0 beam along msrc, 1 vMF about msrc, 2 isotropic. Each history: a
    direction from the field, a point on the hull's entering faces (weight = the projected
    area), tracking with implicit capture; scores w * r_g * track length in the target."""
    nx, ny, nz = x.size - 1, y.size - 1, z.size - 1
    G = st.shape[1]
    nb = out.shape[0]
    cp = np.cumsum(comp_p)
    areas = np.array([(box[3] - box[2]) * (box[5] - box[4])] * 2
                     + [(box[1] - box[0]) * (box[5] - box[4])] * 2
                     + [(box[1] - box[0]) * (box[3] - box[2])] * 2)
    for b in prange(nb):
        np.random.seed(seed + 7907 * b)
        tot = 0.0
        tot2 = 0.0
        for h in range(nper):
            kc = np.searchsorted(cp, np.random.random() * cp[-1])
            kc = min(kc, cp.size - 1)
            cs = np.cumsum(comp_spec[kc])
            g = min(np.searchsorted(cs, np.random.random() * cs[-1]), G - 1)
            if comp_kind[kc] == 0:
                u = msrc.copy()
            elif comp_kind[kc] == 1:
                u = _rotate(msrc, _vmf(kappa), 2 * math.pi * np.random.random())
            else:
                mu = 2 * np.random.random() - 1
                ph = 2 * math.pi * np.random.random()
                s = math.sqrt(1 - mu * mu)
                u = np.array([s * math.cos(ph), s * math.sin(ph), mu])
            # entering faces: x- if u_x > 0, x+ if u_x < 0, ...
            a = np.zeros(6)
            for d in range(3):
                if u[d] > 0:
                    a[2 * d] = u[d] * areas[2 * d]
                elif u[d] < 0:
                    a[2 * d + 1] = -u[d] * areas[2 * d + 1]
            P = a.sum()
            ca = np.cumsum(a)
            f = min(np.searchsorted(ca, np.random.random() * P), 5)
            d = f // 2
            p = np.empty(3)
            for e in range(3):
                p[e] = box[2 * e] + (box[2 * e + 1] - box[2 * e]) * np.random.random()
            p[d] = box[2 * d] if f % 2 == 0 else box[2 * d + 1]
            w = P
            ux, uy, uz = u[0], u[1], u[2]
            px, py, pz = p[0], p[1], p[2]
            i = min(max(np.searchsorted(x, px, side="right") - 1, 0), nx - 1)
            j = min(max(np.searchsorted(y, py, side="right") - 1, 0), ny - 1)
            k = min(max(np.searchsorted(z, pz, side="right") - 1, 0), nz - 1)
            score = 0.0
            alive = True
            while alive:
                tau = -math.log(1.0 - np.random.random())
                coll = False
                while True:
                    c = (k * ny + j) * nx + i
                    m = mat[c]
                    sg = st[m, g]
                    tx = ((x[i + 1] if ux > 0 else x[i]) - px) / ux if ux != 0 else 1e300
                    ty = ((y[j + 1] if uy > 0 else y[j]) - py) / uy if uy != 0 else 1e300
                    tz = ((z[k + 1] if uz > 0 else z[k]) - pz) / uz if uz != 0 else 1e300
                    t = max(0.0, min(tx, ty, tz))
                    dc = tau / sg if sg > 0 else 1e300
                    step = min(t, dc)
                    if tgt[c]:
                        score += w * r[g] * step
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
                    if i < 0 or i >= nx or j < 0 or j >= ny or k < 0 or k >= nz:
                        alive = False
                        break
                if not coll:
                    break
                w *= sst[m, g] / st[m, g]
                xi = np.random.random() * sst[m, g]
                gn = G - 1
                for gg in range(G):
                    if xi < sscum[m, g, gg]:
                        gn = gg
                        break
                g = gn
                mu = 2 * np.random.random() - 1
                ph = 2 * math.pi * np.random.random()
                s = math.sqrt(1 - mu * mu)
                ux, uy, uz = s * math.cos(ph), s * math.sin(ph), mu
                if w < 0.02 * P:
                    if np.random.random() < 0.25:
                        w *= 4.0
                    else:
                        alive = False
            tot += score
            tot2 += score * score
        out[b, 0] = tot / nper
        out[b, 1] = tot2 / nper


def mc(field, nper=200_000, batches=32, seed=1, porthole=True):
    """field: dict(p=(3,), spec=(3, G), kind=(3,), m=(3,), kappa) -> (mean, rel. error) of
    the response per unit total fluence."""
    mat, tgt = materials(porthole)
    out = np.zeros((batches, 2))
    _mc(xe, ye, ze, mat, X.st, X.ss.sum(2), np.cumsum(X.ss, 2), tgt, R_SI, BOX,
        np.asarray(field["p"], float), np.asarray(field["spec"], float),
        np.asarray(field["kind"], np.int64), np.asarray(field["m"], float) / np.linalg.norm(field["m"]),
        float(field.get("kappa", 1.0)), nper, seed, out)
    m = out[:, 0].mean()
    return m, out[:, 0].std(ddof=1) / math.sqrt(batches) / m if m > 0 else np.inf


def beam(u, g):
    spec = np.zeros((1, X.G)); spec[0, g] = 1.0
    return dict(p=[1.0], spec=spec, kind=[0], m=u)
