"""Geometry › Volumes and areas: VOL typed in the table goes to the deck and a VOL edited
in the deck comes back to the table; the estimate fills its column and VOL ← estimate
writes it for the ticked cell; AREA typed per surface makes the AREA card."""
import re

DECK = """volumes
1 1 -1 -1 imp:n=1 $ ball
2 0 -2 1 imp:n=1
3 0 2 imp:n=0

1 so 5
2 rpp -10 10 -10 10 -10 10

m1 1001 1
nps 10
"""


def _type(app, table, row, column, text):
    c = app.page.locator(f'#{table} td[data-dash-column="{column}"]').nth(row)
    c.dblclick()
    app.page.keyboard.press("Control+A")
    app.page.keyboard.type(text)
    app.page.keyboard.press("Enter")
    app.wait_idle()
    app.settle_editor()


def _rows(app):
    return {r["id"]: r for r in app.prop("vol-table", "data")}


def test_volumes_and_areas(app):
    app.set_editor(DECK)
    app.tab("Geometry")
    app.page.locator("#vol-section").scroll_into_view_if_needed()
    app.wait_idle()
    assert set(_rows(app)) == {1, 2} and _rows(app)[1]["what"] == "m1 -1 · ball"
    _type(app, "vol-table", 1, "vol", "7000")
    assert "2 0 -2 1 imp:n=1 vol=7000" in app.editor_text().splitlines()
    # the deck edited: the table follows (a VOL data card now)
    app.set_editor(app.editor_text().replace(" vol=7000", "").replace("nps 10",
                                                                      "nps 10\nvol 520 7400"))
    assert [r["vol"] for r in app.prop("vol-table", "data")] == ["520", "7400"]
    assert "data card" in app.page.locator("#vol-note").inner_text()
    app.page.locator("#vol-go").click()
    app.wait_idle(500, 60000)
    r = _rows(app)
    assert abs(float(r[1]["est"]) - 523.6) < 20 and r[1]["flag"] == "ok"
    assert r[2]["check"].startswith("-")
    # (a click, not check(): the table draws only the rows in view, and redraws the
    # ticked one as a new element, so the clicked box's own state never changes)
    app.page.locator("#vol-table td.dash-select-cell input").nth(0).click()
    app.wait_idle()
    assert app.prop("vol-table", "selected_rows") == [0]
    app.page.locator("#vol-use").click()
    app.settle_editor()
    m = re.search(r"^VOL (\S+) 7400$", app.editor_text(), re.M)
    assert m and abs(float(m.group(1)) - 523.6) < 20, app.editor_text()
    assert _rows(app)[1]["est"]                                   # the estimate still holds
    # AREA
    app.page.locator("#area-block summary").click()
    app.wait_idle()
    _type(app, "area-table", 1, "area", "2400")
    assert "AREA J 2400" in app.editor_text().splitlines()
    app.set_editor(app.editor_text().replace("AREA J 2400", "AREA 314.16 2400"))
    assert [r["area"] for r in app.prop("area-table", "data")] == ["314.16", "2400"]
