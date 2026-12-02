"""Matrix-exponential solvers for dN/dt = A N.

CRAM-48 (Chebyshev Rational Approximation, incomplete partial fraction form,
M. Pusa, Nucl. Sci. Eng. 182 (2016) 297) is accurate to ~1e-15 for any
eigenvalues on the negative real axis, so half-lives from picoseconds to
gigayears can share one matrix without any special treatment. Coefficients are
the ones published by Pusa and used by OpenMC (MIT licence).
"""
from __future__ import annotations

import numpy as np
import scipy.linalg as la
import scipy.sparse as sp
import scipy.sparse.linalg as spla

_THETA = np.array([
    -4.465731934165702e+1 + 6.233225190695437e+1j, -5.284616241568964e+0 + 4.057499381311059e+1j,
    -8.867715667624458e+0 + 4.325515754166724e+1j, +3.493013124279215e+0 + 3.281615453173585e+1j,
    +1.564102508858634e+1 + 1.558061616372237e+1j, +1.742097597385893e+1 + 1.076629305714420e+1j,
    -2.834466755180654e+1 + 5.492841024648724e+1j, +1.661569367939544e+1 + 1.316994930024688e+1j,
    +8.011836167974721e+0 + 2.780232111309410e+1j, -2.056267541998229e+0 + 3.794824788914354e+1j,
    +1.449208170441839e+1 + 1.799988210051809e+1j, +1.853807176907916e+1 + 5.974332563100539e+0j,
    +9.932562704505182e+0 + 2.532823409972962e+1j, -2.244223871767187e+1 + 5.179633600312162e+1j,
    +8.590014121680897e-1 + 3.536456194294350e+1j, -1.286192925744479e+1 + 4.600304902833652e+1j,
    +1.164596909542055e+1 + 2.287153304140217e+1j, +1.806076684783089e+1 + 8.368200580099821e+0j,
    +5.870672154659249e+0 + 3.029700159040121e+1j, -3.542938819659747e+1 + 5.834381701800013e+1j,
    +1.901323489060250e+1 + 1.194282058271408e+0j, +1.885508331552577e+1 + 3.583428564427879e+0j,
    -1.734689708174982e+1 + 4.883941101108207e+1j, +1.316284237125190e+1 + 2.042951874827759e+1j])

_ALPHA = np.array([
    +6.387380733878774e+2 - 6.743912502859256e+2j, +1.909896179065730e+2 - 3.973203432721332e+2j,
    +4.236195226571914e+2 - 2.041233768918671e+3j, +4.645770595258726e+2 - 1.652917287299683e+3j,
    +7.765163276752433e+2 - 1.783617639907328e+4j, +1.907115136768522e+3 - 5.887068595142284e+4j,
    +2.909892685603256e+3 - 9.953255345514560e+3j, +1.944772206620450e+2 - 1.427131226068449e+3j,
    +1.382799786972332e+5 - 3.256885197214938e+6j, +5.628442079602433e+3 - 2.924284515884309e+4j,
    +2.151681283794220e+2 - 1.121774011188224e+3j, +1.324720240514420e+3 - 6.370088443140973e+4j,
    +1.617548476343347e+4 - 1.008798413156542e+6j, +1.112729040439685e+2 - 8.837109731680418e+1j,
    +1.074624783191125e+2 - 1.457246116408180e+2j, +8.835727765158191e+1 - 6.388286188419360e+1j,
    +9.354078136054179e+1 - 2.195424319460237e+2j, +9.418142823531573e+1 - 6.719055740098035e+2j,
    +1.040012390717851e+2 - 1.693747595553868e+2j, +6.861882624343235e+1 - 1.177598523430493e+1j,
    +8.766654491283722e+1 - 4.596464999363902e+3j, +1.056007619389650e+2 - 1.738294585524067e+3j,
    +7.738987569039419e+1 - 4.311715386228984e+1j, +1.041366366475571e+2 - 2.777743732451969e+2j])

_ALPHA0 = 2.258038182743983e-47
DENSE_LIMIT = 80  # dense LAPACK below this size; sparse LU (faster) above


def cram48(A, n0, dt):
    """N(dt) = exp(A dt) N0 with 48th-order IPF CRAM."""
    n0 = np.asarray(n0, dtype=float)
    if dt == 0:
        return n0.copy()
    y = n0.astype(complex)
    if A.shape[0] <= DENSE_LIMIT:
        M = dt * (A.toarray() if sp.issparse(A) else np.asarray(A))
        eye = np.eye(M.shape[0])
        for alpha, theta in zip(_ALPHA, _THETA):
            y = y + 2 * np.real(alpha * la.solve(M - theta * eye, y))
    else:
        M = sp.csc_matrix(A) * dt
        eye = sp.identity(M.shape[0], format='csc')
        for alpha, theta in zip(_ALPHA, _THETA):
            y = y + 2 * np.real(alpha * spla.splu(sp.csc_matrix(M - theta * eye)).solve(y))
    return np.real(y) * _ALPHA0


def expm_dense(A, n0, dt):
    """N(dt) via scipy's Padé expm (reference / small systems only)."""
    M = A.toarray() if sp.issparse(A) else np.asarray(A)
    return la.expm(M * dt) @ np.asarray(n0, dtype=float)


SOLVERS = {'cram48': cram48, 'expm': expm_dense}


class Reduction:
    """Quasi-steady-state elimination of short-lived nuclides.

    Setting dN_S/dt = 0 for the short-lived set S gives N_S = -A_SS⁻¹ A_SR N_R,
    and the remaining nuclides follow the Schur complement

        A' = A_RR - A_RS A_SS⁻¹ A_SR.

    This routes every branch through any chain of short-lived nuclides to its
    long-lived products with the right branching, conserves atoms, and lets the
    short-lived inventories (e.g. Ba-137m) be reconstructed for gamma sources.
    """

    def __init__(self, A, short_mask):
        A = sp.csc_matrix(A)
        self.S = np.flatnonzero(short_mask)
        self.R = np.flatnonzero(~np.asarray(short_mask))
        if self.S.size == 0:
            self.A = A
            self.recon = np.zeros((0, self.R.size))
            self.transfer = np.zeros((self.R.size, 0))
            return
        A_RR = A[self.R][:, self.R]
        A_RS = A[self.R][:, self.S]
        A_SR = A[self.S][:, self.R]
        A_SS = sp.csc_matrix(A[self.S][:, self.S])
        lu = spla.splu(A_SS)
        X = lu.solve(A_SR.toarray())                 # A_SS⁻¹ A_SR
        self.A = sp.csc_matrix(A_RR.toarray() - A_RS @ X)
        self.recon = -X                              # N_S from N_R
        # Initial short-lived atoms decay instantly: N_R += -A_RS A_SS⁻¹ N_S0
        self.transfer = -(lu.solve(A_RS.toarray().T, trans='T')).T

    def reduce_state(self, n_full):
        """Reduced state; works for a vector (N,) or one column per origin (N, K)."""
        n_full = np.asarray(n_full, dtype=float)
        n_r = n_full[self.R].copy()
        if self.S.size:
            n_r += self.transfer @ n_full[self.S]
        return n_r

    def expand_state(self, n_r, size):
        """Full state: short-lived inventories in equilibrium, and the atoms
        they hold removed from the products they are still on their way to.
        Linear, so it also maps time integrals of the reduced state."""
        n_r = np.asarray(n_r, dtype=float)
        out = np.zeros((size,) + n_r.shape[1:])
        out[self.R] = n_r
        if self.S.size:
            n_s = self.recon @ n_r
            out[self.S] = n_s
            out[self.R] -= self.transfer @ n_s
        return out


def integrate(step_fn, A, n0, dt):
    """∫₀^dt N(t) dt for dN/dt = A N, N(0) = n0, via the augmented system

        d/dt [N; Y] = [[A, 0], [I, 0]] [N; Y],   Y(0) = 0  ->  Y(dt) = ∫ N.

    The augmented matrix only adds zero eigenvalues, so CRAM stays accurate.
    """
    n0 = np.asarray(n0, dtype=float)
    n = A.shape[0]
    if dt == 0:
        return np.zeros_like(n0)
    eye = sp.identity(n, format='csc')
    aug = sp.bmat([[sp.csc_matrix(A), None], [eye, None]], format='csc')
    aug.resize((2 * n, 2 * n))
    y0 = np.concatenate([n0, np.zeros_like(n0)], axis=0)
    return step_fn(aug, y0, dt)[n:]
