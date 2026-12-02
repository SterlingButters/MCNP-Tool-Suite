"""Materials › Depletion (BURN): a material set to burn makes the card (after KSRC); steps
added and typed; the power typed; the deck edited by hand comes back to the controls;
MATMOD kept through edits; the card removed."""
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
