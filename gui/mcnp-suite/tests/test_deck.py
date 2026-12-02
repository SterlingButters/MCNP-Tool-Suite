import pytest

from mcnp_suite import deck

DECK = """Test deck
1  1 -1.0  -1  imp:p=1
2  0        1  imp:p=0

1  so  10

mode p
m1   1000 -0.111894  8000 -0.888106
F4:p 1
E0   0.01 0.1 1 2
F14:p 1 2
     3
E14  0.1 8i 1
FM14 -1 1 -5 -6
nps  1e6
"""

UNIT = {"name": "demo_unit", "energy": [0.01, 1.0, 20.0], "values": [1.0, 1.0, 1.0]}


def test_parse_tallies_and_inheritance():
    m = deck.parse(DECK)
    t = {r["id"]: r for r in m["tallies"]}
    assert set(t) == {4, 14}
    assert t[4]["energy"] == "E0 · 4"
    assert t[14]["on"] == "1 2 3"           # continuation joined
    assert t[14]["energy"] == "10 bins"     # 0.1 + 8i + 1
    assert t[14]["multiplier"] == "-1 1 -5 -6"
    assert m["materials"][0]["card"] == "M1"


def test_add_tally_numbering_and_placement():
    text, n = deck.add_tally(DECK, 4, "p", "2")
    assert n == 24
    lines = text.split("\n")
    i = lines.index("F24:p 2")
    assert lines[i - 1].startswith("FM14")   # after last tally-family card
    assert lines[i + 1].startswith("nps")
    assert {r["id"] for r in deck.parse(text)["tallies"]} == {4, 14, 24}


def test_batch_response_roundtrip_and_replace():
    text = deck.set_response(DECK, [4, 14], UNIT)
    t = {r["id"]: r for r in deck.parse(text)["tallies"]}
    assert t[4]["response"] == t[14]["response"] == "demo_unit"
    # replacing does not duplicate cards
    text2 = deck.set_response(text, [14], {**UNIT, "name": "other"})
    assert text2.count("DE14") == 1 and text2.count("DF14") == 1
    assert {r["id"]: r["response"] for r in deck.parse(text2)["tallies"]} == {4: "demo_unit", 14: "other"}
    text3 = deck.clear_response(text2, [4, 14])
    assert "DE4" not in text3 and "DE14" not in text3
    assert text3 == DECK


def test_long_response_wraps_under_80_columns():
    r = {"name": "long", "energy": [0.001 * 1.1 ** k for k in range(80)], "values": [1.0] * 80}
    text = deck.set_response(DECK, [4], r)
    assert all(len(l) <= 80 for l in text.split("\n"))
    t = deck.parse(text)["tallies"][0]
    assert t["response"] == "long"


def test_add_material_next_free_number(tmp_path, monkeypatch):
    monkeypatch.setenv("MCNP_SUITE_LIBRARY", str(tmp_path))
    from mcnp_suite.materials import matdb
    water = matdb.get("pnnl-392")
    text, n = deck.add_material(DECK, water)
    assert n == 2
    assert "M2 1001 -0.111872 1002 -2.60001e-05 8016 -0.885695" in text   # normalized
    mats = deck.parse(text)["materials"]
    assert [m["card"] for m in mats] == ["M1", "M2"]
    assert mats[1]["label"] == "Water, Liquid"                      # name rides on the M card
    assert mats[1]["library"] == "pnnl-392"
    assert text.isascii() and all(len(l) <= 80 for l in text.split("\n"))
    steel = matdb.get("pnnl-331")                                   # natural Fe etc. expanded
    text, _ = deck.add_material(DECK, steel)
    m2 = deck.parse(text)["materials"][1]
    assert not [c for c in m2["components"] if c["za"] % 1000 == 0]
    assert "natural C S Si Cr Ni Fe expanded" in text
    mine = matdb.get(matdb.duplicate("pnnl-331"))
    text, _ = deck.add_material(DECK, mine)
    assert deck.parse(text)["materials"][1]["library"] == mine["id"]


def test_set_cell_material_forms():
    text = DECK.replace("2  0        1  imp:p=0", "2  0  1 -2  imp:p=1\n3  like 1 but imp:p=2\n4 0 2 imp:p=0")
    text = deck.set_cell_material(text, 2, 1, -0.5)                 # void -> filled
    text = deck.set_cell_material(text, 1, 1, -2.7)                 # replaces mat and density
    text = deck.set_cell_material(text, 3, 1, -9)                   # LIKE BUT gets MAT=/RHO=
    cells = {c["id"]: (c["mat"], c["rho"]) for c in deck.parse(text)["cells"]}
    assert cells[1] == (1, -2.7) and cells[2] == (1, -0.5) and cells[3] == (1, -9)
    with pytest.raises(ValueError):
        deck.set_cell_material(text, 99, 1, -1)


def test_add_tally_to_deck_without_data_block():
    text, n = deck.add_tally("title\n1 0 -1 imp:p=1\n", 4, "p", "1")
    assert n == 4
    assert [r["id"] for r in deck.parse(text)["tallies"]] == [4]


def test_message_block_and_comments_ignored():
    text = "message: i=a.i\n\n" + DECK.replace("F4:p 1", "c a comment\nF4:p 1 $ inline")
    assert {r["id"] for r in deck.parse(text)["tallies"]} == {4, 14}


MAT = DECK.replace("m1   1000 -0.111894  8000 -0.888106",
                   "m0   nlib=80c\nm1   1001 2  8016.80c 1  $ water\n     plib = 84p gas=0")


def test_material_keywords_m0_and_mode():
    m = deck.parse(MAT)
    assert m["m0"] == {"NLIB": "80c"}
    m1 = m["materials"][0]
    assert [c["zaid"] for c in m1["components"]] == ["1001", "8016.80c"]
    assert m1["keywords"] == {"PLIB": "84p", "GAS": "0"}
    assert m["mode"] == ["p"]
    for form in ("plib=84p", "plib =84p", "plib= 84p", "plib = 84p"):
        k = deck.parse(DECK.replace("8000 -0.888106", "8000 -0.888106 " + form))
        assert k["materials"][0]["keywords"] == {"PLIB": "84p"}, form


def test_set_zaid_suffix_touches_only_that_token():
    t = deck.set_zaid_suffix(MAT, 1, 0, "00c")
    assert "m1   1001.00c 2  8016.80c 1  $ water" in t
    t = deck.set_zaid_suffix(t, 1, 1, "")
    assert "m1   1001.00c 2  8016 1  $ water" in t


def test_set_material_keyword_replace_add_remove():
    t = deck.set_material_keyword(MAT, 1, "PLIB", "12p")
    assert "     plib=12p gas=0" in t
    t = deck.set_material_keyword(t, 1, "ELIB", "03e")
    assert "     plib=12p gas=0 elib=03e" in t
    t = deck.set_material_keyword(t, 1, "PLIB", None)
    assert "\n     gas=0 elib=03e" in t
    assert deck.parse(t)["materials"][0]["keywords"] == {"GAS": "0", "ELIB": "03e"}


def test_cells_densities_like_but_and_material_label():
    text = """t
c water sphere
1  1 -0.998  -1  imp:n=1
2  0          1 -2 imp:n=1
3  like 1 but rho=0.1 mat=2
4  2  0.05   2 -3
     imp:n=1
5  0  3 imp:n=0

1 so 1
2 so 2
3 so 3

c light water
m1 1001 2 8016 1
m2 26000 1   $ iron
"""
    m = deck.parse(text)
    assert [{k: c[k] for k in ("id", "mat", "rho")} for c in m["cells"]] == [{"id": 1, "mat": 1, "rho": -0.998}, {"id": 2, "mat": 0, "rho": None},
                          {"id": 3, "mat": 2, "rho": 0.1}, {"id": 4, "mat": 2, "rho": 0.05},
                          {"id": 5, "mat": 0, "rho": None}]
    m1, m2 = m["materials"]
    assert m1["label"] == "light water" and m2["label"] == "iron"
    assert m1["used_in"] == [{"cell": 1, "rho": -0.998}]
    assert [u["cell"] for u in m2["used_in"]] == [3, 4]


def test_response_name_with_spaces_roundtrips():
    text = deck.set_response(DECK, [4], {**UNIT, "name": "H*(10) ICRP 74"})
    t = {r["id"]: r for r in deck.parse(text)["tallies"]}
    assert t[4]["response"] == "H*(10) ICRP 74"


def test_slots_expose_cards_names_and_inheritance():
    t = {r["id"]: r for r in deck.parse(DECK)["tallies"]}
    assert t[4]["type"] == 4 and t[4]["prefix"] == "" and t[4]["particles"] == ["p"]
    assert t[4]["slots"]["E"]["inherited"] and t[4]["slots"]["E"]["n"] == 4
    assert t[14]["slots"]["FM"]["tokens"] == ["-1", "1", "-5", "-6"]
    assert t[4]["slots"]["C"] == {} and t[4]["slots"]["DE"] == {}


def test_set_tally_card_writes_replaces_removes_with_tag():
    text = deck.set_tally_card(DECK, [4, 14], "E", ["0.1", "1", "NT"], "bins=my bins")
    rows = {r["id"]: r for r in deck.parse(text)["tallies"]}
    assert rows[4]["energy"] == "my bins" and rows[14]["energy"] == "my bins"
    assert text.count("E14 ") == 1 and "E14 0.1 1 NT $ bins=my bins" in text
    text = deck.set_tally_card(text, [14], "FM", lambda n: ["-1", "1", "-6", "-7"], "fm=fission nu")
    rows = {r["id"]: r for r in deck.parse(text)["tallies"]}
    assert rows[14]["multiplier"] == "fission nu"
    assert "FM14 -1 1 -5 -6" not in text                     # replaced, not duplicated
    text = deck.set_tally_card(text, [4], "E", None)
    assert {r["id"]: r for r in deck.parse(text)["tallies"]}[4]["energy"] == "E0 · 4"


def test_set_prefix_toggles_energy_weighting():
    text = deck.set_prefix(DECK, [14], "*")
    assert "*F14:p 1 2" in text and deck.parse(text)["tallies"][1]["prefix"] == "*"
    assert deck.set_prefix(text, [14], "") == DECK


def test_bin_counts_follow_shorthand_and_flags():
    from mcnp_suite import deck as D
    assert D.bin_count(["1", "R", "2", "3I", "10"]) == 1 + 1 + 1 + 3 + 1   # bare R = 1R
    text = "t\n1 0 -1\n2 0 1\n\n1 so 1\n\nf1:n 1\nc1 0 1 T\nnps 1\n"
    t = D.parse(text)["tallies"][0]
    assert t["slots"]["C"]["n"] == 2                                       # T is a flag, not a bin


def test_response_interpolation_round_trips():
    from mcnp_suite import deck as D
    from mcnp_suite import library
    r = library.parse_response("de4 lin 0.01 1\ndf4 1 2\n", "lin.txt")
    assert r["interp"] == ["lin", "log"]
    text = "t\n1 0 -1\n2 0 1\n\n1 so 1\n\nf4:n 1\nnps 1\n"
    out = D.set_response(text, [4], {**r, "name": "lin"})
    assert "DE4 LIN 0.01 1" in out and "DF4 1.00000e+00" in out


def test_line_limit_counts_expanded_tabs():
    from mcnp_suite.deck import study
    long = "c " + "\t" * 16 + "x"                                          # 2 + tabs -> col 129
    assert any(l == "error" for l, _ in study.check_deck("t\n" + long + "\n"))
    assert not any("columns" in m for _, m in study.check_deck("t\n" + "c " + "x" * 120 + "\n"))


GEO = """t
1 1 -1 -1 imp:n=1 $ water ball
2 0 1 -2 #1 imp:n=1 u=3
3 0 -8.1 -5 fill=3 imp:n=1  $ box
4 0 8 5 2 imp:n=0
6 0 -1 u=7 imp:n=1

1 so 5
2 so 10
5 so 50  $ outer
8 rpp -1 1 -1 1 -1 1
*9 2 px 3

mode n
F4:n 1 3
E4 1 2
FM4 -1 1 -2
F2:n 8.1 5
"""


def test_cell_geometry_facts():
    cells = {c["id"]: c for c in deck.parse(GEO)["cells"]}
    assert cells[1]["surfaces"] == ["1"] and cells[1]["comment"] == "water ball"
    assert cells[2]["surfaces"] == ["1", "2"] and cells[2]["universe"] == 3   # not cell 1 (#1)
    assert cells[3]["surfaces"] == ["8.1", "5"] and cells[3]["fills"] == [3]
    assert cells[4]["imp0"] and not cells[1]["imp0"]
    surf = {s["id"]: s for s in deck.parse(GEO)["surfaces"]}
    assert surf["9"] == {"id": "9", "kind": "px", "mark": "*", "comment": ""}
    assert surf["5"]["comment"] == "outer"


def test_tally_targets_only_the_geometry():
    model = deck.parse(GEO)
    cells = {o["value"]: o for o in deck.tally_targets(model, "cells")}
    assert not cells["2"]["disabled"]            # universe 3 is filled by cell 3
    assert cells["6"]["disabled"] and "filled nowhere" in cells["6"]["label"]
    assert cells["1"]["label"] == "1 · water ball"
    surfs = {o["value"]: o for o in deck.tally_targets(model, "surfaces")}
    assert "8" not in surfs and [f"8.{k}" for k in range(1, 7)] == [k for k in surfs if k.startswith("8.")]
    assert surfs["9"]["disabled"] and not surfs["5"]["disabled"]


def test_entity_names():
    model = deck.parse(GEO)
    t4, t2 = (next(t for t in model["tallies"] if t["id"] == n) for n in (4, 2))
    assert deck.entity_names(model, t4) == "water ball, box"
    assert deck.entity_names(model, t2) == "outer"


def test_set_card_comment():
    new = deck.set_card_comment(GEO, "cells", 2, "shell")
    assert new.split("\n")[2].endswith("u=3 $ shell")
    assert "$" not in deck.set_card_comment(GEO, "cells", 1, "").split("\n")[1]
    assert deck.set_card_comment(GEO, "surfaces", 9, "mirror").split("\n")[11] == "*9 2 px 3 $ mirror"
    with pytest.raises(ValueError, match="128"):
        deck.set_card_comment(GEO, "cells", 1, "x" * 130)


def test_renumbered_tally_takes_its_modifiers():
    moved_text = GEO.replace("F4:n 1 3", "F14:n 1 3")
    assert set(deck.stray_modifiers(moved_text)) == {4}
    new, moved, left = deck.reassign_strays(GEO, moved_text)
    assert moved == ["E4 → E14", "FM4 → FM14"] and not left
    assert "E14 1 2" in new and "FM14 -1 1 -2" in new and not deck.stray_modifiers(new)
    # deleted: nothing to follow
    new, moved, left = deck.reassign_strays(GEO, GEO.replace("F4:n 1 3\n", ""))
    assert not moved and left == ["E4", "FM4"]
    # no strays: untouched
    assert deck.reassign_strays(GEO, GEO) == (GEO, [], [])
