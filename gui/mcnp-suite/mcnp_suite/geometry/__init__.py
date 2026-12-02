"""Geometry: CAD files, the deck's cells as solids, tet meshes, repeated structures, and
what the plotter draws.

cad         CAD files in and out, the deck's cells as solids, CAD -> CSG (cadcsg), and
            the deck split into its blocks for rewriting
mesh        tet meshes (tetforge) of CAD or the deck's cells, and putting one into a deck
umesh       meshes embedded in a deck (EMBED), read back for drawing
lattices    repeated structures: pins, lattices of them, lattices of those (U / FILL / LAT)
axial       axial zones: a unit stacked in z, materials / densities swapped per zone
views       what the plotter's 3-D view draws for the deck, a CAD file or a mesh
slices      the plotter's 2-D slices of the deck at the cut planes
boundaries  boundary conditions on surface cards (specular, white, periodic)
tritrace    ray tracing of triangle solids (the plotter's Ray trace view of CAD)

csg_model(text)  the deck's mcnpcsg model, parsed once for the views of one edit
                 (shared: read it, don't change it)
"""
from functools import lru_cache


def csg_model(text: str):
    """The deck's ``MCNPModel`` (mcnpcsg), kept for the last few texts: several views of
    one edit read the same deck (bounds, cells, surfaces, point checks). Not to be
    changed; raises what ``from_string`` raises."""
    return _csg_model(text if text.endswith("\n") else text + "\n")


@lru_cache(maxsize=4)
def _csg_model(text: str):
    from mcnpcsg import MCNPModel
    return MCNPModel.from_string(text)

