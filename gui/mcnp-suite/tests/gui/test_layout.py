"""The three panes, the rail, the splitters and the project drawer."""
import pytest

TABS = ["Geometry", "Materials", "Source", "Bateman", "Tallies", "Modifiers", "Responses", "Physics",
        "Deterministic Solve", "Variance Reduction", "Parameterization", "Reports", "Run",
        "Outputs"]
PANEL = {"Source": "Sources", "Responses": "Modifiers", "Variance Reduction": "VR",
         "Deterministic Solve": "Deterministic"}


def near(a, b, tol=3):
    return abs(a - b) <= tol


def test_three_panes(app):
    ws, ed, st, side, rail = (app.box(s) for s in
                              ("#workspace", ".editor-pane", ".stage", ".side", ".rail"))
    # the workspace fills the window
    assert near(ws["height"], 950) and near(ws["width"], 1600)
    # editor over plotter on the left, about half the height each
    assert near(ed["x"], 0) and near(st["x"], 0) and near(ed["width"], st["width"])
    assert near(ed["y"], 0) and st["y"] >= ed["y"] + ed["height"] - 1
    assert near(ed["height"], st["height"], 12)
    # the tab panel takes the right half, the rail the right edge
    assert near(side["x"], ed["x"] + ed["width"], 2)
    assert near(side["height"], 950) and near(rail["x"] + rail["width"], 1600)
    assert near(ed["width"], 800, 3)                     # half the window
    # no page scroll
    assert app.page.evaluate("() => [document.documentElement.scrollWidth, "
                             "document.documentElement.scrollHeight]") == [1600, 950]
    assert app.side_title() == "Tallies"


def test_fold_moves_plotter_right(app):
    before = app.box(".stage")
    app.tab("Tallies")                                # the open tab: folds
    assert "folded" in app.page.locator("#workspace").get_attribute("class")
    assert not app.visible(".side")
    ed, st, rail = app.box(".editor-pane"), app.box(".stage"), app.box(".rail")
    assert near(ed["height"], 950) and near(st["height"], 950)        # both full height
    assert st["x"] > ed["x"] + ed["width"] - 1                         # plotter on the right
    assert near(st["x"] + st["width"], rail["x"], 2)
    assert st["width"] > before["width"] * 0.9
    # the 3-D view follows its box
    app.page.wait_for_timeout(400)
    canvas = app.page.locator(".stage canvas").first
    if canvas.count():
        cb = canvas.bounding_box()
        assert cb["height"] > 0.6 * st["height"]
    app.tab("Tallies")                                # opens again
    assert "folded" not in app.page.locator("#workspace").get_attribute("class")
    assert app.visible(".side") and app.side_title() == "Tallies"
    assert near(app.box(".stage")["y"], before["y"]) and near(app.box(".stage")["x"], 0)


def test_other_tab_while_folded_opens_it(app):
    app.tab("Tallies")
    app.tab("Materials")
    assert app.visible(".side") and app.side_title() == "Materials"


@pytest.mark.parametrize("label", TABS)
def test_every_tab(app, label):
    if label == "Tallies":
        app.tab("Materials")              # Tallies is open at start; clicking it would fold
    app.tab(label)
    assert app.side_title() == label
    panel = PANEL.get(label, label)
    assert app.visible(f"#panel-{panel}")
    shown = app.page.locator(".side .panel:visible")
    assert shown.count() == 1, [e.get_attribute("id") for e in shown.all()]
    active = app.page.locator(".rail-btn.active")
    assert active.count() == 1 and active.get_attribute("data-label") == label
    # nothing in the panel sticks out sideways
    over = app.page.evaluate("""() => { const s = document.querySelector('.side');
        return s.scrollWidth - s.clientWidth; }""")
    assert over <= 1, f"{label}: the panel is {over}px wider than the pane"


def test_rail_names_on_hover(app):
    btn = app.page.locator('.rail-btn[data-label="Outputs"]')
    btn.hover()
    app.page.wait_for_timeout(300)
    tip = app.page.evaluate("""() => getComputedStyle(
        document.querySelector('.rail-btn[data-label="Outputs"]'), '::after').content""")
    assert "Outputs" in tip or "attr" in tip


def _drag(app, sel, dx, dy):
    b = app.box(sel)
    x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    app.page.mouse.move(x, y)
    app.page.mouse.down()
    app.page.mouse.move(x + dx / 2, y + dy / 2, steps=4)
    app.page.mouse.move(x + dx, y + dy, steps=4)
    app.page.mouse.up()
    app.page.wait_for_timeout(250)


def test_splitters(app):
    w0, h0 = app.box(".editor-pane")["width"], app.box(".editor-pane")["height"]
    _drag(app, "#v-splitter", -200, 0)
    assert near(app.box(".editor-pane")["width"], w0 - 200, 4)
    assert near(app.box(".side")["x"], app.box(".editor-pane")["width"], 3)
    _drag(app, "#h-splitter", 0, 150)
    assert near(app.box(".editor-pane")["height"], h0 + 150, 4)
    # limits: the plotter keeps 160 px, the right half 320 px
    _drag(app, "#h-splitter", 0, 2000)
    assert app.box(".stage")["height"] >= 159
    _drag(app, "#v-splitter", 2000, 0)
    assert app.box(".side")["width"] >= 319
    # remembered across a reload
    w1 = app.box(".editor-pane")["width"]
    app.page.reload()
    app.page.wait_for_selector(".cm-content")
    app.wait_idle()
    assert near(app.box(".editor-pane")["width"], w1, 3)
    # double-click: back to half
    for sel in ("#v-splitter", "#h-splitter"):
        b = app.box(sel)
        app.page.mouse.dblclick(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    app.page.wait_for_timeout(200)
    assert near(app.box(".editor-pane")["width"], w0, 3)
    assert near(app.box(".editor-pane")["height"], h0, 3)
    # keyboard
    app.page.locator("#v-splitter").focus()
    app.page.keyboard.press("ArrowLeft")
    assert near(app.box(".editor-pane")["width"], w0 - 24, 3)
    app.page.keyboard.press("Home")
    assert near(app.box(".editor-pane")["width"], w0, 3)


def test_splitter_while_folded(app):
    app.tab("Tallies")
    w0 = app.box(".editor-pane")["width"]
    _drag(app, "#v-splitter", -150, 0)
    assert near(app.box(".editor-pane")["width"], w0 - 150, 4)
    st = app.box(".stage")
    assert near(st["x"], app.box(".editor-pane")["width"], 3)
    assert not app.visible("#h-splitter")


def test_files_drawer(app):
    assert not app.visible("#files")
    app.page.locator("#files-strip").click()
    app.wait_idle()
    assert app.visible("#files")
    f = app.box("#files")
    assert near(f["x"], 0) and near(f["height"], 950)
    app.page.locator("#files-fold").click()
    app.wait_idle()
    assert not app.visible("#files")


def test_small_window(app):
    app.page.set_viewport_size({"width": 1100, "height": 700})
    app.page.wait_for_timeout(400)
    sw = app.page.evaluate("() => [document.documentElement.scrollWidth, "
                           "document.documentElement.scrollHeight]")
    assert sw == [1100, 700]
    assert app.box(".side")["width"] >= 319 and app.box(".editor-pane")["width"] >= 299
    assert app.box(".rail")["x"] + app.box(".rail")["width"] <= 1101


def test_stage_follows_the_tab(app):
    """No view buttons over the plotter: it shows the model until the Outputs tab has 3-D
    results or the Variance Reduction tab has opened weight windows."""
    assert app.page.locator("#stage-view label").count() == 0
    for tab in ("Geometry", "Outputs", "Variance Reduction", "Materials"):
        app.tab(tab)
        app.wait_idle()
        assert app.prop("stage-view", "data") == "model", tab
        assert app.visible("#stage-model") and app.visible("#stage-model-tools")
        assert not app.visible("#stage-results") and not app.visible("#stage-ww")
    app.tab("Materials")                                  # folding keeps what is shown
    assert app.side_title() == ""
    assert app.visible("#stage-model")


def test_cut_plane_padlocks(app):
    app.page.locator(".stage-drawer summary").click()
    lock = app.page.locator("#geo-p2-lock")
    assert "locked" in lock.get_attribute("title")
    assert app.page.locator("#geo-p2-nx").is_disabled()
    assert len(app.prop("geo-planes", "data")) == 1
    lock.click()
    app.wait_idle()
    assert "in use" in lock.get_attribute("title")
    assert not app.page.locator("#geo-p2-nx").is_disabled()
    assert [p["k"] for p in app.prop("geo-planes", "data")] == [1, 2]
    lock.click()
    app.wait_idle()
    assert len(app.prop("geo-planes", "data")) == 1
