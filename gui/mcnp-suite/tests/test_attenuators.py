"""Attenuator sets: the library item, the FM card (alone and with a multiplier), the
layers' materials found in the deck or added from the material library, the checker."""
import re

import pytest

from mcnp_suite import deck, library
from mcnp_suite.materials import matdb
from mcnp_suite.tallies import attenuators as A
from mcnp_suite.tallies import tallycheck, tallyrows

DECK = """attenuators
1 1 -1.0 -1 imp:n=1
2 0 1 imp:n=0

1 so 10

mode n
sdef erg=1
m1 1001 2 8016 1
F4:n 1
F5:n 0 0 20 0.5
F6:n 1
nps 100
"""


@pytest.fixture(autouse=True)
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("MCNP_SUITE_LIBRARY", str(tmp_path))
    library.clear_cache()
    yield
    library.clear_cache()


def lead():
    return next(m for m in matdb.materials() if m["name"] == "Lead")


def poly():
    return next(m for m in matdb.materials() if m["name"].startswith("Polyethylene"))


def shield(name="Pb + poly"):
    return library.save_attenuator({"name": name, "layers": [
        {"material": lead()["id"], "thickness": 0.5, "density": lead()["density"]},
        {"material": poly()["id"], "thickness": 2.0, "density": 0.93}]})


def apply(text, n, action, material="cell"):
    from mcnp_suite.tallies import edit
    model = deck.parse(text)
    key = next(t["key"] for t in model["tallies"] if t["id"] == n)
    return edit.apply_action(text, model, [key], action, material)


def fm_line(text, n):
    m = re.search(rf"^FM{n}\b.*(?:\n {{5,}}.*)*", text, re.M | re.I)
    return m.group(0) if m else None


def fm_tokens(text, n):
    t = next(t for t in deck.parse(text)["tallies"] if t["id"] == n)
    return t["slots"]["FM"].get("tokens", [])


def test_library_item_and_tokens():
    name = shield()
    item = library.attenuators()[name]
    assert A.tokens(item, [3, 4]) == ["1", "-1", "3", f"{-0.5 * lead()['density']:.6g}",
                                      "4", "-1.86"]
    assert A.areal_density(item) == pytest.approx(0.5 * lead()["density"] + 1.86)
    assert "m1 = Lead" in A.card_preview(item)
    with pytest.raises(ValueError):
        library.save_attenuator({"name": "x", "layers": []})
    with pytest.raises(ValueError):
        library.save_attenuator({"name": "x", "layers": [
            {"material": lead()["id"], "thickness": 0, "density": 11.35}]})


def test_split_and_compose():
    for fm in (["1", "-1", "3", "-2.5"], ["-1", "2", "102"], ["1"],
               ["-1", "2", "(102)", "(16)", "T"]):
        m, a = A.split_fm(fm)
        assert A.compose_fm(m, a) == fm
    assert A.compose_fm(["-1", "2", "102"], ["1", "-1", "3", "-2.5"]) == \
        ["((-1", "2", "102)", "(1", "-1", "3", "-2.5))"]
    assert A.split_fm(["((-1", "2", "102)", "(1", "-1", "3", "-2.5))"]) == \
        (["-1", "2", "102"], ["1", "-1", "3", "-2.5"])
    p = tallycheck.parse_fm(A.compose_fm(["-1", "1", "102"], ["1", "-1", "3", "-2.5"]))
    assert not p["error"] and p["bins"][0]["attenuated"]
    with pytest.raises(ValueError):
        A.split_fm(["(1", "-1", "3", "-2)", "(2", "-1", "3", "-2)"])


def test_apply_adds_the_materials_once_and_keeps_the_multiplier():
    name = shield()
    text, msg = apply(DECK, 5, f"attenuator:{name}")
    assert "added M2, M3" in msg
    assert re.search(r"^M2\b.*\$ Lead", text, re.M | re.I)
    assert fm_tokens(text, 5) == A.tokens(library.attenuators()[name], [2, 3])
    assert "att=" + name in fm_line(text, 5)
    row = next(t for t in deck.parse(text)["tallies"] if t["id"] == 5)
    assert tallyrows.cell_values(row)["attenuator"] == name
    assert tallyrows.cell_values(row)["multiplier"] == tallyrows.NONE
    # again on F4: the deck's M2 / M3 are used, nothing added
    text, msg = apply(text, 4, f"attenuator:{name}")
    assert "added" not in msg and len(deck.parse(text)["materials"]) == 3
    # a multiplier on F4 too: ((mult) (att)), both named; removing one keeps the other
    text, _ = apply(text, 4, "multiplier:Rate (n,gamma) capture")
    toks = fm_tokens(text, 4)
    assert toks[0].startswith("((") and toks[-1].endswith("))")
    row = next(t for t in deck.parse(text)["tallies"] if t["id"] == 4)
    v = tallyrows.cell_values(row)
    assert v["multiplier"] == "Rate (n,gamma) capture" and v["attenuator"] == name
    assert tallycheck.evaluate(row, deck.parse(text))["level"] != "error"
    no_att, _ = apply(text, 4, "remove:ATT")
    assert fm_tokens(no_att, 4) == ["-1", "1", "102"]
    no_mult, _ = apply(text, 4, "remove:FM")
    assert fm_tokens(no_mult, 4) == A.tokens(
        library.attenuators()[name], [2, 3])
    assert "fm=" not in fm_line(no_mult, 4) and "att=" in fm_line(no_mult, 4)


def test_the_checker():
    name = shield()
    model = deck.parse(DECK)
    f6 = next(t for t in model["tallies"] if t["id"] == 6)
    hyp, _ = tallycheck.with_action(f6, f"attenuator:{name}", model, "cell")
    issues = tallycheck.evaluate(hyp, model)["issues"]
    assert any(lvl == "error" and "F6" in why for lvl, why in issues)          # §5.9.7
    f5 = next(t for t in model["tallies"] if t["id"] == 5)
    hyp, _ = tallycheck.with_action(f5, f"attenuator:{name}", model, "cell")
    res = tallycheck.evaluate(hyp, model)
    assert res["level"] != "error"                       # materials to be added: not missing
    assert any("thin" in why for _, why in res["issues"])
    opts = [v for v, _a, _l in tallyrows.choices(f5, "attenuator", model)]
    assert name in opts
