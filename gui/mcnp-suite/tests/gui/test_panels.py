"""Materials, Modifiers / Responses, Source, Physics, Variance Reduction, Parameterization."""
import re

import pytest


def rows(app, table):
    return app.prop(table, "data") or []


def cell(app, table, row, col):
    # fixed columns (the tally table) leave hidden 'phantom' copies of every cell
    return app.page.locator(f'#{table} td[data-dash-column="{col}"]:not(.phantom-cell)').nth(row)


def edit_cell(app, table, row, col, value):
    cell(app, table, row, col).click()
    app.page.keyboard.type(str(value))             # typing on a selected cell replaces it
    app.page.keyboard.press("Enter")
    app.settle_editor()


def tick(app, table, row):
    """Tick (or untick) a row's box, as shown."""
    app.page.locator(f"#{table} td.dash-select-cell input").nth(row).click()
    app.wait_idle()


def menu_filter(app, table, col, *labels):
    """Pick ``labels`` in a column's menu filter (assets/tables.js; none: any)."""
    app.page.locator(f'#{table} th.dash-filter[data-dash-column="{col}"] .ddf-btn').click()
    menu = app.page.locator(".ddf-menu")
    for lab in labels or ("any",):
        menu.locator(".ddf-item").filter(has=app.page.get_by_text(lab, exact=True)).first.click()
        app.wait_idle(200)
    app.page.keyboard.press("Escape")
    app.wait_idle()


def block(app, tab, head):
    """The card block whose head is exactly ``head``."""
    return app.page.locator(f"#cards-{tab} .card-block").filter(
        has=app.page.locator(".card-head", has_text=head).filter(
            has=app.page.get_by_text(head, exact=True))).first


# ------------------------------------------------------------------ Materials
def test_material_library_into_deck(app):
    app.tab("Materials")
    assert len(rows(app, "lib-list")) > 100
    assert app.page.locator("#lib-select").is_disabled()
    f = app.page.locator('#lib-list th.dash-filter[data-dash-column="name"] input[type=text]')
    f.fill("Concrete, Portland")
    f.press("Enter")
    app.page.wait_for_timeout(300)
    cell(app, "lib-list", 0, "name").click()          # a click shows it …
    app.wait_idle()
    assert len(rows(app, "lib-comp")) > 3
    assert app.page.locator("#lib-select").is_disabled()
    tick(app, "lib-list", 0)                           # … a tick picks it for the buttons
    assert "Concrete" in app.page.locator("#lib-picked").inner_text()
    assert app.page.locator("#lib-select").inner_text() == "Add to Deck as M2"
    assert not app.page.locator("#lib-select").is_disabled()
    # the buttons sit under both tables: a third each, New material under them
    acts = [app.box(f"#{i}") for i in ("lib-dup", "lib-del", "lib-select")]
    assert app.box("#lib-select")["y"] > app.box("#lib-comp")["y"] + app.box("#lib-comp")["height"]
    assert max(abs(b["width"] - acts[0]["width"]) for b in acts) < 2
    assert len({round(b["y"]) for b in acts}) == 1
    new = app.box("#nm-new")
    assert new["y"] > acts[0]["y"] + acts[0]["height"]
    assert new["width"] > 2.8 * acts[0]["width"]
    # the row ticks are squares the size of every checkbox (--check), inside the row
    box = app.box("#lib-list td.dash-select-cell input")
    row_h = app.box("#lib-list td.dash-select-cell")["height"]
    assert abs(box["width"] - box["height"]) < 0.5 and abs(box["height"] - 20) < 1.5
    assert box["height"] < row_h
    app.page.locator("#lib-select").click()
    app.settle_editor()
    text = app.editor_text()
    assert re.search(r"^m2\s", text, re.M | re.I), text
    assert "Added M2" in app.status()
    # the deck's materials: a table (number, name) with a single pick; the new one is
    # picked, said under the table
    assert [r["card"] for r in rows(app, "mat-list")] == ["M1", "M2"]
    assert app.prop("mat-select", "data") == 2
    assert app.prop("mat-list", "selected_row_ids") == [2]
    assert "selected M2 · Concrete" in app.page.locator("#mat-picked").inner_text()
    # its name is the M card's $ comment: edit it in the table
    edit_cell(app, "mat-list", 1, "label", "Concrete wall")
    assert re.search(r"^M2 .*\$ Concrete wall$", app.editor_text(), re.M | re.I)
    assert "M2 · Concrete wall" in app.page.locator("#mat-picked").inner_text()
    # Cell assignments: the void cells, all of them, get M2 at the library's density
    assert app.prop("ca-rho", "value") == pytest.approx(2.3, rel=0.05)
    app.page.locator("#ca-section").evaluate("e => e.scrollIntoView({block: 'start'})")
    menu_filter(app, "ca-table", "material", "void")
    shown = rows(app, "ca-table")
    assert shown and all(r["material"] == "void" for r in shown)
    live = [r["cell"] for r in shown if r["kind"] == "cell"]
    app.page.locator("#ca-all").click()
    app.wait_idle()
    assert app.prop("ca-table", "selected_row_ids") == [r["id"] for r in shown]
    picked = app.page.locator("#ca-count").inner_text()
    assert picked.startswith("You have selected cell") and "M2 · Concrete wall" in picked
    app.page.locator("#ca-go").click()
    app.settle_editor()
    text = app.editor_text()
    for c in live:
        assert re.search(rf"^{c}\s+2\s+-2\.3", text, re.M), text
    # the filter now shows no void cell; Make void on the M2 cells puts them back
    assert rows(app, "ca-table") == []
    app.page.locator("#ca-section").evaluate("e => e.scrollIntoView({block: 'start'})")
    menu_filter(app, "ca-table", "material", "M2 · Concrete wall")   # void or M2
    assert "void, M2" in app.prop("ca-table", "filter_query")
    assert sorted(r["cell"] for r in rows(app, "ca-table")) == sorted(live)
    menu_filter(app, "ca-table", "material", "void")                 # (a click: off again)
    assert sorted(r["cell"] for r in rows(app, "ca-table")) == sorted(live)
    app.page.locator("#ca-all").click()
    app.wait_idle()
    app.page.locator("#ca-void").click()
    app.settle_editor()
    assert re.search(r"^2\s+0\s+1 -2", app.editor_text(), re.M), app.editor_text()
    assert "→ void" in app.status()


def test_material_composition_filter(app):
    app.tab("Materials")
    f = app.page.locator("#lib-filter")
    f.fill("B-10 > 0.01 atom")
    f.press("Enter")
    app.wait_idle()
    n = len(rows(app, "lib-list"))
    assert 0 < n < 50, n
    f.fill("nonsense >>")
    f.press("Enter")
    app.wait_idle()
    assert "can't read" in app.page.locator("#lib-filter-msg").inner_text()


def test_material_user_copy_edit(app):
    app.tab("Materials")
    k = next(i for i, r in enumerate(rows(app, "lib-list")) if r["user"] == "no")
    first = rows(app, "lib-list")[k]           # (other tests may have made materials of yours)
    # a built-in material can't be renamed: the table snaps back and says why
    edit_cell(app, "lib-list", k, "name", "Renamed")
    assert rows(app, "lib-list")[k]["name"] == first["name"]
    assert "built in" in app.page.locator("#lib-msg").inner_text()
    tick(app, "lib-list", k)
    app.page.locator("#lib-dup").click()
    app.wait_idle()
    assert app.prop("lib-list", "selected_row_ids") == [first["id"]]   # (ticks stay put)
    tick(app, "lib-list", [r["id"] for r in rows(app, "lib-list")].index(first["id"]))
    assert app.prop("lib-list", "selected_row_ids") == []
    mine = next(r for r in rows(app, "lib-list") if r["user"] == "yes")
    i = rows(app, "lib-list").index(mine)
    # name and density are edited in the list itself
    edit_cell(app, "lib-list", i, "name", "My test material")
    assert any(r["name"] == "My test material" for r in rows(app, "lib-list"))
    i = [r["name"] for r in rows(app, "lib-list")].index("My test material")
    edit_cell(app, "lib-list", i, "rho", "2.5")
    assert next(r for r in rows(app, "lib-list") if r["name"] == "My test material")["rho"] == 2.5
    # your own material's composition: add a nuclide in the empty last row
    cell(app, "lib-list", i, "name").click()
    app.wait_idle()
    comp = rows(app, "lib-comp")
    assert comp[-1]["key"] == "new" and not comp[-1]["nuclide"]
    last = len(comp) - 1
    for col, v in (("nuclide", "B-10"), ("w", "0.01")):
        c = cell(app, "lib-comp", last, col)
        c.dblclick()
        app.page.keyboard.press("Control+A")
        app.page.keyboard.type(v)
        app.page.keyboard.press("Enter")
        app.wait_idle()
    comp = rows(app, "lib-comp")
    assert any(r["nuclide"] == "B-10" and float(r["w"]) == pytest.approx(0.01) for r in comp)
    assert comp[-1]["key"] == "new"
    tick(app, "lib-list", [r["name"] for r in rows(app, "lib-list")].index("My test material"))
    app.page.locator("#lib-del").click()
    app.wait_idle()
    assert not any(r["name"] == "My test material" for r in rows(app, "lib-list"))
    # built-in rows are grey, yours italic
    styles = app.prop("lib-list", "style_data_conditional")
    assert any(st.get("backgroundColor") and "user} = \"no\"" in st["if"].get("filter_query", "")
               for st in styles)


def test_deck_material_view(app):
    app.tab("Materials")
    assert app.prop("mat-select", "data") == 1
    assert [r["id"] for r in rows(app, "mat-list")] == [1]
    assert rows(app, "mat-list")[0]["used"] == "0.998207"
    # the nuclide table has Weight % and filters; the explorer is in the Data tab
    cols = [c["id"] for c in app.prop("iso-table", "columns")]
    assert "wt_pct" in cols and app.prop("iso-table", "filter_action") == "native"
    app.tab("Data")
    assert app.prop("da-view-tab", "value") == "xs"            # its first view


# ------------------------------------------------------------------ Modifiers / Responses
def pick_row(app, table, name):
    """Filter the name column of ``table`` to ``name`` and click that row."""
    f = app.page.locator(f'#{table} th.dash-filter[data-dash-column="name"] input[type=text]')
    f.fill(name)
    f.press("Enter")
    app.page.wait_for_timeout(300)
    cells = app.page.locator(f'#{table} td[data-dash-column="name"]').filter(has_text=name)
    radio = app.page.locator(f'#{table} tr').filter(
        has=app.page.locator('td[data-dash-column="name"]', has_text=name)).locator(
        "td.dash-select-cell input")
    (radio.first if radio.count() else cells.first).click()      # (a radio: its row's)
    app.wait_idle()


def test_modifiers_two_tables(app):
    app.tab("Modifiers")
    assert app.prop("mod-title", "children") == "Modifier library"
    assert not app.visible("#e722-box")
    names = [r["name"] for r in rows(app, "mod-list")]
    assert "Energy decades 1e-9 to 20 MeV" in names and app.prop("mod-pick", "data") is None
    assert rows(app, "mod-def") == []
    pick_row(app, "mod-list", "Energy decades")
    assert app.prop("mod-pick", "data") == "Energy decades 1e-9 to 20 MeV"
    edges = rows(app, "mod-def")
    assert len(edges) > 3 and edges[0]["i"] == 1
    assert [r["x"] for r in edges] == sorted(r["x"] for r in edges)          # the bin edges
    head = [c["name"] for c in app.prop("mod-def", "columns")]
    assert head[1].startswith("Upper bound (MeV")
    assert "energy" in app.page.locator("#mod-detail").inner_text().lower()
    # the right half sits beside the list, not under it; the plot under both, full width
    assert app.box("#mod-def")["x"] > app.box("#mod-list")["x"] + 100
    plot, lst = app.box("#mod-plot"), app.box("#mod-list")
    assert plot["y"] > lst["y"] + lst["height"] - 1 and abs(plot["x"] - lst["x"]) < 20
    assert plot["width"] > 1.8 * lst["width"]
    # multipliers (and special): one table, the whole width — a row holds the whole item
    app.radio("mod-kind", "ultiplier")
    assert app.prop("mod-pick", "data") is None
    pick_row(app, "mod-list", "Rate total")
    row = next(r for r in rows(app, "mod-list") if r["name"] == "Rate total (n)")
    assert row["b"] == "N·σt(-1)" and row["c"] == "1/cm"
    assert not app.visible("#mod-def-wrap")
    assert app.box("#mod-detail")["y"] > app.box("#mod-list")["y"] + 50       # under it
    assert app.box("#mod-list")["width"] > 1.8 * lst["width"]
    assert app.page.locator("#mod-detail").inner_text().strip()


def test_new_binning_saved_and_offered(app):
    app.tab("Modifiers")
    app.page.locator("#mod-new").click()
    app.wait_idle()
    assert app.visible("#ed-block")
    app.page.locator("#ed-name").fill("GUI test bins")
    app.page.locator("#ed-b-count").fill("7")
    app.page.locator("#ed-b-count").press("Tab")
    app.wait_idle()
    app.page.locator("#ed-save").click()
    app.wait_idle()
    assert "Saved GUI test bins" in app.page.locator("#ed-message").inner_text()
    assert not app.visible("#ed-block")
    assert app.prop("mod-pick", "data") == "GUI test bins"                # selected once saved
    assert len(rows(app, "mod-def")) == 8                                  # 7 bins: 8 edges
    lib = app.server["dir"] / "lib" / "binning"
    assert any("GUI test bins" in p.read_text() for p in lib.glob("*.json"))
    # the Tallies tab's Binning table offers it
    opts = app.prop("ta-binning", "dropdown_data")[0]["energy"]["options"]
    assert any(o["value"] == "GUI test bins" for o in opts)


def test_responses_tab(app):
    app.tab("Responses")
    assert app.side_title() == "Responses"
    assert app.prop("mod-title", "children") == "Response library"
    assert app.visible("#e722-box")
    pick_row(app, "mod-list", "ICRP-116 E AP photons")
    assert app.visible("#mod-plot")
    assert "pSv" in app.page.locator("#mod-detail").inner_text()
    pts = rows(app, "mod-def")
    assert len(pts) > 20 and {"x", "y"} <= set(pts[0])                    # energy vs response
    assert "pSv" in app.prop("mod-def", "columns")[2]["name"]


def test_e722_import(app):
    app.tab("Responses")
    table = "Energy (MeV)  Kerma (MeV mb)\n" + "\n".join(
        f"{10 ** (-10 + k * 0.5):.4e}  {95 * (k / 22) ** 2:.4e}" for k in range(23))
    app.page.locator("#e722-box summary").click()
    app.page.locator("#e722-text").fill(table)
    app.page.locator("#e722-go").click()
    app.wait_idle()
    assert "Saved" in app.page.locator("#ed-message").inner_text()
    app.page.locator("#e722-text").fill("not numbers")
    app.page.locator("#e722-go").click()
    app.wait_idle()
    assert app.page.locator("#ed-message").inner_text().strip()


# ------------------------------------------------------------------ Source
def test_source_cards_and_distributions(app):
    """Source cards, and a distribution written into the deck and removed again (the
    Distributions section itself: test_distributions.py)."""
    app.tab("Source")
    assert app.page.locator("#cards-Sources .card-block").count() > 3
    app.page.locator("#dl-new").click()
    app.wait_idle()
    app.page.locator("#dl-write").click()
    app.settle_editor()
    text = app.editor_text()
    assert re.search(r"^SI1\s+H?\s*\S", text, re.M | re.I), text
    assert re.search(r"^SP1\s", text, re.M | re.I), text
    app.page.locator("#dl-close").click()
    app.wait_idle()
    row = app.page.locator('#dl-list tr').filter(
        has=app.page.get_by_text("D1", exact=True))
    row.locator("td.dash-select-cell input").click()
    app.wait_idle()
    app.page.locator("#dl-del").click()
    app.settle_editor()
    assert not re.search(r"^S[IP]1\s", app.editor_text(), re.M | re.I)


def co60(app):
    """1 Ci of a library material "co60" in the Bateman tab, the material made in the Data
    tab the first time (Inventory › New material ›)."""
    from test_newmat import _click_chart_centre, _snap
    if app.side_title() != "Bateman":
        app.tab("Bateman")
    app.radio("dk-mode", "Library material")
    if not any(o["label"].startswith("co60 ") for o in app.prop("dk-libmat", "options") or []):
        app.page.locator("#dk-new-mat").click()
        app.wait_idle()
        assert app.side_title() == "Data" and app.prop("da-mode", "value") == "material"
        _snap(app, 27, 33)
        _click_chart_centre(app)
        c = app.page.locator('#da-parts td[data-dash-column="f"]').nth(0)
        c.dblclick()
        app.page.keyboard.type("1")
        app.page.keyboard.press("Enter")
        app.wait_idle()
        _fill(app, "da-name", "co60")
        app.page.locator("#da-add").click()
        app.wait_idle(600)
        app.tab("Bateman")
        app.radio("dk-mode", "Library material")
    app.pick("dk-libmat", "co60")
    _fill(app, "dk-mass", "1")
    app.pick("dk-mass-unit", "Ci", exact=True)
    app.wait_idle(600)


def test_bateman_inventory(app):
    """The Bateman tab: a library material made in the Data tab (Inventory › New material ›),
    1 Ci of it, solved to an end, looked at in between, and kept as a decay source in the
    distribution library, whose Add to Deck writes it to the SDEF (asking first)."""
    app.tab("Source")                      # (opened before: the list must still catch up)
    app.tab("Bateman")
    assert app.prop("dk-mode", "value") == "material"
    assert [o["value"] for o in app.prop("dk-mode", "options")] == ["material", "cell"]
    co60(app)
    # solved to 10 y, shown at 1 y: over time (a line at At), the flows, the emissions
    assert "activity 3.7e+10 Bq at 0" in app.page.locator("#bt-status").inner_text()
    conc = app.prop("bt-conc", "figure")
    assert [t["name"] for t in conc["data"]][:2] == ["total", "Co-60"]
    assert conc["layout"]["shapes"][0]["x0"] == pytest.approx(1.0)
    labels = app.prop("bt-sankey", "figure")["data"][0]["node"]["label"]
    assert set(labels) == {"Co-60", "Ni-60"}
    assert app.visible("#dk-plot")
    summary = app.page.locator("#dk-summary").inner_text()
    assert "Activity at 1 y: 3.2" in summary, summary
    # who emits above 1 MeV: Co-60, from Co-60
    _fill(app, "bt-lo", "1")
    top = rows(app, "bt-top")
    assert [r["nuclide"] for r in top] == ["Co-60"] and top[0]["from"] == "Co-60 100%"
    # At past the end: said so
    _fill(app, "bt-at", "20")
    assert "between 0 and the end" in app.page.locator("#bt-status").inner_text()
    _fill(app, "bt-at", "0")
    assert "At is 0" in app.page.locator("#bt-sankey-note").inner_text()
    # kept as a decay source, then written to the SDEF from the distribution library
    assert app.page.locator("#bt-name").get_attribute("placeholder") == "co60 at 0 y"
    app.page.locator("#bt-to-dist").click()
    app.wait_idle()
    assert "Added 'co60 at 0 y' to the source distributions" in \
        app.page.locator("#bt-msg").inner_text()
    app.tab("Source")
    pick_row(app, "dl-list", "co60 at 0 y")
    assert app.page.locator("#dl-edit").is_disabled()
    assert "decay source · photons · 7.39e+10 /s" in app.page.locator("#dl-detail").inner_text()
    assert app.visible("#dl-plot")
    before = app.editor_text()
    app.answer = False                              # the deck has an SDEF: asks first
    app.page.locator("#dl-add").click()
    app.page.wait_for_timeout(500)
    app.wait_idle()
    assert app.dialogs and app.editor_text() == before
    app.answer = True
    app.page.locator("#dl-add").click()
    app.page.wait_for_timeout(500)
    app.wait_idle()
    app.settle_editor()
    assert "SDEF" in app.dialogs[-1].upper()
    text = app.editor_text()
    assert "1.173" in text and "1.332" in text, text
    assert re.search(r"^sdef\b.*erg\s*=\s*d\d+", text, re.M | re.I), text


def _fill(app, id, value):
    box = app.page.locator(f"#{id}")
    box.fill(value)
    box.press("Enter")
    app.wait_idle(600)


def test_bateman_source_as_a_histogram(app):
    co60(app)
    assert not app.visible("#dk-bins-box")                  # lines: no bins to set
    names = [t["name"] for t in app.prop("dk-plot", "figure")["data"]]
    assert names[0] == "photons: 8 lines" and any("electron" in n for n in names), names
    # the source keeps the particles ticked in Keep (photons, then electrons too)
    cards = app.page.locator("#dk-cards").inner_text()
    assert "photons" in cards and "electron" not in cards, cards
    app.radio("dk-particles", "electrons")
    cards = app.page.locator("#dk-cards").inner_text()
    assert "photons" in cards and "electron" in cards, cards
    app.radio("dk-particles", "electrons")
    app.radio("dk-spectrum", "Histogram")
    assert app.visible("#dk-bins-box")
    # binned on an energy binning of Modifiers › Binning (its bins that hold something)
    assert app.prop("dk-binning", "value") == "Energy photon 50 log 0.01 to 10 MeV"
    offered = {o["value"] for o in app.prop("dk-binning", "options")}   # energy ones only
    assert "Energy decades 1e-9 to 20 MeV" in offered
    assert not offered & {"Time decades 1 to 1e8 sh", "Cosine 10 equal"}  # (other tests
    #   may have added energy binnings of their own names)
    app.pick("dk-binning", "Energy decades")
    app.wait_idle(600)
    names = [t["name"] for t in app.prop("dk-plot", "figure")["data"]]
    assert names and names[0].startswith("photons: 4-bin histogram"), names
    cards = app.page.locator("#dk-cards").inner_text()
    assert "4-bin histogram (Energy decades 1e-9 to 20 MeV)" in cards, cards
    assert re.search(r"^SI1 H\b", cards, re.M), cards
    # the binnings are made in Modifiers: a button goes there
    app.page.locator("#dk-to-binning").click()
    app.wait_idle()
    assert app.prop("panel-tabs", "data") == "Modifiers"
    assert app.prop("mod-kind", "value") == "binning"


def test_bateman_from_a_cell(app):
    app.set_editor(app.editor_text().replace("m1   1001 2  8016 1   $ light water",
                                             "m1   27060 1"))
    app.tab("Bateman")
    app.radio("dk-mode", "Cell material")
    assert app.visible("#dk-cell-field") and not app.visible("#dk-libmat-field")
    app.pick("dk-cell", "cell 1")
    info = app.page.locator("#dk-cell-info").inner_text()
    assert "Co-60" in info or "27060" in info, info
    # no VOL yet: the Geometry tab estimates it
    assert "Volumes and areas" in app.page.locator("#dk-mass-note").inner_text()
    # with VOL: the mass is the density × VOL, and read-only
    text = app.editor_text()
    text = re.sub(r"^(1\s+1\s+\S+\s+-1\s+)", r"\1vol=4188.79 ", text, count=1, flags=re.M)
    app.set_editor(text)
    app.pick("dk-cell", "cell 1")
    app.wait_idle(600)
    mass = float(app.page.locator("#dk-mass").input_value())
    rho = float(re.search(r"^1\s+1\s+(\S+)", text, re.M).group(1))
    assert mass == pytest.approx(abs(rho) * 4188.79, rel=1e-3)
    assert app.page.locator("#dk-mass").evaluate("e => e.readOnly")
    assert "cell 1: M1" in app.page.locator("#bt-status").inner_text()
    assert app.visible("#dk-plot")


def test_source_card_field(app):
    text = app.editor_text()
    text = re.sub(r"(?im)^mode .*$", "mode n p", text)
    text = re.sub(r"(?im)^sdef .*$", "sdef pos=0 0 0 erg=14 par=p", text)
    app.set_editor(text)
    app.tab("Source")
    # the cards start closed, SDEF too (it is in the deck)
    assert app.page.locator('#cards-Sources .card-block[open]').count() == 0
    sdef = block(app, "Sources", "SDEF")
    sdef.locator("summary").click()
    # PAR: picked from the MODE particles, named as on MODE
    par = sdef.locator('button[id*=\'"f":"PAR"\']')
    par.click()
    pop = app.page.locator(".dash-dropdown-content").last
    opts = pop.locator(".dash-dropdown-option").all_inner_texts()
    assert sorted(o.strip() for o in opts) == ["n · neutron", "p · photon"], opts
    pop.locator(".dash-dropdown-option").filter(has_text="n · neutron").click()
    app.page.keyboard.press("Escape")
    app.settle_editor()
    assert re.search(r"^sdef\b.*par=p n\b", app.editor_text(), re.M | re.I), app.editor_text()
    # the deck changed and the cards were drawn again: SDEF's block stays open
    assert block(app, "Sources", "SDEF").evaluate("d => d.open")


# ------------------------------------------------------------------ Physics / VR
def test_physics_mode_table(app):
    app.tab("Physics")
    tbl = rows(app, "mode-table")
    assert [r["symbol"] for r in tbl[:3]] == ["n", "p", "e"] and len(tbl) == 37
    assert sorted(app.prop("mode-table", "selected_rows")) == [0, 1]       # MODE n p
    app.page.locator("#mode-table td.dash-select-cell input").nth(2).check()
    app.wait_idle()
    app.settle_editor()
    assert re.search(r"^MODE n p e\s*$", app.editor_text(), re.M | re.I), app.editor_text()
    # positrons can't be on MODE: refused, and the ticks show the deck again
    app.page.locator("#mode-table td.dash-select-cell input").nth(7).check()
    app.wait_idle()
    app.settle_editor()
    assert "positrons" in app.status()
    assert sorted(app.prop("mode-table", "selected_rows")) == [0, 1, 2]
    # untick everything but n: MODE n
    for i in (2, 1):
        app.page.locator("#mode-table td.dash-select-cell input").nth(i).uncheck()
        app.wait_idle()
        app.settle_editor()
    assert re.search(r"^MODE n\s*$", app.editor_text(), re.M | re.I), app.editor_text()


def test_cell_parameter_hints(app):
    app.tab("Variance Reduction")
    tips = app.prop("cells-VR", "tooltip_header")
    assert "importance" in tips["IMP:N"]["value"].lower() and "neutron" in tips["IMP:N"]["value"]
    app.page.locator('#cells-VR th.dash-header[data-dash-column="IMP:N"]').first.hover()
    tip = app.page.locator("#cells-VR .dash-table-tooltip")
    tip.wait_for(state="visible", timeout=5000)
    tb, panel = tip.bounding_box(), app.box("#panel-VR")
    assert tb["x"] >= panel["x"] - 1                        # kept inside the panel
    app.tab("Physics")
    tips = app.prop("cells-Physics", "tooltip_header")
    assert "MeV" in tips["TMP"]["value"]


def test_physics_card_toggle(app):
    app.tab("Physics")
    blocks = app.page.locator("#cards-Physics .card-block")
    assert blocks.count() > 3
    # MODE is the particle table above: no second MODE (Particles) box in the card list
    assert "MODE" not in app.page.locator("#cards-Physics .card-head").all_inner_texts()
    assert app.visible("#mode-table")
    phys = block(app, "Physics", "PHYS:P")
    phys.locator("summary").click()
    phys.locator(".card-on label").click()
    app.settle_editor()
    assert re.search(r"^PHYS:P\b", app.editor_text(), re.M | re.I), app.editor_text()
    phys = block(app, "Physics", "PHYS:P")
    if phys.get_attribute("open") is None:
        phys.locator("summary").click()
    phys.locator(".card-on label").click()
    app.settle_editor()
    assert not re.search(r"^PHYS:P\b", app.editor_text(), re.M | re.I)


def test_physics_card_field_writes(app):
    app.tab("Physics")
    cut = block(app, "Physics", "CUT:P")
    cut.locator("summary").click()
    cut.locator(".card-on label").click()
    app.settle_editor()
    cut = block(app, "Physics", "CUT:P")
    if cut.get_attribute("open") is None:
        cut.locator("summary").click()
    inp = cut.locator(".card-in input").nth(1)
    inp.fill("0.005")
    inp.press("Enter")
    app.settle_editor()
    assert re.search(r"^CUT:P\s+\S+\s+0\.005", app.editor_text(), re.M | re.I), app.editor_text()


def test_vr_importances(app):
    app.tab("Variance Reduction")
    data = rows(app, "cells-VR")
    assert [r["cell"] for r in data] == [1, 2, 3] or [str(r["cell"]) for r in data] == ["1", "2", "3"]
    cols = [c["id"] for c in app.prop("cells-VR", "columns")]
    imp = next(c for c in cols if c.lower().startswith("imp"))
    edit_cell(app, "cells-VR", 1, imp, "4")
    text = app.editor_text()
    assert re.search(r"^2\s+0\s+1 -2\s+.*imp:n=4", text, re.M), text
    assert re.search(r"^3\s+0\s+2\s+imp:n,p=0", text, re.M), text


def test_ww_open_missing_file(app, tmp_path):
    app.tab("Variance Reduction")
    app.page.locator("#ww-path").fill(str(tmp_path / "nothing"))
    app.page.locator("#ww-open").click()
    app.wait_idle()
    assert app.page.locator("#ww-note").inner_text().strip()


# ------------------------------------------------------------------ Parameterization
def test_parameterization(app):
    app.set_editor(app.editor_text().replace("1  so  10", "1  so  {r}").replace(
        "Skeleton deck", "Skeleton deck\nc @param r = 10"))
    app.tab("Parameterization")
    assert app.page.locator("#ph-table").count() or app.page.locator("#panel-Parameterization").inner_text()
    txt = app.page.locator("#panel-Parameterization").inner_text()
    assert "r" in txt


# ------------------------------------------------------------------ Source › surface source
def ss_input(app, id, value):
    box = app.page.locator(f"#{id} input, input#{id}, textarea#{id}").first
    box.fill(str(value))
    box.press("Enter") if box.evaluate("e => e.tagName") == "INPUT" else box.blur()
    app.wait_idle()


def ss_eq(app, id, latex):
    """An equation into one of the source's equation editors."""
    app.page.evaluate(f"dash_clientside.set_props({id!r}, {{value: {latex!r}}})")
    app.wait_idle()


def _cell(app, table, column, row, value):
    c = app.page.locator(f'#{table} td[data-dash-column="{column}"]').nth(row)
    c.dblclick()
    app.page.keyboard.press("Control+A")
    app.page.keyboard.type(str(value))
    app.page.keyboard.press("Enter")
    app.wait_idle()


def _pid(**k):
    """A pattern-matching id as Dash writes it into the page."""
    import json
    return json.dumps(dict(sorted(k.items())), separators=(",", ":"))


def ssv(app, k, f, value):
    """A field of variable card k (an equation box, or a choice)."""
    app.page.evaluate(f"dash_clientside.set_props({_pid(type='ssv', k=k, f=f)}, "
                      f"{{value: {value!r}}})")
    app.wait_idle()


def ssv_choice(app, k, f, label):
    app.page.locator(f"[id='{_pid(type='ssv', k=k, f=f)}'] label").filter(
        has_text=re.compile(rf"^\s*{re.escape(label)}\s*$")).first.click()
    app.wait_idle()


def card_text(app, k):
    return app.page.locator(f"[id='{_pid(type='ssv-card', k=k)}']").inner_text()


def test_arbitrary_source_variables_write_and_link(app, tmp_path):
    """The user's sphere: R, ς, ν of my own; x y z dependent on them, u v w = −x −y −z
    (inward); written with Sobol' numbers and read by SSR."""
    app.tab("Source")
    app.page.locator("#ss-section").scroll_into_view_if_needed()
    assert app.page.locator(".ssv-card").count() == 10
    assert app.page.locator(".ssv-card.ssv-req").count() == 9          # marked, no ✕
    assert app.page.locator(".ssv-card.ssv-req .ssv-del").count() == 0
    app.page.wait_for_function("() => (document.querySelector('#ss-report') || {})"
                               ".innerText.includes('Preview of 16,384 particles')",
                               timeout=60000)
    assert app.page.locator(f"[id='{_pid(type='ssv-spark', k='k5')}'] img").count() == 1
    # three variables of my own
    for _ in range(3):
        app.page.locator("#ss-add").click()
        app.wait_idle()
    assert [r["key"] for r in app.prop("ss-vars", "data")][-3:] == ["k10", "k11", "k12"]
    ssv_choice(app, "k10", "dist", "Discrete")                    # R = 2
    n0 = len(app.prop(_pid(type="ssv-rows", k="k10"), "data") or [])
    app.page.locator(f"[id='{_pid(type='ssv-addrow', k='k10')}']").click()   # Add a value
    app.wait_idle()
    added = app.prop(_pid(type="ssv-rows", k="k10"), "data")
    assert len(added) == n0 + 1 and added[-1] == {"value": "", "p": "1"}
    app.page.evaluate(f"dash_clientside.set_props({_pid(type='ssv-rows', k='k10')}, "
                      "{data: [{value: 2, p: 1}]})")
    app.wait_idle()
    ssv(app, "k11", "name", r"\varsigma")
    ssv(app, "k11", "hi", r"2\pi")
    ssv(app, "k12", "name", r"\nu")
    ssv(app, "k12", "pdf", r"\cos\left(\nu\right)")
    ssv(app, "k12", "lo", r"-\frac{\pi}{2}")
    ssv(app, "k12", "hi", r"\frac{\pi}{2}")
    for k, latex in (("k0", r"R\cos\left(\nu\right)\cos\left(\varsigma\right)"),
                     ("k1", r"R\cos\left(\nu\right)\sin\left(\varsigma\right)"),
                     ("k2", r"R\sin\left(\nu\right)")):
        ssv_choice(app, k, "kind", "Dependent")
        ssv(app, k, "expr", latex)
    assert app.visible(f"[id='{_pid(type='ssv-part', k='k0', p='dep')}']")
    assert not app.visible(f"[id='{_pid(type='ssv-part', k='k0', p='indep')}']")
    ssv(app, "k3", "expr", "-x")
    ssv(app, "k4", "expr", "-y")
    ssv_choice(app, "k5", "kind", "Dependent")
    ssv(app, "k5", "expr", "-z")
    # φ no longer used: removed
    app.page.locator(f"[id='{_pid(type='ssv-del', k='k9')}']").click()
    app.wait_idle()
    assert app.page.locator(".ssv-card").count() == 12
    report = app.page.locator("#ss-report").inner_text()
    # (the sphere's extremes, to 4 digits: the sample's own, so -2 or -1.999)
    assert "normalised" in report and re.search(r"z -(2|1\.99\d) … (2|1\.99\d) cm", report), report
    assert "ν: PDF on -1.571 … 1.571" in card_text(app, "k12")
    # a name nobody defined: said on its card
    ssv(app, "k1", "expr", "q")
    assert "uses q, which isn't defined" in card_text(app, "k1")
    ssv(app, "k1", "expr", r"R\cos\left(\nu\right)\sin\left(\varsigma\right)")
    assert "✕" not in card_text(app, "k1")
    # Sobol' numbers, the file, and the deck reading it
    app.pick("ss-rng", "Sobol' (scrambled)")
    assert "Sobol'" in app.page.locator("#ss-report").inner_text()
    ss_input(app, "ss-n", 2048)
    ss_input(app, "ss-seed", 3)
    out = tmp_path / "d.rssa"
    ss_input(app, "ss-out", out)
    assert "198 kB on disk" in app.page.locator("#ss-n-size").inner_text()
    app.page.locator("#ss-write").click()
    app.page.wait_for_function("() => /Wrote/.test(document.querySelector('#ss-msg')"
                               ".innerText)", timeout=30000)
    app.wait_idle(300)
    assert "Wrote d.rssa: 2,048 particles" in app.page.locator("#ss-msg").inner_text()
    raw = out.read_bytes()
    assert raw[4:12] == b"SF_00001"
    app.page.locator("#ss-use").click()
    app.page.wait_for_timeout(500)
    app.settle_editor()
    text = app.editor_text()
    m = re.search(r"(?m)^SSR OLD=(\d+) TR=D(\d+)", text)
    assert m and re.search(rf"(?m)^{m.group(1)}  so  1e-3", text), text
    assert not re.search(r"(?im)^sdef", text)
    assert "✓" in app.page.locator("#ss-use-status").inner_text()
    assert not app.errors


def test_arbitrary_source_joint_table(app, tmp_path):
    """A joint table (E, μ) from an .npz holding the array and its axes' values: the axes
    drawn from the file (values shown, kinds guessed from their counts); E taken from the
    table, w = μ; the table's notes and a histogram per variable on its card."""
    import numpy as np
    np.savez(tmp_path / "em.npz", values=np.array([[1.0, 3.0], [2.0, 2.0], [0.0, 4.0]]),
             axis0=[0.0, 1, 2, 4], axis1=[-1.0, 1])
    app.tab("Source")
    app.page.locator("#ss-section").scroll_into_view_if_needed()
    app.page.locator("#ss-add-table").click()
    app.wait_idle()
    row = app.prop("ss-vars", "data")[-1]
    k = row["key"]
    assert row["kind"] == "joint" and "Give the table's .npz file" in card_text(app, k)
    ssv(app, k, "file", str(tmp_path / "em.npz"))
    text = card_text(app, k)
    assert "em.npz: 3 × 2 (6 entries)" in text
    assert "axis0: 4 values, 0 … 4" in text and "axis1: 2 values, -1 … 1" in text

    def ax(i, f, value):
        app.page.evaluate(f"dash_clientside.set_props({_pid(type='ssv-ax', k=k, i=i, f=f)}, "
                          f"{{value: {value!r}}})")
        app.wait_idle()

    m = app.prop("ss-vars", "data")[-1]                                # kinds from counts
    assert (m["a0.kind"], m["a1.kind"]) == ("histogram", "pdf")
    ax(0, "name", "E")
    ax(1, "name", r"\mu")
    ssv_choice(app, "k5", "kind", "Dependent")                          # w = μ
    ssv(app, "k5", "expr", r"\mu")
    text = card_text(app, k)
    assert "joint table 3 × 2" in text and "Rosenblatt" in text and "E → μ" in text, text
    assert app.page.locator(f"[id='{_pid(type='ssv-spark', k=k)}'] img").count() == 2
    assert "from the joint table" in card_text(app, "k6")              # E's own card
    report = app.page.locator("#ss-report").inner_text()
    assert "✕" not in report and "E, μ, w" in report, report          # w after μ
    m = app.prop("ss-vars", "data")[-1]
    assert (m["a0.name"], m["a1.kind"]) == ("E", "pdf")
    ax(1, "kind", "histogram")                                          # 2 values: no bins
    assert "takes 3 edges; the file has 2" in card_text(app, k)
    assert not app.errors


def test_arbitrary_source_errors(app):
    app.tab("Source")
    app.page.locator("#ss-section").scroll_into_view_if_needed()
    ssv_choice(app, "k6", "dist", "PDF")                                  # E
    ssv(app, "k6", "lo", "2")
    assert "upper limit (1) must be above the lower (2)" in card_text(app, "k6")
    ssv(app, "k6", "lo", "0.5")
    assert "E: PDF on 0.5 … 1" in card_text(app, "k6")
    ssv_choice(app, "k6", "kind", "Dependent")
    ssv(app, "k6", "expr", "E")
    assert "a loop: E → E" in card_text(app, "k6")
    app.page.locator("#ss-reset").click()
    app.wait_idle()
    assert "✕" not in app.page.locator("#ss-report").inner_text()
    app.pick("ss-rng", "Your function")
    assert app.visible("#ss-rng-fn-row")
    ss_input(app, "ss-rng-fn", "nothing")
    assert "module:function" in app.page.locator("#ss-report").inner_text()
    app.pick("ss-rng", "PCG64")
    app.radio("ss-ver", "like a file")
    assert app.visible("#ss-template-row")
    app.page.locator("#ss-write").click()
    app.wait_idle()
    assert "give the file to copy the header from" in app.page.locator("#ss-msg").inner_text()


def test_arbitrary_source_variable_chips(app):
    """While a card's equation is edited it offers the variables it can use without a loop;
    a click puts one at the cursor (and the card's model follows)."""
    app.tab("Source")
    app.page.locator("#ss-section").scroll_into_view_if_needed()

    def offered(k):
        return app.page.locator(f"[id='{_pid(type='ssv-chips', k=k)}'] .ssv-chip") \
            .evaluate_all("cs => cs.map(c => c.getAttribute('data-latex'))")

    # u = √(1−w²)cos φ: u offers the others, not itself; w offers itself and its limits first
    assert "u" not in offered("k3") and {"w", r"\phi"} <= set(offered("k3"))
    assert offered("k5")[:3] == ["w", "w_{min}", "w_{max}"]
    chips = app.page.locator(f"[id='{_pid(type='ssv-chips', k='k5')}']")
    assert not chips.is_visible()                               # shown while editing only
    box = app.page.locator(f"[id='{_pid(type='ssv', k='k5', f='pdf')}'] .mq-editable-field")
    box.click()
    app.page.keyboard.press("End")                              # the cursor after the 1
    assert chips.is_visible()
    chips.locator(".ssv-chip[data-latex='x']").click()
    app.wait_idle()
    assert box.evaluate("e => MathQuill.getInterface(2)(e).latex()") == "1x"
    # w now uses x: x (made dependent) can't use w, nor u / v, which use w
    ssv_choice(app, "k0", "kind", "Dependent")
    xs = offered("k0")
    assert xs and not {"w", "u", "v", "x"} & set(xs) and r"\phi" in xs
    # in a limit: only other variables' limits (the same for every particle)
    lo = app.page.locator(f"[id='{_pid(type='ssv', k='k9', f='hi')}'] .mq-editable-field")
    lo.click()
    shown = app.page.locator(f"[id='{_pid(type='ssv-chips', k='k9')}'] .ssv-chip:visible") \
        .evaluate_all("cs => cs.map(c => c.innerText)")
    assert shown and all(c.endswith(("_min", "_max")) for c in shown), shown
    assert "w_max" in shown and "φ_max" not in shown and "ϕ_max" not in shown
    # a new variable: no chips while its name is typed (it can't be one that exists); its
    # labels follow the name; ℓ is a name too
    app.page.locator("#ss-add").click()
    app.wait_idle()
    k = app.prop("ss-vars", "data")[-1]["key"]
    name = app.page.locator(f"[id='{_pid(type='ssv', k=k, f='name')}'] .mq-editable-field")
    name.click()
    app.page.keyboard.press("Control+A")
    app.page.keyboard.press("Backspace")
    app.page.keyboard.type("\\ell ")
    app.wait_idle(600)
    assert not app.page.locator(f"[id='{_pid(type='ssv-chips', k=k)}']").is_visible()
    assert app.prop("ss-vars", "data")[-1]["name"] == "\\ell"
    assert app.page.locator(f"[id='{_pid(type='ssv-lbl', k=k, f='pdf')}']").inner_text() \
        == "p(ℓ) ∝"
    assert "✕" not in card_text(app, k).replace("\n✕\n", "\n")      # (the remove button)
    # its two choices on one line, the remove button at the top right
    kind = app.box(f"[id='{_pid(type='ssv', k=k, f='kind')}']")
    dist = app.box(f"[id='{_pid(type='ssv', k=k, f='dist')}']")
    assert abs(kind["y"] - dist["y"]) < 2 and dist["x"] > kind["x"] + kind["width"]
    cbox = app.box(f"[id='{_pid(type='ssv-card', k=k)}']")
    dbox = app.box(f"[id='{_pid(type='ssv-del', k=k)}']")
    assert dbox["x"] + dbox["width"] > cbox["x"] + cbox["width"] - 30 and \
        dbox["y"] - cbox["y"] < 30
    assert not app.errors


def test_shift_click_ticks_a_range(app):
    """Shift-click a tick box: every row from the last one clicked to it, in the order
    shown, takes the clicked box's new state."""
    deck = "shift\n" + "".join(f"{c} 0 -{c} imp:n=1\n" for c in range(1, 8)) + \
        "8 0 7 imp:n=0\n\n" + "".join(f"{c} so {c}\n" for c in range(1, 8)) + "\nnps 1\n"
    app.set_editor(deck)
    app.tab("Materials")
    app.page.locator("#ca-section").evaluate("e => e.scrollIntoView({block: 'start'})")
    app.wait_idle()
    shown = rows(app, "ca-table")
    assert len(shown) >= 6
    box = app.page.locator("#ca-table td.dash-select-cell input")
    box.nth(1).click()
    app.wait_idle()
    box.nth(4).click(modifiers=["Shift"])
    app.wait_idle()
    assert app.prop("ca-table", "selected_row_ids") == [r["id"] for r in shown[1:5]]
    assert [box.nth(k).is_checked() for k in range(6)] == [False, True, True, True, True, False]
    # and back: shift-click unticks the range from the last box clicked
    box.nth(2).click(modifiers=["Shift"])
    app.wait_idle()
    assert app.prop("ca-table", "selected_row_ids") == [r["id"] for r in shown[1:2]]


def test_shift_click_in_a_scrolled_table(app):
    """The table draws only the rows in view: shift-click still ticks the rows between,
    from a row scrolled out of view to one scrolled in."""
    deck = "long\n" + "".join(f"{c} 0 -{c} imp:n=1\n" for c in range(1, 81)) + \
        "81 0 80 imp:n=0\n\n" + "".join(f"{c} so {c}\n" for c in range(1, 81)) + "\nnps 1\n"
    app.set_editor(deck)
    app.tab("Materials")
    app.page.locator("#ca-section").evaluate("e => e.scrollIntoView({block: 'start'})")
    app.wait_idle()
    shown = rows(app, "ca-table")
    box = app.page.locator("#ca-table td.dash-select-cell input")
    box.nth(2).click()                                  # the 3rd row
    app.wait_idle()
    app.page.locator("#ca-table .dt-table-container__row-1").evaluate(
        "e => e.scrollTop = 1200")
    app.page.wait_for_timeout(400)
    first = app.page.locator("#ca-table td[data-dash-column=cell]").first.inner_text()
    at = next(k for k, r in enumerate(shown) if str(r["cell"]) == first.strip()) + 3
    assert at > 30                                      # (scrolled well past the first)
    box.nth(3).click(modifiers=["Shift"])
    app.wait_idle()
    assert app.prop("ca-table", "selected_row_ids") == [r["id"] for r in shown[2:at + 1]]


def test_within_a_cell_distribution(app):
    """Distributions › New, kind "within a cell": the starter's water sphere is a ball,
    sampled with POS + RAD (r²); the energy and particle stay."""
    app.tab("Source")
    app.page.locator("#dl-new").click()
    app.wait_idle()
    app.radio("dl-kind", "within a cell")
    assert app.visible("#dl-cell-block") and not app.visible("#dl-indep-block")
    assert app.page.locator("#dl-save").is_disabled()
    app.page.locator("#dl-name").fill("source sphere")
    app.page.locator("#dl-name").press("Enter")
    app.pick("dl-cell", "cell 1")
    app.wait_idle(600)
    plan = app.page.locator("#dl-cell-plan").inner_text()
    assert "ball" in plan.lower() and "Volume 4188.79" in plan, plan
    app.page.locator("#dl-write").click()
    app.settle_editor()
    text = app.editor_text()
    sdef = re.search(r"^SDEF\b.*$", text, re.M | re.I).group(0)
    assert "RAD=D" in sdef and "POS=0 0 0" in sdef and "erg=0.662" in sdef.lower(), sdef
    assert re.search(r"^SP\d+ -21 2$", text, re.M), text
    assert re.search(r"^SC\d+ source sphere: radius$", text, re.M), text
    # it is a distribution like the others: in the list
    assert any("source sphere" in str(r.get("name")) for r in rows(app, "dl-list"))
