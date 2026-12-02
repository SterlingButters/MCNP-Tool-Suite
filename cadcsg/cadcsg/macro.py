"""
Macrobody recognition for readable cells.

Looks at the literals ANDed at the top level of a solid's expression (in the
coordinates the surfaces are written in) and replaces a complete primitive by
one macrobody:

    RCC  inside a cylinder, between two planes across its axis
    TRC  inside one sheet of a cone, between two planes across its axis (r1, r2 > 0)
    RPP  between three pairs of axis-aligned planes
    BOX  between three pairs of planes with orthogonal (not axis-aligned) normals

Facet numbering (MCNP 6.3.2 manual, Table 5.2): RPP .1/.2 xmax/xmin,
.3/.4 ymax/ymin, .5/.6 zmax/zmin; BOX .1/.2 end/beginning of a1, .3/.4 a2,
.5/.6 a3; RCC .1 cylinder, .2 plane at the end of h, .3 at the beginning;
TRC .1 conical surface, .2/.3 as RCC.  "The space inside a macrobody has a
negative sense with respect to the macrobody surface and all its facets"
(§5.3.4), so the sense of a facet in another cell follows from which side of
the surface the body is on.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple  # noqa: F401

import numpy as np

from .geom import Cone, Cylinder, Plane, Surface


@dataclass
class Macro:
    """A macrobody found for a solid: its kind, parameters and facets."""
    kind: str
    params: List[float]
    facets: Dict[int, int] = field(default_factory=dict)   # local literal index -> facet number


def _bounds_along(lits, axis: np.ndarray):
    """Lower / upper bounding planes along ``axis`` among (j, sign, Plane)."""
    lo = hi = None
    for j, s, p in lits:
        c = float(p.n @ axis)
        if abs(abs(c) - 1) > 1e-9:
            continue
        t = p.d * c                                  # plane at axis . x = t
        side = s * c                                 # > 0: region axis.x > t (a lower bound)
        if side > 0:
            if lo is not None:
                return None, None
            lo = (j, t, c)
        else:
            if hi is not None:
                return None, None
            hi = (j, t, c)
    return lo, hi


def find(lits: Sequence[Tuple[int, int, Surface]]) -> Optional[Macro]:
    """A macrobody among the ANDed literals (local index, sign, surface as written)."""
    planes = [(j, s, q) for j, s, q in lits if isinstance(q, Plane)]
    for j, s, q in lits:
        if isinstance(q, Cylinder) and s < 0:
            lo, hi = _bounds_along(planes, q.a)
            if lo and hi and hi[1] > lo[1]:
                base = q.p0 + lo[1] * q.a
                h = (hi[1] - lo[1]) * q.a
                return Macro("RCC", [*base, *h, q.r], {j: 1, hi[0]: 2, lo[0]: 3})
        if isinstance(q, Cone) and s < 0:
            # h runs along the canonical axis (+x / +y / +z when aligned), from the lower
            # plane to the upper one; both planes on the side of the apex the cone uses
            lo, hi = _bounds_along(planes, q.a)
            if lo and hi and hi[1] > lo[1]:
                t0 = float(q.a @ q.v)
                u1, u2 = lo[1] - t0, hi[1] - t0
                ok = (u1 > 1e-9 and q.sheet >= 0) or (u2 < -1e-9 and q.sheet <= 0)
                if ok:
                    base = q.v + u1 * q.a
                    return Macro("TRC", [*base, *((u2 - u1) * q.a), q.t * abs(u1), q.t * abs(u2)],
                                 {j: 1, hi[0]: 2, lo[0]: 3})
    # boxes: three pairs of planes with orthogonal normals
    normals: List[np.ndarray] = []
    for _, _, p in planes:
        if not any(abs(abs(p.n @ m) - 1) < 1e-9 for m in normals):
            normals.append(p.n)
    if len(normals) != 3:
        return None
    if abs(normals[0] @ normals[1]) > 1e-9 or abs(normals[0] @ normals[2]) > 1e-9 \
            or abs(normals[1] @ normals[2]) > 1e-9:
        return None
    pairs = []
    for m in normals:
        lo, hi = _bounds_along(planes, m)
        if not (lo and hi and hi[1] > lo[1]):
            return None
        pairs.append((m, lo, hi))
    axis_aligned = all(np.max(np.abs(m)) > 1 - 1e-12 for m in normals)
    if axis_aligned:
        order = sorted(pairs, key=lambda pr: int(np.argmax(np.abs(pr[0]))))
        params, facets = [], {}
        for k, (m, lo, hi) in enumerate(order):
            sgn = 1.0 if m[int(np.argmax(np.abs(m)))] > 0 else -1.0
            params += sorted((lo[1] * sgn, hi[1] * sgn))
            top, bot = (hi, lo) if sgn > 0 else (lo, hi)
            facets[top[0]] = 2 * k + 1                   # xmax / ymax / zmax
            facets[bot[0]] = 2 * k + 2                   # xmin / ymin / zmin
        return Macro("RPP", params, facets)
    corner = np.linalg.solve(np.array([m for m, _, _ in pairs]), [lo[1] for _, lo, _ in pairs])
    params, facets = [*corner], {}
    for k, (m, lo, hi) in enumerate(pairs):
        params += list((hi[1] - lo[1]) * m)
        facets[hi[0]] = 2 * k + 1                        # end of a_k
        facets[lo[0]] = 2 * k + 2                        # beginning of a_k
    return Macro("BOX", params, facets)
