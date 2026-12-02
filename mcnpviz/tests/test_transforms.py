"""
TR / TRCL / FILL transformations rendered right, checked against moments worked out by
hand (tests/tr_oracle.py) -- for every engine the viewers draw with: the CSG evaluator
(cross-sections, caps, read-outs), the ray tracer (point location and ray / surface
intersections), and the marching-cubes surfaces of the mesh view.  (cadcsg's
OpenCASCADE solids are checked against the same moments in the suite's tests.)
"""
import os
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from mcnpviz import csg  # noqa: E402
import tr_oracle as O  # noqa: E402

CELLS = sorted(O.EXPECT)


@pytest.fixture(scope="module")
def model():
    m = csg.MCNPModel.from_string(O.DECK)
    assert not [s.id for s in m.surfaces.values() if s.error]
    assert not [c.id for c in m.cells.values() if c.error]
    return m


def _grid(c, r, h):
    a = np.arange(-r + h / 2, r, h)
    X, Y, Z = np.meshgrid(a + c[0], a + c[1], a + c[2], indexing="ij")
    return np.stack([X.ravel(), Y.ravel(), Z.ravel()], 1)


@pytest.mark.parametrize("cid", CELLS)
def test_evaluator_puts_each_cell_where_the_transformation_says(model, cid):
    h = 0.05
    P = _grid(O.CENTERS[cid], O.RADIUS[cid], h)
    leaf, _, count = csg.Classifier(model).run(P[:, 0], P[:, 1], P[:, 2])
    inside = np.asarray(leaf) == cid
    assert not (np.asarray(count) > 1).any()               # no overlaps anywhere
    got = O.moments_of_points(P[inside], np.full(inside.sum(), h ** 3))
    assert O.compare(got, O.EXPECT[cid], 0.02, 0.01, 0.02) == []


rt = pytest.importorskip("mcnpviz.raytrace")


@pytest.mark.skipif(not rt.HAVE_NUMBA, reason="needs numba")
@pytest.mark.parametrize("cid", CELLS)
def test_tracer_locates_and_intersects_as_the_transformation_says(model, cid):
    tr = rt.Tracer(model)
    c, r = O.CENTERS[cid], O.RADIUS[cid]
    # point location
    h = 0.08
    P = _grid(c, r, h)
    inside = np.asarray(tr.locate(P)) == cid
    got = O.moments_of_points(P[inside], np.full(inside.sum(), h ** 3))
    assert O.compare(got, O.EXPECT[cid], 0.03, 0.02, 0.03) == []
    # chords: parallel rays along x, y and z; each chord's moments are exact
    h = 0.04
    for axis in range(3):
        u, v = [k for k in range(3) if k != axis]
        a = np.arange(-r + h / 2, r, h)
        V = 0.0
        S1 = np.zeros(3)
        S2 = np.zeros((3, 3))
        for au in a:
            for av in a:
                o = np.array(c, float)
                o[axis] -= r
                o[u] += au
                o[v] += av
                d = np.zeros(3)
                d[axis] = 1.0
                t0, t1, ids, _ = tr.segments(o, d, 2 * r)
                for s0, s1 in zip(t0[ids == cid], t1[ids == cid]):
                    L = s1 - s0
                    p0 = o + s0 * d
                    m = p0 + 0.5 * L * d                  # chord midpoint
                    V += L * h * h
                    S1 += L * h * h * m
                    S2 += h * h * (L * np.outer(m, m) + L ** 3 / 12 * np.outer(d, d))
        cen = S1 / V
        got = (V, cen, S2 - V * np.outer(cen, cen))
        assert O.compare(got, O.EXPECT[cid], 0.02, 0.01, 0.02) == [], ("rays along", "xyz"[axis])


@pytest.mark.parametrize("cid", [1, 2, 4, 6, 8, 101, 112, 12])
def test_mesh_view_surfaces_close_around_the_right_solid(model, cid):
    pytest.importorskip("skimage")
    from mcnpviz.csgview import CSGGeometry
    c, r = np.asarray(O.CENTERS[cid]), O.RADIUS[cid]
    b = (c[0] - r, c[0] + r, c[1] - r, c[1] + r, c[2] - r, c[2] + r)
    g = CSGGeometry(model, bounds=b, resolution=110)
    sel = g.owner == cid
    assert sel.any()
    got = O.mesh_moments(g.V, g.F[sel])
    # marching cubes rounds edges and corners off: a looser match, but a wrong rotation
    # or origin moves the centroid by centimetres and the moments by tens of percent
    assert O.compare(got, O.EXPECT[cid], 0.06, 0.03, 0.08) == []


def _A(tr):
    m = csg.MCNPModel.from_string("t\n1 0 -1 imp:n=1\n2 0 1 imp:n=0\n\n1 1 so 1\n\n" + tr + "\n")
    s = m.surfaces[1]
    return s.error or (s.transform.A, s.transform.b)


def test_every_rotation_pattern_of_the_manual():
    """§5.5.3 Detail 3: (a) nine, (b) two vectors (rows or columns), (c) one vector each
    way, (d) one vector, (e) none -- J leaves an entry blank; m is the 13th entry."""
    c, s = np.cos(np.pi / 6), np.sin(np.pi / 6)
    Rz = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])
    for tr in (f"TR1 1 2 3 {c} {s} 0 {-s} {c} 0 0 0 1",           # (a)
               f"TR1 1 2 3 {c} {s} 0 {-s} {c} 0",                 # (b) rows
               f"TR1 1 2 3 {c} {s} J {-s} {c} J 0 0 J",           # (b) columns
               f"TR1 1 2 3 {c} {s} 0 {-s} J J 0 J J",             # (c) row x' + column x
               f"*TR1 1 2 3 30 60 90 120 J J 90 J J"):            # (c) in degrees
        A, b = _A(tr)
        np.testing.assert_allclose(A, Rz, atol=1e-9, err_msg=tr)
        np.testing.assert_allclose(b, -Rz @ [1, 2, 3], atol=1e-9, err_msg=tr)
    A, _ = _A("TR1 1 2 3 0 0 1")                                  # (d) one vector: x' = z
    np.testing.assert_allclose(A[0], [0, 0, 1], atol=1e-12)
    assert np.allclose(A @ A.T, np.eye(3)) and np.linalg.det(A) > 0
    A, _ = _A("TR1 1 2 3 0 J J 0 J J 1 J J")                      # (d) a column: main x = z'
    np.testing.assert_allclose(A[:, 0], [0, 0, 1], atol=1e-12)
    A, b = _A("TR1 1 2 3 9J -1")                                  # (e) none, m = -1
    np.testing.assert_allclose(A, np.eye(3)) and np.testing.assert_allclose(b, [1, 2, 3])
    assert "pattern" in _A("TR1 1 2 3 1 J J J 1 J J J 1") or "agree" in _A("TR1 1 2 3 1 J J J 1 J J J 1")
    assert "agree" in _A("TR1 1 2 3 0 1 0 -1 0")                  # eight in a row: not a pattern
    assert "less than 1" in _A("TR1 0 0 0 1 0 0 1 J J 0 J J")     # shared entry 1: ambiguous


def test_trcl_generated_surfaces_can_be_used_by_other_cells(model):
    """§5.5.4 Detail 1: cell c's surface s, moved by its TRCL, is surface s + 1000 c."""
    for gid, cid, sid in ((7070, 7, 70), (8070, 8, 70), (10100, 10, 100)):
        s, base, cell = model.surfaces[gid], model.surfaces[sid], model.cells[cid]
        p = np.random.default_rng(gid).uniform(-30, 30, (200, 3))
        x, y, z = cell.trcl.apply(*p.T)
        np.testing.assert_allclose(s.eval_piece(0, *p.T), base.eval_piece(0, x, y, z), atol=1e-9)
    loc = model.locate(0.0, 0.0, 40.0)
    assert loc.cell == 99 and not model.cells[99].error
