# ordinates — working notes

Status and decisions for the S_N package (`MCNP Tool Suite/ordinates`). Equations are in
`math.md`, sources in `literature.md`, usage in the README.

## State (2026-11-15)

- Forward mode: sources and MCNP-style tallies (F1, F2, F4, F5, FMESH, E bins, FM/DE-DF
  multipliers, heating), per source particle, `forward` / `forward_extrapolated`;
  weight-window mode: `weight_windows` (CADIS for one tally, FW-CADIS for several or a
  mesh tally) writing WWINP. Same sources/tallies for both.
- Accelerators: DSA, TSA, two-grid; any with any solver; registry of options with hints
  and per-mode presets (`options.OPTIONS`, `PRESETS`, `TALLIES`, `RESPONSES`) for the GUI.
- Cross sections: self-shielding "none" / "mixture" (point-wise NR) / lumps (escape
  cross section, Dancoff, Bell); URR probability tables; free gas; S(α,β); reaction and
  heating responses per nuclide (`Library.response`), material heating and density on
  the MGXS.
- Coupled n-γ (2026-11-19): `secondary` (via-photon importance, birth contributons,
  breakdown by reaction, PIKMT weights); window energy bins coarsened by importance.
- 93 tests (`pytest tests`; some need `ORDINATES_ACE_DIR` with 92235.710nc, 92238.69c,
  h-h2o.40t). Examples: `heu_he3.py`, `forward_vs_monte_carlo.py`.
- User decisions: collapse our own multigroup data from ACE; Plotly; every accelerator
  selectable with its hint in the GUI; a forward mode that stands in for MCNP while CADIS
  stays for the weight windows; all the math in a markdown document (`math.md`).

## Forward mode vs Monte Carlo

`examples/forward_vs_monte_carlo.py`, 4e7 histories of the analog multigroup Monte Carlo
in `tests/mc_reference.py`: 20 cm cube, Σ_t 0.25 / 0.4 per cm (fast / thermal, with
upscatter), a 2 cm slab of 0.6 / 1.2, fast point source 9 cm from the tallies, qr4x4.
Differences from Monte Carlo (fast / thermal group):

| tally | SC 1 cm | DD 1 cm | SC 0.5 cm | DD 0.5 cm | SC extrapolated |
|---|---|---|---|---|---|
| F4 box | +5.6 / +11.5 % | −0.1 / −9.5 % | +3.0 / +4.6 % | +1.7 / −2.2 % | +0.3 / −2.2 % |
| F1 window | +4.1 / +13.8 % | −2.6 / −12.6 % | +1.2 / +5.3 % | −1.4 / −3.8 % | −1.7 / −3.3 % |
| F2 window | +7.5 / +15.5 % | −20 / −18 % | +3.0 / +6.4 % | −0.4 / −2.1 % | −1.5 / −2.7 % |
| F5 point | +3.3 / +12.2 % | +3.2 / +1.8 % | +1.0 / +5.5 % | −0.7 / −0.8 % | −1.4 / −1.2 % |

(MC errors 0.2–0.4 %, F5 1.1 %.) SC is high and first order, DD low on coarse meshes and
poor on faces; extrapolated SC is within 3.3 % everywhere. Hence the forward preset
extrapolates. In the single-material case (no slab) SC at 1 cm is already within 3 %.

Found on the way: the cell average of the uncollided flux near a point source sitting on
a cell face was 5 % off (27-point sampling of a 1/r² singularity); now cells near the
point are integrated by tracing rays from it, exact for any position.

The adjoint estimate of a point detector is first order too (4 % at 1 cm, 2 % at 0.5 cm,
vs the forward F5's 0.6 %): fine for windows; use the forward mode for the number.

## Accelerators (measured)

Grid SC, thick box c = 0.999: SI 487 sweeps, SI+DSA 21, GMRES 47, GMRES+DSA 14,
BiCGSTAB+DSA 13, GMRES+TSA 30 (+58 S2 sweeps). DD: GMRES 65 → 38 with DSA; SI+DSA
diverges (guarded). Tets LD, very thick: GMRES 59, +DSA 55, +TSA 41; SI+DSA diverges
(guarded). Upscatter, 8 groups: GS 169 passes / 7056 sweeps, GS + two-grid 9 / 389,
block Krylov 464.

## Decisions worth keeping

- Flux arrays `[G, moments, unknowns]`; meshes expose `prepare`, `sweep`, `weights`,
  `cell_average`. Groups high → low; the adjoint transposes and reverses.
- SC default on grids (positive and linear). DD with fixup is non-linear → SI only.
- Surface tallies come from the sweep itself (`Grid.plane_setup`), recorded on each
  group's last sweep (the one with the converged source); grid node planes only.
- Point tallies: emission density × the unit point-source uncollided kernel from the
  detector (same code as the first-collision source), plus the direct term.
- DSA's diffusion coefficient carries the scheme's numerical diffusion; otherwise SI+DSA
  diverges in thick cells. Divergence guards switch an accelerator off after four growing
  iterations and say so in `notes`.
- Block Krylov over coupled groups: each group scaled by ‖b_g‖, rtol/√(groups).
- Self-shielding background is built point-wise from the other nuclides' cross sections
  (overlapping resonances shield each other); lumps add Σ_e.
- Collapse cache key includes a version number (now 5: photon production kept per
  reaction, `Micro.production_by`, for the secondary-photon breakdown and PIKMT).
- Secondary photons (2026-11-19, user: ADVANTG's windows didn't seem to account for
  regions that are good at making photons that count): the coupled adjoint already
  carries photon importance into the neutron groups (n→γ block transposed); what was
  missing was seeing it and using it. `secondary`: direct vs via-photon split, birth
  contributons (= the forward photon tally exactly on the same mesh), by reaction,
  PIKMT weights. Window bins coarsened by importance (`cadis.coarsen`). No literature
  found on adjoint-driven PIKMT; PWT / SPABI not used (ignored with photon windows /
  duplicate them). Not run through MCNP here.
- MCNP voxel sources: `TR=Dn` + `ERG=FTR=Dm` (one level of dependence, nothing on POS).

## Phantom shields (2026-12-12)

User's request: converge, in a run without a shield, the parts of the spectrum that would
contribute most to a response behind a shield that could be *anywhere* (not a thin
attenuator: buildup included). Method in `math.md` §17: the shield is a response of the
unshielded field. A 1-D slab adjoint gives $T(E,\mu)$; averaging orientations gives the
energy response $\bar T(E)=\tfrac12\int\mu T\,d\mu$; FW-CADIS on $\bar T\phi$ per voxel.
Validated in `examples/phantom_shield` (numbers in §17): exact in a laterally uniform
field; ranking of incident energies and angles matches a real shield; FOM ×30 over flux
FW-CADIS and ×2900 over analog behind a wall in a thermal room. As a dose estimate it is
high where the field peaks within a few mean free paths (up to ×1.75 for 10 cm steel 2 cm
from the source block): the lateral kernel would fix that. Edge-on finite shields are out
of reach of a slab template. Not yet in ordinates' API or the suite (needs the slab
adjoint's face flux per direction, $\bar T$ as DE/DF on an FMESH).

Two geometries (§17.1, user's next idea): free field from S_N + a vehicle's response
function $A(E,\Omega)$ from an adjoint S_N of the vehicle, folded. This is VCS / MASH's
decomposition (they used adjoint Monte Carlo for the vehicle). Measured: with the
uncollided parts exact on both sides (target ray-traced + first-collision source;
free-field rays rebuilt from the emission density), the vehicle's $A$ is within a few per
cent per direction (worst +13 % at 1 cm cells, first order) and the folded responses within
6 % (vehicle) and 4 % (free field). Plain S_N for the vehicle: up to 24 % on the fold.
Missing in the API: per-direction leakage of a solution, a volume first-collision source,
angular flux at a point by rays.

In the API now (2026-12-13, branch `phantom`): `Problem(directions=True)` /
`Solution.directional` (flows by direction from the final sweeps),
`ordinates.phantom` (`response_function` with the target's uncollided part traced and a
first-collision source from up to 64 target points, `ResponseFunction.isotropic / along`,
`region_tally`, `windows`, `map_estimate`), `mesh_flux(cells=...)` (a region of the
mesh; FW-CADIS makes each of its cells a tally), and the Phantom mode in `options`.
Math §17.2. Found on the way: the step-characteristic sweep is discretely reciprocal
(forward with isotropic inflow = 4π Ā from the plain adjoint, to the solver tolerance).
The suite's Phantom mode: phantoms are decks of a `phantoms/` library, built as bodies on
their own fitted mesh (`runs.deterministic.build_body`).

## Open items

1. **Suite hookup**: deck → grid materials, materials → `Library`, SDEF → `Source`,
   tallies → `Tally`; a Variance Reduction / Deterministic section built from
   `options` (mode, presets, hints) that shows forward tallies next to MCNP's and the
   windows in the plotter.
2. **Benchmarks with the user's xsdir**: water and concrete slabs, forward mode vs MCNP.
3. Run the SB / mesh-source cards through MCNP.
4. Tets: mirrors, MIP DSA (the first-collision source and ray-traced point tallies are
   in: `tetfcs.py`).
5. A second-order positive grid scheme (linear discontinuous or TWD) would remove the
   need for extrapolation.
6. Cylindrical window meshes.
7. PIKMT from the adjoint: a paired biased / unbiased MCNP run on a real shielding problem
   (figure of merit of the photon tally) — the suite writes the biased copy of the deck.
