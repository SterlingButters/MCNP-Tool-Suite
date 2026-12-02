"""The deck and the tabs stay in step, both ways.

deck → tabs: a hand edit of the deck shows in the tab that draws it — the open one at once,
a closed one when it is opened (its view catches up) — for every tab's deck-bound controls
(Tallies, Physics, Variance Reduction, Reports, Materials, Modifiers, Source, Geometry).

tabs → deck: the controls not driven elsewhere (card fields on the VR / Source / Reports
tabs, UNC, the other boundary buttons, the report shortcuts, BURN's options).

A number box typed, changed by the deck, then typed to the same number again (Dash 4.5
sends nothing there without the suite's assets/number_inputs.js).
"""
import re

DECK = """deck sync
1  1 -0.998  -1    imp:n,p=1   $ water
2  2 -7.9     1 -2 imp:n,p=1   $ steel
3  0          2    imp:n,p=0

1  so  10
2  so  50

mode n p
sdef pos=0 0 0 erg=0.662 par=p
m1   1001 2  8016 1
m2   26056 1
F4:p 1
E4   0.01 0.1 1
nps  1e6
"""


def open_tab(app, label):
    if app.side_title() != label:
        app.tab(label)
    app.wait_idle()


def edit(app, old, new):
    text = app.editor_text()
    assert old in text, (old, text)
    app.set_editor(text.replace(old, new, 1))


def rows(app, table):
    return app.prop(table, "data") or []


def field(app, head, name):
    """A card field's box (the card's block opened first)."""
    return app.page.locator(f'[id=\'{{"card":"{head}","f":"{name}","type":"card-f"}}\']')


def open_block(app, tab, head):
    b = app.page.locator(f"#cards-{tab} .card-block, #cards-lead-{tab} .card-block").filter(
        has=app.page.locator(".card-head").filter(has=app.page.get_by_text(head, exact=True))
    ).first
    if b.get_attribute("open") is None:
        b.locator("summary").click()
        app.wait_idle()
    return b


def line(app, start):
    return next((ln for ln in app.editor_text().splitlines()
                 if ln.upper().startswith(start.upper())), None)


def test_deck_edits_reach_open_and_closed_tabs(app):
    app.set_editor(DECK)
    # ---- Tallies (open): a tally added and a bin card changed show at once
    open_tab(app, "Tallies")
    assert [r["tally"] for r in rows(app, "tally-table")] == ["F4:p"]
    edit(app, "E4   0.01 0.1 1", "E4   0.01 0.1 1 10\nF14:n 2")
    assert [r["tally"] for r in rows(app, "tally-table")] == ["F4:p", "F14:n"]
    # ---- its Binning table (same tab): the bin card changed
    edit(app, "E4   0.01 0.1 1 10", "E4   0.01 0.1 1 10 20")
    assert rows(app, "ta-binning")[0]["energy"] == "5 bins"
    # ---- edits made while the other tabs are closed
    edit(app, "mode n p", "mode n p\nphys:n 30")
    edit(app, "1  1 -0.998  -1    imp:n,p=1", "1  1 -0.998  -1    imp:n,p=1 tmp=2.5e-8")
    edit(app, "2  2 -7.9     1 -2 imp:n,p=1", "2  2 -7.9     1 -2 imp:n=2 imp:p=1")
    edit(app, "nps  1e6", "nps  5000\nprint 40 50\nunc:n 0 2r\nmt1 lwtr.20t")
    edit(app, "erg=0.662", "erg=1.25")
    edit(app, "2  so  50", "*2  so  50")
    # ---- Physics: MODE, a card's field, a cell parameter
    open_tab(app, "Physics")
    assert sorted(app.prop("mode-table", "selected_rows")) == [0, 1]       # n p
    open_block(app, "Physics", "PHYS:N")
    assert field(app, "PHYS:N", "emax").input_value() == "30"
    phys = {r["cell"]: r for r in rows(app, "cells-Physics")}
    assert phys[1]["TMP"] == "2.5e-8"
    edit(app, "mode n p", "mode n")                                    # open tab: at once
    assert sorted(app.prop("mode-table", "selected_rows")) == [0]
    edit(app, "phys:n 30", "phys:n 40")
    assert field(app, "PHYS:N", "emax").input_value() == "40"
    # ---- Variance Reduction: importances per particle, NPS
    open_tab(app, "Variance Reduction")
    vr = {r["cell"]: r for r in rows(app, "cells-VR")}
    assert vr[2]["IMP:N"] == "2"
    assert field(app, "NPS", "npp").input_value() == "5000"
    # ---- Reports: the PRINT card's tables ticked
    open_tab(app, "Reports")
    table = rows(app, "rp-table")
    ticked = {str(table[i]["n"]) for i in app.prop("rp-table", "selected_rows")}
    assert {"40", "50"} <= ticked and "110" not in ticked
    assert "40" in app.page.locator("#rp-card").inner_text()
    # ---- Materials: the list (with its S(α,β)), a cell's material
    open_tab(app, "Materials")
    mats = rows(app, "mat-list")
    assert [m["name"].split()[0] for m in mats] == ["M1", "M2"]
    assert mats[0]["sab"] == "lwtr.20t" and mats[1]["sab"] == ""
    edit(app, "2  2 -7.9", "2  1 -1.0")
    ca = {r["cell"]: r for r in rows(app, "ca-table")}
    assert ca[2]["material"].startswith("M1") and "1" in str(ca[2]["density"])
    edit(app, "m2   26056 1", "m2   26056 1\nm3   1001 1")
    assert [m["name"].split()[0] for m in rows(app, "mat-list")] == ["M1", "M2", "M3"]
    # ---- Modifiers › Special: UNC (MODE is n now)
    open_tab(app, "Modifiers")
    app.radio("mod-kind", "Special")
    unc = app.page.locator('[id=\'{"p":"n","type":"unc"}\'] input:checked')
    assert unc.evaluate("e => e.value") == "collided"
    # ---- Source: an SDEF field
    open_tab(app, "Source")
    open_block(app, "Sources", "SDEF")
    assert field(app, "SDEF", "ERG").input_value() == "1.25"
    # ---- Geometry: a reflecting surface
    open_tab(app, "Geometry")
    app.page.locator("#bc-section").scroll_into_view_if_needed()
    bc = {r["id"]: r["boundary"] for r in rows(app, "bc-table")}
    assert bc[2] == "specular (*)"
    edit(app, "*2  so  50", "+2  so  50")
    assert {r["id"]: r["boundary"] for r in rows(app, "bc-table")}[2] == "white (+)"


def test_controls_write_the_deck(app):
    app.set_editor(DECK)
    # ---- Variance Reduction: NPS typed
    open_tab(app, "Variance Reduction")
    open_block(app, "VR", "NPS")
    box = field(app, "NPS", "npp")
    box.fill("2e5")
    box.press("Enter")
    app.settle_editor()
    assert re.search(r"^NPS\s+2e5\s*$", app.editor_text(), re.M | re.I), app.editor_text()
    # ---- Source: SDEF's ERG typed
    open_tab(app, "Source")
    open_block(app, "Sources", "SDEF")
    box = field(app, "SDEF", "ERG")
    box.fill("2.5")
    box.press("Enter")
    app.settle_editor()
    assert "ERG=2.5" in line(app, "sdef").upper()
    # ---- Reports: PTRAC switched on and a field typed
    open_tab(app, "Reports")
    b = open_block(app, "Reports", "PTRAC")
    b.locator(".card-on label").click()
    app.settle_editor()
    assert line(app, "ptrac") is not None
    open_block(app, "Reports", "PTRAC")
    box = field(app, "PTRAC", "EVENT")
    box.fill("SRC,COL")
    box.press("Enter")
    app.settle_editor()
    assert "EVENT=SRC,COL" in line(app, "ptrac").upper()
    # ---- Modifiers › Special: UNC both ways
    open_tab(app, "Modifiers")
    app.radio("mod-kind", "Special")
    row = app.page.locator('[id=\'{"p":"n","type":"unc"}\']')
    row.locator("label").filter(has_text="carry").click()
    app.settle_editor()
    assert re.search(r"^UNC:n\s+0\s+2R\s*$", app.editor_text(), re.M | re.I), app.editor_text()
    app.page.locator('[id=\'{"p":"n","type":"unc"}\'] label').filter(
        has_text="uncollided").click()
    app.settle_editor()
    assert not re.search(r"^UNC:n", app.editor_text(), re.M | re.I)
    # ---- Geometry › Boundary conditions: white, then none
    open_tab(app, "Geometry")
    app.page.locator("#bc-section").scroll_into_view_if_needed()
    ids = [r["id"] for r in rows(app, "bc-table")]
    app.page.locator("#bc-table td.dash-select-cell input").nth(ids.index(2)).check(force=True)
    app.wait_idle()
    app.page.locator("#bc-white").click()
    app.settle_editor()
    assert line(app, "+2 ") is not None
    app.page.locator("#bc-none").click()
    app.settle_editor()
    assert line(app, "+2 ") is None and line(app, "2  so") is not None


def test_burn_options_and_number_box_typed_back(app):
    app.set_editor(DECK.replace("nps  1e6", "kcode 100 1 5 20\nksrc 0 0 0\n"
                                "burn mat=1 time=30"))
    open_tab(app, "Materials")
    app.page.locator("#burn-section").scroll_into_view_if_needed()
    app.wait_idle()
    app.pick("burn-tier", "Tier 3")
    app.settle_editor()
    assert "BOPT=1 21 -1" in line(app, "burn ")
    box = app.page.locator("#burn-omit")
    box.fill("1 1 6014")
    box.press("Enter")
    app.settle_editor()
    assert "OMIT=1 1 6014" in line(app, "burn ")
    # the number box: 2 typed, the deck changed to 7 by hand, 2 typed again (Dash alone
    # compares the typed number with the one it last sent and sends nothing)
    power = app.page.locator("#burn-power")
    power.fill("2")
    power.press("Enter")
    app.settle_editor()
    assert "POWER=2" in line(app, "burn ")
    edit(app, "POWER=2", "POWER=7")
    assert app.prop("burn-power", "value") == 7
    power.fill("2")
    power.press("Enter")
    app.settle_editor()
    assert "POWER=2" in line(app, "burn "), line(app, "burn ")


def test_more_views_follow_the_deck(app):
    """Distributions, a material's density and the files a run needs, edited by hand while
    their tab is open."""
    app.set_editor(DECK)
    open_tab(app, "Source")
    names = lambda: [r["name"] for r in rows(app, "dl-list")]
    assert not any(n.startswith("D1") for n in names())
    edit(app, "erg=0.662", "erg=d1")
    edit(app, "m1   1001 2", "si1 h 0.1 1 2\nsp1 d 0 0.5 0.5\nm1   1001 2")
    assert any(n.startswith("D1") for n in names()), names()
    open_tab(app, "Materials")
    used = lambda: [r["used"] for r in rows(app, "mat-list")]
    assert used()[1] == "7.9"
    edit(app, "2  2 -7.9", "2  2 -7.8")
    assert used()[1] == "7.8", used()
    open_tab(app, "Run")
    files = lambda: " ".join(r["file"] for r in rows(app, "run-files"))
    assert "extra.i" not in files()
    edit(app, "nps  1e6", "nps  1e6\nread file=extra.i")
    assert "extra.i" in files(), rows(app, "run-files")
