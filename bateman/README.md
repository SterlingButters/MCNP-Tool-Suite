# bateman

Activation and decay calculations: the Bateman equations with neutron
reaction-rate terms in the transition matrix, solved with CRAM‑48. Outputs are
compositions, photon spectra (broadened or binned), dose rates, contributor
rankings traced back to the initial sample, and integrated decay/reaction
flows, each with a Plotly figure.

**Units:** times are seconds from the start of the irradiation history,
energies are eV, cross sections are barns and fluxes are n/cm²/s.

```python
import numpy as np
import bateman as bt

data = bt.OpenMCData()                  # decay/ folder (+ $OPENMC_CROSS_SECTIONS if set)
spectrum = bt.NeutronSpectrum.from_csv('examples/data/ut_austin_triga_89group.csv',
                                       lower='lower', upper='upper',
                                       value='number_fraction', energy_units='MeV')
problem = bt.Problem(data, spectrum)

history = [bt.Irradiate.pulse(fluence=1e13, width=0.012), bt.Decay(80 * 3600)]
times = np.geomspace(1e-3, 80 * 3600, 200)                # output times [s]
result = problem.run(bt.composition({'Mo': 1.0}), history, times)

result.plot_concentration('activity').show()
result.plot_spectrum().show()                              # one frame per time
result.plot_histogram(np.arange(50e3, 3e6, 50e3)).show()   # bin upper edges [eV]
result.plot_sankey().show()                                # flows integrated to the last time
```

`examples/demo.py` walks through every feature section by section (names,
composition, data backends, spectra, solving, compositions, photon lines,
broadened and binned spectra, dose, contributors and origins, Sankey flows,
overrides, pulse shapes, chain files, options) and writes each figure to
`examples/demo_output/`. It runs without a nuclear data library.
`examples/quickstart_manual.py` is a shorter version that writes every figure
to one HTML file. `examples/triga_mo_pulse.py` is the
TRIGA/Mo problem with ENDF/B‑VIII.0 data.

## Inputs

| Input | Form | Needed |
|---|---|---|
| **Nuclear data** | `OpenMCData(decay=<ENDF dir or chain.xml>, cross_sections=<cross_sections.xml>)`, `ManualData()`, or `Stack(a, b)` | always (cross sections only if irradiating) |
| **Initial composition** | `{nuclide: atoms}`; `bt.composition({'Mo': 1.0, 'Co59': 1e-3}, units='g')` converts g/kg/mol and expands natural elements | always |
| **History** | list of `Irradiate(duration, flux=...)`, `Irradiate.pulse(fluence, width)`, `Decay(duration)`; durations in s | always |
| **Output times** | array of times [s] from the start of the history; results are at exactly these times (past the end is allowed if the last step is a decay) | optional (default: log-spaced per step) |
| **Neutron spectrum** | `NeutronSpectrum(edges, values, energy_units, kind)`: group flux/fractions, dφ/dE or dφ/du; shape only | if cross sections are pointwise |
| **Per-step overrides** | `xs={nuc: {reaction: barns}}` or `rates={nuc: {reaction: 1/s per atom}}` (e.g. MCNP FM tallies) | optional |
| **Response** | `Response.from_xs('Tissue')`, `Response.from_xs('Pb')` / `from_xs(82)` from `photon_xs/`; `Response.from_file(path, kind='mu_en' / 'kerma_rad' / 'fluence')`; `Response.icrp116()` | for dose |
| **Options** | `Problem(cutoff, max_generations, short_lived, track_gas, fission_yield_energy, solver)` | optional |

Nuclides may be given as GNDS names (`'Tc99_m1'`), common spellings (`'Tc-99m'`)
or MCNP ZAIDs (`43499`, `'43499.80c'`). Reactions may be given as an MT number
or label (`102`, `'(n,gamma)'`, `'n,g'`).

## Outputs and plots

| Output (method on `Result`) | Returns | Figure |
|---|---|---|
| `times`, `atoms` (T×N), `atoms_by_origin` (T×N×K), `activity()`, `mass()`, `to_dataframe()` | arrays / DataFrame | `plot_concentration(quantity)`: every nuclide vs time |
| `state(t)`, `inventory(t)` | exact composition at any t | — |
| `photon_lines(t)` | DataFrame of lines (nuclide, energy_eV, rate, kind) | `plot_lines(t)` |
| `spectrum(times, fwhm)` | (times, E, photons/s/eV) broadened | `plot_spectrum(times)`: frames + slider |
| `histogram(upper_edges, times, quantity)` | (times, edges, values per bin) | `plot_histogram(upper_edges)`: frames + slider |
| `dose_rate(response, times, distance, by)` | total, per nuclide, or per initial constituent | `plot_dose_rate(response, by=)` |
| `contributors(t, quantity, energy)` | ranked nuclides, each with the initial constituents it came from | `plot_contributors(t, ...)` |
| `origins_of(t, quantity, energy, group)` | ranked initial constituents with initial mass and value per gram | (right panel of `plot_contributors`) |
| `flows(t)` | atoms transferred along every decay/reaction link from 0 to t | `plot_sankey(t)` |
| `network` | nuclides, matrices, `missing_decay`, `describe(nuc)` | — |

Notes on these outputs:

* **Histogram bins** are (previous edge, upper edge], like an MCNP E card, with
  the first bin starting at 0. Lines are binned exactly and continua are
  integrated over each bin.
* **`quantity`** is one of:
  * `'emission'` — photons/s
  * `'flux'` — photons/cm²/s at `distance` cm
  * `'dose'` — response-weighted, Σ S·R(E)/4πr² for a vacuum point source;
    with `distance=None` this is Σ S·R
* **`energy=(lo, hi)`** restricts contributors to that window, in eV.
* **Origin tracing is exact.** The equations are linear, so each initial nuclide
  is propagated as its own column (`atoms_by_origin`). Any output can then be
  split by what the sample started as: by nuclide, or with `group='element'`.
* **Sankey links** are ∫ λ·br·N dt (decay) and ∫ φσ̄·N dt (reaction) from 0
  to t. The integral is exact, from CRAM applied to the augmented system
  [[A, 0], [I, 0]].

## The equations

dN/dt = A N, where for irradiation step k

    A = D + R_k
    D[j,i] = λ_i · br(i→j)          D[i,i] = −λ_i
    R[p,t] = φ_k σ̄_t · f(t→p)       R[t,t] = −Σ φ_k σ̄_t

σ̄ is the flux-weighted one-group cross section for the step's spectrum. It is
an exact group integral of the pointwise (lin-lin) data, weighted flat or 1/E
within each group. Thermal-range data are extended below their first point as
1/v, and threshold reactions are zero below threshold.

Each step is solved exactly with CRAM‑48, N(t₀+Δt) = exp(A Δt) N(t₀). This is
accurate to ~1e‑15 for any mix of half-lives.

Time-dependent flux is a sequence of constant-flux steps; `bt.flux_profile(t, phi)`
turns a tabulated shape into steps that preserve fluence.

**Channels:**

* (n,γ), (n,2n), (n,3n), (n,p), (n,α), (n,np) and the other multi-particle
  channels (MT 11–45, 102–117, 152–158), plus fission.
* Isomeric branching comes from a depletion chain or from
  `ManualData.set_products`.
* Fission products come from chain or NFY yields.

**Short-lived nuclides:** `Problem(short_lived=60)` puts nuclides with
half-lives under 60 s in equilibrium with their parents. This uses an exact
Schur complement, A' = A_RR − A_RS A_SS⁻¹ A_SR, so it conserves atoms, routes
branching through short-lived chains correctly, and keeps their gamma lines.
CRAM does not need it; it only shrinks very large networks.

**Network pruning:**

* `cutoff` drops reaction paths that can carry less than that fraction of the
  initial atoms.
* `max_generations` caps how many successive reactions a path can have.
* Decay chains are always followed in full.
* Nuclides with no decay data are treated as stable and listed in
  `network.missing_decay`.

## Data folders

```
bateman/          the package
decay/            ENDF/B-VIII.0 decay sublibrary (dec-ZZZ_Xx_AAA.endf), read natively
photon_xs/        photon tables: Z.xs (elements 1-92) and Tissue.xs
```

`bt.OpenMCData()` uses `decay/` by default, and `bt.Response.from_xs(name)`
reads `photon_xs/`. Set `BATEMAN_DATA=/some/root` to use other copies; the
paths are in `bateman.paths`.

`photon_xs` columns are as follows. The last column is the fluence-to-kerma
factor, which the code converts to Gy·cm².

* **Element files** (`Z.xs`): E [MeV], coherent, incoherent, photoelectric,
  pair (nuclear), pair (electron), total with coherent, total without
  coherent, μen/ρ, and E·μen/ρ [rad·cm²].
* **`Tissue.xs`**: E [MeV], μ/ρ, μen/ρ, and E·μen/ρ [rad·cm²].

ENDF decay files are parsed by `bateman.endf` (no OpenMC needed), and the
parser matches `openmc.data.Decay` exactly on the files tested. OpenMC is only
needed for HDF5 neutron cross sections, NFY files and ICRP coefficients.
Without a neutron library, give one-group cross sections with `ManualData` or
per-step `xs=` / `rates=`.

## Data backends

| Backend | Supplies |
|---|---|
| `OpenMCData(decay=<dir>)` | ENDF‑6 decay files: half-lives, modes, γ/X-ray lines (absolute per decay), continua, 511 keV from β⁺ |
| `OpenMCData(decay=<chain.xml>)` | decay, photon sources, isomeric branching, fission yields (no OpenMC import needed) |
| `OpenMCData(cross_sections=...)` | OpenMC HDF5 library; summed MTs are built from partials |
| `ManualData()` | `add_decay`, `add_xs`, `set_products`, `add_fission_yields` |
| `Stack(a, b)` | `a` overrides `b` |

## Install and test

```
pip install -e .        # numpy, scipy, pandas, plotly, periodictable
pytest
```

OpenMC's Python package (conda-forge or a source build) is needed only for:

* HDF5 neutron cross sections
* ENDF fission yields
* ICRP dose coefficients

Decay data and photon responses need nothing extra.

`tests/test_openmc.py` runs only where `openmc.data` imports.

The tests check:

* chains, pulse activation and secular equilibrium against closed-form solutions
* time integrals and flows
* exact histogram binning
* origin attribution
* all 738 MCNP metastable ZAIDs from the original lookup table
* the chain and ENDF adapters
* that every figure builds

## Not included

* Uncertainty propagation.
* Self-shielding, and spectrum changes within a step.
* Decay heat, bremsstrahlung and β spectra.
* Photonuclear and charged-particle reactions.
* Shielding or buildup: doses are for an unshielded point source.
