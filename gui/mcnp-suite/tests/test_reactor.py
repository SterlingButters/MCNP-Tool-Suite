"""Reactor outputs: the core found in the deck, the tallies written for it, its shape and
geometric buckling, the group constants / material buckling read back from a MCTAL file
(checked against the formulas), and the source rate at a power."""
import math

import pytest

from mcnp_suite import deck as D
from mcnp_suite.runs import mctal, reactor

BARE = """bare core
1 1 -2.0 -1 -2 3 imp:n=1 $ core
2 0 1:2:-3 imp:n=0

1 cz 50
2 pz 50
3 pz -50

m1 92235.80c -0.03 1001.80c -0.10 8016.80c -0.87 $ fuel solution
kcode 1000 1 10 50
ksrc 0 0 0
f4:n 1
"""

LATTICE = """pins in water
1 0 -1 -2 3 fill=4 imp:n=1 $ core
2 3 -1.0 1 -9 -2 3 imp:n=1 $ reflector
3 0 9:2:-3 imp:n=0
10 1 -10.4 -10 u=1 imp:n=1 $ fuel pin
11 2 -6.5 10 -11 u=1 imp:n=1
12 3 -1.0 11 u=1 imp:n=1
30 0 -30 31 -32 33 lat=1 u=3 imp:n=1
     fill=-1:1 -1:1 0:0 1 1 1 1 1 1 1 1 1
31 0 -34 35 -36 37 fill=3 u=4 imp:n=1
32 3 -1.0 34:-35:36:-37 u=4 imp:n=1

1 cz 2.5
2 pz 30
3 pz -30
9 cz 20
10 cz 0.41
11 cz 0.475
30 px 0.63
31 px -0.63
32 py 0.63
33 py -0.63
34 px 1.89
35 px -1.89
36 py 1.89
37 py -1.89

m1 92235 0.04 92238 0.96 8016 2 $ fuel
m2 40000 1 $ zircaloy
m3 1001 2 8016 1 $ water
mt3 lwtr.20t
kcode 1000 1 10 50
"""


def test_the_core_and_its_cells():
    c = reactor.core(BARE)
    assert c == {"cells": [1], "materials": {1: [1]}, "fissile": [1]}
    c = reactor.core(LATTICE)
    assert c["cells"] == [1]                                   # not the reflector (2)
    assert c["materials"] == {1: [10], 2: [11], 3: [12, 32]}   # what fills cell 1, all levels
    with pytest.raises(ValueError, match="no material has an actinide"):
        reactor.core(BARE.replace("92235.80c", "6000.80c"))


def test_tallies_written_replaced_and_removed():
    t = reactor.tallies(LATTICE)
    assert t.count(reactor.START) == 1 and reactor.has_tallies(t)
    assert "fc14 reactor core flux" in t and "f14:n (1)" in t and "sd14 1" in t
    assert "e14 6.25e-07 100" in t
    assert "f24:n (10)" in t and "f34:n (11)" in t and "f44:n (12 32)" in t
    fm = D.parse(t)
    ids = {x["id"] for x in fm["tallies"]}
    assert {14, 24, 34, 44} <= ids
    # the fuel's multiplier bins: Σt Σa Σf νΣf, then f·μ̄ per nuclide on helper materials
    lines = t.split("\n")
    k = next(i for i, ln in enumerate(lines) if ln.startswith("fm24"))
    card = [lines[k]]
    while lines[k + 1].startswith("     "):
        k += 1
        card.append(lines[k])
    bins = " ".join(x.strip() for x in card).split("(")[1:]
    assert [b.strip() for b in bins[:4]] == ["-1 1 -1)", "-1 1 -2)", "-1 1 -6)", "-1 1 -6 -7)"]
    assert len(bins) == 4 + 3
    o16_frac = 2 / 3.0
    mubar_o = 2 / (3 * 15.99491 / reactor.NEUTRON_MASS)
    c, mat = bins[6].split()[:2]
    assert float(c) == pytest.approx(-o16_frac * mubar_o, rel=1e-4)
    assert f"m{mat} 8016 1" in t
    # O-16 appears in the fuel and the water: one helper material for it
    helpers = [ln for ln in t.split("\n") if ln.startswith("m9")]
    assert len(helpers) == 5                                   # U5 U8 O16 Zr H1
    assert not any(h.startswith("m9000 ") for h in helpers)
    again = reactor.tallies(t)                                  # replaces, doesn't add
    assert again.count(reactor.START) == 1 and again == t
    assert reactor.remove_tallies(t).strip() == LATTICE.strip()
    # an existing F14 pushes the numbers on
    t2 = reactor.tallies(LATTICE.replace("kcode", "f14:n 2\nkcode"))
    assert "fc24 reactor core flux" in t2


def test_shapes_and_geometric_buckling():
    sh = reactor.shape(BARE)
    assert sh == {"kind": "cylinder", "r": 50.0, "h": 100.0}
    assert reactor.geometric_buckling(sh) == pytest.approx((2.404825557695773 / 50) ** 2
                                                           + (math.pi / 100) ** 2)
    assert reactor.geometric_buckling(sh, 2.0) == pytest.approx((2.404825557695773 / 52) ** 2
                                                                + (math.pi / 104) ** 2)
    box = BARE.replace("1 1 -2.0 -1 -2 3", "1 1 -2.0 -1 4 -5 6 -2 3").replace(
        "1 cz 50", "1 px 30\n4 px -30\n5 py 20\n6 py -20")
    box = box.replace("2 0 1:2:-3", "2 0 1:-4:5:-6:2:-3")
    assert reactor.shape(box) == {"kind": "box", "a": 60.0, "b": 40.0, "c": 100.0}
    sph = BARE.replace("-1 -2 3 imp:n=1 $ core", "-7 imp:n=1 $ core").replace(
        "2 0 1:2:-3", "2 0 7").replace("1 cz 50", "7 so 40\n1 cz 50")
    sh = reactor.shape(sph)
    assert sh == {"kind": "sphere", "r": 40.0}
    assert reactor.geometric_buckling(sh) == pytest.approx((math.pi / 40) ** 2)
    rcc = BARE.replace("-1 -2 3 imp:n=1 $ core", "-8 imp:n=1 $ core").replace(
        "2 0 1:2:-3", "2 0 8").replace("1 cz 50", "8 rcc 0 0 -50 0 0 100 45\n1 cz 50")
    assert reactor.shape(rcc) == {"kind": "cylinder", "r": 45.0, "h": 100.0}
    assert reactor.shape(LATTICE)["kind"] == "cylinder"
    odd = BARE.replace("1 cz 50", "1 kz 0 1")
    assert reactor.shape(odd)["kind"] is None


def _mctal(tallies):
    """A MCTAL file holding ``tallies``: [(id, comment, [[e0, e1, total] per m bin])]."""
    out = ["mcnp       6.3   01/01/26 00:00:00     2          1000        0",
           " reactor test", f"ntal {len(tallies)}", "  " + " ".join(str(t[0]) for t in tallies)]
    for tid, comment, mbins in tallies:
        out += [f"tally {tid:>4}    1    0    0", f"     {comment}", "f        1", "    0",
                "d        1", "u        0", "s        0", f"m        {len(mbins) if len(mbins) > 1 else 0}",
                "c        0", "et       3", "  6.25000E-07  1.00000E+02", "t        0", "vals"]
        vals = [f"{v:.6E} 0.0010" for row in mbins for v in row]
        out += ["  " + "  ".join(vals[k:k + 4]) for k in range(0, len(vals), 4)]
        out += ["tfc    1       1       1       1       1       1       1       3       1",
                "         1000  1.0E+00  1.0E-03  1.0E+00"]
    return "\n".join(out) + "\n"


def test_constants_and_buckling_from_a_run(tmp_path):
    # two groups (thermal, fast as MCNP orders them) with known constants
    phi = {"th": 40.0, "fa": 100.0}
    sig = {"t": (2.0, 0.6), "a": (0.08, 0.01), "f": (0.05, 0.002), "nf": (0.12, 0.006),
           "tr": (0.3, 0.1)}                                  # (thermal, fast)
    rows = [[sig[k][0] * phi["th"], sig[k][1] * phi["fa"],
             sig[k][0] * phi["th"] + sig[k][1] * phi["fa"]] for k in ("t", "a", "f", "nf")]
    rows += [[sig["tr"][0] * phi["th"] * 0.25, sig["tr"][1] * phi["fa"] * 0.25,
              0.25 * (sig["tr"][0] * phi["th"] + sig["tr"][1] * phi["fa"])]] * 4
    p = tmp_path / "mctal"
    p.write_text(_mctal([(14, "reactor core flux", [[phi["th"], phi["fa"], 140.0]]),
                         (24, "reactor m1", rows)]))
    r = reactor.rates(mctal.read(str(p)))
    assert r["phi"].tolist() == [100.0, 40.0, 140.0]        # fast, thermal, all
    sh = {"kind": "cylinder", "r": 50.0, "h": 100.0}
    out = reactor.analyse(r, keff=1.01, sh=sh, d=0.0)
    # one group
    sa = (0.08 * 40 + 0.01 * 100) / 140
    nsf = (0.12 * 40 + 0.006 * 100) / 140
    st = (2.0 * 40 + 0.6 * 100) / 140
    mst = (0.3 * 40 + 0.1 * 100) / 140
    D1 = 1 / (3 * (st - mst))
    one = out["one"]
    assert one["kinf"] == pytest.approx(nsf / sa)
    assert one["L2"] == pytest.approx(D1 / sa)
    assert one["Bm2"] == pytest.approx((nsf / sa - 1) / (D1 / sa))
    assert one["nubar"] == pytest.approx(nsf / ((0.05 * 40 + 0.002 * 100) / 140))
    Bg2 = (2.404825557695773 / 50) ** 2 + (math.pi / 100) ** 2
    assert out["Bg2"] == pytest.approx(Bg2)
    assert one["keff"] == pytest.approx((nsf / sa) / (1 + D1 / sa * Bg2))
    assert out["mcnp"]["PNL"] == pytest.approx(1.01 / (nsf / sa))
    assert out["mcnp"]["Beff2"] == pytest.approx(((nsf / sa) / 1.01 - 1) / (D1 / sa))
    # two groups
    D_f, D_t = 1 / (3 * (0.6 - 0.1)), 1 / (3 * (2.0 - 0.3))
    s12 = (0.08 + D_t * Bg2) * 40 / 100
    sr1 = 0.01 + s12
    k2 = (0.006 + 0.12 * s12 / 0.08) / sr1
    two = out["two"]
    assert two["S12"] == pytest.approx(s12) and two["kinf"] == pytest.approx(k2)
    L1, L2 = D_f / sr1, D_t / 0.08
    assert two["M2"] == pytest.approx(L1 + L2)
    B = two["Bm2"]
    assert (1 + L1 * B) * (1 + L2 * B) == pytest.approx(k2)    # the characteristic equation
    assert two["keff"] == pytest.approx(k2 / ((1 + L1 * Bg2) * (1 + L2 * Bg2)))
    # the default extrapolation distance: 2.1312 D
    assert reactor.analyse(r, 1.0, sh)["d"] == pytest.approx(2.1312 * D1)
    # no shape: no B_g², and Σ12 from the infinite medium
    bare = reactor.analyse(r, None, None)
    assert bare["Bg2"] is None and "keff" not in bare["one"] and "mcnp" not in bare
    assert bare["two"]["S12"] == pytest.approx(0.08 * 40 / 100)


def test_source_rate():
    s = reactor.source_rate(3e9, 200.0, 2.43, 1.0)
    assert s == pytest.approx(3e9 * 2.43 / (200 * 1.602176634e-13))
    with pytest.raises(ValueError):
        reactor.source_rate(3e9, 0, 2.43, 1.0)
    assert not reactor.scalable(8) and reactor.scalable(14)


def test_equations_shown_with_the_numbers(tmp_path):
    """Outputs › Reactor shows the formulas it used, each with the run's numbers in it."""
    from mcnp_suite.tabs.outputs_reactor import _n, equations
    phi = {"th": 40.0, "fa": 100.0}
    sig = {"t": (2.0, 0.6), "a": (0.08, 0.01), "f": (0.05, 0.002), "nf": (0.12, 0.006),
           "tr": (0.3, 0.1)}
    rows = [[sig[k][0] * phi["th"], sig[k][1] * phi["fa"],
             sig[k][0] * phi["th"] + sig[k][1] * phi["fa"]] for k in ("t", "a", "f", "nf")]
    rows += [[sig["tr"][0] * phi["th"] * 0.25, sig["tr"][1] * phi["fa"] * 0.25,
              0.25 * (sig["tr"][0] * phi["th"] + sig["tr"][1] * phi["fa"])]] * 4
    p = tmp_path / "mctal"
    p.write_text(_mctal([(14, "reactor core flux", [[phi["th"], phi["fa"], 140.0]]),
                         (24, "reactor m1", rows)]))
    r = reactor.rates(mctal.read(str(p)))
    sh = {"kind": "cylinder", "r": 50.0, "h": 100.0}
    out = reactor.analyse(r, 1.01, sh)
    md = equations(out, sh, True)
    d = out["d"]
    assert rf"\frac{{2.405}}{{{_n(50 + d)}}}" in md and rf"\frac{{\pi}}{{{_n(100 + 2 * d)}}}" in md
    assert rf"= {_n(out['Bg2'])}\ \mathrm{{cm^{{-2}}}}" in md
    assert rf"d = 2.1312\times{_n(out['D'][2])} = {_n(d)}" in md
    assert f"= {_n(out['one']['Bm2'])}" in md and f"= {_n(out['two']['Bm2'])}" in md
    assert f"= {_n(out['two']['S12'])}" in md and f"= {_n(out['mcnp']['Beff2'])}" in md
    assert r"\qquadL" not in md and md.count("$$") % 2 == 0
    # no shape: said so, and no k_eff from the diffusion model
    bare = reactor.analyse(r, None, None)
    md = equations(bare, None, True)
    assert "No shape given" in md and r"k_{\rm eff}" not in md
    for sh in ({"kind": "box", "a": 60.0, "b": 40.0, "c": 100.0}, {"kind": "sphere", "r": 40.0},
               {"kind": "slab", "a": 30.0}):
        md = equations(reactor.analyse(r, 1.0, sh, 2.0), sh, False)
        assert "2.1312" not in md.split("Geometric")[1].split("One group")[0]
        assert md.count(r"\left(\frac{\pi}") == {"box": 6, "sphere": 2, "slab": 2}[sh["kind"]]
    assert _n(1.2e-5) == r"1.200\times10^{-5}" and _n(0.01234) == "0.01234"
