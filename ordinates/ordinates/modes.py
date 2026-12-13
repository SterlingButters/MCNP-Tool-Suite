"""The two ways to use the solver on a problem described the way MCNP describes it
(sources and tallies):

    forward(mesh, xs, sources, tallies)          -> Forward: the tallies themselves, per
        source particle. A deterministic stand-in for the Monte Carlo run: no statistics,
        but discretisation error instead (mesh, directions, groups).
    weight_windows(mesh, xs, sources, tallies)   -> WeightWindows: an adjoint solve turned
        into weight windows and a biased source for the real MCNP run (CADIS for one
        tally, FW-CADIS for several or for a mesh tally).

The same sources, tallies and cross sections serve both, so the forward answer and the
adjoint estimate <q, phi+> of the same tally can be compared: they agree to the
discretisation error.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import numpy as np

from . import fcs
from . import tally as T
from .cadis import Cadis, cadis
from .quadrature import Quadrature, make as make_quadrature
from .solver import Problem, Solution, solve


def _quad(quad):
    if quad is None:
        return make_quadrature("qr4x4")
    return quad if isinstance(quad, Quadrature) else make_quadrature(quad)


def _mask(mesh, cells):
    cells = np.asarray(cells)
    m = np.zeros(mesh.ncell, bool)
    m[np.flatnonzero(cells.reshape(-1)) if cells.dtype == bool else cells] = True
    return m


def _layer(mesh, axis, i, window):
    """Mask of the cells touching node plane i of ``axis`` (both sides) behind the
    window, and the window's area."""
    n = (mesh.nx, mesh.ny, mesh.nz)
    fm, area = T.plane_mask(mesh, axis, window)
    a, b = [d for d in range(3) if d != axis]
    fm = fm.reshape(n[b], n[a])
    m = np.zeros(mesh.shape, bool)                               # (nz, ny, nx)
    for side in (i - 1, i):
        if 0 <= side < n[axis]:
            sl = [slice(None)] * 3
            sl[2 - axis] = side
            # the two remaining array axes are (b, a) in (z, y, x) order: b is the slower
            m[tuple(sl)] = fm
    return m.reshape(-1), float(area[fm.reshape(-1)].sum())


@dataclass
class _Src:
    q: Optional[np.ndarray]             # (G, cells) volume source for the solve
    boundary: Optional[np.ndarray]
    points: list
    strengths: list
    per_cell: np.ndarray                # (G, cells) particles per second born in each cell
    rate: float
    notes: List[str]


def _sources(mesh, xs, sources: Sequence[T.Source], quad, first_collision: bool) -> _Src:
    G = xs.G
    q = np.zeros((G, mesh.ncell))
    per = np.zeros((G, mesh.ncell))
    bnd, pts, strs, notes, rate = None, [], [], [], 0.0
    for s in sources:
        spec = np.asarray(s.spectrum, float)
        if spec.shape != (G,):
            raise ValueError(f"a source spectrum has {spec.size} values for {G} groups")
        rate += s.strength
        if s.kind == "volume":
            m = _mask(mesh, s.cells)
            V = mesh.volume[m].sum()
            if V <= 0:
                raise ValueError("a volume source has no cells")
            q[:, m] += s.strength * spec[:, None] / V
            per[:, m] += s.strength * spec[:, None] * mesh.volume[m][None, :] / V
        elif s.kind == "point":
            c = mesh.cell_index(s.point) if mesh.kind == "grid" else \
                int(mesh.locate(np.asarray(s.point, float)[None])[0])
            if c < 0:
                raise ValueError(f"the point source at {tuple(s.point)} is outside the mesh")
            per[:, c] += s.strength * spec
            if first_collision:
                pts.append(np.asarray(s.point, float))
                strs.append(s.strength * spec)
            else:
                q[:, c] += s.strength * spec / mesh.volume[c]
                note = ("a point source is spread over the cell that holds it: expect ray "
                        "effects")
                if note not in notes:
                    notes.append(note)
        elif s.kind == "density":
            Q = np.asarray(s.q, float)
            if Q.shape != (G, mesh.ncell):
                raise ValueError(f"a density source is {Q.shape}, the problem "
                                 f"({G}, {mesh.ncell})")
            Q = s.strength * Q / Q.sum()
            q += Q / mesh.volume[None, :]
            per += Q
        elif s.kind == "boundary":
            if mesh.kind != "grid":
                raise ValueError("boundary sources need a grid")
            f = T.FACES.index(s.face)
            ax = f // 2
            mu = quad.dirs[:, ax]
            enters = mu > 0 if f % 2 == 0 else mu < 0
            inflow = (quad.w[enters] * np.abs(mu[enters])).sum() * mesh.face_area[f]
            bnd = np.zeros((G, 6)) if bnd is None else bnd
            bnd[:, f] += s.strength * spec / inflow
            n = (mesh.nx, mesh.ny, mesh.nz)
            lay, _ = _layer(mesh, ax, 0 if f % 2 == 0 else n[ax], None)
            per[:, lay] += s.strength * spec[:, None] * mesh.volume[lay][None, :] \
                / mesh.volume[lay].sum()
        else:
            raise ValueError(f"unknown source kind {s.kind}")
    if rate <= 0:
        raise ValueError("no source")
    return _Src(q if q.any() else None, bnd, pts, strs, per, rate, notes)


@dataclass
class Forward:
    """A forward solve's result: the flux, the tallies and the source rate."""
    solution: Solution
    tallies: Dict[str, T.TallyResult]
    source_rate: float
    notes: List[str] = field(default_factory=list)
    normalized: bool = True             # tallies are per source particle

    def __getitem__(self, name) -> T.TallyResult:
        return self.tallies[name]

    def difference(self, other: "Forward") -> Dict[str, float]:
        """Relative difference of every tally from another run of the same problem (a
        finer mesh, more directions, more groups): the size of the discretisation error,
        the deterministic counterpart of MCNP's relative error."""
        out = {}
        for k, r in self.tallies.items():
            o = other.tallies[k].value
            out[k] = abs(r.value - o) / abs(o) if o else float("inf")
        return out

    def table(self) -> str:
        """The tallies as text, laid out like MCNP's tally tables."""
        out = []
        for r in self.tallies.values():
            t = r.tally
            unit = {"cell": "flux averaged over the cells", "mesh": "flux averaged over the mesh",
                    "current": "particles crossing the surface",
                    "surface": "flux averaged over the surface",
                    "point": "flux at the point"}[t.kind]
            mult = "" if t.response is None else \
                (f" x {t.response}" if isinstance(t.response, str) else " x response")
            out.append(f"tally {t.name}  ({t.mcnp}:{t.particle or 'n'})  {unit}{mult}, "
                       "per source particle")
            if r.edges is not None and r.bins.size > 1:
                out.append("      energy (MeV)        value")
                for e, v in zip(r.edges[1:], r.bins):
                    out.append(f"      {e:11.4E}   {v:12.5E}")
            out.append(f"      total         {r.value:12.5E}")
            for k, v in r.parts.items():
                if k != "area":
                    out.append(f"        {k:<12s}{v:12.5E}")
            out += [f"      note: {n}" for n in r.notes]
        b = self.solution.balance
        out.append(f"balance: {b['relative']:.1e} of the source unaccounted for; "
                   f"{self.solution.sweeps} sweeps, {self.solution.seconds:.1f} s")
        out += [f"note: {n}" for n in list(self.notes) + list(self.solution.notes)]
        return "\n".join(out)


def forward(mesh, xs, sources: Sequence[T.Source], tallies: Sequence[T.Tally], quad=None,
            pn: Optional[int] = None, scheme: Optional[str] = None,
            first_collision: bool = True, normalize: bool = True, **solve_options) -> Forward:
    """Solve the forward problem and evaluate the tallies.

    quad: a Quadrature or its name ("qr4x4" by default). first_collision: treat point
    sources analytically. normalize: per source particle, like MCNP (False: for
    the strengths as given). Everything else goes to ``solve`` (solver, accel, tol, ...).
    """
    quad = _quad(quad)
    src = _sources(mesh, xs, sources, quad, first_collision)
    notes = list(src.notes)
    planes = []
    for t in tallies:
        if t.kind in ("current", "surface"):
            if mesh.kind != "grid":
                raise ValueError(f"tally {t.name}: surface tallies need a grid")
            pl = (t.axis, T.plane_index(mesh, t.axis, t.at))
            if pl not in planes:
                planes.append(pl)
    mom = unc = None
    if src.points:
        mom, unc = fcs.first_collision(mesh, xs, np.array(src.points), np.array(src.strengths),
                                       pn, scheme=scheme)
    prob = Problem(mesh, xs, quad, source=src.q, boundary=src.boundary, moments=mom,
                   uncollided=unc, scheme=scheme, pn=pn, planes=planes or None)
    sol = solve(prob, **solve_options)
    scale = 1.0 / src.rate if normalize else 1.0
    fis = solve_options.get("fission", True)
    res = {t.name: T.evaluate(t, sol, src.points, src.strengths, fis, scale) for t in tallies}
    return Forward(sol, res, src.rate, notes, normalize)


def _on_fine(obj, parent, n_coarse):
    """A source or tally carried to a refined grid: cell sets follow their cells."""
    from dataclasses import replace
    c = getattr(obj, "cells", None)
    if c is None:
        return obj
    m = np.zeros(n_coarse, bool)
    c = np.asarray(c)
    m[np.flatnonzero(c.reshape(-1)) if c.dtype == bool else c] = True
    return replace(obj, cells=m[parent])


def forward_extrapolated(grid, xs, sources, tallies, k: int = 2, **options) -> Forward:
    """Richardson extrapolation of the forward tallies on a grid: solve on the grid and on
    the grid with every cell cut k x k x k, and combine as for a first-order scheme
    (the step characteristic): T = T_fine + (T_fine - T_coarse) / (k - 1). Each tally's
    ``parts["error"]`` is |T - T_fine|, an estimate of how far the fine answer still is
    from the converged one. Costs about k^3 + 1 coarse solves."""
    if grid.kind != "grid":
        raise ValueError("extrapolation needs a grid")
    if options.get("scheme", "sc") not in ("sc", "step", None):
        raise ValueError("extrapolation assumes a first-order scheme: sc or step")
    coarse = forward(grid, xs, sources, tallies, **options)
    fine_g = grid.refined(k)
    fs = [_on_fine(s, fine_g.parent, grid.ncell) for s in sources]
    ft = [_on_fine(t, fine_g.parent, grid.ncell) for t in tallies]
    fine = forward(fine_g, xs, fs, ft, **options)
    for name, r in fine.tallies.items():
        c = coarse.tallies[name]
        a = 1.0 / (k - 1)
        new = r.bins + a * (r.bins - c.bins)
        r.parts = {kk: v + a * (v - c.parts.get(kk, v)) for kk, v in r.parts.items()}
        r.parts["error"] = float(abs(new.sum() - r.value))
        r.parts["coarse"], r.parts["fine"] = c.value, r.value
        if r.field_total is not None:
            r.notes.append("the mesh field is the fine solve's (not extrapolated)")
        r.bins, r.value = new, float(new.sum())
    fine.notes.append(f"Richardson-extrapolated from cells of the given size and 1/{k} of it")
    return fine


# ============================================================================ adjoint
def adjoint_source(t: T.Tally, mesh, xs, point_ok: bool = True):
    """What a tally looks like to the adjoint equation: (density (G, cells), point,
    strengths (G,)) with one of the two set, scaled so that <source, forward flux> is the
    tally. Cell and mesh tallies are their response in their cells; a point tally is an
    adjoint point source; a surface tally is spread over the cells touching the
    surface (the flux there stands for the surface flux; a current is taken as flux x
    area / 2, its value for an isotropic flux)."""
    R = T.response_array(t, xs) * T.energy_weight(t, xs)[None, :]
    q = np.zeros((xs.G, mesh.ncell))
    if t.kind == "cell":
        m = _mask(mesh, t.cells)
        q[:, m] = R[mesh.mat[m]].T / mesh.volume[m].sum()
    elif t.kind == "mesh":
        if t.cells is None:
            q[:] = R[mesh.mat].T / mesh.volume.sum()
        else:                                  # a region of the mesh's cells
            m = _mask(mesh, t.cells)
            q[:, m] = R[mesh.mat[m]].T / mesh.volume[m].sum()
    elif t.kind == "point":
        c = mesh.cell_index(t.point) if mesh.kind == "grid" else \
            int(mesh.locate(np.asarray(t.point, float)[None])[0])
        if c < 0:
            raise ValueError(f"tally {t.name}: the point is outside the mesh")
        if point_ok:
            return None, np.asarray(t.point, float), R[mesh.mat[c]]
        q[:, c] = R[mesh.mat[c]] / mesh.volume[c]
    else:
        if mesh.kind != "grid":
            raise ValueError(f"tally {t.name}: surface tallies need a grid")
        lay, area = _layer(mesh, t.axis, T.plane_index(mesh, t.axis, t.at), t.window)
        if not lay.any():
            raise ValueError(f"tally {t.name}: the window holds no face of the grid")
        q[:, lay] = R[0][:, None] * (0.5 * area if t.kind == "current" else 1.0) \
            / mesh.volume[lay].sum()
    return q, None, None


def _to_grid(mesh, per_cell, grid):
    """Particles per second per mesh cell -> source density on the window grid."""
    if grid is mesh:
        return per_cell / mesh.volume[None, :]
    c = mesh.centers
    i = np.searchsorted(grid.x, c[:, 0], "right") - 1
    j = np.searchsorted(grid.y, c[:, 1], "right") - 1
    k = np.searchsorted(grid.z, c[:, 2], "right") - 1
    ok = (i >= 0) & (i < grid.nx) & (j >= 0) & (j < grid.ny) & (k >= 0) & (k < grid.nz)
    cell = ((k * grid.ny + j) * grid.nx + i)[ok]
    out = np.stack([np.bincount(cell, weights=per_cell[g][ok], minlength=grid.ncell)
                    for g in range(per_cell.shape[0])])
    return out / grid.volume[None, :]


def flux_at(solution, point, collided_only: bool = False) -> np.ndarray:
    """(G,) scalar flux at a point: on a grid the cell values interpolated (``at_point``),
    on tets the linear solution of the tet that holds it (plus, unless collided_only,
    the uncollided flux there of a first-collision source, as its tet's average)."""
    mesh = solution.problem.mesh
    if mesh.kind == "grid":
        return at_point(mesh, solution.scalar(collided_only), point)
    out = np.array([mesh.value_at(solution.phi[g, 0], point)
                    for g in range(solution.phi.shape[0])])
    unc = solution.problem.uncollided
    if unc is not None and not collided_only:
        out = out + at_point(mesh, unc, point)
    return out


def at_point(mesh, values, point) -> np.ndarray:
    """(G,) cell-centred values (G, cells) interpolated to a point: trilinear between cell
    centres on a grid (held flat beyond the outer centres), the holding tet's value on a
    tet mesh."""
    if mesh.kind != "grid":
        c = int(mesh.locate(np.asarray(point, float)[None])[0])
        return values[:, c]
    from scipy.interpolate import RegularGridInterpolator
    ax = [0.5 * (e[1:] + e[:-1]) for e in (mesh.z, mesh.y, mesh.x)]
    p = np.array([np.clip(point[2], ax[0][0], ax[0][-1]), np.clip(point[1], ax[1][0], ax[1][-1]),
                  np.clip(point[0], ax[2][0], ax[2][-1])])
    keep = [a.size > 1 for a in ax]
    axes = [a for a, k in zip(ax, keep) if k]
    out = np.zeros(values.shape[0])
    for g in range(values.shape[0]):
        v = values[g].reshape(mesh.shape)
        v = v[tuple(slice(None) if k else 0 for k in keep)]
        out[g] = RegularGridInterpolator(axes, v)(p[keep])[0] if axes else v
    return out


@dataclass
class WeightWindows:
    """A CADIS / FW-CADIS result: the windows and biased source, and the adjoint solution."""
    cadis: Cadis                        # windows (cadis.lower) and biased source
    adjoint: Solution
    method: str                         # "cadis" / "fw-cadis"
    forward: Optional[Forward]          # the forward run FW-CADIS started from
    estimate: float                     # <q, phi+> per source particle (point sources:
                                        # phi+ interpolated to the point)
    xs: object
    notes: List[str] = field(default_factory=list)

    def lower(self) -> Dict[str, np.ndarray]:
        """particle -> (its groups, cells) lower bounds, and see ``bounds``."""
        return {p: self.cadis.lower[self.xs.groups_of(p)[0]] for p in self.particles()}

    def particles(self) -> List[str]:
        if self.xs.particles:
            return sorted(set(self.xs.particles))
        return ["n"]

    def bounds(self) -> Dict[str, np.ndarray]:
        return {p: self.xs.groups_of(p)[1] for p in self.particles()}

    def write(self, path: str, max_bins: Optional[int] = None) -> str:
        """Write the WWINP file MCNP reads (WWP:n 5 3 5 0 -1, see ``mcnpio.wwp_card``).
        ``max_bins``: at most that many energy bins per particle (``cadis.coarsen``: the
        groups whose importance is most alike merged first)."""
        from .cadis import coarsen
        from .mcnpio import write_wwinp
        low, bnd = self.lower(), self.bounds()
        if max_bins:
            for p in list(low):
                low[p], bnd[p], _ = coarsen(low[p], bnd[p], max_bins)
        return write_wwinp(path, self.cadis.grid, low, bnd)


def weight_windows(mesh, xs, sources: Sequence[T.Source], tallies: Sequence[T.Tally],
                   method: Optional[str] = None, grid=None, quad=None,
                   pn: Optional[int] = None, scheme: Optional[str] = None, ratio: float = 5.0,
                   first_collision: bool = True, forward_run: Optional[Forward] = None,
                   floor: float = 1e-30, **solve_options) -> WeightWindows:
    """Weight windows and a biased source for the tallies.

    method: "cadis" (one tally: every history is pushed towards it), "fw-cadis" (several
    tallies or a mesh tally: a forward solve first, then an adjoint whose source is each
    tally's response divided by its forward estimate, so all of them converge at a similar
    rate). None picks by the tallies. grid: the Grid to put the windows on (needed for a
    tet mesh; default: the solver's grid). forward_run: a ``forward`` result to reuse for
    FW-CADIS. floor: adjoint fluxes below floor x the largest get no window (MCNP plays no
    game there); otherwise groups the source can never reach would get bounds of 1e70.
    """
    quad = _quad(quad)
    tallies = list(tallies)
    if not tallies:
        raise ValueError("weight windows need at least one tally to aim at")
    if method is None:
        method = "cadis" if len(tallies) == 1 and tallies[0].kind != "mesh" else "fw-cadis"
    if method not in ("cadis", "fw-cadis"):
        raise ValueError('method: "cadis" or "fw-cadis"')
    if method == "cadis" and len(tallies) > 1:
        raise ValueError("CADIS aims at one tally: use FW-CADIS for several")
    grid = grid or mesh
    if grid.kind != "grid":
        raise ValueError("weight windows go on a Grid: pass grid=... with a tet mesh")
    src = _sources(mesh, xs, sources, quad, first_collision)
    notes = list(src.notes)
    q = np.zeros((xs.G, mesh.ncell))
    pts, strs = [], []
    fwd = None
    if method == "cadis":
        d, p, s = adjoint_source(tallies[0], mesh, xs, first_collision)
        if d is None:
            pts.append(p), strs.append(s)
        else:
            q += d
    else:
        fwd = forward_run or forward(mesh, xs, sources, tallies, quad, pn, scheme,
                                     first_collision, normalize=False, **solve_options)
        phi = np.maximum(fwd.solution.scalar(), 0.0)
        for t in tallies:
            d, p, s = adjoint_source(t, mesh, xs, first_collision)
            if t.kind == "mesh":                 # every cell is its own tally
                own = (d * phi).sum(0)
                q += np.where(own[None, :] > 0, d / np.where(own > 0, own, 1.0)[None, :], 0.0)
                continue
            est = fwd.tallies[t.name].value * (fwd.source_rate if fwd.normalized else 1.0)
            if d is not None:
                est = float((d * phi * mesh.volume[None, :]).sum())
            if est <= 0:
                notes.append(f"tally {t.name}: the forward estimate is zero, left out of "
                             "the adjoint source")
                continue
            if d is None:
                pts.append(p), strs.append(s / est)
            else:
                q += d / est
    mom = unc = None
    if pts:
        mom, unc = fcs.first_collision(mesh, xs, np.array(pts), np.array(strs), pn, adjoint=True,
                                       scheme=scheme)
    prob = Problem(mesh, xs, quad, source=q if q.any() else None, moments=mom, uncollided=unc,
                   scheme=scheme, pn=pn)
    adj = solve(prob, adjoint=True, **solve_options)
    win = cadis(adj, _to_grid(mesh, src.per_cell, grid), grid, ratio, floor=floor)
    notes += win.notes
    est = win.response
    if any(s.kind == "point" for s in sources):
        # the response read at the source points themselves, not over their cells: the
        # collided adjoint flux interpolated, the uncollided one exact
        est = 0.0
        full = adj.scalar()
        for s_ in sources:
            if s_.kind == "point":
                val = flux_at(adj, s_.point, collided_only=True)
                for r1, S1 in zip(pts, strs):
                    val = val + fcs.direct(mesh, xs, r1, S1, s_.point)
                if not pts:
                    val = flux_at(adj, s_.point)
                est += s_.strength * float(np.dot(s_.spectrum, val))
            else:
                one = _sources(mesh, xs, [s_], quad, first_collision)
                est += float((one.per_cell * full).sum())
        est /= src.rate
    return WeightWindows(win, adj, method, fwd, est, xs, notes)



# ============================================================================ eigenvalue
@dataclass
class Eigen:
    """A k-eigenvalue solve: k, the flux shape (its solution; any normalisation) and how
    the power iteration went."""
    k: float
    solution: Solution
    outers: int
    converged: bool
    notes: List[str] = field(default_factory=list)

    def production(self) -> np.ndarray:
        """(cells,) fission neutrons born per cm³ per unit of the flux shape."""
        sol = self.solution
        xs, m = sol.problem.xs, sol.problem.mesh
        phi = sol.scalar()
        return (xs.nu_sigma_f[m.mat] * phi.T).sum(1)


def eigenvalue(mesh, xs, quad=None, pn: Optional[int] = None, scheme: Optional[str] = None,
               k0: float = 1.0, phi0: Optional[np.ndarray] = None, tol_k: float = 1e-5,
               tol_source: float = 1e-4, max_outer: int = 300, **solve_options) -> Eigen:
    """k-eigenvalue by power iteration: each outer solves the fixed-source problem with the
    fission source of the last flux divided by k (``solve``, fission off inside), then
    k <- k · (new production / old). ``phi0`` / ``k0``: a guess (e.g. the last step's), which
    cuts the outers when the problem changed little. Converged when k changes by less than
    ``tol_k`` and the fission source by less than ``tol_source`` (largest relative change
    where it is above 1e-6 of its maximum)."""
    if not xs.fissile:
        raise ValueError("no fissile material: a k-eigenvalue needs fission")
    quad = _quad(quad)
    vol = np.asarray(mesh.volume, float)
    mat = np.asarray(mesh.mat)
    nsf, chi = xs.nu_sigma_f[mat], xs.chi[mat]          # (cells, G)
    phi = np.ones((xs.G, mesh.ncell)) if phi0 is None else np.asarray(phi0, float)
    prod = (nsf * phi.T).sum(1)
    if not (prod * vol).sum() > 0:
        phi = np.ones((xs.G, mesh.ncell))
        prod = (nsf * phi.T).sum(1)
    k, notes = float(k0), []
    solve_options = {**solve_options, "fission": False}
    sol, converged, it = None, False, 0
    for it in range(1, max_outer + 1):
        q = (chi * prod[:, None]).T / k                 # (G, cells) per cm³
        sol = solve(Problem(mesh, xs, quad, source=q, scheme=scheme, pn=pn), **solve_options)
        phi = sol.scalar()
        new = (nsf * phi.T).sum(1)
        k_new = k * (new * vol).sum() / (prod * vol).sum()
        a, b = new / (new * vol).sum(), prod / (prod * vol).sum()
        big = b > 1e-6 * b.max()
        change = float(np.max(np.abs(a[big] - b[big]) / b[big])) if big.any() else 0.0
        dk = abs(k_new - k) / k_new
        k, prod = k_new, new
        if dk < tol_k and change < tol_source:
            converged = True
            break
    if not converged:
        notes.append(f"power iteration not converged in {max_outer} outers")
    return Eigen(k, sol, it, converged, notes)
