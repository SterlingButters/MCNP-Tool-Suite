"""Weight windows from FMESH (wwgen): the MAGIC formula, options, file and deck link."""
import numpy as np
import pytest

from mcnp_suite import siblings
from mcnp_suite.runs import wwgen  # noqa: E402

siblings.ensure_path()                       # mcnpviz next to gui/
pytest.importorskip("mcnpviz")
from mcnpviz import testing, wwio  # noqa: E402

E = np.linspace(-50, 50, 11)                 # 10 × 10 × 10 voxels of 10 cm
DECK = """point source
1 1 -1.0 -1 imp:n=1
2 0 1 imp:n=0

1 so 60

mode n p
sdef pos=0.1 0.1 0.1 erg=14
m1 1001 2 8016 1
nps 1e6
"""


def point_flux(mu=0.1):
    c = 0.5 * (E[1:] + E[:-1])
    X, Y, Z = np.meshgrid(c, c, c, indexing="ij")
    r = np.sqrt(X ** 2 + Y ** 2 + Z ** 2)
    return np.exp(-mu * r) / (4 * np.pi * r ** 2)


def mesh_file(tmp_path, holes_beyond=None, particles=("neutron",), shift=0.0, groups=1):
    phi = point_flux()
    err = np.minimum(0.02 * np.sqrt(phi.max() / phi), 0.9)
    if holes_beyond is not None:
        err = np.where(err > holes_beyond, 0.95, err)
    specs = []
    for n, name in enumerate(particles):
        ne = groups
        energy = [0.0, 1.0, 20.0] if ne == 2 else [0.0, 1e36]
        k = ne + (ne > 1)
        mean = np.stack([phi * f for f in ([0.3, 0.7, 1.0] if ne == 2 else [1.0])])[None]
        rel = np.repeat(err[None, None], k, axis=1)
        specs.append(dict(id=14 + 10 * n, particle=name, edges=(E + shift, E, E),
                          energy=energy, mean=mean, rel_err=rel))
    p = tmp_path / "meshtal"
    testing.write_meshtal(p, specs)
    return wwgen.tallies_in(str(p))


def test_magic_formula_and_source_normalisation(tmp_path):
    mt = mesh_file(tmp_path)[14]
    s = wwgen.Settings(power=1.0, max_error=1.0, source=(0.1, 0.1, 0.1))
    mesh, rep = wwgen.generate([mt], s)
    w = mesh.particles[1].bounds[0, 0]
    phi = mt.mean[0, 0].ravel()
    src = np.ravel_multi_index((5, 5, 5), mt.shape)
    np.testing.assert_allclose(w, 0.5 * phi / phi[src], rtol=1e-12)
    assert rep.stats[0].at_source == pytest.approx(0.5)
    # power < 1 flattens: same ordering, smaller range
    mesh2, _ = wwgen.generate([mt], wwgen.Settings(power=0.5, max_error=1.0, source=(0.1,) * 3))
    w2 = mesh2.particles[1].bounds[0, 0]
    assert w2.min() > w.min() and np.array_equal(np.argsort(w2), np.argsort(w))


def test_max_normalisation_and_scale(tmp_path):
    mt = mesh_file(tmp_path)[14]
    mesh, _ = wwgen.generate([mt], wwgen.Settings(normalize="max", scale=2.0, max_error=1.0))
    assert mesh.particles[1].bounds.max() == pytest.approx(1.0)        # 0.5 × 2


def test_error_limit_holes_and_fill(tmp_path):
    mt = mesh_file(tmp_path, holes_beyond=0.1)[14]
    mesh, rep = wwgen.generate([mt], wwgen.Settings(max_error=0.5, source=(0.1,) * 3))
    w = mesh.particles[1].bounds[0, 0]
    assert 0 < (w > 0).mean() < 1
    assert any("have a window" in x for x in rep.warnings)
    mesh_f, rep_f = wwgen.generate([mt], wwgen.Settings(max_error=0.5, holes="fill",
                                                        source=(0.1,) * 3))
    wf = mesh_f.particles[1].bounds[0, 0]
    assert (wf > 0).all() and rep_f.stats[0].filled == int((w == 0).sum())
    np.testing.assert_allclose(wf[w > 0], w[w > 0])                     # kept where measured
    assert wf[w == 0].max() <= w[w > 0].max()


def test_previous_iteration_fills_holes(tmp_path):
    full = mesh_file(tmp_path)[14]
    first, _ = wwgen.generate([full], wwgen.Settings(max_error=1.0, source=(0.1,) * 3))
    prev = wwgen.write(first, str(tmp_path / "it1.ww"))
    thin = mesh_file(tmp_path, holes_beyond=0.1)[14]
    second, rep = wwgen.generate([thin], wwgen.Settings(
        max_error=0.5, holes="previous", previous=prev, source=(0.1,) * 3))
    np.testing.assert_allclose(second.particles[1].bounds, first.particles[1].bounds,
                               rtol=1e-5)
    assert rep.stats[0].filled > 0


def test_neighbour_ratio_cap(tmp_path):
    mt = mesh_file(tmp_path)[14]
    _, rep = wwgen.generate([mt], wwgen.Settings(power=1.0, max_error=1.0))
    assert rep.stats[0].max_neighbour_ratio > 2
    mesh, rep2 = wwgen.generate([mt], wwgen.Settings(power=1.0, max_error=1.0, max_ratio=2.0))
    assert rep2.stats[0].max_neighbour_ratio == pytest.approx(2.0, rel=1e-9)
    raw, _ = wwgen.generate([mt], wwgen.Settings(power=1.0, max_error=1.0))
    assert (mesh.particles[1].bounds >= raw.particles[1].bounds - 1e-15).all()   # only raised


def test_groups_and_several_particles_in_one_file(tmp_path):
    t = mesh_file(tmp_path, particles=("neutron", "photon"), groups=2)
    mesh, rep = wwgen.generate([t[14], t[24]], wwgen.Settings(groups="all", max_error=1.0))
    assert sorted(mesh.particles) == [1, 2]
    p = mesh.particles[2]
    np.testing.assert_allclose(p.energies, [1.0, wwgen.TOP])
    assert p.bounds.shape == (1, 2, 1000) and len(rep.stats) == 4
    path = wwgen.write(mesh, str(tmp_path / "np.ww"))
    back = wwio.read(path)
    assert sorted(back.particles) == [1, 2]
    np.testing.assert_allclose(back.particles[2].bounds, p.bounds, rtol=1e-5)
    assert wwgen.file_particles(path) == [1, 2]
    total, _ = wwgen.generate([t[14]], wwgen.Settings(groups="total", max_error=1.0))
    np.testing.assert_allclose(total.particles[1].energies, [wwgen.TOP])


def test_refusals(tmp_path):
    t = mesh_file(tmp_path, particles=("neutron", "neutron"))
    with pytest.raises(ValueError, match="one mesh per particle"):
        wwgen.generate([t[14], t[24]], wwgen.Settings())
    a = mesh_file(tmp_path)[14]
    b = mesh_file(tmp_path, particles=("photon",), shift=1.0)[14]
    with pytest.raises(ValueError, match="same mesh"):
        wwgen.generate([a, b], wwgen.Settings())
    deck = DECK + "fmesh14:n origin=-50 -50 -50 imesh 50 iints 10 jmesh 50 jints 10\n" \
                  "     kmesh 50 kints 10 tr=2\n"
    with pytest.raises(ValueError, match="TR=2"):
        wwgen.generate([a], wwgen.Settings(), deck_text=deck)
    with pytest.raises(ValueError, match="power"):
        wwgen.generate([a], wwgen.Settings(power=0))


def test_cylindrical_mesh(tmp_path):
    rng = np.random.default_rng(3)
    edges = ([0, 5, 10, 20], [0, 10, 20], [0, 0.5, 1.0])
    spec = dict(id=4, particle="neutron", geometry="cyl", edges=edges, energy=[0, 1e36],
                mean=rng.uniform(1e-5, 1e-3, (1, 1, 3, 2, 2)),
                rel_err=np.full((1, 1, 3, 2, 2), 0.05), origin=(0, 0, -10),
                axis=(0, 0, 1), vec=(1, 0, 0))
    testing.write_meshtal(tmp_path / "m", [spec])
    mt = wwgen.tallies_in(str(tmp_path / "m"))[4]
    mesh, rep = wwgen.generate([mt], wwgen.Settings(source=(1.0, 0.5, -5.0)))
    assert rep.stats[0].at_source == pytest.approx(0.5)        # the voxel r 0–5, z 0–10, θ 0–½
    back = wwio.read(wwgen.write(mesh, str(tmp_path / "c.ww")))
    assert back.geometry == "cyl" and back.shape == (3, 2, 2)
    np.testing.assert_allclose(back.origin, [0, 0, -10])
    np.testing.assert_allclose(back.axis / np.linalg.norm(back.axis), [0, 0, 1])


def test_deck_helpers():
    assert wwgen.source_point(DECK) == (0.1, 0.1, 0.1)
    assert wwgen.source_point(DECK.replace("pos=0.1 0.1 0.1", "pos=d1")) is None
    new, notes = wwgen.link(DECK + "wwp:n 4 2 3\nwwe:n 1 20\n", [1, 2])
    assert "WWP:N 4 2 3 0 -1" in new.upper().replace("  ", " ")
    assert "WWP:P 5 3 5 0 -1" in new.upper()
    assert any("WWE:N" in n for n in notes)
    assert sorted(wwgen.linked(new)) == ["n", "p"]
    assert wwgen.linked(DECK) == []
    assert wwgen.run_line("/w/deck.i", "/w/deck.ww") == "mcnp6 i=deck.i wwinp=deck.ww"
    assert "default name" in wwgen.run_line("/w/deck.i", "/w/wwinp")
