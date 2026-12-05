"""Materials › Depletion & Activation. BURN: a material set to burn makes the card (after KSRC); steps
added and typed; the power typed; the deck edited by hand comes back to the controls;
MATMOD kept through edits; the card removed. ACT: each control writes its keyword, a
plain-SDEF deck's notes. The picked material's banner stays in view."""
from test_editor_tallies import table_pick

DECK = """burn
1 1 -10.4 -1 imp:n=1 $ fuel
2 2 -1.0 1 -2 imp:n=1 $ water
3 0 2 imp:n=0

1 cz 0.41
2 rpp -0.63 0.63 -0.63 0.63 -50 50

m1 92235.80c 0.04 92238.80c 0.96 8016.80c 2
m2 1001.80c 2 8016.80c 1
kcode 1000 1 10 50
ksrc 0 0 0
"""


def _burn(app):
    return next((ln for ln in app.editor_text().splitlines()
                 if ln.upper().startswith("BURN ")), None)


def _cell(app, table, row, column):
    return app.page.locator(f'#{table} td[data-dash-column="{column}"]').nth(row)


def _type(app, table, row, column, text):
    c = _cell(app, table, row, column)
    c.dblclick()
    app.page.keyboard.press("Control+A")
    app.page.keyboard.type(text)
    app.page.keyboard.press("Enter")
    app.wait_idle()
    app.settle_editor()


def test_burn_card(app):
    app.set_editor(DECK)
    if app.side_title() != "Materials":
        app.tab("Materials")
    app.page.locator("#burn-section").scroll_into_view_if_needed()
    app.wait_idle()
    assert _burn(app) is None and app.prop("burn-steps", "data") == []
    # M1 burned: the card appears after KSRC
    table_pick(app, "burn-mats", 0, "role", "burned")
    app.settle_editor()
    lines = app.editor_text().splitlines()
    assert lines[lines.index("ksrc 0 0 0") + 1] == "BURN MAT=1", lines
    app.page.locator("#burn-add").click()
    app.settle_editor()
    app.page.locator("#burn-add").click()
    app.settle_editor()
    assert _burn(app) == "BURN MAT=1 TIME=30 30"
    _type(app, "burn-steps", 1, "pfrac", "0")
    assert _burn(app) == "BURN MAT=1 TIME=30 30 PFRAC=1 0"
    box = app.page.locator("#burn-power")
    box.fill("0.02")
    box.press("Enter")
    app.wait_idle()
    app.settle_editor()
    assert _burn(app) == "BURN MAT=1 TIME=30 30 PFRAC=1 0 POWER=0.02"
    # the deck edited by hand: the controls follow, MATMOD is kept through an edit
    app.set_editor(app.editor_text().replace(
        _burn(app), "burn time=10 20 power=5 mat=1 -2 matmod=1 1 1 1 1 8016 0.1 bopt=1 -24 1"))
    assert [r["role"] for r in app.prop("burn-mats", "data")] == ["burn", "heat"]
    assert [r["days"] for r in app.prop("burn-steps", "data")] == [10, 20]
    assert app.prop("burn-power", "value") == 5 and app.prop("burn-tier", "value") == 20
    assert app.prop("burn-order", "value") == 4 and app.prop("burn-each", "value") == ["each"]
    box.fill("6")
    box.press("Enter")
    app.wait_idle()
    app.settle_editor()
    assert "POWER=6" in _burn(app) and "MATMOD=1 1 1 1 1 8016 0.1" in _burn(app)
    app.page.locator("#burn-remove").click()
    app.settle_editor()
    assert _burn(app) is None


def _act(app):
    return next((ln for ln in app.editor_text().splitlines()
                 if ln.lower().startswith("act")), None)


def test_act_card_and_the_banner(app):
    app.set_editor(DECK.replace("kcode 1000 1 10 50\nksrc 0 0 0\n", "mode n p\nsdef erg=14\n"))
    if app.side_title() != "Materials":
        app.tab("Materials")
    # the material picked for assigning, in view at the pane's bottom wherever it scrolls
    app.page.locator("#mat-list td.dash-select-cell input").nth(1).click()
    app.wait_idle()
    app.page.locator("#ca-table td.dash-select-cell input").first.click()
    app.wait_idle()
    app.page.locator("#act-block").scroll_into_view_if_needed()
    app.wait_idle()
    banner = app.page.locator("#ca-banner")
    assert banner.is_visible() and banner.inner_text().startswith("M2")
    assert "to cell 1" in banner.inner_text()
    pane = app.box("#panel-Materials")
    b = app.box("#ca-banner")
    assert b["y"] + b["height"] <= pane["y"] + pane["height"] + 1
    assert _act(app) is None and app.prop("act-fission", "value") == ["n"]
    app.radio("act-nonfiss", "gammas")
    app.settle_editor()
    assert _act(app) == "ACT NONFISS=p"
    app.pick("act-dg", "lines")
    app.settle_editor()
    assert _act(app) == "ACT NONFISS=p DG=lines"
    box = app.page.locator("#act-pecut")
    box.fill("0.05")
    box.press("Enter")
    app.wait_idle()
    app.settle_editor()
    app.page.locator("#act-dgeb-add").click()
    app.settle_editor()
    assert _act(app) == "ACT NONFISS=p DG=lines PECUT=0.05 DGEB=1 2"
    assert app.prop("act-dgeb", "data") == [{"w": 1, "e": 2}]
    # the deck edited by hand: the controls follow; a KCODE deck's notes
    app.set_editor(app.editor_text().replace(_act(app), "act fission=all dn=model dnbias=3")
                   .replace("sdef erg=14", "kcode 1000 1 10 50"))
    assert app.prop("act-fission", "value") == ["n", "p", "e", "f", "a"]
    assert app.prop("act-dn", "value") == "model" and app.prop("act-dnbias", "value") == 3
    notes = app.page.locator("#act-notes").inner_text()
    assert "DNBIAS is not allowed in a KCODE problem" in notes and "betas" in notes
    app.page.locator("#act-remove").click()
    app.settle_editor()
    assert _act(app) is None
    assert not app.errors
