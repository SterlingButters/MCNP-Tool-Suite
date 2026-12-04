"""Decay sources: data, Bateman ageing, emissions against reference values, MCNP cards."""

import re

import pytest

from mcnp_suite import deck
from mcnp_suite.source import decay

DECK = """decay test
1 1 -7.8 -1 imp:n,p=1 vol=4188.79
2 0 1 -2 imp:n,p=1
3 0 2 imp:n,p=0

1 so 10
2 so 50

mode n p
m1 26000 -0.98 27059 -0.0199 27060 -0.0001
sdef pos=0 0 0 erg=d1 par=p
si1 l 1.0
sp1 1
F4:p 1
nps 1e6
"""


def test_names():
    assert decay.nuclide("Co60") == "Co-60"
    assert decay.nuclide("pa234m") == "Pa-234m"
    assert decay.nuclide(95242) == "Am-242m"          # MCNP's Am-242 swap
    assert decay.nuclide(95642) == "Am-242"
    assert decay.nuclide(1043099) == "Tc-99m"         # SZAID
    assert len(decay.names()) > 1900


def test_co60_and_cs137():
    n = decay.atoms_from(1.0, "Ci", "Co-60")
    em = decay.emissions({"Co-60": n}, ("p",))
    assert em["p"].rate / 3.7e10 == pytest.approx(1.9986, abs=1e-3)
    # Cs-137 alone emits (almost) no 662 keV: it comes from Ba-137m, grown in by ageing
    n = decay.atoms_from(1.0, "Bq", "Cs-137")
    fresh = decay.emissions({"Cs-137": n}, ("p",))
    assert fresh.get("p") is None or max(fresh["p"].lines.values()) < 1e-4
    aged = decay.age({"Cs-137": n}, 86400)
    em = decay.emissions(aged, ("p",))
    assert em["p"].lines[max(em["p"].lines, key=em["p"].lines.get)] == pytest.approx(0.850, abs=0.003)


def test_spontaneous_fission_uses_mcnp_data():
    n = decay.atoms_from(1e-6, "g", "Cf-252")
    em = decay.emissions({"Cf-252": n}, ("n",))
    assert em["n"].rate == pytest.approx(2.34e6, rel=1e-3)          # MCNP Listing 5.29
    a, b, rate, nuc = em["n"].watt[0]
    assert (a, b, nuc) == (1.18, 1.03419, "Cf-252")


def test_bateman_secular_equilibrium():
    U = {"U-238": decay.atoms_from(1000.0, "g", "U-238")}
    aged = decay.age(U, 365.25 * 86400)
    acts = decay.activities(aged)
    # Th-234 and Pa-234m reach U-238's activity within a year (24 d, 1.2 min half-lives)
    assert acts["Th-234"] == pytest.approx(acts["U-238"], rel=1e-3)
    assert acts["Pa-234m"] == pytest.approx(acts["U-238"] * 0.9984, rel=2e-3)
    # U-238 itself has not decayed measurably
    assert aged["U-238"] == pytest.approx(U["U-238"], rel=1e-9)


def test_beta_shapes_mean_energy():
    for n in ("Co-60", "Sr-90", "P-32", "H-3"):            # allowed / near-allowed shapes
        calc, data = decay.mean_beta_energy(n)
        assert calc == pytest.approx(data, rel=0.02), n


def test_material_atoms_natural_iron_and_weight_fractions():
    atoms = decay.material_atoms(DECK, 1, -7.8, 1.0)
    mass = sum(N * decay.mass_u(n) for n, N in atoms.items()) / decay.N_A
    assert mass == pytest.approx(7.8, rel=1e-6)                    # density × volume
    fe = sum(N for n, N in atoms.items() if n.startswith("Fe-"))
    co60_g = atoms["Co-60"] * decay.mass_u("Co-60") / decay.N_A
    assert co60_g == pytest.approx(7.8e-4, rel=1e-3)              # weight fraction kept
    assert atoms["Fe-56"] / fe == pytest.approx(0.91754, rel=1e-3)  # IUPAC abundance


def test_cards_and_replacement():
    atoms = decay.material_atoms(DECK, 1, -7.8, 4188.79)
    em = decay.emissions(atoms, ("p", "e"), min_rate_fraction=1e-6)
    new = decay.write_source(DECK, em, ["cell 1 · 4188.79 cm³"])
    assert all(ln.isascii() for ln in new.splitlines())
    assert "si1 l 1.0" not in new and "sp1 1" not in new             # old distributions gone
    assert new.count("SDEF") == 1 and "sdef pos" not in new
    sdef = next(ln for ln in new.splitlines() if ln.startswith("SDEF"))
    assert "PAR=D" in sdef and "ERG=FPAR=D" in sdef
    assert "POS=0 0 0" in sdef and "WGT" not in sdef                   # where: as it was
    assert [t["tally"] for t in deck.parse(new)["tallies"]] == ["F4:p"]
    # writing again replaces our own block instead of stacking a second one
    again = decay.write_source(new, em, ["again"])
    assert again.count("decay source (written by the MCNP suite)") == 1
    assert again.count("SDEF") == 1


def test_cell_geometry_estimate():
    g = decay.cell_geometry(DECK, 1)
    if g is None:
        pytest.skip("mcnpviz not available")
    box, vol = g
    assert vol == pytest.approx(4188.79, rel=0.03)
    assert all(lo < -10 and hi > 10 for lo, hi in box)


def test_age_runs_on_the_bateman_package():
    import sys
    decay.age({"Cs-137": 1e20}, 3600.0)
    assert "bateman" in sys.modules                       # the user's solver, not a copy
    out = decay.age({"Cs-137": 1e20}, 3600.0)
    # Ba-137m (2.55 min) in secular equilibrium after an hour: λN equal, 94.4 % branch
    ratio = decay.activities(out)["Ba-137m"] / decay.activities(out)["Cs-137"]
    assert abs(ratio - 0.944) < 0.01


def test_histogram_keeps_the_rates_and_writes_si_h():
    """The histogram is on a binning of the modifier library (its upper bounds, as on an
    E card): nothing lost, the empty bins at both ends left out."""
    from mcnp_suite import library
    atoms = {n: decay.atoms_from(1e6, "Bq", n) for n in ("Co-60", "Cs-137")}
    em = decay.emissions(atoms, ("p", "e"), min_rate_fraction=1e-6)
    log = {"name": "40 log", "bounds": library.generate_bounds("energy", "log", 1e-3, 3, 40)}
    lin = {"name": "30 lin", "bounds": library.generate_bounds("energy", "linear", 0.1, 3, 30)}
    for p, e in em.items():
        for b in (log, lin):
            edges, rates = decay.binned(e, b)
            assert len(edges) == len(rates) + 1 and len(rates) <= len(b["bounds"]) + 1
            assert all(y > x for x, y in zip(edges, edges[1:]))
            assert rates.sum() == pytest.approx(e.rate, rel=1e-9)   # nothing lost
            assert rates[0] > 0 and rates[-1] > 0                   # (trimmed)
            assert edges[0] <= min(e.lines) and edges[-1] >= max(e.lines)
    one = decay.Emission("p")
    one.add_line(1.0, 5.0)
    edges, rates = decay.binned(one, {"name": "d", "bounds": [0.5, 2.0, 5.0]})
    assert list(edges) == [0.5, 2.0] and list(rates) == [5.0]
    hi = decay.Emission("p")
    hi.add_line(8.0, 1.0)
    hi.add_line(1.0, 3.0)
    assert decay.above(hi, {"name": "d", "bounds": [0.5, 2.0, 5.0]}) == 0.25
    edges, rates = decay.binned(hi, {"name": "d", "bounds": [0.5, 2.0, 5.0]})
    assert list(rates) == [3.0, 1.0]                     # 8 MeV: in the last bin
    with pytest.raises(ValueError, match="binning"):
        decay.write_source(DECK, em, ["t"], spectrum="histogram")
    text = decay.write_source(DECK, em, ["t"], spectrum="histogram", binning=log)
    lines = text.splitlines()
    par = "SI" + re.search(r"PAR=D(\d+)", text).group(1)
    assert "-bin histogram (40 log)" in text and not any(
        ln.split()[1:2] == ["L"] and ln.startswith("SI") and ln.split()[0] != par
        for ln in lines)                                   # no line lists: only PAR's
    his = re.findall(r"^SI(\d+) H\b", text, re.M)
    assert len(his) == 2                                   # one histogram per particle
    lines_mode = decay.write_source(DECK, em, ["t"])
    assert len(re.findall(r"^SI\d+ L\b", lines_mode, re.M)) == 3   # PAR + 2


def test_inventory_at_any_time_with_who_emits_what():
    """The Bateman tab's solve: the state at any time in it, the series, the photon
    emitters in a window with the starting nuclides they came from, and the flows."""
    from mcnp_suite.source import inventory as inv
    Y = decay.YEAR
    sol = inv.solve({"Co-60": 1e20, "Cs-137": 1e20}, [inv.Step("decay", 10 * Y)])
    assert inv.solve({"Cs-137": 1e20, "Co-60": 1e20}, [inv.Step("decay", 10 * Y)]) is sol
    at = sol.atoms_at(decay.half_life("Co-60"))
    assert at["Co-60"] == pytest.approx(0.5e20, rel=1e-6)
    times, series = sol.series("activity")
    assert times[0] == 0 and times[-1] == pytest.approx(10 * Y)
    assert series["Co-60"][0] == pytest.approx(1e20 * decay.decay_constant("Co-60"))
    with pytest.raises(ValueError, match="between 0 and the end"):
        sol.atoms_at(11 * Y)
    # 0.6–0.7 MeV: Cs-137's 662 keV line, emitted by Ba-137m, which came from Cs-137
    rows, total = inv.contributors(sol, Y, "p", 0.6, 0.7)
    assert rows[0]["nuclide"] == "Ba-137m" and rows[0]["from"] == "Cs-137 100%"
    assert rows[0]["share"] == pytest.approx(1.0, abs=1e-6)
    cs = sol.atoms_at(Y)["Cs-137"] * decay.decay_constant("Cs-137")
    assert total == pytest.approx(cs * 0.851, rel=0.01)
    # above 1 MeV: Co-60's two lines
    rows, total = inv.contributors(sol, Y, "p", 1.0)
    assert [r["nuclide"] for r in rows] == ["Co-60"]
    fig = inv.sankey(sol, Y)
    assert {"Co-60", "Ni-60", "Ba-137m"} <= set(fig.data[0].node.label)
    assert inv.sankey(sol, 0) is None
    parts = dict(inv.material_parts(sol.atoms_at(Y)))
    assert sum(parts.values()) == pytest.approx(1.0) and parts["Ni-60"] > 0
