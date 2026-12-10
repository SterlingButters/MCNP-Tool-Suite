"""Geometry › Overlaps and gaps: a deck with a thin overlap checked, the problem listed
and drawn over the deck, and picking it cuts the view through it."""
import re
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


GAP = """gap
1 1 -1 -1 imp:n=1 $ ball
2 0 6 -2 imp:n=1 $ water from r = 6: a shell of nothing around the ball
3 0 2 imp:n=0

1 so 5
6 so 6
2 rpp -10 10 -10 10 -10 10

m1 1001 1
nps 10
"""


def test_a_gap_shown_as_its_shape_and_a_region_highlighted(app):
    """The gap's shape is drawn (a shell between r = 5 and 6) inside see-through solids;
    a region typed in Highlighted regions is drawn with its volume; a bad one says why."""
    app.set_editor(GAP)
    app.tab("Geometry")
    app.page.locator("#chk-section").scroll_into_view_if_needed()
    app.page.locator("#chk-go").click()
    for _ in range(120):
        app.wait_idle()
        if app.prop("chk-table", "data"):
            break
        time.sleep(0.5)
    assert [r["title"] for r in app.prop("chk-table", "data")] == ["in no cell"]
    shell = app.prop("geo-view-chkshell-mesh", "state")
    assert shell and shell["mesh"]["polys"], shell                 # its shape, drawn
    assert app.prop("geo-fade", "data") is True                    # the cells see-through
    assert app.prop("geo-view-surf", "property").get("opacity", 1) < 1

    app.page.locator("#hl-section").scroll_into_view_if_needed()
    for text in ("RPP -2 2 -2 2 -2 2", "-77"):
        app.page.locator('#hl-table td[data-dash-column="text"]').last.click()
        app.page.keyboard.type(text)
        app.page.keyboard.press("Enter")
        app.wait_idle()
    rows = app.prop("hl-table", "data")
    assert [r["text"] for r in rows] == ["RPP -2 2 -2 2 -2 2", "-77", ""]
    assert abs(float(rows[0]["vol"]) - 64) < 2, rows                # 4 × 4 × 4 cm
    assert rows[1]["vol"].startswith("✕ the deck has no surface 77")
    hl = app.prop("geo-view-hl-mesh", "state")
    assert hl and hl["mesh"]["polys"], hl
    assert not app.errors


def test_grids_drawn_over_the_deck(app):
    """Grids on: the deck's FMESH and MESH card drawn as lines and named in the read-out."""
    app.set_editor(GAP.replace("nps 10", "fmesh4:n geom=xyz origin=-6 -6 -6 imesh=6 iints=6 "
                                         "jmesh=6 jints=6 kmesh=6 kints=3\n"
                                         "mesh geom=cyl origin=0 0 -8 imesh=8 iints=4 "
                                         "jmesh=16 jints=4 kmesh=1 kints=6\nnps 10"))
    app.tab("Geometry")
    app.page.locator("#grid-on label").click()
    app.wait_idle()
    for _ in range(40):
        state = app.prop("geo-view-grid-mesh", "state")
        if state and state["mesh"].get("lines"):
            break
        time.sleep(0.25)
    assert state and state["mesh"]["lines"], state
    text = app.page.locator("#grid-overlay").inner_text()
    assert "6 × 6 × 3 (x × y × z)" in text and "MESH (WWG): 4 × 4 × 6 (r × z × θ)" in text
    # the FMESH box takes in the shell of nothing between r = 5 and 6: warned of
    assert re.search(r"FMESH4:n: 6 × 6 × 3 \(x × y × z\) · ⚠ [0-9.]+ % outside the geometry",
                     text), text
    app.page.locator("#grid-on label").click()               # (off again for the next tests)
    app.wait_idle()
    app.tab("Tallies")                                       # and in the Tallies table
    row = next(r for r in app.prop("tally-table", "data") if r["tally"].upper() == "FMESH4:N")
    assert row["on"].startswith("⚠"), row
    assert not app.errors
