"""
cadcsg -- CAD <-> MCNP CSG conversion (OpenCASCADE via OCP).

    from cadcsg import cad_to_csg, csg_to_cad
    conv = cad_to_csg("part.step", out="part.i")          # STEP / BREP (mm) -> MCNP deck (cm)
    print(conv.report)                                     # deck checked against the CAD model
    res = csg_to_cad("part.i", out="back.step")            # MCNP deck -> STEP with cell names

    python -m cadcsg part.step -o part.i                   # same from the command line
    python -m cadcsg part.i -o part.step

Modules: cad2csg (CAD -> CSG), csg2cad (CSG -> CAD), logic (Boolean minimisation),
macro (macrobody recognition), geom (analytic surfaces and MCNP cards), occ
(OpenCASCADE helpers), csg (adapter to the MCNP CSG evaluator, mcnp_plotly /
mcnpviz.csg 0.2.2 or later).
"""
from .geom import Tolerances  # noqa: F401
from .cad2csg import Conversion, Options, cad_to_csg  # noqa: F401
from .csg2cad import CadOptions, CadResult, CadSolid, TooManySolids, csg_to_cad  # noqa: F401

__version__ = "0.1.2"
__all__ = ["cad_to_csg", "csg_to_cad", "Options", "CadOptions", "Conversion", "CadResult",
           "CadSolid", "TooManySolids", "Tolerances"]
