"""MESHTAL text reader: every layout gives the same MeshTally as the arrays written."""
import numpy as np
import pytest

from mcnpviz import meshtal, testing, wwio


def _spec(layout="col", geometry="xyz", ne=2, time=None, negative=False, seed=1):
    rng = np.random.default_rng(seed)
    if geometry == "cyl":
        edges = ([0, 2, 5], [0, 10, 20, 30], [0, 0.25, 0.5, 0.75, 1.0])
    else:
        edges = ([-3, -1, 1, 3], [0, 5, 10], [-2, 0, 2, 4, 6])
    shape = tuple(len(e) - 1 for e in edges)
    energy = [0.0, 1.0, 20.0][: ne + 1] if ne <= 2 else list(np.linspace(0, 20, ne + 1))
    nt = 1 if time is None else len(time) - 1 + (len(time) > 2)
    n_e = ne + (ne > 1)
    mean = rng.uniform(1e-6, 1e-2, (nt, n_e, *shape))
    if negative:
        mean[0, 0, 0, 0, 0] = -1.57688e-11               # runs into the z column
    err = rng.uniform(0.01, 0.9, (nt, n_e, *shape))
    return dict(id=14, particle="photon", geometry=geometry, edges=edges, energy=energy,
                time=time, mean=mean, rel_err=err, layout=layout,
                origin=(1.0, 2.0, 3.0), axis=(0.0, 1.0, 0.0), vec=(0.0, 0.0, 1.0))


@pytest.mark.parametrize("layout", ["col", "cf", "ij", "ik", "jk"])
def test_layouts_read_back(tmp_path, layout):
    s = _spec(layout, negative=layout == "col")
    p = tmp_path / "meshtal"
    testing.write_meshtal(p, [s])
    assert meshtal.is_meshtal(p)
    mt = meshtal.read(p)[14]
    assert mt.particle == 2 and mt.geometry == "xyz" and mt.energy_total
    np.testing.assert_allclose(mt.mean, s["mean"], rtol=1e-5)
    np.testing.assert_allclose(mt.rel_err, s["rel_err"], atol=1e-5)
    assert mt.attrs["layout"] == ("column" if layout in ("col", "cf") else "matrix")


def test_cylindrical(tmp_path):
    s = _spec(geometry="cyl", ne=1)
    testing.write_meshtal(tmp_path / "m", [s])
    mt = meshtal.read(tmp_path / "m")[14]
    assert mt.geometry == "cyl" and not mt.energy_total
    np.testing.assert_allclose(mt.origin, [1, 2, 3])
    np.testing.assert_allclose(mt.axis, [0, 1, 0])
    np.testing.assert_allclose(mt.vector, [0, 0, 1])
    np.testing.assert_allclose(mt.edges[2], [0, 0.25, 0.5, 0.75, 1.0])
    np.testing.assert_allclose(mt.mean, s["mean"], rtol=1e-5)


def test_time_and_energy_columns(tmp_path):
    s = _spec(time=[-1e36, 10.0, 1e36], ne=2)
    testing.write_meshtal(tmp_path / "m", [s])
    mt = meshtal.read(tmp_path / "m")[14]
    assert mt.mean.shape[:2] == (3, 3) and mt.time_total and mt.energy_total
    np.testing.assert_allclose(mt.mean, s["mean"], rtol=1e-5)


def test_several_tallies_and_no_banner(tmp_path):
    a, b = _spec(), _spec(seed=2)
    b["id"], b["particle"] = 24, "neutron"
    testing.write_meshtal(tmp_path / "m", [a, b], banner=False)
    d = meshtal.read(tmp_path / "m")
    assert sorted(d) == [14, 24] and d[24].particle == 1
    np.testing.assert_allclose(d[24].mean, b["mean"], rtol=1e-5)


def test_not_meshtal(tmp_path):
    p = tmp_path / "deck.i"
    p.write_text("title\n1 0 -1\n")
    assert not meshtal.is_meshtal(p)
    with pytest.raises(ValueError):
        meshtal.read(p)


def test_results_view_opens_meshtal(tmp_path):
    from mcnpviz import views
    testing.write_meshtal(tmp_path / "meshtal", [_spec()])
    v = views.open_view(str(tmp_path / "meshtal"))
    assert v.kind == "fmesh" and 14 in v.tallies


def test_ww_writer_groups_equal_widths(tmp_path):
    e = np.concatenate([np.linspace(0, 10, 11), [12.5, 15, 20]])
    assert wwio.coarse_runs(e) == [(10, 10.0), (2, 15.0), (1, 20.0)]
    mesh = wwio.WWMesh(path="", probid="t", geometry="xyz",
                       edges=(e, np.linspace(-1, 1, 5), np.array([0.0, 1.0])),
                       origin=np.array([0.0, -1, 0]), axis=np.array([0.0, 0, 1]),
                       vector=np.array([1.0, 0, 0]))
    n = (e.size - 1) * 4
    mesh.particles[1] = wwio.WWParticle(1, np.array([1e36]), np.array([]),
                                        np.arange(1, n + 1, dtype=float).reshape(1, 1, n))
    wwio.write(mesh, tmp_path / "w")
    back = wwio.read(tmp_path / "w")
    for a, b in zip(back.edges, mesh.edges):
        np.testing.assert_allclose(a, b, atol=1e-9)
    np.testing.assert_allclose(back.particles[1].bounds, mesh.particles[1].bounds, rtol=1e-6)
    head = open(tmp_path / "w").read().splitlines()
    assert head[3].split()[:3] == ["3.00000E+00", "1.00000E+00", "1.00000E+00"]   # ncx ncy ncz


def test_fmesh_placed_by_the_decks_tr(tmp_path):
    """FMESH14 with TR=3 on its card: the results sit where TR3 puts the mesh (its aux x'
    axis along main y, origin at (10, 20, 30)), not at the meshtal's own coordinates."""
    from mcnpviz import views
    testing.write_meshtal(tmp_path / "meshtal", [_spec()])
    deck = tmp_path / "deck.i"
    deck.write_text("t\n1 0 -1 imp:n=1\n2 0 1 imp:n=0\n\n1 so 100\n\n"
                    "tr3 10 20 30  0 1 0  -1 0 0  0 0 1\n"
                    "fmesh14:p geom=xyz origin=-3 0 -2 imesh=3 jmesh=10 kmesh=6 tr=3\n"
                    "nps 1\n")
    v = views.FmeshView(str(tmp_path / "meshtal"), deck=str(deck))
    c = v.cells(14)
    # the aux box x' −3…3, y' 0…10, z' −2…6 → main x = 10 − y', y = 20 + x', z = 30 + z'
    np.testing.assert_allclose(c.lo, [0, 17, 28], atol=1e-9)
    np.testing.assert_allclose(c.hi, [10, 23, 36], atol=1e-9)
    assert c.locate([5.0, 20.5, 30.5]) is not None and c.locate([0.0, 0.0, 0.0]) is None
    assert any("placed by the deck's TR3" in n for n in v.notes)
