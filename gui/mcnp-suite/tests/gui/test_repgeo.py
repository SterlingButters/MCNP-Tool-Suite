"""Geometry › Repeated structures: a pin from the form (geometry only: void regions), a
hand-written pin recognised, a lattice of them, elements picked (click, Shift-click, a
dragged box) and filled (mirrored), the background put back, the unit placed in a new box
cell and in a cell of the deck, one form open at a time, and axial zones at a
temperature."""
import re

DECK = """Repeated structures
1 0 -1 -2 3 imp:n=1 $ core region
2 0 1:2:-3 imp:n=0
c ---- guide tube: universe 7 (pin)
20  3 -1.0  -20      u=7 imp:n=1 $ guide tube
21  2 -6.5  20 -21   u=7 imp:n=1
22  3 -1.0  21       u=7 imp:n=1

1 cz 50
2 pz 20
3 pz -20
20 cz 0.56
21 cz 0.6

m1 92235 0.05 92238 0.95 8016 2 $ fuel
m2 40000 1 $ zircaloy
m3 1001 2 8016 1 $ water
nps 100
"""


def _fill(app, id, v):
    f = app.page.locator(f"#{id}")
    f.fill(str(v))
    f.press("Enter")
    app.wait_idle()


def _units(app):
    return {u: x["name"] for u, x in (app.prop("rg-model", "data") or {})["units"].items()}


def _lattice_rows(text, cell):
    m = re.search(rf"^{cell}\s+0 .*lat=1.*\n\s+fill=(\S+) (\S+) 0:0\n((?:\s{{5}}.*\n)+)", text,
                  re.M)
    assert m, text
    return [r.split() for r in m.group(3).strip("\n").split("\n")]


def _chip(app, name):
    return app.page.locator("#rg-library .rg-chip", has_text=name).first


def _el(app, pos):
    return app.page.locator(f'#rg-board [data-rg-pos="{pos}"]')


def test_pins_lattice_pick_and_fill(app):
    app.set_editor(DECK)
    app.tab("Geometry")
    app.page.locator("#rg-section").scroll_into_view_if_needed()
    assert _units(app) == {"7": "guide tube"}                  # recognised as a pin
    # a pin from the form: radii and region names only (materials: the Materials tab)
    app.page.locator("#rg-new-pin").click()
    app.wait_idle()
    rows = app.prop("rg-pin-rows", "data")
    assert [r["name"] for r in rows] == ["fuel", "gap", "clad", "coolant"]
    assert app.page.locator('#rg-pin-rows th[data-dash-column="mat"]').count() == 0
    # one form at a time: opening the lattice form closes the pin form
    app.page.locator("#rg-new-lat").click()
    app.wait_idle()
    assert app.visible("#rg-lat-form") and not app.visible("#rg-pin-form")
    app.page.locator("#rg-new-pin").click()
    app.wait_idle()
    assert app.visible("#rg-pin-form") and not app.visible("#rg-lat-form")
    # another ring, just outside the outermost radius (before the last, open region)
    app.page.locator("#rg-pin-addrow").click()
    app.wait_idle()
    more = app.prop("rg-pin-rows", "data")
    assert len(more) == 5 and more[-1]["name"] == "coolant"
    rs = [r["r"] for r in rows if r.get("r") not in (None, "")]
    assert more[-2]["r"] == round(max(rs) * 1.15, 4)
    app.page.locator("#rg-pin-rows td.dash-delete-cell").nth(3).click()   # and away again
    app.wait_idle()
    assert app.prop("rg-pin-rows", "data") == rows
    _fill(app, "rg-pin-name", "fuel pin")
    assert "cz 0.4096" in app.page.locator("#rg-pin-card").inner_text()
    app.page.locator("#rg-pin-write").click()
    app.settle_editor()
    text = app.editor_text()
    assert "c ---- fuel pin: universe 8 (pin)" in text, text
    assert re.search(r"^\d+\s+0\s+-\d+\s+u=8 imp:n=1 \$ fuel pin: fuel", text, re.M), text
    assert re.search(r"u=8 imp:n=1 \$ fuel pin: coolant", text), text
    assert app.prop("rg-sel", "data") == 8
    # in the world at once: the widest unit nothing holds, in the automatic box
    assert re.search(r"^c ---- auto box: \w[\w ]* in the world$", text, re.M), text
    assert "in the world in cell" in app.page.locator("#rg-msg").inner_text()
    # a lattice of it: 5 × 5, the fuel pin everywhere; the pitch suggested from the pin
    app.page.locator("#rg-new-lat").click()
    app.wait_idle()
    assert app.prop("rg-lat-bg", "value") == 8
    assert app.prop("rg-lat-pitch", "value") == 1.2635
    _fill(app, "rg-lat-name", "assembly A")
    _fill(app, "rg-lat-nx", 5)
    _fill(app, "rg-lat-ny", 5)
    _fill(app, "rg-lat-pitch", 1.26)
    assert "6.3 cm across" in app.page.locator("#rg-lat-note").inner_text()
    app.page.locator("#rg-lat-write").click()
    app.settle_editor()
    app.wait_idle()
    assert _units(app)["10"] == "assembly A" and app.prop("rg-sel", "data") == 10
    # the assembly holds the pins now: the automatic box holds it, resized to its window
    assert re.search(r"^c ---- auto box: assembly A in the world$", app.editor_text(), re.M)
    assert re.search(r"rpp -3\.15 3\.15 -3\.15 3\.15 ", app.editor_text())
    assert app.page.locator("#rg-board [data-rg-pos]").count() == 25
    lat = re.search(r"^(\d+)\s+0 .*lat=1 u=9", app.editor_text(), re.M).group(1)
    assert _lattice_rows(app.editor_text(), lat) == [["8"] * 5] * 5
    # a corner picked, the guide tube filled there, mirrored to all four
    app.radio("rg-mirror", "quarter")
    _el(app, "-2,-2").click()
    app.wait_idle()
    assert app.prop("rg-picked", "data") == ["-2,-2"]
    assert "1 element picked" in app.page.locator("#rg-pick-count").inner_text()
    app.pick("rg-with", "guide tube")
    app.page.locator("#rg-fill-els").click()
    app.settle_editor()
    app.wait_idle()
    rows = _lattice_rows(app.editor_text(), lat)
    assert rows[0] == rows[4] == ["7", "8", "8", "8", "7"] and rows[2] == ["8"] * 5, rows
    assert "4 elements" in app.page.locator("#rg-msg").inner_text()
    assert app.prop("rg-picked", "data") == ["-2,-2"]                  # the pick is kept
    # a box dragged over 2 × 2 (no mirror), then Shift-click one more
    app.radio("rg-mirror", "none")
    a, b = _el(app, "-1,1").bounding_box(), _el(app, "0,0").bounding_box()
    app.page.mouse.move(a["x"] + 3, a["y"] + 3)
    app.page.mouse.down()
    app.page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, steps=6)
    app.page.mouse.up()
    app.wait_idle()
    assert len(app.prop("rg-picked", "data")) == 4
    _el(app, "2,0").click(modifiers=["Shift"])
    app.wait_idle()
    assert len(app.prop("rg-picked", "data")) == 5
    app.page.locator("#rg-fill-els").click()
    app.settle_editor()
    app.wait_idle()
    rows = _lattice_rows(app.editor_text(), lat)
    # (the FILL array's rows run j upwards: rows[3] is j = 1)
    assert rows[3] == ["8", "7", "7", "8", "8"] and rows[2] == ["8", "7", "7", "8", "7"], rows
    # the background back in the picked ones
    app.page.locator("#rg-bg-els").click()
    app.settle_editor()
    app.wait_idle()
    rows = _lattice_rows(app.editor_text(), lat)
    assert rows[1] == rows[2] == rows[3] == ["8"] * 5, rows
    app.page.locator("#rg-unpick").click()
    app.wait_idle()
    assert app.prop("rg-picked", "data") == []
    # into the real world: a new box cell around it (the default), cut out of cell 1
    assert app.prop("rg-cell", "value") == "new"
    assert app.prop("rg-box-half", "value") == 3.15
    assert app.prop("rg-box-z0", "value") == -18 and app.prop("rg-box-z1", "value") == 18
    app.page.locator("#rg-fill").click()
    app.settle_editor()
    text = app.editor_text()
    box = re.search(r"^(\d+)\s+rpp -3\.15 3\.15 -3\.15 3\.15 -18 18", text, re.M)
    assert box, text
    assert re.search(rf"^1\s+0\s+-1 -2 3 {box.group(1)}\s+imp:n=1 \$ core region", text,
                     re.M), text
    assert re.search(rf"^\d+\s+0\s+-{box.group(1)}\s+fill=10 imp:n=1 \$ holds assembly A",
                     text, re.M), text
    assert "new cell" in app.page.locator("#rg-msg").inner_text()
    assert not app.errors


def test_edit_and_delete(app):
    app.set_editor(DECK)
    app.tab("Geometry")
    app.page.locator("#rg-section").scroll_into_view_if_needed()
    _chip(app, "guide tube").click()
    app.wait_idle()
    assert "guide tube" in app.page.locator("#rg-head").inner_text()
    assert "21 cz 0.6" in app.page.locator("#rg-cards").inner_text()
    # edit the hand-written pin: a thicker tube
    app.page.locator("#rg-edit").click()
    app.wait_idle()
    assert app.visible("#rg-pin-form") and app.prop("rg-pin-name", "value") == "guide tube"
    c = app.page.locator('#rg-pin-rows td[data-dash-column="r"]').nth(1)
    c.dblclick()
    app.page.keyboard.press("Control+A")
    app.page.keyboard.type("0.62")
    app.page.keyboard.press("Enter")
    app.wait_idle()
    app.page.locator("#rg-pin-write").click()
    app.settle_editor()
    text = app.editor_text()
    assert re.search(r"^21\s+cz 0\.62$", text, re.M) and "20     3 -1" in text, text
    assert re.search(r"^21\s+2 -6\.5\s", text, re.M), text          # materials kept
    # delete it
    app.page.locator("#rg-del").click()
    app.settle_editor()
    text = app.editor_text()
    assert "guide tube" not in text and not re.search(r"^2[01]\s+cz", text, re.M), text
    assert not app.errors


ASSEMBLY = DECK.replace(
    """c ---- guide tube: universe 7 (pin)""", """c ---- fuel pin: universe 8 (pin)
10  1 -10.4 -10      u=8 imp:n=1 $ fuel pin
11  2 -6.5  10 -11   u=8 imp:n=1
12  3 -1.0  11       u=8 imp:n=1
c ---- assembly: universes 9 (lattice), 10 (it and what's around it)
30  0  -30 31 -32 33  lat=1 u=9 imp:n=1 $ assembly lattice
     fill=-1:1 -1:1 0:0
     8 8 8
     8 7 8
     8 8 8
31  0  -34 35 -36 37  fill=9 u=10 imp:n=1 $ assembly
32  3 -1.0  34:-35:36:-37 u=10 imp:n=1 $ assembly: around
c ---- guide tube: universe 7 (pin)""").replace("""21 cz 0.6
""", """21 cz 0.6
10 cz 0.41
11 cz 0.475
30 px 0.63
31 px -0.63
32 py 0.63
33 py -0.63
34 px 1.89
35 px -1.89
36 py 1.89
37 py -1.89
""")


def _cell_in(app, table, column, row, value):
    c = app.page.locator(f'#{table} td[data-dash-column="{column}"]').nth(row)
    c.dblclick()
    app.page.keyboard.press("Control+A")
    if value == "":
        app.page.keyboard.press("Backspace")
    else:
        app.page.keyboard.type(str(value))
    app.page.keyboard.press("Enter")
    app.settle_editor()
    app.wait_idle()


def test_axial_zones(app):
    app.set_editor(ASSEMBLY)
    app.tab("Geometry")
    app.page.locator("#rg-section").scroll_into_view_if_needed()
    _chip(app, "assembly").click()
    app.wait_idle()
    # a stack of the assembly: two zones between -10 and 10, one below, one above
    app.page.locator("#rg-axial").click()
    app.wait_idle()
    assert app.visible("#rg-stk-form") and app.prop("rg-stk-name", "value") == "assembly by height"
    _fill(app, "rg-stk-lo", -10)
    _fill(app, "rg-stk-hi", 10)
    _fill(app, "rg-stk-n", 2)
    assert "4 zones of assembly" in app.page.locator("#rg-stk-note").inner_text()
    app.page.locator("#rg-stk-write").click()
    app.settle_editor()
    app.wait_idle()
    text = app.editor_text()
    assert "c ---- assembly by height: axial zones of assembly (universe 10)" in text, text
    assert re.search(r"fill=10 u=\d+ imp:n=1 \$ assembly, zone 1$", text, re.M), text
    s = app.prop("rg-sel", "data")
    assert _units(app)[str(s)] == "assembly by height" and app.visible("#rg-stack")
    assert len(app.prop("rg-zones", "data")) == 4
    assert app.page.locator("#rg-board .rg-band").count() == 4
    # zones 2 and 3 at 900 K: tick 3, type 900 on 2
    boxes = app.page.locator("#rg-zones td.dash-select-cell input")
    boxes.nth(2).check()
    app.wait_idle()
    _cell_in(app, "rg-zones", "T", 1, 900)
    text = app.editor_text()
    assert "c      zone 2 at 900 K" in text and "c      zone 3 at 900 K" in text, text
    assert re.search(r"^c ---- m\d+: m1 at 900 K", text, re.M), text
    assert "92235.82c" in text and "tmp=7.7556e-08" in text, text
    assert "is a copy of universe 10 at 900 K" in text
    assert "zones 2, 3: 900 K" in app.page.locator("#rg-msg").inner_text()
    assert [r["T"] for r in app.prop("rg-zones", "data")] == [None, 900, 900, None]
    assert "900 K" in app.page.locator("#rg-board").inner_text()
    assert not app.visible("#rg-stale")
    # the base changed by hand (the coolant's density): its zone copies are stale until
    # rebuilt from it
    app.set_editor(app.editor_text().replace("12  3 -1.0  11       u=8",
                                             "12  3 -0.9  11       u=8"))
    app.wait_idle()
    assert app.visible("#rg-stale")
    app.page.locator("#rg-rebuild").click()
    app.settle_editor()
    app.wait_idle()
    assert "Zone copies rebuilt from the base" in app.page.locator("#rg-msg").inner_text()
    assert not app.visible("#rg-stale")
    # move a plane (zone 2 now ends at 2), split zone 3, merge it back
    _cell_in(app, "rg-zones", "hi", 1, 2)
    assert "zone 2 now ends at 2 cm" in app.page.locator("#rg-msg").inner_text()
    assert re.search(r"^\d+\s+pz 2$", app.editor_text(), re.M)
    app.page.locator("#rg-split").click()
    app.settle_editor()
    app.wait_idle()
    assert len(app.prop("rg-zones", "data")) == 5                    # zone 3 split
    assert [r["T"] for r in app.prop("rg-zones", "data")] == [None, 900, 900, 900, None]
    app.page.locator("#rg-zones td.dash-delete-cell").nth(3).click()
    app.settle_editor()
    app.wait_idle()
    assert len(app.prop("rg-zones", "data")) == 4
    # back to as built: the materials at 900 K go
    boxes = app.page.locator("#rg-zones td.dash-select-cell input")
    for k in range(4):
        if boxes.nth(k).is_checked():
            boxes.nth(k).uncheck()
    app.wait_idle()
    for k, r in enumerate(app.prop("rg-zones", "data")):
        if r["T"] is not None:
            _cell_in(app, "rg-zones", "T", k, "")
    text = app.editor_text()
    assert " at 900 K" not in text and "tmp=" not in text, text
    # the core cell holds the stack
    app.pick("rg-cell", "cell 1")
    app.page.locator("#rg-fill").click()
    app.settle_editor()
    assert re.search(rf"^1 0 -1 -2 3 imp:n=1 fill={s} \$ core region", app.editor_text(), re.M)
    assert not app.errors


def test_a_lattice_of_layers(app):
    """The assembly given three layers in its form; the board shows one layer or every
    layer (the elements they differ in hatched), and Fill changes the layer shown."""
    app.set_editor(ASSEMBLY)
    app.tab("Geometry")
    app.page.locator("#rg-section").scroll_into_view_if_needed()
    _chip(app, "assembly").click()
    app.wait_idle()
    assert not app.visible("#rg-layer-box")                    # one layer: no picker
    app.page.locator("#rg-edit").click()
    app.wait_idle()
    assert app.prop("rg-lat-nz", "value") == 1
    _fill(app, "rg-lat-nz", 3)
    _fill(app, "rg-lat-hz", 10)
    assert "30 cm tall (3 layers)" in app.page.locator("#rg-lat-note").inner_text()
    app.page.locator("#rg-lat-write").click()
    app.settle_editor()
    app.wait_idle()
    text = app.editor_text()
    assert re.search(r"fill=-1:1 -1:1 -1:1", text) and re.search(r"pz -15\s+\$ window", text)
    assert app.visible("#rg-layer-box") and app.prop("rg-layer", "value") == "all"
    labels = [o["label"] for o in app.prop("rg-layer", "options")]
    assert labels[0] == "every layer" and labels[1].startswith("k=1") and "top" in labels[1]
    # the top layer: its centre element becomes fuel
    app.pick("rg-layer", "top")
    _el(app, "0,0").click()
    app.wait_idle()
    app.pick("rg-with", "fuel pin")
    app.page.locator("#rg-fill-els").click()
    app.settle_editor()
    app.wait_idle()
    assert "of layer k=1" in app.page.locator("#rg-msg").inner_text()
    m = re.search(r"fill=-1:1 -1:1 -1:1\n((?:\s{5}.*\n){9})", app.editor_text())
    rows = [r.split() for r in m.group(1).strip("\n").split("\n")]
    assert rows[4] == ["8", "7", "8"] and rows[7] == ["8", "8", "8"], rows   # k=0, k=1
    # every layer: the centre differs between them, so it is hatched
    app.pick("rg-layer", "every layer")
    assert "rg-mixed" in (_el(app, "0,0").get_attribute("class") or "")
    assert "rg-mixed" not in (_el(app, "1,1").get_attribute("class") or "")
    assert not app.errors
