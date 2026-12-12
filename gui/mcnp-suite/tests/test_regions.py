"""geometry.regions: highlighted regions — a macrobody or a cell expression over the deck's
own surfaces and cells — as shapes over the deck, with the volume each takes up inside
the deck's bounds."""
import math

import pytest

from mcnp_suite.siblings import ensure_path

ensure_path()
pytest.importorskip("mcnpcsg")
pytest.importorskip("mcnpviz")

from mcnp_suite.geometry import regions as R   # noqa: E402

DECK = """regions
1 1 -1 -1 imp:n=1 $ ball r 10
2 0 1 -2 imp:n=1
3 0 2 imp:n=0

1 so 10
2 rpp -20 20 -20 20 -20 20
4 pz 0

m1 1001 1
nps 1
"""


def test_a_macrobody_and_its_volume():
    s, = R.shapes(DECK, ["RPP -2 2 -2 2 -2 2"])
    assert not s.error and s.mesh is not None
    assert s.volume == pytest.approx(64.0, rel=0.03)
    ball, = R.shapes(DECK, ["SPH 0 0 0 5"])
    assert ball.volume == pytest.approx(4 / 3 * math.pi * 125, rel=0.05)


def test_an_expression_over_the_decks_surfaces_and_cells():
    top, = R.shapes(DECK, ["-1 -4"])                       # the ball's lower half
    assert top.volume == pytest.approx(2 / 3 * math.pi * 1000, rel=0.05)
    shell, = R.shapes(DECK, ["#1 -2"])                     # the box but not the ball
    assert shell.volume == pytest.approx(40 ** 3 - 4 / 3 * math.pi * 1000, rel=0.05)
    union, = R.shapes(DECK, ["(-1 : -4) -2"])
    assert union.volume == pytest.approx(40 ** 3 / 2 + 2 / 3 * math.pi * 1000, rel=0.05)


def test_what_cant_be_drawn_says_why():
    missing, bad, empty, outside = R.shapes(
        DECK, ["-7 #9", "RCC 0 0 0", "   ", "SPH 500 0 0 1"])
    assert missing.error == "the deck has no surface 7, cell 9"
    assert bad.error and bad.mesh is None
    assert empty.error == "empty"
    assert "nothing of it on the plotter's grid" in outside.error
    broken, = R.shapes("not a deck", ["-1"])
    assert broken.error


def test_shapes_are_kept_per_deck_and_region():
    a, = R.shapes(DECK, ["RPP -2 2 -2 2 -2 2"])
    b, = R.shapes(DECK, ["rpp  -2 2 -2 2 -2 2"])           # spacing and case don't matter
    assert a is b
    c, = R.shapes(DECK + "c changed\n", ["RPP -2 2 -2 2 -2 2"])
    assert c is not a
    assert R.color(0) != R.color(1) and R.color(len(R.COLORS)) == R.color(0)
