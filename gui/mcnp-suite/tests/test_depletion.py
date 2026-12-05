"""Depletion of a deck's materials: the S_N plan of the MCNP steps (predictor-corrector, the
step error held to 5 %) over a history of irradiation and cooling, the MCNP steps (rate
tallies with E bins, MCTAL, transmuted materials), isomeric branching, a KCODE deck at a
power, and repeated structures split per placement. Every deck has several cells:

* depletion3.i      three He-3 cells: a dense block, a thin gas, a plate thinner than a voxel
                    (He-3 (n,p) burns out under a strong source; tritium decays back)
* depletion_kcode.i a U-235 core and shell at a power (needs a U-235 table: set
                    SUITE_TEST_U235 to a folder holding 92235.710nc)
* lattice_unfold.i  a 3×3 lattice of pins placed twice
* core_zones.i      a 5×5 core of 3×3-pin assemblies (two designs), zoned
"""
import math
import os
from pathlib import Path

import numpy as np
import pytest

from mcnp_suite.geometry import unfold as U
from mcnp_suite.nucdata import xsdir as xsd
from mcnp_suite.runs import deterministic as D
from mcnp_suite.source import decay
from mcnp_suite.source import depletion as P

DATA = Path(__file__).parent / "data"
ACE = Path(__file__).resolve().parents[3] / "ordinates" / "tests" / "data"
DECK = (DATA / "depletion3.i").read_text()
LATTICE = (DATA / "lattice_unfold.i").read_text()
CORE = (DATA / "core_zones.i").read_text()
YEAR = 3.156e7
HISTORY = [P.Period("irradiate", YEAR), P.Period("cool", YEAR),
           P.Period("irradiate", YEAR, 0.5)]
STRENGTH = 1e19
needs_he3 = pytest.mark.skipif(not (ACE / "2003.710nc").exists(),
                               reason="needs the ordinates package's test tables")


@pytest.fixture(scope="module")
def xsdir(tmp_path_factory):
    p = tmp_path_factory.mktemp("xs") / "xsdir"
    p.write_text(f"datapath={ACE}\natomic weight ratios\n 2003 2.989032\ndirectory\n"
                 " 2003.71c 2.989032 2003.710nc 0 1 1 0 0 0 2.5301e-08\n")
    return str(p)


def settings(deck=DECK):
    s = D.apply_preset(D.defaults(deck), "forward")
    s.update(cells=[8, 8, 8], groups_n=6, thermal_groups=1, pn=1, quadrature="qr2x2",
             tol=1e-5)
    return s


@pytest.fixture(scope="module")
def cache(tmp_path_factory):
    return str(tmp_path_factory.mktemp("c"))


@pytest.fixture(scope="module")
def plan(xsdir, cache):
    if not (ACE / "2003.710nc").exists():
        pytest.skip("needs the ordinates package's test tables")
    return P.plan(DECK, settings(), xsdir, P.Norm("source", STRENGTH), HISTORY,
                  log=lambda m: None, cache=cache)


# ============================================================================ the plan
@needs_he3
def test_plan_follows_the_history(plan):
    st = plan.steps
    assert plan.times()[-1] == pytest.approx(3 * YEAR) and st[0].start == 0
    assert sum(s.length for s in st) == pytest.approx(3 * YEAR)
    kinds = [s.kind for s in st]
    cool = kinds.index("cool")
    assert kinds.count("cool") == 1 and st[cool].start == pytest.approx(YEAR)
    assert st[cool].length == pytest.approx(YEAR)                 # one decay step
    assert all(s.level == 1 for s in st[:cool]) and all(s.level == 0.5 for s in st[cool + 1:])
    assert all(s.error <= P.TOL for s in st)
    irr = [s for s in st if s.kind == "irradiate"]
    assert irr[1].length > irr[0].length                          # grows while the error is small
    assert plan.solves == 2 * len(irr) + sum(s.redone for s in irr)
    assert any(s.flux_change > 0.01 for s in irr)                 # burning out lets the flux rise


@needs_he3
def test_every_cell_depletes_on_its_own(plan):
    assert plan.cells == [1, 2, 3] and not plan.notes             # the thin plate too
    v = plan.volumes                                              # sampled (no VOL)
    assert v[1] == pytest.approx(2048, rel=0.03) and v[2] == pytest.approx(1536, rel=0.03)
    assert v[3] == pytest.approx(25.6, rel=0.12)
    cool = [s.kind for s in plan.steps].index("cool")
    for c in plan.cells:
        he3 = [g[c]["He-3"] for g in plan.guide[:cool + 1]]
        assert all(b < a for a, b in zip(he3, he3[1:]))           # burns while irradiated
        assert plan.guide[cool][c]["H-3"] > 0                     # (n,p) makes tritium
        a, b = plan.guide[cool], plan.guide[cool + 1]             # cooling: H-3 -> He-3 only
        lam = math.log(2) / decay.half_life("H-3")
        assert b[c]["H-3"] / a[c]["H-3"] == pytest.approx(math.exp(-lam * YEAR), rel=1e-4)
        assert b[c]["He-3"] + b[c]["H-3"] == pytest.approx(a[c]["He-3"] + a[c]["H-3"],
                                                           rel=1e-9)
    burnt = {c: 1 - plan.guide[cool][c]["He-3"] / plan.guide[0][c]["He-3"] for c in plan.cells}
    assert len({round(x, 4) for x in burnt.values()}) == 3        # each its own flux


@needs_he3
def test_a_tighter_tolerance_takes_more_steps(xsdir, cache):
    one = [P.Period("irradiate", YEAR)]
    loose = P.plan(DECK, settings(), xsdir, P.Norm("source", STRENGTH), one,
                   log=lambda m: None, cache=cache)
    tight = P.plan(DECK, settings(), xsdir, P.Norm("source", STRENGTH), one, tol=0.005,
                   log=lambda m: None, cache=cache)
    assert len(tight.steps) > len(loose.steps)
    assert all(s.error <= 0.005 for s in tight.steps)


@needs_he3
def test_only_the_materials_that_deplete(xsdir, cache):
    deck = DECK.replace("2  1 -0.05  -2", "2  2 -0.05  -2").replace("m1  2003 1",
                                                                  "m1  2003 1\nm2  2003 1")
    p = P.plan(deck, settings(deck), xsdir, P.Norm("source", STRENGTH),
               [P.Period("irradiate", 86400.0)], materials=[1], log=lambda m: None,
               cache=cache)
    assert p.cells == [1, 3]


def test_the_plan_refuses_what_it_cannot_deplete():
    P.check_cells(LATTICE, None, P.Norm("source", 1.0))          # repeated: their average
    kc = (DATA / "depletion_kcode.i").read_text().replace("2  1 -18.7", "2  2 -18.7") \
        + "m2  92235 1\n"
    with pytest.raises(ValueError, match="M2 .* doesn't deplete"):
        P.check_cells(kc, [1], P.Norm("power", 1e6))
    P.check_cells(kc, [1, 2], P.Norm("power", 1e6))


# ============================================================================ MCNP steps
def _mctal(tallies, kcode=None):
    """A MCTAL: tallies [(id, vals (FM bins × E bins + total), E upper bounds (MeV))]."""
    out = ["mcnp       6.3   01/01/26 00:00:00     2          1000        0", " t",
           f"ntal {len(tallies)}", "  " + " ".join(str(t[0]) for t in tallies)]
    for tid, vals, ebins in tallies:
        vals = np.atleast_2d(np.asarray(vals, float))
        nm, ne = vals.shape
        out += [f"tally {tid:>4}    1    0    0", "f        1", "    0",
                "d        1", "u        0", "s        0", f"m        {nm}", "c        0"]
        if ebins:
            out += [f"et       {len(ebins) + 1}"]
            out += ["  " + " ".join(f"{e:.5E}" for e in ebins[k:k + 6])
                    for k in range(0, len(ebins), 6)]
        else:
            out += ["e        0"]
        out += ["t        0", "vals"]
        vv = [f"{v:.8E} 0.0100" for v in vals.ravel()]
        out += ["  " + "  ".join(vv[k:k + 4]) for k in range(0, len(vv), 4)]
        out += [f"tfc    1       1       1       1       1       1       1       "
                f"{ne if ebins else 1}       1",
                "         1000  1.0E+00  1.0E-03  1.0E+00"]
    if kcode is not None:
        out += ["kcode    1    0   19", "  " + "  ".join(f"{k:.5E}" for k in [kcode] * 19)]
    return "\n".join(out) + "\n"


def _rates_mctal(st, per_mt, groups=None):
    """Step st's MCTAL: every FM bin (tab, mt) at ``per_mt[mt]`` (per source particle,
    b/cm²), spread over the E bins as ``groups`` (rising) or evenly."""
    eb = [e / 1e6 for e in sorted(st.bounds)[1:]]
    tal = []
    for k, cell in enumerate(sorted(st.numbers)):
        cb = st.bins.get(cell)
        if not cb:
            continue
        rows = []
        for _, mt in cb:
            v = per_mt.get(mt, 0.0)
            g = np.asarray(groups if groups is not None else np.ones(len(eb)), float)
            rows.append(list(v * g / g.sum()) + [v])
        tal.append((st.tally + 10 * k, rows, eb))
    return _mctal(tal)


PER_MT = {102: 2e-4, 103: 5e-3, 104: 1e-5, 16: 1e-6}


@needs_he3
def test_mcnp_steps_through_the_history(xsdir, plan, tmp_path):
    X = xsd.load(xsdir)
    d, st, notes = P.start(DECK, plan, X)
    assert "c ---- depletion materials" in d and "c ---- depletion rate tallies" in d
    for c in (1, 2, 3):                                           # a material per cell
        assert f"\nM{plan.numbers[c]} 2003.71c 1.000000e+00 $ cell {c}" in d
        assert st.bins[c] == [("2003.71c", 102), ("2003.71c", 103), ("2003.71c", 104)]
    assert d.count(f"F{st.tally}:n") == 1 and f"F{st.tally + 20}:n" in d
    assert f"E{st.tally}" in d and len(plan.bounds) == 7         # E bins on the S_N groups
    k = 0
    while st.step < len(st.steps):
        s = st.steps[st.step]
        before = {c: dict(a) for c, a in st.inventories[-1].items()}
        if s["kind"] == "cool":
            assert "depletion rate tallies" not in d              # no run, no tallies
            d, st, notes = P.advance(d, st, None, X)
            for c in before:
                lam = math.log(2) / decay.half_life("H-3")
                assert st.inventories[-1][c]["H-3"] == pytest.approx(
                    before[c]["H-3"] * math.exp(-lam * s["length"]), rel=1e-6)
        else:
            m = tmp_path / f"m{k}"
            m.write_text(_rates_mctal(st, PER_MT))
            d, st, notes = P.advance(d, st, str(m), X)
            scale = STRENGTH * s["level"] * P.BARN
            want = P.transmute(before[2], {"He-3": {mt: PER_MT[mt] * scale
                                                    for mt in (102, 103, 104)}}, s["length"])
            for n in ("He-3", "H-3", "H-2"):
                assert st.inventories[-1][2][n] == pytest.approx(want[n], rel=1e-6)
        k += 1
        assert d.count("c ---- depletion materials") == 1
    assert st.step == len(plan.steps) and len(st.inventories) == len(plan.steps) + 1
    assert "end, t = 9.468e+07 s" in d and "depletion rate tallies" not in d
    again = P.State.from_dict(st.as_dict())
    assert again.inventories[-1][3] == st.inventories[-1][3] and again.steps == st.steps


@needs_he3
def test_a_run_of_another_deck_is_refused(xsdir, plan, tmp_path):
    X = xsd.load(xsdir)
    d, st, _ = P.start(DECK, plan, X)
    eb = [e / 1e6 for e in sorted(st.bounds)[1:]]
    (tmp_path / "m").write_text(_mctal([(st.tally, [[1e-3] * (len(eb) + 1)] * 2, eb)]))
    with pytest.raises(ValueError, match="FM bins"):
        P.advance(d, st, str(tmp_path / "m"), X)
    with pytest.raises(ValueError, match="give its run's MCTAL"):
        P.advance(d, st, None, X)


def _state(cells, bins, atoms, bounds, norm, volumes=None):
    return P.State(steps=[{"start": 0.0, "length": 86400.0, "kind": "irradiate", "level": 1.0,
                           "error": 0, "limited_by": "", "redone": 0, "flux_change": 0,
                           "k": None}],
                   norm=norm, numbers={c: 1000 + c for c in cells}, libs={c: "71c" for c in cells},
                   volumes=volumes or {c: 1.0 for c in cells}, bounds=bounds, step=0,
                   inventories=[{c: dict(atoms) for c in cells}], tally=14,
                   bins={c: list(bins) for c in cells})


def test_capture_branches_to_the_isomer_by_the_spectrum(tmp_path):
    if not decay.branching_data().get("Am-241"):
        pytest.skip("no branching data (data/decay/branching.json.gz)")
    bounds = [2e7, 1e5, 1.0, 1e-5]                                # eV, falling (as S_N's)
    st = _state([1, 2], [("95241.71c", 102)], {"Am-241": 1e21}, bounds,
                {"mode": "source", "value": 1e12, "q": 200.0})
    eb = [e / 1e6 for e in sorted(bounds)[1:]]                    # rising, as MCTAL's
    thermal, fast = [1.0, 1e-6, 1e-6], [1e-6, 1e-6, 1.0]
    m = tmp_path / "m"
    m.write_text(_mctal([(14, [list(np.array(thermal) * 1e-3) + [1e-3]], eb),
                         (24, [list(np.array(fast) * 1e-3) + [1e-3]], eb)]))
    rates, prods, worst, k, _ye = P.read_rates(str(m), st)
    assert rates[1]["Am-241"][102] == pytest.approx(1e-3 * P.BARN * 1e12)
    th, fa = prods[1]["Am-241"][102], prods[2]["Am-241"][102]
    assert sum(th.values()) == pytest.approx(1) and set(th) == {"Am-242", "Am-242m"}
    assert th["Am-242m"] == pytest.approx(decay.branch("Am-241", 102, sorted(bounds),
                                                       thermal)["Am-242m"])
    assert 0.05 < th["Am-242m"] < 0.2 and fa["Am-242m"] != pytest.approx(th["Am-242m"])
    inv = P.transmute(st.inventories[0][1], rates[1], 3600.0, prods[1])
    made = inv.get("Am-242m", 0) + inv.get("Am-242", 0) + inv.get("Cm-242", 0) \
        + inv.get("Pu-242", 0)
    assert inv["Am-242m"] / made == pytest.approx(th["Am-242m"], rel=1e-3)   # (141 y: kept)


def test_a_kcode_run_is_scaled_to_the_power(tmp_path):
    st = _state([1, 2], [("92235.71c", 18), ("92235.71c", 102)], {"U-235": 4.8e22}, [],
                {"mode": "power", "value": 1e6, "q": 200.0}, volumes={1: 512.0, 2: 2232.0})
    st.steps[0]["level"] = 0.5
    m = tmp_path / "m"
    m.write_text(_mctal([(14, [[2e-4], [4e-5]], []), (24, [[5e-5], [1e-5]], [])],
                        kcode=1.0123))
    rates, prods, worst, k, _ye = P.read_rates(str(m), st)
    fis = sum(st.volumes[c] * 4.8e22 * rates[c]["U-235"][18] for c in (1, 2))
    assert fis * 200 * P.MEV == pytest.approx(0.5e6)              # W, at level 0.5
    assert rates[1]["U-235"][102] / rates[1]["U-235"][18] == pytest.approx(0.2)
    assert k == pytest.approx(1.0123)


def test_fission_yields_at_the_spectrum_s_mean_energy(tmp_path):
    """Each region's yields are interpolated (as in Data › Fission yields) at its fissions'
    mean incident energy: a fast region makes more of the valley between the humps."""
    if not decay.yield_data().get("U-235"):
        pytest.skip("no fission yields (data/decay/yields.json.gz)")
    bounds = [2e7, 1e5, 1.0, 1e-5]                                # eV, falling (as S_N's)
    st = _state([1, 2], [("92235.71c", 18)], {"U-235": 1e21}, bounds,
                {"mode": "source", "value": 1e12, "q": 200.0})
    eb = [e / 1e6 for e in sorted(bounds)[1:]]
    thermal, fast = [1.0, 1e-9, 1e-9], [1e-9, 1e-9, 1.0]
    m = tmp_path / "m"
    m.write_text(_mctal([(14, [list(np.array(thermal) * 1e-3) + [1e-3]], eb),
                         (24, [list(np.array(fast) * 1e-3) + [1e-3]], eb)]))
    rates, _p, _w, _k, ye = P.read_rates(str(m), st)
    assert ye[1]["U-235"] < 0.01 and ye[2]["U-235"] == pytest.approx(
        decay.fission_energy(sorted(bounds), fast))
    assert ye[2]["U-235"] == pytest.approx(math.sqrt(1e5 * 2e7), rel=1e-3)
    # the yields used: the Data tab's interpolation at that energy
    from mcnp_suite.nucdata import nuclide_data as ND
    at = ND.fission_yields("U-235", [ye[2]["U-235"]])["sets"][-1]["ind"]
    assert decay.yields_at("U-235", ye[2]["U-235"]) == pytest.approx(at)
    # A = 118 (the valley) over a second: its atoms are its chain yield × fissions
    inv = {c: P.transmute(st.inventories[0][c], rates[c], 1.0, None, ye[c]) for c in (1, 2)}
    a118 = {c: sum(v for n, v in inv[c].items() if decay.nuclide_za(n)[1] == 118)
            for c in (1, 2)}
    chain = lambda E: sum(v for n, v in decay.yields_at("U-235", E).items()     # noqa: E731
                          if decay.nuclide_za(n)[1] == 118)
    ratio = chain(ye[2]["U-235"]) / chain(ye[1]["U-235"])
    assert ratio > 5 and a118[2] / a118[1] == pytest.approx(ratio, rel=0.02)
    # no energy: at 0.0253 eV, as before
    plain = P.transmute(st.inventories[0][2], rates[2], 1.0)
    assert sum(v for n, v in plain.items() if decay.nuclide_za(n)[1] == 118) == \
        pytest.approx(a118[1], rel=0.02)


def test_fission_energy_and_interpolation():
    assert decay.fission_energy([1e6, 1e2, 1e-5], [0.0, 1.0]) == pytest.approx(
        math.sqrt(1e2 * 1e-5))
    assert decay.fission_energy([1e6, 1e2, 1e-5], [1.0, 1.0]) == pytest.approx(
        0.5 * (1e4 + math.sqrt(1e-3)))
    assert decay.fission_energy([1, 2], [0.0]) is None
    sets = [{"E": 0.0253, "ind": {"a": 1.0}}, {"E": 5e5, "ind": {"a": 0.0, "b": 2.0}}]
    assert decay.interpolate_yields(sets, 2.5e5, ("ind",))["ind"] == pytest.approx(
        {"a": 0.5, "b": 1.0}, rel=1e-6)
    assert decay.interpolate_yields(sets, 1e-3, ("ind",))["ind"] == {"a": 1.0}
    assert decay.interpolate_yields(sets, 1e7, ("ind",))["ind"] == {"a": 0.0, "b": 2.0}


U235 = os.environ.get("SUITE_TEST_U235", "")


@pytest.mark.skipif(not (Path(U235) / "92235.710nc").exists(),
                    reason="set SUITE_TEST_U235 to a folder with 92235.710nc")
def test_kcode_plan_at_a_power(tmp_path):
    deck = (DATA / "depletion_kcode.i").read_text()
    xs = tmp_path / "xsdir"
    xs.write_text(f"datapath={U235}\natomic weight ratios\n 92235 233.0248\ndirectory\n"
                  " 92235.71c 233.024800 92235.710nc 0 1 1 0 0 0 2.5301e-08\n")
    s = settings(deck)
    s.update(cells=[6, 6, 6], groups_n=4, thermal_groups=1)
    days = 10 * 86400.0
    p = P.plan(deck, s, str(xs), P.Norm("power", 1e6), [P.Period("irradiate", days)],
               log=lambda m: None, cache=str(tmp_path))
    assert p.cells == [1, 2] and all(0.5 < st.k < 1.5 for st in p.steps)
    fissions = 1e6 * days / (200 * P.MEV)
    used = sum(p.volumes[c] * (p.guide[0][c]["U-235"] - p.guide[-1][c]["U-235"])
               for c in p.cells)
    assert fissions < used < 1.6 * fissions                       # fission + capture
    assert all(p.guide[-1][c].get("Cs-137", 0) > 0 for c in p.cells)


# ============================================================================ repeated structures
def test_shared_universes_are_found():
    assert U.shared(LATTICE, [1]) == [{"universe": 1, "placements": 18, "cells": [1]}]
    assert U.shared(LATTICE, [2]) == [{"universe": 1, "placements": 18, "cells": [2]}]
    assert U.shared(LATTICE.replace("u=1 imp:n=1           $ fuel", "u=1 imp:n=1 $ fuel"),
                    [99]) == []


def test_unfold_gives_every_placement_its_own_cells():
    from mcnp_suite.siblings import ensure_path
    ensure_path()
    from mcnpcsg.model import MCNPModel
    out, rep = U.unfold(LATTICE, [1])
    assert rep["universes"] == 18 and rep["cells"] == 35
    assert any("F4 names cell 1" in n for n in rep["notes"])
    m = MCNPModel.from_string(out)
    seen = {}
    for x0 in (0.0, 10.0):                                        # both lattices, every pin
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                loc = m.locate(x0 + 1.2 * i, 1.2 * j, 0.0)
                assert m.cells[loc.cell].mat == 1
                seen[loc.cell] = (x0, i, j)
                w = m.locate(x0 + 1.2 * i + 0.5, 1.2 * j + 0.5, 0.0)   # the water around
                assert m.cells[w.cell].mat == 2
    assert len(seen) == 18 and 1 in seen                          # the first keeps its cells
    assert U.shared(out, [1]) == []
    again, rep2 = U.unfold(out, [1])
    assert again == out and rep2["cells"] == 0
    assert "fill=11 (10 0 0)" in out                              # the transform kept


def test_unfold_keeps_per_cell_cards_complements_and_like():
    deck = """per-cell data cards, #n and LIKE n BUT in a universe placed twice
1 1 -10.0 -1 u=1
2 2 -1.0 #1 u=1
7 LIKE 2 BUT tmp=3e-8
3 0 -2 fill=1
4 0 -3 fill=1 (5 0 0)
5 2 -1.0 2 3 -4
6 0 4

1 so 0.5
2 so 1
3 s 5 0 0 1
4 so 20

m1 92235 1
m2 1001 2 8016 1
imp:n 1 1 1 1 1 0 1
vol 1 2 3 4 5 6 7
"""
    out, rep = U.unfold(deck)
    assert rep["source"] == {1001: 1, 1002: 2, 1003: 7}
    assert "4 0 -3 fill=2 (5 0 0)" in out
    assert "1002 2 -1.0 #1001 u=2" in out and "1003 LIKE 1002 BUT tmp=3e-8 u=2" in out
    assert "VOL 1 2 3 4 5 6 7 1 2 3" in out and "IMP:N 1 4R 0 1 3R" in out
    with pytest.raises(ValueError, match="data block"):
        U.unfold(deck.replace("vol 1 2 3 4 5 6 7", "u 1 1 0 0 0 0 1"))


# ============================================================================ materials
@needs_he3
def test_materials_keep_what_has_a_table(xsdir):
    X = xsd.load(xsdir)
    rows, left = P.transport_rows({"He-3": 1e22, "H-3": 1e20, "Li-7": 1e-3}, "71c", X)
    assert rows == [("2003.71c", 1e22)]
    assert "no transport table" in left["H-3"] and "Li-7" not in left   # (below the floor)


# ============================================================================ zones
def core_settings():
    s = settings(CORE)
    s.update(sample=4, lo=[-20, -20, -6], hi=[20, 20, 6], cells=[20, 20, 2], groups_n=4)
    return s


@pytest.fixture(scope="module")
def zoned(xsdir, cache):
    if not (ACE / "2003.710nc").exists():
        pytest.skip("needs the ordinates package's test tables")
    return P.plan(CORE, core_settings(), xsdir, P.Norm("source", STRENGTH),
                  [P.Period("irradiate", YEAR)], materials=[1], log=lambda m: None,
                  cache=cache, zoning={"level": 40, "tol": 0.10})


def test_multiplicity_and_levels():
    m = U.multiplicity(CORE)
    assert m[1] == 20 * 9 + 8 and m[3] == 1 and m[10] == 20 and m[40] == 1 and m[30] == 1
    lv = U.levels(CORE, [1])
    assert lv[0]["cell"] == 40 and lv[0]["elements"] == 21 and lv[0]["designs"] == [2, 5]


def test_zones_share_one_copy_of_each_universe():
    from mcnp_suite.siblings import ensure_path
    ensure_path()
    from mcnpcsg.model import MCNPModel
    zone_of = {n: (0 if n != 12 else 1) for n in range(25)}        # the centre: its own
    out, rep = U.unfold_zones(CORE, 40, lambda n: zone_of[n], [1])
    m = U.multiplicity(out)
    assert m[1] == 20 * 9 and m[3] == 1                             # zone 0 keeps the originals
    copy = [c for c in rep["zones"][1] if rep["source"].get(c) == 1]
    assert len(copy) == 1 and m[copy[0]] == 8                       # the centre's own pins
    model = MCNPModel.from_string(out)
    assert model.locate(3.6, 0, 0).cell == 1 and model.locate(1.2, 0, 0).cell == copy[0]
    with pytest.raises(ValueError, match="placed more than once"):
        U.unfold_zones(LATTICE, 10, None, [1])


@needs_he3
def test_assemblies_are_grouped_into_zones(zoned):
    z = zoned.zoning
    assert z["level"] == 40 and len(z["zones"]) < 21              # fewer zones than elements
    assert all(x["spread"] <= 0.10 for x in z["zones"])
    designs = {x["design"] for x in z["zones"]}
    assert designs == {2, 5} and [x["elements"] for x in z["zones"] if x["design"] == 5] == \
        [[[0, 0, 0]]]                                               # the other design: alone
    sym = next(x["elements"] for x in z["zones"] if [0, -1, 0] in x["elements"])
    assert sorted(sym) == [[-1, 0, 0], [0, -1, 0], [0, 1, 0], [1, 0, 0]]   # the source's ring
    assert "→ %d zones" % len(z["zones"]) in zoned.notes[0]
    # the zoned regions: one per zone and depleting cell, their volume all their elements'
    assert len(zoned.cells) == len(z["zones"]) + 1                  # (+ the centre pin's own)
    assert sum(v for c, v in zoned.volumes.items() if c != 3) == pytest.approx(
        188 * math.pi * 0.16 * 10, rel=0.05)
    assert all(s.limited_by.startswith("cell ") and " in [" in s.limited_by
               for s in zoned.steps)


@needs_he3
def test_zoned_mcnp_steps(xsdir, zoned, tmp_path):
    X = xsd.load(xsdir)
    d, st, notes = P.start(CORE, zoned, X)
    assert d.count("(zone ") == len(zoned.zoning["zones"]) - 2      # (a design's first: as written)
    assert st.counts[1] == 9 * len(next(x["elements"] for x in zoned.zoning["zones"]
                                        if x["design"] == 2))
    with pytest.raises(ValueError, match="changed since the plan"):
        P.start(CORE + "c edited\n", zoned, X)
    # MCNP's F4 of a cell placed n times is n × their average: divided by n
    m = tmp_path / "m"
    m.write_text(_rates_mctal(st, PER_MT))
    rates, *_ = P.read_rates(str(m), st)
    one = rates[3]["He-3"][103]                                     # the centre pin: once
    assert rates[1]["He-3"][103] == pytest.approx(one / st.counts[1])
