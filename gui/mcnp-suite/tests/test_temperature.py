"""Materials at a temperature (stochastic mixing in √T) and axial zones held at one."""
import math

import pytest

from mcnp_suite import deck
from mcnp_suite.geometry import axial, lattices
from mcnp_suite.materials import temperature as T

DECK = """pins
1 0 -1 imp:n=1
2 0 1 imp:n=0

1 so 100

m1 92235.80c 0.05 92238.80c 0.95 8016.80c 2
m2 1001.80c 2 8016.80c 1
mt2 lwtr.20t
nps 10
"""


def test_weights_split_in_root_t():
    w = dict(T.weights(450.0, {"80c": 293.6, "81c": 600.0, "82c": 900.0}))
    f = (math.sqrt(600) - math.sqrt(450)) / (math.sqrt(600) - math.sqrt(293.6))
    assert w["80c"] == pytest.approx(f) and w["81c"] == pytest.approx(1 - f)
    assert T.weights(900.0, {"81c": 600.0, "82c": 900.0}) == [("82c", 1.0)]
    assert T.weights(5000.0, {"81c": 600.0, "84c": 2500.0}) == [("84c", 1.0)]


def test_material_at_temperature_written_and_pruned():
    out, n = T.ensure(DECK, 1, 450.0)
    assert n == 3 and "c ---- m3: m1 at 450 K" in out
    assert "92235.80c" in out and "92235.81c" in out
    again, n2 = T.ensure(out, 1, 450.0)
    assert n2 == 3 and again == out                       # rewritten in place, same text
    assert T.prune(out) == DECK.rstrip("\n") or "M3" not in T.prune(out)
    assert all(ord(ch) < 128 for ch in out)               # MCNP reads ASCII


def _pin_stack(text):
    text, u = lattices.add_pin(text, "fuel pin", [{"r": 0.4, "name": "fuel"},
                                                 {"r": None, "name": "coolant"}])
    cells = lattices.model(text)["units"][str(u)]["cells"]
    text = deck.edit.set_cell_material(text, cells[0], 1, -10.4)
    text = deck.edit.set_cell_material(text, cells[1], 2, -0.7)
    text, s = axial.add(text, u, "pin by height", 0, 100, 2)
    return text, u, s


def test_zone_temperatures():
    text, u, s = _pin_stack(DECK)
    assert "$ fuel pin: fuel" in text                    # region names on the cells
    assert re.search(r"fill=\d+ u=\d+ imp:n=1 \$ fuel pin, zone 1$", text, re.M)
    text = axial.set_temperatures(text, s, [1, 2], 900.0)
    assert "c      zone 2 at 900 K" in text and "c      zone 3 at 900 K" in text
    assert "tmp=7.7556e-08" in text and "92235.82c" in text
    assert not axial.stale(text, s) and axial.follow(text) == text
    zones = lattices.model(text)["units"][str(s)]["zones"]
    assert [z["T"] for z in zones] == [None, 900.0, 900.0, None]
    # split a hot zone: both halves stay hot; back to as built: the hot copies go
    planes = [z["hi"] for z in zones[:-1]]
    text = axial.set_planes(text, s, planes + [25.0])
    assert [z["T"] for z in lattices.model(text)["units"][str(s)]["zones"]] == \
        [None, 900.0, 900.0, 900.0, None]
    text = axial.set_temperatures(text, s, [1, 2, 3], None)
    assert " at 900 K" not in text and "tmp=" not in text


import re  # noqa: E402
