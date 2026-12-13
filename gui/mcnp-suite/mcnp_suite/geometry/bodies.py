"""Add a body: a macrobody (RPP, BOX, RCC, SPH, TRC) as a new cell, cut out of the cells
it overlaps. The Geometry tab's form writes it into the open document, ambient deck or
phantom alike.

Which cells it overlaps is found by sampling the body (points on a grid over its box that
fall inside it), as the lattice tool places a box: robust for any CSG. A body that reaches
outside the world (an importance-0 cell, or no cell) or into a cell that holds a universe
is refused rather than guessed.

    text, cid = add_body(text, "RPP", "-5 5 -4 4 -4 4", mat=1, rho=-7.86, name="hull")
"""
from __future__ import annotations

import re
from typing import Dict, List, Tuple

import numpy as np

from .. import deck as D
from .lattices import (HEADER, _blocks, _cell_line, _cells, _check_cells_can_be_added, _fmt,
                       _imp_text, _insert_after, _matpart, _next, _used)

# kind -> the parameters it takes (MCNP 6.3 manual §5.3.4), in order
KINDS: Dict[str, Tuple[str, ...]] = {
    "RPP": ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax"),
    "BOX": ("vx", "vy", "vz", "a1x", "a1y", "a1z", "a2x", "a2y", "a2z", "a3x", "a3y", "a3z"),
    "RCC": ("vx", "vy", "vz", "hx", "hy", "hz", "r"),
    "SPH": ("vx", "vy", "vz", "r"),
    "TRC": ("vx", "vy", "vz", "hx", "hy", "hz", "r1", "r2"),
}
HINT = {
    "RPP": "a box along the axes: its x, y and z ranges",
    "BOX": "a box at corner v with edges a1, a2, a3 (at right angles)",
    "RCC": "a cylinder: base centre v, axis (and height) h, radius r",
    "SPH": "a sphere: centre v, radius r",
    "TRC": "a truncated cone: base centre v, axis h, radii r1 at v and r2 at v + h",
}
SAMPLES = 11                     # points per edge of the body's box


def parse(kind: str, params: str) -> np.ndarray:
    kind = (kind or "").upper()
    if kind not in KINDS:
        raise ValueError(f"a body is one of {', '.join(KINDS)}")
    try:
        v = np.array([float(x) for x in re.split(r"[\s,]+", (params or "").strip()) if x], float)
    except ValueError:
        raise ValueError("the parameters are numbers separated by spaces") from None
    names = KINDS[kind]
    if v.size != len(names):
        raise ValueError(f"{kind} takes {len(names)} numbers: {' '.join(names)}")
    if kind == "RPP" and np.any(v[1::2] <= v[0::2]):
        raise ValueError("RPP: each upper bound must exceed its lower")
    if kind == "SPH" and v[3] <= 0:
        raise ValueError("SPH: the radius must be above 0")
    if kind in ("RCC", "TRC") and np.linalg.norm(v[3:6]) == 0:
        raise ValueError(f"{kind}: the axis h can't be zero")
    if kind == "RCC" and v[6] <= 0:
        raise ValueError("RCC: the radius must be above 0")
    if kind == "TRC" and (v[6] < 0 or v[7] < 0 or v[6] + v[7] == 0):
        raise ValueError("TRC: radii at least 0, not both 0")
    if kind == "BOX":
        a = v[3:12].reshape(3, 3)
        if np.any(np.linalg.norm(a, axis=1) == 0):
            raise ValueError("BOX: an edge can't be zero")
        for i, j in ((0, 1), (0, 2), (1, 2)):
            if abs(a[i] @ a[j]) > 1e-6 * np.linalg.norm(a[i]) * np.linalg.norm(a[j]):
                raise ValueError("BOX: the edges must be at right angles (MCNP refuses others)")
    return v


def box_of(kind: str, v: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """The body's bounding box (lo, hi)."""
    if kind == "RPP":
        return v[0::2].copy(), v[1::2].copy()
    if kind == "SPH":
        return v[:3] - v[3], v[:3] + v[3]
    if kind == "BOX":
        a = v[3:12].reshape(3, 3)
        corners = np.array([v[:3] + i * a[0] + j * a[1] + k * a[2]
                            for i in (0, 1) for j in (0, 1) for k in (0, 1)])
        return corners.min(0), corners.max(0)
    r = max(v[6], v[7]) if kind == "TRC" else v[6]
    ends = np.array([v[:3], v[:3] + v[3:6]])
    return ends.min(0) - r, ends.max(0) + r


def inside(kind: str, v: np.ndarray, P: np.ndarray) -> np.ndarray:
    """Which of the points (n, 3) are inside the body."""
    if kind == "RPP":
        return np.all((P > v[0::2]) & (P < v[1::2]), axis=1)
    if kind == "SPH":
        return np.linalg.norm(P - v[:3], axis=1) < v[3]
    if kind == "BOX":
        a = v[3:12].reshape(3, 3)
        d = P - v[:3]
        t = d @ a.T / (a * a).sum(1)
        return np.all((t > 0) & (t < 1), axis=1)
    h = v[3:6]
    L = np.linalg.norm(h)
    u = h / L
    d = P - v[:3]
    s = d @ u
    rho = np.linalg.norm(d - s[:, None] * u, axis=1)
    r = v[6] if kind == "RCC" else v[6] + (v[7] - v[6]) * np.clip(s / L, 0, 1)
    return (s > 0) & (s < L) & (rho < r)


def _hits(text: str, kind: str, v: np.ndarray) -> Tuple[Dict[int, int], int, int]:
    """How many of the body's sample points each cell of the real world holds, the
    points in no cell, and the number of points."""
    from ..siblings import ensure_path
    ensure_path()
    from mcnpcsg.evaluate import PointEval

    from . import csg_model
    lo, hi = box_of(kind, v)
    g = (np.arange(SAMPLES) + 0.5) / SAMPLES
    X, Y, Z = np.meshgrid(lo[0] + (hi[0] - lo[0]) * g, lo[1] + (hi[1] - lo[1]) * g,
                          lo[2] + (hi[2] - lo[2]) * g, indexing="ij")
    P = np.stack([X.ravel(), Y.ravel(), Z.ravel()], 1)
    P = P[inside(kind, v, P)]
    if not len(P):
        raise ValueError("the body is too thin to sample: make it bigger")
    model = csg_model(text)
    ev = PointEval(model, P[:, 0], P[:, 1], P[:, 2])
    hits: Dict[int, int] = {}
    covered = np.zeros(len(P), bool)
    for c in model.cells.values():
        if c.universe == 0 and c.ast is not None:
            m = np.asarray(ev.cell_region(c), bool)
            if m.any():
                hits[c.id] = int(m.sum())
                covered |= m
    return hits, int((~covered).sum()), len(P)


def add_body(text: str, kind: str, params: str, mat=0, rho=None, name: str = "") -> Tuple[str, int]:
    """The deck with the body as a new cell (material ``mat`` at density ``rho``, 0 =
    void), cut out of the cells it overlaps. Returns (text, the new cell's number)."""
    kind = (kind or "").upper()
    v = parse(kind, params)
    _check_cells_can_be_added(text)
    try:
        mat = int(mat or 0)
    except (TypeError, ValueError):
        raise ValueError("the material is an M card's number (0: void)") from None
    matpart = _matpart(mat, rho)
    hits, outside, n = _hits(text, kind, v)
    if outside:
        raise ValueError(f"{outside} of the body's {n} sample points are in no cell: it "
                         "reaches outside the geometry")
    parsed = {c["id"]: c for c in D.parse(text)["cells"]}
    lines, (c0, c1), _ = _blocks(text)
    cells = {c["id"]: c for c in _cells(lines, c0, c1)}
    for cid in hits:
        if parsed.get(cid, {}).get("imp0"):
            raise ValueError(f"the body reaches into cell {cid}, outside the world (zero "
                             "importance): make it smaller or the world bigger")
        c = cells.get(cid)
        if c is None or c["like"] or c["lat"] or c["fill"]:
            raise ValueError(f"the body overlaps cell {cid}, which isn't a plain cell (it "
                             "holds a universe or is LIKE … BUT): place it by hand")
    cs, surfs, _ = _used(text)
    sid = _next(list(surfs), 1, 1)[0]
    new_c = _next([c["id"] for c in cs], 1, 1)[0]
    for cid in sorted(hits, key=lambda i: -cells[i]["card"].start):      # bottom up
        c = cells[cid]
        card = c["card"]
        n_head = 2 if c["mat"] else 1
        geo = " ".join(c["geo"])
        geo = f"({geo}) {sid}" if any(ch in geo for ch in ":#") else f"{geo} {sid}"
        rest = " ".join(card.tokens[n_head + len(c["geo"]):])
        lines[card.start:card.end + 1] = _cell_line(cid, " ".join(card.tokens[:n_head]),
                                                    f"{geo:<14}", rest, card.comment)
    text = "\n".join(lines)
    carved = [cells[c] for c in hits]
    imp = _imp_text(carved, None) or _imp_text(cs, None)
    label = (name or "").strip() or f"{kind.lower()} {new_c}"
    cell_lines = _cell_line(new_c, matpart, f"-{sid:<13}", imp, label)
    surf = [f"{sid:<6} {kind.lower()} {' '.join(_fmt(x) for x in v)}  $ {label}"
            [:D.syntax.WIDTH]]
    text = _insert_after(text, list(hits), cell_lines, [], surf)
    return text, new_c


def phantom_template(name: str, particles=("n",)) -> str:
    """A new phantom deck: an empty world (a void sphere of 1000 cm and the outside) to
    add bodies to, the particles' importances, and a reminder of the target tally."""
    p = ",".join(particles) or "n"
    return (f"Phantom: {name}\n"
            f"1      0            -999           imp:{p}=1   $ around the body\n"
            f"2      0             999           imp:{p}=0   $ outside\n"
            f"\n"
            f"999    so 1000  $ the world\n"
            f"\n"
            f"mode {' '.join(particles) or 'n'}\n"
            f"c The target: an F4 on its cells, with the response there as DE / DF\n"
            f"c (Responses tab), e.g.   F4:{particles[0] if particles else 'n'} <cells>\n")
