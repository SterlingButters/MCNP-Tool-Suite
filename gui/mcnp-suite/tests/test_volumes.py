"""VOL and AREA (geometry.volumes): read and written in the deck's own form (VOL as a data
card, with NO, or vol= on the cells; AREA in surface order), and the sampled estimate
against exact volumes."""
import math


from mcnp_suite.geometry import volumes as V
from mcnp_suite.tabs import geometry_volumes as G

DECK = """t
1 1 -1 -1 imp:n=1 $ ball
2 0 -2 1 imp:n=1
3 0 2 imp:n=0
4 0 -3 imp:n=1 u=1

1 so 5
2 rpp -10 10 -10 10 -10 10
3 so 1

m1 1001 1
nps 10
"""


def test_estimate_against_exact():
    e = V.estimate(DECK, 400000)
    ball, box = 4 / 3 * math.pi * 125, 8000 - 4 / 3 * math.pi * 125
    v1, s1, r1 = e["cells"][1]
    v2, s2, r2 = e["cells"][2]
    assert abs(v1 - ball) < 4 * s1 and abs(v2 - box) < 4 * s2
    assert not r1 and not r2 and 4 not in e["cells"] and 3 not in e["cells"]
    # a cell running past every surface: its estimate is a lower bound
    open_deck = DECK.replace("2 0 -2 1 imp:n=1", "2 0 1 -4 imp:n=1").replace(
        "3 0 2 imp:n=0", "3 0 4 imp:n=0").replace("3 so 1", "3 so 1\n4 pz 10")
    assert V.estimate(open_deck, 20000)["cells"][2][2]


def test_vol_forms():
    assert V.read_vol(DECK) == ({1: "", 2: "", 3: "", 4: ""}, "", False)
    t = V.set_vol(DECK, {1: "523.6"})                       # neither form yet: vol=
    assert "1 1 -1 -1 imp:n=1 vol=523.6 $ ball" in t.splitlines()
    assert V.read_vol(t)[0][1] == "523.6" and V.read_vol(t)[1] == "cell"
    assert "vol" not in V.set_vol(t, {1: ""}).splitlines()[1].lower()
    d = DECK.replace("nps 10", "nps 10\nvol no 1 2j 4")
    assert V.read_vol(d) == ({1: "1", 2: "", 3: "", 4: "4"}, "data", True)
    assert "VOL NO 1 7 J 4" in V.set_vol(d, {2: "7"}).splitlines()
    assert "VOL NO" in V.set_vol(d, {1: "", 4: ""}).splitlines()
    d2 = DECK.replace("nps 10", "nps 10\nvol 1 3r")
    assert V.read_vol(d2)[0] == {1: "1", 2: "1", 3: "1", 4: "1"}
    assert "vol" not in V.set_vol(d2, {1: "", 2: "", 3: "", 4: ""}).lower()


def test_area():
    a = V.set_area(DECK, {2: "2400"})
    assert "AREA J 2400" in a.splitlines() and V.read_area(a) == {1: "", 2: "2400", 3: ""}
    assert V.set_area(a, {2: ""}) == DECK


def test_rows_compare_vol_and_estimate():
    est = {"key": G.geometry_key(DECK), "n": 1000, "lo": [0] * 3, "hi": [1] * 3,
           "cells": {"1": [520.0, 5.0, False], "2": [7400.0, 10.0, False]}}
    rows, _ = G.rows(V.set_vol(DECK, {1: "523.6", 2: "7000"}), est)
    by = {r["id"]: r for r in rows}
    assert set(by) == {1, 2, 4}                               # not the zero-importance cell
    assert by[1]["flag"] == "ok" and "+0.7%" in by[1]["check"]
    assert by[2]["flag"] == "off" and by[4]["est"] == "in a universe"
    rows, _ = G.rows(DECK.replace("so 5", "so 6"), est)       # geometry changed: no estimate
    assert all(r["est"] == "" for r in rows)
