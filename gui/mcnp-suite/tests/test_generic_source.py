"""The arbitrary source's sampler (source.generic): independent variables (discrete values
or a PDF between limits, divided by its integral), dependent ones (equations), the limits as
v_min / v_max, loops, every random-number generator (Sobol' too) and your own."""
import numpy as np
import pytest
from scipy import stats

from mcnp_suite.source import generic as G
from mcnp_suite.source import rng as R

row = G._row


def model(*extra, **changes):
    """The defaults, with rows replaced by name and others added."""
    out = []
    for r in G.DEFAULTS:
        n = G.name_of(r["name"])
        out.append(changes.get(n, r))
    return out + list(extra)


def sphere(R_="2"):
    """The user's example: points on a sphere of radius R, pointing inward."""
    return [r for r in G.DEFAULTS if G.name_of(r["name"]) in ("E", "t", "wgt")] + [
        row("R", values=(R_,)),
        row(r"\varsigma", dist="pdf", pdf="1", lo="0", hi=r"2\pi"),
        row(r"\nu", dist="pdf", pdf=r"\cos\left(\nu\right)", lo=r"-\frac{\pi}{2}",
            hi=r"\frac{\pi}{2}"),
        row("x", "dependent", expr=r"R\cos(\nu)\cos(\varsigma)", fixed=True),
        row("y", "dependent", expr=r"R\cos(\nu)\sin(\varsigma)", fixed=True),
        row("z", "dependent", expr=r"R\sin(\nu)", fixed=True),
        row("u", "dependent", expr="-x", fixed=True), row("v", "dependent", expr="-y", fixed=True),
        row("w", "dependent", expr="-z", fixed=True)]


def test_defaults_isotropic_point():
    s = G.sample(G.DEFAULTS, 50_000, seed=1)
    assert (s.x == 0).all() and (s.erg == 1).all() and (s.weights == 1).all()
    assert np.allclose(s.u ** 2 + s.v ** 2 + s.w ** 2, 1)
    assert stats.kstest(s.w, "uniform", args=(-1, 2)).pvalue > 1e-3
    assert stats.kstest(np.arctan2(s.v, s.u) % (2 * np.pi), "uniform",
                        args=(0, 2 * np.pi)).pvalue > 1e-3
    assert s.order.index("w") < s.order.index("u") and s.order.index("phi") < s.order.index("u")


def test_sphere_example_uniform_and_inward():
    s = G.sample(sphere(), 2 ** 15, seed=2, rng="sobol")
    r = np.sqrt(s.x ** 2 + s.y ** 2 + s.z ** 2)
    assert np.allclose(r, 2)
    assert stats.kstest(s.z / 2, "uniform", args=(-1, 2)).pvalue > 1e-3    # uniform area
    assert np.allclose(s.u * s.x + s.v * s.y + s.w * s.z, -2)           # inward, unit
    assert any("normalised" in m for m in s.report)


def test_pdf_divided_by_its_integral_and_inverted():
    # E ∝ sqrt(E) exp(-E/T) on 0 … 20 (Maxwell): the sample's CDF is the truncated Maxwell's
    m = model(E=row("E", dist="pdf", pdf=r"\sqrt{E}e^{-E/1.3}", lo="0", hi="20"))
    s = G.sample(m, 40_000, seed=3)
    cdf = lambda e: stats.gamma.cdf(e, 1.5, scale=1.3) / stats.gamma.cdf(20, 1.5, scale=1.3)
    assert stats.kstest(s.erg, cdf).pvalue > 1e-3
    assert any("∫p" in m_ for m_ in s.by_var["E"])
    # the limits inside the PDF: a ramp (x - x_min) on 2 … 5
    m = model(x=row("x", dist="pdf", pdf=r"x-x_{min}", lo="2", hi="5", fixed=True))
    s = G.sample(m, 40_000, seed=4)
    assert stats.kstest(s.x, lambda x: ((x - 2) / 3) ** 2).pvalue > 1e-3


def test_pdf_given_another_variable_and_limits_from_one():
    # E | nu: a narrow peak at 1 + nu; y on 0 … R_max (R a discrete pair 1, 3; a PDF's
    # limits, 2 R_max, through another); a limit can't be R itself (a range of values)
    extra = [row(r"\nu", values=("0", "1"), fixed=False), row("R", values=("1", "3")),
             row("s", dist="pdf", pdf="1", lo="0", hi=r"2R_{max}")]
    m = model(*extra,
              E=row("E", dist="pdf", pdf=r"e^{-\frac{(E-1-\nu)^{2}}{0.0002}}", lo="0.5",
                    hi="3"),
              y=row("y", dist="pdf", pdf="1", lo="0", hi=r"R_{max}", fixed=True),
              z=row("z", dist="pdf", pdf="1", lo=r"-s_{max}", hi=r"s_{max}", fixed=True))
    s = G.sample(m, 20_000, seed=5)
    nu = s.local["nu"]
    assert abs((s.erg - 1 - nu).mean()) < 2e-3 and (s.erg - 1 - nu).std() < 0.02
    assert s.y.max() <= 3 and s.y.max() > 2.99 and s.z.min() < -5.9 and s.z.max() <= 6
    assert any("per particle" in m_ for m_ in s.by_var["E"])
    with pytest.raises(G.VarError, match="can't use R: it takes a range of values"):
        G.sample(model(*extra, y=row("y", dist="pdf", pdf="1", lo="0", hi="R", fixed=True)),
                 100, seed=1)
    with pytest.raises(G.VarError, match="only a sampled variable"):
        G.sample(model(*extra, row("q", "dependent", expr="1"),
                       y=row("y", dist="pdf", pdf="1", lo="0", hi=r"q_{max}", fixed=True)),
                 100, seed=1)
    loop = [row("a", dist="pdf", pdf="1", lo="0", hi=r"b_{max}"),
            row("b", dist="pdf", pdf="1", lo="0", hi=r"a_{max}")]
    with pytest.raises(G.VarError, match="lead back"):
        G.sample(model(*loop), 100, seed=1)
    # what a limit may insert: others' limits, not its own or a loop's
    m2 = model(row("a", dist="pdf", pdf="1", lo="0", hi=r"b_{max}"),
               row("b", dist="pdf", pdf="1", lo="0", hi="1"), *extra)
    got = G.limit_insertable(m2)
    can = {G.name_of(r["name"]): [lab for lab, _ in got[k]] for k, r in enumerate(m2)
           if k in got}
    assert "R_max" in can["s"] and "s_min" not in can["s"] and "a_max" in can["s"]
    assert "a_max" not in can["b"] and "b_max" in can["a"]          # (a's limits use b's)


def test_discrete_values_and_probabilities():
    E = dict(row("E"), rows=[{"value": "1", "p": "1"}, {"value": "2", "p": "2"},
                             {"value": "14", "p": "7"}])
    m = model(E=E)
    s = G.sample(m, 100_000, seed=6)
    f = [np.mean(s.erg == v) for v in (1, 2, 14)]
    assert f == pytest.approx([0.1, 0.2, 0.7], abs=0.01)


def test_errors_name_the_variable():
    def err(m, match):
        with pytest.raises(G.VarError, match=match) as e:
            G.sample(m, 100, seed=1)
        return e.value.key
    loop = model(row("a", "dependent", expr="b"), row("b", "dependent", expr="a"))
    err(loop, "a loop: a → b → a")
    err(model(row("a", "dependent", expr="q")), "uses q, which isn't defined")
    err(model(row("a", "dependent", expr="x_{min}")), "only for x's own PDF")
    err(model(E=row("E", dist="pdf", pdf="-1", lo="0", hi="1")), "negative")
    err(model(E=row("E", dist="pdf", pdf="1", lo="2", hi="1")), "upper limit")
    err(model(E=row("E", values=("-1",))), "E must be above 0")
    err(model(row("x", "dependent", expr="1")), "defined twice")
    err(model(u=row("u", "dependent", expr="0"), v=row("v", "dependent", expr="0"),
              w=row("w", "dependent", expr="0")), "no direction")
    with pytest.raises(ValueError, match="give wgt"):
        G.sample([r for r in G.DEFAULTS if G.name_of(r["name"]) != "wgt"], 10)
    # a PDF that doesn't use its own variable but others: said so (did you mean dependent?)
    m = model(row(r"\nu", dist="pdf", pdf="1", lo="0", hi="1"),
              E=row("E", dist="pdf", pdf=r"e^{-\nu^{2}}", lo="0.1", hi="2"))
    s = G.sample(m, 200, seed=1)
    assert any("make it dependent" in m_ for m_ in s.by_var["E"])


@pytest.mark.parametrize("kind", sorted(set(R.GENERATORS) - {"custom"}))
def test_every_generator(kind):
    s = G.sample(G.DEFAULTS, 4096, seed=7, rng=kind)
    assert abs(s.w.mean()) < 0.05 and stats.kstest(s.w, "uniform", args=(-1, 2)).pvalue > 1e-4


def test_sobol_beats_pseudo_random_on_a_smooth_mean():
    m = model(E=row("E", dist="pdf", pdf="1", lo="0", hi="2"))
    err = {k: np.std([G.sample(m, 1024, seed=s, rng=k).erg.mean() - 1 for s in range(12)])
           for k in ("pcg64", "sobol")}
    assert err["sobol"] < err["pcg64"] / 10


def test_your_own_generator(tmp_path):
    f = tmp_path / "mygen.py"
    f.write_text("import numpy as np\n"
                 "def gen(n, d, seed):\n"
                 "    return (np.arange(n)[:, None] + 0.5 + np.zeros(d)) / n\n"
                 "def bad(n, d, seed):\n    return np.ones((n, d))\n")
    s = G.sample(G.DEFAULTS, 1000, rng="custom", rng_fn=f"{f}:gen")
    assert s.w.min() == pytest.approx(-1 + 1e-3) and s.w.max() == pytest.approx(1 - 1e-3)
    with pytest.raises(ValueError, match=r"\[0, 1\)"):
        G.sample(G.DEFAULTS, 10, rng="custom", rng_fn=f"{f}:bad")
    with pytest.raises(ValueError, match="no function"):
        G.sample(G.DEFAULTS, 10, rng="custom", rng_fn=f"{f}:nope")
    with pytest.raises(ValueError, match="module:function"):
        G.sample(G.DEFAULTS, 10, rng="custom", rng_fn="nothing")


def test_names_in_the_equation_editor():
    assert G.name_of(r"\varsigma") == "varsigma" and G.name_of(r"\text{wgt}") == "wgt"
    assert G.name_of("E_0") == "E_0" and G.pretty("varsigma_min") == "ς_min"
    with pytest.raises(ValueError):
        G.name_of("2x")


def test_insertable_variables_make_no_loop():
    m = [dict(r, key=f"k{k}") for k, r in enumerate(G.DEFAULTS)]
    can = {G.name_of(r["name"]): [lab for lab, _ in G.insertable(m)[r["key"]]] for r in m}
    assert "u" not in can["w"] and "v" not in can["w"]          # u, v use w
    assert can["w"][:3] == ["w", "w_min", "w_max"]               # a PDF's own names first
    assert "w" in can["u"] and "φ" in can["u"] and "u" not in can["u"]
    assert can["E"] == []                                        # discrete: no equation
    latex = dict(G.insertable(m)["k9"])
    assert latex["φ_min"] == r"\phi_{min}" and latex["wgt"] == r"\text{wgt}"
