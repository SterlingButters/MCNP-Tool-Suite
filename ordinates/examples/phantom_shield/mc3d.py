"""A multigroup Monte Carlo on a 3-D grid, independent of the S_N code: isotropic
scattering, vacuum outside, point source; optional mesh weight windows (split / roulette at
collisions and cell crossings) with an energy-biased source; implicit capture or analog.

Tallies, per batch:
  mesh   (G, cells)       track length x weight in every cell (flux x volume)
  boxes  (B, G)           track length x weight in boxes of cells (flux x volume)
  planes (P, K + 1, G)    for crossings of a patch of a node plane in one direction:
                          sum of w * Tk(g, |mu|) / area for K tables, and sum of w / area
"""
import math
import time

import numpy as np
from numba import njit, prange

BANK = 20000


@njit(cache=True)
def _cell(e, v):
    n = e.size - 1
    i = np.searchsorted(e, v, side="right") - 1
    return min(max(i, 0), n - 1)


@njit(cache=True)
def _interp(xg, yg, x):
    n = xg.size
    if x <= xg[0]:
        return yg[0] * x / xg[0] if xg[0] > 0 else yg[0]
    if x >= xg[n - 1]:
        return yg[n - 1]
    k = np.searchsorted(xg, x) - 1
    t = (x - xg[k]) / (xg[k + 1] - xg[k])
    return yg[k] * (1 - t) + yg[k + 1] * t


@njit(cache=True)
def _iso():
    mu = 2.0 * np.random.random() - 1.0
    ph = 2.0 * math.pi * np.random.random()
    s = math.sqrt(max(0.0, 1.0 - mu * mu))
    return s * math.cos(ph), s * math.sin(ph), mu


@njit(parallel=True, cache=True)
def _run(x, y, z, mat, st, sst, sscum, r0, r1, refl, psrc, wsrc, wl, ratio, implicit, wcut,
         do_mesh, boxlo, boxhi, tagmat, tagaxis, out_boxt, pl_axis, pl_node, pl_sign, pl_lo, pl_hi, pl_area, mugrid, Ttab,
         nhist, seed, out_mesh, out_box, out_pl, counts):
    nx, ny, nz = x.size - 1, y.size - 1, z.size - 1
    G = st.shape[1]
    nb = out_box.shape[1]
    npl = pl_axis.size
    K = Ttab.shape[1]
    use_ww = wl.shape[0] > 0
    nbatch = out_pl.shape[0]
    cs = np.cumsum(psrc)
    for b in prange(nbatch):
        np.random.seed(seed + 104729 * b)
        bp = np.zeros((BANK, 3))
        bu = np.zeros((BANK, 3))
        bg = np.zeros(BANK, np.int64)
        bw = np.zeros(BANK)
        bc = np.zeros((BANK, 3), np.int64)
        bt = np.zeros(BANK, np.int64)
        ba = np.zeros(BANK, np.int64)
        NA = out_boxt.shape[3]
        ncol = 0
        nsplit = 0
        for h in range(nhist):
            # birth
            g = np.searchsorted(cs, np.random.random() * cs[-1])
            g = min(g, G - 1)
            nbank = 0
            sx = r0[0] + (r1[0] - r0[0]) * np.random.random()
            sy = r0[1] + (r1[1] - r0[1]) * np.random.random()
            sz = r0[2] + (r1[2] - r0[2]) * np.random.random()
            bp[0, 0], bp[0, 1], bp[0, 2] = sx, sy, sz
            ux, uy, uz = _iso()
            bu[0, 0], bu[0, 1], bu[0, 2] = ux, uy, uz
            bg[0] = g
            bw[0] = wsrc[g]
            bc[0, 0] = _cell(x, sx)
            bc[0, 1] = _cell(y, sy)
            bc[0, 2] = _cell(z, sz)
            bt[0] = -1
            ba[0] = 0
            nbank = 1
            while nbank > 0:
                nbank -= 1
                px, py, pz = bp[nbank, 0], bp[nbank, 1], bp[nbank, 2]
                ux, uy, uz = bu[nbank, 0], bu[nbank, 1], bu[nbank, 2]
                g = bg[nbank]
                w = bw[nbank]
                i, j, k = bc[nbank, 0], bc[nbank, 1], bc[nbank, 2]
                tagged = bt[nbank]
                tang = ba[nbank]
                alive = True
                while alive:
                    tau = -math.log(1.0 - np.random.random())
                    collided = False
                    while True:
                        c = (k * ny + j) * nx + i
                        m = mat[c]
                        if m == tagmat and tagged < 0:
                            tagged = g
                            ua_ = abs(ux) if tagaxis == 0 else (abs(uy) if tagaxis == 1 else abs(uz))
                            tang = min(int(ua_ * NA), NA - 1)
                        sg = st[m, g]
                        tx = ((x[i + 1] if ux > 0 else x[i]) - px) / ux if ux != 0 else 1e300
                        ty = ((y[j + 1] if uy > 0 else y[j]) - py) / uy if uy != 0 else 1e300
                        tz = ((z[k + 1] if uz > 0 else z[k]) - pz) / uz if uz != 0 else 1e300
                        t = min(tx, min(ty, tz))
                        if t < 0:
                            t = 0.0
                        dcol = tau / sg if sg > 0 else 1e300
                        step = min(t, dcol)
                        if do_mesh:
                            out_mesh[b, g, c] += w * step
                        for q in range(nb):
                            if (boxlo[q, 0] <= i < boxhi[q, 0] and boxlo[q, 1] <= j < boxhi[q, 1]
                                    and boxlo[q, 2] <= k < boxhi[q, 2]):
                                out_box[b, q, g] += w * step
                                if tagged >= 0:
                                    out_boxt[b, q, tagged, tang, g] += w * step
                        px += step * ux
                        py += step * uy
                        pz += step * uz
                        if dcol <= t:
                            collided = True
                            break
                        tau -= sg * t
                        # cross the face(s)
                        out = False
                        for a in range(3):
                            ta = tx if a == 0 else (ty if a == 1 else tz)
                            if ta > t:
                                continue
                            ua = ux if a == 0 else (uy if a == 1 else uz)
                            if a == 0:
                                node = i + 1 if ux > 0 else i
                            elif a == 1:
                                node = j + 1 if uy > 0 else j
                            else:
                                node = k + 1 if uz > 0 else k
                            # plane scorers on this node plane
                            for q in range(npl):
                                if pl_axis[q] != a or pl_node[q] != node or pl_sign[q] * ua <= 0:
                                    continue
                                if a == 0:
                                    c1, c2 = py, pz
                                elif a == 1:
                                    c1, c2 = pz, px
                                else:
                                    c1, c2 = px, py
                                if pl_lo[q, 0] <= c1 <= pl_hi[q, 0] and pl_lo[q, 1] <= c2 <= pl_hi[q, 1]:
                                    amu = abs(ua)
                                    for kk in range(K):
                                        out_pl[b, q, kk, g] += w * _interp(mugrid, Ttab[q, kk, g], amu) / pl_area[q]
                                    out_pl[b, q, K, g] += w / pl_area[q]
                            if a == 0:
                                i += 1 if ux > 0 else -1
                                if i < 0 or i >= nx:
                                    if refl[0 if i < 0 else 1]:
                                        i = 0 if i < 0 else nx - 1
                                        ux = -ux
                                    else:
                                        out = True
                            elif a == 1:
                                j += 1 if uy > 0 else -1
                                if j < 0 or j >= ny:
                                    if refl[2 if j < 0 else 3]:
                                        j = 0 if j < 0 else ny - 1
                                        uy = -uy
                                    else:
                                        out = True
                            else:
                                k += 1 if uz > 0 else -1
                                if k < 0 or k >= nz:
                                    if refl[4 if k < 0 else 5]:
                                        k = 0 if k < 0 else nz - 1
                                        uz = -uz
                                    else:
                                        out = True
                        if out:
                            alive = False
                            break
                        # weight window on entering the cell
                        if use_ww:
                            c = (k * ny + j) * nx + i
                            lo = wl[g, c]
                            if lo > 0:
                                if w < lo:
                                    ws = 0.5 * (1.0 + ratio) * lo
                                    if np.random.random() < w / ws:
                                        w = ws
                                    else:
                                        alive = False
                                        break
                                elif w > ratio * lo:
                                    ws = 0.5 * (1.0 + ratio) * lo
                                    n = int(w / ws + 0.5)
                                    if n > 1:
                                        n = min(n, 200)
                                        wc = w / n
                                        w = wc
                                        for s_ in range(n - 1):
                                            if nbank < BANK:
                                                bp[nbank, 0], bp[nbank, 1], bp[nbank, 2] = px, py, pz
                                                bu[nbank, 0], bu[nbank, 1], bu[nbank, 2] = ux, uy, uz
                                                bc[nbank, 0], bc[nbank, 1], bc[nbank, 2] = i, j, k
                                                bt[nbank] = tagged
                                                ba[nbank] = tang
                                                bg[nbank] = g
                                                bw[nbank] = wc
                                                nbank += 1
                                                nsplit += 1
                                            else:
                                                w += wc     # no room: keep the weight
                    if not alive:
                        break
                    if not collided:
                        break
                    # collision
                    ncol += 1
                    c = (k * ny + j) * nx + i
                    m = mat[c]
                    if implicit:
                        w *= sst[m, g] / st[m, g]
                    else:
                        if np.random.random() * st[m, g] >= sst[m, g]:
                            alive = False
                            break
                    xi = np.random.random() * sst[m, g]
                    gn = G - 1
                    for gg in range(G):
                        if xi < sscum[m, g, gg]:
                            gn = gg
                            break
                    g = gn
                    ux, uy, uz = _iso()
                    if use_ww:
                        lo = wl[g, c]
                        if lo > 0:
                            ws = 0.5 * (1.0 + ratio) * lo
                            if w < lo:
                                if np.random.random() < w / ws:
                                    w = ws
                                else:
                                    alive = False
                                    break
                            elif w > ratio * lo:
                                n = int(w / ws + 0.5)
                                if n > 1:
                                    n = min(n, 200)
                                    wc = w / n
                                    w = wc
                                    for s_ in range(n - 1):
                                        if nbank < BANK:
                                            bp[nbank, 0], bp[nbank, 1], bp[nbank, 2] = px, py, pz
                                            ax, ay, az = _iso()     # each copy its own direction
                                            bu[nbank, 0], bu[nbank, 1], bu[nbank, 2] = ax, ay, az
                                            bc[nbank, 0], bc[nbank, 1], bc[nbank, 2] = i, j, k
                                            bt[nbank] = tagged
                                            ba[nbank] = tang
                                            bg[nbank] = g
                                            bw[nbank] = wc
                                            nbank += 1
                                            nsplit += 1
                                        else:
                                            w += wc
                    elif implicit and w < wcut:
                        if np.random.random() < w / (4 * wcut):
                            w = 4 * wcut
                        else:
                            alive = False
                            break
        counts[b, 0] = ncol
        counts[b, 1] = nsplit


class Run:
    def __init__(self, x, y, z, mat, st, ss, r0, spectrum, *, wl=None, ratio=5.0,
                 src_bias=None, implicit=True, wcut=0.05, mesh=False, boxes=(), planes=(),
                 mugrid=None, tag=-1, tag_axis=0, angle_bins=5, source_box=None,
                 reflect=(False,) * 6):
        """boxes: [(i0, i1, j0, j1, k0, k1)] cell-index ranges. planes: dicts with axis,
        node, sign, lo (2,), hi (2,), tables (K, G, nmu) on ``mugrid``."""
        self.x, self.y, self.z = (np.ascontiguousarray(a, float) for a in (x, y, z))
        self.mat = np.ascontiguousarray(mat, np.int64).reshape(-1)
        self.st = np.ascontiguousarray(st, float)
        self.sst = np.ascontiguousarray(ss.sum(2), float)
        self.sscum = np.ascontiguousarray(np.cumsum(ss, 2), float)
        self.G = st.shape[1]
        self.r0 = np.asarray(r0, float)
        self.r1 = self.r0.copy() if source_box is None else np.asarray(source_box[1], float)
        if source_box is not None:
            self.r0 = np.asarray(source_box[0], float)
        self.refl = np.array(reflect, np.bool_)
        self.tag_axis, self.NA = int(tag_axis), int(angle_bins)
        spectrum = np.asarray(spectrum, float) / np.sum(spectrum)
        if src_bias is None:
            self.p, self.ws = spectrum, np.ones(self.G)
        else:
            pb = np.asarray(src_bias, float) / np.sum(src_bias)
            self.p = pb
            self.ws = np.where(pb > 0, spectrum / np.where(pb > 0, pb, 1), 0.0)
        self.wl = np.zeros((0, 0)) if wl is None else np.ascontiguousarray(wl, float)
        self.ratio, self.implicit, self.wcut, self.mesh = ratio, implicit, wcut, mesh
        bx = np.array(boxes, np.int64).reshape(-1, 6)
        self.boxlo = np.ascontiguousarray(bx[:, 0::2])
        self.boxhi = np.ascontiguousarray(bx[:, 1::2])
        P = len(planes)
        self.mugrid = np.linspace(0.0, 1.0, 2) if mugrid is None else np.asarray(mugrid, float)
        K = max([len(p["tables"]) for p in planes], default=0)
        self.Ttab = np.zeros((P, K, self.G, self.mugrid.size))
        for q, p in enumerate(planes):
            self.Ttab[q, :len(p["tables"])] = p["tables"]
        self.pl_axis = np.array([p["axis"] for p in planes], np.int64)
        self.pl_node = np.array([p["node"] for p in planes], np.int64)
        self.pl_sign = np.array([p["sign"] for p in planes], float)
        self.pl_lo = np.array([p["lo"] for p in planes], float).reshape(P, 2)
        self.pl_hi = np.array([p["hi"] for p in planes], float).reshape(P, 2)
        self.pl_area = np.prod(self.pl_hi - self.pl_lo, 1) if P else np.zeros(0)
        self.K = K
        self.tag = int(tag)

    def run(self, nhist_per_batch, batches=20, seed=1):
        nc = (self.x.size - 1) * (self.y.size - 1) * (self.z.size - 1)
        om = np.zeros((batches, self.G, nc if self.mesh else 1))
        ob = np.zeros((batches, max(len(self.boxlo), 0), self.G))
        obt = np.zeros((batches, max(len(self.boxlo), 0), self.G, self.NA, self.G))
        op = np.zeros((batches, len(self.pl_axis), self.K + 1, self.G))
        counts = np.zeros((batches, 2), np.int64)
        t0 = time.time()
        _run(self.x, self.y, self.z, self.mat, self.st, self.sst, self.sscum, self.r0, self.r1,
             self.refl, self.p, self.ws, self.wl, self.ratio, self.implicit, self.wcut, self.mesh,
             self.boxlo, self.boxhi, self.tag, self.tag_axis, obt, self.pl_axis, self.pl_node, self.pl_sign, self.pl_lo,
             self.pl_hi, self.pl_area, self.mugrid, self.Ttab, nhist_per_batch, seed, om, ob, op,
             counts)
        self.seconds = time.time() - t0
        self.batches = batches
        self.nper = nhist_per_batch
        self.N = batches * nhist_per_batch
        self.counts = counts.sum(0)
        # per-history means per batch
        self.mesh_b = om / nhist_per_batch
        self.box_b = ob / nhist_per_batch
        self.boxt_b = obt / nhist_per_batch
        self.pl_b = op / nhist_per_batch
        return self


def stats(batch_values, axis=0):
    """mean and relative error from batch means along ``axis``."""
    v = np.asarray(batch_values)
    n = v.shape[axis]
    m = v.mean(axis)
    s = v.std(axis, ddof=1) / math.sqrt(n)
    with np.errstate(divide="ignore", invalid="ignore"):
        return m, np.where(m != 0, s / np.abs(m), np.inf)
