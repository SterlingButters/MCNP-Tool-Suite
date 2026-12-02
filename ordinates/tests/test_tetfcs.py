"""The first-collision source on tet meshes: lines followed tet to tet (and across gaps
in the mesh), the uncollided flux exact wherever the source sits, the linear loads, and
point sources and detectors on tets against Monte Carlo."""
import math
import sys

import numpy as np
import pytest

import ordinates as od
from ordinates import tetfcs
from ordinates.quadrature import harmonics

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import mc_reference as mc                                        # noqa: E402
from test_forward import two_group                               # noqa: E402


def _escape(r0, lo, hi, sig, n=400):
    """Uncollided escape probability from a point in a box (fine product quadrature)."""
    d, w = tetfcs._sphere(n)
    r0, lo, hi = (np.asarray(a, float) for a in (r0, lo, hi))
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(d > 0, (hi - r0) / d, np.where(d < 0, (lo - r0) / d, np.inf)).min(1)
    return float((w * np.exp(-sig * t)).sum() / (4 * math.pi))


def _cut(mesh, keep, mat=None):
    return od.TetMesh(mesh.points, mesh.tets[keep], None if mat is None else mat[keep],
                      weld=None)


def test_uncollided_is_exact_wherever_the_source_sits():
    """1 - escape first collisions with the source inside a tet, on a corner, an edge, a
    face, and on the mesh's boundary; with only the nearest tets taken by rays too."""
    e = np.linspace(0, 4, 5)
    m = od.box_mesh(e, e, e)
    xs = od.MGXS([[0.7]], [[[[0.0]]]])
    for r0 in ((2.1, 1.9, 2.05), (2, 2, 2), (1, 1, 1), (1.0, 2.0, 1.5), (1.5, 1.5, 1.0),
               (1.3, 2.2, 0.0)):
        exact = 1 - _escape(r0, (0, 0, 0), (4, 4, 4), 0.7)
        for near, rel in ((3.0, 2e-5), (1.0, 5e-4)):
            phi = tetfcs.uncollided(m, xs, r0, [1.0], near=near)
            assert (0.7 * phi * m.volume).sum() == pytest.approx(exact, rel=rel), (r0, near)


def test_lines_cross_gaps_and_concave_meshes():
    """Path lengths per material on lines that leave the mesh and come back: two blocks
    apart, and one block with a notch cut out of it."""
    e = np.linspace(0, 4, 5)
    a = od.box_mesh(e, e, e)
    b = od.box_mesh(e + 6, e, e)
    two = od.TetMesh(np.vstack([a.points, b.points]),
                     np.vstack([a.tets, b.tets + len(a.points)]),
                     np.r_[np.zeros(a.ncell, int), np.ones(b.ncell, int)])
    r0, r1 = np.array([1.0, 2.1, 1.9]), np.array([9.0, 2.3, 2.0])
    u = (r1 - r0) / np.linalg.norm(r1 - r0)
    got = tetfcs.tracer(two).lines(r0, r1[None], 2)[0]
    assert got == pytest.approx([3 / u[0], 3 / u[0]], rel=1e-12)
    e6 = np.linspace(0, 6, 7)
    m = od.box_mesh(e6, e6, e6)
    c = m.centers
    notch = _cut(m, ~((c[:, 0] > 2) & (c[:, 0] < 4) & (c[:, 2] < 4)))
    r0, r1 = np.array([1.0, 3.1, 1.2]), np.array([5.5, 2.9, 0.9])
    u = (r1 - r0) / np.linalg.norm(r1 - r0)
    got = tetfcs.tracer(notch).lines(r0, r1[None], 1)[0, 0]
    assert got == pytest.approx((1.0 + 1.5) / u[0], rel=1e-12)
    # the uncollided flux beyond a vacuum gap: the same collisions as with the gap meshed
    # as void
    xs = od.MGXS([[0.5], [0.0]], np.zeros((2, 1, 1, 1)))
    full = od.box_mesh(np.linspace(0, 10, 11), e, e)
    gap = (full.centers[:, 0] > 4) & (full.centers[:, 0] < 6)
    filled = od.TetMesh(full.points, full.tets, gap.astype(int), weld=None)
    split = _cut(full, ~gap)
    r0 = (1.3, 2.2, 1.9)
    far = lambda mesh, phi: (0.5 * phi * mesh.volume)[0][mesh.centers[:, 0] > 6].sum()  # noqa
    assert far(split, tetfcs.uncollided(split, xs, r0, [1.0])) == \
        pytest.approx(far(filled, tetfcs.uncollided(filled, xs, r0, [1.0])), rel=1e-6)


def test_linear_loads_and_their_projection():
    """The loads int phi_u Y lambda_i dV against sampling, and each scheme's source
    returns them: the consistent mass for "ld", lumped, the average for "step"."""
    e = np.linspace(0, 4, 5)
    m = od.box_mesh(e, e, e)
    xs = od.MGXS([[0.7]], [[[[0.0]]]])
    r0 = np.array([2.1, 1.9, 2.05])
    U = tetfcs.loads(m, xs, r0, [1.0], 1)
    d = np.linalg.norm(m.centers - r0, axis=1)
    rng = np.random.default_rng(3)
    for k, tol in ((3, 1.5e-2), (40, 4e-3)):               # (sampling noise near 1/r^2)
        t = np.argsort(d)[k]
        p = m.points[m.tets[t]]
        g = rng.exponential(size=(1_000_000, 4))
        lam = g / g.sum(1, keepdims=True)
        v = lam @ p - r0
        r = np.linalg.norm(v, axis=1)
        Y, _ = harmonics(1, v / r[:, None])
        f = np.exp(-0.7 * r) / (4 * math.pi * r * r)
        ref = m.volume[t] * (f[:, None, None] * Y[:, :, None] * lam[:, None, :]).mean(0)
        assert np.abs(U[0, :, t] - ref).max() < tol * np.abs(ref).max()
    V = m.volume
    S = tetfcs.nodal(U, V, "ld")
    mass = (np.ones((4, 4)) + np.eye(4)) / 20
    back = np.einsum("ij,gktj,t->gkti", mass, S, V)
    exact = np.isclose(back, U, rtol=1e-10, atol=1e-14).all((0, 1, 3))
    assert exact.sum() > 0.6 * m.ncell                       # the rest: limited to positive
    assert (S[:, 0] >= -1e-15).all() and (S[:, 0].min(2)[:, ~exact] == pytest.approx(0, abs=1e-15))
    assert np.allclose(S.sum(3) * V / 4, U.sum(3))             # totals kept everywhere
    assert np.allclose(tetfcs.nodal(U, V, "lumped") * V[:, None] / 4, U)
    assert np.allclose(tetfcs.nodal(U, V, "step")[..., 0] * V, U.sum(3))


def test_point_source_and_detector_on_tets_match_monte_carlo():
    """A point source and a point detector on 2 cm tets, two groups with upscatter: within
    the Monte Carlo's 3 sigma plus 5 %, and alike at every quadrature -- without the
    first-collision source the detector is 35-50 % high and moves with the quadrature."""
    xs = two_group()
    e = np.linspace(0, 20, 21)
    r0, det = (4.5, 10.5, 10.5), (15.5, 10.5, 10.5)
    mean, err = mc.run(od.Grid(e, e, e), xs, r0, [1, 0], 1_000_000, (14, 17, 8, 13, 8, 13),
                       13.0, det, (8, 13, 8, 13))
    ref = (mean[4] + od.fcs.direct(od.Grid(e, e, e), xs, r0, [1, 0], det))[::-1]
    m = od.box_mesh(e[::2], e[::2], e[::2])
    got = {}
    for q in ("qr2x2", "qr4x4"):
        f = od.forward(m, xs, [od.point_source(r0, [1, 0])], [od.point_flux("p", det)],
                       quad=q, tol=1e-7)
        got[q] = f["p"].bins
        assert not f.notes
    assert np.all(np.abs(got["qr4x4"] - ref) < 3 * err[4][::-1] + 0.05 * ref), (got, ref)
    assert got["qr2x2"] == pytest.approx(got["qr4x4"], rel=0.1)
    f = od.forward(m, xs, [od.point_source(r0, [1, 0])], [od.point_flux("p", det)],
                   quad="qr4x4", tol=1e-7, first_collision=False)
    assert f.notes and (f["p"].bins > 1.25 * ref).all()


def test_tet_adjoint_point_detector_agrees_with_forward():
    """CADIS for a point detector on tets: the adjoint point source (its own first-
    collision source) gives the forward tally back, read at the source point from the
    linear solution of its tet."""
    xs = two_group()
    e = np.linspace(0, 20, 11)
    m = od.box_mesh(e, e, e)
    src = [od.point_source((4.5, 10.5, 10.5), [1, 0])]
    tal = [od.point_flux("p", (15.5, 10.5, 10.5))]
    f = od.forward(m, xs, src, tal, tol=1e-7)
    w = od.weight_windows(m, xs, src, tal, method="cadis", grid=od.Grid(e, e, e), tol=1e-7)
    assert w.estimate == pytest.approx(f["p"].value, rel=0.02)
