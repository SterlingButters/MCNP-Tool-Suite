"""
tetforge demo: mesh a multi-body 3MF, inspect it in Plotly, export for MCNP.

    python examples/make_examples.py      # writes examples/data/pincell.3mf and plate.stl
    python examples/demo.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tetforge as tf                                                     # noqa: E402

here = os.path.dirname(__file__)
model = tf.load(os.path.join(here, "data", "pincell.3mf"))   # units come from the 3MF
print(model)

# Per-body settings (all optional).  Sizes are element edge lengths in model units.
model["fuel"].material, model["fuel"].density = "UO2", 10.4
model["clad"].material, model["clad"].density = "Zircaloy", 6.55
model["water"].material, model["water"].density = "H2O", 1.0
model["ball"].material, model["ball"].density = "SS304", 8.0
model["ball"].size = 0.8           # finer inside the steel ball
model["water"].size = 3.0          # coarse water far from everything

model.plot().show()                # input surfaces + detected sharp edges

mesh = tf.mesh(model, h_max=3.0, h_min=0.2, cells_across=1)
print(mesh.summary())
print(mesh.check())                # all zeros = valid, conformal, closed regions

mesh.plot(clip="y").show()         # cut view through the middle
mesh.plot(color="quality", clip=("x", 0.0)).show()
mesh.plot_quality().show()

mesh.write_abaqus(os.path.join(here, "pincell.inp"))   # MCNP6 UM input (cm)
mesh.write_vtk(os.path.join(here, "pincell.vtk"))       # ParaView
