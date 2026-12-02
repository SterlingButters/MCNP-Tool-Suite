"""Geometry tab back end: deck text edits, CAD in, CAD -> CSG, deck -> solids, meshing,
EMBED cards, the viewer's payloads, and the job runner.

The CAD / meshing tests need the sibling packages (cadcsg + OpenCASCADE, tetforge,
mcnpviz) and are skipped when they are not installed."""
import math
import re
import struct
import time

import numpy as np
import pytest

from mcnp_suite import deck, jobs, siblings
from mcnp_suite.deck import study as S
from mcnp_suite.geometry import cad as geometry_cad
from mcnp_suite.geometry import mesh as geometry_mesh
from mcnp_suite.geometry import views as geometry_views

siblings.ensure_path()
_missing = siblings.missing()
needs_cad = pytest.mark.skipif(bool(_missing["cad"]), reason=str(_missing["cad"]))
needs_mesh = pytest.mark.skipif(bool(_missing["mesh"]), reason=str(_missing["mesh"]))
needs_view = pytest.mark.skipif(bool(_missing["view"]), reason=str(_missing["view"]))

OLD = """message: datapath=/opt/data

Water sphere
1  1 -1.0  -1      imp:n=1
2  0        1 -2   imp:n=1
3  0        2      imp:n=0

1  1 so 10
2  so 50

mode n p
tr1  1 2 3
     1 0 0  0 1 0  0 0 1
m1   1001 2  8016 1   $ water
F4:n 1
nps  1e6
"""

NEW = """Skeleton deck (cadcsg)
c solids
1  1 -7.9  -1 2  imp:n=1  $ plate
2  2 -2.7  -3    imp:n=1  $ pin
3  0       4 -5 #1 #2  imp:n=1
4  0       -4:5   imp:n=0

1  RPP 0 10 0 10 0 1
2  1 CZ 1
3  2 RCC 0 0 0 0 0 3 0.5
4  SO 30
5  SO 31

mode n
tr1  5 5 0
tr2  2 2 1
     0 1 0  -1 0 0  0 0 1
c m1    <composition of material 1>
c m2    <composition of material 2>
nps 1000
"""


def _blocks(text):
    head, title, cells, surf, data, rest = geometry_cad.split_deck(text)
    return head, title, cells, surf, data, rest


def test_replace_geometry_keeps_title_message_and_data():
    out = geometry_cad.replace_geometry(OLD, NEW)
    head, title, cells, surf, data, rest = _blocks(out)
    assert head[0].startswith("message:")
    assert title == "Water sphere"                          # the editor's title stays
    assert cells[1].startswith("1  1 -7.9")                 # new cells (after the comment)
    assert any("RCC" in s for s in surf)
    joined = "\n".join(data)
    assert "F4:n 1" in joined and "nps  1e6" in joined      # old data cards stay
    assert "nps 1000" not in joined                         # the new deck's data does not
    assert "1 2 3" not in joined                            # the old TR card went
    assert "tr1  5 5 0" in joined and "tr2  2 2 1" in joined
    assert "     0 1 0  -1 0 0  0 0 1" in data              # with its continuation
    assert "c m1" not in joined                             # m1 is defined in the deck
    assert any(ln.startswith("c m2") for ln in data)        # m2 is not: a note
    assert joined.count("mode") == 1


def test_replace_geometry_is_idempotent_and_parses():
    once = geometry_cad.replace_geometry(OLD, NEW)
    twice = geometry_cad.replace_geometry(once, NEW)
    assert once == twice
    m = deck.parse(twice)
    assert m["ok"] and [t["id"] for t in m["tallies"]] == [4]


def test_replace_geometry_adds_mode_and_takes_title_when_missing():
    bare = "\n1 0 -1 imp:n=1\n2 0 1 imp:n=0\n\n1 so 1\n\nnps 10\n"
    out = geometry_cad.replace_geometry(bare, NEW)
    _, title, _, _, data, _ = _blocks(out)
    assert title == "Skeleton deck (cadcsg)"
    assert data[0] == "mode n"


def test_replace_geometry_keeps_a_parameter_study():
    t = "Pin {r}\n1 1 -1 -1 imp:n=1\n2 0 1 imp:n=0\n\n1 so {r}\n\nm1 1001 1\nnps 10\n"
    t, _ = S.define(t, "r", "new")
    t = S.fill(t, "group 1", "r", "linear", 1, 2, 3)
    out = geometry_cad.replace_geometry(t, NEW)
    assert out.split("\n")[0] == "Pin {r}"
    assert S.parse(out).to_json() == S.parse(t).to_json()
    assert "nps 10" in S.template_body(out) and "RCC" in S.template_body(out)


def test_replace_geometry_on_an_empty_editor():
    out = geometry_cad.replace_geometry("", NEW)
    _, title, cells, surf, data, _ = _blocks(out)
    assert title == "Skeleton deck (cadcsg)" and len(surf) == 5
    assert "nps 1000" in data and sum(ln.startswith("c m") for ln in data) == 2


# ------------------------------------------------------------------------------ jobs
def test_jobs_run_log_and_result():
    def work(job, a, b):
        job.log("adding")
        return a + b
    jid = jobs.start("t", work, 2, 3)
    for _ in range(200):
        if jobs.get(jid).status != "running":
            break
        time.sleep(0.01)
    j = jobs.get(jid)
    assert j.status == "done" and j.result == 5 and j.lines == ["adding"]


def test_jobs_cancel_and_error():
    def slow(job):
        while True:
            job.log("tick")
            time.sleep(0.01)
    jid = jobs.start("t", slow)
    time.sleep(0.05)
    jobs.cancel(jid)
    for _ in range(200):
        if jobs.get(jid).status != "running":
            break
        time.sleep(0.01)
    assert jobs.get(jid).status == "cancelled"

    def bad(job):
        raise ValueError("nope")
    jid = jobs.start("t", bad)
    for _ in range(200):
        if jobs.get(jid).status != "running":
            break
        time.sleep(0.01)
    assert jobs.get(jid).status == "error" and "nope" in jobs.get(jid).error


def test_store_is_lru():
    s = jobs.Store(size=2)
    a, b = s.put("A"), s.put("B")
    s.get(a)                                     # a is now the most recent
    s.put("C")
    assert s.get(a) == "A" and s.get(b) is None
    assert s.put("D", key="k") == "k" and s.get("k") == "D"


# ------------------------------------------------------------------------------ CAD
def _write_stl(path, V, F):
    with open(path, "wb") as fh:
        fh.write(b"\0" * 80 + struct.pack("<I", len(F)))
        for t in F:
            fh.write(struct.pack("<3f", 0, 0, 0))
            for v in V[t]:
                fh.write(struct.pack("<3f", *v))
            fh.write(b"\0\0")


def _cube(s):
    V = np.array([[x, y, z] for x in (0, s) for y in (0, s) for z in (0, s)], float)
    F = np.array([[0, 2, 3], [0, 3, 1], [4, 5, 7], [4, 7, 6], [0, 1, 5], [0, 5, 4],
                  [2, 6, 7], [2, 7, 3], [0, 4, 6], [0, 6, 2], [1, 3, 7], [1, 7, 5]])
    return V, F


@needs_mesh
def test_load_stl_in_mm(tmp_path):
    V, F = _cube(20.0)                                       # 20 mm = 2 cm
    p = tmp_path / "cube.stl"
    _write_stl(p, V, F)
    g = geometry_cad.load_cad(str(p), unit="mm")
    assert g.kind == "cad" and not g.exact and len(g.parts) == 1
    lo, hi = g.bounds
    assert np.allclose(hi - lo, 2.0, atol=1e-6)
    assert g.parts[0].volume == pytest.approx(8.0, rel=1e-6)


@pytest.fixture(scope="module")
def step_file(tmp_path_factory):
    if _missing["cad"]:
        pytest.skip(_missing["cad"])
    from cadcsg import occ
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    plate = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 4.0, 4.0, 1.0).Shape()           # cm
    pin = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(2, 2, 1), gp_Dir(0, 0, 1)), 0.5, 2.0).Shape()
    path = tmp_path_factory.mktemp("cad") / "parts.step"
    occ.write_step([("plate", plate), ("pin", pin)], str(path), scale=10.0)        # mm
    return path


@needs_cad
def test_load_step(step_file):
    g = geometry_cad.load_cad(str(step_file))
    assert g.exact and [p.name for p in g.parts] == ["plate", "pin"]
    assert g.parts[0].volume == pytest.approx(16.0, rel=1e-6)
    assert g.parts[1].volume == pytest.approx(math.pi * 0.25 * 2.0, rel=1e-4)
    lo, hi = g.bounds
    assert np.allclose(lo, [0, 0, 0], atol=1e-3) and np.allclose(hi, [4, 4, 3], atol=1e-3)
    g2 = geometry_cad.load_cad_bytes(step_file.read_bytes(), "parts.step")
    assert [p.name for p in g2.parts] == ["plate", "pin"]


@needs_cad
def test_convert_and_put_in_the_editor(step_file):
    g = geometry_cad.load_cad(str(step_file))
    rows = [{"mat": "3", "density": "-7.9"}, {"mat": "", "density": ""}]
    conv = geometry_cad.convert(g, rows, verify=400)
    text = conv.deck
    assert "plate" in text and "pin" in text
    cell_lines = [ln for ln in text.split("\n") if ln.startswith("1 ")]
    assert cell_lines and cell_lines[0].split()[1:3] == ["3", "-7.9"]
    out = geometry_cad.replace_geometry(OLD, text)
    assert "F4:n 1" in out and any(ln.startswith("c m3") for ln in out.split("\n"))
    # the new deck goes back to solids with the same volumes
    back = geometry_cad.deck_geometry(out)
    vols = sorted(p.volume for p in back.parts)
    assert vols == pytest.approx(sorted([16.0]), rel=1e-3)          # only the plate has a material
    assert geometry_cad.step_bytes(back)[:13] == b"ISO-10303-21;"


SPHERE = """sphere in a box
1  1 -1.0  -1      imp:n=1
2  2 -2.7   1 -2   imp:n=1
3  0        2      imp:n=0

1  so 2
2  rpp -3 3 -3 3 -3 3

m1 1001 2 8016 1
m2 13027 1
nps 10
"""


@needs_cad
def test_deck_geometry_volumes():
    g = geometry_cad.deck_geometry(SPHERE)
    assert g.kind == "deck" and len(g.parts) == 2 and [p.cell for p in g.parts] == [1, 2]
    v = {p.cell: p.volume for p in g.parts}
    assert v[1] == pytest.approx(4 / 3 * math.pi * 8, rel=1e-4)
    assert v[2] == pytest.approx(216 - 4 / 3 * math.pi * 8, rel=1e-4)
    assert [p.mat for p in g.parts] == [1, 2]


@needs_cad
@needs_view
def test_view_payloads_and_cut():
    g = geometry_cad.deck_geometry(SPHERE)
    v = geometry_views.GeometryView(g)
    whole = v.compute((0, 0, 1), 1.0)
    assert whole["payloads"]["surf"]["n"] > 0 and whole["payloads"]["outline"]["n"] == 0
    half = v.compute((0, 0, 1), 0.5)
    assert abs(half["d"]) < 1e-6 and half["payloads"]["outline"]["n"] > 0
    hidden = v.compute((0, 0, 1), 1.0, hidden=["geo:2"])
    assert hidden["payloads"]["surf"]["n"] < whole["payloads"]["surf"]["n"]
    # colours by material, and table edits recolour without touching the parts
    v2 = geometry_views.GeometryView(g, [{"mat": "7"}, {"mat": ""}])
    assert [p.mat for p in g.parts] == [1, 2]
    assert [grp[0] for grp in v2.legend.sections[0]["groups"]] == ["m2", "m7"]
    assert [grp[0] for grp in v.legend.sections[0]["groups"]] == ["m1", "m2"]


PINS = """17 x 17 pins in a box: a lattice the tracer does not flatten
1  1 -10.4  -1        u=1 imp:n=1   $ fuel
2  2 -6.5    1 -2     u=1 imp:n=1   $ clad
3  3 -1.0    2        u=1 imp:n=1   $ water
4  0  -3 4 -5 6  lat=1 u=2 fill=1 imp:n=1
10 0  -10  fill=2     imp:n=1
11 0   10             imp:n=0

1  cz 0.41
2  cz 0.475
3  px 0.63
4  px -0.63
5  py 0.63
6  py -0.63
10 rpp -10.71 10.71 -10.71 10.71 0 20

m1 92235 1
m2 40000 1
m3 1001 2 8016 1
"""


@needs_view
def test_traced_deck_view():
    """Ray trace instead of solids: the same view interface, and pictures from the deck."""
    why = geometry_views.can_trace()
    if why:
        pytest.skip(why)
    lines = []
    v = geometry_views.TracedDeckView(PINS, resolution=40, log=lines.append)
    assert v.traced and not v.is_mesh and v.cells == [1, 2, 3] and not v.warnings
    assert "3 cells" in v.title and lines
    assert [l.key for l in v.layers()] == list(geometry_views.GeometryView.LAYERS)
    assert [g[0] for g in v.legend.sections[0]["groups"]] == ["m1", "m2", "m3"]
    # the stand-in mesh, under the view's own layer names
    cut = [{"n": [0, 0, 1], "f": 0.5, "k": 1}]
    r = v.compute(cut, None, [])
    assert set(r["payloads"]) == set(v.LAYERS)
    assert r["payloads"]["surf"]["n"] > 0 and r["payloads"]["caps"]["n"] > 0
    assert r["payloads"]["tets"]["n"] == 0 and len(r["planes"]) == 1
    assert r["planes"][0][0] == [0.0, 0.0, 1.0] and abs(r["planes"][0][1] - 10.0) < 1e-6
    # the traced picture for a browser camera: water hidden, pins showing, cut respected
    c = 0.5 * (v.lo + v.hi)
    cam = {"position": (c + [30, -40, 60]).tolist(), "focalPoint": c.tolist(),
           "viewUp": [0, 0, 1], "viewAngle": 30, "w": 160, "h": 120, "seq": 1, "key": "k"}
    pic = v.shot(cam, "geo-view", cut, ["geo:3"])
    assert pic["view"] == "geo-view" and pic["key"] == "k" and pic["solid"]
    assert pic["hits"] > 1000 and pic["color"].startswith("data:image/png;base64,")
    frame = v.view.ray_picture().last
    assert set(np.unique(frame.cell).tolist()) == {-1, 1, 2}
    o, d = frame.camera.rays(frame.width, frame.height)
    z = (o + frame.t[..., None] * d)[frame.hit][:, 2]
    assert z.max() <= 10.0 + 1e-6 and (np.abs(z - 10.0) < 1e-6).mean() > 0.2    # the cut face
    assert v.shot(cam, "geo-view", cut, ["geo:1", "geo:2", "geo:3"])["hits"] == 0
    with pytest.raises(ValueError):
        geometry_views.TracedDeckView("no cells\n\n\n")


@needs_cad
@needs_view
def test_deck_solids_cut_in_half_are_solid():
    """A cut sphere is a half sphere with a filled face, not a bowl."""
    g = geometry_cad.deck_geometry(SPHERE)
    v = geometry_views.GeometryView(g)
    whole = v.compute([{"n": [0, 0, 1], "f": 1.0, "k": 1}], None, [])["payloads"]
    assert whole["caps"]["n"] == 0
    half = v.compute([{"n": [0, 0, 1], "f": 0.5, "k": 1}], None, [])["payloads"]
    assert half["caps"]["n"] > 0 and half["surf"]["n"] > 0
    C, O = v.tg.section_caps(v.scene.planes([{"n": [0, 0, 1], "f": 0.5, "k": 1}], None), None, ())
    area = lambda T: 0.5 * np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1).sum()
    zc = 0.5 * (v.lo[2] + v.hi[2])
    assert np.allclose(C[..., 2], zc, atol=1e-6)
    r = np.sqrt(max(4.0 - zc * zc, 0.0))
    assert area(C[O == 1]) == pytest.approx(np.pi * r * r, rel=0.02)   # the sphere's section
    assert area(C) == pytest.approx(36.0, rel=0.002)                # + the box around it: 6 x 6
    hid = v.compute([{"n": [0, 0, 1], "f": 0.5, "k": 1}], None, ["geo:1", "geo:2"])["payloads"]
    assert hid["caps"]["n"] == 0                                    # hidden parts: no face


def test_solid_view_has_the_traced_view_s_layers():
    assert "caps" in geometry_views.GeometryView.LAYERS
    assert geometry_views.TracedDeckView.LAYERS == geometry_views.GeometryView.LAYERS
    assert set(geometry_views.TracedDeckView.STANDINS) <= set(geometry_views.GeometryView.LAYERS)


@needs_cad
@needs_mesh
@needs_view
def test_mesh_abaqus_and_embed_cards():
    g = geometry_cad.deck_geometry(SPHERE)
    rows = [{"mesh": "yes"}, {"mesh": "yes"}]
    res = geometry_mesh.mesh_geometry(g, rows, {"h_max": 1.2, "h_min": 0.4}, log=lambda m: None)
    assert res.mesh.tets.shape[0] > 100
    assert [r["name"] for r in res.regions] == [p.name for p in g.parts]
    assert sum(r.get("volume", 0) for r in res.rows) == pytest.approx(216, rel=0.03)
    assert res.check and not any(res.check.values())
    inp = geometry_mesh.abaqus_bytes(res).decode()
    assert "*NODE" in inp.upper() and "*ELEMENT" in inp.upper()
    assert geometry_mesh.vtk_bytes(res)[:22].startswith(b"# vtk DataFile")
    cards = geometry_mesh.embed_cards(res, "sphere_mesh", SPHERE)
    assert "embed91 meshgeo=abaqus mgeoin=sphere_mesh.inp" in cards
    assert "background=199 matcell=1 101 2 102" in cards
    assert "\n101   1 -1 0 u=91" in cards and "\n102   2 -2.7 0 u=91" in cards
    v = geometry_views.GeometryView(res)
    out = v.compute((1, 0, 0), 0.5)
    assert out["payloads"]["tets"]["n"] + out["payloads"]["tetsflat"]["n"] > 0
    v.style = "wire"                                       # the tet edges only
    out = v.compute((1, 0, 0), 0.5)
    assert out["payloads"]["wire"]["n"] > 0
    assert out["payloads"]["tets"]["n"] + out["payloads"]["tetsflat"]["n"] == 0
    # a part's own size: finer there, the other part as before
    fine = geometry_mesh.mesh_geometry(g, [{"mesh": "yes", "size": 0.4}, {"mesh": "yes"}],
                                  {"h_max": 1.2, "h_min": 0.4}, log=lambda m: None)
    assert fine.regions[0]["size"] == 0.4 and "size" not in fine.regions[1]
    assert fine.rows[0]["edge_max"] < 0.9 * res.rows[0]["edge_max"]


def test_embed_numbers_clear_the_deck():
    class R:
        regions = [{"name": "a", "mat": 0, "density": None, "cell": None}]
    text = "t\n150 0 -1 imp:n=1\n151 0 1 imp:n=0\n\n1 so 1\n\nnps 1\n"
    cards = geometry_mesh.embed_cards(R(), "m", text)
    assert "\n201   0 0 u=92" in cards and "background=299 matcell=1 201" in cards


# ------------------------------------------------------------------ mesh into the deck
class _FakeMesh:
    points = np.array([[0, 0, 0], [2, 0, 0], [0, 2, 0], [0, 0, 2.0]])


class _FakeRes:
    mesh = _FakeMesh()
    regions = [{"name": "steel", "mat": 1, "density": -7.9, "cell": None},
               {"name": "gap", "mat": 0, "density": None, "cell": None}]


ROOM = """room
1  1 -1.0  -1      imp:n=1  $ water
2  0        1 -2   imp:n=1
3  0        2      imp:n=0

1  so 10
2  so 50

mode n
m1 1001 2 8016 1
nps 10
"""


def test_carve_and_uncarve_keep_the_layout():
    card = ["c the outside", "20 0  1 : -2", "      3 imp:n=1  $ outer"]
    out = geometry_mesh.carve(card, 9)
    assert out == ["c the outside", "20 0  (1 : -2", "      3) 9 imp:n=1  $ outer"]
    assert geometry_mesh.uncarve(out, 9) == card
    simple = ["4  1 -1.0  -1      imp:n=1  $ water"]
    assert geometry_mesh.carve(simple, 9) == ["4  1 -1.0  -1 9      imp:n=1  $ water"]
    assert geometry_mesh.uncarve(geometry_mesh.carve(simple, 9), 9) == simple
    like = ["5 like 4 but mat=2"]
    assert geometry_mesh.carve(like, 9) is like
    assert geometry_mesh.uncarve(simple, 9) == simple          # nothing to undo


@needs_view
def test_place_mesh_in_a_universe_and_again():
    assert geometry_mesh.mesh_universes(ROOM) == [(0, [1, 2, 3])]
    new, f = geometry_mesh.place_mesh(ROOM, _FakeRes(), "part", 0)
    assert f["universe"] == 1 and f["into"] == 0 and f["fill"] == 104
    assert f["carved"] == [1, 2]                           # not the graveyard it misses
    assert "1  1 -1.0  -1 3      imp:n=1  $ water" in new
    assert "\n101   1 -7.9 0 u=1 imp:n=1   $ steel" in new
    assert "\n104   0 -3 fill=1 imp:n=1" in new
    assert "embed1 meshgeo=abaqus mgeoin=part.inp meeout=part.eeout length=1.0\n" \
           "     background=103 matcell=1 101 2 102" in new
    assert re.search(r"^3\s+RPP -0.04", new, re.M)
    assert geometry_mesh.mesh_universes(new) == [(0, [1, 2, 3, 104]), (1, [101, 102, 103])]
    again, f2 = geometry_mesh.place_mesh(new, _FakeRes(), "part", 0)
    assert again == new and f2["again"]                    # placed once, not twice
    back, had = geometry_mesh.unplace(new, "part")
    assert had and back == ROOM


def test_place_mesh_replaces_the_geometry():
    new, f = geometry_mesh.place_mesh(ROOM, _FakeRes(), "part", "replace", "n,p")
    assert f["into"] is None and f["fill"] == 4
    head = new.split("\n\n")[0].splitlines()
    assert head[0] == "room" and head[-2:] == ["4     0 -1 fill=1 imp:n,p=1   $ holds the mesh",
                                               "5     0 1 imp:n,p=0   $ graveyard"]
    assert "so 10" not in new and "m1 1001 2 8016 1" in new and "mode n" in new
    assert "background=3 matcell=1 1 2 2" in new
