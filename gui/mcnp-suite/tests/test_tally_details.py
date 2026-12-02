"""Typed per-tally cards (tallies.details): FS SD SF CF (Modifiers › Other) and FQ TF
(Reports) read and written as typed and checked against the tally; written through the
per-tally tables (tabs.tally_assign._typed)."""
import pytest

from mcnp_suite import deck
from mcnp_suite.tabs import tally_assign
from mcnp_suite.tallies import details as D

DECK = """t
1 1 -1 -1 imp:n=1
2 0 -2 1 imp:n=1
3 0 2 imp:n=0

1 so 1
2 so 2
3 pz 0

m1 1001 1
f14:n 1 2 T
e14 0.1 1 10
ft14 INC
fu14 0 1 1e9
f8:p 1
e8 0 0.1 3i 1
fmesh34:n geom=xyz origin=-1 -1 -1 imesh=1 iints=1 jmesh=1 jints=1 kmesh=1 kints=1
nps 10
"""


def test_cards_are_the_typed_ones():
    assert D.NAMES == ["FS", "SD", "SF", "CF", "FQ", "TF"]


def test_read_write():
    assert D.read(DECK, 14)["FS"] == ""
    t = D.write(DECK, 14, "FS", "-3 T")
    assert "FS14 -3 T" in t.splitlines() and D.read(t, 14)["FS"] == "-3 T"
    assert "FS14" not in D.write(t, 14, "FS", "")
    t = D.write(DECK, 14, "FQ", "E F")
    assert D.read(t, 14)["FQ"] == "E F" and "ft14 INC" in t        # other cards untouched


def test_checks():
    assert D.check(DECK, 14, "SD", "1 1 1")[0] == "ok"              # 1, 2, T: 3 bins
    assert D.check(D.write(DECK, 14, "FS", "-3"), 14, "SD", "1 1 1")[0] == "warn"   # ×2
    assert D.check(D.write(DECK, 14, "FS", "-3"), 14, "SD", "1 1 1 1 1 1")[0] == "ok"
    assert D.check(DECK, 8, "SD", "1")[0] == "warn"                 # not on F8
    assert D.check(DECK, 14, "FS", "-3 T")[1] == "3 segments"
    assert D.check(DECK, 14, "FS", "-9")[0] == "warn"
    assert D.check(DECK, 14, "CF", "1")[0] == "ok" and D.check(DECK, 14, "CF", "7")[0] == "warn"
    assert D.check(DECK, 14, "SF", "2")[0] == "ok" and D.check(DECK, 14, "SF", "9")[0] == "warn"
    assert D.check(DECK, 14, "FQ", "E F")[1] == "tables of E by F"
    assert D.check(DECK, 14, "FQ", "E E")[0] == "err" and D.check(DECK, 14, "FQ", "X")[0] == "err"
    assert D.check(DECK, 14, "TF", "1 J 2")[0] == "ok" and D.check(DECK, 14, "TF", "0")[0] == "err"


def test_typed_through_the_table():
    t = {x["id"]: x for x in deck.parse(DECK)["tallies"]}
    out = tally_assign._typed(DECK, t[14], "SD", "1 1")
    assert "SD14 1 1" in out["text"] and "⚠" in out["message"]     # written, with the warning
    with pytest.raises(ValueError, match="FQ"):
        tally_assign._typed(DECK, t[14], "FQ", "E E")               # refused
    with pytest.raises(ValueError, match="F tallies"):
        tally_assign._typed(DECK, t[34], "FS", "-3")
    assert "FQ14" not in tally_assign._typed(
        D.write(DECK, 14, "FQ", "E F"), t[14], "FQ", "")["text"]


def test_fwhm():
    assert abs(D.fwhm(0.001, 0.02, 0.5, 1.0) - (0.001 + 0.02 * 1.5 ** 0.5)) < 1e-12
