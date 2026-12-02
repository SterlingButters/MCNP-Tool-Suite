"""Acceleration of the scattering iterations.

Source iteration removes the error modes that leak or get absorbed quickly and leaves the
flat, diffusive ones, which decay by the scattering ratio c per sweep. Each accelerator
here estimates that slowly decaying error with a cheap low-order problem and adds it
back. All of them can be used two ways: after every sweep of source iteration, or as the
preconditioner of a Krylov solver (the robust way: Warsa, Wareing & Morel 2004).

    DSA   diffusion synthetic acceleration: the error obeys a diffusion equation
          -div D grad f + sigma_r f = sigma_s (phi_new - phi_old)
    TSA   transport synthetic acceleration (Ramone, Adams & Nowak 1997): the error obeys a
          transport equation, solved roughly with S2 and a few sweeps
    TG    two-grid (Adams & Morel 1993), for the upscatter iterations: one diffusion solve
          for the amplitude of the slowest energy shape
"""
from __future__ import annotations

from typing import Callable

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

DIRECT_LIMIT = 40000            # cells: below this the diffusion matrix is factorised


class Diffusion:
    """Cell-centred diffusion operator on a mesh: one unknown per cell, two-point fluxes
    across faces, Marshak vacuum boundaries, zero current at mirrors.

    Between cells a and b the conductance is A / (d_a / D_a + d_b / D_b) with d the
    distance from each cell's centre to the face; at a vacuum boundary A / (d / D + 2)
    (the Marshak condition f/2 + D df/dn = 0)."""

    def __init__(self, mesh):
        self.mesh = mesh
        n = mesh.ncell
        if mesh.kind == "grid":
            nx, ny, nz = mesh.nx, mesh.ny, mesh.nz
            idx = np.arange(n).reshape(nz, ny, nx)
            dx = np.broadcast_to(mesh.dx[None, None, :], (nz, ny, nx))
            dy = np.broadcast_to(mesh.dy[None, :, None], (nz, ny, nx))
            dz = np.broadcast_to(mesh.dz[:, None, None], (nz, ny, nx))
            self.pairs, self.bnd = [], []
            for ax, d, area in ((2, dx, dy * dz), (1, dy, dx * dz), (0, dz, dx * dy)):
                if not mesh.active[2 - ax]:
                    continue
                lo = [slice(None)] * 3
                hi = [slice(None)] * 3
                lo[ax], hi[ax] = slice(None, -1), slice(1, None)
                lo, hi = tuple(lo), tuple(hi)
                self.pairs.append((idx[lo].ravel(), idx[hi].ravel(), area[lo].ravel(),
                                   0.5 * d[lo].ravel(), 0.5 * d[hi].ravel()))
                for side, face in ((0, 2 * (2 - ax)), (-1, 2 * (2 - ax) + 1)):
                    if mesh.refl[face]:
                        continue
                    s = [slice(None)] * 3
                    s[ax] = side
                    s = tuple(s)
                    self.bnd.append((idx[s].ravel(), area[s].ravel(), 0.5 * d[s].ravel()))
        else:                                       # tets: centroid to face = height / 4
            t, f = np.nonzero(mesh.nbr >= 0)
            keep = t < mesh.nbr[t, f]
            t, f = t[keep], f[keep]
            nb, fb = mesh.nbr[t, f], mesh.nbf[t, f]
            area = mesh.areaf[t, f]
            self.pairs = [(t, nb, area, 0.75 * mesh.volume[t] / area,
                           0.75 * mesh.volume[nb] / mesh.areaf[nb, fb])]
            t, f = np.nonzero(mesh.nbr < 0)
            area = mesh.areaf[t, f]
            self.bnd = [(t, area, 0.75 * mesh.volume[t] / area)]

    def matrix(self, D, sig_r):
        """Sparse SPD matrix for diffusion coefficient D[cell] and removal sig_r[cell]."""
        n = self.mesh.ncell
        diag = sig_r * self.mesh.volume
        rows, cols, vals = [], [], []
        for a, b, area, da, db in self.pairs:
            tau = area / (da / D[a] + db / D[b])
            rows += [a, b]
            cols += [b, a]
            vals += [-tau, -tau]
            diag = diag + np.bincount(a, weights=tau, minlength=n) \
                + np.bincount(b, weights=tau, minlength=n)
        for c, area, d in self.bnd:
            diag = diag + np.bincount(c, weights=area / (d / D[c] + 2.0), minlength=n)
        rows.append(np.arange(n))
        cols.append(np.arange(n))
        vals.append(diag)
        return sp.csc_matrix((np.concatenate(vals), (np.concatenate(rows),
                                                     np.concatenate(cols))), shape=(n, n))

    def solver(self, D, sig_r, tol: float = 1e-8) -> Callable:
        """f(rhs[cell] per unit volume) -> the diffusion solution per cell."""
        A = self.matrix(D, sig_r)
        V = self.mesh.volume
        if A.shape[0] <= DIRECT_LIMIT:
            lu = spla.splu(A)
            return lambda r: lu.solve(r * V)
        try:
            ilu = spla.spilu(A, drop_tol=1e-4, fill_factor=12)
            M = spla.LinearOperator(A.shape, ilu.solve)
        except RuntimeError:
            M = spla.LinearOperator(A.shape, lambda x: x / A.diagonal())
        A = A.tocsr()

        def run(r):
            x, info = spla.cg(A, r * V, rtol=tol, atol=0.0, M=M, maxiter=2000)
            return x
        return run


def diffusion_coefficient(sig_t, sig_s1, h, scheme: str = ""):
    """D = 1 / (3 sigma_tr) + the scheme's own numerical diffusion.

    sigma_tr = sigma_t - sigma_s1, floored at 0.01 / h so that a void gets a large but
    finite coefficient. An upwind cell scheme spreads the flux as if it had an extra
    diffusion coefficient of about |mu| h / 2, i.e. h / 4 averaged over directions; the
    step characteristic behaves like a weighted diamond scheme with weight
    coth(tau/2) - 2/tau, which goes from 0 in thin cells to that upwind limit in thick
    ones. Leaving this out makes the diffusion estimate of the error too large in cells
    more than a couple of mean free paths thick, and the accelerated iteration diverges."""
    D = 1.0 / (3.0 * np.maximum(sig_t - sig_s1, 0.01 / h))
    if scheme == "step":
        D = D + 0.25 * h
    elif scheme == "sc":
        tau = np.maximum(sig_t * h, 1e-6)
        D = D + 0.25 * h * (1.0 / np.tanh(tau) - 1.0 / tau)
    return D


def cell_size(mesh):
    """A cell's size (cube root of its volume)."""
    return np.cbrt(mesh.volume)


class DSA:
    """v -> v + P D^-1 (sigma_s R v): the diffusion estimate of the error left by a
    sweep, added to the scalar moment. R averages the unknowns of a cell, P gives every
    unknown of the cell the same correction."""

    def __init__(self, mesh, sig_t, sig_s0, sig_s1, scheme: str = ""):
        self.mesh, self.s0 = mesh, sig_s0
        self.diff = getattr(mesh, "_diffusion", None) or Diffusion(mesh)
        mesh._diffusion = self.diff
        D = diffusion_coefficient(sig_t, sig_s1, cell_size(mesh), scheme)
        # tiny removal floor: a pure scatterer between mirrors has no unique correction
        self.solve = self.diff.solver(D, np.maximum(sig_t - sig_s0, 1e-10 * (sig_t.max() or 1.0)))

    def correction(self, dphi0):
        """Correction to the scalar flux unknowns for a change dphi0 (unknowns,)."""
        m = self.mesh
        f = self.solve(self.s0 * m.cell_average(dphi0))
        return np.repeat(f, m.nodes) if m.nodes > 1 else f

    def apply(self, v):
        out = v.copy()
        out[0] += self.correction(v[0])
        return out


class TSA:
    """v -> v + E(sigma_s v): the error estimated by a low-order transport solve, S2 with
    ``sweeps`` source iterations and the scattering reduced by beta
    (sigma_t' = sigma_t - beta sigma_s, sigma_s' = (1 - beta) sigma_s)."""

    def __init__(self, mesh, quad_low, scheme, sig_t, sig_s0, beta=0.0, sweeps=2):
        self.mesh, self.s0, self.beta, self.n = mesh, sig_s0, beta, max(1, int(sweeps))
        self.setup = mesh.prepare(quad_low, 0, scheme, False)
        self.sig = np.ascontiguousarray(sig_t - beta * sig_s0)
        self.count = 0                               # low-order sweeps done

    def correction(self, dphi0):
        m = self.mesh
        s0 = np.repeat(self.s0, m.nodes) if m.nodes > 1 else self.s0
        src = (s0 * dphi0)[None, :]
        eps = np.zeros_like(src)
        for _ in range(self.n):
            eps = m.sweep(self.setup, self.sig, src + (1 - self.beta) * s0 * eps)[0]
            self.count += 1
        return eps[0]

    def apply(self, v):
        out = v.copy()
        out[0] += self.correction(v[0])
        return out


class TwoGrid:
    """Adams & Morel's two-grid correction for Gauss-Seidel over the upscatter groups.

    In an infinite medium the Gauss-Seidel error settles into one energy shape xi, the
    dominant eigenvector of (T - S_down - S_self)^-1 S_up. One diffusion solve with
    cross sections averaged over xi gives its amplitude F everywhere; phi_g += xi_g F."""

    def __init__(self, mesh, sig_t, T, blk, scheme: str = ""):
        """sig_t (M, G); T (M, L+1, G, G) transfer g -> g' in solver order; blk: the
        coupled groups."""
        self.mesh, self.blk = mesh, list(blk)
        M = sig_t.shape[0]
        nb = len(blk)
        b = np.array(blk)
        self.xi = np.zeros((M, nb))
        abar = np.zeros(M)
        Dcell = np.zeros(mesh.ncell)
        h = cell_size(mesh)
        self.up = np.zeros((M, nb, nb))             # [m, to, from] for from below to
        for m in range(M):
            Sm = T[m, 0][np.ix_(b, b)].T            # rows = to, columns = from
            A = np.diag(sig_t[m, b]) - np.tril(Sm)
            U = np.triu(Sm, 1)
            self.up[m] = U
            xi = np.full(nb, 1.0 / nb)
            if U.any() and np.linalg.matrix_rank(A) == nb:
                w, v = np.linalg.eig(np.linalg.solve(A, U))
                k = int(np.argmax(np.abs(w)))
                cand = np.abs(np.real(v[:, k]))
                if cand.sum() > 0:
                    xi = cand / cand.sum()
            self.xi[m] = xi
            s1 = np.einsum("gg->g", T[m, 1][np.ix_(b, b)]) if T.shape[1] > 1 else 0.0
            here = mesh.mat == m
            if here.any():                          # (D depends on the cell size too)
                Dcell[here] = (diffusion_coefficient(
                    sig_t[m, b][None, :], np.asarray(s1) * np.ones(nb)[None, :],
                    h[here][:, None], scheme) * xi[None, :]).sum(1)
            abar[m] = (sig_t[m, b] * xi).sum() - (Sm @ xi).sum()
        self.diff = getattr(mesh, "_diffusion", None) or Diffusion(mesh)
        mesh._diffusion = self.diff
        mat = mesh.mat
        floor = 1e-10 * max(float(sig_t.max()), 1e-30)
        self.solve = self.diff.solver(Dcell, np.maximum(abar[mat], floor))

    def correct(self, phi, old):
        """Add the correction to phi (G, nm, unknowns) in place, given the scalar fluxes
        ``old`` (len(blk), unknowns) from before the Gauss-Seidel pass."""
        m = self.mesh
        mat = m.mat
        R = np.zeros(m.ncell)
        for a, g in enumerate(self.blk):
            for c in range(a + 1, len(self.blk)):
                u = self.up[:, a, c]
                if u.any():
                    R += u[mat] * m.cell_average(phi[self.blk[c], 0] - old[c])
        F = self.solve(R)
        for a, g in enumerate(self.blk):
            f = self.xi[mat, a] * F
            phi[g, 0] += np.repeat(f, m.nodes) if m.nodes > 1 else f
