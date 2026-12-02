"""Boundary conditions on surface cards (geometry.boundaries): read, set, pair and unpair
periodic planes, and what MCNP refuses or warns about."""
import pytest

from mcnp_suite import siblings
from mcnp_suite.geometry import boundaries as B

siblings.ensure_path()

PIN = """pin cell
1 1 -10.4 -5 imp:n=1 $ fuel
2 2 -1.0 5 1 -2 3 -4 imp:n=1 $ water
3 0 -1:2:-3:4 imp:n=0

1 px -0.63 $ left
2 px 0.63
3 py -0.63
4 py 0.63
5 cz 0.41
6 1 pz 3
7 rpp -1 1 -1 1 -1 1

m1 92235 1
m2 1001 2 8016 1
tr1 0 0 1
kcode 100 1 5 10
"""


def _bc(text):
    return {r["id"]: (r["bc"], r["partner"]) for r in B.read(text)}


def test_read():
    rows = {r["id"]: r for r in B.read(PIN)}
    assert [r["id"] for r in B.read(PIN)] == [1, 2, 3, 4, 5, 6, 7]
    assert rows[1]["outer"] and rows[4]["outer"] and not rows[5]["outer"]
    assert rows[1]["dead"] == [3] and rows[1]["comment"] == "left"
    assert rows[6]["tr"] == 1 and rows[7]["macro"]
    t = PIN.replace("1 px -0.63", "*1 px -0.63").replace("2 px 0.63", "+2 px 0.63")
    t = t.replace("3 py -0.63", "3 -4 py -0.63").replace("4 py 0.63", "4 -3 py 0.63")
    assert _bc(t)[1] == ("specular", None) and _bc(t)[2] == ("white", None)
    assert _bc(t)[3] == ("periodic", 4) and _bc(t)[4] == ("periodic", 3)


def test_specular_white_none():
    t, notes = B.set_boundary(PIN, [1, 2], "specular")
    assert "*1 px -0.63 $ left" in t and "*2 px 0.63" in t and not notes
    t, _ = B.set_boundary(t, [2], "white")
    assert "+2 px 0.63" in t and _bc(t)[1] == ("specular", None)
    t, _ = B.set_boundary(t, [1, 2], "none")
    assert t == PIN
    t, _ = B.set_boundary(PIN, [6], "white")                  # keeps its TR
    assert "+6 1 pz 3" in t
    t, notes = B.set_boundary(PIN, [7], "specular")
    assert "*7 rpp" in t and "every facet" in notes[0]
    t, notes = B.set_boundary(PIN, [5], "specular")
    assert "inside the problem" in notes[0]
    t, notes = B.set_boundary(PIN.replace("kcode", "f5:n 0 0 0 0.1\nkcode"), [1], "white")
    assert "point detectors or DXTRAN" in notes[0]


def test_periodic_pairs():
    t, notes = B.set_boundary(PIN, [1, 2], "periodic")
    assert "1 -2 px -0.63 $ left" in t and "2 -1 px 0.63" in t and not notes
    assert _bc(t)[1] == ("periodic", 2) and _bc(t)[2] == ("periodic", 1)
    # pairing 2 with 4 instead: 1 is left plain
    t2, notes = B.set_boundary(t, [2, 4], "periodic")
    assert _bc(t2)[1] == ("none", None) and _bc(t2)[2] == ("periodic", 4)
    assert "surface 1 is no longer periodic" in notes[0]
    # one of a pair made specular: the other is plain again
    t3, notes = B.set_boundary(t, [1], "specular")
    assert _bc(t3)[1] == ("specular", None) and _bc(t3)[2] == ("none", None)
    t4, _ = B.set_boundary(t, [1, 2], "none")
    assert t4 == PIN
    # the parsed geometry is the same plane
    from mcnpcsg import MCNPModel
    m = MCNPModel.from_string(t)
    assert m.surfaces[1].periodic == 2 and m.surfaces[1].tr is None and not m.warnings


def test_refused():
    with pytest.raises(ValueError, match="pairs"):
        B.set_boundary(PIN, [1], "periodic")
    with pytest.raises(ValueError, match="must be planes"):
        B.set_boundary(PIN, [1, 5], "periodic")
    with pytest.raises(ValueError, match="TR1"):
        B.set_boundary(PIN, [6, 1], "periodic")
    with pytest.raises(ValueError, match="no surface card 9"):
        B.set_boundary(PIN, [9], "white")
    with pytest.raises(ValueError, match="pick"):
        B.set_boundary(PIN, [], "white")
    # a periodic plane must have one zero-importance cell on a side
    _, notes = B.set_boundary(PIN.replace("6 1 pz 3", "6 pz 3"), [6, 1], "periodic")
    assert any("single zero-importance cell" in n and "surface 6" in n for n in notes)
