"""Geometry › Overlaps and gaps: a deck with a thin overlap checked, the problem listed
and drawn over the deck, and picking it cuts the view through it; the full check's
findings merged in when it is done, saying what the lines missed."""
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


def _both_done(app):
    """Wait for the lines and then the full check (merged in when it is done)."""
    for _ in range(240):
        app.wait_idle()
        if (app.prop("chk-result", "data") or {}).get("full"):
            return
        time.sleep(0.5)
    raise AssertionError(app.page.locator("#chk-section").inner_text())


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
    _both_done(app)
    rows = app.prop("chk-table", "data")
    assert [r["title"] for r in rows] == ["cells 1 and 2 overlap"], rows
    assert float(rows[0]["thin"]) < 0.05 and rows[0]["by"].endswith("lines + full check")
    true = 4 / 3 * 3.14159265 * (5 ** 3 - 4.99 ** 3)
    assert abs(float(rows[0]["volume"]) / true - 1) < 0.02     # the full check's volume
    summary = app.page.locator("#chk-summary").inner_text()
    assert "The full check found nothing the lines missed" in summary, summary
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
    _both_done(app)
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


MISSED = """missed by lines
1 1 -1 -1 3 #4 imp:n=1 $ the block, a bubble cut out of it
2 0 1 imp:n=0
4 1 -1 -5 imp:n=1 $ a pellet that overlaps cell 6 by a sliver
6 1 -1 -6 imp:n=1

1 rpp -100 100 -100 100 -100 100
3 s 10 20 30 0.01
5 s -40 0 0 0.05
6 s -39.905 0 0 0.05

m1 1001 1
nps 10
"""


def test_what_the_lines_missed_is_said_when_the_full_check_finds_it(app, tmp_path):
    """No line crosses a 0.01 cm bubble or a sliver of overlap in a 200 cm block: the
    lines say clean, then the full check finds them and says the lines missed them."""
    app.set_editor(MISSED)
    app.tab("Geometry")
    app.page.locator("#chk-section").scroll_into_view_if_needed()
    app.page.locator("#chk-go").click()
    _both_done(app)
    summary = app.page.locator("#chk-summary").inner_text()
    assert "The lines missed 3 problems; the full check found them in the meantime" in \
        summary, summary
    rows = app.prop("chk-table", "data")
    assert {r["title"] for r in rows} == {"in no cell", "cells 4 and 6 overlap",
                                          "cells 1 and 6 overlap"}, rows
    assert {r["by"] for r in rows} == {"full check only"}
    assert app.page.locator("#chk-full-status").inner_text() == ""
    assert not app.page.locator("#chk-stop").is_visible()
    app.page.locator("#chk-section").screenshot(path=str(tmp_path / "missed.png"))
    assert not app.errors


def test_stop_stops_both_checks(app):
    """Stop while the lines run: what they found by then is shown, the full check is
    stopped too, and the section says so."""
    app.set_editor(MISSED)
    app.tab("Geometry")
    app.page.locator("#chk-section").scroll_into_view_if_needed()
    f = app.page.locator("#chk-lines")
    f.fill("200000")
    f.press("Enter")
    app.page.locator("#chk-go").click()
    app.page.wait_for_function("() => /lines/.test(document.querySelector('#chk-status')"
                               ".innerText)", timeout=30000)
    assert app.page.locator("#chk-stop").is_visible()
    app.page.locator("#chk-stop").click()
    for _ in range(120):
        app.wait_idle()
        if app.prop("chk-result", "data") and not app.page.locator("#chk-stop").is_visible():
            break
        time.sleep(0.5)
    summary = app.page.locator("#chk-summary").inner_text()
    assert "stopped" in summary and "of 200,000" in summary, summary
    assert app.page.locator("#chk-full-status").inner_text() == \
        "Full check stopped: only what the lines found is listed."
    assert not (app.prop("chk-result", "data") or {}).get("full")
    f.fill("2000")
    f.press("Enter")
    app.wait_idle()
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
    # the FMESH box takes in the shell of nothing between r = 5 and 6: warned of, at once
    # from points (≈), then exactly
    assert re.search(r"FMESH4:n: 6 × 6 × 3 \(x × y × z\) · ⚠ (≈ )?[0-9.]+ % outside the "
                     r"geometry", text), text
    for _ in range(60):
        text = app.page.locator("#grid-overlay").inner_text()
        if "≈" not in text:
            break
        time.sleep(0.25)
    assert "· ⚠ 22.1 % outside the geometry" in text, text      # (4/3 π (6³ − 5³) / 12³)
    app.page.locator("#grid-on label").click()               # (off again for the next tests)
    app.wait_idle()
    app.tab("Tallies")                                       # and in the Tallies table
    row = next(r for r in app.prop("tally-table", "data") if r["tally"].upper() == "FMESH4:N")
    assert row["on"].startswith("⚠"), row
    assert not app.errors


FLIP = GAP.replace("6 so 6", "6 so 5.0269").replace(
    "nps 10", "fmesh4:n geom=xyz origin=-6 -6 -6 imesh=6 iints=6 jmesh=6 jints=6 kmesh=6 "
              "kints=3\nnps 10")


def test_a_grid_warning_the_exact_share_takes_back(app):
    """The points put 0.51 % of the FMESH outside (a warning), the exact share 0.49 %:
    the warning goes, and the status bar says so."""
    app.set_editor(FLIP)
    app.tab("Geometry")
    app.page.locator("#grid-on label").click()
    for _ in range(80):
        app.wait_idle()
        msg = app.page.locator("#message").inner_text()
        if "after all" in msg:
            break
        time.sleep(0.25)
    assert re.search(r"✓ FMESH4:n: only 0\.49\d % of it is outside the geometry after all "
                     r"\(the quick estimate from points said 0\.51 %\)", msg), msg   # 0.492
    assert "⚠" not in app.page.locator("#grid-overlay").inner_text()
    app.page.locator("#grid-on label").click()
    app.wait_idle()
    assert not app.errors
