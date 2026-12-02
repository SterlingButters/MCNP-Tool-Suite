"""
cadcsg's exact solids (the Geometry tab's Deck -> Solids view, Export STEP, Mesh) put every
TR / TRCL / FILL form where the manual says: volumes, centroids and inertia from
OpenCASCADE against the moments worked out by hand in mcnpviz/tests/tr_oracle.py.
"""
import os
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ORACLE = os.path.normpath(os.path.join(HERE, "..", "..", "..", "mcnpviz", "tests"))
sys.path.insert(0, os.path.join(HERE, ".."))


@pytest.fixture(scope="module")
def solids():
    if not os.path.isfile(os.path.join(ORACLE, "tr_oracle.py")):
        pytest.skip("mcnpviz's tests are not next to the suite")
    from mcnp_suite import siblings
    siblings.ensure_path()                              # (cadcsg / mcnpviz next to gui/)
    try:
        from cadcsg import CadOptions, csg_to_cad
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
    except Exception as e:                              # noqa: BLE001
        pytest.skip(f"needs cadcsg and cadquery-ocp ({e})")
    sys.path.insert(0, ORACLE)
    import tr_oracle as O
    res = csg_to_cad(O.DECK, options=CadOptions(verify=0, include_void=False))
    got = {}
    for s in res.solids:
        p = GProp_GProps()
        try:
            BRepGProp.VolumeProperties_s(s.shape, p)
        except AttributeError:
            BRepGProp.VolumeProperties(s.shape, p)
        c = p.CentreOfMass()
        I = p.MatrixOfInertia()                     # about the centre of mass, density 1
        Im = np.array([[I.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)])
        V = p.Mass()
        C = 0.5 * np.trace(Im) * np.eye(3) - Im     # second moment from the inertia tensor
        got.setdefault(s.cell, []).append((V, np.array([c.X(), c.Y(), c.Z()]), C))
    return O, got, res


def test_every_transformation_form_is_built_where_the_manual_puts_it(solids):
    O, got, res = solids
    bad = {}
    for cid, want in O.EXPECT.items():
        parts = got.get(cid)
        if not parts:
            bad[cid] = ["not built"] + [str(w) for w in res.warnings if str(cid) in str(w)][:1]
            continue
        # pieces of one cell (lattice instances) together
        V = sum(p[0] for p in parts)
        c = sum(p[0] * p[1] for p in parts) / V
        C = sum(p[2] + p[0] * np.outer(p[1] - c, p[1] - c) for p in parts)
        problems = O.compare((V, c, C), want, 1e-4, 1e-4, 1e-4)
        if problems:
            bad[cid] = problems
    assert bad == {}
