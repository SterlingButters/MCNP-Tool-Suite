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


def test_new_material_from_the_chart_decayed(app):
    app.tab("Materials")
    app.page.locator("#nm-new").click()
    app.wait_idle()
    assert app.visible("#nm-editor")
    # Z = snaps the view (N follows the valley of stability), and names show when zoomed in
    lay = app.prop("nm-chart", "figure")["layout"]
    # the chart stops at N 177 and Z 118 (Og: past fermium, nuclides without decay data)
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
    _fill(app, "nm-name", "slurry 10days")                 # (no density: a cell's own)
    _fill(app, "nm-age", "10")
    pre = app.page.locator("#nm-preview").inner_text()
    assert "after 10 d" in pre and "Bq/g" in pre, pre
    assert "M?" in app.page.locator("#nm-card").inner_text()
    app.page.locator("#nm-create").click()
    app.wait_idle(600)
    assert not app.visible("#nm-editor")
    names = [r.get("name") for r in app.prop("lib-list", "data")]
    assert "slurry 10days" in names
    assert not app.errors


def test_decay_source_from_a_library_material(app):
    if "slurry 10days" not in [r.get("name") for r in app.prop("lib-list", "data") or []]:
        test_new_material_from_the_chart_decayed(app)
    app.tab("Source")
    app.radio("dk-mode", "Library material")
    assert app.visible("#dk-libmat-field") and not app.visible("#dk-cell-field")
    assert not app.visible("#dk-nuclides-box") and not app.visible("#dk-cell-info")
    # left-aligned, the mass beside the material, level with it; WGT above everything
    lib, mass = app.box("#dk-libmat-field .Select, #dk-libmat"), app.box("#dk-mass")
    sec = app.box("#dk-section")
    assert lib["x"] - sec["x"] < 40 and mass["x"] > lib["x"] + lib["width"] - 2
    assert abs((mass["y"] + mass["height"] / 2) - (lib["y"] + lib["height"] / 2)) < 4
    assert app.box("#dk-wgt")["y"] < app.box("#dk-mode")["y"]
    assert not app.page.locator("#dk-mass").evaluate("e => e.readOnly")
    opts = app.prop("dk-libmat", "options")
    ours = [o for o in opts if o["label"].startswith("slurry 10days")]
    assert ours and not ours[0]["disabled"] and "Bq/g" in ours[0]["label"]
    water = [o for o in opts if o["label"].lower().startswith("water")]
    assert water and all(o["disabled"] for o in water)          # greyed: not radioactive
    assert opts.index(ours[0]) < opts.index(water[0])          # the active ones first
    app.pick("dk-libmat", "slurry 10days")
    assert "Bq/g" in app.page.locator("#dk-mat-info").inner_text()
    # a mass of it (typed)
    _fill(app, "dk-mass", "2")
    app.wait_idle(600)
    summary = app.page.locator("#dk-summary").inner_text()
    assert "slurry 10days, 2 g" in summary, summary
    # Nuclides: the mass is worked out (and can't be typed); back here it's what was typed
    app.radio("dk-mode", "Nuclides")
    assert app.page.locator("#dk-mass").evaluate("e => e.readOnly")
    app.radio("dk-mode", "Library material")
    assert app.page.locator("#dk-mass").input_value() == "2"
    # the age and line-cut boxes sit level
    a, u, c = app.box("#dk-age"), app.box("#dk-age-unit"), app.box("#dk-cut")
    mid = lambda b: b["y"] + b["height"] / 2                 # noqa: E731
    assert abs(mid(a) - mid(u)) < 0.6 and abs(mid(a) - mid(c)) < 0.6 and abs(a["height"] - u["height"]) < 0.6, (a, u, c)
    app.page.locator("#dk-wgt label").first.click()
    app.wait_idle(600)
    app.page.locator("#dk-write").click()
    app.page.wait_for_timeout(500)
    app.wait_idle()
    app.settle_editor()
    text = app.editor_text()
    sdef = re.search(r"^SDEF\b.*$", text, re.M | re.I).group(0)
    assert "PAR=" in sdef and "ERG=" in sdef and "WGT=" in sdef, sdef
    assert "CEL" not in sdef and "decay source (written by the MCNP suite)" in text
    assert not app.errors
