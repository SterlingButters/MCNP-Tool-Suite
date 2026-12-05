"""Geometry › Cells and surfaces (dependents, precedents, renumbering) and Source › KSRC
points in the fuel."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_refs import DECK, LAT  # noqa: E402


def test_dependents_precedents_and_renumbering(app):
    app.set_editor(DECK)
    app.tab("Geometry")
    app.radio("ref-kind", "Surface")
    app.pick("ref-id", "1 · so", exact=False)
    app.page.locator("#ref-dep").click()
    app.wait_idle()
    tree = app.page.locator("#ref-tree").inner_text()
    assert "What uses surface 1" in tree and "cell 1 · fuel" in tree and "complement #" in tree
    app.page.locator("#ref-prec").click()
    app.wait_idle()
    assert "What surface 1 is built from: nothing" in app.page.locator("#ref-tree").inner_text()
    # renumber cell 1: a number in use is refused, a free one shows its lines first
    app.radio("ref-kind", "Cell")
    app.pick("ref-id", "1 · fuel")
    box = app.page.locator("#ref-new")
    box.fill("2")
    box.press("Enter")
    app.wait_idle()
    assert "already in the deck" in app.page.locator("#ref-preview").inner_text()
    assert app.page.locator("#ref-go").is_disabled()
    box.fill("101")
    box.press("Enter")
    app.wait_idle()
    prev = app.page.locator("#ref-preview").inner_text()
    assert "1 cell: 1→101 · 8 lines change" in prev and "#101" in prev
    app.page.locator("#ref-go").click()
    app.settle_editor()
    text = app.editor_text()
    assert "F4:n 101 2 (101 2) T" in text and text.split("\n")[1].startswith("101 ")
    assert app.prop("ref-id", "value") == 101
    # a range of surfaces
    app.radio("ref-kind", "Surface")
    app.radio("ref-how", "a range")
    for id, v in (("ref-lo", 1), ("ref-hi", 5), ("ref-start", 201)):
        f = app.page.locator(f"#{id}")
        f.fill(str(v))
        f.press("Enter")
        app.wait_idle()
    assert "4 surfaces: 1→201, 2→202, 3→203, 5→204" in app.page.locator("#ref-preview").inner_text()
    app.page.locator("#ref-go").click()
    app.settle_editor()
    assert "F2:n 202 (204 < 4)" in app.editor_text()
    assert not app.errors


def test_ksrc_points(app):
    app.set_editor(LAT)
    app.tab("Source")
    assert app.prop("ks-mats", "value") == [1]
    kcode = app.page.locator("details.card-block", has=app.page.locator(
        ".card-head", has_text="KCODE"))
    kcode.locator(":scope > summary").click()            # (the Sources tab's blocks start closed)
    f = app.page.locator("#ks-spacing")
    f.fill("0.1")
    f.press("Enter")
    app.page.locator("#ks-go").click()
    app.page.wait_for_function(
        "() => (document.querySelector('#ks-status') || {}).innerText.includes('fuel cell')",
        timeout=60000)
    assert "9 points in 9 fuel cell instances" in app.page.locator("#ks-status").inner_text()
    assert "< 3[-1,-1,0]" in app.page.locator("#ks-preview").inner_text()
    app.page.locator("#ks-write").click()
    app.settle_editor()
    text = app.editor_text()
    assert text.count("$ 1 (u=1) < 3[") == 9 and "\nKSRC " in text
    # KSRC is inside the KCODE card's block (not a block of its own): shown, typed
    assert kcode.locator("#ks-card").count() == 1 and kcode.locator("#ks-go").count() == 1
    assert "● 9 points in the deck" in app.page.locator("#ks-card").inner_text()
    assert not app.page.locator("#cards-Sources .card-head", has_text="KSRC").count()
    box = app.page.locator("#ks-entries")
    box.fill("0 0 0  1 1 1")
    box.press("Enter")
    app.settle_editor()
    assert "KSRC 0 0 0 1 1 1" in app.editor_text()
    assert "● 2 points in the deck" in app.page.locator("#ks-card").inner_text()
    box.fill("0 0")                                                    # not triples
    box.press("Enter")
    app.wait_idle()
    assert "triples" in app.page.locator("#ks-entries-msg").inner_text()
    assert "KSRC 0 0 0 1 1 1" in app.editor_text()
    assert not app.errors
