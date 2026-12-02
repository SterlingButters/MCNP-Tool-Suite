"""Transformations (geometry.transforms): rotations about the global axes, the angles
back from a matrix, the TR / TRCL / LIKE BUT cards written, and — the convention —
cells moved by the cards land where the rotation and displacement say (checked with
mcnpcsg, which reads the cards the way MCNP does)."""

import numpy as np
import pytest

from mcnp_suite.geometry import transforms as T
from mcnp_suite.siblings import ensure_path

DECK = """t
1 1 -1 -1 imp:n=1 $ rod
2 0 -2 #1 imp:n=1
3 0 2 imp:n=0

1 rpp 0 10 -1 1 -1 1
2 so 40

m1 1001 1
nps 10
"""


def test_rotation_and_angles():
    Q = T.rotation(0, 0, 90)
    assert np.allclose(Q @ [1, 0, 0], [0, 1, 0])               # x' = global y
    Q = T.rotation(90, 0, 0)
    assert np.allclose(Q @ [0, 1, 0], [0, 0, 1])               # about x: y -> z
    rnd = np.random.default_rng(4)
    for _ in range(200):
        a = (rnd.uniform(-180, 180), rnd.uniform(-89, 89), rnd.uniform(-180, 180))
        assert np.allclose(T.angles(T.rotation(*a)), a, atol=1e-7)
    ax, ay, az = T.angles(T.rotation(30, 90, 10))              # gimbal lock: same matrix
    assert ay == 90 and np.allclose(T.rotation(ax, ay, az), T.rotation(30, 90, 10))


def test_entries():
    assert T.entries([1, 2, 3], np.eye(3)) == ["1", "2", "3"]
    e = T.entries([0, 0, 0], T.rotation(0, 0, 30))
    assert e[3:] == ["30", "60", "90", "120", "30", "90", "90", "90", "0"]
    assert T.card_text([0, 0, 5], np.eye(3)) == "TRCL=(0 0 5)"
    d, Q = T.decompose([float(x) for x in e], True)            # and back
    assert np.allclose(Q, T.rotation(0, 0, 30)) and np.allclose(d, 0)


@pytest.mark.parametrize("angles", [(0, 0, 90), (0, -90, 0), (35, -20, 140)])
def test_trcl_moves_the_cell_as_shown(angles):
    """The rod (x from 0 to 10) rotated and moved: points along the moved x' axis are in
    it, where it was is not."""
    ensure_path()
    from mcnpcsg import MCNPModel, locate
    d, Q = np.array([2.0, -3.0, 5.0]), T.rotation(*angles)
    text = T.set_trcl(DECK, 1, d, Q)
    m = MCNPModel.from_string(text)
    for s in (1.0, 5.0, 9.0):
        p = d + s * Q[:, 0]
        assert locate(m, *p).cell == 1, (angles, s)
    p = d + 5 * Q[:, 1] * 1.5                                  # off to the side of the rod
    assert locate(m, *p).cell == 2
    # the same move as a TR card used by the cell (TRCL=n) and as a LIKE BUT copy
    t2 = T.set_tr(text.replace(T.card_text(d, Q), "TRCL=7"), 7, d, Q)
    assert locate(MCNPModel.from_string(t2), *(d + 5 * Q[:, 0])).cell == 1
    t3, new = T.copy_moved(DECK, 1, d, Q)
    t3 = t3.replace("2 0 -2 #1 imp:n=1", f"2 0 -2 #1 #{new} imp:n=1")
    m3 = MCNPModel.from_string(t3)
    assert new == 4 and locate(m3, *(d + 5 * Q[:, 0])).cell == 4
    assert locate(m3, 5, 0, 0).cell == 1                        # the original stays


def test_read_cells_and_tr_cards():
    deck = DECK.replace("1 1 -1 -1 imp:n=1", "1 1 -1 -1 imp:n=1 *trcl = ( 0 0 1 30 60 90 "
                        "120 30 90 90 90 0 )").replace(
        "2 so 40", "2 so 40\n4 3 px 0").replace("nps 10", "nps 10\ntr3 0 0 5\n"
                                                "*tr4 1 1 1 0 90 90 90 0 90 90 90 0 -1")
    deck = deck.replace("3 0 2 imp:n=0", "3 0 2 imp:n=0\n5 like 1 but trcl=3")
    r = T.read(deck)
    c1 = r["cells"][1]
    assert c1["kind"] == "inline" and np.allclose(c1["d"], [0, 0, 1])
    assert np.allclose(T.angles(c1["Q"]), (0, 0, 30))
    assert r["cells"][5]["kind"] == "tr" and r["cells"][5]["tr"] == 3
    assert r["trs"][3]["surfaces"] == [4] and r["trs"][3]["cells"] == [5]
    assert np.allclose(r["trs"][4]["d"], [-1, -1, -1])           # M = -1, read as M = 1
    assert r["cells"][2]["kind"] == "none"
    # identity: the TRCL goes; the TR card stays while something uses it
    out = T.set_trcl(deck, 1, [0, 0, 0], np.eye(3))
    assert "trcl" not in out.splitlines()[1].lower() and "$ rod" in out.splitlines()[1]
    assert "tr3 0 0 0" in T.set_tr(deck, 3, [0, 0, 0], np.eye(3)).lower()
    assert "tr4" not in T.set_tr(deck, 4, [0, 0, 0], np.eye(3)).lower()
    assert T.next_tr(deck) == 1 and T.next_cell(deck) == 6


def test_long_card_wraps_and_problems():
    deck = DECK.replace("1 1 -1 -1 imp:n=1 $ rod",
                        "1 1 -1 -1 imp:n=1 vol=1 tmp=2.53e-8 u=0 pwt=-1 ext:n=0 $ rod")
    out = T.set_trcl(deck, 1, [12.345678, -3.25, 100], T.rotation(12.5, -33.25, 71))
    lines = out.splitlines()
    assert all(len(ln) <= 80 for ln in lines)
    assert lines[2].startswith("     ") and "$ rod" in lines[1]
    assert T.read(out)["cells"][1]["kind"] == "inline"
    big = DECK.replace("1 1 -1 -1", "1 1 -1 -1001").replace("1 rpp", "1001 rpp")
    assert any("1000·cell" in p for p in T.problems(big, 1))
    assert T.problems(DECK, 1) == []


FILLED = """t
1 0 -2 fill=5 imp:n=1 $ the cell that holds it
3 0 2 imp:n=0
10 1 -1 -1 u=5 imp:n=1 $ rod
11 0 1 u=5 imp:n=1

1 rpp 0 10 -1 1 -1 1
2 so 40

m1 1001 1
nps 10
"""


@pytest.mark.parametrize("angles", [(0, 0, 0), (0, 0, 90), (35, -20, 140)])
def test_fill_transformation_moves_the_universe_inside_its_cell(angles):
    ensure_path()
    from mcnpcsg import MCNPModel, locate
    d, Q = np.array([2.0, -3.0, 5.0]), T.rotation(*angles)
    text = T.set_fill(FILLED, 1, d, Q)
    assert ("*FILL=5 (" if angles != (0, 0, 0) else "FILL=5 (2 -3 5)") in text
    f = T.read(text)["cells"][1]["fill"]
    assert f["u"] == 5 and f["kind"] == "inline"
    assert np.allclose(f["d"], d) and np.allclose(f["Q"], Q)
    m = MCNPModel.from_string(text)
    for s in (1.0, 9.0):
        assert locate(m, *(d + s * Q[:, 0])).cell == 10, (angles, s)
    assert locate(m, *(d + 5 * Q[:, 1] * 1.5)).cell == 11
    # put back, and a TR number read through
    back = T.set_fill(text, 1, np.zeros(3), np.eye(3)).split("\n")[1]
    assert "FILL=5 $" in back and "(" not in back
    t2 = T.set_tr(FILLED.replace("fill=5", "fill=5 (7)"), 7, d, Q)
    f2 = T.read(t2)["cells"][1]["fill"]
    assert f2["kind"] == "tr" and f2["tr"] == 7 and np.allclose(f2["d"], d)
    with pytest.raises(ValueError, match="isn't filled"):
        T.set_fill(FILLED, 3, d, Q)
