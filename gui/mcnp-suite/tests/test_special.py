"""Special treatments (tallies.special): named FT configurations — validation, the FT / FU
cards they write (INC's collision bins among them, FMESH INC), reading them back, the
checks on a tally; and the EM / TM / CM multipliers per bin."""
import re

import pytest

from mcnp_suite import deck, library
from mcnp_suite.tallies import edit, special as S, tallycheck, tallyrows

DECK = """special
1 1 -1.0 -1 imp:n=1
2 0 1 -2 imp:n=1
3 0 2 imp:n=0

1 so 10
2 so 20

mode n p
m1 1001 2 8016 1
F4:n 1
F14:p 1
FT14 GEB 0.001 0.01 0
F24:n 2
FT24 ICD
FU24 1 2
FMESH34:n GEOM=XYZ ORIGIN=-5 -5 -5 IMESH=5 IINTS=2 JMESH=5 JINTS=2 KMESH=5 KINTS=2
F8:p 1
E8 0.1 1
F44:n 1
FU44 1 2
"""


@pytest.fixture(autouse=True)
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("MCNP_SUITE_LIBRARY", str(tmp_path))
    library.clear_cache()
    yield
    library.clear_cache()


def tallies(text):
    model = deck.parse(text)
    return model, {t["id"]: t for t in model["tallies"]}


def test_validate():
    S.validate({"keywords": [{"k": "GEB", "params": "0 0.05 0"}]})
    bad = [({"keywords": []}, "tick"),
           ({"keywords": [{"k": "GEB", "params": "1 2"}]}, "3 parameters"),
           ({"keywords": [{"k": "GEB", "params": "a b c"}]}, "numbers"),
           ({"keywords": [{"k": "TAG", "params": "4"}]}, "1, 2 or 3"),
           ({"keywords": [{"k": "INC"}, {"k": "TAG", "params": "1"}],
             "ranges": [[0, 0]]}, "user bins"),
           ({"keywords": [{"k": "SPM", "params": "3"}, {"k": "GEB", "params": "0 0 0"}]},
            "no other"),
           ({"keywords": [{"k": "ICD"}]}, "FU entries"),
           ({"keywords": [{"k": "INC"}], "ranges": [[1, 0]]}, ""),
           ({"keywords": [{"k": "FOO"}]}, "not an FT keyword")]
    for item, msg in bad:
        with pytest.raises(ValueError, match=msg):
            S.validate(item)


def test_tokens_and_text():
    item = {"keywords": [{"k": "INC"}, {"k": "GEB", "params": "0 0.05 0"}],
            "ranges": [[0, 0], [1, None]]}
    assert S.ft_tokens(item) == ["GEB", "0", "0.05", "0", "INC"]      # MCNP's order
    assert S.fu_tokens(item) == ["0", "1000000000"]
    assert S.text(item) == "GEB 0 0.05 0 · INC 0, 1+"
    icd = {"keywords": [{"k": "ICD"}], "fu": "1 2"}
    assert S.fu_tokens(icd) == ["1", "2"] and S.text(icd) == "ICD · FU 1 2"
    assert S.fu_tokens({"keywords": [{"k": "GEB", "params": "0 0 0"}], "fu": "1"}) is None
    assert S.for_fmesh({"keywords": [{"k": "INC"}], "ranges": [[1, None]]}) == \
        ["1", "INFINITE"]
    with pytest.raises(ValueError, match="collision counts only"):
        S.for_fmesh(item)
    assert "FUn 0 1000000000" in S.card_preview(item)


def test_builtins_are_the_collision_presets():
    names = set(library.specials())
    assert {"Uncollided / collided", "Uncollided only", "Collided only"} <= names


def test_write_and_read_back():
    item = library.specials()["Uncollided / collided"]
    text = S.write(DECK, [4], [], item)
    assert "FT4 INC $ ft=Uncollided / collided" in text
    assert "FU4 0 1000000000 $ ft=Uncollided / collided" in text
    _, t = tallies(text)
    assert t[4]["special"] == "Uncollided / collided"
    # one configuration owns FT: a new one replaces it, and its FU goes with the user bins
    geb = {"name": "NaI", "keywords": [{"k": "GEB", "params": "0 0.05 0"}]}
    text = S.write(text, [4], [], geb)
    assert "FT4 GEB 0 0.05 0 $ ft=NaI" in text and not re.search(r"^FU4 ", text, re.M)
    # FMESH: INC low high, the name in its comment
    one = library.specials()["Uncollided only"]
    text = S.write(text, [], [34], one)
    assert "INC=0 0" in text and "$ inc=Uncollided only" in text
    _, t = tallies(text)
    assert t[34]["special"] == "Uncollided only"
    back = S.write(text, [4], [34], None)
    assert not re.search(r"^FT4 ", back, re.M) and "INC=" not in back


def test_legacy_inc_tag_is_read():
    old = DECK.replace("F4:n 1\n", "F4:n 1\nFT4 INC\nFU4 0 1000000000 $ inc=Collided only\n")
    _, t = tallies(old)
    assert t[4]["special"] == "Collided only"


def test_checks_on_tallies():
    model, t = tallies(DECK)
    unc = "special:Uncollided / collided"
    _, err = tallycheck.with_action(t[34], unc, model, None)
    assert "one range" in err or "collision counts only" in err
    _, err = tallycheck.with_action(t[44], unc, model, None)
    assert "TALLYX" in err                                     # its own FU
    hyp, err = tallycheck.with_action(t[4], "special:Collided only", model, None)
    assert not err and hyp["slots"]["FT"]["name"] == "Collided only"
    mesh = [v for v, _a, _l in tallyrows.choices(t[34], "special", model)]
    assert "Uncollided only" in mesh and "Uncollided / collided" not in mesh
    library.save_special({"name": "Current", "keywords": [{"k": "ELC", "params": "2"}]})
    err, notes = S.check_on(t[4], library.specials()["Current"])
    assert not err and "F1" in notes[0]


def test_apply_and_remove_through_edit():
    model, _ = tallies(DECK)
    text, msg = edit.apply_action(DECK, model, [4], "special:Collided only", None)
    assert "FT4 INC" in text and "Collided only → F4" in msg
    model, _ = tallies(text)
    text, _ = edit.apply_action(text, model, [4], "remove:FT", None)
    assert not re.search(r"^F[TU]4 ", text, re.M)


def test_multiplier_per_bin():
    library.save_binning({"name": "Three", "axis": "energy", "bounds": [0.1, 1, 10]})
    library.save_multiplier({"name": "Weights", "card": "EM", "binning": "Three",
                             "values": [1, 2, 3]})
    with pytest.raises(ValueError):
        library.save_multiplier({"name": "Short", "card": "EM", "binning": "Three",
                                 "values": [1, 2]})
    assert set(library.bin_multipliers("EM")) == {"Weights"}
    assert "Weights" not in library.fm_multipliers()
    text = DECK.replace("F4:n 1\n", "F4:n 1\nE4 0.1 1 10\n")
    model, t = tallies(text)
    new, _ = edit.apply_action(text, model, [4], "binmult:Weights", None)
    assert "EM4 1 2 3 $ em=Weights" in new
    _, t2 = tallies(new)
    assert t2[4]["em"] == "Weights"
    _, err = tallycheck.with_action(t[8], "binmult:Weights", model, None)
    assert err and "2" in err                                    # E8 has 2 bins
    _, err = tallycheck.with_action(t[24], "binmult:Weights", model, None)
    assert err                                                   # no E card
    _, err = tallycheck.with_action(t[34], "binmult:Weights", model, None)
    assert err                                                   # FMESH
