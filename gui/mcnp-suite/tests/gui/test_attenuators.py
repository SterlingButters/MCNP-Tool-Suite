"""Attenuator sets in the Modifiers tab: layers from the material library (their density
filled in, px computed), saved, then put on a tally from the Tallies table: the FM card
written and the layers' M cards added to the deck."""
import re

from test_editor_tallies import table_pick
from test_panels import cell, rows

DECK = """attenuators
1 1 -1.0 -1 imp:n=1
2 0 1 imp:n=0

1 so 10

mode n
sdef erg=1
m1 1001 2 8016 1
F5:n 0 0 20 0.5
nps 100
"""


def test_make_and_apply_an_attenuator(app):
    app.set_editor(DECK)
    app.tab("Modifiers")
    app.radio("mod-kind", "Attenuators")
    app.page.locator("#mod-new").click()
    app.wait_idle()
    assert app.visible("#ed-attenuator") and len(rows(app, "ed-a-layers")) == 1
    table_pick(app, "ed-a-layers", 0, "material", "Lead · 11")
    layer = rows(app, "ed-a-layers")[0]
    assert layer["density"] > 11 and layer["px"] == round(-layer["density"] * 1.0, 6)
    c = cell(app, "ed-a-layers", 0, "thickness")
    c.click()
    app.page.keyboard.type("0.5")
    app.page.keyboard.press("Enter")
    app.wait_idle()
    assert rows(app, "ed-a-layers")[0]["px"] == round(-layer["density"] * 0.5, 6)
    app.page.locator("#ed-a-add").click()
    app.wait_idle()
    table_pick(app, "ed-a-layers", 1, "material", "Polyethylene")
    assert "FMn 1 -1 m1" in app.page.locator("#ed-preview").inner_text()
    app.page.locator("#ed-name").fill("Pb + poly")
    app.page.locator("#ed-save").click()
    app.wait_idle()
    assert "Saved Pb + poly" in app.page.locator("#ed-message").inner_text()
    assert app.prop("mod-pick", "data") == "Pb + poly"
    assert [r["mat"] for r in rows(app, "mod-def")][0] == "Lead"
    assert "m1 = Lead" in app.page.locator("#mod-card").inner_text()
    # the Tallies tab's attenuator table offers it; picking writes the card
    app.tab("Tallies")
    assert [c["id"] for c in app.prop("ta-attenuator", "columns")] == ["tally", "attenuator",
                                                                       "units"]
    table_pick(app, "ta-attenuator", 0, "attenuator", "Pb + poly")
    app.settle_editor()
    text = app.editor_text()
    assert re.search(r"^M2\b.*\$\s*Lead", text, re.M | re.I), text
    assert re.search(r"^FM5\s+1\s+-1\s+2\s+-5\.6\d*\s+3\s", text, re.M), text
    assert rows(app, "ta-attenuator")[0]["attenuator"] == "Pb + poly"
