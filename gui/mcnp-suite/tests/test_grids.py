"""geometry/grids.py: the deck's FMESH and MESH grids and a weight-window file's, drawn as
lines on their faces (cut by planes) and as cell boundaries in a slice."""
import numpy as np

from mcnp_suite.geometry import grids as G

DECK = """grids
1 0 -1 imp:n=1
2 0 1 imp:n=0

1 so 50

fmesh4:n geom=xyz origin=-10 -10 -10 imesh=0 10 iints=2 3 jmesh=10 jints=4 kmesh=10 kints=1
fmesh14:n geom=cyl origin=0 0 -5 imesh=4 iints=2 jmesh=10 jints=5 kmesh=1 kints=4
mesh geom=xyz origin=-20 -20 -20 imesh=20 iints=8 jmesh=20 jints=8 kmesh=20 kints=8
nps 1
"""


def test_grids_from_the_deck():
    gs = G.from_deck(DECK)
    assert [g.name.upper() for g in gs] == ["FMESH4:N", "FMESH14:N", "MESH (WWG)"]
    x, y, z = gs[0].edges
    assert np.allclose(x, [-10, -5, 0, 10 / 3, 20 / 3, 10]) and y.size == 5 and z.size == 2
    assert gs[0].shape == (5, 4, 1) and gs[1].shape == (2, 5, 4) and gs[2].shape == (8, 8, 8)
    assert gs[0].color != gs[1].color                      # one colour per FMESH
    assert gs[1].geometry == "cyl" and np.allclose(gs[1].edges[0], [0, 2, 4])


def test_lines_clip_and_slice_boundaries():
    g = G.from_deck(DECK)[0]
    P, S = G.lines(g)
    assert np.allclose(P.min(0), [-10, -10, -10]) and np.allclose(P.max(0), [10, 10, 10])
    P2, S2 = G.clip(P, S, [((0, 0, 1), 0.0)])               # keep z <= 0
    assert len(S2) < len(S) and P2[:, 2].max() <= 1e-9
    # a slice z = 0 through the box: the cell boundaries at the x and y edges
    u = np.linspace(-15, 15, 301)
    U, V = np.meshgrid(u, u)
    b = G.boundaries(g, np.stack([U, V, np.zeros_like(U)], -1))
    cols = np.flatnonzero(b[150])                            # along y = 0
    xs = u[cols]
    assert all(np.min(np.abs(xs - e)) < 0.11 for e in g.edges[0])
    assert G.index(g, np.array([[0.1, 0.1, 0.0], [12.0, 0, 0]])).tolist()[1] == -1


def test_cylindrical_index():
    g = G.from_deck(DECK)[1]                                 # r 0 2 4, z −5…5, θ quarters
    i = G.index(g, np.array([[1.0, 0.1, 0.0], [-1.0, 0.1, 0.0], [3.0, 0.0, 4.9], [5, 0, 0]]))
    assert i[0] != i[1] and i[2] >= 0 and i[3] == -1


TR_DECK = """tr
1 0 -1 imp:n=1
2 0 1 imp:n=0

1 so 50

tr3 10 20 30  0 1 0  -1 0 0  0 0 1
fmesh4:n geom=xyz origin=-3 0 -2 imesh=3 iints=3 jmesh=10 jints=2 kmesh=6 kints=4 tr=3
fmesh14:n geom=cyl origin=0 0 -60 imesh=20 jmesh=120 kmesh=1 kints=4
mesh geom=sph origin=0 0 0 imesh=10 30 jmesh=90 180 kmesh=180 360 kints=2 2
nps 1
"""


def test_an_fmesh_with_tr_is_where_the_decks_tr_puts_it():
    """FMESH4 is given in TR3's system (x' along main y, origin (10, 20, 30)): its box
    x' −3…3, y' 0…10, z' −2…6 is main x 0…10, y 17…23, z 28…36 — the geometry's own
    transform (mcnpcsg), so mesh and surfaces agree."""
    g = G.from_deck(TR_DECK, check=False)[0]
    assert g.tr is not None and g.note == "TR3"
    P, S = G.lines(g)
    assert np.allclose(P.min(0), [0, 17, 28]) and np.allclose(P.max(0), [10, 23, 36])
    i = G.index(g, np.array([[5.0, 20.5, 30.5], [0.5, 0.5, 0.5]]))
    assert i[0] >= 0 and i[1] == -1
    bad = G.from_deck(TR_DECK.replace("tr=3", "tr=9"), check=False)[0]
    assert bad.tr is None and bad.note.startswith("TR9 not applied")


def test_a_spherical_mesh_in_degrees():
    """The MESH card's spherical mesh, angles in degrees (read as revolutions)."""
    g = G.from_deck(TR_DECK, check=False)[2]
    assert g.geometry == "sph" and np.allclose(g.edges[1], [0, 0.25, 0.5])
    assert np.allclose(g.edges[2], [0, 0.25, 0.5, 0.75, 1.0])
    P, S = G.lines(g)
    assert np.allclose(np.linalg.norm(P, axis=1).max(), 30)
    i = G.index(g, np.array([[0, 0, 5.0], [0, 0, -5.0], [20, 0, 1], [40, 0, 0]]))
    assert i[0] != i[1] and i[2] >= 0 and i[3] == -1


def test_a_mesh_beyond_the_geometry_is_warned_about():
    """FMESH14 (r 20, 120 tall, from z = −60) sits inside the sphere of r 50 only in
    part; the MESH sphere (r 30) wholly; FMESH4 wholly."""
    f4, f14, mesh = G.from_deck(TR_DECK)
    assert f4.beyond == 0 and not f4.warning and mesh.beyond == 0
    # the cylinder's part beyond r = 50 (|z| > sqrt(50² − r²)): 20.09 % of it, exactly
    assert abs(f14.beyond - 0.2009) < 0.01 and "outside the geometry" in f14.warning


def _exact(text):
    import time
    for _ in range(600):
        if G.exact_state(text) != "pending":
            break
        time.sleep(0.05)
    return G.exact_state(text)


def test_the_quick_share_then_the_exact_one():
    """At once from points ("≈"), then exactly from the background job; a spherical mesh
    keeps the points' share (no exact one for it)."""
    text = TR_DECK + "c the quick, then the exact\n"
    f4, f14, mesh = G.from_deck(text)
    assert f14.exact is None and f14.short_warning.startswith("⚠ ≈ ")
    assert "the exact share follows" in f14.warning
    assert _exact(text) == "done"
    f4, f14, mesh = G.from_deck(text)
    assert f14.exact is True and abs(f14.beyond - 0.2009469) < 2e-4      # (tol 1e-4)
    assert f14.quick is not None and f14.short_warning.startswith("⚠ 20.")
    assert "exactly" in f14.warning and f4.exact is True and f4.beyond == 0
    assert mesh.geometry == "sph" and mesh.exact is False and mesh.quick is None
    assert not G.flips(text)


def test_a_warning_the_points_missed_or_raised_for_nothing(monkeypatch):
    """The exact share turns a warning on (the points missed it) or off: said by flips."""
    text = TR_DECK + "c points that missed\n"
    monkeypatch.setattr(G, "outside", lambda model, g, n=0: 0.0)     # every point inside
    f4, f14, mesh = G.from_deck(text)
    assert not f14.warning
    assert _exact(text) == "done"
    fl = G.flips(text)
    assert [n for n, *_ in fl] == ["FMESH14:n"] and fl[0][1] == 0.0 and fl[0][2] > 0.2
    monkeypatch.setattr(G, "outside", lambda model, g, n=0: 0.3)     # every share too big
    text = TR_DECK + "c points that warned for nothing\n"
    G.from_deck(text)
    assert _exact(text) == "done"
    assert sorted(n for n, *_ in G.flips(text)) == ["FMESH4:n"]      # (MESH: sph, kept)
