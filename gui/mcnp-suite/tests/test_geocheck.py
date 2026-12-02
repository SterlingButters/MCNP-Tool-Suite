"""The geometry check (geometry.check): overlaps and gaps found by lines cut at every
surface, however thin, with their cells, universe and an estimate of their volume."""
import math

import pytest

from mcnp_suite.geometry import check as C

GOOD = """good
1 1 -1 -1 imp:n=1 $ ball
2 0 1 -2 imp:n=1
3 0 2 imp:n=0

1 so 5
2 rpp -10 10 -10 10 -10 10

m1 1001 1
nps 10
"""


def test_a_good_deck_is_clean():
    r = C.check(GOOD, lines=300)
    assert r.clean and r.lines == 300 and not r.stopped and r.pieces > 300


def test_thin_overlap_thin_gap_and_a_cell_inside_another():
    deck = """bad
1 1 -1 -1 imp:n=1 $ ball r 5
2 0 4 -2 #5 imp:n=1 $ starts at r 4.999: overlaps the ball by 1e-3
3 0 2 imp:n=0
5 1 -1 -5 imp:n=1 $ a box inside 2 and in the ball? no: beside it
6 1 -1 -6 imp:n=1 $ inside cell 2, which doesn't exclude it

1 so 5
4 so 4.999
2 rpp -10 10 -10 10 -10 10
5 rpp 6 8 -1 1 -1 1
6 rpp -8 -7 -1 1 -1 1

m1 1001 1
nps 10
"""
    r = C.check(deck, lines=1500)
    by = {p.key: p for p in r.problems}
    shell = by[("overlap", 0, (1, 2))]
    true_shell = 4 / 3 * math.pi * (5 ** 3 - 4.999 ** 3)          # ≈ 0.314 cm³
    assert shell.volume == pytest.approx(true_shell, rel=0.35)
    assert shell.thinnest < 0.01 and abs(math.dist(shell.where, (0, 0, 0)) - 4.9995) < 1e-3
    inner = by[("overlap", 0, (2, 6))]
    assert inner.volume == pytest.approx(4.0, rel=0.3)
    assert set(by) == {("overlap", 0, (1, 2)), ("overlap", 0, (2, 6))}, by
    # a gap: the ball made smaller than the hole for it
    gap = deck.replace("4 so 4.999", "4 so 5.002").replace("#5", "#5 #6")
    r = C.check(gap, lines=1500)
    assert [p.key for p in r.problems] == [("gap", 0, ())]
    true_gap = 4 / 3 * math.pi * (5.002 ** 3 - 5 ** 3)
    assert r.problems[0].volume == pytest.approx(true_gap, rel=0.35)


def test_problems_inside_universes_and_lattices():
    deck = """nested
1 0 -1 fill=1 imp:n=1 $ the box holds the lattice
2 0 1 imp:n=0
10 0 -10 11 -12 13 lat=1 u=1 imp:n=1
     fill=-1:1 -1:1 0:0 2 2 2 2 2 2 2 2 2
20 1 -1 -20 u=2 imp:n=1 $ pin
21 0 20.1 u=2 imp:n=1 $ water starts too far out: a gap

1 rpp -1.5 1.5 -1.5 1.5 -5 5
10 px 0.5
11 px -0.5
12 py 0.5
13 py -0.5
20 cz 0.3
20.1 cz 0.31

m1 1001 1
nps 10
"""
    deck = deck.replace("20.1", "22")
    r = C.check(deck, lines=800)
    assert [p.key for p in r.problems] == [("gap", 2, ())]
    p = r.problems[0]
    true = 9 * math.pi * (0.31 ** 2 - 0.3 ** 2) * 10            # nine pins, 10 cm tall
    assert p.volume == pytest.approx(true, rel=0.35)
    # a fill array too small for the box: points outside it
    small = deck.replace("fill=-1:1 -1:1 0:0 2 2 2 2 2 2 2 2 2", "fill=0:0 0:0 0:0 2")
    kinds = {q.kind for q in C.check(small, lines=400).problems}
    assert "lattice" in kinds


def test_budget_and_cancel_stop_with_what_was_found():
    r = C.check(GOOD, lines=5000, cancel=lambda: True)
    assert r.lines == 0 and r.stopped == "stopped"
