"""1-D slab S_N (Gauss-Legendre in mu, step characteristic, isotropic multigroup scattering)
for the phantom-shield transfer function, independent of ordinates' 3-D sweeps.

Angular flux psi(x, mu) per steradian; scalar flux phi = 2 pi sum_n w_n psi_n.

transfer(...) returns T[g, n] for the entering cosines mu_n > 0: the response behind the slab
per particle entering its front face at group g and cosine mu_n (per unit area of an infinite
slab). It solves the adjoint as a forward problem with the transfer matrix transposed and the
directions reversed: psi~(x, mu) = psi+(x, -mu).
"""
import math

import numpy as np
from numba import njit


@njit(cache=True)
def _sweep(h, sig, S, mu, bl, br, psi_avg, psi_left, psi_right, nodes):
    """One transport sweep for one group. h, sig, S: per cell (S per steradian).
    mu: (N,) all cosines. bl[n]: incoming at the left (mu>0), br[n]: incoming at the right
    (mu<0). Fills cell-average psi (N, I) and the face values at x=left/right."""
    I = h.size
    N = mu.size
    for n in range(N):
        m = mu[n]
        am = abs(m)
        if m > 0:
            p = bl[n]
            nodes[n, 0] = p
            for i in range(I):
                tau = sig[i] * h[i] / am
                if tau > 1e-8:
                    e = math.exp(-tau)
                    qs = S[i] / sig[i]
                    avg = qs + (p - qs) * (1.0 - e) / tau
                    p = p * e + qs * (1.0 - e)
                else:
                    avg = p + 0.5 * S[i] * h[i] / am
                    p = p + S[i] * h[i] / am
                psi_avg[n, i] = avg
                nodes[n, i + 1] = p
            psi_right[n] = p
            psi_left[n] = bl[n]
        else:
            p = br[n]
            nodes[n, I] = p
            for i in range(I - 1, -1, -1):
                tau = sig[i] * h[i] / am
                if tau > 1e-8:
                    e = math.exp(-tau)
                    qs = S[i] / sig[i]
                    avg = qs + (p - qs) * (1.0 - e) / tau
                    p = p * e + qs * (1.0 - e)
                else:
                    avg = p + 0.5 * S[i] * h[i] / am
                    p = p + S[i] * h[i] / am
                psi_avg[n, i] = avg
                nodes[n, i] = p
            psi_left[n] = p
            psi_right[n] = br[n]


def solve(edges, mat, st, ss, q=None, bl=None, br=None, N=128, adjoint=False,
          tol=1e-11, max_iter=20000):
    """Multigroup slab solve. st (M, G), ss (M, G, G) isotropic g -> g' (P0 total
    scattering), q (G, I) isotropic volume source per cm^3 (or adjoint source), bl / br
    (G, N) incoming angular flux at left (mu>0 entries used) / right (mu<0 entries used).
    adjoint: transfer transposed (the caller reverses directions). Returns dict with
    mu, w, psi (G, N, I), left (G, N), right (G, N), phi (G, I)."""
    edges = np.asarray(edges, float)
    h = np.diff(edges)
    I = h.size
    mat = np.asarray(mat, int)
    G = st.shape[1]
    mu, w = np.polynomial.legendre.leggauss(N)
    T = ss.transpose(0, 2, 1) if adjoint else ss          # T[m, g_from, g_to] as used
    q = np.zeros((G, I)) if q is None else np.asarray(q, float)
    bl = np.zeros((G, N)) if bl is None else np.asarray(bl, float)
    br = np.zeros((G, N)) if br is None else np.asarray(br, float)
    psi = np.zeros((G, N, I))
    left = np.zeros((G, N))
    right = np.zeros((G, N))
    phi = np.zeros((G, I))
    nodes = np.zeros((G, N, I + 1))
    # downscatter-only forward -> adjoint is upscatter-only: order groups so each group's
    # in-scatter from other groups is already known
    order = list(range(G))[::-1] if adjoint else list(range(G))
    for g in order:
        sig = st[mat, g]
        self_s = T[mat, g, g]
        ext = q[g] / (4 * math.pi)
        for gp in range(G):
            if gp != g:
                ext = ext + T[mat, gp, g] * phi[gp] / (4 * math.pi)
        ph = phi[g].copy()
        for it in range(max_iter):
            S = ext + self_s * ph / (4 * math.pi)
            _sweep(h, sig, S, mu, bl[g], br[g], psi[g], left[g], right[g], nodes[g])
            new = 2 * math.pi * (w[:, None] * psi[g]).sum(0)
            d = np.abs(new - ph).max() / max(np.abs(new).max(), 1e-300)
            ph = new
            if d < tol:
                break
        phi[g] = ph
    return dict(mu=mu, w=w, psi=psi, left=left, right=right, phi=phi, edges=edges,
                nodes=nodes)


def transfer(layers, front, st, ss, response, N=128, h=0.05, detector=None):
    """T[g, n] (entering cosines mu_n > 0, ascending) for a layered slab.

    layers: [(material, thickness), ...] left to right; front: index of the layer whose
    left face is the shield's front face (particles enter it going +x).
    response: (G,) weights of the response behind.
    detector: None -> the scalar flux leaving the right boundary (void behind: the flux
    just behind an infinite slab); "current" -> the particles leaving the right
    boundary; (x0, x1) -> the average scalar flux in that interval (a thin layer).
    Returns (mu_pos, T, sol)."""
    edges = [0.0]
    mat = []
    x_front = None
    for k, (m, t) in enumerate(layers):
        if k == front:
            x_front = edges[-1]
        n = max(1, int(math.ceil(t / h)))
        for _ in range(n):
            edges.append(edges[-1] + t / n)
            mat.append(m)
    edges = np.array(edges)
    G = st.shape[1]
    mu, w = np.polynomial.legendre.leggauss(N)
    r = np.asarray(response, float)
    br = np.zeros((G, N))
    q = None
    if detector is None:            # flux leaving to the right: psi+(d, mu>0) = r/mu
        for g in range(G):
            br[g] = np.where(mu < 0, r[g] / np.abs(mu), 0.0)   # psi~ = psi+ at -mu
    elif detector == "current":
        for g in range(G):
            br[g] = np.where(mu < 0, r[g], 0.0)
    else:
        x0, x1 = detector
        c = 0.5 * (edges[1:] + edges[:-1])
        inside = (c > x0) & (c < x1)
        vol = np.diff(edges)[inside].sum()
        q = np.zeros((G, c.size))
        q[:, inside] = r[:, None] / vol
    sol = solve(edges, mat, st, ss, q=q, br=br, N=N, adjoint=True)
    # T(mu>0) = psi+(x_front, mu) = psi~(x_front, -mu): the leftward flux at the front face
    i = int(np.argmin(np.abs(edges - x_front)))
    face = sol["nodes"][:, :, i]                              # (G, N) at the front face
    neg = mu < 0
    mu_pos = -mu[neg][::-1]
    Tm = face[:, neg][:, ::-1]
    return mu_pos, Tm, sol


def tbar(mu_pos, T, w_pos):
    """Orientation average  T_bar = 1/2 int_0^1 mu T dmu  (w_pos: the Gauss weights of the
    positive cosines, which integrate over (0, 1))."""
    return 0.5 * (T * (mu_pos * w_pos)[None, :]).sum(1)
