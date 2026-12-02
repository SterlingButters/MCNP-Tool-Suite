"""Joint distributions from an array, sampled by the Rosenblatt transformation (source.joint):
exact against the analytic inverse transforms where the interpolant is the function itself,
and statistically against the array's own cell probabilities."""
import numpy as np
import pytest

from mcnp_suite.source import joint as J


def _u(n, d, seed=1):
    return np.random.default_rng(seed).random((n, d))


def test_axis_values_suit_their_kind():
    assert J.fits("histogram", 3, [0, 1, 2, 4]) is None
    assert J.fits("pdf", 3, [0, 1, 2]) is None and J.fits("discrete", 3, [5, 1, 2]) is None
    assert "4 edges; the file has 3 (n values: PDF or Discrete)" in J.fits("histogram", 3,
                                                                          [0, 1, 2])
    assert "3 points; the file has 4 (n + 1 values: Histogram)" in J.fits("pdf", 3,
                                                                         [0, 1, 2, 3])
    assert "increase" in J.fits("pdf", 3, [0, 2, 1])
    assert "finite" in J.fits("discrete", 2, [0, np.nan])
    assert J.default_kind(3, [0, 1, 2, 3]) == "histogram" and J.default_kind(3, [0, 1, 2]) == "pdf"
    assert J.describe([0.01, 1, 14]) == "3 values, 0.01 … 14"


def test_checks():
    ax = lambda name, kind="discrete", c=(0, 1): J.Axis(name, kind, np.array(c, float))  # noqa
    with pytest.raises(ValueError, match="negative"):
        J.Joint([[1, -1], [1, 1]], [ax("a"), ax("b")])
    with pytest.raises(ValueError, match="not finite"):
        J.Joint([1, np.nan], [ax("a")])
    with pytest.raises(ValueError, match="3 coordinates"):
        J.Joint([1, 1], [ax("a", "histogram")])
    with pytest.raises(ValueError, match="on two axes"):
        J.Joint([[1, 1], [1, 1]], [ax("a"), ax("a")])
    with pytest.raises(ValueError, match="at least one axis"):
        J.Joint([1, 1], [ax(None)])
    with pytest.raises(ValueError, match="total"):
        J.Joint([0, 0], [ax("a")])
    with pytest.raises(ValueError, match="2 axes, not 1"):
        J.Joint([[1, 1]], [ax("a")])
    with pytest.raises(ValueError, match="at least 2 points"):
        J.Joint([1], [J.Axis("a", "pdf", np.array([0.0]))])


def test_one_axis_each_kind_is_its_exact_inverse_cdf():
    u = np.linspace(0, 1, 1001, endpoint=False)[:, None]
    # pdf f(x) = x on 0 … 1 (two points): F = x², x = √u
    x = J.Joint([0.0, 1.0], [J.Axis("x", "pdf", np.array([0.0, 1.0]))]).sample(u)["x"]
    assert np.allclose(x, np.sqrt(u[:, 0]), atol=1e-12)
    # histogram contents 1, 3 in bins 0 … 1, 1 … 3: P(bin 0) = 1/4, uniform inside a bin
    h = J.Joint([1.0, 3.0], [J.Axis("h", "histogram", np.array([0.0, 1, 3]))])
    want = np.where(u[:, 0] < 0.25, u[:, 0] * 4, 1 + 2 * (u[:, 0] - 0.25) / 0.75)
    assert np.allclose(h.sample(u)["h"], want, atol=1e-12)
    # the same as densities: 1 and 1.5 per unit
    hd = J.Joint([1.0, 1.5], [J.Axis("h", "histogram", np.array([0.0, 1, 3]))], density=True)
    assert np.allclose(hd.sample(u)["h"], want, atol=1e-12)
    # discrete: a zero-probability value is never drawn, even at the CDF's steps
    d = J.Joint([0.2, 0.0, 0.8], [J.Axis("d", "discrete", np.array([5.0, -1, 2]))])
    got = d.sample(np.array([[0.0], [0.1999], [0.2], [0.5], [0.999999]]))["d"]
    assert got.tolist() == [5, 5, 2, 2, 2]


def test_bilinear_pdf_is_sampled_exactly():
    """f(x, y) = x + y on 0 … a × 0 … b, given at uneven points (the bilinear interpolant is
    f itself): the samples are the analytic Rosenblatt inverse."""
    a, b = 2.0, 3.0
    xs, ys = np.array([0, 0.3, 1.1, 2.0]), np.array([0, 0.5, 3.0])
    A = xs[:, None] + ys[None, :]
    jt = J.Joint(A, [J.Axis("x", "pdf", xs), J.Axis("y", "pdf", ys)])
    U = _u(20000, 2)
    s = jt.sample(U)
    Z = a * a * b / 2 + a * b * b / 2
    x = (-(b * b / 2) + np.sqrt(b ** 4 / 4 + 2 * b * U[:, 0] * Z)) / b
    y = -x + np.sqrt(x * x + 2 * U[:, 1] * (x * b + b * b / 2))
    assert np.allclose(s["x"], x, atol=1e-10) and np.allclose(s["y"], y, atol=1e-10)


def test_discrete_and_pdf_both_orders():
    """d ∈ {10, 20}; x on 0 … 1 with density 1 + x (d = 10) or 2(1 − x) (d = 20)."""
    U = _u(20000, 2, 3)
    A = np.array([[1.0, 2.0], [2.0, 0.0]])                     # [d, x point]
    D, X = np.array([10.0, 20.0]), np.array([0.0, 1.0])
    s = J.Joint(A, [J.Axis("d", "discrete", D), J.Axis("x", "pdf", X)]).sample(U)
    d10 = U[:, 0] < 0.6                                         # masses 1.5 and 1
    assert (s["d"] == np.where(d10, 10, 20)).all()
    x = np.where(d10, -1 + np.sqrt(1 + 3 * U[:, 1]), 1 - np.sqrt(1 - U[:, 1]))
    assert np.allclose(s["x"], x, atol=1e-10)
    # x first: density 3 − x (total 2.5), then P(d = 10 | x) = (1 + x) / (3 − x)
    s = J.Joint(A.T, [J.Axis("x", "pdf", X), J.Axis("d", "discrete", D)]).sample(U)
    x = 3 - np.sqrt(9 - 5 * U[:, 0])
    assert np.allclose(s["x"], x, atol=1e-10)
    assert (s["d"] == np.where(U[:, 1] < (1 + x) / (3 - x), 10, 20)).all()


@pytest.mark.parametrize("density", [False, True])
def test_histogram_then_pdf(density):
    """Bins 0 … 1 and 1 … 3; y uniform in bin 0, density 2y in bin 1. Contents: the bins
    weigh 1 and 1; densities: 1 × 1 and 1 × 2."""
    A = np.array([[1.0, 1.0], [0.0, 2.0]])
    jt = J.Joint(A, [J.Axis("h", "histogram", np.array([0.0, 1, 3])),
                     J.Axis("y", "pdf", np.array([0.0, 1]))], density=density)
    U = _u(20000, 2, 5)
    s = jt.sample(U)
    p0 = 1 / 3 if density else 1 / 2
    first = U[:, 0] < p0
    h = np.where(first, U[:, 0] / p0, 1 + 2 * (U[:, 0] - p0) / (1 - p0))
    y = np.where(first, U[:, 1], np.sqrt(U[:, 1]))
    assert np.allclose(s["h"], h, atol=1e-10) and np.allclose(s["y"], y, atol=1e-10)


def test_an_axis_without_a_variable_is_integrated_out():
    rng = np.random.default_rng(7)
    A = rng.random((4, 5, 6))
    e = np.array([0, 1, 2, 4, 8, 9.0])               # a histogram (contents) in the middle
    full = J.Joint(A, [J.Axis("a", "discrete", np.arange(4.0)), J.Axis(None, "histogram", e),
                       J.Axis("c", "pdf", np.linspace(0, 1, 6))])
    summed = J.Joint(A.sum(1), [J.Axis("a", "discrete", np.arange(4.0)),
                                J.Axis("c", "pdf", np.linspace(0, 1, 6))])
    U = _u(5000, 2, 8)
    s1, s2 = full.sample(U), summed.sample(U)
    assert full.names == ["a", "c"]
    assert np.allclose(s1["a"], s2["a"]) and np.allclose(s1["c"], s2["c"])
    # a pdf axis integrated out: the trapezoid rule
    t = J.Joint(A, [J.Axis(None, "pdf", np.linspace(0, 3, 4)), J.Axis("b", "histogram", e),
                    J.Axis("c", "pdf", np.linspace(0, 1, 6))])
    w = np.array([0.5, 1, 1, 0.5])
    t2 = J.Joint(np.tensordot(w, A, axes=([0], [0])), [J.Axis("b", "histogram", e),
                                                       J.Axis("c", "pdf", np.linspace(0, 1, 6))])
    s3, s4 = t.sample(U), t2.sample(U)
    assert np.allclose(s3["b"], s4["b"]) and np.allclose(s3["c"], s4["c"])


def test_three_axes_match_the_arrays_probabilities():
    """Discrete × histogram × histogram with random contents: the share of particles in
    each cell is the cell's probability (within 5 σ), and positions inside a bin are
    uniform."""
    rng = np.random.default_rng(11)
    A = rng.random((3, 4, 5)) * (rng.random((3, 4, 5)) > 0.2)   # some empty cells
    e1, e2 = np.array([0, 1, 3, 4, 10.0]), np.geomspace(1e-3, 20, 6)
    jt = J.Joint(A, [J.Axis("d", "discrete", np.array([7.0, 8, 9])),
                     J.Axis("p", "histogram", e1), J.Axis("q", "histogram", e2)])
    n = 400_000
    s = jt.sample(_u(n, 3, 12))
    i = np.searchsorted([7, 8, 9], s["d"])
    j = np.searchsorted(e1, s["p"], side="right") - 1
    k = np.searchsorted(e2, s["q"], side="right") - 1
    H = np.zeros(A.shape)
    np.add.at(H, (i, j, k), 1)
    p = A / A.sum()
    sigma = np.sqrt(n * p * (1 - p)) + 1e-9
    assert (np.abs(H - n * p) <= 5 * sigma + 1e-9).all()
    assert H[A == 0].sum() == 0                                  # never in an empty cell
    inside = (s["p"][j == 1] - 1) / 2                             # bin 1 … 3: uniform
    assert abs(inside.mean() - 0.5) < 0.01 and abs(inside.var() - 1 / 12) < 0.005


def test_a_quasi_random_zero_lands_where_the_density_is_zero():
    """x's density is 0 at x = 0 and so is y's conditional there: u = 0 must not break."""
    A = np.array([[0.0, 0.0], [1.0, 1.0]])                    # f(x, y) = x
    jt = J.Joint(A, [J.Axis("x", "pdf", np.array([0.0, 1])),
                     J.Axis("y", "pdf", np.array([0.0, 1]))])
    s = jt.sample(np.array([[0.0, 0.0], [0.0, 0.5], [0.25, 0.5]]))
    assert np.isfinite(s["x"]).all() and np.isfinite(s["y"]).all()
    assert np.allclose(s["x"], [0, 0, 0.5]) and np.allclose(s["y"][2], 0.5)
    assert jt.fallbacks == 2


def test_big_sample_is_chunked(monkeypatch):
    monkeypatch.setattr(J, "CHUNK", 64)
    xs, ys = np.array([0, 1.0]), np.array([0, 1.0])
    jt = J.Joint(xs[:, None] + ys[None, :], [J.Axis("x", "pdf", xs), J.Axis("y", "pdf", ys)])
    U = _u(1000, 2, 4)
    s = jt.sample(U)
    monkeypatch.setattr(J, "CHUNK", 4_000_000)
    s2 = jt.sample(U)
    assert np.array_equal(s["x"], s2["x"]) and np.array_equal(s["y"], s2["y"])


def test_load(tmp_path):
    p = tmp_path / "a.npz"
    np.savez(p, values=np.arange(6, dtype=np.int32).reshape(2, 3), axis0=[0, 1, 2],
             axis1=[0.0, 1, 2])
    a, ax = J.load(str(p))
    assert a.shape == (2, 3) and a.dtype == float and not a.flags.writeable
    assert [list(c) for c in ax] == [[0, 1, 2], [0, 1, 2]] and not ax[0].flags.writeable
    for kw, err in ((dict(axis0=[0, 1]), "no array named values"),
                    (dict(values=np.ones((2, 3)), axis0=[0, 1]), "no axis1"),
                    (dict(values=np.array(["a", "b"]), axis0=[0, 1]), "not numbers"),
                    (dict(values=np.ones(2), axis0=np.ones((2, 2))), "1-D array")):
        np.savez(p, **kw)
        with pytest.raises(ValueError, match=err):
            J.load(str(p))
    np.save(tmp_path / "a.npy", np.ones(3))                 # one array: not a table
    with pytest.raises(ValueError, match="npz"):
        J.load(str(tmp_path / "a.npy"))
    with pytest.raises(ValueError, match="no file"):
        J.load(str(tmp_path / "missing.npz"))


# ------------------------------------------------------------ in the arbitrary source
from mcnp_suite.source import generic as G  # noqa: E402


def _table_row(file, axes, key="kt", hist="content"):
    """A joint table's model row: axes as (name LaTeX, kind)."""
    r = {"key": key, "kind": "joint", "file": file, "hist": hist}
    for i, (name, kind) in enumerate(axes):
        r.update({f"a{i}.name": name, f"a{i}.kind": kind})
    return r


def _defaults(**changes):
    out = []
    for r in G.DEFAULTS:
        n = G.name_of(r["name"])
        out.append(dict(changes.get(n, r), key=f"k{len(out)}"))
    return out


def test_a_table_defines_E_and_a_variable_of_yours(tmp_path):
    """An (E, μ) table: E straight from the table (E's own card is not used), w = μ."""
    A = np.array([[1.0, 3.0], [2.0, 2.0], [0.0, 4.0]])     # 3 energy bins × μ at 2 points
    np.savez(tmp_path / "em.npz", values=A, axis0=[0, 1, 2, 4], axis1=[-1, 1])
    rows = _defaults(w=G._row("w", "dependent", expr=r"\mu", fixed=True)) + [
        _table_row("em.npz", [("E", "histogram"), (r"\mu", "pdf")])]
    s = G.sample(rows, 200_000, seed=3, folder=str(tmp_path))
    assert "E" in s.order and r"mu" in s.order
    p_bins = A.sum(1) / A.sum()                            # contents: the rows' sums
    got = np.histogram(s.erg, [0, 1, 2, 4])[0] / len(s)
    assert np.allclose(got, p_bins, atol=0.005)
    # μ given the last bin: density 0 at −1 rising to 4 at +1 → mean 1/3
    last = s.erg > 2
    assert abs(s.local["mu"][last].mean() - 1 / 3) < 0.01
    assert np.allclose(s.w, s.local["mu"])                 # (u, v from w: the defaults)
    assert any("joint table 3 × 2" in r for r in s.report)
    assert "from the joint table" in " ".join(s.by_var["E"])
    assert s.by_var["kt"] and "Rosenblatt" in " ".join(s.by_var["kt"])


def test_table_rows_are_checked(tmp_path):
    np.savez(tmp_path / "t.npz", values=np.ones((2, 3)), axis0=[1, 2], axis1=[0, 0.5, 1])
    base = _defaults()
    mine = dict(G._row("a", dist="pdf"), key="ka")
    ok = _table_row(str(tmp_path / "t.npz"), [("a", "discrete"), ("b", "pdf")])
    with pytest.raises(G.VarError, match="defined twice") as e:
        G.sample(base + [mine, ok], 10)
    assert e.value.key == "kt"
    with pytest.raises(G.VarError, match=r"b \(axis1\): a histogram axis of 3 entries takes "
                                         r"4 edges; the file has 3"):
        G.sample(base + [_table_row(str(tmp_path / "t.npz"),
                                    [("c", "discrete"), ("b", "histogram")])], 10)
    with pytest.raises(G.VarError, match="no file"):
        G.sample(base + [_table_row("missing.npz", [])], 10, folder=str(tmp_path))
    with pytest.raises(G.VarError, match="give its .npz file"):
        G.sample(base + [_table_row("", [])], 10)
    # no kind given: n + 1 values are edges, n values points
    s = G.sample(base + [_table_row(str(tmp_path / "t.npz"), [("c", ""), ("b", "")])], 10)
    assert any("pdf at 2 points" in r and "pdf at 3 points" in r for r in s.report)


def test_a_table_axis_without_a_name_is_integrated_out_and_names_are_insertable(tmp_path):
    A = np.random.default_rng(2).random((3, 4))
    np.savez(tmp_path / "t.npz", values=A, axis0=[1, 2, 3], axis1=[0, 1 / 3, 2 / 3, 1])
    t = _table_row(str(tmp_path / "t.npz"), [("", "discrete"), ("q", "pdf")])
    rows = _defaults(E=G._row("E", "dependent", expr="1+q", fixed=True)) + [t]
    s = G.sample(rows, 1000, seed=1)
    assert set(s.local) >= {"q"} and np.allclose(s.erg, 1 + s.local["q"])
    can = G.insertable(rows)
    assert ("q", "q") in can["k6"] and can["kt"] == []      # E's equation may use q
