"""First-collision source for point sources on tetrahedral meshes.

The same splitting as on grids (``fcs.py``, math.md §9): the uncollided flux of an
isotropic point source, phi_u = S exp(-tau) / (4 pi d^2), is computed by following
straight lines through the mesh, and the S_N solve gets only what it scatters into the
collided flux. What differs on tets:

* **Lines are followed tet to tet** through faces (``_exit``: the nearest face plane the
  line leaves by, measured from the source so nothing drifts). A mesh need not be convex
  or in one piece: a line that leaves through a boundary face looks for the next
  boundary face it enters (``_reenter``: a bucket grid over the boundary triangles), with
  nothing in between (outside the mesh is vacuum).
* **A linear source per tet.** The linear discontinuous schemes hold four values per tet
  (psi = sum psi_j lambda_j, lambda the barycentric functions), so the source is given the
  same way: the loads b_i = int phi_u Y_lm lambda_i dV, projected onto the linear
  functions (consistent mass for "ld", lumped for "lumped", the average for "step").
* **Near tets by rays from the point**, with the direction moments of each ray's own
  direction: along a ray lambda_i is linear and the optical depth grows linearly, so
  int exp(-tau) lambda_i ds over a chord has a closed form (``_e01``). Farther tets take a
  4-point rule (degree 2) of the point formula.

    t = Tracer(mesh)                           # planes, neighbours, boundary buckets
    U = loads(t, xs, r0, S, L)                 # (G, nm, nt, 4) int phi_u Y lambda_i dV
    first_collision(mesh, xs, points, S, pn, adjoint, scheme) -> (moments, uncollided)
    uncollided(mesh, xs, point, S) -> (G, nt) cell averages
    direct(mesh, xs, r0, S, r1) -> (G,) uncollided flux at a point
"""
from __future__ import annotations

import math

import numpy as np
from numba import njit, prange

from .quadrature import harmonics

FOUR_PI = 4.0 * math.pi
_QA, _QB = 0.5854101966249685, 0.1381966011250105      # 4-point rule, degree 2
_OTHERS = np.array([[1, 2, 3], [0, 2, 3], [0, 1, 3], [0, 1, 2]])
CHUNK = 200_000                                        # far-field points per pass


# ------------------------------------------------------------------ geometry
class Tracer:
    """What following a line through a TetMesh needs, built once per mesh: each face's
    unit outward normal n and offset h (inside: n.x <= h), each corner's height over the
    opposite face H (so lambda_i(x) = (h_i - n_i.x) / H_i), and buckets of the boundary
    faces for lines that leave the mesh and come back."""

    def __init__(self, mesh):
        P, T = mesh.points, mesh.tets
        self.points, self.tets = P, T
        p = P[T]                                               # (nt, 4, 3)
        area = np.linalg.norm(mesh.A, axis=2)
        self.n = np.ascontiguousarray(mesh.A / area[..., None])
        on_face = p[:, [1, 0, 0, 0]]                           # a corner of face f
        self.h = np.ascontiguousarray(np.einsum("tfk,tfk->tf", self.n, on_face))
        self.H = np.ascontiguousarray(self.h - np.einsum("tfk,tfk->tf", self.n, p))
        e = p[:, [0, 0, 0, 1, 1, 2]] - p[:, [1, 2, 3, 2, 3, 3]]
        self.diam = np.sqrt((e ** 2).sum(2).max(1))
        self.nbr = np.ascontiguousarray(mesh.nbr)
        self.mat = np.ascontiguousarray(mesh.mat)
        self.centers = mesh.centers
        self.volume = mesh.volume
        self.scale = float(np.ptp(P, axis=0).max()) or 1.0
        self.eps = 1e-9 * self.scale
        bt, bf = np.nonzero(mesh.nbr < 0)
        tri = P[T[bt[:, None], _OTHERS[bf]]]                   # (nb, 3, 3)
        self.tri = np.ascontiguousarray(tri)
        self.tri_tet = np.ascontiguousarray(bt.astype(np.int64))
        self.tri_n = np.ascontiguousarray(self.n[bt, bf])
        lo, hi = P.min(0), P.max(0)
        ext = np.maximum(hi - lo, 1e-6 * self.scale)
        cs = (ext.prod() / max(len(bt), 1)) ** (1 / 3)
        nb = np.clip(np.ceil(ext / cs), 1, 128).astype(np.int64)
        self.blo = lo - 1e-7 * self.scale
        self.bcs = (ext + 2e-7 * self.scale) / nb
        self.bn = nb
        self.bstart, self.bitems = _buckets(self.tri, self.blo, self.bcs, self.bn)

    def holding(self, r0) -> np.ndarray:
        """The tets that hold the point (several when it is on a face, edge or corner)."""
        lam = (self.h - self.n @ np.asarray(r0, float)) / self.H
        return np.ascontiguousarray(np.flatnonzero(lam.min(1) >= -1e-9).astype(np.int64))

    def lines(self, r0, targets, nmat: int) -> np.ndarray:
        """(points, materials) path lengths on the straight lines from r0 to the targets."""
        r0 = np.asarray(r0, float)
        start = self.holding(r0)
        if not start.size:
            raise ValueError(f"the point {tuple(r0)} is outside the mesh")
        out = np.zeros((len(targets), nmat))
        _lines(self.n, self.h, self.H, self.nbr, self.mat, start, r0,
               np.ascontiguousarray(targets, float), self.eps, self.blo, self.bcs, self.bn,
               self.bstart, self.bitems, self.tri, self.tri_tet, self.tri_n, out)
        return out


def tracer(mesh) -> Tracer:
    """The mesh's tracer, kept on the mesh (it depends on the geometry only)."""
    t = getattr(mesh, "_fcs_tracer", None)
    if t is None:
        t = mesh._fcs_tracer = Tracer(mesh)
    return t


@njit(cache=True)
def _buckets(tri, lo, cs, nb):
    """CSR lists of the boundary triangles overlapping each bucket (by bounding box)."""
    nt = tri.shape[0]
    ncell = nb[0] * nb[1] * nb[2]
    count = np.zeros(ncell + 1, np.int64)
    rng = np.empty((nt, 6), np.int64)
    for q in range(nt):
        for a in range(3):
            mn = min(tri[q, 0, a], tri[q, 1, a], tri[q, 2, a])
            mx = max(tri[q, 0, a], tri[q, 1, a], tri[q, 2, a])
            rng[q, 2 * a] = min(max(int((mn - lo[a]) / cs[a]), 0), nb[a] - 1)
            rng[q, 2 * a + 1] = min(max(int((mx - lo[a]) / cs[a]), 0), nb[a] - 1)
        for k in range(rng[q, 4], rng[q, 5] + 1):
            for j in range(rng[q, 2], rng[q, 3] + 1):
                for i in range(rng[q, 0], rng[q, 1] + 1):
                    count[(k * nb[1] + j) * nb[0] + i + 1] += 1
    for c in range(ncell):
        count[c + 1] += count[c]
    items = np.empty(count[ncell], np.int64)
    fill = count[:-1].copy()
    for q in range(nt):
        for k in range(rng[q, 4], rng[q, 5] + 1):
            for j in range(rng[q, 2], rng[q, 3] + 1):
                for i in range(rng[q, 0], rng[q, 1] + 1):
                    c = (k * nb[1] + j) * nb[0] + i
                    items[fill[c]] = q
                    fill[c] += 1
    return count, items


@njit(cache=True)
def _start(cands, n, h, H, r0, om):
    """The tet a line from r0 along om starts in: among those holding r0, one it goes
    into (on each face plane r0 lies on, it must point inward)."""
    best, bt = -1e300, -1
    for c in range(cands.size):
        t = cands[c]
        worst = 1e300
        for f in range(4):
            lam = (h[t, f] - (n[t, f, 0] * r0[0] + n[t, f, 1] * r0[1] + n[t, f, 2] * r0[2])) \
                / H[t, f]
            if lam <= 1e-9:
                worst = min(worst, -(n[t, f, 0] * om[0] + n[t, f, 1] * om[1]
                                     + n[t, f, 2] * om[2]))
        if worst >= 1e299:
            return t
        if worst > best:
            best, bt = worst, t
    return bt


@njit(cache=True)
def _exit(t, r0, om, n, h):
    """(distance from r0, face) where the line leaves tet t."""
    best, bf = 1e300, -1
    for f in range(4):
        dn = n[t, f, 0] * om[0] + n[t, f, 1] * om[1] + n[t, f, 2] * om[2]
        if dn > 1e-14:
            sf = (h[t, f] - (n[t, f, 0] * r0[0] + n[t, f, 1] * r0[1] + n[t, f, 2] * r0[2])) / dn
            if sf < best:
                best, bf = sf, f
    return best, bf


@njit(cache=True)
def _hit(r0, om, tri, q):
    """Distance from r0 to triangle q along om (Moller-Trumbore, edges included), or -1."""
    e1 = tri[q, 1] - tri[q, 0]
    e2 = tri[q, 2] - tri[q, 0]
    px = om[1] * e2[2] - om[2] * e2[1]
    py = om[2] * e2[0] - om[0] * e2[2]
    pz = om[0] * e2[1] - om[1] * e2[0]
    det = e1[0] * px + e1[1] * py + e1[2] * pz
    if abs(det) < 1e-300:
        return -1.0
    inv = 1.0 / det
    tv = r0 - tri[q, 0]
    u = (tv[0] * px + tv[1] * py + tv[2] * pz) * inv
    if u < -1e-9 or u > 1 + 1e-9:
        return -1.0
    qx = tv[1] * e1[2] - tv[2] * e1[1]
    qy = tv[2] * e1[0] - tv[0] * e1[2]
    qz = tv[0] * e1[1] - tv[1] * e1[0]
    v = (om[0] * qx + om[1] * qy + om[2] * qz) * inv
    if v < -1e-9 or u + v > 1 + 1e-9:
        return -1.0
    return (e2[0] * qx + e2[1] * qy + e2[2] * qz) * inv


@njit(cache=True)
def _reenter(r0, om, s0, smax, eps, lo, cs, nb, start, items, tri, tri_tet, tri_n):
    """(distance, tet) where a line that left the mesh at s0 next enters it before smax,
    or (-1, -1): a walk through the boundary buckets testing their triangles."""
    tmin, tmax = s0, smax
    for a in range(3):
        top = lo[a] + cs[a] * nb[a]
        if abs(om[a]) < 1e-300:
            x = r0[a] + s0 * om[a]
            if x < lo[a] or x > top:
                return -1.0, -1
        else:
            t1 = (lo[a] - r0[a]) / om[a]
            t2 = (top - r0[a]) / om[a]
            if t1 > t2:
                t1, t2 = t2, t1
            tmin = max(tmin, t1)
            tmax = min(tmax, t2)
    if tmin > tmax:
        return -1.0, -1
    idx = np.empty(3, np.int64)
    step = np.empty(3, np.int64)
    tnext = np.empty(3)
    tdel = np.empty(3)
    for a in range(3):
        x = r0[a] + tmin * om[a]
        idx[a] = min(max(int((x - lo[a]) / cs[a]), 0), nb[a] - 1)
        if om[a] > 0:
            step[a] = 1
            tnext[a] = (lo[a] + (idx[a] + 1) * cs[a] - r0[a]) / om[a]
            tdel[a] = cs[a] / om[a]
        elif om[a] < 0:
            step[a] = -1
            tnext[a] = (lo[a] + idx[a] * cs[a] - r0[a]) / om[a]
            tdel[a] = -cs[a] / om[a]
        else:
            step[a] = 0
            tnext[a] = 1e300
            tdel[a] = 1e300
    best, bt = 1e300, -1
    while True:
        c = (idx[2] * nb[1] + idx[1]) * nb[0] + idx[0]
        for k in range(start[c], start[c + 1]):
            q = items[k]
            if tri_n[q, 0] * om[0] + tri_n[q, 1] * om[1] + tri_n[q, 2] * om[2] >= 0.0:
                continue                                     # not entering its tet
            s = _hit(r0, om, tri, q)
            if s > s0 + eps and s < best:
                best, bt = s, tri_tet[q]
        a = 0
        if tnext[1] < tnext[a]:
            a = 1
        if tnext[2] < tnext[a]:
            a = 2
        if best <= tnext[a] + eps or tnext[a] > tmax:
            break
        idx[a] += step[a]
        if idx[a] < 0 or idx[a] >= nb[a]:
            break
        tnext[a] += tdel[a]
    if bt >= 0 and best <= smax:
        return best, bt
    return -1.0, -1


@njit(cache=True)
def _advance(t, s, e, f, r0, om, smax, eps, nbr, lo, cs, nb, start, items, tri, tri_tet,
             tri_n):
    """The next tet (or -1) and where the line enters it, after leaving t at e by face f."""
    nb_ = nbr[t, f]
    if nb_ >= 0:
        return nb_, max(s, e)
    return _reenter_t(r0, om, max(s, e), smax, eps, lo, cs, nb, start, items, tri, tri_tet,
                      tri_n)


@njit(cache=True)
def _reenter_t(r0, om, s0, smax, eps, lo, cs, nb, start, items, tri, tri_tet, tri_n):
    s, t = _reenter(r0, om, s0, smax, eps, lo, cs, nb, start, items, tri, tri_tet, tri_n)
    return t, s


@njit(parallel=True, cache=True)
def _lines(n, h, H, nbr, mat, cands, r0, tg, eps, lo, cs, nb, start, items, tri, tri_tet,
           tri_n, out):
    """out[p, m] = path length in material m on the line from r0 to tg[p]."""
    for ip in prange(tg.shape[0]):
        d = tg[ip] - r0
        dist = math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2])
        if dist == 0.0:
            continue
        om = d / dist
        t = _start(cands, n, h, H, r0, om)
        s = 0.0
        stuck = 0
        steps = 0
        while t >= 0 and s < dist and steps < 10_000_000:
            steps += 1
            e, f = _exit(t, r0, om, n, h)
            if f < 0:
                break
            stop = min(e, dist)
            if stop > s:
                out[ip, mat[t]] += stop - s
                stuck = 0
            else:
                stuck += 1
                if stuck > 64:                      # lost on an edge: give up this line
                    break
            if e >= dist:
                break
            t, s = _advance(t, s, e, f, r0, om, dist, eps, nbr, lo, cs, nb, start, items,
                            tri, tri_tet, tri_n)


@njit(parallel=True, cache=True)
def _burst(n, h, H, nbr, mat, cands, r0, dirs, rmax, near, eps, lo, cs, nb, start, items,
           tri, tri_tet, tri_n, nmat, offset, rec_t, rec_s, rec_l, rec_k, rec_p, fill):
    """Rays from r0 along dirs up to rmax, through the tets marked ``near`` (>= 0). Count
    (fill False: offset[k + 1] = crossings of ray k) or record each crossing: its tet's
    near index, where it enters, its length, the ray, and the path per material before it."""
    for k in prange(dirs.shape[0]):
        om = dirs[k]
        t = _start(cands, n, h, H, r0, om)
        s = 0.0
        pm = np.zeros(nmat)
        c = 0
        at = offset[k] if fill else 0
        stuck = 0
        steps = 0
        while t >= 0 and s < rmax and steps < 10_000_000:
            steps += 1
            e, f = _exit(t, r0, om, n, h)
            if f < 0:
                break
            stop = min(e, rmax)
            L = stop - s
            if L > 0.0:
                stuck = 0
                if near[t] >= 0:
                    if fill:
                        rec_t[at] = near[t]
                        rec_s[at] = s
                        rec_l[at] = L
                        rec_k[at] = k
                        for m in range(nmat):
                            rec_p[at, m] = pm[m]
                        at += 1
                    c += 1
                pm[mat[t]] += L
            else:
                stuck += 1
                if stuck > 64:
                    break
            if e >= rmax:
                break
            t, s = _advance(t, s, e, f, r0, om, rmax, eps, nbr, lo, cs, nb, start, items,
                            tri, tri_tet, tri_n)
        if not fill:
            offset[k + 1] = c


@njit(cache=True)
def _e01(sig, L):
    """int_0^L exp(-sig t) dt and int_0^L t exp(-sig t) dt."""
    x = sig * L
    if x < 1e-3:
        return (L * (1.0 - x / 2 + x * x / 6 - x * x * x / 24),
                L * L * (0.5 - x / 3 + x * x / 8 - x * x * x / 30))
    ex = math.exp(-x)
    return (1.0 - ex) / sig, (1.0 - ex * (1.0 + x)) / (sig * sig)


@njit(parallel=True, cache=True)
def _gather(order, first, rec_t, rec_s, rec_l, rec_k, rec_p, tets, n, h, H, mat, sig, r0,
            dirs, w, Y, out):
    """out[g, lm, j, i] = sum over the crossings of near tet j of
    w_k Y_lm(k) int exp(-tau_g) lambda_i ds (the source strength and 4 pi left out)."""
    G = sig.shape[1]
    nm = Y.shape[1]
    nmat = sig.shape[0]
    for j in prange(first.size - 1):
        t = tets[j]
        m = mat[t]
        for q in range(first[j], first[j + 1]):
            r = order[q]
            k = rec_k[r]
            sa, L = rec_s[r], rec_l[r]
            om = dirs[k]
            lam = np.empty(4)
            slope = np.empty(4)
            for i in range(4):
                dn = n[t, i, 0] * om[0] + n[t, i, 1] * om[1] + n[t, i, 2] * om[2]
                lam[i] = (h[t, i] - (n[t, i, 0] * r0[0] + n[t, i, 1] * r0[1]
                                     + n[t, i, 2] * r0[2]) - sa * dn) / H[t, i]
                slope[i] = -dn / H[t, i]
            for g in range(G):
                tau = 0.0
                for mm in range(nmat):
                    tau += rec_p[r, mm] * sig[mm, g]
                a = math.exp(-tau) * w[k]
                e0, e1 = _e01(sig[m, g], L)
                for i in range(4):
                    v = a * (lam[i] * e0 + slope[i] * e1)
                    for lm in range(nm):
                        out[g, lm, j, i] += v * Y[k, lm]


def _sphere(n_polar: int):
    """Gauss in mu x 2 n equally spaced azimuths; weights sum to 4 pi."""
    mu, wm = np.polynomial.legendre.leggauss(n_polar)
    na = 2 * n_polar
    ph = (np.arange(na) + 0.5) * 2 * math.pi / na
    M, P = np.meshgrid(mu, ph, indexing="ij")
    s = np.sqrt(1 - M ** 2)
    d = np.stack([s * np.cos(P), s * np.sin(P), M], -1).reshape(-1, 3)
    return np.ascontiguousarray(d), np.repeat(wm, na) * 2 * math.pi / na


# ------------------------------------------------------------------ the loads
def _near(tr: Tracer, r0, near: float, start) -> np.ndarray:
    """Tets integrated by rays from the point: centroid within ``near`` of their size,
    and every tet holding the point."""
    d = np.linalg.norm(tr.centers - r0, axis=1)
    sel = d < near * tr.diam
    sel[start] = True
    return np.flatnonzero(sel)


def _near_loads(tr: Tracer, xs, r0, L: int, tets, start, n_polar: int) -> np.ndarray:
    """(G, nm, len(tets), 4): w Y int exp(-tau) lambda ds summed over rays (no S / 4 pi)."""
    dirs, w = _sphere(n_polar)
    Y, _ = harmonics(L, dirs)
    Y = np.ascontiguousarray(Y)
    near = np.full(tr.nbr.shape[0], -1, np.int64)
    near[tets] = np.arange(tets.size)
    d = np.linalg.norm(tr.centers[tets] - r0, axis=1)
    rmax = float((d + tr.diam[tets]).max()) * 1.001
    sig = np.ascontiguousarray(np.maximum(xs.sigma_t, 0.0))
    M = sig.shape[0]
    offset = np.zeros(dirs.shape[0] + 1, np.int64)
    dummy_i = np.zeros(1, np.int64)
    dummy_f = np.zeros(1)
    args = (tr.n, tr.h, tr.H, tr.nbr, tr.mat, start, r0, dirs, rmax, near, tr.eps, tr.blo,
            tr.bcs, tr.bn, tr.bstart, tr.bitems, tr.tri, tr.tri_tet, tr.tri_n, M)
    _burst(*args, offset, dummy_i, dummy_f, dummy_f, dummy_i, np.zeros((1, M)), False)
    offset = np.cumsum(offset)
    nrec = int(offset[-1])
    rec_t = np.empty(nrec, np.int64)
    rec_s = np.empty(nrec)
    rec_l = np.empty(nrec)
    rec_k = np.empty(nrec, np.int64)
    rec_p = np.empty((nrec, M))
    _burst(*args, offset, rec_t, rec_s, rec_l, rec_k, rec_p, True)
    order = np.argsort(rec_t, kind="stable")
    first = np.searchsorted(rec_t[order], np.arange(tets.size + 1))
    out = np.zeros((xs.G, Y.shape[1], tets.size, 4))
    _gather(order, first, rec_t, rec_s, rec_l, rec_k, rec_p, tets, tr.n, tr.h, tr.H, tr.mat,
            sig, r0, dirs, w, Y, out)
    return out


def _far_loads(tr: Tracer, xs, r0, L: int, tets) -> np.ndarray:
    """(G, nm, len(tets), 4): the 4-point rule of phi_u Y lambda_i (per unit strength,
    times 4 pi: the same scale as the near loads)."""
    corners = tr.points[tr.tets[tets]]                         # (nt, 4, 3)
    # point q of the rule: weight _QA on corner q, _QB on the others
    Q = _QB * corners.sum(1)[:, None, :] + (_QA - _QB) * corners  # (nt, 4, 3)
    pts = Q.reshape(-1, 3)
    paths = np.zeros((pts.shape[0], xs.M))
    for a in range(0, pts.shape[0], CHUNK):
        paths[a:a + CHUNK] = tr.lines(r0, pts[a:a + CHUNK], xs.M)
    v = pts - r0
    dist = np.linalg.norm(v, axis=1)
    Y, _ = harmonics(L, v / np.maximum(dist, 1e-300)[:, None])  # (np, nm)
    V = tr.volume[tets]
    out = np.zeros((xs.G, Y.shape[1], len(tets), 4))
    for g in range(xs.G):
        f = np.exp(-paths @ xs.sigma_t[:, g]) / np.maximum(dist, 1e-300) ** 2
        fq = (f[:, None] * Y).reshape(len(tets), 4, -1)       # (nt, q, nm)
        tot = fq.sum(1)                                        # (nt, nm)
        # int f Y lambda_i ~ V/4 sum_q f_q Y_q lambda_i(q), lambda_i(q) = QB + (QA-QB) d_iq
        out[g] = (V[:, None, None] / 4 * (_QB * tot[:, :, None]
                                          + (_QA - _QB) * fq.transpose(0, 2, 1))).transpose(1, 0, 2)
    return out


def loads(mesh, xs, r0, strength, L: int = 0, near: float = 3.0, n_polar: int = 160):
    """(G, nm, nt, 4): int phi_u Y_lm lambda_i dV for each tet of an isotropic point source
    of ``strength[g]`` at r0. Rays from the point for the near tets, a 4-point rule for
    the rest."""
    tr = tracer(mesh)
    r0 = np.asarray(r0, float)
    S = np.asarray(strength, float)
    start = tr.holding(r0)
    if not start.size:
        raise ValueError(f"the point source at {tuple(r0)} is outside the mesh")
    tets = _near(tr, r0, near, start)
    nt = mesh.ncell
    nm = (L + 1) ** 2
    out = np.zeros((xs.G, nm, nt, 4))
    out[:, :, tets] = _near_loads(tr, xs, r0, L, tets, start, n_polar)
    far = np.setdiff1d(np.arange(nt), tets)
    for a in range(0, far.size, CHUNK // 4):
        f = far[a:a + CHUNK // 4]
        out[:, :, f] = _far_loads(tr, xs, r0, L, f)
    out *= (S / FOUR_PI)[:, None, None, None]
    return out


# ------------------------------------------------------------------ to the solver
def nodal(U, volume, scheme: str):
    """Loads (G, nm, nt, 4) to the source the scheme takes: (G, nm, nt, nodes) values
    whose linear function has those loads. "ld": the consistent mass matrix
    V/20 (1 + delta_ij) inverted, S = 20/V (b - sum b / 5); where that gives the scalar
    source a negative corner (a steep 1/r^2 across a tet), its variation about the tet's
    mean is scaled down just enough to make that corner zero (total and mean kept; the
    lumped values are the same with the variation scaled by 1/5, so this stays closer to
    the loads). "lumped": S = 4 b / V. "step": the average, sum b / V."""
    V = volume[None, None, :, None]
    if scheme == "step":
        return U.sum(3, keepdims=True) / V
    if scheme == "lumped":
        return 4.0 * U / V
    S = 20.0 / V * (U - U.sum(3, keepdims=True) / 5.0)
    mean = S.mean(3, keepdims=True)
    a0, m0 = mean[:, :1], S[:, :1].min(3, keepdims=True)
    theta = np.where(m0 < 0, a0 / np.where(m0 < 0, a0 - m0, 1.0), 1.0)
    return mean + theta * (S - mean)


def first_collision(mesh, xs, points, strengths, pn=None, adjoint: bool = False,
                    scheme=None, near: float = 3.0, n_polar: int = 160):
    """(moments (G, nm, nt * nodes), uncollided (G, nt)) for point sources on a TetMesh,
    as ``fcs.first_collision`` gives them on a grid."""
    points = np.atleast_2d(np.asarray(points, float))
    strengths = np.atleast_2d(np.asarray(strengths, float))
    scheme = scheme or mesh.default_scheme
    nodes = 1 if scheme == "step" else 4
    L = xs.L if pn is None else min(pn, xs.L)
    T = xs.transfer()[:, :L + 1]
    if adjoint:
        T = T.transpose(0, 1, 3, 2)
    _, ls = harmonics(L, np.array([[0.0, 0.0, 1.0]]))
    nm = (L + 1) ** 2
    nt = mesh.ncell
    U = np.zeros((xs.G, nm, nt, 4))
    for r0, S in zip(points, strengths):
        U += loads(mesh, xs, r0, S, L, near, n_polar)
    unc = U[:, 0].sum(2) / mesh.volume[None, :]
    S = nodal(U, mesh.volume, scheme)                          # (G, nm, nt, nodes)
    mom = np.zeros((xs.G, nm, nt, nodes))
    for m in range(xs.M):
        c = np.flatnonzero(mesh.mat == m)
        if not c.size:
            continue
        for gf in range(xs.G):
            if not S[gf][:, c].any():
                continue
            for gt in range(xs.G):
                t = T[m, :, gf, gt]                            # (L + 1,)
                if t.any():
                    mom[gt][:, c] += t[ls][:, None, None] * S[gf][:, c]
    return mom.reshape(xs.G, nm, nt * nodes), unc


def uncollided(mesh, xs, point, strength, near: float = 3.0, n_polar: int = 160):
    """(G, nt) cell-average uncollided flux of an isotropic point source."""
    U = loads(mesh, xs, point, strength, 0, near, n_polar)
    return U[:, 0].sum(2) / mesh.volume[None, :]


def direct(mesh, xs, source_point, strength, detector_point):
    """(G,) uncollided flux at a point from an isotropic point source (one line)."""
    r0, r1 = np.asarray(source_point, float), np.asarray(detector_point, float)
    d = float(np.linalg.norm(r1 - r0))
    if d == 0.0:
        raise ValueError("the detector sits on the source point")
    paths = tracer(mesh).lines(r0, r1[None], xs.M)
    return np.asarray(strength, float) * np.exp(-paths[0] @ xs.sigma_t) / (FOUR_PI * d * d)
