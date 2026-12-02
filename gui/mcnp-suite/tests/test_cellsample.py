"""Uniform positions in a cell: the shape is found, the cards written, and the suite's own
SDEF sampler (which reads them as MCNP does) puts every point in the cell, uniformly."""
import numpy as np
import pytest

from mcnp_suite.source import cellsample, decay, sampling, sdefedit


GEO = """cells of every shape
1  1 -1.0  -1                imp:n=1 $ ball
2  1 -1.0   1 -2             imp:n=1 $ shell
3  1 -1.0  -3 4 -5           imp:n=1 $ cylinder along z, c/z off axis
4  1 -1.0   3 -6 4 -5        imp:n=1 $ annulus
5  1 -1.0  -7                imp:n=1 $ rcc, tilted
6  1 -1.0  -8                imp:n=1 $ rpp
7  1 -1.0   9 -10 11 -12 13 -14 imp:n=1 $ box of planes
8  1 -1.0  -15 16            imp:n=1 $ sphere minus a box: rejection
9  0       -99 #1 #2 #3 #4 #5 #6 #7 #8 imp:n=1
10 0        99               imp:n=0

1  s  -40 0 0 3
2  s  -40 0 0 5
3  c/z 20 10 2
4  pz -5
5  pz 7
6  c/z 20 10 4
7  rcc 0 30 0  3 4 0  2
8  rpp 30 34 -2 2 -3 1
9  px -20
10 px -14
11 py 20
12 py 25
13 pz -1
14 pz 2
15 s 0 -60 0 8
16 rpp -3 3 -63 -57 -3 3
99 so 200

m1 1001 2 8016 1
sdef erg=d1 par=n
si1 h 1 2
sp1 0 1
nps 100
"""


def _sampled(cell, n=20000):
    text, p = cellsample.write(GEO, cell)
    s = sampling.sample(text, n, seed=7)
    return text, p, s.xyz


@pytest.mark.parametrize("cell, shape, volume", [
    (1, "ball", 4 / 3 * np.pi * 27), (2, "shell", 4 / 3 * np.pi * (125 - 27)),
    (3, "cylinder", np.pi * 4 * 12), (4, "annulus", np.pi * 12 * 12),
    (5, "cylinder", np.pi * 4 * 5), (6, "box", 4 * 4 * 4), (7, "box", 6 * 5 * 3)])
def test_shapes_are_sampled_exactly_and_uniformly(cell, shape, volume):
    text, p, xyz = _sampled(cell)
    assert p.shape == shape and p.volume == pytest.approx(volume, rel=1e-9)
    # uniform: the share of points in the inner half of the volume is a half
    if shape in ("ball", "shell"):
        r = np.linalg.norm(xyz - [-40, 0, 0], axis=1)
        r0, R = (0, 3) if shape == "ball" else (3, 5)
        assert r.min() >= r0 - 1e-9 and r.max() <= R + 1e-9
        rm = ((r0 ** 3 + R ** 3) / 2) ** (1 / 3)
        assert np.mean(r < rm) == pytest.approx(0.5, abs=0.015)
    elif shape in ("cylinder", "annulus") and cell != 5:
        rr = np.hypot(xyz[:, 0] - 20, xyz[:, 1] - 10)
        r0, R = (0, 2) if shape == "cylinder" else (2, 4)
        assert rr.min() >= r0 - 1e-9 and rr.max() <= R + 1e-9
        assert xyz[:, 2].min() >= -5 and xyz[:, 2].max() <= 7
        assert np.mean(rr < np.sqrt((r0 ** 2 + R ** 2) / 2)) == pytest.approx(0.5, abs=0.015)
        assert np.mean(xyz[:, 2] < 1) == pytest.approx(0.5, abs=0.015)
    elif cell == 5:
        u = np.array([3, 4, 0]) / 5.0
        t = xyz @ u - np.array([0, 30, 0]) @ u
        perp = xyz - np.array([0, 30, 0]) - np.outer(t, u)
        assert t.min() >= -1e-9 and t.max() <= 5 + 1e-9
        assert np.linalg.norm(perp, axis=1).max() <= 2 + 1e-9
    else:
        lo, hi = ((30, -2, -3), (34, 2, 1)) if cell == 6 else ((-20, 20, -1), (-14, 25, 2))
        assert np.all(xyz >= np.array(lo) - 1e-9) and np.all(xyz <= np.array(hi) + 1e-9)
    # the rest of the SDEF stays
    kws = dict(sdefedit.pairs(text))
    assert kws["ERG"] == "d1" and kws["PAR"] == "n" and "CEL" not in kws


def test_other_cells_by_rejection_and_rewriting_replaces():
    text, p, xyz = _sampled(8, 4000)
    assert p.shape == "cell" and ("CEL", "8") in p.keywords
    assert np.linalg.norm(xyz - [0, -60, 0], axis=1).max() <= 8
    in_box = np.all(np.abs(xyz - [0, -60, 0]) <= 3, axis=1)
    assert not in_box.any()
    true = 4 / 3 * np.pi * 512 - 216
    assert p.volume == pytest.approx(true, rel=0.05)
    assert true / 17 ** 3 < p.efficiency < true / 16 ** 3       # a box that hugs the cell
    # writing another cell replaces the position keywords and their distributions
    again, _ = cellsample.write(text, 1)
    kws = dict(sdefedit.pairs(again))
    assert "CEL" not in kws and "X" not in kws and kws["POS"] == "-40 0 0"
    assert again.count("position sampling") == 1
    assert {int(n) for n in __import__("re").findall(r"(?im)^si(\d+)", again)} == {1, 2}


def test_cells_in_universes_are_refused():
    deck = GEO.replace("1  1 -1.0  -1                imp:n=1 $ ball",
                       "1  1 -1.0  -1                imp:n=1 u=3 $ ball")
    with pytest.raises(ValueError, match="universe 3"):
        cellsample.plan(deck, 1)


def test_decay_source_sets_particle_and_energy_only():
    text, _ = cellsample.write(GEO, 1)
    atoms = {"Co-60": decay.atoms_from(1e6, "Bq", "Co-60"),
             "Cf-252": decay.atoms_from(1e-6, "g", "Cf-252")}
    em = decay.emissions(atoms, ("p", "n"), min_rate_fraction=1e-6)
    out = decay.write_source(text, em, ["Co-60 1 MBq + Cf-252 1 ug"], wgt=True)
    kws = dict(sdefedit.pairs(out))
    assert kws["POS"] == "-40 0 0" and kws["RAD"].upper().startswith("D")   # position kept
    assert kws["PAR"].upper().startswith("D") and kws["ERG"].upper().startswith("FPAR=D")
    rate = sum(e.rate for e in em.values())
    assert float(kws["WGT"]) == pytest.approx(rate, rel=1e-4)
    s = sampling.sample(out, 2000, seed=1)
    assert np.all(np.linalg.norm(s.xyz - [-40, 0, 0], axis=1) <= 3 + 1e-9)
    assert set(np.unique(s.par)) <= {"p", "n", "P", "N"}
    # again, without WGT: the old weight stays out, one comment block
    out2 = decay.write_source(out, em, ["again"])
    assert out2.count("decay source (written") == 1
    assert "WGT" in dict(sdefedit.pairs(out2))         # (not ours to drop when not asked)
