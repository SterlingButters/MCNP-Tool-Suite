"""Quick regression tests:  python -m pytest -q tests"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tetforge as tf                                    # noqa: E402
from tetforge import shapes                              # noqa: E402
from tetforge.delaunay import Delaunay                   # noqa: E402
from tetforge.io import write_3mf, write_stl             # noqa: E402


def test_delaunay_random_and_degenerate():
    rng = np.random.default_rng(0)
    for X in (rng.random((3000, 3)),
              np.stack(np.meshgrid(*[np.linspace(0, 1, 9)] * 3, indexing="ij"), -1).reshape(-1, 3)):
        D = Delaunay([0, 0, 0], [1, 1, 1])
        ids = D.insert(X)
        assert (ids >= 0).all()
        r = D.check(sample=300)
        assert r["nonpositive"] == 0 and r["bad_neighbors"] == 0 and r["delaunay_violations"] == 0


def test_box_volume_and_quality():
    V, F = shapes.box([0, 0, 0], [10, 6, 4])
    M = tf.mesh(tf.Model([tf.Body("block", V, F)]), h_max=1.5, verbose=False)
    assert M.check() == {"inverted": 0, "overshared": 0, "open_edges": 0, "unused_nodes": 0}
    assert abs(M.volumes().sum() - 240.0) < 1e-6          # flat faces: exact
    assert M.quality()[0]["min_dihedral"] > 3.0


def test_multibody_conformal(tmp_path):
    p = tmp_path / "two.3mf"
    write_3mf(str(p), [("outer", *shapes.box([-5, -5, -5], [5, 5, 5])),
                       ("inner", *shapes.cylinder([0, 0, 0], 2.0, 6.0, n=32))])
    model = tf.load(str(p))
    assert model.unit == "mm" and len(model) == 2
    M = tf.mesh(model, h_max=2.0, verbose=False)
    assert M.check()["open_edges"] == 0
    vin = model["inner"].volume
    v = M.volumes()
    assert abs(v[M.region == 2].sum() - vin) / vin < 0.02
    assert abs(v.sum() - 1000.0) < 1e-6                   # regions tile the box exactly
    # interface faces are shared by both regions (conformal)
    faces, r1, r2 = M.interface_faces()
    assert np.sum((r1 > 0) & (r2 > 0)) > 0


def test_stl_roundtrip_and_abaqus(tmp_path):
    V, F = shapes.plate_with_hole(20.0, 2.0, 4.0, n=32)
    p = tmp_path / "plate.stl"
    write_stl(str(p), V, F)
    model = tf.load(str(p))
    model[0].density = 7.9
    M = tf.mesh(model, h_max=2.0, verbose=False)
    out = tmp_path / "plate.inp"
    M.write_abaqus(str(out))
    txt = out.read_text()
    for key in ("*Part, name=PLATE", "*Element, type=C3D4", "SET_MATERIAL_001",
                "SET_STATISTIC_001", "*Solid Section", "*Instance", "*Density", "7.9,"):
        assert key in txt
    # nodes written in cm (mm / 10)
    first = [l for l in txt.splitlines() if l and l[0].isdigit()][0]
    assert max(abs(float(x)) for x in first.split(",")[1:]) <= 1.0 + 1e-9


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))


def test_mpi_pieces_fit(tmp_path):
    """Two MPI ranks mesh a multi-body model; the stitched mesh must be valid and match
    the region volumes.  Skipped when mpi4py / mpiexec are not installed."""
    import shutil
    import subprocess
    pytest.importorskip("mpi4py")
    exe = shutil.which("mpiexec") or os.path.join(os.path.dirname(sys.executable), "mpiexec")
    if not os.path.exists(exe):
        pytest.skip("mpiexec not found")
    V1, F1 = shapes.box([0, 0, 0], [20, 6, 6])
    V2, F2 = shapes.cylinder([10, 3, 3], 2.0, 6.0, n=24)   # cut through by the split
    path = str(tmp_path / "rod.3mf")
    write_3mf(path, [("block", V1, F1), ("rod", V2, F2)])
    out = str(tmp_path / "mpi.npz")
    code = ("import sys; sys.path.insert(0, %r); import tetforge as tf, numpy as np\n"
            "from tetforge.parallel import mesh_mpi\n"
            "M = mesh_mpi(%r, h_max=1.2, verbose=False)\n"
            "M is not None and M.save(%r)\n") % (os.path.join(os.path.dirname(__file__), ".."), path, out)
    env = dict(os.environ, NUMBA_NUM_THREADS="1")
    subprocess.run([exe, "-n", "2", sys.executable, "-c", code], check=True, env=env, timeout=600)
    M = tf.Mesh.load(out)
    assert M.check() == {"inverted": 0, "overshared": 0, "open_edges": 0, "unused_nodes": 0}
    vol = np.bincount(M.region - 1, weights=M.volumes())
    rod = tf.load(path)["rod"].volume
    assert abs(vol[1] - rod) / rod < 0.01
    assert abs(vol.sum() - 720.0) < 1e-6


@pytest.mark.parametrize("workers", [1, 2])
def test_mesh_parts_conformal(tmp_path, workers):
    """Part-by-part meshing: every part's volume meshed on its own inside one shared
    surface mesh.  The parts must fit together exactly (same nodes and triangles on their
    interfaces), and the region volumes must match the CAD."""
    V1, F1 = shapes.box([0, 0, 0], [20, 6, 6])
    V2, F2 = shapes.cylinder([10, 3, 3], 2.0, 6.0, n=24)
    V3, F3 = shapes.box([3, 1, 1], [6, 4, 4])
    path = str(tmp_path / "parts.3mf")
    write_3mf(path, [("block", V1, F1), ("rod", V2, F2), ("cube", V3, F3)])
    model = tf.load(path)
    M = tf.mesh_parts(model, h_max=1.2, workers=workers, verbose=False)
    assert M.check() == {"inverted": 0, "overshared": 0, "open_edges": 0, "unused_nodes": 0}
    vol = np.bincount(M.region - 1, weights=M.volumes())
    rod, cube = model["rod"].volume, 27.0
    assert abs(vol[1] - rod) / rod < 0.02                 # coarse: the cube is 2.5 elements
    assert abs(vol[2] - cube) / cube < 0.02               # across, the rod 3
    assert abs(vol.sum() - 720.0) / 720.0 < 1e-6          # the regions tile the block
    faces, r1, r2 = M.interface_faces()
    assert np.sum((r1 > 0) & (r2 > 0)) > 0                # shared interfaces exist


def test_vtk_view_cuts(tmp_path):
    """vtk.js views: a cut shows exactly the boundary of the kept tets, oriented outward,
    and the binary state / standalone HTML are well formed."""
    import base64
    import json
    from tetforge.vtkview import MeshView
    V1, F1 = shapes.box([0, 0, 0], [10, 6, 4])
    V2, F2 = shapes.cylinder([5, 3, 2], 1.5, 4.0, n=24)
    M = tf.mesh(tf.Model([tf.Body("block", V1, F1), tf.Body("rod", V2, F2)]), h_max=1.0,
                verbose=False)
    view = MeshView(M)
    for normal, frac in (((0, 0, 1), 1.0), ((1, 0.5, 0.2), 0.4)):
        F, col = view.faces(normal, frac)
        n, d, _, _ = view.plane(normal, frac)
        keep = (M.points[M.tets].mean(1) @ n <= d) if frac < 1 else np.ones(M.tets.shape[0], bool)
        ref, _ = M.boundary_faces(keep)
        assert {tuple(f) for f in np.sort(F, 1)} == {tuple(f) for f in np.sort(ref, 1)}
        # oriented outward: by the divergence theorem the faces enclose the kept volume
        P = M.points
        enclosed = np.einsum("ij,ij->i", P[F[:, 0]], np.cross(P[F[:, 1]], P[F[:, 2]])).sum() / 6
        assert abs(enclosed - M.volumes()[keep].sum()) < 1e-6 * M.volumes().sum()
        s = view.state(normal, frac)
        pts = np.frombuffer(base64.b64decode(s["mesh"]["points"]["bvals"]), np.float32)
        polys = np.frombuffer(base64.b64decode(s["mesh"]["polys"]["bvals"]), np.int32).reshape(-1, 4)
        cols = np.frombuffer(base64.b64decode(s["field"]["values"]["bvals"]), np.uint8)
        assert polys.shape[0] == F.shape[0] == cols.size // 3
        assert polys[:, 1:].max() < pts.size // 3 and np.all(polys[:, 0] == 3)
    # hiding a part removes its tets, exposing what it encloses
    F, _ = view.faces((0, 0, 1), 1.0, hidden=[1])
    ref, _ = M.boundary_faces(M.region != 1)
    assert {tuple(f) for f in np.sort(F, 1)} == {tuple(f) for f in np.sort(ref, 1)}
    assert [p for _, _, parts in view.legend() for p, _ in parts] == [1, 2]
    pytest.importorskip("dash_vtk")
    import dash
    view.component(id="v")                                # builds the Dash tree
    view.register_legend(dash.Dash(__name__), "v")
    out = view.write_html(str(tmp_path / "cut.html"), normal=(0, 1, 0), fraction=0.5)
    page = open(out, encoding="utf-8").read()
    assert "dash_vtk" in page and '"bvals"' in page and page.rstrip().endswith("</html>")
    json.loads(page.split("var spec = ", 1)[1].split(";\n", 1)[0])


def test_parity_with_mixed_triangle_sizes():
    """A two-triangle-per-face box around a finely tessellated sphere: the parity grid
    splits the box's big triangles (regression: it called a helper that was gone)."""
    from tetforge.spatial import inside_parity
    Vb, Fb = shapes.box([-3, -3, -3], [3, 3, 3])
    Vs, Fs = shapes.sphere([0, 0, 0], 1.0, n_lat=24, n_lon=48)
    V = np.concatenate([Vb, Vs])
    F = np.concatenate([Fb, Fs + Vb.shape[0]])
    Q = np.array([[0, 0, 0], [2, 2, 2], [0.5, 0, 0], [1.5, 0, 0], [4, 0, 0]], float)
    inside = inside_parity(Q, V, F)                 # inside box xor inside sphere
    assert inside.tolist() == [False, True, False, True, False]


def test_sharp_edges_stay_sharp_next_to_a_small_hole():
    """The CAD triangles of a plate with a small hole fan out from the hole to the outer
    edges.  Surface points used to be spaced by the smallest size on their triangle (the
    hole's), crowding the outer edges, so faces cut across them (saw-toothed edges)."""
    size, t, r = 4.0, 2.0, 0.25
    V, F = shapes.plate_with_hole(size, t, r)
    M = tf.mesh(tf.Model([tf.Body("plate", V, F)]), verbose=False)
    assert M.check() == {"inverted": 0, "overshared": 0, "open_edges": 0, "unused_nodes": 0}
    P, T = M.points, M.tets
    faces = np.sort(np.concatenate([T[:, [0, 1, 2]], T[:, [0, 1, 3]], T[:, [0, 2, 3]],
                                    T[:, [1, 2, 3]]]), 1)
    u, cnt = np.unique(faces, axis=0, return_counts=True)
    bf = u[cnt == 1]
    lo, hi = V.min(0), V.max(0)
    on = np.stack([np.abs(P[:, a] - v) < 1e-6 for a in range(3) for v in (lo[a], hi[a])], 1)
    onF = on[bf]
    outer = onF.any(2).all(1)                            # every vertex on an outer face
    across = outer & ~onF.all(1).any(1)                  # ... but no one face holds all three
    assert outer.sum() > 50 and across.sum() == 0
    vol = np.prod(hi - lo) - np.pi * r ** 2 * t
    assert abs(M.volumes().sum() - vol) / vol < 2e-3


def test_per_body_curvature_and_cells_across():
    """A body's own curvature angle / cells across refine only that body."""
    def model(curv=None):
        a = tf.Body("a", *shapes.cylinder([0, 0, 0], 2.0, 2.0, n=96), curvature_angle=curv)
        b = tf.Body("b", *shapes.cylinder([6, 0, 0], 2.0, 2.0, n=96))
        return tf.Model([a, b])
    base = tf.mesh(model(), h_max=1.0, verbose=False).quality()
    fine = tf.mesh(model(5.0), h_max=1.0, verbose=False).quality()
    assert fine[0]["tets"] > 2 * base[0]["tets"]           # body a: finer
    assert abs(fine[1]["tets"] - base[1]["tets"]) < 0.5 * base[1]["tets"]   # body b: ~same
