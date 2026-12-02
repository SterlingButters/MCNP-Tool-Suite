"""The arbitrary source's file and deck link (``source.arbitrary``): the particles sampled
from the variables (``source.generic``) written as an RSSA file that reads back exactly, and
the deck reading it as a volume source (dummy surface + SSR TR=D)."""
import re

import numpy as np
import pytest

from mcnp_suite import siblings
from mcnp_suite.source import arbitrary as ss
from mcnp_suite.source import generic as G
from mcnp_suite.source import rssa

siblings.ensure_path()

DECK = """volume source
1  0  -1         imp:n=1
2  0   1 -10     imp:n=1
3  0  10         imp:n=0

1  so  10
2  pz  50
10 so  1000

mode n
nps 500
"""


def particles(n=500, **kw):
    return G.sample(G.DEFAULTS, n, seed=1, deck_text=DECK, **kw)


def test_dummy_surface_is_free():
    assert ss.dummy_surface(DECK) == 9999
    assert ss.dummy_surface(DECK.replace("10 so  1000", "10 so  1000\n9999 px 3")) == 10000
    assert particles().sid == 9999


def test_write_and_read_back(tmp_path):
    s = particles(5000, particle="p", strength=10)
    p = ss.write(s, str(tmp_path / "src.w"))
    f = rssa.read(p)
    h = f.header
    assert h.flavour == rssa.MCNP6 and h.np1 == -5000 and h.nrss == 5000 and h.aids_len == 128
    assert [(r.id, r.kst, r.params) for r in h.surfaces] == [(9999, rssa.KST["so"], [1.0])]
    d = rssa.decode(h, f.records)
    for k, a in [("x", s.x), ("y", s.y), ("z", s.z), ("u", s.u), ("v", s.v), ("w", s.w),
                 ("erg", s.erg)]:
        assert np.allclose(d[k], a, atol=1e-9, rtol=0), k          # (w: from u, v and a sign)
    assert (d["surface"] == 9999).all() and np.allclose(d["wgt"], 10)
    assert (d["history"] == np.arange(1, 5001)).all() and d["uncollided"].all()


def test_write_older_header_and_template(tmp_path):
    s = particles(100)
    p = ss.write(s, str(tmp_path / "a.w"), version="6.1", title="test")
    h = rssa.read(p).header
    assert h.aids_len == 80 and h.aids.startswith("test")
    q = ss.write(s, str(tmp_path / "b.w"), template=p)           # header from a file
    assert rssa.read(q).header.aids.startswith("test")
    s.sid = 12
    with pytest.raises(ValueError, match="SSW 12"):
        ss.write(s, str(tmp_path / "c.w"), template=p)


def test_cards_and_run_line(tmp_path):
    assert ss.ssr_card(9999, 998) == "SSR OLD=9999 TR=D998"
    deck = tmp_path / "d" / "deck.i"
    assert ss.run_line(str(deck), str(tmp_path / "d" / "src.w")) == "mcnp6 i=deck.i rssa=src.w"
    assert ss.run_line(None, "/x/src.w") == "mcnp6 i=<deck>.i rssa=/x/src.w"
    assert ss.ssr_in("x\n\nx\n\nssr old=3 tr=d5\n") == "ssr old=3 tr=d5" and ss.ssr_in("") is None


def test_the_deck_reads_the_file(tmp_path):
    deck = DECK.replace("nps 500", "sdef pos=0 0 0 erg=d1\nsi1 0 1\nsp1 0 1\nnps 500")
    new, notes = ss.use_in_deck(deck, {"path": "v.w", "surface": 9999, "n": 500})
    assert not re.search(r"(?im)^sdef|^si1|^sp1", new), new
    m = re.search(r"(?m)^SSR OLD=9999 TR=D(\d+)", new)
    t = re.search(rf"(?m)^SI{m.group(1)} L (\d+)", new).group(1)
    assert re.search(rf"(?m)^TR{t} 0 0 0", new) and re.search(r"(?m)^9999  so  1e-3", new)
    assert not notes
    from mcnpviz.csg import MCNPModel
    mdl = MCNPModel.from_string(new)
    assert 9999 in mdl.surfaces and set(mdl.cells) == {1, 2, 3}
    # linked again: the earlier cards go, one set stays
    again, _ = ss.use_in_deck(new, {"path": "w.w", "surface": 9999, "n": 500})
    assert again.count("SSR ") == 1 and again.count("9999  so") == 1 and "w.w" in again


def test_notes_on_the_deck():
    deck = DECK.replace("nps 500", "f5:n 0 0 100 1\nkcode 1000 1 10 20\nnps 700")
    _, notes = ss.use_in_deck(deck, {"path": "v.w", "surface": 9999, "n": 500})
    text = " ".join(notes)
    assert "DXTRAN" in text and "KCODE" in text and "NPS 700" in text
    assert ss.detectors_in("x\n\nx\n\nfir15:p 1 2 3\ndxt:n 0 0 0 1 2\n") == (["FIR15"], True)
