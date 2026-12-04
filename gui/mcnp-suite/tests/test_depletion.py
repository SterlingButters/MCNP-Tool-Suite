"""Depletion of the deck's materials: the S_N plan of the MCNP steps (predictor-corrector,
the step error held to 5 %) and the MCNP steps (rate tallies, MCTAL, transmuted materials).
Runs on the ordinates package's He-3 table: He-3 (n,p) burns out under a strong source."""
from pathlib import Path

import pytest

from mcnp_suite.nucdata import xsdir as xsd
from mcnp_suite.runs import deterministic as D
from mcnp_suite.source import depletion as P

ACE = Path(__file__).resolve().parents[3] / "ordinates" / "tests" / "data"
DECK = (Path(__file__).parent / "gui" / "data" / "he3.i").read_text()
pytestmark = pytest.mark.skipif(not (ACE / "2003.710nc").exists(),
                                reason="needs the ordinates package's test tables")
YEAR = 3.156e7


@pytest.fixture(scope="module")
def xsdir(tmp_path_factory):
    p = tmp_path_factory.mktemp("xs") / "xsdir"
    p.write_text(f"datapath={ACE}\natomic weight ratios\n 2003 2.989032\ndirectory\n"
                 " 2003.71c 2.989032 2003.710nc 0 1 1 0 0 0 2.5301e-08\n")
    return str(p)


def settings():
    s = D.apply_preset(D.defaults(DECK), "forward")
    s.update(cells=[8, 8, 8], groups_n=6, thermal_groups=1, pn=1, quadrature="qr2x2",
             tol=1e-5)
    return s


@pytest.fixture(scope="module")
def plan(xsdir, tmp_path_factory):
    return P.plan(DECK, settings(), xsdir, 1e19, YEAR, log=lambda m: None,
                  cache=str(tmp_path_factory.mktemp("c")))


def test_plan_covers_the_time_with_steps_under_the_tolerance(plan):
    st = plan.steps
    assert st[0].start == 0 and plan.times()[-1] == YEAR
    assert sum(s.length for s in st) == pytest.approx(YEAR)
    assert all(s.error <= P.TOL for s in st)
    assert st[1].length > st[0].length                    # grows while the error is small
    assert plan.solves == 2 * len(st)                     # start + predicted end per step
    he3 = [g[1]["He-3"] for g in plan.guide]
    assert all(b < a for a, b in zip(he3, he3[1:]))       # He-3 burns
    assert plan.guide[-1][1]["H-3"] > 0                   # (n,p) makes tritium
    assert any(s.flux_change > 0.01 for s in st)          # burning out lets the flux rise
    assert all(s.limited_by.startswith("cell 1:") for s in st)


def test_a_tighter_tolerance_takes_more_steps(xsdir, plan, tmp_path):
    tight = P.plan(DECK, settings(), xsdir, 1e19, YEAR, tol=0.002, log=lambda m: None,
                   cache=str(tmp_path))
    assert len(tight.steps) > len(plan.steps)
    assert all(s.error <= 0.002 for s in tight.steps)
    assert sum(s.redone for s in tight.steps) >= 0


def _mctal(tallies):
    out = ["mcnp       6.3   01/01/26 00:00:00     2          1000        0", " t",
           f"ntal {len(tallies)}", "  " + " ".join(str(t[0]) for t in tallies)]
    for tid, vals in tallies:
        out += [f"tally {tid:>4}    1    0    0", "     x", "f        1", "    0",
                "d        1", "u        0", "s        0", f"m        {len(vals)}",
                "c        0", "e        0", "t        0", "vals"]
        vv = [f"{v:.8E} 0.0100" for v in vals]
        out += ["  " + "  ".join(vv[k:k + 4]) for k in range(0, len(vv), 4)]
        out += ["tfc    1       1       1       1       1       1       1       1       1",
                "         1000  1.0E+00  1.0E-03  1.0E+00"]
    return "\n".join(out) + "\n"


def test_mcnp_steps_write_tallies_read_rates_and_transmute(xsdir, plan, tmp_path):
    X = xsd.load(xsdir)
    d0, st, notes = P.start(DECK, plan, X)
    assert "c ---- depletion materials" in d0 and "c ---- depletion rate tallies" in d0
    m = plan.numbers[1]
    assert f"\nM{m} 2003.71c 1.000000e+00 $ cell 1" in d0
    assert any(ln.startswith(f"1  {m} 0.0") for ln in d0.splitlines())   # atoms/b-cm
    assert st.bins[1] == [("2003.71c", 102), ("2003.71c", 103), ("2003.71c", 104)]
    assert f"FM{st.tally}" in d0 and "(1 " in d0
    # MCNP's rates (here: the S_N ones, written as MCTAL values per source particle)
    regions = [P.Region(c, 0, 0, 0, a, plan.libs[c]) for c, a in plan.guide[0].items()]
    deck0, _ = P.write_materials(DECK, regions, plan.numbers, X)
    rt, _ = P.sn_rates(deck0, settings(), xsdir, plan.strength, regions, plan.numbers,
                       cache=str(tmp_path))
    vals = [rt.by_cell[1]["He-3"].get(mt, 0.0) / P.BARN / plan.strength
            for _, mt in st.bins[1]]
    (tmp_path / "m0").write_text(_mctal([(st.tally, vals)]))
    d1, st, notes = P.advance(d0, st, str(tmp_path / "m0"), X)
    assert st.step == 1 and len(st.inventories) == 2
    want = P.transmute(plan.guide[0][1], rt.by_cell[1], plan.steps[0].length)
    for n in ("He-3", "H-3", "H-2"):
        assert st.inventories[1][1][n] == pytest.approx(want[n], rel=1e-6)
    assert d1.count("c ---- depletion materials") == 1 and d1.count(f"F{st.tally}:n") == 1
    assert "step 2 of" in d1
    # the state round trip, and a run of another deck refused
    again = P.State.from_dict(st.as_dict())
    assert again.inventories[1][1] == st.inventories[1][1] and again.bins == st.bins
    (tmp_path / "m1").write_text(_mctal([(st.tally, vals[:2])]))
    with pytest.raises(ValueError, match="FM bins"):
        P.advance(d1, st, str(tmp_path / "m1"), X)


def test_materials_keep_what_has_a_table(xsdir):
    X = xsd.load(xsdir)
    rows, left = P.transport_rows({"He-3": 1e22, "H-3": 1e20, "Li-7": 1e-3}, "71c", X)
    assert rows == [("2003.71c", 1e22)]
    assert "no transport table" in left["H-3"] and "Li-7" not in left   # (below the floor)
