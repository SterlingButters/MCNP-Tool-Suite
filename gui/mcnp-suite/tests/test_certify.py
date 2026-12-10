"""geometry/certify.py: how much of a mesh lies outside the geometry, without random
points — boxes classified with certified bounds, undecided ones integrated along exact
line intervals; checked against volumes known exactly."""
import math

import pytest

from mcnp_suite.geometry import certify as C
from mcnp_suite.geometry import grids as G

pytest.importorskip("mcnpviz")

TR_DECK = """grids
1 0 -1 imp:n=1
2 0 1 imp:n=0

1 so 50

fmesh14:n geom=cyl origin=0 0 -60 imesh=20 iints=2 jmesh=120 jints=4 kmesh=1 kints=1
nps 1
"""


def _boxes():
    """An 8 × 8 array of boxes 9 cm wide, a sphere in each, gaps of 1 cm between them of
    zero importance: 81 % of the FMESH box is inside."""
    cells, surfs, sid, cid = [], [], 1, 1
    for i in range(8):
        for j in range(8):
            x0, y0 = -40 + 10 * i, -40 + 10 * j
            surfs += [f"{sid} rpp {x0 + .5} {x0 + 9.5} {y0 + .5} {y0 + 9.5} -20 20",
                      f"{sid + 1} s {x0 + 5} {y0 + 5} 0 3"]
            cells += [f"{cid} 0 -{sid + 1} imp:n=1", f"{cid + 1} 0 -{sid} {sid + 1} imp:n=1"]
            sid, cid = sid + 2, cid + 2
    cells += [f"{cid} 0 -999 " + " ".join(str(k) for k in range(1, sid, 2)) + " imp:n=0",
              f"{cid + 1} 0 999 imp:n=0"]
    return ("boxes\n" + "\n".join(cells) + "\n\n" + "\n".join(surfs) + "\n999 so 200\n\n"
            "fmesh4:n geom=xyz origin=-40 -40 -20 imesh=40 iints=8 jmesh=40 jints=8 "
            "kmesh=20 kints=4\nnps 1\n")


def _run(deck, pick, tol):
    g = pick(G.from_deck(deck, check=False))
    return C.outside_volume(G._model(deck), g, tol=tol)


def test_a_cylinder_partly_beyond_a_sphere():
    """r 20, z −60…60 in a sphere of r 50: the parts with |z| > √(2500 − r²)."""
    exact = 4 * math.pi * (30 * 400 + (2100 ** 1.5 - 2500 ** 1.5) / 3) / (math.pi * 400 * 120)
    r = _run(TR_DECK, lambda gs: gs[0], 1e-4)
    assert abs(r.fraction - exact) < 1e-4
    assert r.low <= exact <= r.high                                 # certified


def test_a_box_around_a_cylinder():
    """The demo core's FMESH24: a square around the r = 95 reflector, as tall: 1 − π/4."""
    deck = open(__file__.rsplit("/", 1)[0] + "/gui/data/demo_core.i").read()
    r = _run(deck, lambda gs: next(g for g in gs if "24" in g.name), 1e-4)
    assert abs(r.fraction - (1 - math.pi / 4)) < 5e-5
    assert r.low <= 1 - math.pi / 4 <= r.high


def test_many_cells_and_thin_gaps():
    r = _run(_boxes(), lambda gs: gs[0], 1e-3)
    assert r.fraction == pytest.approx(0.19, abs=1e-9)              # planes: exact


def test_three_valued_logic_and_simplification():
    import numpy as np
    s = np.array([[C.T, C.T], [C.U, C.F], [C.F, C.F]], np.int8)
    prog = [0, 1, -2, 2, -3, -1]                                    # (p0 or p1) and not p2
    assert C.run_program(prog, s).tolist() == [C.T, C.T]
    assert C.simplify(prog, np.array([0, 1, 2]), s, np.array([0, 1])) == C.T
    assert C.simplify([1, 2, -2], np.array([1, 2]), s, np.array([0])) == [1]
