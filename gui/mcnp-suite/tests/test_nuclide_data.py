"""One nuclide's data for the Data tab: states (ENDF/B-VIII.0 excitation energies, spins,
parities), decay modes with Q values, reaction Q values and thresholds from AME2020 masses,
isomeric branching and its gaps, fission yields."""
import pytest

from mcnp_suite.nucdata import nuclide_data as ND


def test_states_spins_and_decay_q_values():
    st = ND.states("Am-242m")
    assert [s["name"] for s in st] == ["Am-242", "Am-242m", "Am-242n"]
    assert st[1]["e"] == pytest.approx(48.63) and st[1]["jp"] == "5−"
    assert ND.states("Tc-99")[1]["jp"] == "1/2−" and ND.states("Fe-56")[0]["jp"] == "0+"
    d = ND.decay_modes("Am-242m")
    it = next(m for m in d["modes"] if m["mode"] == "IT")
    assert it["daughter"] == "Am-242" and it["q"] == pytest.approx(0.0486)
    assert ND.decay_modes("Bi-212")["modes"][1]["daughter"] == "Tl-208"     # α
    assert ND.decay_modes("Co-60")["mean"][1] == pytest.approx(2.504, rel=1e-3)


@pytest.mark.parametrize("text,q,th", [
    ("Li-6(n,t)He-4", 4.7835, 0.0), ("U-238(n,γ)", 4.8063, 0.0),
    ("n + Li-6 -> t + He-4", 4.7835, 0.0), ("Fe-56(n,p)", -2.9131, 2.9657),
    ("B-10(n,a)Li-7", 2.7899, 0.0), ("H-2(d,n)He-3", 3.2689, 0.0),
    ("O-16(n,α)", -2.2156, 2.3555)])
def test_q_values_and_thresholds(text, q, th):
    r = ND.reaction(text)
    assert r["q"] == pytest.approx(q, abs=2e-4) and r["threshold"] == pytest.approx(th, abs=2e-4)


def test_reactions_refused_when_they_dont_balance():
    with pytest.raises(ValueError, match="balance"):
        ND.reaction("n + Li-6 -> t + He-3")
    with pytest.raises(ValueError):
        ND.reaction("Xx-6(n,t)")


def test_neutron_reactions_and_isomer_branching():
    rx = {r["mt"]: r for r in ND.neutron_reactions("Am-241")}
    assert rx[102]["product"] == "Am-242" and rx[102]["isomers"] == "ENDF: Am-242, Am-242m"
    assert rx[16]["q"] < 0 and rx[16]["threshold"] > -rx[16]["q"]
    assert ND.branching("Am-241")[102]["to"]["Am-242m"][0] == pytest.approx(0.1)
    gaps = {g["mt"]: g for g in ND.gaps("Ag-109")}
    assert gaps[102]["residual"] == "Ag-110" and gaps[102]["isomers"] == ["Ag-110m"]
    assert "Co-59 (n,γ) → Co-60m" in ND.gap_text(["Co-59"])
    assert ND.gaps("Am-241") == [] or 102 not in {g["mt"] for g in ND.gaps("Am-241")}


def test_fission_yields():
    y = ND.fission_yields("U-235", at=[2e6, 1e8])["sets"]
    assert [s["label"] for s in y] == ["thermal", "500 keV", "14 MeV", "2 MeV (interp.)",
                                       "100 MeV (interp.)"]
    ch = y[0]["chain"]
    assert sum(ch.values()) == pytest.approx(2.0, rel=0.02)              # two fragments
    assert max(ch, key=ch.get) in range(90, 145)
    # 2 MeV: 1.5 / 13.5 of the way from 500 keV to 14 MeV (linear in energy)
    w = 1.5 / 13.5
    cs = lambda k: y[k]["cum"]["Cs-137"]                                 # noqa: E731
    assert cs(3) == pytest.approx((1 - w) * cs(1) + w * cs(2))
    assert cs(4) == cs(2)                                                # held past the end
    assert sum(y[3]["chain"].values()) == pytest.approx(2.0, rel=0.02)
    assert [s["label"] for s in ND.fission_yields("Cf-252")["sets"]] == ["spontaneous"]
    assert ND.fission_yields("Fe-56") is None
