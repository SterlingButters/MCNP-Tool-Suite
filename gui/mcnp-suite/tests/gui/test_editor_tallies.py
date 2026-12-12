"""The editor (the one state) and the Tallies tab that writes into it."""
import re


def rows(app, table="tally-table"):
    return app.prop(table, "data") or []


def cell(app, table, row, col):
    return app.page.locator(f'#{table} td[data-dash-column="{col}"]:not(.phantom-cell)').nth(row)


def tick(app, table, row):
    app.page.locator(f"#{table} td.dash-select-cell input").nth(row).check()
    app.wait_idle()


def table_pick(app, table, row, col, text):
    """Open a DataTable dropdown cell and choose the option containing ``text``."""
    c = cell(app, table, row, col)
    c.click()
    c.locator(".Select-control, .Select").first.click()
    search = c.locator(".Select-input input")
    if search.count():
        search.first.type(text.split()[0])            # narrow a long list
    app.page.locator(".Select-option").filter(has_text=text).first.click()
    app.wait_idle()


def test_typing_updates_the_model(app):
    assert "1 tally · 1 material" in app.page.locator("#summary").inner_text()
    assert app.page.locator("#filename-label").inner_text().strip() == "untitled.i"
    # type a second tally at the end of the deck, key by key
    app.page.locator(".cm-content").click()
    app.page.keyboard.press("Control+End")
    app.page.keyboard.type("F14:p 2\n", delay=15)
    app.settle_editor()
    assert "F14:p 2" in app.editor_text()
    assert "2 tallies" in app.page.locator("#summary").inner_text()
    assert [r["tally"] for r in rows(app)] == ["F4:p", "F14:p"]
    assert "●" in app.page.locator("#filename-label").inner_text()      # unsaved mark


def test_bad_deck_shows_diagnostics_not_errors(app):
    app.set_editor("just a title\n1 0 -1\n")
    assert "No data block yet" in app.page.locator("#summary").inner_text() \
        or "0 tallies" in app.page.locator("#summary").inner_text()
    assert rows(app) == []
    app.set_editor("")
    assert rows(app) == []


def picker(app):
    """The New tally picker's options: [(value, disabled)]."""
    return [(o["value"], bool(o.get("disabled"))) for o in app.prop("tally-on", "options")]


def test_add_tally(app):
    app.pick("tally-type", "F2")
    assert app.page.locator("#tally-on").inner_text().strip().startswith("surfaces")
    # only the deck's surfaces; both are on a cell
    assert picker(app) == [("1", False), ("2", False)]
    app.pick("tally-on", "1 · so")
    app.page.locator("#add-tally").click()
    app.settle_editor()
    assert re.search(r"^F2:p\s+1\s*$", app.editor_text(), re.M), app.editor_text()
    assert "Added F2:p" in app.status()
    assert app.prop("tally-on", "value") == []
    assert [r["tally"] for r in rows(app)] == ["F4:p", "F2:p"]
    # the next F4 is numbered F14; cells are named by their comments
    app.pick("tally-type", "F4")
    assert ("1", False) in picker(app) and len(picker(app)) == 3
    app.pick("tally-on", "water sphere")
    app.pick("tally-on", "2", exact=True)
    app.page.locator("#add-tally").click()
    app.settle_editor()
    assert re.search(r"^F14:p\s+1 2\s*$", app.editor_text(), re.M)
    assert rows(app)[-1]["names"] == "water sphere"


def test_new_tally_shows_what_it_scores(app):
    """New tally: the kind's score and the quantity it estimates (manual Table 2.2), as
    the kind changes."""
    if app.side_title() != "Tallies":
        app.tab("Tallies")
    md = app.page.locator("#tally-math")
    md.get_by_text("cell fluence").first.wait_for(timeout=20000)   # (MathJax loads lazily)
    assert "F4" in md.inner_text() and "cell fluence" in md.inner_text()
    app.pick("tally-type", "F6")
    app.wait_idle(500)
    assert "energy deposition" in md.inner_text() and "MeV/g" in md.inner_text()
    assert md.locator("mjx-container").count() >= 2          # typeset by MathJax


def test_surfaces_off_the_geometry_cannot_be_picked(app):
    app.set_editor(app.editor_text().replace("2  so  50", "2  so  50\n7  px  3   $ loose"))
    app.pick("tally-type", "F1")
    assert ("7", True) in picker(app)
    assert "1 greyed" in app.page.locator("#tally-on-note").inner_text()


def test_point_detector_types_its_point(app):
    app.pick("tally-type", "F5")
    assert app.visible("#tally-at") and not app.visible("#tally-on")
    app.page.locator("#tally-at").fill("0 0 20 0.5")
    app.page.locator("#add-tally").click()
    app.settle_editor()
    assert re.search(r"^F5:p\s+0 0 20 0.5\s*$", app.editor_text(), re.M)


def test_add_tally_needs_cells(app):
    before = app.editor_text()
    app.page.locator("#add-tally").click()
    app.settle_editor()
    assert app.editor_text() == before
    assert "at least one" in app.status()


def test_renumbered_tally_takes_its_modifiers(app):
    app.set_editor(app.editor_text().replace("E0   0.01", "E4   0.01"))
    app.settle_editor()
    # the user renumbers F4 to F24 by hand: E4 follows, and the status bar says so
    app.set_editor(app.editor_text().replace("F4:p 1", "F24:p 1"))
    app.settle_editor()
    app.wait_idle()
    text = app.editor_text()
    assert re.search(r"^E24\s", text, re.M) and not re.search(r"^E4\s", text, re.M), text
    assert "E4 → E24" in app.status()
    # a deleted tally's modifiers are named, not moved
    app.set_editor(text.replace("F24:p 1\n", ""))
    app.settle_editor()
    app.wait_idle()
    assert "E24: no tally" in app.status()


def test_cell_comment_edited_in_place(app):
    app.tab("Materials")
    c = app.page.locator('#ca-table td[data-dash-column="comment"]').nth(1)
    c.dblclick()
    app.page.keyboard.type("outer shell")
    app.page.keyboard.press("Enter")
    app.wait_idle()
    app.settle_editor()
    assert re.search(r"^2 .*\$ outer shell$", app.editor_text(), re.M), app.editor_text()
    app.tab("Tallies")
    app.pick("tally-type", "F4")
    assert any("outer shell" in o["label"] for o in app.prop("tally-on", "options"))


def test_pick_binning_writes_the_deck(app):
    # (the Tallies tab: a table per kind of what applies to each tally)
    for t in ("binning", "multiplier", "attenuator", "special", "other", "response"):
        assert app.visible(f"#ta-{t}")
    head = [c["id"] for c in app.prop("ta-binning", "columns")]
    assert head == ["tally", "energy", "time", "cosine"]
    table_pick(app, "ta-binning", 0, "energy", "Energy photon 50 log")
    text = app.editor_text()
    assert re.search(r"^E4\s", text, re.M), text
    assert rows(app, "ta-binning")[0]["energy"].startswith("Energy photon 50 log")
    # remove it again
    table_pick(app, "ta-binning", 0, "energy", "remove")
    assert not re.search(r"^E4\s", app.editor_text(), re.M)


def test_pick_response_writes_de_df(app):
    assert [c["id"] for c in app.prop("ta-response", "columns")] == ["tally", "response",
                                                                     "units"]
    table_pick(app, "ta-response", 0, "response", "ICRP-116 E AP photons")
    text = app.editor_text()
    assert re.search(r"^DE4\s", text, re.M) and re.search(r"^DF4\s", text, re.M), text
    assert "ICRP-116" in rows(app, "ta-response")[0]["response"]


def test_tallies_table_keeps_only_the_core(app):
    head = [c["id"] for c in app.prop("tally-table", "columns")]
    assert head == ["tally", "on", "names", "units", "star", "tr"]


def test_in_deck_checkbox(app):
    app.set_editor(app.editor_text() + "F14:p 2\nF24:p 1\n")
    assert [r["in_deck"] for r in rows(app)] == ["yes", "yes", "yes"]
    assert sorted(app.prop("tally-table", "selected_rows")) == [0, 1, 2]
    # untick F14: it stays in the table, out of the deck (a c ~ comment card)
    app.page.locator("#tally-table td.dash-select-cell input").nth(1).uncheck()
    app.wait_idle()
    text = app.editor_text()
    assert re.search(r"^c ~ F14:p 2\s*$", text, re.M) and not re.search(r"^F14", text, re.M), text
    assert [(r["tally"], r["in_deck"]) for r in rows(app)] == [
        ("F4:p", "yes"), ("F14:p", "no"), ("F24:p", "yes")]
    assert "2 of 3 in the deck" in app.page.locator("#selection-count").inner_text()
    # a pick on a kept-out tally edits its comment cards
    table_pick(app, "tally-table", 1, "star", "×E")
    assert re.search(r"^c ~ \*F14:p 2", app.editor_text(), re.M), app.editor_text()
    # tick it again: back in the deck
    app.page.locator("#tally-table td.dash-select-cell input").nth(1).check()
    app.wait_idle()
    text = app.editor_text()
    assert re.search(r"^\*F14:p 2\s*$", text, re.M) and "c ~" not in text, text


def test_batch_assign(app):
    """Tick tallies, pick an item, Apply: the ticked tallies get it."""
    app.set_editor(app.editor_text() + "F14:p 2\nF2:p 1\n")
    apply_ = app.page.locator("#ta-binning-apply")
    assert apply_.is_disabled()
    app.page.locator("#ta-binning-all").click()
    app.wait_idle()
    app.pick("ta-binning-item", "Energy photon 50 log")
    assert "3 ticked" in apply_.inner_text()
    apply_.click()
    app.settle_editor()
    text = app.editor_text()
    assert all(re.search(rf"^E{n}\s", text, re.M) for n in (4, 14, 2)), text
    assert len(app.prop("ta-binning", "selected_row_ids")) == 3      # still ticked
    # narrow with the header filter, tick what it shows: only those change
    app.page.locator("#ta-binning-none").click()
    f = app.page.locator('#ta-binning th.dash-filter[data-dash-column="tally"] input[type=text]')
    f.fill("F14")
    f.press("Enter")
    app.wait_idle()
    app.page.locator("#ta-binning-all").click()
    app.wait_idle()
    assert "1 ticked" in apply_.inner_text()
    app.pick("ta-binning-item", "remove")
    apply_.click()
    app.settle_editor()
    text = app.editor_text()
    assert not re.search(r"^E14\s", text, re.M) and re.search(r"^E4\s", text, re.M), text
    # a single tick by hand
    f.fill("")
    f.press("Enter")
    app.page.locator("#ta-binning-none").click()
    app.wait_idle()
    app.page.locator("#ta-binning td.dash-select-cell input").nth(2).check()
    app.wait_idle()
    assert app.prop("ta-binning", "selected_row_ids") == [rows(app, "ta-binning")[2]["id"]]


def test_add_fmesh(app):
    app.pick("tally-type", "FMESH")
    assert app.visible("#mesh-fields") and not app.visible("#tally-on")
    app.page.locator("#mesh-lo").fill("-5 -5 -5")
    app.page.locator("#mesh-hi").fill("5 5 5")
    app.page.locator("#mesh-ints").fill("4 4 2")
    app.page.locator("#add-tally").click()
    app.settle_editor()
    text = app.editor_text()
    assert re.search(r"^FMESH14:p\s+GEOM=XYZ ORIGIN=-5 -5 -5 IMESH=5 IINTS=4", text, re.M), text
    t = rows(app)[-1]
    assert t["tally"] == "FMESH14:p" and t["on"] == "xyz 4×4×2"
    # an energy binning from the library becomes EMESH / EINTS on the FMESH card
    table_pick(app, "ta-binning", 1, "energy", "Energy photon 50 log")
    text = app.editor_text()
    assert "EMESH" in text.upper() and not re.search(r"^E14\s", text, re.M), text


def test_table_columns_resize_and_menus_float(app):
    app.page.evaluate("() => localStorage.clear()")
    th = app.page.locator('#tally-table th.dash-header[data-dash-column="on"]').first
    b = th.bounding_box()
    order = [r["tally"] for r in rows(app)]
    app.page.mouse.move(b["x"] + b["width"] - 2, b["y"] + b["height"] / 2)
    app.page.mouse.down()
    app.page.mouse.move(b["x"] + b["width"] + 60, b["y"] + b["height"] / 2, steps=5)
    app.page.mouse.up()
    app.page.wait_for_timeout(200)
    assert th.bounding_box()["width"] > b["width"] + 40
    assert app.page.evaluate("() => localStorage.getItem('mcnp-suite.col.tally-table|on')")
    assert app.prop("tally-table", "sort_by") in (None, [])          # the drag didn't sort
    assert [r["tally"] for r in rows(app)] == order
    # double-click the edge: back to the default
    b2 = th.bounding_box()
    app.page.mouse.dblclick(b2["x"] + b2["width"] - 2, b2["y"] + b2["height"] / 2)
    app.page.wait_for_timeout(200)
    assert abs(th.bounding_box()["width"] - b["width"]) < 3
    # the tally and its In deck tick stay put if the table is scrolled sideways
    td = app.page.locator('#tally-table td[data-dash-column="tally"]').first
    assert td.evaluate("e => getComputedStyle(e).position") == "sticky"
    # a dropdown's menu is pinned to the window and wide enough to read
    app.page.locator("#ta-response").scroll_into_view_if_needed()
    c = cell(app, "ta-response", 0, "response")
    c.click()
    c.locator(".Select-control").first.click()
    menu = app.page.locator(".Select-menu-outer").first
    menu.wait_for(state="visible")
    mb = menu.bounding_box()
    assert mb["width"] >= 339 and mb["height"] > 150, mb
    assert menu.evaluate("m => getComputedStyle(m).position") == "fixed"
    app.page.keyboard.press("Escape")


def test_filter_and_sort(app):
    app.set_editor(app.editor_text() + "F14:p 2\nF2:p 1\n")
    assert len(rows(app)) == 3
    f = app.page.locator('#tally-table th.dash-filter[data-dash-column="tally"] input[type=text]')
    f.fill("F14")
    f.press("Enter")
    app.page.wait_for_timeout(300)
    shown = app.page.locator('#tally-table td[data-dash-column="tally"]:not(.phantom-cell)').all_inner_texts()
    assert shown == ["F14:p"], shown
    f.fill("")
    f.press("Enter")
    app.page.wait_for_timeout(300)
    app.page.locator('#tally-table th[data-dash-column="tally"] .column-header--sort').first.click()
    app.page.wait_for_timeout(300)
    shown = app.page.locator('#tally-table td[data-dash-column="tally"]:not(.phantom-cell)').all_inner_texts()
    assert shown in (sorted(shown), sorted(shown, reverse=True)) and len(shown) == 3


def test_open_upload(app, tmp_path):
    p = tmp_path / "other.i"
    p.write_text("Other deck\n1 0 -1 imp:n=1\n2 0 1 imp:n=0\n\n1 so 5\n\nF4:n 1\nnps 10\n")
    app.page.locator("#open input[type=file]").set_input_files(str(p))
    app.settle_editor()
    assert app.editor_text().startswith("Other deck")
    assert app.page.locator("#filename-label").inner_text().strip() == "other.i"
    assert "other.i" in app.status()
    assert [r["tally"] for r in rows(app)] == ["F4:n"]


def test_save_downloads_a_copy(app):
    with app.page.expect_download() as dl:
        app.page.locator("#save").click()
    path = dl.value.path()
    assert open(path).read() == app.editor_text()
    app.wait_idle()
    assert "●" not in app.page.locator("#filename-label").inner_text()


def test_code_folding(app):
    app.set_editor("Fold me\n1 0 -1 imp:n=1\n2 0 1 imp:n=0\n\n1 so 5\n\n"
                   "E0 1e-9 1e-8 1e-7 1e-6 1e-5\n     1e-4 1e-3 1e-2 1e-1\n     1 10 20\nnps 10\n")
    marks = app.page.locator(".cm-foldGutter .cm-gutterElement span")
    assert marks.count() >= 1
    lines = app.page.locator(".cm-line").count()
    marks.last.click()
    app.page.wait_for_timeout(200)
    assert app.page.locator(".cm-foldPlaceholder").count() >= 1
    assert app.page.locator(".cm-line").count() < lines


def test_block_delimiters_stay_when_folded(app):
    """The editor draws a delimiter above each block; it isn't in the deck, and folding a
    block (from the line before it) keeps it in view."""
    deck = ("Delimited\n1 0 -1 imp:n=1\n2 0 1 imp:n=0\n3 0 1 imp:n=0\n\n1 so 5\n2 so 9\n\n"
            "mode n\nnps 10\n")
    app.set_editor(deck)
    delims = app.page.locator(".cm-mcnp-delimiter")
    assert [d.rstrip("- ") for d in delims.all_inner_texts()] == \
        ["c ------ Cell cards", "c ------ Surface cards", "c ------ Data cards"]
    assert app.editor_text() == deck                       # drawn, not written
    title = app.page.locator(".cm-content > .cm-line").first
    title.click()
    app.page.keyboard.press("Control+Shift+BracketLeft")   # fold the cell block
    app.page.wait_for_timeout(200)
    assert app.page.locator(".cm-foldPlaceholder").first.inner_text() == "⋯ 3 lines"
    assert delims.count() == 3 and delims.first.is_visible()
    assert app.editor_text() == deck


LATTICE = """chains
1 0 -1 fill=1 imp:n=1 $ the box holds the lattice
2 0 1 imp:n=0
10 0 -10 11 -12 13 lat=1 u=1 imp:n=1
     fill=-1:1 -1:1 0:0 2 2 2 2 2 2 2 2 2
20 1 -1 -20 u=2 imp:n=1 $ pin
21 0 20 u=2 imp:n=1 $ water

1 rpp -1.5 1.5 -1.5 1.5 -5 5
10 px 0.5
11 px -0.5
12 py 0.5
13 py -0.5
20 cz 0.3

m1 1001 1
sdef
nps 10
"""


def test_a_tally_inside_repeated_structures(app):
    """New tally › inside repeated structures: each level offers only the cells that hold
    the one before; a lattice's elements narrow it; the bin is written as MCNP's chain."""
    app.set_editor(LATTICE)
    if app.side_title() != "Tallies":
        app.tab("Tallies")
    app.radio("rs-mode", "inside repeated structures")
    assert app.visible("#rs-builder") and not app.visible("#tally-on")
    assert {o["value"] for o in app.prop("rs-0", "options")} == {10, 20, 21}
    assert not app.visible("#rs-row-1")
    app.pick("rs-0", "cell 20")
    assert app.visible("#rs-row-1")
    assert [o["value"] for o in app.prop("rs-1", "options")] == [10]      # the lattice
    app.pick("rs-1", "cell 10")
    assert app.visible("#rs-el-1")                                       # lattice: elements
    assert [o["value"] for o in app.prop("rs-2", "options")] == [1]
    app.pick("rs-2", "cell 1")
    assert app.page.locator("#rs-preview").inner_text() == "(20 < 10 < 1)"
    assert "1 bin" in app.page.locator("#rs-count").inner_text()
    el = app.page.locator("#rs-el-1")
    el.fill("0 0 0")
    el.press("Enter")
    app.wait_idle()
    assert app.page.locator("#rs-preview").inner_text() == "(20 < 10[0 0 0] < 1)"
    el.fill("a b")
    el.press("Enter")
    app.wait_idle()
    assert app.page.locator("#rs-count").inner_text().startswith("✕")
    el.fill("-1:1 0 0")                                      # a range needs all three
    el.press("Enter")
    app.wait_idle()
    assert app.page.locator("#rs-count").inner_text().startswith("✕")
    el.fill("-1:1 0:0 0:0")
    el.press("Enter")
    app.wait_idle()
    app.page.locator("#add-tally").click()
    app.wait_idle()
    text = app.editor_text()
    assert re.search(r"^F\d+:p \(20 < 10\[-1:1 0:0 0:0\] < 1\)\s*$", text, re.M), text
    app.radio("rs-mode", "cells / surfaces")
    assert not app.visible("#rs-builder") and app.visible("#tally-on")
    assert not app.errors
