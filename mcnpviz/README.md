# mcnpviz

3-D views of MCNP 6.3 results and geometry, drawn by vtk.js through **dash-vtk**, in the
same look and with the same controls as tetforge's mesh viewer.

| What | From | Drawn as |
|---|---|---|
| FMESH mesh tallies (Cartesian and cylindrical) | the runtape, `*r.h5` (e.g. `case.ir.h5`) | voxels, each one coloured by its value — or a volume rendering (fog) |
| UM elemental edits (EMBEE) | the EEOUT HDF5 file named by `HDF5FILE=` (e.g. `case.eeout.h5`) | elements (tets, wedges, hexes), each coloured by its value — or fog |
| PTRAC particle tracks | `ptrac.h5` or `*p.h5` (e.g. `case.ip.h5`) | lines, coloured by particle or energy |
| CSG geometry | the input deck | cell surfaces, cut away — meshed, or **ray traced**; also drawn over any of the above |

The file kind is read from the file's content, not its name.

```bash
pip install -e ../mcnpcsg                                      # the CSG evaluator (numpy only)
pip install numpy h5py dash dash-vtk plotly scikit-image     # scikit-image: CSG surfaces
pip install numba                                              # optional: ray-traced geometry
python examples/make_demo.py                                   # writes examples/demo/
python -m mcnpviz examples/demo/pincell.ir.h5 --deck examples/demo/pincell.i
# then open http://127.0.0.1:8050
```

`make_demo.py` uses tetforge (next door) to mesh the pin cell for the EEOUT demo.

## Getting the files out of MCNP

* **FMESH:** the text MESHTAL file (any OUT= layout: COL, CF, IJ, IK, JK; rectangular or
  cylindrical; energy and time bins) opens directly. Or add `out=xdmf` to the FMESH card,
  and MCNP writes the processed results (`/results/mesh_tally`) into the runtape
  (§5.11.2, §D.4). A restart with `out=xdmf` also works. Not read: UKAEA cell-under-voxel
  and source-importance blocks, and user-bin columns other than energy / time.
* **EEOUT:** `HDF5FILE=name.h5` on the EMBED card (§5.5.6). Add `ERRORS=YES` on the EMBEE
  card, or there are no relative errors to grey cells by.
* **Weight windows:** WWINP / WWOUT / WWONE (Appendix A, Table A.1), rectangular,
  cylindrical or spherical; pick particle, energy and time group. Opened by content, so
  the file name doesn't matter.
* **PTRAC:** `FILE=HDF5` on the PTRAC card (§5.13.6).

## Using the viewer

* **Results / Geometry → Open.** Geometry is optional. It can be an input deck (CSG cells)
  or a UM `.h5` file (its pseudo-cells, i.e. the CAD model as meshed).
* **Cut planes** (up to three): plane 1 is always on, planes 2 and 3 are locked until you
  click their padlock (click again to lock one away). Each has an arbitrary normal (nx ny nz; x / y / z / flip shortcuts) and a
  slider that moves it along that normal. Kept is the intersection of the half-spaces
  n·x ≤ d. Cells beyond any plane go; cells a plane crosses are clipped exactly, and each
  plane's cross-section (trimmed by the other planes) fills its cut face. The geometry is
  cut the same way: its surfaces show faintly, and the lines where they meet the cut faces
  are drawn on top of the values.
* **Geometry: mesh / ray trace** (when a deck is open and numba is installed): how the
  deck's cells are drawn. See *Ray-traced geometry* below.
* **faint / solid** (results with a deck): how the geometry sits on the results.
  *faint*: see-through, outlined. *solid*: opaque, each cell in its legend colour, cut
  faces filled, void cells left out — hide cells in the legend (or cut them) to see the
  results inside. With **Draw: volume** a
  solid geometry turns grey and half see-through, so the fog shows through it. Mesh and
  ray trace follow the same choice.
* **Result / Energy:** pick the tally or edit, then one energy bin (or the total).
* **Draw: cells / volume.**
  * *cells:* every voxel or element is drawn in its own colour.
  * *volume:* the same values are drawn as fog. It is thin where values are low and dense
    where they are high, so the whole 3-D distribution shows at once. **Fog** sets its
    density. Behind the scenes, the cells are sampled on a regular grid of about 300,000
    points (vtk.js can only volume-render regular grids). The cut plane still cuts the fog.
* **Grey if rel. error >:** cells whose relative error is above this value leave the
  colour scale. In the cell view they are drawn see-through grey, so the coloured cells
  inside them show. In the volume view they are left out. Cells with no score are always
  treated this way. Leave the box empty to colour every scored cell.
* **log / linear, Range, Colours:** the colour scale. Its range is the same for every time
  bin, so frames can be compared, and it is automatic unless you type limits. The scales
  are Rainbow (the default; Turbo, blue = low, red = high), Viridis, Inferno, Cool to warm
  and Blues. PTRAC's energy colouring uses the same scales.
* **Axes** (bottom left): x (red), y (green) and z (blue) as seen from the camera; they turn
  as you rotate the view.
* **Player** (next to the axes, when the result has time bins): Play steps through the time
  bins (the total bin, if any, is left out of the loop). The slider picks one bin. PTRAC
  tracks with event times grow with time: 47 steps over the events' times (log-spaced when
  they span more than two decades), then "all"; a segment in flight is drawn up to where
  the particle is at that time.
* **Legend:** click an entry to hide or show it. Double-click to show only that entry
  (double-click again to bring the rest back). A material row acts on all of its cells.
* **Hover** to see the value ± error, the voxel or element, and the geometry cell under
  the pointer.
* **Export HTML** saves the view as one standalone file. It needs no server, rotates and
  zooms, and keeps its time animation.

`python -m mcnpviz case.ir.h5 --deck case.i --html view.html [--draw volume] [--cmap Viridis]`
writes that file without starting the app.

## Ray-traced geometry

The mesh of a deck's cells comes from marching cubes on a grid of about 90 points across
the model. That is fine for a few dozen cells and hopeless for a core: pins smaller than a
grid step turn into blobs or vanish, and a finer grid costs its cube.

**Geometry: ray trace** draws the same cells by following one ray per pixel through the
deck itself, the way MCNP tracks a particle: find the cell at the eye, find the nearest of
that cell's surfaces, step across, find the next cell — through FILLs, universes and
lattices (LAT=1 and LAT=2, by index arithmetic, not by listing elements). The first cell
that is switched on in the legend is what the pixel shows. Surfaces are exact at any zoom,
and the time depends on the number of pixels and on how many cells a ray crosses, not on
how many pins there are: on two cores, 800 × 600 takes 0.2 to 0.6 s for 9 pins, for 289
and for 69,696 alike (water shown or hidden).

It is the same vtk.js view, not a second one:

* The picture is drawn into the View's own canvas after each vtk.js frame, with a depth
  value per pixel, so the grid, the axes numbers, the result voxels and the tracks hide it
  and are hidden by it as if it were geometry. Camera, cut planes, legend (click to hide,
  double-click to isolate), axes triad and the Export button are the ones you know.
* While the camera moves, the meshed cells show (a stand-in). When it rests, a quick
  picture arrives, then a finer one (2 × 2 rays per pixel, averaged, if the model traces
  fast enough). The corner says what you are looking at, e.g. `ray traced · 2568×1284 ↓2
  · 0.4 s`.
* Cut planes clip the rays, and the cut faces are filled with the cells' colours.
* Cells of zero importance are never drawn; void cells are drawn when switched on.
* **Hover** reads the point and the cell from the traced picture (exactly on the surface);
  over results, with solid geometry, also the value of the voxel or element there.
* Over FMESH / EEOUT / WW / PTRAC results the traced geometry is drawn in the same frame
  as the results, so the two hide each other correctly whatever the results are drawn
  with: opaque voxels and elements, see-through grey ones, tracks, or fog. vtk.js's fog
  stops each of its rays at the depth of the opaque things in front; the traced picture's
  depth is added to that, so fog behind a solid traced cell is hidden and fog in front
  of it tints it. With *faint* (and with *solid* under fog, which is grey and half
  see-through) only the outlines stop the fog; the faces let it through.

How it is drawn: the colour + depth picture goes into the View's own WebGL 2 canvas at
two points of each vtk.js frame — its depth into the off-screen depth buffer vtk.js's fog
reads (right after vtk.js's opaque geometry), its colour right after the opaque pass,
before translucent actors and fog. vtk.js's objects cannot be patched, so `rtview` watches
the forward pass's current operation from the WebGL context; `tests/test_raytrace.py`
checks that dash-vtk's bundled vtk.js still has the passes and depth encoding this relies
on. If a later dash-vtk changes them, the picture is drawn on top of the frame instead
(still right for opaque geometry, but fog no longer passes behind it).

What it does not do: the standalone HTML export contains the meshed geometry (a file has
no tracer to ask). Tori are traced by solving a quartic and are several times slower than
quadrics. Where cells overlap, a pixel shows one of them (the cross-section views and the
deck checker are the tools for finding overlaps). The first picture after starting the
server waits for numba to compile the tracer (about 15 s once; cached on disk after that).
A browser without WebGL 2 keeps the mesh and says so.

From Python:

```python
from mcnpviz import csg, raytrace as rt
model = csg.MCNPModel.from_string(open("core.i").read())
tracer = rt.Tracer(model)
x0, x1, y0, y1, z0, z1 = model.guess_bounds()
visible, hide = tracer.flags(hidden=[30], show_void=False)       # cell 30 switched off
frame = tracer.render(rt.Camera((300, -400, 500), (0, 0, 0)), 1600, 1200,
                      box=((x0, y0, z0), (x1, y1, z1)), planes=[((0, 0, 1), 10.0)],  # keep z <= 10
                      visible=visible, hide=hide)
frame.cell      # (1200, 1600) cell number per pixel, -1 where the ray met nothing
frame.t         # distance along each ray;  frame.normal: the surface normal there
tracer.locate([[0.0, 0.0, 5.0]])                                 # which cell is this point in
tracer.segments((0, 0, 5), (1, 0, 0), 50.0)                      # t0, t1, cell, element along a ray
tracer.segments(o, d, 50.0, every=True)   # a step at every surface of the universes passed:
                                          # no cell starts or ends inside a step (geometry checks)
```

## What the manual does not pin down

Appendix D names the datasets but not everything about them. Wherever the reader assumes
something, it checks the assumption against the array shapes and writes a note, shown
under **notes** in the viewer:

* `mean` / `relative_standard_error` are read as (time, energy, k, j, i) — the reverse of
  MCNP's Fortran order — which is what LANL's own example reader does (LA-UR-21-26363).
  If the sizes only fit another order, that order is used and noted.
* `grid_*` are bin edges. An energy or time total is one extra entry at the end of its axis.
* Cylindrical meshes: i = r, j = z, k = θ. θ is in revolutions. The origin and axis come
  from `coords` (a fit, which also gives its index order), with
  `/variable/<n>/fmesh/<k>/org` as a fallback.
* `transformation_matrix`: rotation = entries 5–13, translation = the last three. The
  manual's own example does not match its TR card, so check a transformed mesh against
  the deck.
* EEOUT: an edit group without an energy (or time) suffix on an axis that has bins is
  that axis' total (Table D.21).

`python -m mcnpviz.h5io file.h5` prints a file's layout. Comparing it with the same output
for a file from `mcnpviz.testing` shows any difference from these assumptions.

## Modules

| file | role |
|---|---|
| `h5io.py` | readers for runtape FMESH (§D.2, §D.4), UM/EEOUT (§D.6) and PTRAC (§D.3); `describe` |
| `csg.py` | Plotly slices and 3-D meshes of a deck's CSG geometry; the deck parser and evaluator are `mcnpcsg` (re-exported here) |
| `csgview.py` | reference geometry for vtk.js: CSG (marching cubes, once) or UM pseudo-cells |
| `raytrace.py` | the deck compiled to flat arrays and a numba kernel that walks rays cell to cell; `Tracer`, `Camera`, `shade` |
| `rtview.py` | traced pictures in a dash-vtk View: budget (quick / fine passes), PNG colour + depth, the browser script that composites them |
| `cells.py` | cut engines: structured voxels (incl. curved r-z-θ), unstructured elements, exact plane cuts |
| `colors.py` | value → byte → colour (one sequential blue ramp, grey for "not on the scale") |
| `scene.py` | the vtk.js scene (tetforge's look), legend, colour bar, frame player, standalone HTML |
| `wwio.py` | WWINP / WWOUT / WWONE reader (Appendix A) |
| `cutbar.py` | the three-plane cut bar shared by every view (layout, wiring, equation read-out) |
| `views.py` | FMESH / UM / PTRAC / CSG / weight-window views: (cut, options) → layer payloads |
| `app.py` | the Dash app; `layout(prefix)` + `register(app, prefix)` embed it in another app (the host writes `{path, deck, scale}` to `<prefix>-request`; `scale` = `{factor, unit}` multiplies and relabels FMESH / EEOUT results, e.g. per second at a power) |
| `testing.py` | writes small files in MCNP's HDF5 layout, for tests and the demo |

**Time bins are frames.** The server sends the geometry once, plus one byte per cell per
time bin: 0–253 is a colour, 254 is grey. The browser does the rest, so playing an
animation sends nothing:
* *tracks (PTRAC):* every segment carries its start and end time (the times of its two
  events, interpolated where a cut plane clips it), sorted by end time. A frame draws the
  segments ended by its time (a prefix) and cuts the ones in flight at that time.
* *cells:* each face knows the cells on both of its sides. Per frame, a face is drawn
  opaque where a coloured cell meets one that is not coloured. It is drawn see-through
  grey where a grey cell meets nothing.
* *volume:* each grid point knows its cell (sent once per result), and its colour and
  opacity come from a 256-entry RGBA table.

When the frames would exceed 12 MB, only the shown bin is sent and the slider asks the
server for the next one. `tests/test_js.py` runs the browser code under Node and checks it
against its Python twin (`scene.cells_select`).

## Tests

```bash
python -m pytest -q tests
```

The tests cover the readers (round trips through MCNP's layout, axis-order detection,
cylinder frames, TR, mixed elements, welding, edit bins and totals, PTRAC record-log
order), the cut engines (areas against closed forms, cuts through mesh planes, outward
faces), the views and the app. They also include the CSG tests that came with
`mcnp_plotly.py`, which test `mcnpcsg` (the evaluator) through `mcnpviz.csg`.

The CSG transform fix: TR rotation entries are read as the manual defines them (row k of
the matrix is auxiliary axis k in main coordinates). `mcnp_plotly.py` had them transposed,
which turned rotated surfaces the wrong way; §5.5.3.1 and §10.1.2 Example 15 are now tests.
