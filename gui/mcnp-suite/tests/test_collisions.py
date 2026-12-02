"""Collision-count ranges (INC's FU bounds, FMESH INC) and the UNC setting. Writing them on
tallies is a Special configuration: test_special.py."""
import pytest

from mcnp_suite.tallies import collisions as C

DECK = """collisions
1 1 -1.0 -1 imp:n=1
2 0 1 -2 imp:n=1
3 0 2 imp:n=0

1 so 10
2 so 20

mode n p
m1 1001 2 8016 1
F4:n 1
F14:p 1
FT14 GEB 0.001 0.01 0
F24:n 2
FT24 ICD
FU24 1 2
FMESH34:n GEOM=XYZ ORIGIN=-5 -5 -5 IMESH=5 IINTS=2 JMESH=5 JINTS=2 KMESH=5 KINTS=2
"""


def test_ranges_round_trip():
    r = C.parse("0, 1, 2-4, 5+")
    assert r == [[0, 0], [1, 1], [2, 4], [5, None]]
    assert C.text(r) == "0, 1, 2-4, 5+"
    assert C.fu_bounds(r) == [0, 1, 4, C.BIG]
    assert C.from_fu([str(b) for b in C.fu_bounds(r)]) == r
    # a gap gets its own bin
    g = C.parse("0, 3+")
    assert C.fu_bounds(g) == [0, 2, C.BIG] and C.bins(g) == ["0", "1-2  (gap)", "3+"]
    assert C.fmesh_inc(C.parse("1+")) == ["1", "INFINITE"]
    assert C.from_inc(["0", "0"]) == [[0, 0]] and C.from_inc(["2", "infinite"]) == [[2, None]]
    for bad in ("", "1, 0", "2-1", "1+, 3", "x"):
        with pytest.raises(ValueError):
            C.parse(bad)
    with pytest.raises(ValueError, match="one range"):
        C.fmesh_inc(C.parse("0, 1+"))


def test_unc():
    assert C.unc_state(DECK, "n") == "uncollided"
    text = C.set_unc(DECK, "n", True)
    assert "UNC:N 0 2R" in text.upper() and C.unc_state(text, "n") == "collided"
    assert C.unc_state(text, "p") == "uncollided"
    back = C.set_unc(text, "n", False)
    assert "UNC" not in back.upper() and C.unc_state(back, "n") == "uncollided"
    mixed = DECK.replace("1 1 -1.0 -1 imp:n=1", "1 1 -1.0 -1 imp:n=1 unc:n=0")
    assert C.unc_state(mixed, "n") == "mixed"
    assert C.unc_state(C.set_unc(mixed, "n", True), "n") == "collided"
