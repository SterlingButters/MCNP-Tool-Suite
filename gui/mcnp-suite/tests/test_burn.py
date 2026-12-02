"""The BURN card (materials.burn): keywords read in any spacing, written one at a time with
the rest kept, steps with PFRAC's trap, materials with MATVOL, BOPT's packed b2, the notes."""
from mcnp_suite.materials import burn as B
from mcnp_suite.tabs import materials_burn as M

DECK = """t
1 1 -10 -1 imp:n=1
2 2 -1 1 -2 imp:n=1
3 0 2 imp:n=0

1 cz 0.4
2 rpp -1 1 -1 1 -5 5

m1 92235 1 8016 2
m2 1001 2 8016 1
kcode 100 1 5 20
ksrc 0 0 0
"""


def test_parse_and_tokens():
    c = B.parse("time = 10 20 30 pfrac 1 1 0 power=3000 mat=1 -2 matmod 1 1 1 1 1 "
                "8016 0.1 nostats".split())
    assert c["TIME"] == ["10", "20", "30"] and c["PFRAC"] == ["1", "1", "0"]
    assert c["MAT"] == ["1", "-2"] and c["NOSTATS"] == [] and c["MATMOD"][0] == "1"
    assert B.tokens(c)[:4] == ["TIME=10", "20", "30", "PFRAC=1"] and "NOSTATS" in B.tokens(c)


def test_steps_materials_bopt():
    assert B.steps({"TIME": ["5", "2r"], "PFRAC": ["1"]}) == [("5", "1"), ("5", "0"), ("5", "0")]
    c = B.set_steps({}, [("30", "1"), ("30", "1")])
    assert c == {"TIME": ["30", "30"]}                          # all at full power: no PFRAC
    c = B.set_steps(c, [("30", "1"), ("30", "0")])
    assert c["PFRAC"] == ["1", "0"]
    c = B.set_materials(c, [(1, True, ""), (2, False, "")])
    assert c["MAT"] == ["1", "-2"] and "MATVOL" not in c
    c = B.set_materials(c, [(1, True, "12.5"), (2, False, "")])
    assert c["MATVOL"] == ["12.5", "0"]
    assert B.materials(c) == [(1, True, "12.5"), (2, False, "0")]
    assert B.bopt({"BOPT": ["1.0", "-24", "1"]}) == ("1.0", 20, 4, True, 1)
    assert B.set_bopt({}, "1", 0, 1, False, -1) == {}
    assert B.set_bopt({}, "1", 10, 2, True, 0)["BOPT"] == ["1", "-12", "0"]


def test_write_and_notes():
    c = B.set_steps(B.set_materials({}, [(1, True, "")]), [("30", "1")])
    t = B.write(DECK, c)
    lines = t.splitlines()
    assert lines[lines.index("ksrc 0 0 0") + 1] == "BURN MAT=1 TIME=30"
    assert B.notes(t, B.read(t)) == []
    assert any("KCODE" in n for n in B.notes(t.replace("kcode 100 1 5 20\n", ""), B.read(t)))
    bad = B.set_materials(c, [(2, False, ""), (7, True, "")])
    n = B.notes(t, bad)
    assert any("M7" in x for x in n)
    assert any("power 0" in x for x in B.notes(t, {**c, "TIME": ["1", "1"], "PFRAC": ["1"]}))
    assert "BURN" not in B.write(t, None)


def test_tab_rows():
    t = B.write(DECK, {"TIME": ["30", "60"], "PFRAC": ["1", "0"], "MAT": ["1", "-9"]})
    mats, steps = M._rows(t, B.read(t))
    assert [(r["id"], r["role"]) for r in mats] == [(1, "burn"), (2, ""), (9, "heat")]
    assert "not in the deck" in mats[2]["name"]
    assert [(s["days"], s["pfrac"], s["at"]) for s in steps] == [(30, 1, "30"), (60, 0, "90")]
