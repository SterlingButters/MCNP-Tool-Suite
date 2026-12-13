"""ordinates.phantom: a body's response function by direction, and windows for a body that
could be anywhere (docs/math.md section 17)."""
import math

import numpy as np
import pytest

import ordinates as od
from ordinates import phantom as ph

# two groups; 0 void, 1 a scatterer with downscatter, 2 a pure absorber
ST = np.array([[0.0, 0.0], [0.30, 0.60], [0.25, 0.50]])
SS = np.zeros((3, 1, 2, 2))
SS[1, 0] = [[0.18, 0.08], [0.0, 0.45]]
XS = od.MGXS(ST, SS, names=["void", "scatterer", "absorber"])
R = np.array([1.0, 0.4])


def body(mat_of, n=(8, 6, 6), h=2.0):
    """A box of n voxels of h cm; mat_of(center) -> material."""
    e = [np.arange(k + 1) * h for k in n]
    g = od.Grid(*e)
    mat = np.array([mat_of(c) for c in g.centers], np.int64)
    return od.Grid(*e, mat)


def target_of(grid, lo, hi):
    c = grid.centers
    return np.all((c > lo) & (c < hi), axis=1)


def test_flows_by_direction_add_up_to_the_leakage():
    g = body(lambda c: 1)
    q = np.zeros((2, g.ncell)); q[0, g.ncell // 2] = 1.0
    quad = od.quadrature.make("qr4x4")
    sol = od.solve(od.Problem(g, XS, quad, source=q, directions=True), tol=1e-10)
    d = sol.directional
    assert d.shape == (2, quad.n, 12)
    assert np.allclose((quad.w[None, :, None] * d[:, :, :6]).sum(1), sol.balance["outflow"],
                       rtol=1e-10, atol=1e-14)


@pytest.mark.parametrize("fcs", [False, True])
def test_an_empty_body_scores_its_target_volume_from_every_direction(fcs):
    g = body(lambda c: 0)
    tgt = target_of(g, (6, 4, 4), (10, 8, 8))
    rf = ph.response_function(g, XS, tgt, R, quad="qr4x4", first_collision=fcs, tol=1e-10)
    V = g.volume[tgt].sum()
    assert np.allclose(rf.A, R[:, None] * V, rtol=1e-6)
    assert np.allclose(rf.isotropic(), R * V, rtol=1e-6)


def test_a_pure_absorber_along_an_axis_is_exp_of_the_wall():
    # target cube in the middle, 2 cm absorber walls along x only (y, z void)
    g = body(lambda c: 2 if (c[0] < 2 or c[0] > 14) else 0, n=(8, 6, 6))
    tgt = target_of(g, (6, 4, 4), (10, 8, 8))
    rf = ph.response_function(g, XS, tgt, R, quad="qr4x4", tol=1e-10)
    V = g.volume[tgt].sum()
    got = rf.along([1.0, 0.0, 0.0])
    assert np.allclose(got, R * V * np.exp(-ST[2] * 2.0), rtol=1e-6)


def test_an_isotropic_field_gives_four_pi_abar():
    # a scattering box with a void cavity; the target in the cavity. An isotropic incoming
    # flux psi_b = 1 on every face of the grid (vacuum around the body) is a uniform
    # isotropic field: the forward response is 4 pi sum_g Abar_g -- exactly for the plain
    # adjoint (the step-characteristic sweep is reciprocal), and within the mesh's error
    # for the first-collision split (which converges to the same value, faster)
    def m(c):
        inside = np.all((c > 4) & (c < np.array([12, 8, 8])))
        return 0 if inside else 1
    g = body(m)
    tgt = target_of(g, (6, 4, 4), (10, 8, 8))
    quad = od.quadrature.make("qr6x6")
    fwd = od.solve(od.Problem(g, XS, quad, boundary=np.ones((2, 6))), tol=1e-10)
    resp = float((R[:, None] * fwd.scalar()[:, tgt] * g.volume[tgt][None]).sum())
    plain = ph.response_function(g, XS, tgt, R, quad=quad, first_collision=False, tol=1e-10)
    assert resp == pytest.approx(4 * math.pi * plain.isotropic().sum(), rel=1e-7)
    split = ph.response_function(g, XS, tgt, R, quad=quad, tol=1e-10)
    assert resp == pytest.approx(4 * math.pi * split.isotropic().sum(), rel=0.06)


def test_windows_for_a_body_anywhere_in_a_region():
    g = body(lambda c: 1 if c[0] < 4 else 0, n=(10, 6, 6))
    region = g.centers[:, 0] > 8
    abar = np.array([2.0, 0.5])
    w = ph.windows(g, XS, [od.point_source((1.0, 6.0, 6.0), [1.0, 0.0])], region, [abar],
                   quad="qr4x4", tol=1e-8)
    phi = np.maximum(w.forward.solution.scalar(), 0.0)
    own = (abar[:, None] * phi).sum(0)
    q = w.adjoint.problem.source
    assert np.all(q[:, ~region] == 0)
    # FW-CADIS: each voxel's response divided by its own forward estimate
    assert np.allclose(q[:, region], (abar[:, None] / own[None, :])[:, region], rtol=1e-10)
    est = ph.map_estimate(w.forward.solution, abar, region)
    assert np.allclose(est[region], own[region]) and np.all(est[~region] == 0)
    assert (w.cadis.lower > 0).any()


def test_groups_must_match():
    g = body(lambda c: 0)
    tgt = target_of(g, (6, 4, 4), (10, 8, 8))
    rf = ph.response_function(g, XS, tgt, R, quad="qr2x2", first_collision=False)
    other = od.MGXS(ST, SS, bounds=np.array([20.0, 1.0, 1e-5]))
    with pytest.raises(ValueError, match="groups"):
        ph._check_groups(rf, other)
