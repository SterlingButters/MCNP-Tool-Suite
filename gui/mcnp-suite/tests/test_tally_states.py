"""Tallies kept out of the deck (c ~ comment cards) and FMESH tallies."""
import re

import pytest

from mcnp_suite import deck
from mcnp_suite.tallies import tallycheck, tallyrows

DECK = """kept-out and mesh tallies
1 1 -1.0 -1 imp:n,p=1
2 0 1 imp:n,p=0

1 so 10

mode n p
m1 1001 2 8016 1
F4:p 1
E4 0.1 1 10
F14:n 1
DE14 1 2 $ response=custom
DF14 1 2
E0 0.01 1 20
nps 100
"""


def tallies(text):
    return {t["key"]: t for t in deck.parse(text)["tallies"]}


def test_stash_and_unstash_round_trip():
    out = deck.stash_tallies(DECK, [14])
    assert "c ~ F14:n 1" in out and "c ~ DE14 1 2 $ response=custom" in out
    t = tallies(out)
    assert t[4]["in_deck"] and t[-14]["in_deck"] is False
    assert t[-14]["response"] == "custom" and t[-14]["energy"] == "E0 · 3"   # E0 still applies
    assert deck.next_tally_number(out, 4) == 24                           # 14 is taken
    assert deck.unstash_tallies(out, [14]) == DECK
    # every line of a kept-out tally is a comment to MCNP: no live F14 / DE14 / DF14 cards
    b = deck.syntax.blocks(out)
    assert not [c for c in deck.syntax.cards(b.lines, *b.data) if c.number == 14]


def test_unstash_refuses_a_clash():
    out = deck.stash_tallies(DECK, [14]) + "F14:p 1\n"
    out = out.replace("nps 100\nF14:p 1", "F14:p 1\nnps 100")
    with pytest.raises(ValueError, match="already in the deck"):
        deck.unstash_tallies(out, [14])
    keys = sorted(tallies(out))
    assert keys == [-14, 4, 14]                                            # unique row keys


def test_fmesh_add_bins_and_parse():
    new, n = deck.add_fmesh(DECK, "n", "xyz", {"lo": [-5, -5, -5], "hi": [5, 5, 5],
                                               "ints": [10, 2, 10]})
    assert n == 24
    assert re.search(r"^FMESH24:n GEOM=XYZ ORIGIN=-5 -5 -5 IMESH=5 IINTS=10", new, re.M)
    new = deck.set_fmesh_bins(new, [24], "E", [0.1, 1, 20], "three")
    t = tallies(new)[24]
    assert t["mesh"] and t["type"] == 4 and t["on"] == "xyz 10×2×10"
    assert t["energy"] == "three" and t["slots"]["E"]["tokens"] == ["0.1", "1", "20"]
    assert t["time"] == "" and t["cosine"] == ""
    again = deck.set_fmesh_bins(new, [24], "E", None)
    assert "EMESH" not in again and "emesh=" not in again
    assert deck.set_prefix(new, [24], "*").count("*FMESH24:n") == 1
    cyl, m = deck.add_fmesh(DECK, "p", "cyl", {"origin": [0, 0, 0], "axis": [0, 0, 1],
                                                "radius": [10], "height": [20], "ints": [5, 4, 8]})
    assert "GEOM=CYL" in cyl and "KMESH=1" in cyl and tallies(cyl)[m]["on"] == "cyl 5×4×8"
    with pytest.raises(ValueError):
        deck.add_fmesh(DECK, "n", "xyz", {"lo": [0, 0, 0], "hi": [0, 1, 1], "ints": [1, 1, 1]})


def test_fmesh_keywords_any_spacing():
    kw = deck.fmesh_keywords("GEOM=CYL ORIGIN= -100 0 0 IMESH = 5 10 IINTS=5 2 EMESH=1 20".split())
    assert kw["ORIGIN"] == ["-100", "0", "0"] and kw["IMESH"] == ["5", "10"]
    assert kw["EMESH"] == ["1", "20"]


def test_mesh_checks():
    new, n = deck.add_fmesh(DECK, "n", "xyz", {"lo": [0, 0, 0], "hi": [1, 1, 1], "ints": [1, 1, 1]})
    m = deck.parse(new)
    t = next(x for x in m["tallies"] if x["id"] == n)
    assert tallycheck.cell_material(t, m) == (0, None)            # FM material 0 on FMESH
    res = tallycheck.evaluate(t, m)
    assert res["units"] == "1/cm²" and res["derivation"].startswith("FMESH")
    opts = tallyrows.choices(t, "cosine", m)
    assert [o[1] for o in opts] == [None]


def test_tally_entities():
    assert "F4:p 1 2" in deck.set_tally_entities(DECK, 4, "1 2")
    with pytest.raises(ValueError):
        deck.set_tally_entities(DECK, 4, "  ")
