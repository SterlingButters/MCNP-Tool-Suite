"""Embedded unstructured meshes: EMBED cards, the Abaqus reader (pseudo-cell numbering,
element types, instances), the outer surfaces, and plotting a deck that holds a mesh."""
import os
import re
import sys

import numpy as np
import pytest

from mcnp_suite.geometry import umesh

sys.path.insert(0, os.path.dirname(__file__))
from test_geometry import ROOM, SPHERE, needs_cad, needs_mesh  # noqa: E402


def closed(F):
    E = np.sort(F[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
    _, c = np.unique(E, axis=0, return_counts=True)
    return bool((c == 2).all())


def test_embed_cards():
    text = ("t\n1 0 -1 imp:n=1\n\n1 so 1\n\nnps 1\n"
            "embed7 meshgeo= abaqus mgeoin=a/b.inp meeout=b.eeout length = 2.54 $ inches\n"
            "     background=13 matcell= 1 11 2 12\n"
            "     3 -14\n"
            "EMBED9 MESHGEO=ABAQUS MGEOIN=c.inp BACKGROUND=20 MATCELL=1 21\n")
    a, b = umesh.embedded_meshes(text)
    assert (a.universe, a.file, a.length, a.background) == (7, "a/b.inp", 2.54, 13)
    assert a.matcell == {1: 11, 2: 12, 3: 14}
    assert (b.universe, b.file, b.matcell) == (9, "c.inp", {1: 21})


HEXES = """*Heading
** two unit cubes side by side and a wedge on top, in two parts
*Part, name=BLOCK
*Node
1, 0, 0, 0
2, 1, 0, 0
3, 1, 1, 0
4, 0, 1, 0
5, 0, 0, 1
6, 1, 0, 1
7, 1, 1, 1
8, 0, 1, 1
9, 2, 0, 0
10, 2, 1, 0
11, 2, 0, 1
12, 2, 1, 1
*Element, type=C3D8
1, 1, 2, 3, 4, 5, 6, 7, 8
2, 2, 9, 10, 3, 6, 11, 12, 7
*Elset, elset=SET_STATISTIC_010
2
*Elset, elset=SET_STATISTIC_003
1
*End Part
*Part, name=ROOF
*Node
1, 0, 0, 1
2, 1, 0, 1
3, 0, 1, 1
4, 0, 0, 2
5, 1, 0, 2
6, 0, 1, 2
*Element, type=C3D6, elset=SET_STATISTIC_001
1, 1, 2, 3, 4, 5, 6
*End Part
*Assembly, name=Assembly
*Instance, name=ROOF-1, part=ROOF
10., 0., 0.
*End Instance
*Instance, name=BLOCK-1, part=BLOCK
*End Instance
*End Assembly
"""


def test_abaqus_pseudo_cells_and_surfaces(tmp_path):
    p = tmp_path / "m.inp"
    p.write_text(HEXES)
    m = umesh.read_abaqus(str(p))
    # instanced first, ROOF is pseudo-cell 1; BLOCK's statistic sets in number order
    assert m.names == ["SET_STATISTIC_001", "SET_STATISTIC_003", "SET_STATISTIC_010"]
    vols = []
    for elems in m.cells:
        V, F = umesh.boundary(m.points, elems)
        assert closed(F)
        vols.append(umesh.closed_volume(V, F))
    assert vols == pytest.approx([0.5, 1.0, 1.0])          # outward: positive volumes
    V, F = umesh.boundary(m.points, m.cells[0])
    assert V[:, 0].min() == pytest.approx(10.0)           # the instance's translation
    both = [m.cells[1][0], m.cells[2][0]]
    both = [(8, np.vstack([both[0][1], both[1][1]]))]
    V, F = umesh.boundary(m.points, both)                 # the shared face is inside
    assert closed(F) and F.shape[0] == 10 * 2 and umesh.closed_volume(V, F) == \
        pytest.approx(2.0)


def test_second_order_tets_use_their_corners(tmp_path):
    nodes = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]
    mids = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2)
            for a, b in [(nodes[0], nodes[1]), (nodes[1], nodes[2]), (nodes[2], nodes[0]),
                         (nodes[0], nodes[3]), (nodes[1], nodes[3]), (nodes[2], nodes[3])]]
    lines = ["*Node"] + [f"{i + 1}, {x}, {y}, {z}" for i, (x, y, z) in enumerate(nodes + mids)]
    lines += ["*Element, type=C3D10", "1, 1, 2, 3, 4, 5, 6, 7,", "8, 9, 10"]
    p = tmp_path / "t.inp"
    p.write_text("\n".join(lines) + "\n")
    m = umesh.read_abaqus(str(p))
    V, F = umesh.boundary(m.points, m.cells[0])
    assert F.shape[0] == 4 and umesh.closed_volume(V, F) == pytest.approx(1 / 6)


def test_pseudo_cells_out_of_the_csg_deck():
    text = ("room\n1  1 -1.0  -1 3      imp:n=1  $ water\n2  0  1 -2 3   imp:n=1\n"
            "3  0  2  imp:n=0\n101   1 -7.9 0 u=1 imp:n=1   $ steel\n"
            "102   0 0 u=1 imp:n=1\n104   0 -3 fill=1 imp:n=1   $ holds the mesh\n\n"
            "1 so 10\n2 so 50\n3 rpp 0 1 0 1 0 1\n\nm1 1001 2 8016 1\n")
    out, notes = umesh.without_pseudo_cells(text, {1})
    assert "101" not in out and "102 " not in out and "fill" not in out
    assert re.search(r"^104\s+0 -3\s+imp:n=1", out, re.M) and not notes
    assert "m1 1001 2 8016 1" in out and "3 rpp 0 1 0 1 0 1" in out


@needs_cad
@needs_mesh
@pytest.mark.parametrize("where", ["replace", 0])
def test_plot_a_deck_holding_a_mesh(tmp_path, where):
    from mcnp_suite.geometry import cad as geometry_cad
    from mcnp_suite.geometry import mesh as geometry_mesh
    g = geometry_cad.deck_geometry(SPHERE)
    res = geometry_mesh.mesh_geometry(g, [{"mesh": "yes"}, {"mesh": "yes"}],
                                 {"h_max": 1.5, "h_min": 0.5}, log=lambda m: None)
    (tmp_path / "part.inp").write_bytes(geometry_mesh.abaqus_bytes(res))
    new, _ = geometry_mesh.place_mesh(ROOM, res, "part", where, "n")
    gg = geometry_cad.deck_geometry(new, folder=str(tmp_path))
    mesh = [p for p in gg.parts if p.shape is None]
    assert [p.mat for p in mesh] == [1, 2] and all(closed(p.F) for p in mesh)
    assert [p.volume for p in mesh] == pytest.approx([r["volume"] for r in res.rows], rel=1e-6)
    assert len(gg.parts) == len(mesh) + (1 if where == 0 else 0) and not gg.warnings
    nofile = geometry_cad.deck_geometry(new, folder=str(tmp_path / "elsewhere")) if where == 0 \
        else None
    if nofile is not None:
        assert [p.name for p in nofile.parts] == ["water"] and "not found" in nofile.warnings[0]
    csg = geometry_cad.deck_geometry(new, folder=str(tmp_path), meshes=False) if where == 0 \
        else None
    if csg is not None:
        assert all(p.shape is not None for p in csg.parts)    # (what STEP export takes)


def test_the_deck_key_follows_the_mesh_file(tmp_path):
    from mcnp_suite.tabs import geometry as G
    text = "t\n1 0 -1 u=1\n2 0 -2 fill=1\n\n1 so 1\n2 so 2\n\nembed1 meshgeo=abaqus mgeoin=m.inp\n"
    (tmp_path / "m.inp").write_text("*Node\n")
    a = G._hash(text, False, str(tmp_path))
    os.utime(tmp_path / "m.inp", ns=(1, 2))
    assert G._hash(text, False, str(tmp_path)) != a
    assert G._hash("t\n1 0 -1\n", False, str(tmp_path)) == G._hash("t\n1 0 -1\n")
