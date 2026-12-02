"""MCNP files and cards from CADIS results: the WWINP weight-window file, the WWP card
that makes MCNP read it, and source-bias (SB) cards."""
from __future__ import annotations

import os
from typing import Dict, Optional, Sequence

import numpy as np

PARTICLE_NUMBER = {"n": 1, "p": 2, "e": 3}


def _g(vals):
    vals = list(vals)
    return "\n".join("".join(f"{v:13.5E}" for v in vals[i:i + 6]) for i in range(0, len(vals), 6))


def _ints(vals):
    vals = list(vals)
    return "\n".join("".join(f"{int(v):10d}" for v in vals[i:i + 7]) for i in range(0, len(vals), 7))


def _runs(edges, rtol=1e-9):
    """[(fine intervals, coarse upper bound)]: runs of equal-width intervals."""
    w = np.diff(edges)
    out, start = [], 0
    for i in range(1, w.size + 1):
        if i == w.size or abs(w[i] - w[start]) > rtol * max(abs(w[start]), 1e-300):
            out.append((i - start, float(edges[i])))
            start = i
    return out


def write_wwinp(path: str, grid, lower: Dict[str, np.ndarray], bounds: Dict[str, Sequence[float]],
                probid: str = "ordinates CADIS") -> str:
    """Write rectangular-mesh weight windows.

    lower: particle ("n", "p") -> (G, cells) lower bounds with groups from high to low
    energy and cells x-fastest (as the solver has them). bounds: particle -> the G+1 group
    bounds in MeV, descending. MCNP wants energies ascending: the groups are reversed
    here."""
    ni = max(PARTICLE_NUMBER[p] for p in lower)
    ne = [0] * ni
    for p, w in lower.items():
        ne[PARTICLE_NUMBER[p] - 1] = np.asarray(w).shape[0]
    out = [f"{1:10d}{1:10d}{ni:10d}{10:10d}{'':20s}{probid[:19]}", _ints(ne)]
    E = (grid.x, grid.y, grid.z)
    runs = [_runs(e) for e in E]
    out.append(_g([grid.nx, grid.ny, grid.nz, grid.x[0], grid.y[0], grid.z[0]]))
    out.append(_g([len(runs[0]), len(runs[1]), len(runs[2]), 1]))
    for e, r in zip(E, runs):
        out.append(_g([e[0]] + [v for n, b in r for v in (n, b, 1)]))
    for num in range(1, ni + 1):
        p = next((k for k in lower if PARTICLE_NUMBER[k] == num), None)
        if p is None:
            continue
        w = np.asarray(lower[p], float)
        eb = np.asarray(bounds[p], float)
        if eb.size != w.shape[0] + 1 or not (np.diff(eb) < 0).all():
            raise ValueError("bounds: G+1 values, descending")
        out.append(_g(eb[:-1][::-1]))                        # upper bounds, ascending
        out.append(_g(w[::-1].ravel()))                       # groups low -> high, x fastest
    path = os.path.expanduser(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as fh:
        fh.write("\n".join(out) + "\n")
    return path


def wwp_card(particle: str = "n", ratio: float = 5.0, survival: Optional[float] = None,
             max_split: int = 100) -> str:
    """WWP card reading the lower bounds from the wwinp file (SWITCHN = -1)."""
    surv = 0.6 * ratio if survival is None else survival
    return f"WWP:{particle} {ratio:g} {surv:g} {max_split:d} 0 -1"


def _wrap(head: str, vals, fmt="{:.5g}") -> list:
    lines, line = [], head
    for v in vals:
        t = fmt.format(v) if not isinstance(v, str) else v
        if len(line) + 1 + len(t) > 78:
            lines.append(line)
            line = "     " + t
        else:
            line += " " + t
    lines.append(line)
    return lines


def bias_energy(cadis, point, n: int, particle: str = "n") -> list:
    """SI / SP / SB cards (distribution n) for the energy of a point source at ``point``:
    histogram over the group bounds, true probabilities from the source, biased ones
    q_hat. Put ERG=Dn on the SDEF card."""
    c = cadis.grid.cell_index(np.asarray(point, float))
    p, b = cadis.source[:, c], cadis.biased[:, c]
    if p.sum() <= 0:
        raise ValueError("no source at that point")
    eb = np.asarray(cadis.bounds, float)[::-1]                 # ascending
    out = [f"c energy of the source at {tuple(float(v) for v in point)}: biased by the "
           f"adjoint flux there"]
    out += _wrap(f"SI{n} H", eb, "{:.6g}")
    out += _wrap(f"SP{n} D 0", (p / p.sum())[::-1])
    out += _wrap(f"SB{n} D 0", (b / b.sum())[::-1])
    return out


def bias_bins(si: Sequence[float], sp: Sequence[float], importance: Sequence[float],
              n: int, option: str = "D") -> list:
    """An SB card for an existing histogram or discrete distribution: biased probability
    of each bin = its true probability x the average importance (adjoint flux) over it,
    the way ADVANTG biases the SDEF distributions already in a deck."""
    sp = np.asarray(sp, float)
    imp = np.asarray(importance, float)
    b = sp * imp
    if b.sum() <= 0:
        raise ValueError("the importance is zero over every bin")
    lead = ["0"] if len(si) == len(sp) + 1 else []
    return _wrap(f"SB{n} {option}", lead + list(b / b.sum()))


def mesh_source(cadis, first: int = 1, tr0: int = 1, particle: str = "n",
                min_prob: float = 1e-8) -> list:
    """A volume source on the window grid, biased in space and energy together.

    Each source cell is a translation TRk of one box (so this needs a uniform grid): the
    cell is picked with TR=D (true probabilities on SP, biased on SB), the position is
    uniform in the box, and the energy depends on the cell (ERG=FTR), each cell's
    spectrum biased by its own adjoint spectrum. MCNP sets the weight from SP/SB, which
    is exactly R / phi+: particles are born in their windows. Cells holding less than
    ``min_prob`` of the biased source are left out (and reported)."""
    g = cadis.grid
    for d in (g.dx, g.dy, g.dz):
        if np.ptp(d) > 1e-9 * d.mean():
            raise ValueError("mesh_source needs equal cells along each axis")
    P, B = cadis.source, cadis.biased                        # (G, cells), each sums to 1
    pc, bc = P.sum(0), B.sum(0)
    keep = np.flatnonzero((pc > 0) & (bc > min_prob * bc.sum()))
    lost = 1 - pc[keep].sum() / pc.sum()
    eb = np.asarray(cadis.bounds, float)[::-1]
    C = g.centers[keep]
    d1, dx, dy, dz, de = first, first + 1, first + 2, first + 3, first + 4
    out = [f"c CADIS source: {keep.size} cells x {P.shape[0]} groups"
           + (f"; {100 * lost:.2g} % of the true source is in cells left out" if lost > 0 else "")]
    out.append(f"SDEF PAR={particle} TR=D{d1} X=D{dx} Y=D{dy} Z=D{dz} ERG=FTR=D{de}")
    out += _wrap(f"SI{d1} L", [tr0 + i for i in range(keep.size)], "{:d}")
    out += _wrap(f"SP{d1}", pc[keep] / pc[keep].sum())
    out += _wrap(f"SB{d1}", bc[keep] / bc[keep].sum())
    for n, h in ((dx, g.dx[0]), (dy, g.dy[0]), (dz, g.dz[0])):
        out.append(f"SI{n} H {-h / 2:.6g} {h / 2:.6g}")
        out.append(f"SP{n} D 0 1")
    out += _wrap(f"DS{de} S", [de + 1 + i for i in range(keep.size)], "{:d}")
    for i, c in enumerate(keep):
        n = de + 1 + i
        out += _wrap(f"SI{n} H", eb, "{:.6g}")
        out += _wrap(f"SP{n} D 0", (P[:, c] / P[:, c].sum())[::-1])
        bb = B[:, c] if B[:, c].sum() > 0 else P[:, c]
        out += _wrap(f"SB{n} D 0", (bb / bb.sum())[::-1])
    for i, c in enumerate(C):
        out.append(f"TR{tr0 + i} {c[0]:.6g} {c[1]:.6g} {c[2]:.6g}")
    return out
