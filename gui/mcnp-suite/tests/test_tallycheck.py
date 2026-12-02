import pytest

from mcnp_suite import deck, library
from mcnp_suite.tallies import tallycheck as TC
from mcnp_suite.tallies.units import parse as parse_units


@pytest.fixture(autouse=True)
def user_lib(tmp_path, monkeypatch):
    monkeypatch.setenv("MCNP_SUITE_LIBRARY", str(tmp_path))
    library.clear_cache()
    library.save_response({"name": "H10 photon", "units": "pSv·cm²", "particle": "p",
                           "energy": [0.01, 1.0], "values": [0.07, 4.5]})
    yield
    library.clear_cache()


DECK = """t
1 1 -1.0 -1 imp:n,p=1
2 2 -7.8 1 -2 imp:n,p=1
3 0 2 imp:n,p=0

1 so 1
2 so 2

mode n p
m1 1001 2 8016 1
m2 26000 1
F4:n 1
F14:p 1
F24:n 1 2
F2:n 1
F1:p 1
F6:p 1
*F8:p 1
nps 10
"""


def rows(text=DECK):
    m = deck.parse(text)
    return m, {r["id"]: r for r in m["tallies"]}


def apply(model, tally, action, material="cell"):
    t, err = TC.with_action(tally, action, model, material)
    assert err is None, err
    return TC.evaluate(t, model)


def levels(res):
    return [lvl for lvl, _ in res["issues"]]


def test_base_units():
    m, t = rows()
    assert TC.evaluate(t[4], m)["units"] == "1/cm²"
    assert TC.evaluate(t[1], m)["units"] == "particles"
    assert TC.evaluate(t[6], m)["units"] == "MeV/g"
    assert TC.evaluate(t[8], m)["units"] == "MeV"
    assert "per source particle" in TC.evaluate(t[4], m)["derivation"]


def test_fission_neutron_production_rate_density():
    m, t = rows()
    r = apply(m, t[4], "multiplier:Fission neutron production (n)")
    assert r["units"] == "1/cm³" and r["level"] == "ok"
    assert "N atom density [1/(b·cm)]" in r["derivation"] and "ν(-7) [–]" in r["derivation"]


def test_dose_response_and_star_warning():
    m, t = rows()
    assert apply(m, t[14], "response:H10 photon")["units"] == "pSv"
    starred, _ = TC.with_action(t[14], "star:on", m, None)
    r = apply(m, starred, "response:H10 photon")
    assert r["units"] == "MeV·pSv" and "warn" in levels(r)          # fluence-to-dose wants F


def test_particle_mismatch_errors():
    m, t = rows()
    assert apply(m, t[4], "response:H10 photon")["level"] == "error"            # γ response, n tally
    assert apply(m, t[14], "multiplier:Rate fission (n)")["level"] == "error"


def test_cosine_bins_only_on_surface_tallies():
    m, t = rows()
    assert apply(m, t[4], "binning:Cosine 10 equal")["level"] == "error"
    assert apply(m, t[1], "binning:Cosine 10 equal")["level"] == "ok"


def test_cell_material_resolution():
    m, t = rows()
    _, err = TC.with_action(t[24], "multiplier:Rate total (n)", m, "cell")
    assert "different materials" in err
    _, err = TC.with_action(t[2], "multiplier:Rate total (n)", m, "cell")
    assert "no cell material" in err
    r = apply(m, t[2], "multiplier:Rate total (n)", material="1")
    assert "warn" in levels(r)                      # negative C only means density on F4


def test_sum_of_unlike_units_rejected():
    with pytest.raises(ValueError, match="different units"):
        library.save_multiplier({"name": "bad", "particle": "n", "reactions": [-6, -8],
                                 "op": "sum", "constant": {"mode": "density", "value": 1}})
    m, t = rows(DECK.replace("F4:n 1", "F4:n 1\nFM4 -1 1 -6:-8"))
    assert TC.evaluate(t[4], m)["level"] == "error"


def test_plain_constant_with_sigma_leaves_barns_and_says_so():
    m, t = rows(DECK.replace("F4:n 1", "F4:n 1\nFM4 1 1 102"))
    r = TC.evaluate(t[4], m)
    assert r["units"] == "b/cm²" and any("barns remain" in msg for _, msg in r["issues"])


def _bins(*tokens):
    p = TC.parse_fm(" ".join(tokens).split())
    assert p["error"] is None, p["error"]
    return p


def test_parse_fm_manual_cases():
    # §5.9.7.3 Example 1: precedence and parentheses
    p = _bins("1 1 2 16 : 17")                      # Case 1: one list, (2·16) + 17
    assert [b["terms"] for b in p["bins"]] == [[(1, [2, 16]), (1, [17])]]
    p = _bins("1 1 2 16 : 2 17")                    # Case 2: one list, 2·(16+17) written out
    assert len(p["bins"]) == 1 and p["bins"][0]["terms"] == [(1, [2, 16]), (1, [2, 17])]
    p = _bins("1 1 2 (16 : 17)")                    # Case 3: two bins
    assert [b["terms"] for b in p["bins"]] == [[(1, [2])], [(1, [16]), (1, [17])]]
    # Example 2: constants only, total flag
    p = _bins("(1) (2) (3) (4) T")
    assert [b["c"] for b in p["bins"]] == [1, 2, 3, 4] and p["total"]
    assert {b["kind"] for b in p["bins"]} == {"constant"}
    # Example 6: Godiva lifetime bins, the last a special multiplier (1/velocity)
    p = _bins("(-1 1 16:17) (-1 1 -2) (-1 1 -6) (1 -2)")
    assert [b["kind"] for b in p["bins"]] == ["reactions"] * 3 + ["special"]
    assert p["bins"][3]["k"] == -2
    # subtraction, attenuators inside a bin set, bad syntax
    assert _bins("1 1 1 # 2")["bins"][0]["terms"] == [(1, [1]), (-1, [2])]
    p = _bins("((1 1 102) (1 1 103) (1 -1 2 0.5))")
    assert len(p["bins"]) == 2 and all(b["attenuated"] for b in p["bins"])
    assert _bins("1 -1 2 0.5")["bins"][0]["kind"] == "attenuator"
    assert _bins("(1 1 (16 : 17))")["bins"][0]["terms"] == [(1, [16]), (1, [17])]
    assert TC.parse_fm("1 1 (16 (17 : 18))".split())["error"]      # parentheses inside a list
    assert TC.parse_fm(["1", "-4", "2"])["error"]


def _fm(text, card, tally="F4:n 1"):
    m, t = rows(DECK.replace("F4:n 1", f"{tally}\n{card}") if tally == "F4:n 1"
                else DECK.replace("nps 10", f"{tally}\n{card}\nnps 10"))
    return m, t


def test_fm_rules_from_the_manual():
    m, t = _fm(DECK, "FM4 (-1 1 16:17) (-1 1 -2) (-1 1 -6) (1 -2)")
    r = TC.evaluate(t[4], m)
    assert r["level"] == "ok" and r["units"] == "1/cm³"
    assert any("sh/cm" in msg for _, msg in r["issues"])                 # bin 4 is flux/velocity
    m, t = _fm(DECK, "FM18 1 1 -1", tally="F18:p 1")
    assert any("disallowed for tally type 8" in msg for _, msg in TC.evaluate(t[18], m)["issues"])
    m, t = _fm(DECK, "FM16 1.602e-8", tally="F16:p 1")
    assert TC.evaluate(t[16], m)["level"] == "ok"                        # constant only: fine
    m, t = _fm(DECK, "FM26 1 1 -4", tally="F26:n 1")
    assert TC.evaluate(t[26], m)["level"] == "error"
    m, t = _fm(DECK, "FM4 -1 0 -6")
    assert any("FMESH" in msg for _, msg in TC.evaluate(t[4], m)["issues"])
    m, t = _fm(DECK, "FM4 -1 1 -10")
    assert TC.evaluate(t[4], m)["level"] == "error"                      # not in Table 5.19
    m, t = _fm(DECK, "FM4 -1 1 -9")
    assert TC.evaluate(t[4], m)["level"] == "ok"                         # ν delayed
    m, t = _fm(DECK, "FM4 -1 1 102001")
    r = TC.evaluate(t[4], m)
    assert r["level"] == "ok" and any("looked up" in msg for _, msg in r["issues"])
    m, t = _fm(DECK, "FM14 -1 1 -5 -6", tally="F14:p 1")                # Example 3
    assert TC.evaluate(t[14], m)["units"] == "MeV/cm³"
    m, t = _fm(DECK, "FM4 -1 1 -6 # -2")
    assert TC.evaluate(t[4], m)["units"] == "1/cm³"
    m, t = _fm(DECK, "FM4 -1 1 -6 : -8")
    assert TC.evaluate(t[4], m)["level"] == "error"                      # b + MeV


def test_tally_type_and_bin_rules():
    m, t = _fm(DECK, "c", tally="F17:p 1")
    assert TC.evaluate(t[17], m)["level"] == "error"                     # F7 is neutron only
    m, t = _fm(DECK, "C2 0 1", tally="c")
    assert "warn" in levels(TC.evaluate(t[2], m))                        # MCNP warns on F2
    m, t = _fm(DECK, "E8 1e-3 1 10", tally="c")
    msgs = [msg for _, msg in TC.evaluate(t[8], m)["issues"]]
    assert any("zero bin and an epsilon bin" in x for x in msgs)
    library.validate_bounds("energy", [0, 1e-5, 1e-3, 1])                # E8 0 1e-5 … is legal
    assert library.bin_tokens({"axis": "cosine", "bounds": [0, 1], "total": True}) == ["0", "1", "T"]
    assert library.bin_tokens({"axis": "energy", "bounds": [1, 2], "total": False}) == ["1", "2", "NT"]
    assert library.bin_tokens({"axis": "time", "bounds": [1], "total": True}) == ["1"]


def test_response_inheritance_and_builtin():
    m, t = _fm(DECK, "DE0 0.01 1\nDF0 1 2", tally="c")
    r = TC.evaluate(t[4], m)
    assert any("DE0/DF0" in msg for _, msg in r["issues"])
    m, t = _fm(DECK, "DF6 IC=99 IU=2 FAC=-3", tally="c")
    assert TC.evaluate(t[6], m)["units"] == "Sv/h"
    m, t = rows()
    starred, _ = TC.with_action(t[14], "star:on", m, None)
    library.save_response({"name": "muen water", "units": "cm²/g", "particle": "p",
                           "energy": [0.01, 1.0], "values": [4.9, 0.031]})
    r = apply(m, starred, "response:muen water")
    assert r["units"] == "MeV/g" and r["level"] == "ok"                  # *F4 × μen/ρ = dose


def test_units_parser():
    assert str(parse_units("pSv·cm²")[0]) == "cm²·pSv"
    assert str(parse_units("rem cm2")[0]) == "cm²·rem"
    assert str(parse_units("Gy/(n/cm2)")[0]) == "Gy·cm²"
    assert parse_units("weird{units}")[1] is False


def test_mismatched_multiplier_units_use_its_own_particle():
    m, t = rows()
    hyp, _ = TC.with_action(t[14], "multiplier:Fission neutron production (n)", m, "1")
    r = TC.evaluate(hyp, m)
    assert r["level"] == "error" and r["units"] == "1/cm³"
    assert any("multiplier is for n" in msg for _, msg in r["issues"])


def test_names_must_be_ascii_and_cards_stay_ascii():
    with pytest.raises(ValueError, match="ASCII"):
        library.save_binning({"name": "décades", "axis": "energy", "bounds": [1.0, 2.0]})
    for kind in ("binning", "multiplier", "response"):
        assert all(n.isascii() for n in library.items(kind)), kind


def test_every_written_card_is_ascii_and_80_columns():
    text = DECK
    for name, b in library.binnings().items():
        letter = library.AXES[b["axis"]][0]
        text = deck.set_tally_card(text, [1], letter, [f"{x:.6g}" for x in b["bounds"]], f"bins={name}")
    for name, m in library.multipliers().items():
        text = deck.set_tally_card(text, [4], "FM", TC.fm_tokens(m, 1), f"fm={name}")
    text = deck.set_response(text, [14], library.responses()["H10 photon"])
    assert all(line.isascii() and len(line) <= 80 for line in text.splitlines())
    f1 = {r["id"]: r for r in deck.parse(text)["tallies"]}[1]      # still parses, names round-trip
    assert f1["energy"] in library.binnings() and f1["cosine"] == "Cosine 10 equal"
