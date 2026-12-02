"""The per-tally modifier tables: Modifiers › Special (a configuration made of ticked FT
keywords, picked per tally), › Other (FS SD SF CF typed per tally, checked), › Multipliers
(EM on a binning: a value per bin) and Reports (FQ TF typed per tally); refused entries
leave the deck alone."""
import json
import re

from test_editor_tallies import table_pick

DECK = """details
1 1 -1 -1 imp:n=1
2 0 -2 1 imp:n=1
3 0 2 imp:n=0

1 so 1
2 so 2

m1 1001 1
f14:n 1 2
e14 0.1 1 10
f8:p 1
f24:n 1
fu24 1 2
nps 10
"""


def _pid(**k):
    return json.dumps(dict(sorted(k.items())), separators=(",", ":"))


def rows(app, table):
    return app.prop(table, "data") or []


def _row(app, table, tally):
    return next(i for i, r in enumerate(rows(app, table)) if r["tally"] == tally)


def _type(app, table, tally, column, text):
    c = app.page.locator(f'#{table} td[data-dash-column="{column}"]').nth(
        _row(app, table, tally))
    c.dblclick()
    app.page.keyboard.press("Control+A")
    app.page.keyboard.type(text) if text else app.page.keyboard.press("Backspace")
    app.page.keyboard.press("Enter")
    app.wait_idle()
    app.settle_editor()


def _card(app, start):
    return next((ln for ln in app.editor_text().splitlines()
                 if ln.upper().startswith(start.upper())), None)


def test_special_configuration(app):
    app.set_editor(DECK)
    assert [c["id"] for c in app.prop("ta-special", "columns")] == ["tally", "special"]
    app.tab("Modifiers")
    app.radio("mod-kind", "Special")
    app.page.locator("#mod-new").click()
    app.wait_idle()
    for k in ("GEB", "INC"):
        app.page.locator(f"[id='{_pid(type='ed-s-on', k=k)}'] label").click()
        app.wait_idle()
    p = app.page.locator(f"[id='{_pid(type='ed-s-p', k='GEB')}']")
    p.fill("0 0.05 0")
    p.press("Enter")
    app.wait_idle()
    assert "keV at 0.662 MeV" in app.page.locator("#ed-block").inner_text()
    app.page.locator("#ed-name").fill("NaI by collisions")
    app.page.locator("#ed-save").click()
    app.wait_idle()
    assert "Saved NaI by collisions" in app.page.locator("#ed-message").inner_text()
    # picked per tally (Tallies tab): FT (and FU for INC's bins) with the name in their comments
    app.tab("Tallies")
    table_pick(app, "ta-special", _row(app, "ta-special", "F14:n"), "special",
               "NaI by collisions")
    assert _card(app, "FT14").split("$")[0].split()[1:] == ["GEB", "0", "0.05", "0", "INC"]
    assert "ft=NaI by collisions" in _card(app, "FU14")
    assert rows(app, "ta-special")[_row(app, "ta-special", "F14:n")]["special"] == \
        "NaI by collisions"
    # F24's FU holds TALLYX bins: INC would take them over -> refused, deck untouched
    before = app.editor_text()
    table_pick(app, "ta-special", _row(app, "ta-special", "F24:n"), "special",
               "NaI by collisions")
    assert app.editor_text() == before and "TALLYX" in app.status()
    # removed
    table_pick(app, "ta-special", _row(app, "ta-special", "F14:n"), "special", "remove")
    assert _card(app, "FT14") is None and _card(app, "FU14") is None


def test_other_cards_typed_per_tally(app):
    app.set_editor(DECK)
    assert [c["id"] for c in app.prop("ta-other", "columns")] == \
        ["tally", "FS", "SD", "SF", "CF"]
    _type(app, "ta-other", "F14:n", "FS", "-2 T")
    assert _card(app, "FS14").split()[1:] == ["-2", "T"]
    _type(app, "ta-other", "F14:n", "SD", "1 1")             # 2 bins × 3 segments: 6
    assert _card(app, "SD14").split()[1:] == ["1", "1"] and "⚠" in app.status()
    # the deck edited by hand comes back to the table
    app.set_editor(app.editor_text().replace("SD14 1 1", "sd14 2 2 2 2 2 2"))
    assert rows(app, "ta-other")[_row(app, "ta-other", "F14:n")]["SD"] == "2 2 2 2 2 2"
    _type(app, "ta-other", "F14:n", "FS", "")
    assert _card(app, "FS14") is None
    # ticked tallies get a typed card at once: CF 1 on F14 and F24 (F8 left alone)
    for t in ("F14:n", "F24:n"):
        app.page.locator("#ta-other td.dash-select-cell input").nth(
            _row(app, "ta-other", t)).check()
        app.wait_idle()
    app.pick("ta-other-item", "Cell flags (CF)")
    app.page.locator("#ta-other-text").fill("1")
    app.page.locator("#ta-other-apply").click()
    app.settle_editor()
    assert _card(app, "CF14").split()[1:] == ["1"] and _card(app, "CF24").split()[1:] == ["1"]
    assert _card(app, "CF8") is None


def test_print_order_and_fluctuation_bin_in_reports(app):
    app.set_editor(DECK)
    app.tab("Reports")
    app.page.locator("#ta-reports").scroll_into_view_if_needed()
    assert [c["id"] for c in app.prop("ta-reports", "columns")] == ["tally", "FQ", "TF"]
    _type(app, "ta-reports", "F14:n", "FQ", "E F")
    assert _card(app, "FQ14").split()[1:] == ["E", "F"]
    before = app.editor_text()
    _type(app, "ta-reports", "F14:n", "FQ", "E E")             # refused
    assert app.editor_text() == before and "twice" in app.status()
    assert rows(app, "ta-reports")[_row(app, "ta-reports", "F14:n")]["FQ"] == "E F"


def test_energy_multiplier_per_bin(app):
    app.set_editor(DECK)
    app.tab("Modifiers")
    app.radio("mod-kind", "Binning")
    app.page.locator("#mod-new").click()
    app.wait_idle()
    app.radio("ed-b-spacing", "list")
    app.page.locator("#ed-b-list").fill("0.1 1 10")
    app.page.locator("#ed-b-list").press("Tab")
    app.page.locator("#ed-name").fill("Three")
    app.page.locator("#ed-save").click()
    app.wait_idle()
    app.radio("mod-kind", "Multipliers")
    app.page.locator("#mod-new").click()
    app.wait_idle()
    app.radio("ed-m-card", "(EM)")
    app.pick("ed-m-binning", "Three")
    assert [r["x"] for r in rows(app, "ed-m-values")] == [0.1, 1, 10]
    c = app.page.locator('#ed-m-values td[data-dash-column="y"]').nth(2)
    c.dblclick()
    app.page.keyboard.press("Control+A")
    app.page.keyboard.type("4")
    app.page.keyboard.press("Enter")
    app.wait_idle()
    app.page.locator("#ed-name").fill("Weights")
    app.page.locator("#ed-name").press("Tab")
    app.wait_idle()
    app.page.locator("#ed-save").click()
    app.wait_idle()
    assert "Saved Weights" in app.page.locator("#ed-message").inner_text()
    app.tab("Tallies")
    table_pick(app, "ta-multiplier", _row(app, "ta-multiplier", "F14:n"), "em", "Weights")
    assert re.match(r"EM14 1 1 4 \$ em=Weights", _card(app, "EM14"))
    # F8 has no E bins: refused
    before = app.editor_text()
    opts = app.prop("ta-multiplier", "dropdown_data")[_row(app, "ta-multiplier", "F8:p")]["em"]
    assert all("Weights" not in o["value"] or "✕" in o["label"] for o in opts["options"])
    assert app.editor_text() == before
