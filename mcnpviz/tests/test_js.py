"""
The browser code (scene.STATE_LIB_JS) run under Node.js against payloads from the views,
compared with the Python twin (scene.cells_select).  Skipped when node is not installed.
"""
import base64
import json
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from mcnpviz import scene, testing, views  # noqa: E402

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node.js not installed")

RUN = """
globalThis.window = globalThis;
if (typeof atob === "undefined") {
  globalThis.atob = function (s) { return Buffer.from(s, "base64").toString("binary"); };
}
eval(require("fs").readFileSync(process.argv[2], "utf8"));
var all = JSON.parse(require("fs").readFileSync(process.argv[3], "utf8"));
var out = {};
["vol", "grey", "fog"].forEach(function (k) {
  out[k] = [];
  for (var f = 0; f < 4; f++) {
    var st = window.__mv.state(all, k, f, all.__fogmap);
    if (!st) { out[k].push(null); continue; }
    if (st.mesh) {
      var P = st.mesh.polys, n = 0, i = 0;
      while (i < P.length) { n++; i += P[i] + 1; }
      out[k].push({n: n, rgb: Array.from(st.field.values.slice(0, 30))});
    } else {
      var v = st.field.values, on = 0;
      for (var j = 3; j < v.length; j += 4) { if (v[j] > 0) { on++; } }
      out[k].push({points: v.length / 4, opaque: on});
    }
  }
});
console.log(JSON.stringify(out));
"""


def _run(tmp_path, payloads):
    lib = tmp_path / "lib.js"
    lib.write_text(scene.STATE_LIB_JS)
    run = tmp_path / "run.js"
    run.write_text(RUN)
    data = tmp_path / "payloads.json"
    data.write_text(json.dumps(payloads))
    res = subprocess.run([NODE, str(run), str(lib), str(data)], capture_output=True, text=True,
                         timeout=60)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def test_browser_code_matches_python(tmp_path):
    rng = np.random.default_rng(3)
    e = np.linspace(-1, 1, 7)
    mean = rng.random((4, 1, 6, 6, 6)) + 0.1
    err = rng.random((4, 1, 6, 6, 6)) * 0.2               # a patchy mask, different per frame
    path = testing.write_runtape(tmp_path / "r.h5", [dict(
        id=4, geometry="xyz", edges=(e, e, e), energy=[0, 20], time=[-1e36, 1, 2, 3, 4],
        mean=mean, rel_err=err)])
    v = views.open_view(str(path))
    r = v.compute((1, 1, 0.5), 0.6, [], {"item": 4, "threshold": 0.1})
    pl = r["payloads"]
    out = _run(tmp_path, {"vol": pl["vol"], "grey": pl["grey"]})
    lut = np.array(pl["vol"]["lut"]).reshape(-1, 3)
    for f in range(4):
        idx, code = scene.cells_select(pl["vol"], f, "opaque")
        gidx, _ = scene.cells_select(pl["vol"], f, "grey")
        assert out["vol"][f]["n"] == max(idx.size, 1)
        assert out["grey"][f]["n"] == max(gidx.size, 1)
        assert idx.size > 0 and gidx.size > 0
        np.testing.assert_array_equal(np.array(out["vol"][f]["rgb"]).reshape(-1, 3),
                                      lut[code[:10]])
    # fog: points beyond the plane and masked cells are transparent
    r = v.compute((1, 1, 0.5), 0.6, [], {"item": 4, "threshold": 0.1, "draw": "volume"})
    fog = r["payloads"]["fog"]
    out = _run(tmp_path, {"fog": fog, "__fogmap": v.fog_map(4)})
    from mcnpviz.cells import grid_points
    dims, origin, spacing, uid, m = v.fog(4)
    P = grid_points(dims, origin, spacing)
    # cut planes ("planes"; older payloads had one "plane"): a point is kept on the
    # inner side of every one
    planes = fog.get("planes") or ([fog["plane"]] if fog.get("plane") else [])
    assert planes
    kept = np.ones(P.shape[0], bool)
    for pl in planes:
        kept &= P @ np.array(pl[:3]) - pl[3] <= 0
    for f in range(4):
        code = np.frombuffer(base64.b64decode(fog["frames"][f]), np.uint8)
        alpha = np.array(fog["lut"]).reshape(256, 4)[code[m], 3]
        expect = int(((alpha > 0) & kept & (m >= 0)).sum())
        assert out["fog"][f]["points"] == P.shape[0] and out["fog"][f]["opaque"] == expect


GROW = """
globalThis.window = globalThis;
if (typeof atob === "undefined") {
  globalThis.atob = function (s) { return Buffer.from(s, "base64").toString("binary"); };
}
eval(require("fs").readFileSync(process.argv[2], "utf8"));
var all = JSON.parse(require("fs").readFileSync(process.argv[3], "utf8"));
var out = [];
for (var f = 0; f < all.tracks.reveal.times.length; f++) {
  var st = window.__mv.state(all, "tracks", f);
  out.push({lines: Array.from(st.mesh.lines), points: Array.from(st.mesh.points),
            rgb: Array.from(st.field.values)});
}
console.log(JSON.stringify(out));
"""


def test_tracks_grow_with_time(tmp_path):
    # two segments: 0 -> 1 (t 0 … 1, red), 1 -> 2 (t 1 … 3, green), along x
    p = scene.payload(np.array([[0., 0, 0], [1, 0, 0], [2, 0, 0]]), [np.array([[0, 1], [1, 2]])],
                      "lines", colors=np.array([[255, 0, 0], [0, 255, 0]]))
    p["reveal"] = {"t0": scene.b64_f32([0, 1]), "t1": scene.b64_f32([1, 3]),
                   "times": [0.5, 2.0, None]}
    lib, run, data = tmp_path / "lib.js", tmp_path / "grow.js", tmp_path / "p.json"
    lib.write_text(scene.STATE_LIB_JS)
    run.write_text(GROW)
    data.write_text(json.dumps({"tracks": p}))
    res = subprocess.run([NODE, str(run), str(lib), str(data)], capture_output=True, text=True,
                         timeout=60)
    assert res.returncode == 0, res.stderr
    f0, f1, f2 = json.loads(res.stdout)
    assert f0["lines"] == [2, 0, 3] and f0["points"][9:12] == [0.5, 0, 0]       # in flight
    assert f0["rgb"] == [255, 0, 0]
    assert f1["lines"] == [2, 0, 1, 2, 1, 3] and f1["points"][9:12] == [1.5, 0, 0]
    assert f2["lines"] == [2, 0, 1, 2, 1, 2] and f2["rgb"] == [255, 0, 0, 0, 255, 0]
