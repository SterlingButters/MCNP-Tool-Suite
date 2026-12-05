"""New materials from nuclides (decayed), the chart of nuclides, and the Bateman tab's
inventories: a library material decayed, kept as a decay source and as a material."""
import math

import pytest

from mcnp_suite.materials import matdb, nuclide_chart
from mcnp_suite.tabs import bateman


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


def test_bateman_from_a_library_material(lib):
    """A mass of a library material (its natural iron kept aside), decayed for 30 y: half
    its Cs-137 left; kept as a decay source (PAR / ERG / WGT on Add to Deck) and as a
    material (the iron back in, Ba-137 grown in)."""
    from mcnp_suite import library
    from mcnp_suite.source import decay
    mid = matdb.create("hot", 2.0, [("Cs-137", 1)])
    m = matdb.get(mid)
    matdb.update(mid, rows=m["rows"] + [{"zaid": 26000, "a": 1.0, "w": 1.0}])
    mat = {"mid": mid, "mass": 0.5}
    atoms, note = bateman._atoms("material", "", None, None, mat)
    assert note == "hot, 0.5 g" and list(atoms) == ["Cs-137"]
    rows = matdb.get(mid)["rows"]
    cs = next(r for r in rows if r["zaid"] == 55137)
    mbar = sum(r["a"] * matdb.mass(r["zaid"]) for r in rows)
    assert atoms["Cs-137"] == pytest.approx(cs["a"] * 0.5 / mbar * 6.02214076e23, rel=1e-6)
    sol, _, _ = bateman.solve("material", "", None, mat, 60, "y")
    t = bateman.at_time(sol, decay.half_life("Cs-137") / decay.YEAR, "y")    # one half-life
    at = sol.atoms_at(t)
    assert at["Cs-137"] == pytest.approx(atoms["Cs-137"] / 2, rel=1e-6)
    with pytest.raises(ValueError, match="between 0 and the end"):
        bateman.at_time(sol, 61, "y")
    comps = bateman.source_components(sol, t, ["p"], 0, "lines", None)
    library.save_decay_source({"name": "hot at 30 y", "decay": {"components": comps,
                                                                "wgt": True, "note": [note]}})
    item = library.items("distribution")["hot at 30 y"]["decay"]
    assert item["wgt"] and item["total"] == pytest.approx(sum(c["rate"] for c in comps))
    deck = "t\n1 1 -1 -1 imp:p=1\n2 0 1 imp:p=0\n\n1 so 5\n\nm1 1001 1\nsdef pos=1 2 3\n"
    new = decay.write_components(deck, item["components"], item["note"], item["wgt"])
    sdef = next(ln for ln in new.splitlines() if ln.upper().startswith("SDEF"))
    assert "POS=1 2 3" in sdef.upper() and "PAR=P" in sdef.upper() and "WGT=" in sdef.upper()
    # the material at At: the iron as it was, Cs-137 halved, Ba-137 grown in
    kept = {n: f * sum(at.values()) for n, f in bateman.inventory.material_parts(at)}
    new_id = matdb.from_inventory("hot 30 y", kept, bateman._inert("material", mat),
                                  sorted(atoms.items()), t, "30.08 y")
    made = {r["zaid"]: r["a"] for r in matdb.get(new_id)["rows"]}
    assert made[26000] == pytest.approx(made[55137] + made[56137], rel=1e-5)
    assert made[56137] == pytest.approx(made[55137], rel=1e-4)
    assert "decayed 30.08 y" in matdb.get(new_id)["source"]
    with pytest.raises(ValueError, match="amount"):
        bateman._atoms("material", "", None, None, {"mid": mid, "mass": 0})
    # an amount as an activity: converted by the material's Bq/g; none for an inert one
    sa = matdb.specific_activity(matdb.get(mid))
    assert bateman.mass_of([2, "Ci"], sa) == {"mass": pytest.approx(2 * 3.7e10 / sa)}
    assert bateman.mass_of([3, "kg"], sa) == {"mass": 3000.0}
    assert "isn't radioactive" in bateman.mass_of([1, "Bq"], 0.0)["why"]


def test_distribution_library_lists_and_adds_a_decay_source(lib):
    from mcnp_suite import library
    from mcnp_suite.source import decay
    from mcnp_suite.tabs import source_distributions as sd
    mid = matdb.create("co", 8.9, [("Co-60", 1)])
    sa = matdb.specific_activity(matdb.get(mid))
    sol, _, _ = bateman.solve("material", "", None, {"mid": mid, **bateman.mass_of(
        [1, "Ci"], sa)}, 1, "y")
    comps = bateman.source_components(sol, 0, ["p"], 0, "lines", None)
    library.save_decay_source({"name": "co", "decay": {"components": comps, "wgt": False,
                                                       "note": ["Co-60 1 Ci"]}})
    row = next(r for r in sd._rows("", 0) if r["id"] == "lib:co")
    assert row["type"] == "decay source · photons · 7.39e+10 /s"       # two per decay
    rows, detail, fig, card = sd._decay_view(sd._decay_of("lib:co"))
    assert [r["particle"] for r in rows] == ["photons"] and "Co-60 1 Ci" in detail
    new = decay.write_components("t\n1 0 -1\n\n1 so 1\n\nsdef\n", comps)
    assert "ERG=D1" in new.upper()


def test_chart_goes_past_the_decay_data():
    """Past roentgenium (ENDF/B-VIII.0's heaviest decay data) the chart has AME2020's
    nuclides, greyed: no decay data, so a material keeps them as given."""
    from mcnp_suite.materials import matdb, nuclide_chart
    cs = {c["name"]: c for c in nuclide_chart.cells()}
    assert max(c["Z"] for c in cs.values()) == 118 and cs["Og-294"]["mode"] == "no data"
    assert cs["Rf-261"]["mode"] != "no data" and nuclide_chart.no_data("Cn-285")
    assert not nuclide_chart.no_data("Co-60")
    fig = nuclide_chart.figure("mode")
    assert "no data" in [t.get("name") for t in fig["data"]]
    hl = nuclide_chart.figure("half-life")
    assert len(hl["data"]) == 3                       # values, stable, no data
    comp = matdb.decay_composition([("Cn-285", 1.0), ("Co-60", 1.0)], "a", 864000)
    rf = next(r for r in comp if r["zaid"] == 112285)
    assert abs(rf["a"] - 0.5) < 1e-9                  # kept as given
