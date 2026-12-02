"""CADIS and FW-CADIS: weight windows and a consistently biased source from an adjoint
flux (Wagner & Haghighat 1998; Wagner, Peplow & Mosher 2014).

With phi+ the adjoint flux for the detector response and q the source,

    R        = <q, phi+>                       the response (estimate)
    w(r, E)  = R / phi+(r, E)                  the weight a particle should have there
    w_low    = w * 2 / (1 + ratio)             weight-window lower bound (upper = ratio x)
    q_hat    = q phi+ / R                      the biased source, born at weight w

so that particles are born inside their window and every history carries about R to the
detector. FW-CADIS aims the same machinery at many tallies at once by weighting the
adjoint source with the inverse of a forward estimate of each response.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np


@dataclass
class Cadis:
    """CADIS results: the response, weight-window lower bounds and the biased source."""
    grid: object                    # the Grid the windows are on
    response: float                 # R
    lower: np.ndarray               # (G, cells) weight-window lower bounds (0 = no window)
    ratio: float
    biased: Optional[np.ndarray]    # (G, cells) biased source probabilities (sum 1)
    source: Optional[np.ndarray]    # (G, cells) true source probabilities (sum 1)
    bounds: Optional[np.ndarray]    # (G+1,) group bounds, MeV, descending
    notes: List[str] = field(default_factory=list)

    def target(self) -> np.ndarray:
        """(G, cells) centre-of-window target weights."""
        return self.lower * (1 + self.ratio) / 2

    def start_weight(self) -> Optional[np.ndarray]:
        """(G, cells) weight of source particles born in each cell and group."""
        if self.biased is None:
            return None
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(self.biased > 0, self.source / self.biased, 0.0)


def coarsen(lower: np.ndarray, bounds, n: int):
    """Windows on at most ``n`` energy bins: (lower (n', cells), bounds (n' + 1,),
    members [[groups]]). Adjacent bins whose importance is most alike are merged first
    (alike: the median over cells of |ln| of the ratio of their bounds; a cell where one
    has a window and the other none counts heavily), until n are left. A merged bin's
    importance is the mean of its groups' (φ† ∝ 1 / bound), so its bound is the harmonic
    mean of theirs: the bin follows its more important groups. bounds: G + 1, descending."""
    lower = np.asarray(lower, float)
    bounds = np.asarray(bounds, float)
    G = lower.shape[0]
    if n is None or n >= G:
        return lower, bounds, [[g] for g in range(G)]
    n = max(1, int(n))
    imp = np.where(lower > 0, 1.0 / np.where(lower > 0, lower, 1.0), 0.0)
    rows = [imp[g] for g in range(G)]
    members = [[g] for g in range(G)]

    def dist(a, b):
        both = (a > 0) & (b > 0)
        one = (a > 0) ^ (b > 0)
        d = np.abs(np.log(a[both] / b[both]))
        return (float(np.median(d)) if d.size else 0.0) + 50.0 * float(one.mean())

    ds = [dist(rows[k], rows[k + 1]) for k in range(G - 1)]
    while len(rows) > n:
        k = int(np.argmin(ds))
        a, b = len(members[k]), len(members[k + 1])
        rows[k] = (rows[k] * a + rows[k + 1] * b) / (a + b)
        members[k] = members[k] + members[k + 1]
        del rows[k + 1], members[k + 1], ds[k]
        if k < len(ds):
            ds[k] = dist(rows[k], rows[k + 1])
        if k > 0:
            ds[k - 1] = dist(rows[k - 1], rows[k])
    imp2 = np.array(rows)
    low = np.where(imp2 > 0, 1.0 / np.where(imp2 > 0, imp2, 1.0), 0.0)
    nb = np.array([bounds[members[0][0]]] + [bounds[m[-1] + 1] for m in members])
    return low, nb, members


def on_grid(solution, grid=None) -> np.ndarray:
    """(G, cells of ``grid``) scalar flux of a solution. A grid solution is returned as it
    is; a tet solution is averaged onto the grid (each tet's flux is deposited at its
    centroid and at four points towards its corners; cells no tet reached take the value
    of the nearest cell that one did)."""
    mesh = solution.problem.mesh
    phi = solution.scalar()
    if mesh.kind == "grid" and (grid is None or grid is mesh):
        return phi
    if grid is None:
        raise ValueError("a tet solution needs the Grid to put the windows on")
    if mesh.kind == "grid":
        pts, vol, vals = mesh.centers[None], mesh.volume, phi[None]
    else:
        P = mesh.points[mesh.tets]                               # (nt, 4, 3)
        cen = P.mean(1)
        pts = np.concatenate([cen[None], np.moveaxis(0.5 * (P + cen[:, None]), 1, 0)])
        vol = mesh.volume / 5.0
        nod = solution.phi[:, 0].reshape(phi.shape[0], mesh.ncell, mesh.nodes)
        if mesh.nodes == 4:                                      # linear inside the tet
            vals = np.concatenate([phi[None], np.moveaxis(0.5 * (nod + phi[..., None]), 2, 0)])
        else:
            vals = np.broadcast_to(phi[None], (5,) + phi.shape)
    num = np.zeros((phi.shape[0], grid.ncell))
    den = np.zeros(grid.ncell)
    for a in range(pts.shape[0]):
        i = np.searchsorted(grid.x, pts[a][:, 0], "right") - 1
        j = np.searchsorted(grid.y, pts[a][:, 1], "right") - 1
        k = np.searchsorted(grid.z, pts[a][:, 2], "right") - 1
        ok = (i >= 0) & (i < grid.nx) & (j >= 0) & (j < grid.ny) & (k >= 0) & (k < grid.nz)
        c = ((k * grid.ny + j) * grid.nx + i)[ok]
        den += np.bincount(c, weights=vol[ok], minlength=grid.ncell)
        for g in range(phi.shape[0]):
            num[g] += np.bincount(c, weights=(vol * vals[a][g])[ok], minlength=grid.ncell)
    out = np.where(den > 0, num / np.maximum(den, 1e-300), 0.0)
    if (den == 0).any() and (den > 0).any():
        from scipy.ndimage import distance_transform_edt
        idx = distance_transform_edt((den == 0).reshape(grid.shape), return_distances=False,
                                     return_indices=True)
        near = np.ravel_multi_index(idx, grid.shape).ravel()
        out = out[:, near]
    return out


def cadis(adjoint, source, grid=None, ratio: float = 5.0, points=None,
          floor: float = 0.0) -> Cadis:
    """Weight windows and biased source from an adjoint solution.

    source: (G, cells of the window grid) volume source, particles/cm^3/s -- or, with
    ``points`` (P, 3), the strengths (P, G) of point sources. ``floor``: adjoint fluxes
    below floor x the largest are treated as zero (no window there)."""
    mesh = adjoint.problem.mesh
    grid = grid or mesh
    phi = on_grid(adjoint, grid)
    notes = []
    bad = phi <= floor * phi.max()
    if bad.any():
        notes.append(f"{int(bad.sum())} of {phi.size} adjoint fluxes are zero or negative: "
                     "no window there (MCNP plays no weight-window game at a zero bound)")
    G = phi.shape[0]
    if points is not None:
        points = np.atleast_2d(np.asarray(points, float))
        S = np.atleast_2d(np.asarray(source, float))
        cells = np.array([grid.cell_index(p) for p in points])
        if (cells < 0).any():
            raise ValueError("a point source is outside the window grid")
        q = np.zeros((G, grid.ncell))
        np.add.at(q, (slice(None), cells), S.T)                   # particles/s per cell
    else:
        q = np.asarray(source, float).reshape(G, grid.ncell) * grid.volume[None, :]
    pos = np.where(bad, 0.0, phi)
    R = float((q * pos).sum())
    if R <= 0:
        raise ValueError("the source sees no adjoint flux: the response is zero")
    with np.errstate(divide="ignore"):
        lower = np.where(bad, 0.0, R / np.where(bad, 1.0, phi) * 2.0 / (1.0 + ratio))
    qs = q.sum()
    return Cadis(grid, R / qs, lower / qs, ratio, q * pos / R, q / qs,
                 adjoint.problem.xs.bounds, notes)


def fw_cadis_source(forward, response, grid=None, regions=None, per_group: bool = False,
                    floor: float = 1e-30) -> np.ndarray:
    """The FW-CADIS adjoint source (G, cells) from a forward solution.

    response: (G, cells) detector response function sigma_d, zero outside the tallies.
    regions:  None -- every cell is its own tally (a mesh tally: uniform relative
              uncertainty everywhere it is non-zero); or an integer array (cells,) of tally
              numbers (-1 = none): each tally's total response gets equal weight.
    per_group: weight each energy group on its own (for spectra) instead of the
              energy-integrated response."""
    mesh = forward.problem.mesh
    grid = grid or mesh
    phi = np.maximum(on_grid(forward, grid), 0.0)
    sd = np.asarray(response, float).reshape(phi.shape)
    if per_group:
        if regions is None:
            return np.where((sd > 0) & (phi > floor), sd / np.maximum(sd * phi, floor), 0.0)
        out = np.zeros_like(sd)
        for r in np.unique(regions[regions >= 0]):
            m = regions == r
            Rg = (sd[:, m] * phi[:, m] * grid.volume[None, m]).sum(1)
            out[:, m] = np.where(Rg[:, None] > floor, sd[:, m] / np.maximum(Rg, floor)[:, None], 0)
        return out
    if regions is None:
        R = (sd * phi).sum(0)
        return np.where(R[None, :] > floor, sd / np.maximum(R, floor)[None, :], 0.0)
    out = np.zeros_like(sd)
    for r in np.unique(regions[regions >= 0]):
        m = regions == r
        R = (sd[:, m] * phi[:, m] * grid.volume[None, m]).sum()
        if R > floor:
            out[:, m] = sd[:, m] / R
    return out
