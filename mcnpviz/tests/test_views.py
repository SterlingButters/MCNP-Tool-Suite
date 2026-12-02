"""
Views and app (mcnpviz.views, mcnpviz.app): masks, frames, legends, overlays, export.
"""
import base64
import json
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from mcnpviz import app as viewer, scene, testing, views  # noqa: E402

DECK = """box with a rod
1 1 -2.0  -1        imp:n=1
2 0       -2 1      imp:n=1
3 0        2        imp:n=0

1 RCC 0 0 -1  0 0 2  0.5
2 RPP -2 2 -2 2 -2 2

m1 6000.80c 1
"""


@pytest.fixture()
def files(tmp_path):
    rng = np.random.default_rng(0)
    ex = ey = ez = np.linspace(-2, 2, 9)
    nt, ne = 3, 2
    mean = rng.random((nt + 1, ne + 1, 8, 8, 8)) + 0.01
    err = np.full_like(mean, 0.05)
    err[..., :4] = 0.5                                     # x < 0 half: poor statistics
    mean[0] = 0.0                                          # first time bin: no score
    err[0] = 0.0
    rt = testing.write_runtape(tmp_path / "case.ir.h5", [dict(
        id=14, geometry="xyz", edges=(ex, ey, ez), energy=[0, 1, 20], time=[-1e36, 1, 2, 3],
        mean=mean, rel_err=err)])
    deck = tmp_path / "case.i"
    deck.write_text(DECK)
    nodes, tets, _ = testing.box_tets((-2, -2, -2), (2, 2, 2), (4, 4, 4))
    left = nodes[tets].mean(1)[:, 0] < 0
    cells = []
    for name, sel, mat in (("left", left, 1), ("right", ~left, 2)):
        used, local = np.unique(tets[sel], return_inverse=True)
        m = int(sel.sum())
        cells.append(dict(name=name, part=name, cell_id=10 + mat, material=mat, density=1.0,
                          nodes=nodes[used], blocks=[(6, local.reshape(-1, 4))],
                          edits={"edit_14_particle_1": (np.full(m, float(mat)), np.full(m, 0.01),
                                                        {})}))
    um = testing.write_eeout(tmp_path / "case.eeout.h5", cells)
    hist = {1: [dict(kind="source", x=0, y=0, z=0, particle=1, energy=2.0),
                dict(kind="collision", x=1, y=0, z=0, particle=1, energy=1.0),
                dict(kind="termination", x=1.5, y=1, z=0, particle=1, energy=0.5),
                dict(kind="bank", x=1, y=0, z=0, particle=2, energy=3.0),
                dict(kind="termination", x=1, y=-1.5, z=1, particle=2, energy=3.0)]}
    pt = testing.write_ptrac(tmp_path / "case.ip.h5", hist)
    return {"rt": str(rt), "deck": str(deck), "um": str(um), "pt": str(pt), "mean": mean,
            "err": err}


def _bytes(p, frame=0):
    return np.frombuffer(base64.b64decode(p["frames"][frame]), np.uint8)


def test_open_view_by_content(files):
    assert isinstance(views.open_view(files["rt"]), views.FmeshView)
    assert isinstance(views.open_view(files["um"]), views.UMView)
    assert isinstance(views.open_view(files["pt"]), views.PtracView)
    assert isinstance(views.open_view(None, files["deck"]), views.CSGView)
    with pytest.raises(ValueError):
        views.open_view(files["deck"])                     # a deck is not an HDF5 result


def test_fmesh_frames_mask_and_range(files):
    v = views.open_view(files["rt"], files["deck"])
    labels, play, default = v.frame_info(14)
    assert labels[-1] == "total" and play == [0, 1, 2] and default == 3
    r = v.compute((0, 0, 1), 1.0, [], {"item": 14, "threshold": 0.1, "energy": 0})
    vol = r["payloads"]["vol"]
    assert r["mode"] == "client" and vol["kind"] == "cells" and len(vol["frames"]) == 4
    b0, b3 = _bytes(vol, 0), _bytes(vol, 3)               # one byte per voxel
    assert b0.size == 512 and (b0 == 254).all()            # no score: grey everywhere
    assert abs((b3 == 254).mean() - 0.5) < 1e-9            # x < 0 half: above 10 %
    assert r["colorbar"]["masked"].startswith("rel. error > 0.1")
    # frame 0: everything grey -> the grey hull is the whole box, nothing opaque
    assert scene.cells_select(vol, 0, "opaque")[0].size == 0
    assert scene.cells_select(vol, 0, "grey")[0].size == 6 * 64
    # frame 3: the coloured 4x8x8 half is opaque on all its sides, including the side it
    # shares with the grey half (seen through the grey); the grey half's hull is the rest
    assert scene.cells_select(vol, 3, "opaque")[0].size == 2 * (32 + 64 + 32)
    assert scene.cells_select(vol, 3, "grey")[0].size == 2 * (32 + 64 + 32) - 64
    assert r["payloads"]["grey"] == {"ref": "vol", "part": "grey", "uid": vol["uid"],
                                     "n": vol["n"]}
    # without a threshold nothing is greyed except zero scores
    r2 = v.compute((0, 0, 1), 1.0, [], {"item": 14, "threshold": None, "energy": 0})
    assert (_bytes(r2["payloads"]["vol"], 3) != 254).all()
    # the overlay is there: translucent cell surfaces and outlines of the cut
    r3 = v.compute((0, 0, 1), 0.5, [], {"item": 14, "threshold": 0.1})
    assert r3["payloads"]["geo"]["n"] > 0 and r3["payloads"]["outline"]["n"] > 0


def test_results_scaled_for_a_host(files):
    """A host's normalisation (e.g. per second at a power): values × factor, its unit."""
    for path in (files["rt"], files["um"]):
        v = views.open_view(path)
        item = v.default_item()
        before = np.array(v.setup(item)["values"], float)
        v.set_scale(2.5e3, "1/cm²/s at 3 GW")
        s = v.setup(item)
        assert np.allclose(s["values"], before * 2.5e3)
        assert "1/cm²/s at 3 GW" in s["quantity"]
        v.set_scale()                                       # MCNP's own back
        assert np.allclose(v.setup(item)["values"], before)


def test_fmesh_large_payloads_go_frame_by_frame(files, monkeypatch):
    monkeypatch.setattr(views, "FRAME_BUDGET", 10)
    v = views.open_view(files["rt"])
    r = v.compute((0, 0, 1), 1.0, [], {"item": 14}, frame=1)
    assert r["mode"] == "server" and len(r["payloads"]["vol"]["frames"]) == 1
    r = v.compute((0, 0, 1), 1.0, [], {"item": 14}, frame=1, all_frames=True)
    assert r["mode"] == "client" and len(r["payloads"]["vol"]["frames"]) == 4


def test_fog_volume(files):
    v = views.open_view(files["rt"])
    r = v.compute((0, 0, 1), 0.5, [], {"item": 14, "threshold": 0.1, "draw": "volume",
                                       "fog": 2.0, "cmap": "Viridis"})
    fog = r["payloads"]["fog"]
    assert fog["kind"] == "volume" and len(fog["frames"]) == 4
    assert fog["planes"] == [[0.0, 0.0, 1.0, fog["planes"][0][3]]] and abs(fog["planes"][0][3]) < 1e-9
    assert r["payloads"]["vol"]["n"] == 0                   # no cell faces in this mode
    lut = np.array(fog["lut"]).reshape(256, 4)
    assert (lut[254:, 3] == 0).all() and lut[253, 3] > lut[0, 3] > 0
    m = np.frombuffer(base64.b64decode(v.fog_map(14)["map"]), np.int32)
    assert m.size == int(np.prod(fog["image"]["dimensions"])) and (m >= 0).all()
    assert "not drawn" in r["colorbar"]["masked"]
    # the grid point -> voxel map agrees with locate()
    from mcnpviz.cells import grid_points
    dims, origin, spacing, uid, mm = v.fog(14)
    P = grid_points(dims, origin, spacing)
    c = v.cells(14)
    for i in np.random.default_rng(1).choice(P.shape[0], 50, replace=False):
        assert c.flat(*c.locate(P[i])) == m[i]


def test_colour_scales():
    from mcnpviz.colors import CMAPS, DEFAULT_CMAP, Colormap
    assert DEFAULT_CMAP == "Rainbow"
    for name in CMAPS:
        cm = Colormap(1e-3, 1.0, True, name=name)
        assert cm.table.shape == (256, 3) and tuple(cm.table[254]) == tuple(cm.table[255])
    lo, hi = Colormap(1, 2, False).table[[0, 253]]
    assert lo[2] > lo[0] and hi[0] > hi[2]                  # Rainbow: blue -> red


def test_um_cells_hide_and_probe(files):
    v = views.open_view(files["um"], files["deck"])
    r = v.compute((0, 0, 1), 1.0, [], {"item": 14, "threshold": 0.1})
    n_all = r["payloads"]["vol"]["n"]
    r = v.compute((0, 0, 1), 1.0, ["um:0"], {"item": 14, "threshold": 0.1})
    assert 0 < r["payloads"]["vol"]["n"] < n_all
    lines = v.probe((1.0, 0.3, 0.2), None, None, {"item": 14}, 0)
    assert any("right" in t for t in lines) and any("value 2" in t for t in lines)
    assert any("cell 2 (void)" in t for t in lines)       # the CSG cell there


def test_um_file_as_reference_geometry(files):
    v = views.open_view(files["rt"], files["um"])          # FMESH over a UM model
    r = v.compute((0, 1, 0), 0.5, [], {"item": 14})
    assert r["payloads"]["geo"]["n"] > 0 and r["payloads"]["outline"]["n"] > 0
    assert "left" in v.geometry_probe((-1.0, 0.1, 0.1))
    # the surfaces are the box (outside) and the x = 0 interface, both sides kept: their
    # cut by y = 0.1 is the rectangle outline plus the interface line, each counted right
    geo = v.geo
    assert geo.F.min() >= 0 and geo.F.max() < geo.V.shape[0]
    seg, own = geo.outlines(np.array([0.0, 1.0, 0.0]), 0.1)
    length = np.linalg.norm(seg[:, 1] - seg[:, 0], axis=1)
    # box outline 2 * (4 + 4) = 16, interface line 4 twice (one per cell)
    assert abs(length.sum() - (16 + 2 * 4)) < 1e-9


def test_ptrac_legend_and_cut(files):
    v = views.open_view(files["pt"], files["deck"])
    r = v.compute((0, 0, 1), 1.0, [], {"histories": 10})
    assert r["payloads"]["tracks"]["n"] == 3               # 2 neutron + 1 photon segments
    r = v.compute((0, 0, 1), 1.0, ["pt:2"], {"histories": 10})
    assert r["payloads"]["tracks"]["n"] == 2
    r = v.compute((0, 0, 1), 1.0, [], {"histories": 10, "color_by": "energy"})
    assert r["colorbar"] is not None


def test_csg_view_hides_void_first(files):
    v = views.open_view(None, files["deck"])
    assert v.initial_hidden == ["geo:2"]
    r = v.compute((0, 1, 0), 0.5, v.initial_hidden, {})
    assert r["payloads"]["cells"]["n"] > 0 and r["payloads"]["caps"]["n"] > 0


def test_legend_toggle_rules():
    members = {"groups": {"geo:0": ["geo:1", "geo:2"]}, "sections": {"geo": ["geo:1", "geo:2",
                                                                            "geo:3"]}}
    t = "mv-item"
    assert scene.toggle_hidden({"action": "toggle", "type": t, "index": "geo:1"}, [], members, t) \
        == {"geo:1"}
    iso = scene.toggle_hidden({"action": "isolate", "type": t, "index": "geo:3"}, [], members, t)
    assert iso == {"geo:1", "geo:2"}
    back = scene.toggle_hidden({"action": "isolate", "type": t, "index": "geo:3"}, iso, members, t)
    assert back == set()
    grp = scene.toggle_hidden({"action": "toggle", "type": "mv-group", "index": "geo:0"}, [],
                              members, t)
    assert grp == {"geo:1", "geo:2"}


def test_app_builds_and_exports(files, tmp_path):
    app = viewer.build_app(files["rt"], files["deck"])
    ids = []

    def walk(c):
        cid = getattr(c, "id", None)
        if cid is not None:
            ids.append(json.dumps(cid, sort_keys=True))
        kids = getattr(c, "children", None)
        for k in (kids if isinstance(kids, list) else [kids] if kids is not None else []):
            if hasattr(k, "to_plotly_json"):
                walk(k)
    walk(app.layout)
    assert len(ids) == len(set(ids))                       # no duplicate ids
    v = views.open_view(files["rt"], files["deck"])
    page, name = viewer.export_html(v, (0, 0, 1), 0.5, [], {"item": 14, "threshold": 0.1})
    assert name == "case.ir_view.html"
    spec = json.loads(page[page.index("var spec = window.__mvSpec = ") + 29:
                           page.index("var V = window.dash_vtk")].strip().rstrip(";"))
    assert spec["frames"] == [0, 1, 2] and spec["frame_index"] == 3
    assert "axes" in spec["frame"]                         # the cube-axes box survives
    vol = [L for L in spec["layers"] if L["key"] == "vol"][0]
    assert len(vol["payload"]["frames"]) == 4
    page, _ = viewer.export_html(v, (0, 0, 1), 0.5, [], {"item": 14, "draw": "volume"})
    spec = json.loads(page[page.index("var spec = window.__mvSpec = ") + 29:
                           page.index("var V = window.dash_vtk")].strip().rstrip(";"))
    fog = [L for L in spec["layers"] if L["key"] == "fog"][0]
    assert fog["kind"] == "volume" and "map" in fog["payload"]          # self-contained
    assert viewer.main(["--deck", files["deck"], "--html", str(tmp_path / "g.html")]) == 0
    assert (tmp_path / "g.html").stat().st_size > 1e5


def test_ptrac_tracks_grow_with_time(tmp_path):
    """The player steps through the events' times; each segment carries its start / end time
    (sorted by end) and the browser shows the ones flown by then, cut where in flight."""
    hist = {1: [dict(kind="source", x=0, y=0, z=0, particle=1, energy=2.0, time=0.0),
                dict(kind="collision", x=1, y=0, z=0, particle=1, energy=1.0, time=1.0),
                dict(kind="termination", x=3, y=0, z=0, particle=1, energy=0.5, time=3.0),
                dict(kind="bank", x=1, y=0, z=0, particle=2, energy=3.0, time=1.0),
                dict(kind="termination", x=1, y=2, z=0, particle=2, energy=3.0, time=1.5)]}
    v = views.open_view(testing.write_ptrac(tmp_path / "t.ip.h5", hist))
    labels, play, default = v.frame_info(None)
    assert labels[-1] == "all" and default == len(labels) - 1 == play[-1]
    assert len(labels) == views.TIME_FRAMES and labels[-2] == "≤ 3 sh"
    rv = v.compute((0, 0, 1), 1.0, [], {"histories": 10})["payloads"]["tracks"]["reveal"]
    t0 = np.frombuffer(base64.b64decode(rv["t0"]), np.float32)
    t1 = np.frombuffer(base64.b64decode(rv["t1"]), np.float32)
    assert t1.tolist() == [1.0, 1.5, 3.0] and t0.tolist() == [0.0, 1.0, 1.0]
    assert rv["times"][-1] is None
    # cut in half by x <= 2: the last neutron segment ends at t = 2
    rv = v.compute((1, 0, 0), 2 / 3, [], {"histories": 10})["payloads"]["tracks"]["reveal"]
    t1 = np.frombuffer(base64.b64decode(rv["t1"]), np.float32)
    assert sorted(t1.tolist()) == [1.0, 1.5, 2.0]
    # no times in the file: no player
    flat = {1: [dict(kind="source", x=0, y=0, z=0, particle=1, energy=2.0),
                dict(kind="termination", x=1, y=0, z=0, particle=1, energy=1.0)]}
    assert views.open_view(testing.write_ptrac(tmp_path / "f.ip.h5", flat)).frame_info(None) \
        == ([], [], 0)
