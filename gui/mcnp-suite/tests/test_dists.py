"""Source distributions from recipes (dists) and the equation reader (latexmath)."""
import math

import numpy as np
import pytest

from mcnp_suite.source import distributions as D
from mcnp_suite.source import equations as L

DECK = """d
1 0 -1 imp:n=1
2 0 1 imp:n=0

1 so 10

sdef erg=d1 rad=d2
si1 h 0 1 2 3
sp1 d 0 1 2 1
sb1 0 1 1 1
si2 0 5
nps 1
"""


@pytest.mark.parametrize("latex, values, want", [
    (r"\sqrt{E}e^{-E/a}", dict(E=2.0, a=1.0), math.sqrt(2) * math.exp(-2)),
    (r"e^{-\frac{E}{a}}\sinh\left(\sqrt{bE}\right)", dict(E=1.0, a=0.965, b=2.29),
     math.exp(-1 / 0.965) * math.sinh(math.sqrt(2.29))),
    (r"2x^2+3x-1", dict(x=2.0), 13.0),
    (r"\frac12x", dict(x=4.0), 2.0),
    (r"1.5\cdot10^{-3}", {}, 1.5e-3),
    (r"\left|x\right|^a", dict(x=-2.0, a=2.0), 4.0),
    (r"\cos^2\theta", dict(theta=0.5), math.cos(0.5) ** 2),
    (r"\mu_0 x_{12}", dict(mu_0=2.0, x_12=3.0), 6.0),
    (r"\operatorname{erf}\left(x\right)", dict(x=0.5), math.erf(0.5)),
    (r"\sqrt[3]{8}", {}, 2.0),
    (r"\ln x+\log 100", dict(x=math.e), 3.0),
    (r"\max\left(x,1\right)", dict(x=0.5), 1.0),
    (r"-x^2", dict(x=3.0), -9.0),
    (r"\pi r^2", dict(r=2.0), 4 * math.pi),
])
def test_equations(latex, values, want):
    assert float(L.parse(latex)(**values)) == pytest.approx(want, rel=1e-12)


def test_equation_errors_and_names():
    assert L.parse(r"e^{-E/a}\sinh\left(\sqrt{bE}\right)").names == {"E", "a", "b"}
    for bad in ("", r"\frac{1}", "x+", r"\foo x", "(x"):
        with pytest.raises(L.EquationError):
            L.parse(bad)


def test_equation_histogram_matches_mcnp_watt():
    """SP from the Watt equation integrated over bins = MCNP's −3 binned the same way."""
    from mcnp_suite.source.functions import BuiltIn
    r = dict(D.blank(), lo=0, hi=20, count=40)
    b = D.build(r)
    assert sum(b.sp) == pytest.approx(1, abs=1e-5) and b.sp[0] == 0
    f = BuiltIn(-3, [0.965, 2.29], "ERG")
    edges = np.array(b.si)
    x = np.linspace(0, 20, 200001)
    pdf = f.pdf(x)
    cdf = np.concatenate([[0], np.cumsum((pdf[1:] + pdf[:-1]) / 2 * np.diff(x))])
    ref = np.diff(np.interp(edges, x, cdf))
    assert np.allclose(b.sp[1:], ref / ref.sum(), rtol=2e-3, atol=1e-7)


def test_spaced_shortcuts_types_and_functions():
    b = D.build(dict(D.blank(), spacing="log", lo=1e-3, hi=20, count=100, shortcut=True))
    assert D.cards(b, 4)[0].startswith("SI4 H 0.001 99ilog 20")
    b = D.build(dict(D.blank(), shortcut=True, count=10))
    assert D.cards(b, 4)[0] == "SI4 H 0 9i 20"
    a = D.build(dict(D.blank(), si_opt="A", count=20))
    assert np.trapezoid(a.sp, a.si) == pytest.approx(1, abs=1e-4)
    f = D.build(dict(D.blank(), si_from="none", sp_from="function", fn=-2, fn_params=[1.3]))
    assert D.cards(f, 2) == ["SP2 -2 1.3"] and D.describe(f).startswith("SP -2")
    u = D.build(dict(D.blank(), si_from="typed", si_values=[0, 1, 3], sp_from="uniform"))
    assert u.sp == [0.0, pytest.approx(1 / 3, rel=1e-5), pytest.approx(2 / 3, rel=1e-5)]
    t = D.build(dict(D.blank(), si_from="typed", si_values=[0, 1, 2], sp_from="typed",
                     sp_values=[1, 3]))                  # the leading 0 left off
    assert t.sp == [0.0, 0.25, 0.75]
    sb = D.build(dict(D.blank(), sb_from="equation", sb_latex="E", sb_var="E", count=4))
    assert len(sb.sb) == 5 and sum(sb.sb) == pytest.approx(1, abs=1e-5)
    for bad, msg in [(dict(D.blank(), latex=r"\sin x"), "no value for x"),
                     (dict(D.blank(), lo=5, hi=1), "above"),
                     (dict(D.blank(), latex=r"E-10"), "negative"),
                     (dict(D.blank(), sb_from="function", sb_fn=-2), "−21 and −31")]:
        with pytest.raises(D.DistError, match=msg):
            D.build(bad)


def test_deck_round_trip():
    r = D.from_deck(DECK, 1)
    assert r["si_values"] == ["0", "1", "2", "3"] and r["sb_from"] == "typed"
    new = D.write(DECK, 1, D.cards(D.build(r), 1, "mine"))
    assert "SC1 mine\nSI1 H 0 1 2 3\nSP1 D 0 0.25 0.5 0.25\nSB1 D 0 0.333333 0.333333" in new
    assert D.deck_names(new) == {1: "mine"} and D.free_number(new) == 3
    fn = D.from_deck(DECK, 2)
    assert fn["sp_from"] == "function" and fn["fn"] == -21      # RAD's default
    added = D.write(DECK, 3, ["SI3 L 1 2", "SP3 1 1"])
    assert added.index("SI3 L 1 2") > added.index("si2 0 5")
    assert "si1" not in D.remove(DECK, 1) and "sp1" not in D.remove(DECK, 1)
