# MCNP Tool Suite

A desktop workbench for building, checking, running and reading MCNP 6.3 problems, and
the Python packages behind it. The MCNP input deck in the editor is the one source of
truth: every panel reads it and every control writes it, so the text and the interface
never disagree.

![The suite: the deck in the editor, the ray-traced geometry below it, the Tallies tab on the right](docs/screenshots/main.png)

## What it does

- **Edit decks** in a CodeMirror 6 editor that knows MCNP's grammar: highlighting,
  folding by block, hover help, diagnostics, `{placeholder}` parameters.
- **See the geometry** as you type: solids, a ray tracer that follows universes, lattices
  and transformations as MCNP does, or 2-D slices. Cut planes, source particles and
  boundary conditions are drawn too.
- **Build geometry**: pins, lattices (square, hexagonal, layered in z), assemblies and
  cores; transformations; axial zones. CAD files convert to MCNP CSG and back, or into
  tetrahedral meshes for MCNP's unstructured-mesh geometry.
- **Check geometry**: overlaps and gaps found by ray tracing, with cell volumes.
- **Materials and nuclear data**: the PNNL-15870 material compendium, an xsdir reader
  that says which tables load, and a Data tab around a chart of nuclides: new materials,
  cross-section plots from your ACE data, decay, reaction Q values and thresholds, isomer
  levels and branching, fission yields — of any nuclide or of the deck's cells.
- **Sources and tallies**: SDEF distributions from equations, uniform sampling in any
  cell, decay sources from a Bateman tab (any inventory, decayed and looked at any time),
  arbitrary sources written as MCNP surface-source files; tallies with binnings, multipliers, dose responses and a units
  checker.
- **A deterministic solver** (`ordinates`, discrete ordinates on voxels or tet meshes):
  forward estimates of your tallies, and CADIS / FW-CADIS weight windows and source biasing
  for the Monte Carlo run.
- **Run and read**: MCNP runs here or on a cluster (Slurm, PBS, LSF, SGE); MCTAL, MESHTAL,
  runtape and PTRAC results plotted in 2-D and 3-D; each tally's convergence against
  MCNP's ten statistical checks; weight windows from FMESH results;
  reactor power and buckling from KCODE runs.
- **Keep track**: a revision history for each deck with the outputs filed under the
  revision that made them, and parameter studies that write every case.

## Getting started

You need Python 3.10 or newer. MCNP itself and its nuclear data are not included; the
suite runs without them, and asks for their location only where it needs them.

```bash
git clone https://github.com/SterlingButters/MCNP-Tool-Suite.git
cd MCNP-Tool-Suite/gui/mcnp-suite
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python -m mcnp_suite          # the interface, in a window of its own
```

`python -m mcnp_suite` opens a splash, then the suite in its own window; closing the
window stops it. To use a browser instead:

```bash
python -m mcnp_suite.app      # then open http://127.0.0.1:8051
```

The other packages of this repository (`mcnpcsg`, `mcnpviz`, `cadcsg`, `tetforge`,
`ordinates`, `bateman` and the two editor components) are found next to `gui/`
automatically; you don't need to install them. Then:

1. **Open a deck**: the folder button at the top left of the editor opens the project
   browser. Type a folder and click a `*.i` deck, or use **Open** / start from the
   starter deck that is already in the editor. `examples/repeated.i` is a small lattice
   to try.
2. **Point at your data** (optional): set `DATAPATH` before starting, or give the xsdir
   in the Materials tab, so materials, cross-section plots and the deterministic solver
   can read your ACE tables. Give the MCNP executable in the Run tab to run MCNP from the
   suite.
3. **Find your way**: the icon rail on the right holds the tabs (Geometry, Materials,
   Source, Tallies, …); hover for names. Clicking the open tab folds the panel and gives
   the plotter the right half. Every control has a tooltip, and every section an ⓘ.

Optional pieces:

- The **MCNP Manual** tab shows the 6.3 manual (LA-UR-26-23119) with its table of
  contents. The PDF isn't in this repository: put it in the repository's top folder, or
  in `~/.mcnp-suite`, or point `$MCNP_MANUAL` at it.
- The deterministic solver's MPI runs need `mpi4py`; cluster runs need `ssh` / `scp` to
  the cluster.
- Tests: `python -m pytest -q` in each package; the interface's browser tests need
  `pip install playwright && playwright install chromium`, then
  `python -m pytest tests/gui` in `gui/mcnp-suite`.

## What is in this repository

| Folder | What it is |
|---|---|
| [`gui/mcnp-suite`](gui/mcnp-suite/README.md) | The interface (Plotly Dash): editor, plotter, the tabs. |
| [`ordinates`](ordinates/README.md) | Discrete-ordinates (S_N) transport: forward and adjoint solves, multigroup cross sections from ACE, first-collision sources, CADIS / FW-CADIS. |
| [`mcnpviz`](mcnpviz/README.md) | MCNP geometry and results in 3-D: a numba ray tracer for decks, MESHTAL / runtape / PTRAC / WWINP readers, vtk.js views. |
| [`mcnpcsg`](mcnpcsg/README.md) | MCNP's cells and surfaces as code: parse, evaluate, classify points (universes, lattices, TR), find overlaps and gaps. numpy only. |
| [`cadcsg`](cadcsg/README.md) | CAD (STEP) to MCNP CSG and MCNP CSG to CAD, with OpenCASCADE. |
| [`tetforge`](tetforge/README.md) | Tetrahedral meshes of CAD parts for MCNP's unstructured mesh (Abaqus `.inp`). |
| [`bateman`](bateman/README.md) | Decay and activation (Bateman equations, CRAM) on ENDF decay data. |
| [`DashCodeMirror6`](DashCodeMirror6/dashcodemirror6/README.md) | The editor: CodeMirror 6 as a Dash component, with an MCNP grammar (Lezer). |
| [`DashEquationEditor`](DashEquationEditor/dashequationeditor/README.md) | A MathQuill equation box as a Dash component (distributions and sources are typed as equations). |
| `examples` | Decks to try. |

## The interface in detail

The window has three panes and an icon rail: the deck editor (top left), the plotter
(bottom left, always on screen) and the open tab (right). The plotter follows the tab:
the model for most tabs, results in Outputs, weight windows in Variance Reduction. All
work that takes time (geometry builds, meshing, solves, runs) runs in the background with
a log and a Stop button.

### Geometry in the plotter

![A 7 × 7 core of 17 × 17 assemblies, ray traced and cut by two planes](docs/screenshots/raytrace.png)

The deck is drawn as it is typed. Small decks are built as solids; decks with large
lattices are ray traced (the tracer walks cells, universes, lattices and FILL / TRCL
transformations as MCNP's own tracking does, in numba), and the picture shares the 3-D
view's depth buffer, so axes, cut planes and points sit correctly in it. Up to three cut
planes at any angle. A click names the cell, its material and where it is in the lattice.

![Slices: one panel per cut plane; overlaps would show red, cell-less space black](docs/screenshots/slices.png)

**Slices** cut the deck at the cut planes, one panel per plane, coloured by material.
Zooming re-slices the window at full resolution, so single pins resolve.

![The deck's first 4,000 source particles, coloured by energy, half the core cut away](docs/screenshots/source.png)

**Source** draws the deck's first N source particles, coloured by energy: the suite's own
sample of the SDEF, or, when MCNP is set up, MCNP's own particles (a short run with
PTRAC). **Boundaries** draws what a particle meets at a reflecting, white or periodic
surface: the model's mirror images beyond `*` planes, the periodic copies, frosted `+`
surfaces.

![A quarter pin cell with two mirror planes: its mirror images drawn beyond them](docs/screenshots/boundaries.png)

### Geometry tab

- **Repeated structures**: pins (concentric cylinders), square and hexagonal lattices,
  lattices layered in z, their containers, and cores of them. Elements are picked (click,
  drag a box, mirror by quarter, eighth or sixth) and filled at once; the editor writes
  the universes, lattices and FILL arrays, and reads back ones written by hand.
  **Axial zones** stack copies of a unit at different temperatures.

  ![Repeated structures: the 17 × 17 assembly's lattice on the board](docs/screenshots/repeated.png)

- **Overlaps and gaps**: random lines through the geometry, stopped at every surface of
  every cell on the way, classify each piece exactly: overlaps, gaps, lattice elements
  outside the FILL array, missing universes. Each problem is listed with an estimate of
  its volume, drawn in the plotter, and a click cuts the view through it.

  ![An overlap found, drawn as line pieces, and the view cut through it](docs/screenshots/geocheck.png)

- **Transformations** (TR, TRCL, FILL transformations, LIKE BUT) as rotations about the
  axes and shifts; **volumes and areas** with a sampled estimate beside each VOL;
  **boundary conditions**; **CAD**: open a STEP file, convert it to cells (or the deck's
  cells to STEP), or mesh it with tetforge and place the mesh in the deck (EMBED, the
  pseudo-cells and the fill), part by part with its own sizes.

### Materials

![Materials: the deck's materials, their nuclides and the library](docs/screenshots/materials.png)

The deck's materials as a table; per nuclide the table that will load (MCNP's rules:
MX, M-card libraries, xLIB, xsdir order) and atom / weight fractions. The PNNL-15870 Rev. 2
compendium (411 materials) to add from, bulk assignment of materials to cells and S(α,β)
suggestions. The **Data** tab holds the chart of nuclides: build a new material from it,
or pick deck cells to see their nuclides; tick nuclides to show them in the plotter's
views: microscopic and macroscopic cross sections from your ACE tables, decay (modes, Q
values, emissions),
neutron reactions (products, Q from AME2020 masses, thresholds, σ), excited states,
isomeric branching (and where ENDF/B-VIII.0 has none) and fission yields.

### Sources

- **SDEF** cards with a distribution editor: typed values, spaced bins, equations
  (`\exp(-E/a)\sinh\sqrt{bE}`) integrated per bin, MCNP's built-in functions, biasing.
  A distribution of the kind **within a cell** fills in the position sampling for a cell
  the way MCNP samples its shape exactly (a ball or shell with `POS` + `RAD`, a cylinder
  or annulus with `AXS` + `RAD` + `EXT`, a box with `X Y Z`), or a box hugging any other
  cell with `CEL`.
- **Bateman tab**: an inventory (nuclides, a cell's material or a library material)
  decayed with `bateman` (ENDF/B-VIII.0 decay chains, CRAM-48) and looked at any time up to the end:
  activity, atoms or mass over time, a Sankey of what decayed into what, its emissions
  (photon lines, β spectra, spontaneous-fission neutrons) and the nuclides emitting a
  particle in an energy window, with the starting nuclides they came from. Kept as a decay
  source in the distribution library (written to the SDEF as `PAR` and `ERG`, optionally
  with `WGT` set to the emission rate so tallies come out per second) or as a new material
  with the composition at that time, its particles picked (several at once). **Irradiate
  the deck** depletes or activates the deck's own materials through a history of
  irradiation (a fixed source at a strength, or KCODE at a fission power) and cooling:
  S_N solves plan when to rerun MCNP (a predictor–corrector keeps each step's error under
  5 %), then each MCNP run's reaction rates (FM tallies the suite adds, with E bins for
  isomeric branching from ENDF/B-VIII.0) transmute the materials into the next step's
  deck. Repeated structures are first split so each placement of a universe depletes on
  its own.

  ![The Bateman tab: Co-60, Cs-137 and Ra-226 over ten years](docs/screenshots/bateman.png)
- **Arbitrary sources**: any joint distribution written as variables (independent PDFs or
  discrete values, dependent equations, joint tables from `.npz`), sampled by inverse
  transform with your choice of random or quasi-random numbers, and written as an MCNP
  surface-source file (RSSA) that MCNP reads with `SSR`.

  ![The arbitrary source: one card per variable](docs/screenshots/arbitrary-source.png)

### Tallies, modifiers, responses

Every tally in one table: what it is on, its units (the checker explains `1/cm²`,
`MeV/g` and refuses what MCNP would), and below it what applies to each tally (binnings,
multipliers, attenuators, special treatments, responses), set by ticking tallies and
applying an item from the libraries. Responses include ICRP-21/74/116 and ANSI dose
conversion factors and ASTM E722 damage (from your copy of the table). Tallies inside
repeated structures are built level by level.

### Deterministic Solve

![Deterministic Solve: a forward solve's tallies and flux map](docs/screenshots/deterministic.png)

The deck becomes an S_N problem (`ordinates`): voxels sampled through the real geometry
(mixed voxels become volume-fraction mixtures), or the deck's own tetrahedral mesh;
cross sections collapsed from your ACE tables; the SDEF and the tallies as sources and
responses. Point sources and point detectors get an analytic first-collision source, so
they show no ray effects. It gives:

- **Forward**: the tallies themselves, in seconds to minutes, as a check before an MCNP
  run (with an extrapolated error estimate);
- **CADIS / FW-CADIS**: weight windows (WWINP) for one tally or many, the biased source
  as SB cards on the deck's own distributions, and secondary-photon importance (which
  regions and reactions make the photons that reach the tally; PIKMT).

### Variance reduction and outputs

![Weight windows made from an FMESH result, drawn in the plotter](docs/screenshots/weight-windows.png)

**Outputs** opens a run folder: tallies from MCTAL (values, errors, rebinning onto
other energy bins), each tally's **convergence** (its fluctuation chart and MCNP's ten
statistical checks), FMESH and EEOUT results in 3-D with the geometry,
PTRAC tracks that play in time, KCODE convergence, and for reactors, power normalisation
and geometric / material buckling. **Weight windows from FMESH** turns a mesh tally into
a `.ww` file (MAGIC-style, with hole filling), which **Variance Reduction** links into
the deck.

![Outputs: a tally's energy spectrum from MCTAL](docs/screenshots/outputs.png)

![Convergence: the tally fluctuation chart and the ten statistical checks](docs/screenshots/convergence.png)

### Run

![The Run tab](docs/screenshots/run.png)

MCNP, the mesher and the deterministic solver all start from the Run tab: on this
computer, or on a cluster over ssh, through any scheduler (presets for Slurm, PBS / Torque,
LSF and SGE; the job script is a template). The files a run needs (EMBED meshes, WWINP,
READ files, surface sources) are found from the deck and copied with it.

### History

![The deck's history: revisions, a branch, the outputs of each run filed under it](docs/screenshots/history.png)

Turn on history for a deck and it gets a `foo.mcnph` beside it: commit with a message,
check out any revision, branch from it. Each run's outputs are moved into
`foo.history/<revision>/` with their checksums, and outputs that arrive any other way are
matched by the input deck MCNP echoes into them. Each edge of the drawing says what
changed in MCNP's terms (`+2 cells`, `F4 energy bins changed`, `NPS 1e6 → 1e7`).

### Also

- **Parameter studies**: `{name}` placeholders in the deck, values set in groups (zipped
  inside a group, every combination across groups) or derived from others, every case
  previewed and written as a deck with a manifest.
- **Physics, Reports, Variance Reduction** cards as forms with the manual's meaning of
  each entry; MODE as a particle table; PRINT tables as ticks.
- **Tables** everywhere sort, filter and resize their columns; in a table with tick boxes,
  Shift-click ticks (or unticks) the whole range from the last box clicked.
- **Themes** (Light, Nebula, or your own palette) and a desktop window that remembers its
  size and asks before closing with unsaved changes.

## How it is checked

Each package has its own tests (`pytest`), and the interface has browser tests that drive
it in headless Chromium and fail on any callback error, page error or server traceback.
The physics is checked against analytic answers and small Monte Carlo references
(`ordinates/README.md`, "How it was checked"). The automated tests run on Linux; results have not yet been compared against MCNP runs on real shielding
problems, so treat the deterministic answers as estimates until they are.

## Status

This is a working tool under active development. Design decisions and open items are
recorded in [`gui/mcnp-suite/docs/design-notes.md`](gui/mcnp-suite/docs/design-notes.md),
and the solver's mathematics in [`ordinates/docs/math.md`](ordinates/docs/math.md).
MCNP® is a registered trademark of Triad National Security, LLC; this project is not
affiliated with Los Alamos National Laboratory.
