"""
Tests for cadcsg (CAD <-> MCNP CSG).

    python tests/test_cadcsg.py          # built-in runner (no pytest needed)
    python -m pytest tests/test_cadcsg.py

Needs OCP (cadquery-ocp) and the CSG evaluator (mcnp_plotly / mcnpviz.csg 0.2.2+).
"""
from __future__ import annotations

import math
import os
import re
import sys
import tempfile
import traceback

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import models  # noqa: E402
from cadcsg import (CadOptions, Options, Tolerances, cad_to_csg, csg_to_cad, logic,  # noqa: E402
                    macro, occ)
from cadcsg import csg as ev  # noqa: E402
from cadcsg.cad2csg import _round_within, _void_boxes  # noqa: E402
from cadcsg.csg2cad import _cut  # noqa: E402
from cadcsg.geom import (Cone, Cylinder, Plane, Sphere, Torus, fmt, frame_for,  # noqa: E402
                         in_frame, signs_at)

TOL = Tolerances()
RNG = np.random.default_rng(12345)


def deck_lines(deck: str, block: int):
    """Non-comment lines of block 0 (cells), 1 (surfaces) or 2 (data)."""
    blocks = deck.split("\n\n")
    lines = blocks[block].splitlines()[1 if block == 0 else 0:]         # block 0 starts with the title
    return [ln for ln in lines if ln.strip() and not re.match(r"^ {0,4}c\s", ln)]


def convert(named, **kw):
    kw.setdefault("verify", 2500)
    conv = cad_to_csg(named, options=Options(**kw))
    return conv


def assert_exact(conv):
    r = conv.report
    assert r["worst_cell_mismatch"] == 0.0, r["cells"]
    assert r["gaps"] == 0 and r["overlaps"] == 0, r
    assert not conv.warnings, conv.warnings
    assert all(s.expr is not None for s in conv.solids), [s.error for s in conv.solids]


def sym_diff(a, b) -> float:
    d = 0.0
    for x in (_cut(a, b), _cut(b, a)):
        if x is not None:
            d += occ.volume(x)
    return d / occ.volume(a)


# --------------------------------------------------------------------------
# logic
# --------------------------------------------------------------------------
def test_minimiser_is_exact_on_random_partial_functions():
    for trial in range(150):
        n = int(RNG.integers(2, 9))
        rows = np.unique(RNG.choice([-1, 1], size=(int(RNG.integers(2, 40)), n)).astype(np.int8), axis=0)
        lab = RNG.random(rows.shape[0]) < 0.5
        on, off = rows[lab], rows[~lab]
        if not len(on) or not len(off):
            continue
        t = logic.best_expression(on, off)
        assert logic.evaluate(t, on).all() and not logic.evaluate(t, off).any(), trial


def test_render_parenthesises_unions_and_complements():
    t = ("and", [("lit", 0, -1), ("or", [("lit", 1, 1), ("lit", 2, -1)]),
                 ("not", ("and", [("lit", 3, -1), ("lit", 4, 1)]))])
    txt = logic.render(t, lambda j, s: f"{'-' if s < 0 else ''}{j + 1}")
    assert txt == "-1 (2:-3) #(-4 5)", txt
    assert logic.render(("not", ("lit", 0, -1)), lambda j, s: f"{'-' if s < 0 else ''}{j + 1}") == "1"


def test_not_separable_is_detected():
    on = np.array([[1, -1]], np.int8)
    try:
        logic.check_separable(on, on.copy())
    except logic.NotSeparable:
        return
    raise AssertionError("expected NotSeparable")


# --------------------------------------------------------------------------
# surfaces and cards
# --------------------------------------------------------------------------
def test_fmt_is_short_and_exact_enough():
    assert fmt(10.0) == "10" and fmt(-4.4e-16) == "0" and fmt(0.1111111111111, 1e-10) == "0.1111111111"
    assert fmt(2.5) == "2.5" and fmt(1e-7, 1e-12) == "1e-7" and fmt(3e12) == "3e12"
    for x in RNG.normal(0, 50, 200):
        assert abs(float(fmt(x, 1e-10)) - x) <= 1e-10 * max(1, abs(x))


def test_round_within_prefers_round_numbers():
    assert _round_within(8.1999999, 0, 20, 0.36) == 8.2
    assert _round_within(3.33333, 0, 10, 0.02) == 3.33
    assert _round_within(5.5, 0, 20, 0.36) == 5.5


def test_frame_for_is_a_rotation_close_to_identity():
    for _ in range(50):
        a = RNG.normal(size=3)
        R = frame_for(a)
        assert np.allclose(R @ R.T, np.eye(3)) and np.linalg.det(R) > 0
        assert np.allclose(R[2], a / np.linalg.norm(a))
    R = frame_for([math.sin(0.2), 0, math.cos(0.2)])            # a small tilt about y
    assert R[0, 0] > 0.95 and R[1, 1] > 0.99


def _random_surfaces():
    E = np.eye(3)
    out = [Cone.make([1.3, 0, 0], -E[0], 0.7, TOL), Cone.make([0, -0.4, 0], E[1], 0.5, TOL),
           Cone.make([0, 0, 0.2], E[2], 0.9, TOL, both=True),             # KX / KY / KZ forms
           Sphere.make([0, 0, 0], 1.3, TOL), Sphere.make([0, 0.7, 0], 1.1, TOL),
           Cylinder.make(E[0], [0, 0, 0], 0.8, TOL)]
    for _ in range(6):
        out.append(Plane.make(RNG.normal(size=3), RNG.normal(size=3), TOL))
        out.append(Plane.make(np.eye(3)[RNG.integers(3)], RNG.normal(size=3), TOL))
        out.append(Cylinder.make(np.eye(3)[RNG.integers(3)], RNG.normal(size=3), 0.7, TOL))
        out.append(Cylinder.make(RNG.normal(size=3), RNG.normal(size=3), 0.6, TOL))
        out.append(Cone.make(RNG.normal(size=3), np.eye(3)[RNG.integers(3)] * RNG.choice([-1, 1]),
                             0.6, TOL))
        out.append(Cone.make(RNG.normal(size=3), RNG.normal(size=3), 0.5, TOL, both=True))
        out.append(Sphere.make(RNG.normal(size=3), 1.1, TOL))
        out.append(Torus.make(RNG.normal(size=3), np.eye(3)[RNG.integers(3)], 1.2, 0.3, TOL))
        out.append(Torus.make(RNG.normal(size=3), RNG.normal(size=3), 1.0, 0.25, TOL))
    return out


def test_cards_mean_what_the_surfaces_mean():
    """Every surface, written as its MCNP card (with a TR where needed), read back
    by the evaluator, has the same sense everywhere (one-sheet cones included)."""
    P = RNG.uniform(-3, 3, (3000, 3))
    for s in _random_surfaces():
        mn, params, R = s.card(TOL)
        tr = ""
        data = ""
        if R is not None:
            tr = " 1"
            data = "tr1 0 0 0 " + " ".join(repr(float(v)) for v in R.ravel()) + "\n"
        deck = (f"t\n1 0 -1 imp:n=1\n2 0 1 imp:n=1\n\n1{tr} {mn} "
                + " ".join(repr(float(p)) for p in params) + f"\n\n{data}")
        m = ev.MCNPModel.from_string(deck)
        got = ev.cell_inside(m, 1, P)
        want = s.signed(P[:, 0], P[:, 1], P[:, 2]) < 0
        assert np.array_equal(got, want), (s.describe(), mn, np.count_nonzero(got != want))


def test_tilted_one_sheet_cone_is_refused():
    c = Cone.make([0, 0, 0], [1, 1, 0], 0.5, TOL)
    try:
        c.card(TOL)
    except ValueError:
        return
    raise AssertionError("a tilted one-sheet cone must not be written (MCNP 5.5.3 detail 5)")


def test_in_frame_keeps_the_region():
    P = RNG.uniform(-3, 3, (2000, 3))
    R = frame_for(RNG.normal(size=3))
    O = RNG.normal(size=3)
    for s in _random_surfaces():
        q, flip = in_frame(s, R, O, TOL)
        L = (P - O) @ R.T
        a = s.signed(P[:, 0], P[:, 1], P[:, 2]) < 0
        b = (flip * q.signed(L[:, 0], L[:, 1], L[:, 2])) < 0
        assert np.mean(a != b) < 1e-3, s.describe()


# --------------------------------------------------------------------------
# macrobodies
# --------------------------------------------------------------------------
def test_macro_rpp_rcc_trc():
    E = np.eye(3)
    planes = [(0, 1, Plane.make(E[0], [1, 0, 0], TOL)), (1, -1, Plane.make(E[0], [3, 0, 0], TOL)),
              (2, 1, Plane.make(E[1], [0, -1, 0], TOL)), (3, -1, Plane.make(E[1], [0, 2, 0], TOL)),
              (4, 1, Plane.make(E[2], [0, 0, 0], TOL)), (5, -1, Plane.make(E[2], [0, 0, 5], TOL))]
    m = macro.find(planes)
    assert m.kind == "RPP" and np.allclose(m.params, [1, 3, -1, 2, 0, 5])
    assert m.facets == {1: 1, 0: 2, 3: 3, 2: 4, 5: 5, 4: 6}
    cyl = (6, -1, Cylinder.make(E[2], [1, 1, 0], 0.5, TOL))
    m = macro.find([cyl, planes[4], planes[5]])
    assert m.kind == "RCC" and np.allclose(m.params, [1, 1, 0, 0, 0, 5, 0.5])
    assert m.facets == {6: 1, 5: 2, 4: 3}
    cone = (7, -1, Cone.make([0, 0, -2], E[2], 0.25, TOL))           # apex below both planes
    m = macro.find([cone, planes[4], planes[5]])
    assert m.kind == "TRC" and np.allclose(m.params, [0, 0, 0, 0, 0, 5, 0.5, 1.75])
    upside = (8, -1, Cone.make([0, 0, 7], -E[2], 0.25, TOL))         # nappe pointing down
    m = macro.find([upside, planes[4], planes[5]])
    assert m.kind == "TRC" and np.allclose(m.params, [0, 0, 0, 0, 0, 5, 1.75, 0.5])
    wrong = (9, -1, Cone.make([0, 0, 2], E[2], 0.25, TOL))           # apex between the planes
    assert macro.find([wrong, planes[4], planes[5]]) is None


# --------------------------------------------------------------------------
# CAD -> CSG
# --------------------------------------------------------------------------
def test_basic_models_convert_exactly():
    conv = convert(models.basic())
    assert_exact(conv)
    cells = deck_lines(conv.deck, 0)
    assert cells[0].split("$")[0].split()[2:] == "1 2 -3 -4 5 -6 7 8 imp:n=1".split()
    assert "#(" in cells[1]                                   # the L block: body minus a notch


def test_hard_models_convert_exactly():
    conv = convert(models.hard())
    assert_exact(conv)
    aux = {s.name: len(s.aux) for s in conv.solids}
    assert aux["convex fillet"] >= 1 and aux["o-ring"] == 0 and aux["dome"] == 0
    surf = deck_lines(conv.deck, 1)
    assert any(re.search(r"^\d+\s+1 RPP 0 5 0 1 0 1\b", ln) for ln in surf), surf   # tilted bar


def test_assembly_and_shared_surfaces():
    conv = convert(models.assembly())
    assert_exact(conv)
    surf = deck_lines(conv.deck, 1)
    shared = [ln for ln in surf if "C/Z 5 5 0.5" in ln]
    assert len(shared) == 1 and "base plate, block, bolt" in shared[0]   # one card, three users


def test_tilted_parts_get_tr_frames_and_macrobodies():
    conv = convert(models.skew())
    assert_exact(conv)
    surf = deck_lines(conv.deck, 1)
    txt = "\n".join(surf)
    assert re.search(r"\d+\s+\d+ TRC 0 0 0 0 0 2\.5 1\.2 0\.6", txt), txt     # the CAD dimensions
    assert re.search(r"\d+\s+\d+ RCC 0 0 0 0 0 3 0\.4", txt), txt
    assert re.search(r"\d+\s+\d+ CZ 0\.5", txt), txt                         # tilted drilled hole
    assert "GQ" not in txt and not re.search(r"\bP\s", txt)
    trs = deck_lines(conv.deck, 2)
    assert any(ln.startswith("tr1 2 2 1 ") for ln in trs), trs              # frustum placed at (2,2,1)


def test_tilted_countersink_uses_both_nappes_and_apex_plane():
    """A tilted cone: MCNP cannot rotate a one-sheet cone, so cadcsg uses both sheets
    and the plane through the apex (or a TRC) -- never a rotated one-sheet K card."""
    plate = models.box(0, 0, 0, 4, 4, 1.5)
    sink = models.moved(models.cone(0, 0, 0, 0.0001, 1.2, 1.6), 2, 2, 0.3, axis=(0, 1, 0), angle_deg=20)
    conv = convert([("plate", models.cut(plate, sink))], macrobodies=False)
    assert_exact(conv)
    surf = "\n".join(ln.split("$")[0].rstrip() for ln in deck_lines(conv.deck, 1))
    k = re.findall(r"^\d+\s+(\d+) KZ 0 (\S+)$", surf, re.M)
    assert k, surf                                               # two-sheet cone in its own TR ...
    assert re.search(rf"^\d+\s+{k[0][0]} PZ ", surf, re.M), surf   # ... planes across it in the same TR
    assert not re.search(r"^\d+\s+P ", surf, re.M), surf           # no general planes


def test_tilted_torus_fillet_flange():
    """A tilted flange with a fillet: the torus goes in a TR frame (GEOUNED 1.6.4
    drops such a torus, 'Only Torus with axis along X, Y, Z axis can be reproduced')."""
    conv = convert(models.flange(20), verify=3000)
    assert_exact(conv)
    surf = "\n".join(deck_lines(conv.deck, 1))
    assert re.search(r"TZ 0 0 1\.6 3 0\.4 0\.4", surf) and "GQ" not in surf


def test_tilted_flange_read_from_step():
    """Read back from STEP the same flange splits differently: the fillet corner
    and the air above the disk share a sign vector and touch only along tangent
    edges, so the splitter can merge them.  Face samples must catch that."""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "f.step")
        occ.write_step(models.flange(20), p)
        conv = cad_to_csg(p, options=Options(verify=3000))
    assert_exact(conv)
    assert "TZ 0 0 1.6 3 0.4 0.4" in conv.deck and len(conv.solids[0].aux) >= 1


def test_overlapping_solids_are_reported():
    a = models.box(0, 0, 0, 2, 2, 2)
    b = models.box(1, 1, 1, 2, 2, 2)
    conv = convert([("a", a), ("b", b)])
    assert conv.report["overlaps"] > 0 and conv.report["overlapping_cells"] == [(1, 2)]
    assert any("overlap" in w for w in conv.warnings)


def test_deck_format():
    conv = convert(models.hard() + [(n, models.moved(s, 0, 30, 0)) for n, s in models.skew()],
                   verify=0, materials={"*fillet": (3, -7.9), "o-ring": (5, -1.2)})
    for ln in conv.deck.splitlines():
        assert len(ln) <= 80, ln
        assert "e-1" not in ln.split("$")[0], ln                      # no round-off garbage
    cells = deck_lines(conv.deck, 0)
    assert cells[0].split()[1:3] == ["3", "-7.9"]
    assert "c m3   <composition of material 3: convex fillet, concave fillet>" in conv.deck
    m = ev.MCNPModel.from_string(conv.deck)
    assert not [c for c in m.cells.values() if c.error]


def test_transformed_surfaces_are_numbered_below_1000():
    """MCNP: a surface with a TR must be numbered 1..999 (§5.3.1)."""
    named = []
    for i in range(175):                                   # 175 separate boxes: 1050 planes
        x, y = (i % 25) * 1.5 + 0.0003 * i, (i // 25) * 1.5 + 0.0007 * i    # no shared planes
        named.append((f"b{i}", models.box(x, y, 0.013 * i, 1.0 + 0.001 * i, 1.0, 1.0)))
    named.append(("tilted", models.moved(models.box(0, 0, 0, 2, 1, 1), 5, 20, 0, axis=(0, 0, 1),
                                         angle_deg=25)))
    conv = convert(named, verify=0, macrobodies=False)
    surf = deck_lines(conv.deck, 1)
    framed = [int(ln.split()[0]) for ln in surf if re.match(r"^\d+\s+\d+ [A-Z]", ln)]
    assert framed and max(framed) <= 999, framed
    assert max(int(ln.split()[0]) for ln in surf if ln[0].isdigit()) > 999
    m = ev.MCNPModel.from_string(conv.deck)
    si = conv.solids[-1]
    P = occ.bbox(si.shape)[0::2] + RNG.random((800, 3)) * (occ.bbox(si.shape)[1::2] - occ.bbox(si.shape)[0::2])
    st = occ.Classifier(si.shape).states(P)
    assert np.array_equal(ev.cell_inside(m, si.cell, P[st >= 0]), st[st >= 0] == 1)


def test_void_boxes_avoid_tangency():
    world = np.array([0.0, 20, 0, 10, 0, 10])
    boxes = [np.array([1.0, 3, 1, 3, 1, 3]) + [2 * i, 2 * i, 0, 0, 0, 0] for i in range(9)]
    out = _void_boxes(world, boxes, 3, 0.01)
    cuts = {float(b[0][0]) for b in out} | {float(b[0][1]) for b in out}
    edges = {float(v) for bb in boxes for v in bb[0:2]}
    assert not (cuts - {0.0, 20.0}) & edges                         # no cut on a (curved) bbox edge
    flats = [{0: {float(bb[0]), float(bb[1])}} for bb in boxes]      # flat faces there: allowed
    out2 = _void_boxes(world, boxes, 3, 0.01, flats)
    assert ({float(b[0][1]) for b in out2} - {20.0}) <= edges | {float(b[0][1]) for b in out}


def test_void_cuts_skip_flat_faces_that_touch_curved_solids():
    """A flat face of one solid that lies on a curved solid's bounding box (a ball
    resting against a block) would make the void cut tangent to the ball."""
    world = np.array([0.0, 20, 0, 10, 0, 10])
    boxes = [np.array([2.0, 10, 2, 8, 2, 8]), np.array([10.0, 13, 3, 6, 3, 6]),
             np.array([15.0, 18, 2, 8, 2, 8])]
    flats = [{0: {2.0, 10.0}}, {}, {0: {15.0, 18.0}}]
    out = _void_boxes(world, boxes, 1, 0.01, flats)
    xs = {float(v) for b, _ in out for v in b[0:2]}
    assert 10.0 not in xs, sorted(xs)


def test_void_cells_use_macrobody_facets():
    """Void boxes cut through a box's flat face refer to that RPP's facet, with the
    right sense (inside the body is negative for every facet)."""
    named = [(f"blk{i}", models.box(3.0 * i, 0.1 * i, 0.05 * i, 2, 2, 2)) for i in range(4)]
    named.append(("ball", models.sphere(6, 6, 1, 1)))
    conv = convert(named, void_max=1)
    assert_exact(conv)
    voids = [ln for ln in deck_lines(conv.deck, 0) if "void box" in ln or ln.startswith(" ")]
    assert re.search(r"\b-?\d+\.[1-6]\b", " ".join(voids)), voids
    assert sum("RPP" in ln for ln in deck_lines(conv.deck, 1)) == 4


def test_csg_to_cad_macrobody_facets():
    """Facets of every macrobody, used by a neighbour cell, both TRC orientations."""
    bodies = {"trc": "0 0 0  0 0 2  1 0.5", "trc2": "0 0 0  0 0 2  0.4 1.1",
              "rhp": "0 0 0  0 0 2  0.8 0 0", "rec": "0 0 0  0 0 2  1 0 0  0 0.5 0",
              "rcc": "0 0 0  0 0 2  1", "box": "0 0 0  1 0 0  0 2 0  0 0 2", "rpp": "0 1 0 2 0 2"}
    nf = {"trc": 3, "trc2": 3, "rhp": 8, "rec": 3, "rcc": 3, "box": 6, "rpp": 6}
    for kind, par in bodies.items():
        facets = " ".join(f"-30.{k}" for k in range(1, nf[kind] + 1))
        top = {"box": 6, "rpp": 5, "rhp": 7}.get(kind, 2)
        side = " ".join(f"30.{k}" for k in (1,))
        deck = (f"facets\n1 0 {facets} imp:n=1\n2 0 30.{top} -40 imp:n=1\n"
                f"3 0 {side} -40 -30.{top} imp:n=1\n9 0 40 imp:n=0\n\n"
                f"30 {kind[:3]} {par}\n40 so 4\n\n")
        r = csg_to_cad(deck, options=CadOptions(verify=5000, bounds=(-4.5, 4.5) * 3))
        assert r.report["cell_mismatch"] == 0 and r.report["mismatch"] == 0, (kind, r.report, r.warnings)


def test_step_round_trip_keeps_names_and_volumes():
    named = models.assembly()
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.step")
        occ.write_step(named, p)
        back = occ.read_cad(p)
        assert [n for n, _ in back] == [n for n, _ in named]
        for (_, a), (_, b) in zip(named, back):
            assert abs(occ.volume(a) - occ.volume(b)) < 1e-9 * occ.volume(a)
        conv = cad_to_csg(p, options=Options(verify=1500))
        assert_exact(conv)


# --------------------------------------------------------------------------
# CSG -> CAD
# --------------------------------------------------------------------------
def _evaluator_tests():
    import decks                                       # decks from the evaluator's test suite
    return decks


def test_csg_to_cad_on_evaluator_decks():
    T = _evaluator_tests()
    for name, deck in (("DECK1", T.DECK1), ("DECK_LAT", T.DECK_LAT), ("DECK_NEST", T.DECK_NEST),
                       ("HEX", T.hex_deck()), ("DECK2", T.DECK2)):
        r = csg_to_cad(deck, options=CadOptions(verify=4000))
        assert r.solids, name
        assert r.report["mismatch"] == 0 and r.report["cell_mismatch"] == 0, (name, r.report)


def test_csg_to_cad_repeated_structures_volumes():
    T = _evaluator_tests()
    r = csg_to_cad(T.DECK_LAT, options=CadOptions(verify=0))
    vol = {}
    for s in r.solids:
        vol[s.cell] = vol.get(s.cell, 0.0) + s.volume
    pi = math.pi
    exact = {1: 4 * pi * 0.25 * 4, 3: 4 * pi * 0.64 * 4, 2: 4 * (4 - pi * 0.25) * 4,
             4: 4 * (4 - pi * 0.64) * 4}
    for c, v in exact.items():
        assert abs(vol[c] - v) < 1e-6 * v, (c, vol[c], v)
    names = [s.name for s in r.solids]
    assert any("(in 10[" in n for n in names), names[:4]


def test_csg_to_cad_stops_early_on_too_many_solids():
    """A lattice of 79 x 79 pins in a 100 cm cylinder: refused before any element is
    built, with the estimate (elements in the container's box times the pin's 3 cells)."""
    import time

    from cadcsg import TooManySolids
    deck = """big lattice
1 0 -1 -2 3 fill=9 imp:n=1
2 0 1:2:-3 imp:n=0
20 1 -10.0 -20 u=7 imp:n=1
21 2 -6.5 20 -21 u=7 imp:n=1
22 3 -1.0 21 u=7 imp:n=1
30 0 -30 31 -32 33 lat=1 u=9 imp:n=1 fill=7

1 cz 50
2 pz 20
3 pz -20
20 cz 0.41
21 cz 0.475
30 px 0.63
31 px -0.63
32 py 0.63
33 py -0.63

m1 92235 1
m2 40000 1
m3 1001 2 8016 1
"""
    t = time.time()
    try:
        csg_to_cad(deck, options=CadOptions(verify=0, max_solids=500, include_void=False))
    except TooManySolids as e:
        assert e.limit == 500 and 3 * 79 * 79 <= e.estimate <= 3 * 85 * 85, e.estimate
    else:
        raise AssertionError("no TooManySolids")
    assert time.time() - t < 10
    small = deck.replace("1 cz 50", "1 rpp -3.15 3.15 -3.15 3.15 -20 20")   # 5 x 5 pins
    r = csg_to_cad(small, options=CadOptions(verify=0, max_solids=500, include_void=False))
    assert len(r.solids) == 75


def test_csg_to_cad_quadrics():
    deck = ("quadrics\n1 0 -1 imp:n=1\n2 0 -2 -9 imp:n=1\n3 0 -3 -9 imp:n=1\n4 0 -4 imp:n=1\n"
            "5 0 5 -9 imp:n=1\n9 0 #1 #2 #3 #4 #5 imp:n=0\n\n"
            "1 SQ 1 1 1 0 0 0 -1 5 0 0\n"                      # sphere r 1 at (5,0,0)
            "2 GQ 1 1 0 0 0 0 0 0 0 -0.25\n"                  # cylinder r 0.5 along z
            "3 GQ 1 1 -1 0 0 0 0 0 0 0\n"                     # cone, both sheets, 45 degrees
            "4 SQ 1 4 9 0 0 0 -1 0 6 0\n"                     # ellipsoid 1 x 0.5 x 0.333
            "5 GQ -1 -1 0 0 0 0 0 0 0 0.25\n"                 # minus a cylinder: sense reversed
            "9 SO 3\n\n")
    r = csg_to_cad(deck, options=CadOptions(verify=6000, bounds=(-4, 7, -4, 7.5, -4, 4)))
    assert {s.cell for s in r.solids} >= {1, 2, 3, 4, 5}, r.warnings
    assert r.report["cell_mismatch"] == 0, r.report
    v = {s.cell: s.volume for s in r.solids}
    assert abs(v[1] - 4 / 3 * math.pi) < 1e-6
    assert abs(v[4] - 4 / 3 * math.pi / 6) < 1e-3


def test_cad_csg_cad_round_trip_is_exact():
    for build in (models.basic, models.hard, models.skew):
        named = build()
        conv = cad_to_csg(named, options=Options(verify=0))
        res = csg_to_cad(conv.deck, options=CadOptions(verify=0))
        by = {s.name: s.shape for s in res.solids}
        for n, s in named:
            assert sym_diff(s, by[n]) < 1e-9, (build.__name__, n)


def test_step_out_has_names():
    T = _evaluator_tests()
    r = csg_to_cad(T.DECK1, options=CadOptions(verify=0))
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x.step")
        r.write_step(p)
        names = [n for n, _ in occ.read_cad(p)]
    base = {re.sub(r" #\d+$", "", n) for n in names}            # a two-piece cell is read as n #1, n #2
    assert "fuel sphere" in base and base == {s.name for s in r.solids}


# --------------------------------------------------------------------------
class Skip(Exception):
    pass


def _run() -> int:
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS  {name}", flush=True)
        except Skip as why:
            print(f"SKIP  {name}  ({why})")
        except Exception:                                     # noqa: BLE001
            failed += 1
            print(f"FAIL  {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_run())
