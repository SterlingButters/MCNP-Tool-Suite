# tetforge

A small, robust tetrahedral mesh generator written in Python (numpy + Numba), with Plotly views
and MCNP unstructured-mesh export.

* **Input:** CAD tessellations. **3MF** is recommended; STL and OBJ also work.
* **Output:** conformal multi-region tet meshes, written as an Abaqus `.inp` for MCNP6 UM
  or as VTK for ParaView.
* **Dependencies:** `numpy`, `numba` and `plotly`; `dash` + `dash-vtk` for the 3D mesh
  views; `mpi4py` optional (very large assemblies). Everything else is in this package,
  including the Delaunay kernel.

```python
import tetforge as tf

model = tf.load("assembly.3mf")              # every body becomes a region
model["fuel"].size = 0.5                     # optional per-body sizes / materials
model["fuel"].material, model["fuel"].density = "UO2", 10.4

mesh = tf.mesh(model, h_max=3.0, h_min=0.2)  # global max/min edge length (model units)
print(mesh.summary())                        # per-region counts, volume error, quality
mesh.plot(clip="y").show()                   # Plotly cut view
mesh.write_abaqus("assembly.inp")            # MCNP6 UM, in cm
```

`examples/make_examples.py` writes two test models: a four-body pin cell and a plate with a
hole. `examples/demo.py` runs the whole workflow on the pin cell.

---

## Which CAD format, and how to export it

A mesher needs the *surface*, as triangles. STEP and Parasolid (`.x_t`) store exact
curved geometry (NURBS patches trimmed by curves). Turning that into triangles takes a
full geometry kernel. Every CAD package already has a good one, and it exports the
triangulation with a tolerance you control. tetforge treats that triangulation as the truth.

| Format | Multiple bodies | Units stored | Watertight required | Verdict |
|---|---|---|---|---|
| **3MF** | yes, named objects | yes | yes (by spec) | **use this** |
| STL | one file per body (or a multi-solid ASCII STL) | no | no | fine; pass `unit=` |
| OBJ | one `o`/`g` group per body | no | no | fine; pass `unit=` |

When you export:

* Make each region (material) its own **body** in CAD.
* Use a **fine tessellation**. Set a chordal deviation of roughly 1% of your smallest curved
  radius, and an angle tolerance of 10° or less. Curved surfaces can only be as accurate
  as these triangles.
* Bodies may **overlap or nest**. A part placed inside a solid block is cut out of it
  automatically, because where bodies overlap the smaller body wins. Change that with
  `Body.priority` (higher wins).
* Bodies that touch can be tessellated independently. Their triangulations then leave
  hair-line gaps and overlaps about as thin as the chordal deviation. Anything thinner
  than `gap_tol` is closed: the gap goes to the neighbouring body with the higher
  priority, and its hidden surface is ignored. The default `gap_tol` is three times the
  largest chordal sag found in the input. The result is a single conformal interface.

`tf.load(["fuel.stl", "clad.stl", "water.stl"], unit="mm")` builds one model from
several files. `model.plot()` shows the repaired input surfaces and the sharp edges
that will be preserved.

## Size controls

All sizes are target **element edge lengths** in model units.

| Control | Where | Meaning |
|---|---|---|
| `h_max` | `tf.mesh(...)` | largest edge anywhere (default: model diagonal / 20) |
| `h_min` | `tf.mesh(...)` | smallest edge anywhere; caps all adaptivity (default: h_max / 50) |
| `Body.size` | per body | largest edge inside that body |
| `Body.surface_size` | per body | largest edge on that body's surface |
| `curvature_angle` | `tf.mesh(...)` | max arc one element may span on curved faces (default 15°) |
| `cells_across` | `tf.mesh(...)` | min elements through thin walls (default 2) |
| `gradation` | `tf.mesh(...)` | how fast sizes may grow with distance (default 0.3) |
| `feature_angle` | `tf.mesh(...)` | face angle above which a CAD edge is kept sharp (default 35°) |

Quality knobs: `max_radius_edge` (2.0), `min_dihedral` (10°), `smooth` (1 pass), and
`surface_tol`, the allowed distance between boundary faces and the CAD surface as a
fraction of the local size (0.1). `gap_tol` controls gap closing between touching bodies
(see above).

The combined size field is the smallest of all applicable limits, clamped to
`[h_min, h_max]`, and then graded. Thin walls and tight curves can produce many elements.
`cells_across=1` and a larger `h_min` are the first things to relax.

## How it works

1. **Repair** (`surface.py`). STL stores every triangle separately, so shared corners are
   welded first. Next, degenerate and duplicate triangles are dropped. Triangles are then
   oriented consistently: neighbours must walk their shared edge in opposite directions.
   Finally, whole shells are flipped so outer skins face out and internal voids face in.
   Sharp edges are where neighbouring faces meet at more than `feature_angle`. Corners
   are where sharp edges meet or turn.

2. **Sizing field** (`sizing.py`). The target edge length h(x) is stored on a background
   grid. It is built from per-body sizes, curvature, and wall thickness, then smoothed so
   that `|h(x) - h(y)| <= gradation * |x - y|`. Curvature comes from the angle between
   neighbouring triangles divided by their distance (1/R). Thickness comes from casting a
   ray from the surface into the body.

3. **Sampling** (`mesher.py`). Points are placed on corners first, then along sharp edges,
   then on surfaces (CAD vertices first), then in the volume. Each point claims a ball of
   radius ~0.65 h. A **Poisson-disk thinning** keeps points out of each other's balls, so
   edge lengths come out close to h. Interior points also keep clear of the surface.

4. **Delaunay tetrahedralization** (`delaunay.py`). A Delaunay triangulation is the set of
   tets in which no point lies inside any tet's circumscribed sphere. It is the
   best-shaped tetrahedralization a point set allows, and the basis of most quality
   meshers. tetforge uses **Bowyer-Watson** insertion: find the tets whose circumspheres
   contain the new point (the *cavity*), delete them, and connect the point to the
   cavity's boundary.
   * *Vectorized:* thousands of points are inserted per round with array operations.
     Points whose cavities would touch wait for the next round.
   * *Exact:* coordinates are snapped to a 2^17 integer grid. Orientation tests then run
     in exact int64 arithmetic, so no tet can come out inverted. Afterwards every vertex is
     moved back to its exact position wherever that keeps all tets positive.

5. **Labeling**. Each tet gets the region (body) that contains its centroid. Region
   boundaries are simply the faces between differently labeled tets, so neighbouring
   regions share faces by construction (**conformal**). Inside/outside tests use the sign
   of the closest surface point's pseudonormal near surfaces, and a scanline-classified
   grid away from them. Hair-line gaps between touching bodies are closed here (`gap_tol`).

6. **Refinement**. Points are inserted until the mesh is good enough:
   * A boundary face that strays from the CAD surface gets the nearest surface point
     inserted. So does a boundary face that touches an interior point. This pulls the
     region boundaries onto the CAD faces and their sharp edges.
   * A tet that is too large, or badly shaped (circumradius / shortest edge > 2, or a tiny
     dihedral angle), gets its circumcenter inserted. If the circumcenter is too close to
     the surface, its projection onto the surface is inserted instead.

7. **Smoothing**. Interior points move toward the volume-weighted average of the
   circumcenters around them (**ODT**, Optimal Delaunay Triangulation). The points are then
   re-tetrahedralized and refined again.

8. **Sliver removal** (`optimize.py`). A *sliver* is a flat tet whose four corners lie
   nearly on one circle. It has a fine circumsphere and almost no volume, so the steps
   above miss it. Two tools deal with slivers:
   * *Vertex perturbation:* for each vertex of a bad tet, a few random nearby positions
     are tried, and the one that maximizes the worst dihedral angle around that vertex is
     kept. Interior points move freely, surface points slide along their own CAD face,
     and edge and corner points stay fixed. Inverted tets are never accepted.
   * *Flips:* a flip changes which tets connect the same points. A **3-2 flip** replaces
     the three tets around an edge with two tets. It removes flat slivers lying on a CAD
     face, which no vertex move can fix. A **2-3 flip** replaces two tets sharing a face
     with three.

## Reading the summary

```
region     tets    volume   vol err  min dih  1% dih  <10deg  edge mean  edge min/max
```

* **vol err** compares each region's mesh volume with its body volume, minus the bodies
  cut out of it. Curved surfaces lose a little volume, because flat faces span the arc.
  Lower `curvature_angle` to reduce that loss.
* **min dih / 1% dih** are the smallest and 1st-percentile minimum dihedral angles. A
  regular tet has 70.5°. Below about 5° an element is a sliver.
* `mesh.check()` must return all zeros. It checks for inverted tets, faces shared by more
  than two tets, unclosed region boundaries, and unused nodes.

## Plotly views

```python
model.plot()                               # input: bodies + sharp edges + corners
mesh.plot()                                # region boundaries with element edges
mesh.plot(clip="x")                        # cut at the median x, looking at the cut
mesh.plot(clip=("z", 5.0))                 # cut at z = 5
mesh.plot(clip=dict(normal=(1, 1, 0), origin=(0, 0, 0)))
mesh.plot(color="quality")                 # faces coloured by element min dihedral
mesh.plot(regions=["fuel", "clad"])        # subset of regions
mesh.plot_quality()                        # min-dihedral histogram per region
```

Every function returns a `plotly.graph_objects.Figure`, so it drops straight into a Dash
`dcc.Graph`.

## Mesh views in Dash (vtk.js)

For looking inside meshes, `tetforge.vtkview` renders with vtk.js through
[dash-vtk](https://github.com/plotly/dash-vtk). The browser draws the triangles on the GPU
from compact binary arrays, so meshes with millions of tets stay smooth to rotate.

```python
from tetforge.vtkview import MeshView

view = MeshView(mesh)                                 # face adjacency, computed once
app.layout = html.Div(view.component(id="view"))      # a dash_vtk.View, Plotly-styled

@app.callback(Output("view-mesh", "state"), Input("offset", "value"), ...)
def cut(fraction, nx, ny, nz):
    return view.state((nx, ny, nz), fraction)         # plane n.x = d along the normal

view.write_html("cut.html", normal=(1, 0, 0), fraction=0.5)   # standalone, offline
```

`python examples/dash_view.py [mesh.npz | model.3mf]` is a complete app:
- three boxes set the plane normal;
- a slider moves the plane along it;
- clicking a part in the legend hides or shows it, and double-clicking shows only that
  part (double-click again to show everything), as in Plotly;
- "Export HTML" downloads the current view.

The legend lists every part and scrolls, so there is no limit on the number of parts.
When materials are set, parts are grouped under their material: clicking or
double-clicking the material acts on all of its parts, and groups longer than 12 parts
start folded. A hidden
part's tets are left out, so whatever it encloses shows. To wire it into your own app,
call `view.register_legend(app, id)` and pass the `f"{id}-hidden"` store to
`view.state(normal, fraction, hidden)`.

The x / y / z axes in the bottom-left corner turn with the camera, so the orientation is
always clear (the standalone HTML has them too).

Mouse: drag to rotate, Shift + drag (or middle-drag) to pan, scroll or right-drag to zoom,
Ctrl + drag to zoom toward the cursor.

A cut keeps the tets whose centroid lies on the negative side of the plane, and shows what
is kept, face by face, coloured by material (or by region when no materials are set). The
camera turns toward the cut face whenever the normal changes.

The look matches Plotly's default 3D scene: white page, light blue-grey back walls, white
grid lines, dark blue-grey labels, and a legend. The back walls work as in Plotly. They are
squares facing into the box with back-face culling, so whichever walls are behind the mesh
are the ones drawn.

Standalone HTML export bundles React and vtk.js from the installed dash / dash-vtk
packages. The page renders with the same code as the Dash view and needs no server or
network. It adds about 1.8 MB on top of the mesh data: a 4.7M-tet cut came to 2.9 MB.

Speed, with the 4.7M-tet assembly as the example:

| step | time |
|---|---|
| `MeshView(mesh)` setup | 5 s |
| one cut (server side) | 0.15 s |
| one slider move, end to end | 0.5-1 s (about 2.3 MB sent) |

Element edges are drawn when the uncut mesh shows fewer than 40,000 faces (more just
turns grey). Pass `edges=True/False` to choose yourself.

Install: `pip install dash dash-vtk` (dash-vtk is not on conda-forge).

Known limits of this dash-vtk version (0.0.9):
- Rotation is a trackball, not Plotly's z-up turntable: up/down drags can tilt the view.
- Each axis is labelled on two box edges.
- Grid lines are always white, so themes need coloured back walls, like Plotly's default.

## MCNP6 unstructured mesh

`mesh.write_abaqus("model.inp")` follows LA-UR-17-22442 and LA-UR-23-28515:

* one `*Part` per region, with its own nodes and `C3D4` elements;
* `SET_MATERIAL_<mat#>` and `SET_STATISTIC_<region#>` element sets; each (material,
  statistic) pair becomes one pseudo-cell;
* `*Solid Section` linking the material set to `*Material, name=<NAME>_<mat#>`, and
  `*Density` (positive, g/cm³; MCNP's converter treats it as a mass density);
* coordinates converted to **cm** (`unit=` changes that).

Material names, numbers and densities come from `Body.material`, `Body.material_id` and
`Body.density`. A missing density gets a 1.0 placeholder and a warning. Part names must
not contain MCNP's elset keywords (`material`, `statistic`, `tally`, `source`), so such
names are shortened automatically. Pseudo-cells are mapped to MCNP cells on the EMBED
card, e.g.

```
embed1 meshgeo=abaqus mgeoin=model.inp meeout=model.eeout background=99
       matcell=1 1  2 2  3 3  4 4
```

MCNP 6.3 ships `write_mcnp_um_input.py`, which reads the `.inp` and writes a skeleton
input with these cards.

## Performance and limits

### Numba

Numba is required (`conda install numba` or `pip install numba`). The hot loops are
compiled kernels in `_kernels.py`; the rest of the pipeline is vectorized numpy. The
table shows what each kernel replaced in the original pure-numpy version:

| Kernel | Replaces | What changes |
|---|---|---|
| `dt_insert` | batched numpy Bowyer-Watson | plain one-point-at-a-time insertion, no conflict retries |
| `closest_batch` | candidate gathering + pruning in numpy | per-query loop that skips triangles which can't win; runs on all cores |
| `poisson_thin` | rounds of independent-set selection | one greedy pass in priority order with hash grids |
| `sliver_perturb_parallel` | numpy vertex trials | independent vertex sets evaluated on all cores |
| `trilinear`, `min_dihedral_x`, `vertex_tets_csr`, `neighbors_of` | numpy helpers | direct loops |

The first run compiles the kernels (10-20 s). The compiled code is cached in
`__pycache__`, so later runs start immediately. `python bench.py [cells_across]` times the
example pin cell.

Timings on the example pin cell before and after the port (2-core cloud VM):

| Mesh | numpy | numba | speed-up |
|---|---|---|---|
| `cells_across=1`: 250k tets | 59 s | 9.3 s | 6.3× |
| defaults: 1.65M tets | 466 s | 67 s | 7.0× |

Per stage for the 1.65M-tet mesh:

| Stage | numpy | numba |
|---|---|---|
| sampling | 73 s | 2.7 s |
| Delaunay | 96 s | 10.7 s |
| refinement | 140 s | 16.8 s |
| smoothing | 49 s | 4.6 s |
| sliver removal | 80 s | 15.9 s |

On a 4-core Apple-silicon machine (Linux VM), the 250k-tet mesh takes 20.5 s with numpy
and 3.6 s with numba. The 1.65M-tet mesh takes 19 s. Both versions give the same
quality: every tet valid, region volumes within 0.1% of the CAD, and at most a few tets
per million below 10°.

### Assemblies with many parts

Nothing in the pipeline loops over bodies: inside/outside tests for all bodies share one
triangle index (`spatial.AssemblyClassifier`), a coarse grid of body bounding boxes finds
the few bodies near each point, and tets keep their region label across
re-tetrahedralizations. `python examples/make_examples.py --assembly` writes a 965-body
test assembly (a 12×12 pin lattice with stacked pellets, clad tubes and spheres in a
water box). On the 2-core cloud VM, `h_max=3, h_min=0.5, cells_across=1` gives 4.7M tets
in 295 s:

| repair | sizing | sampling | Delaunay | labeling | refinement | smoothing | cleanup | sliver removal |
|---|---|---|---|---|---|---|---|---|
| 10 s | 14 s | 9 s | 28 s | 36 s | 65 s | 17 s | 23 s | 88 s |

### Part by part (`mesh_parts`)

`tf.mesh_parts` builds the same kind of conformal mesh as `tf.mesh`: neighbouring parts
share nodes and triangles on their interfaces. The difference is that each part's volume
is meshed on its own, in parallel worker processes:

```python
if __name__ == "__main__":                     # needed: the workers are new processes
    mesh = tf.mesh_parts(model, h_max=3.0, h_min=0.5, workers=8)
```

How it works:

1. **Shared surface.** The pipeline runs with surface points only (corners, sharp
   edges, surface samples), refined until the faces follow the CAD. Each tet is labeled
   by the region holding its *circumcenter*. The faces between differently labeled tets
   form the *restricted Delaunay* surface of every interface: a face is kept exactly
   when its dual Voronoi edge crosses an interface. Every region's boundary comes out
   closed, and touching parts share one set of triangles.
2. **Protecting balls.** Every one of those faces was a Delaunay face, so a sphere
   through its three vertices holds no other surface point.
3. **Each part alone.** A part is tetrahedralized from its own boundary vertices plus
   interior points that stay out of those balls. A face whose ball holds no other point
   is a face of *every* Delaunay mesh of those points. The Delaunay predicates are exact,
   and ties between cospherical points are broken by stable vertex ids. So the part's
   boundary triangles reappear exactly: boundary recovery is guaranteed by construction
   rather than repaired afterwards. The part's tets are found by flooding inward from its
   boundary faces. Refinement, smoothing and sliver removal move only interior points,
   and never into a ball.
4. **Assembly.** Parts are joined on their shared node ids. A last sliver pass over the
   whole mesh may then also slide boundary nodes, since it sees both sides of every
   interface.

Each part checks that all its boundary triangles were recovered. If any were missing, it
would drop the interior points near them and retriangulate. This fallback never
triggered in the tests.

Results on the 965-body assembly (2-core cloud VM, `h_max=3, h_min=0.5,
cells_across=1`):

| | `tf.mesh` | `tf.mesh_parts(workers=2)` |
|---|---|---|
| time | 295 s | 199 s (surface 78 s, parts 92 s, assembly 24 s) |
| tets | 4.74M | 4.09M |
| valid / conformal | yes | yes |
| tets below 10° | 28 | 51 |
| region volume error, median / worst | 1.0% / 7.9% | 1.2% / 7.4% |

Compared with `tf.mesh`, parts meshes have 15-25% fewer elements. The boundary keeps its
sampled density, whereas the single pass keeps adding surface points while refining.
Elements still follow the requested size closely: the median longest edge is 1.23 h,
against 1.13 h for `tf.mesh`. Volumes at sharp convex edges between two bodies are
slightly less accurate, and the gap closes as h shrinks.

Current limits:

* The shared-surface stage runs in one process (about 40% of the time above).
* The largest part sets the pace. Here the water block alone takes about 80 s, so more
  workers don't help much. Splitting big parts into pieces is the natural next step.
* This is not a general constrained-Delaunay mesher. It recovers the surfaces it builds
  itself. It cannot preserve the triangles of an arbitrary input surface mesh (say, an
  STL's own facets), because those are generally not Delaunay. That would need
  constrained Delaunay with Steiner points, as in TetGen.

### MPI (mpi4py)

For assemblies too big for one machine, `tetforge.parallel.mesh_mpi` splits the work
across MPI processes. Every process runs the same script; the mesh comes back on rank 0:

```python
# mpiexec -n 16 python mesh_big.py
from tetforge.parallel import mesh_mpi
M = mesh_mpi("core.3mf", h_max=3.0, h_min=0.5)      # same options as tf.mesh
if M is not None:                                    # rank 0
    M.write_abaqus("core.inp")
```

Install with `conda install mpi4py` (brings MPICH) or `pip install mpi4py mpich`.

How it works:

1. **Split.** The bounding box is cut into one box per process by recursive bisection,
   with the cuts placed so each box gets about the same estimated number of elements.
2. **Mesh with overlap.** Each process runs the full pipeline on its box grown by a
   *halo* (`halo=3` × h_max), using only the bodies that reach into it.
3. **Exchange.** Each process keeps the points inside its own box and sends them to the
   neighbours whose grown box they fall in. Points from two processes that crowd each
   other across a cut are thinned by a rule every process applies the same way.
4. **Rebuild.** Each process re-tetrahedralizes its points plus the received ones on one
   integer grid shared by all processes. A Delaunay tet depends only on the points
   near it, so near a cut, where both sides hold the same points, both sides build
   *the same tets*. This holds exactly, ties included: the predicates are exact, and
   cospherical points are ordered by their global ids. Each tet goes to exactly one process (the lowest process among its
   interior vertices, otherwise the box holding its centroid). The pieces fit together
   without stitching.
5. **Polish.** Sliver removal runs on each process, but vertices in a `band` (1 × h_max)
   around the cuts are frozen, so the shared tets stay identical on both sides.
6. **Gather.** Rank 0 assembles the pieces, then polishes the frozen bands, which it
   now holds in full. It also moves their vertices back to exact CAD positions.

Measured results:

* **965-body assembly, 2-core cloud VM, one thread per process.** 2 processes take
  236-265 s (halo 2 or 3), against 295 s for one process using both cores. The mesh is
  valid with 4.65M tets. 4 processes on the same 2 cores also give a valid mesh.
* **Pin cell (1.65M tets), 4-core Mac VM.** One process with 4 threads takes 19 s;
  2 and 4 processes take 29-32 s.

The pin cell is too small for MPI. Each halo is about as big as the box it surrounds,
so most of the work is done twice. Numba already keeps all cores busy in the
compiled stages.

On one machine, MPI gains only a little: Numba already parallelizes the hot loops, and
MPI mainly adds parallelism to the numpy stages. MPI pays off when the model is much
larger than the halo (a full core, or an assembly several metres long), when the mesh
needs more memory than one machine has (about 1.5 KB per tet while meshing), or when
the run spans several nodes.

Current limits of the MPI driver:

* The finished mesh is assembled in rank 0's memory.
* The halo is sized from h_max, not from the local element size, so fine meshes in
  small boxes pay a large overlap.
* The load balance comes from a rough per-body estimate and can be off by up to 2× on
  small models.
* A few dozen more slivers per million tets remain than in a serial run. They are
  along the cuts, where surface points stay fixed.

### Limits

* One machine holds roughly a million tets per 1.5 GB of memory while meshing; beyond
  that, spread the run over several nodes with `mesh_mpi`.
  `max_points` in the options raises an error early if the size field asks for far
  more.
* Features thinner than `h_min`, and gaps between bodies thinner than an element, are
  not resolved. They are absorbed into a neighbouring region.
* A handful of slivers can survive the final pass, mostly in walls only one or two
  elements thick.

## Package layout

| File | Contents |
|---|---|
| `io.py` | 3MF/STL/OBJ readers, Abaqus/VTK/STL/3MF writers |
| `model.py` | `Body`, `Model`, `Mesh` (check, summary, plot, export) |
| `surface.py` | repair, orientation, sharp edges, curvature |
| `spatial.py` | closest-point index, ray casting, inside/outside, Poisson-disk thinning |
| `sizing.py` | size field, gradation, distance field, sampling helpers |
| `delaunay.py` | Bowyer-Watson with exact integer orientation (compiled insertion) |
| `_kernels.py`, `_jit.py` | Numba kernels for the hot loops; `_jit` checks that Numba is installed |
| `mesher.py` | the pipeline (`tf.mesh`) |
| `parallel.py` | MPI driver (`mesh_mpi`): domain decomposition with overlap |
| `parts.py` | part-by-part meshing (`tf.mesh_parts`): shared surface + protected per-part volumes |
| `optimize.py` | sliver removal |
| `quality.py` | dihedral angles, radius ratio, per-region tables |
| `plot.py` | Plotly figures |
| `vtkview.py` | vtk.js mesh views for Dash (`MeshView`), standalone HTML export |
| `shapes.py` | box / cylinder / tube / sphere / plate primitives for tests |
