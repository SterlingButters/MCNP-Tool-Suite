"""The ACT card (materials.act): keywords read in any spacing, written one at a time, and
what MCNP refuses or ignores."""
from mcnp_suite.materials import act as A

DECK = """act
1 1 -1 -1 imp:n=1
2 0 1 imp:n=0

1 so 10

mode n p
sdef erg=14
m1 1001 2 8016 1
act fission = n, p nonfiss=all  dg lines thresh=0.9 dneb=1 0.5 0.01 2
nps 1000
"""


def test_read_and_keywords():
    c = A.read(DECK)
    assert c["FISSION"] == ["n", "p"] and c["NONFISS"] == ["all"] and c["DG"] == ["lines"]
    assert A.particles(c, "FISSION") == ["n", "p"] and A.particles(c, "NONFISS") == list("npefa")
    assert A.bins(c, "DNEB") == [("1", "0.5"), ("0.01", "2")]
    assert A.particles(None, "FISSION") == ["n"] and A.particles(None, "NONFISS") == []
    assert A.read(DECK.replace("act fission", "c act fission")) is None


def test_write_one_keyword():
    c = A.set_particles(A.read(DECK), "NONFISS", ["p", "e"])
    c = A.set_value(c, "THRESH", "")                      # back to the default: left out
    c = A.set_bins(c, "DGEB", [("1", "1"), ("0.1", "5")])
    out = A.write(DECK, c)
    t = A.read(out)
    assert t["NONFISS"] == ["p", "e"] and "THRESH" not in t and t["DGEB"] == ["1", "1", "0.1", "5"]
    assert "NONFISS=p,e" in out and "DG=lines" in out
    assert A.set_particles(None, "FISSION", [])["FISSION"] == ["none"]
    assert A.set_particles(None, "FISSION", list("aefpn"))["FISSION"] == ["all"]
    assert A.read(A.write(DECK, None)) is None
    # a new card goes after the source
    new = A.write(DECK.replace("act fission = n, p nonfiss=all  dg lines thresh=0.9 "
                               "dneb=1 0.5 0.01 2\n", ""), {"DG": ["mg"]})
    lines = [ln.strip().lower() for ln in new.splitlines()]
    assert lines.index("act dg=mg") == lines.index("sdef erg=14") + 1


def test_notes():
    n = A.notes(DECK, A.read(DECK))
    lost = [x for x in n if "not on MODE" in x]
    assert lost == ["not on MODE, so not transported: delayed betas, positrons, alphas"]
    k = DECK.replace("sdef erg=14", "kcode 1000 1 10 50")
    c = A.set_value(A.read(k), "DNBIAS", "12")
    n = A.notes(k, c)
    assert any("fixed-source" in x for x in n) and any("KCODE" in x for x in n)
    assert any("1 to 10" in x for x in n)
    assert any("weight of 0" in x for x in A.notes(DECK, A.set_bins(None, "DGEB",
                                                                    [("0", "1")])))
    assert any("NAP" in x for x in A.notes(DECK, {"NAP": ["5"]}))
