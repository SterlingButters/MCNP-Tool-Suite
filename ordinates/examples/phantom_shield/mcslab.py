"""Independent analog Monte Carlo of a slab in void: a beam enters x = 0 at group g and
cosine mu; scores the flux leaving the back (r/mu per exit, per unit area) and the current."""
import math

import numpy as np
from numba import njit, prange


@njit(parallel=True, cache=True)
def _run(d, st, ss, r, g0, mu0, n, nch, seed, out):
    G = st.shape[0]
    for c in prange(nch):
        np.random.seed(seed + 7919 * c)
        f = 0.0
        f2 = 0.0
        j = 0.0
        for h in range(n // nch):
            x = 0.0
            g = g0
            mu = mu0
            score = 0.0
            while True:
                s = -math.log(1.0 - np.random.random()) / st[g]
                xn = x + s * mu
                if xn >= d:
                    score += r[g] / mu
                    j += r[g]
                    break
                if xn <= 0.0:
                    break
                x = xn
                xi = np.random.random() * st[g]
                acc = 0.0
                gn = -1
                for k in range(G):
                    acc += ss[g, k]
                    if xi < acc:
                        gn = k
                        break
                if gn < 0:              # absorbed
                    break
                g = gn
                mu = 2.0 * np.random.random() - 1.0
            f += score
            f2 += score * score
        out[c, 0] = f
        out[c, 1] = f2
        out[c, 2] = j


def transmit(d, st, ss, r, g0, mu0, n=2_000_000, nch=64, seed=1):
    out = np.zeros((nch, 3))
    _run(d, st, ss, r, g0, mu0, n, nch, seed, out)
    N = (n // nch) * nch
    m = out[:, 0].sum() / N
    var = out[:, 1].sum() / N - m * m
    # batch estimate of the error too (the 1/mu score has a heavy tail)
    bm = out[:, 0] / (n // nch)
    return m, math.sqrt(max(var, 0) / N), bm.std(ddof=1) / math.sqrt(nch), out[:, 2].sum() / N
