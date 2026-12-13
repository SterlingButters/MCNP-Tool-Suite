# ordinates

Discrete ordinates (S_N) transport on regular grids and tetrahedral meshes, with its own
multigroup cross sections collapsed from continuous-energy ACE tables. Two modes on the
same problem description (sources and tallies in MCNP's terms):

- **forward**: the tallies themselves, per source particle (F1, F2, F4, F5, FMESH with
  energy bins and multipliers): a deterministic stand-in for the Monte Carlo run;
- **weight windows**: an adjoint solve turned into CADIS / FW-CADIS weight windows and a
  biased source for the real MCNP run.

Pure Python: numpy, scipy, numba. A sibling of `tetforge`, `mcnpviz` and the MCNP suite;
it does not depend on them.

![worked example](docs/heu_he3.png)

## What is in it

| module | what it does |
|---|---|
| `quadrature` | level symmetric S2–S16, Gauss–Chebyshev product, octant-range product (the quadruple-range idea), triangular T_N, Lebedev; real spherical harmonics |
| `grid` | Cartesian grids; step-characteristic (default), diamond-difference and step sweeps; vacuum, isotropic-inflow and reflecting boundaries |
| `tets` | tet meshes; linear discontinuous Galerkin (default), lumped, and step sweeps; sweep ordering with cycle breaking |
| `solver` | multigroup fixed-source solve, forward or adjoint; source iteration, GMRES, BiCGSTAB, LGMRES, GCROT(m,k), TFQMR; Gauss–Seidel or one Krylov solve over the coupled groups; balance tables |
| `fcs`, `tetfcs` | analytic first-collision source for point sources and point detectors, on grids and on tet meshes (lines followed tet to tet, across gaps; linear per tet) |
| `cadis` | response, weight-window bounds, biased source; FW-CADIS adjoint sources; tet solutions onto a window grid; energy bins coarsened where importance is alike |
| `secondary` | coupled n-γ problems: the neutron importance that goes through photons, where a response's photons are born (cells, materials, nuclide reactions, parent energy), PIKMT weights from it |
| `phantom` | a body that is not in the problem (a vehicle, a shield): its response per unit fluence by direction from one adjoint solve of the body alone (flows by direction; uncollided part traced), averaged over orientations; FW-CADIS windows that converge what would get into it anywhere in a region; the map of its would-be response (docs/math.md §17) |
| `mcnpio` | WWINP file, WWP card, SB cards for energy and for existing distributions, a mesh source biased in space and energy |
| `ace`, `collapse`, `library` | read ACE tables and xsdir; collapse neutron and photon tables to any group structure; resonance self-shielding (mixture or lump), unresolved-resonance probability tables, free-gas and S(α,β) thermal scattering; reaction and heating responses; mix materials by atom density; coupled neutron-photon sets |
| `accel` | DSA, TSA and two-grid (upscatter) acceleration, as Krylov preconditioners or source-iteration corrections |
| `tally`, `modes` | sources (point, volume, boundary; line, Watt, Maxwell, histogram, tabulated spectra) and tallies; `forward`, `forward_extrapolated`, `weight_windows` |
| `options` | every choice with a label, a default and a hint, plus presets per mode: what a GUI builds its controls from |

## Quick start

```python
import numpy as np, ordinates as od

# cross sections from your own ACE data
lib = od.Library(xsdir="/path/to/xsdir", cache="~/.cache/ordinates")
lib.groups(neutron=od.neutron_groups(30, thermal_groups=6), pn=3)  # photon=od.photon_groups(18) for n-gamma
water = lib.material("water", {"1001.80c": 2, "8016.80c": 1}, density=-1.0,
                     sab={"1001.80c": "h-h2o.40t"})
steel = lib.material("steel", {"26056.80c": 1.0}, density=-7.9)
xs = lib.build([water, steel])

grid = od.Grid(x, y, z, mat)                         # a material number per cell, x fastest
src = [od.point_source((10, 50, 50), od.watt_spectrum(xs))]
tallies = [od.cell_flux("detector", od.box(grid, (80, 45, 45), (90, 55, 55))),
           od.point_flux("dose point", (95, 50, 50), response=dose_per_group),
           od.surface_current("exit", "x", 100)]

# forward: the tallies, per source particle, with an error estimate
f = od.forward_extrapolated(grid, xs, src, tallies, quad="qr4x4", accel="dsa")
print(f.table())

# weight windows for the real run
w = od.weight_windows(grid, xs, src, tallies[:1])     # CADIS; several tallies -> FW-CADIS
w.write("wwinp")
print(od.mcnpio.wwp_card("n", 5.0))
```

`dose_per_group = od.collapse_response(E, factors, xs.bounds)` turns DE/DF points into
group values; `lib.response("10010.80c", 103, material) * atom_density` is an FM
reaction. Lower level: `od.solve(od.Problem(...), adjoint=True)`, `od.cadis(...)`,
`od.mcnpio.mesh_source(...)`.

A body that could be anywhere (docs/math.md §17): its response function on its own grid,
then windows for the problem that converge what would get into it.

```python
from ordinates import phantom
rf = phantom.response_function(body_grid, body_xs, target_mask, dose_per_group, quad="qr8x8")
rf.isotropic()                      # (G,) response per unit fluence, any orientation
rf.along((1, 0, 0))                 # (G,) for a plane wave along +x
w = phantom.windows(grid, xs, src, region_mask, [rf], quad="qr4x4")
w.write("wwinp")
R = phantom.map_estimate(w.forward.solution, rf.isotropic(), region_mask)
```

A tet mesh works the same way: `od.TetMesh(points, tets, mat)` (tetforge's `mesh.points`,
`mesh.tets` and region numbers) in place of the grid, with `grid=window_grid` for the
weight windows (MCNP's WWINP is rectangular).

Every option and its hint: `print(od.options.describe())`; `od.options.preset("forward")`.

`examples/heu_he3.py` is the picture above, start to finish, with real tables;
`examples/forward_vs_monte_carlo.py` the comparison below.

## The methods, briefly

- **Equation solved.** For each group, `(I − D L⁻¹ M S) φ = D L⁻¹ q` for the flux moments:
  `L⁻¹` is one sweep, `M`/`D` go between moments and directions, `S` is within-group
  scattering. Source iteration is Richardson's method on it; the Krylov solvers use the
  same sweep as their matrix-vector product and need far fewer of them when scattering
  dominates. Groups coupled from below (upscatter, fission) are either swept by
  Gauss–Seidel or solved together by one Krylov iteration, each group scaled by its own
  right-hand side so weak groups are resolved too.
- **Adjoint.** `ψ⁺(Ω)` at `−Ω` obeys the forward equation with the transfer matrix
  transposed, so the same sweeps solve it, bottom group first; odd moments change sign at
  the end. `⟨detector, φ⟩ = ⟨source, φ⁺⟩` holds to the iteration tolerance.
- **Grid cells.** Step characteristic: flat source in the cell, flat flux on each
  incoming face, streaming integrated exactly along the direction. Positive and linear,
  so it works under GMRES and never hands CADIS a negative importance. The 3-D
  coefficients are integrals of `exp(−σu)` against `P(u) = (1−u/a)(1−u/b)(1−u/c)`, the
  fraction of the cell more than `u` from every incoming face.
- **Tet cells.** Linear discontinuous finite elements with upwind fluxes, four unknowns
  per tet. Tets are swept in flow order per direction; a Delaunay mesh has no cycles, a
  smoothed one may have a few and each is broken by lagging one face.
- **Balance.** Every scheme conserves particles cell by cell, so each solve reports
  source + in-scatter = removal + leakage per group and source + fission = absorption +
  leakage overall; the residual is the iteration error.
- **Point sources.** The uncollided flux is traced analytically and the S_N solve gets its
  first-collision source, which removes the ray effects of a point source. On tets the
  lines are followed tet to tet (and across vacuum where the mesh is concave or in
  pieces), and the source is linear in each tet like the LD flux.
- **CADIS.** `R = ⟨q, φ⁺⟩`, target weight `R/φ⁺`, lower bound `2/(1+ratio)` of it, biased
  source `q φ⁺/R`; particles are born at their window's target weight. FW-CADIS weights
  the adjoint source by the inverse of a forward estimate of each tally.
- **Cross sections.** Group constants are flux-weighted on the table's own energy grid.
  The transfer matrices come from the tables' secondary distributions: exact two-body
  kinematics for elastic and discrete-level scattering (group bounds map to CM cosines, so
  hydrogen and uranium are both exact), tabulated and formula spectra for continuum
  reactions, multiplicities, fission ν and χ, photon production, and for photons
  Klein–Nishina with the scattering function, coherent form factors, and pair production.

- **Forward tallies.** Cell and mesh tallies from the cell fluxes; surface tallies from
  the face fluxes the sweep computes on a grid plane; the point detector by sending each
  cell's converged emission density to the point along the straight line (a deterministic
  next-event estimator, free of ray effects at the detector).
- **Acceleration.** DSA (cell-centred diffusion with the scheme's numerical diffusion
  added), TSA (S2 sweeps), two-grid for upscatter Gauss–Seidel; any of them with any
  solver, with a divergence guard for the combinations that are not stable.

`docs/math.md` has every equation; `docs/literature.md` the sources and the reasons for
each choice; `docs/notes.md` the state and the measured numbers.

## How it was checked

`pytest tests` runs 88 tests in about a minute (three need U-235/U-238 or water thermal
tables: set `ORDINATES_ACE_DIR`). Among them:

| check | result |
|---|---|
| step-characteristic cell: balance and positivity over 3,000 random cells | residual < 1e-12, never negative |
| infinite medium, 3 groups with upscatter and fission, every solver | matches the matrix solution to 1e-8 |
| balance: grid (six solvers × three schemes), tets (three schemes), every accelerator | residual < 1e-7 of the source |
| forward vs adjoint response (upscatter, fission, P1, random materials; grid and tets) | equal to 1e-6 |
| forward tallies (F1, F2, F4, F5) vs an independent Monte Carlo, two groups with upscatter | within 4 % (1 cm cells); within 3 % extrapolated |
| uncollided first collisions, point source at a cell centre, face or corner | 1 − P_esc to 0.2 % (grid), 2e-5 (tets, also on the mesh boundary) |
| point source and detector on 2 cm tets vs Monte Carlo (qr4x4, two groups) | 1.4 % / 3.5 % (spread over its tet: 35 % / 48 %) |
| DSA / TSA / two-grid on thick scattering problems | 487 → 21 sweeps (SI+DSA), 169 → 9 passes (two-grid) |
| U-238 resonance integral: dilute, bulk, 1 cm rod, 0.1 mm foil | 277.5, 11.0, 16.7, 114 b (Hellstrand: 14.8, ≈121) |
| free-gas kernel | detailed balance 3e-5, Maxwellian equilibrium 0.7 % |
| He-3 heating at thermal energies | 0.764 MeV per (n,p) |
| two-body kinematics vs brute force, A = 1, 12, 236 | 2e-5; mean cosine 2/(3A) |
| WWINP file | read back by mcnpviz to file precision |

## Limits to know about

- **Forward accuracy** is the discretisation's: the default step-characteristic cell is
  first order (5–15 % high with cells of a mean free path); use `forward_extrapolated`,
  or diamond difference on fine meshes. Multigroup and P_N errors come on top.
- **Cross sections**: narrow-resonance self-shielding only (no wide-resonance or
  intermediate treatment, one flat flux per lump); prompt fission spectrum with total ν;
  no fluorescence or bremsstrahlung; photon heating assumes electrons stop where made;
  mixed coherent/incoherent thermal elastic uses the coherent part.
- **Tets**: no mirrors, no surface tallies, DSA is cell-centred (use TSA or a Krylov
  solver).
- **Card forms.** The WWINP file is read back by mcnpviz; the SDEF/SB forms follow the
  MCNP 6.3 manual but have not been run through MCNP here.
- **Not benchmarked against MCNP yet** on real moderators (no H/O/Fe neutron tables in
  the sandbox): the first job with a full xsdir.
