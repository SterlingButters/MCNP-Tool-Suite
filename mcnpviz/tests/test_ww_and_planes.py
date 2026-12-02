"""Mesh weight-window files (Appendix A) and cuts by up to three planes."""
import numpy as np
import pytest

from mcnpviz import cells as C
from mcnpviz import cutbar, wwio

EXAMPLE = """         1         1         1        16
         1
      8.0000        7.0000    8.0000         0.0000        0.0000   -9.0001
      2.0000        2.0000    4.0000         0.0000        0.0000    5.0019
      6.0001        0.0000   -9.0001         2.0000
      0.0000        3.0000    3.0200         1.0000        5.0000   6.0001
      1.0000
      0.0000        4.0000    8.0080          1.0000       3.0000   14.002
      1.0000
      0.0000        2.0000   0.25000         1.0000        1.0000   0.50000
      1.0000        2.0000   0.75000         1.0000        3.0000    1.0000
      1.0000
      100.00
"""


def _example(tmp_path):
    w = np.arange(448) / 10.0
    body = "\n".join(" ".join(f"{v:.5g}" for v in w[i:i + 6]) for i in range(0, 448, 6))
    p = tmp_path / "wwout"
    p.write_text(EXAMPLE + body + "\n")
    return str(p)


def test_manual_example_mesh(tmp_path):            # Appendix A.1, p. 865
    m = wwio.read(_example(tmp_path))
    assert m.geometry == "cyl" and m.shape == (8, 7, 8)
    assert m.edges[0][3] == pytest.approx(3.02) and m.edges[0][-1] == pytest.approx(6.0001)
    assert m.edges[2].tolist()[:4] == pytest.approx([0, 0.125, 0.25, 0.5])      # revolutions
    assert m.axis == pytest.approx([0, 0, 14.002]) and m.vector == pytest.approx([6.0001, 0, 0])
    b = m.particles[1].bounds[0, 0]
    assert b[(1 * 7 + 0) * 8 + 0] == pytest.approx(0.1)          # file cell 2 = (i=2, j=1, k=1)
    assert b[(0 * 7 + 1) * 8 + 0] == pytest.approx(0.8)          # file cell 9 = (1, 2, 1)


def test_round_trip_with_times_and_two_particles(tmp_path):
    E = (np.linspace(-10, 10, 6), np.linspace(-5, 5, 4), np.linspace(0, 20, 5))
    rng = np.random.default_rng(1)
    parts = {1: wwio.WWParticle(1, np.array([0.1, 1, 20.0]), np.array([10.0, 1e30]),
                                rng.random((2, 3, 60))),
             2: wwio.WWParticle(2, np.array([100.0]), np.array([10.0, 1e30]), rng.random((2, 1, 60)))}
    mesh = wwio.WWMesh("x", "t", "xyz", E, np.array([-10.0, -5, 0]), np.array([0, 0, 1.0]),
                       np.array([1.0, 0, 0]), parts)
    wwio.write(mesh, tmp_path / "ww")
    back = wwio.read(str(tmp_path / "ww"))
    assert sorted(back.particles) == [1, 2] and back.shape == (5, 3, 4)
    for i in (1, 2):                                  # g13.5: five significant digits
        assert np.allclose(back.particles[i].bounds, parts[i].bounds, rtol=1e-4)
    assert back.particles[1].times.tolist() == [10.0, 1e30]


def test_fortran_exponent_without_e():
    assert wwio._num("1.2345-105") == pytest.approx(1.2345e-105)


def _area(cut):
    P, T, Q, _ = cut.merged()

    def tri(T):
        a, b = P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]]
        return 0.5 * np.linalg.norm(np.cross(a, b), axis=1).sum()
    return tri(T) + (tri(Q[:, [0, 1, 2]]) + tri(Q[:, [0, 2, 3]]) if Q.size else 0)


def test_exact_cut_by_one_two_three_planes():
    cells = C.StructuredCells("xyz", [np.linspace(0, 10, 11)] * 3)
    assert _area(C.exact_cut(cells, [0, 0, 1], 5.5)) == pytest.approx(420.0)
    two = C.exact_cut(cells, [([0, 0, 1], 5.5), ([1, 0, 0], 3.25)])
    assert _area(two) == pytest.approx(2 * (3.25 * 10 + 10 * 5.5 + 3.25 * 5.5))
    n = np.array([1, 1, 0]) / np.sqrt(2)
    planes = [([0, 0, 1], 5.5), ([1, 0, 0], 7.0), (n, 6 / np.sqrt(2))]
    three = C.exact_cut(cells, planes)
    # prism: right triangle (legs 6) × height 5.5
    assert _area(three) == pytest.approx(2 * 18 + (12 + 6 * np.sqrt(2)) * 5.5)
    P, T, Q, _ = three.merged()
    used = P[np.unique(np.concatenate([T.ravel(), Q.ravel()]))]
    for nn, d in planes:
        assert (used @ np.asarray(nn, float) - d).max() <= 1e-9


def test_clip_segments_and_equations():
    seg = np.array([[[0, 0, 0], [10, 0, 0]], [[20, 0, 0], [30, 0, 0]]], float)
    out, rows = C.clip_segments(seg, [(np.array([1.0, 0, 0]), 4.0)])
    assert rows.tolist() == [0] and out[0, 1, 0] == pytest.approx(4.0)
    assert cutbar.equation([0, 0, 1], 3.2) == "z ≤ 3.2 cm"
    assert cutbar.equation([0.6, -0.8, 0], 1) == "0.6x − 0.8y ≤ 1 cm"
    assert cutbar.spec_cuts([{"n": [0, 0, 1], "f": 1.0}]) is False
