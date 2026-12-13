"""Add a body (geometry/bodies.py): a macrobody cut out of the cells it overlaps."""
import numpy as np
import pytest

from mcnp_suite import deck as D
from mcnp_suite.geometry import bodies as B

WORLD = B.phantom_template("vehicle")


def cells(text):
    return {c["id"]: c for c in D.parse(text)["cells"]}


def test_inside_tests_of_every_kind():
    P = np.array([[0.0, 0, 0], [0.9, 0, 0], [1.1, 0, 0]])
    assert B.inside("RPP", np.array([-1, 1, -1, 1, -1, 1.0]), P).tolist() == [True, True, False]
    assert B.inside("SPH", np.array([0, 0, 0, 1.0]), P).tolist() == [True, True, False]
    assert B.inside("RCC", np.array([-2, 0, 0, 4, 0, 0, 0.5]), P).tolist() == [True, True, True]
    box = np.array([-1, -1, -1, 2, 0, 0, 0, 2, 0, 0, 0, 2.0])
    assert B.inside("BOX", box, P).tolist() == [True, True, False]
    trc = np.array([0, 0, -1, 0, 0, 2, 1.0, 0.0])
    assert B.inside("TRC", trc, np.array([[0, 0, -0.9], [0.9, 0, -0.9], [0.9, 0, 0.9]])).tolist() \
        == [True, True, False]


def test_parameters_are_checked():
    with pytest.raises(ValueError, match="6 numbers"):
        B.parse("RPP", "1 2 3")
    with pytest.raises(ValueError, match="upper bound"):
        B.parse("RPP", "1 0 0 1 0 1")
    with pytest.raises(ValueError, match="right angles"):
        B.parse("BOX", "0 0 0 1 0 0 1 1 0 0 0 1")
    with pytest.raises(ValueError, match="one of"):
        B.parse("GQ", "1")


def test_bodies_go_into_the_world_and_are_cut_from_it():
    t, hull = B.add_body(WORLD, "RPP", "-5 5 -4 4 -4 4", mat=1, rho=-7.86, name="hull")
    c = cells(t)
    assert c[hull]["mat"] == 1 and "imp:n=1" in t
    t2, cabin = B.add_body(t, "RPP", "-4 4 -3 3 -3 3", mat=0, name="cabin")
    t3, tgt = B.add_body(t2, "SPH", "0 0 0 1", mat=1, rho=-2.33, name="target")
    c3 = cells(t3)
    # the world was cut by the hull only; the hull by the cabin; the cabin by the target
    from mcnpviz import csg
    m = csg.MCNPModel.from_string(t3)
    from mcnpviz import raytrace
    tr = raytrace.Tracer(m)
    got = tr.locate(np.array([[0.0, 0, 0], [0, 0, 2.0], [4.5, 0, 0], [8, 0, 0]]))
    assert got.tolist() == [tgt, cabin, hull, 1]
    assert "$ target" in t3 and "sph 0 0 0 1" in t3


def test_outside_the_world_is_refused():
    with pytest.raises(ValueError, match="outside the world|no cell"):
        B.add_body(WORLD, "SPH", "0 0 0 2000", mat=0)
    with pytest.raises(ValueError, match="density"):
        B.add_body(WORLD, "SPH", "0 0 0 1", mat=1, rho=None)
