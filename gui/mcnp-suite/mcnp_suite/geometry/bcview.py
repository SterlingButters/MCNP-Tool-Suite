"""Surface boundary conditions drawn in the plotter, as what a particle meets there.

A reflecting surface (``*j``) is a mirror: beyond it the particle sees the model again,
mirrored, so the model's mirror image is drawn there, faint. A periodic pair (``j -k``)
repeats the model: the copies one period away on either side are drawn. A white boundary
(``+j``) sends particles back with a cosine distribution, an image of nothing in
particular: it is drawn frosted. The surfaces themselves are tinted by kind (planes as
the polygon they make in the view's box, other surfaces as their iso-surface in it).

    read(text) -> [Boundary]                       the deck's surfaces that carry one
    overlay(bcs, view, planes) -> {"faces", "ghosts", "edges"} payloads, notes
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

COLORS = {"specular": (120, 205, 255), "white": (236, 238, 242), "periodic": (178, 128, 255)}
LABELS = {"specular": "mirror (*)", "white": "white (+)", "periodic": "periodic"}
MAX_GHOST_TRIANGLES = 600_000
GRID = 40                       # samples per box edge for a curved surface's iso-surface


@dataclass
class Boundary:
    id: int
    kind: str                   # specular | white | periodic
    partner: Optional[int]
    plane: Optional[Tuple[np.ndarray, float]]      # unit n, d (n.x = d) for a plane
    surface: object                                # mcnpcsg Surface


def _f(s, P: np.ndarray) -> np.ndarray:
    """The surface's function at points P (n, 3): a macrobody's is the largest of its
    facets' (inside: all negative)."""
    vals = [np.asarray(s.eval_piece(k, P[:, 0], P[:, 1], P[:, 2]), float).ravel()
            for k in range(len(s.pieces))]
    return np.max(vals, axis=0) if len(vals) > 1 else vals[0]


def _as_plane(s) -> Optional[Tuple[np.ndarray, float]]:
    """(unit normal, d) when the surface is one plane (TR included), else None."""
    if s.macro or len(s.pieces) != 1:
        return None
    P = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [0.37, -1.3, 2.1]], float)
    v = _f(s, P)
    g = v[1:4] - v[0]
    if not np.isfinite(v).all() or abs(v[0] + P[4] @ g - v[4]) > 1e-9 * (1 + abs(v).max()):
        return None
    nn = float(np.linalg.norm(g))
    if nn == 0:
        return None
    return g / nn, float(-v[0] / nn)


def read(text: str) -> List[Boundary]:
    """The surfaces with a boundary condition (mcnpcsg reads the cards as MCNP does; the
    model the other views of this edit read)."""
    from ..siblings import ensure_path
    ensure_path()
    from . import csg_model
    try:
        m = csg_model(text or "")
    except Exception:                                   # noqa: BLE001 - the deck mid-edit
        return []
    out = []
    for sid, s in m.surfaces.items():
        kind = "periodic" if s.periodic else {"*": "specular", "+": "white"}.get(s.reflect)
        if kind is None or not s.supported:
            continue
        out.append(Boundary(int(sid), kind, abs(int(s.periodic)) if s.periodic else None,
                            _as_plane(s), s))
    return out


def plane_polygon(n, d, lo, hi) -> np.ndarray:
    """The polygon (k, 3) where the plane n.x = d crosses the box, in order (empty when
    it misses the box)."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    C = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1])
                  for z in (lo[2], hi[2])])
    edges = [(a, b) for a in range(8) for b in range(a + 1, 8)
             if np.count_nonzero(C[a] != C[b]) == 1]
    s = C @ n - d
    pts = []
    for a, b in edges:
        if s[a] == 0:
            pts.append(C[a])
        if s[a] * s[b] < 0:
            t = s[a] / (s[a] - s[b])
            pts.append(C[a] + t * (C[b] - C[a]))
    if len(pts) < 3:
        return np.zeros((0, 3))
    P = np.unique(np.round(np.array(pts), 12), axis=0)
    if len(P) < 3:
        return np.zeros((0, 3))
    c = P.mean(0)
    u = np.cross(n, [1, 0, 0] if abs(n[0]) < 0.9 else [0, 1, 0])
    u /= np.linalg.norm(u)
    v = np.cross(n, u)
    ang = np.arctan2((P - c) @ v, (P - c) @ u)
    return P[np.argsort(ang)]


def surface_mesh(b: Boundary, lo, hi) -> Tuple[np.ndarray, np.ndarray]:
    """(V, F) of the boundary surface inside the box: a plane's polygon as a fan, any other
    surface as its iso-surface on a GRID³ sampling of the box."""
    if b.plane is not None:
        P = plane_polygon(*b.plane, lo, hi)
        if not len(P):
            return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
        c = P.mean(0)
        V = np.vstack([c, P])
        k = len(P)
        F = np.array([[0, 1 + i, 1 + (i + 1) % k] for i in range(k)])
        return V, F
    from skimage.measure import marching_cubes
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    ax = [np.linspace(lo[i], hi[i], GRID) for i in range(3)]
    X, Y, Z = np.meshgrid(*ax, indexing="ij")
    vals = _f(b.surface, np.c_[X.ravel(), Y.ravel(), Z.ravel()]).reshape(X.shape)
    if not (vals.min() < 0 < vals.max()):
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    V, F, _, _ = marching_cubes(vals, 0.0, spacing=tuple((hi - lo) / (GRID - 1)))
    return V + lo, F.astype(np.int64)


def _kept(P, planes) -> np.ndarray:
    keep = np.ones(len(P), bool)
    for n, d in planes or []:
        keep &= P @ np.asarray(n, float) <= float(d) + 1e-9
    return keep


def images(bcs: Sequence[Boundary]) -> List[Tuple[str, np.ndarray, np.ndarray, int]]:
    """The model's images beyond its boundaries: (kind, A, t, surface) with x' = A x + t:
    each mirror plane's reflection, each periodic pair's shift by one period both ways, and
    for two mirrors that meet, the image in both ("double")."""
    out = []
    by = {b.id: b for b in bcs}
    done = set()
    for b in bcs:
        if b.plane is None:
            continue
        n, d = b.plane
        if b.kind == "specular":
            A = np.eye(3) - 2 * np.outer(n, n)
            out.append(("specular", A, 2 * d * n, b.id))
        elif b.kind == "periodic" and b.partner in by and by[b.partner].plane is not None \
                and frozenset((b.id, b.partner)) not in done:
            done.add(frozenset((b.id, b.partner)))
            n2, d2 = by[b.partner].plane
            if abs(abs(n @ n2) - 1) > 1e-9:
                continue
            shift = (d2 * np.sign(n @ n2) - d) * n           # from this plane to its partner
            out += [("periodic", np.eye(3), shift, b.id), ("periodic", np.eye(3), -shift, b.id)]
    mirrors = [(A, t, s) for k, A, t, s in out if k == "specular"]
    for i, (A1, t1, s1) in enumerate(mirrors):             # two mirrors that meet: the
        for A2, t2, s2 in mirrors[i + 1:]:                 # image in both (a quarter cell's
            n1 = (np.eye(3) - A1)[:, np.argmax(np.abs(np.diag(np.eye(3) - A1)))]   # full one)
            n2 = (np.eye(3) - A2)[:, np.argmax(np.abs(np.diag(np.eye(3) - A2)))]
            if abs(abs(n1 @ n2) / (np.linalg.norm(n1) * np.linalg.norm(n2)) - 1) < 1e-9:
                continue                                   # parallel: they never meet
            out.append(("double", A1 @ A2, A1 @ t2 + t1, s1))
    return out


def overlay(bcs: Sequence[Boundary], view, planes=None) -> Tuple[Dict[str, Optional[dict]],
                                                                  List[str]]:
    """The payloads: "faces" (the boundary surfaces, tinted by kind), "edges" (their
    outlines, and a line joining each periodic pair), "ghosts" (the model's images beyond
    its mirror and periodic planes, from a deck drawn as solids); None for an empty one."""
    from mcnpviz.scene import payload
    lo, hi = view.scene.lo, view.scene.hi
    notes: List[str] = []
    Vs, Fs, Cs = [], [], []
    segs, scol = [], []
    base = 0
    centre: Dict[int, np.ndarray] = {}
    for b in bcs:
        V, F = surface_mesh(b, lo, hi)
        if not len(F):
            continue
        c = COLORS[b.kind]
        Vs.append(V)
        Fs.append(F + base)
        Cs.append(np.tile(c, (len(F), 1)))
        base += len(V)
        if b.plane is not None:
            P = V[1:]
            centre[b.id] = V[0]
            k = len(P)
            segs += [(P[i], P[(i + 1) % k]) for i in range(k)]
            scol += [c] * k
    for b in bcs:
        if b.kind == "periodic" and b.partner in centre and b.id in centre and b.id < b.partner:
            segs.append((centre[b.id], centre[b.partner]))
            scol.append(COLORS["periodic"])
    out: Dict[str, Optional[dict]] = {"faces": None, "edges": None, "ghosts": None}
    if Fs:
        V, F, C = np.vstack(Vs), np.vstack(Fs), np.vstack(Cs)
        keep = _kept(V[F].mean(1), planes)
        if keep.any():
            out["faces"] = payload(V, [F[keep]], "polys", colors=C[keep].astype(np.uint8))
    if segs:
        S = np.array(segs)
        keep = _kept(S.mean(1), planes)
        if keep.any():
            P = S[keep].reshape(-1, 3)
            out["edges"] = payload(P, [np.arange(len(P)).reshape(-1, 2)], "lines",
                                   colors=np.array(scol, np.uint8)[keep])
    tg = getattr(view, "tg", None)
    ims = images(bcs)
    if ims and tg is not None:
        T = len(tg.F)
        if T * len(ims) > MAX_GHOST_TRIANGLES:
            notes.append(f"the model's images beyond its boundaries aren't drawn "
                         f"({T * len(ims):,} triangles)")
        else:
            rgb = view.rgb[tg.owner - 1]
            Vs, Fs, Cs = [], [], []
            for k, (kind, A, t, _sid) in enumerate(ims):
                V = tg.V @ A.T + t
                F = tg.F[:, ::-1] if np.linalg.det(A) < 0 else tg.F  # a mirror turns faces
                keep = _kept(V[F].mean(1), planes)
                Vs.append(V)
                Fs.append(F[keep] + k * len(tg.V))
                Cs.append(rgb[keep])
            F = np.vstack(Fs)
            if len(F):
                out["ghosts"] = payload(np.vstack(Vs), [F], "polys",
                                        colors=np.vstack(Cs).astype(np.uint8))
    elif ims:
        notes.append("the model's images beyond its boundaries are drawn over solids only")
    return out, notes


def summary(bcs: Sequence[Boundary]) -> List[Tuple[str, str]]:
    """(kind label, "1, 2" or "3 ↔ 4") per kind present."""
    out = []
    for kind in ("specular", "white", "periodic"):
        ids = [b for b in bcs if b.kind == kind]
        if not ids:
            continue
        if kind == "periodic":
            pairs = sorted({tuple(sorted((b.id, b.partner or 0))) for b in ids})
            txt = ", ".join(f"{a} ↔ {c}" for a, c in pairs)
        else:
            txt = ", ".join(str(b.id) for b in ids)
        out.append((kind, txt))
    return out
