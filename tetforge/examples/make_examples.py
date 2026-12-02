"""Write the example CAD files used by demo.py (a multi-body 3MF and a single-body STL)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from tetforge import shapes                     # noqa: E402
from tetforge.io import write_3mf, write_stl    # noqa: E402

out = os.path.join(os.path.dirname(__file__), "data")
os.makedirs(out, exist_ok=True)

# A fuel-pin cell: fuel rod inside a cladding tube, a steel ball, all in a block of water.
# The water block is a plain solid box: the parts inside it are cut out automatically
# (smaller bodies win where bodies overlap).  Fuel and cladding share the r=5 surface but
# are tessellated differently (48 vs 64 facets), as independent CAD exports usually are.
water = shapes.box([-15, -15, -25], [15, 15, 25])
clad = shapes.tube([0, 0, 0], 5.0, 5.6, 44.0, n=64)
fuel = shapes.cylinder([0, 0, 0], 5.0, 40.0, n=48)
ball = shapes.sphere([9.5, 9.5, 14.0], 3.0, n_lat=12, n_lon=24)
write_3mf(os.path.join(out, "pincell.3mf"),
          [("water", *water), ("clad", *clad), ("fuel", *fuel), ("ball", *ball)])

# A bracket-like plate with a hole, as an STL.
V, F = shapes.plate_with_hole(40.0, 3.0, 8.0, n=48)
write_stl(os.path.join(out, "plate.stl"), V, F, "plate")
print("wrote", os.listdir(out))


def assembly(npin=12, pellets=5, spheres=10):
    """A many-part test: an npin x npin array of fuel pins (stacked pellets in a cladding
    tube) plus a layer of small spheres, all inside one block of water.  With the defaults
    that is 12*12*(5+1) + 10*10 + 1 = 965 bodies.  Neighbouring pellets share flat faces,
    and pellets and cladding share a curved surface tessellated differently."""
    pitch, rf, rc, hp = 4.5, 1.5, 2.0, 2.0
    size = npin * pitch
    hz = pellets * hp
    bodies = [("water", *shapes.box([0, 0, -2], [size, size, hz + 8]))]
    for i in range(npin):
        for j in range(npin):
            cx, cy = (i + 0.5) * pitch, (j + 0.5) * pitch
            bodies.append((f"clad_{i}_{j}", *shapes.tube([cx, cy, hz / 2], rf, rc, hz + 1.0, n=32)))
            for k in range(pellets):
                bodies.append((f"fuel_{i}_{j}_{k}",
                               *shapes.cylinder([cx, cy, hp * (k + 0.5)], rf, hp, n=24)))
    sp = size / spheres
    for i in range(spheres):
        for j in range(spheres):
            bodies.append((f"ball_{i}_{j}", *shapes.sphere([(i + 0.5) * sp, (j + 0.5) * sp, hz + 4],
                                                           0.8, n_lat=8, n_lon=12)))
    return bodies


if __name__ == "__main__" and "--assembly" in sys.argv:
    b = assembly()
    write_3mf(os.path.join(out, "assembly.3mf"), b)
    print("wrote assembly.3mf with", len(b), "bodies")
