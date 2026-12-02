"""
CAD -> MCNP CSG.

For each solid:
1. take the analytic surface of every face (plane, cylinder, cone, sphere, torus);
2. split the world box by those surfaces with OpenCASCADE; every fragment is a
   connected cell of the arrangement, so it lies wholly inside or outside the
   solid.  Its sign vector (which side of each surface it is on) goes into ON
   or OFF;
3. if one sign vector is both ON and OFF the surfaces cannot tell the inside
   from the outside: add auxiliary planes (through the edges of curved faces,
   the planes of their circular edges, chords of partial cylinders), keep the
   fewest that work;
4. minimise a Boolean expression that is true on ON and false on OFF
   (``logic.best_expression``).  It uses only the solid's own surfaces (plus any
   auxiliary planes), so it reads like a hand-written cell.

Voids are boxes of an octree over the world box, each the box minus the solids
it touches (``#n``); everything outside the world box is the graveyard.
The deck is then read back with the CSG evaluator and every cell is checked
point by point against OpenCASCADE.
"""
from __future__ import annotations

import datetime
import fnmatch
import math
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple, Union

import numpy as np

from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp_Explorer
from ._ocp import to_edge

from . import logic, macro, occ
from .geom import (Cone, Cylinder, Plane, Surface, SurfaceSet, Tolerances, Torus,
                   _axis_index, fmt, in_frame, nice_outward, signs_at)

__all__ = ["Options", "SolidInfo", "Conversion", "cad_to_csg"]


@dataclass
class Options:
    """How CAD is converted: the world box and margin, tolerances, and the checks."""
    world: Optional[Sequence[float]] = None   # world box (cm); default: bounding box + margin
    margin: float = 0.05                      # world margin, fraction of the model size
    tol: Tolerances = field(default_factory=Tolerances)
    materials: Optional[Dict[str, Tuple[int, float]]] = None   # glob on name -> (mat, density)
    particles: str = "n"
    void_max: int = 8                         # most solids complemented in one void cell
    verify: int = 3000                        # check points per solid (0 = no check)
    title: str = ""
    seed: int = 1
    macrobodies: bool = True                  # write RPP / BOX / RCC / TRC where a solid has one
    progress: Optional[Callable[[str], None]] = None   # called with a line per step (GUIs)


@dataclass
class SolidInfo:
    """A CAD solid: its name, shape, volume and the cell it becomes."""
    index: int
    name: str
    shape: object
    bbox: np.ndarray
    volume: float
    surfs: List[int] = field(default_factory=list)      # local literal j -> global surface id
    aux: Set[int] = field(default_factory=set)          # local literals that are auxiliary planes
    expr: Optional[tuple] = None
    error: Optional[str] = None
    fragments: int = 0
    lost: int = 0                                         # fragments with no interior point found
    _faces: Optional[tuple] = field(default=None, repr=False)   # face samples and their states
    cell: int = 0
    mat: int = 0
    density: float = 0.0


@dataclass
class Conversion:
    """A conversion's result: the solids, the surfaces, the world box and the deck."""
    solids: List[SolidInfo]
    surfaces: SurfaceSet
    world: np.ndarray
    voids: List[Tuple[np.ndarray, List[int]]] = field(default_factory=list)
    deck: str = ""
    report: Dict[str, object] = field(default_factory=dict)
    surface_numbers: Dict[int, int] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)

    def write(self, path: str) -> None:
        with open(path, "w") as fh:
            fh.write(self.deck)


# --------------------------------------------------------------------------
# per-solid expressions
# --------------------------------------------------------------------------
def _edges(face):
    e, out = TopExp_Explorer(face, TopAbs_EDGE), []
    while e.More():
        out.append(to_edge(e.Current()))
        e.Next()
    return out


def _aux_candidates(shape, tol: Tolerances) -> List[Surface]:
    """Surfaces that can separate regions a solid's own surfaces cannot (cheapest
    first): planes through the straight edges of curved faces and their axis,
    chords of partial cylinders / cones, the planes of circular edges, the
    coaxial cylinders through circular edges, and for tori the mid-plane and
    the cylinder at the major radius."""
    planes: List[Surface] = []
    curved: List[Surface] = []
    for face in occ.faces_of(shape):
        try:
            s = occ.surface_of_face(face, tol)
        except occ.UnsupportedFace:
            continue
        if isinstance(s, Plane):
            continue
        lines = []
        for edge in _edges(face):
            c = BRepAdaptor_Curve(edge)
            t = c.GetType()
            if t == GeomAbs_Line:
                ln = c.Line()
                p = occ._pnt(ln.Location())
                d = occ._dir(ln.Direction())
                lines.append((p, d))
                if isinstance(s, (Cylinder, Cone)):
                    base = s.p0 if isinstance(s, Cylinder) else s.v
                    nrm = np.cross(s.a, (p - base) if isinstance(s, Cylinder) else d)
                    if np.linalg.norm(nrm) > 1e-9:
                        planes.append(Plane.make(nrm, p, tol))
            elif t == GeomAbs_Circle:
                ci = c.Circle()
                ax = occ._dir(ci.Axis().Direction())
                cen = occ._pnt(ci.Location())
                planes.append(Plane.make(ax, cen, tol))
                curved.append(Cylinder.make(ax, cen, ci.Radius(), tol))
        if isinstance(s, (Cylinder, Cone)) and len(lines) >= 2:
            (p1, d1), (p2, _) = lines[0], lines[1]
            nrm = np.cross(d1, p2 - p1)
            if np.linalg.norm(nrm) > 1e-9:
                planes.append(Plane.make(nrm, p1, tol))          # chord plane
        if isinstance(s, Torus):
            planes.append(Plane.make(s.a, s.c, tol))
            curved.append(Cylinder.make(s.a, s.c, s.R, tol))
    uniq: List[Surface] = []
    for p in planes + curved:
        if not any(p.same(q, tol) for q in uniq):
            uniq.append(p)
    return uniq


def _sign_sets(si: SolidInfo, surfaces: SurfaceSet, local: List[int], world: np.ndarray,
               rng, samples: int = 3, records: Optional[list] = None
               ) -> Tuple[np.ndarray, np.ndarray, int]:
    """Sign vectors of the fragments inside (ON) and outside (OFF) the solid.

    Each fragment is sampled at a few interior points.  OpenCASCADE's splitter
    occasionally leaves a fragment uncut by one of the tools (with the volumes
    still adding up); such a fragment shows different signs at its points and is
    split again by the surfaces that vary.  Its inside/outside state is the
    majority over the points, which also absorbs an occasional classifier miss."""
    S = [surfaces[g] for g in local]
    tools = [occ.tool_face(s, world) for s in S]
    frags = occ.split(occ.make_box(world), tools) if tools else [occ.make_box(world)]
    clf = occ.Classifier(si.shape)
    on, off, lost = [], [], 0
    queue = [(fr, 0) for fr in frags]
    while queue:
        fr, depth = queue.pop()
        P = occ.sample_interior(fr, samples, rng)
        if P.shape[0] == 0:
            lost += 1
            continue
        sig = signs_at(S, P)
        vary = np.nonzero(np.any(sig != sig[0], axis=0))[0]
        if vary.size and depth < 3:
            sub = occ.split(fr, [tools[j] for j in vary])
            if len(sub) > 1:
                queue += [(f, depth + 1) for f in sub]
                continue
        if vary.size:                      # could not be cut further: keep the majority
            keep = np.all(sig == np.sign(sig.sum(axis=0) + 0.5).astype(np.int8), axis=1)
            P, sig = P[keep], sig[keep]
            if P.shape[0] == 0:
                lost += 1
                continue
        st = clf.states(P)
        st = st[st >= 0]
        if st.size == 0:
            lost += 1
            continue
        inside = 2 * int(st.sum()) > st.size
        (on if inside else off).append(sig[0])
        if records is not None:
            records.append((tuple(int(x) for x in sig[0]), inside, P))
    # points just inside / outside each face of the solid: a region next to a face
    # that the splitter merged with a neighbour of the same sign vector (fillets
    # touch their neighbours tangentially) still shows up, as a conflict
    if si._faces is None:                       # the same points every time: classify once
        F = occ.face_samples(si.shape)
        st = clf.states(F) if F.shape[0] else np.zeros(0, np.int8)
        keep = st >= 0
        si._faces = (F[keep], st[keep])
    F, st = si._faces
    si.fragments = len(on) + len(off) + lost
    if F.shape[0]:
        sigF = signs_at(S, F)
        for row, inside, p in zip(sigF, st == 1, F):
            (on if inside else off).append(row)
            if records is not None:
                records.append((tuple(int(x) for x in row), bool(inside), p[None, :]))
    n = len(S)
    on_a = np.array(on, np.int8).reshape(-1, n)
    off_a = np.array(off, np.int8).reshape(-1, n)
    return on_a, off_a, lost


def _separating_aux(recs: list, cands: List[Surface]) -> List[int]:
    """Greedy choice of candidate surfaces that separate, at the sampled points, the
    inside fragments from the outside fragments that share a sign vector."""
    by: Dict[tuple, Tuple[list, list]] = {}
    for sig, inside, P in recs:
        by.setdefault(sig, ([], []))[0 if inside else 1].append(P)
    conflicts = [(np.vstack(a), np.vstack(b)) for a, b in by.values() if a and b]
    if not conflicts or not cands:
        return []
    # per conflict and candidate: does it give the inside and outside points different signs?
    sep = np.zeros((len(conflicts), len(cands)), bool)
    for ci, (A, B) in enumerate(conflicts):
        sa, sb = signs_at(cands, A), signs_at(cands, B)
        sep[ci] = (np.all(sa == sa[:1], axis=0) & np.all(sb == sb[:1], axis=0)
                   & (sa[0] != sb[0]))
    left = np.ones(len(conflicts), bool)
    pick: List[int] = []
    while left.any():
        gain = sep[left].sum(axis=0)
        j = int(np.argmax(gain))
        if gain[j] == 0:
            break
        pick.append(j)
        left &= ~sep[:, j]
    if left.any():
        # no single candidate separates the rest: take the ones that split them most evenly
        for ci in np.nonzero(left)[0]:
            A, B = conflicts[ci]
            sa, sb = signs_at(cands, A), signs_at(cands, B)
            score = np.abs(sa.mean(axis=0) - sb.mean(axis=0))
            j = int(np.argmax(score))
            if score[j] > 0 and j not in pick:
                pick.append(j)
    return pick


def _solid_expression(si: SolidInfo, surfaces: SurfaceSet, world: np.ndarray,
                      opts: Options, rng) -> None:
    tol = opts.tol
    local: List[int] = []
    for face in occ.faces_of(si.shape):
        if occ.face_area(face) < tol.min_area:
            continue
        try:
            s = occ.surface_of_face(face, tol)
        except occ.UnsupportedFace as e:
            si.error = f"unsupported surface: {e}"
            return
        found = [s]
        if isinstance(s, Cone) and _axis_index(s.a, tol.angle) is None:
            # MCNP cannot rotate a one-sheet cone off the axes: use both nappes plus the
            # plane through the apex (the "ambiguity surface", manual §5.5.3 detail 5)
            both = Cone.make(s.v, s.a, s.t, tol, both=True)
            found = [both, both.apex_plane(tol)]
        for q in found:
            g = surfaces.add(q)
            if g not in local:
                local.append(g)
    recs: list = []
    on, off, lost = _sign_sets(si, surfaces, local, world, rng, records=recs)
    aux: Set[int] = set()
    try:
        logic.check_separable(on, off)
    except logic.NotSeparable:
        cands = [surfaces.add(p) for p in _aux_candidates(si.shape, tol)]
        cands = [g for g in dict.fromkeys(cands) if g not in local]
        keep: List[int] = []
        ok = False
        # first the few candidates that tell apart the sample points of the inside
        # and outside fragments sharing a sign vector (a small split, fast and
        # robust); all candidates at once only if that does not work
        for _ in range(4):
            pick = _separating_aux(recs, [surfaces[g] for g in cands])
            if not pick:
                break
            keep += [cands[i] for i in pick if cands[i] not in keep]
            recs = []
            on, off, lost = _sign_sets(si, surfaces, local + keep, world, rng, records=recs)
            try:
                logic.check_separable(on, off)
                ok = True
                break
            except logic.NotSeparable:
                continue
        if not ok:
            keep = list(cands)
            on, off, lost = _sign_sets(si, surfaces, local + keep, world, rng)
            try:
                logic.check_separable(on, off)
            except logic.NotSeparable as e:
                si.error = (f"cannot separate inside from outside with the solid's surfaces and "
                            f"{len(cands)} auxiliary surfaces ({e})")
                return
        for g in list(keep) if len(keep) > 1 else []:      # drop auxiliary surfaces not needed
            t = local + [c for c in keep if c != g]
            o2, f2, l2 = _sign_sets(si, surfaces, t, world, rng)
            try:
                logic.check_separable(o2, f2)
                keep.remove(g)
                on, off, lost = o2, f2, l2
            except logic.NotSeparable:
                pass
        local = local + keep
        aux = {local.index(g) for g in keep}
    si.surfs = local
    si.aux = aux
    if on.shape[0] == 0:
        si.error = "no part of the solid found inside the world box"
        return
    prefer = np.array([0.0 if j in aux else 1.0 for j in range(len(local))])
    si.expr = logic.best_expression(on, off, prefer)
    si.lost = lost


# --------------------------------------------------------------------------
# voids
# --------------------------------------------------------------------------
def _overlaps(a: np.ndarray, b: np.ndarray, eps: float) -> bool:
    return all(a[2 * k] < b[2 * k + 1] - eps and b[2 * k] < a[2 * k + 1] - eps for k in range(3))


def _round_within(x: float, lo: float, hi: float, w: float) -> float:
    """The roundest number within w of x (and inside lo..hi).  Where a void box is
    cut does not matter for correctness, only for how the deck reads."""
    for p in range(-6, 10):
        step = 10.0 ** (-p)
        if step > 2 * w and p < 9:
            continue
        for c in sorted({math.floor(x / step) * step, math.ceil(x / step) * step},
                        key=lambda c: abs(c - x)):
            c = round(c, max(p, 0))
            if abs(c - x) <= w and lo < c < hi:
                return c
    return x


def _void_boxes(world: np.ndarray, boxes: List[np.ndarray], max_n: int, min_size: float,
                flats: Optional[List[Dict[int, Set[float]]]] = None
                ) -> List[Tuple[np.ndarray, List[int]]]:
    """Split the world box until each void box touches at most ``max_n`` solids.

    A cut goes either through a flat face of a solid that lies on its bounding box
    (so the void shares that plane), or through the middle of a gap between solids.
    It never touches a curved solid's bounding box: a plane tangent to a sphere or
    torus is legal in MCNP but makes CAD Booleans (CSG -> CAD) fragile."""
    flats = flats or [{} for _ in boxes]
    out, todo = [], [world.copy()]
    max_span = float(np.max(world[1::2] - world[0::2]))
    eps = 1e-9 * max_span
    while todo:
        b = todo.pop()
        ids = [i for i, bb in enumerate(boxes) if _overlaps(b, bb, eps)]
        span = b[1::2] - b[0::2]
        k = int(np.argmax(span))
        if len(ids) <= max_n or span[k] < 2 * min_size:
            out.append((b, ids))
            continue
        lo_ok, hi_ok = b[2 * k] + 0.25 * span[k], b[2 * k + 1] - 0.25 * span[k]
        mid = 0.5 * (b[2 * k] + b[2 * k + 1])
        tight = 1e-6 * max(1.0, float(np.max(np.abs(world))))

        def clear(v: float) -> bool:                     # touches no curved bbox edge
            return all(abs(v - e) > tight or any(abs(v - f) <= tight for f in flats[i].get(k, ()))
                       for i in ids for e in (boxes[i][2 * k], boxes[i][2 * k + 1]))
        cands = [float(f) for i in ids for f in flats[i].get(k, ()) if lo_ok < f < hi_ok]
        # gaps between the solids' extents along k
        iv = sorted((boxes[i][2 * k], boxes[i][2 * k + 1]) for i in ids)
        reach = b[2 * k]
        gaps = []
        for a0, a1 in iv:
            if a0 > reach + tight:
                gaps.append((reach, a0))
            reach = max(reach, a1)
        if b[2 * k + 1] > reach + tight:
            gaps.append((reach, b[2 * k + 1]))
        for g0, g1 in gaps:
            c = 0.5 * (g0 + g1)
            if lo_ok < c < hi_ok:
                cands.append(_round_within(c, g0 + 0.1 * (g1 - g0), g1 - 0.1 * (g1 - g0),
                                           0.4 * (g1 - g0)))
        cands = [v for v in cands if clear(v)]
        if cands:
            cut = min(cands, key=lambda v: abs(v - mid))
        else:
            cut = _round_within(mid, lo_ok, hi_ok, 0.1 * span[k])
            if not clear(cut):
                for d in np.linspace(0.01, 0.2, 20) * span[k]:
                    if clear(cut + d):
                        cut = cut + d
                        break
        lo, hi = b.copy(), b.copy()
        lo[2 * k + 1] = cut
        hi[2 * k] = cut
        n_lo = sum(1 for i in ids if _overlaps(lo, boxes[i], eps))
        n_hi = sum(1 for i in ids if _overlaps(hi, boxes[i], eps))
        if max(n_lo, n_hi) >= len(ids) and min(n_lo, n_hi) > 0 and span[k] < 0.05 * max_span:
            out.append((b, ids))                 # no progress (solids touch across every cut)
            continue
        todo += [hi, lo]
    out.sort(key=lambda bi: (bi[0][4], bi[0][2], bi[0][0]))
    return out


# --------------------------------------------------------------------------
# frames: a rotated part is written in its own TR frame
# --------------------------------------------------------------------------
def _dirs_of(s: Surface):
    if isinstance(s, Plane):
        return s.n
    if isinstance(s, (Cylinder, Cone, Torus)):
        return s.a
    return None


def _solid_frame(si: SolidInfo, sv: SurfaceSet, tol: Tolerances):
    """(R, O) if every plane normal / axis of the solid lies along one rotated
    orthonormal frame that is not the global one; else None."""
    eps = 1e-9
    dirs = [d for d in (_dirs_of(sv[g]) for g in si.surfs) if d is not None]
    if not dirs or all(np.max(np.abs(d)) > 1 - eps for d in dirs):
        return None
    d1 = next(d for d in dirs if np.max(np.abs(d)) <= 1 - eps)
    d2 = next((d for d in dirs if abs(abs(d @ d1) - 1) > eps), None)
    if d2 is None:
        from .geom import frame_for
        rows = list(frame_for(d1))
    else:
        if abs(d1 @ d2) > 1e-9:
            return None
        rows = [d1, d2, np.cross(d1, d2)]
    if any(not any(abs(abs(d @ r) - 1) < 1e-9 for r in rows) for d in dirs):
        return None
    # order and orient the rows so x', y', z' are as close as possible to x, y, z
    R = np.zeros((3, 3))
    left = list(range(3))
    for k in np.argsort([-max(abs(r[i]) for r in rows) for i in range(3)]):
        j = max(left, key=lambda j: abs(rows[j][k]))
        left.remove(j)
        R[k] = rows[j] if rows[j][k] >= 0 else -rows[j]
    if np.linalg.det(R) < 0:
        k = int(np.argmin([abs(R[i, i]) for i in range(3)]))
        R[k] = -R[k]
    # origin at the part's corner (the lowest plane offset along each frame axis), or
    # on the axis / at the centre of its first curved surface along axes with no plane
    o = []
    for k in range(3):
        offs = [(sv[g].d * (sv[g].n @ R[k])) for g in si.surfs
                if isinstance(sv[g], Plane) and abs(abs(sv[g].n @ R[k]) - 1) < 1e-9]
        if offs:
            o.append(min(offs))
            continue
        pts = [_anchor(sv[g]) for g in si.surfs if not isinstance(sv[g], Plane)]
        o.append(float(R[k] @ pts[0]) if pts else 0.0)
    O = R.T @ np.array(o)
    return R, O


def _anchor(s: Surface, near: Optional[np.ndarray] = None) -> np.ndarray:
    """A natural origin for a curved surface: apex, centre, or the axis point nearest ``near``."""
    if isinstance(s, Cylinder):
        return s.p0 if near is None else s.p0 + ((near - s.p0) @ s.a) * s.a
    if isinstance(s, Cone):
        return s.v
    return s.c


# --------------------------------------------------------------------------
# deck writing
# --------------------------------------------------------------------------
def _ascii(s: str) -> str:
    s = s.encode("ascii", "replace").decode("ascii").replace("$", "S")
    return re.sub(r"\s+", " ", s).strip()


def _wrap(head: str, body: str, tail: str, width: int = 80, indent: int = 6) -> List[str]:
    """MCNP card lines no wider than ``width``; continuation lines start with spaces."""
    words = body.split(" ")
    lines, cur = [], head
    for w in words:
        if len(cur) + 1 + len(w) > width and cur.strip():
            lines.append(cur.rstrip())
            cur = " " * indent + w
        else:
            cur = (cur + " " + w) if cur.strip() else cur + w
    if tail:
        if len(cur) + 2 + len(tail) > width:
            lines.append(cur.rstrip())
            cur = " " * indent + tail
        else:
            cur = cur + "  " + tail
    lines.append(cur.rstrip())
    return lines


def _material(name: str, mats) -> Tuple[int, float]:
    if mats:
        for pat, (m, rho) in mats.items():
            if fnmatch.fnmatch(name, pat):
                return int(m), float(rho)
    return 0, 0.0


@dataclass(eq=False)
class _Mac:
    """A macrobody that replaces some of a solid's literals."""
    kind: str
    params: List[float]
    frame: Optional[tuple]                 # (R, O) of the owner's TR frame, or None
    owner: SolidInfo
    members: Dict[int, Tuple[int, int]]    # global surface -> (facet number, owner's sign)


@dataclass
class _Plan:
    trees: Dict[int, tuple]                # solid index -> expression with macro literals
    extra: Dict[int, List[_Mac]]           # solid index -> its macros (literal len(surfs) + k)
    owned: Dict[int, _Mac]                 # global surface -> macro that replaces it
    scard: Dict[int, tuple]                # global surface -> (mnemonic, params, frame, flip)


def _g(x: float) -> str:
    return f"{x:.6g}"


def _own_frame(m: "macro.Macro"):
    """A skew RCC / TRC / BOX written in its own TR: origin at its base / corner, so
    the card holds only its dimensions (RCC 0 0 0 0 0 h r, RPP 0 a 0 b 0 c)."""
    from .geom import frame_for
    p = np.asarray(m.params, float)
    if m.kind in ("RCC", "TRC"):
        h = p[3:6]
        H = float(np.linalg.norm(h))
        if np.max(np.abs(h)) > H * (1 - 1e-12):
            return m.params, None, {}                     # already along an axis
        return [0, 0, 0, 0, 0, H, *p[6:]], (frame_for(h), p[0:3].copy()), {}
    if m.kind == "BOX":
        a = [p[3:6], p[6:9], p[9:12]]
        L = [float(np.linalg.norm(v)) for v in a]
        R = np.array([v / n for v, n in zip(a, L)])
        O = p[0:3].copy()
        remap = {}
        if np.linalg.det(R) < 0:                          # keep the frame right-handed:
            O = O + a[2]                                  # a3 reversed, so its end is now zmin
            R[2] = -R[2]
            remap = {5: 6, 6: 5}
        return [0, L[0], 0, L[1], 0, L[2]], (R, O), remap
    return m.params, None, {}


def _plan(conv: Conversion, opts: Options) -> _Plan:
    """Frames, macrobodies and the card each surface is written as."""
    tol, sv = opts.tol, conv.surfaces
    good = [si for si in conv.solids if si.expr is not None]
    frames = {si.index: _solid_frame(si, sv, tol) for si in good}
    users: Dict[int, Set[int]] = {}
    for si in good:
        for g in si.surfs:
            users.setdefault(g, set()).add(si.index)
    owned: Dict[int, _Mac] = {}
    trees: Dict[int, tuple] = {}
    extra: Dict[int, List[_Mac]] = {}
    for si in good:
        fr = frames[si.index]
        mine: List[_Mac] = []

        def written(j, fr=fr, si=si):
            g = si.surfs[j]
            return in_frame(sv[g], fr[0], fr[1], tol) if fr is not None else (sv[g], 1)

        def rewrite(t, si=si, fr=fr, mine=mine, written=written):
            if t[0] == "lit":
                return t
            if t[0] == "not":
                return ("not", rewrite(t[1]))
            items = [rewrite(x) for x in t[1]]
            if t[0] != "and" or not opts.macrobodies:
                return (t[0], items)
            lits = [(x[1], x[2]) for x in items if x[0] == "lit" and x[1] < len(si.surfs)
                    and si.surfs[x[1]] not in owned]
            cand = []
            for j, sg in lits:
                q, flip = written(j)
                cand.append((j, sg * flip, q))
            m = macro.find(cand)
            if m is None:
                return (t[0], items)
            sign = dict(lits)
            mem = {si.surfs[j]: (k, sign[j]) for j, k in m.facets.items()}
            if any(users[g] != {si.index} for g in mem):
                # a surface shared with another solid stays a plain surface: that solid
                # would otherwise have to refer to this one's facets (hard to read)
                return (t[0], items)
            params, mfr = m.params, fr
            if fr is None:
                params, mfr, remap = _own_frame(m)
                mem = {g: (remap.get(k, k), sg) for g, (k, sg) in mem.items()}
            mc = _Mac("RPP" if m.kind == "BOX" and mfr is not None else m.kind, params, mfr, si, mem)
            for g in mem:
                owned[g] = mc
            mine.append(mc)
            jm = len(si.surfs) + len(mine) - 1
            rest = [x for x in items if not (x[0] == "lit" and x[1] in m.facets)]
            out = [("lit", jm, -1)] + rest
            return out[0] if len(out) == 1 else ("and", out)

        trees[si.index] = rewrite(si.expr)
        extra[si.index] = mine
    # the card for every remaining surface: in the TR frame of the first rotated solid
    # that uses it when it is axis-aligned there, otherwise in global coordinates
    scard: Dict[int, tuple] = {}
    for si in good:
        fr = frames[si.index]
        for g in si.surfs:
            if g in scard or g in owned:
                continue
            if fr is not None:
                q, flip = in_frame(sv[g], fr[0], fr[1], tol)
                mn, params, Rq = q.card(tol)
                if Rq is None:
                    scard[g] = (mn, params, fr, flip)
                    continue
            mn, params, Rq = sv[g].card(tol)
            if Rq is None:
                scard[g] = (mn, params, None, 1)
                continue
            # a tilted surface of revolution gets its own TR with the origin on its axis
            # (apex, centre), so it reads CZ r / KZ 0 t^2 / TZ 0 0 0 R r r
            mid = 0.5 * (si.bbox[0::2] + si.bbox[1::2])
            frs = (Rq, _anchor(sv[g], mid))
            q, flip = in_frame(sv[g], frs[0], frs[1], tol)
            mn, params, _ = q.card(tol)
            scard[g] = (mn, params, frs, flip)
        # a tilted cylinder / cone / torus in its own TR: the planes of the same solid
        # across its axis (a cone's apex plane, a blind hole's bottom, a cap) go in
        # that TR too, as PZ (MCNP wants a two-sheet cone's ambiguity plane in the
        # cone's TR anyway, §5.5.3 detail 5)
        for g in si.surfs:
            c = sv[g]
            if not (isinstance(c, (Cylinder, Cone, Torus)) and g in scard):
                continue
            frc = scard[g][2]
            if frc is None or (fr is not None and frc is fr):
                continue
            for h in si.surfs:
                p = sv[h]
                if isinstance(p, Plane) and h not in owned and abs(abs(p.n @ c.a) - 1) < 1e-9 \
                        and (h not in scard or scard[h][2] is None):
                    q, flip = in_frame(p, frc[0], frc[1], tol)
                    mn, params, _ = q.card(tol)
                    scard[h] = (mn, params, frc, flip)
    return _Plan(trees, extra, owned, scard)


def _write(conv: Conversion, opts: Options) -> str:
    plan = _plan(conv, opts)
    text, order, framed = _render(conv, opts, plan, None)
    # MCNP: a surface with a TR must be numbered 1..999 (manual §5.3.1), so if any
    # is above that, number the transformed ones first and write the deck again
    if any(order[k] > 999 for k in framed):
        keys = sorted(order, key=lambda k: (k not in framed, order[k]))
        fixed = {k: i + 1 for i, k in enumerate(keys)}
        if any(fixed[k] > 999 for k in framed):
            conv.warnings.append(f"{len(framed)} transformed surfaces: more than MCNP's 999 allowed")
        text, order, framed = _render(conv, opts, plan, fixed)
    conv.surface_numbers = {k[1]: n for k, n in order.items() if k[0] == "s"}
    return text


def _render(conv: Conversion, opts: Options, plan: _Plan, fixed: Optional[Dict[tuple, int]]):
    tol = opts.tol
    sv = conv.surfaces
    owned, scard = plan.owned, plan.scard
    num: Dict[tuple, int] = {}
    users: Dict[tuple, List[str]] = {}

    def key_of(g: int) -> tuple:
        return ("m", id(owned[g])) if g in owned else ("s", g)

    def number(key: tuple, user: str) -> int:
        if key not in num:
            num[key] = fixed[key] if fixed else len(num) + 1
        lst = users.setdefault(key, [])
        if user not in lst:
            lst.append(user)
        return num[key]

    def literal(g: int, s: int, user: str) -> str:
        """Text for the half-space s (+1 / -1, global canonical sense) of surface g."""
        if g in owned:
            mc = owned[g]
            k, sm = mc.members[g]
            n = number(("m", id(mc)), user)
            return f"{'-' if s * sm > 0 else ''}{n}.{k}"   # inside the body is the negative side
        flip = scard[g][3] if g in scard else 1
        return f"{'-' if s * flip < 0 else ''}{number(('s', g), user)}"

    macs = {id(mc): mc for lst in plan.extra.values() for mc in lst}
    lines: List[str] = []
    title = opts.title or "Converted from CAD by cadcsg"
    lines.append(_ascii(title)[:80])
    stamp = datetime.date.today().isoformat()
    lines.append(f"c cadcsg {stamp}: {len(conv.solids)} solids, {len(conv.voids)} void cells, "
                 f"world box {' '.join(fmt(v, 1e-6) for v in conv.world)} cm")
    lines.append("c ---------------------------------------------------------- solids")
    part = opts.particles
    for si in conv.solids:
        si.cell = si.index + 1
    for si in conv.solids:
        if si.expr is None:
            lines.append(f"c cell {si.cell} '{_ascii(si.name)}' NOT CONVERTED: {si.error}")
            continue
        si.mat, si.density = _material(si.name, opts.materials)
        label = _ascii(si.name)
        mine = plan.extra[si.index]

        def name(j, s, si=si, label=label, mine=mine):
            if j >= len(si.surfs):
                n = number(("m", id(mine[j - len(si.surfs)])), label)
                return f"{'-' if s < 0 else ''}{n}"
            return literal(si.surfs[j], s, label)
        body = logic.render(plan.trees[si.index], name)
        head = f"{si.cell:<5d} {si.mat:<4d}" + (f" {_g(si.density)}" if si.mat else "")
        lines += _wrap(head, body, f"imp:{part}=1  $ {label}")
    # voids
    world = conv.world

    def box_literals(b: np.ndarray, user: str) -> List[str]:
        out = []
        for k in range(3):
            for side, val in ((1, b[2 * k]), (-1, b[2 * k + 1])):
                n = np.zeros(3)
                n[k] = 1.0
                out.append(literal(sv.add(Plane.make(n, n * val, tol)), side, user))
        return out

    if conv.voids:
        lines.append("c ---------------------------------------------------------- voids")
    next_cell = len(conv.solids) + 1
    good = {si.index for si in conv.solids if si.expr is not None}
    for vb, ids in conv.voids:
        user = f"void {next_cell}"
        body = " ".join(box_literals(vb, user) + [f"#{conv.solids[i].cell}" for i in ids if i in good])
        rng = " ".join(f"{'xyz'[k]} {fmt(vb[2 * k], 1e-6)}..{fmt(vb[2 * k + 1], 1e-6)}" for k in range(3))
        lines += _wrap(f"{next_cell:<5d} 0   ", body, f"imp:{part}=1  $ void box {rng}")
        next_cell += 1
    lits = box_literals(world, "graveyard")
    flip = [l[1:] if l.startswith("-") else "-" + l for l in lits]
    lines.append("c ---------------------------------------------------------- outside")
    lines += _wrap(f"{next_cell:<5d} 0   ", ":".join(flip), f"imp:{part}=0  $ graveyard")
    lines.append("")
    # surfaces
    trs: List[tuple] = []

    def tr_for(fr) -> int:
        R, O = fr
        for i, (Q, P) in enumerate(trs):
            if np.allclose(Q, R, atol=1e-12) and np.allclose(P, O, atol=1e-12):
                return i + 1
        trs.append((R, O))
        return len(trs)

    framed: Set[tuple] = set()
    for key, n in sorted(num.items(), key=lambda kv: kv[1]):
        who = ", ".join(users[key][:3]) + (f" +{len(users[key]) - 3}" if len(users[key]) > 3 else "")
        if key[0] == "m":
            mc = macs[key[1]]
            mn, params, fr = mc.kind, mc.params, mc.frame
        else:
            g = key[1]
            if g in scard:
                mn, params, fr, _ = scard[g]
            else:
                mn, params, Rq = sv[g].card(tol)
                fr = None if Rq is None else (Rq, np.zeros(3))
        if fr is not None:
            framed.add(key)
        trn = f" {tr_for(fr)}" if fr is not None else ""
        txt = " ".join(fmt(p, 1e-10) for p in params)
        lines += _wrap(f"{n:<5d}{trn} {mn}", txt, f"$ {who}")
    lines.append("")
    lines.append(f"mode {part}")
    used: Dict[int, List[str]] = {}
    for si in conv.solids:
        if si.expr is not None and si.mat:
            used.setdefault(si.mat, []).append(_ascii(si.name))
    for m, names in sorted(used.items()):
        who = ", ".join(names[:3]) + (f" +{len(names) - 3}" if len(names) > 3 else "")
        lines.append(f"c m{m}   <composition of material {m}: {who}>")
    for i, (R, O) in enumerate(trs, 1):
        vals = " ".join(fmt(v, 1e-12) for v in list(O) + list(R.ravel()))
        lines += _wrap(f"tr{i}", vals, "")
    return "\n".join(lines) + "\n", num, framed


# --------------------------------------------------------------------------
# verification
# --------------------------------------------------------------------------
def _verify(conv: Conversion, opts: Options, rng) -> Dict[str, object]:
    from . import csg
    model = csg.MCNPModel.from_string(conv.deck)
    rep: Dict[str, object] = {"backend": csg.backend, "cells": {}}
    worst = 0.0
    for si in conv.solids:
        if si.expr is None:
            continue
        bb = si.bbox
        pad = 0.02 * (bb[1::2] - bb[0::2]) + 1e-3
        lo, hi = bb[0::2] - pad, bb[1::2] + pad
        P = lo + rng.random((opts.verify, 3)) * (hi - lo)
        # plus points just inside / outside every face, where errors would be
        P = np.vstack([P, occ.face_samples(si.shape, per_face=11, rel=(1e-3,))])
        st = occ.Classifier(si.shape).states(P)
        ok = st >= 0                     # points on the CAD boundary (within tolerance) are skipped
        got = csg.cell_inside(model, si.cell, P[ok])
        bad = int(np.count_nonzero(got != (st[ok] == 1)))
        frac = bad / max(1, int(ok.sum()))
        worst = max(worst, frac)
        rep["cells"][si.cell] = {"name": si.name, "points": int(ok.sum()), "mismatch": bad,
                                 "on_boundary": int((~ok).sum())}
        if (~ok).sum() > 0.01 * len(st):
            conv.warnings.append(f"{si.name}: {int((~ok).sum())} check points classified 'on' "
                                 "the CAD solid (large tolerances in the CAD model?)")
    # whole world: every point in exactly one cell
    w = conv.world
    P = w[0::2] + rng.random((max(2000, opts.verify), 3)) * (w[1::2] - w[0::2])
    ids = csg.classify(model, P)
    rep["world_points"] = int(P.shape[0])
    rep["gaps"] = int(np.count_nonzero(ids == csg.GAP))
    rep["overlaps"] = int(np.count_nonzero(ids == csg.OVERLAP))
    if rep["overlaps"]:
        # which cells: usually solids that overlap in the CAD model itself
        Q = P[ids == csg.OVERLAP]
        inside = {si.cell: csg.cell_inside(model, si.cell, Q) for si in conv.solids
                  if si.expr is not None}
        pairs = set()
        for a in inside:
            for b in inside:
                if a < b and np.any(inside[a] & inside[b]):
                    pairs.add((a, b))
        rep["overlapping_cells"] = sorted(pairs)
        names = {si.cell: si.name for si in conv.solids}
        for a, b in sorted(pairs):
            conv.warnings.append(f"cells {a} and {b} overlap ('{names[a]}' and '{names[b]}' "
                                 "intersect in the CAD model)")
    rep["worst_cell_mismatch"] = worst
    return rep


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------
def cad_to_csg(source: Union[str, Sequence[Tuple[str, object]]], out: Optional[str] = None,
               options: Optional[Options] = None, scale: float = 0.1) -> Conversion:
    """Convert a STEP / BREP file (or [(name, solid)] in cm) to an MCNP deck.

    ``scale`` is the file-unit to cm factor (STEP is read in mm: 0.1).
    """
    opts = options or Options()
    occ.silence()
    named = occ.read_cad(source, scale) if isinstance(source, str) else list(source)
    rng = np.random.default_rng(opts.seed)
    solids: List[SolidInfo] = []
    for i, (nm, shp) in enumerate(named):
        for k, s in enumerate(occ.solids_of(shp) or [shp]):
            solids.append(SolidInfo(len(solids), nm if k == 0 else f"{nm} #{k + 1}", s,
                                    occ.bbox(s), occ.volume(s)))
    if not solids:
        raise ValueError("no solids found")
    if opts.world is not None:
        world = np.asarray(opts.world, float)
    else:
        lo = np.min([s.bbox[0::2] for s in solids], axis=0)
        hi = np.max([s.bbox[1::2] for s in solids], axis=0)
        pad = opts.margin * float(np.max(hi - lo)) + 1e-6
        world = np.array([v for k in range(3) for v in nice_outward(lo[k], hi[k], pad)])
    surfaces = SurfaceSet(opts.tol)
    conv = Conversion(solids, surfaces, world)
    say = opts.progress or (lambda msg: None)
    for si in solids:
        say(f"solid {si.index + 1} of {len(solids)}: {si.name}")
        _solid_expression(si, surfaces, world, opts, rng)
        if si.error:
            conv.warnings.append(f"{si.name}: {si.error}")
    say("void cells and deck")
    size = float(np.max(world[1::2] - world[0::2]))
    flats = []
    for si in solids:                       # axis-aligned planar faces on the bounding box
        fl: Dict[int, Set[float]] = {}
        for g in si.surfs:
            q = surfaces[g]
            if isinstance(q, Plane):
                k = _axis_index(q.n, 1e-12)
                if k is not None and min(abs(q.d - si.bbox[2 * k]), abs(q.d - si.bbox[2 * k + 1])) < 1e-5:
                    fl.setdefault(k, set()).add(q.d)
        flats.append(fl)
    conv.voids = _void_boxes(world, [s.bbox for s in solids], opts.void_max, 1e-3 * size, flats)
    conv.deck = _write(conv, opts)
    if opts.verify:
        conv.report = _verify(conv, opts, rng)
    if out:
        conv.write(out)
    return conv
