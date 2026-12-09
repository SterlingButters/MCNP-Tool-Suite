"""The plotter: a deck of more solids than can be built quickly (lattices of pins) is ray
traced at once, edits redraw it, and the Slices view cuts the deck at the cut planes
(one panel per plane, overlaps shown, a click names the cell, a zoom slices again)."""
import time

CORE = """Pins in a core
1 0 -1 -2 3 fill=9 imp:n=1 $ core
2 0 1:2:-3 imp:n=0
20  1 -10.4  -20      u=7 imp:n=1 $ fuel
21  2 -6.5   20 -21   u=7 imp:n=1 $ clad
22  3 -1.0   21       u=7 imp:n=1 $ water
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

m1 92235 0.05 92238 0.95 8016 2 $ fuel
m2 40000 1 $ zircaloy
m3 1001 2 8016 1 $ water
nps 100
"""

OVERLAP = """Two spheres that overlap
1 1 -1.0 -1 imp:n=1
2 2 -2.0 -2 imp:n=1
3 0 1 2 -3 imp:n=1
4 0 3 imp:n=0

1 sph -2 0 0 4
2 sph 2 0 0 4
3 so 20

m1 1001 2 8016 1
m2 6000 1
nps 10
"""


def _until(app, pred, timeout=90, what=""):
    end = time.time() + timeout
    while time.time() < end:
        app.wait_idle(300, 60000)
        if pred():
            return
        app.page.wait_for_timeout(500)
    raise AssertionError(f"timed out waiting for {what}: {app.page.locator('#geo-view-msg').inner_text()}")


def test_big_lattice_is_ray_traced_and_edits_redraw(app):
    app.radio("geo-render", "Solids")
    t = time.time()
    app.set_editor(CORE)
    _until(app, lambda: (app.prop("geo-view-key", "data") or "").startswith("ray:"), 60,
           "the ray-traced view")
    assert time.time() - t < 45                    # as solids: minutes (15,243 of them)
    msg = app.page.locator("#geo-view-msg").inner_text()
    assert "ray traced" in msg and "solids" in msg, msg
    assert app.prop("geo-render", "value") == "ray"
    key = app.prop("geo-view-key", "data")
    app.set_editor(CORE.replace("20 cz 0.41", "20 cz 0.39"))   # a hand edit: drawn again
    _until(app, lambda: (app.prop("geo-view-key", "data") or key) != key, 60, "the redraw")


def test_slices_at_the_cut_planes(app):
    app.set_editor(CORE)
    app.radio("geo-render", "Slices")
    _until(app, lambda: (app.prop("geo-view-key", "data") or "").startswith("slice:"), 60,
           "the slices")
    # plane 1 (z) moved into the box: one panel, the core's disc, coloured by material
    _until(app, lambda: any(t.get("type") == "heatmap" for t in
                            (app.prop("geo-slices", "figure") or {}).get("data", [])), 30,
           "the slice figure")
    assert app.prop("geo-planes", "data")[0]["f"] == 0.5
    assert app.visible("#geo-slices") and not app.visible("#src-grp")
    fig = app.prop("geo-slices", "figure")
    maps = [t for t in fig["data"] if t.get("type") == "heatmap" and t.get("hoverinfo") != "skip"]
    assert len(maps) == 1 and maps[0]["xaxis"] == "x"
    names = [t["name"] for t in fig["data"] if t.get("type") == "scatter"]
    assert names == ["fuel", "zircaloy", "water"], names           # (their $ comments)
    assert "z = 0 cm" in app.prop("geo-cut-eq", "children")          # (the drawer is shut)
    # a click names the cell and where it sits in the lattice
    box = app.page.locator("#geo-slices .nsewdrag").first.bounding_box()
    app.page.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
    app.wait_idle(500)
    title = app.page.locator("#geo-title").inner_text()
    assert "cell 2" in title and " in 30[" in title, title
    # a second plane: a second panel (x = 0: y across, z up)
    app.page.locator(".stage-drawer summary").click()
    app.page.locator("#geo-p2-lock").click()
    _until(app, lambda: len([t for t in (app.prop("geo-slices", "figure") or {})["data"]
                             if t.get("type") == "heatmap" and t.get("hoverinfo") != "skip"])
           == 2, 30, "two panels")
    lay = app.prop("geo-slices", "figure")["layout"]
    assert lay["xaxis2"]["title"]["text"] == "y (cm)" and lay["yaxis2"]["title"]["text"] == "z (cm)"
    # zoom panel 1 into a corner: sliced again over just that, at full resolution
    x0 = maps[0]["x"]
    box = app.page.locator("#geo-slices .nsewdrag").first.bounding_box()
    m = app.page.mouse
    m.move(box["x"] + box["width"] * 0.55, box["y"] + box["height"] * 0.40)
    m.down()
    m.move(box["x"] + box["width"] * 0.6, box["y"] + box["height"] * 0.45, steps=4)
    m.move(box["x"] + box["width"] * 0.68, box["y"] + box["height"] * 0.52, steps=6)
    m.up()
    _until(app, lambda: app.prop("geo-slices", "figure")["data"][0]["x"][0] > x0[0] + 10, 30,
           "the zoomed slice")
    zx = app.prop("geo-slices", "figure")["data"][0]["x"]
    assert zx[-1] - zx[0] < 0.3 * (x0[-1] - x0[0]) and len(zx) >= len(x0) * 0.5


def test_slices_show_overlaps(app):
    app.set_editor(OVERLAP)
    app.radio("geo-render", "Slices")
    _until(app, lambda: any(t.get("type") == "heatmap" for t in
                            (app.prop("geo-slices", "figure") or {}).get("data", [])), 60,
           "the slice figure")
    names = [t["name"] for t in app.prop("geo-slices", "figure")["data"]
             if t.get("type") == "scatter"]
    assert "overlap" in names and "m1" in names and "m2" in names, names


ROT_JS = """(zoom) => {
  const c = [...document.querySelectorAll('#stage-model canvas')].find(c => c.offsetWidth);
  let v = null;
  for (let n = c; n && !v; n = n.parentElement) {
    const k = Object.keys(n).find(k => k.startsWith('__reactFiber$'));
    for (let f = k ? n[k] : null; f; f = f.return) {
      const s = f.stateNode; if (s && s.renderer && s.interactor) { v = s; break; } } }
  const cam = v.renderer.getActiveCamera();
  if (zoom) {                                   // framed, then zoomed in and panned 3 along x
    v.renderer.resetCamera(); cam.dolly(zoom);
    cam.setFocalPoint(...cam.getFocalPoint().map((x, i) => x + (i == 0 ? 3 : 0)));
    cam.setPosition(...cam.getPosition().map((x, i) => x + (i == 0 ? 3 : 0)));
    v.renderWindow.render(); }
  const r = c.getBoundingClientRect();
  return {dop: cam.getDirectionOfProjection(), fp: cam.getFocalPoint(),
          x: r.x + r.width / 2, y: r.y + r.height / 2,
          cor: v.interactor.getInteractorStyle().getCenterOfRotation()}; }"""


def test_rotation_slows_with_zoom_and_turns_about_the_screen_centre(app):
    """A drag turns the view less the closer the camera is (assets/plotter-rotate.js), and
    about the focal point after a pan, so what is looked at stays in view."""
    import math
    app.wait_idle()
    turned = {}
    for zoom in (1.0001, 10):
        s0 = app.page.evaluate(ROT_JS, zoom)
        app.page.mouse.move(s0["x"], s0["y"])
        app.page.mouse.down()
        app.page.mouse.move(s0["x"] + 60, s0["y"], steps=6)
        app.page.mouse.up()
        s1 = app.page.evaluate(ROT_JS, 0)
        dot = sum(a * b for a, b in zip(s0["dop"], s1["dop"]))
        turned[zoom] = math.degrees(math.acos(max(-1.0, min(1.0, dot))))
        assert all(abs(a - b) < 1e-6 for a, b in zip(s1["cor"], s0["fp"]))
    assert turned[1.0001] > 10 and turned[10] < turned[1.0001] / 5, turned
    assert not app.errors


def test_refresh_draws_the_deck_again(app):
    """↻ throws away what was built for the drawing and builds it again: the view is
    made anew though the deck hasn't changed."""
    app.radio("geo-render", "Solids")
    app.set_editor(OVERLAP)
    _until(app, lambda: (app.prop("geo-view-key", "data") or "").startswith("view:deck"), 60,
           "the deck drawn")
    key = app.prop("geo-deckgeo", "data")
    assert app.visible("#geo-refresh")
    app.page.locator("#geo-refresh").click()
    _until(app, lambda: (app.prop("geo-deckgeo", "data") or {}).get("at") != key.get("at"),
           60, "the deck drawn again")
    assert app.prop("geo-deckgeo", "data")["hash"] == key["hash"]
    app.radio("geo-show", "CAD")
    assert not app.visible("#geo-refresh")
    assert not app.errors
