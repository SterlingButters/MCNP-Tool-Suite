"""The forward mode: MCNP-style tallies per source particle, checked against an
independent Monte Carlo, against the adjoint estimate of the same tally, and for
bookkeeping (normalisation, energy bins, spectra, responses)."""
import math

import numpy as np
import pytest

import ordinates as od
from ordinates import tally as T

import mc_reference as mc


def two_group(upscatter=0.01):
    return od.MGXS([[0.25, 0.4]], np.array([[[[0.12, 0.1], [upscatter, 0.35 - upscatter]]]]),
                   bounds=np.array([10, 1, 1e-6]))


def setup(n=20):
    e = np.linspace(0, 20, n + 1)
    g = od.Grid(e, e, e)
    box = od.box(g, (14, 8, 8), (17, 13, 13))
    win = ((8, 13), (8, 13))
    tal = [od.cell_flux("c", box), od.surface_current("j", "x", 13, window=win),
           od.surface_flux("s", "x", 13, window=win), od.point_flux("p", (15.5, 10.5, 10.5))]
    return g, tal


def test_forward_matches_monte_carlo():
    """Point source, two groups with upscatter: every tally type within the Monte Carlo's
    3 sigma plus 4 % of discretisation error (1 cm cells,
    0.25 - 0.4 /cm, step characteristic)."""
    xs = two_group()
    g, tal = setup()
    r0 = (4.5, 10.5, 10.5)
    f = od.forward(g, xs, [od.point_source(r0, [1, 0])], tal, quad="qr4x4", tol=1e-7,
                   groups="krylov")
    assert f.solution.balance["relative"] < 1e-6
    mean, err = mc.run(g, xs, r0, [1, 0], 2_000_000, (14, 17, 8, 13, 8, 13), 13.0,
                       (15.5, 10.5, 10.5), (8, 13, 8, 13))
    ref = {"c": (mean[0] / 75, err[0] / 75), "j": (mean[1] + mean[2], err[1] + err[2]),
           "s": (mean[3] / 25, err[3] / 25),
           "p": (mean[4] + od.fcs.direct(g, xs, r0, [1, 0], (15.5, 10.5, 10.5)), err[4])}
    for k, (m, e) in ref.items():
        got = f[k].bins[::-1]                         # groups high to low
        assert np.all(np.abs(got - m) < 3 * e + 0.04 * m), (k, got, m, e)
    j = f["j"].parts
    assert j["plus"] - j["minus"] == pytest.approx(j["net"])
    assert j["plus"] == pytest.approx(mean[1].sum(), rel=0.05)
    assert j["minus"] == pytest.approx(mean[2].sum(), rel=0.08)


def test_uncollided_is_exact_wherever_the_source_sits():
    """The first-collision source makes exactly 1 - (uncollided escape) first collisions,
    with the point source at a cell centre, on a face and on a corner."""
    xs = od.MGXS([[0.3]], [[[[0.0]]]])
    n = 400
    mu, wm = np.polynomial.legendre.leggauss(n)
    ph = (np.arange(2 * n) + 0.5) * math.pi / n
    M, P = np.meshgrid(mu, ph, indexing="ij")
    s = np.sqrt(1 - M ** 2)
    u = np.stack([s * np.cos(P), s * np.sin(P), M], -1)
    for e, r0 in ((np.linspace(0, 20, 21), (4.5, 10.5, 10.5)),
                  (np.linspace(0, 20, 41), (4.5, 10.5, 10.5)),
                  (np.linspace(0, 20, 21), (5.0, 10.0, 10.0))):
        g = od.Grid(e, e, e)
        r = np.asarray(r0)
        d = np.min(np.where(u > 0, (20 - r) / np.where(u > 0, u, 1),
                            np.where(u < 0, -r / np.where(u < 0, u, -1), 1e9)), -1)
        escape = (wm[:, None] * math.pi / n / (4 * math.pi) * np.exp(-0.3 * d)).sum()
        phi = od.fcs.uncollided(g, xs, r0, [1.0])
        assert (0.3 * phi * g.volume).sum() == pytest.approx(1 - escape, rel=2e-3)


def test_forward_and_adjoint_agree():
    """<sigma_d, phi> from the forward solve = <q, phi+> from the adjoint the weight
    windows come from, for a cell tally and a point detector (two different first-
    collision treatments), to the discretisation error."""
    xs = two_group()
    g, tal = setup()
    src = [od.point_source((4.5, 10.5, 10.5), [1, 0])]
    f = od.forward(g, xs, src, tal, tol=1e-7, groups="krylov")
    for k in ("c", "p"):
        w = od.weight_windows(g, xs, src, [t for t in tal if t.name == k], tol=1e-7,
                              groups="krylov")
        assert w.method == "cadis"
        # (the forward point tally integrates along straight lines and stays within 1 %
        # of Monte Carlo on this mesh; the adjoint estimate goes through the collided
        # adjoint flux in the source's cell and converges at first order: 4 % at 1 cm,
        # 2 % at 0.5 cm -- ample for weight windows)
        assert w.estimate == pytest.approx(f[k].value, rel=0.05)
    # a volume source: the same equations exactly, so they agree to the iteration error
    vol = [od.volume_source(od.box(g, (2, 8, 8), (6, 12, 12)), [0.7, 0.3])]
    f = od.forward(g, xs, vol, tal[:1], tol=1e-9, groups="krylov")
    w = od.weight_windows(g, xs, vol, tal[:1], tol=1e-9, groups="krylov")
    assert w.estimate == pytest.approx(f["c"].value, rel=1e-6)


def test_normalisation_bins_and_responses():
    xs = two_group(0.0)
    g, tal = setup(10)
    box = tal[0].cells
    src = [od.volume_source(box, [1, 0], strength=5.0)]
    a = od.forward(g, xs, src, tal[:1], tol=1e-9)
    b = od.forward(g, xs, src, tal[:1], tol=1e-9, normalize=False)
    assert b["c"].value == pytest.approx(5 * a["c"].value)
    # energy bins: a bin edge at a group bound splits nothing; the total is kept
    t = od.cell_flux("e", box, ebins=[1.0, 20.0])
    r = od.forward(g, xs, src, [t, tal[0]], tol=1e-9)
    assert r["e"].bins == pytest.approx(r["c"].bins)
    t2 = od.cell_flux("e2", box, ebins=[0.1, 1.0, 3.16227766, 10.0])
    r2 = od.forward(g, xs, src, [t2], tol=1e-9)["e2"]
    hi = r["c"].bins[1]                                # the 1 - 10 MeV group, flat in lethargy
    assert r2.bins[2:] == pytest.approx([hi / 2, hi / 2])
    assert r2.bins[:2].sum() == pytest.approx(r["c"].bins[0])
    # responses: absorption tally = absorption in the balance
    every = od.cell_flux("abs", np.ones(g.ncell, bool), response="absorption")
    r = od.forward(g, xs, src, [every], tol=1e-9, normalize=False)
    assert r["abs"].value * g.volume.sum() == pytest.approx(
        r.solution.balance["absorption"], rel=1e-6)


def test_boundary_source_and_surface_current():
    """A beam-like boundary source on x-: the current entering is the strength; in a
    purely absorbing slab the net current at depth x follows the E2 function."""
    sig = 0.5
    xs = od.MGXS([[sig]], [[[[0.0]]]], bounds=np.array([2.0, 1.0]))
    x = np.linspace(0, 4, 41)
    g = od.Grid(x, [0, 1], [0, 1], bc=("vacuum", "vacuum", "reflect", "reflect",
                                         "reflect", "reflect"))
    q = od.make_quadrature("gc16x4")
    f = od.forward(g, xs, [od.boundary_source("x-", [1.0])],
                   [od.surface_current("in", "x", 0), od.surface_current("deep", "x", 2)],
                   quad=q, tol=1e-10)
    assert f["in"].parts["plus"] == pytest.approx(1.0, rel=1e-9)
    from scipy.special import expn
    assert f["deep"].parts["net"] == pytest.approx(2 * expn(3, sig * 2), rel=0.01)


def test_spectra_and_response_collapse():
    xs = od.MGXS(np.ones((1, 4)), np.zeros((1, 1, 4, 4)), bounds=np.array([20, 2, 0.5, 1e-3, 1e-9]))
    s = od.line_spectrum(xs, [14.1, 2.5, 0.6, 0.6], [1, 1, 1, 1])
    assert s == pytest.approx([0.5, 0.5, 0, 0])
    w = od.watt_spectrum(xs)
    assert w.sum() == pytest.approx(1.0, abs=1e-6) and w[1] > w[0] and w[1] > w[3]
    h = od.histogram_spectrum(xs, [0.5, 2.0, 20.0], [0, 0.25, 0.75])
    assert h == pytest.approx([0.75, 0.25, 0, 0])
    # a response linear in log-log is reproduced; a constant is constant
    b = xs.bounds
    c = od.collapse_response([1e-10, 30], [3.0, 3.0], b)
    assert c == pytest.approx([3, 3, 3, 3])
    r = od.collapse_response([1e-10, 30], [1e-10, 30], b)        # f(E) = E, 1/E weight
    mean = (b[:-1] - b[1:]) / np.log(b[:-1] / b[1:])
    assert r == pytest.approx(mean, rel=1e-3)
    bins, edges = T.rebin(np.array([1.0, 0, 0, 0]), b, [5.0, 20.0])
    assert bins.sum() == pytest.approx(1.0) and bins[0] == pytest.approx(math.log(2.5) / math.log(10))


def test_mesh_tally_and_tets():
    xs = two_group(0.0)
    e = np.linspace(0, 6, 7)
    g = od.Grid(e, e, e)
    t = od.box_mesh(e, e, e)
    src = [od.volume_source(od.box(g, (2, 2, 2), (4, 4, 4)), [1, 0])]
    srct = [od.volume_source(od.box(t, (2, 2, 2), (4, 4, 4)), [1, 0])]
    fg = od.forward(g, xs, src, [od.mesh_flux("m"), od.cell_flux("c", np.ones(g.ncell, bool)),
                                 od.point_flux("p", (3.1, 3.2, 3.3))], quad="s8", tol=1e-8)
    assert fg["m"].field_total.shape == (g.ncell,)
    assert fg["m"].value == pytest.approx(fg["c"].value, rel=1e-9)
    ft = od.forward(t, xs, srct, [od.mesh_flux("m", grid=g), od.point_flux("p", (3.1, 3.2, 3.3))],
                    quad="s8", tol=1e-8)
    assert ft["m"].value == pytest.approx(fg["m"].value, rel=0.08)   # (coarse: 1 cm cells)
    assert ft["p"].value == pytest.approx(fg["p"].value, rel=0.08)   # next-event on both


def test_weight_windows_fw_cadis_and_wwinp(tmp_path):
    xs = two_group()
    g, tal = setup(10)
    src = [od.point_source((4.5, 10.5, 10.5), [1, 0])]
    w = od.weight_windows(g, xs, src, tal[:2], tol=1e-5)
    assert w.method == "fw-cadis" and w.forward is not None
    lo = w.lower()["n"]
    assert lo.shape == (2, g.ncell) and (lo > 0).all()
    path = w.write(str(tmp_path / "wwinp"))
    head = open(path).read().split("\n")[0].split()
    assert head[:3] == ["1", "1", "1"]
    m = od.weight_windows(g, xs, src, [od.mesh_flux("m")], tol=1e-5)
    assert m.method == "fw-cadis"


def test_options_presets():
    p = od.options.preset("forward")
    assert p["mode"] == "forward" and p["tol"] <= 1e-6
    assert od.options.preset("cadis")["tol"] >= 1e-4
    for k in od.options.TALLIES:
        assert k in T.MCNP
    for k in od.options.RESPONSES:
        assert k is None or k == "array" or k in T.RESPONSES


def test_refined_grid_and_extrapolation():
    e = np.linspace(0, 8, 9)
    mat = np.zeros((8, 8, 8), int)
    mat[:, :, 4:] = 1
    g = od.Grid(e, e, [0, 1], mat.reshape(8, 8, 8)[:1], bc=("vacuum",) * 4 + ("reflect",) * 2)
    f2 = g.refined(2)
    assert f2.ncell == 4 * g.ncell and f2.volume.sum() == pytest.approx(g.volume.sum())
    assert (f2.mat == g.mat[f2.parent]).all() and f2.nz == 1      # the 2-D axis is kept
    xs = od.MGXS([[0.6], [1.5]], np.array([[[[0.3]]], [[[1.2]]]]), bounds=np.array([2, 1]))
    src = [od.volume_source(od.box(g, (0, 0, 0), (2, 8, 1)), [1.0])]
    tal = [od.cell_flux("far", od.box(g, (6, 0, 0), (8, 8, 1)))]
    x = od.forward_extrapolated(g, xs, src, tal, quad="qr4x4", tol=1e-9)
    ref = od.forward(g.refined(8), xs, [od.volume_source(od.box(g.refined(8), (0, 0, 0),
                                                                (2, 8, 1)), [1.0])],
                     [od.cell_flux("far", od.box(g.refined(8), (6, 0, 0), (8, 8, 1)))],
                     quad="qr4x4", tol=1e-9)["far"].value
    r = x["far"]
    assert abs(r.value - ref) < 0.5 * abs(r.parts["coarse"] - ref)
    assert abs(r.value - ref) < 2 * r.parts["error"] + 1e-3 * ref
