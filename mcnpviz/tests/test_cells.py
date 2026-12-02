"""
Cut engines (mcnpviz.cells): visible faces, exact plane cuts, voxel lookup.  Areas and
counts are checked against closed-form values.
"""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from mcnpviz import testing  # noqa: E402
from mcnpviz.cells import StructuredCells, UnstructuredCells, cell_edges, exact_cut  # noqa: E402


def _area_tris(P, T):
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    return 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)


def _area_quads(P, Q):
    return _area_tris(P, Q[:, [0, 1, 2]]) + _area_tris(P, Q[:, [0, 2, 3]])


def _normals_out(P, tris, center):
    a, b, c = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
    n = np.cross(b - a, c - a)
    return np.einsum("ij,ij->i", n, (a + b + c) / 3 - center)


def _cut_area_on_plane(cut, n, d, tol=1e-9):
    P, T, Q, own = cut.merged()
    s = P @ n - d
    on_t = np.all(np.abs(s[T]) < tol, 1)
    on_q = np.all(np.abs(s[Q]) < tol, 1) if Q.size else np.zeros(0, bool)
    return _area_tris(P, T[on_t]).sum() + (_area_quads(P, Q[on_q]).sum() if Q.size else 0.0)


def test_cartesian_voxels_surface_and_cut():
    ex, ey, ez = np.linspace(0, 3, 4), np.linspace(0, 2, 5), np.linspace(-1, 1, 6)
    c = StructuredCells("xyz", (ex, ey, ez))
    F = c.visible(np.ones(c.n_cells, bool))
    nx, ny, nz = c.shape
    assert F.quads.shape[0] == 2 * (nx * ny + ny * nz + nx * nz)
    assert math.isclose(_area_quads(F.points, F.quads).sum(), 2 * (3 * 2 + 2 * 2 + 3 * 2))
    # outward orientation
    assert (_normals_out(F.points, F.quads[:, :3], np.array([1.5, 1.0, 0.0])) > 0).all()
    # exact cut at x = 1.3 (inside a voxel column): the cut face is the full y-z section
    n = np.array([1.0, 0, 0])
    cut = exact_cut(c, n, 1.3)
    assert math.isclose(_cut_area_on_plane(cut, n, 1.3), 2 * 2, rel_tol=1e-9)
    # every face lies on the boundary of the voxel that owns it
    P, T, Q, own = cut.merged()
    cen = np.concatenate([P[T].mean(1), P[Q].mean(1)])
    own = np.concatenate([own[:T.shape[0]], own[T.shape[0]:]])
    i, rem = np.divmod(own, ny * nz)
    j, k = np.divmod(rem, nz)
    lo = np.stack([ex[i], ey[j], ez[k]], 1)
    hi = np.stack([ex[i + 1], ey[j + 1], ez[k + 1]], 1)
    assert ((cen >= lo - 1e-12) & (cen <= hi + 1e-12)).all()


def test_cylindrical_voxels_area_and_axis():
    R, H = 2.0, 3.0
    re, ze, te = np.linspace(0, R, 5), np.linspace(0, H, 4), np.linspace(0, 1, 5)
    c = StructuredCells("cyl", (re, ze, te), origin=(1, 2, 3), max_facet_deg=2.0)
    assert c.full_turn and c.axis_at_zero
    F = c.visible(np.ones(c.n_cells, bool))
    area = _area_quads(F.points, F.quads).sum()
    exact = 2 * math.pi * R * H + 2 * math.pi * R ** 2
    assert abs(area - exact) / exact < 2e-3                      # 2-degree facets
    # no faces at r = 0 and none across the theta seam: only the outside is visible
    assert F.quads.shape[0] == (c.nf * 3 + 2 * c.nf * 4)
    # a plane through the axis cuts a 2R x H rectangle
    n = np.array([0.0, 1.0, 0.0])
    cut = exact_cut(c, n, 2.0)
    assert abs(_cut_area_on_plane(cut, n, 2.0, 1e-7) - 2 * R * H) < 1e-6


def test_cylinder_locate_and_partial_turn():
    re, ze, te = np.linspace(0, 1, 3), np.linspace(0, 1, 2), np.array([0.0, 0.25, 0.5])
    c = StructuredCells("cyl", (re, ze, te))
    assert not c.full_turn
    assert c.locate((0.75 * math.cos(0.3 * 2 * math.pi), 0.75 * math.sin(0.3 * 2 * math.pi), 0.5)) \
        == (1, 0, 1)
    assert c.locate((0.5, -0.1, 0.5)) is None                    # theta < 0: outside the mesh
    F = c.visible(np.ones(c.n_cells, bool))                      # the two theta end walls show
    th_walls = _area_quads(F.points, F.quads).sum()
    exact = 2 * 1.0 * 1.0 + math.pi * 1.0 * 1.0 + 2 * (math.pi / 2)    # walls + outer + caps
    assert abs(th_walls - exact) / exact < 5e-3


def test_unstructured_tets_surface_cut_and_hidden():
    nodes, tets, _ = testing.box_tets((0, 0, 0), (2, 1, 1), (4, 2, 2))
    u = UnstructuredCells(nodes, np.full(tets.shape[0], 6), np.c_[tets, -np.ones((tets.shape[0], 4), int)])
    F = u.visible(np.ones(u.n_cells, bool))
    assert F.tris.shape[0] == 2 * 2 * (4 * 2 + 2 * 2 + 4 * 2)  # 2 triangles per hex face
    assert math.isclose(_area_tris(F.points, F.tris).sum(), 2 * (2 + 1 + 2))
    assert (_normals_out(F.points, F.tris, np.array([1.0, 0.5, 0.5])) > 0).all()
    n = np.array([1.0, 1.0, 0.0]) / math.sqrt(2)
    d = float(np.array([1.0, 0.5, 0.0]) @ n)
    cut = exact_cut(u, n, d)
    # the plane x + y = 1.5 cuts the 2 x 1 x 1 box in a 1-high strip of length sqrt(2) * 1
    assert abs(_cut_area_on_plane(cut, n, d, 1e-7) - math.sqrt(2)) < 1e-9
    # kept side only
    P, T, Q, _ = cut.merged()
    assert (P[np.unique(T)] @ n <= d + 1e-9).all()
    # hidden cells are left out
    show = u.centroids[:, 0] > 1.0
    hid = exact_cut(u, n, d, show)
    assert hid.n_faces and show[hid.owner].all() and show[hid.soup_owner].all()


def test_mixed_elements_share_faces():
    # one hex and a wedge glued on its +x face, as a mesh with shared nodes
    P = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1],
                  [0, 1, 1], [2, 0, 0], [2, 0, 1]], float)
    hexc = [0, 1, 2, 3, 4, 5, 6, 7]
    wedge = [1, 8, 2, 5, 9, 6, -1, -1]                           # triangle (1,8,2) extruded in z
    u = UnstructuredCells(P, np.array([9, 8]), np.array([hexc, wedge]))
    F = u.visible(np.ones(2, bool))
    # hex 6 faces + wedge 5 faces - 2 shared copies of the quad (1,2,6,5)
    assert F.tris.shape[0] + F.quads.shape[0] == 6 + 5 - 2
    area = _area_tris(P, F.tris).sum() + _area_quads(P, F.quads).sum()
    exact = 6.0 - 1.0 + 2 * 0.5 + 1.0 + math.sqrt(2)             # cube minus shared + wedge
    assert math.isclose(area, exact)


def test_cell_edges_outline_only():
    ex = ey = ez = np.linspace(0, 1, 3)
    c = StructuredCells("xyz", (ex, ey, ez))
    F = c.visible(np.ones(c.n_cells, bool))
    E = cell_edges(F.points, F.tris, F.quads, F.owner)
    # every voxel edge on the outside of a 2x2x2 block: 6 block faces x 12 edges, less the
    # 24 segments along the cube's 12 edges that two block faces share (all drawn: between
    # voxels, or at the 90-degree crease)
    assert E.shape[0] == 6 * 12 - 24
    # curved voxels: the facets of one voxel face are not outlined
    re, ze, te = np.linspace(0, 1, 2), np.linspace(0, 1, 2), np.linspace(0, 1, 2)
    c = StructuredCells("cyl", (re, ze, te), max_facet_deg=10)
    F = c.visible(np.ones(1, bool))
    E = cell_edges(F.points, F.tris, F.quads, F.owner)
    # the two rims (36 facet edges each); no lines down the side, none on the caps' facets
    assert E.shape[0] == 2 * 36
