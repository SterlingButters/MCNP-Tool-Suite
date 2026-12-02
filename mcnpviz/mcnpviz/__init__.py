"""
mcnpviz -- 3-D views of MCNP results and geometry, drawn by vtk.js (dash-vtk).

    python -m mcnpviz case.ir.h5 --deck case.i       # the Dash viewer

    from mcnpviz import open_view, h5io
    view = open_view("case.ir.h5", deck="case.i")    # FMESH / EEOUT / PTRAC / CSG view
    h5io.read_fmesh("case.ir.h5")                    # the numbers, without any drawing

Modules: h5io (HDF5 readers, Appendix D), csg (MCNP CSG geometry; formerly mcnp_plotly),
csgview (CSG surfaces for vtk.js), cells (cut engines), colors, scene (the vtk.js scene and
standalone HTML), views, app (Dash), testing (synthetic files in MCNP's layout).
"""
from .views import open_view  # noqa: F401

__version__ = "0.1.0"
