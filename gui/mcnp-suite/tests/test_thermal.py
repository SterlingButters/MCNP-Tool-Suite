"""S(α,β) tables (nucdata.thermal): which nuclide a table binds, what a composition looks
like, and the MT card the Materials tab suggests and writes."""
from mcnp_suite import deck
from mcnp_suite.deck import cardio
from mcnp_suite.nucdata import thermal, xsdir
from mcnp_suite.tabs import materials as M

T = "2.530100E-08"
XS = xsdir.Xsdir("\n".join([
    "atomic weight ratios", "    1001 0.999167", "directory",
    f" lwtr.20t 0.999170 lwtr 0 1 1 100 0 0 {T}",
    " lwtr.22t 0.999170 lwtr 0 1 1 100 0 0 5.1704E-08",         # 600 K
    f" h-h2o.40t 0.999170 hh2o 0 1 1 100 0 0 {T}",
    f" poly.20t 0.999170 poly 0 1 1 100 0 0 {T}",
    f" grph.20t 11.8969 grph 0 1 1 100 0 0 {T}",
    f" hwtr.20t 1.9968 hwtr 0 1 1 100 0 0 {T}",
    f" h-zrh.40t 0.999170 hzrh 0 1 1 100 0 0 {T}",
    f" zr-zrh.40t 90.4 zrzrh 0 1 1 100 0 0 {T}",
    f" o-uo2.40t 15.86 ouo2 0 1 1 100 0 0 {T}",
    f" u-uo2.40t 236.0 uuo2 0 1 1 100 0 0 {T}",
    f" 1001.80c 0.999167 h1 0 1 1 100 0 0 {T}", ""]))


def names(ts):
    return [t.name for t in ts]


def test_bound_nuclides():
    assert thermal.bound("lwtr.20t") == 1001 and thermal.bound("h-h2o.40t") == 1001
    assert thermal.bound("hwtr.20t") == 1002 and thermal.bound("grph.20t") == 6000
    assert thermal.bound("zr-zrh.40t") == 40000 and thermal.bound("u-uo2.40t") == 92238
    assert thermal.bound("xyz.10t") is None
    assert names(thermal.tables(XS))[0] == "lwtr.20t" and "1001.80c" not in names(thermal.tables(XS))


def test_chemistry():
    assert thermal.chemistry([1001, 8016]) == ["water"]
    assert thermal.chemistry([1001, 6000]) == ["polyethylene"]
    assert thermal.chemistry([1001, 40090, 40091]) == ["zirconium hydride"]
    assert thermal.chemistry([1002, 8016]) == ["heavy water"]
    assert thermal.chemistry([6012]) == ["graphite"]
    assert thermal.chemistry([92235, 92238, 8016]) == ["uranium dioxide"]
    assert thermal.chemistry([26056]) == []


def test_suggestions():
    sug, usable, note = thermal.for_material([1001, 8016], XS)
    assert names(sug) == ["lwtr.20t"]                       # one per bound nuclide, ~293.6 K
    assert {"lwtr.22t", "h-h2o.40t", "poly.20t", "h-zrh.40t"} <= set(names(usable))
    assert "grph.20t" not in names(usable) and "water" in note
    sug, _, _ = thermal.for_material([1001, 40000], XS)
    assert names(sug) == ["h-zrh.40t", "zr-zrh.40t"]
    sug, _, _ = thermal.for_material([92235, 92238, 8016], XS)
    assert names(sug) == ["o-uo2.40t", "u-uo2.40t"]
    sug, _, note = thermal.for_material([4009], XS)
    assert sug == [] and "no table" in note
    assert thermal.for_material([26056], XS) == ([], [], "")


DECK = """t
1 1 -1.0 -1 imp:n=1
2 2 -1.7 -2 1 imp:n=1
3 0 2 imp:n=0

1 so 1
2 so 2

m1 1001.80c 2 8016.80c 1
m2 6000.80c 1
nps 10
"""


def test_mt_card_written_and_listed():
    out = M.thermal_write(["lwtr.20t"], 1, DECK)
    assert cardio.get(out["text"], "MT1") == ["lwtr.20t"] and out["message"] == "MT1 lwtr.20t"
    lines = out["text"].splitlines()
    assert lines.index("MT1 lwtr.20t") == lines.index("m1 1001.80c 2 8016.80c 1") + 1
    mats = deck.parse(out["text"])["materials"]
    assert [M._material_row(m, out["text"])["sab"] for m in mats] == ["lwtr.20t", ""]
    assert cardio.get(M.thermal_write([], 1, out["text"])["text"], "MT1") is None
    try:
        M.thermal_write(["lwtr.20t"], 1, out["text"])          # already on the card
        raise AssertionError("expected PreventUpdate")
    except M.PreventUpdate:
        pass
