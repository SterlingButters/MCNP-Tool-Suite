"""DS cards (source.dependent) and keyword reading of Fvar=Dn."""
from mcnp_suite.deck import cardio
from mcnp_suite.source import dependent as DP
from mcnp_suite.source import distributions as D

DECK = """t
1 0 -1 imp:n=1
2 0 1 imp:n=0

1 so 5

sdef pos=d1 erg=2
si1 L 0 0 0 1 0 0
sp1 1 1
si2 H 0 1 2
sp2 0 1 1
si3 L 1
sp3 1
nps 10
"""


def test_s_form_written_linked_and_read_back():
    r = {"kind": "ds", "form": "S", "on": "POS", "for": "ERG",
         "rows": [{"when": "1", "then": "D2"}, {"when": "2", "then": "D3"}]}
    assert DP.check(r, DECK, 4) == []
    text = D.write(DECK, 4, DP.cards(r, 4, "by place"))
    text = DP.link(text, "ERG", "POS", 4)
    assert "DS4 S 2 3" in text and "ERG=FPOS=D4" in text
    back = DP.from_deck(text, 4)
    assert back["form"] == "S" and back["on"] == "POS" and back["for"] == "ERG"
    assert [x["then"] for x in back["rows"]] == ["D2", "D3"]


def test_checks():
    r = {"kind": "ds", "form": "Q", "on": "CEL", "for": "ERG",
         "rows": [{"when": "5", "then": "D9"}, {"when": "2", "then": "D2"}]}
    probs = " ".join(DP.check(r, DECK, 4))
    assert "D9 isn't in the deck" in probs and "rise" in probs and "cells" in probs


def test_keywords_keep_dependent_values():
    vals, _ = cardio.read_keywords(["POS=d1", "ERG=FPOS=D4", "par=n"])
    assert vals == {"POS": "d1", "ERG": "FPOS=D4", "PAR": "n"}
