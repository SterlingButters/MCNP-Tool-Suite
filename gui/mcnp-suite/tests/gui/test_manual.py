"""The Manual tab: its contents (one HTML block) scroll the PDF (drawn by pdf.js) to the
picked section; it opens one page to a screen and zooms."""
import pytest


def _state(app):
    return app.page.evaluate("() => window.manualViewer.state()")


def _wait(app, cond, timeout=60000):
    app.page.wait_for_function(f"() => window.manualViewer && ({cond})", timeout=timeout)


def test_contents_open_the_pdf_at_a_section(app):
    app.tab("MCNP Manual")
    app.page.wait_for_selector("#man-tree .man-link")     # (Markdown's own code loads first)
    links = app.page.locator("#man-tree .man-link")
    assert links.count() > 100                            # the whole outline, as HTML
    app.page.locator("#man-filter").fill("weight window")
    app.page.locator("#man-filter").press("Enter")
    app.wait_idle()
    hit = app.page.locator("#man-hits .man-link").first
    assert "eight" in hit.inner_text().lower()
    if not app.page.locator("#panel-Manual").get_attribute("data-url"):
        pytest.skip("no MCNP manual PDF here")
    _wait(app, "window.manualViewer.state().loaded && window.manualViewer.state().drawn.length")
    st = _state(app)
    assert st["pages"] == 60 and st["fit"] == "page"
    # one whole page in the view (not a strip of thumbnails)
    view = app.box("#man-view")
    pg = app.box(".man-page")
    assert pg["height"] <= view["height"] and pg["height"] > 0.8 * view["height"]
    # a contents entry scrolls to its page (no reload of the document)
    target = app.page.locator('#man-tree .man-link[data-page="12"]').first
    if not target.count():
        target = app.page.locator("#man-tree .man-link").nth(5)
    page = int(target.get_attribute("data-page"))
    target.click()
    _wait(app, f"window.manualViewer.state().drawn.includes({min(page, 60)})")
    assert app.page.locator("#man-page").input_value() == str(min(page, 60))
    # zoom: + and Ctrl + wheel (a trackpad pinch), the page in view kept
    app.page.locator('[data-man="in"]').click()
    s1 = _state(app)["scale"]
    assert s1 > st["scale"] * 1.2 and _state(app)["fit"] is None
    box = app.box("#man-view")
    app.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    app.page.keyboard.down("Control")
    app.page.mouse.wheel(0, -200)
    app.page.keyboard.up("Control")
    app.page.wait_for_timeout(300)
    assert _state(app)["scale"] > s1
    assert app.page.locator("#man-page").input_value() == str(min(page, 60))
    _wait(app, f"window.manualViewer.state().drawn.includes({min(page, 60)})")
    app.page.locator('[data-man="page"]').click()
    assert abs(_state(app)["scale"] - st["scale"]) < 1e-6
    # the pane handle still drags after using the contents
    h = app.box("#v-splitter")
    x0 = h["x"] + h["width"] / 2
    before = app.box("#man-view")["width"]
    app.page.mouse.move(x0, h["y"] + 200)
    app.page.mouse.down()
    app.page.mouse.move(x0 - 120, h["y"] + 200, steps=6)
    app.page.mouse.up()
    app.page.wait_for_timeout(600)
    assert abs(app.box("#man-view")["width"] - before) > 60
    assert not app.errors
