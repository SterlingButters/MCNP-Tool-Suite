"""Regular (Cartesian, non-uniform) grids and their transport sweeps.

Three cell schemes, all conservative:

    "sc"    step characteristic (the default): flat source in the cell, flat flux on each
            incoming face, the streaming solved exactly along the direction. Positive for
            positive sources, linear, first order. What Denovo / ADVANTG use by default.
    "dd"    diamond difference: second order, can go negative in thick cells
            (``fixup=True`` sets negative outgoing fluxes to zero, which makes the sweep
            non-linear: use it with source iteration only).
    "step"  upwind: positive, first order, the most diffusive.

A sweep takes the source moments Q[lm, cell] of one group and returns the flux moments
phi[lm, cell] plus the flow through the six faces. Boundaries are vacuum, an isotropic
incoming flux, or reflecting. A dimension with one cell and both faces reflecting has no
streaming at all, which gives exact 1-D and 2-D problems from the 3-D code.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np
from numba import get_num_threads, njit, prange

SCHEMES = {"step": 0, "dd": 1, "sc": 2}
FACES = ("x-", "x+", "y-", "y+", "z-", "z+")
_NO_PLANES = [np.full(1, -1, np.int64)] * 3


@njit(cache=True)
def _fk(tau):
    """F_k(tau) = int_0^1 t^k exp(-tau t) dt, k = 0 .. 3."""
    if tau < 0.7:
        f0 = f1 = f2 = f3 = 0.0
        term = 1.0
        for j in range(15):
            f0 += term / (j + 1)
            f1 += term / (j + 2)
            f2 += term / (j + 3)
            f3 += term / (j + 4)
            term *= -tau / (j + 1)
        return f0, f1, f2, f3
    e = math.exp(-tau)
    f0 = (1.0 - e) / tau
    f1 = (f0 - e) / tau
    f2 = (2.0 * f1 - e) / tau
    f3 = (3.0 * f2 - e) / tau
    return f0, f1, f2, f3


@njit(cache=True)
def sc_cell(ia, ib, ic, sig, q, px, py, pz):
    """Step characteristic in one cell. ia = |mu|/dx etc. (0 for a direction with no
    component there), incoming face fluxes px, py, pz, source q (per steradian), total
    cross section sig. Returns the cell average and the three outgoing face averages.

    With u the distance back along the ray, the chance that a point of the cell is more
    than u from every incoming face is P(u) = (1 - ia u)(1 - ib u)(1 - ic u) up to
    m = 1/max(ia, ib, ic); the face and source contributions are integrals of
    exp(-sig u) against P and its derivative."""
    mx = max(ia, max(ib, ic))
    if mx <= 0.0:                       # no streaming at all: the infinite medium
        return (q / sig if sig > 0.0 else 0.0), px, py, pz
    m = 1.0 / mx
    al, be, ga = ia * m, ib * m, ic * m
    tau = sig * m
    f0, f1, f2, f3 = _fk(tau)
    e1, e2, e3 = al + be + ga, al * be + al * ga + be * ga, al * be * ga
    gx = f0 - (be + ga) * f1 + be * ga * f2
    gy = f0 - (al + ga) * f1 + al * ga * f2
    gz = f0 - (al + be) * f1 + al * be * f2
    pbar = al * gx * px + be * gy * py + ga * gz * pz \
        + q * m * (f0 - e1 * f1 + e2 * f2 - e3 * f3)
    ex = math.exp(-tau)
    ox = be * (f0 - ga * f1) * py + ga * (f0 - be * f1) * pz + q * m * gx
    oy = al * (f0 - ga * f1) * px + ga * (f0 - al * f1) * pz + q * m * gy
    oz = al * (f0 - be * f1) * px + be * (f0 - al * f1) * py + q * m * gz
    if ia >= mx:
        ox += (1.0 - be) * (1.0 - ga) * ex * px
    if ib >= mx:
        oy += (1.0 - al) * (1.0 - ga) * ex * py
    if ic >= mx:
        oz += (1.0 - al) * (1.0 - be) * ex * pz
    return pbar, ox, oy, oz


@njit(cache=True)
def dd_cell(ia, ib, ic, sig, q, px, py, pz, fixup):
    """Diamond difference, with the set-to-zero fixup if asked."""
    wx = wy = wz = 2.0
    for _ in range(4):
        pbar = (q + wx * ia * px + wy * ib * py + wz * ic * pz) \
            / (sig + wx * ia + wy * ib + wz * ic)
        ox = 2.0 * pbar - px if wx == 2.0 else 0.0
        oy = 2.0 * pbar - py if wy == 2.0 else 0.0
        oz = 2.0 * pbar - pz if wz == 2.0 else 0.0
        if not fixup:
            break
        again = False
        if ox < 0.0 and ia > 0.0:
            wx = 1.0
            again = True
        if oy < 0.0 and ib > 0.0:
            wy = 1.0
            again = True
        if oz < 0.0 and ic > 0.0:
            wz = 1.0
            again = True
        if not again:
            break
    return pbar, ox, oy, oz


@njit(cache=True)
def _sweep_angle(scheme, fixup, nx, ny, nz, dx, dy, dz, sig, Q, coef, om, n, bval, refl,
                 active, mirror, Rx, Ry, Rz, psibar, flow, wn, ipx, ipy, ipz, PX, PY, PZ):
    """One direction through the grid. ``flow[0:6]`` = outflow through the six faces,
    ``flow[6:12]`` = inflow (per unit weight).

    Surface tallies: ``ipx[i]`` is the slot of node plane x[i] (-1: not tallied); the flux
    crossing it is added to ``PX[slot, sign, quantity, face]`` with the direction's weight
    ``wn``: sign 0 for directions going up the axis, 1 for down; quantity 0 = the current
    |mu| psi A, 1 = psi A (the surface flux times the area). The same for y and z."""
    nm = Q.shape[0]
    ax = abs(om[0]) if active[0] else 0.0
    ay = abs(om[1]) if active[1] else 0.0
    az = abs(om[2]) if active[2] else 0.0
    px_pos, py_pos, pz_pos = om[0] > 0.0, om[1] > 0.0, om[2] > 0.0
    fin_x = 0 if px_pos else 1          # incoming face index within the dimension
    fin_y = 0 if py_pos else 1
    fin_z = 0 if pz_pos else 1
    tally = PX.shape[0] + PY.shape[0] + PZ.shape[0] > 0
    fx = np.empty(ny * nz)
    fy = np.empty(nx * nz)
    fz = np.empty(nx * ny)
    for i in range(12):
        flow[i] = 0.0
    # incoming boundary values
    for k in range(nz):
        for j in range(ny):
            if refl[fin_x] and ax > 0.0:
                fx[k * ny + j] = Rx[fin_x, mirror[n, 0], k * ny + j]
            else:
                fx[k * ny + j] = bval[fin_x]
                flow[6 + fin_x] += ax * bval[fin_x] * dy[j] * dz[k]
    for k in range(nz):
        for i in range(nx):
            if refl[2 + fin_y] and ay > 0.0:
                fy[k * nx + i] = Ry[fin_y, mirror[n, 1], k * nx + i]
            else:
                fy[k * nx + i] = bval[2 + fin_y]
                flow[8 + fin_y] += ay * bval[2 + fin_y] * dx[i] * dz[k]
    for j in range(ny):
        for i in range(nx):
            if refl[4 + fin_z] and az > 0.0:
                fz[j * nx + i] = Rz[fin_z, mirror[n, 2], j * nx + i]
            else:
                fz[j * nx + i] = bval[4 + fin_z]
                flow[10 + fin_z] += az * bval[4 + fin_z] * dx[i] * dy[j]
    for kk in range(nz):
        k = kk if pz_pos else nz - 1 - kk
        ic = az / dz[k]
        for jj in range(ny):
            j = jj if py_pos else ny - 1 - jj
            ib = ay / dy[j]
            for ii in range(nx):
                i = ii if px_pos else nx - 1 - ii
                ia = ax / dx[i]
                c = (k * ny + j) * nx + i
                q = 0.0
                for lm in range(nm):
                    q += coef[lm] * Q[lm, c]
                a, b, d = fx[k * ny + j], fy[k * nx + i], fz[j * nx + i]
                if scheme == 2:
                    pb, ox, oy, oz = sc_cell(ia, ib, ic, sig[c], q, a, b, d)
                elif scheme == 1:
                    pb, ox, oy, oz = dd_cell(ia, ib, ic, sig[c], q, a, b, d, fixup)
                else:
                    pb = (q + ia * a + ib * b + ic * d) / (sig[c] + ia + ib + ic)
                    ox = oy = oz = pb
                psibar[c] = pb
                if tally:
                    if ia > 0.0:
                        f = k * ny + j
                        ar = wn * dy[j] * dz[k]
                        if ii == 0:                     # what came in through the boundary
                            sl = ipx[i if px_pos else i + 1]
                            if sl >= 0:
                                PX[sl, fin_x, 0, f] += ax * a * ar
                                PX[sl, fin_x, 1, f] += a * ar
                        sl = ipx[i + 1 if px_pos else i]
                        if sl >= 0:
                            PX[sl, fin_x, 0, f] += ax * ox * ar
                            PX[sl, fin_x, 1, f] += ox * ar
                    if ib > 0.0:
                        f = k * nx + i
                        ar = wn * dx[i] * dz[k]
                        if jj == 0:
                            sl = ipy[j if py_pos else j + 1]
                            if sl >= 0:
                                PY[sl, fin_y, 0, f] += ay * b * ar
                                PY[sl, fin_y, 1, f] += b * ar
                        sl = ipy[j + 1 if py_pos else j]
                        if sl >= 0:
                            PY[sl, fin_y, 0, f] += ay * oy * ar
                            PY[sl, fin_y, 1, f] += oy * ar
                    if ic > 0.0:
                        f = j * nx + i
                        ar = wn * dx[i] * dy[j]
                        if kk == 0:
                            sl = ipz[k if pz_pos else k + 1]
                            if sl >= 0:
                                PZ[sl, fin_z, 0, f] += az * d * ar
                                PZ[sl, fin_z, 1, f] += d * ar
                        sl = ipz[k + 1 if pz_pos else k]
                        if sl >= 0:
                            PZ[sl, fin_z, 0, f] += az * oz * ar
                            PZ[sl, fin_z, 1, f] += oz * ar
                if ia > 0.0:
                    fx[k * ny + j] = ox
                if ib > 0.0:
                    fy[k * nx + i] = oy
                if ic > 0.0:
                    fz[j * nx + i] = oz
    # outgoing boundaries: tally, and keep for the mirror direction where reflecting
    fo = 1 - fin_x
    for k in range(nz):
        for j in range(ny):
            if refl[fo]:
                if ax > 0.0:
                    Rx[fo, n, k * ny + j] = fx[k * ny + j]
            else:
                flow[fo] += ax * fx[k * ny + j] * dy[j] * dz[k]
    fo = 1 - fin_y
    for k in range(nz):
        for i in range(nx):
            if refl[2 + fo]:
                if ay > 0.0:
                    Ry[fo, n, k * nx + i] = fy[k * nx + i]
            else:
                flow[2 + fo] += ay * fy[k * nx + i] * dx[i] * dz[k]
    fo = 1 - fin_z
    for j in range(ny):
        for i in range(nx):
            if refl[4 + fo]:
                if az > 0.0:
                    Rz[fo, n, j * nx + i] = fz[j * nx + i]
            else:
                flow[4 + fo] += az * fz[j * nx + i] * dx[i] * dy[j]


@njit(parallel=True, cache=True)
def _sweep(scheme, fixup, nx, ny, nz, dx, dy, dz, sig, Q, m2d, d2m, dirs, order, stage_ptr,
           bval, refl, active, mirror, Rx, Ry, Rz, phi, flows, nbatch, w, ipx, ipy, ipz,
           PX, PY, PZ):
    nm, nc = Q.shape
    phi[:, :] = 0.0
    psib = np.empty((nbatch, nc))
    for s in range(stage_ptr.size - 1):
        lo, hi = stage_ptr[s], stage_ptr[s + 1]
        b0 = lo
        while b0 < hi:
            nb = min(nbatch, hi - b0)
            for ib in prange(nb):
                n = order[b0 + ib]
                _sweep_angle(scheme, fixup, nx, ny, nz, dx, dy, dz, sig, Q, m2d[n], dirs[n],
                             n, bval, refl, active, mirror, Rx, Ry, Rz, psib[ib], flows[n],
                             w[n], ipx, ipy, ipz, PX[ib], PY[ib], PZ[ib])
            for c in prange(nc):
                for ib in range(nb):
                    n = order[b0 + ib]
                    p = psib[ib, c]
                    for lm in range(nm):
                        phi[lm, c] += d2m[lm, n] * p
            b0 += nb


@dataclass
class Grid:
    """A Cartesian grid: cell edges along x, y, z (cm) and a material index per cell
    (``mat[k, j, i]``, or flat with x fastest). ``bc``: six of "vacuum" / "reflect" for
    x-, x+, y-, y+, z-, z+."""
    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    mat: Optional[np.ndarray] = None
    bc: Sequence[str] = ("vacuum",) * 6

    kind = "grid"
    nodes = 1                                   # unknowns per cell
    default_scheme = "sc"

    def __post_init__(self):
        self.x, self.y, self.z = (np.ascontiguousarray(a, float) for a in (self.x, self.y, self.z))
        self.nx, self.ny, self.nz = self.x.size - 1, self.y.size - 1, self.z.size - 1
        self.dx, self.dy, self.dz = np.diff(self.x), np.diff(self.y), np.diff(self.z)
        if min(self.dx.min(), self.dy.min(), self.dz.min()) <= 0:
            raise ValueError("cell edges must increase")
        self.ncell = self.nx * self.ny * self.nz
        m = np.zeros(self.ncell, np.int64) if self.mat is None else np.asarray(self.mat)
        self.mat = np.ascontiguousarray(m.reshape(-1), np.int64)
        if self.mat.size != self.ncell:
            raise ValueError(f"mat has {self.mat.size} entries for {self.ncell} cells")
        self.bc = tuple(self.bc)
        if len(self.bc) != 6 or any(b not in ("vacuum", "reflect") for b in self.bc):
            raise ValueError('bc: six of "vacuum" / "reflect"')
        self.refl = np.array([b == "reflect" for b in self.bc])
        n = (self.nx, self.ny, self.nz)
        # one cell between two mirrors: no streaming in that dimension
        self.active = np.array([not (n[d] == 1 and self.refl[2 * d] and self.refl[2 * d + 1])
                                for d in range(3)])
        self.volume = (self.dz[:, None, None] * self.dy[None, :, None]
                       * self.dx[None, None, :]).reshape(-1)
        self.shape = (self.nz, self.ny, self.nx)
        self._setup = {}

    def refined(self, k: int = 2) -> "Grid":
        """The same grid with every cell cut into k x k x k (dimensions with one cell
        between mirrors are left alone). ``parent`` maps each new cell to its old one."""
        def cut(e, keep):
            if keep:
                return e
            t = np.linspace(0, 1, k + 1)[:-1]
            return np.concatenate([(e[:-1, None] + np.diff(e)[:, None] * t).ravel(), e[-1:]])
        x, y, z = (cut(e, not self.active[d]) for d, e in enumerate((self.x, self.y, self.z)))
        f = [1 if not self.active[d] else k for d in range(3)]
        K, J, I = np.meshgrid(np.arange(z.size - 1) // f[2], np.arange(y.size - 1) // f[1],
                              np.arange(x.size - 1) // f[0], indexing="ij")
        parent = ((K * self.ny + J) * self.nx + I).ravel()
        g = Grid(x, y, z, self.mat[parent], self.bc)
        g.parent = parent
        return g

    @property
    def centers(self):
        cx, cy, cz = (0.5 * (a[1:] + a[:-1]) for a in (self.x, self.y, self.z))
        Z, Y, X = np.meshgrid(cz, cy, cx, indexing="ij")
        return np.stack([X.ravel(), Y.ravel(), Z.ravel()], 1)

    @property
    def face_area(self):
        """Area of the six boundary faces."""
        lx, ly, lz = self.x[-1] - self.x[0], self.y[-1] - self.y[0], self.z[-1] - self.z[0]
        return np.array([ly * lz, ly * lz, lx * lz, lx * lz, lx * ly, lx * ly])

    def weights(self):
        """Integration weights of the unknowns (cm^3), shaped like one flux moment."""
        return self.volume

    def cell_average(self, phi):
        return phi

    def cell_index(self, p) -> int:
        """Flat index of the cell holding point p, -1 outside."""
        i = np.searchsorted(self.x, p[0], "right") - 1
        j = np.searchsorted(self.y, p[1], "right") - 1
        k = np.searchsorted(self.z, p[2], "right") - 1
        if not (0 <= i < self.nx and 0 <= j < self.ny and 0 <= k < self.nz):
            return -1
        return int((k * self.ny + j) * self.nx + i)

    # ------------------------------------------------------------------ sweeping
    def prepare(self, quad, L: int, scheme: str = "sc", fixup: bool = False):
        """Everything a sweep needs for this quadrature and scattering order."""
        from . import parallel
        key = (id(quad), L, scheme, fixup, parallel.key())
        if key in self._setup:
            return self._setup[key]
        if scheme not in SCHEMES:
            raise ValueError(f"grid schemes: {sorted(SCHEMES)}")
        m2d, d2m, ls = quad.moments(L)
        mirror = quad.mirror()
        live = [d for d in range(3) if self.active[d] and (self.refl[2 * d] or self.refl[2 * d + 1])]
        if live and (mirror[:, live] < 0).any():
            raise ValueError(f"{quad.name} has no mirror directions: no reflecting boundaries")
        # a direction can be swept once the mirror directions it reads have been: stage =
        # how many of its inflow faces reflect (faces that mirror each other are lagged)
        self.lagged = any(self.active[d] and self.refl[2 * d] and self.refl[2 * d + 1]
                          for d in range(3))
        stage = np.zeros(quad.n, np.int64)
        for d in range(3):
            if not self.active[d] or (self.refl[2 * d] and self.refl[2 * d + 1]):
                continue
            pos = quad.dirs[:, d] > 0
            stage += np.where(pos, self.refl[2 * d], self.refl[2 * d + 1]) & (quad.dirs[:, d] != 0)
        order = np.argsort(stage, kind="stable")
        ptr = np.concatenate([[0], np.cumsum(np.bincount(stage, minlength=stage.max() + 1))])
        if parallel.size() > 1:
            # this rank's share of the directions (a mirror family stays together), in the
            # same stage order
            mine = parallel.share(parallel.families(mirror, live))
            order = order[mine[order]]
            ptr = np.concatenate([[0], np.cumsum(np.bincount(stage[order],
                                                             minlength=stage.max() + 1))])

        def store(d, n_face):
            on = self.active[d] and (self.refl[2 * d] or self.refl[2 * d + 1])
            return np.zeros((2, quad.n, n_face) if on else (2, 1, 1))

        s = dict(m2d=m2d, d2m=d2m, ls=ls, nm=len(ls), mirror=np.maximum(mirror, 0),
                 order=order.astype(np.int64), ptr=ptr.astype(np.int64),
                 Rx=store(0, self.ny * self.nz), Ry=store(1, self.nx * self.nz),
                 Rz=store(2, self.nx * self.ny), scheme=SCHEMES[scheme], fixup=fixup,
                 quad=quad, linear=not (scheme == "dd" and fixup))
        self._setup[key] = s
        return s

    def plane_setup(self, planes):
        """Slots for surface tallies on node planes: planes = [(axis, node index), ...]
        with axis 0 / 1 / 2 for x / y / z. Hand the result to ``sweep(planes=...)``; the
        tallies of that sweep are then in its "data": one (2, 2, faces) array per plane,
        [direction up / down the axis, current / flux x area, face cell]."""
        n = (self.nx, self.ny, self.nz)
        ip = [np.full(n[a] + 1, -1, np.int64) for a in range(3)]
        slot = []
        for a, i in planes:
            if not 0 <= i <= n[a]:
                raise ValueError(f"no node plane {i} along axis {a}")
            if ip[a][i] < 0:
                ip[a][i] = (ip[a] >= 0).sum()
            slot.append((a, int(ip[a][i])))
        return dict(ip=ip, slot=slot, count=[int((v >= 0).sum()) for v in ip], data=None,
                    faces=(self.ny * self.nz, self.nx * self.nz, self.nx * self.ny))

    def sweep(self, setup, sig, Q, bval=None, planes=None, directions=False):
        """Flux moments for source moments Q[lm, cell] and total cross section sig[cell].
        ``bval``: isotropic incoming angular flux on the six faces (None: none). Returns
        (phi[lm, cell], outflow[6], inflow[6]) with the flows per second. ``planes``: a
        ``plane_setup`` to fill with this sweep's surface tallies. ``directions``: also
        return each direction's flows (n, 12), outflow then inflow per face, each
        integral of |Omega.n| psi dA (not yet weighted by the direction's weight)."""
        q = setup["quad"]
        phi = np.empty_like(Q)
        flows = np.zeros((q.n, 12))
        b = np.zeros(6) if bval is None else np.ascontiguousarray(bval, float)
        nb = max(1, get_num_threads())
        if planes is None:
            ip, P = _NO_PLANES, [np.zeros((nb, 0, 2, 2, 1))] * 3
        else:
            ip = planes["ip"]
            P = [np.zeros((nb, planes["count"][a], 2, 2, planes["faces"][a])) for a in range(3)]
        _sweep(setup["scheme"], setup["fixup"], self.nx, self.ny, self.nz, self.dx, self.dy,
               self.dz, sig, Q, setup["m2d"], setup["d2m"], q.dirs, setup["order"],
               setup["ptr"], b, self.refl, self.active, setup["mirror"], setup["Rx"],
               setup["Ry"], setup["Rz"], phi, flows, nb, q.w, ip[0], ip[1], ip[2],
               P[0], P[1], P[2])
        from . import parallel
        if planes is not None:
            tot = [p.sum(0) for p in P]
            parallel.allreduce(*tot)
            planes["data"] = [tot[a][s] for a, s in planes["slot"]]
        tot = (q.w[:, None] * flows).sum(0)
        parallel.allreduce(phi, tot)                     # (the other ranks' directions)
        if directions:
            parallel.allreduce(flows)
            return phi, tot[:6], tot[6:], flows
        return phi, tot[:6], tot[6:]

    def boundary_faces(self):
        return FACES
