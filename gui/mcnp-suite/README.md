# mcnp-suite — the interface

    pip install -r requirements.txt
    export DATAPATH=/path/to/mcnp/data      # optional: pre-fills the xsdir path
    python -m mcnp_suite                     # the suite in its own window (--debug)
    python -m mcnp_suite.app                 # the plain server: http://127.0.0.1:8051
    python -m pytest -q                      # unit tests; browser tests: see Testing

`python -m mcnp_suite` is the app: a splash, then the suite in a window of its own
(pywebview); closing the window stops it (see Desktop window). `python -m mcnp_suite.app`
is the plain local server, for development: `--debug` turns on Dash's developer tools
(the error / callback bar at the bottom right) and reloading on code changes.

The Geometry tab uses the sibling packages in the MCNP Tool Suite folder (`mcnpcsg`,
`cadcsg`, `tetforge`, `mcnpviz`; the Bateman tab decays inventories with `bateman`); they are found next to `gui/` without installing them, or
installed ones are used (`pip install -e ../../cadcsg` etc.). Their dependencies are in
`requirements.txt` (OpenCASCADE comes as `cadquery-ocp`, from pip; conda users can
`conda install -c conda-forge ocp`). Without them the rest of the app works and the tab
says what is missing.

## Layout

Three panes and the icon rail:

    ┌──────────────┬──────────────┬──┐
    │ editor       │              │  │
    ├──────────────┤  tab panel   │ra│
    │ plotter      │              │il│
    └──────────────┴──────────────┴──┘

The window is split in half: the left half holds the editor (top) and the **plotter**
(bottom, always on screen), the right half the open tab. Clicking the open tab on the rail
folds the panel away and the plotter moves to the right half (the editor takes the whole
left half); clicking any tab brings the panel back. Drag the handle between the halves, or
between editor and plotter, to resize (double-click or Home resets to half; arrow keys move
it; sizes are remembered per browser). Tabs switch in the browser, without a round trip.

The rail holds the tabs, top to bottom: Geometry, Materials, Data, Source, Bateman,
Tallies, Modifiers, Responses, Physics, Deterministic Solve, Variance Reduction,
Parameterization, Reports, Run, Outputs, MCNP Manual, and at the foot Theme; a tab's name
shows on hover. The status bar under the editor counts the deck's tallies and materials
and its errors and warnings (hover for them), and says what the last action did.

**Project browser**: the folder button at the left of the editor's header opens it as a
drawer over the left half (« closes it). Type a folder; its `*.i` decks are listed, each
with the outputs MCNP wrote for it (OUTP, MCTAL, runtape, MESHTAL, EEOUT, PTRAC, WWOUT …)
and when. Outputs are matched by MCNP's naming (`i=core.i` → `core.io`, `core.im` …;
`n=core.` → `core.o` …; default names such as `outp` by the run's title, or to the only
deck) and by content; ⟲ marks an output older than its deck (the deck changed since that
run). Only `*.i` decks open in the editor (click); outputs and other files are greyed out
and do nothing. The folder is re-read every 3 s, so outputs appear as MCNP writes them.
**Save** writes a deck opened here back to its file (a deck from **Open** is downloaded
instead).

**Open documents**: every deck opened (from the project browser, **Open**, a run's deck, a
phantom, a READ card's file) is a document; the editor holds the active one and every
tab works on it. The others are tabs either side of its name in the editor's header (●:
unsaved changes, ◆: a phantom); click one to switch, and its unsaved edits are kept
meanwhile. **×** closes the active document (asking first if it has unsaved changes). The
active deck's `READ FILE=` files are chips beside them: click one to open it as a
document. Code: `ui/documents.py` (the store and its moves, all through `dispatch`).

**Plotter**: one 3-D view that follows the open tab (there are no view buttons over it):
- *Model* (every tab but the two below): the editor's deck, redrawn whenever the editor
  changes (Deck), a CAD file being loaded (CAD) or the last tet mesh (Mesh); Solids,
  Ray trace or Slices for the deck, Solids or Ray trace for a CAD file, Solid / Edges /
  Wireframe for a mesh (see Geometry below); cut planes fold under the view. With no CAD file or mesh yet, the view
  says so and offers **Go to the Geometry tab**, where both are made. **Source** and a
  count (Deck view): the deck's first N source particles as points coloured by energy,
  with the solids made see-through (Solids) or ghosted (Ray trace) so the points inside
  show, and cut by the cut planes like the geometry. See
  [Source particles](#source-particles). **Boundaries** (Deck view): the surfaces with a
  boundary condition and the model as a particle sees it beyond mirrors and periodic
  planes (Geometry › Boundary conditions). **Grids** (Deck view): the deck's FMESH
  tallies, its MESH card (the weight-window generator's mesh) and the weight-window file
  the Variance Reduction tab names, each in its colour — in 3-D as lines on the mesh's
  outer faces, cut by the cut planes; in Slices as the mesh cells' boundaries where the
  slice crosses them (rectangular, cylindrical and — MESH card, .ww file — spherical
  meshes; an FMESH with `TR = n` placed by the deck's TRn exactly as the surfaces are; the
  MESH card's angles in revolutions, radians or degrees); a read-out (in Slices, the
  legend) names each with its size and warns when part of a mesh lies outside the geometry
  (in no cell, or where its particle has zero importance): at once from 40 000 points
  through its volume, classified as the geometry check does (shown "≈"), then exactly —
  to 0.01 % of the mesh's volume, box by box with no points (`geometry/certify.py`) — when
  that is worked out in a process of its own; the status bar says when the exact share
  turns a warning on (the points missed it) or off. The Tallies table marks such an FMESH
  ⚠ too (hover for how much). FMESH results in Outputs are placed by the
  deck's TR card as well. While something is drawn
  inside the deck — the source points, what Overlaps and gaps found, highlighted regions —
  the solids are see-through (Solids) or ghosted (Ray trace). **↻** draws the deck again from scratch: what
  was built for the last drawing (solids, the ray tracer's or the slices' reading of the
  deck) is thrown away and made again from the editor and the files beside it.
- *History* (while its switch in the project browser is on): the open deck's revisions;
  see [Deck history](#deck-history).
- *Results* (Outputs tab, once a run with 3-D results is picked): its FMESH / EEOUT /
  PTRAC, with its geometry.
- *Weight windows* (Variance Reduction tab, once a WW file is opened there, or made from
  FMESH in Outputs): the weight-window mesh.
Folding the panel keeps what is shown.

- **Editor**: the suite's DashCodeMirror6 component (`../../DashCodeMirror6/`): MCNP
  highlighting from its Lezer grammar, snippets and completion (Ctrl-Space), hover docs,
  deck checks (errors / warnings counted in the status bar, details on hover), a
  128-column ruler, folding. A comment-style delimiter (`c ------ Cell cards ---`,
  Surface cards, Data cards) is drawn above each block: the editor draws it, so it can't
  be edited and is never written to the deck; folding a block leaves it in view. It is found next to the GUI once built (`npm run build` in
  `DashCodeMirror6/dashcodemirror6`; the built files are included) or when installed with
  `pip install -e`. Without it a plain text box stands in.

- **Tables** (everywhere): each scrolls in a box of its own (about 320 px) with its header
  rows kept on top; every other row faintly tinted for reading across (the theme's
  `--stripe`, under a row's own colour; selection replaces it); drag the right edge of a column's name to resize it (double-click the
  edge to reset; widths are remembered per browser); dropdowns in cells open a list as
  wide and tall as it needs, over everything; side-by-side tables (a list and its item)
  share the width, so they don't scroll sideways, with a 2 px divider between them,
  and their header rows line up (a note above one table leaves room above the other).
  Dropdowns in cells use the theme's colours; dropdown lists elsewhere keep their rows
  compact and open up to about 70 % of the window's height. In a table with tick boxes,
  **Shift-click** a box to set every row from the last box clicked to it (in the order
  shown, filters and sorting included) the same way. Row ticks (and a table's single
  pick) are squares about 90 % of the row's height. Some columns filter with a menu in
  the filter row (Cell assignments' Material, Universe and Kind; the Data views' nuclide,
  mode, reaction and fissioning columns) instead of typed text.
- **Tallies**: every tally in one table, the core only: **In deck** (the row's checkbox),
  the tally, its **Cells / surfaces** (edit in place), **Names** (their $ comments),
  **Units**, **×E** (*F) and **TR** (an FMESH's `TR=n`; F tallies take none). Units follow
  from everything applied to the tally (hover the Tally or Units cell for the derivation
  and any issues). Unticked tallies stay in the table but out of the deck: they are kept
  in the deck text as `c ~ ` comment cards (with their E / FM / DE … cards), so the editor
  is still the one state; a pick on one edits its comment cards, and ticking it puts them
  back. Filter in the header row (`F4`, `> 10`, `contains MeV`) and click column names to
  sort. Under it, what applies to each tally, a table per kind so all of it is in view at
  once: **Binning** (E / T / C), **Multipliers** (FM, EM, TM, CM), **Attenuators**,
  **Special treatments** (FT), **Other cards** (FS, SD, SF, CF, typed) and **Responses**
  (DE/DF; the units where they change). A pick in a cell writes the deck at once, "—"
  removes the card; options the unit checker warns about are marked ⚠, ✕ ones are refused
  (the cell snaps back and the status bar says why). Or tick tallies (**Select all
  shown** ticks what the header filters leave), choose an item — or, for typed cards, the
  card and its entries — and **Apply to the ticked tallies**; tallies that can't take it
  are skipped and listed. The items themselves are defined in **Modifiers** /
  **Responses**; FQ / TF are typed per tally in **Reports**, in the same kind of table.
  **FMESH** is one of the tally types to add (rectangular: lower and upper corners;
  cylindrical: bottom centre, axis, radius and height; intervals per direction); an
  FMESH's energy / time binnings from the library are written as EMESH/EINTS and
  TMESH/TINTS on the FMESH card itself (§5.11.2), a multiplier as its FM card (material 0
  = the one the track is in), and it has no cosine bins.
  **New tally** picks its cells / surfaces from a list of the ones the deck defines (with
  their $ comments); those that can't score because they aren't part of the geometry — a
  surface no cell uses, a cell of a universe nothing fills — are listed but greyed out. A
  point detector (F5) takes its point instead. Under the row, what the kind scores per
  event and the quantity that estimates, with its units and symbols (manual Table 2.2,
  typeset with MathJax: e.g. F2 scores W / (|μ| A) for φS). **On: inside repeated structures** builds
  a repeated-structure bin instead (§5.9.1.5): the cells to tally (cells of a universe),
  then level by level the cells holding them — each level offers only the cells that
  fill the level before (FILL= or a lattice's array), with lattice elements in brackets
  (`i`, `i1:i2 j1:j2 k1:k2` or `i j k, …`) and **one bin** for a level's union — written
  as `(10 11 < 30[0 0 0] < 31 < 1)`; the number of bins it makes is shown. Renumbering or
  deleting a tally by hand in the editor can leave its E / FM / DE … cards behind: they
  are moved to the tally that took its place in the deck, and the status bar says what
  moved (and names any that had nowhere to go). The tick and the tally stay at the left
  edge if the table is scrolled sideways (sticky cells).

- **Sources**, **Physics**, **Variance Reduction**: one collapsible block per card from the
  manual (§5.8, §5.7, §5.12), each with an *in deck* switch, every entry as a field (manual
  default as the placeholder, listed choices as dropdowns, section and page), and under
  the fields the lines it writes, as they stand in the deck (SDEF with its distributions'
  SI / SP / SB …). Particle cards (PHYS, CUT, WWP, WWE, ESPLT, DXT, …) appear once per MODE
  particle. Variance Reduction starts with the run length — NPS and CTME, open, above
  everything else. Physics and VR add a per-cell table (IMP, FCL, EXT, PWT,
  WWN; TMP, NONU, ELPT) that edits whichever form the deck uses (cell cards or one data
  card); hover over a column's name for what the parameter is and what to type (from the
  manual, with its section). Physics starts with **Particles transported (MODE)**: the
  particle table of the manual (Table 4.3: symbol, name, ipt, mass, default cutoff); tick
  the particles to transport and the MODE card follows (it is the only MODE editor: the
  card list below has no MODE entry) (positrons can't be on MODE: they
  come with electrons; `-x` anti-particle entries on the card are kept). Entries a card has that the catalogue doesn't know are kept. The catalogue is
  `deck/cardspec.py`; generic card I/O is `deck/cardio.py`. VR's **Weight-window mesh**
  section opens a WWINP / WWOUT / WWONE file (or a folder: wwout, wwone, wwinp are tried
  first) in mcnpviz's 3-D viewer — rectangular, cylindrical or spherical meshes, one
  particle / energy / time group at a time, lower bound 0 drawn as "no window" — and can
  overlay the editor's geometry. **Use this file in the deck** sets SWITCHN = −1 on WWP:p
  for every particle in the file (keeping the card's other entries; 5 3 5 0 where empty),
  says which WWE / WWT / WWN cards the file now overrides, and shows the command line
  that reads it (`mcnp6 i=deck.i wwinp=deck.ww`, relative to the deck when it can).
- **Source** tab order: the source cards (SDEF …), Distributions (decay sources made in
  the Bateman tab among them), KSRC points in the fuel, and the arbitrary (RSSA) source
  last. The cards start folded (SDEF
  too); one opened or closed stays so while the deck changes. SDEF's **PAR** is picked
  from the deck's MODE particles (n · neutron, p · photon …).
- **Sources › Distributions**: the deck's distributions (Dn, named by their SC card) and
  the library's, side by side like the material library: names and types (H, A, L, a
  function) on the left — the row's radio button picks one — the picked one's SI / SP / SB
  values on the right, its normalized
  curve (Plotly) and its cards under both, then **Edit**, **Add to Deck**, **Delete** and
  **New distribution** under them (as in the material library). New / Edit open the editor; SI and SP
  (and an optional SB bias) are each made one way: *typed* (type, or paste a column
  copied from a spreadsheet: pasted rows are added), *spaced* (from, to, count; linear or
  log; written out or as MCNP's `ni` / `nilog` shortcut), an *equation* p(x) in the
  equation editor (`DashEquationEditor`: typeset as you type; presets — Maxwell, Watt,
  Gaussian fusion, evaporation, Muir, exponential, power law … — fill in the equation and
  its parameters), or one of MCNP's built-in functions (SP −2 … −41, Table 5.15: its
  density shown in the equation box to read, its parameters in the same parameter table
  as an equation's, at MCNP's defaults). An
  equation on a histogram (SI H) is integrated over each bin (Gauss–Legendre); on SI A or L
  it is taken at the points. Everything written is normalized. **Write to the deck**
  writes SC/SI/SP/SB as Dn; **Save** keeps it in the library (`$MCNP_SUITE_LIBRARY/
  distributions`), used in a deck or not; **Add to the deck** writes a library one as the
  next free Dn. Every SDEF field (ERG, POS, RAD, DIR …) takes a constant or one of the
  **deck's** distributions (offered in a list; a Dn the deck hasn't is refused). A
  distribution still in use can't be deleted. The list's buttons sit above both tables.
  **Depends on another variable (DS**, §5.8.5): the variable it depends on (sampled
  first) and the one it's for, a form — S (a distribution per bin of it), Q (a
  distribution per range of its value), H (a value range per bin, interpolated), L (a
  value per bin) or T (a value for some of its values) — and its rows (bins numbered for
  S / H / L; the deck's distributions offered for S / Q). It is checked (distributions in
  the deck, not itself, Q's values rising, Q not on cells / surfaces / TR), written as
  SCn / DSn and SDEF gets `var=Fother=Dn` (e.g. `ERG=FPOS=D4`). A DS isn't saved to the
  library (it names the deck's distributions).
- **Sources › KCODE card › KSRC**: KSRC is edited inside the KCODE card's block (it has
  no block of its own): the points as the deck has them (count and card), a box to type
  them (x y z …; empty takes the card out), and **Find points in the fuel**: starting
  points for a KCODE problem: pick the fuel materials (those with fissile nuclides are offered), and the geometry is sampled
  on a grid through every FILL and lattice; each fuel cell instance gets the grid point
  nearest its centroid (or a few, spread along its longest direction), with a `$` comment
  giving its cell and lattice path so each point traces back to the geometry. Preview the
  card, then write it (it replaces the deck's KSRC).
- **Bateman** tab (rail, after Source): an inventory decayed from 0 to an end time,
  daughters grown in (the `bateman` package: Bateman equations over the ENDF/B-VIII.0 decay chains,
  CRAM-48 as in OpenMC), and everything shown **At** any time from 0 to the end (solved
  there exactly, not interpolated). **Inventory** — *Library material*: an amount of one
  of your materials, typed as a mass (g, kg, mg) or as its activity at 0 (Bq … Ci,
  converted by its Bq/g), with its activity in Bq/g (below 1 Bq/g greyed out); its
  natural elements stay as they are. A material is made from the chart of nuclides in
  the Data tab: **New material ›** beside the picker goes there (Add to library, then pick
  it here). *Cell material*: the cell's M card and density (natural elements expanded) ×
  the cell's VOL (Geometry › Volumes and areas estimates and writes it). The sample's **mass** is shown in every mode. **Time**:
  *Solve to* and *At* (each with its unit); the line under them gives the chain's size and
  the activity at 0 and at At. **Over time**: activity, atoms or mass of the eight largest
  nuclides and the total, log-log, a dashed line at At. **Transitions**: a Sankey of every
  decay from 0 to At (atoms per link; starting nuclides blue, radioactive red, stable
  green; flows below a typed fraction of the largest hidden (1e-6 to start); **Log widths** draws each link 1 +
  its decades above the smallest, so narrow branches show, the hover still giving atoms). **Emissions** at At: photons
  (γ, x-rays, 511 keV annihilation unless positrons are started too), neutrons
  (spontaneous fission with MCNP's own Listing 5.29 data — the nuclides and Watt spectra
  of `PAR=SF` — plus delayed-neutron lines), electrons (β⁻ continua computed with the
  allowed shape, CE and Auger lines), positrons, alphas; written as *Emission lines*
  (every line at its energy, SI L; continua as their own histograms) or a *Histogram* on
  an energy **Binning** of Modifiers › Binning (**Binnings in Modifiers ›** goes there),
  with a summary per particle and a Plotly picture of exactly what is written. **Top
  contributors**: the nuclides emitting a particle in an energy window (MeV) at At,
  largest first — rate, share, half-life and the starting nuclides their atoms came from
  (exact: the equations are linear, so each starting nuclide is followed on its own).
  **Keep**: a name (empty: one made from the inventory and At), **WGT = emission rate**,
  and **Add to source distributions** — the decay source at At goes to the distribution
  library (its spectra, WGT or not, what it was made from), where **Add to Deck** sets
  the SDEF's PAR and ERG (and WGT) from it, replacing only those, the distributions only
  they used and its own earlier comment block, after a confirmation when the deck had its
  own (`PAR=Dn ERG=FPAR=Dm`, one SI/SP pair per spectrum); where particles start is left
  as the SDEF has it (its fields, or a Distributions entry *within a cell*). Without WGT
  tallies stay per source particle and the total rate is in the comment above SDEF. **Add
  to material library** saves the composition at At as a new material (atom fractions;
  no density). Data: `data/decay/README.md` (chains and fission yields from ENDF/B-VIII.0,
  emission lines from UKAEA decay_2012).
- **Bateman › Irradiate the deck**: the deck's own materials depleted (or activated) under
  its source. A fixed-source deck takes the **source strength** (particles/s); a KCODE
  deck the **fission power** (W) and the **MeV per fission** (200): the flux is scaled so
  the depleting cells' fissions give that power. **Materials that deplete** picks whose
  cells transmute (empty: every material; with a power, every fissile one must). The
  **History** is a table of periods — *Irradiate* (at a **level** × the nominal strength or
  power) or *Cool* (decay only) — each with its duration; **Add a period** appends
  cooling after an irradiation and the reverse. **Plan the steps in the Run tab ›** opens
  Run with *Depletion steps*: S_N solves (the Deterministic Solve tab's mesh and groups;
  a k-eigenvalue solve for KCODE) find when to rerun MCNP. Each step is a predictor
  (Bateman with the step's starting one-group rates per cell, nuclide and reaction — what
  an MCNP step does) checked against a corrector (S_N again at the predicted end, the
  start and end rates averaged); a step whose predictor errs by more than 5 % on a
  nuclide that matters (≥ 0.1 % of its cell's interaction rate or activity) is redone
  shorter, the next one sized from the error (×0.9 √(tol/err), 0.2–4×). A cooling period
  is one decay step. The steps are listed (period, start, length, error, the cell and
  nuclide that set it, the S_N flux change; k from S_N and from each MCNP run for KCODE)
  and plotted (cooling as grey bands). Every material cell the S_N sample points find
  is its own region — one thinner than a voxel too — with the deck's VOL or a volume
  sampled in the mesh box. Then MCNP, step by step: **Write step 1's deck** gives every
  depleting cell its own M card (atom densities; nuclides without a transport table stay
  in the inventory only, or join their natural element's table) and an F4 per cell with
  FM bins for every nuclide's transmuting reactions (single-nuclide materials: MCNP's own
  continuous-energy rates) and E bins on the S_N groups; run it (Run › MCNP); **Transmute
  to the next step** reads the run's MCTAL (the newest in the deck's folder is filled
  in), carries each cell's inventory over the step with those rates (Bateman, no
  corrector: MCNP is the answer) and writes the next step's deck. A cooling step has no
  tallies and no run: **Decay to the next step**. Capture, (n,2n) and the other
  reactions that can end in an isomer branch by the run's spectrum in those E bins
  (ENDF/B-VIII.0 MF9 / MF10: e.g. Am-241 → Am-242m about 10 % thermal; ENDF has no
  branching for some, e.g. Ag-109 → Ag-110m, which then all go to the ground state).
  Fission yields are interpolated (as in Data › Fission yields) at each cell's
  fission-rate-weighted mean incident energy, from the same E bins (and from the S_N
  groups in the plan, whose notes give the energies). The
  inventories travel in `<deck>.depletion.json` beside the deck. (The whole scheme, for
  developers: "Depletion: planning, zones and the MCNP steps" below.)
- **Repeated structures and zones** (Bateman › Irradiate the deck): a cell placed several
  times (a universe's) is one region, the average of its placements — MCNP's F4 of it sums
  the placements over one placement's volume (manual §5.9.1.5.5), so the suite divides
  its rates by their number, and its volume is all the placements'. A core's assemblies
  are depleted by **zones** instead: **Zone by** picks a lattice (by default the outermost
  one whose elements hold a depleting material — the core's lattice of assemblies) and
  **Zone tolerance** (10 %) how alike its elements must be to share one. The plan then
  runs with every element on its own (each element's universes copied once for it), and
  groups the elements of one design whose S_N rates — the one-group flux and the per-atom
  rates that matter, every depleting cell, every S_N solve over the history — agree within
  the tolerance (an element joins the zone it differs least from, if within the tolerance
  of every element already there). An assembly by a reflector or an absorber, or one
  burning faster, ends up in a zone of its own; a different design never shares one.
  Step 1's deck is written zoned (`geometry/unfold.py`, `unfold_zones`): the first zone
  of a design keeps the deck's universes, each other zone gets one copy of each universe
  below its elements (new universe and cell numbers from the next free thousand, `#n` and
  `LIKE n BUT` renumbered, under a comment `c ---- universe 7: universe 2 in cell 40
  [1 0 0] (zone 3)`), and the lattice's FILL array (written out element by element) names
  them — so the deck grows with its zones, not its pins. The plan's notes give the number
  of zones and the largest difference inside one, and warn when the mesh puts fewer than
  about four voxels in an element. A zone's cells are the volume-weighted average of its
  elements' in the plan's inventories; the steps are the per-element plan's. The deck the
  steps write must be the one planned (else: plan again). Per-cell data cards (IMP, VOL …)
  get the new cells' values. Not done: U / FILL / LAT / TRCL in the data block, FILL
  arrays with a transformation per element, a lattice placed more than once as the zone
  level.
- **Sources › Distributions › New, kind *within a cell***: positions spread uniformly over
  a cell, sampled the way MCNP samples the shape exactly when it is one: a ball or a
  spherical shell (`POS` + `RAD`, SP −21 2: p(r) ∝ r²), a cylinder or an annulus (RCC, or
  a CX / CY / CZ / C/X … between two planes across its axis, optionally outside a coaxial
  one: `POS` + `AXS` + `RAD` with SP −21 1 and a uniform `EXT`), a box (RPP or six PX / PY
  / PZ planes: uniform `X`, `Y`, `Z`). Any other cell is sampled in a box hugging it with
  `CEL` keeping the points inside, and the share of the box it fills is shown against
  MCNP's EFF (1 %). Its SI / SP are filled in from the cell, named by SC cards (the
  name you give, then "radius", "along the axis", "x" …) and listed with the deck's other
  distributions; writing also sets the SDEF's position keywords (POS RAD EXT AXS X Y Z
  CEL), nothing else. Cells inside universes are refused (their coordinates are the
  universe's).
- **Sources › Arbitrary source (RSSA)**: a source SDEF can't express — any density in
  position, direction, energy and time, each able to depend on the others — written
  as an MCNP surface-source file that the deck reads with SSR. No deck surface is needed.
  *Where*: **in a volume** (the default: a box, cylinder or sphere region, optionally only
  in some cells — points elsewhere rejected as with SDEF CEL), **on a surface you define**
  (an MCNP surface card without its number — `PZ 0`, `P 0 0 1 5`, `SO 10`, `C/Z 0 0 3` —
  that is not in the deck; planes as a rectangle or disk), or **on a deck surface**
  (planes, spheres, cylinders; under a TR too; `SSR OLD=s NEW=s`), for particles that must
  start on a real surface (to cross it, or with PSC for detectors). The first two follow
  SSR Detail 5 of the manual: the records carry a dummy surface no cell uses and the deck
  reads them with `SSR OLD=d TR=Dk` (`SIk L t`, `SPk 1`, identity `TRt`), so MCNP "treats
  it as a volume source … the cell for the source particle is determined after
  transformation" — each particle starts in the cell that holds it.
  Densities are numpy expressions: position per unit area / volume in the region's own
  coordinates or x, y, z; direction per steradian in mu, phi, theta about the surface
  normal into the chosen side, a fixed axis, or radially from a centre; energy per MeV in
  E (or discrete lines); time per shake. Each is typed in the equation editor (typeset;
  `\sqrt`, fractions, powers, `\exp`, `\ln`, `gauss`, `erf` …), e.g. μ(1 + 0.8 cos²φ),
  `gauss(E, 2 + 8 mu, 0.2)`. **Depends on** under each density ticks the other stages it
  uses (using one ticks it for you): the stages are sampled in an order where each comes
  after what it depends on (x may depend on E and μ, E on μ …), the order is shown, and a
  loop (E on x while x depends on E) is refused, naming it. A position that depends on
  another stage is sampled per particle by rejection (its bound found by a coarse scan and
  a local search for each particle's peak), the domain limits as before. A stage using only its own variables
  is tabulated (257² / 97³ / 4097 nodes, log-spaced energy over wide ranges) and sampled
  exactly from the piecewise-linear interpolant; a dependent energy / time gets a grid per
  particle; a dependent direction is rejection-sampled under a per-particle bound (raised
  if exceeded, so nothing is clipped). The area / volume element is applied for you.
  **Weights**: each density can have a *Sample from* (bias) density; particles come from
  it and carry weight (f/∫f)/(g/∫g) — the true f at the point — so the source emitted is
  unchanged and the mean weight is the **strength** (default 1; e.g. particles / s to
  get tallies per second). Discrete lines take a third column, how often to sample each.
  The report gives the weight range and the sample's worth in equal-weight particles, and
  warns when a per-particle grid is too coarse for a narrow density.
  Every edit re-samples a 20 000-particle preview (report + weighted histograms of
  position, mu, phi, energy). Beside N, the file's size: 96 bytes a particle (≈ 1 GB
  per 10⁷; a warning above 50 GB). **Write file** samples N particles (np1 = N, up to
  10¹⁰) a million at a time, each piece written as it comes (memory stays at one piece;
  progress shown, **Stop** to give up), in MCNP 6.2–6.3 or 6.0–6.1 format, or with the header of a file your own MCNP (6, X or 5)
  wrote with SSW on that surface. **Use in deck (SSR)** replaces the SDEF and its
  distributions (after a confirmation) — or an earlier link — and shows
  `mcnp6 i=deck.i rssa=file`. Point detectors and DXTRAN: MCNP needs the source's
  angular density at the detector, which SSR only approximates with PSC (p(μ) ∝ μᶜ about
  the normal); the report fits c to the source and says how far off it is, and the SSR
  card gets PSC when the deck has a detector or DXT card. The exact route: bin the
  detector with `FT5 INC` / `FU5 0 1e10` — bin 0 is MCNP's (approximate) direct
  contribution, the rest is exact — and add the direct contribution computed from the
  source's own density. The format (`source/rssa.py`) is checked byte for byte against MCNP6,
  MCNPX and MCNP5 files.
- **Data tab**: nuclear data of any nuclide, or of the deck's cells. The right pane holds
  the **chart of nuclides** (Plotly heatmap, N across, Z up: every nuclide with
  ENDF/B-VIII.0 decay data and every stable one; coloured by decay mode, half-life or
  natural abundance; drag to pan, scroll to zoom, names written in the squares when zoomed
  in; **Z =** / **N =** move the view there; it stops at N 177 and Z 118 — past
  roentgenium, Z = 111, AME2020's nuclides, greyed as *no data*) and **Constituents**. Two
  modes, switched under the chart:
  - *New material*: a click adds the nuclide to Constituents (or type one in the table's
    empty last row, isomers too: Tc-99m); give fractions (atom or weight). The preview
    gives the composition, activity (Bq/g) and the M card; **Add to library** saves it
    (Materials › Material library › **New material ›** opens this mode). No density: a
    cell's is set when the material is assigned to it; a material as it is after decaying
    is made in the Bateman tab.
  - *Deck cells*: the cells picked in Constituents (Materials › Cell assignments › **View
    in Data ›** opens this mode on the ticked cells) list their materials nuclide by
    nuclide, read only, each cell's rows together.
  Constituents (nuclide and fraction) is one table across the pane, the material's
  activity and M card under it. Its rows have tick boxes: the ticked nuclides are what the plotter shows
  (filled on the chart; the other constituents outlined). A nuclide comes ticked when it
  is added, a cell's rows when the cell is picked. The plotter pane belongs to the Data
  tab while it is open (as it does to the manual's PDF), with a bar of views:
  - **Cross sections**: σ of the ticked nuclides, with the new material's Σ / mean free
    path (at a density given here) or the cells' materials' at their densities (below).
  - **Decay**: per ticked nuclide, half-life, spin and parity, each mode's branching,
    daughter and Q value, the mean energy per decay carried by light particles, photons
    and heavy particles; and the lines and β continua one decay emits, one colour per
    particle (as in the Bateman tab) and one line style per nuclide, with chips to show
    or hide each particle.
  - **Reactions**: (n,γ), (n,2n), (n,p) … of each ticked nuclide — the product, Q from
    AME2020 masses (an isomer's: its ground state's plus its excitation energy), the
    lab-frame threshold −Q (Σm before + Σm after) / 2 m_target, the product's half-life,
    its isomeric branching (ENDF's, or "none in ENDF (all to ground)"), and σ at 0.0253 eV
    and 14 MeV from the loaded table. A **Q calculator** takes any reaction:
    `Li-6(n,t)He-4`, `U-238(n,γ)` (the residual worked out), `n + B-10 -> a + Li-7`.
  - **Excited states**: the ground state and isomers of each one's A and Z (energy, Jπ,
    half-life, decays), side by side as level schemes (IT drawn as an arrow down).
  - **Isomer branching**: ENDF/B-VIII.0's MF9 / MF10 fractions by incident energy (100
    targets), and the reactions to a residual with a long-lived isomer that ENDF gives
    none for (e.g. Ag-109 (n,γ) → Ag-110 only): the depletion sends those to the ground
    state too, and its plan lists them for the deck's nuclides.
  - **Fission yields**: chain (by mass number), cumulative or independent yields per
    incident energy (thermal, 500 keV, 14 MeV) or spontaneous, per fissioning nuclide;
    **Interpolate at (MeV)** adds yields at other energies (linear in energy between the
    tabulated ones, the end ones outside them). The table holds every point plotted: a row
    per mass number or product, a column per energy (100 rows a page).
  Every table of the views sorts (numbers as numbers, half-lives by their length) and
  filters: typed comparisons in number columns (`> 5`, `< 1 d` for a half-life), words in
  text columns, menus in the nuclide, mode, reaction and fissioning columns.
  Data: `data/decay/states.json.gz` (ENDF/B-VIII.0 decay sublibrary: MF1 ELIS, MF8 spin /
  parity / mode Q / mean energies; `tools/build_endf.py --states`), `nucdata/nuclide_data.py`.
  **Nuclear data libraries** (the panel's last section): the data MCNP reads, managed as
  LANL's nd_manager does — the same profiles (`~/.config/lanl-nd-manager/config.json`;
  LOCALAPPDATA on Windows) and data-path layout, so either tool reads what the other made.
  A **profile** (picked, added, deleted at the top) holds the data path (MCNP's DATAPATH),
  the download path, *offline*, *keep archives after installing*, its repositories (a
  libraries.json, URL or file) and its codes' support files (the xsdir files to write and
  the tables each leaves out), edited under *Profile settings*. **Update** fetches every
  repository's and code's file at once; a code's new rules wait, listed (exclusions added
  and removed), for **Use the new rules** / **Keep the current**; new errata of installed
  libraries are named. The table lists the libraries (newest first, an erratum ↳ just
  before its library) with release date, status (Available, Downloaded, Installed,
  Erratum due), production ✓ and place in the xsdir; filter a column and **All shown**
  ticks what it shows (nd_manager's `--all production`). **Download** (n at a time,
  each archive checked against the repository's SHA-512 before it is kept), **Install**
  (downloaded first when needed: unpacked beside the data path, nothing may overwrite
  another library's file, then moved in) and **Uninstall** act on the ticked libraries
  with their errata, as jobs with a bar per library and **Cancel**. **XSDIR order** lists
  the installed libraries: tick the ones to write and drag them into order (Alt+↑ / ↓ on a
  tick box moves it too); **Write XSDIR** writes one xsdir per
  support directory (e.g. `xsdir_mcnp6.3`, with its exclusions, noted in the file) and
  `xsdir_all`, each library's errata just before it, and the suite then reads the code's
  own one: **xsdir the suite reads** (moved here from Materials; `$DATAPATH`'s pre-fills
  it). It is also what runs use: its folder is their DATAPATH and its name goes on the
  execution line (Run tab). A profile can mix repositories on the web and on disk (an
  archive's path is taken beside its repository's libraries.json, URL or file); Delete
  asks first. The atomic weight ratios at the top are the data path's `database/awr_data`
  (LANL's), else made from AME2020 masses and IUPAC abundances and kept there. Code:
  `nucdata/libraries.py` (a port of nd_manager 0.2.0: its prompts are arguments, its
  progress bars callbacks), `tabs/data_libraries.py`.
- **Materials**: **Material library**: left, all materials (built-in rows grey, yours in
  italics; the 411 of PNNL-15870 Rev. 2) with name/density filters and sorting in the
  table header and a composition filter above it (`Fe >= 0.5, B-10 > 1e-3 atom, Gd > 0`;
  symbols mean the whole element, ZAIDs work, `%` allowed). Right, the selected material
  by element with its isotopes beneath (Nuclide, ZAID, weight and atom fraction, compact
  rows). Natural elements are always expanded (IUPAC 2016 abundances, AME2020 masses).
  A click on a row shows a material; ticks pick materials for the buttons. Under both
  tables: the shown material as an M card (a deck preview spanning both), what is ticked,
  then **Duplicate**, **Delete** and **Add to Deck** (a third of the width each) and **New
  material** under them. Add to Deck writes every ticked material as the deck's next M
  cards (Mn …) and picks the last in Materials in the deck. Built-ins are
  read-only; Duplicate makes an editable copy (unique names): edit its **name and density
  in the list itself**, edit a fraction (an element row scales its isotopes; the rest is
  rescaled to keep the sum at 1), ✕ a row, or type `B-10`, `5010` or `B` and a weight or
  atom fraction in the composition's empty last row. Saved at once in
  `$MCNP_SUITE_LIBRARY/materials`.
  **Materials in the deck**: a table of the deck's M cards — the number, the **name**
  (the M card's $ comment: edit it in place, and the plotter, the slices and the 3-D
  legend call the material by it; "m3" only when it has none), the density it's used at
  and its MT tables — with one row picked by its square (*You have selected M1 · water
  for the cell assignments below*), beside the picked one's nuclide table: ZAID, atom % and weight %, the neutron table
  (per nuclide: inherit or a library suffix, written on the ZAID), the photon table;
  compact rows, filters. Photon and electron tables are per
  element, so their library is set for the whole material with an M-card keyword
  (PLIB=, ELIB=, …) in the small table under it. **Thermal scattering (MT card)**: the
  S(α,β) tables for the picked material — every table of the loaded xsdir that binds a
  nuclide it has, those fitting its chemistry marked ★ suggested (H + O: light water;
  H + C: polyethylene; H + Zr: zirconium hydride; D + O: heavy water; C alone: graphite;
  Be; BeO; UO₂), one per bound nuclide nearest room temperature. Picking writes MTn right
  after Mn; the deck's tables show in the list's MT column. Code: `nucdata/thermal.py`.
  **Depletion & Activation** — *Depletion (BURN)* (§5.8.14; KCODE problems; needs CINDER.dat): a table of the deck's
  materials, each *burned* (MAT positive: transmuted and counted for the power), *heating
  only* (negative) or not in the burn, with its MATVOL (the total volume of every cell
  with it — needed for repeated structures); the time steps (days, the fraction of the
  power in each — 0: decay only — and when each ends; add or delete rows); the power
  (MW); the BOPT options as words (Q multiplier, fission-product tier, inventory order,
  printing after every step, what to do without tabular data); AFMIN; OMIT. Each control
  rewrites its own keyword; MATMOD, SWAPB and NOSTATS are kept as written. PFRAC is
  written whole or not at all (a short PFRAC gives the missing steps power 0). Notes for
  what MCNP refuses: no KCODE, a material not in the deck, only heating-only materials,
  MATVOL not one per MAT entry. Code: `materials/burn.py`, `tabs/materials_burn.py`.
  *Activation (ACT)* (§5.7.3; moved here from the Physics tab's card list): every keyword
  of the ACT card — the delayed particles (neutrons, gammas, betas, positrons, alphas)
  made by fission products (FISSION, default neutrons) and by activation products
  (NONFISS, default none) as chips; the delayed-neutron data (DN), delayed-gamma sampling
  (DG: none, lines, 25-group model); THRESH, PECUT, HLCUT, DNBIAS, NAP, SAMPLE; the
  delayed-neutron and delayed-gamma energy biasing (DNEB, DGEB) as weight / upper-energy
  tables. MCNP's defaults until a control is set, then each control rewrites its own
  keyword; **Remove the ACT card**. Notes: delayed gammas or DNBIAS in a KCODE problem,
  DNBIAS outside 1–10, THRESH = 1, a bin weight of 0 or falling energies, NAP without
  NONFISS and lines, delayed particles of a type MODE doesn't transport. Code:
  `materials/act.py`.
  **Cross-section explorer** (in the Data tab): neutron and
  photon plots of what the cells ticked in **Cell assignments** are made of: σ per
  nuclide on the left axis, Σ or λ of each material on the right, at its cells' density
  (a material used at two densities is two curves). The nuclides drawn are those ticked
  in the Data tab's Constituents (all of a cell's, when it is picked).
  The reaction toggles have the line-style key under them; the figure's legend groups
  nuclides under their element (one colour per element, lighter shades for its
  isotopes) and lists the materials; clicking an entry hides it.
  **Cell assignments**: every cell card that holds a material, UM pseudo-cells included,
  in one table (cells filled with a universe or lattice are left out: what fills them has
  the materials; the count says how many). Columns:
  cell, kind (cell / UM pseudo-cell / LIKE / zone copy), material, density, universe, the
  surfaces its geometry uses, and its $ comment — editable: the comment is written on the
  cell card and shows in Tallies' Names. Filters, all in the table's own filter row:
  - material, universe and kind: a menu each (tick any number: any of them);
  - surfaces typed (`5 12`: the cells using both); cell typed (`3`, `1-20`, `> 10`).
  Under it: *You have selected cells 1, 4 … to be assigned M1 · water*. The same stays
  in view at the bottom of the Materials pane however far it scrolls (**M1 · water
  selected for assignment · to cells 1, 4**; a click goes to Cell assignments).
  
  **Select all shown** ticks every row the filters leave; **Assign** gives the ticked
  cells the material picked in Materials in the deck, at the density beside it. That
  density starts at what most of its cells use, or the library material's density, in
  g/cm³ or atoms/b·cm. **Make void** empties them. A LIKE
  cell gets MAT= / RHO=. Pseudo-cells keep their `0 u=U` geometry, so EMBED's MATCELL
  still fits.
- **Modifiers** / **Responses**: one panel, a sub-tab per kind — **Binning**,
  **Multipliers**, **Attenuators**, **Special** (and **Responses**): the library of its
  kind and its editor. They are given to tallies in the Tallies tab's tables.
  Multipliers that need a material use each tally's cell material, or the "name @ Mk"
  entry for a given material; FM and Response offer only what fits the tally's
  particle.
  **Multipliers**: FM reaction multipliers (constant × reactions) and **EM / TM / CM**
  (manual §5.9.13): a value per bin of a binning from the Binning sub-tab — New, pick the
  card and the binning, and type the multiplier beside each bin in a two-column table
  (bin's upper bound | multiplier). Applied to a tally only if it has that many bins
  (`EMn … $ em=name`). The library is one table, the whole width: name, card, formula
  (hover for each reaction's definition) and what it multiplies a tally by; an EM / TM /
  CM pick shows its values per bin under it.
  **Special** (FT, §5.9.18): named configurations — New ticks any of the 22 keywords,
  each with its manual section, what it does and a box for its parameters (named as the
  manual names them), and the user bins (FU) for those that bin by something; save under a
  name, then pick it per tally. Checked: parameter counts, one user-bin treatment per
  tally (INC ICD SCD SCX PTT PHL RES TAG FFT), SPM / FNS / LCS alone, those needing FU;
  GEB shows the FWHM it gives at 0.1, 0.662 and 1.332 MeV. One configuration owns a
  tally's FT and FU cards (`FTn … $ ft=name`; FU tagged too). **Collision bins** are the
  INC treatment with ranges of counts (`0, 1, 2-4, 5+`), written as FU bounds (the last a
  very large number; a gap gets a bin of its own); an FMESH takes a configuration of INC
  alone as its `INC low high` keyword (one range, `INFINITE` for no limit). Built in:
  Uncollided / collided, Uncollided only, Collided only, Collisions 0 to 5+ (an old
  Collisions library is read in as configurations). Refused on a tally whose FU card
  holds TALLYX bins. Under the list, **UNC** (§5.7.11): per particle, whether
  secondaries start uncollided (the default) or inherit their parent's count — one
  setting for the problem, written as the UNC:p data card. Like Multipliers, the library
  is one table (hover the treatments for each keyword's description).
  **Other**: FS (segments), SD (segment divisors), SF / CF (surface / cell flagging),
  typed per tally in its table and checked against it: SD against the tally's cell /
  surface bins × FS segments, FS / CF / SF against the deck's surfaces and cells. A
  warning is written with the message; an error leaves the deck alone.
  Binning, Attenuators and Responses keep two tables, like the material library: the
  names on the left (filter, sort; your own items in italics), the picked item's
  definition on the right — the bin edges, the response's energy / value points or an
  attenuator's layers; its plot spans the full width under both tables, and the card it
  writes is shown under the plot. A new binning or response being edited shows its draft
  definition there too. **Attenuators** (FM
  attenuator sets, manual §5.9.7: the tally × exp(−Σ σt,i ρᵢtᵢ) for thin layers in the
  line of sight that the geometry doesn't model): a stack of layers, each a library
  material with a thickness (cm) and density (g/cm³, the material's by default); the
  card's px = −ρ·t is worked out for you, and the plot shows the stack's transmission
  (neutron and photon, from the loaded xsdir). On a tally (Attenuators' own table) each
  layer's material is the deck's M card of that name, or is added from the library
  (applied in the Tallies tab's Attenuators table); a tally with a multiplier too gets `((c m R) (c -1 m px …))`. Not offered on F6 / F7
  (MCNP allows only a constant there) or F8 (no FM); a layer more than about one mean
  free path thick is noted, since the set assumes thin layers. **Built-in responses** (72): every dose function
  of the MCNP 6.3.2 manual's Appendix F (ANSI/ANS-6.1.1-1977 and -1991; ICRP-21; ICRP-74
  effective dose AP/PA/LLAT/RLAT/ROT/ISO, H*(10), Hp,slab(10, 0–75°); ICRP-116 effective
  dose in all six geometries; neutrons and photons — read from the manual's own listings
  by `tools/build_responses.py`), plus ICRP-116 for electrons, positrons, protons, μ±, π±
  and alphas and ICRP-74 effective dose and H*(10) for photons from OpenMC's tables (MIT).
  A tally's dropdown offers only responses for its particle. **ASTM E722** (silicon
  displacement damage): ASTM's table is copyrighted and doesn't ship (MCNP's Appendix F.2
  gives only the reference too) — paste it from your copy and two responses are made: the
  displacement kerma (MeV·mb) and the 1-MeV(Si) equivalent (÷ 95 MeV·mb, editable), which
  turns an F4 neutron tally into 1-MeV(Si) equivalent fluence. Pick a kind, search,
  see what an item is and what it does to units (the tables up to 70 % of the window's
  height); **New** — under the tables, the whole width (Responses: **New** | **Upload**,
  half each) — opens an editor, shown only with its own kind (binning:
  log/linear/list generator; multiplier: constant + searchable reaction numbers, × or +;
  attenuator: layers (material, thickness, density) and the constant;
  response: Upload two columns, DE/DF cards or JSON, with units and particle).
  Saved items live in `$MCNP_SUITE_LIBRARY` (default `~/.mcnp-suite`). Names must be
  ASCII: they're written into the deck as `$ bins=` / `$ fm=` / `$ em=` / `$ ft=` /
  `$ response=` comments. Code: `tabs/modifiers.py` (libraries, editors),
  `tabs/tally_assign.py` (the per-tally tables), `tallies/special.py`, `tallies/details.py`.
- **Parameterization**: one template deck → many decks. Type `{name}` (or `{name:.4e}`)
  anywhere in the deck; define each name as a column of a **group** or as a **derived**
  expression; edit group rows (or fill a column linear/log/list); pick a preview case;
  **Generate decks** downloads a zip of decks + `manifest.csv`. While a study exists, every
  other tab shows the deck as the preview case renders it (status bar says which case).
- **Cut planes** (every 3-D view): plane 1 is always on; planes 2 and 3 are shown locked
  (a closed padlock) and take part once you click their padlock (it opens; click again to
  lock the plane away). Each plane has an arbitrary normal (nx ny nz, with
  x / y / z / flip shortcuts) and a slider that moves it along that normal. What is drawn
  is the part on the kept side of every active plane, so two planes make a wedge and three
  a corner cut-away; each cut face is capped and trimmed by the others.
- **Geometry › Repeated structures**: pins, lattices of them (assemblies), lattices of
  those (a core), as deep as you like — geometry only: regions are written void and given
  their materials in Materials › Cell assignments (pins' regions are named — fuel, gap,
  clad, coolant — and the name is the cell's `$` comment, to find them there). A toolbar
  above everything (**New pin**, **New lattice**; for the picked unit **Edit**, **Axial
  zones…**, **Delete**), then the **library** of units by **level** (1: pins and other
  universes; 2: lattices of them; 3: lattices of lattices …; a stack of axial zones has
  its base's picture with an upright oval) beside the picked unit: a pin's rings, or a
  lattice's **board** — square (LAT=1) or hexagonal (LAT=2, pointy or flat elements).
  **Picking elements**: click one (alone), Shift / Ctrl-click to add or take one away, or
  drag a box over the board; Escape or **Clear pick** unpicks. Under the board: **Fill
  with** a unit and **Fill** (in the picked elements and, with **Mirror** — quarter /
  eighth square, sixth hexagonal — their mirror images), **Background** puts the
  lattice's background back; the lattice's **Background** unit and **Mirror** below.
  Each change is written to the deck at once (the fill array, one row per line).
  **In the world at once**: as soon as there is a unit, the largest one (of those nothing
  else holds, the widest) is put in an **automatic box** at the origin — an RPP around it
  (a lattice's window, a pin's radius × 1.26, a stack's zones; as tall as the world
  allows), cut out of the cells it overlaps, and shrunk to fit inside the world if the
  world is smaller (the status bar says so). It follows: a bigger unit built from it
  (pins → assembly → core) takes its place and the box is resized; its header says
  `c ---- auto box: …`. Placing a unit by hand removes it (the cells it was cut from get
  their geometry back) and from then on placement is yours.
  **Put it in the world**: by default **a new box cell around it** — an RPP centred on
  the z axis (half-width and z range; defaults hold the unit — a lattice's window, a
  pin's radius × 1.26, a stack's zones — inside the world's bounds), cut out of the cells
  it overlaps (found by sampling the box: each gets the box's outside added to its
  geometry; a box reaching outside the world or into a filled cell is refused) — or a
  cell of the deck (it becomes void with FILL=u). The unit's cards are shown under all
  of this, then, set apart by a rule, the one form open (**New pin**, **New lattice**,
  **Axial zones** — opening another closes it and drops what wasn't written). **New
  pin**: concentric cylinders (outer radius and region name; the last row fills the rest
  of the element). **New lattice**: square n × m or hexagonal rings, the pitch (from the
  pin: 2.66 × its outer radius; a lattice of lattices: the inner one's width) and the
  background. What is written: the lattice universe (one element centred on the origin,
  an even-sized square one shifted half a pitch) and a container universe around it — a
  window cell the lattice's size, FILL'd with it, and a void region around it — so it
  drops into the next level. A hexagonal lattice is filled one ring beyond its last with
  a pad universe, so its window never meets an element outside the array. **Edit**
  rewrites a pin or a lattice in place (cell and universe numbers kept, materials kept,
  elements kept where they still fit); **Delete** takes a unit out, refused while
  something holds it. Universes written by hand are recognised: concentric cylinders as
  pins, LAT cells as lattices (editable when their element is bounded by planes and its
  layers, if it has several, by two pz planes). `LIKE n BUT` cells are read as MCNP reads
  them (n's material, geometry and parameters, then the BUT changes), so a universe of
  copies of a filled cell moved by TRCL is a unit that uses what n holds, and a world
  cell that is such a copy is listed among the unit's holders with where it puts it
  (*in cell 5 (a copy of cell 1, at (0, 0, 300))*); a fill moved by `FILL=u (…)` says so
  too. **Layers in z** (k): the lattice form takes a number of layers and their height —
  each element is then bounded by two pz planes, the window as many layers high, centred
  on z = 0 (an even number shifted half a layer, as in x and y), +k upward. On the board,
  **Layer** picks the layer shown and filled (k, with its z range, top first) or *every
  layer*: a fill goes into each layer alike, and elements that differ from layer to layer
  are hatched. Edit keeps each layer's elements where its k still is (a lattice of one
  layer given more: its elements copied into each). The automatic box and a new box
  cell take a layered lattice's height.
- **Geometry › Boundary conditions**: the surfaces bounding the problem (used by a
  zero-importance cell, or already given a boundary; *All surfaces* lists the rest),
  multi-select, then **None / Specular \* / White + / Periodic**: the surface cards are
  rewritten in the editor (`*j`, `+j`, and `j -k` / `k -j` for a periodic pair). Periodic
  takes exactly two planes (PX / PY / PZ / P) without a TR, as MCNP requires; changing one
  of a pair frees its partner. Notes for what the manual warns about: detectors / DXTRAN
  with any of these, a periodic plane without a single zero-importance cell on one side,
  a reflecting surface inside the problem, every facet of a macrobody. **In the
  plotter** (toolbar switch *Boundaries*, Deck view, on by default) each boundary is
  drawn as what a particle meets there: a mirror (`*`) surface tinted blue with the model
  mirrored beyond it, faint — and, where two mirrors meet, the image in both, so a
  quarter pin cell shows as the whole cell; a periodic pair violet, joined by a line,
  with the model repeated one period beyond each plane; a white (`+`) surface frosted.
  Planes are drawn as the polygon they make in the view's box, other surfaces as their
  iso-surface in it; a read-out at the bottom names them. Code:
  `geometry/boundaries.py`, `geometry/bcview.py`, `tabs/geometry_bounds.py`.
- **Geometry › Overlaps and gaps**: **Check** traces straight lines through the
  geometry (*Lines*, 2,000 by default; random directions and places, uniform in space)
  the way particles go — fills, lattices, TRCL and TR followed (mcnpviz's ray tracer).
  Each line is cut at every surface of every cell of the universes it passes through,
  not only of the cells it is in, so along each piece no cell starts or ends; one point
  per piece is classified by counting every cell that claims it, universe by universe
  (mcnpcsg). So a problem a line crosses is found however thin it is (down to 1e-9 of the
  model's size): cells that overlap, a place in no cell, points outside a lattice's fill
  array, a fill with a universe that has no cells — each with the universe it is in. The
  table lists them largest first: an estimate of the volume (the length of line inside
  it: mean 4 V / S per line, S the box's area — Crofton), the thinnest piece found (how
  thin it is), what found it (**Found by**: how many lines crossed it, and / or the full
  check below) and a point in it. In the plotter, inside the
  see-through (Solids) or ghosted (Ray trace) cells, each problem shows as its shape — a
  translucent shell from points on a grid around where the lines found it, classified the
  same way (when it is thick enough for that grid) — and as the pieces of line inside it
  with a cross at each (overlaps red, gaps amber); picking a row cuts the view just above
  its point. What no line crosses is not found by them, so **the full check** runs
  meanwhile, in a process of its own: all of space, universe by universe where each is
  used (a filled cell's universe inside the cell; a lattice's element universes once per
  distinct element window, times how many), cut into boxes. A box is fine, a gap or an
  overlap once every surface's side is known over all of it, or every way its few
  undecided surfaces can go gives the same answer; other boxes are integrated along exact
  line pieces (which confirms any problem they cross) and split while they could hold a
  problem not confirmed yet, or while a problem's volume moves by more than 1 % — down
  to 2e-6 of the model's size, past which a box is *unresolved* (where surfaces touch or
  many meet: counted, its volume and a point said). Problems are confirmed by the same
  classifier through the domain's instances. When it is done (ten minutes at most) its
  findings are merged in: "the lines missed N problems; the full check found them in the
  meantime" (Found by: full check only) or that they missed nothing, and its volumes
  replace the lines' estimates. Stop stops both. What it guarantees: a box's verdict is
  certain (true bounds, not samples), so *no problems and nothing unresolved* proves the
  geometry has no gap and no overlap, and anything it could have missed lies in the
  unresolved spots, whose total volume it gives; the derivation, the convergence
  measured and the limits are in the design notes (*The deterministic check: the
  mathematics*). Code: `geometry/check.py`, `geometry/certcheck.py`,
  `geometry/certify.py`, `tabs/geometry_check.py`.
- **Geometry › Highlighted regions**: parts of space drawn over the deck, each in its
  colour with the volume it takes up inside the deck's bounds — a macrobody (`RPP −5 5 −5
  5 0 20`, `SPH 0 0 10 3`, `RCC 0 0 0 0 0 30 4`, BOX, RHP / HEX, REC, TRC, ELL, WED, ARB)
  or a cell's geometry over the deck's own surfaces and cells (`−20 21 −30`, `(−4 : 5)
  #2`), typed in the table's empty last row. A region is a shape in the real world (its
  surfaces as written, not through a fill), evaluated as one more cell on a grid over the
  deck's bounds and wrapped by marching cubes; one that can't be drawn says why in its
  row. Code: `geometry/regions.py`, `tabs/geometry_regions.py`.
- **Repeated structures › Axial zones…** (a unit by height: hot and cold zones, plena,
  blankets): any unit — a pin, an assembly, a whole core — stacked in z. The form takes a
  bottom, a top and a number of equal zones; a zone below and one above reach to whatever
  the cell holding the stack cuts off. The stack is a unit like the others (fill a cell
  with it, or put it in a lattice); z is the frame of the cell it fills. Its **Zones**
  table: type a zone's To to move a plane (on the top zone: add one), **Split the ticked
  zones**, delete a row to merge a zone with the one below, and type a zone's
  **Temperature** (K; it sets every ticked zone too; blank: as built). A zone at a
  temperature holds a copy of the base whose materials are written again at that
  temperature by **stochastic mixing** (manual §5.6.2.4, MT0): each nuclide listed at the
  two library temperatures around T (from the xsdir the suite reads, else LANL's
  .80c–.86c / .00c–.06c sets), its fraction split linearly in √T —
  f_low = (√T_high − √T)/(√T_high − √T_low), as in Conlin, Brown & Mosteller,
  *Temperature Corrections in MCNP for Calculating the Doppler Defect*, LA-UR-05-6225
  (2005); the manual's own example splits linearly in T — and TMP = kT on the zone's cells
  (free-gas thermal motion). S(α,β) tables are mixed the same way when the xsdir has the
  family at several temperatures (pairs on MT0), else kept with a note. Each material at
  a temperature is an M card headed `c ---- m7: m3 at 900 K …`, rewritten from its base
  after every change (and removed when nothing uses it). What is written: the stack
  universe (one cell per zone, cut by `pz` planes, FILL'd, each `$`-commented with the base's
  name, zone and temperature), a `c      zone 2 at 900 K` line above a hot zone and, for
  each temperature, a copy of the base — only the universes that hold a material are
  copied (and those above them); zones at the same temperature share copies. The copies
  keep their universe and cell numbers (tallies on them stay valid) and follow the base:
  a material given to a base cell in Materials › Cell assignments goes into every zone
  (assigning one to a zone copy directly is refused — it would be undone). Copies are
  hidden from the library and listed as *zone copy* in Cell assignments. Code:
  `geometry/axial.py`, `materials/temperature.py`.
- **Geometry › Transformations** (TR, TRCL, LIKE BUT, FILL; §5.5.3–5.5.5): pick *A cell
  (TRCL)*, *What fills a cell (FILL)* — the transformation on `FILL=u (…)`: the universe
  moved inside a cell that stays put (`*FILL=u (…)` when it rotates; a `FILL=u (n)` is
  read through TRn and written as its own entries) — or *A TR card* (the deck's, with
  what uses each — surfaces, TRCL=n cells, FILL cells — or a new one). Set a displacement (the moved origin, cm) and rotations about
  the global x, then y, then z axes (sliders with a box to type in, degrees): the 3×3
  matrix follows (rows: the moved axes x′ y′ z′ in global coordinates, each entry's
  cosine and angle; its determinant), with a 3-D view of the global axes (grey) and the
  moved ones (coloured) and the displacement between them, and the card it makes.
  **Apply** writes `*TRCL=(…)` on the cell (angles in degrees; a displacement only:
  `TRCL=(dx dy dz)`; no move: the TRCL goes) or the TRn card (`*TRn …`; one nothing uses
  is removed when set to no move). A cell with TRCL=n gets its own *TRCL (TRn stays for
  the rest). **Copy, moved** adds `n LIKE cell BUT *TRCL=(…)` after the cell (the cell it
  lands in must exclude it, e.g. `#n`). An existing card is read back into angles
  (M = −1 cards as their M = 1 equivalent). The convention (B1…B9 = the moved axes'
  cosines, column by column) is checked against mcnpcsg: the moved cell is where the
  view shows. MCNP numbers a moved cell's surfaces 1000·cell + s, so surfaces above 999
  are flagged. Code: `geometry/transforms.py`, `tabs/geometry_transforms.py`.
- **Geometry › Volumes and areas** (VOL, AREA; §5.5.6–5.5.7): every cell with non-zero
  importance, its VOL (type it; written in the deck's form — the VOL data card, with NO
  kept, or `vol=` on the cell cards), and a sampled estimate ± its standard deviation:
  **Estimate volumes** samples points (200 000 by default) in the box around the problem's
  real-world cells and counts those in each; a cell reaching the box's faces gets ≥ (it
  may go on past it), cells in universes are not estimated. *VOL vs estimate* gives the
  difference in % and in σ (red past 3σ). Tick cells and **VOL ← estimate** writes the
  estimate as their VOL. *Surface areas (AREA)* (folded): AREA per surface, typed.
  Code: `geometry/volumes.py`, `tabs/geometry_volumes.py`.
- **Geometry › Cells and surfaces**: for a cell or surface, its **Dependents** (what uses
  it: cells (geometry, `#n`, LIKE), tallies, source and other cards, and what uses those,
  as a tree) and its **Precedents** (what it is built from). **Renumber** changes its
  number everywhere the deck names it, or a range (`from … to … become … onward`); numbers
  another cell / surface already has are refused, and the changed lines are shown first.
- **Geometry › Add a body**: a macrobody (RPP, BOX, RCC, SPH, TRC; §5.3.4) as a new cell
  of the open document — the deck or a phantom — with its material, density and name. It
  is cut out of the cells it overlaps, found by sampling it (11³ points over its box, those
  inside it), as the lattice tool places a box; a body reaching outside the world
  (importance 0, or no cell) or into a cell holding a universe is refused, with why. Code:
  `geometry/bodies.py`.
- **Geometry › Phantoms**: the phantom library, `phantoms/` in the project folder. A
  phantom (a vehicle, a shield, a person) is a deck of its own: its cells, its materials
  and an F4 on its target cells, whose DE / DF is the response there (a Si dose function,
  say). Each is listed with its cells and its targets; click one to open it as a document
  and build it here like any geometry (Open CAD or MCNP deck, Add a body). **New phantom**
  makes an empty one (a void world to add bodies to, the open deck's MODE) and opens it.
  A phantom keeps its own History: it is meant to be reused by many decks, so each
  Deterministic Solve records the file and the revision it used. The Deterministic
  Solve's Phantom mode aims at it (below). Code: `tabs/geometry_phantoms.py`.
- **Geometry**: loads new geometry. **Open CAD or MCNP deck…** takes an MCNP input (its
  cells and surfaces) or a CAD file. Nothing replaces the deck's geometry without a yes:
  *"You are about to replace your current geometry (N cells, M surfaces) with … Continue?"*.
  A deck is asked about at once; a CAD file is first shown in the plotter (Model › CAD)
  with its parts table, and asked about on **Replace geometry…**. Export STEP and the
  tetforge mesh are folded underneath. The plotter (Model view) draws with up to three cut
  planes (see *Cut planes* above), a click-to-hide legend (cells under their material as
  "ID: name", the name the cell card's $ comment) and an x-y-z axes triad in the
  bottom-left corner that turns with the camera. A drag turns the view about the centre of
  the screen (where a pan left it, not where the model was framed), and less the closer the
  camera is (distance ÷ the framing distance, at least 0.03), so a zoomed-in part stays in
  view (`assets/plotter-rotate.js`).
  - *Deck: Solids / Ray trace / Slices.* **Solids** builds every cell as an exact solid
    with cadcsg (what Export STEP and Mesh use); repeated structures are flattened, so it
    suits models of modest size: a deck that would make more than 300 solids (a 17 × 17
    assembly of three-cell pins is 867, ~15 s; a core of them minutes) is ray traced
    instead, at once — cadcsg counts a lattice's elements before building any — and the
    choice switches to Ray trace with a note saying why. An edit while a drawing is being
    built stops that build and starts the new one. **Ray trace** follows one ray per pixel through the deck itself —
    FILLs, universes and lattices included — with mcnpviz's tracer: nothing is built, and
    a 264 × 264 lattice (69,696 pins) is on screen about as fast as a 3 × 3. The traced
    picture is drawn into the same vtk.js view (same camera, cut planes, legend, axes); a
    coarse mesh shows while the camera moves and the corner says what you are looking at
    (`ray traced · 1090×876 ↓2 · 0.4 s`). Needs numba (`pip install numba`); without it
    the choice is greyed out and its tooltip says why. Zero-importance cells are not
    drawn. The choice is remembered per browser. Void cells are hidden — unless no cell
    has a material (CAD parts converted without one): then the void cells are drawn,
    except the filler space a conversion puts around them (`$ void box`, graveyard).
    A deck holding an unstructured mesh (EMBED, manual §5.5.6) is drawn with it: its
    pseudo-cells are left out of the CSG and the mesh is read from the Abaqus `.inp` the
    EMBED card names (next to the deck): one part per material pseudo-cell, named from
    its $ comment, with its material and density, the CSG cells around it as usual. A
    change to the mesh file redraws it like a change to the deck. Ray trace draws such a
    deck as Solids (the tracer doesn't draw embedded meshes) and says so; a mesh file
    that can't be found is noted and the rest drawn.
    **Slices**: 2-D cuts through the deck at the cut planes, one Plotly panel per plane in
    use (plane 1 moves to the middle of the box if none cuts yet); x / y / z planes show
    the other two axes, others u / v (given in the panel's title). Coloured by material as
    in 3-D, with outlines between cells; **overlaps red, places in no cell black** — a
    geometry check, as MCNP's plotter is. Zooming or panning a panel slices just what it
    shows again at full resolution (double-click: the whole box); a click names the cell,
    its material and density and where it sits in the repeated structures (`cell 20 · m1
    10.4 g/cm³ · in 30[3,−4,0] < 1`). Cells hidden in the 3-D legend stay hidden.
    Code: `geometry/slices.py` (mcnpcsg's slicer).
  - *CAD: Solids / Ray trace.* Solids draws the parts' triangles as meshes; **Ray trace**
    follows one ray per pixel through them (a bounding-volume hierarchy, numba, all
    cores; `geometry/tritrace.py`) with the deck's look: outlines where the part changes and solid
    cut faces (a ray that enters the kept side of a cut and next leaves a part starts in
    it).
  - *CAD file*: open STEP / BREP (exact solids) or 3MF / STL / OBJ (triangles; pick their
    unit). The parts table takes each part's material number and density (MCNP sign:
    < 0 g/cm³, > 0 atoms/b·cm); its mesh settings are under Unstructured mesh.
  - *CAD → CSG*: **Replace geometry…** (after the confirmation) runs cadcsg on the STEP parts and puts the new cells
    and surfaces in the editor — the title, data cards (tallies, materials, source …) and
    a parameter study stay; old TR cards are replaced by the new ones; materials the deck
    does not define get a `c mN <composition ...>` note. The result is checked against
    the CAD at random points (Check points), and the plotter switches to the Deck view to
    show it. Parts left without a material (M) become void cells: the report says which,
    and the plotter still draws them. **Export STEP** writes the deck's cells as a
    STEP file (void cells too, optionally).
  - *Unstructured mesh*: tetforge on the CAD file's parts. **All parts**: Max / Min edge,
    curvature angle, cells across thin walls, gradation, feature angle (surface
    tolerance, radius-edge bound, dihedral target, smoothing, gap tolerance under More
    options). **Per part**: a table of the parts — whether to mesh each, and its own Max
    edge, Surface edge, Curvature and Cells across (blank = the all-parts value); filter
    it and set a column for all the parts shown at once. Meshing the deck's own cells
    (each built as a solid first) is under More options, for decks with no CAD file. Runs
    in the background with a live log and Cancel; the plotter shows the mesh in the CAD
    parts' colours, as Solid, Edges (solid with the tet edges) or Wireframe (the tet edges
    only). The report gives quality per region and Abaqus `.inp` / VTK downloads.
    **Replace geometry…** (after a confirmation) puts the mesh in the deck (manual
    §5.5.6): one pseudo-cell per part (its M and density), a background pseudo-cell, a
    fill cell (an RPP a little larger than the mesh) and the EMBED card; the `.inp` is
    written next to the deck (or downloaded when the deck has no file). *As the whole
    geometry* replaces the cells and surfaces (graveyard outside the box; data cards
    stay); *into universe u* (any universe of the deck, 0 = the problem itself) adds the
    fill cell there and cuts the box out of that universe's cells (`geometry S`, the
    card's layout kept; graveyard cells the box doesn't reach are left alone). Placing
    the same mesh again replaces the earlier placement.

- **Run** (tab): the one place things run — MCNP, the mesher and the Deterministic Solve
  — here or on a cluster. **What**: MCNP, Mesh (the Geometry tab's mesh settings; its
  *Mesh in the Run tab →* leads here) or Deterministic Solve (its tab's settings; *Solve
  in the Run tab →*). **Where**: *this computer* or *a cluster*. MCNP's own settings —
  the executable and environment variables (a table; `$VAR` expanded) — are used
  for runs and for the plotter's source points; MCNP here runs the command in the deck's
  folder (default `{mcnp} i={input} n={stem}. {files}`). Its cross sections are the xsdir
  the suite reads (Data tab): its folder is DATAPATH and `xsdir=<its name>` goes in
  `{files}` (a DATAPATH among the environment variables takes over). The files a run
  needs — the deck, an EMBED mesh's `.inp`, the weight-window file, READ / SSR files, the
  xsdir — are listed (found or not). *On a cluster*: user, host and the folder there (over SSH; a job gets a folder of
  its own), the scheduler (**Slurm, PBS / Torque, LSF, SGE**, or none: the script run in
  the background), nodes, MPI ranks, threads per rank, wall time, queue, account, and the
  lines that set up the environment there (`module load …`, `conda activate …`). The job
  script is a template, shown and editable under *Job script and scheduler commands*
  with the submit / cancel commands and the pattern that finds the job id; its
  placeholders are `{name} {nodes} {ranks} {per_node} {threads} {walltime}
  {walltime_hm} {queue} {account} {env} {folder} {command} {done}` (a line whose
  placeholder is empty is left out) and `{mpi}` in the command is the scheduler's MPI
  launcher. The job's files are copied up, the script submitted, the job followed (its
  output streams into the log every *poll* seconds), and the results copied back: MCNP's
  output files next to the deck, the mesh into the plotter, the solve into its tab. The
  mesher (tetforge's domain decomposition) and the solver (ordinates' angular
  decomposition: directions split among the ranks, the same answer as serial) run under
  MPI there; the cluster needs a Python environment with `ordinates`, `tetforge`,
  `numpy`, `numba` and `mpi4py` (e.g. `pip install -e ordinates -e tetforge mpi4py` from
  this folder) — the job imports only those, not the suite. **Stop** cancels the job
  (the scheduler's cancel command). Settings outlive the page (`settings.json`). Code:
  `runs/cluster.py`, `runs/meshjob.py`, `runs/dxsolve.py`, `tabs/run.py`.
- **Outputs** (tab): one MCNP run; its 3-D results are drawn in the plotter's Results view.
(In that view, **Geometry: mesh / ray trace** next to Export
HTML draws the deck's cells over the results either way, and **faint / solid** sets how
they sit on the results — solid geometry turns grey and half see-through while the
results are drawn as fog. Traced geometry and fog hide each other correctly; see
mcnpviz's README.)  Type a run's folder, or any one of its files (input, OUTP,
MCTAL, runtape `.h5`, EEOUT, PTRAC), and press Open; the other files are found by MCNP's
naming (manual Table 3.4: `name=foo` → `fooo`, `foor.h5`, `foom`, `foop.h5`; defaults
`outp`, `runtpe.h5`, `mctal`, `ptrac.h5`; EEOUT names from the deck's EMBED cards), and
each file is checked by its content. Several runs in one folder: pick one.
  FMESH results come from MESHTAL (any OUT= layout: COL, CF, IJ, IK, JK) or from the
  runtape (`out=xdmf`), and both show in the Results view.
- **Reactor** (Outputs, KCODE runs): the run at a **power** and its core's **buckling**.
  *Power*: thermal power, energy per fission (200 MeV), ν̄ → the source rate S = P ν̄ /
  (Q keff) neutrons per second (keff: MCNP's col/abs/track-length average); **Tallies
  shown: per second at this power** multiplies the tally list, the plot, the values and
  the plotter's FMESH / EEOUT results by S (F8 pulse-height tallies stay per source
  neutron). *Buckling*: the **core** is the real-world cells holding actinide material
  (at any depth of their fills). **Add the core tallies to the deck in the editor**
  writes, between two marker comments: an F4 over the core cells (∫φ dV: SD 1) and one
  per material over its cells in the core, each with E bins at 0.625 eV and FM bins
  Σt, Σa, Σf, νΣf (c = −1: the cell's atom density) and, per nuclide, f_i μ̄_i Σel,i on a
  helper material holding that nuclide alone (μ̄ = 2/(3A)), whose sum is the transport
  correction. After a run they give, homogenized over the core in one and two groups:
  Σt, Σa, νΣf, D = 1 / (3(Σt − μ̄Σs)), k∞, L² (M² = L1² + L2²), **B_m²**, ν̄ (filled in
  for the power). The **shape** (cylinder, box, sphere, slab; a hexagonal prism as the
  cylinder of the same area) is read from the run's deck and can be typed over, with
  the extrapolation distance (2.1312 D unless given): **B_g²**, the diffusion keff in one
  and two groups next to MCNP's, the non-leakage probability (MCNP's: keff / k∞, from
  the core's own neutron balance) and the buckling that gives MCNP's keff with the core's
  constants. Two-group Σ12 comes from the thermal balance in the fundamental mode (with
  B_g²). MCNP's FM cross sections leave S(α,β) out, so thermal D is that of free atoms.
  Under the tables, **the equations used**, typeset, each with the run's numbers in it
  (B_g² for the shape picked, d, k∞, L², B_m², the two-group Σ12, Σr1, L1², L2² and the
  root of the characteristic equation, keff). Code: `runs/reactor.py`,
  `tabs/outputs_reactor.py`.
- **Weight windows from FMESH** (Outputs): mesh-based weight windows from the run's mesh
  tallies (MAGIC, like mesh2ww, and more): tick one FMESH per particle (same mesh), set
  the options, Generate — a `.ww` (wwinp format) is written next to the run, opened in
  the plotter's Weight windows view and put in the Variance Reduction tab, where
  **Use this file in the deck** links it. Per particle and energy / time group, lower
  bound w = 0.5 · scale · (φ / φ_ref)^p: p the de-tuning power (0.7; 1 = straight MAGIC),
  φ_ref the flux at the SDEF POS voxel (or the maximum), so the source sits in a [0.5,
  0.5·WUPN] window. Voxels above the error limit (0.5) or never scored are *holes*: left
  analogue, filled from their neighbours (log-average, spread outward), or given the
  windows of the previous iteration's file (MAGIC iteration). Optional neighbour-ratio
  cap (raise bounds more than R× below a neighbour), scale; total only or every group
  (the top group's bound written as 1e36). Rectangular and cylindrical meshes, several
  particles in one file; refuses meshes with TR (MESHTAL coordinates are then in the
  mesh's frame). A table per particle and group: coverage, holes filled, bound range and
  decades, largest neighbour ratio, the bound at the source; warnings for thin coverage,
  steep neighbours and very wide ranges. Code: `runs/wwgen.py`, `tabs/outputs_ww.py`.
- **Tallies** (from MCTAL): every tally with its value at MCNP's TFC bin; plot any axis
  with more than one bin (energy, time, cosine as step histograms; cells / surfaces,
  user, segment, multiplier as bars), the other axes at a chosen bin, up to 8 cells /
  surfaces as series; per bin / per MeV / per shake / per lethargy; perturbations; the
  values table with totals; KCODE keff by cycle.
- **Convergence**: the picked tally's fluctuation chart in stacked panels against
  histories — the mean with ±1σ, the relative error with a 1/√N line, the variance of the
  variance with MCNP's 0.1, the figure of merit; the last half of the run (where MCNP's
  checks look) shaded — and MCNP's **ten statistical checks** of its TFC bin as a table
  (wanted, seen, ✓ / ✕). With the run's OUTP these are MCNP's own verdicts and chart;
  with MCTAL alone the six checks its chart allows are worked out here (how each was
  judged is in its tooltip) and VOV and the PDF slope say they need the OUTP.
- **Rebin** (energy, time, cosine): show the tally on a binning from the Modifiers tab's
  binning library, merging and / or splitting bins. A tally bin wholly inside a new bin
  goes in whole; one only partly inside is split assuming its tally is flat inside it
  (per unit lethargy for energy, per MeV for a bin from 0, per unit time / cosine). New
  bins past the tally's range, or needing a split of a time bin from −∞, have no value.
  The fine bins stay drawn faintly behind. A new bin identical to a tally bin keeps
  MCNP's relative error. Merged bins get one assuming the tally bins are independent
  (σ² = Σσ_i²; MCTAL holds no bin-to-bin covariances), and a warning on the result says
  this runs low: bins of one tally are positively correlated, and on a test problem it
  gave 0.68–0.96 of the true error for 2–16 bins merged. A split bin carries its tally
  bin's relative error and nothing for the assumed in-bin shape.
  **Add as a tally** puts a copy of the tally with that binning's card in the editor's
  deck (next free number of its type): the next run scores it with exact errors.
  Code: `tallies/rebin.py`.
- **3-D** (the plotter's Results view): mcnpviz's viewer (FMESH from the runtape, EEOUT, PTRAC; cut plane, error
  threshold, time player, legend, axes) with the problem's geometry, from: the input
  deck next to the outputs, or the input listing at the top of OUTP, or the Inputs
  editor's deck, or another deck file. A deck whose title is not the run's is flagged.
  "Open deck in editor" puts that deck in the editor.

## Deck history

A deck's revisions and their configurations, kept beside it and drawn in the plotter. The
switch is in the project browser (**History**, for the deck open in the editor); turned on
for a deck with none it starts one: `foo.mcnph` beside `foo.i`, the deck as it is r1.

- **Revisions and configurations.** Every commit is named and is one of two kinds, chosen
  when it is made:
  - a **revision** (`r4`, **New revision ↓**): a fundamental change, committed under
    whatever is checked out. Committing under an older revision starts a fork: a
    parallel line of development in its own lane.
  - a **configuration** (`r4.2`, **Configuration of r4 →**): the same revision set up
    another way — rods in / rods out, another source. It needs a name. Committed while a
    configuration is checked out, it is another configuration of the same revision
    (noted *from r4.1*); configurations are one level deep. Any configuration can be
    checked out and committed from as a new revision (its child).
  A revision left unnamed is named by what changed (the box's placeholder shows it).
- **A parameter study's cases** (Parameterization) are configurations of the revision
  whose text holds the study, drawn without being stored: a chip *9 cases ▸* opens them.
  Clicking a case commits it as a configuration (`case 4: MOX_2`, the generated deck)
  and checks it out; so does running it or filing an output of it (Generate's decks run
  elsewhere are matched by their echo). A revision committed from a case freezes it.
- **Depletion steps** (Bateman › Irradiate the deck): with a history, step 1's deck and
  each next one are committed as configurations of the revision checked out when
  depletion started (each *from* the step before) and written to `foo.i`; the deck must
  have no changes not committed at step 1.
- **What is kept**: `foo.i` stays the deck MCNP reads; `foo.mcnph` (JSON) holds every
  committed text (zlib-packed when long), which record is checked out, and per record its
  name, comment, filed outputs, and for a configuration its revision, what it came from
  and its source (named, case, step). Which record `foo.i` is, is worked out by comparing
  texts (line ends, trailing spaces and trailing blank lines don't count) and shown in
  the editor head (`foo.i · r7`, `r7.2 (rods out) + changes`) and the drawer. History
  files from before configurations read as they are: their branches are forks.
- **The drawing**: revisions top to bottom, oldest first, one lane per line of
  development. Each revision: its point, id, name, outputs filed, when, and what changed
  from its parent in MCNP's terms — `+2 cells`, `F4 energy bins changed`, `−F5`, `+M2`,
  `source changed`, `NPS 1e6 → 1e7` (cards compared by number and by their entries:
  spacing, keyword case, comments and line breaks don't count); under it, its
  configurations left to right, in lines as wide as the view: named ones (teal), study
  cases (green), depletion steps (amber; a run's steps behind a chip, open), filled once
  outputs are filed, hollow before, faint for a case not committed yet. The checked-out
  record is ringed (`◀ foo.i`, or `◀ foo.i is r4.2` on its revision); revisions committed
  by a run are diamonds; changes not committed are a hollow point at the bottom.
  **Clicking** a revision or configuration checks it out: `foo.i` and the editor get its
  text (with changes not committed you are asked first: commit them as a revision or a
  configuration, discard them, or cancel).
- **The card** beside the drawing is the checked-out record: what it is (a revision and
  what it came from; a configuration, of which revision, from what, its case's values or
  its depletion step), its comment (editable), its outputs (each checked against its
  SHA-256: ✓, changed, missing), what changed from its revision (or its parent) and every
  line of it, and the changes not committed yet.
- **Runs**: Run (MCNP, here or on a cluster) of a deck with changes not committed asks
  first — a new revision, or a configuration of the checked-out revision (the last answer
  is the default) — then runs; a deck that is a record (or a study case) runs as it. The
  run's outputs — the files the project browser counts as this deck's, written since the
  run started — are moved into `foo.history/<id>/` and recorded with their SHA-256.
- **File outputs**: MCNP's printed output echoes its input deck (`    12-       line`);
  the echo of each output in the deck's folder is compared with the records and the
  study cases, and the outputs that match one — with the files of the same run (same
  name, other roles) — are filed under it.

Code: `history/store.py` (the file, records, cases, layout, outputs, echo matching),
`history/diff.py` (what changed), `tabs/history.py` (the view; runs: `run_question`,
`commit_for_run`, `before_run`, `after_run`, called by `tabs/run.py`; depletion:
`depletion_base`, `commit_step`, called by `tabs/bateman.py`).

## Built-in documentation

The interface explains itself, so the MCNP manual need not be open beside it:

- **Tooltips on every control.** Rest the pointer on a box, list, button or switch for a
  third of a second: a themed box says what it is, what the GUI writes for it, what MCNP
  makes of that (with the manual's section where it helps) and what to watch out for.
  Catalog cards' fields (Physics, VR, Reports …) give the manual's entry name, what it
  does, its choices and what a blank field means (MCNP's default).
- **ⓘ beside each section title**: what the section is for and the physics behind it
  (what a tally measures, what KCODE cycles are, how weight windows split and roulette …).
- **Card summaries**: a catalog card's title says what the card does and its manual
  section; ● marks the ones the deck has.
- **Table headers**: every column's header has a tooltip (units, how a value is worked
  out).
- **Fold-outs** (Cut planes, Conversion options, FT keywords …) say what is inside.

**Sections fold.** Click a section's title to fold it (its ⓘ stays); every tab's sections
are remembered folded or open per browser.

Code: the texts are in `mcnp_suite/ui/_help_texts.py` (SECTIONS, CARDS, TIPS, COLUMNS,
SUMMARIES, FIELDS); `ui/help.py` puts them on the layout; `assets/help_tips.js` sets the
titles on controls Dash gives no `title` (also those drawn by callbacks);
`assets/tooltips.js` shows titles in the themed box; `assets/sections.js` remembers the
folds. `tests/test_help.py` fails if a control, column, section or card field has no text.

## The MCNP manual

**READ cards** (`READ FILE=name`, in any block) are followed: the views, the cell and
material lists and the checks see the file's cards (relative to the deck's folder; one
that can't be read is a warning). Cards that come from a file are listed but not edited
here — edit the file. Cell parameters without "=" (`imp:p 1`) are read too.

The **MCNP Manual** tab (the book at the bottom of the rail) shows the 6.3 manual's PDF in
the whole left half (the editor steps aside while it is open), drawn in the page by pdf.js
(`static/pdfjs`, pdf.js 4.10, Apache-2.0; `assets/manual.js`). It opens fitting one page to
the view; only the pages on screen are drawn (a canvas, a text layer, so text can be
selected and found, and the page's links: a section, table or reference link goes to its
place, a web link opens), and pages far off screen are freed. Zoom with − / + or the zoom
box, Fit page / Fit width, Ctrl/⌘ + wheel or a trackpad pinch (about the pointer), Ctrl/⌘
+ = / − / 0 over the page; a zoom stretches what is drawn at once and redraws it sharp
when the zooming pauses. The panel is the table of contents (the PDF's 455 bookmarks,
folding by part, chapter and section) and a search over the section titles; a title
scrolls to its page (the document is loaded once). The PDF isn't shipped: the first of
`$MCNP_MANUAL`, or a `*MCNP*Manual*.pdf` in `~/.mcnp-suite` or the suite folder, is
served at `/_suite/manual.pdf`. Code: `tabs/manual.py`, `manual_outline.json`.

## Numbers in boxes

Boxes that take a number refuse anything else: a catalog field whose MCNP entry is one
number (NPS, CTME, CUT, PHYS, PRDMP …), the per-cell parameters that are numbers (IMP,
VOL, TMP, PWT …), and the boxes for points and vectors (x y z, u v w, R H, i j k) are
marked red as soon as they don't hold a number (1, -2.5, .3, 1e6, 2.5E-3) and the deck
isn't changed ("NPS npp: “abc” isn't a number"). (`ui/widgets.NUM_RE`, `nums_pattern`,
`is_number`; `deck/cardspec.numeric`.) The boxes' `pattern` is compiled by the browser
with the `v` flag, where a `-` in a character class must be escaped (`[+\-]`): an
unescaped one made the pattern invalid and switched the check off.

## Themes

The palette button at the foot of the rail opens the theme editor.
- **Built-in themes**: *Light* (the original look) and *Nebula* (dark violet).
- **Roles**: every colour on the page comes from 14 roles. Backgrounds: background,
  secondary background, surface, elevated surface. Accents: primary, secondary,
  tertiary. Text: main, secondary, muted. Plus borders, success, warning and error.
- **Derived tints**: hover, selection, the editor's active line and the like are mixed
  from the roles, so a role edit carries through.
- **Live preview**: editing a role's hex previews it on the page at once. Contrast below
  WCAG guidance is flagged.
- **Save as** keeps a palette of your own; built-ins stay read-only.
- **Use this theme** stores the choice in `$MCNP_SUITE_LIBRARY/themes.json` and reloads
  the page, so figures, the 3-D views and the editor's syntax colours follow too: a
  dark background picks the editor's dark token palette.

How the colours get there:
- `ui/themes.py` serves the palette as CSS variables at `/theme.css`. The stylesheet and the
  tables' inline styles use only those variables.
- Dash's own components (dropdowns, sliders, radio items) get their `--Dash-*`
  variables from the same palette.
- Plotly figures take the paper, grid, axis and font colours, with data series in
  primary, secondary, tertiary order.
- mcnpviz's 3-D views take their background, panes and legend colours.

## Reports

What the run writes to its output file.

- **Print tables**: one row per PRINT table (Table 5.27), ticked if the run prints it.
  Ticking writes the shortest PRINT card giving exactly that set: no card for MCNP's
  defaults, a blank card for everything, else a positive list or a negative (“all but”)
  list, whichever is shorter. “always” tables can't be turned off; 161 / 162 go with 160
  and 87 needs 85. The filter row narrows the list; Select shown / Clear shown act on the
  rows in view; Defaults and Everything reset.
- **Per tally: print order and fluctuation chart**: a table of the tallies with **FQ**
  (the order of the bin letters F D U S M C E T in the printed tables; the last two are
  each table's rows and columns) and **TF** (which bin of f d u s m c e t the fluctuation
  chart and the ten statistical checks follow; J = the default), typed per tally and
  checked (letters, repeats, bin indices); a refused entry leaves the deck alone.
- **Cards**: PRDMP (print and dump cycle, MCTAL), PTRAC (particle tracks: file format,
  events, particle types, filters, how many — §5.13.6) and TALNP.

Elsewhere for run control: STOP (end on a tally's precision, NPS or CTME, §5.13.4) sits
with NPS and CTME at the top of Variance Reduction; RAND (the random-number generator,
seed, stride, the history to start at, §5.13.5) in Physics, above Debugging.

The debugging cards, LOST and DBCN, are at the foot of Physics (Debugging). DBCN x6 is the
detector / DXTRAN underflow limit: a point-detector (F5) or DXTRAN contribution whose
attenuation exceeds x6 mean free paths (default 80, 50–200) is dropped. x67 sets the
histories that fix the average contribution for the detector roulette. The detector
roulette itself (DD) is in Variance Reduction › DXTRAN.

## Deterministic Solve

The editor's deck solved by the suite's own discrete ordinates (S_N) code, `ordinates`
(sibling folder; equations in `ordinates/docs/math.md`). Two uses, picked at the top,
and the **Source**: the deck's SDEF, or the Sources tab's arbitrary source (its particles
binned by voxel and group; see *Arbitrary sources*):

- **Forward**: the deck's tallies per source particle, with no statistics. The error comes
  from the mesh, directions and groups instead. **Extrapolate** solves again with every
  voxel halved and reports the size of that error. Use it to scope a problem, check a
  deck before a long run, or sanity-check MCNP's answers. Result: the tallies in a table,
  the picked tally's spectrum, and a slice of the flux (Plotly).
- **CADIS** (one tally) / **FW-CADIS** (several tallies, or an FMESH): an adjoint solve
  aimed at the ticked tallies, written as `<deck>.cadis.ww` / `<deck>.fwcadis.ww` next to
  the deck (or in the project folder for an unsaved deck). **Open in Variance Reduction →**
  puts the file in that tab's file field and shows it in the plotter, where **Use this
  file in the deck** adds the WWP card. The slice shows the importance (adjoint flux).
  **Bias the deck's source (SB)** writes biased source distributions from the same
  windows (`source/adjoint.py`): an SB card on each of the SDEF's distributions,
  SB ∝ SP × the mean importance of the source particles that bin makes (40 000 drawn by
  the suite's sampler). MCNP biases distributions one by one, so this is marginal
  biasing: always unbiased (MCNP corrects each weight by SP / SB), exact where φ† is a
  product of one factor per variable. A built-in energy function (Watt, Maxwell …) is
  binned at the solve's group bounds inside its own range first (SI H; range and
  truncation kept); DS, SI A and SB functions are left as they are and said so. For a
  joint space–energy bias use an arbitrary source (below) with **Bias by**.
  **Window energy bins**: at most that many energy bins per particle in the file (empty:
  one per group); groups are merged where their importance is most alike, so the bins
  stay where it changes.
- **Phantom**: weight windows that converge what would get into a body — a vehicle, a
  shield — wherever it might be in this deck, without modelling it there (two geometries:
  this deck, the *ambient*, and each phantom's own deck; `ordinates/docs/math.md` §17).
  The **Phantoms** section (instead of Tallies) takes:
  - *phantoms*: pick one from the library and its target (an F4 of its deck), **Add**;
    several phantoms, or one with several targets, each converge together;
  - *Where it could be*: this deck's cells (none picked: anywhere);
  - *Phantom mesh*: voxels across its longest side and samples per voxel edge (its own
    mesh, fitted around its cells with material, vacuum around it), and *Its directions*.

  Each phantom gets its response function from one adjoint solve of its deck alone: its
  response per unit fluence of a plane wave from each direction (the target's uncollided
  part traced exactly, the rest by S_N with a first-collision source), buildup and all;
  averaged over directions (any orientation) it is a response function of energy, Ā.
  Then FW-CADIS over every voxel of the region, one tally per phantom with response Ā,
  so that in each voxel the part of the spectrum that would reach the target converges
  best. Written as `<deck>.phantom.ww`. Result: each phantom's Ā against energy, its
  response by where the radiation comes from (one group, a dot per direction), the map of
  its would-be response (what it would score if it were there, any orientation, per source
  particle) on the slice, and which file and History revision of the phantom was used. The
  tab lists what it assumes: the phantom doesn't change the field around it and the field
  is uniform over it (air, yes; water, no), any orientation, the S_N's accuracy on the
  phantom's own deck. Runs on this computer (not a cluster). Code:
  `runs/deterministic.build_body`, `runs/dxsolve.phantom`, `ordinates.phantom`.
- **Secondary photons** (CADIS / FW-CADIS of a MODE N P deck; on by default): the
  coupled adjoint already carries the importance of the photons neutrons make into the
  neutron windows (the n→γ production block, transposed); this shows it and uses it.
  - *The response's split*: how much comes from photons the neutrons make and how much
    from neutrons directly (an extra adjoint solve without the photon part, when the
    response has both).
  - *Where its photons are born* (birth contributon φn · P · φ†γ): by nuclide reaction
    (with its PIKMT weight), by material, by cell, and by the parent neutron's energy.
    Summed, it is the response's photon part — on the same mesh exactly the forward
    solve's photon tally.
  - *Maps* on the slice: the share of the neutron importance that goes through photons,
    the importance of the photons one neutron collision makes, where the photons are born,
    and the forward flux.
  - *PIKMT from the importance*: each nuclide's photon-production reactions sampled in
    proportion to the mean importance of the photons they make (best = 1, none below
    0.001, so every reaction stays possible and MCNP's weight correction keeps the game
    fair; nuclides not biased listed with 0, since MCNP makes no photons from nuclides the
    card leaves out). **Write a copy of the deck with PIKMT** puts `<deck>-pikmt.i` next to
    the deck: run it and the original with the same windows and compare the photon
    tally's figure of merit. PWT isn't written (MCNP ignores it with photon weight
    windows), nor SPABI (it would duplicate the photon windows at birth). Costs a forward
    solve for CADIS. Code: `runs/deterministic.secondaries`, `ordinates.secondary`.

What is read from the deck:
- **Geometry**: *Voxels sampled from the deck*, or *The deck's tet mesh (EMBED)* — picked
  when the tab opens on a deck that embeds an Abaqus mesh: its tets (first- and
  second-order, by their corners; wedges and hexahedra are left out with a note) are the
  solve's mesh as they are (`ordinates.TetMesh`, cell schemes LD / lumped LD / step),
  each with the material of the cell MATCELL maps its mesh cell to, placed where its fill
  cell's FILL and TRCL put it. Around the mesh is vacuum (its background cell and the
  rest of the deck aren't part of the solve). The box and voxel counts then give the grid
  the flux maps, FMESH tallies and weight windows go on (a tet solution averaged onto it).
  On tets: point sources get the same first-collision source as on voxels (the
  uncollided flux traced tet to tet, across any vacuum between pieces of the mesh, and
  linear in each tet), F5 is the same next-event estimate, F1 / F2 and fixed-coordinate
  (sheet) sources need voxels, extrapolation and the
  secondary-photon analysis aren't done, and the solve runs here (MPI shares out
  directions, which a tet mesh's sweeps couple). With voxels: a rectangular mesh, fitted
  when the tab first opens on a document (and on **Fit to the deck's materials**) to the real-world cells that hold material or
  are filled — the union of their surfaces' extents, read from the cards, rounded out to
  whole cm. Every voxel
  is sampled at s³ points with mcnpviz's CSG locator. A voxel holding several cells gets
  the volume-fraction mixture of their materials. Cells of zero importance, and anything
  outside every cell, become a black absorber. **Repeated structures** (U / FILL with or
  without a transformation, LAT=1 / 2) work like any geometry: the locator walks the
  universes, so each sample point gets its innermost cell, with that cell's material,
  density and importance (pins smaller than a voxel become part of its mixture — refine
  the mesh to resolve them). A cell of a universe is every instance of it at once: an F4
  or CEL on it covers them all. A path to one instance (`(1 < 10[0 0 0] < 20)`) can't be
  told apart, so such a tally is listed as unsupported and such a CEL is refused rather
  than read as a list of cells.
- **Materials**: tables are chosen exactly as MCNP chooses them (MX, suffix, NLIB, M0,
  xsdir order: the Materials tab's resolver) from the xsdir the suite reads (Data tab). They are
  collapsed to the chosen groups at the densities the cells use, with resonance
  self-shielding and free-gas or S(α,β) thermal scattering (MT cards). Collapsed tables
  are cached in `~/.cache/mcnp-suite/ordinates`.
- **Source**: SDEF, as far as a deterministic solve can take it:
  - POS fixed or a distribution of points;
  - CEL and X / Y / Z boxes as volume sources;
  - ERG as a value or a distribution (SI L / H / A, SP -2 Maxwell, -3 Watt).
  
  Direction biasing and surface sources are not used, and the notes say so.
- **Tallies**: F1 / F2 on PX / PY / PZ planes, F4, F5 and rectangular FMESH, with E bins
  and DE / DF dose functions. FM multipliers are not applied.

Every choice comes with its hint (the same registry `ordinates.options` holds):
- directions, cell scheme and scattering solver;
- acceleration (DSA / TSA);
- tolerance, groups and scattering order;
- self-shielding and thermal treatment.

Switching the mode loads that mode's preset. Solves run in the background (Cancel stops
them), with a log while they run.

## Arbitrary sources (RSSA)

Sources › *Arbitrary source (RSSA)* writes an MCNP surface-source file from **variables**
you define, for sources SDEF can only approximate with many dependent distributions.
Code: `source/generic.py` (the variables, their order, sampling), `source/rssa.py` (the
file format), `source/arbitrary.py` (writing, deck cards), `tabs/source_arbitrary.py`.

### Variables
- A **card per variable**, in two columns. Left, the nine the particle is made of —
  **x y z** (cm), **u v w** (direction cosines), **E** (MeV), **t** (shakes) and **wgt**
  (the weight, `\text{wgt}` in an equation) — marked *required* (primary colour), with no
  ✕; right, your own (**+ Add a variable** under them: a radius, angles, a shape
  parameter …), which can be removed again.
- While one of a card's equation boxes is being edited, the card lists the variables it
  can use without making a loop (**insert** x y z …; for a PDF its own variable and
  `v_{min}` / `v_{max}` first); a click puts the name at the cursor of the box you were in.
  Names are typed in an equation box: a letter (with a subscript, `R_1`), a Greek letter
  (`\nu`, `\varsigma`) or a word as `\text{name}`.
- Each variable is **Independent** or **Dependent**:
  - *Independent* is sampled, from **Discrete** (a value / probability table;
    probabilities are divided by their sum; one value is a constant) or a **PDF**: an
    equation p between two limits, divided by its integral over them. The limits are
    numbers or equations of other sampled variables' limits (`R_{max}`, `2R_{max}` — the
    same for every particle: a limit can't be a variable that takes a range of values;
    discrete values' limits are their smallest and largest); inside p they are `v_{min}`
    and `v_{max}`
    (only in v's own PDF). p may use other variables (then v is drawn from p given them,
    per particle) — e.g. E with PDF `e^{-(E-1-\nu)^2/0.01}` peaks at 1 + ν.
  - *Dependent* is an equation of other variables: `x = R\cos\nu\cos\varsigma`,
    `u = -x`.
  Variables may use one another in any order with no loop (named, `a → b → a`); the order
  they are sampled in is in the report. The user's sphere: R = 2 (one value), ς with PDF
  1 on 0 … 2π, ν with PDF cos ν on −π/2 … π/2 (a PDF of 1 crowds the poles: cos ν is the
  area element), x y z dependent as above, u v w = −x −y −z: inward on the sphere (u v w
  are normalised to unit length; the report says when they weren't).
- **Joint tables** (**+ Joint table (.npz)**): an array over several variables at once (a
  spectrum binned in energy and angle, say), so they keep their correlation, with each
  axis' values, in one `.npz` file (`numpy.savez`, no pickle):

  ```python
  np.savez("spectrum.npz", values=A, axis0=E_edges, axis1=mu_points)
  ```

  `values` is the array; `axisK` holds axis K's values: n + 1 edges for a histogram axis
  of n entries, n points (PDF) or n values (Discrete). The card takes the file (a path
  from the deck's folder, or a full path) and gives a row per axis: its **variable**
  (empty: the axis is integrated out), its **kind** (guessed from the count: n + 1 values
  are edges) and the values the file gives it (shown, not edited). The kinds:
  - *Histogram*: n bins between n + 1 edges, the variable uniform in a bin. The array holds
    each bin's **content** (a count or a probability, what `numpy.histogramdd` returns) or
    a **density** (content ÷ width) — chosen once per table;
  - *PDF*: a density at n points (n ≥ 2), linear in between (multilinear across PDF axes);
  - *Discrete*: probabilities of n values.
  Kinds mix freely across axes. Values that don't suit their axis' kind (count, order,
  finite) are said on the card. The entries must be ≥ 0 and need not add up to 1. Naming
  an axis x, y, z, u, v, w, E, t or wgt makes the table define that variable (its own
  card says it isn't used); any other name is a variable of your own, usable in
  equations (`w = \mu`).
  **Sampling (Rosenblatt)**: the first axis from its marginal, each next one from its
  distribution given those before it, in axis order, each by the exact inverse of its CDF
  with one uniform number. The marginal of the first k axes is the array contracted over
  the later ones with each axis' integration weights (1 for a discrete value or a bin's
  content, the width for a density bin, the trapezoid rule for PDF points — exact for the
  linear interpolant); the density is linear in each PDF axis and constant in each bin, so
  the distribution given earlier values is that marginal's slice at them (interpolated
  between the two neighbouring PDF points) — the exact conditional, with no binning of its
  own. A histogram axis picks its bin, then its place in the bin with the rest of the same
  uniform number; a PDF axis solves the quadratic CDF of its linear piece. Axes with no
  variable are integrated out the same way before sampling. (`source/joint.py`; its tests
  check the samples against the analytic inverse transforms of bilinear and mixed
  discrete / PDF / histogram tables, and the share of particles per cell against the
  array.)
- Starts as an isotropic 1 MeV point source at the origin: w with PDF 1 on −1 … 1, φ (a
  variable of your own) with PDF 1 on 0 … 2π, u = √(1−w²) cos φ, v = √(1−w²) sin φ.
- **Sampling is inverse transform only**: each sampled variable takes one uniform number
  per particle (a column of an n × d table), so quasi-random sequences work across the
  variables. A PDF that uses no other variable is tabulated on 8193 points (log-spaced when
  the limits span more than three decades) and its piecewise-linear CDF inverted exactly
  (a quadratic in the bin); a warning if the integral moves > 1 % at half the points. One
  that uses others is tabulated per particle on 257 points. A PDF that uses other
  variables but not its own is flagged (did you mean dependent?). Negative or all-zero
  PDFs, E ≤ 0, wgt ≤ 0 and u = v = w = 0 are errors on the variable's card.
- **Random numbers**: PCG64 (numpy's default), Philox, SFC64, Mersenne Twister, Sobol'
  (Owen-scrambled, or plain), Halton (scrambled), Latin hypercube (scipy.stats.qmc), or
  **your own function**: `module:function` or `path/to/file.py:function`, called as
  `function(n, d, seed)` and returning an n × d array in [0, 1) (checked). Sobol' is
  balanced in powers of 2 (the default counts are 16 384 for the preview, 1 048 576 for
  the file; the report says otherwise). `source/rng.py`.
- Every change re-samples a preview (16 384 particles): the report, x–y / x–z maps and the
  energy spectrum, and on each card a histogram of the variable, its range and mean, and
  its notes (how its PDF was sampled, ∫p).
- **Bias by** the Deterministic Solve's importance (its last CADIS / FW-CADIS windows,
  I = 1 / the window's centre weight ∝ φ†): a pool ten times the particles asked for (at
  most 5 million) is drawn from the variables, n particles are picked from it in
  proportion to wgt·I (systematic resampling) and each gets weight mean(wgt·I) / I — the
  true probability over the biased one, as MCNP corrects SB-biased particles, which is
  its window's centre for the source the windows were made for. Position and energy are
  biased together; given the pool the score's expectation is unchanged, and the pool
  itself is an unbiased sample of the source. Where the solve has no window the source is
  kept at 10⁻³ of the mean rate, so it stays complete. The report gives the pool's
  effective size and how many picks repeat one already picked.
- The **Deterministic Solve** can take this source (its *Source*: the arbitrary source):
  200 000 particles binned by voxel and energy group (`ordinates.density_source`), taken
  as isotropic (their directions are not used), particles outside the mesh or the groups
  left out (said so).

### The file
- Fortran unformatted records, MCNP6 `SF_00001` layout (6.0–6.1 or 6.2+ header), or any
  flavour (MCNP6, MCNPX, MCNP5) by copying the header of a file your MCNP wrote with SSW.
- Each particle is its own history (np1 = −N): tallies are per source particle, as with
  SDEF. With NPS = N each particle runs once; NPS < N subsamples, NPS > N reuses them at
  weight × N/NPS.
- Checked byte for byte against MCNP6 / MCNPX / MCNP5 files (`tests/data/rssa`, from PyNE).
- Run with `mcnp6 i=deck.i rssa=file`.
- The particles start wherever x y z put them: SSR's Detail 5 — with `TR=Dn` the source
  "is treated as a volume source (surface number not defined); the cell for the source
  particle is determined after transformation". So the records carry a dummy surface
  (9999 or the next free number, `9999 so 1e-3`, used by no cell) and the deck gets
  ```
  SSR OLD=9999 TR=D999      $ suite surface source
  SI999 L 999               $ suite surface source
  SP999 1                   $ suite surface source
  TR999 0 0 0               $ suite surface source
  ```
  (free distribution / TR numbers are chosen).

### Weights
- wgt per particle (any variable: e.g. a biased PDF with its correction written as a
  dependent wgt), × the **Strength** (e.g. particles / s → tallies per second); keep it in mind for
  weight windows, whose bounds are absolute.

### Point detectors and DXTRAN
MCNP's next-event estimators need the source's angular density toward the detector or
sphere. For SSR the only input is PSC: p(μ) ∝ μᶜ about the surface normal, the same for every
particle — no azimuthal, position or energy dependence (manual §5.8.9). Contributions from
collisions are exact either way; only the direct (uncollided-from-source) part is
approximated. Options, best first:
1. **Point detectors, exact**: bin by collisions with `FT5 INC` and `FU5 0 1e10`. Bin 0 is
   MCNP's direct contribution (approximate), bin 1 the collided part (exact). Replace bin 0
   by the direct term from the source's own densities: in a void,
   φ = (1/N) Σ wᵢ p(Ωᵢ→d | rᵢ, Eᵢ) / Rᵢ²; through material × exp(−Σ Σₜ ℓ). (Not yet in the
   suite: void is straightforward, attenuation needs the ray tracer's chord lengths and
   Σₜ(E) from ACE.)
2. **PSC**: p(μ) ∝ μᶜ about a surface's normal — it needs a surface source, and this one
   is a volume source (Detail 5): there is no normal to refer to, so use option 1.
3. **DXTRAN**: the direct part can't be split off (non-DXTRAN particles are killed entering
   the sphere). Prefer weight windows (Outputs › Weight windows from FMESH, or WWG), which
   work with any source, or keep the sphere far from the source (the manual: beyond
   ~4 radii of a spherical source the PSC error matters little).
4. **SOURCE / SRCDX subroutines**: exact inside MCNP, but they need MCNP's source code and a
   rebuild.

### Not supported
SYM (spherically symmetric) files; SSW CEL (KCODE fission-site) records; reading a file back for editing (the reader exists in `source/rssa.py`, not in the panel).

## Source particles

The plotter's **Source** switch draws the deck's first N source particles (histories
1 … N; 1,000 by default, up to 100,000). Two things can draw them, and the read-out at the
top left of the view says which one is on screen:

1. **The suite's sample of the SDEF**, at once (`source/sampling.py`, reading the cards with
   `source/sdef.py`). It follows §5.8 of the 6.3 manual: SI H / L / A / S with SP D / C / V / W and
   their SB biases; the built-in functions −2 … −41 (truncated or binned by SI, biased by
   an SB table or by −21 / −31); embedded distributions; DS H / L / S / T / Q; volume
   sources (Cartesian X Y Z, cylinder POS AXS RAD EXT, sphere POS RAD), sources on a
   sphere (uniform, or EXT = cosine from AXS), plane, spheroid (uniform in area) and
   degenerate volumes for other surfaces; CCC and CEL rejection with EFF; repeated
   structure paths (levels, lattice elements, ranges, U=m, positions in the PDS level's
   coordinates, unindexed lattice entries sampled from the FILL array); TR; DIR about VEC
   or the surface normal × NRM; weights. These are MCNP's *distributions*, not MCNP's
   points: which random number MCNP spends on which variable is set by an internal scheme
   the manual doesn't give ("complicated", §5.8.1), so no re-implementation can promise
   MCNP's points. It doesn't sample what MCNP takes from its own data (PAR=SF / SP / SD …
   energies, cosmic and background sources, BEM / BAP beams, POS=VOLUMER) and says so.
2. **MCNP's own points**, when MCNP is here (`source/mcnp_sample.py`). The deck is run with
   `NPS N`, `PTRAC FILE=HDF5 EVENT=SRC`, and `CUT:p t` just past the latest source time
   (so every particle stops as soon as it moves); NPS / CTME / STOP / PTRAC cards of the
   deck are dropped and nothing else changes — RAND (GEN, SEED, STRIDE, HIST) included —
   so histories 1 … N start exactly as in the full run (each history's random numbers
   start from its own seed, §2.11). It runs in a scratch folder whose files link to the
   deck's folder (mesh, READ, SSR and weight-window files are found), and the source
   events (position, direction, energy, time, weight, particle) are read from the HDF5
   PTRAC file. KCODE and CONTINUE decks have no SDEF source to draw.
3. **The KSRC points**, for a KCODE deck without SDEF: its first cycle starts at them
   (§5.8.10), so the plotter draws them as they are, the first N (directions isotropic;
   energies are the fission spectrum's, MCNP's: grey). MCNP isn't run for these; an
   SRCTP file isn't read.

The suite's sample shows first; MCNP's points replace it when MCNP finishes (an edit
starts both again and stops a run in progress). Where MCNP is: the **Run** tab — the
executable (else `$MCNP_SUITE_MCNP`, else `mcnp6` / `mcnp6.3` / …
on the PATH), kept in the user library's `settings.json`; its cross sections are the
xsdir the suite reads (its folder as DATAPATH, its name on the execution line). A run MCNP stops on shows its
fatal error under the suite's sample.

A source at a few points only (a point source, a few lines of points) would be a dot lost
in the geometry: each of its points is drawn as a ball of dots (2.5 % of the view across),
and the read-out says where ("all at (0, 0, 0) cm: drawn as a ball").

Points are coloured by energy (log scale; one colour for a single energy, grey where the
energy is MCNP's to decide), cut by the cut planes, and drawn inside see-through solids.

## Desktop window

`python -m mcnp_suite` (`desktop.py`) opens the suite in its own window, with a splash
while it starts, and stops the server when the window closes. On Windows,
`pythonw -m mcnp_suite` starts it without a console window.

The start is laid out so the slow parts overlap: the server's socket is opened first
(port 8052, or any free one), the app is imported and served in a thread, and meanwhile
the splash and the main window come up, the main window already loading the page (its
request waits in the socket's queue). The main window opens fully transparent (not
hidden: web engines throttle hidden pages, measured 60 % slower to first draw) and
turns opaque in place once the page reports it is drawn (`assets/desktop.js`: the editor
is up and Dash's first callbacks have settled), so it never shows half-drawn. If the
page never reports, it shows after 15 s anyway.

- **Closing**: with unsaved deck changes (the ● after the deck's name) closing asks
  first. Closing stops the server and ends the process, running jobs included.
- **Remembered**: the window's size, place and maximised state (`desktop.json` in the
  library folder, re-centred if its screen is gone) and the page's own storage
  (splitter and column sizes, recent outputs: `webview/`).
- **Icon** (`mcnp_suite/icons/`, built by `tools/build_icon.py` from its SVG): Windows
  takes `icon.ico` for the window and the taskbar (the suite gets its own taskbar group);
  macOS the Dock icon (`icon-macos.png`, on the macOS icon grid), and the app menu reads
  "MCNP Suite"; Linux `icon.png` (GTK / Qt). The browser tab gets `assets/favicon.ico`.
- **Needs** `pywebview` (in requirements.txt). macOS: nothing more. Windows: the WebView2
  runtime (part of Windows 10 / 11). Linux: GTK (`PyGObject` and WebKit2GTK from the
  system's packages) or `pip install pywebview[qt]`; with Qt the page's storage isn't
  kept between launches (its backend gives each window its own profile on one folder,
  and two windows then load nothing).
- Without pywebview, or with no GUI backend for it, the suite opens in the default
  browser instead (until Ctrl+C).
- `--debug` allows the web inspector. `MCNP_SUITE_TIMING=1` prints the start's timings.

## Testing

    python -m pytest -q                                   # unit tests (no browser)
    pip install pytest playwright && playwright install chromium
    python -m pytest tests/gui                            # the app in a real browser

**Unit tests** (`tests/`, ~580, a minute and a half): every engine module — the deck's
reading and edits, tallies and their units, materials and tables, sources and sampling,
the geometry (transforms, lattices and zones, boundaries, volumes, regions, grids, the
line check, the full check and its mathematics), runs and their files, the history,
depletion, nuclear data and its libraries, the Deterministic Solve (forward, CADIS, the
cluster job script run on its own) — and the pieces of the interface that are plain
Python (views that send only what changed, table queries, themes, help texts: a control,
column or section without one fails). Tests needing data that isn't in the repository
(ACE tables, a U-235 run) skip themselves. `tests/test_desktop.py` also launches the
desktop window headless (Qt offscreen, software WebGL) when pywebview's Qt backend is
installed, and closes it.

**Browser tests** (`tests/gui`, ~165, about 45 minutes here) start the app on a free port
with a throw-away library and project folder and drive it in headless Chromium: the
three panes and the fold, both splitters (drag, limits, double-click, keys, remembered
sizes), the drawer, a small window, every tab, the editor (typing, folding, Open, Save),
the Tallies table (add, dropdown picks, ticked rows, filter, sort; a tally inside
repeated structures, level by level), Materials (library filter, composition filter,
user copies, into the deck), Modifiers / Responses (new binning, E722 import, attenuators,
special treatments), the Bateman tab (an inventory, its views, kept as a decay source and
as a material; the deck's irradiation: the S_N plan from the Run tab, step 1's deck, an
MCTAL, the next step's deck), Source (distributions with their presets — the bias's too
—, a decay source added to the deck with its confirm, the arbitrary source's variables,
joint tables and file), source points in the plotter (the suite's sample, the count, the
cut, MCNP's own points from a stand-in MCNP, its errors), Physics / VR cards, the project
browser (tree, guard, save to disk), Outputs (a run, its tallies, convergence, rebinning,
the reactor's numbers, weight windows from FMESH, its deck into the editor), Geometry
(deck replace with confirm / cancel, CAD, meshing and both mesh downloads, cut-plane
presets, a cell hidden from the legend, the plotter's views), the Data tab (a new material
on the chart of nuclides, a nuclide's data, the cells' cross sections; the nuclear data
libraries: update, install, the XSDIR order, new rules reviewed, All shown), the history
(revisions, configurations, study cases, runs), Parameterization from placeholders to the
zip of decks, overlaps and gaps (the lines, the full check merged in, what the lines
missed, Stop), the grids and the exact FMESH share, collisions, the new-tally picker and
stray modifiers, dependents / renumbering, KSRC, repeated structures (pins and their
rings, lattices, picking and filling, axial zones at temperatures, zone copies rebuilt
after a hand edit), the Run tab (here, on a stand-in cluster, the command kept), boundary
conditions, transformations, volumes, the MT card, tally details and BURN, tooltips and
folding sections. `test_deck_sync.py` checks the deck and the tabs both ways: hand edits
of the deck reaching each tab's controls (the open tab at once, closed ones when opened)
and the controls no other test drives writing the deck. A test fails if a callback
returns an HTTP error, the page throws, the console logs an error, or the server prints a
traceback. Set `MCNP_SUITE_PYTHON` to run the app with another interpreter than pytest's
(e.g. a venv that has Dash but not Playwright). They skip themselves when Playwright is
missing.

**Finding what isn't tested.** Line coverage, the browser tests' server and the worker
processes included:

    COVERAGE_PROCESS_START=.coveragerc python -m pytest tests      # parallel = true in it
    coverage combine && coverage report

(with `[run] parallel = true`, `source = mcnp_suite`, `sigterm = true` in the file;
coverage's own `.pth` starts it in every Python process). And the callbacks no browser test
sets off:

    MCNP_SUITE_CALLBACK_LOG=/tmp/cb.log python -m pytest tests/gui
    python tools/callback_gaps.py /tmp/cb.log

On 2026-12-12 the browser tests set off 335 of the 359 server callbacks. Of the suite's
own, all but eight: *Select all* of six Tallies tables (one function, made per table and
tested on Binning), PIKMT's copy of the deck (it needs photon production tables) and the
libraries' Cancel (one `jobs.cancel`). The rest are mcnpviz's controls in the Results and
weight-window views and cut planes 2 and 3's presets (the same code as plane 1's), tested
in mcnpviz. Line coverage of the engine modules is 80–100 % (numba kernels and
per-platform desktop code aren't traced).

## Architecture

The editor text is the only input state. One callback (`app.dispatch`) writes it. Every tab
draws from the whole current deck: `parameterization.deck_model(text, preview)` parses it
once per text on the server (`deck.parse` keeps the last few) and the tabs read that.
Table edits reach `dispatch` through `data_timestamp` (user edits only), so the callback
graph stays acyclic. Geometry results reach the editor the same way: a conversion job
leaves the new deck in the `geo-converted` store and `dispatch` merges it into the editor
text. Long work (conversion, meshing, building the deck's solids, sampling) runs in
threads (`jobs.start`); OpenCASCADE shapes and meshes stay on the server (`jobs.STORE`),
the page only holds their keys. Long numerical work that would hold Python's interpreter
lock — the full geometry check, the FMESH's exact share outside the geometry — runs in a
process of its own (`jobs.start_process` → `python -m mcnp_suite.worker`: the arguments
go in as a pickle on stdin, progress comes back line by line on stdout, the result as a
pickle in a file; Stop kills the process), so the page stays responsive meanwhile.

    tab edits ──► dispatch ──► editor.value ──► deck-model (revision) ──► view-<tab> ──► open tab
                     ▲
    typing ──────────┘

**Only the open tab draws.** `deck-model` carries the deck's revision (a hash of the text and
the preview case). A clientside callback copies it into the open tab's `view-<tab>` store
when that tab was drawn from another revision; the tab's views take `view-<tab>` as their
trigger and the editor text as State. A hidden tab does nothing per edit and redraws once,
from the whole deck, when it is opened — it can't fall behind for good: there is no stream
of changes to replay, and Dash drops a redraw's result when a newer one was asked for.
Edits made in a table drawn from an older revision are refused by `dispatch` ("make the
change again"); card lists dim and take no clicks while they are redrawn. The plotter and
the arbitrary-source preview rebuild only when the parts of the deck they draw change
(`geometry.views.drawn_text`).

**What an edit costs.** Dash's renderer, in the browser, pays for every callback an edit
sets off — every component reruns its selectors at each step of each callback — and the
editor shares that thread, so the time goes there, not to the server. So an edit sets off
as few callbacks as possible:
- the editor reports its text after a 500 ms pause (`ui/editor.DEBOUNCE_MS`), and
  everything an edit changes outside the open tab — the deck's revision, its name (●), the
  study's cases, a renumbered tally's modifiers, the status bar's counts — is one callback
  (`app.deck_changed`);
- a closed tab's view set off by anything but its view store (a library changed, a
  background result arrived) draws nothing: its store is cleared instead, so it draws
  when the tab opens (`ui/drawn.closed`);
- a view sends only what changed (`ui/drawn.changed`, or `@drawn.view` on a callback: a
  digest per output, kept in the browser): a redraw that changes nothing re-renders nothing
  and sets off nothing chained (the Materials, Geometry and Tallies views; a table the
  user types in is drawn again in full after a refused edit);
  The Tallies tab's tables (the slowest on a big deck: every library item checked against
  every tally) are kept by the model as they read it (`tallyrows.memo`);
- a background job's poll declares only its progress: what a finished job made reaches
  its stores with `set_props` (declared, a conversion's path to the editor would have the
  renderer recheck the whole app at every poll); it polls every 0.5 s, every 1.5 s after
  the first 3 s;
- the plotter redraws after typing once the editor's keys have been quiet for a second
  (`geo-edit`); a tab's edit redraws it at once;
- the components hear of the store's changes once per burst (`assets/batch_render.js`):
  one edit makes some 300 changes to Dash's store (each callback asked for, sent,
  answered, its loading state), and at each one every component on the page (~2,600)
  checks whether it changed. The renderer's own bookkeeping still sees each change at
  once; the components are told when the burst is over (the next task), and at once for a
  user's own input (a key, a click). Half of what an edit cost the browser;
- the page's scripts that dress new elements (`help_tips.js`, `sections.js`) look only at
  what a change added, not the whole page.
- a table as long as the deck (cell assignments, volumes, areas, the per-cell tables)
  draws only the rows scrolled into view (`widgets.table(..., in_view=True)`: DataTable's
  virtualization, held to the table's width; see the design notes for why each rule).

**The page starts with the open tab.** A hidden tab's views don't run at page load
(`prevent_initial_call`): they run when the tab first opens. Callbacks whose first result
is what the layout already shows don't run at load either, the arbitrary source's
equation cards are drawn when the Source tab first opens, and the manual's contents are
one HTML block (`assets/manual.js` handles a click) rather than a thousand components —
Dash's renderer pays for every component on every callback. So the deck's model, then the
open tab, come first. Within one edit, the cards of a block are read once
(`deck.syntax.cards` keeps the last few blocks; each caller gets copies) and the cell
parameters once (`deck.cardio`), however many views ask.

    mcnp_suite/
      app.py            the shell: layout, rail, the writer (dispatch), save, plotter switching
      tabs/             one module per tab; a tab's sections are <tab>_<section>.py
        __init__.py     the rail (tab, label, module) and the tabs that write through dispatch
        geometry.py     + geometry_lattices (repeated structures, axial zones), _bounds
                        (boundary conditions), _check (overlaps and gaps), _regions
                        (highlighted), _grids (FMESH / MESH / WW grids), _transforms,
                        _volumes, _refs (cells and surfaces), _phantoms (Add a body,
                        the phantom library), source_points (plotter layer)
        materials.py    + materials_cells (assignments), materials_burn (BURN, ACT)
        data.py         + data_xs, data_nuclide (the views), data_libraries (nuclear data)
        source.py       + source_distributions, source_ksrc, source_arbitrary
        bateman.py      the Bateman tab (inventory, time, views, keep; irradiate the deck)
        tallies.py + tally_assign.py (what applies to each tally)   modifiers.py (Modifiers + Responses)
        physics.py   variance_reduction.py
        deterministic.py   parameterization.py   reports.py   run.py   manual.py
        outputs.py      + outputs_reactor.py, outputs_ww.py
        history.py      the deck's history (drawn in the plotter)
        cards.py        the card blocks and per-cell tables Source / Physics / VR / Reports share
      deck/             syntax (text), model (reading), edit (edits) re-exported as `deck`;
                        cardio, cardspec, refs, reports, study
      geometry/         cad, mesh, umesh, views, slices, tritrace (the plotter's drawings);
                        lattices, axial, unfold, transforms, boundaries, bcview, volumes,
                        regions, grids, bodies (Add a body); check (lines), certify +
                        certcheck (the full check)
      source/           sdef, sdefedit, functions, sampling, mcnp_sample, distributions,
                        equations, dependent, cellsample, decay, inventory (Bateman
                        solves), depletion (deck irradiation steps), ksrc, adjoint,
                        arbitrary, rssa, generic, rng, joint (tables, Rosenblatt)
      tallies/          tallycheck, units, reactions, definitions, tallyrows, edit, chains,
                        collisions, special (FT configurations), details (FS SD SF CF FQ TF),
                        attenuators, rebin
      materials/        matdb, nuclide_chart, burn, act, temperature
      runs/             runner, cluster, runfiles, project, mctal, convergence, wwgen,
                        deterministic + dxsolve + meshjob (jobs that also run on a cluster),
                        reactor
      history/          store (revisions, configurations, study cases), diff (summaries)
      ui/               widgets (sections, tables, fields …), tablequery, plots, themes,
                        theme_editor, editor (the only DashCodeMirror6 import),
                        project_browser, documents (the open documents), drawn (views
                        send only what changed), help
      nucdata/          elements, ident, xsdir, ace, resolve, xsview, thermal,
                        nuclide_data, libraries (nd_manager's port)
      library.py  jobs.py  worker.py  settings.py  siblings.py  desktop.py

Each package's `__init__.py` lists its modules. The packages under `tabs/` and `ui/` are
the only ones that import Dash; everything else is plain Python (text in, text out for
every deck edit). Callbacks are Dash's global ones (`dash.callback`), registered when a
tab's module is imported; `tabs/__init__.py` imports them all. The CSG evaluator is the
sibling package `mcnpcsg` (numpy only), shared with mcnpviz and cadcsg.

The editor's grammar (DashCodeMirror6) reads a placeholder (`{name}`, `{name:format}`,
signed `-{rho}`; `{{…}}` is literal) as one token wherever a number goes — cell, material
and surface numbers, densities, surface parameters, fractions, any value — drawn magenta
on a tinted ground, with a hover note; the deck checker doesn't flag it.

One way per task: placeholders are created by typing them in the editor and given values in
**Parameterization**; tallies are created in **Tallies**; binnings, multipliers,
attenuators, special treatments and responses are defined in their **Modifiers**
sub-tab and applied per tally in **Tallies** (FQ / TF in **Reports**); source
distributions in **Sources › Distributions**; pins and lattices in **Geometry › Repeated
structures**; runs in **Run**; materials added via
**Materials → Library**; neutron tables picked per ZAID and photon/electron
libraries per material in **Materials**.

## Depletion: planning, zones and the MCNP steps

How Bateman › Irradiate the deck works, for whoever changes it. The physics and the
bookkeeping are in `mcnp_suite/source/depletion.py` (no Dash), the geometry copies in
`geometry/unfold.py`, the nuclear data in `source/decay.py`, the Bateman solves in the
user's `bateman` package (CRAM-48), and the page in `tabs/bateman.py` (the plan runs as a
job from the Run tab). Tests: `tests/test_depletion.py` (unit), `tests/gui/test_depletion.py`.

### Inputs

- `Norm(mode, value, q)`: `"source"` — a fixed source at `value` particles/s (MCNP's
  tallies are per source particle, so rates × value); `"power"` — a KCODE deck at `value`
  W, the flux scaled so that Σ over the depleting regions of V · Σₙ Nₙ · R_{n,18} · q · MeV
  = power (q: MeV per fission, 200 by default). Only the depleting cells' fissions count:
  `check_cells` refuses a power whose fissile material isn't depleting.
- `Period(kind, seconds, level)`: the history, irradiation periods at `level` × the nominal
  strength or power, and cooling periods (no transport).
- `materials`: the M numbers that deplete (None: all). `zoning`: `{"level": lattice cell,
  "tol": 0.10}` or nothing.

### Regions

`initial_regions` builds a `Region(cell, volume, atoms, lib)` for every deck cell of a
depleting material that the S_N mesh's sample points find (a cell smaller than a voxel gets
the voxels its points fall in; a cell no point finds is left out, with a note). Atoms in
atoms/cm³ from the M card and the cell's density; `lib` the most common neutron library
suffix of its tables. Volume: the deck's VOL × the cell's placements
(`unfold.multiplicity`), else sampled — `box_volumes` throws 10⁶ points into
`model.guess_bounds` (the mesh box as a fallback) and counts each cell's share (all
placements). A cell placed n times is **one** region: the average of its placements.

Each region's composition is written back as its own M card (`write_materials`, numbers
from the next free thousand, `material_numbers`), between the comment lines
`c ---- depletion materials (written by the MCNP suite)` and `… end of depletion
materials`, and the cell is pointed at it with the region's total atom density. Nuclides
without a transport table stay in the inventory (Bateman keeps them) but out of the card;
one whose isotope has no table folds into its natural element's table when there is one
(`transport_rows`); below 1e-12 of the atoms they are left off the card.

### Phase 1: the plan (S_N stands in for MCNP)

`plan` → `_plan`. The S_N solve (`sn_rates`: the Deterministic Solve tab's mesh, groups,
quadrature and solver; `ordinates.forward`, or `ordinates.eigenvalue` for KCODE, warm-started
with the last k and flux shape) gives, per region, the voxel-volume-weighted group flux φ_g
and from the region's own cross sections:

- one-group per-atom rates R_{n,MT} = Σ_g σ_{n,MT,g} φ_g (1/s), every MT that bateman's
  `CHANNELS` transmutes, plus MT 1 (total, for "matters");
- isomeric branching per (n, MT): `decay.branch` averages ENDF's MF9/MF10 fractions over
  each group in lethargy and weights the groups by the reaction's group rate;
- the fission-yield energy per fissioning nuclide: `decay.fission_energy` = Σ_g r_g Ē_g /
  Σ_g r_g, r_g its fission rate in group g, Ē_g the geometric mean of the group's edges
  (the lower one at least 1e-5 eV);
- the region's one-group flux, and k (KCODE).

Each irradiation period is stepped with a predictor-corrector:

1. rates at the start composition (S_N solve) → `transmute` over h with them held
   (the *predictor* — what an MCNP step will do);
2. S_N at the predicted end composition → `transmute` again from the start with the
   start and end rates averaged (and the branching averaged, and the yield energies
   averaged) — the *corrector*;
3. `step_error`: the largest relative predictor–corrector difference among the nuclides
   that matter (≥ `SIGNIFICANT` = 1e-3 of the region's interaction rate or of its
   activity at the end); the step is kept if ≤ `tol` (`TOL` = 5 %), else redone shorter
   (h × max(0.2, 0.9 √(tol/err))); the next step is h × min(4, max(0.2, 0.9 √(tol/err)))
   (× 4 on no error). The first step is `first`, else 10⁻³ of the period (≥ 1 s); a step
   is cut at the period's end; at most `MAX_STEPS` = 400.

The corrector's composition carries on (it is the better estimate). A cooling period is a
single decay step (`transmute` with no rates). The schedule (`Plan.steps`: start, length,
error, the nuclide that limited it, redos, the largest flux change, kind, level, k) is the
output; the S_N inventories at each step's start (`Plan.guide`) are only a guide — MCNP
decides in phase 2. `Plan.notes` say what was left out, the isomers ENDF gives no
branching to (`nuclide_data.gap_text`), the yield energies, and the cells that deplete as
an average of their placements. `Plan.bounds` keeps the S_N neutron group edges (eV) for
phase 2's E bins.

`transmute(atoms, rates, seconds, products, yield_e)`: one `bateman.Problem` over the
region (ENDF/B-VIII.0 decay chains from `decay.bateman_data()`), with a `ManualData` layer
stacked on top for the step's isomeric branching (`set_products`) and fission yields
(`add_fission_yields`: `decay.yields_at(n, E)` — ENDF/B-VIII.0 NFY independent yields
interpolated linearly in energy between the tabulated energies around E, held at the end
ones outside them; the same `decay.interpolate_yields` the Data tab's Fission yields view
uses). Without an energy a fissioner's yields are at 0.0253 eV.

### Zones (Zone by a lattice)

A cell placed many times can only have one material, so the average above is all MCNP can
give it unless the placements get cells of their own. Every placement its own
(`unfold.unfold`) makes a core of millions of pins unwieldy; zones keep the deck growing
with the number of *zones*. `zoned_plan`:

1. **Per-element deck**: `unfold.unfold_zones(text, level, None, materials)` — every element
   of the lattice cell `level`'s FILL array (that holds a depleting material at any depth)
   gets one copy of each universe below it (the first element keeps the originals); report
   `{elements {n: {design, zone, index (i, j, k)}}, zones {element: its cells}, source {new
   cell: original}}`. The lattice must have a FILL array and be placed once
   (`unfold.levels` lists the candidates, outermost first — the page's default).
2. **Plan it** (`_plan(..., record=True)`): one plan over all elements; at every S_N solve
   `_compact` records, per region, its one-group flux and the per-atom rates of the
   reactions that matter (≥ `SIGNIFICANT` of its interaction rate).
3. **Group**: an element's record is a list over the solves of {original cell: {flux,
   "nuclide MT": rate}}; `_difference` is the largest relative difference of two elements'
   records over everything both have. Elements, brightest first (the first solve's flux),
   join the zone of the **same design** (the universe the element holds) they differ least
   from if that is ≤ `ztol` (`ZONE_TOL` = 10 %) against **every** member (complete
   linkage, so a zone never spreads past the tolerance); else they start a new zone. So an
   element by a reflector or a control rod, burning differently, gets a zone of its own;
   different designs never share one.
4. **Zoned deck**: `unfold_zones(text, level, zone_of, materials)` — the elements of a zone
   share one copy of each universe below them (the first zone keeps the originals); the
   FILL array is written out element by element and names the zone's universes; copies go
   at the end of the cell block under `c ---- ` comment lines (`… [1 0 0] (zone 3)`);
   per-cell data cards (IMP, VOL …) get each copy's value; #n and LIKE n BUT inside a copy
   are renumbered with it.
5. **The zoned plan**: the steps as planned (the limiting cell relabelled `cell 12 in
   [2 3 0]`), each zone cell's volume the sum of its elements', its guide inventories the
   volume-weighted average of its elements' cells, cells outside the lattice as planned.
   `Plan.zoning` = {level, tol, materials, zone_of {element: zone}, zones [{design, spread,
   elements}], hash (SHA-1 of the deck planned)}. Notes: elements → zones, the largest
   in-zone difference, and a warning when the mesh puts a median of fewer than 4 voxels
   in an element (too coarse to tell neighbours apart).

`zoned_deck(text, plan)` rebuilds the zoned deck from `Plan.zoning` (refusing a deck whose
hash changed: plan again); `start` applies it. The unfold engine (`_Engine`) claims
universes top-down from the real world with a policy per placement: shared (as written),
`PER` (a copy each) or a zone id (one copy per zone), memoised on (zone, universe), so a
universe below several elements of one zone is copied once. Refused (`ValueError`): U,
FILL, LAT or TRCL on data cards, FILL arrays with a transformation per element, more than
`LIMIT` = 200 000 new cells. Not done yet: splitting an element at a zone edge (half by
the reflector), zoning a lattice placed more than once (zone its parent).

Without zones, a cell placed n times stays shared: its rates are the average of its
placements in both phases (S_N: its voxels together; MCNP: F4 of a repeated cell sums the
placements over one placement's volume, manual §5.9.1.5.5, so `read_rates` divides by
`State.counts` = its multiplicity).

### Phase 2: the MCNP steps

`start(text, plan, xs_dir)`: the zoned deck, a `State` (the plan's steps, norm, region M
numbers, libraries, volumes, group bounds, the inventories at t = 0, placement counts),
and step 1's deck (`step_deck`): the regions' materials at the step's start and, for an
irradiation step, the rate tallies (`rate_tallies`, between `c ---- depletion rate tallies
(written by the MCNP suite)` and its end line): per region an F4:n on its cell, FM bins
`(1 m MT)` for every transported table × every MT its ACE file has that transmutes
(`transmuting_mts`), each through a single-nuclide material `m` (`M… <table> 1` — MCNP's
own continuous-energy per-atom rates per source particle), and E bins on the S_N group
edges. The user runs MCNP; `advance(text, state, mctal, xs_dir)` reads the MCTAL
(`read_rates`): the FM bins' totals × BARN → per-atom rates (÷ placements), scaled by the
strength or to the power with the run's own fission rates; per FM bin the E-binned line
gives the branching (`decay.branch`) and, for MT 18, the yield energy
(`decay.fission_energy`); the largest relative error among the rates that count (noted
over 10 %); k from the KCODE block. Bateman runs over the step with those rates held (no
corrector: MCNP is the truth, the plan sized the step for it); the inventory is pruned
below 1e-20 of the atoms; the next step's deck is written. A cooling step needs no run
(`advance` with no MCTAL). After the last step the deck carries the final materials.
`State` is saved beside the deck as `<deck>.depletion.json` (inventories of every step,
k per run), so the steps can stop and resume across sessions.

### Data

- Decay chains and half-lives: `data/decay/chains.json.gz` (ENDF/B-VIII.0 decay
  sublibrary); fission yields `yields.json.gz` (NFY: energies, independent and cumulative
  per energy); isomeric branching `branching.json.gz` (neutron sublibrary MF8/9/10, 100
  targets); built by `tools/build_endf.py`.
- Gaps: a reaction (capture, (n,2n), (n,p), (n,α), (n,np), (n,3n)) to a residual with an
  isomer living ≥ 1 min that ENDF gives no branching for goes entirely to the ground state;
  the plan lists them for the deck's nuclides (`nuclide_data.gaps`).

### Constants

`TOL` 0.05 · `SIGNIFICANT` 1e-3 · `ZONE_TOL` 0.10 · `GROW` 4 · `SHRINK` 0.2 · `SAFETY` 0.9 ·
`MAX_STEPS` 400 · `unfold.LIMIT` 200 000 new cells.

## Parameter studies

- **Placeholders** are single values, `{name}`; a name can appear on any number of lines.
  `{name:.4e}` formats numbers; `{{` `}}` are literal braces.
- **Groups link placeholders**: a group is a table, each row one case that sets every
  parameter in the group at once. Rows within a group are paired; groups multiply.
  One parameter per group = full factorial; everything in one group = hand-picked cases.
- **Derived values** are expressions of earlier parameters (`vol = 4/3*pi*{r}**3`;
  arithmetic, pi, e, sqrt/log/log10/exp/sin/cos/tan/abs/min/max/round — nothing else).
- The study is stored **in the deck**, after the blank line that ends the data block
  (MCNP ignores it), between `c ---- parameter study ...` markers, as readable `|` tables.
  Open/Save carry it; anything advanced (renaming or reordering groups) can be done there.
- **Generate**: decks named by the pattern (`{n}`, `{label}` = case labels joined by `_`,
  or any parameter, with format specs), the study block removed, `c case n: ...` after the
  title, plus `manifest.csv` (n, file, group labels, every value). Blocked while any
  placeholder has no value or any deck has an error (empty value, bad expression, cell
  using an undefined material, material without density, line > 128 columns after tabs
  expand to 8-column stops); non-ASCII characters are warnings (MCNP reads them as
  blanks). Limit 5,000 decks.
- Panels read the **preview case**; edits always go to the template. Material edits are
  refused on an M card that contains placeholders (edit it in the editor).

## Tally units and consistency

`result = base × FM × DF`, per source particle.

| tally | base | `*F` | `+F` |
|---|---|---|---|
| F1 | particles | MeV | |
| F2, F4, F5 (fluence) | 1/cm² | MeV/cm² | |
| F6, F7 | MeV/g | jerk/g | +F6 MeV/g (collision heating) |
| F8 | pulses | MeV | +F8 charge |

FM (manual §5.9.7) is read with its full grammar: bin sets of multiplier sets
`c m (list) (list) …`, special sets `c k` (k = −1 1/weight, −2 1/velocity [sh/cm],
−3 σ of the first interaction [b]) and attenuators `c -1 m px …`; in a reaction list a
space multiplies, `:` adds and `#` subtracts, multiply first, one bin per list; `T`/`C`
flags. c < 0 is |c| × atom density `1/(b·cm)` on F4 only. R units come from the reaction
catalog (σ in b, H and Q in MeV, ν dimensionless, MT 301/443/444 in eV·b); only like units
can be added. DF units are parsed from the response's units string; DE0/DF0 and DFn IC=…
are read too.

Checks (✕ error refuses the pick · ⚠ warning · info):

- ✕ FM on F8; ✕ anything but a constant on F6/F7; ✕ F7 for a particle other than n;
  ✕ cosine bins on anything but F1/F2; ✕ response or multiplier for another particle;
  ✕ negative R not in Table 5.19 for the particle; ✕ sum of unlike units; ✕ FM or
  attenuator material missing; ✕ m = 0 (FMESH only); ✕ k = −3 on electrons; ✕ FM syntax;
  ✕ "cell material" when cells are void, mixed, or the tally isn't a cell tally
- ⚠ c < 0 off F4; ⚠ *F with a per-fluence response (fluence-to-dose expects F); ⚠ MeV
  twice; ⚠ cosine bins on F2 (MCNP warns too); ⚠ positive MT missing from a nuclide's ACE
  MTR list (needs a loaded xsdir; MT 1 and 2 always exist); ⚠ response without units
- info: *F meaning, F8 energy bins are pulse-height bins (and the recommended
  `E8 0 1e-5 …` zero/epsilon bins), positive R looked up in the table, barns left over
  with a plain constant, FM material differs from the cell's, response end values held
  outside its table, response inherited from DE0/DF0

Every rule is cited to the MCNP 6.3.2 manual in `docs/manual-verification.md`.

## Table selection (Materials)

For each component and particle class MCNP needs (from MODE), in decreasing priority
(manual §5.6.1):

1. a full table identifier on the MX card for that physics (`MX1:n j 8017.80c`);
   an MX target without a library substitutes the target and resolves on down; `MODEL`
   means physics models, no table
2. a full table identifier on the M card (`1001.80c`, `H-1.80c`, `U-238.Lib80x-293.6K.c`)
3. the xLIB keyword on the M card (`nlib=80c`; `80`, `.80c` and `80c` are the same)
4. the same keyword on `M0`
5. otherwise the first matching entry in xsdir (shown with its line number); if none
   matches, MCNP stops with an error (§2.3.1)

Targets may be written as ZAIDs, SZAIDs or names (`92238`, `1043099`, `Tc-99m1`; Am-242
swap honoured); they meet in one internal key. The directory searched is xsdir plus the
deck's XS cards; AWTAB overrides atomic weights. Photoatomic and electron data are atomic
(A = S = 0), so they're chosen with `plib=`/`elib=` on the material; neutron tables are
chosen per component. A requested table that isn't in the directory is shown in red and
left out of the plot.

## Cross-section plots

What is plotted (Data tab): in Deck cells mode, the materials of the cells picked (or
ticked in Cell assignments and sent with View in Data), each at the density its cells use
(one curve per material and density, named `M2` or, when M2 is used at two densities,
`M2 · 7.8 g/cm³`; hover gives the cells); in New material mode, its nuclides' σ and, with a
density, its Σ ("new material").

Each plot (neutron, photon) has two y-axes on a shared log energy axis:

- left: microscopic σ (b) for each ticked nuclide and each reaction;
  colour = element (lighter shades for its isotopes), dash = reaction
- right: Σ_r (cm⁻¹) of each material or, with the toggle, λ_r = 1/Σ_r (cm)

The nuclides drawn are those ticked in the Data tab's Constituents: each ticked nuclide's
tables (an elemental table for its element). In a problem without neutrons the entries
are elements (photon tables are per element). Reactions are the
chips; the line style of each is drawn under them, not in the figure's legend, which
lists the nuclides (grouped by element) and the materials. Neutron reactions: total,
elastic, inelastic (σt − σel − σa − σf), absorption (ACE disappearance, excludes
fission), fission (MT18 or 19+20+21+38). Photon: total, coherent, incoherent,
photoelectric, pair.

Natural elements (ZZZ000): if xsdir has the elemental table it is used as-is.
Otherwise MCNP would stop with an error; for reference the panel shows the element as
its natural isotopes (IUPAC 2016), each resolved with the element's suffix / NLIB / M0 /
first-in-xsdir, and says so. Isotopes without a table are listed in red and left out of
Σ (the note gives the excluded atom %).

## Formulas

1. weight → atom: `a_i = (w_i/A_i) / Σ_j (w_j/A_j)`; atom → weight: `w_i = a_i A_i / Σ_j a_j A_j`
2. M card fractions: all positive = atom, all negative = weight; AWR from AWTAB, else xsdir
3. natural breakout: `a_iso = a_element × abundance`; element AWR from xsdir, else abundance-weighted
4. number density: ρ < 0 (g/cm³) → `N = |ρ| · 0.59703109 / Σ a_i AWR_i` (MCNP's Avogadro
   number per neutron mass, §4.1); ρ > 0 → `N = ρ`; `N_i = a_i N` [atoms/b·cm]
5. macroscopic: `Σ_r(E) = Σ_i N_i σ_i,r(E)` on the union energy grid over the common range [cm⁻¹]
6. mean free path: `λ_r = 1 / Σ_r` [cm]
7. interpolation: neutron lin–lin, photoatomic log–log (σ = 0 below thresholds); repeated edge energies split; no extrapolation
8. display: min/max per log-energy bin (700 bins) so resonance peaks survive
9. dose response: `DF(E) = E · (μen/ρ)(E) · 1.602176634e-10` → fluence × DF = Gy (μen/ρ from NIST)

Photoatomic ACE stores ln σ; a stored 0.0 means σ = 0.

## External projects

- **MontePy** (INL, MIT, pure Python): round-trip parser for cells, surfaces,
  materials; no tally/source editing, no output reading. Borrowed: the library
  precedence chain above. Candidate for M-card parsing.
- Reaction catalog: MCNP special numbers from the MCNP 6.3.2 manual Table 5.19 (neutron
  −1…−9, photoatomic −1…−6, photonuclear 1–4 and 18, proton ±1…±4, electron 1–13);
  MT symbols per ENDF-6 Appendix B as listed in OpenMC's `REACTION_NAME` (definitions
  written here).
- **MCNPTools** (LANL, BSD-3, C++/SWIG, CMake build): official MCTAL/MESHTAL/PTRAC
  reader. Not a dependency (it needs a C++ build on each machine): `runs/mctal.py` follows its
  `Mctal.cpp`, and `tests/test_mctal.py` checks the values its own test suite expects on
  its real MCNP MCTAL files (copied into `tests/data/mcnptools/` with its licence).
  FMESH results come from the runtape, not from MCNPTools' MESHTAL reader.
- Surface-source format: LANL's primer (Trahan, LA-UR-16-20109), MCPL's `sswread.c`
  (Apache-2.0) and PyNE's `SurfSrc` (BSD) were read for the layout; `source/rssa.py` is written
  here. PyNE's four MCNP-written test files are in `tests/data/rssa/` with its licence;
  `tests/test_rssa.py` rewrites each byte for byte and reproduces MCNP's summary tables.

## Data

`data/pnnl15870r2.json` is the full PNNL-15870 Rev. 2 compendium (April 2021): 411
materials with formula, density, atom density, molecular weight, CAS, source notes, and
isotopic and elemental compositions as weight and atom fractions (ZAIDs as printed).
It is regenerated from the PDF with

    pdftotext -layout PNNL-15870Rev2.pdf pnnl.txt
    python tools/pnnl_extract.py pnnl.txt data/pnnl15870r2.json

Checks (`tests/test_compendium.py`): all 411 entries, every composition sums to 1 (the
report's own Li-6/Li-7 weight fractions for #192 Lithium and #196 Lithium Hydride sum to
0.996; MCNP renormalizes). Materials the report gives only by element (the uranium and
plutonium grades) already list isotopes there, so both forms are the same. Entries the
report rounds to 0.000000 are left off the M card. Library M cards carry the name as a
`$` comment and a `c PNNL-15870 Rev. 2, #n` line above, so the panel can tell a material
is already in the deck.

`data/responses/`: `mcnp_appendix_f.json` (the 38 dose-function listings of the MCNP 6.3
manual's Appendix F.1, parsed by `tools/build_responses.py`), `openmc_icrp.json`
(OpenMC's ICRP-116 and ICRP-74 tables, MIT) and `demo_unit.json`, a flat placeholder.

`data/decay/` (see its README.md): `chains.json.gz` (ENDF/B-VIII.0 decay sublibrary:
3,820 nuclides, their modes, branchings and daughters), `yields.json.gz` (ENDF/B-VIII.0
neutron-induced and spontaneous fission yields), `branching.json.gz` (isomeric
branching, MF8 / MF9 / MF10 of the neutron sublibrary), `states.json.gz` (levels, spin
and parity, mode Q values, mean decay energies), all from `tools/build_endf.py` and NNDC's
ENDF/B-VIII.0 files; `lines.json.gz` (emission lines from UKAEA decay_2012 via
actigamma, `tools/build_decay.py`) and `sf.json` (spontaneous-fission Watt spectra and
yields, the manual's Listing 5.29).
