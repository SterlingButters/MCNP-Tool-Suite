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


def _xs_rows():
    """An xsdir with H-1 and O-16 at 293.6 / 600 / 900 K and light water's S(α,β) at
    293.6 and 600 K (the temperatures as MCNP's xsdir gives them: kT in MeV)."""
    kt = {k: T.KT(k) for k in (293.6, 600.0, 900.0)}
    rows = ["atomic weight ratios", "    1001 0.999167", "    8016 15.8575", "directory"]
    for za, awr in (("1001", 0.999167), ("8016", 15.8575)):
        for lib, k in (("80c", 293.6), ("81c", 600.0), ("82c", 900.0)):
            rows.append(f" {za}.{lib} {awr} f 0 1 1 100 0 0 {kt[k]:.6E}")
    return rows + [f" lwtr.20t 0.999170 lwtr 0 1 1 100 0 0 {kt[293.6]:.6E}",
                   f" lwtr.22t 0.999170 lwtr 0 1 1 100 0 0 {kt[600.0]:.6E}", ""]


def _xs():
    from mcnp_suite.nucdata import xsdir
    return xsdir.Xsdir("\n".join(_xs_rows()))


def test_temperatures_and_thermal_tables_from_the_xsdir():
    xs = _xs()
    assert T.temps_for(1001, "80c", xs) == pytest.approx({"80c": 293.6, "81c": 600.0,
                                                          "82c": 900.0}, rel=1e-4)
    assert T.temps_for(1001, "zz", xs) == {}
    out, n = T.ensure(DECK, 2, 450.0, xs)                  # water at 450 K
    comp = {c["target"] + "." + c["suffix"] for mm in deck.parse(out)["materials"]
            if mm["id"] == n for c in mm["components"]}
    assert {"1001.80c", "1001.81c", "8016.80c", "8016.81c"} <= comp
    mt = [ln for ln in out.splitlines() if ln.lower().startswith(f"mt{n} ")]
    assert mt and "lwtr.20t" in mt[0] and "lwtr.22t" in mt[0]
    mt0 = [ln for ln in out.splitlines() if ln.lower().startswith("mt0")]
    assert mt0 and "lwtr.20t 1001.80c" in mt0[0] and "lwtr.22t 1001.81c" in mt0[0]
    # the same again: MT0's pairs aren't written twice
    again, _ = T.ensure(out, 2, 450.0, xs)
    assert again.lower().count("lwtr.22t 1001.81c") == 1


def test_without_an_xsdir_the_base_thermal_table_is_kept_and_said():
    items, pairs, notes = T._sab(["lwtr.20t"], 450.0, None)
    assert items == ["lwtr.20t"] and pairs == [] and "no xsdir" in notes[0]
    one = T._sab(["poly.20t"], 450.0, _xs())
    assert one[0] == ["poly.20t"] and "one temperature only" in one[2][0]


def test_the_loaded_xsdir_is_used_when_none_is_given(tmp_path):
    """Materials › Nuclear data's xsdir (``use_xsdir``) is what ``ensure`` looks the
    temperatures and the S(α,β) tables up in; a missing one is as none."""
    p = tmp_path / "xsdir"
    p.write_text("\n".join(_xs_rows()))
    T.use_xsdir(str(p))
    try:
        out, _ = T.ensure(DECK, 2, 450.0)
        assert "lwtr.22t" in out and "mt0" in out.lower()
    finally:
        T.use_xsdir(None)
    out, _ = T.ensure(DECK, 2, 450.0)
    assert "lwtr.22t" not in out and "mt0" not in out.lower()
    T.use_xsdir(str(tmp_path / "missing"))
    try:
        assert T.ensure(DECK, 2, 450.0)[0] == out
    finally:
        T.use_xsdir(None)
