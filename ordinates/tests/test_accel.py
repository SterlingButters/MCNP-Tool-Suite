"""Acceleration: DSA, TSA and two-grid give the same answers in fewer sweeps; the options
registry matches what the solver accepts."""
import numpy as np
import pytest

import ordinates as od
from ordinates import accel, options
from ordinates import quadrature as Q


def thick_box(n=12, c=(0.999, 0.98)):
    e = np.linspace(0, 30, n + 1)
    mat = np.zeros((n, n, n), int)
    mat[:, :, n // 2:] = 1
    src = np.zeros((1, n, n, n))
    src[0, 4:8, 4:8, 1:4] = 1
    return e, mat, src, od.one_group([1.0, 2.0], c)


def run(mesh, xs, src, scheme=None, **kw):
    return od.solve(od.Problem(mesh, xs, Q.make("s4"), source=src, scheme=scheme), tol=1e-7,
                    max_iter=20000, **kw)


def test_diffusion_operator_conserves():
    e = np.linspace(0, 4, 5)
    g = od.Grid(e, e, e, bc=("reflect", "vacuum") * 3)
    d = accel.Diffusion(g)
    D, sr = np.full(64, 0.3), np.full(64, 0.2)
    A = d.matrix(D, sr)
    assert abs(A - A.T).max() < 1e-12 and (A.diagonal() > 0).all()
    f = d.solver(D, sr)(np.ones(64))
    leak = A @ f - sr * g.volume * f                    # what leaves through vacuum faces
    assert (sr * g.volume * f).sum() + leak.sum() == pytest.approx(g.volume.sum())
    inf = od.Grid(e, e, e, bc=("reflect",) * 6)          # mirrors all round: f = s / sigma_r
    assert accel.Diffusion(inf).solver(D, sr)(np.ones(64)) == pytest.approx(5.0)
    t = od.box_mesh(e, e, e)
    dt = accel.Diffusion(t)
    At = dt.matrix(np.full(t.ncell, 0.3), np.full(t.ncell, 0.2))
    assert abs(At - At.T).max() < 1e-12 and At.shape == (384, 384)


def test_dsa_and_tsa_on_a_thick_scattering_box():
    e, mat, src, xs = thick_box()
    g = od.Grid(e, e, e, mat)
    s = src.reshape(1, -1)
    ref = run(g, xs, s, solver="gmres")
    out = {}
    for solver in ("si", "gmres", "bicgstab"):
        for acc in (None, "dsa", "tsa"):
            r = run(g, xs, s, solver=solver, accel=acc)
            out[solver, acc] = r.sweeps
            assert r.converged and not r.notes
            tol = 2e-4 if solver == "si" else 2e-5       # SI stops on a small change
            assert r.balance["absorption"] == pytest.approx(ref.balance["absorption"], rel=tol)
    assert out["si", "dsa"] < out["si", None] / 8          # stable and fast with SC
    assert out["gmres", "dsa"] < out["gmres", None] / 2
    assert out["gmres", "tsa"] < out["gmres", None]
    assert out["si", "tsa"] < out["si", None]
    r = run(g, xs, s, solver="gmres", accel="tsa", tsa_beta=0.3, tsa_sweeps=4)
    assert r.iterations["low_order_sweeps"] > 0 and r.sweeps < out["gmres", None]


def test_dsa_with_diamond_difference_needs_krylov():
    e, mat, src, xs = thick_box()
    g = od.Grid(e, e, e, mat)
    s = src.reshape(1, -1)
    plain = run(g, xs, s, scheme="dd", solver="gmres")
    fast = run(g, xs, s, scheme="dd", solver="gmres", accel="dsa")
    assert fast.sweeps < plain.sweeps
    assert fast.balance["absorption"] == pytest.approx(plain.balance["absorption"], rel=1e-5)
    si = run(g, xs, s, scheme="dd", solver="si", accel="dsa")      # diverges: switched off
    assert si.converged and any("switched off" in n for n in si.notes)
    assert si.balance["absorption"] == pytest.approx(plain.balance["absorption"], rel=1e-3)


def test_accelerators_on_tets_and_in_the_adjoint():
    e = np.linspace(0, 12, 7)
    tm = od.box_mesh(e, e, e)
    xs = od.one_group([1.0], 0.98)
    src = (tm.centers[:, 0] < 4).astype(float)[None]
    det = (tm.centers[:, 0] > 8).astype(float)[None]
    ref = run(tm, xs, src, solver="gmres")
    for acc in ("dsa", "tsa"):
        r = run(tm, xs, src, solver="gmres", accel=acc)
        assert r.converged and r.sweeps <= ref.sweeps
        assert r.balance["absorption"] == pytest.approx(ref.balance["absorption"], rel=1e-5)
        a = od.solve(od.Problem(tm, xs, Q.make("s4"), source=det), adjoint=True, tol=1e-7,
                     accel=acc)
        assert a.integral(src) == pytest.approx(ref.integral(det), rel=1e-5)


def upscatter_set(G=6, c=0.995):
    E = np.geomspace(1.0, 0.01, G)
    M = E * np.exp(-E / 0.1)
    S = np.exp(-np.abs(np.log(E[:, None] / E[None, :]))) * M[None, :]
    S = S / S.sum(1, keepdims=True)
    st = np.full(G, 1.5)
    return od.MGXS(st[None], (c * st[:, None] * S)[None, None], bounds=np.geomspace(2, 0.005, G + 1))


def test_two_grid_for_upscatter():
    xs = upscatter_set()
    e = np.linspace(0, 24, 9)
    g = od.Grid(e, e, e)
    src = np.zeros((xs.G, g.ncell))
    src[0, :64] = 1
    kw = dict(tol=1e-6, max_iter=5000, max_outer=2000)
    p = od.Problem(g, xs, Q.make("s4"), source=src)
    gs = od.solve(p, groups="gs", **kw)
    tg = od.solve(p, groups="gs", two_grid=True, **kw)
    kr = od.solve(p, groups="krylov", **kw)
    assert tg.converged and not tg.notes
    assert tg.iterations["outer"] < gs.iterations["outer"] / 6
    assert tg.sweeps < gs.sweeps / 6
    for s in (tg, kr):                                    # Gauss-Seidel alone stops early
        assert s.balance["absorption"] == pytest.approx(kr.balance["absorption"], rel=1e-5)
    assert gs.balance["absorption"] == pytest.approx(kr.balance["absorption"], rel=1e-3)
    adj = od.solve(od.Problem(g, xs, Q.make("s4"), source=src[::-1].copy()), adjoint=True,
                   groups="gs", two_grid=True, **kw)
    assert adj.converged and adj.iterations["outer"] < gs.iterations["outer"] / 4


def test_block_krylov_resolves_every_group():
    """A weak group far from the source converges as well as the strong ones."""
    xs = upscatter_set(c=0.9)
    e = np.linspace(0, 40, 11)
    g = od.Grid(e, e, e)
    src = np.zeros((xs.G, g.ncell))
    src[0, :10] = 1
    p = od.Problem(g, xs, Q.make("s4"), source=src)
    loose = od.solve(p, groups="krylov", tol=1e-4)
    tight = od.solve(p, groups="krylov", tol=1e-10)
    far = slice(-100, None)
    for grp in range(xs.G):
        a, b = loose.scalar()[grp, far], tight.scalar()[grp, far]
        assert np.linalg.norm(a - b) / np.linalg.norm(tight.scalar()[grp]) < 2e-4


def test_options_registry_matches_the_solver():
    o = options.OPTIONS
    e = np.linspace(0, 4, 5)
    g, xs = od.Grid(e, e, e), od.one_group([1.0], 0.5)
    src = np.ones((1, 64))
    for solver in [c["value"] for c in o["solver"]["choices"]]:
        for acc in [c["value"] for c in o["accel"]["choices"]]:
            s = od.solve(od.Problem(g, xs, Q.make("s2"), source=src), solver=solver, accel=acc)
            assert s.converged
    for grp in [c["value"] for c in o["groups"]["choices"]]:
        od.solve(od.Problem(g, xs, Q.make("s2"), source=src), groups=grp)
    for sch in [c["value"] for c in o["scheme_grid"]["choices"]]:
        od.solve(od.Problem(g, xs, Q.make("s2"), source=src, scheme=sch))
    t = od.box_mesh(e, e, e)
    for sch in [c["value"] for c in o["scheme_tets"]["choices"]]:
        od.solve(od.Problem(t, xs, Q.make("s2"), source=np.ones((1, t.ncell)), scheme=sch))
    for fam in [c["value"] for c in o["quadrature"]["choices"]]:
        Q.make({"qr": "qr2x2", "lqn": "lqn4", "gc": "gc2x2", "t": "t2", "leb": "leb5"}[fam])
    d = options.defaults()
    assert d["solver"] == "gmres" and d["accel"] is None and d["scheme_grid"] == "sc"
    assert all(v["hint"] and v["label"] for v in o.values())
    assert all(c["hint"] for v in o.values() for c in v.get("choices", []))
    text = options.describe("accel")
    assert "Diffusion synthetic" in text and "Krylov" in text
    assert {c["value"] for c in o["self_shielding"]["choices"]} == {"none", "mixture", "lump"}
    assert {c["value"] for c in o["thermal"]["choices"]} == {"rest", "free_gas", "sab"}
