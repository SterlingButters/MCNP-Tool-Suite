"""Geometry › Boundary conditions: the surfaces bounding the problem listed, two planes made
periodic, one specular, a refusal, and the editor's cards following."""

PIN = """pin cell
1 1 -10.4 -5 imp:n=1 $ fuel
2 2 -1.0 5 1 -2 3 -4 imp:n=1 $ water
3 0 -1:2:-3:4 imp:n=0

1 px -0.63 $ left
2 px 0.63
3 py -0.63
4 py 0.63
5 cz 0.41

m1 92235 1
m2 1001 2 8016 1
kcode 100 1 5 10
"""


def _pick(app, *surfaces):
    ids = [r["id"] for r in app.prop("bc-table", "data")]
    for s in surfaces:
        app.page.locator("#bc-table td.dash-select-cell input").nth(ids.index(s)).check(
            force=True)
    app.wait_idle()


def _boundary(app):
    return {r["id"]: r["boundary"] for r in app.prop("bc-table", "data")}


def test_boundary_conditions(app):
    app.set_editor(PIN)
    app.tab("Geometry")
    app.page.locator("#bc-section").scroll_into_view_if_needed()
    app.wait_idle()
    assert _boundary(app) == {1: "none", 2: "none", 3: "none", 4: "none"}   # not 5: inside
    assert app.prop("bc-per", "disabled")
    _pick(app, 1, 2)
    assert not app.prop("bc-per", "disabled")
    app.page.locator("#bc-per").click()
    app.settle_editor()
    text = app.editor_text()
    assert "1 -2 px -0.63 $ left" in text and "2 -1 px 0.63" in text, text
    app.wait_idle()
    b = _boundary(app)
    assert b[1] == "periodic with 2" and b[2] == "periodic with 1"
    assert app.prop("bc-table", "selected_rows") == [0, 1]           # kept by number
    # one of them specular: the pair is undone, its partner says so
    app.page.locator("#bc-table td.dash-select-cell input").nth(1).uncheck(force=True)
    app.wait_idle()
    app.page.locator("#bc-spec").click()
    app.settle_editor()
    text = app.editor_text()
    assert "*1 px -0.63" in text and "\n2 px 0.63" in text, text
    assert "no longer periodic" in app.page.locator("#bc-msg").inner_text()
    # a cylinder can't be periodic
    app.radio("bc-show", "All surfaces")
    app.page.locator("#bc-table td.dash-select-cell input").first.uncheck(force=True)
    _pick(app, 4, 5)
    app.page.locator("#bc-per").click()
    app.wait_idle()
    assert "must be planes" in app.page.locator("#bc-msg").inner_text()
    assert "4 py 0.63" in app.editor_text()


QUARTER = """quarter pin cell, mirrored
1 1 -10.4 -5 1 3 -7 imp:n=1 $ fuel
2 2 -1.0 5 1 -2 3 -4 -7 imp:n=1 $ water
3 0 -1:2:-3:4:7 imp:n=0

*1 px 0
2 px 0.63
*3 py 0
4 py 0.63
5 cz 0.41
7 pz 5

m1 92235 1
m2 1001 2 8016 1
kcode 100 1 5 10
"""


def test_boundaries_drawn_in_the_plotter(app, tmp_path):
    """A quarter pin cell with two mirror planes: the planes tinted, the model's mirror
    images drawn faint beyond them, the read-out naming them; the switch takes them off."""
    app.radio("geo-render", "Solids")
    app.set_editor(QUARTER)
    for _ in range(120):
        app.wait_idle()
        st = app.prop("geo-view-bcghost-mesh", "state")
        if st and st.get("mesh", {}).get("polys") and app.visible("#bc-overlay"):
            break
        app.page.wait_for_timeout(500)
    assert app.prop("geo-view-bcface-mesh", "state")["mesh"]["polys"]
    text = app.page.locator("#bc-overlay").inner_text()
    assert "mirror (*): 1, 3" in text and "beyond them" in text, text
    app.page.screenshot(path=str(tmp_path / "bc.png"))
    app.page.locator("#bc-grp label").first.click()                    # switched off
    app.wait_idle()
    assert not app.visible("#bc-overlay")
    assert not app.errors
