"""
Readers (mcnpviz.h5io) against files written in MCNP's layout (mcnpviz.testing, which
follows Appendix D).  Expected values are built here independently of the reader.
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from mcnpviz import h5io, testing  # noqa: E402


def _xyz_tally(rng, nt=3, ne=2, shape=(4, 5, 6), totals=True):
    ex, ey, ez = (np.linspace(-1, 1, n + 1) * (a + 1) for a, n in enumerate(shape))
    T = nt + (1 if totals else 0)
    E = ne + (1 if totals else 0)
    mean = rng.random((T, E) + shape)
    err = rng.random((T, E) + shape) * 0.2
    return dict(id=14, geometry="xyz", edges=(ex, ey, ez),
                energy=np.r_[0.0, np.logspace(-6, 1, ne)], time=np.r_[-1e36, np.arange(1, nt + 1.0)],
                mean=mean, rel_err=err)


def test_kind_is_read_from_content(tmp_path):
    rng = np.random.default_rng(1)
    rt = testing.write_runtape(tmp_path / "anything.h5", [_xyz_tally(rng)])
    nodes, tets, _ = testing.box_tets((0, 0, 0), (1, 1, 1), (1, 1, 1))
    um = testing.write_eeout(tmp_path / "x.dat", [dict(name="c1", part="p", cell_id=1, material=1,
                                                       density=1.0, nodes=nodes,
                                                       blocks=[(6, tets)])])
    pt = testing.write_ptrac(tmp_path / "ptrac", {1: [dict(kind="source"), dict(kind="termination")]})
    assert h5io.kind(rt) == "runtape"
    assert h5io.kind(um) == "um"
    assert h5io.kind(pt) == "ptrac"


def test_fmesh_xyz_roundtrip_with_totals(tmp_path):
    rng = np.random.default_rng(2)
    t = _xyz_tally(rng)
    path = testing.write_runtape(tmp_path / "r.h5", [t])
    mt = h5io.read_fmesh(path)[14]
    assert mt.geometry == "xyz"
    assert mt.mean.shape == (4, 3, 4, 5, 6)                    # [t, e, i, j, k]
    np.testing.assert_array_equal(mt.mean, t["mean"])
    np.testing.assert_array_equal(mt.rel_err, t["rel_err"])
    assert mt.energy_total and mt.time_total
    assert mt.energy_labels()[-1] == "total" and len(mt.energy_labels()) == 3
    assert mt.time_labels()[0].startswith("< ")               # (-inf, t1]
    for a in range(3):
        np.testing.assert_allclose(mt.edges[a], t["edges"][a])
    assert not mt.notes


def test_fmesh_axis_order_found_from_shapes(tmp_path):
    # a file in C order (t, e, i, j, k) instead of the assumed reversed Fortran order:
    # all sizes differ, so the reader can tell, and says what it did
    rng = np.random.default_rng(3)
    t = _xyz_tally(rng, shape=(3, 4, 5))
    t["fortran_order"] = False
    mt = h5io.read_fmesh(testing.write_runtape(tmp_path / "r.h5", [t]))[14]
    np.testing.assert_array_equal(mt.mean, t["mean"])
    assert any("did not fit" in n for n in mt.notes)


def test_fmesh_single_bins_and_missing_results(tmp_path):
    rng = np.random.default_rng(4)
    t = _xyz_tally(rng, nt=1, ne=1, totals=False)
    t["energy"], t["time"] = np.array([0.0, 20.0]), np.array([-1e36, 1e36])
    mt = h5io.read_fmesh(testing.write_runtape(tmp_path / "r.h5", [t]))[14]
    assert mt.mean.shape[:2] == (1, 1)
    assert not mt.energy_total and not mt.time_total
    assert mt.time_labels() == ["all"]
    import h5py
    with h5py.File(tmp_path / "empty.h5", "w") as f:
        f.create_group("config_control").attrs["kind_file"] = np.bytes_("runtape")
    with pytest.raises(ValueError, match="out=xdmf"):
        h5io.read_fmesh(tmp_path / "empty.h5")


def test_fmesh_cylinder_frame_from_coords(tmp_path):
    rng = np.random.default_rng(5)
    re, ze, te = np.linspace(0, 2, 5), np.linspace(0, 3, 4), np.linspace(0, 1, 7)
    axis = np.array([1.0, 1.0, 0.0]) / np.sqrt(2)
    vec = np.array([0.0, 0.0, 1.0])
    origin = np.array([5.0, -2.0, 1.0])
    mean = rng.random((1, 1, 4, 3, 6))
    t = dict(id=24, geometry="cyl", edges=(re, ze, te), energy=[0, 20], time=[-1e36, 1e36],
             mean=mean, rel_err=mean * 0.1, origin=origin, axis=axis, vector=vec)
    mt = h5io.read_fmesh(testing.write_runtape(tmp_path / "c.h5", [t]))[24]
    assert mt.geometry == "cyl"
    np.testing.assert_allclose(mt.origin, origin, atol=1e-9)
    np.testing.assert_allclose(mt.axis, axis, atol=1e-9)
    np.testing.assert_allclose(mt.vector, vec, atol=1e-9)
    np.testing.assert_array_equal(mt.mean, mean)


def test_fmesh_transformation_matrix(tmp_path):
    rng = np.random.default_rng(6)
    t = _xyz_tally(rng, nt=1, ne=1, totals=False)
    c, s = np.cos(0.3), np.sin(0.3)
    R = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1.0]])        # rows: aux axes in main
    O = np.array([10.0, 20.0, 30.0])
    t["tr"] = (R, O)
    mt = h5io.read_fmesh(testing.write_runtape(tmp_path / "t.h5", [t]))[14]
    Rr, Or = mt.transform
    np.testing.assert_allclose(Rr, R, atol=1e-12)
    np.testing.assert_allclose(Or, O)
    from mcnpviz.cells import StructuredCells
    cells = StructuredCells("xyz", mt.edges, transform=mt.transform)
    corner = np.array([t["edges"][0][0], t["edges"][1][0], t["edges"][2][0]])
    np.testing.assert_allclose(cells.points[0], O + R.T @ corner)     # main = O + R^T aux
    assert any("TR applied" in n for n in mt.notes)


def _two_box_cells(edits=None):
    """Two pseudo-cells side by side, each storing its own copy of the shared nodes: the
    left one tets (Kuhn split), the right one hexes."""
    n1, t1, _ = testing.box_tets((0, 0, 0), (1, 1, 1), (2, 2, 2))
    xs = np.linspace(1, 2, 3)
    X, Y, Z = np.meshgrid(xs, xs - 1, xs - 1, indexing="ij")
    n2 = np.stack([X.ravel(), Y.ravel(), Z.ravel()], 1)
    nid = np.arange(27).reshape(3, 3, 3)
    hexes = []
    for i in range(2):
        for j in range(2):
            for k in range(2):
                hexes.append([nid[i, j, k], nid[i + 1, j, k], nid[i + 1, j + 1, k], nid[i, j + 1, k],
                              nid[i, j, k + 1], nid[i + 1, j, k + 1], nid[i + 1, j + 1, k + 1],
                              nid[i, j + 1, k + 1]])
    hexes = np.array(hexes)
    m1, m2 = t1.shape[0], hexes.shape[0]
    e1, e2 = (edits or ({}, {}))
    return [dict(name="left", part="L", cell_id=7, material=1, density=2.0, nodes=n1,
                 blocks=[(6, t1)], edits=e1),
            dict(name="right", part="R", cell_id=8, material=2, density=3.0, nodes=n2,
                 blocks=[(9, hexes)], edits=e2)], m1, m2


def test_eeout_cells_weld_edits_and_bins(tmp_path):
    _, m1, m2 = _two_box_cells()
    rng = np.random.default_rng(7)
    vals = {}
    e1, e2 = {}, {}
    for eb in ("energy_bin_1", "energy_bin_2", "energy_total"):
        for tb in ("time_bin_1", "time_bin_2", "time_bin_3", "time_total"):
            v = rng.random(m1 + m2)
            er = rng.random(m1 + m2) * 0.3
            vals[(eb, tb)] = (v, er)
            name = f"edit_14_particle_1_{eb}_{tb}"
            attrs = {}
            if eb != "energy_total":
                attrs["bin_energy_upper"] = {"energy_bin_1": 0.1, "energy_bin_2": 20.0}[eb]
            if tb != "time_total":
                attrs["bin_time_upper"] = float(tb[-1])
            e1[name] = (v[:m1], er[:m1], attrs)
            e2[name] = (v[m1:], er[m1:], attrs)
    w = rng.random(m1 + m2)
    e1["edit_24_particle_2"] = (w[:m1], None, {})
    e2["edit_24_particle_2"] = (w[m1:], None, {})
    cells, _, _ = _two_box_cells((e1, e2))
    um = h5io.read_um(testing.write_eeout(tmp_path / "u.h5", cells))
    assert um.cell_names == ["left", "right"] and um.cell_ids == [7, 8]
    assert um.conn.shape == (m1 + m2, 8)
    assert list(np.unique(um.elem_type)) == [6, 9]
    # 27 + 27 nodes, 9 on the shared face x = 1 -> 45 after welding
    assert um.nodes.shape[0] == 45
    ed = um.edits[14]
    assert ed.values.shape == (4, 3, m1 + m2)                   # [t, e, element]
    assert ed.energy_total and ed.time_total
    assert ed.energy_labels == ["0 – 0.1 MeV", "0.1 – 20 MeV", "total"]
    assert ed.time_labels[1] == "1 – 2 sh" and ed.time_labels[-1] == "total"
    for ei, eb in enumerate(("energy_bin_1", "energy_bin_2", "energy_total")):
        for ti, tb in enumerate(("time_bin_1", "time_bin_2", "time_bin_3", "time_total")):
            np.testing.assert_array_equal(ed.values[ti, ei], vals[(eb, tb)][0])
            np.testing.assert_array_equal(ed.errors[ti, ei], vals[(eb, tb)][1])
    assert um.edits[24].errors is None                            # ERRORS=NO
    np.testing.assert_array_equal(um.edits[24].values[0, 0], w)
    assert um.edits[24].particles == (2,)


def test_eeout_unbinned_axis_without_suffix_is_total(tmp_path):
    cells, m1, m2 = _two_box_cells()
    v = np.arange(m1 + m2, dtype=float)
    for c, sl in zip(cells, (slice(0, m1), slice(m1, None))):
        c["edits"] = {"edit_4_particle_1_time_bin_1": (v[sl], None, {"bin_time_upper": 5.0}),
                      "edit_4_particle_1_time_bin_2": (2 * v[sl], None, {"bin_time_upper": 9.0}),
                      "edit_4_particle_1": (3 * v[sl], None, {})}
    ed = h5io.read_um(testing.write_eeout(tmp_path / "u.h5", cells)).edits[4]
    assert ed.values.shape == (3, 1, m1 + m2)
    assert ed.time_labels[-1] == "total" and ed.time_total
    np.testing.assert_array_equal(ed.values[2, 0], 3 * v)


def test_eeout_bad_connectivity_is_reported(tmp_path):
    cells, m1, _ = _two_box_cells()
    cells[0]["blocks"] = [(6, cells[0]["blocks"][0][1])]
    path = testing.write_eeout(tmp_path / "u.h5", cells)
    import h5py
    with h5py.File(path, "a") as f:
        f["unstructured_mesh/left"].attrs["number_of_elements"] = np.array([m1 + 1, 0, 0, 0, 0, 0],
                                                                            np.int32)
    with pytest.raises(ValueError, match="shorter"):
        h5io.read_um(path)


def _ev(kind, x, particle=1, e=1.0, t=0.0):
    return dict(kind=kind, x=x, y=0.0, z=0.0, energy=e, time=t, particle=particle)


def test_ptrac_tracks_follow_the_record_log(tmp_path):
    hist = {
        5: [_ev("source", 0), _ev("collision", 1), _ev("collision", 2), _ev("termination", 3),
            _ev("bank", 2, 2), _ev("collision", 5, 2), _ev("termination", 6, 2)],
        3: [_ev("source", 10), _ev("termination", 11)],
    }
    pt = h5io.read_ptrac(testing.write_ptrac(tmp_path / "p.h5", hist))
    tr = pt.tracks()
    assert tr.n_tracks == 3
    # sorted by history (3 first), in log order within each
    np.testing.assert_array_equal(tr.nps, [3, 5, 5])
    np.testing.assert_array_equal(tr.particle, [1, 1, 2])
    np.testing.assert_array_equal(tr.start, [0, 2, 6, 9])
    np.testing.assert_allclose(tr.points[:, 0], [10, 11, 0, 1, 2, 3, 2, 5, 6])
    assert pt.particle_names[2] == "PHOTON"
    assert pt.tracks(max_histories=1).n_tracks == 1


def test_ptrac_interleaved_histories(tmp_path):
    # threads write histories interleaved: the reader regroups by NPS, keeping log order
    hist = {1: [_ev("source", 0), _ev("collision", 1), _ev("termination", 2)],
            2: [_ev("source", 10), _ev("termination", 12)]}
    path = testing.write_ptrac(tmp_path / "p.h5", hist)
    import h5py
    with h5py.File(path, "a") as f:
        rl = f["ptrack/RecordLog"][()]
        f["ptrack/RecordLog"][...] = rl[[0, 3, 1, 4, 2]]
    tr = h5io.read_ptrac(path).tracks()
    np.testing.assert_allclose(tr.points[:, 0], [0, 1, 2, 10, 12])
    np.testing.assert_array_equal(tr.start, [0, 3, 5])


def test_describe_lists_the_layout(tmp_path):
    rng = np.random.default_rng(8)
    path = testing.write_runtape(tmp_path / "r.h5", [_xyz_tally(rng)])
    text = h5io.describe(path)
    assert "mesh_tally_14/" in text and "mean  dataset (4, 3, 6, 5, 4) float64" in text
