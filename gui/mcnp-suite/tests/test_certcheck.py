"""The full geometry check (geometry.certcheck): all of space, box by box, without lines —
it finds what the lines miss, gives volumes the lines only estimate, and is merged with
the lines' report; it runs in a process of its own (jobs.start_process)."""
import math
import time

import pytest

from mcnp_suite import jobs
from mcnp_suite.geometry import certcheck as CC
from mcnp_suite.geometry import check as CK

from test_geocheck import GOOD

# a 0.01 cm bubble in a 200 cm block and a lens-shaped overlap of two 0.05 cm pellets:
# far too small for 2,000 lines to cross
MISSED = """missed by lines
1 1 -1 -1 3 #4 imp:n=1 $ the block, a bubble cut out of it
2 0 1 imp:n=0
4 1 -1 -5 imp:n=1 $ a pellet that overlaps cell 6 by a sliver
6 1 -1 -6 imp:n=1

1 rpp -100 100 -100 100 -100 100
3 s 10 20 30 0.01
5 s -40 0 0 0.05
6 s -39.905 0 0 0.05

m1 1001 1
nps 10
"""

NESTED = """nested
1 0 -1 fill=1 imp:n=1 $ the box holds the lattice
2 0 1 imp:n=0
10 0 -10 11 -12 13 lat=1 u=1 imp:n=1
     fill=-1:1 -1:1 0:0 2 2 2 2 2 2 2 2 2
20 1 -1 -20 u=2 imp:n=1 $ pin
21 0 22 u=2 imp:n=1 $ water starts too far out: a gap

1 rpp -1.5 1.5 -1.5 1.5 -5 5
10 px 0.5
11 px -0.5
12 py 0.5
13 py -0.5
20 cz 0.3
22 cz 0.31

m1 1001 1
nps 10
"""


def _lens(r, d):
    """The volume two spheres of radius r, centres d apart, share."""
    return math.pi * (4 * r + d) * (2 * r - d) ** 2 / 12


def test_a_good_deck_is_proven_clean():
    r = CC.check(GOOD)
    assert r.method == "full" and r.clean and not r.unresolved_n and not r.stopped


def test_what_the_lines_miss_is_found_and_said():
    q = CK.check(MISSED, lines=2000)
    assert not q.problems                                    # the lines: nothing
    r = CC.check(MISSED)
    by = {p.key: p for p in r.problems}
    assert set(by) == {("gap", 0, ()), ("overlap", 0, (4, 6)), ("overlap", 0, (1, 6))}, by
    assert by[("gap", 0, ())].volume == pytest.approx(4 / 3 * math.pi * 0.01 ** 3, rel=0.01)
    assert by[("overlap", 0, (4, 6))].volume == pytest.approx(_lens(0.05, 0.095), rel=0.01)
    assert all(p.found == "full" and p.pieces for p in r.problems)
    m, new = CC.merge(q, r)
    assert m.method == "both" and sorted(p.key for p in new) == sorted(by)
    assert sorted(m.new) == sorted(by) and q.problems == []  # (the lines' report as it was)


def test_volumes_inside_lattices_and_a_lattice_miss():
    r = CC.check(NESTED)
    assert [p.key for p in r.problems] == [("gap", 2, ())]
    true = 9 * math.pi * (0.31 ** 2 - 0.3 ** 2) * 10           # nine pins, 10 cm tall
    assert r.problems[0].volume == pytest.approx(true, rel=0.01)
    small = NESTED.replace("fill=-1:1 -1:1 0:0 2 2 2 2 2 2 2 2 2", "fill=0:0 0:0 0:0 2")
    by = {p.key: p for p in CC.check(small).problems}
    miss = by[("lattice", 1, (10,))]                          # the box less one element
    assert miss.volume == pytest.approx(3 * 3 * 10 - 1 * 1 * 10, rel=0.01)


def test_merged_problems_take_the_full_volume_and_keep_the_lines():
    deck = GOOD.replace("2 0 1 -2", "2 0 4 -2").replace("1 so 5", "1 so 5\n4 so 4.99")
    q = CK.check(deck, lines=1500)
    r = CC.check(deck)
    m, new = CC.merge(q, r)
    assert not new and len(m.problems) == 1
    p = m.problems[0]
    assert p.key == ("overlap", 0, (1, 2)) and p.found == "both" and p.lines > 0
    assert p.volume == pytest.approx(4 / 3 * math.pi * (5 ** 3 - 4.99 ** 3), rel=0.01)


def test_the_full_check_runs_in_a_process_and_stops_when_asked():
    jid = jobs.start_process("check", "mcnp_suite.geometry.certcheck:run", MISSED, 60.0)
    j = jobs.get(jid)
    for _ in range(600):
        if j.status != "running":
            break
        time.sleep(0.1)
    assert j.status == "done", (j.status, j.error)
    assert isinstance(j.result, CK.Report) and len(j.result.problems) == 3
    assert any("1 of" in ln for ln in j.lines)               # its progress, line by line
    jid = jobs.start_process("check", "time:sleep", 30)       # (sleep(report, 30): an error,
    jobs.cancel(jid)                                          #  but killed before)
    j = jobs.get(jid)
    for _ in range(100):
        if j.status != "running":
            break
        time.sleep(0.05)
    assert j.status == "cancelled"


def test_a_deck_it_cant_read_is_said_without_a_traceback(capsys):
    jid = jobs.start_process("check", "mcnp_suite.geometry.certcheck:run", "x\n1 0 -99 imp:n=1",
                             10.0)
    j = jobs.get(jid)
    for _ in range(300):
        if j.status != "running":
            break
        time.sleep(0.05)
    assert j.status == "error" and j.error
    assert "Traceback" not in capsys.readouterr().err
