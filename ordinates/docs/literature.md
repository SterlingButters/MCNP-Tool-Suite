# Methods and sources

What was read, what was taken from it, and where this package does something different.

## Codes this follows

**Denovo and ADVANTG** (Evans, Stafford, Slattery & Clarno, *Nucl. Technol.* 171, 2010;
Mosher et al., *ADVANTG — An Automated Variance Reduction Parameter Generator*,
ORNL/TM-2013/416 Rev. 1, 2015). The reference for S_N-driven weight windows. Taken from
them:

- defaults that suit variance reduction rather than accuracy: step characteristics, a
  quadruple-range 4×4 set per octant, P3 (P1 with a 2×2 set for scattering-dominated
  neutron problems), GMRES within groups with 20 vectors, tolerance 1e-3 with
  Gauss–Seidel over groups;
- "the use of the diamond difference technique is generally discouraged": negative
  fluxes make negative importances;
- upscatter folded into self-scatter by default (`MGXS.no_upscatter`), fission treated as
  capture in fixed-source runs (`solve(..., fission=False)`); here fission is on by
  default and solved with the block Krylov iteration;
- point sources always get an analytic first-collision source;
- the CADIS equations as ADVANTG writes them: `w_low = 2/(1+r) · R/φ⁺`, `q̂ = q φ⁺/R`,
  and the FW-CADIS weightings (per cell for mesh tallies, per tally for regions, by
  energy-integrated response or per group);
- how ADVANTG biases a source: SB cards for the distributions already on the SDEF card,
  each bin's biased probability being its true probability times the average importance
  over it (`mcnpio.bias_bins`, `bias_energy`).

Different here: ADVANTG ships multigroup libraries (27n19g, 200n47g, BUGLE-96 ...); this
package collapses its own from ACE. ADVANTG traces rays through the MCNP geometry to mix
materials on the mesh; that step belongs to the suite and is not in this package.

**Attila / unstructured S_N** (Wareing, McGhee, Morel & Pautz, "Discontinuous finite
element S_N methods on three-dimensional unstructured grids", *Nucl. Sci. Eng.* 138,
2001). Linear discontinuous Galerkin on tets with upwinding, and mass lumping for
robustness in thick cells: the `ld` and `lumped` schemes. The local 4×4 system is
`(Ω·A_i)/12` (the gradient term), `(Ω·A_f)/12 (1+δ_ij)` on outflow faces, `σV/20 (1+δ_ij)`
for collisions.

Sweep order: a topological sort of the upwind graph. Edelsbrunner's acyclicity theorem
("An acyclicity theorem for cell complexes in d dimension", *Combinatorica* 10, 1990)
says a Delaunay triangulation has no cycles from any viewpoint, which is why none appear
on tetforge-style meshes until smoothing moves points. Cycles are broken by lagging one
face's flux.

## Iteration

**Krylov methods for S_N** (Warsa, Wareing & Morel, "Krylov iterative methods and the
degraded effectiveness of diffusion synthetic acceleration in multidimensional S_N
calculations in problems with material discontinuities", *Nucl. Sci. Eng.* 147, 2004;
Adams & Larsen, "Fast iterative methods for discrete-ordinates particle transport
calculations", *Prog. Nucl. Energy* 40, 2002). The sweep-preconditioned form
`(I − D L⁻¹ M S) φ = D L⁻¹ q`: source iteration is Richardson on it, GMRES converges in a
number of sweeps nearly independent of the scattering ratio. Requires a linear sweep,
which is why the diamond-difference fixup and lagged faces switch the solver to source
iteration.

**Multigroup Krylov** (Evans et al. 2010). One Krylov
iteration over all the groups coupled by upscatter or fission instead of Gauss–Seidel
passes. Here each group is scaled by the norm of its right-hand side first; without that
the single residual under-resolved thermal groups behind a shield (7.6 % response error
at 1e-5 in the example, 0.4 % at 1e-4 with scaling).

**Diffusion synthetic acceleration** (Alcouffe, "Diffusion synthetic acceleration
methods for the diamond-differenced discrete-ordinates equations", *Nucl. Sci. Eng.* 64,
1977; Larsen, "Unconditionally stable diffusion-synthetic acceleration methods for the
slab geometry discrete ordinates equations. Part I: Theory", *Nucl. Sci. Eng.* 82, 1982).
The error left by a sweep is estimated by a diffusion equation and added back. Stability
needs the diffusion discretisation to be consistent with the transport scheme; Warsa et
al. (2004) show that even a consistent DSA degrades across material discontinuities in
3-D, and that using DSA as the *preconditioner* of a Krylov solver keeps it robust. Here
the diffusion operator is cell-centred (two-point fluxes, Marshak vacuum), not the
consistent one, and the scheme's numerical diffusion is added to `D` instead: `h/4` for
the step scheme, `(h/4)(coth τ − 1/τ)` for the step characteristic. Without it source
iteration + DSA diverged in cells a few mean free paths thick; with it it is stable on
grids with SC and step (487 → 21 sweeps at c = 0.999). With diamond difference and on
tets it is still inconsistent: the solver detects divergence under source iteration and
switches it off; as a Krylov preconditioner it is safe (DD: 65 → 38 sweeps). The
consistent alternative for tets is the modified interior-penalty form (Wang & Ragusa,
*Nucl. Sci. Eng.* 2010), not done.

**Transport synthetic acceleration** (Ramone, Adams & Nowak, "A transport synthetic
acceleration method for transport iterations", *Nucl. Sci. Eng.* 125, 1997). The error
equation is solved by transport again, cheaply: S2, a fixed number of sweeps, and a
fraction β of the scattering removed from both sides to keep the low-order iteration
convergent as c → 1. Consistent by construction with the same cell scheme, so it works
on tets where DSA does not (tets, very thick: 59 → 41 sweeps).

**Two-grid acceleration of upscatter** (Adams & Morel, "A two-grid acceleration scheme
for the multigroup S_N equations with neutron upscattering", *Nucl. Sci. Eng.* 115,
1993). Gauss–Seidel over thermal groups converges slowly because the error settles into
one energy shape; one diffusion solve per pass for its amplitude removes it (8 groups with
upscatter: 169 passes → 9). Tested here against the alternative of one block Krylov
solve (464 sweeps vs 389 for two-grid Gauss–Seidel on that problem).

## Spatial schemes on grids

**Step characteristics** (Lathrop, "Spatial differencing of the transport equation:
positivity vs. accuracy", *J. Comput. Phys.* 4, 1969). The 3-D formulas here are derived
from one observation: with `u` the distance back along the ray and `a, b, c` the
distances to cross the cell in each direction, the fraction of the cell farther than `u`
from every incoming face is `P(u) = (1−u/a)(1−u/b)(1−u/c)` up to `m = min(a,b,c)`. The
cell average and face averages are then integrals of `exp(−σu)` against `P`, its factors
and `−P′`, evaluated in closed form (a series below τ = 0.7). Conservation holds
identically; tested to 1e-12.

Diamond difference and step are there for comparison and for second-order accuracy in
thin cells.

## Quadratures

- **Level symmetric LQ_N** (Lewis & Miller, *Computational Methods of Neutron Transport*,
  1984, Table 4-1). Only the first cosine is tabulated here; the weights are solved from
  the level-weight conditions and reproduce the textbook values (S8: 0.1209877,
  0.0907407, 0.0925926).
- **Quadruple range** (Abu-Shumays, "Angular quadratures for improved transport
  computations", *Transp. Theory Stat. Phys.* 30, 2001; its use in shielding: *Nucl.
  Technol.* article 9220). Each octant is integrated on its own. The `octant_range` set
  here is a Gauss product in the polar *angle* and azimuth over the octant, which gives
  spectrally accurate half-range currents; it is the idea, not Abu-Shumays' tables.
- **T_N** (Thurgood, Pollard & Becker, "The T_N quadrature set for the discrete ordinates
  method", *J. Heat Transfer* 117, 1995). Positive weights at any order.
- **Lebedev** sets from scipy.
- Sets that do not integrate the harmonics exactly would let anisotropic scattering
  create or lose particles; the moment-to-discrete operator has that mean removed, so
  balance holds for every set.

Not implemented: LDFE quadratures (Jarrell & Adams), Galerkin quadrature.

## CADIS

Wagner & Haghighat, "Automated variance reduction of Monte Carlo shielding calculations
using the discrete ordinates adjoint function", *Nucl. Sci. Eng.* 128, 1998. Wagner,
Peplow & Mosher, "FW-CADIS method for enabling high-efficiency Monte Carlo calculations of
global and regional responses", *Nucl. Sci. Eng.* 176, 2014.

A check worth remembering: under FW-CADIS the target weights follow the *forward* flux
(particle density = flux / weight is what gets evened out), not its inverse.

## First-collision source

Alcouffe, O'Dell & Brinkley, "A first-collision source method that satisfies discrete S_N
transport balance", *Nucl. Sci. Eng.* 105, 1990. Here: path lengths by material from the
point to each cell centre (cells within three diagonals are averaged over 27 points, the
source's own cell over the equal-volume sphere), then `σ_s,l φ_u Y_lm(Ω̂)` as source
moments.

## Multigroup data from ACE

Format: Conlin & Romano, *A Compact ENDF (ACE) Format Specification*, LA-UR-19-29016, and
the MCNP manual's data appendices. Method: MacFarlane et al., *The NJOY Nuclear Data
Processing System* (GROUPR chapter) for what a transfer matrix is; the numerics are this
package's own:

- incident energies: each group is cut into pieces equal in lethargy plus fine ones just
  above its lower bound, where a heavy nucleus scatters out; each reaction is evaluated at
  its rate-weighted mean energy in the piece (which sits above a threshold inside it);
- two-body reactions: `E′ = a + b μ_cm` is linear, so group bounds become CM cosines and
  each destination group is one 8-point Gauss integral;
- laws 4, 44 (Kalbach–Mann), 61: tabulated spectra, mixed linearly between incident
  energies (no unit-base interpolation), moved to the lab frame when given in the CM;
  laws 7, 9, 11, 66 from their formulas; anything else is reported and replaced by an
  evaporation shape;
- default weighting: Maxwellian at the table's temperature below 4 kT, 1/E, fission
  spectrum above 0.82 MeV. Without the Maxwellian the thermal group of a 1/v absorber
  came out ten times too large.

**Resonance self-shielding.** The narrow-resonance flux `W(E)/Σ_t(E)` and the background
cross section are the Bondarenko picture (Bondarenko et al., *Group Constants for
Nuclear Reactor Calculations*, 1964); here the flux is formed point by point with the
real cross sections of the other nuclides instead of tabulated self-shielding factors,
which also shields overlapping resonances. Lumps use the rational (Wigner/Bell)
approximation to the escape probability with the Dancoff correction (Bell & Glasstone,
*Nuclear Reactor Theory*, 1970; Stamm'ler & Abbate, *Methods of Steady-State Reactor
Physics in Nuclear Design*, 1983). Checked against Hellstrand's correlation for the
resonance integral of uranium metal rods (*J. Appl. Phys.* 28, 1957), 2.95 + 25.8 √(S/M)
b: a 1 cm rod gives 16.7 b against 14.8, a 0.1 mm foil 114 b against about 121, bulk
metal 11.0 b, infinite dilution 277.5 b. The narrow-resonance assumption overstates the
shielding of the wide low-energy resonances, which shows in the rod. Unresolved range:
probability tables (Levitt, "The probability table method for treating unresolved
neutron resonances in Monte Carlo calculations", *Nucl. Sci. Eng.* 49, 1972), bands
weighted by `1/(σ_t,k + σ_0)`.

**Thermal scattering.** Free gas: the kernel for constant σ off a Maxwellian gas
(Wigner & Wilkins, AECD-2275, 1944, for A = 1; the general-A form as in Bell & Glasstone
§7), written with `erfcx` so it does not overflow for E ≫ kT. It satisfies detailed
balance to 3e-5 and relaxes to a Maxwellian within 0.7 %. Bound atoms: S(α,β) ACE tables
(MacFarlane, NJOY THERMR and ACER) — inelastic with equally likely or skewed discrete
energies, or a continuous spectrum; coherent elastic Bragg edges; incoherent elastic.
Hydrogen in water at 0.0253 eV: inelastic σ 51.7 b, mean cosine 0.18 rising to 0.57 at
1 eV.

Photon tables: both layouts are read (the classic 21/55-point form-factor grids of
mcplib, and eprdata's, which store their own grids).

Tables for testing came from ACEtk's public test resources (He-3, U-235, U-238; H, C, Mg
photons). No hydrogen, oxygen or iron neutron table was available here, so the collapse
has not been compared against a moderator benchmark yet.

## MCNP cards

MCNP 6.3.2 manual, §5.8.1–5.8.5 (SDEF, SI, SP, SB, DS) and §5.12.3 (WWP). Two rules that
shaped `mesh_source`: "only one level of dependence is allowed", and no position variable
may depend on POS. A voxel is therefore picked as a transformation (`TR=Dn`), the position
is uniform in one box, and the energy depends on the transformation (`ERG=FTR=Dm`).

## The forward mode

The tallies follow MCNP's definitions (MCNP 6.3 manual, §5.9: F1, F2, F4, F5, FMESH,
E and FM cards) so that forward answers can be laid next to MCNP's. The point detector is
the deterministic form of MCNP's next-event estimator (F5): the converged
emission density of every cell is sent to the detector along the straight line, with the
same exact kernel the first-collision source uses. This avoids the ray effects that
spoil reading the S_N flux at a point.

Accuracy is checked against an analog multigroup Monte Carlo written for the purpose
(`tests/mc_reference.py`), on the same cross sections, so the comparison measures only
the deterministic discretisation (see `notes.md` for the table). The step-characteristic
scheme is first order: Richardson extrapolation over two cell sizes is offered and
brought every tally to within 3 % of the Monte Carlo.
