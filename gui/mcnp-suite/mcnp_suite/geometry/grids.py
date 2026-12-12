"""Mesh grids drawn over the geometry: the deck's FMESH tallies, its MESH card (the
weight-window generator's superimposed mesh) and the weight-window file the deck reads.

A grid is rectangular (``xyz``: edges along x, y, z), cylindrical (``cyl``: r, height along
the axis from the origin, θ in revolutions from VEC) or spherical (``sph``: r, the polar
angle φ from the axis and θ, in revolutions) the way FMESH (xyz, cyl), the MESH card (all
three) and the WWINP file (all three) define them (manual §5.11.2, §5.12, Appendix A). The
MESH card's angles may be in revolutions, radians or degrees (told apart by the last
entry: 0.5 / 1, π / 2π, 180 / 360, Detail 5).

An FMESH with ``TR = n`` is given in TRn's auxiliary system, as a surface with TRn is
(§5.11.2 Detail 8): its grid is built there and carried into the main system by the deck's
TRn exactly as the geometry's surfaces are (``mcnpcsg``), so the two agree.

``outside``: how much of a grid's volume lies beyond the geometry — in no cell of the real
world, or in a cell of zero importance for its particle — at once from points spread
evenly through its volume, classified as the geometry check classifies (a mesh tallying
there spends memory and time on bins no particle reaches). Meanwhile the exact share is
worked out in a process of its own (``exact_start``: ``geometry.certify``, no points),
and replaces the quick one when it is known (``from_deck`` applies it).

In 3-D a grid is drawn as lines on its outer faces (so it reads as a cage, not a fog of
lines), clipped by the plotter's cut planes; in a 2-D slice as the boundaries between its
cells where the slice crosses it (any slice orientation, any geometry).

    from_deck(text) -> [Grid]              FMESH cards, then the MESH card (with warnings)
    from_ww(path) -> Grid | None           a WWINP / WWOUT file
    outside(model, grid) -> fraction       of its volume beyond the geometry (quick)
    exact_start(text) -> bool              the exact shares being worked out (pending)
    exact_state(text) -> pending | done | None;  flips(text) -> what the exact ones changed
    lines(grid) -> (points (N, 3), segments (M, 2))
    clip(points, segments, planes) -> (points, segments)   kept where n·x ≤ d of each
    index(grid, P (…, 3)) -> (…) int       the grid cell of each point, -1 outside
    boundaries(grid, P (H, W, 3)) -> (H, W) bool   where the cell changes (a slice's pixels)
"""
from __future__ import annotations

import hashlib
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import numpy as np

COLORS = {"mesh": (239, 82, 181), "ww": (255, 209, 102)}
WARN_OUTSIDE = 0.005                       # warn above this fraction beyond the geometry
SAMPLES = 40_000                           # points spread through a grid for ``outside``
EXACT_TOL = 1e-4                           # the exact share: to this share of its volume
_CACHE: "OrderedDict[str, list]" = OrderedDict()
FMESH_COLORS = [(53, 221, 235), (155, 227, 122), (163, 160, 255), (255, 138, 91)]
ARC = 72                                   # segments per revolution of a circle


@dataclass
class Grid:
    name: str                              # "FMESH14:n", "MESH (WWG)", "windows.ww"
    kind: str                              # fmesh | mesh | ww (its colour)
    geometry: str                          # xyz | cyl | sph
    edges: Tuple[np.ndarray, np.ndarray, np.ndarray]
    origin: np.ndarray = field(default_factory=lambda: np.zeros(3))
    axis: np.ndarray = field(default_factory=lambda: np.array([0.0, 0.0, 1.0]))
    vector: np.ndarray = field(default_factory=lambda: np.array([1.0, 0.0, 0.0]))
    note: str = ""
    rgb: Optional[Tuple[int, int, int]] = None
    tr: Optional[Tuple[np.ndarray, np.ndarray]] = None   # (A, b): r_aux = A r_main + b
    particle: str = "n"
    beyond: Optional[float] = None         # fraction of its volume beyond the geometry
    exact: Optional[bool] = None           # … worked out exactly; False: it can't be
                                           #   (the points' is all), None: not yet
    quick: Optional[float] = None          # … the quick estimate, once the exact is known

    @property
    def shape(self) -> Tuple[int, int, int]:
        return tuple(e.size - 1 for e in self.edges)            # type: ignore[return-value]

    @property
    def color(self) -> Tuple[int, int, int]:
        return self.rgb or COLORS.get(self.kind, FMESH_COLORS[0])

    @property
    def warning(self) -> str:
        """What is wrong with it, for the read-outs ("" when nothing)."""
        if self.beyond is not None and self.beyond > WARN_OUTSIDE:
            how = ("exactly" if self.exact else "about, from points" +
                   ("" if self.exact is False else "; the exact share follows"))
            return (f"{100 * self.beyond:.3g} % of its volume is outside the geometry (in "
                    f"no cell, or where {self.particle} has zero importance) — {how}")
        return ""

    @property
    def short_warning(self) -> str:
        if self.beyond is not None and self.beyond > WARN_OUTSIDE:
            return (f"⚠ {'' if self.exact else '≈ '}{100 * self.beyond:.3g} % outside the "
                    "geometry")
        return ""

    def label(self) -> str:
        """A short name: FMESH54:n 6×8×12 (cyl)."""
        i, j, k = self.shape
        return f"{self.name} {i}×{j}×{k} ({self.geometry})"

    def describe(self) -> str:
        i, j, k = self.shape
        what = {"cyl": "r × z × θ", "sph": "r × φ × θ"}.get(self.geometry, "x × y × z")
        return f"{self.name}: {i} × {j} × {k} ({what})" + (f" · {self.note}" if self.note else "")

    def frame(self) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(axis, θ = 0 direction, their cross product), orthonormal (cylindrical)."""
        a = self.axis / (np.linalg.norm(self.axis) or 1.0)
        v = self.vector - (self.vector @ a) * a
        if np.linalg.norm(v) < 1e-9:                         # VEC along the axis: any other
            v = np.eye(3)[int(np.argmin(np.abs(a)))]
            v = v - (v @ a) * a
        v = v / np.linalg.norm(v)
        return a, v, np.cross(a, v)


# ============================================================================== reading
def _floats(tokens) -> List[float]:
    out = []
    for t in tokens or []:
        try:
            out.append(float(t))
        except ValueError:
            pass
    return out


def _edges(start: float, bounds: Sequence[float], ints: Sequence[float]) -> np.ndarray:
    """Fine-mesh edges from a start and coarse upper bounds, each split in ``ints``."""
    counts = [max(1, int(n)) for n in ints] if ints else [1] * len(bounds)
    e = [start]
    for b, n in zip(bounds, counts + [1] * (len(bounds) - len(counts))):
        e += list(np.linspace(e[-1], b, n + 1)[1:])
    return np.array(e, float)


def _revolutions(values: List[float], half: bool) -> List[float]:
    """Angles in revolutions, from revolutions, radians or degrees as the last entry
    tells (MESH card, Detail 5: 0.5 / π / 180 for φ, 1 / 2π / 360 for θ)."""
    if not values:
        return values
    last, full = values[-1], (0.5 if half else 1.0)
    for unit in (full, math.pi * 2 * full, 360.0 * full):
        if abs(last - unit) < 1e-3 * unit:
            return [v * full / unit for v in values]
    return values if last <= full + 1e-9 else [v * full / (360.0 * full) for v in values]


def _from_keywords(name: str, kind: str, kw: dict, model=None, units: bool = False) \
        -> Optional[Grid]:
    """A grid from FMESH / MESH keywords; ``units``: angles may be radians or degrees (the
    MESH card; FMESH's are revolutions)."""
    geom = str((kw.get("GEOM") or ["xyz"])[0]).strip().upper()
    o = np.array((_floats(kw.get("ORIGIN")) + [0.0, 0.0, 0.0])[:3], float)
    axs = np.array((_floats(kw.get("AXS")) or [0.0, 0.0, 1.0])[:3], float)
    vec = np.array((_floats(kw.get("VEC")) or [1.0, 0.0, 0.0])[:3], float)
    if geom in ("CYL", "RZT", "SPH", "RPT"):
        sph = geom in ("SPH", "RPT")
        j = _floats(kw.get("JMESH"))
        k = _floats(kw.get("KMESH")) or [1.0]
        if units:
            k = _revolutions(k, False)
            j = _revolutions(j, True) if sph else j
        r = _edges(0.0, _floats(kw.get("IMESH")), _floats(kw.get("IINTS")))
        jj = _edges(0.0, j or ([0.5] if sph else []), _floats(kw.get("JINTS")))
        t = _edges(0.0, k, _floats(kw.get("KINTS")))
        if r.size < 2 or jj.size < 2:
            return None
        g = Grid(name, kind, "sph" if sph else "cyl", (r, jj, t), o, axs, vec)
    elif geom in ("XYZ", "REC"):
        e = tuple(_edges(o[a], _floats(kw.get(f"{c}MESH")), _floats(kw.get(f"{c}INTS")))
                  for a, c in enumerate("IJK"))
        if any(x.size < 2 for x in e):
            return None
        g = Grid(name, kind, "xyz", e, o)                            # type: ignore[arg-type]
    else:
        return None
    n = _floats(kw.get("TR"))
    if n:
        n = int(n[0])
        try:
            if model is None:
                raise ValueError("the deck's geometry can't be read")
            T = model.transform(n)
            g.tr = (np.asarray(T.A, float), np.asarray(T.b, float))
            g.note = f"TR{n}"
        except Exception as e:                       # noqa: BLE001 - said in the read-out
            g.note = f"TR{n} not applied: {e}"
    return g


def _model(text: str):
    """The deck's geometry (mcnpcsg), or None when it can't be read."""
    try:
        from ..siblings import ensure_path
        ensure_path()
        from mcnpcsg import MCNPModel
        return MCNPModel.from_string((text or "") + "\n")
    except Exception:                                # noqa: BLE001 - no geometry: no checks
        return None


def from_deck(text: str, check: bool = True) -> List[Grid]:
    """The deck's FMESH tallies and its MESH card, as grids (cards that can't be read are
    left out); with ``check``, each one's part beyond the geometry (``outside``). Cached
    by what they depend on (``text_key``)."""
    key = f"{check}:{text_key(text)}"
    if key in _CACHE:
        _CACHE.move_to_end(key)
        return _exact_applied(_CACHE[key], text) if check else _CACHE[key]
    from ..deck import cardio
    from ..deck.model import fmesh_keywords
    model = _model(text)
    out: List[Grid] = []
    for head, card in cardio.data_cards(text or "").items():
        if head.upper().startswith("FMESH"):
            name, _, part = head.partition(":")
            name = name.upper() + (f":{part.lower()}" if part else "")       # as F cards read
            g = _from_keywords(name, "fmesh", fmesh_keywords(list(card.tokens)), model)
            if g is not None:
                g.rgb = FMESH_COLORS[len(out) % len(FMESH_COLORS)]
                g.particle = (head.split(":", 1)[1] if ":" in head else "n").lower()[:1]
                out.append(g)
    kw, _ = cardio.read_keywords(cardio.get(text or "", "MESH"))
    if kw:
        g = _from_keywords("MESH (WWG)", "mesh",
                           {k.upper(): str(v).split() for k, v in kw.items()}, model,
                           units=True)
        if g is not None:
            out.append(g)
    if check and model is not None:
        for g in out:
            try:
                g.beyond = outside(model, g)
            except Exception:                        # noqa: BLE001 - no warning then
                g.beyond = None
    _CACHE[key] = out
    while len(_CACHE) > 8:
        _CACHE.popitem(last=False)
    if check and any(g.beyond is not None for g in out):
        exact_start(text)
        return _exact_applied(out, text)
    return out


# ------------------------------------------------------------------ the exact shares
_EXACT: "OrderedDict[str, dict]" = OrderedDict()     # deck sha -> {grid name: share}
_RUN = {"sha": None, "jid": None}
_LOCK = threading.Lock()                             # (callbacks run side by side)


def text_key(text: str) -> str:
    """The deck's key for its grids and their shares beyond the geometry: what they
    depend on — the geometry as drawn (cells, surfaces, TR, IMP … ``views.drawn_text``)
    and the FMESH and MESH cards — so editing anything else (NPS, the source, a tally)
    neither samples again nor starts another exact job."""
    from ..deck import cardio
    try:
        from .views import drawn_text
        geo = drawn_text(text or "")
    except Exception:                                # noqa: BLE001 - mid-edit: all of it
        geo = text or ""
    cards = [f"{h} {' '.join(c.tokens)}" for h, c in cardio.data_cards(text or "").items()
             if h.upper().startswith("FMESH") or h.upper() == "MESH"]
    return hashlib.sha1(f"{geo}\0{chr(10).join(cards)}".encode()).hexdigest()


def refine(report, text: str) -> dict:
    """Each grid's exact share beyond the geometry (``geometry.certify``, to within
    ``EXACT_TOL`` of its volume), by name: the background job ``exact_start`` runs (None
    for a grid it can't do — spherical, a part of a turn)."""
    from . import certify
    model = _model(text)
    out = {}
    if model is None:
        return out
    for g in from_deck(text, check=False):
        report(f"{g.name}: the exact share outside the geometry")
        try:
            out[g.name] = float(certify.outside_volume(model, g, tol=EXACT_TOL).fraction)
        except (NotImplementedError, ValueError):
            out[g.name] = None
    return out


def exact_start(text: str) -> bool:
    """Start working out the deck's grids' exact shares (in a process of its own; one at a
    time — another deck's is stopped); True while they are pending."""
    from .. import jobs
    sha = text_key(text)
    with _LOCK:
        if sha in _EXACT:
            return False
        if _RUN["sha"] == sha:
            j = jobs.get(_RUN["jid"])
            return j is not None and j.status == "running"
        jobs.cancel(_RUN["jid"])
        _RUN["sha"], _RUN["jid"] = sha, jobs.start_process(
            "grids", "mcnp_suite.geometry.grids:refine", text)
        return True


def exact_state(text: str) -> Optional[str]:
    """"done" (``from_deck`` gives the exact shares), "pending", or None (not started, or
    it failed: the quick ones stay)."""
    from .. import jobs
    sha = text_key(text)
    with _LOCK:
        if sha in _EXACT:
            return "done"
        if _RUN["sha"] != sha:
            return None
        j = jobs.get(_RUN["jid"])
        if j is None:
            return None
        if j.status == "running":
            return "pending"
        if j.status in ("done", "error"):        # (failed: the quick shares are all)
            _EXACT[sha] = j.result if j.status == "done" and isinstance(j.result, dict) \
                else {}
            while len(_EXACT) > 16:
                _EXACT.popitem(last=False)
            return "done"
        return None


def _exact_applied(grids: List[Grid], text: str) -> List[Grid]:
    import dataclasses
    ex = _EXACT.get(text_key(text))
    if ex is None:
        return grids
    out = []
    for g in grids:
        v = ex.get(g.name)
        if g.beyond is None:
            out.append(g)
        elif v is None:
            out.append(dataclasses.replace(g, exact=False))
        else:
            out.append(dataclasses.replace(g, beyond=v, exact=True, quick=g.beyond))
    return out


def flips(text: str) -> List[Tuple[str, float, float]]:
    """The grids whose warning the exact share turned on or off: (name, quick, exact)."""
    return [(g.name, g.quick, g.beyond) for g in from_deck(text)
            if g.exact and g.quick is not None
            and (g.quick > WARN_OUTSIDE) != (g.beyond > WARN_OUTSIDE)]


def from_ww(path: Optional[str]) -> Optional[Grid]:
    """The mesh of a weight-window file (None when there is none, or it can't be read, or
    it is spherical)."""
    import os
    if not path or not os.path.isfile(path):
        return None
    try:
        from ..siblings import ensure_path
        ensure_path()
        from mcnpviz import wwio
        if not wwio.is_ww(path):
            return None
        m = wwio.read(path)
    except Exception:                       # noqa: BLE001 - not a grid to draw
        return None
    if m.geometry not in ("xyz", "cyl", "sph"):
        return None
    e = tuple(np.asarray(x, float) for x in m.edges)
    if m.geometry != "xyz":                 # (wwio: r, then z or φ, then θ; revolutions)
        return Grid(os.path.basename(path), "ww", m.geometry, e, np.asarray(m.origin, float),
                    np.asarray(m.axis, float), np.asarray(m.vector, float))
    return Grid(os.path.basename(path), "ww", "xyz", e)              # type: ignore[arg-type]


def _to_main(g: Grid, P: np.ndarray) -> np.ndarray:
    """Points in the grid's own (auxiliary) system, in the main system."""
    if g.tr is None:
        return P
    A, b = g.tr
    return (np.asarray(P, float) - b) @ A


def _to_aux(g: Grid, P: np.ndarray) -> np.ndarray:
    if g.tr is None:
        return np.asarray(P, float)
    A, b = g.tr
    return np.asarray(P, float) @ A.T + b


def _sph_at(g: Grid, frame, r, ph, th):
    a, e1, e2 = frame
    ph, th = 2 * math.pi * ph, 2 * math.pi * th
    return g.origin + r * (math.cos(ph) * a + math.sin(ph) * (math.cos(th) * e1
                                                                + math.sin(th) * e2))


def sample(g: Grid, n: int = SAMPLES, seed: int = 0) -> np.ndarray:
    """``n`` points spread evenly through the grid's volume, in the main system."""
    rng = np.random.default_rng(seed)
    u = rng.random((n, 3))
    if g.geometry == "xyz":
        lo = np.array([e[0] for e in g.edges])
        hi = np.array([e[-1] for e in g.edges])
        P = lo + u * (hi - lo)
    else:
        a, e1, e2 = g.frame()
        r, j, t = g.edges
        th = 2 * math.pi * (t[0] + u[:, 2] * (t[-1] - t[0]))
        if g.geometry == "cyl":
            rr = np.sqrt(r[0] ** 2 + u[:, 0] * (r[-1] ** 2 - r[0] ** 2))
            hh = j[0] + u[:, 1] * (j[-1] - j[0])
            P = g.origin + hh[:, None] * a + rr[:, None] * (
                np.cos(th)[:, None] * e1 + np.sin(th)[:, None] * e2)
        else:
            rr = np.cbrt(r[0] ** 3 + u[:, 0] * (r[-1] ** 3 - r[0] ** 3))
            c0, c1 = math.cos(2 * math.pi * j[0]), math.cos(2 * math.pi * j[-1])
            cp = c0 + u[:, 1] * (c1 - c0)
            sp = np.sqrt(np.clip(1 - cp ** 2, 0, None))
            P = g.origin + rr[:, None] * (cp[:, None] * a + sp[:, None] * (
                np.cos(th)[:, None] * e1 + np.sin(th)[:, None] * e2))
    return _to_main(g, P)


def outside(model, g: Grid, n: int = SAMPLES) -> float:
    """The fraction of the grid's volume beyond the geometry: points in no cell of the
    real world, or in a cell of zero importance for the grid's particle."""
    from mcnpcsg.evaluate import WHY_GAP, Classifier
    P = sample(g, n)
    clf = Classifier(model)
    leaf, _, _ = clf.run(P[:, 0], P[:, 1], P[:, 2])
    out = (clf.why == WHY_GAP) & (clf.where == 0)
    dead = {cid for cid, c in model.cells.items()
            if (c.importance.get(g.particle) == 0 if g.particle in c.importance
                else c.dead)}
    if dead:
        out |= np.isin(leaf, list(dead))
    return float(out.mean())


# ================================================================================ 3-D
def lines(g: Grid) -> Tuple[np.ndarray, np.ndarray]:
    """The grid's lines on its outer faces: (points, segments)."""
    P: List[np.ndarray] = []

    def seg(a, b):
        P.append(np.asarray(a, float))
        P.append(np.asarray(b, float))

    if g.geometry == "xyz":
        x, y, z = g.edges
        for zz in (z[0], z[-1]):                          # bottom and top
            for xx in x:
                seg((xx, y[0], zz), (xx, y[-1], zz))
            for yy in y:
                seg((x[0], yy, zz), (x[-1], yy, zz))
        for yy in (y[0], y[-1]):                          # front and back
            for xx in x:
                seg((xx, yy, z[0]), (xx, yy, z[-1]))
            for zz in z:
                seg((x[0], yy, zz), (x[-1], yy, zz))
        for xx in (x[0], x[-1]):                          # left and right
            for yy in y:
                seg((xx, yy, z[0]), (xx, yy, z[-1]))
            for zz in z:
                seg((xx, y[0], zz), (xx, y[-1], zz))
    elif g.geometry == "sph":
        fr = g.frame()
        r, ph, t = g.edges
        full = t[-1] - t[0] >= 1.0 - 1e-9
        ts = list(t[:-1] if full else t)

        def path(f, n):                     # a polyline of n pieces along f(s), s in 0…1
            pts = [f(s) for s in np.linspace(0.0, 1.0, n + 1)]
            for p0, p1 in zip(pts[:-1], pts[1:]):
                seg(p0, p1)

        R = r[-1]
        span_t = max(8, int(math.ceil(ARC * (t[-1] - t[0]))))
        span_p = max(8, int(math.ceil(ARC * (ph[-1] - ph[0]))))
        for pp in ph:                       # latitude circles on the outer sphere
            if 1e-9 < pp < 0.5 - 1e-9:
                path(lambda s, pp=pp: _sph_at(g, fr, R, pp, t[0] + s * (t[-1] - t[0])), span_t)
        for tt in ts:                       # meridians on the outer sphere
            path(lambda s, tt=tt: _sph_at(g, fr, R, ph[0] + s * (ph[-1] - ph[0]), tt), span_p)
        for pp in (ph[0], ph[-1]):          # cones where φ stops short of the poles
            if 1e-9 < pp < 0.5 - 1e-9:
                for tt in ts:
                    seg(_sph_at(g, fr, r[0], pp, tt), _sph_at(g, fr, R, pp, tt))
                for rr in r[1:-1]:
                    path(lambda s, rr=rr, pp=pp: _sph_at(g, fr, rr, pp,
                                                         t[0] + s * (t[-1] - t[0])), span_t)
        if not full:                        # the half-planes where θ stops
            for tt in (t[0], t[-1]):
                for pp in ph:
                    seg(_sph_at(g, fr, r[0], pp, tt), _sph_at(g, fr, R, pp, tt))
                for rr in r[1:-1]:
                    path(lambda s, rr=rr, tt=tt: _sph_at(g, fr, rr, ph[0] + s * (ph[-1] - ph[0]),
                                                         tt), span_p)
    else:
        a, e1, e2 = g.frame()
        r, h, t = g.edges
        full = t[-1] - t[0] >= 1.0 - 1e-9

        def at(rr, hh, tt):
            ang = 2 * math.pi * tt
            return g.origin + hh * a + rr * (math.cos(ang) * e1 + math.sin(ang) * e2)

        def arc(rr, hh):
            n = max(8, int(math.ceil(ARC * (t[-1] - t[0]))))
            ts = np.linspace(t[0], t[-1], n + 1)
            for t0, t1 in zip(ts[:-1], ts[1:]):
                seg(at(rr, hh, t0), at(rr, hh, t1))

        for hh in (h[0], h[-1]):                          # the end discs: rings, spokes
            for rr in r[1:]:
                arc(rr, hh)
            for tt in (t[:-1] if full else t):
                seg(at(r[0], hh, tt), at(r[-1], hh, tt))
        for hh in h[1:-1]:                                # the side: rings …
            arc(r[-1], hh)
        for tt in (t[:-1] if full else t):                # … and lines along the axis
            seg(at(r[-1], h[0], tt), at(r[-1], h[-1], tt))
        if not full:                                      # the two cut faces of a wedge
            for tt in (t[0], t[-1]):
                for rr in r[1:-1]:
                    seg(at(rr, h[0], tt), at(rr, h[-1], tt))
                for hh in h[1:-1]:
                    seg(at(r[0], hh, tt), at(r[-1], hh, tt))
    pts = _to_main(g, np.array(P, float).reshape(-1, 3))
    return pts, np.arange(len(pts)).reshape(-1, 2)


def clip(P: np.ndarray, S: np.ndarray, planes=None) -> Tuple[np.ndarray, np.ndarray]:
    """The segments' parts where n·x ≤ d for every plane (n, d)."""
    a, b = P[S[:, 0]], P[S[:, 1]]
    keep = np.ones(len(S), bool)
    for n, d in planes or []:
        n = np.asarray(n, float)
        fa, fb = a @ n - d, b @ n - d
        keep &= ~((fa > 1e-9) & (fb > 1e-9))
        cross = (fa > 0) != (fb > 0)
        with np.errstate(divide="ignore", invalid="ignore"):
            t = np.where(cross, fa / (fa - fb), 0.0)[:, None]
        m = a + t * (b - a)
        a = np.where((cross & (fa > 0))[:, None], m, a)
        b = np.where((cross & (fb > 0))[:, None], m, b)
    a, b = a[keep], b[keep]
    pts = np.empty((2 * len(a), 3))
    pts[0::2], pts[1::2] = a, b
    return pts, np.arange(len(pts)).reshape(-1, 2)


# ================================================================================ 2-D
def index(g: Grid, P: np.ndarray) -> np.ndarray:
    """The grid cell of each point (one number per cell), -1 outside the grid."""
    P = _to_aux(g, P)
    if g.geometry == "xyz":
        c = [P[..., k] for k in range(3)]
    elif g.geometry == "sph":
        a, e1, e2 = g.frame()
        q = P - g.origin
        rr = np.linalg.norm(q, axis=-1)
        with np.errstate(divide="ignore", invalid="ignore"):
            cp = np.where(rr > 0, (q @ a) / rr, 1.0)
        ph = np.arccos(np.clip(cp, -1, 1)) / (2 * math.pi)
        tt = np.mod(np.arctan2(q @ e2, q @ e1) / (2 * math.pi), 1.0)
        c = [rr, ph, tt]
    else:
        a, e1, e2 = g.frame()
        q = P - g.origin
        hh = q @ a
        x1, x2 = q @ e1, q @ e2
        rr = np.hypot(x1, x2)
        tt = np.mod(np.arctan2(x2, x1) / (2 * math.pi), 1.0)
        c = [rr, hh, tt]
    out = np.zeros(P.shape[:-1], np.int64)
    inside = np.ones(P.shape[:-1], bool)
    mult = 1
    for k in range(3):
        e = g.edges[k]
        i = np.searchsorted(e, c[k], side="right") - 1
        inside &= (i >= 0) & (i < e.size - 1)
        out += np.clip(i, 0, e.size - 2) * mult
        mult *= e.size - 1
    return np.where(inside, out, -1)


def boundaries(g: Grid, P: np.ndarray) -> np.ndarray:
    """Where a slice's pixels (H, W, 3) change grid cell, inside or at the edge of it."""
    idx = index(g, P)
    b = np.zeros(idx.shape, bool)
    dx = idx[:, 1:] != idx[:, :-1]
    dy = idx[1:, :] != idx[:-1, :]
    b[:, 1:] |= dx & ((idx[:, 1:] >= 0) | (idx[:, :-1] >= 0))
    b[1:, :] |= dy & ((idx[1:, :] >= 0) | (idx[:-1, :] >= 0))
    return b
