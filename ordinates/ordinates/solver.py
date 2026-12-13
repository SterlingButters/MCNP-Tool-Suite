"""The multigroup S_N solve, forward or adjoint, on any mesh that can sweep.

    Problem(mesh, xs, quad, source=..., boundary=..., scheme=..., pn=...)
    solve(problem, adjoint=False, solver="gmres", tol=1e-5, ...)  ->  Solution

Each group's equation is written for the flux moments, (I - D L^-1 M S_gg) phi = D L^-1 q,
where L^-1 is one transport sweep, M and D go between moments and directions and S_gg is
the within-group scattering. Source iteration is Richardson's method on it; GMRES and the
other Krylov solvers (scipy's, matrix free) converge in far fewer sweeps when scattering
dominates (Warsa, Wareing & Morel 2004). Groups are coupled by Gauss-Seidel, top down; the
groups that receive upscatter or fission neutrons from below are either iterated the same
way or solved together by one Krylov iteration over all of them (Evans et al. 2010).

The adjoint is solved by the same machinery: psi+(Omega) at -Omega obeys the forward
equation with the transfer matrix transposed, so the groups are run bottom up and the
odd flux moments change sign at the end.

Balance is reported for every solve: per group, source + in-scatter = removal + leakage;
overall, source + fission production = absorption + leakage. The cell schemes conserve
particles exactly, so the residuals measure the iteration error only.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np
from scipy.sparse.linalg import LinearOperator
import scipy.sparse.linalg as spla

from .xs import MGXS
from . import accel as _accel

KRYLOV = ("gmres", "bicgstab", "lgmres", "gcrotmk", "tfqmr")
ACCEL = (None, "dsa", "tsa")


@dataclass
class Problem:
    """mesh: Grid or TetMesh.  source: (G, cells) isotropic volume source, particles per
    cm^3 per second (for an adjoint solve: the adjoint source, i.e. the detector response).
    boundary: (G, faces) isotropic incoming angular flux per steradian on the mesh's
    boundary faces.  moments: (G, nm, unknowns) extra source moments (first-collision
    sources).  pn: scattering order used (default: all the set has).  scheme: the mesh's
    cell scheme (grid: "sc" / "dd" / "step"; tets: "ld" / "lumped" / "step")."""
    mesh: object
    xs: MGXS
    quad: object
    source: Optional[np.ndarray] = None
    boundary: Optional[np.ndarray] = None
    moments: Optional[np.ndarray] = None
    scheme: Optional[str] = None
    pn: Optional[int] = None
    fixup: bool = False
    uncollided: Optional[np.ndarray] = None      # (G, cells) flux already accounted for
    planes: Optional[list] = None                # grids: [(axis, node index)] to tally on
    directions: bool = False                     # grids: keep each direction's leakage


@dataclass
class Solution:
    """A solve's flux moments, its problem, and how it converged."""
    phi: np.ndarray                 # (G, nm, unknowns) flux moments (collided part)
    problem: Problem
    adjoint: bool
    balance: dict
    sweeps: int
    seconds: float
    converged: bool
    ls: np.ndarray
    notes: List[str] = field(default_factory=list)
    iterations: dict = field(default_factory=dict)
    planes: Optional[list] = None   # per tallied plane: (G, 2, 2, faces), see Grid.plane_setup
    # Problem(directions=True) on a grid: (G, directions, 12) each direction's flows through
    # the six faces in the final sweep, outflow then inflow, each the integral of
    # |Omega.n| psi dA (not weighted by the direction's weight). For an adjoint solve the
    # directions are those of the direction-reversed flux the solver works with
    # (phantom.leakage_by_direction turns that into importance by direction)
    directional: Optional[np.ndarray] = None

    def scalar(self, collided_only: bool = False) -> np.ndarray:
        """(G, cells) cell-average scalar flux (with the uncollided flux of a
        first-collision source added back unless ``collided_only``)."""
        m = self.problem.mesh
        out = np.stack([m.cell_average(self.phi[g, 0]) for g in range(self.phi.shape[0])])
        if self.problem.uncollided is not None and not collided_only:
            out = out + self.problem.uncollided
        return out

    def integral(self, weight: np.ndarray) -> float:
        """sum over groups and cells of weight[g, cell] * scalar flux * volume: a response
        (forward flux x detector response, or adjoint flux x source)."""
        return float((np.asarray(weight) * self.scalar() * self.problem.mesh.volume[None, :]).sum())

    def summary(self) -> str:
        b = self.balance
        return (f"{'adjoint' if self.adjoint else 'forward'}: {self.sweeps} sweeps, "
                f"{self.seconds:.2f} s, converged={self.converged}; source {b['source']:.6g}"
                f" + fission {b['production']:.6g} = absorption {b['absorption']:.6g} + "
                f"leakage {b['leakage']:.6g}  (residual {b['residual']:+.2e}, "
                f"{b['relative']:.1e} of the source)")


def _krylov(name, A, b, x0, tol, restart, maxiter, M=None):
    f = getattr(spla, name)
    kw = dict(x0=x0, maxiter=maxiter, atol=0.0)
    if M is not None:
        kw["M"] = M
    if name == "gmres":
        kw["restart"] = restart
    elif name == "lgmres":
        kw["inner_m"] = restart
    elif name == "gcrotmk":
        kw["m"] = restart
    try:
        x, info = f(A, b, rtol=tol, **kw)
    except TypeError:                               # older scipy
        x, info = f(A, b, tol=tol, **kw)
    return x, info


def solve(problem: Problem, adjoint: bool = False, solver: str = "gmres", tol: float = 1e-5,
          max_iter: int = 500, restart: int = 20, groups: str = "gs",
          upscatter_tol: Optional[float] = None, max_outer: int = 100,
          fission: bool = True, verbose: bool = False, accel: Optional[str] = None,
          two_grid: bool = False, tsa_beta: float = 0.0, tsa_sweeps: int = 2) -> Solution:
    """Solve the fixed-source problem.

    solver: "si" (source iteration) or a Krylov method: "gmres", "bicgstab", "lgmres",
            "gcrotmk", "tfqmr".
    accel:  None, "dsa" (diffusion synthetic) or "tsa" (transport synthetic, S2): the
            preconditioner of the Krylov solver, or the correction after each sweep of
            source iteration. See ``ordinates.options`` for when each one helps.
    groups: how groups coupled from below (upscatter, fission) are converged: "gs"
            (Gauss-Seidel sweeps over them) or "krylov" (one Krylov solve over all of them).
    two_grid: with groups="gs", add Adams & Morel's two-grid correction after each pass
            over the coupled groups.
    tol:    relative residual (Krylov) or relative flux change (source iteration).
    """
    t0 = time.time()
    p, mesh, xs, quad = problem, problem.mesh, problem.xs, problem.quad
    if solver != "si" and solver not in KRYLOV:
        raise ValueError(f"solver: 'si' or one of {KRYLOV}")
    if accel not in ACCEL:
        raise ValueError(f"accel: one of {ACCEL}")
    L = xs.L if p.pn is None else min(p.pn, xs.L)
    setup = mesh.prepare(quad, L, p.scheme or mesh.default_scheme, p.fixup)
    ls, nm = setup["ls"], setup["nm"]
    G, nu, nodes = xs.G, mesh.ncell * mesh.nodes, mesh.nodes
    notes: List[str] = []
    if quad.orthogonality(L) > 1e-3 and L > 0:
        notes.append(f"{quad.name} does not integrate P{L} x P{L} accurately "
                     f"(error {quad.orthogonality(L):.1e}): use a larger set or a lower pn")
    if solver != "si" and (not setup["linear"] or getattr(mesh, "lagged", False)):
        notes.append("lagged boundary/cycle fluxes or a flux fixup make the sweep depend on "
                     "its history: source iteration used instead of " + solver)
        solver = "si"

    # --- data in solver order (adjoint: transposed, groups bottom up)
    Ts = xs.sigma_s[:, :L + 1]
    Tf = np.zeros_like(Ts[:, :1])
    if fission and xs.fissile:
        Tf = (xs.nu_sigma_f[:, :, None] * xs.chi[:, None, :])[:, None]
    sig_t = xs.sigma_t
    ext = np.zeros((G, nm, nu))
    if p.source is not None:
        s = np.asarray(p.source, float).reshape(G, mesh.ncell)
        ext[:, 0, :] = np.repeat(s, nodes, axis=1)
    if p.moments is not None:
        ext += np.asarray(p.moments, float).reshape(G, nm, nu)
    bnd = None if p.boundary is None else np.asarray(p.boundary, float).reshape(G, -1)
    if adjoint:
        Ts = np.ascontiguousarray(Ts.transpose(0, 1, 3, 2)[:, :, ::-1, ::-1])
        Tf = np.ascontiguousarray(Tf.transpose(0, 1, 3, 2)[:, :, ::-1, ::-1])
        sig_t = sig_t[:, ::-1]
        ext = ext[::-1]
        bnd = None if bnd is None else bnd[::-1]
    T = Ts.copy()
    T[:, :1] += Tf
    mat_u = np.repeat(mesh.mat, nodes)
    wts = np.broadcast_to(mesh.weights(), (nu,)) if np.ndim(mesh.weights()) else mesh.weights()
    count = {"sweeps": 0}
    iters: dict = {}

    dflows = None
    if p.directions:
        if mesh.kind == "grid":
            dflows = np.zeros((G, quad.n, 12))
        else:
            notes.append("flows by direction need a grid: not kept")
    ptally = None
    if p.planes and mesh.kind == "grid" and not adjoint:
        ptally = mesh.plane_setup(p.planes)
        pdata = [np.zeros((G, 2, 2, ptally["faces"][a])) for a, _ in p.planes]

    def sweep(g, Q, with_boundary, final=False):
        """One sweep of group g; ``final``: the sweep with the converged source, whose
        surface tallies (and, if asked, flows by direction) are kept."""
        count["sweeps"] += 1
        b = bnd[g] if (with_boundary and bnd is not None) else None
        kw = {}
        if final and ptally is not None:
            kw["planes"] = ptally
        if final and dflows is not None:
            kw["directions"] = True
        if not kw:
            return mesh.sweep(setup, sig_t[mesh.mat, g], Q, b)
        out = mesh.sweep(setup, sig_t[mesh.mat, g], Q, b, **kw)
        if "planes" in kw:
            for k, d in enumerate(ptally["data"]):
                pdata[k][g] = d
        if "directions" in kw:
            dflows[g] = out[3]
            out = out[:3]
        return out

    def scatter(gf, gt, phi_gf, out):
        t = T[:, :, gf, gt]
        if t.any():
            out += t[:, ls].T[:, mat_u] * phi_gf
        return out

    precs: dict = {}
    scheme_name = p.scheme or mesh.default_scheme
    l1 = np.flatnonzero(ls == 1)[:1]                     # is there a P1 moment?

    def prec(g):
        """The accelerator of group g (built once), or None."""
        if accel is None or not T[:, 0, g, g].any():
            return None
        if g not in precs:
            st = np.ascontiguousarray(sig_t[mesh.mat, g])
            s0 = np.ascontiguousarray(T[mesh.mat, 0, g, g])
            if accel == "dsa":
                s1 = T[mesh.mat, 1, g, g] if l1.size else np.zeros_like(s0)
                precs[g] = _accel.DSA(mesh, st, s0, s1, scheme_name)
            else:
                from .quadrature import level_symmetric
                low = getattr(mesh, "_tsa_quad", None) or level_symmetric(2)
                mesh._tsa_quad = low
                precs[g] = _accel.TSA(mesh, low, scheme_name, st, s0, tsa_beta, tsa_sweeps)
        return precs[g]

    phi = np.zeros((G, nm, nu))
    outflow = np.zeros((G, len(mesh.boundary_faces())))
    inflow = np.zeros_like(outflow)
    converged = True

    def within(g, Qf, x0, tol_g):
        """Solve group g for the fixed source moments Qf; returns (phi, ok)."""
        self_scatter = bool(T[:, :, g, g].any())
        if not self_scatter:
            ph, o, i = sweep(g, Qf, True, True)
            outflow[g], inflow[g] = o, i
            return ph, True
        ok = True
        P = prec(g)
        if solver == "si":
            x = x0
            ok = False
            last, grew = np.inf, 0
            for it in range(max_iter):
                new, o, i = sweep(g, scatter(g, g, x, Qf.copy()), True)
                if P is not None:                     # add the low-order error estimate
                    new[0] += P.correction(new[0] - x[0])
                d = np.linalg.norm(new[0] - x[0])
                x = new
                if d <= tol_g * max(np.linalg.norm(new[0]), 1e-300):
                    ok = True
                    break
                grew = grew + 1 if d > last else 0
                last = d
                if P is not None and grew >= 4:       # the correction is making it worse
                    notes.append(f"group {g}: {accel.upper()} with source iteration was "
                                 "diverging and was switched off (use it with a Krylov "
                                 "solver)")
                    P, grew = None, 0
            iters[g] = iters.get(g, 0) + it + 1
            x, o, i = sweep(g, scatter(g, g, x, Qf.copy()), True, True)
            outflow[g], inflow[g] = o, i
            return x, ok
        b, _, _ = sweep(g, Qf, True, True)      # (the answer itself if nothing scatters)
        if not b.any():
            outflow[g] = inflow[g] = 0.0
            return b, True
        n0 = count["sweeps"]

        def mv(v):
            v = v.reshape(nm, nu)
            return (v - sweep(g, scatter(g, g, v, np.zeros((nm, nu))), False)[0]).ravel()

        A = LinearOperator((nm * nu, nm * nu), matvec=mv, dtype=float)
        Mop = None if P is None else LinearOperator(
            A.shape, matvec=lambda v: P.apply(v.reshape(nm, nu)).ravel(), dtype=float)
        x, info = _krylov(solver, A, b.ravel(), x0.ravel() if x0.any() else None, tol_g,
                          restart, max(1, max_iter // max(restart, 1)) if solver == "gmres"
                          else max_iter, Mop)
        ok = info == 0
        iters[g] = iters.get(g, 0) + count["sweeps"] - n0
        x, o, i = sweep(g, scatter(g, g, x.reshape(nm, nu), Qf.copy()), True, True)
        outflow[g], inflow[g] = o, i
        return x, ok

    # groups that receive from groups below them (upscatter, fission; in the adjoint:
    # everything, mirrored) form a block that has to be iterated
    below = [bool(T[:, :, g + 1:, g].any()) for g in range(G)]
    g0 = below.index(True) if any(below) else G

    def fixed(g, lo_only=False, skip=()):
        Q = ext[g].copy()
        for gf in range(G):
            if gf == g or gf in skip or (lo_only and gf >= g0):
                continue
            scatter(gf, g, phi[gf], Q)
        return Q

    for g in range(g0):                               # one pass: nothing comes from below
        phi[g], ok = within(g, fixed(g), phi[g], tol)
        converged &= ok
        if verbose:
            print(f"  group {g}: {count['sweeps']} sweeps so far")
    if g0 < G:
        blk = list(range(g0, G))
        utol = tol if upscatter_tol is None else upscatter_tol
        if groups == "krylov" and solver != "si":
            nb = len(blk)
            b = np.stack([sweep(g, fixed(g, lo_only=True), True)[0] for g in blk])

            # each group is scaled by the size of its own right-hand side, so that the
            # one residual the Krylov method watches resolves the weak groups (thermal
            # neutrons behind a shield) as well as the strong ones
            sc = np.array([np.linalg.norm(b[a]) for a in range(nb)])
            sc = np.where(sc > 0, sc, sc.max() if sc.max() > 0 else 1.0)[:, None, None]

            def mv(v):
                v = v.reshape(nb, nm, nu) * sc
                out = np.empty_like(v)
                for a, g in enumerate(blk):
                    Q = np.zeros((nm, nu))
                    for c, gf in enumerate(blk):
                        scatter(gf, g, v[c], Q)
                    out[a] = v[a] - sweep(g, Q, False)[0]
                return (out / sc).ravel()

            A = LinearOperator((b.size, b.size), matvec=mv, dtype=float)
            n0 = count["sweeps"]
            Mop = None
            if accel is not None:                     # each group's own accelerator

                def pc(v):
                    v = v.reshape(nb, nm, nu).copy()
                    for a, g in enumerate(blk):
                        if prec(g) is not None:
                            v[a] = prec(g).apply(v[a])
                    return v.ravel()
                Mop = LinearOperator(A.shape, matvec=pc, dtype=float)
            # every scaled group has |b_g| = 1, so a residual of utol / sqrt(groups) on
            # the whole vector bounds each group's own relative residual by utol
            x, info = _krylov(solver, A, (b / sc).ravel(), None, utol / np.sqrt(nb), restart,
                              max(1, max_iter // max(restart, 1)) if solver == "gmres"
                              else max_iter, Mop)
            converged &= info == 0
            iters["block"] = count["sweeps"] - n0
            phi[g0:] = x.reshape(nb, nm, nu) * sc
            new = np.empty_like(phi[g0:])
            for a, g in enumerate(blk):                # one last sweep: tallies, polish
                Q = fixed(g)
                new[a], outflow[g], inflow[g] = sweep(g, scatter(g, g, phi[g], Q), True, True)
            phi[g0:] = new
        else:
            ok = False
            tg = _accel.TwoGrid(mesh, sig_t, T, blk, scheme_name) if two_grid else None
            last, grew = np.inf, 0
            for outer in range(max_outer):
                change = 0.0
                old = phi[g0:, 0].copy()
                for g in blk:
                    phi[g], okg = within(g, fixed(g), phi[g], min(tol, utol))
                if tg is not None:
                    tg.correct(phi, old)
                for a, g in enumerate(blk):
                    den = np.linalg.norm(phi[g, 0])
                    if den > 0:
                        change = max(change, np.linalg.norm(phi[g, 0] - old[a]) / den)
                grew = grew + 1 if change > last else 0
                last = change
                if tg is not None and grew >= 4:
                    notes.append("the two-grid correction was diverging and was switched "
                                 "off (cells too thick for it: use groups='krylov')")
                    tg, grew = None, 0
                if verbose:
                    print(f"  upscatter/fission pass {outer + 1}: change {change:.2e}")
                if change <= utol:
                    ok = True
                    break
            iters["outer"] = outer + 1
            converged &= ok

    # --- balance (solver order), then back to physical order
    vol = wts
    Tall0, Ts0, Tf0 = T[:, 0], Ts[:, 0], Tf[:, 0]
    flux = (phi[:, 0, :] * vol[None, :])                      # (G, nu) integrals
    per_mat = np.stack([np.bincount(mat_u, weights=flux[g], minlength=xs.M) for g in range(G)])
    src = (ext[:, 0, :] * vol[None, :]).sum(1) + inflow.sum(1)
    gain = np.einsum("mfg,fm->g", Tall0, per_mat) - np.einsum("mgg,gm->g", Tall0, per_mat)
    removal = np.einsum("mg,gm->g", sig_t, per_mat) - np.einsum("mgg,gm->g", Tall0, per_mat)
    leak = outflow.sum(1)
    res_g = src + gain - removal - leak
    absorption = float(np.einsum("mg,gm->", sig_t - Ts0.sum(2), per_mat))
    production = float(np.einsum("mg,gm->", Tf0.sum(2), per_mat))
    total_src = float(src.sum())
    residual = total_src + production - absorption - float(leak.sum())
    order = slice(None, None, -1) if adjoint else slice(None)
    balance = dict(source=total_src, production=production, absorption=absorption,
                   leakage=float(leak.sum()), residual=residual,
                   relative=abs(residual) / max(abs(total_src), 1e-300),
                   group=dict(source=src[order], gain=gain[order], removal=removal[order],
                              leakage=leak[order], residual=res_g[order]),
                   outflow=outflow[order], inflow=inflow[order], faces=mesh.boundary_faces())
    if adjoint:
        phi = phi[::-1] * np.where(ls % 2 == 1, -1.0, 1.0)[None, :, None]
    phi = np.ascontiguousarray(phi)
    neg = int((phi[:, 0] < 0).sum())
    if neg:
        notes.append(f"{neg} of {phi[:, 0].size} scalar fluxes are negative "
                     f"(most negative {phi[:, 0].min():.2e})")
    if not converged:
        notes.append("not converged within the iteration limits")
    low = sum(getattr(P, "count", 0) for P in precs.values())
    if low:
        iters["low_order_sweeps"] = low
    return Solution(phi, problem, adjoint, balance, count["sweeps"], time.time() - t0,
                    bool(converged), ls, notes, iters, pdata if ptally is not None else None,
                    None if dflows is None else np.ascontiguousarray(dflows[order]))
