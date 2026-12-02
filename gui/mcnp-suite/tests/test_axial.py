"""Axial zones: a stack of a unit cut by pz planes, materials / densities swapped per zone
(checked by locating points with the plotter's classifier), copies kept in step with the
base, numbering kept across edits."""
import numpy as np
import pytest

from mcnp_suite import siblings
from mcnp_suite.geometry import axial as X
from mcnp_suite.geometry import lattices as R

DECK = """axial zones
1 0 -1 -2 3 imp:n=1 $ core region
2 0 1:2:-3 imp:n=0

1 cz 100
2 pz 30
3 pz -30

m1 92235 1 $ fuel
m2 40000 1 $ clad
m3 1001 2 8016 1 $ water
m4 92235 1 92238 4 $ low fuel
nps 10
"""
FUEL = [{"r": 0.41, "mat": 1, "rho": -10.4}, {"r": 0.475, "mat": 2, "rho": -6.5},
        {"r": None, "mat": 3, "rho": -1.0}]
TUBE = [{"r": 0.56, "mat": 3, "rho": -1.0}, {"r": 0.6, "mat": 2, "rho": -6.5},
        {"r": None, "mat": 3, "rho": -1.0}]
WATER = (3, -1.0)


def _assembly():
    t, fuel = R.add_pin(DECK, "fuel pin", FUEL)
    t, tube = R.add_pin(t, "guide tube", TUBE)
    t, a = R.add_lattice(t, {"name": "assembly", "lat": 1, "nx": 3, "ny": 3, "pitch": 1.26,
                             "background": fuel, "around": {"mat": 3, "rho": -1.0}})
    return R.place(t, a, {(0, 0): tube}), a, tube


def _stacked():
    t, a, tube = _assembly()
    t, s = X.add(t, a, "assembly by height", -10, 10, 2)    # planes -10, 0, 10: four zones
    return R.fill_cell(t, 1, s), a, s, tube


def _material_at(text):
    """(material, density) of the cell holding each point, as MCNP would find it."""
    siblings.ensure_path()
    from mcnpviz import csg
    clf = csg.Classifier(csg.MCNPModel.from_string(text + "\n"))
    by_id = {c["id"]: c for c in X._deck(text)[1]}

    def at(x, y, z):
        leaf, _, _ = clf.run(np.array([[[x]]]), np.array([[[y]]]), np.array([[[z]]]))
        c = by_id[int(leaf.ravel()[0])]
        return (c["mat"], c["rho"])
    return at


FUEL_XY = (1.26, 0.0)                     # the centre of a fuel pin
WATER_XY = (1.26 + 0.55, 0.0)             # its coolant
TUBE_XY = (0.0, 0.3)                      # inside the guide tube


def test_stack_written_and_recognised():
    t, a, s = _stacked()[:3]
    unit = R.model(t)["units"][str(s)]
    assert unit["kind"] == "stack" and unit["name"] == "assembly by height"
    assert unit["base"] == a and [z["u"] for z in unit["zones"]] == [a] * 4
    assert [(z["lo"], z["hi"]) for z in unit["zones"]] == [(None, -10), (-10, 0), (0, 10),
                                                           (10, None)]
    assert unit["level"] == R.model(t)["units"][str(a)]["level"] + 1
    assert X.base_materials(t, s) == [{"mat": 1, "rho": -10.4, "cells": 1},
                                      {"mat": 2, "rho": -6.5, "cells": 2},
                                      {"mat": 3, "rho": -1.0, "cells": 4}]
    with pytest.raises(ValueError, match="top must be above"):
        X.add(t, a, "x", 5, 5, 2)


def test_swaps_land_in_their_zones():
    t, _, s, tube = _stacked()
    t = X.set_swaps(t, s, [1, 2], {WATER: (3, -0.7)})        # zones 2 and 3: lighter water
    t = X.set_swaps(t, s, [2], {(1, -10.4): (4, -10.2)})     # zone 3: another fuel
    at = _material_at(t)
    assert at(*WATER_XY, -20) == (3, -1.0)                   # zone 1 (below): the base
    assert at(*WATER_XY, -5) == (3, -0.7) and at(*WATER_XY, 5) == (3, -0.7)
    assert at(*WATER_XY, 20) == (3, -1.0)
    assert at(*FUEL_XY, -5) == (1, -10.4) and at(*FUEL_XY, 5) == (4, -10.2)
    assert at(*TUBE_XY, 5) == (3, -0.7)
    m = R.model(t)
    stack = m["units"][str(s)]
    assert [len(z["swaps"]) for z in stack["zones"]] == [0, 1, 2, 0]
    # copies are hidden from the library; the guide tube copy is shared by zones 2 and 3
    copies = {u: x for u, x in m["units"].items() if x.get("copy_of")}
    assert copies and all(x.get("internal") for x in copies.values())
    assert sum(1 for x in copies.values() if x["copy_of"] == tube) == 1
    assert not X.stale(t, s)


def test_numbers_kept_across_edits():
    t, a, s, _ = _stacked()
    t = X.set_swaps(t, s, [2], {(1, -10.4): (4, -10.2)})
    before = R.model(t)["units"][str(s)]["zones"][2]["u"]
    cells_before = {c["id"] for c in X._deck(t)[1] if c["u"] not in (0, a)}
    t2 = X.set_swaps(t, s, [2], {WATER: (3, -0.6)})          # the same zone again
    assert R.model(t2)["units"][str(s)]["zones"][2]["u"] == before
    kept = {c["id"] for c in X._deck(t2)[1] if c["u"] not in (0, a)}
    assert cells_before <= kept
    assert _material_at(t2)(*WATER_XY, 5) == (3, -0.6)
    # taking every swap back leaves the base in the zone, and no copies
    t3 = X.set_swaps(t2, s, [2], {(1, -10.4): None, WATER: None})
    assert R.model(t3)["units"][str(s)]["zones"][2]["u"] == a
    assert "is a copy of" not in t3


def test_planes_split_merge_and_move():
    t, a, s, _ = _stacked()
    t = X.set_swaps(t, s, [2], {WATER: (3, -0.7)})
    t = X.set_planes(t, s, [-10, 0, 5, 10])                  # zone 3 split in two
    zones = R.model(t)["units"][str(s)]["zones"]
    assert len(zones) == 5 and zones[2]["u"] == zones[3]["u"] != a
    assert [len(z["swaps"]) for z in zones] == [0, 0, 1, 1, 0]
    t = X.set_planes(t, s, [-10, 2, 10])                     # moved and merged
    at = _material_at(t)
    assert at(*WATER_XY, 1) == (3, -1.0) and at(*WATER_XY, 3) == (3, -0.7)
    assert "pz 5" not in t and "pz 0" not in t
    with pytest.raises(ValueError, match="same height"):
        X.set_planes(t, s, [1, 1])


def test_copies_follow_the_base():
    t, a, s, tube = _stacked()
    t = X.set_swaps(t, s, [1], {WATER: (3, -0.7)})
    assert not X.stale(t, s)
    t = R.place(t, a, {(1, 1): tube})                        # the base edited
    assert X.stale(t, s)
    t = X.follow(t)
    assert not X.stale(t, s)
    at = _material_at(t)
    assert at(1.26, 1.26 + 0.3, -5)[0] == 3                  # a guide tube now, in zone 2


def test_delete_and_refusals():
    t, a, s, _ = _stacked()
    t = X.set_swaps(t, s, [1], {WATER: (3, -0.7)})
    with pytest.raises(ValueError, match="take it out first"):
        X.delete(t, s)
    t = R.fill_cell(t, 1, a)
    t = X.delete(t, s)
    assert str(s) not in R.model(t)["units"] and "is a copy of" not in t
    assert "axial zones of" not in t and "pz -10" not in t and "pz 10" not in t
    assert R.model(t)["units"][str(a)]["kind"] == "lattice"
    # a hand-written stack (no header): read, but its base isn't known
    hand = DECK.replace("2 0 1:2:-3 imp:n=0", "2 0 1:2:-3 imp:n=0\n"
                        "5 3 -1 -1 u=7 imp:n=1\n6 3 -1 1 u=7 imp:n=1\n"
                        "8 0 -9 fill=7 u=8 imp:n=1\n9 0 9 fill=7 u=8 imp:n=1").replace(
        "3 pz -30", "3 pz -30\n9 pz 0")
    unit = R.model(hand)["units"]["8"]
    assert unit["kind"] == "stack" and unit["base"] is None
    with pytest.raises(ValueError, match="base isn't named"):
        X.set_swaps(hand, 8, [0], {WATER: (3, -0.5)})
    with pytest.raises(ValueError, match="give m3 a density"):
        X.set_swaps(_stacked()[0], s, [0], {WATER: (3, None)})
