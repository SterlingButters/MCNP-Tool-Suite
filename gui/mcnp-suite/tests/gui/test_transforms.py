"""Geometry › Transformations: a cell moved and turned from the controls (the matrix, the
card and the editor following), the controls following an edit of the deck's TRCL, a TR
card added, a moved copy (LIKE BUT), and the identity removing the TRCL."""
import re

ROD = """transform demo
1 1 -1 -1 imp:n=1 $ rod
2 0 -2 #1 imp:n=1
3 0 2 imp:n=0

1 rpp 0 10 -1 1 -1 1
2 so 40

m1 1001 1
nps 10
"""


def _angle(app, k, value):
    box = app.page.locator("#tr-section .tr-slider input").nth(k)
    box.fill(str(value))
    box.press("Enter")
    app.wait_idle()


def _move(app, axis, value):
    box = app.page.locator(f"#tr-d{axis}")
    box.fill(str(value))
    box.press("Enter")
    app.wait_idle()


def _cell_line(app, n=1):
    return next(ln for ln in app.editor_text().splitlines() if ln.startswith(f"{n} "))


def test_cell_moved_and_turned(app):
    app.set_editor(ROD)
    app.tab("Geometry")
    app.page.locator("#tr-section").scroll_into_view_if_needed()
    app.wait_idle()
    assert app.prop("tr-target", "value") == "cell:1"
    assert app.prop("tr-apply", "disabled")                      # nothing to write yet
    _move(app, "x", 4)
    _angle(app, 2, 30)                                            # about z
    assert app.page.locator("#tr-card").inner_text() == \
        "cell 1 … *TRCL=(4 0 0 30 60 90 120 30 90 90 90 0)"
    m = app.page.locator("#tr-matrix").inner_text()
    assert "+0.866025" in m and "-0.500000" in m and "det +1.000000" in m
    fig = app.prop("tr-view", "figure")
    xp = next(t for t in fig["data"] if t.get("name") == "x′" and t["type"] == "scatter3d")
    assert xp["x"][0] == 4 and abs(xp["y"][1] - xp["y"][0] - 0.5 * (xp["x"][1] - 4) / 0.866025) < 1e-6
    app.page.locator("#tr-apply").click()
    app.settle_editor()
    assert _cell_line(app) == "1 1 -1 -1 imp:n=1 *TRCL=(4 0 0 30 60 90 120 30 90 90 90 0) $ rod"
    assert app.prop("tr-apply", "disabled")                      # the deck matches now
    assert "moved" in next(o["label"] for o in app.prop("tr-target", "options")
                           if o["value"] == "cell:1")
    # the deck edited by hand: the controls follow
    app.set_editor(app.editor_text().replace(
        "*TRCL=(4 0 0 30 60 90 120 30 90 90 90 0)", "trcl=(0 0 5)"))
    assert [app.prop(f"tr-d{a}", "value") for a in "xyz"] == [0, 0, 5]
    assert [app.prop(f"tr-a{a}", "value") for a in "xyz"] == [0, 0, 0]
    assert app.page.locator("#tr-card").inner_text() == "cell 1 … TRCL=(0 0 5)"
    # no move: the TRCL goes
    _move(app, "z", 0)
    app.page.locator("#tr-apply").click()
    app.settle_editor()
    assert _cell_line(app) == "1 1 -1 -1 imp:n=1 $ rod"


def test_tr_card_and_moved_copy(app):
    app.set_editor(ROD)
    app.tab("Geometry")
    app.page.locator("#tr-section").scroll_into_view_if_needed()
    app.wait_idle()
    _move(app, "y", 3)
    app.page.locator("#tr-copy").click()
    app.settle_editor()
    assert "4 LIKE 1 BUT TRCL=(0 3 0)" in app.editor_text().splitlines()
    assert "#4" in app.page.locator("#tr-msg").inner_text()
    app.radio("tr-what", "A TR card")
    assert app.prop("tr-target", "value") == "tr:new"
    _angle(app, 0, 90)                                            # about x
    assert app.page.locator("#tr-card").inner_text() == "*TR1 0 0 0 0 90 90 90 90 0 90 180 90"
    app.page.locator("#tr-apply").click()
    app.settle_editor()
    lines = app.editor_text().splitlines()
    assert lines[-1] == "*TR1 0 0 0 0 90 90 90 90 0 90 180 90", lines
    assert app.prop("tr-target", "value") == "tr:1"
    assert "not used" in app.page.locator("#tr-note").inner_text()
    # a surface takes it: the list says so
    app.set_editor(app.editor_text().replace("1 rpp", "1 1 rpp"))
    assert "surface 1" in next(o["label"] for o in app.prop("tr-target", "options")
                               if o["value"] == "tr:1")
    assert re.search(r"TR1: surface 1", app.page.locator("#tr-note").inner_text())
