# cadcsg — CAD ⇄ MCNP CSG

Converts CAD solids (STEP / BREP) to an MCNP cell/surface deck, and MCNP decks back
to CAD (STEP), with OpenCASCADE (`cadquery-ocp`). Each conversion is checked
point by point against the other representation.

```bash
python -m cadcsg part.step -o part.i --mat "steel*=3,-7.9"   # CAD -> MCNP
python -m cadcsg part.i -o part.step                         # MCNP -> CAD
```

```python
from cadcsg import cad_to_csg, csg_to_cad, Options
conv = cad_to_csg("part.step", out="part.i", options=Options(materials={"steel*": (3, -7.9)}))
conv.report      # {'worst_cell_mismatch': 0.0, 'gaps': 0, 'overlaps': 0, ...}
res = csg_to_cad("part.i", out="back.step")
res.report       # {'mismatch': 0, 'cell_mismatch': 0, ...}
```

Requirements: `numpy`, `cadquery-ocp` (OCP 7.8 or 8.0; tested on 7.8.1 and 8.0.1 — the
names that moved in 8.0 are bridged in `cadcsg/_ocp.py`), and `mcnpcsg`, the suite's MCNP
CSG evaluator (numpy only; `../mcnpcsg`). The deck is read back with it for the checks.

## CAD → CSG: how it works

For each solid:

1. Take the analytic surface of every face (plane, cylinder, cone, sphere, torus;
   B-spline faces that are really one of these are converted).
2. Split a box around the model by those surfaces (OpenCASCADE `BRepAlgoAPI_Splitter`).
   Every fragment is a cell of the surface arrangement, so it lies wholly inside or
   wholly outside the solid. Its sign vector (which side of each surface it is on)
   goes into the ON or OFF set. Points just inside and outside every face are added,
   so thin regions next to faces (fillet corners) are never missed.
3. If one sign vector is both ON and OFF, the surfaces cannot tell inside from
   outside. Auxiliary surfaces are chosen from candidates (planes through straight
   edges and axes, planes and coaxial cylinders through circular edges, the
   mid-plane and major-radius cylinder of a torus), keeping only the few that
   separate the conflicting sample points.
4. Minimise a Boolean expression that is true on ON and false on OFF, with every
   unseen sign vector a don't-care: prime implicants by literal dropping, greedy
   set cover, then algebraic factoring. A "body minus holes" form
   (`M #(H1) #(H2)`) is tried too; the shorter one wins.

Voids are boxes of an octree over the world box, each the box minus the solids it
touches (`#n`); everything outside is the graveyard.

### Differences from GEOUNED

GEOUNED (the method this follows in spirit; EUPL-1.2, so no code is copied) cuts
each solid into convex-ish pieces and writes the union of the pieces' half-space
intersections, with extra planes for curved faces. That gives correct but long
cells. cadcsg instead treats the cell as a Boolean function over the solid's own
surfaces and minimises it, which is what makes the cells short. On top of that:

* **Macrobodies** where a solid (or a hole, or a branch of its expression) is a
  box, cylinder or truncated cone whose surfaces no other solid uses: `RPP`, `BOX`,
  `RCC`, `TRC`. Shared surfaces stay plain surfaces, so one part never has to be
  described through another part's facets.
* **TR frames**: a rotated part is written in its own frame, so a tilted bar is
  `RPP 0 5 0 1 0 1` with one `TR` card instead of six general `P` planes and a `GQ`.
  A tilted hole in an otherwise square part gets a TR with its origin on the hole's
  axis (`CZ 0.5`), a tilted RCC / TRC / BOX gets one at its base
  (`RCC 0 0 0 0 0 3 0.4`). No `GQ` cards are written at all.
* **Tilted tori** go in a TR frame (`TZ 0 0 1.6 3 0.4 0.4`). GEOUNED 1.6.4 drops a
  torus whose axis is not along x, y or z ("Only Torus with axis along X, Y, Z axis
  can be reproduced", logged at INFO level) and writes a wrong cell.
* **Tilted cones** follow the manual: a one-sheet cone may only be rotated by
  multiples of 90° (§5.5.3 detail 5), so a tilted cone is written with both sheets
  plus the plane through its apex in the same TR, or as a TRC.
* Clean numbers (`PX 4`, not `PX 4.0000000e+00`), CAD names as `$` comments on
  cells, each surface annotated with the solids that use it, void cells built from
  `#n` instead of inlined copies of the solids, void cuts placed through flat
  faces or gaps (never tangent to a curved solid), surfaces with a TR numbered
  1..999 (§5.3.1), material placeholders for every material used.
* Overlapping CAD solids are reported by name.
* Every cell is checked against OpenCASCADE at random points plus points just
  inside and outside every face; the whole world is checked for gaps and overlaps.

Comparison on the test models (same STEP files; error = worst fraction of points
classified differently from the CAD solid):

| model | tool | literals in solid cells | max per cell | unions | void literals | surfaces | GQ | general P | macrobodies | error |
|---|---|---|---|---|---|---|---|---|---|---|
| basic (5 parts) | cadcsg | 24 | 8 | 0 | 17 | 25 | 0 | 0 | 0 | 0 |
| | GEOUNED 1.6.4 | 28 | 12 | 1 | 34 | 27 | 0 | 0 | 0 | 0 |
| hard (9 parts: fillets, countersink, tori, tilted bar) | cadcsg | 43 | 10 | 1 | 28 | 39 | 0 | 2 | 1 | 0 |
| | GEOUNED 1.6.4 | 65 | 18 | 5 | 66 | 49 | 1 | 9 | 0 | 0 |
| assembly (3 touching parts) | cadcsg | 19 | 7 | 1 | 15 | 21 | 0 | 0 | 0 | 0 |
| | GEOUNED 1.6.4 | 20 | 7 | 1 | 34 | 22 | 0 | 0 | 0 | 0 |
| skew (5 tilted parts) | cadcsg | 22 | 7 | 0 | 17 | 24 | 0 | 0 | 3 | 0 |
| | GEOUNED 1.6.4 | 40 | 20 | 3 | 45 | 33 | 4 | 12 | 0 | 0 |
| flange (fillet, bore, 6 bolt holes) | cadcsg | 16 | 16 | 2 | 13 | 19 | 0 | 0 | 1 | 0 |
| | GEOUNED 1.6.4 | 22 | 22 | 3 | 33 | 22 | 0 | 0 | 0 | 0 |
| flange tilted 20° | cadcsg | 16 | 16 | 2 | 13 | 19 | 0 | 0 | 1 | 0 |
| | GEOUNED 1.6.4 | 20 | 20 | 3 | 31 | 20 | 9 | 4 | 0 | **0.37** (torus dropped) |

The two general planes in cadcsg's "hard" deck are the 45° chord planes that
separate the inside of the two fillets from the rest of their cylinders.
The decks are in `examples/` (`*.i` from cadcsg, `*_geouned.mcnp` from GEOUNED).

The gain is largest exactly where GEOUNED decks are hard to read: rotated parts
(GQ / general planes) and solids that its decomposition cuts into many pieces.
On simple axis-aligned parts the two are close.

## CSG → CAD

Each cell becomes a solid built with Booleans from finite pieces of its surfaces'
half-spaces (clipped to a box around the model; complements are cut directly).
Repeated structures are flattened: filled cells get their universe's cells (moved
by FILL / TRCL) clipped to them, lattices one copy per element inside the
container, with each element's contents built once and copied. Names come from the
cells' `$` comments (paths like `fuel (in 10[1,0,0] < 100)` for instances), colours
per material.

Supported: P PX PY PZ, SO S SX SY SZ, CX CY CZ C/X C/Y C/Z, KX KY KZ K/X K/Y K/Z
(one or both sheets), TX TY TZ (circular and elliptical), SQ / GQ that are spheres,
ellipsoids, cylinders (circular or elliptic) or circular cones, macrobodies RPP BOX
SPH RCC TRC RHP/HEX REC and their facets, TR, TRCL, U / FILL / LAT=1 / LAT=2.
Reported per cell, not converted: hyperboloids, paraboloids, elliptic cones,
X / Y / Z by points, ELL, WED, ARB, infinite RPP / BOX. Zero-importance cells (the
outside world) are left out by default.

## Limitations / notes

* Free-form (B-spline) faces that are not a plane, cylinder, cone, sphere or torus
  cannot be converted (the solid is reported, the rest of the deck is written).
* Spindle / horn tori (minor radius ≥ major radius) are not supported.
* Run time grows with the number of faces per solid (one arrangement per solid);
  the test parts take 0.1–7 s each.
* Facet sense for a TRC's conical facet used from another cell follows the
  evaluator (one sheet, the body's); cadcsg never writes that.
* The cell expressions are exact for the arrangement; they are as short as the
  minimiser finds, not guaranteed minimal.

## Files

`cad2csg.py` CAD → deck · `csg2cad.py` deck → CAD · `logic.py` Boolean minimisation ·
`macro.py` macrobody recognition · `geom.py` surfaces, cards, TR frames · `occ.py`
OpenCASCADE helpers · `csg.py` the checks' use of mcnpcsg · `tests/test_cadcsg.py`,
`tests/models.py` (test parts).
