"""Materials › New material (nuclides from the chart of nuclides, decayed) and the Source
tab's decay source using it: spread over a cell or condensed to a point."""
import re


def _click_chart_centre(app):
    """The square at the middle of the chart's view (Z = and N = put the nuclide there)."""
    app.page.locator("#nm-chart").scroll_into_view_if_needed()
    b = app.box("#nm-chart .nsewdrag")
    app.page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    app.wait_idle()


def _snap(app, Z, N):
    for id, v in (("nm-z", Z), ("nm-n", N)):
        f = app.page.locator(f"#{id}")
        f.fill(str(v))
        f.press("Enter")
        app.wait_idle()


def _fill(app, id, v):
    f = app.page.locator(f"#{id}")
    f.fill(str(v))
    f.press("Enter")
    app.wait_idle()


def test_new_material_from_the_chart(app):
    app.tab("Materials")
    app.page.locator("#nm-new").click()
    app.wait_idle()
    assert app.visible("#nm-editor")
    # Z = snaps the view (N follows the valley of stability), and names show when zoomed in
    lay = app.prop("nm-chart", "figure")["layout"]
    # the chart stops at N 177 and Z 118 (Og: past roentgenium, nuclides without decay data)
    assert (lay["xaxis"]["maxallowed"], lay["yaxis"]["maxallowed"]) == (177.5, 118.5)
    assert lay["xaxis"]["minallowed"] == lay["yaxis"]["minallowed"] == -0.5
    assert [r["nuclide"] for r in app.prop("nm-parts", "data")] == [""]   # the row to type in
    _fill(app, "nm-z", 27)
    lay = app.prop("nm-chart", "figure")["layout"]
    x0, x1 = lay["xaxis"]["range"]
    assert x1 - x0 < 32 and x0 < 32 < x1
    assert app.prop("nm-chart", "figure")["data"][0].get("texttemplate")
    _snap(app, 27, 33)
    _click_chart_centre(app)
    assert [r["nuclide"] for r in app.prop("nm-parts", "data")] == ["Co-60", ""]
    _snap(app, 26, 30)
    _click_chart_centre(app)
    rows = app.prop("nm-parts", "data")
    assert [r["nuclide"] for r in rows] == ["Co-60", "Fe-56", ""]
    assert rows[0]["hl"].endswith(" y") and rows[1]["hl"] == "stable"
    # or typed in the empty last row (an isomer: not on the chart); a new empty row follows
    c = app.page.locator('#nm-parts td[data-dash-column="nuclide"]').nth(2)
    c.dblclick()
    app.page.keyboard.type("Tc-99m")
    app.page.keyboard.press("Enter")
    app.wait_idle()
    rows = app.prop("nm-parts", "data")
    assert [r["nuclide"] for r in rows] == ["Co-60", "Fe-56", "Tc-99m", ""]
    assert rows[2]["hl"].endswith(" h")
    app.page.locator('#nm-parts td.dash-delete-cell').nth(2).click()      # (✕: gone again)
    app.wait_idle()
    assert [r["nuclide"] for r in app.prop("nm-parts", "data")] == ["Co-60", "Fe-56", ""]
    # both outlined on the chart
    assert len(app.prop("nm-chart", "figure")["layout"]["shapes"]) == 2
    # the colour schemes
    app.radio("nm-scheme", "half-life")
    assert app.prop("nm-chart", "figure")["data"][0]["colorscale"] == "Viridis"
    app.radio("nm-scheme", "decay mode")
    # fractions: Fe-56 needs one
    assert app.prop("nm-create", "disabled")
    c = app.page.locator('#nm-parts td[data-dash-column="f"]').nth(1)
    c.dblclick()
    app.page.keyboard.press("Control+A")
    app.page.keyboard.type("4")
    app.page.keyboard.press("Enter")
    app.wait_idle()
    _fill(app, "nm-name", "slurry")                         # (no density: a cell's own)
    pre = app.page.locator("#nm-preview").inner_text()
    assert "Bq/g" in pre, pre
    assert "M?" in app.page.locator("#nm-card").inner_text()
    app.page.locator("#nm-create").click()
    app.wait_idle(600)
    assert not app.visible("#nm-editor")
    names = [r.get("name") for r in app.prop("lib-list", "data")]
    assert "slurry" in names
    assert not app.errors


def test_bateman_from_a_library_material(app):
    """A mass of a library material decayed in the Bateman tab, kept as a new material
    (the composition at At)."""
    if "slurry" not in [r.get("name") for r in app.prop("lib-list", "data") or []]:
        test_new_material_from_the_chart(app)
    app.tab("Bateman")
    app.radio("dk-mode", "Library material")
    assert app.visible("#dk-libmat-field") and not app.visible("#dk-cell-field")
    assert not app.visible("#dk-nuclides-box") and not app.visible("#dk-cell-info")
    # left-aligned, the mass beside the material, level with it
    lib, mass = app.box("#dk-libmat-field .Select, #dk-libmat"), app.box("#dk-mass")
    sec = app.box("#dk-section")
    assert lib["x"] - sec["x"] < 40 and mass["x"] > lib["x"] + lib["width"] - 2
    assert abs((mass["y"] + mass["height"] / 2) - (lib["y"] + lib["height"] / 2)) < 4
    assert not app.page.locator("#dk-mass").evaluate("e => e.readOnly")
    opts = app.prop("dk-libmat", "options")
    ours = [o for o in opts if o["label"].startswith("slurry ")]
    assert ours and not ours[0]["disabled"] and "Bq/g" in ours[0]["label"]
    water = [o for o in opts if o["label"].lower().startswith("water")]
    assert water and all(o["disabled"] for o in water)          # greyed: not radioactive
    assert opts.index(ours[0]) < opts.index(water[0])          # the active ones first
    app.pick("dk-libmat", "slurry")
    assert "Bq/g" in app.page.locator("#dk-mat-info").inner_text()
    # a mass of it (typed)
    _fill(app, "dk-mass", "2")
    app.wait_idle(600)
    assert "slurry, 2 g" in app.page.locator("#bt-status").inner_text()
    # Nuclides: the mass is worked out (and can't be typed); back here it's what was typed
    app.radio("dk-mode", "Nuclides")
    assert app.page.locator("#dk-mass").evaluate("e => e.readOnly")
    app.radio("dk-mode", "Library material")
    assert app.page.locator("#dk-mass").input_value() == "2"
    # the time boxes and their units sit level
    a, u, b = app.box("#bt-end"), app.box("#bt-end-unit"), app.box("#bt-at")
    mid = lambda x: x["y"] + x["height"] / 2                 # noqa: E731
    assert abs(mid(a) - mid(u)) < 0.6 and abs(mid(a) - mid(b)) < 0.6, (a, u, b)
    # kept as a material: the slurry 5.27 y on (half its Co-60 is Ni-60 now)
    _fill(app, "bt-at", "5.2714")
    _fill(app, "bt-name", "slurry aged")
    app.page.locator("#bt-to-mat").click()
    app.wait_idle(600)
    assert "Added 'slurry aged' to the material library" in \
        app.page.locator("#bt-msg").inner_text()
    app.tab("Materials")
    assert "slurry aged" in [r.get("name") for r in app.prop("lib-list", "data")]
    assert not app.errors
