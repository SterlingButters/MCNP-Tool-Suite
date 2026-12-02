"""
mcnpcsg -- MCNP constructive solid geometry: read a deck's geometry and evaluate it.

Reads the cell, surface and (some) data cards of an MCNP input deck and evaluates the
Boolean cell definitions at points: which cell (through every FILL and lattice) is at a
point, whether points are inside a cell, and plane slices with overlaps and gaps. It
needs nothing but numpy; the plots and 3-D meshes built on it are in ``mcnpviz.csg``,
the CAD conversion in ``cadcsg``.

>>> from mcnpcsg import MCNPModel, locate, slice_cells
>>> model = MCNPModel.from_file("deck.i")
>>> print(model.summary())
>>> print(locate(model, 1.26, 0.0, 10.0))            # the cell path at a point
>>> sd = slice_cells(model, plane="xy", at=0.0)      # innermost cell per pixel

Modules
-------
cards       the deck's blocks, cards and numbers (comments, continuation, nR / nI)
expr        cell geometry expressions and the surfaces they refer to
surfaces    surfaces and macrobodies as signed functions; facets; TR / *TR
model       cells (U, FILL, LAT, TRCL, LIKE BUT) and the model of a deck
lattice     LAT=1 / LAT=2: the element a point is in, and its local coordinates
evaluate    PointEval (a cell's region at points), Classifier (innermost cell and
            instance path through fills and lattices), locate()
slicing     slice_cells(): the innermost cell over a plane, with overlaps and gaps

What is supported
-----------------
Cells     ``j m d geom params`` and ``j 0 geom params``, ``j LIKE n BUT ...``;
          geometry with intersection (blank), union (``:``), parentheses,
          complement ``#n`` and ``#(...)``, facet references ``n.k`` for RPP,
          BOX, RCC, TRC, RHP/HEX and REC (facet numbers from Table 5.2 of the
          MCNP 6.3.2 manual; inside of the body is the negative side of every
          facet). IMP:x (cell card or data card) is used to hide zero-importance
          cells.
Repeated  U=, FILL= (one universe, or a lattice fill array ``i1:i2 j1:j2 k1:k2
structures ...`` with nR repeats), with ``(TRn)`` or explicit ``(o1 o2 o3 ...)``
          transformations and ``*FILL`` in degrees; TRCL= / *TRCL= (a TR number
          or explicit), including on LIKE-BUT copies and on filled cells (their
          contents move with them); LAT=1 and LAT=2 lattices; nesting to any
          depth. U, LAT, FILL and TRCL may also be given as data cards.
          TR rotation entries in any of the manual's patterns (all nine; two
          vectors, rows or columns; one vector each way; one vector; none), J for
          a blank entry; surfaces of TRCL'd cells by their generated numbers
          (surface + 1000 x cell). Lattice cells may be bounded by planes, an RPP
          or a BOX (LAT=1), an RHP/HEX (LAT=2), or planar macrobody facets. A
          fill entry of 0 or of the lattice's own universe means the lattice
          cell's own material. Overlaps and gaps are found inside every universe.
Surfaces  P PX PY PZ, SO S SX SY SZ, CX CY CZ C/X C/Y C/Z, KX KY KZ K/X K/Y K/Z,
          SQ GQ, TX TY TZ; macrobodies RPP SPH RCC BOX TRC RHP/HEX REC.
          Surface transformations via ``TRn`` / ``*TRn`` data cards.
Format    comment cards, ``$`` comments, 5-space and ``&`` continuation,
          MESSAGE: blocks, ``nR`` / ``nI`` shortcuts in numeric lists.

Not supported (reported as ``Unsupported``, never silently wrong): surface types X Y Z,
ELL, WED, ARB; facets of infinite RPP / BOX.

Conventions, as stated in the MCNP 6.3.2 manual (LA-UR-26-23119):
* one-sheet cones (the +-1 entry, §5.3.1 detail 3): only the nappe toward +axis (+1)
  or -axis (-1) is the surface; points outside it are positive;
* LAT=2 surface order +i, -i, +j, -j, [-1,1,0], [1,-1,0], +k, -k (§5.5.5); a deck that
  does not fit raises an error;
* TRCL on a filled cell moves its contents too ("the cells of the universe will
  inherit the transformation of the cells they fill", §5.5.4);
* TR rows are the auxiliary axes in main coordinates (§5.5.3).
"""
from .cards import parse_floats, split_input
from .common import GAP, OVERLAP, MCNPParseError, Unsupported
from .evaluate import Classifier, Location, PointEval, describe_path, locate
from .expr import ast_refs
from .model import Cell, FillSpec, MCNPModel
from .slicing import SliceData, slice_cells
from .surfaces import Surface, Transform, build_surface, facet_error, rodrigues

__version__ = "1.0.0"
__all__ = [
    "MCNPModel", "MCNPParseError", "Unsupported", "Cell", "FillSpec", "Surface", "Transform",
    "PointEval", "Classifier", "Location", "SliceData", "locate", "slice_cells",
    "describe_path", "ast_refs", "build_surface", "facet_error", "rodrigues", "parse_floats",
    "split_input", "GAP", "OVERLAP",
]
