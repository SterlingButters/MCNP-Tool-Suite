# MCNP GUI suite — design notes

Running record of decisions for the Dash-based MCNP GUI. Code lives in
`~/Documents/MCNP Tool Suite/gui/mcnp-suite/` (extracted from the earlier zip), next to
its sibling packages `cadcsg/`, `tetforge/` and `mcnpviz/`.

## Goals (from the user)
- Plotly Dash app; DashCodeMirror6 editor is the centre of the interface (2026-11-12: the
  plotter took the centre; editor on the left).
- Minimal UI; never two ways to do the same task (editor ↔ panel sync excepted).
- Panels stay synchronized with the editor (e.g. "Add tally" writes the tally).
- See binning / multipliers / responses for all tallies; batch-assign responses.
- Material library from the PNNL compendium; response library from NIST μen/ρ
  (2026-11-12: + ICRP/ANSI dose built-ins, ASTM E722 import).
- Mixer to plot material cross sections; formulas to be confirmed by the user.
- xsdir parser that explains which tables load and guides picking (writes the suffix).
- Cross-section plots should pull from the xsdir/ACE data.
- Live 2D/3D geometry plotter (built earlier) — placeholder for now; superseded
  (2026-11-06) by the Geometry tab.
- Geometry (2026-11-06): a Geometry tab beside Tallies / Materials / Modifiers holding
  the CSG ⇄ CAD converter, the tetforge meshing interface with its options (min / max
  edge, curvature refinement, …) and the dash-vtk viewer of the meshed CAD / CSG. The
  dash-vtk viewers get a coordinate-system reference in the bottom-left corner.
- Top-level Inputs and Outputs views (2026-11-12: replaced by tabs on a right-edge rail).
- Materials (2026-11-04): searchable single-select material dropdown (not radio rows);
  show isotopes and their chosen library; natural elements broken out by abundance;
  separate neutron and photon plots; per-isotope microscopic σ for each reaction type on
  the primary y-axis, mixture macroscopic Σ on a secondary y-axis, and a mean-free-path
  toggle on the secondary axis.
- Responses (2026-11-04): same pattern as materials (dropdown + plot), simpler; easy
  upload / search / save / recall.
- Modifiers (2026-11-04): binning and multipliers join responses; be very upfront about
  units/consistency when combining multipliers, responses and *F tallies; multipliers
  offer all MCNP special reaction numbers and all MT numbers with definitions.
- Tallies (2026-11-04): all tallies shown up front; easy assignment of defined binning,
  multipliers and responses; one binning per axis (E/T/C), one response, one multiplier
  per tally; small footprint but easy to find the right item.
- "Expand to isotopes" button: maybe later, not now (2026-11-04).
- Parameterization (2026-11-05): placeholders like {name} in the deck, ranges/values
  assigned per name, "generate decks" exports all permutations; must allow varying more
  than one parameter at a time (not only full combinations of single parameters).
- MCNP manual (2026-11-05): the 6.3.2 manual (LA-UR-26-23119 Rev. 1) is in the linked
  folder; verify everything against it.

## Architecture
- Editor text is the only input state. One callback (`dispatch`) writes it;
  panels render `deck.parse(text)` — of the preview case when a study exists. Only the
  open tab renders; a hidden one catches up from the whole text when opened (see
  "Restructure and speed").
- Table edits reach `dispatch` via `data_timestamp` to keep the callback graph acyclic.
- Library names round-trip as `$ bins=` / `$ fm=` / `$ response=` comments on the E/T/C,
  FM and DE cards. Names must be ASCII (they're written into the MCNP input).
- All figures are plain Plotly dicts built in `ui/plots.py` (testable without plotly).
- `tallies/tallycheck.evaluate` is the single source of units and issues; Apply previews use the
  same code on a what-if copy of the tally, and `apply_action` refuses error-level results.
- Parameter study stored in the deck after the data-block terminator (MCNP stops reading
  there, §4.2), between `c ---- parameter study ...` markers, as `@group` + `|` tables,
  `@derive`, `@pattern`. Open/Save carry it; generated decks strip it.
- Targets in any form (ZAID, SZAID, `H-1`/`U238`/`Tc-99m1`) meet in one ZAID key
  (`nucdata/ident.py`); the directory searched is xsdir + the deck's XS cards.

## Decisions
- Editor (2026-11-06): DashCodeMirror6 (`dashcodemirror6.Dashcodemirror6`, the suite's own
  component) wired in through `editor.py` with `value` as the one shared state, light
  theme, 128 columns, 300 ms debounce; its `diagnostics` feed the status bar (errors and
  warnings only; info notes such as the study block after the data block are left out).
  It had never been built: the boilerplate webpack config emitted the source map twice
  (`devtool: 'source-map'` + SourceMapDevToolPlugin); fixed with `devtool: false`. R and
  Julia wrappers are no longer generated.
- Resizable side panel (2026-11-06): drag handle between editor and side panel
  (`assets/splitter.js`, CSS variable `--side-w`, min 340 px side / 320 px editor,
  remembered in localStorage, double-click / Home resets to 580 px, arrow keys move it);
  fires window resize so CodeMirror and the vtk.js view re-layout.
- Tabs: Tallies · Materials · Modifiers · Parameterization · Geometry. The Plotter
  placeholder is folded into Geometry (one place to look at geometry).
- Geometry tab: one viewer, three sources (Deck = the editor's cells via cadcsg,
  CAD = the open file, Mesh = the last tetforge mesh), one cut plane and legend for all.
  Material cells only in the Deck view (void cells would hide everything inside them).
- Ray-traced geometry (2026-11-12): complex repeated geometry is beyond both meshed
  paths (cadcsg flattens lattices into one solid per element; marching cubes blurs
  anything under a grid step), so the deck's cells can be ray traced instead. One viz
  engine is kept: the tracer (`mcnpviz/raytrace.py`, numba; rays walk cell to cell through
  universes and lattices like MCNP's own tracking) is only a data source; its picture
  (colour PNG + 16-bit depth PNG) is drawn into the dash-vtk View's own WebGL 2 canvas
  after each vtk.js frame, writing `gl_FragDepth`, so vtk.js's grid, axes, voxels and
  tracks depth-test against it (`mcnpviz/rtview.py`). Camera, cut planes, legend and axes
  are untouched. Stand-in = the meshed cells while the camera moves; quick pass, then a
  2 × 2 supersampled pass, both sized from the measured rays per second.
  - Geometry tab: Deck → Solids | Ray trace (`geometry.TracedDeckView`, same interface as
    `GeometryView`; job kind `trace`; no cadcsg). Export STEP / Mesh still build solids.
  - Outputs 3-D and the standalone viewer: Geometry: mesh | ray trace in the cut bar. Over
    results the traced geometry is the faint overlay with outlines; results stay meshed.
  - Requests are numbered per page load (`page`, `seq`); the server drops superseded ones.
  - Traced geometry with results drawn as fog (2026-11-12, user request: use the two
    side by side). The picture is drawn inside vtk.js's frame, not on top of it: its
    depth (vtk.js's 16-bit r/g encoding) into the forward pass's off-screen opaque-depth
    buffer, which the volume mapper reads to stop its rays, and its colour after the
    opaque pass, before translucent actors and volumes. vtk.js objects are frozen, so the
    hook wraps `bindFramebuffer` / `drawArrays` / `drawElements` on the WebGL context and
    reads `getCurrentOperation()`; colour is never drawn into vtk.js's picking buffers.
    A test pins the vtk.js strings this relies on; without them it falls back to drawing
    on top.
  - Geometry over results: **faint | solid** (mesh and ray trace alike). User request:
    with fog on, solid geometry is greyscale and ~50 % opaque ("ghost": luminance, lifted;
    faces and cut faces 50 %, outlines opaque — only outlines enter the fog's depth).
  - dash-vtk's hover picking threw on volumes (null prop) — fog is now `pickable: False`.
- Cut solids are solid (2026-11-12, user report: the deck's sphere cut in half looked like
  a bowl). Deck → Solids (cadcsg parts) and CAD clipped the surface triangles but never
  filled the section. `TriangleGeometry.section_caps` fills each closed part's cut loops
  exactly (even-odd trapezoid sweep with breaks at every loop vertex, so holes in hollow
  parts stay open; each plane's face clipped by the others) into the `caps` layer. The
  same fill (CSG: point-classified caps; UM: section_caps) goes under mcnpviz's *solid*
  geometry over results, which also leaves void cells out.
- TR / TRCL / FILL verified end to end (2026-11-12, user request). `mcnpviz/tests/tr_oracle.py`:
  one deck using every form (*TR degrees; TR m = -1; two rows; two columns via J; a row and
  a column (5 values); one vector; left-handed nine; TRCL = n; LIKE BUT *TRCL; FILL with a
  transformation; TRCL'd filled cell + TR'd surface in its universe; a 2 x 3 x 5 lattice in a
  rotated FILL), with each cell's volume / centroid / second moments derived by hand from
  §5.5.3. Checked: evaluator points, tracer points and ray chords, marching-cubes surfaces
  (`test_transforms.py`), cadcsg OCC solids to 1e-4 (`suite tests/test_transforms_cad.py`).
  Fixed on the way (both evaluator copies, mcnpviz.csg and cadcsg._evaluator): the manual's
  partial rotation patterns and J blanks were rejected (surface not drawn); generated TRCL
  surface numbers (s + 1000 c, §5.5.4 Detail 1) were unknown (cells using them not drawn).
  Open: TRCL + a FILL transformation on one cell — the manual doesn't say whether they
  compose; we compose and warn in the viewer.
  - Hover on a traced picture is answered by the tracer (vtk.js cannot pick a picture).
- Convert to deck replaces cells + surfaces only: title, data cards and the study block
  stay; old TR cards go, new ones come; undefined materials get a `c mN <composition…>`
  note; idempotent. The edit reaches the editor through `dispatch` (`geo-converted`
  store), keeping one writer.
- Long work (conversion, meshing, the deck's solids) runs in threads polled by a 500 ms
  `dcc.Interval`, with live log and Cancel; shapes and meshes stay server-side
  (`jobs.STORE`, LRU), the browser holds keys. Single-user local app assumption.
- Mesh export: Abaqus `.inp` for MCNP's unstructured mesh plus the pseudo-cell, fill and
  EMBED cards (§5.5.6): pseudo-cells numbered from the next hundred above the deck's
  cells, universe = that hundred + 90, background = hundred + 99, MATCELL pairs from 1
  in Abaqus region order. VTK for ParaView.
- Axes triad: dash-vtk 0.0.9 has no orientation-marker widget, so an SVG overlay
  (x red, y green, z blue) follows the vtk.js camera (found through the View's React
  instance). Same overlay in mcnpviz, tetforge's viewer and their standalone HTML.
- Sibling packages are found next to `gui/` (or installed) by `siblings.py`; without
  them the tab says what to install and the rest of the app works.
- mcnpviz.csg is the cadcsg evaluator (v0.2.2: all macrobody facets, TR rules), so every
  viewer reads the same decks cadcsg writes. Since 2026-11-18 that evaluator is one
  package, `mcnpcsg` (numpy only), imported by both.
- Parameterization model: placeholders are single values (`{name}`, `{name:fmt}`); linking
  across lines/cards is by **group** (a table whose rows set all its parameters at once:
  zipped within a group, Cartesian product across groups); **derived** values are safe
  arithmetic expressions of other parameters. Compound "multi-value" wildcards rejected
  in favour of groups (works across lines, keeps each placeholder a plain value).
- Placeholders are created only by typing them in the editor; the tab defines values
  (Define → new group / existing group / derived), edits rows, fills a column
  (linear/log/list), previews a case (changed lines + checks), sets the file-name pattern
  and generates a zip of decks + manifest.csv. Generation is blocked on errors.
- Preview case drives every other tab (status bar shows "previewing case k of N");
  material edits on an M card containing placeholders are refused.
- Modifiers defines items (binning, multipliers, responses); Tallies applies them via one
  searchable "Apply" box that also holds *F energy weighting and removals. Before → after
  units shown per selected tally.
- Tally table columns: Tally, On, Units, E, T, C, FM, Response; hover shows the derivation
  (base × FM × DF per source particle) and issues; ✕/⚠ marks in the Units cell.
- Multiplier library model: particle, constant (atom density = c −1, or a value with
  units), one reaction list combined by × or + (not mixed). Decks may hold any FM; the
  checker reads the manual's full grammar (bin sets, `c k`, attenuators, `#`, T/C).
  Material is chosen at Apply time: each tally's cell material (default) or an explicit M.
- Reaction catalog: Table 5.19 — neutron −1…−9, photoatomic −1…−6, photonuclear 1–4 and
  18, proton ±1…±4, electron 1–13; ENDF MTs 1–891 (OpenMC's REACTION_NAME symbols; MT 180
  as (n,3n3α) per OpenMC). Units: σ b, H/Q MeV, ν –, MT 301/443/444 eV·b, 1/velocity sh/cm.
- Positive MTs are checked against each nuclide's ACE MTR list (plus MT 1, 2) when an
  xsdir is loaded; other positive R (yields, photon production) are "looked up in the table".
- Table precedence per component (§5.6.1): MX full id → M-card full id → xLIB on M →
  xLIB on M0 → first in xsdir; no match = MCNP error (§2.3.1).
- Neutron tables chosen per component (isotope table dropdown); photon/electron
  libraries per material (`plib=`/`elib=`) because those tables are atomic (A = S = 0).
- Natural elements: elemental table used when xsdir has it; otherwise MCNP errors, and the
  panel shows natural isotopes (IUPAC 2016) for reference only, saying so.
- Number densities use MCNP's constants (0.59703109 per neutron mass, 1.008664967 u, §4.1)
  and AWTAB overrides.
- Binning totals: E/T get one unless `NT`; C only with `T` (§5.9.3–5.9.5).
- Responses keep DE/DF LIN/LOG (default LOG); DE0/DF0 and DFn IC=… are read.
- Density for Σ comes from the cells that use the material (LIKE BUT honored).
- Plot encoding: color = constituent, dash = reaction, mixture in ink on the right axis.
- Library storage: built-ins in code/data, saved items in `$MCNP_SUITE_LIBRARY`
  (default ~/.mcnp-suite/{binning,multipliers,responses}); saved can't shadow built-ins.
- Outputs (2026-11-06): tallies from MCTAL with an in-house reader (`mctal.py`) that
  follows MCNPTools' `Mctal.cpp` and is tested against MCNPTools' own expected values on
  its real files. MCNPTools itself is not used (C++/SWIG build on every machine). MCTAL
  values are those printed in OUTP (§6.3.4), so no runtape "denormalization" is needed.
  FMESH comes from the runtape (user: MCNPTools' FMESH parsing had a bug).
- Geometry for output views: the runtape holds geometry only as MCNP's internal arrays
  (undocumented), so it is not decoded. Sources in order: the input deck next to the
  outputs (MCNP naming, or the only deck in the folder, with a note); the input listing
  MCNP prints at the top of OUTP (§5.13.3, always printed; read back from the numbered
  lines); the Inputs editor's deck; another file. The run's title (MCTAL line 2 /
  runtape `problem_title` / listing) is compared with the deck's.
- mcnpviz is mounted in the Outputs 3-D tab (`layout("ov", file_bar=False)`); the suite
  writes `{path, deck}` to `ov-request`. Each newly opened view resets the camera once
  (`RESET_CAMERA_JS`): the View is reused, so it kept the previous file's framing.
- MontePy (INL, MIT) is the candidate for M-card parsing.
- Manual access: the PDF is split into per-section text files with an index
  (`~/Documents/MCNPPlotter/gui/manual-index/`: INDEX.md + zip of sections and a paged
  full text). Printed page = PDF page − 4.

## Workspace shell: plotter centre, icon rail (2026-11-12)
- User asks (18:30): tabs anchored to the right edge, vertical, with icons (names on
  hover); order geometry, materials, source, tallies, modifiers, responses, physics,
  variance reduction, outputs; no Inputs/Outputs toggle — everything from the Outputs
  page goes into an Outputs tab; clicking the active tab hides the panel; the plotter is
  "so cool it should almost always be visible" and central; with it always visible, the
  Geometry tab only loads new CAD / CSG, with a "you are about to replace your current
  geometry, continue?" warning.
- Layout: editor | plotter | side panel | rail (46 px), one grid (`#workspace`); folded =
  side column 0 (`workspace folded`). Two drag handles (`splitter.js`, `--editor-w`,
  `--side-w`, data-var/data-edge per handle, plotter ≥ 320 px). No top bar (brand in the
  editor head).
- Rail: `{"type": "rail", "tab": …}` buttons, CSS-mask SVG icons (`.ico-<tab>`, drawn
  for this app), label from `data-label` on hover. `panel-tabs` is now a Store (`data`:
  open tab or None); `rail_click` toggles; `switch_panel` sets panels, rail classes,
  workspace class, side title. Parameterization was not in the user's list: kept, between
  Variance Reduction and Outputs (ask).
- Responses = the Modifiers panel element with `mod-kind` restricted to responses
  (`modifiers_or_responses`); Modifiers shows binnings + multipliers. One editor, two tabs.
- Plotter (`stage`): toolbar = the Model view's tools (Deck / CAD / Mesh, Solids / Ray
  trace, status) in one row (wraps as a group when narrow); the Model / Results / Weight
  windows switch was removed on 2026-11-14 (the view follows the tab, below). Model = geometry_panel.stage() (view + cut planes in a fold-out drawer);
  Results = outputs_panel.stage() (the former Outputs 3-D pane, mcnpviz `ov`); Weight
  windows = cards_panel.ww_stage() (mcnpviz `vw`). Opening a run with 3-D results or a WW
  file switches the plotter (`stage-view`, allow_duplicate writers). A clientside callback
  fires window resize when the panel folds or the plotter view changes (vtk.js, CodeMirror).
- The deck's view no longer waits for the Geometry tab: geo_start also runs on page load
  and whenever the Model view is shown.
- Geometry tab: Open CAD or MCNP deck… (one upload). Deck → `geo_ask` shows a
  ConfirmDialog with cell / surface counts → `geo_confirmed` → `geo-converted` →
  dispatch (`replace_geometry`). CAD → read, shown in the plotter (Model › CAD), parts
  table + folded Conversion options → Replace geometry… → same dialog → convert job →
  dispatch. Export STEP and the tetforge mesh are kept, folded underneath (ask whether to
  drop them).
- Outputs tab = run bar, summary, tallies, convergence, KCODE (stacked for the panel
  width); `out-tabs` is gone.
- Checked: stand-in-Dash wiring (no duplicate ids; every shared output has
  allow_duplicate; editor still written only by dispatch), callbacks driven directly
  (rail toggle, Responses, confirm → dispatch), `tests/test_shell.py`, and screenshots of
  the layout rendered statically with the real stylesheet. Not yet run in a real Dash.

## Three panes; browser tests (2026-11-12, superseding the layout above)
- User asks (20:34): not enough room with the plotter in the centre between three
  vertical panes. Split the window in half: right half = the tab panels; left half split
  horizontally, editor on top, plotter below. Folding the open tab moves the plotter to
  the right half. Also: a comprehensive set of GUI tests ("the interface seemed quite
  buggy").
- Layout: one CSS grid with named areas, so folding moves the plotter without re-mounting
  it (the vtk.js view and CodeMirror keep their state). Open:
  `"editor vsplit side rail" / "hsplit vsplit side rail" / "stage vsplit side rail"`;
  folded (`.workspace.folded`): `"editor vsplit stage rail"` on every row; side and the
  horizontal handle hidden. Columns `minmax(300px, var(--left-w, 50%)) 0 minmax(320px,
  1fr) 46px`; rows `minmax(120px, var(--editor-h, 50%)) 0 minmax(160px, 1fr)`.
  Handles: `#v-splitter` (x, `--left-w`) and `#h-splitter` (y, `--editor-h`), 0-wide grid
  tracks with an 8 px `::before` hit area; double-click / Home resets; arrows move 24 px.
- The project browser became a drawer (absolute, 320 px, over the left half) opened from
  a folder button in the editor's head; no grid column of its own.
- Dash 4 wraps the app in extra divs: `#react-entry-point, #_dash-app-content { height:
  100% }` and `.app { height: 100vh }` (before this the app filled ~60 % of the window).
- Tab switching is clientside (`rail` → `panel-tabs` → panel styles, rail classes,
  workspace class, side title): instant, and no race with the resize below.
- `assets/stage-resize.js`: a ResizeObserver on the editor, the plotter and each plotter
  view sends one window `resize` when a box settles (fold, drawer, drag, view switch) —
  replaces the clientside "resize 60 ms after the tab changes" callback, which fired
  before the server had applied the fold. After it each vtk view renders, marks its
  camera modified and renders again: vtk.js CubeAxes size labels from the window size of
  the last camera move, so they grew / shrank with the box until the model was turned.
- vtk camera: the View's own reset ran before the meshes arrived, leaving the camera a unit
  from the origin (inside any cm-sized model: a solid blue view). `RESET_CAMERA_JS` now
  polls until the renderer has visible bounds, then resets. Default direction moved off
  the (1,1,1) diagonal so two frame axes don't project onto each other ("-1010").
- Bugs the browser tests found and fixed: an empty deck reached csg_to_cad as a file name
  (`open('')`); expected deck errors printed tracebacks on the server (now only crashes
  do); `input.mono` and other Dash-2 `input.<class>` rules no longer matched (Dash 4 puts
  the class on a wrapper); the DataTable case toggle ("Aa") showed although filters are
  case-insensitive; `python -m mcnp_suite.app` ran with Dash's dev-tools bar over the
  panel (now `--debug`); adding a cell tally on a cell that isn't in the deck now says so.
- `tests/gui` (Playwright, 61 tests): own server on a free port with a temp library and
  project; each test fails on callback HTTP errors, page errors, console errors or a
  server traceback. Idle = Dash's store has no callback queued / in flight
  (`window.store`). Editor text via `.cm-content`.cmTile.view (CodeMirror 6.3x).

## Weight windows from FMESH (2026-11-13)
- User: look at repositony/mesh2ww and do something similar — convert FMESH results to
  weight windows, but better, hooked into the Outputs tab, generating a ".ww" that can be
  linked in the Variance Reduction tab.
- mesh2ww (Rust, GPL-3; its core is in a private crate): MAGIC, w = (0.5·φ/φmax)^p per
  group, analogue above an error cut, --total, --scale, several particles (+), rec + cyl,
  every MESHTAL layout, VTK out. No code taken; method from the docs / MAGIC report.
- Ours (`wwgen.py`): w = 0.5·scale·(φ/φref)^p, φref at the SDEF POS voxel (fallback max)
  so the source window is [0.5, 0.5·WUPN]; holes analogue / filled from neighbours /
  from the previous iteration's file; optional neighbour ratio cap (raise only); total
  or every group (top bound 1e36); per-group report (coverage, filled, range, decades,
  max neighbour ratio, at source) + warnings; refuses TR'd meshes (deck checked),
  duplicate particles, different meshes. POS = Dn -> normalise at the maximum.
- `mcnpviz/meshtal.py`: MESHTAL text reader (COL, CF, IJ/IK/JK; cyl with or without VEC;
  energy/time columns by value, 'Total'; tokenised by number pattern because Fortran
  runs negatives into the previous column). Checked against real MCNP/D1S output (F4Enix
  test files, EUPL: used locally only, not copied): matrix and column layouts of the same
  mesh agree. Results view opens MESHTAL too; runs list it as 3-D results.
- `wwio.write`: equal-width runs -> one coarse mesh (block 2: fine count, bound, 1, as in
  MCNP-written files), values as E13.5.
- UI: Outputs › Weight windows from FMESH (`wwgen_panel.py`): picker table (MESHTAL +
  runtape FMESH, first per particle ticked), options one per row, output path default
  `<input stem>.ww` in the run folder, Generate -> file, stats table, warnings; the file
  opens in the WW plotter view and goes into VR's ww-path; "Link it in Variance
  Reduction →". VR › Weight-window mesh: "Use this file in the deck" (WWP:p … −1 per
  particle in the file, via card-edit), status line, `mcnp6 i=… wwinp=…` run line.
- Tests: mcnpviz `test_meshtal.py` (all layouts via `testing.write_meshtal`), suite
  `test_wwgen.py`, GUI flow in `test_files_outputs_geometry.py`.

## Arbitrary surface sources (RSSA) (2026-11-13)
- User: make an arbitrary SSR file MCNP can read, from user-defined distributions outside
  SDEF's limits (e.g. an analytic polar/azimuthal dependence that SDEF needs many dependent
  distributions for); the files are binary.
- Format research: primer LA-UR-16-20109 (record list, "placeholders are sufficient" for
  the ID record, surface record informational, surface numbers must match SSR OLD), MCNP
  6.3 manual SSR/SSW (np1 normalisation; NPS < np1 subsamples, NPS > np1 reuses with weight
  scaled), MCPL `sswread.c` and PyNE `SurfSrc` for byte layout. `rssa.py` verified on
  PyNE's MCNP6 / MCNPX / MCNP5 files: byte-identical rewrite, decode→encode identical
  (wbit flag bits kept as `flags`), summary table reproduced ("independent" = history
  differs from the previous track; MCNPX +200 type digit is a flag).
- From scratch: MCNP6 SF_00001 only (6.0/6.1 = 80-char title, 6.2+ = 128); MCNPX / MCNP5
  only by copying a template header. Surface record: the deck surface's kst + coefficients,
  a placeholder SO 1 under a TR. Tracks: weight 1, one history each, uncollided flag set,
  np1 = −N.
- Sampler (`surfsource.py`): stages position → direction / energy (either order) → time;
  expressions through an AST whitelist (no attributes, no unknown names/functions, if-else
  → where); independent stages tabulated and sampled exactly from the piecewise-linear /
  bilinear interpolant; dependent 1-D per-particle grid; dependent 2-D rejection with a
  per-particle bound (2× max of a 17×33 scan, raised on any excess — the first global-bound
  version failed on exp(10·mu·s)). Negative / non-finite / all-zero densities are errors.
- Tests: `test_surfsource.py` (KS / chi-square against analytic marginals and conditionals
  for every surface kind, TR, both sides, axis frame, dependent stages both ways; errors;
  file round trip; template; deck link) — mutation-checked; `test_rssa.py`; GUI flow.
- Not done: SYM spherically symmetric files; cell-based (SSW CEL) KCODE fission records.

### Weights, volume sources, PSC (2026-11-13, later)
- User: workarounds for point detectors / DXTRAN; support weights other than 1; must SSR
  particles sit on a deck surface, or can the distributions go beyond a surface?
- Manual SSR Details 4–5: NEW surfaces that are "dummy" (not in the geometry) make the
  transformed source "effectively a volume source"; TR = Dn without m > 1 NEW sets is "treated
  as a volume source (surface number not defined); the cell for the source particle is
  determined after transformation" (avoid points exactly on real surfaces). So: volume mode
  = records on a dummy surface d (≥ 9999, `d so 1e-3`, no cell uses it) + `SSR OLD=d TR=Dk`,
  `SIk L t`, `SPk 1`, `TRt 0 0 0`. Not run in MCNP here (no MCNP in the workspace).
- Volume regions: box (x y z), cylinder (r psi h about an axis through a centre), sphere
  (r theta_s phi_s); 97³ trilinear table, exact sampling (cell by mass, then linear
  marginals x, y|x, z|x,y). Cells: rejection with mcnpviz's Tracer.locate (innermost cell).
  Direction frames: surface normal / fixed axis / radial from a centre.
- Weights: per-stage bias density g; weight = (f(x)/∫f)/(ĝ(x)/∫ĝ) with f exact at the point
  and ĝ the sampled interpolant (or g by rejection, normalised per particle on 33 × 65 when
  dependent); per-particle 1-D grids the same per row; lines: third column = sampling
  intensity. Bias + cells: weights self-normalised (the cells' share of f and g differ).
  Strength multiplies every weight. Report: range, mean, effective sample fraction
  (mean² / mean of squares); warnings when a grid's integral moves > 1 % at half the nodes.
  The first version weighted the dependent 1-D stage with the interpolated f — biased for a
  σ = 0.1 MeV peak on 47 keV nodes; caught by the weighted-CDF test.
- Detectors / DXTRAN (manual §5.8.9 Detail 6, §10.3.5, §5.9.18.4, Eq. 5.36): SSR's PSC = c in
  p(μ) ∝ μᶜ about the normal is the only knob. Fitted from the source's mean μ about the
  normal ((c+1)/(c+2)) with the max deviation of its own p(μ) reported; written on the SSR
  card when the deck has a type-5 tally or DXT. Exact for detectors: FT INC + FU 0 … splits
  the direct (source) score (bin 0) from the collided (exact); replace bin 0 by the direct
  term computed from the densities (next step offered: void exact; with attenuation through
  the deck via the ray tracer and ACE Σt). DXTRAN can't be split (non-DXTRAN particles are
  killed entering the sphere) — prefer weight windows (FMESH → .ww) or keep the sphere far
  (manual: > 4R for a spherical source). SRCDX/SOURCE subroutines need MCNP source code.

## Modifiers / Responses as two tables (2026-11-13)
- User: "Modifiers and responses should use 2-table dash data tables like the materials
  tab. One table to show the name and the other table to show the definition."
- `mod-list` (left: name + two summary columns per kind, native filter/sort, saved items
  italic) replaces the `mod-pick` dropdown; `mod-pick` is now a Store holding the picked
  name, set by a row click (active_cell.row_id), by saving a new item, cleared on kind
  change. `mod-def` (right): binning -> # / upper bound (unit); response -> # / energy
  (MeV) / value (units); multiplier -> R / reaction / definition / units (replaces the
  bullet list). Drafts being edited fill `mod-def` too. Column widths pinned in % so
  three columns fit the half-width panel with names wrapping.

## Decay ageing on the user's bateman package (2026-11-13)
- User: "switch to our existing Bateman logic". `decay.age` now builds a `bateman.ManualData`
  from the bundled ICRP-107 chains (SF branch -> no daughter; names Tc-99m <-> Tc99_m1) and
  runs `bateman.Problem(data).run(initial, [Decay(t)], [t])`: bateman's network and
  CRAM-48; the suite's own CRAM copy is gone. Same data as the emissions, so lines and
  inventories stay consistent. Checked against the old solver on Co-60, Cs-137 (1 h and
  30 y), U-238 (1e5 y), Th-232, Ra-226, Am-242m, Cf-252: agree to 1e-15. bateman is found
  next to gui/ like the other siblings (`siblings.PACKAGES`); its deps pandas and
  periodictable added to requirements.txt. bateman's own ENDF decay library (needs
  openmc) is not used here.
- mcnpviz test_js / test_views failures: stale tests (fog payload `plane` -> `planes`
  when several cut planes came in); tests updated, browser code was right.

## Project browser (2026-11-12)
- User asks (18:45): a project / file browser anchored at the left; easy switching between
  several MCNP input files; outputs grouped under their input with when they were
  generated; clicking an output does nothing — greyed out by extension, only `*.i` opens
  in the editor. (Also: thanks for keeping Parameterization.)
- `project.py` (no Dash): `tree(folder, depth=1)` → decks (`*.i`) with their outputs,
  other files, sub-folders; `signature(folder)` (names + mtime + size) for cheap polling.
  Grouping: content sniffing (`runs.classify`, cached on mtime + size) + MCNP's names:
  NAME = `foo.i` (i=foo.i, no n=) → `foo.io` …, `foo.` (n=foo.) → `foo.o` …, `foo` →
  `fooo` …; default names (outp, mctal, runtpe.h5, wwout, …) → the deck with the run's
  title, else the only deck; EEOUT → the deck whose EMBED names it. Output older than its
  deck = stale (⟲).
- `files_panel.py`: left column (`files`, folds to a 46 px strip with a folder icon; « to
  fold), folder path box (remembered per browser), tree polled every 3 s (re-rendered only
  when the signature or the open deck changes). Decks are buttons
  (`{"type": "files-deck", "path"}`); outputs / other files are plain greyed rows with
  role, name, time and a hover note ("written 12 min after the deck was last saved").
- Opening: `files-open` store → `dispatch` (still the only editor writer). Unsaved edits:
  `editor-file` store {path, saved hash}; the filename shows ● when the editor differs;
  switching asks "Your edits to a.i are not saved. Open b.i and discard them?".
- Save: a deck opened from the browser (or Outputs' "Open deck in editor" on an `*.i`) is
  written back to its file; anything else (Open upload, starter) is downloaded as before.
- Third drag handle browser | editor (`--files-w`, ≥ 180 px).
- Checked: `tests/test_project.py` (grouping, stale, default names, sub-folder, only `.i`
  opens), callbacks driven directly (open, dirty guard, confirm, save to disk, re-render
  doesn't open), stand-in wiring, static screenshots. Not yet in a real Dash.

## Dose responses, ASTM E722, decay sources (2026-11-12)
- User asks (20:05): search the literature and implement as many ICRP built-in responses
  as possible, plus ASTM E722 neutron damage; built-in decay sources (gamma, SF neutrons, …)
  using OpenMC's source or our Bateman logic; an optional generator that takes a cell's
  isotopics and predicted number densities in its volume and makes the decay source.
- Findings: MCNP 6.3 removed its built-in flux-to-dose factors for copyright reasons and
  publishes them as DE/DF input in Appendix F.1 (38 listings: ANSI-77/91, ICRP-21, ICRP-74
  incl. H*(10) and Hp,slab, ICRP-116; neutrons, photons). Appendix F.2 (silicon
  displacement) gives only ASTM E722-19 and SAND2019-15194 as references. MCNP 6.3 has
  built-in decay sources itself (PAR=SF for 18 nuclides; PAR=SN/SP/SB/ST/SA/SD sample the
  activities of the material at the source point, without ingrowth). NNDC / IAEA / OSTI
  aren't reachable from the cloud workspace; GitHub and PyPI are.
- Responses: `tools/build_responses.py` parses the manual's Appendix F listings (paged
  text from the manual index) and OpenMC's openmc/data/dose tables (MIT) → 72 built-ins
  in data/responses/{mcnp_appendix_f,openmc_icrp}.json ({"items": [...]}, loader extended).
  OpenMC adds ICRP-116 for e, positrons (f), protons (h), μ± (| !), π± (* /), alphas (a; He
  table is per nucleon → ×4.0026) and ICRP-74 photons (E: OpenMC's A.1 × A.17; H*(10)).
  Checks: ICRP-116 neutrons identical in both sources; ICRP-116 photons differ in the 3rd
  digit at a few low energies (manual kept); ICRP-21 is mrem/h per unit flux. The tally
  dropdown offers only responses of the tally's particle.
- ASTM E722: the table is ASTM-copyrighted and not reachable here, so (like MCNP) none is
  shipped; Responses tab › "ASTM E722 silicon damage" takes the table pasted from the
  user's copy → "ASTM E722-19 Si displacement kerma" (MeV·mb) and "… 1-MeV(Si) equivalent"
  (÷ 95 MeV·mb, editable), lin-lin (zeros below threshold). `library.astm_e722`.
- Decay data (`tools/build_decay.py` → data/decay): emission lines from UKAEA decay_2012
  via actigamma (PyPI, Apache-2.0; 1913 nuclides, intensity × norm = per decay); chains
  from ICRP-107 via radioactivedecay (licence: educational/research/not-for-profit, file
  kept); SF from the manual's Listing 5.29 (Watt a, b, n/s/g, ν̄ incl. from cumulative
  multiplicities). The user's own Bateman solver isn't in the linked folder, so ageing uses
  CRAM-48 with OpenMC's coefficients (dense, decay-only chains).
- `decay.py` (no Dash): names (ZAID/SZAID/Am-242 swap), age(), activities(), emissions()
  (photons incl. 511 unless positrons are started; β⁻/β⁺ allowed shapes with the
  relativistic Fermi function, positron yield = 511 intensity / 2; SF rate = mass × yield
  with per-nuclide Watt; delayed-neutron lines; 1 keV cut; line cut also prunes trace SF),
  material_atoms() (weight/atom fractions, natural elements via IUPAC), cell_volume() (VOL),
  cell_geometry() (box + volume from mcnpviz.csg cell_mesh, padded one grid step),
  source_cards() (PAR=Dn ERG=FPAR=Dm, one component per particle × lines / continuum /
  Watt, CEL + X/Y/Z box or POS), replace_source() (drops the old SDEF + its distributions
  incl. S-lists + our previous header).
- Checked: Co-60 1.9986 γ/decay; Cs-137 + 1 d → 0.850 × 662 keV; Cf-252 1 µg 2.34e6 n/s;
  1 kg nat U aged 1 y → Pa-234m 1001 keV 1.03e5/s (secular equilibrium); β mean energies
  within 0.5 % for allowed shapes (Cs-137 9 % low: forbidden); sphere volume estimate 1.2 %
  low. tests/test_decay.py, tests/test_responses.py. UI driven through the stand-in Dash;
  preview figure rendered with plotly.js in Chromium.
- Sources tab › Decay source (`decay_panel.py`): Nuclides | Cell material, age + unit,
  particles, line cut, summary (activity, rates, top contributors, β mean check), Plotly
  spectrum, Write (confirm when the deck has an SDEF) → card-edit → dispatch.

## Feedback round: tables, tallies, materials, source, physics, plotter (2026-11-14)
- **Tables** (all of them): a scrolling box (style_table maxHeight 320 px) instead of
  Dash's `fixed_rows` (which splits header and body into two tables and breaks column
  widths); `assets/tables.js` keeps the header rows sticky (each header cell gets
  `top` = the rows above; `position: sticky !important`, Dash's own CSS sets relative),
  makes columns resizable (drag a header's right edge; widths per table+column in
  localStorage, applied by one `<style>` per table so DataTable re-renders don't undo
  them), pins open dropdown menus to the window (Dash rewrites the menu's inline style on
  every render, so the geometry goes into CSS variables + a `data-pin` attribute that a
  stylesheet turns into `!important` declarations), and shifts header tooltips back
  inside the panel. `table(fit=True)` = fixed layout at 100 % width (no sideways scroll);
  `compact=True` ≈ half-height rows. Dash's `css` prop prefixes only the first selector
  of a comma list with the table id: one rule per selector.
- **Tallies**: "On" became **Cells / surfaces**, editable. **In deck** is the row
  checkbox; kept-out tallies live in the deck text as `c ~ ` comment cards (the tally and
  its own E/T/C/FM/DE/DF/… cards), so the editor stays the only state. Row ids: n in the
  deck, −n kept out (unique even when both exist). Edits on a kept-out tally: unstash,
  edit, stash again. A tick that would clash with a live tally of the same number is
  refused and the checkbox snaps back (tally-refresh). Hover previews of binnings were
  removed (they covered the dropdowns); tooltips stay on Tally and Units only.
  **Batch**: column + item + Apply → every tally in `derived_virtual_data` (what the
  filters show), refusals skipped and listed. **FMESH**: added from the New tally row;
  binnings map to EMESH/EINTS, TMESH/TINTS on the card (tags `$ emesh=name; tmesh=name`),
  FM with material 0, no cosine column (n/a).
- **Materials**: the deck's materials are a table (`mat-list`; `mat-select` is now a
  Store); the iso table lost "Loads" (the inherit option names what loads: `inherit →
  80c`) and gained Wt %; photon/electron library keywords explained in place (they are
  per element, hence per material). Library names/densities are edited in the list;
  edits to built-ins are refused and snapped back (a Dash DataTable can't make single
  rows read-only). XS plots: legend grouped by element (legendgroup = element, one
  colour per element, isotopes in lighter shades, groupclick toggles the element),
  vertical, against the figure's right edge (`xref: "container"`).
  `render_xs_plots` reads `selected_rows` + `data`: Dash doesn't derive
  `selected_row_ids` from a callback-set `selected_rows`.
- **Source**: SDEF cards first, RSSA last. RSSA defaults to *in a volume*; new *on a
  surface you define* (an MCNP surface card, not in the deck) samples on that surface
  and writes it with the volume treatment (dummy surface + identity TR), so nothing in
  the deck has to change. Decay: a 1913-row catalog table (click adds; active_cell is
  reset so the same row can be clicked again).
- **Physics / VR**: `cardspec.CELL_HINTS` (meaning + value format + section, checked
  against the 6.3.2 text) as `tooltip_header`; `cardspec.PARTICLES` = Table 4.3; MODE as a
  table with row checkboxes (f refused; `mode-refresh` re-renders the table when an edit
  is refused or changes nothing).
- **Plotter**: empty CAD / Mesh views send you to the Geometry tab (a button writing
  `panel-tabs`). **CAD ray trace** (`tritrace.py`): BVH of the parts' triangles (median
  split on the longest centroid axis, numba), Möller–Trumbore, clip planes as half-spaces;
  a cut face is drawn where the ray enters the kept region and the next triangle it
  meets faces along it (parts are re-wound by the sign of their volume first). The
  frame goes through `raytrace.shade` like the deck's.
- **CAD → CSG "doesn't work"**: the conversion itself was exact on cadcsg's examples
  (point checks: no mismatches). What failed was showing it: with no materials typed,
  every converted cell is void, and the Deck view hides voids, so it said "no cells to
  show" and the stale CAD view stayed up. Now: after a conversion the plotter switches
  to Deck; an all-void deck draws its void cells except the converter's filler
  (`$ void box`, graveyard); the report warns which parts have no material and which
  M cards the deck needs.

## Feedback round: per-part meshing, mesh into the deck, plotter, decay histogram (2026-11-14)
- tetforge (user's mesher), saw-toothed edges on a tilted block: surface points were
  thinned at the smallest size of their CAD triangle, so long edges next to small
  features lost points and boundary faces cut across sharp edges. Now each surface point
  is thinned at its own size; boundary faces whose normal is more than the feature angle
  from the CAD normal under them are split at an edge point; far-off boundary tets whose
  centroid is in another region are relabelled (tilted bar volume +2.64% → +0.03%). Skew
  block: 409k → 230k tets, 31.8 → 9.5 s, 0 faces across edges (was 1,294). Body gains
  `curvature_angle` and `cells_across` (per body; `spatial.ray_hit` takes a per-ray
  max_dist). Tests: sharp edges next to a small hole; per-body curvature / cells across.
- Per-part mesh settings: "All parts" options + a Per part table (Mesh yes/no, Max edge,
  Surface edge, Curvature, Cells across; blank = all-parts value; batch-set a column for
  the filtered rows). The parts table above keeps M / Density only. Meshing the deck's
  cells moved under More options (`geo-mesh-src`, default the CAD parts).
- Mesh into the deck (`geometry.place_mesh`): Replace geometry… (same ConfirmDialog)
  → `geo-converted {"mesh", "where", "stem"}` → dispatch. "replace": pseudo-cells 1..n,
  background n+1, fill n+2 (RPP 1 % larger than the mesh), graveyard n+3, MODE added if
  missing. Universe u: numbers from the next hundred (or thousand) above the deck's
  cells, new universe = first unused, fill cell `u=U0` in that universe, cells of U0
  carved with `geometry S` / `(geometry) S` in place (layout kept, `uncarve` undoes it).
  Zero-importance cells the box misses (17³ samples, mcnpviz `_PointEval`) are not
  carved; live cells always are (a sampled miss could be a small cell — carving is
  harmless, an overlap is not). `unplace` takes an earlier placement of the same .inp
  out first, so placing twice gives the same deck. The .inp is written next to the deck
  when it has a path, else downloaded. The old "cards to copy" preview is gone.
- Mesh view: region colours = the CAD parts' (by material when typed, else per part);
  Solid / Edges / Wireframe (`geo-mesh-style`, remembered; wire = unique tet edges of the
  visible faces as a lines layer).
- Plotter view follows the tab (`stage-view` is a Store now): Outputs → results once a
  run with 3-D results is picked, VR → weight windows once a file is open (`vw-request`
  has a path), other tabs → model, folded → unchanged. Opening a run / a WW file /
  generating WWs still switch it directly. The toolbar row is hidden outside Model.
- Cut planes: the "unlock plane k" checkbox is a padlock button (CSS-mask SVG in the text
  colour, closed / open; n_clicks parity = in use), in mcnpviz `cutbar` so every 3-D view
  has it.
- Decay source: Energy spectrum = Emission lines | Histogram (Bins, log | linear).
  `decay.binned` puts lines in their bins and spreads continua uniformly within their own
  bins (as MCNP samples SI H); continuum below the first edge goes to the first bin.
  `source_cards(spectrum="histogram")` writes one SI H per particle (+ Watt SF as before).
- Side-by-side tables: divider 2 px `--divider` (#c3c9d0), 14 px padding each side (the
  1 px `--line` rule was too faint to see).
- Physics: MODE no longer appears in the card list (`cards_panel.OWN_SECTION`); the
  particle table is its only editor. `cardspec.instances` still lists it (tests, sig).
- Found while taking the screenshots: with a cut along x (plane 1 or 2) the cut faces
  were missing and the inside of the solids showed (coincident r=10 spheres z-fighting).
  The caps payload was right and drew alone; vtk.js had drawn once before the caps Mesh
  got its state, and nothing redrew. `mcnpviz.scene.register_rerender` asks the View for
  one more frame 250 ms after new payloads (Geometry, Outputs and VR views).

## Deterministic Solve tab (2026-11-15)

- User: wire the S_N solver into the GUI in its own tab. CADIS writes a .ww file that the
  Variance Reduction tab picks up; the forward mode is a surrogate for MCNP.
- One way to do each thing:
  - source and tallies come from the deck only (no second source editor in this tab);
  - the .ww goes to the VR tab through its existing file field and viewer (the same path
    MAGIC from FMESH uses);
  - linking the deck (WWP) stays in VR.
- Engine `deterministic.py`, layout and callbacks `deterministic_panel.py`. The solve
  runs as a `jobs` thread polled every 0.5 s. The flux for the slice stays in
  `jobs.STORE`; the page only holds the summary.
- Voxelisation samples s³ points per voxel, and mixed voxels become volume-fraction
  mixtures. Mixtures are deduplicated after rounding to 1/s³, at most 400; above that the
  majority material is used and a note says so. Importance 0 / outside = Σ_t 50 /cm pure
  absorber, so particles don't stream through the graveyard and come back.
- CADIS windows: adjoint fluxes below 1e-30 of the largest get no window, so unreachable
  thermal groups don't get bounds of 1e70.
- Mesh box default: the bounding box of the cells that hold material (a 48³ look-up over
  the deck's bounds), so the outer void and graveyard sphere are left out.
- Tested: `tests/test_deterministic.py` (engine) and `tests/gui/test_deterministic.py`
  (forward solve → CADIS → Open in VR → ww-path set). Both run on the ordinates package's
  He-3 test table.

## Cell assignments (2026-11-15)

- User: bulk material assignment to cells and UM pseudo-cells. A table with filters
  (surfaces the cell uses, current material), Select all on the filtered rows, and Assign
  with the material selected in its table.
- The material assigned is the one picked in "Materials in the deck". The library's old
  "Fill cell" dropdown (one cell at a time) was removed, so that there is one way to do
  it: library → **Add to the deck** (the new M card becomes the pick) → Assign.
- Filters are inputs above the table, not the DataTable's native column filters: a text
  "contains 1" would also match surface 12. The material filter offers every deck
  material, used or not, so it stays valid while assignments empty it.
- Writes go through `card-edit` → `deck.set_cell_material`, which now also makes cells
  void (density removed; LIKE: MAT=0).
- `cellmat_panel.py`; unit tests `tests/test_cellmat.py`; browser test in
  `test_material_library_into_deck`.

## Themes (2026-11-15)

- The user's first palette: 14 roles (background, secondary background, surface,
  elevated surface, primary, secondary, tertiary, main / secondary / muted text, borders,
  success, warning, error). It is built in as "Nebula"; "Light" holds the original
  colours in the same roles.
- One source of truth, the palette. In CSS:
  - roles become variables (`/theme.css`, generated per page load);
  - every tint is `color-mix()` of roles, so the editor's preview works by setting role
    variables on `<html>`;
  - the stylesheet's old names (`--ink`, `--line`, `--bg`, `--accent`) are aliases;
  - Dash 4's `--Dash-*` component variables are mapped too.
- Inline styles in Python (DataTable header/cell/selection colours, MISSING / WARN) are
  `var(--…)` strings.
- Server-drawn parts take the palette on every page load (`themes.apply()` in
  `layout()`):
  - `plots.py` module colours;
  - Plotly's default template;
  - the decay and RSSA series colours;
  - mcnpviz's `scene.THEME` (3-D background, panes, legend);
  - the editor's `theme` prop (one-dark / one-light token palettes by the background's
    luminance).
  
  A theme change therefore reloads the page.
- Belt and braces: CSS puts Plotly chrome (grid, axes, tick and legend text, hover
  labels, modebar) on the theme even for figures that set colours explicitly. The
  editor's chrome (background, gutter, active line, selection, cursor, tooltips) is also
  overridden in CSS. Its token colours come from the bundle (rebuilding DashCodeMirror6
  with CSS-variable tokens is possible later).
- mcnpviz's controls use `var(--surface, white)` etc., so they follow a host theme and
  keep their own look standalone.
- Data colours stay data colours: material / part colours in the 3-D views (categorical
  palette) and colour scales are not themed.
- Tests: `tests/test_themes.py`, `tests/gui/test_theme.py` (preview, save as, use →
  reload, back to Light).

## Desktop window (2026-11-15)

- `python -m mcnp_suite` → `desktop.py`; `python -m mcnp_suite.app` stays the dev server.
- Order: socket bound first (8052; a fixed port is a fixed origin, so the page's
  localStorage survives launches), app import + werkzeug `make_server(fd=…)` in a thread,
  splash (inline HTML, theme colours, icon SVG inline) and main window created before
  `webview.start`; the main window's first request queues in the socket's backlog
  (tested: a request made before the server thread starts is answered).
- Hidden vs transparent: in QtWebEngine a hidden window's page took ~60 % longer at
  every stage to settle (4 runs: hidden 13.1–17.0 s vs visible 8.0–10.4 s, software
  WebGL); a hidden page's timers didn't fire at all in one setup. So the main window is
  shown, made transparent in `before_show` (pywebview runs it on the GUI thread, native
  window set): NSWindow alpha + ignoresMouseEvents (macOS), Form.Opacity (WinForms),
  setWindowOpacity (Qt), set_opacity (GTK); revealed via AppHelper.callAfter /
  Form.Invoke / a queued Qt signal / GLib.idle_add. Unknown toolkit: hide, show later.
- Readiness: `assets/desktop.js` uses MutationObserver (no timers) and calls
  `pywebview.api.ready()` when `.cm-content` exists and the title has left
  "Updating..."; Python waits `loaded` (60 s) then ready (15 s) as a cap.
- Unsaved guard: desktop.js watches `#filename-label` for ●, `Bridge.unsaved` sets the
  window's `confirm_close`, which every pywebview backend reads at close time
  (localized message). pywebview defaults changed: ALLOW_DOWNLOADS (Save downloads a
  copy), text_select, zoomable; private_mode off with storage in the library folder.
- pywebview 6.2's `start(icon=)` works on WinForms (.ico), Cocoa (Dock), GTK, Qt despite
  its docstring ("GTK/QT only"). Extra: macOS CFBundleName (menu title) and the Dock
  icon set before NSApp launches; Windows AppUserModelID (taskbar group).
- Qt + persistent storage + two windows: nothing loads (one QWebEngineProfile('pywebview')
  per window on one folder). Qt runs private.
- Close: `closed` → server.stop (idempotent, locked); after `start` returns, `os._exit`
  (job threads can't be interrupted).
- Startup cost (sandbox, 2 cores, software WebGL): import 0.6–0.9 s, page settled
  ~8–9 s; the 80 first callbacks take 0.29 s of server time in all, the rest is the
  page itself (bundles, 3-D views). Not measured on a Mac.
- Tests: `tests/test_desktop.py` (socket, server, queued request, geometry, icons,
  splash, bridge, browser fallback, a whole headless launch with Qt),
  `tests/gui/test_desktop_bridge.py` (desktop.js against a stub bridge).

## Rebinning tallies (2026-11-15)

- The ask: show a tally on another binning (merge and split), from the Modifiers tab's
  binning library, with the relative error where one can be had.
- Values: overlap-weighted remap. Whole tally bins go in whole; a partly covered one is
  split flat per lethargy (energy, lower edge > 0), else flat per unit; −∞ time bins can't
  be split (the new bins that need it are undefined), nor can bins past the tally's range.
  Edges within 1e-5 (relative) of a tally edge are that edge (MCTAL's 6 digits).
- Errors: only an identical bin keeps MCNP's error. A merged bin's variance needs the
  bin-to-bin covariances, which MCNP doesn't write; a split's error is dominated by the
  unknown in-bin shape. Literature checked (2026-11-15) for a sure post-hoc method: none.
  What exists: score the wanted binning directly (exact, history-based: "Add as a tally"),
  or batch statistics from separate runs (e.g. Favorite, LA-UR-23-30517, correlated
  sampling from TFC batches; OpenMC computes per-batch tallies), or assume independent
  bins (OpenMC's tally arithmetic, stated as an assumption).
- A first version fitted one average bin-to-bin correlation to MCNP's exact total bin
  (within ~10 % on a test problem). Dropped at the user's call: no empirically derived
  correlation; merged / split bins show no error and a warning.
- Then (user's call, same day): merged bins *do* get the independent-bins error,
  σ² = Σ(f_i σ_i)², with the validity range stated on the result as a warning. Split bins
  keep the tally bin's relative error (statistics only, not the shape assumption).
- The measured range behind that warning: on a slowing-down problem with every history's
  scores kept (`tests/data/rebin_toy.py` → `rebin_covariance.npz`), merged bins taken as
  independent came out at 0.68–0.96 of the true error, worse the more bins merged
  (`tests/test_rebin.py::test_independent_errors_run_low`).
- Also fixed: the DataTable's own row hover is near-white, unreadable on Nebula; now a
  tint of --secondary over --surface.
- Tests: `tests/test_rebin.py`, `tests/gui/test_files_outputs_geometry.py::test_outputs_rebin`.

## Reports tab (2026-11-15)

- `reports.py`: Table 5.27 as data; `printed(tokens)` is MCNP's reading of a PRINT card
  (no card → basic + default; blank → everything but 87; any negative → everything but
  those, positive 87 allowed; else basic + the listed tables, 175 short). `card(wanted)`
  is the inverse: the shorter of the positive and negative lists, asserted to round-trip
  (tested on random sets).
- `reports_panel.py`: the DataTable's ticks come from the deck on every editor change;
  a user tick writes through `card-edit`. Locked (“always”) and linked (161/162, 87)
  rows are put back in step by the same callback, so a click on them never writes.
- Output-control cards (PRDMP, TALNP) are a catalogue tab (`cardspec.REPORTS`), so they
  render and edit through the same generic card blocks as Physics and VR. The debugging
  cards (LOST, DBCN) went to the foot of Physics (group Debugging) at the user's ask. DBCN is positional with J for
  obsolete / unused entries (1, 8, 13, 14, 20–22, …) so only the meaningful entries show.
  DD (detector diagnostics) is in VR's DXTRAN group, next to the cards it tunes.
- Tests: `tests/test_reports.py`, `tests/gui/test_reports.py`.

## Source particles in the plotter (2026-11-18)

- **Ask**: render source points, and better, exactly the points MCNP generates; MCNP's
  subroutines or a thorough understanding of its random numbers, "your call"; a toggle and
  a count in the plotter.
- **Call: MCNP draws MCNP's points.** The 6.3 manual says the order in which source
  variables are sampled is "set up according to the needs of the particular problem … the
  scheme … is complicated and may not always work" (§5.8.1), and it doesn't say which
  algorithm draws each distribution (alias / table search, rejection loops for −3 etc.);
  GEN=8 (SFC64, recommended) seeds histories by a function it doesn't give. The LCGs are
  documented (§2.11, Brown's LA-UR) but without the draw order a re-implementation matches
  distributions, not points. So `srcrun.py` runs the user's MCNP: the deck with NPS N,
  PTRAC FILE=HDF5 EVENT=SRC, CUT:p t (t just past the latest source time from TME, so
  particles stop after their first flight), NPS / CTME / STOP / PTRAC dropped, RAND kept.
  History k's random numbers start at its own seed, so its source particle doesn't depend
  on anything after it: these are the full run's first N source particles. PTRAC's Source
  dataset (Table D.10) has x y z u v w, energy, time, weight, cell, particle. Scratch
  folder with links to the deck folder's files (EMBED .inp, READ, SSR, wwinp); MCNP's
  output to a file (a pipe could fill and block); cancel kills the process group. Not run
  against a real MCNP here (none in the workspace): tested with a stand-in that writes an
  HDF5 PTRAC (`tests/data/fake_mcnp.py`); PTRAC's file name is found by content (any
  `*.h5` / `*p` whose kind is ptrac).
- **The suite's own sample** (`sdef.py`, `srcsample.py`) for an instant picture and for
  machines without MCNP, labelled as such. Vectorised per chunk of 1,000 (whole chunks
  sampled and cut, so asking for more keeps the first ones); variables in dependency
  order, position variables last before the direction so CEL / CCC rejection resamples
  only them (their bias weights count once, for the accepted point); EFF judged after
  2,000 tries. Built-ins: analytic inverse CDFs for −21 −31 −7 −41, tabulated
  piecewise-linear (adaptive, exact sampling of the interpolant) for −2 … −6; truncation
  weight = mass in the SI range / whole (not for −21 / −31, §5.8.3 SP Detail). −4 / −6
  with a temperature: Brysk widths (FWHM 177 √T keV D-T, 82.5 √T keV D-D), 14.05 / 2.45
  MeV — MCNP's own formula isn't given. Embedded distributions: the inner range repeats to
  fill the outer (outer picks the period). Repeated structures: path expansion (several
  cells on a level, ranges, element numbers, U=m via the FILL array; left varies fastest),
  PDS level = first negative / zero entry from the right, else the lowest; positions in
  that level's universe frame mapped through TRCL, fill transforms and lattice offsets
  (mcnpviz's own maps, inverted); unindexed lattice entries at or above the PDS level get
  an element uniformly from the FILL array, kept through rejection; acceptance = the
  located path (mcnpviz `_Classifier`) matches level by level. CEL / CCC tested before TR
  (§5.8.6.17: the cookie cutter is in the beam's frame). SP V volumes: VOL, else estimated
  (400k points in the geometry's box). Not sampled: PAR=SF / SN / SP / … energies
  (NaN, grey), cosmic / background, BEM / BAP, POS=VOLUMER, KCODE.
- Checked against the densities: H / L / A / C / S, SB weights (weighted counts = SP),
  Maxwell / Watt / evaporation / Gaussian means, D-T width, truncation weight
  (1 − 2/e for −5 on [0, a]), −7 and −41 moments, embedded periods, DS H / S / T / Q,
  r³ uniform in a sphere, ρ² in a cylinder, π/6 efficiency for a ball in its cube, inward
  cosine law on a sphere and a cylinder (mean μ = 2/3), plane disc, spheroid area
  fraction (13.95 % in the caps vs 10 % for uniform directions), biased polar angle,
  lattice elements uniform and in pin coordinates, SP V, SP W, TR of a cookie-cut beam
  (`tests/test_srcsample.py`, 36 tests).
- **Plotter**: Source chips + count in the toolbar (Deck view only; persisted per
  browser); a `verts` layer (5 px points, unlit) added to the Deck view, its state set by
  a server callback (`src_points`) from the sample, the cut and the view key; energy on a
  log Rainbow scale (mcnpviz Colormap), colour bar in the read-out. Points inside opaque
  solids were invisible (first screenshots): with the source on, the Solids layers go to
  28 % opacity and Ray trace draws the "ghost" look (grey, half see-through, outlines
  opaque — rtview's look for fog), so the points show; outlines and the cut stay.
  Samples live in their own LRU store (8) so they don't push geometry views out of
  `jobs.STORE`; finished results are cached by deck + N + MCNP + DATAPATH + folder.
- MCNP's location: the Run tab since 2026-11-18 (executable, DATAPATH), kept
  in `<user library>/settings.json` (`settings.py`) rather than the browser: the desktop
  window runs in private mode on Qt.
- Tests: `tests/test_srcsample.py` (reader, sampler, source-only deck, stand-in MCNP,
  finding MCNP), `tests/gui/test_source_points.py` (switch, count, cut, Mesh view, MCNP's
  points, MCNP's error under the suite's sample, a deck error).

## Restructure and speed (2026-11-18)

A second look at the whole suite for structure, readability, size and speed.

**Packages.** The 70 flat modules are packages now: `deck/`, `geometry/`, `source/`,
`tallies/`, `materials/`, `runs/`, `ui/`, `nucdata/`, and `tabs/` with one module per tab
(a tab's sections `<tab>_<section>.py`). `app.py` (2,500 lines) is the shell only: the
Tallies, Materials, Modifiers and Parameterization tabs moved out of it, the Source,
Physics, Variance Reduction and Reports panels out of `cards.py` (which keeps the card
blocks and cell tables they share). Only `tabs/` and `ui/` import Dash.

**One way to build a tab.** `ui/widgets.py` has the section, table, field, row, number
box, text box, segmented choice and card preview the tabs used to define for themselves
(most tab modules had their own `_num`, `HIDE`, `_field` or `_row`, and their own way of
cutting a long card preview); the theme no longer pushes colours into tab modules (they
ask `themes`).
Callbacks are `dash.callback` at module level instead of `register(app)` closures, so they
can be imported and read like any function. `dispatch` takes named arguments: each writing
tab declares `EDIT_INPUTS` / `EDIT_STATE` and an `edit()`; dispatch merges them (a name
clash is an error at import). The tally edits are plain text-in, text-out functions in
`tallies/edit.py` (a test used to re-implement them).

**One reader.** Seven copies of "find the cell / surface / data block" are `deck.syntax.blocks`
(title, cells, surfaces, data ranges). Modules in `deck/` import each other, not the
package facade. The built-in source functions (Table 5.15: definitions and numbers) are
`source/functions.py`. Helpers used across modules got public names; dead code (mixer.py,
unused functions, imports and variables) went.

**The CSG evaluator** is the sibling package `mcnpcsg` (numpy only). mcnpviz.csg keeps the
Plotly slices, 3-D meshes and command line (751 lines, was 2,924) and re-exports its API;
cadcsg imports it directly, and its bundled 2,926-line copy (`cadcsg/_evaluator.py`) is
gone.

**Speed.** Measured on a 1,000-cell deck, one edit, Tallies open (the machine was busy, so
times are rough): callbacks per edit 56 → 22, server time ≈ 22 s → 3 s.
- `deck.parse` keeps the last eight models by text: every view of an edit shares one parse.
- Only the open tab draws (`view-<tab>`, set in the browser to the deck's revision while
  the tab is open); a hidden tab catches up from the whole deck when opened.
- The parsed model stays on the server; `deck-model` carries only the revision (it was
  230 KB at 1,000 cells, sent down and back up with every view that read it).
- The plotter rebuilds and the arbitrary-source preview re-samples only when the parts of
  the deck they draw change (`geometry.views.drawn_text`: cells, surfaces, TR, M, IMP, U,
  LAT, FILL, TRCL, EMBED, MODE).

**Can a tab fall behind?** No: tabs hold no state built from earlier edits, so a tab that
missed any number of edits draws once from the latest text, and Dash ignores a redraw's
result when a newer one was asked for. The other direction is guarded: an edit made in a
table drawn from an older revision than the editor holds is refused (tally, nuclide,
library and group tables; their rows are written back by id or position), and card lists
dim and take no clicks while they redraw.

## Feedback round 2026-11-24: repeated structures, tallies, sources

- **Controls never sit in a side-by-side table's column.** Buttons and other controls of
  two tables shown side by side go in a row above or below both (repeated structures'
  New pin / New lattice and the unit's Edit / Axial zones / Delete; Distributions' New /
  Edit / Add / Delete; the material library's Insert; the deck material's libraries and
  S(α,β); New material's basis and decay).
- **Repeated structures are geometry only.** Materials and densities are given in
  Materials › Cell assignments (one place for them). Pins' regions get names so their
  cells can be found there. Zone copies follow their base, so a material is given to the
  base cell (a zone copy refuses one: the next rebuild would undo it).
- **Axial zones carry a temperature, not swaps.** A zone at T holds a copy of the base
  with every material at T: a pseudo-material by stochastic mixing, weights linear in √T
  (Conlin, Brown & Mosteller, LA-UR-05-6225; the manual §5.6.2.4 example is linear in T —
  the user had heard √T; the LANL report uses it), TMP = kT on its cells, S(α,β) mixed via
  MT0 when the xsdir has the temperatures. Temperature materials are derived state
  (rewritten from the base material every time), recognised by their header comment.
  Hand-written swap lines are still read and honoured; there is no UI for them.
- **Picking, not dragging.** Dragging units one element at a time was slow: elements are
  picked (click, Shift/Ctrl-click, drag a box) and filled at once. The pick lives in the
  browser (assets/repgeo.js) and is mirrored to a store; it survives the board being
  redrawn after a fill.
- **A unit goes into the world in a new box cell by default**: the box is cut out of the
  cells it overlaps, found by sampling (7³ points) with mcnpcsg — robust for any CSG, and
  a box reaching outside the world or into a filled cell is refused rather than guessed.
- **One form at a time** below a rule: opening another drops the unfinished one.
- **Tallies stay rows.** Transposing would break Dash's native row filters. Instead the
  modifier columns are grouped under header bands, the tally and what it's on are fixed at
  the left while the rest scrolls, and columns can be hidden (native "Toggle Columns",
  persisted). The per-tally details (FS SD CF SF EM TM CM FQ TF FT) are edited in
  Modifiers › Tally details (they are modifiers), reached from a Details column that
  lists what a tally has. TR is a column (FMESH's TR=; F tallies take none).
  (Superseded 2026-11-25: one table per Modifiers sub-tab, below.)
- **FT as keywords to tick**: the old reference list became the editor itself (21
  keywords, each with its parameters' names from the manual).
- **Repeated-structure tally bins** are built level by level, each level offering only
  the cells that hold the previous one.
- **Arbitrary source = variables.** The old stages (position on a surface / in a volume,
  direction frames, energy, time) are gone: variables, each a value or a density with
  limits, with x y z E mu phi t w as the particle; dependencies in any order with loops
  refused. Always a volume-type SSR (dummy surface + TR, Detail 5): a "surface" is just
  x y z on it. PSC (surface-normal based) no longer applies.
- **DS in the distribution editor** as a second kind (S Q H L T forms); SDEF fields accept
  only the deck's distributions (a library one is added first: one way to do it).
- **Numbers in boxes**: catalog fields whose entry is one number, numeric cell parameters
  and vector boxes use a pattern (marked red at once) and the callbacks refuse non-numbers.
- **Point sources were invisible** (1000 coincident points = one dot): few distinct
  points are drawn as balls of dots.
- **Manual tab**: the PDF loads on first opening (it slowed everything as a hidden frame),
  takes the whole left half, and keeps its size while a splitter is dragged.
- **Found by the browser tests** (2026-11-25):
  - Dash's `fixed_columns` lays its frozen half (with hidden "phantom" copies of every
    cell) over the whole table, so clicks on the scrolling columns never arrived. The
    tally table now holds the tick and the tally with sticky CSS (`position: sticky`,
    `left` = the 68 px In-deck column) instead; the band over Cells / Names / Units is
    "Scores" so the sticky Tally cell spans one column in every header row.
  - The number boxes' `pattern` was invalid in Chrome (patterns are compiled with the `v`
    flag; `[-+]` must be `[+\-]` there): the check never ran and each box logged an error.

## Biasing from the Deterministic Solve; PTRAC in time (2026-11-25)
- **Ask**: the DX solve should write biasing distributions, not only windows; the
  arbitrary source should sample from the adjoint; PTRAC tracks should animate in time.
- **Found**: ordinates already computed the CADIS biased source (q φ† / R) and had an
  SDEF writer (`mcnpio.mesh_source`: a TR box per voxel, group histograms) but the suite
  never offered it. Not used as is: it replaces the user's SDEF with voxel boxes and
  group histograms, which spreads a point or cell source over its voxels.
- **Importance map**: the solve result keeps 1 / (window centre) per particle on the grid
  (`dxsolve.importance`, kept server-side under `imp_key`). For the deck's source its
  mean is 1 by construction (checked in `test_deterministic`).
- **SDEF**: SB cards on the deck's own distributions (`source/adjoint.bias_sdef`). MCNP
  biases each distribution separately, so the best it can take is marginal biasing:
  SB_j ∝ SP_j × E[I | bin j], the conditional mean from the suite's own sample of the deck
  (weighted by the true-source weights). Unbiased whatever SB is; the score checked equal
  with and without. Built-in energy functions get SI H bins at the group bounds first.
  DS, SI A and SB functions are left as written (said in the report).
- **RSSA**: sampling–importance–resampling over the variables' source (pool 10 × n, at most
  5 M, systematic resampling, w' = mean(w I) / I). Joint in position and energy and free
  of any histogram of the source; zero-importance regions kept at 10⁻³ of the mean so the
  source stays complete. No symbolic regression or fitted CDF: the importance is a table.
  Considered: inverse-transform over the biased (cell, group) table with positions uniform
  in a voxel — wrong for sources smaller than a voxel.
- **PTRAC in time** (mcnpviz): each segment carries its two events' times (interpolated
  where a cut clips it), sorted by end time; the player's 48 frames (log-spaced over the
  times when they span > 2 decades, then "all") are drawn in the browser as a prefix of
  segments plus the ones in flight cut at the frame's time — no data per frame, so the
  HTML export animates too.

## Arbitrary source redesigned: independent / dependent variables (2026-11-25)
- **Ask** (user, explicit): each variable is a distribution sampled by inverse transform; a
  subsection per required variable (x y z, u v w, E, t, weight), marked, not removable;
  any number of the user's own; independent = discrete values with probabilities (one
  value = constant) or a PDF in the equation editor with limits, divided by its integral,
  the limits usable in the PDF; dependent = an equation of other variables (asked when the
  sphere example's x = R cos ν cos ς turned out not to be a PDF); u v w replace mu / phi;
  biasing by the DX adjoint with the weight corrected as MCNP does; the user's own random
  number generator, Sobol' included; the DX solve able to use this source.
- **Names**: MCNP's u v w are the direction cosines, so the weight is `wgt` (written
  `\text{wgt}`; the equation parser now reads `\text{}` / `\mathrm{}` words and
  ς / ϱ / ϖ / ϰ). Limits inside a PDF are `v_{min}`, `v_{max}`.
- **PDFs that use other variables** are kept (the user's earlier spec: "a function of a
  defined variable"): sampled per particle on 257 points. A PDF that uses others but not
  its own variable is flagged — that is usually a dependent variable typed as a PDF.
- **One uniform per sampled variable** (`source/rng.py`): an (n, d) table, columns in the
  sampling order, so Sobol' / Halton keep their structure across variables. No rejection
  anywhere (it would break that). Generators: numpy's PCG64 / Philox / SFC64 / MT19937,
  scipy's Sobol' (scrambled or not), Halton, Latin hypercube, or `module:function` /
  `file.py:function` returning n × d in [0, 1) (checked).
- **Direction**: u v w normalised (u = −x on a sphere of radius R is −x / R); the report
  says by how much. u = v = w = 0 is an error.
- **UI**: cards drawn only when a variable is added / removed (typing never redraws an
  equation box: MathQuill would lose focus); every field written back into the `ss-vars`
  model by one pattern-matching callback; Independent / Dependent and Discrete / PDF
  switch parts clientside; errors and notes on the variable's card; a histogram per card
  (inline SVG, no Plotly per card).
- **Biasing**: kept as sampling–importance–resampling (weight = mean(wgt·I) / I, i.e.
  true over biased probability). Given the pool the expected score is the pool's, and the
  pool is an unbiased sample, so it is unbiased; the cost is repeats when the importance
  is very peaked (reported).
- **DX source**: `ordinates.density_source(q)` (a (G, cells) count, any scale);
  `runs/deterministic._arbitrary` bins 200 000 particles' weights by voxel and group,
  drops (and reports) what falls outside; directions dropped (the solve's sources are
  isotropic). Checked: the deck's point source written as variables gives the SDEF
  answer within the point-source treatment (first-collision vs voxel).

## ENDF/B-VIII.0 decay data; depletion steps (2026-12-04)

The user: move to ENDF (no OpenMC dependency: copy what is needed to parse it, get the
ENDF/B-VIII.0 libraries; purge ICRP-107). Then: find the time steps between MCNP transport
solves of a depleting / activating deck with the S_N solver standing in for MCNP, and let
the user run those MCNP solves, transmuting the material cards explicitly between them.
The corrector is *not* an MCNP solve: MCNP runs once per step and is the answer.

- **Data.** NNDC's ENDF/B-VIII.0 full library (the user downloaded it; neither this
  workspace nor the Mac's shell reaches NNDC / IAEA). `tools/build_endf.py` reads its
  decay, nfy and sfy sublibraries with the `bateman` package's ENDF-6 readers:
  `read_decay` (already native) and the new `read_nfy` (adapted from OpenMC's
  `FissionProductYields`, MIT; LICENSE-OpenMC in the package) → `chains.json.gz` (3820
  nuclides, 3560 radioactive; daughters as OpenMC's chain builder makes them: RTYP
  sequence and RFS, a missing isomer → its ground state, SF and "unknown" without a
  daughter, a zero half-life stable) and `yields.json.gz` (31 fissioning nuclides
  neutron-induced, 9 spontaneous). ICRP-107's file and licence are gone. The emission
  lines stay decay_2012's (same isomer naming as ENDF; 129 of 1913 half-lives differ by
  > 5 %, mostly far from stability, a few ground/isomer swaps: Mn-58, Y-84, Rh-102 —
  ENDF's are used). The chart's "no decay data" now starts above roentgenium (Z = 111).
  ICRP-74 / -116 dose responses are not ICRP-107 and stay.
- **bateman fed lazily.** `decay.bateman_data()` is now a `bateman.NuclearData`
  (`SuiteData`) that answers decay and fission yields from those files nuclide by nuclide,
  as bateman's network reaches them (irradiation adds nuclides no decay chain reaches).
- **The plan** (`source/depletion.plan`): regions = the deck's material cells owning
  voxels of the S_N mesh (atoms/cm³, so no volumes needed); each gets its own M card
  (`write_materials`: a tagged block; nuclides with a table at the region's library, else
  folded into the natural element's table, else inventory-only). Per S_N solve
  (`sn_rates`, geometry sampled once and reused: `build(samples=…)`): region group flux
  (voxel-volume average × source strength / source rate) × each nuclide's group
  responses collapsed in that material (`lib.nuclides`) → one-group rates per MT
  (bateman's transmutation channels, and MT 1 for weights). Step: predictor P (start
  rates) → S_N at P → corrector C (average rates) from the start. Error = max over
  regions and nuclides that matter (≥ 0.1 % of the region's σ_t-weighted interaction rate
  or of its activity) of |P − C| / C — the error of a start-rate step, which is what an
  MCNP step is. Over 5 % (`TOL`): redo at h·max(0.2, 0.9√(tol/err)); else next h =
  h·min(4, 0.9√(tol/err)). First step: end/1000. Two S_N solves per step (start, predicted
  end). He-3 box (1e19 n/s, 1 y): 7 steps, 14 solves, 1.3 s.
- **MCNP steps** (`start`, `advance`, `State`): step k's deck = region M cards + one F4 per
  region with FM bins `(1 m mt)` for every transported nuclide × its ACE reactions that
  transmute (from the table's MTR list), m a single-nuclide material: MCNP's own
  continuous-energy per-atom rates (× 1e-24 × strength). `advance` reads the MCTAL (a
  wrong run is refused by its bin count), runs Bateman over the step with those rates and
  writes deck k + 1 (the last: materials only). The whole inventory (≥ 1e-20 of the atoms)
  is kept in the state, saved as `<deck>.depletion.json`; the largest relative error of a
  rate that counts is reported when over 10 %.
- **UI**: Bateman › Irradiate the deck (strength, time; the plan runs from the Run tab,
  What: *Depletion steps*, local only; its S_N settings are the Deterministic Solve tab's
  — `deterministic.MESH_STATES` / `mesh_settings` — so they are set in one place). The
  Run tab's "Back to the Deterministic Solve tab" pointed at a panel that doesn't exist
  ("Deterministic Solve" is the label; the panel is "Deterministic"): fixed with the new
  "Back to the Bateman tab".
- **Then** (same day, the user: "address those bullets"; tests with more than one cell;
  Keep's particles multi-selectable):
  - *History.* `Period(kind, seconds, level)`: irradiate at level × nominal, or cool. A
    cooling period is one decay step (no transport; in the MCNP phase no tallies and no
    run, `advance(…, None)`); h carries over between irradiation periods. UI: a table
    (Period / Duration / Unit / Level), *Add a period* alternates irradiate / cool.
  - *KCODE.* `Norm("power", W, q MeV)`. The plan builds the S_N problem with no fixed
    source and runs `ordinates.eigenvalue` (new: power iteration on `solve` with the
    fission source, warm-started from the last k and shape); the flux shape is scaled so
    Σ_cells V Σ_i N_i σ_f,i φ · q = P × level. The MCNP phase scales MCNP's per-source
    rates the same way from the FM MT 18 bins and the volumes, and reads k from the
    MCTAL's KCODE block. With a materials filter, every fissile material must deplete
    (`check_cells`). 1 MW, 30 d, U-235 core + shell: 6 steps, k ≈ 0.86, 1109 nuclides,
    58 s.
  - *Isomeric branching.* `tools/build_endf.py` also reads the neutron sublibrary's MF8
    (final states), MF9 (multiplicities) and MF10 (production cross sections, as fractions
    of MF3) → `branching.json.gz` (100 targets; MF9 used as given, the remainder to the
    residual's ground state). `decay.branch(target, mt, bounds, group rates)` averages the
    fractions over each group in lethargy (9 points) weighted by its rate: S_N's group
    rates in the plan, the rate tallies' E bins (the S_N groups) in the MCNP phase. Gaps
    in ENDF: no Ag-109 → Ag-110m (no MF9/10).
  - *Small cells.* A region is any material cell a sample point finds (its voxels
    weighted by the samples in it), so a plate thinner than a voxel depletes too, in the
    flux of the voxels around it. Volumes (for the power): VOL, else 400 000 random points
    in the mesh box (`box_volumes`, every placement its own cell): 25.6 cm³ plate → 26.4.
  - *Materials that deplete.* `plan(materials=…)`, a multi-select (empty: all).
  - *Repeated structures.* MCNP's F4 of a universe's cell sums its placements, so a
    depleting cell in a universe placed more than once is refused (`check_cells`) until
    `geometry/unfold.unfold` gives each placement its own cells: top-down from universe
    0 in deck order; the first placement keeps the universe, later ones get a copy (new
    universe and cell numbers, `#n` / `LIKE n BUT` inside renumbered, explicit `U=`),
    FILL=u (its transformation kept) and lattice arrays (written out, entries equal to
    the lattice's own universe left as they are) naming the copies, recursively. Only
    universes holding a depleting material are split. Per-cell data cards get the new
    cells' values; U / FILL / LAT / TRCL in the data block and per-element FILL
    transformations are refused. `shared(text, materials)` says what would be split (then
    the UI's warning above *Split the repeated structures*, since replaced by zones). Checked with mcnpcsg's locate:
    a 3×3 lattice placed twice → 18 distinct fuel cells.
  - *Bateman › Keep*: the particle chips moved from Emissions to Keep ("Particles in the
    source", several at once); Emissions shows every particle emitted.
  - Tests: `tests/test_depletion.py` on three-cell decks (a block, a thin gas, a sub-voxel
    plate), a lattice placed twice, a U-235 core + shell (KCODE, run when
    `SUITE_TEST_U235` names a folder with 92235.710nc); the GUI test plans a history with
    cooling and steps through it.

## Bateman inventory from the library; optimization pass (2026-12-05)

- **Start from: Nuclides removed** (asked, with a link): a composition is made in one
  place, the Data tab. The Bateman inventory is a library material or a cell's;
  **New material ›** beside the picker opens Data › New material (`data.from_materials`,
  the one writer of that jump). What the nuclides table gave that the library didn't, an
  amount as an activity, moved to the amount's unit: g, kg, mg or Bq … Ci of the material
  at 0, converted by its Bq/g (`bateman.mass_of`; a material with no activity asks for a
  mass). Gone with it: the 1,913-row radionuclide catalog (its Emits filter), the
  inventory table and their callbacks.
- **Page load**: callbacks at load 86 → 68, idle ~12.9 → ~9.8 s (this sandbox), DOM nodes
  16.5k → 9.8k. The Bateman and Data tabs added since the last pass ran their views at
  load (a Bateman solve chain through the material store, the Data views' table queries,
  mode boxes and previews); they now start from the layout (the first results written
  into it: the New material hint, the empty preview, the Cross sections view shown,
  the library-material fields) and run when their tab opens (`view-<tab>`).
- **Dead code**: `geometry.mesh.embed_cards` (superseded by `place_mesh`) and its tests;
  `decay.energy_cards`, `decay.n_needed`; unused constants (`runner.REMOTE_DEFAULT`,
  `reactor.PER_SECOND`, `inventory.QUANTITIES`) and attributes; CSS of removed views
  (`.xs-explorer`, `.xs-nuclides`, `.lib-nuc`, `.lib-val`); a stale help column; lint
  (unused imports and locals). Kept on purpose: functions only the tests call that are
  the module's API (`decay.atoms_from`, `decay.write_source`, `axial.set_swaps` — hand
  swaps are still honoured —, `reactor.remove_tallies`, `rssa.track_size`).

## Grids: TR, spherical meshes, outside-the-geometry warning (2026-12-09)

User: "We need TR-applied FMESHs to be accurately represented. We *should* issue a warning
if FMESH extents go beyond the geometry definition." (Also: "I don't think there are
spherical meshes in MCNP" — FMESH has none (XYZ / RZT only, §5.11.2), but the
weight-window generator's MESH card has GEOM = RPT / SPH (§5.12) and WWINP files nwg = 3,
so the grids draw them.)

- **TR**: the grid is built in its own (auxiliary) system and carried into the main
  system by the deck's TRn as mcnpcsg builds it for surfaces (`MCNPModel.transform(n)`:
  r_aux = A r + b; main = (p − b) A) — one transform for surfaces and mesh, so they agree
  by construction. Point → cell index goes the other way. A missing / unreadable TRn: drawn
  untransformed, said in the read-out. mcnpcsg keeps the data cards
  (`MCNPModel.data_cards`) and reads FMESH TR numbers (`fmesh_transforms`).
- **Outputs**: FmeshView places an FMESH result by the deck's TR card too (the meshtal file
  carries no transformation; the runtape's transformation_matrix layout is unclear in the
  manual) and notes when the runtape read differently.
- **Angles**: the MESH card's φ / θ in revolutions, radians or degrees, told apart by the
  last entry (Detail 5); FMESH's θ is revolutions.
- **Outside the geometry**: 40 000 points spread evenly through the mesh volume (in its own
  coordinates, then transformed), classified by mcnpcsg's Classifier; outside = no cell of
  the real world, or a cell with zero importance for the mesh's particle. Warned above
  0.5 %. Checked against an exact case: a cylinder r 20 × 120 in a sphere r 50 → 20.09 %
  (estimate 20.27 %). Shown in the Grids read-out / slice legend and as ⚠ in the Tallies
  table's On column (hover: how much). Cached per deck text.

## Feedback round: order by dragging, data for runs, stripes, gaps, regions, grids (2026-12-09)

User asks, after the nuclear data libraries: (1) "the xsdir is *within* DATAPATH" — what
did the message mean; (2) drag to sort the XSDIR order; (3) confirm before deleting a
profile; (4) remote and local repositories on one profile; then low-contrast striped rows
in every table; a way to see the gaps the ray-trace check finds (reduced opacity, as the
source view) and user-defined regions highlighted; FMESH / WW grids drawn; and what makes
a history version lateral or vertical (below: proposed, not built).

- **Cross sections for runs: one setting.** The Run tab had its own DATAPATH box
  ("$DATAPATH, else the loaded xsdir's folder"), but a local run used only the box, and
  MCNP 6.3 takes `xsdir_mcnp6.3` from DATAPATH even when the suite reads another xsdir
  there. The box is gone: a run here (and the plotter's MCNP source points) gets
  DATAPATH = the folder of the xsdir the suite reads and `xsdir=<its name>` on the
  execution line (top of MCNP's search order, manual App. B) — `runner.data`. A DATAPATH
  among the Run tab's environment variables takes over (nothing added then). The files
  table lists the xsdir; What Run does shows `export DATAPATH=…`.
- **XSDIR order by dragging** (`assets/sortable.js`, generic `.sort-list[data-store]`):
  the installed libraries as rows; ticked ones first, in order, dragged by the row
  (pointer events, transforms only, so React's DOM order is never touched; the rows stay
  where dropped until Dash's redraw arrives); tick box adds at the end / removes;
  Alt+↑/↓ on a tick box moves it. `nd-order` is a store of keys (None: the registry's
  activated order; a profile switch resets it).
- **Profile delete** asks (dcc.ConfirmDialog, as the rest of the suite).
- **Repositories**: an archive path that isn't a URL is taken beside its repository's
  libraries.json — urljoin for a repository on the web (nd_manager would have read it as
  a local path), the folder for one on disk; `file://` works for both. Tested with a
  repository served over HTTP on 127.0.0.1 and one on disk in one profile.
- **Striped rows**: `TABLE_STYLE`'s first data rule, `row_index: odd` →
  `backgroundImage: linear-gradient(var(--stripe), var(--stripe))` (`--stripe`: 4 % of the
  text colour, transparent: any theme). An image, not a colour, so it lies over a row's
  own background (library rows, a tally table's sticky columns, which set
  `background-color !important`); the selected / active states set the colour and
  `backgroundImage: none`. Row highlight rules use `backgroundColor` (no shorthand mixed
  with longhand). Checked under virtualization: the stripes follow the data rows while
  scrolling 400 materials. The last two paginated tables (tet quality, tally values)
  scroll instead.
- **Gaps and overlaps as shapes**: after the lines, each of the 12 largest problems gets
  a shell — a grid around its pieces (spacing from the median piece length, 1/120 to
  1/40 of its extent, ≤ 800 k points), classified with the same Classifier, the points
  of that problem (kind, universe, cells) blurred (σ 0.75 voxel) and wrapped by marching
  cubes; none when the median piece is under two voxels (speckle, not a shape: the
  lines show those). Drawn translucent (0.55) in the problem's colour.
- **See-through while something is inside** (`geo-fade`, `geometry_regions.fade`): the
  source points, the check's problems (for the deck as it is) or highlighted regions →
  Solids' faces 0.28, Ray trace's ghost look. One store replaces the source's own switch
  and the check's set_props. (Investigated a "vanished" ghost picture: it is drawn; 50 %
  grey over the dark theme simply reads as background around a bright shell.)
- **Highlighted regions** (`geometry/regions.py`): a macrobody (as one more surface) or a
  cell expression over the deck's surfaces and cells, added as one more cell to a copy
  of the model and evaluated by `PointEval` in field mode on a 96-point grid over the
  deck's bounds — the region's own field, no fills walked — then marching cubes; volume
  by the divergence theorem (64 for a 4 cm cube, 2.1e5 vs 2.05e5 for an RCC clipped by
  the bounds). Cached per (deck, region).
- **Grids** (`geometry/grids.py`, toolbar switch): FMESH (xyz/rec, cyl/rzt; ORIGIN, AXS,
  VEC, IMESH…KINTS), the MESH card, and the VR tab's .ww file (mcnpviz.wwio). 3-D: lines
  on the outer faces only (a full lattice of lines is unreadable), clipped segment by
  segment at the cut planes. Slices: the grid cell index of every pixel, boundaries
  where it changes (any orientation, either geometry), as a heatmap in the grid's colour;
  the legend names the grids. Spherical meshes and an FMESH's TR are not drawn / applied.

**Revisions vs configurations in the history** — proposed here, built as agreed: see *History: revisions and configurations* below.

## Nuclear data libraries in the Data tab (2026-12-09)

LANL's nd_manager (0.2.0, a single-file CLI) ported as `nucdata/libraries.py` and given a
section in the Data tab.

- **Shared with nd_manager**: the same configuration file and schema, the same data-path
  layout (`database/database.json`, `database/xsdir_<lib>`, `docs/README_<lib>.md`, the
  written xsdirs at the data path's top), the same download-path layout. A profile or an
  installation made by either is the other's. Only addition: `support.pending.json`, a
  code's new rules waiting for review (nd_manager asked on the terminal).
- **Prompts became arguments or the page**: profile creation takes a data root (no
  questions); new code rules are listed for review; "Update XSDIRs?" is the Write XSDIR
  button; errata found by Update are named and installed like any library (ticked).
  Built-in repositories found next to the script are not searched: a repository on disk
  is added in Profile settings like any other.
- **Fixes and tightening**: an archive whose SHA-512 doesn't match is never kept (the
  script moved it into place first, then warned, and the bad file then counted as
  downloaded); tar archives extract with the `data` filter (no member outside the staging
  folder, no links out; checked by hand before Python 3.12); a library's files are moved
  in only once none collides, and a failure part-way takes back what it moved; an
  erratum's continuation lines are skipped however many (the script skipped one); the
  exclusions are one compiled alternation per library (the per-rule loop only names the
  rule that matched); a library's filtered fragment is made once when several xsdirs use
  the same rules; xsdirs are written to a temporary file and moved over; a whole xsdir
  given as a library's fragment is read from its `directory` line; certifi's roots are
  used for TLS when installed (a python.org Python on macOS has none of its own until
  *Install Certificates* is run); the errors that ended the script are LibraryErrors the
  page shows.
- **awr_data**: nd_manager copied LANL's `awr_data` (shipped with it) into the data path
  and stopped without it. The port uses one already there, else writes one from AME2020
  masses and IUPAC abundances (every nuclide, and each natural element abundance-
  weighted), in neutron masses of 1.008664967 u: H-1 comes out 0.99916733, MCNP's own.
- **Jobs**: Update, Download, Install, Uninstall and Write XSDIR run as `jobs` (one at a
  time), polled every 0.4 s for a bar per library (bytes read of the download, or of the
  archive while it unpacks); Cancel stops a download at its next chunk (its `.part`
  removed) and an install after the library it is on.
- **One place for nuclear data**: the xsdir the suite reads moved from Materials to the
  end of this section (the box, its Load and the store `xsdir-key` keep their ids);
  writing an xsdir makes the suite read the code's own one (xsdir_mcnp6.3 first).
- **Not reachable from here**: LANL's hosts are blocked from the development container,
  so the manifests' schema is the script's reading of them; the tests use a repository
  on disk in that schema (`tests/nd_repo.py`: two libraries, an erratum, a tar.gz, a
  tar.xz and a zip, an exclusion with a continuation line).

## What an edit costs the browser (2026-12-05)

Measured on a 1,000-cell deck (`MCNP_SUITE_PROFILE` for the server, Chrome's profiler
and a count of the store's dispatches for the browser): the server answers an edit's
callbacks in well under a second; the browser took 2–3 s to settle, and the same 1.3 s
of it for a 90-line deck.

- **Where it went**: Dash's renderer keeps the page in a Redux store; each callback makes
  some ten changes to it (asked for, prioritized, sent, answered, its outputs' loading
  state on and off), an edit's ~25 callbacks some 300–430. At each change every component
  on the page (~2,600: every tab is in the layout) runs its selector. Adding 2,600 empty
  components to the page doubled the time, so it is that, not the deck.
- **One redraw per burst** (`assets/batch_render.js`): the store is caught as the
  renderer sets `window.store`, and the components' subscription (react-redux's, the one
  made after the renderer's own) is told once per task instead of once per change. The
  renderer's observers still run at each change; a user's input event still reaches the
  components at once (a controlled input must not lag a key). The store's dispatches cost
  2.4 s → 0.24 s per edit on the big deck; Materials settles in ~1.1 s (was 3.3).
- **Views send only what changed**, beyond Tallies: `@drawn.view` wraps a callback whose
  last output and argument are its digests (`drawn.store`). The Materials views (cell
  assignments: two 146 KB payloads per edit before; the material list, MT, nuclides, the
  library, BURN and ACT, banner, counts), Geometry's volumes (92 KB), areas, the
  reference picker's and the transform target's options and the transform preview.
  Inputs' values the user may have changed since are sent always where a stale one would
  stay (`@drawn.view("value")`); a refused edit in a table resets its view's digests so
  the next redraw puts the deck's values back. Unchanged controls no longer echo into
  their writers (BURN, ACT, MT each fired a callback per edit to find nothing to write).
- Kept digests in the browser, not on the server: the digests come back with the outputs
  in one response, so they always describe what the page applied — a server-side record
  of what was sent goes wrong when Dash drops an older response for a newer request.
- **Page scripts** that dress new elements (tooltips, folded sections) look only at the
  added nodes, not every element with an id at every change.
- **A test that failed only in long runs**: `test_bateman_source_as_a_histogram` took every energy binning's name to hold "Energy"; another test adds one that doesn't. It checks that only energy binnings are offered (none of time or cosine).
- **Stale tests** brought up to date: `test_ksrc_points` assumed the KCODE block opens by
  itself (the Sources tab's blocks start closed since the Materials/RSSA pass);
  `test_material_library_into_deck` sized the row ticks by the row (they are the uniform
  20 px checkbox now); `test_deck_material_view` looked for the old explorer's heading
  (the Data tab's first view is Cross sections now).
- **Repeated structures**: its board view (`geometry_lattices.show`, the cell picker's
  options for every cell: 49 KB on a 1,000-cell deck) is a `drawn.view`; it ran twice
  when the tab first opened (the layer list emptied resets the layer picker, which redraws
  it) and sent everything both times. **Deterministic**'s mesh fit and geometry choice
  take `view-Deterministic`, not every tab switch. Geometry's first open on the big deck:
  3.5 → 2.0 s; Materials, Physics, VR, Data and Reports about halve.
- **Tables stay scrollable** (paging them was tried and dropped: scrolling is wanted).
  A table as long as the deck draws only the rows in view: `widgets.table(...,
  in_view=True)` (DataTable's virtualization) for the cell assignments, volumes, areas
  and the Source/Physics/VR per-cell tables. 1,000 cells: the assignments table 17k
  elements → ~340; Materials shown again 1.1 s → 0.5 s; an edit settles in ~0.9 s.
  What it took (`IN_VIEW_CSS`): the rows and the sticky header are one table in the
  body's fragment (`.cell-1-1`), which DataTable sizes by measuring — at 1e6 px when
  drawn hidden, so the fragment and its table are held to the table's width (exactly:
  a width the columns could grow sends DataTable measuring without end, a stack
  overflow; and not the empty fixed-column fragment `.cell-1-0`, which then pushes the
  body off to the right); at 0 px tall with no rows, hiding the header and its filter
  menus, so it is at least a header tall; and its borders kept separate (collapsed,
  they belong to the table's grid, not the sticky header cells, and the rows show
  through the header's lines). One rule per selector (DataTable keeps a selector's
  last rule). A ticked row is redrawn as a new element (a test clicks, not `check()`).
  Three more: DataTable measures a row's height once, as soon as it has a row: hidden then
  (its tab closed, its block folded) it reads 0 px and never draws one (the material
  library, filled with the page, showed none) — a hidden cell of such a table gives its
  style's height (`tables.js` reads `clientHeight` through that); its body counts the
  rows only, so a few rows sat under the header (the body is at least as tall as its
  table: `min-height: max-content`) and at the end of a long one the last rows couldn't
  be scrolled to (`tables.js` pads a body taller than its view by the header's height
  and a row's worth of lines); and a table whose view changes size (its tab opens) is
  told it scrolled, so it counts again. The material library list draws in view too.
  Shift-click (`tables.js`) mapped a box to its row by its place among the drawn rows,
  but `derived_viewport_indices` still lists every row: scrolled, it ticked the wrong
  ones. Where the drawn run starts is found by matching its rows' text to the data in
  the order shown (all of them, so equal rows don't mislead; no match: a plain click).
- **Sources**: the arbitrary-source preview (16,384 particles, 37 KB) re-sampled at
  every deck edit, though the deck is only its records' spare surface number: it keeps
  a digest of what it was drawn from (`ss-preview-of`) and an edit that leaves that as
  it was draws nothing. The default u, v equations are written as the equation boxes
  write them (`w^2`, not `w^{2}`): the boxes rewrote them as they mounted, which changed
  the model and drew the preview again. The Cell picker's options (58 KB) are a
  `drawn.view`. Per edit on the big deck: 0.87 s settled, the 37 KB + 58 KB gone.
- **Data**: the chart of nuclides is 430 kB (a hover text for each of 3,000 squares on
  a 178 × 119 grid, and the grid); a tick in the constituents, a new nuclide or the
  mode switch changed only its outlines and sent it all again. Those now send a `Patch`
  of `layout.shapes` (`nuclide_chart.outlines`) when the chart is drawn in the same
  colouring (`da-view` remembers it): 1.7 kB, 0.3 s.
- **The Boundaries table** compares with what the page holds (its data and ticks are
  State already): equal, nothing is sent, so its buttons' callback isn't set off per
  edit.

## Eleven small things, and ACT in Materials (2026-12-05)

- **Assignment banner** (`materials_cells.banner`): `position: sticky; bottom` inside the
  Materials panel (the scroll container): "M3 · fuel selected for assignment · to cells 1,
  2"; a click scrolls to Cell assignments. Not a second Assign button (one way to assign).
- **Depletion & Activation**: the BURN section renamed; ACT (`materials/act.py`) gets every
  keyword: FISSION / NONFISS as particle chips (all five → `all`, none → `none`), DN, DG,
  THRESH, PECUT, HLCUT, DNBIAS, NAP, SAMPLE, DNEB / DGEB as weight / upper-energy tables.
  Written one keyword at a time like BURN; MCNP's defaults until a control changes (a
  click on the default chip set writes nothing). The Physics tab's generic ACT block is
  dropped (`cards.OWN_SECTION`), so there is one place to set it.
- **Data**: the New material | Deck cells switch under the chart.
- **Sources › Distributions**: the list's rows have radio buttons (single row selection)
  that pick the distribution; the click on a cell no longer does (one way). The radio
  follows its row when the list reloads.
- **Bateman › Transitions**: "Hide flows below [1e-6] of the largest", a number box.
- **Modifiers / Responses**: list and definition tables up to 70vh; New (Responses: New |
  Upload, 50/50) under the tables, the whole width; room between the UNC switches. The
  editor shows only while its kind is the library shown (`editing == kind`): an attenuator
  being made no longer shows in Responses.
- **Run**: the Back to … buttons under the hint.
- **Check boxes**: one size, `--check` (20 px): the tables' row selectors (regular and
  compact alike, so no row heights change) and plain check lists; chips and segmented
  controls hide theirs; the dropdown menus' and the filter menus' stay their own size.
- **Plotter legend**: cells as "ID: name" ($ comment; "ID" alone without one), in the solid
  view (`cad.legend_name`) and the ray-traced one (cadcsg's comment reader).

## Data views: sorting and filtering, particle colours, yields interpolated (2026-12-04)

The user: every table of the Data views sorts and filters in the way its columns call for
(Mode: the menu filter); decay plots coloured per particle with the Bateman tab's toggle
chips; the yields table should hold as many entries as the curves have markers; yields at
any energy, interpolated; Constituents one plain table without half-lives; the chart
shrank sideways after scroll-zooming.

- **`ui/tablequery.py`**: filter, sort and page in a callback (filter_action, sort_action,
  page_action "custom"). A row keeps the number behind a shown text as `_column` (half-life
  in s, branching in %); number columns take typed comparisons, half-life columns with a
  unit (`< 1 d`); text columns any of the comma-separated words; menu columns (the
  `<id>-ddf` store) the values picked. Text sorts naturally (Pu-239 before Pu-241). Rows of
  one nuclide repeat its name (sorting or filtering would orphan blank ones).
- **Menu filter fix** (assets/tables.js): clearing a menu to "any" when it was the only
  clause set filter_query to "", which the DataTable doesn't read back: it kept the old
  clause and put it back with the next typed filter. It now writes an empty clause.
- **Decay plot** = `bateman.figure` (now with `who` / `dash` per component and a `unit`):
  colour per particle, dash per nuclide, the β continua included; `da-particles` chips.
- **Yields**: `ND.fission_yields(n, at)` returns sets {label, E, interp, ind, cum, chain};
  interpolated sets are linear in E between the tabulated energies around them (held
  outside). The old table was the 10 largest cumulative yields beside chain-yield curves
  (two different things); now one kind at a time (chain / cumulative / independent) and the
  table is the plotted points, a row per A or product and a column per energy, paged.
  The depletion then used the tabulated set nearest 0.0253 eV for every fissioner; the
  user asked for the same interpolation there: each region's fissioning nuclides get their
  yields at their fission-rate-weighted mean energy (`decay.fission_energy` over the S_N
  group rates in the plan, over the MT 18 FM bin's E bins in the MCNP steps), layered on
  bateman's data with `ManualData.add_fission_yields` in `transmute`; the corrector averages
  the start and end energies. One rule for both: `decay.interpolate_yields`. The developer
  README's "Depletion: planning, zones and the MCNP steps" covers the whole scheme.
- **Chart width**: equal aspect (scaleanchor) with `constrain="domain"` shrank the plot
  area whenever the ranges' ratio left the box's (a wheel zoom clamped at the chart's
  edges); `constrain="range"` widens the range instead.

## Data tab in the plotter pane (2026-12-04)

The user: the Data tab had too much in one pane. The chart and the new-material form stay
in the right pane; the visualizations take over the plotter pane wholesale (like the
manual's PDF), with a bar of views instead of sections. Constituents' rows get tick boxes
that choose the nuclides the views show; no "Data for" dropdown.

- **Stage view** `stage-data` (in `switch_stage`, like `stage-manual`; the Data tab makes
  the workspace `manual` so the stage fills the left half). A segmented bar (`da-view-tab`:
  Cross sections, Decay, Reactions, Excited states, Isomer branching, Fission yields) shows
  one `da-v-*` div; each view's callback returns early (PreventUpdate) unless it is the
  active one, so only the shown view is computed.
- **One selection**: `da-sel` = the ticked rows' nuclides (`da-parts` in New material,
  `da-cellparts` in Deck cells, both `row_selectable="multi"`). Added nuclides come ticked
  (`tick_parts` follows each tick to its nuclide when rows are added or ✕'d); a newly
  picked cell's rows come ticked (`tick_cells`). The chart fills the ticked squares and
  outlines the rest. The explorer's own Nuclides picker is gone (one way to choose): it
  draws the σ of the ticked nuclides (an elemental table counts for its element).
- **Many nuclides per view**: the decay, reactions and yields tables lead each nuclide's
  rows with its name; the line spectra, level schemes, branching and yield curves carry it
  in the trace names; the excited-states schemes sit side by side.
- The rail's buttons were shrunk by the control-height rule's `.rail button` reset (36 → auto);
  restored to 36 px in a 46 px rail.

## Zones of a core's assemblies (2026-12-04)

The user, on splitting every placement: a core of millions of pins would make the deck
unwieldy. Zones instead, an assembly the zone size, grouped when S_N rates agree within
10 %; like assemblies by reflectors or absorbers must still come out apart. No edge split
within an assembly yet. Asked what the S_N solver does with a full core: it voxelizes the
real geometry (sample points located through FILLs and lattices, each voxel a mix of what
they hit) and solves it whole, so placements differ as they really do; until now the
planner merged a repeated cell's placements because a region was a cell number.

- **Engine** (`geometry/unfold.py`): one claimer for every policy — shared (as written),
  per placement (`unfold`) and per zone (`unfold_zones`: the elements of a level lattice
  get zone ids; memo (zone, universe) → one copy per zone; the first claim keeps the
  original). `multiplicity` (placements per cell, nested lattices multiplied, by a
  topological pass) and `levels` (lattices placed once whose elements hold a depleting
  material, outermost first).
- **Repeated cells unzoned**: no longer refused. MCNP's manual (§5.9.1.5.5, and BURN's
  MATVOL note) says a repeated cell's volume is one occurrence's, so F4 = Σ placements /
  V₁: the MCNP steps divide by the placements (`State.counts`); the plan's volume is VOL ×
  placements, or sampled over the whole problem's box (all placements; 10⁶ points).
- **Zoned plan** (`depletion.zoned_plan`): plan the per-element deck recording, at every S_N
  solve, each region's one-group flux and per-atom rates ≥ 0.1 % of its interactions;
  group elements of one design, brightest first, into the zone they differ least from if
  within tol of every member (complete linkage over the whole history); write the zoned
  deck; map the plan to it (volumes summed, inventories volume-averaged, "set by" labels
  as "cell o in [i j k]"). The plan keeps the zoning (level, zone of each element, the
  deck's hash): step 1's deck is the zoned deck, refused if the editor's deck changed.
  Test core (5×5 of 3×3 He-3 pins, a point source at the centre, a design B in the
  middle): 21 elements → 5 zones (the rings around the source, the other design alone),
  largest in-zone difference 7 %, 12 S_N solves, 6 s.
- **UI**: Zone by (the lattices, or no zones) and Zone tolerance (%) replace "Split the
  repeated structures"; shown when the deck has a lattice to zone.

## Data tab; one control height; isomer gaps in the interface (2026-12-04)

The user: the chart of radionuclides gets a tab of its own, "Data": the cross-section
explorer moves there; new materials are built there (Add to library); a chart click adds the
nuclide to the material's constituents and plots it; the explorer picks deck cells itself
(their constituents read-only, by cell, highlighted on the chart, macroscopic Σ / mean free
paths plotted); Cell assignments gets a button to it. Sections for decay, cross sections,
yields …, all driven by the chart's selection (or the cells'); later added: excited states
(isomer levels) and Reactions with Q values. Also: every button, dropdown, chip and input
box the same height; the isomer limitation said in the interface.

- **Modes** (a segmented switch, the user's pick): *New material* (editable Constituents,
  chart clicks add) and *Deck cells* (a cells picker, read-only Constituents grouped by
  cell: the cell and material on each cell's first row, a rule above it). "Data for" is
  the one nuclide the per-nuclide sections show: the last clicked on the chart or in the
  table (filled on the chart; the selection outlined). One table per mode, shown by mode,
  rather than one table changing its columns and editability.
- **Moved, not copied**: Materials › New material (its form and `materials_new.py`) and the
  explorer (`materials_xs.py` → `data_xs.py`) are gone from Materials; the library's "New
  material ›" and Cell assignments' "View in Data ›" navigate (the latter sends the ticked
  cells, with the dropdown's options in the same callback so Dash 4 keeps the value).
- **Explorer on a new material**: a one-cell deck holding it as M1 (`material_text`) is read
  like any deck's, so the explorer's machinery is unchanged; σ only until every nuclide has
  a fraction and a density is given (then its Σ / λ as "new material").
- **Data** (`nucdata/nuclide_data.py`, no Dash): `bateman.endf.read_decay` now also returns
  ELIS (MF1 MT451), spin / parity and each mode's Q (MF8 MT457) and the mean decay energies;
  `tools/build_endf.py --states` writes them to `states.json.gz` (3820 states). Reaction Q
  from AME2020 atomic masses (+ ELIS for an isomer), lab threshold −Q (Σm_i + Σm_f) /
  2 m_target (relativistic); checked: Li-6(n,t) 4.7835, Fe-56(n,p) −2.913 / 2.966 MeV,
  B-10(n,α) 2.790, D(d,n) 3.269. σ at 0.0253 eV / 14 MeV from the loaded table's MT
  blocks. Branching from `branching.json.gz`; **gaps**: capture, (n,2n), (n,p), (n,α),
  (n,np), (n,3n) to a residual with an isomer living ≥ 1 min that ENDF gives no MF9/10
  for (Co-59 (n,γ) → Co-60m, Ag-109 (n,γ) → Ag-110m …). Fission yields: chain yields
  (independent summed over Z per A) per incident energy, the largest cumulative ones.
- **Isomer gaps in the interface**: Bateman › Irradiate the deck says it in its hint, the
  plan's notes list the deck's depleting nuclides' gaps, Data › Isomer branching shows any
  nuclide's (and Reactions' Isomers column).
- **One control height** (`--ctl-h`, 34 px; style.css's last block): buttons, Dash 4 text
  and number boxes, dropdowns, segmented controls, chips. Dash 4 draws dcc.Input as a
  bordered container around a bordered input (the container 38 px, the input 36: two
  boxes); the container is now the box and the input borderless inside it (focus and the
  invalid mark on the container). Measured over every panel: buttons 29 → 34, boxes
  34 / 36 / 38 → 34, dropdowns 34 / 36 → 34, segmented 29 → 34, chips 25 → 34 (table
  filter boxes are the tables' own).

## Bateman tab (2026-12-04)

The user: Bateman solves get their own tab on the rail; every decay-source mechanic moves
there, with the solver's other views (concentration over time, Sankey, top contributors
in an energy window); at the bottom, Add to source distribution (WGT respected) and Add
to material library (the isotopics at the selected time, replacing New material's
"Decay for"); any time between 0 and the end; later an FMESH flux per region.

- **One solve, any time.** `source/inventory.solve(atoms, steps)` runs the `bateman`
  package (ICRP-107 chains from `decay.bateman_data`, CRAM-48) from 0 to the end over 160
  log-spaced output times (the series), cached on (atoms, steps) with a lock (the tab's
  six views ask at once; one solves). `Solve.atoms_at(t)` / `by_origin(t)` re-solve at t
  exactly (bateman's `Result.state`, kept per time), so At is never interpolated. At is
  checked against the end (0 ≤ At ≤ end).
- **Who emits what.** `contributors(sol, t, particle, lo, hi)`: each nuclide's rate in
  the window per atom (its lines, continua and Watt spectra from `decay.emissions` of one
  atom, a continuum's bins split linearly, a Watt spectrum by its CDF) × its atoms from
  each starting nuclide (`by_origin`: the equations are linear, so each is followed on
  its own) — rate, share and "from" are exact, not apportioned afterwards.
- **What is kept.** A decay source is `decay.components(em, spectrum, binning)` — the
  spectra as they are written (L / H / W, JSON) — saved by `library.save_decay_source`
  as a distribution-library item `{name, decay: {components, wgt, note, total}}`. The
  distribution list shows it as "decay source · particles · rate (· WGT)", its spectra as
  rows, the same figure (`bateman.figure(comps)`) and its cards; Edit is off (made in the
  Bateman tab); Add to Deck is `decay.write_components` (PAR / ERG / WGT, confirmed over
  the SDEF's own). A material is `matdb.from_inventory`: the atoms at At (the 1e-14
  floor of `material_parts`, active nuclides kept), a library material's natural
  elements added back as they were, "decayed <At> from N nuclides" as how it was made.
- **Removed**: Source › Decay source (its section and Write button) and New material's
  Decay for (and its age in `create`'s callers). One way to do each thing.
- **FMESH irradiation (planned, not built).** A history is a list of `Step`s; today only
  `Step("decay", s)`. An irradiation step carries reaction rates: `Step("irradiate", s,
  rates=((nuclide, reaction, 1/s), …))` → `bateman.Irradiate(rates=…)` (already wired in
  `inventory._solve`). The rates per spatial region come from an MCNP transport solution:
  1. read the FMESH tally (flux per energy group on its mesh, `outputs` already reads
     meshtal) and build a 3D interpolator of the group fluxes (regular grid; cylindrical
     meshes in r–z–θ);
  2. regions = the deck's cells (or cell × mesh voxels for a finer burn): each region's
     volume-averaged group flux from the interpolator sampled at points inside it (the
     source-sampling code already samples a cell's volume);
  3. one-group rates per nuclide and reaction: Σ_g φ_g σ_g with σ from the ACE tables the
     Materials › Cross sections view reads (collapsed on the FMESH groups), scaled by the
     source strength (per-second normalisation, as WGT does for decay sources);
  4. initial isotopics per region from its material and density (`decay.material_atoms`
     × volume, as the Cell-material inventory does now);
  5. solve each region (irradiate / decay steps, the power history like BURN's), then
     write the materials back: one new M card per region at the chosen time (cells that
     shared a material get their own), through `card-edit` as every other edit.
  The tab's views stay per region (a region picker above them); the Keep buttons then
  act per region or for all.

## GitHub feedback 2026-12-03: READ cards, voxel phantoms

- **READ FILE=** (any block): `mcnpcsg.reads.expand(text, folder)` puts each file's lines
  where its card is (recursively, ≤ 10 deep, a loop refused); a file that can't be read
  stays a comment and a model warning. `MCNPModel.from_string(text, folder)` expands
  first, so every view (solids, ray trace, slices, mesh, volumes, source sampling) sees
  the cells / surfaces / materials of the files. Relative names: the open deck's folder,
  `reads.FOLDER`, set where a deck is opened or saved (`app._read_folder`, before the
  new text reaches any callback).
- `deck.parse` takes cells, surfaces and materials from the expanded deck (those from a
  file marked `included`: listed, but the edits that write this text can't reach them);
  tallies stay this text's own (their line numbers are this text's). `drawn_text`
  includes the files, so a changed file redraws.
- Highlighter: READ is a card in the cell and surface blocks too (`ReadCard` in the
  grammar, a contextual `ReadName` token), not "unrecognized syntax".
- Cell parameters without "=" (`imp:p 1`, `u 3`, `fill 5`): mcnpcsg's keyword pattern
  takes the known cell keywords followed by a value; before, the whole tail was one bad
  U= value and the lattice universes were lost.
- A 60 × 40 × 50 lattice (120 000 voxels, fill array in a READ file): parse 0.3 s,
  slices 0.3 s, ray trace 0.2 s per picture.

## Feedback 2026-12-02 (4): Emits any-of, past fermium, manual links, Table 2.2

- **Emits, several at once**: the decay catalog filters on the server now
  (`filter_action="custom"`, `materials_cells.filtered(..., contains=("emits",))`: any
  of the symbols picked). A filtered table's data changes, so its ticks are rebuilt from
  the source (`source_decay.ticks`) and an untick only removes what is shown: a nuclide
  the filter hides stays in the source.
- **Past fermium**: `nuclide_chart.cells()` adds AME2020's nuclides with Z > 100 (mode
  "no data", grey; the hover says why). Picked, they get "⚠ no decay data" and a warning
  in the preview; `matdb.decay_composition` keeps them as given (bateman treats a
  nuclide without data as stable). The chart now reaches N 177 (Og-294's neighbours).
- **Manual links**: pdf.js draws pages, not the browser's viewer, so the PDF's links
  were gone. Each drawn page now gets a link layer from `page.getAnnotations()`: boxes in
  % of the page (they follow a zoom); a destination (named or explicit, XYZ top) scrolls
  there, a URL opens in a new window.
- **Table 2.2 in New tally**: `tallies/definitions.py` (score, physical quantity, units,
  symbols) as Markdown + MathJax under the New tally row. The Markdown is a new component
  per kind (its id carries the kind): updating one in place let MathJax keep the last
  kind's typeset formulas.

## Feedback 2026-12-02 (3): materials, menu filters, the decay source's binning, RSSA size

- **Material names**: `mcnpcsg.MCNPModel.material_names` — the M card's `$` comment, else
  the comment line right above it (the rule `deck.syntax.card_label` has) — and
  `material_label(m)` (the name, else "m3"). The 3-D legend (CSGGeometry, the solids
  view's `part_colors`, the traced view), the slices' legend and their read-out use it.
  Editing a name in Materials in the deck writes that `$` comment
  (`deck.set_card_comment(text, "materials", n, name)`).
- **Ticks vs. a click**: in the material library a click shows a material (composition,
  M card preview) and ticks choose what Duplicate / Delete / Add to Deck act on — showing
  and choosing are different tasks, so not two ways to one. Materials in the deck picks
  with a single-row square (radio) only; a click on a row no longer picks (one way).
  Ticks stay on the same rows when the list changes (`keep_ticks`: selected_rows rebuilt
  from selected_row_ids). The decay source's catalog: the ticks *are* the source (no ✕ on
  the right: unticking is the one way out).
- **Row selectors** are drawn by CSS (`appearance: none`): square, `--sel` = 26 px in a
  30 px row, 20 px in a compact 22 px row (widgets.COMPACT_CSS); a radio is a square with
  a filled square. Compact tables' header row is 30 px like full-size ones, so two
  tables side by side (Distributions) line up.
- **Menu filters in the filter row** (`assets/tables.js` §6): DataTable's filter row only
  takes typed text, so a store `<table>-ddf` ({column: {options, multi}}) makes tables.js
  put a button over that column's filter input; the menu writes the column's clause of
  `filter_query` (`{col} contains "a, b"`) with set_props. Native filtering applies it
  (the decay catalog's Emits: one value); Cell assignments filters on the server
  (`filter_action="custom"`, `materials_cells.filters`): any of the values, a material
  by its number (M1 is not M11), a value the column holds whole by itself ("cell" is not
  "UM pseudo-cell"), surfaces all of them, cells and universes numbers, ranges or > n.
- **New material**: no density (the cell's is set on assignment; `matdb.create` takes
  None); an empty last row to type nuclides in (one writer of the parts table:
  `materials_new.parts`); the chart's axes stop at N 157 / Z 118 (plotly
  `minallowed` / `maxallowed`, both axes `constrain="domain"` so the scale anchor can't
  shrink the y range). Why nothing above Z = 100: the chart is the decay data's, and
  ICRP-107 ends at Fm-257.
- **Decay source histogram on a library binning**: `decay.binned(em, binning)` bins on
  the binning's upper bounds (0 below the first), trims the empty bins at both ends,
  puts anything above the top in the last bin and says how much in the comment. The
  bin count / spacing controls went: one place makes binnings (Modifiers › Binning).
- **RSSA size and big files**: 96 bytes a particle (11 float64 + two 4-byte markers),
  header ≈ 1 kB. `rssa.write_pieces` writes tracks to `<file>.part` a piece at a time,
  summing the summary table (each track its own history, so the per-piece tables add),
  then the header and the tracks into the file — memory holds one piece (2²⁰
  particles), so N goes to 10¹⁰. The write runs as a job (progress, Stop); piece k is
  seeded seed + k.
- **Cards fold**: the Sources tab's card blocks start closed (`cards.CLOSED_TABS`); a
  block opened or closed by hand stays so across re-draws (`assets/sections.js`).
  SDEF's PAR is a multi-pick of the MODE particles (`cards.particle_options`), a value
  already on the card (a Dn) kept as a choice.

## Feedback 2026-12-02 (2): the manual in pdf.js; within a cell; the decay source's mass

- **The manual is drawn by pdf.js** in the page (pdfjs-dist 4.10.38, `static/pdfjs`,
  served as JavaScript modules by `/_suite/pdfjs/…`), not the browser's viewer in a frame:
  that one lagged on zoom, opened at ~10 pages per screen, re-laid out every page on each
  resize, and swallowed the pointer so the pane handles stopped answering after using the
  contents. Now: placeholders the size of a page, only those on screen drawn (canvas +
  text layer), far ones freed; opens at Fit page; pinch / Ctrl-wheel zoom about the
  pointer (WebKit's gesture events too), stretched at once and redrawn sharp when the
  zooming pauses; a contents click scrolls (no reload). Tested with a stand-in PDF the GUI
  tests make (the manual isn't in the repository).
- **Within a cell is a kind of distribution** (user: New → Kind → within a cell, prefilling
  SI / SP, then a distribution like any other): the cell's SI / SP are written with SC
  names and listed with the deck's distributions; the separate "Uniform in a cell" part
  is gone. Not saved to the library (it is the deck's cell).
- **Decay source**: WGT first; no cell picker for where emitters sit and no density check
  (user: state the sample's mass instead). One Mass field: typed for a library material,
  read-only and worked out otherwise (nuclides: their masses summed, activities converted
  by half-lives; a cell: density × VOL — the cell's VOL only, the section's own volume
  estimate is gone: Geometry › Volumes and areas makes it). The library material / cell
  picker and the mass sit on one left-aligned row.
- **Number boxes level with dropdowns**: Dash 4 gave a number box's container its own
  height (32–34 px) while the input is 36 px, so the input stuck out and sat 1–2 px off a
  dropdown beside it; containers in rows now take the input's height, and dropdowns in
  rows are 36 px.
- **RSSA size** (asked): 96 bytes per particle (11 float64 + record markers), so 10¹⁰
  particles is ~960 GB; the writer holds the whole sample in memory (≈0.6 s and 96 MB per
  10⁶ particles for a simple source here), so 10¹⁰ isn't possible as it stands. MCNP
  reuses a file's particles when NPS exceeds them (weights scaled), so 10⁶–10⁷ is usually
  plenty.

## Feedback 2026-12-02: Nebula plotter, shift-click, convergence, decay source

- **The plotter kept the theme it was first drawn in** (user: stuck in Nebula after
  switching to Light). mcnpviz's `Scene` copied the module's `THEME` when a view was
  built, and the suite keeps views across page loads (`jobs.STORE`), so a reload after a
  theme change drew the same colours. `Scene.theme` is now read live (`THEME` plus the
  scene's own overrides). `test_theme` checks the plotter's background both ways.
- **Shift-click ranges** in every table with tick boxes (`assets/tables.js`): Shift-click
  sets every row from the last box clicked to this one, in the order shown (filters and
  sorting included), to what the clicked box turns into (tick or untick). Done in the
  browser before Dash sees the click: `selected_rows` and `selected_row_ids` are set
  together through `dash_clientside.set_props` (one change, one round of callbacks).
- **Convergence** (Outputs › Convergence, `runs/convergence.py`): the tally fluctuation
  chart as stacked panels (mean ± 1σ, relative error with 1/√N, VOV with MCNP's 0.1, FOM;
  the last half shaded) and MCNP's ten statistical checks as a table. With the run's OUTP
  the chart (VOV and slope included) and the verdicts are MCNP's own; with MCTAL alone the
  six checks its chart allows are worked out here, each with how it was judged in its
  tooltip (MCNP doesn't publish its trend tests: "no rise or fall all through the last
  half", log-log slope within ±0.15 of −½, FOM within ±10 %), and VOV / slope say they
  need the OUTP. The OUTP layout is written from MCNP's format; not yet tried on a real
  6.3 OUTP.
- **Decay source = particles and energies** (user: drop point / volume; mostly spectra;
  WGT from the source strength; report the density). The section writes the SDEF's PAR
  and ERG (and, ticked, WGT = the total emission rate, so tallies are per second) and
  leaves the rest of the SDEF alone (`source/sdefedit.set_keywords`: replaces only its
  keywords, the distributions only they used and its own comment block). Library
  material: a mass (no more "spread over a cell / condensed to a point"). A cell picked
  in Nuclides or Library mode is where the emitters sit: their mass over its volume is
  shown beside the cell material's density (warns above it, refuses as unphysical above
  osmium's 22.6 g/cm³).
- **Uniform in a cell** moved to Distributions (later the same day: a kind of
  distribution, above) (`source/cellsample.py`): the cell's
  shape is read from its surfaces and sampled the way MCNP samples it exactly — ball or
  shell: POS + RAD, SP −21 2; cylinder or annulus (RCC, or C/Z-type between two planes
  across its axis): POS + AXS + RAD (SP −21 1) + EXT (uniform); box (RPP or six planes):
  X, Y, Z. Anything else: a box around the cell found from its iso-surface (twice: the
  whole model, then that box) with CEL, and its efficiency against MCNP's EFF. Cells in
  universes are refused (their coordinates aren't the problem's). Checked by sampling the
  written cards with the suite's own SDEF sampler: every point in the shape, half of them
  in the inner half of the volume.

## First-collision source on tets (2026-11-27)

The user asked what it would take to remove "no first-collision source on tets yet, so
point sources show ray effects", then to do it and document it.

- **What the 26 % was.** Measured before writing anything: on tets without the source
  F4 hardly moved with the quadrature (9.78 / 9.92 / 9.64e-5 at qr2x2 / 4x4 / 8x8), so it
  was not ray effects. Spreading the point over its tet put the source at the tet's
  centroid, 1.9 cm from where SDEF puts it, ~10 % low through 1/r² alone; the voxels
  (with their first-collision source) were themselves coarse-mesh-high. The earlier note
  below ("26 % … ray effects") is corrected here.
- **ordinates `tetfcs.py`** (math.md §9, "On tetrahedra"): lines followed tet to tet by
  face planes, always measured from the source; a line that leaves the mesh looks for the
  next boundary face it enters (bucket grid + DDA + Möller–Trumbore), so concave meshes
  and meshes in pieces work, with vacuum between. Loads ∫φᵤ Y_lm λᵢ dV per tet: rays from
  the point (160 × 320) within 3 tet diameters, exact along each chord (λ linear, τ
  linear); a 4-point degree-2 rule beyond. Projected to the scheme: consistent mass for
  LD, with the tet's variation scaled down just enough to keep the scalar corners ≥ 0
  where 1/r² is steep (lumped would be the same scaled by 1/5); lumped; step. `fcs.py`
  hands a TetMesh to it, so `forward`, `weight_windows` (adjoint point source for F5) and
  the F5 next-event estimate all use it. The CADIS estimate at a source point reads the
  tet's linear solution there (`modes.flux_at`), not the tet average.
- **Checked**: 1 − P_esc to 2e-5 with the point inside a tet, on a corner, an edge, a face
  and on the boundary; path lengths across a gap and through a notch exact; loads vs
  sampling; point source + F5 on 2 cm tets vs Monte Carlo 1.4 % / 3.5 % at qr4x4 (spread:
  35 % / 48 %); CADIS estimate vs forward 0.2 %. In the suite's He-3 box F4 on tets is now
  1.25 / 1.20e-4 (qr2x2 / 4x4) vs voxels 1.32 / 1.24e-4. Cost: 4.5 s for 384 000 tets.
- The CADIS estimate for F4 still moves ±20 % at qr2x2: it is the adjoint flux at the
  source point, and a cell tally is a volume adjoint source with ray effects of its own
  (the voxels show the same, 12 % off forward). Fine for weight windows; the test's
  tolerance says why.

## Feedback 2026-11-26 (3): 3-D lattices, geometry check, tets, history

The user's order: (8) repeated structures in full, (9) an overlap / gap finder,
(12) the DX solve on tet meshes, a plotter refresh, boundary conditions drawn,
placeholders in CM6, and version control with a visual history.

- **Lattices in z** (`geometry/lattices.py`): an element bounded by two pz planes is a
  layer; `_lattice` reads `pitch_z`, `k_up` (MCNP: beyond the *first listed* bounding
  surface is +index, so the writer lists the top plane first, `-top bottom`) and every
  layer (`layers` {k: {"i,j": u}}; `fill` stays the first, for one-layer code). `place`
  takes `k` (a layer, "all", or None for a one-layer lattice; refused on a layered one
  without it); `update` keeps a layer's elements where its k still is (one layer → many:
  copied into each) and adds or drops the four pz planes; the window is nz·h tall,
  centred on 0 (even nz: FILL shift dz = h/2, like x and y). The board's **Layer**
  picker: *every layer* shows the common element and hatches those that differ
  (`rg-mixed`). Edit is refused for layers it didn't write (k range not centred, or +k
  down).
- **LIKE BUT and TRCL as units**: `_cells` resolves LIKE n BUT the way MCNP does (n's
  material, geometry, parameters minus TRCL, then BUT's; MAT= / RHO= change the
  material). A universe of LIKE-TRCL copies of a filled cell is a "cells" unit using what
  n holds (its meta says how many are moved); world cells that are copies are holders,
  shown with where they put the unit (`_moves`, from `transforms.read`, a fill's own
  shift inherited by its LIKE copies). Placing at a position was *not* added: moving is
  the Transformations tab's (one way per task).
- **FILL transformations** (`transforms.read` → `cells[id]["fill"]`, `set_fill`,
  `fill_text`): `FILL=u (…)` / `*FILL=u (…)` / `FILL=u (n)`; a third choice in the
  Transformations tab. Checked with mcnpcsg's locate (the rod lands where d + s·Q[:, 0]
  says, rotations included).
- **Overlaps and gaps** (`geometry/check.py`): rejected plain volume sampling (thin
  slivers slip through) and ±ε probes at the tracked cell's boundaries (a cell inside
  another that forgot `#` is missed: the tracker is sticky). Instead mcnpviz's ray
  tracer got an option (`segments(..., every=True)`: work[29] in the kernel) that ends a
  step at the nearest surface of *any* cell of every universe on the way down — between
  two such boundaries no cell of those universes starts or ends, so one point per piece
  classifies the whole piece exactly. mcnpcsg's Classifier now records per point why
  (gap / overlap / lattice miss / missing universe), where (universe) and the first two
  cells (`why`, `where`, `pair`). Lines are μ-random (isotropic, uniform), so length
  inside ÷ lines × S/4 estimates a problem's volume (Crofton); tested to 35 % on a 1e-3 cm
  spherical shell overlap, a 2e-3 cm gap, a box inside a cell, a gap inside the pins of a
  lattice, and a fill array too small. 2 000 lines through a 7 × 7 core of 17 × 17
  assemblies: 1 s. Drawn as a "lines" layer (pieces + crosses), solids see-through.
- **DX on tets**: ordinates had `TetMesh` all along; the suite only voxelised.
  `runs.deterministic.build` with `geometry="tets"` reads the deck's EMBED meshes
  (`tet_mesh`: tets only, MATCELL → cell → material, FILL / TRCL applied), keeps the
  settings' grid as `wgrid` (maps, FMESH, windows: `weight_windows(grid=)`,
  `cadis.on_grid`). Checked: a volume source in the He-3 box, F4 on the block — tets
  (6 000, LD) vs voxels (1 000, SC) agree to 5 %; a point source differs by 26 % at
  qr2x2 (put down to ray effects then; it was mostly the source spread to its tet's
  centroid — see "First-collision source on tets" above, which removes it). MPI refused for tets (parallel.py couples directions through lagged faces).
- **Refresh** (↻ in the plotter toolbar, Deck view): `jobs.Store.forget` drops the deck:,
  ray:, slice: and view: entries, running deck jobs are cancelled and the drawing is
  rebuilt; the poll's records carry a time so an identical rebuild still redraws.
- **Boundaries drawn** (`geometry/bcview.py`, toggle *Boundaries*): the idea is to draw
  what the particle meets — the model's mirror image beyond a `*` plane (and the double
  image where two mirrors meet: a quarter pin shows whole), the period-shifted copies
  beyond a periodic pair, frosted `+` surfaces. Planes as box polygons; other surfaces as
  marching-cubes iso-surfaces of their function (a macrobody's: the max of its facets).
  Ghosts need the solids' triangles (`GeometryView.tg`); ray-traced views get the
  surfaces only. A callback whose outputs are partly missing is an error in Dash (one
  whose outputs are all missing is skipped), so the view's meshes and the read-out are
  two callbacks.
- **Placeholders in the editor**: first done with the CSS Custom Highlight API while the
  Mac (the only copy of DashCodeMirror6's source) was offline; once it was linked, done
  properly in the grammar and that stopgap removed: `Placeholder`, an external token of
  `words` (tokens.js `placeholderLength`: `{name}`, `{name:fmt}`, an optional sign so
  `-{rho}` is one density; `{{` / `}}` never), accepted wherever `number` was
  (`num { number | Placeholder }` in CellNumber, Density, SurfaceId, FractionNumber,
  Number …); tag `placeholder` (magenta on a tint, both themes), hover text in
  describe.js; grammar tests added (density, surface parameter, fraction, value, literal
  braces). The bundle was rebuilt in the container (npm ci, build:grammar, npm test,
  build:js).
- **History** (`history/`, `tabs/history.py`), the user's choices: explicit Commit with a
  message (a run of a changed deck commits on its own); `foo.i` + `foo.mcnph`, with the
  checked-out revision always shown (editor head, drawer, the drawing's `◀ foo.i`);
  outputs moved into `foo.history/<rev>/` with SHA-256; an MCNP-aware summary per edge,
  the line diff in the card. Revision ids are r1, r2 … (readable, sortable). Status is by
  comparing normalised texts, never by a marker written into the deck (MCNP's first line
  is the title). Lanes: a revision continues its parent's lane when the parent is that
  lane's tip, else takes the first lane free since before its parent. Drawn with Plotly
  (points, lines, text; click = checkout). Matching outputs by the input echo (`N-` +
  7 spaces) also files outputs that arrived any other way.

## Feedback 2026-11-26 (2): typing lag; joint tables from .npz (Rosenblatt)

- **Typing lag, measured** (`type29.py`: Playwright types words with pauses; key-event
  latency from the Event Timing API, long tasks, a CPU profile by script). The time was
  in Dash's renderer, not the server (server time per edit: tens of ms; renderer: seconds
  per ten edits), and the editor shares the browser's thread. Two costs: every component
  reruns its Redux selectors at every step of every callback (≈ 9 steps per callback ×
  2 400 components), and while a callback is in flight the renderer re-walks everything
  downstream of it, quadratically (`getAllSubsequentOutputsForCallback`) — for anything
  that can reach the editor that is the whole app (340 outputs). An edit set off ~19
  callbacks (Tallies open), each re-rendering what it drew even when unchanged; the
  geometry poll's 18 declared outputs reached the editor (a conversion), so every 0.5 s
  poll during a long build cost a whole-app walk; and typing in the cell block rebuilt the
  3-D scene at every pause.
- **Fixed**: one per-edit callback (`app.deck_changed`: revision, name, study cases,
  stray modifiers); views send only what changed (`ui/drawn.changed`; Tallies: its three
  views one callback, the per-tally tables' Apply / item updates one callback per page,
  their options drawn with the tables); `src_start`, `stray_modifiers`, `study_cases`
  send nothing when nothing changed; the geometry poll declares its progress only and
  hands results over with `set_props`, slowing to 1.5 s after 3 s; the plotter redraws
  after typing once the keys have been quiet for 1 s; the editor reports after 500 ms
  (was 300); the Tallies tables are memoised by the model as they read it (big deck:
  0.3–0.9 s per edit → a digest).
- **Result** (sandbox, 42 characters typed in 8 bursts): starter deck, Tallies open —
  long tasks 2.6 s → 0.6 s, worst key 128 → 56 ms, callbacks per edit 19 → 5; typing in
  the cell block — 6.9 s → 1.6 s (one rebuild, after the typing), worst key 688 → 40 ms;
  1000-cell deck, Physics open — 6.2 s → 3.2 s, worst key 200 → 104 ms (the rest: the
  deck's 3-D build still polling, and the editor itself on 2 000 lines).
- **Joint tables** (user: "sometimes all a user might have is a joint probability
  distribution … assigns variables to dimensions/axes of the ndarray and specifies the
  format (histogram, pdf, discrete) of each axis … Rosenblatt transformation … correctness
  first"). `source/joint.py`: per axis a histogram (n + 1 edges; contents or densities, per
  table), a pdf (n points, linear between) or discrete values (n); unnamed axes are
  integrated out. The marginal of the first k axes is the array contracted with each
  later axis' integration weights, which is exact for the interpolant, so each conditional
  is a slice of it (interpolated at pdf axes): the transformation is exact, and each step
  is an exact inverse CDF with its own uniform number (quasi-random works). Tests compare
  with the analytic inverse transforms (f = x + y on uneven points; discrete × pdf both
  ways; histogram × pdf, contents and densities) and the per-cell shares of a random
  discrete × histogram × histogram table (5 σ). A required name (E …) on an axis makes the
  table define it. Decisions taken unattended: the file is a typed path (as the other
  file boxes of this section; arrays can be large), the sampling order is the axis order.
- **Axis values in the file** (user, later: "we need to explicitly define the values along
  each axis"; asked whether numpy can hold the array and the axes in one file). A table is
  an `.npz` (`numpy.savez(values=A, axis0=…, …)`: a zip of .npy files, read with
  `allow_pickle=False`) — a single .npy holds one array, and an N × d array can't hold
  axes of different lengths (n + 1 edges vs n points). The typed coordinates
  (`a to b [log]`) are gone and plain .npy is no longer read: one way to give an axis'
  values. The kind is still picked per axis (n values can be a PDF or discrete), guessed
  from the count, and checked against the file (`joint.fits`).

- **Later the same day**: the Arbitrary source's + Add a variable / + Joint table / Start
  again sit in one row above both columns (controls never in a side-by-side column);
  the Tallies table's Toggle Columns is gone (its columns are few now). "Part of the box
  is outside the world" on Put it in the world for a level-2 assembly: the default box
  was the unit's width × the world's height less 5 %, so in a round world its top corners
  reached out. `default_box` now fits the box inside the world (sampled like the check),
  lowering it first and narrowing it only when the world is narrower than the unit (the
  status bar says part is cut off).
- **Source points of a KCODE deck**: the plotter draws its KSRC points (user: "should
  render from KSRC points"); before, a KCODE deck had nothing to draw ("starts from
  fission sites"). `sampling.sample` returns them as origin "ksrc" (first N, isotropic
  directions, energies NaN), and the MCNP run is skipped for them.
- **KSRC has one place: inside the KCODE card's block** (user: first "within the KSRC
  section", then "in the KCODE card actually"): the card's points and count, a box to type
  them, then Find points in the fuel. KSRC has no block of its own (`cards.OWN_SECTION`);
  `cards.EXTRAS[head]` adds a part to a card's block (redrawn with the card list; the
  search's job, card and poll live outside it, `source_ksrc.stores`).
- **Rotation near the model** (user: rotations moved the focused geometry out of view when
  zoomed in). Two causes: dash-vtk sets the centre of rotation to the focal point only on
  a camera reset, so after a pan the view turned about a point off screen; and a drag
  turned the same angle at any zoom. `assets/plotter-rotate.js`, before vtk.js sees the
  button: centre of rotation = the focal point, rotation factor = camera distance ÷ the
  distance that frames the visible bounds (parallel: scale ratio), clamped to 0.03 … 1.
  Measured: a 60 px drag turns 27.5° framed, 3.1° at 10× zoom.

## Feedback 2026-11-26: tally tables on Tallies, tick and apply; automatic box

- **What applies to each tally is on the Tallies tab** (user: "a user could see everything
  that applies to all tallies at once, up front"). Under the tallies: Binning,
  Multipliers, Attenuators, Special treatments, Other cards, Responses — a table each
  (`tabs/tally_assign.py`, ids `ta-<kind>`), all drawn from one reading of the deck.
  Modifiers / Responses keep the libraries and their editors only (the Other sub-tab,
  which had no library, is gone). Reports' FQ / TF table is the same component.
  (Supersedes 2026-11-25's "a table per Modifiers sub-tab".)
- **Tick and apply** (user: the tables had no row checkboxes): each table has row ticks,
  Select all shown (what the header filters leave) / Clear, the item (what fits the
  ticked tallies, removals included; typed tables: the card and its entries) and
  **Apply to the ticked tallies** — the earlier "All shown" bar is gone. Ticks are kept
  by tally across redraws (Dash doesn't derive `selected_row_ids` from rows a callback
  ticks, so both are set). The Tallies table's own ticks still mean In deck.
- **Cell assignments leave out filled cells** (they hold a universe, not a material); the
  count says how many are left out.
- **Decay source**: Age and Drop lines sit at the right of the where / when row.
- **Repeated structures, automatic box** (user: "something is up with the bounding box";
  create one at once around the largest structure and place it). Found: the box was
  never made until Place, its defaults could reach outside the world (then refused), and
  a unit placed in a box and later built into a bigger one stayed in the world twice.
  Now `lattices.auto_place` runs after every edit of a unit: the top unit (nothing else
  holds it; the widest box if several) goes in an RPP at the origin marked
  `c ---- auto box: …`, cut out of the cells it overlaps and shrunk (×0.9 steps) until it
  fits inside the world (said in the status bar). A new top unit takes its place and the
  box is resized (`remove_box` gives the carved cells their geometry back first). Placing
  a unit by hand removes the automatic box, and once a world cell holds a unit nothing is
  placed automatically again.

## Optimization pass: page load, parsing once per edit, dead code (2026-11-25, evening)

- **Asked**: another deep dive — readable, fast, efficient, intuitive.
- **Page load** (this sandbox: 2 slow cores, software WebGL; a Mac is several times
  faster): idle after **30 s → ~9–10 s**; the Tallies table drawn at ~5 s (was ~13 s).
  A browser profile showed 20 of the 30 s inside Dash's renderer, not our server (0.2 s):
  every callback response makes every component in the layout re-check the store, so the
  cost was (callbacks at load) × (components). Both came down:
  - components 3,730 → 2,340: the manual's contents (1,080 components: 455 pattern-id
    buttons) are one HTML block (`dcc.Markdown`, `assets/manual.js` turns a click into the
    PDF frame's address); the arbitrary source's nine cards (41 equation boxes) are drawn
    when the Source tab first opens;
  - callbacks at load 152 → ~70: the hidden tabs' views (`view-<tab>` inputs) and the
    callbacks whose first result equals the layout (found by recording every load-time
    response and comparing it with the layout) don't run at load; the embedded mcnpviz
    viewers skip theirs (`register(…, boot=False)`); the study's preview picker no
    longer holds the deck's model back, so the model and the open tab come first.
- **Parsing once per edit**: the views of one edit each read the deck again (VR's cell
  table parsed the cells 22 times). `deck.syntax.cards` keeps the cards of the last few
  blocks (keyed by the block's lines; each caller gets copies), `deck.cardio` the cell
  parameters and data cards, `geometry.csg_model` the mcnpcsg model for the read-only
  views (bounds, boundaries, repeated structures, cell assignments; the plotter's own
  long-lived views keep their own). On the 1,000-cell deck: VR's draw 0.27 → 0.02 s,
  Volumes 0.21 → 0.03 s, Transformations 0.04 → 0.01 s.
- **Dead code**: the old stage-based surface-source sampler (positions on surfaces,
  direction frames, tabulated stages, PSC fitting: ~1,000 lines and its tests) went with
  the variables redesign; `source/arbitrary.py` keeps the file writer and the deck link
  (volume source only, as the tab writes). Also unused helpers, CSS rules of removed
  panels (Tally details, the old equation box, batch columns), lint (unused imports,
  shadowed loop variable, `raise … from`).
- **Intuitive**: number boxes have no ± steppers anywhere (Dash 4 adds them only to
  boxes ≥ 100 px, so some had them and they squeezed the number); a number box in a row
  without a width gets 120 px instead of the whole row; the SDEF note no longer says a
  library distribution is added from the field (it is added in Distributions first).

## Layout: aligned table headers, the decay source in fewer lines (2026-11-25)

- **Side-by-side tables' header rows line up** (`lib-align`). Each side is a head and a
  body: the item's notes (Modifiers' detail, the material's source, the distribution's
  form, the decay subheads) are the right side's head, and the list gets an empty head,
  so the two heads share a row (CSS subgrid) and both tables start level. Controls stay
  out of the columns (rule of 2026-11-24): Modifiers' New stays in its row above both.
- **Decay source: where and when on one line.** Point (x y z) or Sampling box (x0 … z1),
  Age and Drop lines below are labelled fields in one wrapping row; Cell mode puts the
  cell and its volume on one line, with what the cell holds and where the volume came
  from under them. (The volume box's ± steppers squeezed "VOL": steppers are now hidden
  everywhere, see the optimization pass.)
- **New tally:** the "On" row (cells / surfaces · inside repeated structures) sits a
  little lower, apart from the type / particle / Add row.

## Modifiers: a table per sub-tab; Special, Other, EM / TM / CM; FQ / TF in Reports (2026-11-25)
- **Asks** (user, 16:16): a clickable list of the variables an arbitrary-source equation can
  use without a loop; Other (FS SD SF CF) its own sub-tab; EM / TM / CM in Multipliers as a
  datatable on a binning (bin | multiplier); FQ / TF per tally in Reports; all FT
  treatments in a Special sub-tab as named configurations picked per tally; a dedicated
  table per sub-tab instead of the wide, sideways-scrolling tally table. Answers to the
  four questions: the Tallies table keeps only the core; collisions fold into Special;
  Other is typed per tally; Attenuators keep their sub-tab. Later (16:58): the required
  variables and the user's in two columns; Special and reaction multipliers one table.
- **Tallies tab**: Tally, In deck, Cells / surfaces, Names, Units, ×E, TR. Nothing is
  assigned there.
- **Per-tally tables** (`tabs/tally_assign.py`): one DataTable (`mod-tallies`) whose
  columns follow the sub-tab (Binning E T C; Multipliers FM EM TM CM; Attenuators; Special
  FT; Other FS SD SF CF; Responses DE/DF; + Units where they change), with the batch bar
  under it; `rep-tallies` (FQ TF) in Reports. Dropdown columns go through the old
  `tallyrows` / `tallycheck` / `edit` path (marks, refusals, kept-out tallies); text
  columns through `details.check` (error refused, warning written with its message).
  Writers registered with dispatch as before (one editor writer).
- **Special** (`tallies/special.py`): {name, keywords [{k, params}], ranges (INC), fu}.
  validate: parameter counts (Table 5.20), one user-bin keyword, SPM / FNS / LCS alone,
  ICD / SCD / PTT need FU. One configuration owns FT and FU (`$ ft=name` on both; an old FU
  of user bins goes when the new one has none). FMESH: INC alone → `INC lo hi`. The
  Collisions library is gone; its presets are built-in configurations and a saved
  collisions folder is read in as INC configurations; the old `$ inc=` tag still reads.
  UNC stays under the Special list.
- **EM / TM / CM**: a multiplier item with `card`, `binning` and a copy of its bounds +
  one value per bin; offered only on tallies whose E / T / C slot has that many bins.
  Written `EMn … $ em=name`.
- **Merged library table** (Special, Multipliers): the list spans the panel's width and
  holds the whole item (treatments + what they do; formula + what it multiplies by), the
  per-part descriptions as cell tooltips; the definition table shows only for an EM / TM
  / CM pick (its values per bin). Binning, Attenuators, Responses keep their two tables.
- **Variable chips** (`generic.insertable`, `assets/ssv_chips.js`): shown while a card's
  box is being edited (`:focus-within`); a chip's mousedown is cancelled so the cursor
  stays, and its LaTeX goes in through MathQuill's own API (`write`), so the box's edit
  handler sends it to Dash. A PDF lists its own variable and v_min / v_max first; a
  variable reached from this one is left out (it would close a loop).
- **Two columns** in the arbitrary source: required | yours; only the right column is
  redrawn when a variable is added or removed.
- **Bug found by the tests**: saving an EM item lost its name (the draft's `name: None`
  overwrote the typed one).
- **DX and repeated structures** (asked): geometry sampling goes through mcnpviz's locator,
  which walks universes, FILL transformations and lattices, so each point gets its
  innermost cell (material, density, importance) — tested on a 3 × 3 pin lattice. A cell
  of a universe is all its instances at once; chain tallies `(a < b[i j k] < c)` were read
  as a list of every number in them (the container too) — now listed as unsupported, and
  a CEL with paths is refused.

## Documentation in the interface; folding sections (2026-11-19)

The user: "a good GUI means you don't need to reference a manual. Maximize the use of
tooltips and title elements … For tabs that are quite cramped, make the sections
collapsible."

- **Where texts live.** One module, `ui/_help_texts.py`, holds every text (sections,
  cards, ~450 control tips, columns of 38 tables, fold-outs, catalog fields), so the
  wording can be reviewed in one place and the layout code stays readable.
- **Titles Dash can't set.** dcc.Input / Dropdown / RadioItems / Checklist / Slider /
  Upload take no `title`. Rather than wrapping each in a titled Span (it changes layout
  and misses callback-drawn controls), `assets/help_tips.js` sets `title` on elements by
  id from `/_suite/help.json`, watching the DOM; pattern ids match "type:value", then
  "type". Card fields are wrapped (`.tip-wrap`, display: contents) since their ids are
  per card.
- **One tooltip look.** The browser's own tooltip is slow and small; `assets/tooltips.js`
  borrows the title while hovering and shows it in a themed box (line breaks kept), and
  leaves plots / 3-D views alone (they have hover labels).
- **Sections fold** everywhere (`<details>`), not only on cramped tabs: one behaviour is
  simpler than two kinds of section. The ⓘ sits in the header, so a folded section still
  says what it is. The fold state is kept per browser (localStorage), keyed by panel and
  section.
- **Tests** (`tests/test_help.py`) keep it complete: a new control, column, section or
  catalog field without a text fails. DBCN and the model-physics tuning cards (LCA, LCC,
  LEA, LEB) are exempt from per-field help: their labels and defaults are shown, and their
  card text says what they are for.

## Runs on a cluster; the likely cards; deck ↔ tab sync (2026-11-19)

**One Run tab.** The mesher, the Deterministic Solve and MCNP all start from the Run tab
(the user: "manage all run settings in the Run tab, with the other tabs' buttons leading
there"). The Geometry tab's *Mesh in the Run tab →* and the solve's *Solve in the Run
tab →* only navigate; the Run tab hands a request (`run-request`: what, where, the
cluster settings) back to the owning tab, which starts its own job and receives its
result, and the Run tab follows that tab's job id for the log and Stop. So each tab keeps
its result handling (the mesh into the plotter, the solve into its tab) and there is one
place to choose where things run.

**Any scheduler.** The user: "make it flexible for varied schedulers" and "an env I
point to". A job script is a template with placeholders; presets fill it for Slurm,
PBS / Torque, LSF, SGE or none; the submit / cancel commands and the job-id pattern are
fields too. The end of a job is noticed the same way for every scheduler: the script's
last line writes the command's exit code to `.done` (the command in a subshell, so an
`exit` still gets there); squeue / qstat parsing would be one parser per scheduler.
Remote jobs import only `ordinates` / `tetforge` (`runs/dxsolve.py`, `runs/meshjob.py`
are copied into the job folder with a pickle of the inputs), so the cluster env needs no
Dash. Tested end to end with stand-ins for ssh / scp / sbatch / scancel that run on this
machine (`tests/data/fake_cluster.py`), and the mesher on two MPI ranks.

**Angular decomposition (ordinates).** Directions are split among ranks by mirror
families (a direction and the ones a reflecting boundary maps it to stay together, so a
sweep never waits on another rank's incoming flux), balanced greedily; φ, the boundary
flows and the plane tallies are summed with Allreduce after each sweep, and every rank
runs the same iteration. The answer equals the serial one (checked on three ranks).
Spatial decomposition would scale further but needs a parallel sweep schedule; tet meshes
are refused in parallel for now.

**The likely cards.** From the list of cards with no control, those a user is likely to
need, each where its subject is:
- *TR / TRCL / LIKE BUT* → Geometry › Transformations. Rotations are entered as angles
  about the fixed global axes (x, then y, then z: Q = Rz·Ry·Rx), which is how one thinks
  of turning a part; MCNP's nine cosines are shown as the matrix (rows: the moved axes),
  and written with `*` as angles, which read back exactly for the usual 30 / 45 / 90.
  The convention was the risk (MCNP's B1…B9 are the moved axes' cosines *column by
  column*), so the test builds the moved cell with mcnpcsg — which reads the card the
  way the manual says — and checks points along the moved x′ axis are in it.
  Reading a card back into angles is Euler decomposition; at ±90° about y the x and z
  rotations share an axis and all of it goes on z (same matrix).
- *VOL / AREA* → Geometry › Volumes and areas, with a sampled estimate beside each VOL
  (a wrong VOL silently scales an F4). The estimate's box is mcnpcsg's bounds of the live
  real-world cells, padded 5 %: a cell reaching the padded box runs past its surfaces and
  gets "≥". The estimate is kept while the cells and surfaces are unchanged apart from
  vol= (hashing the blocks without vol=), so VOL ← estimate does not discard it.
- *MT* → Materials in the deck (thermal scattering is a property of the material); the
  suggestion reads the composition (H with O and no C or Zr is water …).
- *STOP* beside NPS / CTME, *RAND* in Physics above Debugging, *PTRAC* in Reports.
- *SD FS CF SF EM TM CM FQ TF FT* → Tallies › Tally details, as typed entries checked
  against the tally (a table per card would be ten tables for cards that are a line
  each). FT's keyword list and counts are the manual's Table 5.20 and §5.9.18.x.
  (Superseded 2026-11-25: FS SD SF CF in Modifiers › Other, EM TM CM in Multipliers, FT
  in Special, FQ TF in Reports.)
- *BURN* (asked for after the list) → Materials › Depletion: it is about materials (which
  burn, their volumes). Each control rewrites only its own keyword, so MATMOD / SWAPB /
  NOSTATS and the card's order survive edits from the tab.

**Deck ↔ tab sync.** The user asked for tests that a deck change updates the interface
and the interface the deck. The audit listed every callback writing the deck (32) and
which GUI tests touch their controls: most writers were tested tab → deck, few the other
way. `tests/gui/test_deck_sync.py` edits the deck by hand and checks each tab's controls
(the open tab at once; closed tabs when opened, the view-<tab> catch-up), and drives the
controls nobody drove (VR / Source / Reports card fields, UNC, None / White boundaries,
BURN's options). The audit found one real bug, in Dash 4.5's dcc.Input: a debounced
number box sends on Enter / blur through handlers memoised on n_submit / n_blur, which
compare the typed number with the value as it was when those last changed — so: type 2
(sent), the deck changes the box to 7, type 2 again: nothing is sent.
`assets/number_inputs.js` re-checks after Dash's handler (the box against the store) and
sends the number when they differ; the sync test types a value back to prove it.

## Plotter redraws, 2-D slices, buckling equations, boundary conditions (2026-11-19)

**"Writing a repeated structure doesn't change the plotter."** Not a missed update: in
Solids the deck job flattened every lattice element into an OCC solid. A 17 × 17 assembly
of three-cell pins took ~14 s (867 solids), a 50 cm core of them 201 s (15,243 solids,
then tessellated) — meanwhile the old drawing stayed, and every hand edit queued another
such build behind it. Now (1) cadcsg's walker counts a lattice's elements in the
container's box times the solids filling each *before* building any and raises
`TooManySolids` past `CadOptions.max_solids` (the count is an upper bound; it costs the
container and one element); (2) the plotter builds solids up to 300 (`SOLIDS_LIMIT`, ~5 s)
and otherwise ray traces the deck in the same job (0.8 s for the core), switches the
toggle to Ray trace and says why — unless the user picked another view meanwhile;
(3) an edit while a build runs cancels it (its next progress call raises) and starts the
new one, instead of waiting for it. Considered: drawing lattices as solids lazily, or a
time budget — both still spend minutes of CPU on a picture the tracer makes at once.

**2-D slices.** The original plotter (mcnp_plotly) had them; the Geometry tab's 3-D view
replaced it. Back as a third way to draw the deck, *Slices*, next to Solids / Ray trace
(the user first dropped the item — "the 3-D cut planes serve the same purpose" — then
asked for it after all). One Plotly panel per cut plane in use, at the plane's position
(Scene.plane: the same fraction → offset as the 3-D views, the box from
`model.guess_bounds()` as the ray-traced view's). Kept from MCNP's plotter / mcnp_plotly:
overlaps red, no-cell black (a geometry check). New: a zoom or pan re-slices just the
window at full resolution (relayoutData → `SliceView.zoom_to`), so pins resolve; a click
reads the cell, material, density and lattice path (`cell 20 · m1 10.4 g/cm³ · in
30[3,−4,0] < 1`). Hover shows the cell only: per-pixel path text is megabytes. Costs:
0.1–0.25 s per plane for the 15,243-pin core (mcnpcsg's classifier). Source points are
not drawn over slices.

**Buckling equations.** Outputs › Reactor now prints, under its tables, every formula it
used with the run's numbers substituted (dcc.Markdown, MathJax as Dash bundles it — no
CDN), for the shape picked (cylinder, box, sphere, slab), with d = 2.1312 D shown when
it is the default. The text is built by `outputs_reactor.equations` from `analyse`'s
output, so it cannot drift from the numbers in the tables.

**Boundary conditions.** Geometry › Boundary conditions: a table of the surfaces bounding
the problem (used by a zero-importance cell, or with a boundary already), multi-select,
then None / Specular / White / Periodic. Checked against the manual (§2.2.3.3–5; §5.3
"j n A list": `*j`, `+j`, n < 0 = periodic with surface −n; note 2: planes only, no TR,
one zero-importance cell on a side, no detectors / DXTRAN): what MCNP refuses is refused
(periodic on a non-plane, with a TR, not a pair), what it warns about is a note. The head
of the card is rewritten in place, keeping the spacing before the mnemonic, so setting and
clearing round-trips. mcnpcsg used to warn "periodic boundary not supported" for such
cards; it now records the partner (`Surface.periodic`): the plane is drawn as the plane
it is.

**The math readme** (`ordinates/docs/math.md`) gained what the suite computes around
the DX solve: the secondary-photon maps (via share, per-collision worth, birth density),
the shares by cell / material / reaction / parent energy, the PIKMT card layout and the
convergence checks (§10), and a new §16 on turning a deck into the problem (voxel
sampling and mixtures, the black absorber, SDEF → spectra and sources, tallies →
responses, E bins and DE / DF, extrapolation).

## Secondary photons in the Deterministic Solve (2026-11-19)

- **Ask**: ADVANTG's windows didn't seem to account for a region being "more efficient"
  at making secondaries (in some energy range) that reach a tally; one FMESH per particle
  doesn't capture it. Try it in our DX solve.
- **Finding** (told to the user first): a coupled adjoint with the n→γ production block
  transposed already puts it into the neutron importance — ordinates does, and so do
  ADVANTG / MAVRIC with coupled libraries. Where it gets lost in practice: coarse window
  energy bins, production itself never biased (MCNP makes the physical photon, then
  splits / roulettes it), and the per-particle FMESH workaround (two adjoint sources
  instead of the photon response traced back through production). Literature: coupled
  adjoint is standard; nothing found on adjoint-driven PIKMT / PWT / SPABI (closest: LANL
  2016, biasing secondary production for charged particles, not adjoint-driven).
- **User's call**: all three, maps first.
- **Built**:
  - ordinates `secondary`: production importance Σ P(g→g') φ†γ (and per collision), the
    birth contributon φn P φ†γ V by cell / parent group / photon group, the direct vs
    via-photon split (adjoint again with the neutron part of its source only), sums per
    base material and per nuclide reaction (`collapse` keeps production per MTRP
    identifier; cache version 5), PIKMT weights.
  - `cadis.coarsen` / `WeightWindows.write(max_bins)`: window energy bins merged where
    importance is alike (harmonic mean of the bounds).
  - Suite: `runs/deterministic.secondaries` (Built keeps the library, its materials,
    voxel fractions and M-card tokens); the tab's Result › Secondary photons (split,
    table by reaction / material / cell, parent-energy plot, PIKMT card, "Write a copy of
    the deck with PIKMT"), a Map dropdown for the slice, the Window energy bins and
    Secondary photons settings (hints in `ordinates.options`).
  - PWT and SPABI deliberately not written: MCNP ignores PWT when photon weight windows
    exist (manual §5.12.17 Detail 2); SPABI splits / roulettes at birth by energy only,
    which the photon windows already do in space and energy.
- **Checked**: births = the forward photon tally to 1e-7 on the same mesh (8³ to 24³);
  the CADIS estimate converges to it (25 % → 3 %) with mesh and directions; the
  via-photon share in [0, 1] with a neutron + photon response; PIKMT lists every
  reaction with pmt in [0.001, 1]; the .ww file has the requested bins. Tables: U-235
  (ENDF/B-VII.1 test table from ACEtk, 33 photon-production reactions) with a stand-in
  photon table; tests skip without `ORDINATES_ACE_DIR`.
- **Fixed on the way**: Solve ignored the tally ticked by default (Dash doesn't derive
  `selected_row_ids` from ticks a callback set): it now reads the ticked rows.
- **Open**: run the PIKMT pair through MCNP on a real shielding problem (figure of merit).

## Axial zones; reactor power and buckling (2026-11-19)

- **Ask**: the repeated-geometry editor should allow axial variation (enrichment, coolant
  density …); reactor outputs should have power normalization and geometric / material
  buckling for comparison.
- **User's calls** (asked first): axial zones as a *stack over any unit* (not segments
  inside each pin, not 3-D lattice layers — one way to do it); material buckling from
  *tallies the suite adds to the deck* (not ACE + a flux spectrum, not the S_N tab).
- **Axial zones** (`geometry/axial.py`, Repeated structures › Axial zones…):
  - A stack is a universe of cells cut only by `pz` planes, each FILL'd; zones cover all
    of z, so it fills a cell or lattice elements like any unit (z = the frame of the cell
    it fills). Recognised from the deck (`lattices._stack`): the editor's header names
    the base (`c ---- NAME: axial zones of BASE (universe n)`); a hand-written stack
    without it is read but its zones can't be edited here.
  - State = the base and the swaps (a comment line per swap above its zone,
    `c      zone 2 swaps m3 -0.74 > m3 -0.7`). The copies are derived: only universes
    holding a swapped material (and those above them) are copied, keyed by (original,
    the swaps that reach into it), so zones whose swaps differ elsewhere still share
    copies (e.g. a guide tube with only the coolant swapped). Every change rewrites the
    copies from base + swaps, reusing their universe and cell numbers (tallies on them
    stay valid); copies carry a header `… universe Y is a copy of universe X` and are
    hidden from the library.
  - Edits of the base through the editor (place, background, pin / lattice update)
    rebuild stale stacks (`axial.follow`); a base edited by hand shows **Rebuild the zone
    copies** (staleness = a structural signature of each zone's tree vs base + swaps).
  - UI: zones table (To moves a plane, on the top zone adds one; Split; delete = merge
    with the zone below), materials table for the ticked zones (base material / density
    → what they hold; typing the base value back removes the swap), the stack drawn as
    bands coloured by swap set.
  - Checked by locating points with the plotter's classifier (materials per zone at
    several heights, after swaps, splits, merges and moves); numbering kept across edits;
    base edits followed. `tests/test_axial.py`, `tests/gui/test_repgeo.py::test_axial_zones`.
- **Reactor** (`runs/reactor.py`, Outputs › Reactor, KCODE runs only):
  - Power: S = P ν̄ / (Q keff) (Q default 200 MeV; keff the col/abs/track average; ν̄
    from the core tallies, else typed). "Per second at this power" scales the tally list,
    plot and values (`out-scale`) and the plotter's FMESH / EEOUT results (mcnpviz request
    `scale`: `VolumeView.set_scale`); F8 stays per source neutron.
  - Core = real-world cells holding actinide material at any fill depth. Tallies between
    markers: F4 over the core cells (SD 1 → ∫φ dV), one F4 per core material over its
    cells (all instances) with E bins at 0.625 eV and FM bins Σt, Σa, Σf, νΣf (c = −1) +
    per nuclide f_i μ̄_i Σel,i on single-nuclide helper materials (μ̄ = 2/(3A)), so their sum
    is μ̄Σs. MCNP's FM cross sections leave S(α,β) out → thermal D is free-atom.
  - One group: k∞, L², B_m² = (k∞ − 1)/L², diffusion keff = k∞/(1 + L²B_g²). Two groups:
    Σ12 from the thermal balance in the fundamental mode, Σ12 φ1 = (Σa2 + D2 B_g²) φ2
    (B_g² = 0 without a shape) — instead of the core-boundary currents mentioned when
    asking: the core's net leakage already follows from its neutron balance, so MCNP's
    non-leakage probability is keff / k∞ exactly, and the buckling that reproduces MCNP's
    keff with the core's constants is (k∞/keff − 1)/L².
  - B_g²: shape read from the run's deck (cylinder via cz/c/z + pz pair or RCC, box via
    plane pairs or RPP, sphere via SO/S/SPH, slab; RHP/HEX as the cylinder of the same
    area), editable; extrapolation distance 2.1312 D unless given.
  - Checked: formulas against hand values on a synthetic MCTAL (one and two groups, the
    two-group characteristic equation, the extrapolation default), tally cards read back
    by the suite's FM parser (7 bins), shapes; browser test on a fixture KCODE run.
    Not run against MCNP here (none in the workspace).

## Feedback round: twenty items — distributions, materials, geometry, runs (2026-11-18)

- **Tables' colours** (modifier, decay tables pink / white cells): dash-table defines its
  own CSS variables (`--accent: hotpink`, `--border`, `--muted`, `--hover`,
  `--selected-background` …) inside `.dash-spreadsheet-inner table`, after ours. They are
  redefined there with more weight (`html body …`) from the theme's tokens; the header
  tooltips (white on white) get the elevated surface and text colours the same way.
- **Source point markers**: smaller (no overlap at the default count).
- **Distributions** (`dists.py`, `dist_panel.py`): a distribution is a *recipe* — how SI,
  SP and SB come about (typed / spaced / equation / MCNP function) — so it can be edited
  again, saved to the library and written to any deck; the deck itself only ever gets
  normalized SI / SP / SB (+ SC for the name). SI spaced: written out, or `ni` / `nilog`
  (MCNP fills in the values; the suite computes them for the plot). SP from an equation on
  SI H: the density integrated per bin (8-point Gauss–Legendre on 8 sub-intervals), so a
  histogram of a pdf is right however coarse the bins; on A / L, its values. Presets are
  MCNP's own functions as equations (Maxwell, Watt, Gaussian fusion, evaporation, Muir,
  exponential decay, power law, exponential, Gaussian) with their parameters, so a preset
  can be tabulated where SP −f can't be (an H histogram, a bias). SDEF fields: a
  `<datalist>` of the deck's and the library's names on the existing text field (one
  field: a constant or a name), a library one written in as the next free Dn.
- **Equation editor**: `DashEquationEditor` (MathQuill) at the suite's root, found like the
  other siblings. Its LaTeX is parsed by `latexmath.py` (recursive descent → a tree →
  numpy), never `eval`; juxtaposition multiplies, `e` is Euler's number, `\ln` / `\log`
  natural / base 10. MathQuill lays out brackets, roots and fractions wrong when mounted
  hidden (`display: none` → zero widths): `assets/mathquill_reflow.js` reflows every
  field when it becomes visible (ResizeObserver), instead of remounting it.
- **Arbitrary source, dependent stages** (`surfsource.py`): any stage (position,
  direction, energy, time) may use the others; the order is a topological sort of what
  each density names (or declares in Depends on), a loop is refused with its cycle
  spelled out. A dependent position is sampled per particle by rejection: a coarse scan
  finds the peak's neighbourhood, a compass search refines it, the bound is 1.25× that
  (the earlier scan-only bound was biased low for narrow peaks).
- **New material from nuclides** (`nuclide_chart.py`, `newmat_panel.py`,
  `matdb.create`): the chart is Plotly heatmaps over (N, Z) — mode (stepped scale, a
  legend), log t½ (Viridis; stable black), abundance — with names as a `texttemplate`
  only when zoomed in (a re-render only when that changes; plotly pans and zooms by
  itself otherwise). Click → `at(Z, N)` → the ground state. Decay: `decay.age` (bateman,
  CRAM-48) on the atom fractions, nuclides below 1e-14 of the atoms *and* of the activity
  dropped; isomers written as MCNP SZAIDs (A + 300 + 100 m). Activity per gram
  (`specific_activity`) greys out library materials in the decay source below 1 Bq/g
  (rock and concrete are ~0.1–1).
- **Decay source from a library material**: its rows → atoms by density × the cell's
  volume, or mass at a point; the rest (emissions, age, SDEF) as before.
- **Collisions** (`collisions.py`): one library kind, two writers — `FT INC` + `FU`
  bounds (a gap between ranges gets its own bin; the last bound 1e9) for F tallies,
  `INC low high` for FMESH (one range). UNC is problem-wide per particle, so it sits
  under the Collisions list, not in the per-cell tables.
- **Tallies**: the new-tally picker lists `deck.tally_targets` — defined, with comments,
  and disabled when not part of the geometry (a surface no cell uses; a cell of a universe
  nothing fills). Stray modifiers: after a manual edit, cards of tallies that disappeared
  are matched to the tally that now sits in the same place of the deck's tally sequence
  (`reassign_strays`), renumbered, and the status bar says so.
- **Cells and surfaces** (`refs.py`): one index of every place a number is named (cells:
  card, `#n`, LIKE, tallies with `<` chains — lattice brackets skipped — CF, FU with ICD,
  SDEF CEL and its SI L, SSW / SSR, PTRAC, PERT, EMBED; surfaces: card, geometry and facets,
  periodic partners, F1 / F2, FS, SF, SDEF SUR, SSW, SSR, the `c ~` stash) answers
  dependents, precedents and renumbering alike; a renumbering refuses an existing number.
- **KSRC** (`ksrc.py`): the mcnpviz classifier over a grid (≤ 2 M points, slab by slab)
  gives each point a leaf cell and an instance path; per instance, the grid point
  nearest the instance's centroid (inside it by construction, unlike the centroid of a
  ring), the path written as the point's `$` comment.
- **Run tab** (`runner.py`, `run_panel.py`): the files a run needs are found from the deck
  (EMBED mesh, WWP / wwinp, READ, SSR / RSSA); local runs stream output with a watcher
  thread for Stop; remote: `scp` the files to user@host:folder, then `ssh` the command
  (a scheduler's submit works the same), the plan shown first. `MCNP_SUITE_SSH` /
  `MCNP_SUITE_SCP` override the tools (tests use stand-ins). The executable / DATAPATH
  moved here from Sources (the plotter's source points use them too).
- **Repeated structures** (`repgeo.py`, `repgeo_panel.py`, `assets/repgeo.js`):
  - The deck is the state: units are *read* from it — concentric z-cylinders about the
    origin = a pin; a LAT cell alone in its universe = a lattice; a universe whose one
    filled cell holds a lattice and whose other cells are material = its container — so
    hand-written universes show up and anything written can be edited by hand.
  - What the editor writes: lattice universe L (one element centred on the origin: px / py
    planes, or three pairs of planes at θ, θ+60, θ+120 for LAT=2 in MCNP's surface order
    +i −i +j −j [−1,1] [1,−1]), container C (a window cell the lattice's extent, FILL=L,
    and the material around it). An even square is shifted half a pitch by the window's
    `FILL=L (dx dy 0)`. A hexagonal lattice of R rings is filled over −R:R, the ring R and
    the rhombus corners with a pad universe of the around material; its window, a hexagon
    of apothem R·p·√3/2 turned 30° from the elements, holds rings 0 … R−1 whole and stays
    clear of ring R+1 (whose nearest point is (R+1)p√3/2 − p/√3 > R·p√3/2). That 30° turn
    is why a core of hexagonal assemblies wants "flat" elements (offered by default).
  - Checked by locating points with mcnpviz's classifier (element centres, mirrors, gaps,
    a two-level square core, a two-level hexagonal core).
  - Drag and drop is native HTML5 (`draggable`, delegated listeners), reported to Dash with
    `dash_clientside.set_props` on a store; the server writes the deck. Mirrors: quarter /
    eighth (square), sixth (60° rotations, (i, j) → (−j, i+j)). Swaps apply to the mirror
    images pairwise. A drop that would nest a unit in itself is refused (and its chip
    dimmed).
  - The board's squares share its width (CSS grid, `aspect-ratio`); hexagons are placed in
    % of a box with the lattice's aspect ratio, clipped with `clip-path`. Pins are drawn
    as `radial-gradient` rings to scale in the 3-D view's material colours.
  - Not done: 3-D lattices (several k layers) are shown read-only; cross-deck pin /
    assembly libraries (the library is the deck's universes); TRCL'd units.

## Feedback round: embedded meshes, attenuators, cross sections, dropdowns, editor (2026-11-15)

- **Plotting a deck with an embedded mesh** (`umesh.py`). Pseudo-cells are `0 u=U`
  cells whose "geometry" is the mesh: cadcsg would read the `0` as surface 0. The deck
  plot now strips them (the `u=U` cards go, `fill=U` is dropped from the fill cell,
  with a note when that fill was transformed) and draws the mesh from the Abaqus file
  the EMBED card names, next to the deck: *Part / *Node / *Element (C3D4/10, 6/15, 8/20
  — corners only) / *Elset (incl. generate) / *Instance (translation, rotation). Its
  pseudo-cells follow manual §8.3.2: assembly instance order, then statistic elsets in
  numeric order; MATCELL maps them to cells, LENGTH scales to cm. Each material
  pseudo-cell becomes a part from its elements' outer faces (faces used once; quads
  split), named from the cell's $ comment. The geometry cache key carries the mesh
  files' mtimes, so editing the `.inp` redraws. The void fallback (draw void cells when
  nothing has a material) is skipped when a mesh supplies material. Ray trace can't draw
  meshes: an EMBED deck is drawn as solids there and the view says so. Export STEP and
  meshing the deck's cells use the CSG cells only.
- **Attenuators** (`attenuators.py`; Modifiers kind `attenuator`, library folder
  `attenuators`): {name, constant, layers[{material, thickness, density}]}. px = −ρt
  (g/cm²), so the card never needs atom densities. On a tally the FM card is split into
  its multiplier part and attenuator part (`split_fm`), so either can be picked or
  removed without losing the other; `((m) (att))` is how they're recombined, per the
  manual. Cards this can't recompose (several bin sets with an attenuator) are refused
  with a pointer to the editor. Materials resolve by the deck M card's label (what Add
  material writes), else are added. The `$ fm=X; att=Y` tag names both parts. F6/F7
  allow only a constant FM and F8 none, so the checker refuses there; thickness > ~1 mfp
  is an info (the set is a thin-layer, uncollided approximation). Transmission plot:
  each layer's M card through the same xsview path as the explorer.
- **Cross-section explorer** (`xs_panel.py`). Materials come from the Cell assignments
  ticks (so every Σ has a real density; one curve per material × density). The isotope
  table lost its row selection. Nuclide choice moved into the plotter as one multi-select
  keyed by neutron table name (same table = same σ, so one curve however many materials
  hold it), ordered by share of a material's Σt — N·σt / Σt averaged over ln E
  (`xsview.shares`). Defaults per newly plotted material: largest first until 80 % or
  4. No placeholder traces: the reaction line styles are drawn as SVG samples under the
  reaction chips (`plots.DASH_SVG` = Plotly's dash patterns); the figure's legend is
  nuclides by element plus materials, its right margin sized to the longest label.
- **Dropdowns**: Dash 4's option rows were 58 px tall because `.row input {height: 36px}`
  also hit their checkboxes; the rule now excludes checkboxes / radios, rows are
  compact, and the list opens to min(72vh, 640 px). DataTable cell dropdowns are
  react-select v1 (`.Select-*`) with dash-table's `background-color: inherit`, white on
  Nebula: themed with `!important`. The "…" beside DataTable row selectors was the
  selector cell's text overflow (ellipsis on a cell too narrow for the input): those
  cells now clip without an ellipsis and have their padding trimmed.
- **Binning card under the plot**: the Modifiers card preview moved below the plot for
  every kind (one place).
- **Editor block delimiters** (DashCodeMirror6 `delimiters.js`). Decided against
  writing comment cards into the deck: the suite's back ends rewrite cell / surface /
  data text in many places, and a delimiter in the text could be edited, duplicated or
  saved into users' files. Instead a block widget per block, drawn in the comment
  colour, `c ------ Cell cards ---`. Placement is what makes folding work: the widget sits
  at the end of the line before the block (side 1) and the block's fold starts there
  too; a non-inclusive replace starting at a position comes after side > 0 block widgets
  at it, so the folded block keeps its delimiter with "⋯ n lines" under it, while the
  fold marker stays on the same line as before. Block extents moved from the Lezer tree
  to a text scan (a comment-only block has no tree node but needs a delimiter); a
  StateField maps positions for edits inside one non-blank line and rescans otherwise
  (tested against a fresh scan over 400 random edits).
- Tests: `tests/test_umesh.py`, `tests/test_attenuators.py`, `tests/test_nucdata.py`
  (`shares`, figure structure), `tests/gui/test_attenuators.py`,
  `tests/gui/test_xs_explorer.py`, `tests/gui/test_files_outputs_geometry.py::
  test_plot_a_deck_holding_a_mesh`, `tests/gui/test_editor_tallies.py::
  test_block_delimiters_stay_when_folded`; DashCodeMirror6 `test/delimiters.mjs`.

## Manual verification (2026-11-05)
Full table with page citations: `docs/manual-verification.md` in the code. Summary of
what changed: FM on F8 is an error and F6/F7 take a constant only; full FM grammar
(special `c k`, attenuators, `#`, multiple lists, T/C, m = 0 FMESH-only); Table 5.19
numbers; neutron heating built-in is `-4 1`; MT 101 no longer assumed; C-card total via
`T`; E8 zero/epsilon bins; DE/DF F8 warning removed; F7 neutron-only; F2 cosine warning;
"fluence" naming; 128-column rule after tab expansion; MCNP constants; ZAID/SZAID/name
targets and string libraries; MX/XS/AWTAB; xLIB normalization; xsdir DATAPATH rules.

- Material library (2026-11-06): full PNNL-15870 Rev. 2 compendium (411 materials) extracted
  from the PDF into `data/pnnl15870r2.json`. One "Add material" box at the top of
  Materials: search, see the M card that will be written, choose isotopic/elemental, optional
  cell to fill (mat + −ρ), Add. Weight fractions written (negative), as PNNL lists them
  first; no atom/weight toggle. The new material becomes the selected deck material.

## Open items
- Repeated structures: no library of pins / assemblies across decks yet; a pin whose own
  cells carry a TRCL (moved off its axis) is read as plain cells; layered lattices the
  editor didn't write (k not centred on 0, or +k downward) are read-only.
  Axial stacks: a stack whose header doesn't name its base can't be edited here; copies
  are always rewritten whole (hand edits to a copy are lost on the next change).
- Reactor: OUTP's own ν̄ / Q lines aren't read (ν̄ comes from the core tallies or is
  typed); (n,2n) gain is left out of the core balance; thermal D is free-atom (no
  S(α,β) in FM); fixed-source runs have no per-second option yet.
- Run tab: cluster jobs tested with stand-ins for ssh / scp / sbatch / scancel and the
  mesher on two local MPI ranks, not against a real cluster or scheduler; the solve's
  angular decomposition is for regular grids only (tet meshes refused under MPI).
- Plotter: Slices don't draw source points; the 2-D slice of a deck holding an embedded
  mesh leaves the mesh out (mcnpcsg slices the CSG only).
- Deterministic Solve:
  - SDEF direction biasing, surface sources (SUR) and dependent distributions beyond
    POS / CEL / ERG are not read;
  - F1 / F2 only on PX / PY / PZ planes;
  - FM multipliers not applied;
  - tet meshes: tets only (wedges / hexahedra left out), F1 / F2 and sheet sources need
    voxels, solved here only (no MPI);
  - repeated structures: a universe's cell is all its instances; path tallies / CEL paths
    to one instance are refused (would need the locator's instance path per sample);
  - a MODE N P deck is one coupled neutron-photon solve: photon tallies and windows
    work, but the source is one particle (SDEF PAR).
- Geometry check: the full check behind the lines leaves spots it can't settle (where
  surfaces touch or many meet, below 2e-6 of the model's size) unresolved — counted and
  said, not proven; a lattice cell with too many elements is skipped by it. The boundary
  of a problem isn't drawn as a surface, only its shell and the line pieces inside it.
- FMESH warning: spherical meshes and a cylindrical one over part of a turn keep the
  sampled share (no exact one yet).
- History: one file per deck; no merge of branches; outputs filed by moving them (a
  restart that expects runtpe beside the deck must point into foo.history/<rev>/).
- Convergence: the OUTP fluctuation-chart and ten-checks layout is read as MCNP prints it
  (from its documented format), not yet tried on a real 6.3 OUTP.
- Not settled by the manual: several multiplier sets in one bin set (read as one bin each);
  units of electron R numbers; IC= detector responses' units.
- DashCodeMirror6: a placeholder inside a word (`m{n}`, `f{k}4`) is not one token.
- The editor's `cells` / `materials` / `tallies` section props need its banner comments;
  the suite does not use them (it edits `value` through `deck.py`).
- Outputs: not yet tried on real MCNP 6.3 OUTP / runtape / EEOUT files (MCTAL and PTRAC
  were tested on MCNPTools' real files; OUTP listings and runtapes are synthetic).
- Parameter studies: possible next steps — exclusion rules, linking Outputs results back
  to the manifest for sweep plots.
- FU (user bins) is written only by a Special configuration (INC ranges or its user bins);
  TALLYX bins (an FU alone) have no control.
- Transformations: TRCL data cards are not edited (cell-card TRCL, TR and FILL are).
- BURN: MATMOD and SWAPB are kept as written, not edited.
- NIST import; full test against a LANL xsdir and real ACE files.
- Tested with Dash 4.5 / dash-vtk 0.0.9 in headless Chromium (software WebGL) on Linux
  (`tests/gui`), not yet on the user's Mac.
- vtk.js CubeAxes: end labels of two axes still meet at the frame's corners at some
  angles; fewer ticks or no corner labels would need a CubeAxes option.
- tetforge sizes acute CAD edges as thin walls (h → Min edge), so sharp wedges can give
  very many tets (a tilted frustum's rim: ~99k tets on 6.5 cm³); the panel says to raise
  Min edge or set Cells across = 1 (now per part too). A gentler rule for acute edges is
  a possible tetforge change.
- Mesh into a universe carves every live cell of that universe, even ones the box can't
  reach (safe, but longer cell cards); a bounding test per cell would trim that.
- Deck view rebuilds when the cards it draws change (one build at a time; ↻ rebuilds
  from scratch). The camera returns to its start each time (both
  Solids and Ray trace); keeping it across edits would make Ray trace a live preview.
- CAD ray trace: flat-shaded triangles (no smoothing of curved faces) and no outlines
  between faces of one part (only where the part changes); exact OCC ray casting would be
  too slow per pixel.
- Ray tracing: tested in headless Chromium with software WebGL 2 on Linux (two cores),
  not on the Mac; results (FMESH / EEOUT values) are not traced, only geometry; a traced
  lattice read-out names the cell, not the lattice element; standalone HTML exports keep
  the meshed geometry.

## History: revisions and configurations (2026-12-09)

The user's formulation: at a commit, say whether it is a fundamental change (a revision,
vertical) or a configuration of the same revision (lateral); name every commit; study
cases and depletion steps are lateral on their own; any configuration can be checked out
and committed from as a vertical child. Defaults agreed:

1. A configuration committed while a configuration is checked out is another
   configuration of the same revision, noted *from* the first: one level deep.
2. Forks stay allowed; a lane is a parallel line of development (no longer "a branch").
3. Run with changes not committed asks the same question (Run tab), the last answer the
   default (`settings["hist_choice"]`).
4. Study cases are not stored: `History.cases(nid)` generates them from the record's
   text (deck.study.generate, cached by text SHA); a case is committed
   (`History.case`, source `{"kind": "case", "case": n, "values", "from_sha"}`) when it
   is clicked, run, or its output is filed. A revision committed from a case freezes it
   (no study block in the generated deck).
5. Depletion steps: committed one at a time (`tabs.history.commit_step`, source
   `{"kind": "step", "step", "of_steps", "run"}`) as configurations of the revision
   checked out at step 1 (`depletion_base`; a deck with changes not committed refuses),
   each from the step before; the depletion state keeps `history` = base, run, last.
6. Editing the study block is an ordinary commit.
7. A configuration needs a name; a revision left unnamed is named by its summary (the
   name box's placeholder shows it).
8. Version 1 files load as they are (records without `kind` are revisions); a file is
   written as version 2 once it holds a configuration.

Model (`history/store.py`): config ids `r4.2`; fields `kind`, `of` (its revision),
`parent` (= of: diffs are from the revision), `from` (the record it was committed from,
when not the revision), `source`. `layout()` lays out revisions only (rows, lanes,
edges from the parent record; a revision committed from a configuration continues its
revision's lane when that revision is the lane's tip). `find_case(text)` matches a deck
to a case of the head's revision (runs) or of any record (File outputs, which now also
looks at the generated decks' outputs in the folder).

Drawing (`tabs/history.py`): pixel coordinates (the figure's width and height in px, the
view scrolls). Each revision: point in its lane, two label lines, then its
configurations under the labels, left to right, wrapped at the view's width
(`hist-width`, sent by `assets/history_width.js` from a ResizeObserver), one dotted line
per row of items from the lane. Groups (a study's cases, closed by default; a depletion
run's steps, open by default) are a stacked chip that toggles (`hist-state.flip`); an
open group starts its own line. Filled = outputs filed, hollow = none, faint = a case
not committed; ringed = checked out. The key is an HTML line above the drawing (it
wraps; Plotly text doesn't). Rejected: configurations on the revision's own row to the
right (the mock-up) — at the plotter's usual width (~450 px beside the card) half of
them scrolled out of sight, the ringed one included.


## Outside volume without random points (2026-12-09, prototype; wired in 2026-12-10, below)

The user asked for a way to estimate geometry gaps and the FMESH volume beyond the
geometry that doesn't rest on a number of rays or points. `geometry/certify.py` does it
for the FMESH question (universe 0, xyz and full-turn cyl meshes, TR applied):

- **Certified boxes.** Each surface's sense function bounded over a box (planes exactly;
  quadrics by centre value ± |∇f(m)|·h ± h·|Q|·h, a true bound); cells in three-valued
  logic; a box undecided with ≤ 4 undecided surfaces tried every way their senses go
  (Shannon), which settles boxes straddling the boundary between two live cells. Decided
  boxes give guaranteed lower / upper bounds; undecided ones are split in eight. Each box
  carries the cells still undecided on it (its parent's), so a level's work follows the
  boundaries, not the number of cells.
- **Exact lines.** In an undecided box, along the axis its surfaces cross most steeply, a
  line's outside length is exact (the surfaces' roots split it into pieces of one sense;
  each box's outcome is tabulated over its ≤ 10 undecided surfaces once, 2^K ways, and
  looked up per piece); lengths integrated over the face with 6 × 6 Gauss–Legendre.
  Planes along the lines (axis-aligned) first cut the box, so the lengths are smooth on
  each part. Stops when two levels' estimates agree within `tol`. Long cell programs (a
  void that is the complement of a thousand bodies) are simplified per chunk of nearby
  columns.
- **Measured** (tol 1e-4; sampling = today's 40,000 points):

  | case | exact | estimate (error), time | sampling (error), time |
  |---|---|---|---|
  | demo core FMESH24, box around r 95 | 1 − π/4 | +1.9e-5, 0.1 s (tol 1e-5: −6e-7, 1.6 s) | −2.3e-4, 0.05 s |
  | cylinder r 20 partly beyond sphere r 50 | 0.2009469 | +3.0e-5, 0.08 s (1e-5: +9e-7, 0.9 s) | +1.8e-3, 0.01 s |
  | 64 boxes + spheres, 1 cm dead gaps (130 cells) | 0.19 | exact (planes), 1.3 s | −6.7e-4, 0.06 s |
  | 1,000-cell deck, void = sphere − 1,000 boxes | — | 0.52129 (Δ 6e-6), 60 s | 0.5210, 0.5 s |

  The certified bracket converges only linearly (at these levels it is wide, e.g.
  [0.16, 0.29]); the estimate converges far faster. Cost grows with boundary area and,
  in the last case, with the length of one cell's program.
- **Not wired in yet** (the user decides): the FMESH warning still samples. Next steps
  offered: use it for the warning with a box budget; per-voxel outside fractions (same
  octree, each voxel its own region); gaps — the same predicate with "any cell" for
  "live cell", universe by universe (a filled cell's universe analysed in its window,
  a lattice element once per distinct window × its count), whose decided gap boxes are
  certified gap locations and whose decided volume a certified lower bound.


## The full check behind the quick ones: gaps, overlaps, FMESH (2026-12-10)

User: "The "points" method could technically miss gaps though right? I'm wondering if we
leave the points method as instant feedback to the user but in the background we start the
deterministic method and if there is extra gaps discovered we say "whoops our initial gap
detection missed some spots, we found some in the meantime" … (but yes, use the same
approach for FMESH and geometry)". Yes: lines (and points) find only what they cross.

- **A process of its own** (`jobs.start_process`, `worker.py`): `python -m
  mcnp_suite.worker` gets {target, args, out} pickled on stdin, prints its progress lines,
  pickles the result to `out`; cancel kills it. The box work is long numpy loops: in a
  thread it would hold the GIL and slow every callback. A deck it can't read (ValueError)
  exits 2 with the message only; a crash echoes its traceback to the server's log.
- **Overlaps and gaps** (`geometry/certcheck.py`): Check starts both — the lines in a
  thread, the full check in its process. Domains: a universe where it is used — u0 in the
  check box; a filled cell's universe through the cell (TRCL, fill transformation); a
  lattice's element universes through element 0's window, deduped by (universe,
  transformation), counted. A lattice cell's cover is its fill array (LAT=1: the array's
  planes; LAT=2: each element's hexagon), so a point beyond it is a lattice miss. Each
  domain's box is shrunk to the window's exact extent first (branch and bound per axis).
  `certify` generalised from "outside" to a key per box: 0 fine, gap, overlap (the two
  cell ids), undecided; pairwise implications between same-shape surfaces (parallel
  planes, quadrics with proportional quadratic parts: f_i − αf_j is linear, bounded
  exactly) rule out impossible sense combinations — without them near-concentric spheres
  left 71,000 boxes unresolved. Boxes are split while they could hold a problem not yet
  confirmed or while a problem's volume moves > 1 % between levels (volumes from boxes
  left coarse were −10…−45 % off), down to 2e-6 of the model's size (unresolved past
  that). Problems are confirmed by mcnpcsg's Classifier through the domain's instances;
  the volume is scaled by the share of instances that reach it; how thin a problem only
  the full check found is: the smallest side of the box around its boxes and pieces
  (each is cut at box faces, so their own sizes say nothing — a 0.02 cm bubble read
  1.4e-5 that way). Progress is reported per domain and every second level.
- **Merged** (`certcheck.merge`): problems both found keep the lines' pieces and take the
  full volume; the full check's own are added, and listed as what the lines missed. The
  table's Lines column became *Found by* (n lines / full check only / both). The summary:
  "⚠ The lines missed N problems; the full check found them in the meantime: …", "✓ The
  full check found nothing the lines missed (the volumes are its)", or, with no problems,
  "✓ No overlaps or gaps: the full check covered all of space"; unresolved spots counted.
- **Measured** (lines 2,000 / full):

  | deck | full check | time |
  |---|---|---|
  | test_geocheck good | clean | 0.17 s |
  | bad (thin overlap) | overlap(1,2) 0.3141 (true 0.31410); overlap(2,6) 4.0 | 0.28 s |
  | gap shell | 0.6286 (true 0.62857) | 0.17 s |
  | nested pins gap | 1.722 (true 1.7247) | 0.28 s |
  | lattice miss + pin gap | 80 (exact), 0.1913 | 0.23 s |
  | demo core | lattice miss 5114 (true 5118.4; lines: 6032 in 3.4 s) | 0.6 s |
  | 1,000-cell deck | clean | 30 s (lines 17.8 s) |
  | 0.01 cm bubble + lens overlap in a 200 cm box | the lines: nothing; full: gap 4.19e-6 (exact), overlaps 1.93e-6 (exact), 5.2e-4 | — |

- **FMESH** (`grids.exact_start` / `exact_state` / `refine`): `from_deck` gives the
  sampled share at once and starts the exact one (`certify.outside_volume`, tol 1e-4 of
  the volume) for the deck in its process (one at a time; another deck's is stopped);
  meanwhile the warning reads "≈". The Grids switch's `grid-poll` runs while it is
  pending; when done, `grid-exact` redraws the read-out, the slice legend and the Tallies
  table's ⚠, and the status bar says when it turned a warning on ("the quick estimate from
  points missed that") or off ("only 0.49 % outside after all"). Spherical meshes and a
  part of a turn keep the sampled share ("about, from points").

## The deterministic check: the mathematics (2026-12-12)

What `geometry/certify.py` and `geometry/certcheck.py` compute, and what their answers
guarantee. Notation: a box is $B = [m-h,\, m+h]$ (centre $m$, half-widths $h \in
\mathbb{R}^3_{>0}$); a surface is the zero set of its sense function $f_s$ (MCNP's sense:
negative where $f_s < 0$); a cell is a Boolean formula over the senses of its surfaces
(the ray tracer's postfix program, every TR folded into the coefficients).

### 1. The question, as a key per point

In a domain (a universe in the window where it is used, §8) every point $x$ gets a key:

- *cover* (gaps and overlaps): $0$ when exactly one cell of the domain holds $x$; *gap*
  when none does; *overlap* $(a, b)$ when two or more do, $a < b$ the two smallest ids
  (stored as $1 + a\cdot 10^8 + b$);
- *outside* (FMESH): $1$ when $x$ is in no live cell of universe 0 (or in one of zero
  importance for the mesh's particle), else $0$; the mesh's own region (its box, or the
  cylinder and two planes of an RZT mesh) is one more cell the box must be in.

The answer is $V_k = \operatorname{vol}\{x \in R : \text{key}(x) = k\}$ for every $k \neq 0$,
and, for the check, whether any $V_k > 0$ at all.

### 2. Each surface bounded over a box

*Plane* $f = n\cdot x - d$: the range over $B$ is exact,
$$f(B) = \big[\, n\cdot m - d - \textstyle\sum_i |n_i| h_i,\;\; n\cdot m - d + \sum_i |n_i| h_i \,\big].$$

*Quadric* $f = x^\top Q x + g\cdot x + k$ (the GQ coefficients, $Q$ symmetric): Taylor's
expansion about $m$ ends at second order, so for $|\delta_i| \le h_i$
$$f(m+\delta) = f(m) + \nabla f(m)\cdot\delta + \delta^\top Q\,\delta,\qquad \nabla f(m) = 2Qm + g,$$
$$|\nabla f(m)\cdot\delta| \le \textstyle\sum_i |\nabla_i f(m)|\, h_i,\qquad |\delta^\top Q\delta| \le \sum_{ij} |Q_{ij}|\, h_i h_j .$$
So $f(m) \pm r$ with $r = |\nabla f(m)|\cdot h + h^\top |Q|\, h$ is a true (if not tight)
range. A surface whose range excludes 0 has one sense on all of $B$ (T or F); otherwise it
is undecided (U). A range touching 0 within $10^{-12}$ of its size counts as decided (a
surface lying on a box face). Since the range's width is $\approx 2\,|\nabla f|\cdot h$, a
surface stays undecided only in boxes within about that distance of it: the undecided
boxes form a shell of thickness $O(h)$ around the surfaces. One-sheet cones and tori
aren't bounded (always U): boxes on them are split to the floor of §7.

### 3. Three-valued logic

The senses are combined in Kleene's logic (AND: F if either is F, T if both are T, else
U; OR dually; NOT swaps T and F, keeps U). It is *sound*: if a formula is T (F) over $B$,
it is true (false) at every point of $B$, because every U stands for "either" and the
connectives are monotone in that order. So a box where every cell is decided has one key
everywhere. A cell with a long program (a void that is the complement of a thousand
bodies) is first *simplified* per chunk of nearby boxes: the primitives with one sense on
the whole chunk are put in and absorbed (`x AND F = F`, `x OR F = x`, …), leaving a few
terms.

### 4. Shannon expansion, and which sign patterns exist

A box left undecided with $K \le 4$ undecided surfaces is tried every way: for each of
the $2^K$ sign patterns $\sigma \in \{+,-\}^K$ the cells are evaluated with those senses
put in (now two-valued) and the key computed. Every point of $B$ realises one pattern, so
if all patterns that *can occur in B* give the same key, $B$ has that key everywhere. This
decides a box that straddles the boundary between two cells (inside one on each side)
although neither cell alone is decided on it.

The catch is "can occur": a pattern that no point of $B$ has must not be counted, or a box
between two concentric spheres would always look like it might hold "inside the small
one, outside the big one". Patterns are ruled out by *pairwise implications* between
surfaces of one shape: two planes with parallel normals, or two quadrics with
proportional quadratic parts ($Q_i = \alpha Q_j$: concentric spheres, coaxial cylinders,
offset copies). Then
$$\gamma = f_i - \alpha f_j$$
is linear (planes: constant), so its range over $B$ is exact (§2). If $\gamma > 0$ on $B$
then $f_i > \alpha f_j$ there, and

- $\alpha > 0$: wherever $f_j \ge 0$, $f_i > 0$ — the pattern ($i$ negative, $j$
  positive) is impossible;
- $\alpha < 0$: wherever $f_j \le 0$, $f_i > 0$ — ($i$ negative, $j$ negative) is
  impossible;

and symmetrically for $\gamma < 0$ (with $i$ positive). For spheres of radii $r_1 < r_2$
about one centre, $\alpha = 1$ and $\gamma = r_2^2 - r_1^2 > 0$ everywhere: inside the
small one and outside the big one never happens. Without this, a test deck left 71,000
boxes undecided. The test is sufficient, not complete (three surfaces can exclude a
pattern no two of them exclude); a pattern kept wrongly only keeps a box undecided, so
it costs splitting, never a wrong key.

### 5. Exact line integration in an undecided box

An undecided box with $K \le 10$ undecided surfaces is integrated along lines parallel to
one axis $a$: the axis its surfaces cross most steeply,
$$a = \arg\max_{c}\ \sum_s \frac{|\partial_c f_s(m)|}{|\nabla f_s(m)|}\, h_c .$$
On the line $x(t) = (y, t)$ ($y$ the two other coordinates) each $f_s$ is a polynomial of
degree $\le 2$ in $t$, so its roots are found exactly. The $\le 2K$ roots in $[m_a-h_a,\,
m_a+h_a]$ cut the line into pieces on each of which every sense is constant, hence the
key is constant; it is read from the box's table of all $2^K$ patterns (built once per
box; impossible patterns by §4 entered as 0). The length of key $k$ on the line,
$L_k(y)$, is therefore exact, and
$$V_k(B) = \int_{\text{face}} L_k(y)\, dy \;\approx\; \sum_{p,q=1}^{6} w_p w_q\, L_k(y_{pq})$$
(6 × 6 Gauss–Legendre on the face). The rule is exact for polynomials of degree $\le 11$
in each variable; its error comes only from where $L_k$ is not smooth over the face:

- a plane *parallel* to the lines crosses the face ($L_k$ jumps): removed exactly — the box
  is first cut into parts at every axis-aligned plane that runs along its lines, and
  each part is integrated on its own;
- a root leaving the box through an end face, two surfaces meeting, or a quadric's two
  roots merging (a silhouette, where $\partial_a f = 0$; $L_k$ has a square-root edge
  there). Choosing the steepest axis keeps silhouettes out of most boxes. These are
  curves on the face, so they lie in a vanishing fraction of the undecided boxes as the
  boxes shrink.

The estimate at a level is the decided volume plus the line volumes of the undecided
boxes (a box with more than 10 undecided surfaces counts half its volume, as unknown); it
stops when two levels agree within the tolerance. The decided volume alone is a
certified lower bound and adding every undecided box an upper bound.

### 6. Convergence, measured

The bracket's width is the volume of the undecided shell, $\approx \text{area}\times h$:
it halves per level (first order). The estimate's error falls 4–7× per level here, about
second order or better (`outside_volume`, tolerance 1e-7):

| level | boxes | bracket (TR'd cylinder in a sphere) | estimate error | boxes | bracket (demo core FMESH) | estimate error |
|---|---|---|---|---|---|---|
| 2 | 64 | 0.64 | +8.6e-4 | 64 | 0.75 | −8.4e-4 |
| 3 | 256 | 0.38 | −8.0e-4 | 384 | 0.44 | +1.1e-4 |
| 4 | 1,216 | 0.19 | −6.6e-5 | 1,792 | 0.23 | −2.2e-5 |
| 5 | 4,800 | 0.10 | +3.0e-5 | 7,680 | 0.12 | +1.9e-5 |
| 6 | 21,120 | 0.053 | +8.8e-7 | 31,744 | 0.062 | −1.7e-6 |
| 7 | 87,808 | 0.027 | +9.3e-7 | 129,024 | 0.031 | −6.1e-7 |
| 8 | | | | 520,192 | 0.016 | +8.4e-9 |

(exact shares 0.2009469 and $1 - \pi/4$). The stopping test (two levels within tol) is a
heuristic, not a bound: the errors' signs alternate, so the change between levels has
been larger than the error left in every case measured.

### 7. What the full check guarantees

`certcheck.check_domain` runs §2–5 per domain with the *cover* key and refines by need,
not by a tolerance alone. After each level, an undecided box is split again when

1. it has more than 10 undecided surfaces (no table, no lines), or
2. its table (§5, possible patterns only) admits a problem key that has not been
   *confirmed* yet (found on a decided box or a line piece somewhere), or one whose
   total volume still moved by more than 1 % since the previous level,

and is *unresolved* when it needs splitting but is already smaller than $2\times10^{-6}$ of
the domain's diagonal (or the time or box budget is spent). Hence, when the check ends:

- every decided box's key is certain (§2–4, up to floating-point rounding);
- in every other box, each problem key that could occur there has been found elsewhere
  and its volume has settled;
- so **no problems and nothing unresolved proves the domain has no gap and no overlap**;
  a problem the check didn't report can only lie in the unresolved boxes, whose total
  volume is reported — an upper bound on whatever it might be. Lines can't give that:
  a problem no line crosses is simply not seen.

A problem's volume is its decided boxes plus its line volumes in the boxes left
unsplit; "settled" (two levels within 1 %) is again a heuristic stop, measured within
0.2 % on the test decks (shell overlap 0.3141 for 0.31410; gap shell 0.6286 for
0.62857; a lattice miss of 80 exactly).

Every reported problem is also *witnessed*: a point of it (a box or piece centre) is
carried through the domain's instance maps and classified by mcnpcsg's Classifier — the
same code the lines use — so a report never rests on the bounds alone.

### 8. Domains: why checking a universe once is enough

A point's cells in a filled cell's universe depend only on the point in that universe's
coordinates, and only points inside the filling cell are reached. So the cover question
for universe $u$ placed through cell $c$ is the question for $u$ alone over the region
$W = T^{-1}(c)$ (the window: $c$'s region carried back through TRCL and the fill
transformation $T$), and every placement with the same $(u, W)$ asks the same question.
The check therefore takes, as domains: universe 0 in the check box; each filled cell's
universe in its window; each lattice's element universes in element 0's window, grouped
by (universe, element transformation), with a count. A domain's box is first shrunk to
$W$'s exact extent per axis (branch and bound on the same box bounds). A problem's volume
is its volume in the domain times the share of its instances that are reached, times the
count. The lattice cell itself is checked against its fill array: a point inside the
lattice cell but beyond the array's elements is a *lattice miss* (LAT=1: the array's
planes; LAT=2: each element's hexagon).

### 9. Limits

Floating point: ranges within $10^{-12}$ of 0 count as decided. Tori and one-sheet cones
are never decided by §2, so the boxes along them end unresolved. The pairwise test of §4
misses exclusions that need three surfaces (more splitting, never a wrong key). Cost
grows with the boundaries' area over $h^2$ and with the length of the programs; the
1,000-cell deck takes 30 s, a 130-cell deck 1.6 s.

## Optimization sweep and test gaps (2026-12-12)

The user: "As we do incrementally, do an optimization sweep of the codebase. This time also
look for gaps in testing. Please also update the README for all the changes we've made."

**Measured** (the 1,000-cell deck, `perf26.py`: each tab opened, then an edit, server time
per callback): the page itself settles in ~7 s here (was ~10); what stood out:

- *Deterministic Solve, first open: 16 s.* Its mesh box default located a 48³ grid of
  points, and on a deck whose void is the complement of a thousand bodies every point in
  the void tries every body (~450 µs a point). Scanning slabs from the outside in didn't
  help (the material starts in the first slabs; the cost is the points between the
  bodies), nor did evaluating only the material cells point-wise (Python per cell). The
  box now comes from the cards: the union of the extents of the surfaces the real-world
  material (or filled) cells are made of, padded as before by 1/47 of the model — 0.1 s,
  the same boxes on the test decks give or take that padding. mcnpviz's
  `Tracer.locate` also runs large point sets in chunks on several threads (its kernel
  holds no GIL; 27 → 11 s for 110,000 random points on two cores; answers equal).
- *The Tallies tab's tables at page load and on every library change, with the tab
  closed* (0.2–0.8 s each): they took `mod-lib` and `xsdir-key` as inputs. Now a closed
  tab's view set off by anything but its view store clears that store and draws nothing
  (`ui/drawn.closed`); the tab draws when it opens. Found on the way: raising
  PreventUpdate after `set_props` drops the `set_props` too (Dash sends nothing for a
  prevented callback), so the view returns `no_update` for every output instead.
- *The status bar's "N tallies · M materials" was only counted while the Tallies tab was
  open* (it was an output of the Tallies view): stale on every other tab. It is now part
  of `app.deck_changed`, which runs on every edit.
- *The boundaries layer parsed the deck again at each edit*: it reads the shared model
  (`geometry.csg_model`).
- *Grids*: the quick share outside the geometry and the exact job were keyed by the whole
  deck, so changing NPS or a tally re-sampled and started another process. They are
  keyed by what they depend on (`grids.text_key`: the geometry as drawn and the FMESH /
  MESH cards).

**Cleaned**: dead names (`deck.model._RESPONSE_TAG`, `_TAGS`, `source.sdef._NUMBER`), an
unused parameter (`decay.emissions(positron_annihilation=)`), `decay.cell_geometry` (its
volume estimate went with the old decay source; Geometry › Volumes makes it) and
`reactor.has_tallies` (a one-liner only a test used); the repeated-structures editor's
two copies of "sample a box at 7³ points" are one (`lattices._box_hits`); the table
filter-row parser moved from a tab into `ui/tablequery` (ui no longer imports a tab). No
dead CSS rule or help text was found (the checker resolves the ids made in f-strings).

**Test gaps.** Unit tests ran under coverage (`COVERAGE_PROCESS_START`, so the worker
processes count too) and the browser tests' server logged every callback request (a
test-only `.pth` hook around Flask's `wsgi_app`, `MCNP_CB_LOG`): which server callbacks no
browser test ever sets off. New unit tests: `test_tablequery` (the Data views' filter
row, number and time comparisons, menus, natural sorting, pages), `test_regions`
(highlighted regions: macrobodies, expressions, volumes, errors, the cache),
`test_grids` (a weight-window file's mesh, part-turn meshes and their cut faces, an edit
that keeps the exact shares), `test_temperature` (library temperatures and S(α,β) mixing
from an xsdir, MT0 pairs written once, the loaded xsdir used), `test_deterministic`
(the solve's cluster job script run on its own: the same estimate).

The callbacks no browser test set off (`tools/callback_gaps.py`, from the test server's
log: `MCNP_SUITE_CALLBACK_LOG`) were 21 of the suite's own and 18 of mcnpviz's on the
first run. New browser tests for them: a study from placeholders to the zip of decks
(`test_study.py`), Stop on both geometry checks, a tally inside repeated structures level
by level, a run's deck into the editor, the nuclear data libraries' new rules (Use / Keep)
and All shown, a pin's extra ring, zone copies rebuilt after a hand edit of their base,
a discrete variable's Add a value, the bias's equation preset, the Run command kept
across pages, both mesh downloads, the cut-plane presets, a cell hidden from the plotter's
legend. The test helper `App.prop` reads pattern-matching ids too.

Bugs the new tests found:
- *Parameterization*: right after Define, Remove stayed disabled for the placeholder just
  defined (its state was worked out from the deck before the edit); it is worked out again
  at every edit.
- *Data › Nuclear data libraries*: All shown ticked the rows but Download / Install stayed
  disabled — they read the ticked ids, and Dash doesn't derive ids from ticks a callback
  sets; it sets both now.
- *Tallies*: the closed-tab gate above, first written with PreventUpdate, lost its
  `set_props` (four browser tests caught the stale tables).

After them: 335 of the 359 server callbacks set off (163 browser tests, 578 unit tests).
Left untested, on purpose: *Select all* of the other six Tallies tables (one function,
made per table, tested on Binning), PIKMT's deck copy (needs photon production tables),
the libraries' Cancel (one `jobs.cancel`, tested in the jobs tests), and the Results /
weight-window views' camera, export and trace controls (mcnpviz's; tested there).

## Phantoms: two geometries (2026-12-13, branch `phantom`)

The user's idea ("phantom attenuator biasing"): converge, in a run without a shield, the
parts of the field that would contribute most to a response behind or inside one that
could be anywhere, buildup included. Validated first in `ordinates/examples/phantom_shield`
(math §17, §17.1). Then wired in on a branch, with these decisions:

- **A phantom is its own deck** (user: "the phantom should be its own deck … the ambient
  solution is to be applied to the phantom deck in some way at the end anyhow"), in the
  project folder's `phantoms/` library. Its target is an F4 of its deck and the response
  its DE / DF, so Tallies and Responses edit them as for any deck.
- **Several phantoms** (user: "multiple phantoms could be cool … in a library"). The DX
  tab aims at any number at once (one FW-CADIS region tally each).
- **Version control** (user's question): each phantom has its own History (it is a deck
  file: `vehicle.mcnph`), because a vehicle is reused by many ambient decks. Each solve
  records the phantom's file, the SHA of the text it solved, and its History revision
  (`r3` / `r3 + changes`), shown in the result.
- **Several inputs open at once** (user: "supporting viewing multiple inputs at once,
  including READ pointers and the external file that is the phantom"): open documents
  (`ui/documents.py`). Every deck opened is a document; the active one is the editor's
  and every tab works on it (unchanged rule); the others are tabs either side of its name,
  their unsaved edits kept. The project browser no longer asks before switching (nothing
  is dropped); closing a document with unsaved changes asks. READ files are chips that
  open as documents. All moves go through `dispatch` (still the editor's only writer).
- **The DX mesh fits per document**: the box was fitted the first time the tab opened in
  the server's life (a module global, so a second page, or a second deck, kept the first
  deck's box); now per page and per document (`ds-fitted`, `ds-geom-seen` stores).
- **Geometry tab acts on the active document**, ambient or phantom — so loading CAD or a
  deck into a phantom is the existing Open CAD or MCNP deck, unchanged. New: **Add a
  body** (macrobodies, cut out of what they overlap by sampling, like the lattice tool's
  box) and **Phantoms** (the library: open, New phantom from a template).
- **The problem is defined in the DX tab** (user): a Phantom mode with its own section
  (phantoms and targets, where they could be, the phantom's mesh and directions) and its
  assumptions listed there; Tallies hidden in that mode.
- **Not done**: a fixed orientation; tet meshes for the phantom; the phantom solve on a
  cluster; an FMESH + DE/DF card so MCNP itself maps the would-be response; the
  two-stage step (the ambient field as the phantom deck's source).

Tests: `ordinates/tests/test_phantom.py` (flows by direction add up to the leakage; an
empty body scores its target volume from every direction; a pure absorber along an axis;
an isotropic field gives 4π Ā — exactly for the plain adjoint, by the sweep's discrete
reciprocity; windows over a region), `tests/test_phantom_dx.py`, `tests/test_bodies.py`,
`tests/test_documents.py`, browser `tests/gui/test_phantom.py` (a phantom made in the
Geometry tab; READ chips; a Phantom solve end to end) and the project browser test
rewritten for documents.
