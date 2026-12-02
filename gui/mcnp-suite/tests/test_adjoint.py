"""Source biasing from the Deterministic Solve's importance (source.adjoint): the map's
look-up, SB cards on an SDEF and resampling an arbitrary source keep the expected score."""
import numpy as np
import pytest

from mcnp_suite.source import adjoint as A
from mcnp_suite.source import generic, sampling

IMP = A.Importance(np.array([0., 1, 2, 3, 4]), np.array([-1., 1]), np.array([-1., 1]),
                   {"n": {"bounds": np.array([20., 1., 1e-11]),
                          "imp": np.array([[[[1, 2, 4, 8]]], [[[0.5, 1, 2, 4]]]],
                                          np.float32)}})
DECK = """biasing
1 0 -1 imp:n=1
2 0 1 imp:n=0

1 rpp 0 4 -1 1 -1 1

mode n
sdef pos=d1 erg=d2
si1 l 0.5 0 0  1.5 0 0  2.5 0 0  3.5 0 0
sp1 1 1 1 1
sp2 -3 0.965 2.29
nps 100
"""


def score(xyz, erg):                       # a "tally": fast particles in the last cell
    return (xyz[:, 0] > 3) * (erg > 1)


def test_lookup():
    v = IMP.at([[0.5, 0, 0], [3.5, 0, 0], [3.5, 0, 0], [9, 0, 0], [0.5, 0, 0]],
               [2, 2, 0.5, 2, 30], "n")
    assert v.tolist() == [1, 8, 4, 0, 0]            # outside the grid / groups: 0
    assert IMP.at([[0.5, 0, 0]], [2], "p").tolist() == [0]
    with pytest.raises(ValueError, match="Deterministic Solve"):
        A.Importance.from_store(None)


def test_sdef_sb_cards_keep_the_score():
    text, rep = A.bias_sdef(DECK, IMP, n=40000)
    assert "SB1 D " in text and "SI2 H 0 1e-11 1 20" in text and "SB2 D 0 " in text
    sb1 = [float(x) for x in text.split("SB1 D")[1].split("\n")[0].split()]
    assert sb1[3] / sb1[0] == pytest.approx(8, rel=0.05)       # ∝ the importance
    a = sampling.sample(DECK, 200_000, seed=5)
    b = sampling.sample(text, 200_000, seed=5)
    t, s = (a.wgt * score(a.xyz, a.erg)).mean(), (b.wgt * score(b.xyz, b.erg)).mean()
    assert s == pytest.approx(t, rel=0.02)
    # more particles where it matters
    assert score(b.xyz, b.erg).mean() > 2 * score(a.xyz, a.erg).mean()


def test_resampled_source_keeps_the_score():
    a = sampling.sample(DECK, 200_000, seed=7)
    idx, w, rep = A.resample(a.xyz, a.erg, a.wgt, a.par, IMP, 50_000,
                             np.random.default_rng(2))
    t = (a.wgt * score(a.xyz, a.erg)).mean()
    assert (w * score(a.xyz[idx], a.erg[idx])).mean() == pytest.approx(t, rel=0.03)
    assert np.allclose(w * IMP.at(a.xyz[idx], a.erg[idx], "n"),
                       (a.wgt * IMP.at(a.xyz, a.erg, "n")).mean())   # window centres


def test_generic_source_biased():
    rows = [dict(r) for r in generic.DEFAULTS]
    for r in rows:
        if r["name"] == "x":
            r.update(dist="pdf", pdf="1", lo="0", hi="4")                # x uniform 0 … 4
        if r["name"] == "E":
            r.update(dist="pdf", pdf=r"\sqrt{E}e^{-E/1.3}", lo="10^{-6}", hi="20")
    plain = generic.sample(rows, 100_000, seed=1)
    biased = generic.sample(rows, 20_000, seed=1, importance=IMP)
    xyz = lambda s: np.stack([s.x, s.y, s.z], 1)                          # noqa: E731
    t = (plain.weights * score(xyz(plain), plain.erg)).mean()
    b = (biased.weights * score(xyz(biased), biased.erg)).mean()
    assert b == pytest.approx(t, rel=0.04) and len(biased) == 20_000
    assert any("Deterministic Solve" in r for r in biased.report)
