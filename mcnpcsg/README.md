# mcnpcsg

MCNP constructive solid geometry with nothing but numpy: it reads a deck's cell, surface
and geometry data cards (TR, U / FILL / LAT / TRCL, IMP) and evaluates the cells at
points.

```python
from mcnpcsg import MCNPModel, locate, slice_cells, Classifier

model = MCNPModel.from_file("deck.i")
print(locate(model, 1.26, 0.0, 10.0))          # the cell (and its fill path) at a point
sd = slice_cells(model, plane="xy", at=0.0)    # innermost cell per pixel, overlaps, gaps
ids, paths = Classifier(model).run(x, y, z)    # many points at once
# after run: clf.why (0 ok, 1 gap, 2 overlap, 3 outside a lattice's array, 4 a missing
# universe), clf.where (the universe), clf.pair (an overlap's first two cells) per point
```

The plots and 3-D meshes built on it are in `mcnpviz.csg` (which re-exports this API);
`cadcsg` checks its CAD conversions with it; the MCNP suite's GUI uses it for source
sampling and KSRC points. What it supports (surfaces, macrobodies and their facets,
repeated structures to any depth, transformations in every form the manual allows) is
listed in the package docstring.

    pip install -e .           # numpy only
    pytest tests               # (mcnpviz's tests/test_csg.py covers it in depth)
