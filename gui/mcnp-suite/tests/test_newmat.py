"""New materials from nuclides (decayed), the chart of nuclides, and the decay source made
from a library material."""
import math

import pytest

from mcnp_suite.materials import matdb, nuclide_chart
from mcnp_suite.tabs import source_decay


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("MCNP_SUITE_LIBRARY", str(tmp_path))
    matdb.clear_cache()
    yield tmp_path
    matdb.clear_cache()


def test_chart_cells_and_lookup():
    assert nuclide_chart.at(27, 33) == "Co-60"
    assert nuclide_chart.at(26, 30) == "Fe-56"
    co = next(c for c in nuclide_chart.cells() if c["name"] == "Co-60")
    assert co["mode"] == "β⁻" and math.isfinite(co["hl"])
    fe = next(c for c in nuclide_chart.cells() if c["name"] == "Fe-56")
    assert fe["mode"] == "stable" and fe["abundance"] > 0.9
    tc = next(c for c in nuclide_chart.cells() if c["name"] == "Tc-99")
    assert "Tc-99m" in tc["isomers"]
    xr, yr = nuclide_chart.window(27, 33)
    assert xr[0] < 33 < xr[1] and yr[0] < 27 < yr[1]
    fig = nuclide_chart.figure("mode", xr, yr, ["Co-60"])
    assert fig["data"][0]["texttemplate"] and len(fig["layout"]["shapes"]) == 1
    assert "" in fig["data"][0]["text"][0]                 # empty squares say nothing
    assert "texttemplate" not in nuclide_chart.figure("half-life")["data"][0]


def test_zaids_and_decayed_composition():
    assert matdb.zaid_of("Co-60") == 27060 and matdb.zaid_of("Tc-99m") == 43499
    rows = matdb.decay_composition([("Co-60", 1)], "a", 5.2714 * 365.25 * 86400)
    a = {r["zaid"]: r["a"] for r in rows}
    assert a[27060] == pytest.approx(0.5, rel=2e-3) and a[28060] == pytest.approx(0.5, rel=2e-3)
    with pytest.raises(ValueError):
        matdb.decay_composition([], "a", 0)


def test_create_and_specific_activity(lib):
    mid = matdb.create("slurry 10days", 1.2, [("Co-60", 0.2), ("Fe-56", 0.8)], "a",
                       10 * 86400, "10 d")
    m = matdb.get(mid)
    assert m["decay"]["label"] == "10 d" and m["density"] == 1.2
    # Co-60: λ N_A × 0.2 / (0.2·60 + 0.8·56) per gram, a little less after 10 days
    expect = math.log(2) / (5.2714 * 365.25 * 86400) * 6.022e23 * 0.2 / 56.8
    assert matdb.specific_activity(m) == pytest.approx(expect, rel=0.01)
    assert matdb.specific_activity(matdb.get(next(
        x["id"] for x in matdb.materials() if x["name"].lower().startswith("water")))) == 0
    with pytest.raises(ValueError):
        matdb.create("slurry 10days", 1.2, [("Co-60", 1)])         # the name is taken


def test_decay_source_from_a_library_material(lib):
    mid = matdb.create("hot", 2.0, [("Cs-137", 1)])
    deck = "t\n1 1 -1 -1 imp:p=1\n2 0 1 imp:p=0\n\n1 so 5\n\nm1 1001 1\nsdef pos=1 2 3\n"
    atoms, em, note, _ = source_decay.compute("material", [], deck, 1, 100.0, 0, "d", ["p"], 0,
                                             {"mid": mid, "mass": 0.5})
    assert note == "hot, 0.5 g"
    n = sum(atoms.values())
    assert n == pytest.approx(0.5 / 136.907 * 6.02214076e23, rel=1e-3)
    new = source_decay._write("material", [], deck, 1, 100.0, 0, "d", ["p"], 0, ["on"],
                              mat={"mid": mid, "mass": 0.5})
    sdef = next(ln for ln in new.splitlines() if ln.upper().startswith("SDEF"))
    assert "POS=1 2 3" in sdef.upper() and "PAR=P" in sdef.upper() and "WGT=" in sdef.upper()
    with pytest.raises(ValueError, match="mass"):
        source_decay.compute("material", [], deck, 1, 100.0, 0, "d", ["p"], 0,
                            {"mid": mid, "mass": 0})


def test_chart_goes_past_fermium_without_decay_data():
    """Past fermium the chart has AME2020's nuclides, greyed: no decay data, so a material
    keeps them as given."""
    from mcnp_suite.materials import matdb, nuclide_chart
    cs = {c["name"]: c for c in nuclide_chart.cells()}
    assert max(c["Z"] for c in cs.values()) == 118 and cs["Og-294"]["mode"] == "no data"
    assert cs["Fm-257"]["mode"] != "no data" and nuclide_chart.no_data("Rf-261")
    assert not nuclide_chart.no_data("Co-60")
    fig = nuclide_chart.figure("mode")
    assert "no data" in [t.get("name") for t in fig["data"]]
    hl = nuclide_chart.figure("half-life")
    assert len(hl["data"]) == 3                       # values, stable, no data
    comp = matdb.decay_composition([("Rf-261", 1.0), ("Co-60", 1.0)], "a", 864000)
    rf = next(r for r in comp if r["zaid"] == 104261)
    assert abs(rf["a"] - 0.5) < 1e-9                  # kept as given
