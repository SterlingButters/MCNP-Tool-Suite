"""Ray tracing of triangle solids: the plotter's *Ray trace* view of a CAD file.

The deck is ray traced by mcnpviz.raytrace (rays through the CSG).  A CAD file's parts are
closed triangle surfaces, so here one ray per pixel goes through a bounding-volume
hierarchy of their triangles (numba, all cores).  The picture goes the same way as the
deck's (``raytrace.Frame`` -> ``raytrace.shade`` -> rtview's compositor in the browser):
lit faces, outlines where the part changes, and solid cut faces.

Cut planes: what is kept is n . x <= d of every plane.  A ray that enters the kept region
through a plane at t0 starts *inside* a part when the first triangle it meets after t0 is
one it leaves the part through (the triangle faces along the ray; triangles face out of
their part, see ``_orient``), so the pixel shows that part's cut face, at t0.
"""
from __future__ import annotations

import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Iterable, Optional, Sequence

import numpy as np

try:
    from numba import njit
    HAVE_NUMBA = True
except ImportError:                                      # pragma: no cover - can_trace says so
    HAVE_NUMBA = False

    def njit(*a, **k):
        return (lambda f: f) if not a or not callable(a[0]) else a[0]

LEAF = 4
CODE_PLANE = -2                    # as mcnpviz.raytrace: CODE_PLANE - k = entered through plane k


# ======================================================================= the hierarchy
@njit(cache=True)
def _build(tlo, thi, cen, leaf):
    n = cen.shape[0]
    order = np.arange(n).astype(np.int64)
    m = max(2 * n, 1)
    nlo = np.empty((m, 3))
    nhi = np.empty((m, 3))
    left = np.full(m, -1, np.int64)
    start = np.zeros(m, np.int64)
    count = np.zeros(m, np.int64)
    st_node = np.empty(128, np.int64)
    st_s = np.empty(128, np.int64)
    st_e = np.empty(128, np.int64)
    sp = 0
    st_node[0], st_s[0], st_e[0] = 0, 0, n
    sp = 1
    nodes = 1
    while sp > 0:
        sp -= 1
        node, s, e = st_node[sp], st_s[sp], st_e[sp]
        lo = np.full(3, np.inf)
        hi = np.full(3, -np.inf)
        clo = np.full(3, np.inf)
        chi = np.full(3, -np.inf)
        for q in range(s, e):
            t = order[q]
            for a in range(3):
                lo[a] = min(lo[a], tlo[t, a])
                hi[a] = max(hi[a], thi[t, a])
                clo[a] = min(clo[a], cen[t, a])
                chi[a] = max(chi[a], cen[t, a])
        nlo[node] = lo
        nhi[node] = hi
        ext = chi - clo
        axis = 0
        if ext[1] > ext[axis]:
            axis = 1
        if ext[2] > ext[axis]:
            axis = 2
        if e - s <= leaf or ext[axis] <= 0.0 or sp > 120:
            start[node], count[node] = s, e - s
            continue
        sub = order[s:e].copy()
        keys = np.empty(e - s)
        for q in range(e - s):
            keys[q] = cen[sub[q], axis]
        idx = np.argsort(keys)
        for q in range(e - s):
            order[s + q] = sub[idx[q]]
        mid = (s + e) // 2
        left[node] = nodes
        nodes += 2
        st_node[sp], st_s[sp], st_e[sp] = left[node] + 1, mid, e
        sp += 1
        st_node[sp], st_s[sp], st_e[sp] = left[node], s, mid
        sp += 1
    return nlo[:nodes].copy(), nhi[:nodes].copy(), left[:nodes].copy(), start[:nodes].copy(), \
        count[:nodes].copy(), order


# ======================================================================= tracing
@njit(cache=True, fastmath=False)
def _trace_rows(r0, r1, W, H, cam, P, V, F, owner, tn, hide, nlo, nhi, left, start, count,
                order, out_t, out_idx, out_code, out_n):
    pos = cam[0:3]
    fwd = cam[3:6]
    right = cam[6:9]
    up = cam[9:12]
    persp = cam[12] > 0.5
    stack = np.empty(256, np.int64)
    o = np.empty(3)
    d = np.empty(3)
    for i in range(r0, r1):
        y = 1.0 - 2.0 * (i + 0.5) / H
        for j in range(W):
            x = 2.0 * (j + 0.5) / W - 1.0
            for a in range(3):
                off = x * right[a] + y * up[a]
                if persp:
                    o[a] = pos[a]
                    d[a] = fwd[a] + off
                else:
                    o[a] = pos[a] + off
                    d[a] = fwd[a]
            L = math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2])
            d[0] /= L
            d[1] /= L
            d[2] /= L
            # the kept part of the ray: inside the box and on the kept side of the planes
            t0, t1, kin = 0.0, np.inf, -1
            ok = True
            for k in range(P.shape[0]):
                nd = P[k, 0] * d[0] + P[k, 1] * d[1] + P[k, 2] * d[2]
                no = P[k, 0] * o[0] + P[k, 1] * o[1] + P[k, 2] * o[2]
                if abs(nd) < 1e-15:
                    if no > P[k, 3]:
                        ok = False
                        break
                    continue
                tt = (P[k, 3] - no) / nd
                if nd < 0.0:
                    if tt > t0:
                        t0, kin = tt, k
                elif tt < t1:
                    t1 = tt
            if not ok or t0 >= t1:
                continue
            # the first triangle past t0 (any distance: it also tells inside from outside)
            inv0 = 1.0 / d[0] if d[0] != 0.0 else np.inf
            inv1 = 1.0 / d[1] if d[1] != 0.0 else np.inf
            inv2 = 1.0 / d[2] if d[2] != 0.0 else np.inf
            best, btri = np.inf, -1
            eps = 1e-9 * (1.0 + abs(t0))
            sp = 0
            stack[0] = 0
            sp = 1
            while sp > 0:
                sp -= 1
                nd_ = stack[sp]
                # slab test against [t0, best]
                ta = (nlo[nd_, 0] - o[0]) * inv0
                tb = (nhi[nd_, 0] - o[0]) * inv0
                tmin, tmax = min(ta, tb), max(ta, tb)
                ta = (nlo[nd_, 1] - o[1]) * inv1
                tb = (nhi[nd_, 1] - o[1]) * inv1
                tmin, tmax = max(tmin, min(ta, tb)), min(tmax, max(ta, tb))
                ta = (nlo[nd_, 2] - o[2]) * inv2
                tb = (nhi[nd_, 2] - o[2]) * inv2
                tmin, tmax = max(tmin, min(ta, tb)), min(tmax, max(ta, tb))
                if tmax < tmin or tmax < t0 or tmin > best:
                    continue
                if left[nd_] < 0:
                    for q in range(start[nd_], start[nd_] + count[nd_]):
                        t = order[q]
                        if hide[owner[t]]:
                            continue
                        a0, a1, a2 = F[t, 0], F[t, 1], F[t, 2]
                        e1x = V[a1, 0] - V[a0, 0]
                        e1y = V[a1, 1] - V[a0, 1]
                        e1z = V[a1, 2] - V[a0, 2]
                        e2x = V[a2, 0] - V[a0, 0]
                        e2y = V[a2, 1] - V[a0, 1]
                        e2z = V[a2, 2] - V[a0, 2]
                        px = d[1] * e2z - d[2] * e2y
                        py = d[2] * e2x - d[0] * e2z
                        pz = d[0] * e2y - d[1] * e2x
                        det = e1x * px + e1y * py + e1z * pz
                        if abs(det) < 1e-300:
                            continue
                        inv = 1.0 / det
                        sx = o[0] - V[a0, 0]
                        sy = o[1] - V[a0, 1]
                        sz = o[2] - V[a0, 2]
                        u = (sx * px + sy * py + sz * pz) * inv
                        if u < 0.0 or u > 1.0:
                            continue
                        qx = sy * e1z - sz * e1y
                        qy = sz * e1x - sx * e1z
                        qz = sx * e1y - sy * e1x
                        v = (d[0] * qx + d[1] * qy + d[2] * qz) * inv
                        if v < 0.0 or u + v > 1.0:
                            continue
                        th = (e2x * qx + e2y * qy + e2z * qz) * inv
                        if th > t0 + eps and th < best:
                            best, btri = th, t
                else:
                    stack[sp] = left[nd_]
                    stack[sp + 1] = left[nd_] + 1
                    sp += 2
            if btri < 0:
                continue
            dn = tn[btri, 0] * d[0] + tn[btri, 1] * d[1] + tn[btri, 2] * d[2]
            if kin >= 0 and dn > 0.0:
                # leaving a part right after entering the kept region: a cut face
                out_t[i, j] = t0
                out_idx[i, j] = owner[btri]
                out_code[i, j] = CODE_PLANE - kin
                out_n[i, j, 0] = P[kin, 0]
                out_n[i, j, 1] = P[kin, 1]
                out_n[i, j, 2] = P[kin, 2]
            elif best <= t1:
                s = -1.0 if dn > 0.0 else 1.0
                out_t[i, j] = best
                out_idx[i, j] = owner[btri]
                out_code[i, j] = owner[btri]
                out_n[i, j, 0] = s * tn[btri, 0]
                out_n[i, j, 1] = s * tn[btri, 1]
                out_n[i, j, 2] = s * tn[btri, 2]
    return 0


class Cancelled(Exception):
    pass


def _orient(V, F, owner, nparts):
    """Triangles facing out of their part: a part whose signed volume is negative (its
    triangles wound the other way) is turned over."""
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    vol6 = np.einsum("ij,ij->i", a, np.cross(b, c))
    per = np.bincount(owner, weights=vol6, minlength=nparts)
    flip = per[owner] < 0
    F = F.copy()
    F[flip] = F[flip][:, ::-1]
    return F


class TriangleTracer:
    """Ray tracing of parts given as triangles: ``V`` (n, 3), ``F`` (m, 3), ``owner`` (m,)
    the part index of each triangle (0-based)."""

    def __init__(self, V, F, owner, nparts: Optional[int] = None):
        self.V = np.ascontiguousarray(V, np.float64)
        owner = np.ascontiguousarray(owner, np.int64)
        self.nparts = int(nparts if nparts is not None else (owner.max() + 1 if owner.size else 0))
        self.F = np.ascontiguousarray(_orient(self.V, np.asarray(F, np.int64), owner, self.nparts))
        self.owner = owner
        tri = self.V[self.F]                                     # (m, 3, 3)
        nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        L = np.linalg.norm(nrm, axis=1)
        self.tn = np.ascontiguousarray(nrm / np.where(L > 0, L, 1.0)[:, None])
        tlo, thi, cen = tri.min(1), tri.max(1), tri.mean(1)
        t = time.perf_counter()
        (self.nlo, self.nhi, self.left, self.start, self.count,
         self.order) = _build(np.ascontiguousarray(tlo), np.ascontiguousarray(thi),
                              np.ascontiguousarray(cen), LEAF)
        self.build_seconds = time.perf_counter() - t

    def render(self, camera, width: int, height: int, box=None, planes=(), hidden=(),
               threads: Optional[int] = None, cancel: Optional[Callable[[], bool]] = None):
        """A ``mcnpviz.raytrace.Frame`` (cell = part index + 1, index = part index).
        ``hidden``: part indices not drawn.  Clip planes: the box faces first, then
        ``planes`` [(n, d)] (kept: n . x <= d)."""
        from mcnpviz import raytrace
        t_start = time.perf_counter()
        width, height = max(int(width), 1), max(int(height), 1)
        pl = []
        if box is not None:
            lo, hi = np.asarray(box[0], float), np.asarray(box[1], float)
            for a in range(3):
                e = np.zeros(3)
                e[a] = 1.0
                pl += [np.concatenate([-e, [-lo[a]]]), np.concatenate([e, [hi[a]]])]
        for n, d in planes:
            n = np.asarray(n, float)
            ln = float(np.linalg.norm(n))
            pl.append(np.concatenate([n / ln, [float(d) / ln]]))
        P = np.array(pl, float).reshape(-1, 4)
        cam = camera.array(width / height)
        hide = np.zeros(max(self.nparts, 1), np.uint8)
        for h in hidden or ():
            if 0 <= int(h) < self.nparts:
                hide[int(h)] = 1
        out_t = np.zeros((height, width))
        out_idx = np.full((height, width), -1, np.int32)
        out_code = np.full((height, width), -1, np.int32)
        out_n = np.zeros((height, width, 3), np.float32)
        args = (width, height, cam, P, self.V, self.F, self.owner, self.tn, hide, self.nlo,
                self.nhi, self.left, self.start, self.count, self.order, out_t, out_idx,
                out_code, out_n)
        nthreads = max(1, threads or (os.cpu_count() or 1))
        rows = max(1, min(16, height // (4 * nthreads) or 1))
        blocks = [(r, min(r + rows, height)) for r in range(0, height, rows)]

        def run(b):
            if cancel is not None and cancel():
                raise raytrace.Cancelled()
            return _trace_rows(b[0], b[1], *args)

        _trace_rows(0, 0, *args)                         # compiled once, not per thread
        if nthreads == 1:
            for b in blocks:
                run(b)
        else:
            with ThreadPoolExecutor(nthreads) as pool:
                list(pool.map(run, blocks))
        cell = np.where(out_idx >= 0, out_idx + 1, -1)
        return raytrace.Frame(width, height, camera, out_t, cell, out_idx,
                              np.zeros((height, width), np.int64), out_code, out_n, 0,
                              time.perf_counter() - t_start)


class TrianglePicture:
    """rtview pictures of a TriangleTracer: the same budgets and look as the deck's
    (``mcnpviz.rtview.RayPicture``)."""

    def __init__(self, tracer: TriangleTracer, lo, hi, colors):
        self.tracer = tracer
        self.lo, self.hi = np.asarray(lo, float), np.asarray(hi, float)
        self.colors = np.asarray(colors, np.uint8).reshape(-1, 3)
        self.rate: Optional[float] = None

    def budgets(self):
        from mcnpviz import rtview
        if self.rate is None:
            return rtview.FIRST_PIXELS, 4 * rtview.FIRST_PIXELS
        quick = float(np.clip(self.rate * rtview.QUICK_SECONDS, rtview.MIN_PIXELS, rtview.MAX_QUICK))
        return quick, float(np.clip(self.rate * rtview.FINE_SECONDS, quick, rtview.MAX_FINE))

    def shot(self, cam: dict, view_id: str, planes: Sequence = (), hidden: Iterable[int] = (),
             cancel: Optional[Callable[[], bool]] = None) -> dict:
        from mcnpviz import raytrace, rtview
        from mcnpviz.colors import GEOMETRY, OUTLINE, hex_rgb
        t0 = time.perf_counter()
        fine = int(cam.get("pass", 1)) >= 2
        w, h, halve, more = rtview.plan(cam["w"], cam["h"], *self.budgets(), fine_pass=fine)
        camera = raytrace.Camera.from_dict(cam)
        frame = self.tracer.render(camera, w, h, box=(self.lo, self.hi), planes=planes,
                                   hidden=hidden, cancel=cancel)
        sh = raytrace.shade(frame, self.colors, outline=hex_rgb(OUTLINE), flat=hex_rgb(GEOMETRY),
                            width=2 if halve else 1)
        if halve:
            sh = sh.halved()
        aux, z0, z1 = sh.aux()
        sec = time.perf_counter() - t0
        rate = w * h / max(sec, 1e-3)
        self.rate = rate if self.rate is None else 0.5 * (self.rate + rate)
        took = f"{sec:.2f} s" if sec >= 0.095 else f"{sec * 1e3:.0f} ms"
        return {"view": view_id, "key": cam.get("key"), "cam": cam,
                "w": int(sh.alpha.shape[1]), "h": int(sh.alpha.shape[0]), "z0": z0, "z1": z1,
                "color": rtview.data_url(raytrace.png_rgb(sh.rgb)),
                "aux": rtview.data_url(raytrace.png_rgb(aux)), "solid": bool(sh.solid),
                "bias": 0.0, "more": bool(more), "rays": [w, h], "hits": int(frame.hit.sum()),
                "seconds": round(sec, 3),
                "note": f"ray traced · {w}×{h}" + (" ↓2" if halve else "") + f" · {took}"}
