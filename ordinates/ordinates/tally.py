"""Sources and tallies for the forward mode: the pieces of an MCNP problem description
that a transport solve needs, in MCNP's own terms.

Sources (an SDEF, reduced to what the solver takes): ``point_source``,
``volume_source``, ``boundary_source``, each with a group spectrum from ``line_spectrum``,
``watt_spectrum``, ``maxwell_spectrum``, ``histogram_spectrum`` or ``tabulated_spectrum``.

Tallies, all per source particle like MCNP's:

    cell_flux        F4   flux averaged over a set of cells (1/cm^2)
    mesh_flux        FMESH  the flux in every cell of the mesh, or of another grid
    surface_current  F1   particles crossing a plane (or a window of it), both ways
    surface_flux     F2   flux averaged over that surface (1/cm^2)
    point_flux       F5   flux at a point (1/cm^2), by integrating what every cell emits
                          towards it along straight lines: no ray effects at the detector

Each takes ``response`` (the FM / DE-DF multiplier: a named material response, or a value
per group) and ``ebins`` (the E card: ascending upper bounds, MeV).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence

import numpy as np

from .quadrature import harmonics

FACES = ("x-", "x+", "y-", "y+", "z-", "z+")
MCNP = {"cell": "F4", "mesh": "FMESH", "current": "F1", "surface": "F2", "point": "F5"}


# ============================================================================ spectra
def _bounds(xs, particle):
    idx, b = xs.groups_of(particle)
    if b is None:
        raise ValueError("the cross sections carry no group bounds: give the spectrum as "
                         "an array with one value per group")
    return idx, np.asarray(b, float)


def _place(xs, idx, p):
    out = np.zeros(xs.G)
    out[idx] = p
    return out


def line_spectrum(xs, energies, probabilities=None, particle: str = "n") -> np.ndarray:
    """Discrete energies (MeV) with relative probabilities (SI L / SP): each line goes in
    the group that holds it. Lines outside the groups are lost, not renormalised."""
    idx, b = _bounds(xs, particle)
    E = np.atleast_1d(np.asarray(energies, float))
    p = np.ones(E.size) if probabilities is None else np.asarray(probabilities, float)
    g = b.size - 1 - np.searchsorted(b[::-1], E, "left")          # group of each line
    ok = (g >= 0) & (g < b.size - 1) & (E <= b[0])
    return _place(xs, idx, np.bincount(g[ok], weights=p[ok], minlength=b.size - 1) / p.sum())


def tabulated_spectrum(xs, E, pdf, particle: str = "n") -> np.ndarray:
    """A density p(E) given at points E (MeV, ascending; SI A / SP), linear in between."""
    idx, b = _bounds(xs, particle)
    E, pdf = np.asarray(E, float), np.asarray(pdf, float)
    grid = np.unique(np.concatenate([E, b[(b > E[0]) & (b < E[-1])]]))
    f = np.interp(grid, E, pdf)
    cum = np.concatenate([[0.0], np.cumsum(0.5 * (f[1:] + f[:-1]) * np.diff(grid))])
    at = np.interp(b, grid, cum)                                  # (flat outside the table)
    return _place(xs, idx, (at[:-1] - at[1:]) / cum[-1])


def histogram_spectrum(xs, edges, probabilities, particle: str = "n") -> np.ndarray:
    """Bins (SI H: n + 1 ascending edges, MeV) with the probability of each (SP D), uniform
    in energy inside a bin."""
    idx, b = _bounds(xs, particle)
    e, p = np.asarray(edges, float), np.asarray(probabilities, float)
    if p.size == e.size:                                          # MCNP's leading 0
        p = p[1:]
    cum = np.concatenate([[0.0], np.cumsum(p)])
    at = np.interp(b, e, cum)
    return _place(xs, idx, (at[:-1] - at[1:]) / cum[-1])


def _formula(xs, particle, f):
    idx, b = _bounds(xs, particle)
    E = np.geomspace(1e-11, 60.0, 6000)
    return tabulated_spectrum(xs, E, f(E), particle)


def watt_spectrum(xs, a: float = 0.965, b: float = 2.29, particle: str = "n") -> np.ndarray:
    """Watt fission spectrum exp(-E/a) sinh(sqrt(b E)) (SP -3 a b; MCNP's defaults)."""
    return _formula(xs, particle, lambda E: np.exp(-E / a) * np.sinh(np.sqrt(b * E)))


def maxwell_spectrum(xs, a: float = 1.2895, particle: str = "n") -> np.ndarray:
    """Maxwell fission spectrum sqrt(E) exp(-E/a) (SP -2 a; MCNP's default)."""
    return _formula(xs, particle, lambda E: np.sqrt(E) * np.exp(-E / a))


# ============================================================================ sources
@dataclass
class Source:
    """A source: point, volume or boundary, with its group spectrum and strength."""
    kind: str                           # "point" / "volume" / "boundary"
    spectrum: np.ndarray                # (G,) probability of each group
    strength: float = 1.0               # particles per second (relative weight)
    point: Optional[Sequence[float]] = None
    cells: Optional[np.ndarray] = None  # volume: mask or indices of the mesh's cells
    face: Optional[str] = None          # boundary: "x-", "x+", ... of a grid
    q: Optional[np.ndarray] = None      # density: (G, cells) particles born per group and cell


def point_source(point, spectrum, strength: float = 1.0) -> Source:
    """An isotropic point source (SDEF POS=...)."""
    return Source("point", np.asarray(spectrum, float), strength, point=tuple(point))


def volume_source(cells, spectrum, strength: float = 1.0) -> Source:
    """An isotropic source uniform over a set of cells (SDEF CEL=... or X/Y/Z ranges)."""
    return Source("volume", np.asarray(spectrum, float), strength, cells=np.asarray(cells))


def density_source(q, strength: float = 1.0) -> Source:
    """An isotropic source given cell by cell and group by group: ``q`` (G, cells) is how
    many particles are born in each (any scale: divided by its sum, times ``strength``) —
    e.g. a sampled source binned on the mesh."""
    q = np.asarray(q, float)
    if q.ndim != 2 or (q < 0).any() or not q.sum() > 0:
        raise ValueError("a density source: (groups, cells), ≥ 0, not all 0")
    return Source("density", q.sum(1) / q.sum(), strength, q=q)


def boundary_source(face: str, spectrum, strength: float = 1.0) -> Source:
    """An isotropic angular flux entering through a whole face of a grid: a cosine-law
    surface source, as SDEF SUR=... gives by default."""
    if face not in FACES:
        raise ValueError(f"face: one of {FACES}")
    return Source("boundary", np.asarray(spectrum, float), strength, face=face)


def box(mesh, lo, hi) -> np.ndarray:
    """Mask of the cells whose centres lie in the box lo .. hi."""
    c = mesh.centers
    return ((c >= np.asarray(lo, float)) & (c <= np.asarray(hi, float))).all(1)


# ============================================================================ tallies
@dataclass
class Tally:
    """What to tally: cell, mesh, surface current, surface flux or point flux, with its
    response."""
    name: str
    kind: str                               # "cell" / "mesh" / "current" / "surface" / "point"
    cells: Optional[np.ndarray] = None      # cell: mask or indices
    grid: Optional[object] = None           # mesh: another Grid to report on (None: the mesh)
    axis: int = 0                           # current / surface: the plane's normal, 0 1 2
    at: float = 0.0                         # ... and its coordinate (cm)
    window: Optional[Sequence] = None       # ... ((lo, hi), (lo, hi)) along the other two axes
    point: Optional[Sequence[float]] = None
    response: object = None                 # None, a name, (G,) or (materials, G)
    ebins: Optional[Sequence[float]] = None
    particle: Optional[str] = None

    @property
    def mcnp(self) -> str:
        return MCNP[self.kind]


def cell_flux(name, cells, **kw) -> Tally:
    """A cell-flux tally over ``cells``."""
    return Tally(name, "cell", cells=np.asarray(cells), **kw)


def mesh_flux(name, grid=None, cells=None, **kw) -> Tally:
    """A mesh tally (on ``grid``, or the solve's own). ``cells``: a mask (or indices) of
    the solve's own cells to keep (the rest of the field is 0; FW-CADIS makes each of them
    its own tally, ``phantom.region_tally``)."""
    if cells is not None and grid is not None:
        raise ValueError("cells= picks the solve's own cells: not with another grid")
    return Tally(name, "mesh", grid=grid, cells=cells, **kw)


def surface_current(name, axis, at, window=None, **kw) -> Tally:
    """The net current through the plane ``axis = at`` (in ``window``)."""
    return Tally(name, "current", axis="xyz".index(axis) if isinstance(axis, str) else axis,
                 at=float(at), window=window, **kw)


def surface_flux(name, axis, at, window=None, **kw) -> Tally:
    """The flux on the plane ``axis = at`` (in ``window``)."""
    return Tally(name, "surface", axis="xyz".index(axis) if isinstance(axis, str) else axis,
                 at=float(at), window=window, **kw)


def point_flux(name, point, **kw) -> Tally:
    """The flux at a point."""
    return Tally(name, "point", point=tuple(point), **kw)


RESPONSES = {
    "total": "collisions per cm^3 (flux x total cross section of the cell's material)",
    "absorption": "absorptions per cm^3",
    "nu-fission": "fission neutrons made per cm^3",
    "heating": "energy deposited, MeV/g (F6); needs cross sections built by the Library",
    "energy": "energy deposited, MeV/cm^3",
}


def response_array(t: Tally, xs) -> np.ndarray:
    """The tally's multiplier as (materials, G), zero outside its particle's groups."""
    idx, _ = xs.groups_of(t.particle)
    r = t.response
    if r is None:
        full = np.ones((xs.M, xs.G))
    elif isinstance(r, str):
        if r not in RESPONSES:
            raise ValueError(f"response: one of {sorted(RESPONSES)}, or an array")
        if r in ("heating", "energy"):
            if xs.heating is None:
                raise ValueError("these cross sections carry no heating numbers")
            full = xs.heating.copy()
            if r == "heating":
                rho = np.where(xs.density > 0, xs.density, np.inf)
                full = full / rho[:, None]
        elif r == "nu-fission":
            full = np.zeros((xs.M, xs.G)) if xs.nu_sigma_f is None else xs.nu_sigma_f.copy()
        else:
            full = xs.sigma_t.copy() if r == "total" else xs.sigma_a.copy()
    else:
        r = np.asarray(r, float)
        if r.shape == (xs.G,):
            full = np.broadcast_to(r, (xs.M, xs.G)).copy()
        elif r.shape == (idx.size,):
            full = np.zeros((xs.M, xs.G))
            full[:, idx] = r
        elif r.shape == (xs.M, xs.G):
            full = r.copy()
        else:
            raise ValueError(f"tally {t.name}: response of shape {r.shape} fits neither "
                             f"(G,) = ({xs.G},) nor (materials, G)")
    keep = np.zeros(xs.G, bool)
    keep[idx] = True
    full[:, ~keep] = 0.0
    return full


def rebin(values, bounds, ebins):
    """Group values (..., G) with bounds (G + 1, descending, MeV) onto MCNP energy bins
    (ascending upper bounds): each group is spread over the bins it overlaps in
    proportion to lethargy. The first bin starts at the bottom of the groups; what lies
    above the last bound is not tallied (as in MCNP). Returns (bins (..., nb), edges)."""
    values = np.asarray(values, float)
    b = np.asarray(bounds, float)
    up = np.asarray(ebins, float)
    edges = np.concatenate([[min(b[-1], up[0])], up])
    lo, hi = np.log(b[1:]), np.log(b[:-1])
    a, c = np.log(np.maximum(edges[:-1], 1e-300)), np.log(edges[1:])
    over = np.clip(np.minimum(c[:, None], hi[None, :]) - np.maximum(a[:, None], lo[None, :]),
                   0.0, None) / (hi - lo)[None, :]                # (nb, G)
    return values @ over.T, edges


def energy_weight(t: Tally, xs) -> np.ndarray:
    """(G,) the share of each group the tally's energy bins cover (1 without bins)."""
    idx, b = xs.groups_of(t.particle)
    w = np.zeros(xs.G)
    if t.ebins is None or b is None:
        w[idx] = 1.0
    else:
        w[idx] = rebin(np.eye(idx.size), b, t.ebins)[0].sum(1)
    return w


@dataclass
class TallyResult:
    """A tally's value: total, per energy bin, and on a mesh."""
    tally: Tally
    value: float                            # summed over energy
    bins: np.ndarray                        # per energy bin, or per group without ebins
    edges: Optional[np.ndarray]             # ascending bin edges (MeV), None if unknown
    parts: dict = field(default_factory=dict)
    field_total: Optional[np.ndarray] = None    # mesh tallies: (cells,)
    field_bins: Optional[np.ndarray] = None     # mesh tallies: (bins, cells)
    notes: List[str] = field(default_factory=list)


def _finish(t, xs, per_group, notes, parts=None, scale=1.0):
    """per_group: (G,) values over all groups of the set -> a TallyResult."""
    idx, b = xs.groups_of(t.particle)
    v = np.asarray(per_group, float)[idx] * scale
    if t.ebins is not None and b is not None:
        bins, edges = rebin(v, b, t.ebins)
    else:
        if t.ebins is not None:
            notes.append("no group bounds: energy bins ignored, values are per group")
        bins, edges = v[::-1], (None if b is None else b[::-1])   # ascending energy
    parts = {k: float(np.asarray(p)[idx].sum() * scale) if np.ndim(p) else float(p) * scale
             for k, p in (parts or {}).items()}
    return TallyResult(t, float(bins.sum()), bins, edges, parts, notes=notes)


def plane_index(grid, axis, at, notes=None) -> int:
    """The grid plane nearest to ``at`` on ``axis`` (a note when it isn't on one)."""
    e = (grid.x, grid.y, grid.z)[axis]
    i = int(np.argmin(np.abs(e - at)))
    if abs(e[i] - at) > 1e-6 * max(1.0, np.ptp(e)) and notes is not None:
        notes.append(f"no grid plane at {'xyz'[axis]} = {at:g}: the nearest, {e[i]:g}, is used")
    return i


def plane_mask(grid, axis, window):
    """(mask over the plane's face cells, their areas); faces are ordered like the sweep
    has them (the lower of the two other axes fastest)."""
    E = (grid.x, grid.y, grid.z)
    a, b = [d for d in range(3) if d != axis]
    ca, cb = 0.5 * (E[a][1:] + E[a][:-1]), 0.5 * (E[b][1:] + E[b][:-1])
    B, A = np.meshgrid(np.arange(cb.size), np.arange(ca.size), indexing="ij")
    area = (np.diff(E[b])[:, None] * np.diff(E[a])[None, :]).ravel()
    m = np.ones(area.size, bool)
    if window is not None:
        (la, ha), (lb, hb) = window
        m = ((ca[A] >= la) & (ca[A] <= ha) & (cb[B] >= lb) & (cb[B] <= hb)).ravel()
    return m, area


def emission_towards(solution, point, fission: bool = True) -> np.ndarray:
    """(G, cells) 4 pi x what each cell emits per cm^3 per steradian towards ``point``:
    the scattering (and fission) source of the collided flux, the first-collision source
    and the volume source, with their angular dependence."""
    p = solution.problem
    mesh, xs = p.mesh, p.xs
    ls = solution.ls
    L = int(ls.max())
    v = np.asarray(point, float) - mesh.centers
    n = np.linalg.norm(v, axis=1)
    u = np.where(n[:, None] > 0, v / np.maximum(n, 1e-300)[:, None], [0, 0, 1.0])
    Y, _ = harmonics(L, u)                                        # (cells, nm)
    home = mesh.cell_index(point) if mesh.kind == "grid" else \
        int(mesh.locate(np.asarray(point, float)[None])[0])
    if home >= 0:
        Y[home, 1:] = 0.0
    G = xs.G
    phi = solution.phi if mesh.nodes == 1 else np.stack(
        [[mesh.cell_average(solution.phi[g, k]) for k in range(len(ls))] for g in range(G)])
    # a[l, g', cell] = sum_m Y_lm phi_lm,g' : the l-th Legendre projection along the line
    a = np.stack([(phi[:, ls == l, :] * Y[None, :, ls == l].transpose(0, 2, 1)).sum(1)
                  for l in range(L + 1)])
    T = xs.transfer(fission)[:, :L + 1] * (2 * np.arange(L + 1) + 1)[None, :, None, None]
    out = np.zeros((G, mesh.ncell))
    for m in range(xs.M):
        c = np.flatnonzero(mesh.mat == m)
        if c.size:
            out[:, c] = np.tensordot(T[m], a[:, :, c], axes=([0, 1], [0, 1]))
    if p.moments is not None:
        mom = np.asarray(p.moments, float).reshape(G, len(ls), -1)
        if mesh.nodes > 1:
            mom = mom.reshape(G, len(ls), mesh.ncell, mesh.nodes).mean(3)
        out += np.einsum("gkc,ck,k->gc", mom, Y, 2.0 * ls + 1)
    if p.source is not None:
        out += np.asarray(p.source, float).reshape(G, mesh.ncell)
    return out


def evaluate(t: Tally, solution, points=None, strengths=None, fission: bool = True,
             scale: float = 1.0) -> TallyResult:
    """One tally from a forward solution. ``points`` / ``strengths``: the point sources
    whose uncollided flux was left out of the solve (a first-collision source);
    ``scale``: 1 / source rate."""
    from . import fcs
    from .cadis import on_grid
    p = solution.problem
    mesh, xs = p.mesh, p.xs
    R = response_array(t, xs)
    notes: List[str] = []
    fc = points is not None and len(points) > 0

    if t.kind == "cell":
        mask = np.zeros(mesh.ncell, bool)
        mask[np.flatnonzero(t.cells) if t.cells.dtype == bool else t.cells] = True
        V = mesh.volume[mask]
        if V.size == 0:
            raise ValueError(f"tally {t.name}: no cells")
        phi = solution.scalar()[:, mask]
        return _finish(t, xs, (R[mesh.mat[mask]].T * phi * V).sum(1) / V.sum(), notes,
                       scale=scale)

    if t.kind == "mesh":
        grid = t.grid or mesh
        if grid.kind != "grid":
            raise ValueError(f"tally {t.name}: give the Grid to report a tet solution on")
        phi = on_grid(solution, grid)
        if grid is mesh:
            val = R[mesh.mat].T * phi
        else:                                   # another mesh: no material there
            if np.ptp(R, axis=0).max() > 0:
                notes.append("material responses on a separate mesh use material 0")
            val = R[0][:, None] * phi
        keep = np.ones(grid.ncell, bool)
        if t.cells is not None:                 # a region of the solve's own cells
            keep = np.zeros(grid.ncell, bool)
            c = np.asarray(t.cells)
            keep[np.flatnonzero(c.reshape(-1)) if c.dtype == bool else c] = True
            if not keep.any():
                raise ValueError(f"tally {t.name}: no cells")
            val = np.where(keep[None, :], val, 0.0)
        idx, b = xs.groups_of(t.particle)
        val = val[idx] * scale
        if t.ebins is not None and b is not None:
            fb, edges = rebin(val.T, b, t.ebins)
            fb = fb.T
        else:
            fb, edges = val[::-1], (None if b is None else b[::-1])
        tot = fb.sum(0)
        V = np.where(keep, grid.volume, 0.0)
        return TallyResult(t, float((tot * V).sum() / V.sum()), (fb * V).sum(1) / V.sum(),
                           edges, field_total=tot, field_bins=fb, notes=notes)

    if t.kind in ("current", "surface"):
        if mesh.kind != "grid":
            raise ValueError(f"tally {t.name}: surface tallies need a grid")
        i = plane_index(mesh, t.axis, t.at, notes)
        try:
            k = [tuple(q) for q in p.planes].index((t.axis, i))
        except (ValueError, TypeError):
            raise ValueError(f"tally {t.name}: its plane was not tallied in the solve "
                             "(list it in Problem.planes)")
        data = solution.planes[k].copy()                          # (G, 2, 2, faces)
        if fc:
            for r0, S in zip(points, strengths):
                data += fcs.plane_uncollided(mesh, xs, r0, S, t.axis, i)
        mask, area = plane_mask(mesh, t.axis, t.window)
        if not mask.any():
            raise ValueError(f"tally {t.name}: the window holds no face of the grid")
        r = R[0]
        if np.ptp(R, axis=0).max() > 0:
            notes.append("a surface has no material: the response of material 0 is used")
        d = data[..., mask].sum(-1)                               # (G, 2, 2)
        if t.kind == "current":
            return _finish(t, xs, r * (d[:, 0, 0] + d[:, 1, 0]), notes,
                           {"plus": r * d[:, 0, 0], "minus": r * d[:, 1, 0],
                            "net": r * (d[:, 0, 0] - d[:, 1, 0])}, scale)
        A = area[mask].sum()
        return _finish(t, xs, r * (d[:, 0, 1] + d[:, 1, 1]) / A, notes, {"area": A / scale},
                       scale)

    if t.kind == "point":
        c = mesh.cell_index(t.point) if mesh.kind == "grid" else \
            int(mesh.locate(np.asarray(t.point, float)[None])[0])
        if c < 0 and mesh.kind != "grid":
            raise ValueError(f"tally {t.name}: the point is outside the mesh")
        K = fcs.uncollided(mesh, xs, t.point, np.ones(xs.G))      # (G, cells)
        emit = emission_towards(solution, t.point, fission)
        coll = (K * emit * mesh.volume[None, :]).sum(1)
        unc = np.zeros(xs.G)
        if fc:
            for r0, S in zip(points, strengths):
                unc += fcs.direct(mesh, xs, r0, S, t.point)
        r = R[mesh.mat[c]] if c >= 0 else R[0]
        return _finish(t, xs, r * (coll + unc), notes,
                       {"uncollided": r * unc, "collided": r * coll}, scale)
    raise ValueError(f"unknown tally kind {t.kind}")
