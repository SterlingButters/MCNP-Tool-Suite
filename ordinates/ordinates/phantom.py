"""Phantoms: the response inside a body (a vehicle, a shield, a phantom) that is not in the
problem, and weight windows that converge what would reach it wherever it might be placed.

Two problems on two meshes (docs/math.md §17):

* the body alone, in vacuum: its response function ``A(E, Omega)``, the response in its
  target per unit fluence of a plane wave travelling along ``Omega`` -- one adjoint solve
  (``response_function``), read from the adjoint flux leaving the body's box in every
  direction (``leakage_by_direction``), with the target's uncollided part traced exactly
  (``uncollided``) and the rest from a first-collision source;
* the ambient problem without the body: its flux ``phi(r, E)``. The response the body would
  have at ``r``, any orientation, is ``sum_g Abar_g phi_g(r)`` (``ResponseFunction.isotropic``,
  ``map_estimate``), and FW-CADIS on that, every voxel of the placement region its own tally
  (``windows``), converges the part of the field that would get into the body.

    rf = response_function(body_grid, body_xs, target_mask, response, quad="qr8x8")
    rf.A            (G, n) per unit fluence, plane wave travelling along rf.dirs[n]
    rf.isotropic()  (G,) its average over directions (any orientation)
    rf.along(u)     (G,) for any direction (uncollided exact, the rest interpolated)
    w = windows(grid, xs, sources, region_mask, [rf], ratio=5)   # ordinates WeightWindows
    R = map_estimate(w.forward.solution, rf.isotropic(), region_mask)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence

import numpy as np
from numba import njit, prange

from . import fcs as _fcs
from . import tally as T
from .solver import Problem, solve

FOUR_PI = 4.0 * math.pi


def leakage_by_direction(solution) -> np.ndarray:
    """(G, n) the solution's leakage through the mesh's outer faces, by direction:
    sum over faces of the integral of |Omega_n . n| psi_n dA for the directions leaving them.

    Forward: particles leaving along Omega_n per second (not weighted by w_n). Adjoint: the
    solver works with the direction-reversed flux, so entry n is the importance carried by
    particles *entering* along -Omega_n; with an adjoint source r (per cm^3, as for a
    forward detector response) the solver's angular flux is the importance per particle
    divided by 4 pi (it emits r / 4 pi per steradian), which ``response_function`` undoes."""
    d = solution.directional
    if d is None:
        raise ValueError("solve with Problem(directions=True) on a grid to keep the flows "
                         "by direction")
    return d[:, :, :6].sum(2)


@dataclass
class ResponseFunction:
    """A body's response per unit fluence of a plane wave, by direction and group."""
    dirs: np.ndarray                    # (n, 3) travel directions of the plane waves
    weights: np.ndarray                 # (n,) their quadrature weights (sum 4 pi)
    A: np.ndarray                       # (G, n) response per unit fluence (response x cm^2)
    uncollided: Optional[np.ndarray]    # (G, n) its uncollided part (traced), or None
    bounds: np.ndarray                  # the groups' energy bounds (as the cross sections)
    particles: Optional[List[str]]
    volume: float                       # the target's volume (cm^3)
    notes: List[str] = field(default_factory=list)
    solution: object = None             # the adjoint solve
    _trace: object = None               # (grid, xs, target, response, k) for ``along``

    def isotropic(self) -> np.ndarray:
        """(G,) Abar: the response per unit fluence in an isotropic field, i.e. averaged over
        all orientations of the body; the response at r is sum_g Abar_g phi_g(r)."""
        return (self.A * self.weights[None, :]).sum(1) / FOUR_PI

    def along(self, u, k: int = 4) -> np.ndarray:
        """(G,) the response per unit fluence of a plane wave travelling along ``u``: the
        uncollided part traced exactly, the collided part interpolated between the ``k``
        nearest directions (inverse-angle weights)."""
        u = np.asarray(u, float)
        u = u / np.linalg.norm(u)
        coll = self.A - (self.uncollided if self.uncollided is not None else 0.0)
        c = self.dirs @ u
        idx = np.argsort(-c)[:k]
        ang = np.arccos(np.clip(c[idx], -1.0, 1.0)) + 1e-9
        wt = 1.0 / ang
        out = (coll[:, idx] * wt).sum(1) / wt.sum()
        if self.uncollided is not None and self._trace is not None:
            out = out + uncollided(*self._trace[:4], u[None, :], k=self._trace[4])[:, 0]
        elif self.uncollided is not None:
            out = out + (self.uncollided[:, idx] * wt).sum(1) / wt.sum()
        return out


# ------------------------------------------------------------------- uncollided, traced
@njit(cache=True)
def _tau_out(x, y, z, mat, st, p, u, G):
    """Optical depth per group from p to the grid's boundary along u."""
    nx, ny, nz = x.size - 1, y.size - 1, z.size - 1
    tau = np.zeros(G)
    i = min(max(np.searchsorted(x, p[0], side="right") - 1, 0), nx - 1)
    j = min(max(np.searchsorted(y, p[1], side="right") - 1, 0), ny - 1)
    k = min(max(np.searchsorted(z, p[2], side="right") - 1, 0), nz - 1)
    px, py, pz = p[0], p[1], p[2]
    while True:
        tx = ((x[i + 1] if u[0] > 0 else x[i]) - px) / u[0] if u[0] != 0 else 1e300
        ty = ((y[j + 1] if u[1] > 0 else y[j]) - py) / u[1] if u[1] != 0 else 1e300
        tz = ((z[k + 1] if u[2] > 0 else z[k]) - pz) / u[2] if u[2] != 0 else 1e300
        t = max(0.0, min(tx, min(ty, tz)))
        m = mat[(k * ny + j) * nx + i]
        for g in range(G):
            tau[g] += st[m, g] * t
        px += t * u[0]
        py += t * u[1]
        pz += t * u[2]
        if tx <= t:
            i += 1 if u[0] > 0 else -1
        if ty <= t:
            j += 1 if u[1] > 0 else -1
        if tz <= t:
            k += 1 if u[2] > 0 else -1
        if i < 0 or i >= nx or j < 0 or j >= ny or k < 0 or k >= nz:
            return tau


@njit(parallel=True, cache=True)
def _uncollided(x, y, z, mat, st, pts, wts, resp, dirs, out):
    G = st.shape[1]
    for n in prange(dirs.shape[0]):
        back = -dirs[n]
        for p in range(pts.shape[0]):
            tau = _tau_out(x, y, z, mat, st, pts[p], back, G)
            for g in range(G):
                out[g, n] += wts[p] * resp[p, g] * math.exp(-tau[g])


def _target_points(grid, target, k):
    """k^3 points per target cell (midpoints of a k-split) and their volumes."""
    cells = np.flatnonzero(target)
    kk, jj, ii = np.unravel_index(cells, grid.shape)
    off = (np.arange(k) + 0.5) / k
    oz, oy, ox = (a.ravel() for a in np.meshgrid(off, off, off, indexing="ij"))
    base = np.stack([grid.x[ii], grid.y[jj], grid.z[kk]], 1)
    size = np.stack([grid.dx[ii], grid.dy[jj], grid.dz[kk]], 1)
    pts = (base[:, None, :] + size[:, None, :] * np.stack([ox, oy, oz], 1)[None]).reshape(-1, 3)
    vol = np.repeat(grid.volume[cells] / k ** 3, k ** 3)
    return cells, pts, vol


def _response_by_cell(response, xs, cells, grid):
    """(cells, G) the target response per unit flux in each target cell."""
    R = np.asarray(response, float)
    if R.ndim == 1:
        return np.broadcast_to(R, (cells.size, xs.G))
    return R[grid.mat[cells]]                           # (materials, G)


def uncollided(grid, xs, target, response, dirs, k: int = 4) -> np.ndarray:
    """(G, n) the uncollided response per unit fluence of plane waves travelling along
    ``dirs``: the integral over the target of r exp(-tau), tau from the point back to the
    grid's boundary against the wave (the target attenuates itself), by k^3 points per
    target cell."""
    target = np.asarray(target, bool).reshape(-1)
    cells, pts, vol = _target_points(grid, target, k)
    R = _response_by_cell(response, xs, cells, grid)
    resp = np.ascontiguousarray(np.repeat(R, k ** 3, axis=0))
    out = np.zeros((xs.G, len(dirs)))
    _uncollided(grid.x, grid.y, grid.z, np.ascontiguousarray(grid.mat, np.int64),
                np.ascontiguousarray(xs.sigma_t), pts, vol, resp,
                np.ascontiguousarray(dirs, float), out)
    return out


def _fcs_points(grid, target, response, xs, n_max):
    """Points standing for the target in its first-collision source: one per target cell
    (its centre) when there are at most n_max cells, else n_max cells spread evenly
    through them, each carrying the volume of the cells it stands for."""
    cells = np.flatnonzero(target)
    R = _response_by_cell(response, xs, cells, grid)
    V = grid.volume[cells]
    if cells.size <= n_max:
        pick = np.arange(cells.size)
        S = R * V[:, None]
    else:
        pick = np.linspace(0, cells.size - 1, n_max).round().astype(int)
        # each picked cell stands for the run of cells up to the next one
        edges = np.r_[0, (pick[1:] + pick[:-1]) // 2 + 1, cells.size]
        S = np.stack([(R[a:b] * V[a:b, None]).sum(0) for a, b in zip(edges[:-1], edges[1:])])
    return grid.centers[cells[pick]], np.ascontiguousarray(S)


def response_function(grid, xs, target, response, quad=None, pn: Optional[int] = None,
                      scheme: Optional[str] = None, first_collision: bool = True,
                      fcs_points: int = 64, trace_points: int = 4,
                      **solve_options) -> ResponseFunction:
    """The body's response function on its own grid (the body in vacuum: nothing comes
    back once it leaves the grid). ``target``: mask of the grid's cells where the response
    is scored; ``response``: (G,) or (materials, G) the response per unit flux there (a
    dose function). ``first_collision``: the target's uncollided adjoint traced exactly
    (``uncollided``) and only the collided part left to the S_N solve, through a
    first-collision source from ``fcs_points`` points in the target; otherwise one plain
    adjoint solve (ray effects of the uncollided adjoint across empty spaces in the body).
    """
    from .modes import _quad
    if grid.kind != "grid":
        raise ValueError("a response function needs a grid (the flows by direction)")
    quad = _quad(quad)
    target = np.asarray(target, bool).reshape(-1)
    if not target.any():
        raise ValueError("the target holds no cell of the grid")
    notes: List[str] = []
    R = np.asarray(response, float)
    if first_collision:
        pts, S = _fcs_points(grid, target, response, xs, fcs_points)
        mom, unc = _fcs.first_collision(grid, xs, pts, S, pn, adjoint=True, scheme=scheme)
        prob = Problem(grid, xs, quad, moments=mom, uncollided=unc, scheme=scheme, pn=pn,
                       directions=True)
        if np.flatnonzero(target).size > fcs_points:
            notes.append(f"the target's first-collision source from {fcs_points} of its "
                         f"{int(target.sum())} cells")
    else:
        q = np.zeros((xs.G, grid.ncell))
        cells = np.flatnonzero(target)
        q[:, cells] = _response_by_cell(response, xs, cells, grid).T
        prob = Problem(grid, xs, quad, source=q, scheme=scheme, pn=pn, directions=True)
    sol = solve(prob, adjoint=True, **solve_options)
    A = FOUR_PI * leakage_by_direction(sol)
    dirs = -quad.dirs                                   # the plane waves' directions
    unc_part = None
    if first_collision:
        unc_part = uncollided(grid, xs, target, response, dirs, k=trace_points)
        A = A + unc_part
    notes += sol.notes
    return ResponseFunction(dirs, np.asarray(quad.w, float), A, unc_part,
                            np.asarray(xs.bounds, float), xs.particles,
                            float(grid.volume[target].sum()), notes, sol,
                            (grid, xs, target, response, trace_points) if first_collision
                            else None)


# ------------------------------------------------------------------- the ambient side
def region_tally(name: str, region, abar, particle: Optional[str] = None) -> T.Tally:
    """A mesh tally over the placement region whose response is the body's Abar: every
    voxel is its own tally in FW-CADIS (``modes.weight_windows``)."""
    return T.mesh_flux(name, cells=np.asarray(region, bool).reshape(-1),
                       response=np.asarray(abar, float), particle=particle)


def windows(mesh, xs, sources, region, bodies: Sequence, names: Optional[Sequence[str]] = None,
            **options):
    """FW-CADIS weight windows for one or more bodies that could be anywhere in ``region``
    (mask of ``mesh``'s cells): each body's ``ResponseFunction`` (or its (G,) Abar) is a
    region tally; FW-CADIS divides each voxel of each by its forward estimate, so every
    voxel's would-be response converges at a similar rate and, in each voxel, the part of
    the spectrum that would get into the body converges best. ``options`` go to
    ``modes.weight_windows`` (quad, pn, ratio, solver, ...)."""
    from .modes import weight_windows
    ts = []
    for k, b in enumerate(bodies):
        abar = b.isotropic() if isinstance(b, ResponseFunction) else np.asarray(b, float)
        if isinstance(b, ResponseFunction):
            _check_groups(b, xs)
        if abar.shape != (xs.G,):
            raise ValueError(f"body {k}: Abar has {abar.shape[0]} groups, the problem {xs.G}")
        ts.append(region_tally(names[k] if names else f"body {k + 1}", region, abar))
    return weight_windows(mesh, xs, sources, ts, method="fw-cadis", **options)


def _check_groups(rf: ResponseFunction, xs):
    b = np.asarray(xs.bounds, float)
    if b.shape != rf.bounds.shape or not np.allclose(b, rf.bounds, rtol=1e-9):
        raise ValueError("the body's response function has other energy groups than the "
                         "problem: collapse both with the same groups")


def map_estimate(solution, abar, region=None) -> np.ndarray:
    """(cells,) the body's response if it were at each voxel, any orientation:
    sum_g Abar_g phi_g (the uncollided flux included); 0 outside ``region``."""
    phi = solution.scalar()
    out = (np.asarray(abar, float)[:, None] * phi).sum(0)
    if region is not None:
        out = np.where(np.asarray(region, bool).reshape(-1), out, 0.0)
    return out
