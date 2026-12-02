"""Dependents, precedents and renumbering (refs), and KSRC points in the fuel (ksrc)."""
import pytest

from mcnp_suite import deck
from mcnp_suite.deck import refs
from mcnp_suite.source import ksrc

DECK = """refs
1 1 -1 -1 imp:n=1 $ fuel
2 0 1 -2 #1 imp:n=1
3 like 2 but imp:n=2
4 0 -8.1 -5 fill=7 imp:n=1
5 0 -3 u=7 imp:n=1
6 0 3 u=7 imp:n=1
9 0 2 5 imp:n=0

1 so 5
2 so 10
3 cz 1
5 so 50
8 rpp -1 1 -1 1 -1 1
11 -2 px 3

mode n
sdef cel=d1 sur=5 erg=1
si1 l 1 2:5
sp1 1 1
F4:n 1 2 (1 2) T
F2:n 2 (5 < 4)
F14:n (5 6 < 4[0 0 0])
FS4 -3 2
CF14 1
SF2 5
c ~ F24:n 1
ssw 1 2 (3 4) sym=1 cel=1 2
ptrac cell=1 2 surface=5
m1 92235 1
"""


def _labels(nodes, out=None, depth=0):
    out = [] if out is None else out
    for n in nodes:
        out.append(("  " * depth) + n.label + " — " + n.how)
        _labels(n.kids, out, depth + 1)
    return out


def test_references_found_where_the_deck_names_them():
    by = {(r.kind, r.id, r.by, r.how) for r in refs.references(DECK) if not r.defn}
    for want in [("cell", 1, "cell 2", "complement #"), ("cell", 2, "cell 3", "LIKE … BUT"),
                 ("cell", 1, "SI1 (SDEF CEL)", "distribution"), ("cell", 2, "SI1 (SDEF CEL)",
                                                                  "distribution"),
                 ("cell", 1, "F4", "tally"), ("cell", 1, "F24 (kept out)", "tally"),
                 ("cell", 4, "F2", "tally"), ("surface", 5, "F2", "tally"),
                 ("cell", 4, "F14", "tally"), ("cell", 1, "CF14", "CF"),
                 ("surface", 3, "FS4", "FS"), ("surface", 2, "surface 11", "periodic partner"),
                 ("surface", 8, "cell 4", "geometry"), ("cell", 3, "SSW", "SSW"),
                 ("surface", 5, "SDEF SUR=", "SUR="), ("cell", 2, "PTRAC CELL=", "CELL=")]:
        assert want in by, want
    # lattice indices and the tally's T are not cells
    assert not any(r.kind == "cell" and r.id == 0 for r in refs.references(DECK))


def test_dependents_and_precedents():
    dep = _labels(refs.dependents(DECK, "surface", 1))
    assert "cell 1 · fuel — geometry" in dep and "  cell 2 — complement #" in dep
    assert "    cell 3 — LIKE … BUT" in dep and "  F4 — tally" in dep
    assert "cell 4 — filled with universe 7" in _labels(refs.dependents(DECK, "cell", 5))
    pre = _labels(refs.precedents(DECK, "cell", 4))
    assert "surface 8 · rpp — geometry" in pre and "cell 5 — in universe 7, which fills it" in pre
    assert "  surface 3 · cz — geometry" in pre
    assert "M1 — material" in _labels(refs.precedents(DECK, "cell", 1))


def test_renumber_one_and_a_range():
    new, changed, notes = refs.renumber(DECK, "cell", {1: 101})
    lines = new.split("\n")
    assert lines[1].startswith("101 1 -1") and "#101" in lines[2]
    assert "F4:n 101 2 (101 2) T" in new and "si1 l 101 2:5" in new and "CF14 101" in new
    assert "c ~ F24:n 101" in new and "cel=101 2" in new and "cell=101 2" in new
    assert not notes and len(changed) == 8
    with pytest.raises(ValueError, match="already in the deck"):
        refs.renumber(DECK, "cell", {1: 2})
    # a range: surfaces 1-5 as 201 onward (the ones that exist, in order)
    m = refs.range_map(refs.exists(DECK, "surface"), 1, 5, 201)
    assert m == {1: 201, 2: 202, 3: 203, 5: 204}
    new, _c, _n = refs.renumber(DECK, "surface", m)
    assert "2 0 201 -202 #1" in new and "11 -202 px 3" in new and "FS4 -203 202" in new
    assert "8 rpp" in new and "-8.1 -204" in new and "F2:n 202 (204 < 4)" in new
    # a swap inside the range is fine
    new, _c, _n = refs.renumber(DECK, "cell", {1: 2, 2: 1})
    assert new.split("\n")[1].startswith("2 1 -1") and "3 like 1 but" in new
    with pytest.raises(ValueError, match="no cell 77"):
        refs.renumber(DECK, "cell", {77: 78})


LAT = """lattice
1 1 -10 -1 u=1 imp:n=1  $ fuel
2 2 -1 1 u=1 imp:n=1    $ water
3 0 -3 lat=1 u=2 fill=-1:1 -1:1 0:0 1 1 1 1 1 1 1 1 1 imp:n=1
4 0 -4 fill=2 imp:n=1
5 0 4 imp:n=0

1 cz 0.4
3 rpp -0.63 0.63 -0.63 0.63 -100 100
4 rpp -1.89 1.89 -1.89 1.89 -10 10

kcode 1000 1 10 50
m1 92235 0.05 92238 0.95 8016 2
m2 1001 2 8016 1
"""


def test_ksrc_points_in_every_pin():
    assert ksrc.fuel_materials(deck.parse(LAT)) == [1]
    p = ksrc.pick(LAT, [1], spacing=0.1)
    assert p.instances == 9 and len(p.points) == 9
    for x, y, z, cid, label in p.points:
        cx, cy = round(x / 1.26) * 1.26, round(y / 1.26) * 1.26     # the pin's centre
        assert (x - cx) ** 2 + (y - cy) ** 2 < 0.4 ** 2 and cid == 1 and "< 3[" in label
    two = ksrc.pick(LAT, [1], spacing=0.1, per_cell=2)
    assert len(two.points) == 18
    lines = ksrc.card(p)
    assert lines[0].startswith("KSRC ") and all(ln.startswith("     ") for ln in lines[1:])
    new = ksrc.write(LAT, lines)
    assert new.split("kcode 1000 1 10 50\n")[1].startswith("KSRC ")
    again = ksrc.write(new, lines[:1])
    assert again.count("KSRC") == 1 and len(again.split("\n")) == len(LAT.split("\n")) + 1
