"""The PRINT card <-> the print-table ticks, and the Reports tab's catalogue cards."""
import random

from mcnp_suite.deck import cardio, cardspec
from mcnp_suite.deck import reports as R
from mcnp_suite.tabs import reports as P

DECK = "t\n1 0 -1\n2 0 1\n\n1 so 5\n\nnps 10\n"


def test_no_card_and_blank_card():
    assert R.printed(None) == R.DEFAULT
    assert R.printed([]) == R.EVERYTHING
    assert R.card(set(R.DEFAULT)) is None and R.card(set(R.EVERYTHING)) == []


def test_positive_and_negative_lists():
    assert R.card({40, 110, 150}) == ["40", "110", "150"]
    assert R.card(R.EVERYTHING - {70, 110, 170}) == ["-70", "-110", "-170"]
    assert R.card(R.EVERYTHING | {87}) == ["-1", "85", "87"]
    assert R.printed(["-160"]) == R.EVERYTHING - {160, 161, 162}
    assert R.printed(["87"]) == set()                     # 87 needs 85


def test_links():
    assert R.normalise({160}) == {160, 161, 162}
    assert R.normalise({161}) == set()
    assert R.normalise({87}) == {85, 87}


def test_round_trip_random_sets():
    rnd = random.Random(3)
    pool = sorted(R.CONTROLLABLE)
    for _ in range(500):
        w = R.normalise({v for v in pool if rnd.random() < rnd.random()})
        assert R.printed(R.card(w)) == w


def test_panel_reads_and_writes_the_deck():
    tokens, shown = P.current(DECK)
    assert tokens is None and shown == R.DEFAULT | R.BASIC
    text = cardio.put(DECK, "PRINT", R.card({40, 50}))
    tokens, shown = P.current(text)
    assert tokens == ["40", "50"] and shown == {40, 50} | R.BASIC
    assert P.wanted_from(P.selected_rows(shown)) == {40, 50}


def test_reports_cards():
    assert [c.key for c in cardspec.TABS["Reports"]] == ["PRDMP", "PTRAC", "TALNP"]
    assert [c.key for c in cardspec.TABS["Physics"]][-3:] == ["RAND", "LOST", "DBCN"]
    assert [c.key for c in cardspec.TABS["VR"]][:3] == ["NPS", "CTME", "STOP"]
    x6 = cardspec.find("DBCN").fields[5]
    assert x6.name == "x6" and x6.default == "80" and "underflow" in x6.label.lower()
    assert cardspec.find("DD").key == "DD"


def test_stop_rand_ptrac_written():
    from mcnp_suite.tabs import cards
    deck = "t\n1 0 -1 imp:n=1\n2 0 1 imp:n=0\n\n1 so 1\n\nnps 10\n"
    stop = cardspec.find("STOP")
    toks = cards.build_tokens(deck, "STOP", stop, {"_lead": "F14 0.01", "CTME": "60"})
    assert " ".join(toks) == "F14 0.01 CTME=60"
    rand = cardspec.find("RAND")
    assert " ".join(cards.build_tokens(deck, "RAND", rand, {"GEN": "8", "SEED": "123"})) == \
        "GEN=8 SEED=123"
    pt = cardspec.find("PTRAC")
    toks = cards.build_tokens(deck, "PTRAC", pt, {"FILE": "HDF5", "EVENT": "SRC,COL",
                                                  "TYPE": "N"})
    assert " ".join(toks) == "FILE=HDF5 EVENT=SRC,COL TYPE=N"
    st = cards.card_state(deck + "stop f14 0.01 ctme=60\n", "STOP", stop)
    assert st["values"]["_lead"].upper() == "F14 0.01" and st["values"]["CTME"] == "60"
