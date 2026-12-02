"""Geometry › Overlaps and gaps: a deck with a thin overlap checked, the problem listed
and drawn over the deck, and picking it cuts the view through it."""
import time

BAD = """overlap
1 1 -1 -1 imp:n=1 $ ball
2 0 4 -2 imp:n=1 $ water starts inside the ball
3 0 2 imp:n=0

1 so 5
4 so 4.99
2 rpp -10 10 -10 10 -10 10

m1 1001 1
nps 10
"""


def test_an_overlap_found_drawn_and_looked_at(app, tmp_path):
    app.set_editor(BAD)
    app.tab("Geometry")
    app.page.locator("#chk-section").scroll_into_view_if_needed()
    f = app.page.locator("#chk-lines")
    f.fill("400")
    f.press("Enter")
    app.page.locator("#chk-go").click()
    for _ in range(120):
        app.wait_idle()
        if app.prop("chk-table", "data"):
            break
        time.sleep(0.5)
    rows = app.prop("chk-table", "data")
    assert [r["title"] for r in rows] == ["cells 1 and 2 overlap"], rows
    assert float(rows[0]["thin"]) < 0.05
    state = app.prop("geo-view-chk-mesh", "state")
    assert state and state["mesh"]["lines"], state          # drawn in the plotter
    app.page.locator("#chk-table td.dash-select-cell input").first.check(force=True)
    app.wait_idle()
    assert app.prop("geo-p1-nz", "value") == 1 and app.prop("geo-p1-f", "value") < 1
    assert "cut at z" in app.page.locator("#chk-status").inner_text()
    app.page.screenshot(path=str(tmp_path / "check.png"))
    assert not app.errors
