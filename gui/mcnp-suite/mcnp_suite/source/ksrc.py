"""KSRC points in the fuel: one point (or a few) per fuel cell, near its centre.

A KCODE problem's first cycle starts from the KSRC points, and each must be in a cell
with fissile material (manual §5.8.10). Here the deck's geometry is sampled on a grid
through every FILL and lattice (mcnpviz's classifier, the plotter's own), so each *instance*
of a fuel cell (a pin in each lattice element counts once per element) gets its points in
problem coordinates:

* the grid points that fall in the instance are averaged (its centroid), and the point
  given is the grid point in it nearest that centroid, so it is always inside the fuel
  even for an annulus or a bent shape;
* with k points per cell, the instance's grid points are cut into k slabs of equal count
  along its longest direction and each slab gives its own point.

Every point is written on its own line with the cell (and its path through the lattices)
as a $ comment, so each traces back to the geometry. A cell thinner than the grid spacing
can be missed: the result says how many instances were found, and a finer spacing finds
more.

    fuel_materials(model) -> [material id]       those with fissile nuclides
    pick(text, materials, spacing=None, per_cell=1, job=None) -> Picked
    card(picked) -> [KSRC lines]
    read(text) -> (m, 3) array                   the deck's KSRC points
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence

import numpy as np

FISSILE = {92233, 92235, 94239, 94241, 93237, 95242, 95241, 96243, 96245, 96247, 98249,
           98251, 92232, 94238, 90229}
MAX_POINTS = 6_000_000          # grid points sampled at most (in slabs)
SLAB = 400_000                  # grid points classified at a time
DEFAULT_CELLS = 120             # grid cells along the longest side when no spacing given


@dataclass
class Picked:
    points: List[tuple] = field(default_factory=list)   # (x, y, z, cell id, path text)
    instances: int = 0
    spacing: float = 0.0
    notes: List[str] = field(default_factory=list)


def fuel_materials(model: dict) -> List[int]:
    """Deck materials holding a fissile nuclide."""
    out = []
    for m in model.get("materials", []):
        if any((c.get("za") or 0) in FISSILE for c in m.get("components", [])):
            out.append(m["id"])
    return out


def _grid(bounds, spacing):
    x0, x1, y0, y1, z0, z1 = bounds
    ax = [np.arange(a + spacing / 2, b, spacing) for a, b in ((x0, x1), (y0, y1), (z0, z1))]
    return ax


def pick(text: str, materials: Sequence[int], spacing: Optional[float] = None,
         per_cell: int = 1, job=None) -> Picked:
    """KSRC points for fuel ``materials``: per cell instance (through fills and lattices) its
    centre region sampled on a grid of ``spacing``, ``per_cell`` points each."""
    from mcnpviz import csg
    model = csg.MCNPModel.from_string(text if text.endswith("\n") else text + "\n")
    mats = {int(m) for m in materials}
    if not mats:
        raise ValueError("pick the fuel materials")
    fuel = {cid for cid, c in model.cells.items() if c.mat in mats and not c.is_filled}
    if not fuel:
        raise ValueError("no cell holds those materials")
    bounds = model.guess_bounds(pad=0.0)
    ext = [bounds[1] - bounds[0], bounds[3] - bounds[2], bounds[5] - bounds[4]]
    if not all(np.isfinite(ext)) or min(ext) <= 0:
        raise ValueError("the geometry has no finite extent to sample")
    h = float(spacing) if spacing else max(ext) / DEFAULT_CELLS
    ax = _grid(bounds, h)
    total = int(np.prod([len(a) for a in ax]))
    out = Picked(spacing=h)
    if total > MAX_POINTS:
        h2 = h * (total / MAX_POINTS) ** (1 / 3)
        out.notes.append(f"spacing {h:.3g} cm needs {total:,} samples; used {h2:.3g} cm")
        h, out.spacing = h2, h2
        ax = _grid(bounds, h)
    X, Y, Z = ax
    clf = csg.Classifier(model)
    per_inst: dict = {}               # instance -> list of point arrays
    nz_slab = max(1, SLAB // max(1, len(X) * len(Y)))
    for k0 in range(0, len(Z), nz_slab):
        if job is not None:
            job.log(f"sampling z {Z[k0]:.4g} cm ({k0 * 100 // max(1, len(Z))} %)")
        gx, gy, gz = np.meshgrid(X, Y, Z[k0:k0 + nz_slab], indexing="ij")
        leaf, inst, _count = clf.run(gx, gy, gz)
        sel = np.isin(leaf, list(fuel))
        if not sel.any():
            continue
        P = np.stack([gx.ravel()[sel], gy.ravel()[sel], gz.ravel()[sel]], axis=1)
        I = inst[sel]
        order = np.argsort(I, kind="stable")
        I, P = I[order], P[order]
        cuts = np.flatnonzero(np.diff(I)) + 1
        for grp, pts in zip(np.split(I, cuts), np.split(P, cuts)):
            per_inst.setdefault(int(grp[0]), []).append(pts)
    if not per_inst:
        raise ValueError(f"no grid point fell in the fuel at {h:.3g} cm spacing: give a "
                         "finer spacing")
    k = max(1, int(per_cell))
    for i in sorted(per_inst, key=lambda i: clf.paths.paths[i]):
        pts = np.concatenate(per_inst[i])
        path = clf.paths.paths[i]
        cid = path[-1][0] if path else -1
        label = csg.describe_path(model, path)
        for chunk in _slabs(pts, k):
            c = chunk.mean(axis=0)
            best = chunk[np.argmin(((chunk - c) ** 2).sum(axis=1))]
            out.points.append((float(best[0]), float(best[1]), float(best[2]), cid, label))
    out.instances = len(per_inst)
    small = sum(1 for v in per_inst.values() if sum(len(p) for p in v) < k)
    if small:
        out.notes.append(f"{small} instance{'s' if small != 1 else ''} had fewer grid points "
                         f"than {k}: a finer spacing gives them their own points")
    if clf.skipped:
        out.notes.append("cells the sampler can't evaluate (left out): "
                         + ", ".join(str(c) for c in sorted(clf.skipped)[:8]))
    return out


def _slabs(pts: np.ndarray, k: int) -> List[np.ndarray]:
    if k <= 1 or len(pts) < k:
        return [pts]
    axis = int(np.argmax(pts.max(axis=0) - pts.min(axis=0)))
    order = np.argsort(pts[:, axis], kind="stable")
    return [p for p in np.array_split(pts[order], k) if len(p)]


def _fmt(v: float) -> str:
    s = f"{v:.5g}"
    return "0" if s in ("-0", "0") else s


def card(p: Picked) -> List[str]:
    """KSRC with one point per line, the cell path as its $ comment."""
    lines = []
    for n, (x, y, z, cid, label) in enumerate(p.points):
        body = f"{_fmt(x)} {_fmt(y)} {_fmt(z)}"
        head = "KSRC " if n == 0 else "     "
        lines.append(f"{head}{body:<30} $ {label}"[:128])
    return lines


def read(text: str) -> np.ndarray:
    """The deck's KSRC points (m × 3; none: 0 × 3). An entry that isn't a number, or a
    count that isn't a multiple of 3, is an error."""
    from ..deck import cardio
    toks = cardio.get(text, "KSRC")
    if not toks:
        return np.zeros((0, 3))
    toks = cardio.expand(toks)
    try:
        v = np.array([float(t) for t in toks], float)
    except ValueError:
        raise ValueError("KSRC: its entries are x y z of each point (numbers)") from None
    if len(v) % 3:
        raise ValueError(f"KSRC: {len(v)} numbers, not x y z triples")
    return v.reshape(-1, 3)


def write(text: str, lines: List[str]) -> str:
    """The deck with its KSRC card replaced by ``lines`` (added after KCODE when absent)."""
    from .. import deck
    b = deck.syntax.ensure_data_block(text)
    cards = deck.syntax.cards(b.lines, *b.data)
    cur = next((c for c in cards if c.name == "KSRC"), None)
    if cur is not None:
        return deck.syntax.splice(b, cur.start, lines, drop=(cur.start, cur.end))
    kc = next((c for c in cards if c.name == "KCODE"), None)
    at = kc.end + 1 if kc is not None else b.data[1]
    return deck.syntax.splice(b, at, lines)
