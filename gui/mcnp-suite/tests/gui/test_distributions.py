"""Source › Distributions: the list and values side by side, the editor (spaced values, an
equation, MCNP functions, typed columns), the library, and SDEF fields picking them."""
import re

DECK = """Distributions
1 1 -1.0 -1 imp:n=1
2 0 1 imp:n=0

1 so 20

mode n
sdef erg=d1
si1 h 0 1 2 5
sp1 d 0 0.5 0.3 0.2
m1 1001 2 8016 1
nps 100
"""


def _names(app):
    return [r["name"] for r in app.prop("dl-list", "data")]


def test_list_view_and_edit_a_deck_distribution(app):
    app.set_editor(DECK)
    app.tab("Source")
    assert _names(app)[0] == "D1"
    app.page.locator('#dl-list td.dash-select-cell input').first.click()
    app.wait_idle()
    assert [r["sp"] for r in app.prop("dl-values", "data")] == ["0", "0.5", "0.3", "0.2"]
    assert "SI1 H 0 1 2 5" in app.page.locator("#dl-card").inner_text()
    assert app.visible("#dl-plot")
    # edit it: typed columns are editable, the new values go back to D1
    app.page.locator("#dl-edit").click()
    app.wait_idle()
    c = app.page.locator('#dl-values td[data-dash-column="sp"]').nth(3)
    c.dblclick()
    app.page.keyboard.press("Control+A")
    app.page.keyboard.type("0.6")
    app.page.keyboard.press("Enter")
    app.wait_idle()
    app.page.locator("#dl-write").click()
    app.settle_editor()
    assert re.search(r"^SP1 D 0 0\.357143 0\.214286 0\.428571$", app.editor_text(), re.M), \
        app.editor_text()
    assert not app.errors


def test_new_from_an_equation_saved_and_used_by_sdef(app):
    app.set_editor(DECK)
    app.tab("Source")
    app.page.locator("#dl-new").click()
    app.wait_idle()
    assert app.visible("#dl-editor") and app.prop("dl-sp-eq", "value").startswith("e^{-E/a}")
    # the Maxwell preset: equation, variable and parameters
    app.pick("dl-sp-preset", "Maxwell fission spectrum")
    assert app.prop("dl-sp-eq", "value") == r"\sqrt{E}e^{-E/a}"
    assert app.prop("dl-sp-params", "data") == [{"name": "a", "value": 1.2895}]
    # a preset for the bias (SB) too: its own equation and parameters
    app.radio("dl-sb-from", "equation")
    app.pick("dl-sb-preset", "Maxwell fission spectrum")
    assert app.prop("dl-sb-eq", "value") == r"\sqrt{E}e^{-E/a}"
    assert app.prop("dl-sb-params", "data") == [{"name": "a", "value": 1.2895}]
    app.radio("dl-sb-from", "none")
    for id, v in (("dl-count", "8"), ("dl-name", "Maxwell test")):
        f = app.page.locator(f"#{id}")
        f.fill(v)
        f.press("Enter")
        app.wait_idle()
    assert len(app.prop("dl-values", "data")) == 9
    assert "H · 9 edges" in app.page.locator("#dl-detail").inner_text()
    app.page.locator("#dl-save").click()
    app.wait_idle()
    assert "Saved Maxwell test" in app.page.locator("#dl-msg").inner_text()
    assert "Maxwell test" in _names(app)
    app.page.locator("#dl-close").click()
    app.wait_idle()
    # SDEF takes only the deck's: the library one is refused until it is added
    field = app.page.locator('[id*="\\"card\\":\\"SDEF\\""][id*="\\"f\\":\\"ERG\\""]')
    field.evaluate("e => e.closest('details').open = true")     # (the Source cards start closed)
    before = app.editor_text()
    field.fill("D7")
    field.press("Enter")
    app.wait_idle()
    assert app.editor_text() == before and "D7 isn't in the deck" in app.status()
    row = app.page.locator('#dl-list tr').filter(
        has=app.page.get_by_text("Maxwell test", exact=True))
    row.locator("td.dash-select-cell input").click()
    app.wait_idle()
    app.page.locator("#dl-add").click()
    app.settle_editor()
    text = app.editor_text()
    assert "SC2 Maxwell test" in text and re.search(r"^SP2 D 0 ", text, re.M)
    field.fill("D2")
    field.press("Enter")
    app.settle_editor()
    assert re.search(r"(?i)^sdef .*erg=d2", app.editor_text(), re.M)
    # the library item can go
    row = app.page.locator('#dl-list tr').filter(
        has=app.page.get_by_text("Maxwell test", exact=True))
    row.locator("td.dash-select-cell input").click()
    app.wait_idle()
    app.page.locator("#dl-del").click()
    app.wait_idle()
    assert "Maxwell test" not in _names(app)
    assert not app.errors


def test_mcnp_function_and_errors(app):
    app.set_editor(DECK)
    app.tab("Source")
    app.page.locator("#dl-new").click()
    app.wait_idle()
    app.radio("dl-si-from", "none")
    app.radio("dl-sp-from", "MCNP function")
    app.pick("dl-fn", "Watt")
    # its density in the equation box, its parameters in the equation's table
    assert app.visible("#dl-sp-eq-row") and "dl-fnmode" in app.prop("dl-sp-eqbox", "className")
    assert app.prop("dl-sp-params", "data") == [{"name": "a", "value": 0.965},
                                                {"name": "b", "value": 2.29}]
    assert app.page.locator("#dl-card").inner_text().strip().endswith("SP2 -3 0.965 2.29")
    c = app.page.locator('#dl-sp-params td[data-dash-column="value"]').nth(1)
    c.dblclick()
    app.page.keyboard.press("Control+A")
    app.page.keyboard.type("2.5")
    app.page.keyboard.press("Enter")
    app.wait_idle()
    assert app.page.locator("#dl-card").inner_text().strip().endswith("SP2 -3 0.965 2.5")
    app.radio("dl-sp-from", "equation")
    app.radio("dl-si-from", "spaced")
    f = app.page.locator("#dl-lo")
    f.fill("5")
    f.press("Enter")
    f = app.page.locator("#dl-hi")
    f.fill("1")
    f.press("Enter")
    app.wait_idle()
    assert "'to' must be above 'from'" in app.page.locator("#dl-err").inner_text()
    assert not app.errors


def test_dependent_distribution(app):
    """A DS: the energy from D2 or D3 by the position's bin, SDEF linked ERG=FPOS=D4."""
    app.set_editor(DECK.replace("sdef erg=d1", "sdef pos=d5 erg=d1").replace(
        "nps", "si5 L 0 0 0 1 0 0\nsp5 1 1\nsi2 L 1\nsp2 1\nsi3 L 2\nsp3 1\nnps"))
    app.tab("Source")
    app.page.locator("#dl-new").click()
    app.wait_idle()
    app.radio("dl-kind", "depends on another variable (DS)")
    assert app.visible("#dl-ds-block") and not app.visible("#dl-indep-block")
    assert app.prop("dl-save", "disabled")
    app.page.locator("#dl-ds-addrow").click()
    app.wait_idle()
    assert [r["when"] for r in app.prop("dl-ds-rows", "data")] == ["1", "2"]
    for k, d in ((0, "D2"), (1, "D3")):
        app.page.locator('#dl-ds-rows td[data-dash-column="then"]').nth(k).click()
        app.page.wait_for_timeout(200)
        app.page.locator(".dash-dropdown-option, .Select-option").filter(
            has_text=d).first.click()
        app.wait_idle()
    assert "MCNP samples POS first" in app.page.locator("#dl-ds-note").inner_text()
    app.page.locator("#dl-write").click()
    app.settle_editor()
    text = app.editor_text()
    n = re.search(r"(?im)^DS(\d+) S 2 3", text)
    assert n and re.search(rf"(?i)erg=fpos=d{n.group(1)}", text), text
    assert not app.errors
