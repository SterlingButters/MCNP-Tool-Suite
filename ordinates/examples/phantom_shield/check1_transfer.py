"""Check 1: the slab transfer function T(g, mu)."""
import math
import pathlib
import sys
import time

import numpy as np
from scipy.special import expn

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))     # ordinates itself
import slab1d
import mcslab
import xsdata as X

d = 10.0
N = 128
mu_all, w_all = np.polynomial.legendre.leggauss(N)
wpos = w_all[mu_all > 0]

print("== 1a  pure absorber: T vs exp(-sigma d/mu)/mu, T_bar vs E2 / E3 ==")
ss0 = X.ss.copy(); ss0[2] = 0.0
mu, T, _ = slab1d.transfer([(X.STEEL, d)], 0, X.st, ss0, X.response, N=N)
_, TJ, _ = slab1d.transfer([(X.STEEL, d)], 0, X.st, ss0, X.response, N=N, detector="current")
worst = worstJ = 0.0
for g in range(X.G):
    tau = X.st[2, g] * d
    exact = X.response[g] * np.exp(-tau / mu) / mu
    exJ = X.response[g] * np.exp(-tau / mu)
    ok = exact > 1e-300
    worst = max(worst, np.max(np.abs(T[g][ok] / exact[ok] - 1)))
    worstJ = max(worstJ, np.max(np.abs(TJ[g][ok] / exJ[ok] - 1)))
    tb = slab1d.tbar(mu, T, wpos)[g]
    tbJ = slab1d.tbar(mu, TJ, wpos)[g]
    print(f"  g{g}: tau={tau:4.1f}  T_bar(flux) {tb:.6e} vs r E2/2 {X.response[g]*expn(2,tau)/2:.6e}"
          f"   T_bar(current) {tbJ:.6e} vs r E3/2 {X.response[g]*expn(3,tau)/2:.6e}")
print(f"  largest relative difference over all mu: flux {worst:.1e}, current {worstJ:.1e}")

print("\n== 1b  with scattering: S_N slab adjoint vs an independent Monte Carlo (beam in) ==")
mu, T, sol = slab1d.transfer([(X.STEEL, d)], 0, X.st, X.ss, X.response, N=N)
_, TJ, _ = slab1d.transfer([(X.STEEL, d)], 0, X.st, X.ss, X.response, N=N, detector="current")
unc = np.array([X.response[g] * np.exp(-X.st[2, g] * d / mu) / mu for g in range(X.G)])
picks = [np.argmin(np.abs(mu - m)) for m in (0.98, 0.7, 0.4, 0.15)]
t0 = time.time()
rows = []
for g in range(X.G):
    for k in picks:
        m, se, se_b, J = mcslab.transmit(d, X.st[2], X.ss[2], X.response, g, float(mu[k]),
                                         n=4_000_000)
        rows.append((g, mu[k], T[g, k], m, se_b, TJ[g, k], J, unc[g, k]))
print(f"  ({time.time()-t0:.0f} s of Monte Carlo)")
print("  g   mu     T_SN(flux)   T_MC(flux)  +-       diff    T_SN(curr)  T_MC(curr)  buildup")
for g, m_, a, b, e, aj, bj, u in rows:
    print(f"  {g}  {m_:.3f}  {a:.4e}  {b:.4e}  {e/b*100:4.1f}%  {(a/b-1)*100:+5.1f}%  "
          f"{aj:.4e}  {bj:.4e}  {a/u if u>0 else float('inf'):8.2f}")

print("\n== 1c  orientation average: mean over n of R(n) = int phi(E) T_bar(E) dE ==")
# an anisotropic incident field: a mixture of two vMF lobes and an isotropic part per group
rng = np.random.default_rng(3)
from numpy.polynomial.legendre import leggauss
# directions on the sphere: product Gauss (mu) x uniform azimuth
nm, na = 96, 192
xm, wm = leggauss(nm)
az = (np.arange(na) + 0.5) * 2 * np.pi / na
MU, AZ = np.meshgrid(xm, az, indexing="ij")
S = np.sqrt(1 - MU**2)
Om = np.stack([S * np.cos(AZ), S * np.sin(AZ), MU], -1).reshape(-1, 3)
wO = (wm[:, None] * np.full(na, 2 * np.pi / na)[None, :]).reshape(-1)
psi = np.zeros((X.G, Om.shape[0]))
for g in range(X.G):
    for _ in range(2):
        a = rng.normal(size=3); a /= np.linalg.norm(a)
        kap = rng.uniform(1, 8)
        psi[g] += rng.uniform(0.2, 1) * np.exp(kap * (Om @ a - 1))
    psi[g] += 0.1
phi = (psi * wO).sum(1)
# T(g, mu) on this mu grid by interpolation of the slab result
def Tof(g, c):
    return np.interp(c, mu, T[g], left=0.0)
# orientations n: a Fibonacci set
K = 4000
i = np.arange(K) + 0.5
cz = 1 - 2 * i / K
ph = np.pi * (1 + 5 ** 0.5) * i
nvec = np.stack([np.sqrt(1 - cz**2) * np.cos(ph), np.sqrt(1 - cz**2) * np.sin(ph), cz], 1)
Rn = np.zeros(K)
for g in range(X.G):
    c = Om @ nvec.T                                  # (dirs, K)
    Rn += ((np.where(c > 0, c * Tof(g, np.clip(c, 0, 1)), 0.0)) * (psi[g] * wO)[:, None]).sum(0)
lhs = Rn.mean()
rhs = (phi * slab1d.tbar(mu, T, wpos)).sum()
print(f"  mean_n R(n) = {lhs:.6e}   sum_g phi_g T_bar_g = {rhs:.6e}   diff {(lhs/rhs-1)*100:+.3f}%")
print(f"  (R over orientations ranges {Rn.min():.3e} .. {Rn.max():.3e}: the average hides a "
      f"factor {Rn.max()/max(Rn.min(),1e-300):.0f})")

print("\n== 1d  ordinates' own 3-D sweeps in 1-D (mirrors in y, z), isotropic inflow ==")
import ordinates as od
xs = X.mgxs()
h = 0.1
xe = np.concatenate([np.linspace(0, d, int(d / h) + 1), [d + 0.01]])
mat = np.r_[np.full(int(d / h), X.STEEL), X.VOID]
grid = od.Grid(xe, [0, 1], [0, 1], mat, bc=("vacuum", "vacuum", "reflect", "reflect",
                                             "reflect", "reflect"))
for qname in ("qr8x8", "qr16x16"):
    try:
        quad = od.quadrature.make(qname)
    except Exception as e:
        print("  ", qname, e); continue
    G = X.G
    bnd = np.zeros((G, 6)); bnd[:, 0] = 1.0                 # psi_b = 1 on x- for every group
    prob = od.Problem(grid, xs, quad, boundary=bnd)
    s = od.solve(prob, solver="gmres", tol=1e-9)
    phi_behind = s.scalar()[:, -1]
    R_ord = (X.response * phi_behind).sum()
    tb = slab1d.tbar(mu, T, wpos)
    R_pred = 4 * math.pi * tb.sum()                        # psi_b = 1 in every group
    print(f"  {qname}: response behind {R_ord:.5e}   4 pi psi_b sum_g T_bar_g {R_pred:.5e}   "
          f"diff {(R_ord/R_pred-1)*100:+.2f}%")
