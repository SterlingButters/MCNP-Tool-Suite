# The math in `ordinates`

Every equation the package solves or evaluates, in the order a calculation uses them.
Module and function names are given so each formula can be found in the code.

Conventions: energy groups $g = 1 \dots G$ run from the highest energy to the lowest.
Lengths are in cm, macroscopic cross sections in 1/cm, microscopic ones in barns,
energies in MeV. $\Omega = (\mu, \eta, \xi)$ is the unit direction along $x, y, z$.

---

## 1. The equation

The steady multigroup transport equation with a fixed source:

$$
\Omega\cdot\nabla\psi_g(\mathbf r,\Omega) + \Sigma_{t,g}\,\psi_g
= \sum_{g'}\int_{4\pi}\Sigma_{s,g'\to g}(\Omega'\cdot\Omega)\,\psi_{g'}(\Omega')\,d\Omega'
+ \frac{\chi_g}{4\pi}\sum_{g'}\nu\Sigma_{f,g'}\,\phi_{g'} + \frac{q_g}{4\pi}
$$

$\psi$ is the angular flux per steradian, $\phi=\int\psi\,d\Omega$ the scalar flux, $q$ an
isotropic volume source (particles/cm³/s).

**Scattering expansion.** The scattering kernel is expanded in Legendre polynomials,

$$
\Sigma_{s,g'\to g}(\mu_0)=\sum_{l=0}^{L}\frac{2l+1}{4\pi}\,\Sigma_{s,l,g'\to g}\,P_l(\mu_0),
$$

and with real spherical harmonics normalised so that
$\sum_{m=-l}^{l}Y_{lm}(\Omega)Y_{lm}(\Omega')=P_l(\Omega\cdot\Omega')$ (so $Y_{00}=1$), the
right-hand side becomes a sum over **flux moments**:

$$
\phi_{lm,g}=\int Y_{lm}(\Omega)\,\psi_g(\Omega)\,d\Omega,\qquad
S_g(\Omega)=\sum_{l=0}^{L}\sum_{m=-l}^{l}\frac{2l+1}{4\pi}\,Y_{lm}(\Omega)\,Q_{lm,g},
$$

$$
Q_{lm,g}=\sum_{g'}\Sigma_{s,l,g'\to g}\,\phi_{lm,g'}
+\delta_{l0}\Big(\chi_g\sum_{g'}\nu\Sigma_{f,g'}\phi_{00,g'}+q_g\Big).
$$

The harmonics (`quadrature.harmonics`), with polar axis $z$ and azimuth
$\varphi=\operatorname{atan2}(\eta,\mu)$:

$$
Y_{l0}=P_l(\xi),\qquad
Y_{l,\pm m}=\sqrt{2\frac{(l-m)!}{(l+m)!}}\;P_l^m(\xi)\times
\begin{cases}\cos m\varphi & (+m)\\ \sin m\varphi & (-m)\end{cases}
$$

In the code fission is folded into the isotropic transfer,
$T_{0,g'\to g}=\Sigma_{s,0,g'\to g}+\chi_g\,\nu\Sigma_{f,g'}$ (`MGXS.transfer`).

---

## 2. Discrete ordinates

Directions $\Omega_n$ with weights $w_n$, $\sum_n w_n = 4\pi$ (`quadrature.Quadrature`).

$$
\phi_{lm}=\sum_n \underbrace{w_n Y_{lm}(\Omega_n)}_{D_{lm,n}}\,\psi_n,
\qquad
S_n=\sum_{lm}\underbrace{\frac{2l+1}{4\pi}Y_{lm}(\Omega_n)}_{M_{n,lm}}\,Q_{lm}.
$$

$D$ is "discrete to moment", $M$ "moment to discrete". For a set that does not integrate
$Y_{lm}$ ($l\ge1$) to exactly zero, the mean $\frac{1}{4\pi}\sum_n w_n M_{n,lm}$ is
subtracted from column $lm$ of $M$, so anisotropic source terms carry no net particles
and balance holds for every set.

The sets:

- **Level symmetric $LQ_N$.** $N/2$ cosines per axis with
  $\mu_i^2=\mu_1^2+(i-1)\,\dfrac{2(1-3\mu_1^2)}{N-2}$. Level weights $W_i$ solve
  $\sum_i W_i\,\mu_i^{2k}=\dfrac{1}{2k+1}$, $k=0\dots N/2-1$; the point weights (one per
  permutation class of $(i,j,k)$, $i+j+k=N/2+2$) are the least-squares solution of
  "points on level $i$ sum to $W_i$".
- **Gauss–Chebyshev product.** Gauss–Legendre nodes in $\xi$, equally spaced azimuths.
- **Octant range.** Gauss–Legendre in the polar *angle* $\theta\in(0,\pi/2)$ with weight
  $\sin\theta$, and in the azimuth $\varphi\in(0,\pi/2)$; copied to the eight octants.
- **Triangular $T_N$.** The triangle $x+y+z=1$ cut into $N^2$ equal triangles; direction
  = normalised centroid; weight = solid angle
  $\omega=2\arctan\dfrac{|\mathbf a\cdot(\mathbf b\times\mathbf c)|}{1+\mathbf a\cdot\mathbf b+\mathbf b\cdot\mathbf c+\mathbf c\cdot\mathbf a}$.
- **Lebedev** sets from scipy.

---

## 3. Sweeping a regular grid (`grid.py`)

For one direction and one group, a cell with widths $\Delta x,\Delta y,\Delta z$, total
cross section $\Sigma$, source $S$ (per steradian), incoming face fluxes
$\psi_x,\psi_y,\psi_z$. Integrating the transport equation over the cell gives the
**balance** every scheme satisfies:

$$
a\,(\psi_x^{out}-\psi_x)+b\,(\psi_y^{out}-\psi_y)+c\,(\psi_z^{out}-\psi_z)+\Sigma\bar\psi=S,
\qquad a=\frac{|\mu|}{\Delta x},\; b=\frac{|\eta|}{\Delta y},\; c=\frac{|\xi|}{\Delta z}.
$$

Each scheme adds three relations between $\bar\psi$ and the face fluxes.

**Step.** $\psi^{out}=\bar\psi$ on each face:
$\;\bar\psi=\dfrac{S+a\psi_x+b\psi_y+c\psi_z}{\Sigma+a+b+c}$.

**Diamond difference.** $\bar\psi=\tfrac12(\psi^{in}+\psi^{out})$ on each axis:

$$
\bar\psi=\frac{S+2a\psi_x+2b\psi_y+2c\psi_z}{\Sigma+2a+2b+2c},\qquad
\psi^{out}=2\bar\psi-\psi^{in}.
$$

With the fixup, an axis whose $\psi^{out}<0$ is redone with $\psi^{out}=0$ (its factor 2
becomes 1 in both sums).

**Step characteristic.** Assume $S$ is flat in the cell and the incoming flux is flat on
each incoming face, and solve the streaming exactly: along the ray through a point,

$$
\psi=\psi_{in}\,e^{-\Sigma u}+\frac{S}{\Sigma}\big(1-e^{-\Sigma u}\big),
$$

where $u$ is the distance back to the incoming face the ray came through. In the scaled
coordinates $x/|\mu|,\,y/|\eta|,\,z/|\xi|$ the cell is a box with sides $1/a,1/b,1/c$ and
$u$ is the smallest coordinate. The fraction of the cell farther than $u$ from every
incoming face is

$$
P(u)=(1-au)(1-bu)(1-cu),\qquad 0\le u\le m=\frac{1}{\max(a,b,c)},
$$

and $-P'(u)\,du$ splits into the parts that entered through each face. Averaging over the
cell:

$$
\bar\psi=K_x\psi_x+K_y\psi_y+K_z\psi_z+S\,T,
$$

$$
K_x=a\int_0^m e^{-\Sigma u}(1-bu)(1-cu)\,du\ \ (\text{cyclic}),\qquad
T=\int_0^m e^{-\Sigma u}P(u)\,du .
$$

The same argument on the outgoing $x$ face (where the fraction farther than $u$ is
$(1-bu)(1-cu)$, with a jump at $u=1/a$ if the ray can cross the whole cell):

$$
\psi_x^{out}=\Big[(1-\tfrac ba)^+(1-\tfrac ca)^+e^{-\Sigma/a}\Big]\psi_x
+b\!\int_0^m\! e^{-\Sigma u}(1-cu)\,du\;\psi_y
+c\!\int_0^m\! e^{-\Sigma u}(1-bu)\,du\;\psi_z
+S\!\int_0^m\! e^{-\Sigma u}(1-bu)(1-cu)\,du .
$$

All integrals reduce to $F_k(\tau)=\int_0^1 t^k e^{-\tau t}\,dt$ with $\tau=\Sigma m$:

$$
F_0=\frac{1-e^{-\tau}}{\tau},\qquad F_k=\frac{k\,F_{k-1}-e^{-\tau}}{\tau}
\quad(\tau\ge0.7),\qquad
F_k=\sum_{j\ge0}\frac{(-\tau)^j}{j!\,(k+j+1)}\quad(\tau<0.7).
$$

With $\alpha=am,\ \beta=bm,\ \gamma=cm$ (the largest is 1):
$K_x=\alpha\,[F_0-(\beta+\gamma)F_1+\beta\gamma F_2]$,
$T=m\,[F_0-e_1F_1+e_2F_2-e_3F_3]$ with $e_1,e_2,e_3$ the elementary symmetric
polynomials of $\alpha,\beta,\gamma$. Every coefficient is non-negative, the scheme is
linear in its inputs, and it satisfies the balance identically (`grid.sc_cell`).

**Boundaries.** Vacuum: incoming flux 0. Isotropic inflow: incoming flux $\psi_b$.
Mirror: the incoming flux of $\Omega$ is the outgoing flux of its mirror image at the
same face. Directions are swept in stages so that a mirror image is always swept first
(exact for one mirror per axis). An axis with one cell between two mirrors has no
streaming term at all ($a=0$), which gives exact 1-D and 2-D problems.

**Flows.** Outflow through a face $=\sum_n w_n|\Omega_n\cdot\mathbf n|\,\psi^{out}_n\,A$,
inflow likewise; these are the leakage terms of the balance.

---

## 4. Sweeping tetrahedra (`tets.py`)

**Linear discontinuous Galerkin.** In tet $K$ (volume $V$) the flux is
$\psi=\sum_{j=1}^4\psi_j\lambda_j$ with the barycentric functions $\lambda_j$. Multiply
the transport equation by $\lambda_i$, integrate over $K$, integrate the streaming term
by parts and take the flux on each face from the upwind side:

$$
-\sum_j\psi_j\!\int_K\!\lambda_j\,\Omega\cdot\nabla\lambda_i\,dV
+\sum_{f}\int_f(\Omega\cdot\mathbf n_f)\,\lambda_i\,\hat\psi\,dA
+\Sigma\sum_j\psi_j\!\int_K\!\lambda_i\lambda_j\,dV
=\sum_j S_j\!\int_K\!\lambda_i\lambda_j\,dV .
$$

With $\mathbf A_f$ the outward area vector of face $f$ (the face opposite corner $f$) and
$d_f=\Omega\cdot\mathbf A_f$:

$$
\nabla\lambda_i=-\frac{\mathbf A_i}{3V},\quad
\int_K\lambda_j=\frac V4,\quad
\int_K\lambda_i\lambda_j=\frac{V}{20}(1+\delta_{ij}),\quad
\int_f\lambda_i\lambda_j=\frac{|\mathbf A_f|}{12}(1+\delta_{ij})\ (i,j\ne f).
$$

So the 4×4 system for the tet is, for rows $i$ and columns $j$:

$$
\Big[\frac{d_i}{12}+\sum_{f:\,d_f>0,\ i,j\ne f}\frac{d_f}{12}(1+\delta_{ij})
+\frac{\Sigma V}{20}(1+\delta_{ij})\Big]\psi_j
=\frac{V}{20}\sum_j(1+\delta_{ij})S_j
+\sum_{f:\,d_f<0,\ i\ne f}\frac{|d_f|}{12}\sum_{j\ne f}(1+\delta_{ij})\,\psi^{up}_j .
$$

Summing the four rows gives the tet's balance
$\sum_{out}d_f\langle\psi\rangle_f+\Sigma V\bar\psi=V\bar S+\sum_{in}|d_f|\langle\psi^{up}\rangle_f$
(face averages = mean of the three corner values), so the scheme is conservative.

**Lumped.** Mass and face matrices replaced by their row sums:
$\frac V4\delta_{ij}$ and $\frac{|\mathbf A_f|}{3}\delta_{ij}$; the gradient term is kept.

**Step.** One value per tet:
$\psi=\dfrac{V S+\sum_{in}|d_f|\psi^{up}}{\Sigma V+\sum_{out}d_f}$.

**Order.** For each direction the tets are sorted so that every tet comes after the
neighbours upwind of it (a topological sort of the graph "flows into"). If the graph
has a cycle, the least-blocked remaining tet is released and the faces still waiting
take their flux from the previous sweep.

---

## 5. Operator form and iteration (`solver.py`)

Write one sweep of one group as $L^{-1}$ (source in, angular flux out). For the vector of
flux moments $\phi$ of the group, with $S$ the within-group scattering and $b$ the sweep
of everything else (external source, scattering from other groups, boundary sources):

$$
\phi = D L^{-1} M\,S\,\phi + b \quad\Longleftrightarrow\quad (I-\mathcal T S)\,\phi=b,
\qquad \mathcal T = DL^{-1}M .
$$

- **Source iteration** is Richardson's method: $\phi^{k+1}=\mathcal TS\phi^k+b$. The
  error shrinks by about the scattering ratio $c=\Sigma_s/\Sigma_t$ per sweep in a large
  region; it stops when $\|\phi^{k+1}_0-\phi^k_0\|\le\text{tol}\,\|\phi^{k+1}_0\|$, which
  overstates convergence by a factor $1/(1-c)$.
- **Krylov** solvers (GMRES, BiCGSTAB, LGMRES, GCROT(m,k), TFQMR) are applied to
  $(I-\mathcal TS)\phi=b$; one matrix-vector product is one sweep with source $S\phi$ and
  no boundary source. They stop on $\|b-(I-\mathcal TS)\phi\|\le\text{tol}\,\|b\|$.

**Groups.** With only downscatter, groups are solved once from the top:
$b_g$ contains $\sum_{g'<g}\mathcal T_g S_{g'\to g}\phi_{g'}$. Groups that also receive
from below (upscatter, fission) form a block that is either

- iterated by **Gauss–Seidel**: sweep $g$ using the newest $\phi_{g'}$ for $g'<g$ and
  the previous pass's for $g'>g$, until
  $\max_g\|\phi_g^{k+1}-\phi_g^{k}\|/\|\phi_g^{k+1}\|\le\text{tol}$; or
- solved by one **Krylov** iteration on the stacked vector,
  $\big(I-\mathcal T\,\mathbf S\big)\Phi=B$ with $\mathbf S$ all transfers inside the block.
  Each group is first scaled by $s_g=\|B_g\|$ (unknowns $\Phi_g/s_g$, equations divided by
  $s_g$): the solution is unchanged, and since every scaled $\|B_g\|=1$, asking for a
  residual of $\text{tol}/\sqrt{G_b}$ on the whole vector bounds each group's own
  relative residual by tol.

After any solve one more sweep with the converged source gives the leakage tallies.

### Sweeping on several MPI ranks (`parallel.py`)

The sweep is the only part split. The scalar flux and its moments are sums over
directions,

$$
\phi_\ell^m(\mathbf r)=\sum_{n=1}^{N} w_n\,R_\ell^m(\Omega_n)\,\psi_n(\mathbf r)
=\sum_{r=0}^{P-1}\;\sum_{n\in D_r} w_n\,R_\ell^m(\Omega_n)\,\psi_n(\mathbf r),
$$

so rank $r$ sweeps only its directions $D_r$ (with the full source $q$ every rank holds)
and the partial sums are added with one Allreduce per sweep — of the moments, the
boundary flows (partial currents for balance and leakage) and the plane tallies. Each
rank then holds exactly what the serial sweep would have produced (to the order of the
floating-point sum), so the operator $T$ of §5 is unchanged and everything built on it —
the Krylov or source iteration, DSA / TSA corrections, the outer group loops, the
eigenvalue update — runs identically on every rank with no further communication.

Directions coupled through a reflecting boundary must be on one rank: on a reflecting
face the incoming $\psi_{n'}$ is the outgoing $\psi_n$ of its mirror $n=\mathrm M(n')$,
which must be known within the same sweep. The directions are grouped into families —
the connected components of the mirror relation over the reflecting axes (a union-find
over `quad.mirror(axis)`) — and families are assigned greedily, largest first, to the
least-loaded rank. With $N$ directions and $k$ reflecting axes a family has up to $2^k$
members, so at most $N/2^k$ ranks have work. On tetrahedral meshes the sweep order lags
some faces between directions, so a tet problem is refused while a communicator is in use.

---

## 6. Acceleration (`accel.py`)

After a sweep, the exact error $e=\phi-\phi^{k+1/2}$ of the within-group problem obeys a
transport equation whose source is the change of the scattering source:

$$
\Omega\cdot\nabla\varepsilon+\Sigma_t\varepsilon=\frac{\Sigma_s}{4\pi}\,e+\frac{\Sigma_s}{4\pi}\big(\phi^{k+1/2}-\phi^{k}\big),
\qquad e=\int\varepsilon\,d\Omega .
$$

Solving it exactly is as hard as the original problem; an accelerator solves a cheaper
approximation and adds the result: $\phi^{k+1}=\phi^{k+1/2}+f$.

### DSA

Replace the error equation by diffusion:

$$
-\nabla\cdot D\nabla f+(\Sigma_t-\Sigma_{s0})\,f=\Sigma_{s0}\big(\phi_0^{k+1/2}-\phi_0^{k}\big),
\qquad D=\frac{1}{3(\Sigma_t-\Sigma_{s1})}+D_{num}.
$$

Discretisation (`accel.Diffusion`): one unknown per cell; between cells $a$ and $b$ with
centre-to-face distances $d_a,d_b$ and shared area $A$ the current is

$$
J_{ab}=\frac{A}{d_a/D_a+d_b/D_b}\,(f_a-f_b);
$$

at a vacuum boundary the Marshak condition $\tfrac12 f+D\,\partial_nf=0$ gives
$J=\dfrac{A}{d/D+2}\,f$; at a mirror $J=0$. On tets $d=\tfrac34 V/|\mathbf A_f|$ (a
quarter of the height). The matrix is symmetric positive definite; it is factorised
below 40,000 cells and solved by ILU-preconditioned conjugate gradients above.

*Numerical diffusion.* An upwind scheme spreads the flux as if it had an extra diffusion
coefficient $\tfrac12|\mu|h$ per direction, $\approx h/4$ on average. If the diffusion
operator ignores it, the estimated error is too large in cells thicker than a couple of
mean free paths and the accelerated iteration diverges. So with $h=V^{1/3}$:

$$
D_{num}=\frac h4\ \ (\text{step}),\qquad
D_{num}=\frac h4\Big(\coth\tau-\frac1\tau\Big),\ \tau=\Sigma_th\ \ (\text{step characteristic}),
\qquad D_{num}=0\ \ (\text{others}).
$$

(The step characteristic in one dimension is a weighted diamond scheme with weight
$\coth(\tau/2)-2/\tau$; the expression above is that weight at the mean $|\mu|=\tfrac12$.)
A void gets $\Sigma_{tr}\ge 0.01/h$.

*Two uses.* With source iteration: $\phi^{k+1}_0=\phi^{k+1/2}_0+f$. As a preconditioner:
with $R$ the cell average and $P$ its transpose (the same correction for every unknown
of a cell),

$$
\mathcal M^{-1}=I+P\,A_D^{-1}\,\Sigma_{s0}\,R,\qquad
\mathcal M^{-1}(I-\mathcal TS)\,\phi=\mathcal M^{-1}b .
$$

Source iteration with DSA is exactly Richardson's method on this preconditioned system.
On grids with the step-characteristic or step scheme it is stable; with diamond
difference in thick cells, and on tets (where a cell-centred operator is not consistent
with the linear discontinuous scheme), it can diverge with source iteration — the solver
detects that and switches it off — but it is safe as a Krylov preconditioner, which does
not need the preconditioned operator to be a contraction.

### TSA

Approximate the error equation by transport again, but cheap: $S_2$ (8 directions),
isotropic scattering, a fixed number $n$ of source iterations, and a fraction $\beta$ of
the scattering removed from both sides:

$$
\Omega\cdot\nabla\varepsilon+(\Sigma_t-\beta\Sigma_{s0})\,\varepsilon
=\frac{(1-\beta)\Sigma_{s0}}{4\pi}\,e+\frac{\Sigma_{s0}}{4\pi}\big(\phi_0^{k+1/2}-\phi_0^k\big).
$$

$\beta=0$ is the unmodified error equation; $\beta>0$ makes the low-order problem
converge faster and is needed with source iteration when $c\to1$. With a fixed $n$ the
correction is a linear operator, so it is also a valid Krylov preconditioner.

### Two-grid (for upscatter Gauss–Seidel)

Gauss–Seidel over the coupled groups splits the scattering matrix into the part used
implicitly (down and self) and explicitly (up):
$(\mathbf T^{-1}-\mathbf S_D-\mathbf S_L)\Phi^{k+1}=\mathbf S_U\Phi^k+q$. In an infinite
medium its slowest error mode is the dominant eigenvector $\xi$ of

$$
(\boldsymbol\Sigma_t-\mathbf S_D-\mathbf S_L)^{-1}\mathbf S_U\,\xi=\rho\,\xi,\qquad\sum_g\xi_g=1,
$$

computed per material. Assume the error after a pass is $e_g(\mathbf r)=\xi_g\,F(\mathbf r)$
and collapse the multigroup diffusion equation over $\xi$:

$$
-\nabla\cdot\langle D\rangle\nabla F+\langle\Sigma_a\rangle F
=\sum_g\sum_{g'>g}\Sigma_{s0,g'\to g}\big(\phi_{g'}^{k+1/2}-\phi_{g'}^{k}\big),
$$

$$
\langle D\rangle=\sum_gD_g\xi_g,\qquad
\langle\Sigma_a\rangle=\sum_g\Big(\Sigma_{t,g}\xi_g-\sum_{g'}\Sigma_{s0,g'\to g}\xi_{g'}\Big),
$$

then $\phi_g^{k+1}=\phi_g^{k+1/2}+\xi_gF$. One diffusion solve per pass.

---

## 7. The adjoint

The adjoint equation for a detector response function $\sigma_d$:

$$
-\Omega\cdot\nabla\psi^\dagger_g+\Sigma_{t,g}\psi^\dagger_g
=\sum_{g'}\int\Sigma_{s,g\to g'}(\Omega\cdot\Omega')\,\psi^\dagger_{g'}(\Omega')\,d\Omega'
+\frac{\nu\Sigma_{f,g}}{4\pi}\sum_{g'}\chi_{g'}\phi^\dagger_{g'}+\frac{\sigma_{d,g}}{4\pi}.
$$

Put $\tilde\psi_g(\Omega)=\psi^\dagger_g(-\Omega)$. Then $\tilde\psi$ obeys the *forward*
equation with the transfer matrix transposed ($g\to g'$ in place of $g'\to g$) and source
$\sigma_d$. So the same sweeps solve it; the groups are taken from the bottom up (the
code reverses the group order so that "downscatter" is again lower-triangular), and at
the end $\phi^\dagger_{lm}=(-1)^l\tilde\phi_{lm}$.

**Reciprocity.** For vacuum boundaries,
$\langle\sigma_d,\phi\rangle=\langle q,\phi^\dagger\rangle$, with
$\langle a,b\rangle=\sum_g\int a_gb_g\,dV$. Both sides are the detector response $R$.

---

## 8. Balance

For each group, integrating over the mesh (cell-average fluxes $\bar\phi$, volumes $V$):

$$
\underbrace{\sum_cq_{g,c}V_c+J^-_g}_{\text{source}}
+\underbrace{\sum_c\sum_{g'\ne g}T_{0,g'\to g}\bar\phi_{g',c}V_c}_{\text{gain}}
=\underbrace{\sum_c(\Sigma_{t,g}-T_{0,g\to g})\bar\phi_{g,c}V_c}_{\text{removal}}
+\underbrace{J^+_g}_{\text{leakage}} .
$$

Summed over groups, with scattering and fission kept apart:

$$
\text{source}+\sum_{g,c}\nu\Sigma_{f,g}\bar\phi_gV
=\sum_{g,c}\Big(\Sigma_{t,g}-\sum_{g'}\Sigma_{s0,g\to g'}\Big)\bar\phi_gV+\sum_gJ^+_g .
$$

Because every cell scheme satisfies its own balance exactly, the residuals of these sums
are iteration error only. (Absorption can be negative in a group where (n,2n) or pair
production adds particles, and in a coupled set the photons made by neutrons count as
neutron "scattering" into photon groups.)

---

## 9. First-collision source (`fcs.py`, `tetfcs.py`)

**Why.** $S_N$ follows particles along a fixed set of directions. A point source's
uncollided particles leave it along every direction, but the solve can only send them
along those few, so the uncollided flux is a set of beams with shadows between them
("ray effects"): far from the source a cell is lit by a beam or missed entirely, and the
answer moves with the quadrature. Spreading the point over the cell that holds it does
not help (it is still a small source seen from afar) and moves the source to wherever
that cell's average puts it. The cure is to split the flux into the part that has not
collided yet, which for a point source has a closed form, and the rest:
$\phi=\phi^u+\phi^c$. The $S_N$ solve gets only $\phi^c$, whose source is where the
uncollided particles first collide: a volume source spread over the whole problem, which
the quadrature resolves well.

For an isotropic point source of strength $s_g$ at $\mathbf r_0$:

$$
\phi^u_g(\mathbf r)=\frac{s_g\,e^{-\tau_g(\mathbf r_0,\mathbf r)}}{4\pi|\mathbf r-\mathbf r_0|^2},
\qquad\tau_g=\sum_m\Sigma_{t,g}^{(m)}\,\ell_m ,
$$

with $\ell_m$ the path length in material $m$ along the straight line.

Cell averages. A cell far from the point subtends a small solid angle, and the average
over it is the point formula at the centre (beyond $2\times3$ cell diagonals) or at
$3^3$ points (between 3 and 6 diagonals). The cell holding the point and every cell within
three diagonals is integrated by tracing rays *from* the point: with directions
$\Omega_k$ and weights $w_k$ ($\sum w_k=4\pi$; 160 Gauss polar × 320 azimuthal),

$$
\bar\phi^u_c\,V_c=\frac{s}{4\pi}\int_{4\pi}\!d\Omega\int_{\text{ray}\,\cap\,c}e^{-\tau(s')}ds'
\approx\frac{s}{4\pi}\sum_kw_k\,e^{-\tau_{k,in}}\,\frac{1-e^{-\Sigma_c\ell_{k,c}}}{\Sigma_c},
$$

the second factor being the exact integral along the chord $\ell_{k,c}$ through the cell.
This is exact for any source position (cell centre, face, corner) up to the angular
resolution; the number of first collisions $\sum_c\Sigma_c\bar\phi^u_cV_c$ then equals
$1-P_{esc}$ to 0.1 %.

The uncollided angular flux is a beam along $\hat\Omega=(\mathbf r-\mathbf r_0)/|\mathbf r-\mathbf r_0|$, so
its moments are $\phi^u\,Y_{lm}(\hat\Omega)$ and the source handed to the $S_N$ solve is

$$
Q^{fc}_{lm,g}(\mathbf r)=\sum_{g'}T_{l,g'\to g}\,\phi^u_{g'}(\mathbf r)\,Y_{lm}(\hat\Omega).
$$

The total flux is $\phi^u$ plus the collided flux. For a point *detector* in an adjoint
solve the same construction is used with the transposed transfer.

### On tetrahedra (`tetfcs.py`)

The same splitting, with two differences: the lines are followed tet to tet, and the
source is linear in each tet, as the LD schemes hold the flux (§4).

**Following a line.** Face $f$ of a tet has unit outward normal $\mathbf n_f$ and offset
$h_f$ (inside: $\mathbf n_f\cdot\mathbf x\le h_f$); corner $i$ is at height
$H_i=h_i-\mathbf n_i\cdot\mathbf p_i$ above the face opposite it, so the barycentric
functions are $\lambda_i(\mathbf x)=(h_i-\mathbf n_i\cdot\mathbf x)/H_i$. A line
$\mathbf r_0+s\Omega$ leaves a tet by the face with the smallest
$s_f=(h_f-\mathbf n_f\cdot\mathbf r_0)/(\mathbf n_f\cdot\Omega)$ among those with
$\mathbf n_f\cdot\Omega>0$, always measured from $\mathbf r_0$ (no error builds up
along the line), and enters the neighbour across it. It starts in a tet holding
$\mathbf r_0$ that it goes into (on a corner, edge or face shared by several tets: one
whose faces through $\mathbf r_0$ all face away from $\Omega$). Where it leaves through
a boundary face the mesh may still lie ahead: a non-convex mesh, or several pieces with
vacuum between them. The boundary triangles are kept in a uniform bucket grid; the line
walks the buckets in order (3-D DDA) and takes the nearest triangle it crosses going in
($\mathbf n\cdot\Omega<0$, Möller–Trumbore), and nothing is added to $\tau$ across the
gap.

**Linear loads.** The tet's source enters the LD equations as
$\int_K S\lambda_i\,dV$, so what is computed is

$$
b_{i,lm}=\int_K\phi^u\,Y_{lm}(\hat\Omega)\,\lambda_i\,dV ,
$$

with the direction of the beam at each point. Tets with centroid within 3 diameters of
the point, and every tet holding it, take rays from the point (the same 160 × 320
directions); along a ray $\lambda_i$ is linear in $s$ and $\tau$ grows linearly
inside the tet, so the chord through it, entered at $s_a$ and of length $\ell$, gives
exactly

$$
\int_0^{\ell}e^{-\tau_{in}-\Sigma t}\big(\lambda_i(s_a)+\lambda_i't\big)dt
=e^{-\tau_{in}}\big(\lambda_i(s_a)E_0+\lambda_i'E_1\big),\quad
\lambda_i'=-\frac{\mathbf n_i\cdot\Omega}{H_i},
$$

$E_0=(1-e^{-x})/\Sigma$, $E_1=(1-e^{-x}(1+x))/\Sigma^2$, $x=\Sigma\ell$ (series below
$x=10^{-3}$), and $b_{i,lm}\approx\frac{s}{4\pi}\sum_kw_kY_{lm}(\Omega_k)\sum_{\text{chords}}(\cdot)$.
The rays are walked twice (count the crossings, then record them with the path per
material before each), so the sum per tet runs in parallel. Farther tets take the
4-point rule of degree 2 (points at barycentric weights $a=0.5854$ on one corner and
$b=0.1382$ on the others, weights $V/4$) of the point formula, each point with its own
traced line and beam direction: $b_i=\frac V4\big[b\sum_qf_q+(a-b)f_i\big]$.
The rays alone give $1-P_{esc}$ to $10^{-5}$ whether the point is inside a tet or on
a corner, edge or face, and the 4-point rule is within 0.5 % of exact from 3 diameters
out.

**To the scheme.** "ld": nodal values with the consistent mass matrix,
$S_i=\frac{20}{V}\big(b_i-\tfrac15\sum_jb_j\big)$, which reproduces the loads. Next to
the point $\phi^u$ falls as $1/r^2$ across a tet, and then a corner of that linear
function can be negative; its variation about the tet mean is scaled by the largest
$\theta\le1$ that makes the scalar corner values non-negative (the mean, so the total, is
kept; the lumped values are $\theta=\tfrac15$, so this stays closer to the loads).
"lumped": $S_i=4b_i/V$. "step": $S=\sum_ib_i/V$. Each is then multiplied by the
transfer $T_{l,g'\to g}$ of the tet's material, and $\bar\phi^u=\sum_ib_{i,00}/V$ is
added back to the solution's cell averages.

**Point detectors** use the same pieces: the next-event estimate (§15) with the
kernel's cell averages from the detector, the home tet's anisotropic moments left out,
plus the direct term along one traced line; the adjoint point source for CADIS is the
detector's own first-collision source, and its estimate is read at the source point from
the linear solution of the tet holding it (the mean over the tets when the point is on a
face, edge or corner they share).

Cost: 51 200 rays for the near tets plus four traced lines per far tet, 4.5 s for
384 000 tets on two cores. On 2 cm tets with qr4x4, against Monte Carlo, a point detector
11 cm from a point source is within 1.4 % / 3.5 % (two groups); spread over its tet the
source gave 35 % / 48 % high. Without it the earlier "26 % below the voxel answer" on
mcnp-suite's He-3 box was mostly the source moved to its tet's centroid, not ray
effects; with it the tets are within 3 % of the voxels at qr4x4.

---

## 10. CADIS and FW-CADIS (`cadis.py`, `mcnpio.py`)

With $\phi^\dagger$ the adjoint flux for response $\sigma_d$ and $q$ the source,
normalised to one source particle:

$$
R=\langle q,\phi^\dagger\rangle,\qquad
\bar w(\mathbf r,E)=\frac{R}{\phi^\dagger(\mathbf r,E)},\qquad
w_{low}=\frac{2}{1+r}\,\bar w,\quad w_{up}=r\,w_{low},
$$

$$
\hat q(\mathbf r,E)=\frac{q\,\phi^\dagger}{R},\qquad
\text{birth weight}=\frac{q}{\hat q}=\bar w .
$$

$r$ is the window ratio (5). Particles are born at the centre of their window and every
history carries about $R$ to the detector. Where $\phi^\dagger\le0$ the bound is written
as 0 (MCNP plays no window game there).

**FW-CADIS** makes one adjoint source for many tallies from a forward solution $\phi$:

$$
q^\dagger(\mathbf r,E)=\frac{\sigma_d(\mathbf r,E)}{\int\sigma_d\,\phi\,dE}\ \ (\text{each cell its own tally}),\qquad
q^\dagger=\sum_i\frac{\sigma_{d,i}(\mathbf r,E)}{\int\!\!\int\sigma_{d,i}\,\phi\,dE\,dV}\ \ (\text{tally regions}),
$$

or per energy group, $q^\dagger=\sigma_d/(\sigma_d\phi)$, for spectra. The Monte Carlo
particle density is $\phi/\bar w=\phi\,\phi^\dagger/R$, which this choice makes roughly
uniform over the tallies; the target weights therefore follow the forward flux.

**The response estimate.** $R=\langle q,\phi^\dagger\rangle$ over cells uses the
adjoint flux averaged over the source's cell. For a point source the estimate reported
reads $\phi^\dagger$ at the point instead: the collided part interpolated trilinearly
between cell centres (on tets: the linear solution of the tet holding the point), plus
the exact uncollided part when the detector is itself a point.

**MCNP.** WWINP holds $w_{low}$ on a rectangular mesh, energies ascending. The biased
source uses SP (true) and SB (biased) probabilities; MCNP sets the weight to SP/SB. For a
voxel source: `TR=Dn` picks the voxel, `X, Y, Z` are uniform in one box, `ERG=FTR=Dm`
gives each voxel its own biased spectrum.

**Window energy bins** (`coarsen`, `WeightWindows.write(max_bins=n)`). A WWINP file with
one bin per group can be large; fewer bins are made by merging adjacent groups, those
whose importance is most alike first: the distance of two bins is the median over cells
of $|\ln(w_a/w_b)|$, plus a heavy penalty for every cell where one has a window and the
other none. A merged bin's importance is the mean of its groups' ($\phi^\dagger\propto
1/\bar w$), so its bound is the harmonic mean of theirs. The bins therefore stay where the
importance changes — in a coupled problem, where neutrons start to make photons that
count.

### Secondary photons in coupled problems (`secondary.py`)

With the coupled transfer matrix, neutron groups feed photon groups through the
production block $P_m(g\to g')$ (photons made per unit neutron flux in material $m$,
isotropic). The adjoint transposes it, so for a response with photon part
$\sigma_{d,\gamma}$ and neutron part $\sigma_{d,n}$ the neutron importance is

$$
\phi^\dagger_n=\phi^\dagger_{n,\mathrm{direct}}+\phi^\dagger_{n,\mathrm{via}\ \gamma},
$$

the second term being the importance a neutron carries because of the photons it (and its
descendants) will make. Both are in the CADIS windows already. `direct` solves the
adjoint again with only $\sigma_{d,n}$ as its source, which separates them (`via` share
$=1-\phi^\dagger_{n,\mathrm{direct}}/\phi^\dagger_n$).

$$
I(g,\mathbf r)=\sum_{g'}P_m(g\to g')\,\phi^\dagger_\gamma(g',\mathbf r)
\qquad(\text{the importance of the photons made per unit neutron flux;}
\ I/\Sigma_t:\ \text{per neutron collision}),
$$

$$
B(g,g',\mathbf r)=\phi_n(g,\mathbf r)\,P_m(g\to g')\,\phi^\dagger_\gamma(g',\mathbf r)\,V(\mathbf r),
\qquad\sum B=\langle q_\gamma,\phi^\dagger_\gamma\rangle .
$$

$B$ is the *birth contributon*: where, from which neutron groups and into which photon
groups the response's photons are born. Summed it is the response's photon part, and on
the same mesh it equals the forward solve's photon tally exactly (both are
$\langle P\phi_n,\phi^\dagger_\gamma\rangle$), which is how it is checked.

**By nuclide reaction.** `collapse` keeps each photon-production reaction's matrix
($\sigma_{r}(g\to g')$, keyed by the table's MTRP identifier, e.g. 102001), summing to
$P$. With $f_b(\mathbf r)$ the volume fraction of base material $b$ in a voxel,

$$
A_b(g,g')=\sum_{\mathbf r}f_bV\,\phi_n(g)\,\phi^\dagger_\gamma(g'),\qquad
F_b(g)=\sum_{\mathbf r}f_bV\,\phi_n(g),
$$

a reaction $r$ of nuclide $i$ (atom density $N_{i,b}$) has births
$\sum_bN_{i,b}\langle\sigma_r,A_b\rangle$ and makes $\sum_bN_{i,b}\sum_g F_b(g)\sum_{g'}\sigma_r(g,g')$
photons; their ratio is the mean importance of its photons.

**PIKMT.** MCNP samples the photon-production reaction of nuclide $i$ with probability
$\propto pmt_r\,\sigma_r$ instead of $\sigma_r$ and corrects the photon's weight. The
weights written are $pmt_r\propto$ the mean importance of reaction $r$'s photons, scaled
so the nuclide's best is 1 and floored at $10^{-3}$: a reaction left off the card is never
sampled (an unfair game), and so is every nuclide left off the card, so all of the
problem's nuclides are listed (those not biased with $ipik=0$). Reactions the problem's
neutrons never make get 1. PWT is not written: MCNP ignores it when photon weight windows
are on; nor is SPABI, which would split or roulette at birth what the photon windows do.

**What the suite's Deterministic Solve shows** (mcnp-suite `runs/deterministic.py`,
`secondaries`). All per source particle; $\phi_n$ is the forward neutron flux divided by
the source rate (FW-CADIS has the forward solve already; CADIS makes one for this).

* Parts of the response:
  $R_\gamma=\sum B$ (the photon part, above) and
  $R_n=\sum_{\mathbf r}\sum_{g\in n}q(g,\mathbf r)\,\phi^\dagger_{n,\mathrm{direct}}(g,\mathbf r)\,/\,\sum q$
  (the neutron part: the source's neutron groups against the importance with the photon
  part of the response taken out; 0 when the response has no neutron part, and then
  `direct` is not solved).
* Maps on the slice, one value per voxel, summed over groups:

$$
s(\mathbf r)=\frac{\sum_{g\in n}\max\!\big(\phi^\dagger_n-\phi^\dagger_{n,\mathrm{direct}},\,0\big)}{\sum_{g\in n}\phi^\dagger_n}
\quad(\text{the share of a neutron's importance that goes through photons; 1 where the response is photons only}),
$$

$$
c(\mathbf r)=\frac{\sum_{g\in n}\phi_n(g)\,I(g)/\Sigma_t(g)}{\sum_{g\in n}\phi_n(g)}
\quad(\text{the importance of the photons one neutron collision makes, flux-weighted over the neutron groups}),
$$

$$
b(\mathbf r)=\frac{1}{V}\sum_{g,g'}B(g,g',\mathbf r)=\sum_{g,g'}\phi_n\,P_m\,\phi^\dagger_\gamma
\quad(\text{where the response's photons are born, per cm}^3).
$$

* Shares (each over $R_\gamma$): by deck cell, $B$ summed over the voxels whose cell it is
  (each voxel belongs to the deck cell most of its sample points fall in); by material,
  $\sum_{g,g'}P_b\,A_b$ with $A_b$ above (the volume fractions $f_b$ of each voxel's
  base materials, so a mixed voxel splits its births); by nuclide reaction,
  $N_{i,b}\langle\sigma_r,A_b\rangle$; by the parent neutron's group,
  $\sum_{g',\mathbf r}B(g,g',\mathbf r)$.
* The PIKMT card: one entry per nuclide in the deck, `zaid ipik r1 pmt1 … ` for the
  biased ones ($ipik$ = the number of pairs) and `zaid 0` (unbiased) for the rest. The
  suite writes it into a copy of the deck, `<name>-pikmt.i` beside it, so the two can be
  run with the same windows and their photon tallies' figures of merit compared.
* Window energy bins: the WWINP file is written with at most the number of bins asked
  for (`coarsen`, above); empty keeps one bin per group.
* Checks (tests): $R_\gamma$ equals the forward photon F4 on the same mesh to $10^{-5}$
  ($10^{-7}$ in `ordinates`' own test); for a photon-only response the CADIS estimate
  $\langle q,\phi^\dagger\rangle$ (adjoint side) agrees with $R_\gamma$ (forward side)
  within the discretisation and converges with refinement (25 % apart at 8³ voxels and a
  2×2 product quadrature, 3 % at 24³ and 4×4).

---

## 11. Group cross sections from ACE (`collapse.py`)

**Group averages.** With a weighting flux $W(E)$:

$$
\sigma_{x,g}=\frac{\int_g\sigma_x(E)\,W(E)\,dE}{\int_gW(E)\,dE}.
$$

The integrals are trapezoid sums on a master grid: the table's own points (cross sections
are linear between them), every group and piece edge, 40 points per decade, and the
other nuclides' points when self-shielding. The default $W$ (`standard_weight`):

$$
W(E)=\begin{cases}
C_1\,E\,e^{-E/kT} & E<4kT\\
1/E & 4kT\le E<0.8203\ \text{MeV}\\
C_2\sqrt E\,e^{-E/1.4} & E\ge0.8203\ \text{MeV}
\end{cases}
\quad(\text{continuous}).
$$

**Transfer matrices.** For reaction $r$ with multiplicity $m_r$ and normalised secondary
distribution $f_r(E\to E',\mu)$:

$$
\sigma_{s,l,g\to g'}=\frac{1}{\int_gW}\sum_rm_r\int_g\!dE\,W\sigma_r(E)
\int_{g'}\!dE'\!\int_{-1}^{1}\!d\mu\;f_r(E\to E',\mu)\,P_l(\mu_{lab}).
$$

Each group is cut into pieces $k$ (six equal in lethargy, plus edges at
$E_{low}(1+\{0.002,0.006,0.02,0.06,0.2,0.6\})$ where heavy nuclei scatter out). For each
piece the reaction rate $w_{r,k}=\int_k\sigma_rW\,dE$ and the rate-weighted energy
$E_{r,k}=\int_kE\sigma_rW/\int_k\sigma_rW$ are computed on the master grid, and

$$
\sigma_{s,l,g\to g'}=\frac{1}{\int_gW}\sum_r\sum_{k\in g}m_r(E_{r,k})\,w_{r,k}\;
\mathcal S_{r,l}(E_{r,k}\to g'),
$$

where the shape $\mathcal S$ is normalised so that $\sum_{g'}\mathcal S_{r,0}=1$:
reaction rates come from accurate integrals, shapes from the secondary distributions.

**Two-body reactions** (elastic; discrete levels, ACE law 3). With $A$ the mass ratio
and $E_c$ the neutron's outgoing energy in the centre of mass,

$$
E_c=\Big(\frac{A}{A+1}\Big)^2E\ \ (\text{elastic}),\qquad
E_c=\Big(\frac{A}{A+1}\Big)^2\Big(E-\frac{A+1}{A}|Q|\Big)\ \ (\text{level}),
$$

$$
E'=E_c+\frac{E}{(A+1)^2}+\frac{2\mu_c\sqrt{E_cE}}{A+1},\qquad
\mu_{lab}=\frac{\mu_c\sqrt{E_c}+\sqrt E/(A+1)}{\sqrt{E'}} .
$$

$E'$ is linear in the CM cosine $\mu_c$, so the bounds of destination group $g'$ map to
cosines $\mu_c^-,\mu_c^+$ and

$$
\mathcal S_l(E\to g')=\int_{\mu_c^-}^{\mu_c^+}p(\mu_c;E)\,P_l\big(\mu_{lab}(\mu_c)\big)\,d\mu_c
$$

by 8-point Gauss–Legendre; $p$ is the table's CM angular distribution (isotropic, 32
equiprobable bins, or tabulated), interpolated linearly in incident energy. For isotropic
scattering this gives $\bar\mu_{lab}=2/(3A)$.

**Continuum reactions.** Tabulated spectra (laws 4, 44, 61) at the two bracketing
incident energies are mixed linearly. In the lab frame with an angle law independent of
$E'$, the mass in group $g'$ is the difference of the tabulated cumulative distribution
at its bounds, times $f_l(E)=\int p(\mu)P_l(\mu)d\mu$. Otherwise each tabulated interval
is sampled at two energies and six cosines with weights from the angle law — Kalbach–Mann
(law 44):

$$
p(\mu)=\frac{A_K}{2\sinh A_K}\big[\cosh(A_K\mu)+R\,\sinh(A_K\mu)\big],
$$

— and moved to the lab frame with the formulas above ($E_c\to E'$, $\mu_c\to\mu_{lab}$).
Formula laws, all isotropic in the lab except phase space:

$$
\text{Maxwell (7): }f\propto\sqrt{E'}e^{-E'/\theta},\quad
\text{evaporation (9): }f\propto E'e^{-E'/\theta},\quad
\text{Watt (11): }f\propto e^{-E'/a}\sinh\sqrt{bE'},
$$

for $0\le E'\le E-U$, and $N$-body phase space (66):
$f\propto\sqrt{E'}(E_{max}-E')^{3N/2-4}$,
$E_{max}=\frac{A_p-1}{A_p}\big(\frac{A}{A+1}E+Q\big)$, in the CM.

**Fission.** $\nu\Sigma_{f,g}$ is the group average of $\nu(E)\sigma_f(E)$;
$\chi_{g'}=\sum_gw_g\,\mathcal S_0(E_g\to g')/\sum_gw_g$ with $w_g=\int_g\nu\sigma_fW$,
from the fission reaction's energy law.

**Photons from neutrons.** For each photon-production reaction, the production cross
section (given directly, or as yield × a reaction's cross section) is spread over photon
groups by its line energy ($E_\gamma$, or $E_\gamma+\frac{A}{A+1}E$) or tabulated
spectrum, isotropically: a block $\Sigma_{n\,g\to\gamma\,g'}$ of the coupled matrix.

**Photon tables** (`collapse_photon`). Total = incoherent + coherent + photoelectric +
pair. Incoherent scattering is Klein–Nishina times the scattering function:

$$
\frac{E'}{E}=\frac{1}{1+k(1-\mu)},\ k=\frac{E}{m_ec^2};\qquad
p(\mu)\propto\Big(\frac{E'}{E}\Big)^2\Big(\frac{E'}{E}+\frac{E}{E'}-1+\mu^2\Big)\,S(v),
$$

$v=\dfrac{E}{hc}\sqrt{\dfrac{1-\mu}{2}}$ (inverse ångström); $E'$ is monotonic in $\mu$,
so group bounds map to cosines, $\mu^\pm=1-\dfrac{1}{k}\Big(\dfrac{E}{E_{bound}}-1\Big)$,
as for two-body neutron scattering. Coherent scattering stays in its group with
$p(\mu)\propto(1+\mu^2)F(v)^2$. Photoelectric absorption removes the photon. Pair
production puts two photons into the group holding 0.511 MeV.

---

## 12. Resonance self-shielding

Inside a resonance the flux dips, so the group average must use the real flux, not the
smooth $W$.

**Narrow-resonance flux.** If a neutron scattered into a resonance comes from energies
well above it (resonances narrow compared with the energy lost per collision), the
collision density $\Sigma_t\phi$ is smooth and

$$
\phi(E)\propto\frac{W(E)}{\Sigma_t(E)}.
$$

**In a mixture.** For nuclide $i$ with atom density $N_i$ write
$\Sigma_t(E)=N_i\big[\sigma_{t,i}(E)+\sigma_{0,i}(E)\big]$ with the **background**

$$
\sigma_{0,i}(E)=\frac{1}{N_i}\Big[\sum_{j\ne i}N_j\,\sigma_{t,j}(E)+\Sigma_e\Big].
$$

The weight for nuclide $i$ becomes $W(E)/[\sigma_{t,i}(E)+\sigma_{0,i}(E)]$, evaluated
point by point with the actual cross sections of the other nuclides (so overlapping
resonances shield each other); $\sigma_0\to\infty$ recovers infinite dilution
(`Library.backgrounds`, `collapse_neutron(background=...)`).

**In a lump** of mean chord $\bar\ell=4V/S$, neutrons also arrive through the surface
with the outside's smooth spectrum. With the rational approximation for the escape
probability, $P_{esc}\approx\dfrac{1}{1+\Sigma_t\bar\ell/a}$, the lump behaves like a
homogeneous medium with an extra, energy-independent background, the **escape cross
section**:

$$
\Sigma_e=\frac{a\,(1-C)}{\bar\ell\,\big[1+(a-1)\,C\big]} .
$$

$a$ is the Bell factor (1 = Wigner; 1.16 default, suited to cylinders); $C$ the Dancoff
factor, the probability that a neutron leaving the lump enters another lump before
colliding in the material between them (0 alone; larger in a tight lattice, which
shields more).

**Unresolved resonances.** Above the resolved range the table gives, at each energy,
bands $k$ with probabilities $p_k$ and cross sections $\sigma_{x,k}$. The flux in band
$k$ goes as $1/(\sigma_{t,k}+\sigma_0)$, so

$$
\sigma_{x}^{eff}=\frac{\sum_kp_k\,\sigma_{x,k}/(\sigma_{t,k}+\sigma_0)}{\sum_kp_k/(\sigma_{t,k}+\sigma_0)},
\qquad f_x=\frac{\sigma_x^{eff}}{\sum_kp_k\sigma_{x,k}},
$$

and the smooth total, elastic and fission cross sections in that range are multiplied by
$f_x$ before averaging (`urr_factors`).

Limits: the narrow-resonance assumption overstates shielding of the wide low-energy
resonances of heavy absorbers; one flat flux is assumed across a lump (no rim effect).

---

## 13. Thermal scattering

**Free gas** (`free_gas_density`, `free_gas`). Targets of mass ratio $A$ moving with a
Maxwellian at temperature $T$, constant free-atom cross section $\sigma_{fr}$, isotropic
scattering in the centre of mass. With $\varepsilon=E/kT$, $\varepsilon'=E'/kT$,
$\eta=\dfrac{A+1}{2\sqrt A}$, $\rho=\dfrac{A-1}{2\sqrt A}$:

$$
\frac{\sigma(E\to E')}{\sigma_{fr}}=\frac{\eta^2}{2E}\Big\{
e^{\varepsilon-\varepsilon'}\big[\operatorname{erf}(\eta\sqrt\varepsilon-\rho\sqrt{\varepsilon'})
\mp\operatorname{erf}(\eta\sqrt\varepsilon+\rho\sqrt{\varepsilon'})\big]
+\operatorname{erf}(\eta\sqrt{\varepsilon'}-\rho\sqrt\varepsilon)
\pm\operatorname{erf}(\eta\sqrt{\varepsilon'}+\rho\sqrt\varepsilon)\Big\},
$$

upper signs for $E'<E$, lower for $E'>E$. For $A=1$ this is the Wigner–Wilkins kernel
($\operatorname{erf}\sqrt{\varepsilon'}/E$ down, $e^{\varepsilon-\varepsilon'}\operatorname{erf}\sqrt\varepsilon/E$
up). It obeys detailed balance, $E\,e^{-E/kT}\sigma(E\to E')=E'e^{-E'/kT}\sigma(E'\to E)$,
so an unabsorbed neutron gas relaxes to a Maxwellian flux. For $E'<E$ and $E\gg kT$ the
first bracket is evaluated as
$-\big[e^{-(\rho\sqrt\varepsilon-\eta\sqrt{\varepsilon'})^2}\operatorname{erfcx}(x_1)-e^{-(\rho\sqrt\varepsilon+\eta\sqrt{\varepsilon'})^2}\operatorname{erfcx}(x_2)\big]$
($x_{1,2}=\eta\sqrt\varepsilon\mp\rho\sqrt{\varepsilon'}$, using $\eta^2-\rho^2=1$), which
does not overflow.

The transfer to group $g'$ is this density integrated over the group (12-point Gauss in
$\sqrt{E'}$, split at $E'=E$). It is used for elastic scattering below $400\,kT$, as a
shape, with the table's (already Doppler-broadened) elastic cross section as the rate.
Angular moments: the collision is integrated directly — target speed $V$ with weight
$V^2e^{-AV^2/2kT}$, target direction, rate $\propto|\mathbf v-\mathbf V|$, isotropic CM
direction — and the mean $P_l(\mu_{lab})$ of what lands in each group multiplies the
analytic transfer.

**Bound atoms** (`Thermal`). An S(α,β) table replaces free-atom elastic scattering below
its top energy with

- *inelastic* scattering: cross section $\sigma_{in}(E)$ and, per incident energy, a set
  of outgoing energies each with equally likely discrete cosines — either equally (or
  1 : 4 : 10 … 10 : 4 : 1) weighted energies, or a tabulated spectrum whose cumulative
  distribution is differenced at the group bounds;
- *coherent elastic* scattering (crystals): with Bragg edges $E_k$ and cumulative
  strengths $P_k$,
  $\sigma_{el}(E)=\dfrac{P_k}{E}$ for $E_k\le E<E_{k+1}$, each edge scattering at
  $\mu=1-2E_k/E$, no energy change;
- *incoherent elastic* scattering: tabulated $\sigma_{el}(E)$ with discrete cosines.

---

## 14. Materials (`library.py`)

MCNP-style input: fractions $f_i>0$ are atom fractions, $f_i<0$ weight fractions;
density $\rho<0$ in g/cm³ or $>0$ in atoms/b·cm. With atomic masses
$M_i=\text{AWR}_i\times1.008665$ u and atom fractions $x_i$ ($x_i\propto|f_i|$ or
$|f_i|/M_i$, normalised):

$$
N_i=x_i\,\rho_{atoms}\qquad\text{or}\qquad
N_i=x_i\,\frac{|\rho|\,N_A}{\sum_jx_jM_j},\quad N_A=0.602214\ \text{atoms·cm²/(b·mol)} .
$$

Macroscopic data: $\Sigma_x=\sum_iN_i\sigma_{x,i}$ for totals, transfer matrices and
$\nu\Sigma_f$; $\chi=\sum_iN_i(\sum_g\nu\sigma_{f,i,g})\chi_i/\sum_iN_i\sum_g\nu\sigma_{f,i,g}$.
A coupled set orders neutron groups then photon groups:

$$
\Sigma_s=\begin{pmatrix}\Sigma_{n\to n}&\Sigma_{n\to\gamma}\\0&\Sigma_{\gamma\to\gamma}\end{pmatrix}.
$$

Options applied to a set afterwards (`xs.py`): **transport correction**
$\Sigma_t\to\Sigma_t-\Sigma_{s,L+1,g\to g}$ and
$\Sigma_{s,l,g\to g}\to\Sigma_{s,l,g\to g}-\Sigma_{s,L+1,g\to g}$; **no upscatter**: the
upscatter of each group is added to its self-scatter.


---

## 15. Forward mode: tallies (`tally.py`, `modes.py`)

Everything is per source particle: tallies are divided by the total source strength
$Q=\sum_s S_s$.

**Sources.** A volume source of strength $S$ over cells $C$ with group probabilities
$p_g$: $q_g=S\,p_g/V_C$ in each cell of $C$. A point source: first-collision source
(§9). A boundary source on face $f$: an isotropic incoming angular flux

$$
\psi_{b,g}=\frac{S\,p_g}{A_f\sum_{n:\,\Omega_n\cdot\mathbf n_f<0}w_n|\Omega_n\cdot\mathbf n_f|},
$$

so that exactly $S\,p_g$ particles per second enter in the discrete set (a cosine
current, as MCNP's surface source by default).

**Spectra** become group probabilities: a line at $E$ goes into the group holding it; a
histogram (SI H / SP) is uniform in energy within its bins; a tabulated density (SI A /
SP) is integrated piecewise linearly; Watt $e^{-E/a}\sinh\sqrt{bE}$ and Maxwell
$\sqrt E\,e^{-E/a}$ are tabulated finely and integrated.

**Responses** $f_g$ (the FM / DE-DF multiplier): per material, $\Sigma_{t}$,
$\Sigma_a$, $\nu\Sigma_f$, the heating $H_g=\sum_iN_i\,\overline{(\sigma_t\,h)}_{i,g}$
(MeV/cm, $h(E)$ the table's average heating number, MeV per collision) divided by the
density for MeV/g; or any array. A response given at points (dose conversion factors) is
averaged over each group with a $1/E$ weight inside the group,

$$
f_g=\frac{\int_gf(E)\,E^{-1}dE}{\int_gE^{-1}dE},
$$

$f$ interpolated log-log between its points by default (`collapse_response`). A
nuclide's reaction $x$ is $\sigma_{x,g}$ collapsed with the flux of the material it sits
in (`Library.response`); times its atom density it is the FM card's reaction rate.

**Cell tally (F4).**
$\displaystyle T_g=\frac{\sum_{c\in C}f_{g,m_c}\bar\phi_{g,c}V_c}{\sum_{c\in C}V_c}$,
with the uncollided flux of point sources included in $\bar\phi$.

**Mesh tally (FMESH).** $f_{g,m_c}\bar\phi_{g,c}$ per cell; on another grid, the flux
averaged onto it (tet solutions: each tet deposited at its centroid and at four points
towards its corners, weighted by volume).

**Surface tallies (F1, F2)** on a node plane $x=x_i$ of the grid. The sweep tallies, for
every face cell $k$ of the plane, the angular flux leaving the upstream cell through that
face (the scheme's own outgoing face value), for directions going each way:

$$
J^{\pm}_{g,k}=\sum_{n:\,\pm\mu_n>0}w_n|\mu_n|\,\psi^{face}_{n,g,k}A_k,\qquad
F^{\pm}_{g,k}=\sum_{n:\,\pm\mu_n>0}w_n\,\psi^{face}_{n,g,k}A_k .
$$

F1 $=\sum_k(J^++J^-)$ (both directions count, as in MCNP; the net is $J^+-J^-$); F2
$=\sum_k(F^++F^-)/\sum_kA_k$. These are recorded on the last sweep of each group, the one
with the converged scattering source. The uncollided part of a point source is added by
integrating $\frac{s\,e^{-\tau}}{4\pi r^2}\{|\cos\theta|,1\}$ over each face cell
($2\times2$ points, $6\times6$ near the source).

**Point detector (F5).** The flux at $\mathbf r_d$ is what reaches it uncollided from
every source of particles:

$$
\phi_g(\mathbf r_d)=\phi^{dir}_g(\mathbf r_d)+\int_V\frac{e^{-\tau_g(\mathbf r,\mathbf r_d)}}{|\mathbf r-\mathbf r_d|^2}\,
\eta_g(\mathbf r,\hat\Omega)\,d\mathbf r,\qquad\hat\Omega=\frac{\mathbf r_d-\mathbf r}{|\mathbf r_d-\mathbf r|},
$$

where $\eta$ is the emission density per steradian (scattering, fission, volume source
and first-collision source) and $\phi^{dir}$ the direct flux of point sources,
$s\,e^{-\tau}/4\pi r^2$. With the moment expansion of §1, the emission towards the
detector is

$$
4\pi\,\eta_g(\mathbf r,\hat\Omega)=\sum_{l}(2l+1)\sum_{g'}T_{l,g'\to g}\,
\sum_mY_{lm}(\hat\Omega)\,\phi_{lm,g'}(\mathbf r)+\big(\text{sources}\big),
$$

and the kernel $\frac{e^{-\tau}}{4\pi|\mathbf r-\mathbf r_d|^2}$ integrated over each cell is
exactly the uncollided flux of a unit point source at the detector (§9, including the
exact ray-traced average near it). So

$$
\phi_g(\mathbf r_d)=\phi^{dir}_g+\sum_cK_{g,c}\,4\pi\eta_{g,c}\,V_c,\qquad
K_{g,c}=\bar\phi^u_{g,c}\big[\text{unit source at }\mathbf r_d\big].
$$

This is MCNP's next-event estimator with the collisions replaced by the converged
deterministic emission density: the line from each cell to the detector is followed
exactly, so the point tally has no ray effects even where the S_N flux has.

**Energy bins (E card).** Bin upper bounds $E_1<\dots<E_B$; bin $b$ is $(E_{b-1},E_b]$
with $E_0$ the bottom of the groups. A group is shared between the bins it overlaps in
proportion to lethargy (a flat flux per unit lethargy inside the group). Nothing above
$E_B$ is tallied.

**Discretisation error and extrapolation** (`forward_extrapolated`). The step
characteristic is first order: a tally $T(h)\approx T+a\,h$. Solving with cells $h$ and
$h/k$ (every cell cut $k\times k\times k$, sources and tally cells carried along):

$$
T\approx T(h/k)+\frac{T(h/k)-T(h)}{k-1},\qquad
\text{error of }T(h/k)\approx\frac{|T(h/k)-T(h)|}{k-1}.
$$

---

## 16. From an MCNP deck (mcnp-suite's Deterministic Solve, `runs/deterministic.py`)

How the suite turns the editor's deck into the problem above. Everything here is a
choice of the suite, not of `ordinates`.

**Geometry.** A rectangular mesh over the cells that hold material. Each voxel is sampled
at $s^3$ points, at offsets $(a+\tfrac12)/s$ of its size along each axis ($a=0\dots s-1$),
with mcnpviz's CSG locator (repeated structures followed down to the innermost cell). With
$n_c$ of the points in deck cell $c$,

$$
f_c=\frac{n_c}{s^3},\qquad f_m=\sum_{c:\ \mathrm{mat}(c)=m}f_c ,
$$

the voxel's cell is the one holding most points (`cell_of`; tallies and CEL sources go by
it), and its material is $m$ when $f_m=1$, otherwise the volume-fraction mixture

$$
\Sigma_{x}^{\rm mix}=\sum_m f_m\,\Sigma_{x,m}\quad(x=t,\ s_\ell(g\to g'),\ \nu f),\qquad
\chi^{\rm mix}=\frac{\sum_m f_m\,\chi_m\sum_g\nu\Sigma_{f,m}(g)}{\sum_m f_m\sum_g\nu\Sigma_{f,m}(g)}
$$

(`MGXS.mix`: each different set of fractions is one more material, up to 400; past that
each mixed voxel takes its main material, and the notes say so). Material and density
pairs ("M1 at −10.4") are collapsed separately, since self-shielding depends on the
density. A void cell is $\Sigma=0$. Cells of zero importance, and points in no cell, are a
black absorber, $\Sigma_t=50\ \mathrm{cm^{-1}}$ with no scattering or fission: MCNP kills
there, and nothing comes back.

**Source** (SDEF, one particle type, isotropic):

* energy: `ERG=E` a line at $E$; `ERG=Dn` with SI L (lines with SP probabilities),
  SI H (histogram: the probability of each bin spread uniformly in energy over the
  groups it overlaps), SI A (tabulated density integrated over each group), SP −2 (Maxwell,
  $p(E)\propto\sqrt E\,e^{-E/a}$, $a=1.2895$ MeV by default) or SP −3 (Watt,
  $p(E)\propto e^{-E/a}\sinh\sqrt{bE}$, $a=0.965$, $b=2.29$); no ERG: 14 MeV;
* a point (`POS`, or `POS=Dn` with weights): a point source, by the first-collision
  source of §9 (it must lie inside the mesh);
* a volume (`X`, `Y`, `Z` ranges and/or `CEL`): uniform over the voxels whose centres
  lie in the box and whose cell is listed; a fixed coordinate takes the one layer of
  voxels it falls in.

The source is normalised to one particle (tallies are per source particle, as MCNP's).

**Tallies → responses $\sigma_d$** (§15):

* F4 on cells: the volume-averaged flux over the voxels whose cell is listed;
* F5: the point detector of §15 (uncollided part exact, collided part interpolated);
* F1 / F2 on a PX / PY / PZ plane: the current / flux on the mesh plane nearest to it
  (a note when it isn't on one; only the first surface of the list);
* FMESH (rectangular): one response per mesh voxel, on the FMESH's own grid;
* E bins: each group spread over the bins it overlaps in proportion to lethargy; what
  lies above the last bin is not tallied (as in MCNP); DE / DF: the dose function
  collapsed to groups with its own interpolation (`collapse_response`, LIN / LOG),
  $\sigma_d(g)=\int_g R(E)\,w(E)\,dE/\int_g w(E)\,dE$ with $w=1/E$ inside a group;
* FM multipliers are not applied (the flux is reported, and the notes say so).

**Extrapolate** (forward): the same problem with every voxel halved ($k=2$), combined as
in §15, $T\approx T(h/2)+\big(T(h/2)-T(h)\big)$; the error shown is $|T-T(h/2)|$.

**CADIS / FW-CADIS** (§10): the ticked tallies' responses are the adjoint source; the
window ratio is the one set in the tab (5 by default); the WWINP file goes next to the deck
(`<deck>.cadis.ww` / `<deck>.fwcadis.ww`) with at most the window energy bins asked for;
secondary photons as in §10.

---

## 17. Phantom shields: the response behind a shield that is not in the model

The aim: in a run *without* any shield, converge the parts of the field (position, energy,
direction) that would contribute most to a response behind a shield that could be placed
*anywhere*. The shield enters as a response of the unshielded field, never as material,
so "anywhere" costs one forward and one adjoint solve. Scripts and the numbers below:
`examples/phantom_shield`.

**The template and its transfer function.** A template is a stack of layers (materials,
thicknesses $d$) and a response behind it with weights $r(E')$ per unit flux. Send one
particle into the front face of the infinite slab at energy $E$ and cosine
$\mu=\Omega\cdot\mathbf n$ with the inward normal $\mathbf n$. $T(E,\mu)$ is the expected
response behind the slab caused by that particle and all its progeny (collided particles,
downscatter, secondaries), per unit area, so that an incoming current density $j$
(particles/cm²) gives the response $j\,T$. By reciprocity

$$
T(E,\mu)=\psi^\dagger(0,E,\mu),\qquad \mu>0,
$$

the slab's adjoint angular flux on its front face, with the response behind as the
adjoint source: for the flux just behind (void behind), $\psi^\dagger(d,E',\mu)=r(E')/\mu$ on
the leaving directions (a crossing at cosine $\mu$ adds $1/\mu$ to the flux per unit area);
for the current out of the back, $\psi^\dagger(d,E',\mu)=r(E')$. One 1-D adjoint solve gives $T$
for every $E$ and $\mu$. With no scattering $T=r\,e^{-\Sigma_t d/\mu}/\mu$ (flux) or
$r\,e^{-\Sigma_t d/\mu}$ (current). MCNP's FM attenuator is $e^{-\Sigma_t d}$ applied to the flux:
no obliquity, no buildup.

**A shield at $\mathbf r$ facing $\mathbf n$.** In the unshielded field $\psi(\mathbf r,E,\Omega)$,
particles cross a plane through $\mathbf r$ with normal $\mathbf n$ at the rate
$(\Omega\cdot\mathbf n)\,\psi$ per unit area for $\Omega\cdot\mathbf n>0$, and each would carry
$T(E,\Omega\cdot\mathbf n)$:

$$
R(\mathbf r,\mathbf n)=\int dE\int_{\Omega\cdot\mathbf n>0}(\Omega\cdot\mathbf n)\,\psi(\mathbf r,E,\Omega)\,T(E,\Omega\cdot\mathbf n)\,d\Omega .
$$

Linear in $\psi$: a response of the unshielded field.

**Any orientation.** Average over orientations $\mathbf n$ uniform on the sphere. For a fixed
$\Omega$, $c=\Omega\cdot\mathbf n$ is uniform on $[-1,1]$ (density $\tfrac12$), so

$$
\bar R(\mathbf r)=\frac{1}{4\pi}\int R(\mathbf r,\mathbf n)\,d\mathbf n
=\int dE\int d\Omega\;\psi(\mathbf r,E,\Omega)\int_0^1\tfrac12\,c\,T(E,c)\,dc
=\int\phi(\mathbf r,E)\,\bar T(E)\,dE,
\qquad \bar T(E)=\tfrac12\int_0^1\mu\,T(E,\mu)\,d\mu .
$$

Only the scalar flux remains: $\bar T$ is an energy response function (a DE/DF on an
FMESH). Checks: no shield, $T=1/\mu$, $\bar T=\tfrac12$ (half the flux arrives from one side);
no scattering, $\bar T=\tfrac12 r\,E_2(\Sigma_t d)$ (flux) or $\tfrac12 r\,E_3(\Sigma_t d)$ (current),
$E_n$ the exponential integrals.

**Biasing.** FW-CADIS with every voxel where a shield could go as its own tally:

$$
q^\dagger(\mathbf r,E)=\frac{\bar T(E)}{\bar R(\mathbf r)},\qquad \bar R(\mathbf r)=\sum_g\bar T_g\,\phi_g(\mathbf r)
$$

from the forward solve, zero elsewhere (`fw_cadis_source(forward, Tbar x mask)`). The Monte
Carlo particle density goes as $\phi\phi^\dagger\propto\bar T(E)\phi(\mathbf r,E)/\bar R(\mathbf r)$, the
contribution of energy $E$ at $\mathbf r$ to the response behind a shield there: every voxel's
$\bar R$ converges to about the same relative error and, inside each voxel, the part of the
spectrum that would get through converges best. Several templates: sum their normalised
sources.

**What it assumes.**

1. The shield does not change the field it sits in (no reflection into the surroundings
   that comes back).
2. The incident field is uniform over the area across which the shield spreads particles
   sideways (a few mean free paths). Exactly, $R=\int j(\mathbf r')\,K(\mathbf r-\mathbf r')\,dA'$ with the
   slab's lateral kernel $K$, $\int K\,dA=T$; the formula takes $j$ out of the integral.
3. The shield is a slab wider than that spread, entered through its front face (not
   edge-on to the field).
4. Orientations averaged. A known orientation keeps $R(\mathbf r,\mathbf n)$, which is angular: an
   FMESH cannot bin it and the adjoint would need an anisotropic source.

**Checks** (synthetic 4 groups, 10 cm steel-like template, dose-like weights behind;
Monte Carlo independent of the S_N code):

| check | result |
|---|---|
| $T$, no scattering, vs $e^{-\Sigma_t d/\mu}/\mu$; $\bar T$ vs $\tfrac12E_2$, $\tfrac12E_3$ | $5\times10^{-13}$ |
| $T$ with scattering vs a slab Monte Carlo (beam in, 16 $(E,\mu)$) | within the MC's error (0.3–3 %); three deep cases at $1.2\times10^8$ histories within 0.8 % |
| orientation average: $\overline{R(\mathbf n)}$ over 4000 $\mathbf n$ vs $\int\phi\bar T$, two-lobe anisotropic field | 0.001 % |
| `ordinates`' 3-D sweeps in 1-D, isotropic inflow: response vs $4\pi\psi_b\sum_g\bar T_g$ | 0.05 % |
| buildup: $T$ / uncollided at normal incidence | ×2.7 (fast) to ×12–20 (lower groups); far more oblique |
| real shield, laterally uniform field, non-scattering source block | 0.987 ± 0.013 (flux), 0.996 ± 0.010 (current) |
| … scattering source block (reflection back and forth) | 0.964 ± 0.009, 0.968 ± 0.007 |
| 3-D, point-like source, wall-to-wall shield, centre of the face | phantom ×1.75 / 1.46 / 1.21 high at 2, 20, 70 cm from the block (10 cm); ×1.21 / 1.12 / 1.08 (3 cm) |
| … integrated over the whole face (the kernel integrates to $T$) | 0.98 / 1.04 / 1.12 (10 cm), 0.96 / 1.00 / 1.04 (3 cm): reflection and the world's edges |
| which incident group / cosine carries the response, real vs phantom (3 cm, flat $r$) | group shares within 0.016, cosine shares within 0.005 |
| finite shield edge-on to the main field | phantom 2 % of the real response (its side faces carry it) |
| biasing, moderating room (flux behind a 30 cm wall 93 % thermal, $\bar R$ 99.7 % fast), equal time | rel. error of $\bar R$ behind: analog 56 %, flux FW-CADIS 5.4 %, phantom FW-CADIS 1.0 %; FOM 0.064 / 6.2 / 186 |
| … fast-dominated room | FOM 0.62 / 165 / 241 |
| unbiased | the two weight-window runs agree on $\bar R$ summed per region to 0.1 % |

So: the transfer function and the orientation average are exact; the energy and angle
ranking the biasing uses matches a real shield; the magnitude, read as a dose estimate,
is high where the field peaks within a few mean free paths of the shield (assumption 2),
which per-voxel normalisation removes from the windows. The windows were made with an S_N
forward 17–23 % high on 5 cm cells, which did not matter.

### 17.1 Two geometries: a free field and a vehicle's response function

The slab template generalises to any shield: a vehicle with a target region inside it and
a real response there (silicon dose, say). Two separate problems:

* **The vehicle** (in vacuum): its *response function* $A(E,\Omega)$, the response inside per
  unit fluence of a plane wave travelling along $\Omega$ at energy $E$ (a fluence-to-dose
  coefficient for this vehicle, by direction). By reciprocity
  $A(E,\Omega)=\int_{\text{hull, entering}}|\Omega\cdot\mathbf n|\,\psi^\dagger(\mathbf r,E,\Omega)\,dA$,
  i.e. the adjoint flux leaving the hull along $-\Omega$, per direction: one adjoint solve
  gives $A$ at every ordinate. Better: $A=A_{unc}+A_{coll}$ with
  $A_{unc}(E,\Omega)=\int_{\text{target}}r(E)\,e^{-\tau(\mathbf r\to\text{hull along }-\Omega)}\,dV$ by ray
  tracing (any direction, exact) and $A_{coll}$ from an S_N solve with the target's
  first-collision source.
* **The free field** (the placement space, no vehicle): $\psi(\mathbf r,E,\Omega)$. Uncollided part
  exact (a beam from each point source); collided part rebuilt at any point and direction
  along the ray from the converged emission density,
  $\psi_{coll}(\mathbf r,\Omega)=\int_0^\infty\eta(\mathbf r-s\Omega,\Omega)\,e^{-\tau(s)}\,ds$, so it has no
  ray effects at the point.

Response of the vehicle placed at $\mathbf r$: $R(\mathbf r)=\int dE\int d\Omega\;\psi(\mathbf r,E,\Omega)\,A(E,\Omega)$.
Orientation unknown: $\bar R=\int\phi\,\bar A\,dE$ with $\bar A=\frac1{4\pi}\int A\,d\Omega$ (the vehicle's
isotropic-field coefficient), which is the DE/DF of §17 again; the biasing follows
unchanged. Assumed: the vehicle does not change the field around it, and the field is
uniform over the vehicle (atmosphere: a vehicle much smaller than its distance to the
source and than a mean free path of air; under water neither holds, and the coupling has
to be done over the hull surface, resolved in position, with the vehicle's reflection back
into the water accounted for). This is the decomposition of ORNL's VCS (DOT + adjoint
MORSE) and MASH (DORT + adjoint MORSE), which used S_N for the free field and adjoint Monte
Carlo for the vehicle.

**Checks** (`examples/phantom_shield/check4_vehicle.py`, `check5_freefield.py`; synthetic
4 groups): a 60 × 40 × 40 cm vehicle (2 cm steel skin, steel engine block and floor, a
10 × 10 cm porthole, a 6 cm target in line with it), against Monte Carlo plane waves.

| check | result |
|---|---|
| empty vehicle: $A=r\,V_{\text{target}}$ for every direction | S_N exact; MC 0.994 ± 1.6 % |
| $A$ per direction (24 of qr8x8's, 2 cm cells), fast group | plain S_N median 0.9–2.8 %, worst +18 %; with first-collision split median 0.6–0.8 %, worst +3.5 % |
| … next group (deep penetration of steel) | plain median 3–15 %, worst +52 %; split median 1.2–8 %, worst +24 %; 1 cm cells: median 1.6 %, worst +13 % (first order: halves with the cells) |
| folded with free fields (beam + lobe + isotropic), three beam directions | split: 0.99–1.06 (qr4x4 and qr8x8); plain: 0.94–1.24 at every quadrature order (the error is the uncollided adjoint's numerical spreading, not the angle) |
| free field: S_N field (FCS, 20 cm cells) folded with $A$, rebuilt rays, 0.6–2.2 mean free paths from the source | 1.02–1.04 of Monte Carlo, qr4x4 as good as qr8x8 |

So with the uncollided parts done exactly on both sides, S_N gives $A$ and the folded
response to a few per cent on these problems; the remaining error is the cell size (first
order). Real use adds multigroup data error (resonance windows, the response's energy
structure), anisotropic scattering, and thin skins that need tets.

### 17.2 What the code does (`ordinates.phantom`, the suite's Phantom mode)

**Flows by direction.** `Problem(directions=True)` keeps, from each group's final sweep
(the one with the converged source), every direction's flows through the grid's six
faces,

$$
L_{g,n}=\sum_{f}\int_f(\Omega_n\cdot\mathbf n_f)^+\,\psi_{g,n}\,dA ,
$$

unweighted, so $\sum_n w_nL_{g,n}$ is the group's leakage in the balance (checked to
round-off). `leakage_by_direction(solution)` returns $L$.

**The body's response function.** The adjoint source is the target response $r_g$ per
cm³ in the target cells (as for a forward detector response, $\langle r,\phi\rangle$). The
solver emits it isotropically, $r/4\pi$ per steradian, and works with the
direction-reversed flux $\tilde\psi(\Omega)=\psi^\dagger(-\Omega)/4\pi$ in that normalisation; so a
plane wave travelling along $-\Omega_n$ has

$$
A_g(-\Omega_n)=4\pi\,L_{g,n},\qquad
\bar A_g=\frac{1}{4\pi}\sum_nw_n\,A_g(-\Omega_n).
$$

*Check (discrete reciprocity).* An isotropic incoming flux $\psi_b$ on every face of the
body's grid is a uniform isotropic field; the forward response is then
$4\pi\sum_g\psi_{b,g}\bar A_g$. The step-characteristic sweep is reciprocal: forward and
plain adjoint agree to the solver tolerance (509.07 both, `tests/test_phantom.py`).

**First-collision split** (the default). The target's uncollided adjoint across empty
spaces in the body is where a plain S_N solve smears (ray effects, numerical diffusion):
it is traced instead,

$$
A^{unc}_g(\Omega)=\sum_{c\in\text{target}}\ \sum_{k=1}^{K^3}\frac{V_c}{K^3}\,r_{g,c}\,
\exp\!\big(-\tau_g(\mathbf p_{c,k}\to\text{boundary, along }-\Omega)\big)
$$

($K^3$ midpoints per target voxel, $K=4$; exact up to that midpoint rule, for any
direction, the target's self-shielding included), and the collided part comes from an
adjoint solve with the first-collision source of $P\le64$ points standing for the target
(each carrying $r\,V$ of the target cells it stands for), read by direction as above:
$A=A^{unc}+4\pi L^{coll}$. Off the ordinates, `along(u)` traces $A^{unc}(u)$ and
interpolates the collided part between the four nearest directions (inverse-angle
weights). Measured on the reciprocity check's box as the voxels halve
($h=2,1,0.5$ cm): plain 509 / 484 / 471, split 487 / 471 / 464, both towards ≈ 458; the
split is the closer one at every size.

**The body from its deck** (`runs.deterministic.build_body`): a voxel mesh fitted around
its cells with material (`material_box`), $N$ voxels across the longest side, $s^3$
sample points per voxel as for any deck; places in no cell or in importance-0 cells are
vacuum (the body sits in nothing); the problem's groups and particles (its
$\bar A$ must share the problem's group bounds: checked); its target is an F4 of its deck,
the F4's cells the target, its DE / DF (collapsed as §16) the response $r$.

**The problem's side.** The placement region $\mathcal R$ is the voxels whose majority
cell is one of the picked cells (none picked: every voxel in a live cell). Each body $b$
is a mesh tally over $\mathcal R$ with response $\bar A_b$ (`region_tally`), and FW-CADIS
makes every voxel of every body its own tally:

$$
q^\dagger_g(\mathbf r)=\sum_b\frac{\bar A_{b,g}}{\bar R_b(\mathbf r)}\ \ (\mathbf r\in\mathcal R),\qquad
\bar R_b(\mathbf r)=\sum_g\bar A_{b,g}\,\phi_g(\mathbf r),
$$

$\phi$ the forward flux with its uncollided part; the windows and biased source then as
§10. $\bar R_b$ is also what the tab maps: the body's response if it were at $\mathbf r$, any
orientation, per source particle.

**Provenance.** Each body's file, the SHA-1 of the text solved (12 hex digits) and, when
the deck has a History, the revision it is (`r3`) or was changed from (`r3 + changes`).

**Not done.** A fixed orientation (an anisotropic adjoint source, and an angular tally
MCNP's FMESH can't make); tet meshes for the body (the flows by direction are a grid's);
the phantom solve on a cluster (its bodies' solves come first, here); the lateral
coupling of §17 for a body comparable in size to the field's gradients.
