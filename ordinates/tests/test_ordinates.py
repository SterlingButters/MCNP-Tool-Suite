"""Solver tests: quadratures, cell schemes, balance, analytic answers, adjoint
reciprocity, grid against tets, Krylov against source iteration, point sources, CADIS."""
import math
import os

import numpy as np
import pytest
from scipy.special import expn

import ordinates as od
from ordinates import quadrature as Q
from ordinates.grid import sc_cell

FOUR_PI = 4 * math.pi


# ------------------------------------------------------------------ quadratures
@pytest.mark.parametrize("name,exact", [("s2", 2), ("s4", 4), ("s8", 8), ("s16", 16),
                                        ("gc4x4", 6), ("leb17", 16)])
def test_quadrature_integrates_polynomials(name, exact):
    q = Q.make(name)
    assert q.w.sum() == pytest.approx(FOUR_PI, rel=1e-12) and (q.w > 0).all()
    assert np.allclose(np.linalg.norm(q.dirs, axis=1), 1)
    for k in range(2, exact + 1, 2):                      # even powers of each cosine
        for a in range(3):
            assert (q.w * q.dirs[:, a] ** k).sum() / FOUR_PI == pytest.approx(1 / (k + 1), abs=2e-7)
    assert (q.mirror() >= 0).all()                        # symmetric: mirrors exist


def test_level_symmetric_weights_are_the_textbook_ones():
    w8 = sorted(set(np.round(Q.level_symmetric(8).w / (math.pi / 2), 7)))
    assert w8 == pytest.approx([0.0907407, 0.0925926, 0.1209877], abs=2e-7)   # Lewis & Miller
    assert Q.level_symmetric(8).n == 80 and Q.level_symmetric(16).n == 288


def test_octant_range_and_triangular_sets():
    q = Q.octant_range(4, 4)                               # half-range currents: spectral
    for a in range(3):
        assert (q.w * np.abs(q.dirs[:, a])).sum() / FOUR_PI == pytest.approx(0.5, abs=1e-5)
    t = Q.triangular(5)
    assert t.n == 8 * 25 and (t.w > 0).all() and t.w.max() / t.w.min() < 4
    assert (t.w * t.dirs[:, 2] ** 2).sum() / FOUR_PI == pytest.approx(1 / 3, abs=2e-3)
    assert Q.level_symmetric(8).orthogonality(3) < 1e-12
    assert Q.level_symmetric(4).orthogonality(3) > 1e-2     # S4 cannot carry P3


def test_harmonics_addition_theorem_and_conservative_moments():
    rng = np.random.default_rng(0)
    a, b = rng.normal(size=(2, 3))
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    Ya, ls = Q.harmonics(5, a)
    Yb, _ = Q.harmonics(5, b)
    from numpy.polynomial.legendre import legval
    for l in range(6):
        assert (Ya[0, ls == l] * Yb[0, ls == l]).sum() == pytest.approx(
            legval(a @ b, [0] * l + [1]), abs=1e-12)
    for q in (Q.triangular(3), Q.octant_range(2, 2)):       # sets that are not exact
        m2d, d2m, ls = q.moments(3)
        assert np.abs((q.w[:, None] * m2d).sum(0)[1:]).max() < 1e-14   # no net particles
        assert (q.w * m2d[:, 0]).sum() == pytest.approx(1.0)


# ------------------------------------------------------------------ cell schemes
def test_step_characteristic_cell_conserves_and_is_positive():
    rng = np.random.default_rng(1)
    for _ in range(3000):
        c = rng.uniform(0, 3, 3) * (rng.uniform(size=3) > 0.15)
        if c.sum() == 0:
            continue
        sig, q = rng.choice([0, 1e-6, 0.3, 5, 200]), rng.uniform(0, 2)
        p = rng.uniform(0, 2, 3)
        pb, ox, oy, oz = sc_cell(*c, sig, q, *p)
        res = c[0] * (ox - p[0]) + c[1] * (oy - p[1]) + c[2] * (oz - p[2]) + sig * pb - q
        assert abs(res) < 1e-12 * (q + c.sum() + 1) and min(pb, ox, oy, oz) >= 0
    # one dimension: the textbook step characteristic
    tau = 0.8
    pb, ox, _, _ = sc_cell(1.0, 0.0, 0.0, tau, 0.0, 1.0, 0.0, 0.0)
    assert ox == pytest.approx(math.exp(-tau)) and pb == pytest.approx((1 - math.exp(-tau)) / tau)


# ------------------------------------------------------------------ analytic answers
def multigroup_set():
    st = np.array([[1.0, 1.4, 2.0], [0.3, 0.5, 0.9]])
    s0 = np.array([[[0.5, 0.2, 0.05], [0.0, 0.7, 0.3], [0.0, 0.15, 1.2]],
                   [[0.1, 0.05, 0.01], [0.0, 0.2, 0.1], [0.0, 0.02, 0.4]]])
    return od.MGXS(st, np.stack([s0, 0.3 * s0], 1), nu_sigma_f=[[0.05, 0.1, 0.4], [0, 0, 0]],
                   chi=[[0.9, 0.1, 0.0], [0, 0, 0]], bounds=[20, 1, 1e-3, 1e-9])


@pytest.mark.parametrize("solver,groups", [("si", "gs"), ("gmres", "gs"), ("gmres", "krylov"),
                                           ("bicgstab", "krylov")])
def test_infinite_medium_multigroup(solver, groups):
    """One cell between mirrors: phi = (Sigma_t - S^T - chi nuSigma_f^T)^-1 q, with
    upscatter and fission."""
    xs = multigroup_set()
    g = od.Grid([0, 1], [0, 1], [0, 1], bc=("reflect",) * 6)
    q = np.array([[1.0], [0.3], [0.0]])
    s = od.solve(od.Problem(g, xs, Q.make("s4"), source=q), solver=solver, groups=groups,
                 tol=1e-11)
    A = np.diag(xs.sigma_t[0]) - xs.transfer()[0, 0].T
    assert s.scalar()[:, 0] == pytest.approx(np.linalg.solve(A, q[:, 0]), rel=1e-8)
    b = s.balance
    assert b["leakage"] == 0 and b["relative"] < 1e-8
    assert b["source"] + b["production"] == pytest.approx(b["absorption"], rel=1e-8)
    assert np.abs(b["group"]["residual"]).max() < 1e-8


@pytest.mark.parametrize("scheme,tol", [("sc", 0.012), ("dd", 0.012), ("step", 0.04)])
def test_slab_with_boundary_source(scheme, tol):
    """Isotropic flux entering a purely absorbing slab: phi(z) = E2(z); what enters is
    absorbed or leaks out of the far side (2 E3(5) of the half entering)."""
    zz = np.linspace(0, 5, 201)
    g = od.Grid([0, 1], [0, 1], zz, bc=("reflect",) * 4 + ("vacuum",) * 2)
    bnd = np.zeros((1, 6))
    bnd[0, 4] = 1 / (2 * math.pi)
    s = od.solve(od.Problem(g, od.one_group([1.0], 0.0), Q.octant_range(8, 2), boundary=bnd,
                            scheme=scheme))
    zc = 0.5 * (zz[1:] + zz[:-1])
    assert np.abs(s.scalar()[0] - expn(2, zc)).max() < tol
    b = s.balance
    assert b["source"] == pytest.approx(0.5, rel=1e-6)               # the entering current
    assert b["relative"] < 1e-12                                     # in = absorbed + out
    assert b["leakage"] == pytest.approx(expn(3, 5.0), rel=0.1 if scheme == "step" else 0.01)
    assert b["outflow"][0, 5] == pytest.approx(b["leakage"])         # all through z+


def test_constant_solution_on_grid_and_tets():
    """With an isotropic flux psi_b entering everywhere and q = 4 pi sigma_a psi_b the
    answer is psi_b everywhere, whatever the mesh, materials or scheme."""
    xs = od.one_group([1.0, 0.4], [0.5, 0.9])
    psib = 0.37
    e = np.linspace(0, 3, 5)
    mat = (np.arange(64) % 2).reshape(4, 4, 4)
    g = od.Grid(e, e, e, mat)
    for scheme in ("sc", "dd", "step"):
        src = (FOUR_PI * xs.sigma_a[g.mat, 0] * psib)[None]
        s = od.solve(od.Problem(g, xs, Q.make("s4"), source=src, boundary=np.full((1, 6), psib),
                                scheme=scheme), tol=1e-12)
        assert np.abs(s.phi[0, 0] / FOUR_PI - psib).max() < 1e-10
    tm = od.box_mesh(e, e, e, mat)
    for scheme in ("ld", "lumped", "step"):
        src = (FOUR_PI * xs.sigma_a[tm.mat, 0] * psib)[None]
        s = od.solve(od.Problem(tm, xs, Q.make("s4"), source=src, boundary=np.array([[psib]]),
                                scheme=scheme), tol=1e-12)
        assert np.abs(s.phi[0, 0] / FOUR_PI - psib).max() < 1e-10
        assert s.balance["relative"] < 1e-11
        assert s.balance["source"] == pytest.approx(s.balance["absorption"] + s.balance["leakage"])


# ------------------------------------------------------------------ balance, solvers
def box_problem(n=10, c=(0.7, 0.9)):
    e = np.linspace(0, 6, n + 1)
    mat = np.zeros((n, n, n), int)
    mat[:, :, n // 2:] = 1
    src = np.zeros((1, n, n, n))
    src[0, n // 3:2 * n // 3, n // 3:2 * n // 3, 1:n // 3] = 1.0
    return e, mat, src, od.one_group([1.0, 0.5], c)


@pytest.mark.parametrize("scheme", ["sc", "dd", "step"])
@pytest.mark.parametrize("solver", ["si", "gmres", "bicgstab", "lgmres", "gcrotmk", "tfqmr"])
def test_grid_balance_and_solvers_agree(scheme, solver):
    e, mat, src, xs = box_problem()
    g = od.Grid(e, e, e, mat)
    s = od.solve(od.Problem(g, xs, Q.make("s4"), source=src.reshape(1, -1), scheme=scheme),
                 solver=solver, tol=1e-9)
    b = s.balance
    assert s.converged and b["relative"] < 1e-7
    assert b["source"] == pytest.approx(b["absorption"] + b["leakage"], rel=1e-7)
    ref = od.solve(od.Problem(g, xs, Q.make("s4"), source=src.reshape(1, -1), scheme=scheme),
                   solver="si", tol=1e-11)
    assert np.abs(s.phi - ref.phi).max() < 2e-7 * ref.phi.max()


def test_krylov_needs_far_fewer_sweeps_when_scattering_dominates():
    e, mat, src, xs = box_problem(c=(0.99, 0.995))
    g = od.Grid(e * 3, e * 3, e * 3, mat)
    kw = dict(source=src.reshape(1, -1))
    si = od.solve(od.Problem(g, xs, Q.make("s4"), **kw), solver="si", tol=1e-6, max_iter=5000)
    gm = od.solve(od.Problem(g, xs, Q.make("s4"), **kw), solver="gmres", tol=1e-8)
    assert gm.sweeps < si.sweeps / 4
    # source iteration stops on a small change, far from converged; GMRES is the reference
    assert abs(si.balance["absorption"] / gm.balance["absorption"] - 1) < 2e-2
    assert gm.balance["relative"] < 1e-6 < si.balance["relative"]


@pytest.mark.parametrize("scheme", ["ld", "lumped", "step"])
def test_tets_balance_and_agree_with_the_grid(scheme):
    e, mat, src, xs = box_problem(8)
    tm = od.box_mesh(e, e, e, mat)
    ts = np.repeat(src.reshape(1, -1), 6, axis=1)
    s = od.solve(od.Problem(tm, xs, Q.make("s4"), source=ts, scheme=scheme), tol=1e-9)
    b = s.balance
    assert not tm.lagged and s.converged and b["relative"] < 1e-7
    assert b["source"] == pytest.approx(6 * src.sum() * (e[1] - e[0]) ** 3 / 6)
    g = od.solve(od.Problem(od.Grid(e, e, e, mat), xs, Q.make("s4"), source=src.reshape(1, -1),
                            scheme="dd"), tol=1e-9)
    # different discretisations of the same problem on a coarse mesh
    rel = 0.15 if scheme == "step" else 0.08               # (step is the diffusive one)
    assert b["absorption"] == pytest.approx(g.balance["absorption"], rel=rel)
    assert b["leakage"] == pytest.approx(g.balance["leakage"], rel=2 * rel)


def test_tets_and_grid_converge_to_the_same_answer():
    out = {}
    for n in (6, 12):
        e, mat, src, xs = box_problem(n)
        g = od.solve(od.Problem(od.Grid(e, e, e, mat), xs, Q.make("s4"),
                                source=src.reshape(1, -1), scheme="dd"), tol=1e-8)
        t = od.solve(od.Problem(od.box_mesh(e, e, e, mat), xs, Q.make("s4"),
                                source=np.repeat(src.reshape(1, -1), 6, axis=1)), tol=1e-8)
        out[n] = (g.balance["absorption"] / g.balance["source"],
                  t.balance["absorption"] / t.balance["source"])
    assert abs(out[12][0] - out[12][1]) < 0.6 * abs(out[6][0] - out[6][1]) + 1e-4
    assert abs(out[12][0] - out[12][1]) < 0.01


def test_random_delaunay_mesh_has_no_cycles_and_lagged_faces_converge():
    from scipy.spatial import Delaunay
    rng = np.random.default_rng(5)
    c = np.array([[i, j, k] for i in (0, 4) for j in (0, 4) for k in (0, 4)], float)
    P = np.vstack([c, rng.uniform(0, 4, (150, 3))])
    tm = od.TetMesh(P, Delaunay(P).simplices)
    assert tm.volume.sum() == pytest.approx(64) and tm.boundary_area == pytest.approx(96)
    xs = od.one_group([1.0], [0.8])
    src = (tm.centers[:, 0] < 1.5).astype(float)[None]
    ref = od.solve(od.Problem(tm, xs, Q.make("s4"), source=src), tol=1e-10)
    assert not tm.lagged and ref.balance["relative"] < 1e-8      # Delaunay: acyclic
    lag = od.TetMesh(P, Delaunay(P).simplices)
    lag._force_lag = 0.05                                         # lag 5 % of the faces
    s = od.solve(od.Problem(lag, xs, Q.make("s4"), source=src), tol=1e-10, max_iter=3000)
    assert lag.lagged and s.converged and any("source iteration" in n for n in s.notes)
    assert np.abs(s.phi - ref.phi).max() < 1e-7 * ref.phi.max()
    assert s.balance["relative"] < 1e-7


def test_mirrors_reproduce_the_full_problem():
    e2, eh = np.linspace(-4, 4, 13), np.linspace(0, 4, 7)
    xs = od.one_group([1.0], 0.6)
    s = np.zeros((1, 12, 12, 12))
    s[0, 4:8, 4:8, 4:8] = 1
    full = od.solve(od.Problem(od.Grid(e2, e2, e2), xs, Q.make("s6"), source=s.reshape(1, -1)),
                    tol=1e-10)
    sh = np.zeros((1, 6, 6, 6))
    sh[0, :2, :2, :2] = 1
    half = od.solve(od.Problem(od.Grid(eh, eh, eh, bc=("reflect", "vacuum") * 3), xs,
                               Q.make("s6"), source=sh.reshape(1, -1)), tol=1e-10)
    a = full.scalar()[0].reshape(12, 12, 12)[6:, 6:, 6:]
    assert np.abs(a - half.scalar()[0].reshape(6, 6, 6)).max() < 1e-9
    assert half.balance["leakage"] == pytest.approx(full.balance["leakage"] / 8, rel=1e-8)
    assert half.sweeps == full.sweeps                             # mirrors cost nothing


# ------------------------------------------------------------------ adjoint
@pytest.mark.parametrize("mesh", ["grid", "tets"])
@pytest.mark.parametrize("groups", ["gs", "krylov"])
def test_forward_and_adjoint_give_the_same_response(mesh, groups):
    """<detector, forward flux> = <source, adjoint flux>, with upscatter, fission and P1
    scattering on a random two-material map."""
    xs = multigroup_set()
    rng = np.random.default_rng(3)
    n = 6
    e = np.linspace(0, 6, n + 1)
    mat = (rng.uniform(size=(n, n, n)) > 0.5).astype(int)
    src = np.zeros((3, n, n, n))
    src[0, 1:3, 1:3, 1:3], src[1, 1:3, 1:3, 1:3] = 1.0, 0.3
    det = np.zeros((3, n, n, n))
    det[:, 4:, 3:, 4:] = np.array([0.2, 1.0, 3.0])[:, None, None, None]
    if mesh == "grid":
        m, rep = od.Grid(e, e, e, mat), 1
    else:
        m, rep = od.box_mesh(e, e, e, mat), 6
    src, det = (np.repeat(a.reshape(3, -1), rep, axis=1) for a in (src, det))
    q = Q.octant_range(2, 2)
    f = od.solve(od.Problem(m, xs, q, source=src), groups=groups, tol=1e-9)
    a = od.solve(od.Problem(m, xs, q, source=det), adjoint=True, groups=groups, tol=1e-9)
    assert f.integral(det) == pytest.approx(a.integral(src), rel=1e-6)
    assert f.balance["relative"] < 1e-7 and a.balance["relative"] < 1e-7
    assert a.adjoint and a.phi.shape == f.phi.shape


# ------------------------------------------------------------------ point sources
def test_first_collision_source():
    n = 16
    e = np.linspace(0, 8, n + 1)
    g = od.Grid(e, e, e)
    xs = od.one_group([0.5], 0.5)
    r0, rd = np.array([2.25, 2.25, 2.25]), np.array([6.25, 5.75, 4.25])
    mom, unc = od.first_collision(g, xs, r0, [1.0])
    d = np.linalg.norm(g.centers - r0, axis=1)
    far = d > 6 * 0.5 * 3 ** 0.5                         # (nearer cells are averaged)
    assert unc[0, far] == pytest.approx(np.exp(-0.5 * d[far]) / (FOUR_PI * d[far] ** 2), rel=1e-9)
    # every particle either leaves uncollided or has a first collision in the box
    collided = (unc[0] * 0.5 * g.volume).sum()
    assert 0.6 < collided < 1.0
    f = od.solve(od.Problem(g, xs, Q.make("s8"), moments=mom, uncollided=unc), tol=1e-8)
    assert f.balance["source"] == pytest.approx(0.5 * collided, rel=1e-9)   # c x collisions
    assert f.balance["relative"] < 1e-6
    amom, aunc = od.first_collision(g, xs, rd, [1.0], adjoint=True)
    a = od.solve(od.Problem(g, xs, Q.make("s8"), moments=amom, uncollided=aunc), adjoint=True,
                 tol=1e-8)
    fwd, adj = f.scalar()[0, g.cell_index(rd)], a.scalar()[0, g.cell_index(r0)]
    assert fwd == pytest.approx(adj, rel=0.02)            # point source <-> point detector
    assert fwd > unc[0, g.cell_index(rd)]                 # scattering adds to it


# ------------------------------------------------------------------ CADIS
def cadis_case():
    n = 12
    e = np.linspace(0, 12, n + 1)
    mat = np.zeros((n, n, n), int)
    mat[:, :, 5:8] = 1                                    # a shield slab across x
    g = od.Grid(e, e, e, mat)
    st = np.array([[0.2, 0.3], [1.0, 1.5]])
    s0 = np.array([[[0.08, 0.06], [0.0, 0.2]], [[0.3, 0.3], [0.0, 0.9]]])
    xs = od.MGXS(st, s0, bounds=[10.0, 0.1, 1e-8])
    src = np.zeros((2, n, n, n))
    src[0, 5:7, 5:7, 1:3] = 1.0
    det = np.zeros((2, n, n, n))
    det[:, 5:7, 5:7, 10:12] = np.array([1.0, 2.0])[:, None, None, None]
    return g, xs, src.reshape(2, -1), det.reshape(2, -1)


def test_cadis_weight_windows_and_biased_source(tmp_path):
    g, xs, src, det = cadis_case()
    q = Q.make("s6")
    adj = od.solve(od.Problem(g, xs, q, source=det), adjoint=True, tol=1e-8)
    fwd = od.solve(od.Problem(g, xs, q, source=src), tol=1e-8)
    c = od.cadis(adj, src, ratio=5.0)
    total = (src * g.volume).sum()
    assert c.response == pytest.approx(fwd.integral(det) / total, rel=1e-6)   # per particle
    assert c.biased.sum() == pytest.approx(1) and c.source.sum() == pytest.approx(1)
    on = c.source > 0
    # born in the window: start weight = target weight = R / phi+
    assert c.start_weight()[on] == pytest.approx(c.target()[on], rel=1e-9)
    assert c.lower[on] == pytest.approx(c.target()[on] / 3)                    # 2 / (1 + 5)
    # importance rises towards the detector: windows fall along z
    col = c.lower[0].reshape(12, 12, 12)[6, 6, :]
    assert (np.diff(col[1:11]) < 0).all() and col[1] / col[10] > 100
    path = od.mcnpio.write_wwinp(str(tmp_path / "wwinp"), g, {"n": c.lower}, {"n": xs.bounds})
    head = open(path).read().split("\n")
    assert head[0].split()[:4] == ["1", "1", "1", "10"] and head[1].split() == ["2"]
    try:
        from mcnpviz import wwio
    except ImportError:
        wwio = None
    if wwio is not None:                                  # the suite's reader agrees
        m = wwio.read(path)
        p = m.particles[1]
        assert m.shape == (12, 12, 12) and p.energies == pytest.approx([0.1, 10.0])
        back = p.bounds.reshape(2, 12, 12, 12).transpose(0, 3, 2, 1).reshape(2, -1)
        assert back == pytest.approx(c.lower[::-1], rel=1e-4)
    assert od.mcnpio.wwp_card("n", 5.0) == "WWP:n 5 3 100 0 -1"


def test_source_bias_cards():
    g, xs, src, det = cadis_case()
    adj = od.solve(od.Problem(g, xs, Q.make("s6"), source=det), adjoint=True, tol=1e-8)
    c = od.cadis(adj, src)
    cards = od.mcnpio.mesh_source(c, first=10, tr0=100)
    text = "\n".join(cards)
    n_cells = int((c.source.sum(0) > 0).sum())
    assert f"TR=D10 X=D11 Y=D12 Z=D13 ERG=FTR=D14" in cards[1]
    assert sum(ln.startswith("TR") for ln in cards) == n_cells == 8
    assert all(len(ln) <= 80 for ln in cards)
    sb = [ln for ln in cards if ln.startswith("SB10")][0].split()[1:]
    sp = [ln for ln in cards if ln.startswith("SP10")][0].split()[1:]
    assert sum(map(float, sb)) == pytest.approx(1, abs=1e-4)
    # cells nearer the detector are sampled more often than their true share
    assert max(float(b) / float(p) for b, p in zip(sb, sp)) > 1.05
    # a point source: energy biased by the adjoint spectrum at the point
    pt = g.centers[int(np.argmax(src[0]))]
    cp = od.cadis(adj, [[0.5, 0.5]], points=[pt])
    e = od.mcnpio.bias_energy(cp, pt, 3)
    assert e[1] == "SI3 H 1e-08 0.1 10" and e[2].split()[:3] == ["SP3", "D", "0"]
    b = [float(v) for v in e[3].split()[3:]]
    phi = adj.scalar()[:, g.cell_index(pt)][::-1]
    assert b == pytest.approx(phi / phi.sum(), rel=1e-4)
    assert od.mcnpio.bias_bins([0, 1, 2], [0.5, 0.5], [1.0, 3.0], 7) == ["SB7 D 0 0.25 0.75"]


def test_fw_cadis_evens_out_the_tallies():
    g, xs, src, det = cadis_case()
    q = Q.make("s6")
    fwd = od.solve(od.Problem(g, xs, q, source=src), tol=1e-8)
    resp = np.ones_like(det)                              # flux everywhere (a mesh tally)
    qa = od.fw_cadis_source(fwd, resp)
    phi = fwd.scalar()
    assert (qa * phi).sum(0) == pytest.approx(np.ones(g.ncell))   # every cell: response 1
    regions = np.full(g.ncell, -1)
    regions[det[0] > 0] = 0
    regions[src[0] > 0] = 1
    qr = od.fw_cadis_source(fwd, resp, regions=regions)
    for r in (0, 1):
        m = regions == r
        assert (qr[:, m] * phi[:, m] * g.volume[m]).sum() == pytest.approx(1.0)
    adj = od.solve(od.Problem(g, xs, q, source=qa), adjoint=True, tol=1e-6)
    c = od.cadis(adj, src)
    # Monte Carlo particle density = flux / weight: FW-CADIS evens it out, so the target
    # weights follow the forward flux down through the shield
    w = c.target()[0].reshape(12, 12, 12)[6, 6, 1:11]
    f = phi[0].reshape(12, 12, 12)[6, 6, 1:11]
    assert np.corrcoef(np.log(w), np.log(f))[0, 1] > 0.9
    assert np.std(np.log(f / w)) < 0.7 * np.std(np.log(f))


def test_tet_solution_onto_a_window_grid():
    e = np.linspace(0, 6, 7)
    tm = od.box_mesh(e, e, e)
    xs = od.one_group([0.5], 0.5)
    det = (tm.centers[:, 2] > 5).astype(float)[None]
    adj = od.solve(od.Problem(tm, xs, Q.make("s4"), source=det), adjoint=True, tol=1e-8)
    grid = od.Grid(np.linspace(0, 6, 4), np.linspace(0, 6, 4), np.linspace(-2, 6, 5))
    phi = od.on_grid(adj, grid)
    assert phi.shape == (1, 36) and (phi > 0).all()
    col = phi[0].reshape(4, 3, 3)[:, 1, 1]
    assert col[0] == col[1]                               # below the mesh: nearest value
    assert (np.diff(col[1:]) > 0).all()                   # rising towards the detector
    # the grid average of the tets equals the volume-weighted tet average
    assert (phi[0].reshape(4, 3, 3)[1:] * 8).sum() == pytest.approx(
        (adj.scalar()[0] * tm.volume).sum(), rel=1e-9)


def test_facing_mirrors_fall_back_to_source_iteration():
    """Mirrors that face each other across several cells lag their fluxes by a sweep:
    still the right answer, by source iteration."""
    xs = od.one_group([1.0], 0.5)
    e = np.linspace(0, 3, 5)
    g = od.Grid(e, e, e, bc=("reflect",) * 6)
    s = od.solve(od.Problem(g, xs, Q.make("s4"), source=np.ones((1, 64))), tol=1e-10,
                 max_iter=5000)
    assert s.converged and any("source iteration" in n for n in s.notes)
    assert s.scalar()[0] == pytest.approx(2.0, rel=1e-8)          # q / sigma_a everywhere
    slab = od.Grid(e, [0, 1], [0, 1], bc=("reflect",) * 6)
    src = np.zeros((1, 4))
    src[0, 0] = 1
    s = od.solve(od.Problem(slab, xs, Q.make("s8"), source=src), tol=1e-10, max_iter=5000)
    assert (np.diff(s.scalar()[0]) < 0).all()
    assert s.balance["absorption"] == pytest.approx(0.75, rel=1e-8) and s.balance["leakage"] == 0
