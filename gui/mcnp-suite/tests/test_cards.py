"""Generic card I/O (cardio) and the catalogue-driven tabs (cardspec, tabs.cards)."""
from mcnp_suite.deck import cardio, cardspec

DECK = """t
1 1 -1.0 -1 imp:n=1 imp:p=1 $ water
2 0 1 -2 imp:n,p=2
3 0 2 imp:n=0 imp:p=0

1 so 1
2 so 2

mode n p
sdef pos=0 0 0 erg=0.662 par=p
m1 1001 2 8016 1
phys:n 20 2j 1
nps 10
"""


def test_shorthand_round_trip():
    assert cardio.expand(["1", "3r", "2j", "0"]) == ["1", "1", "1", "1", "J", "J", "0"]
    assert cardio.expand(["1", "2i", "4"]) == ["1", "2", "3", "4"]
    assert cardio.compress(["1", "1", "1", "1", "J", "J", "0"]) == ["1", "3R", "2J", "0"]


def test_positional_and_keyword_cards():
    vals, extra = cardio.read_positional(cardio.get(DECK, "PHYS:N"), 13)
    assert vals[0] == "20" and vals[3] == "1" and extra == []
    t = cardio.put(DECK, "PHYS:N", cardio.write_positional(["30", "", "", "", "", "", "", "-1"]))
    assert "PHYS:N 30 6J -1" in t and "phys:n 20" not in t
    kw, _ = cardio.read_keywords(cardio.get(DECK, "SDEF"))
    assert kw == {"POS": "0 0 0", "ERG": "0.662", "PAR": "p"}
    assert cardio.put(t, "PHYS:N", None).count("PHYS") == 0
    assert "CUT:P J 0.01" in cardio.put(DECK, "CUT:P", ["J", "0.01"])


def test_cell_parameters_both_forms():
    vals, form = cardio.cell_values(DECK, "IMP:P")
    assert vals == {1: "1", 2: "2", 3: "0"} and form == "cell"
    t = cardio.set_cell_values(DECK, "IMP:N", {2: "4"})            # splits imp:n,p=2
    assert cardio.cell_values(t, "IMP:N")[0][2] == "4"
    assert cardio.cell_values(t, "IMP:P")[0][2] == "2"
    t = cardio.set_cell_values(t, "FCL:N", {1: "1"})
    assert "fcl:n=1 $ water" in t
    data_form = DECK.replace(" imp:n=1 imp:p=1", "").replace(" imp:n,p=2", "") \
        .replace(" imp:n=0 imp:p=0", "").replace("nps 10", "imp:n 1 1 0\nimp:p 1 1 0\nnps 10")
    assert cardio.cell_values(data_form, "IMP:N") == ({1: "1", 2: "1", 3: "0"}, "data")
    t = cardio.set_cell_values(data_form, "IMP:N", {2: "8"})
    assert "IMP:N 1 8 0" in t and "imp:n=8" not in t


def test_catalogue_covers_the_manual_sections():
    heads = [h for h, _ in cardspec.instances("Physics", ["n", "p", "e"])]
    assert heads[:4] == ["MODE", "PHYS:N", "PHYS:P", "PHYS:E"]
    assert {"CUT:N", "CUT:P", "CUT:E", "TROPT", "LCA", "DBRC", "ACT"} <= set(heads)
    vr = {h for h, _ in cardspec.instances("VR", ["n"])}
    assert {"WWP:N", "WWE:N", "WWG", "MESH", "ESPLT:N", "DXT:N", "VAR"} <= vr
    src = {h for h, _ in cardspec.instances("Sources", ["n"])}
    assert {"SDEF", "KCODE", "KSRC", "KOPTS", "HSRC", "SSW", "SSR"} <= src
    phys_n = cardspec.find("PHYS:N")
    assert [f.name for f in phys_n.fields][7:9] == ["cutn", "ngam"]    # positions per §5.7.2


def test_sdef_particles_are_the_mode_particles():
    """SDEF's PAR is picked from the deck's MODE particles (named as the Physics tab
    names them); a distribution or other value already on the card stays a choice; the
    Sources tab's cards start closed."""
    from mcnp_suite.tabs import cards
    opts = cards.particle_options(cards._mode(DECK), "p")
    assert [o["value"] for o in opts] == ["n", "p"]
    assert opts[1]["label"] == "p · photon"
    opts = cards.particle_options(["N"], "d7")
    assert [o["value"] for o in opts] == ["n", "d7"] and "distribution" in opts[1]["label"]
    spec = cardspec.find("SDEF")
    blocks = cards.render_cards(DECK, "Sources")
    sdef = next(b for b in blocks if getattr(b, "className", "").startswith("card-block")
                and "SDEF" in str(b.children[0].children[1].children))
    assert sdef.open is False and spec is not None
