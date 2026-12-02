"""Boundary conditions in the plotter (geometry.bcview): the surfaces that carry one, the
model's images beyond mirror and periodic planes, and the payloads drawn."""
import types

import numpy as np
import pytest

from mcnp_suite.geometry import bcview as B

PIN = """pin cell
1 1 -10.4 -5 imp:n=1 $ fuel
2 2 -1.0 5 1 -2 3 -4 6 -7 imp:n=1 $ water
3 0 -1:2:-3:4:-6:7 imp:n=0

*1 px -0.63
*2 px 0.63
3 -4 py -0.63
4 -3 py 0.63
5 cz 0.41
+6 pz -10
+7 so 30

m1 92235 1
m2 1001 2 8016 1
kcode 100 1 5 10
"""


def test_read_and_images():
    bcs = {b.id: b for b in B.read(PIN)}
    assert {k: b.kind for k, b in bcs.items()} == {1: "specular", 2: "specular",
                                                     3: "periodic", 4: "periodic",
                                                     6: "white", 7: "white"}
    n, d = bcs[1].plane
    assert np.allclose(abs(n), [1, 0, 0]) and abs(d) == pytest.approx(0.63)
    assert bcs[7].plane is None and bcs[3].partner == 4
    ims = B.images(list(bcs.values()))
    kinds = sorted(k for k, *_ in ims)
    assert kinds == ["periodic", "periodic", "specular", "specular"]
    # the mirror in x = 0.63 sends (0.5, 0, 0) to (0.76, 0, 0); the pair shifts by 1.26 in y
    A, t = next((A, t) for k, A, t, s in ims if k == "specular" and s == 2)
    assert np.allclose(A @ [0.5, 0, 0] + t, [0.76, 0, 0])
    shifts = sorted(t[1] for k, A, t, s in ims if k == "periodic")
    assert shifts == pytest.approx([-1.26, 1.26])
    assert B.summary(list(bcs.values())) == [("specular", "1, 2"), ("white", "6, 7"),
                                             ("periodic", "3 ↔ 4")]


def test_surfaces_in_the_box():
    P = B.plane_polygon(np.array([0, 0, 1.0]), 0.5, [-1, -1, -1], [1, 1, 1])
    assert len(P) == 4 and np.allclose(P[:, 2], 0.5)
    tilted = B.plane_polygon(np.array([1, 1, 1.0]) / 3 ** 0.5, 0.0, [-1] * 3, [1] * 3)
    assert len(tilted) == 6                                  # a hexagon
    assert not len(B.plane_polygon(np.array([1, 0, 0.0]), 5.0, [-1] * 3, [1] * 3))
    sphere = next(b for b in B.read(PIN) if b.id == 7)
    V, F = B.surface_mesh(sphere, [-40] * 3, [40] * 3)
    r = np.linalg.norm(V, axis=1)
    assert len(F) > 100 and np.allclose(r, 30, rtol=0.03)


def test_overlay_payloads():
    bcs = B.read(PIN)
    tg = types.SimpleNamespace(V=np.array([[0, 0, 0], [0.5, 0, 0], [0, 0.5, 0]], float),
                               F=np.array([[0, 1, 2]]), owner=np.array([1]))
    view = types.SimpleNamespace(scene=types.SimpleNamespace(lo=np.array([-1.0, -1, -12]),
                                                             hi=np.array([1.0, 1, 12])),
                                 tg=tg, rgb=np.array([[200, 50, 50]], np.uint8))
    out, notes = B.overlay(bcs, view)
    assert out["faces"]["n"] > 0 and out["edges"]["n"] > 0 and not notes
    assert out["ghosts"]["n"] == 4            # 2 parallel mirrors (no double) + the pair
    cut, _ = B.overlay(bcs, view, [(np.array([1.0, 0, 0]), 0.0)])   # keep x <= 0
    assert cut["ghosts"]["n"] == 1                 # only the image in x = -0.63 is at x <= 0
    view.tg = None
    out, notes = B.overlay(bcs, view)
    assert out["ghosts"] is None and "over solids only" in notes[0]


def test_two_mirrors_that_meet_complete_the_cell():
    deck = PIN.replace("*1 px -0.63", "*1 px 0").replace("3 -4 py -0.63", "*3 py 0")
    ims = B.images(B.read(deck))
    double = [(A, t) for k, A, t, _s in ims if k == "double"]
    assert len(double) == 2                   # x = 0 and x = 0.63 each meet y = 0
    A, t = next((A, t) for A, t in double if not t.any())
    assert np.allclose(A @ [0.3, 0.2, 1] + t, [-0.3, -0.2, 1])   # half a turn about z
