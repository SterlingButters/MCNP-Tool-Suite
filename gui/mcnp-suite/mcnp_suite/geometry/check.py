"""Overlaps and gaps: where the deck's geometry puts a point in two cells, or in none.

Straight lines are traced through the geometry the way particles go (``mcnpviz.raytrace``:
FILLs, lattices, TRCL and TR followed). Each line is cut at every surface of every cell of
the universes it passes through, not only at the cells it is in, so along each piece no
cell of those universes starts or ends: what one point of a piece is in, the whole piece
is in. One point per piece is classified (``mcnpcsg``'s Classifier, which counts every
cell that claims it, universe by universe), so a line finds every overlap and gap it
crosses, however thin (down to 1e-9 of the model's size).

What a line misses is what no line crosses. The lines are isotropic and uniform (μ-random
lines through the model's box), so the length of line inside a problem estimates its
volume (Crofton: mean length inside it per line = 4 V / S, S the box's area), and more
lines find smaller problems.

    check(text, lines=2000, seed=1, budget=60, progress=None, cancel=None) -> Report
    Report.problems: [Problem]  (largest first): kind ("overlap", "gap", "lattice",
        "missing"), universe, cells, volume (cm³), thinnest and longest piece (cm), lines,
        where (a point inside it), pieces [(start, end)] to draw, shell (its shape).

A problem's shell is its shape to draw: points on a grid around where the lines found it
are classified the same way, and the ones it holds are wrapped by marching cubes (the
grid fine enough for the problem's typical thickness, within a budget of points). A
problem thinner than the grid has no shell: its pieces of line show it.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

CHUNK = 40                     # lines traced, then their pieces classified together
MAX_PIECES = 400               # pieces kept per problem (to draw)
SHELLS = 12                    # the largest problems get a shell …
SHELL_POINTS = 800_000         # … from at most this many points each
SHELL_SECONDS = 20.0           # … within this long in all


@dataclass
class Problem:
    kind: str                  # overlap | gap | lattice | missing
    universe: int
    cells: Tuple[int, ...]     # overlap: the two cells; lattice: the lattice cell;
    length: float = 0.0        #   missing: the universe asked for
    lines: int = 0
    thinnest: float = math.inf
    longest: float = 0.0
    where: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    pieces: List[Tuple[Tuple[float, ...], Tuple[float, ...]]] = field(default_factory=list)
    volume: float = 0.0
    shell: Optional[Tuple[np.ndarray, np.ndarray]] = None    # (vertices, triangles)
    found: str = "lines"       # lines | full (only the full check: certcheck) | both

    @property
    def key(self) -> tuple:
        return (self.kind, self.universe, self.cells)

    def title(self) -> str:
        where = "" if self.universe == 0 else f" (inside universe {self.universe})"
        if self.kind == "overlap":
            a, b = self.cells
            return f"cells {a} and {b} overlap{where}"
        if self.kind == "lattice":
            return f"outside lattice cell {self.cells[0]}'s fill array{where}"
        if self.kind == "missing":
            return f"filled with universe {self.cells[0]}, which has no cells{where}"
        return f"in no cell{where}"


@dataclass
class Report:
    problems: List[Problem]
    lines: int                 # lines traced
    asked: int
    seconds: float
    box: Tuple[float, ...]
    pieces: int                # pieces classified
    skipped: Dict[int, str]    # cells the check could not read
    stopped: str = ""          # why it stopped early ("" when all lines were traced)
    method: str = "lines"      # lines | full (certcheck) | both (certcheck.merge)
    unresolved: float = 0.0    # full check: volume of the spots it could not resolve …
    unresolved_n: int = 0      # … how many …
    unresolved_at: Optional[Tuple[float, float, float]] = None     # … and one of them
    domains: int = 0           # full check: universes checked where they are used
    full_seconds: float = 0.0  # both: the full check's time …
    full_stopped: str = ""     # … and why it stopped early
    new: list = field(default_factory=list)    # both: keys only the full check found

    @property
    def clean(self) -> bool:
        return not self.problems


def _box(model, pad: float = 0.02) -> Tuple[float, ...]:
    b = model.guess_bounds(pad=pad)
    if not all(math.isfinite(v) for v in b) or b[1] <= b[0] or b[3] <= b[2] or b[5] <= b[4]:
        raise ValueError("the deck's geometry has no finite extent to check (no surfaces "
                         "bound its real-world cells)")
    return tuple(float(v) for v in b)


def lines_through(box, n: int, rng) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """n μ-random lines through the box (isotropic, uniform in space): their entry points,
    directions and lengths inside the box."""
    lo = np.array(box[0::2])
    hi = np.array(box[1::2])
    c, R = (lo + hi) / 2, float(np.linalg.norm(hi - lo)) / 2
    O, D, L = [], [], []
    while len(O) < n:
        m = 2 * (n - len(O)) + 16
        d = rng.normal(size=(m, 3))
        d /= np.linalg.norm(d, axis=1, keepdims=True)
        a = np.where(np.abs(d[:, :1]) < 0.9, [[1.0, 0, 0]], [[0, 1.0, 0]])
        e1 = np.cross(d, a)
        e1 /= np.linalg.norm(e1, axis=1, keepdims=True)
        e2 = np.cross(d, e1)
        r, ph = R * np.sqrt(rng.random(m)), 2 * np.pi * rng.random(m)
        p = c + (r * np.cos(ph))[:, None] * e1 + (r * np.sin(ph))[:, None] * e2
        with np.errstate(divide="ignore", invalid="ignore"):
            t1 = (lo - p) / d
            t2 = (hi - p) / d
        tn = np.nanmax(np.minimum(t1, t2), axis=1)
        tf = np.nanmin(np.maximum(t1, t2), axis=1)
        ok = tf > tn + 1e-12 * R
        for k in np.flatnonzero(ok)[:n - len(O)]:
            O.append(p[k] + tn[k] * d[k])
            D.append(d[k])
            L.append(tf[k] - tn[k])
    return np.array(O), np.array(D), np.array(L)


def _area(box) -> float:
    dx, dy, dz = box[1] - box[0], box[3] - box[2], box[5] - box[4]
    return 2 * (dx * dy + dy * dz + dz * dx)


def check(text: str, lines: int = 2000, seed: int = 1, budget: float = 60.0,
          progress: Optional[Callable[[int, int, int], None]] = None,
          cancel: Optional[Callable[[], bool]] = None) -> Report:
    """Trace ``lines`` lines through the deck's geometry and report every overlap and gap
    they cross (see the module's doc). Stops after ``budget`` seconds, or when ``cancel()``
    says so, with what was found by then."""
    from ..siblings import ensure_path
    ensure_path()
    from mcnpcsg import MCNPModel
    from mcnpcsg.evaluate import WHY_GAP, WHY_LATTICE, WHY_MISSING, WHY_OVERLAP, Classifier
    from mcnpviz.raytrace import Tracer

    t_start = time.monotonic()
    model = MCNPModel.from_string((text or "") + "\n")
    box = _box(model)
    tracer = Tracer(model)
    rng = np.random.default_rng(seed)
    O, D, L = lines_through(box, int(lines), rng)
    scale = float(np.linalg.norm(np.subtract(box[1::2], box[0::2])))
    kinds = {WHY_OVERLAP: "overlap", WHY_GAP: "gap", WHY_LATTICE: "lattice",
             WHY_MISSING: "missing"}
    found: Dict[tuple, Problem] = {}
    skipped: Dict[int, str] = dict(tracer.skipped)
    done = pieces = 0
    stopped = ""
    for k0 in range(0, len(O), CHUNK):
        if cancel is not None and cancel():
            stopped = "stopped"
            break
        if time.monotonic() - t_start > budget:
            stopped = f"stopped after {budget:g} s"
            break
        k1 = min(k0 + CHUNK, len(O))
        segs = []
        for k in range(k0, k1):
            t0, t1, _ids, _inst = tracer.segments(O[k], D[k], L[k], scale=scale, every=True)
            keep = t1 > t0
            segs.append((k, t0[keep], t1[keep]))
        mids = np.concatenate([O[k] + ((a + b) / 2)[:, None] * D[k] for k, a, b in segs]) \
            if segs else np.zeros((0, 3))
        pieces += len(mids)
        if len(mids):
            clf = Classifier(model)
            clf.run(mids[:, 0], mids[:, 1], mids[:, 2])
            skipped.update(clf.skipped)
            why, where, pair = clf.why, clf.where, clf.pair
            at = 0
            for k, a, b in segs:
                n = len(a)
                _collect(found, kinds, O[k], D[k], a, b, why[at:at + n], where[at:at + n],
                         pair[at:at + n])
                at += n
        done = k1
        if progress is not None:
            progress(done, len(O), len(found))
    S4 = _area(box) / 4
    for p in found.values():
        p.volume = p.length / max(done, 1) * S4
    probs = sorted(found.values(), key=lambda p: (-p.volume, p.kind, p.cells))
    t_shell = time.monotonic()
    for p in probs[:SHELLS]:
        if (cancel is not None and cancel()) or time.monotonic() - t_shell > SHELL_SECONDS:
            break
        p.shell = shell(model, p, kinds, box)
    return Report(probs, done, int(lines), time.monotonic() - t_start, box, pieces, skipped,
                  stopped)


def shell(model, p: Problem, kinds: dict, box, points: int = SHELL_POINTS):
    """The problem's shape: (vertices, triangles) wrapping the grid points it holds, or None
    when it is thinner than the grid can show (see the module's doc)."""
    from mcnpcsg.evaluate import Classifier
    from scipy.ndimage import gaussian_filter
    from skimage.measure import marching_cubes
    if not p.pieces:
        return None
    P = np.array([q for ab in p.pieces for q in ab], float)
    lo, hi = P.min(0), P.max(0)
    blo, bhi = np.array(box[0::2], float), np.array(box[1::2], float)
    span = float((hi - lo).max()) or float((bhi - blo).max()) / 50
    lens = np.linalg.norm(P[1::2] - P[0::2], axis=1)
    h = float(np.clip(np.median(lens) / 3, span / 120, span / 40))
    while np.prod((hi - lo) / h + 7) > points:
        h *= 1.25
    if np.median(lens) < 2 * h:
        return None                     # thinner than the grid: speckle, not a shape
    lo, hi = np.maximum(lo - 3 * h, blo - h), np.minimum(hi + 3 * h, bhi + h)
    axes = [np.arange(a, b + h / 2, h) for a, b in zip(lo, hi)]
    X, Y, Z = np.meshgrid(*axes, indexing="ij")
    clf = Classifier(model)
    clf.run(X.ravel(), Y.ravel(), Z.ravel())
    code = next(c for c, k in kinds.items() if k == p.kind)
    inside = (clf.why == code) & (clf.where == p.universe)
    if p.kind == "overlap":
        pr = np.sort(clf.pair, axis=1)
        inside &= (pr[:, 0] == p.cells[0]) & (pr[:, 1] == p.cells[1])
    elif p.kind in ("lattice", "missing"):
        inside &= clf.pair[:, 0] == p.cells[0]
    if inside.sum() < 2:
        return None
    f = gaussian_filter(inside.reshape(X.shape).astype(np.float32), 0.75)
    f = np.pad(f, 1)
    try:
        v, t, _, _ = marching_cubes(f, 0.3, spacing=(h, h, h))
    except (ValueError, RuntimeError):
        return None
    return (v + lo - h).astype(np.float32), t.astype(np.int32)


def _collect(found, kinds, o, d, a, b, why, where, pair) -> None:
    """The pieces of one line that are wrong, joined where neighbours share the problem."""
    bad = np.flatnonzero(why != 0)
    if not bad.size:
        return
    seen = set()
    k = 0
    while k < bad.size:
        i = j = bad[k]
        key = _key(kinds, why[i], where[i], pair[i])
        while k + 1 < bad.size and bad[k + 1] == j + 1 and \
                _key(kinds, why[j + 1], where[j + 1], pair[j + 1]) == key:
            k += 1
            j = bad[k]
        k += 1
        s, e = float(a[i]), float(b[j])
        p = found.get(key)
        if p is None:
            p = found[key] = Problem(key[0], key[1], key[2])
        ln = e - s
        p.length += ln
        p.thinnest = min(p.thinnest, ln)
        if ln > p.longest:
            p.longest = ln
            p.where = tuple(float(v) for v in o + (s + e) / 2 * d)
        if len(p.pieces) < MAX_PIECES:
            p.pieces.append((tuple(float(v) for v in o + s * d),
                             tuple(float(v) for v in o + e * d)))
        if key not in seen:
            seen.add(key)
            p.lines += 1


def _key(kinds, why, where, pair) -> tuple:
    kind = kinds[int(why)]
    if kind == "overlap":
        cells = tuple(sorted((int(pair[0]), int(pair[1]))))
    elif kind in ("lattice", "missing"):
        cells = (int(pair[0]),)
    else:
        cells = ()
    return kind, int(where), cells
