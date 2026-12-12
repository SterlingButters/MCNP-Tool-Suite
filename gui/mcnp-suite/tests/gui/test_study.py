"""Parameterization from end to end: placeholders typed in the deck, one given a group of
values (filled as a column), another derived from it, a case previewed (and the other
tabs drawn from it), and the decks generated as a zip with its manifest."""
import base64
import csv
import io
import zipfile

DECK = """study
1 1 -1.0 -1 imp:n=1 $ ball
2 0 1 imp:n=0

1 so {r}

m1 1001 2 8016 1
sdef erg=1
F4:n 1
nps {n}
"""


def pick_row(app, table, label):
    """Tick the row whose first column reads ``label`` (a single-select table)."""
    rows = app.prop(table, "data")
    i = next(k for k, r in enumerate(rows) if r["label"] == label)
    app.page.locator(f"#{table} td.dash-select-cell input").nth(i).click()
    app.wait_idle()


def test_a_study_from_placeholders_to_decks(app):
    app.set_editor(DECK)
    app.tab("Parameterization")
    rows = {r["label"]: r["defined"] for r in app.prop("ph-table", "data")}
    assert rows == {"{r}": "✕ no values yet", "{n}": "✕ no values yet"}
    assert app.page.locator("#study-generate").is_disabled() or \
        not app.visible("#study-generate")
    # {r}: a new group, filled 5 … 15 in three steps
    pick_row(app, "ph-table", "{r}")
    assert not app.page.locator("#ph-define").is_disabled()
    app.page.locator("#ph-define").click()
    app.wait_idle()
    assert "c ---- parameter study" in app.editor_text()
    assert app.visible("#grp-section")
    app.page.locator("#grp-section summary", has_text="Fill a column").click()
    app.page.locator("#grp-fill-start").fill("5")
    app.page.locator("#grp-fill-stop").fill("15")
    app.page.locator("#grp-fill-count").fill("3")
    app.page.locator("#grp-fill-go").click()
    app.wait_idle()
    assert [float(r["r"]) for r in app.prop("grp-table", "data")] == [5, 10, 15]
    # {n}: derived from {r}
    pick_row(app, "ph-table", "{n}")
    app.pick("ph-where", "derived value (expression)")
    assert app.visible("#ph-expr")
    app.page.locator("#ph-expr").fill("100*{r}")
    app.page.locator("#ph-define").click()
    app.wait_idle()
    rows = {r["label"]: r["defined"] for r in app.prop("ph-table", "data")}
    assert rows["{n}"] == "= 100*{r}" and "3 rows" in rows["{r}"]
    assert "3 decks" in app.page.locator("#study-summary").inner_text()
    # preview case 2: every tab draws that case (the status bar says so)
    app.pick("study-preview", "2")
    app.wait_idle()
    assert "previewing case 2 of 3" in app.page.locator("#preview-indicator").inner_text()
    changes = app.page.locator("#study-changes").inner_text()
    assert "so 10" in changes and "nps 1000" in changes
    # the decks, zipped, with the manifest; the template keeps its placeholders
    assert not app.page.locator("#study-generate").is_disabled()
    app.page.locator("#study-generate").click()
    app.wait_idle()
    assert "3 decks + manifest.csv" in app.page.locator("#study-gen-message").inner_text()
    d = app.prop("download-study", "data")
    z = zipfile.ZipFile(io.BytesIO(base64.b64decode(d["content"])))
    names = sorted(z.namelist())
    decks = [n for n in names if n != "manifest.csv"]
    assert "manifest.csv" in names and len(decks) == 3
    texts = [z.read(n).decode() for n in decks]
    assert sorted(t.count("so 5") + 2 * t.count("so 10") + 3 * t.count("so 15")
                  for t in texts) == [1, 2, 3]
    assert all("parameter study" not in t and "{" not in t for t in texts)
    man = list(csv.DictReader(io.StringIO(z.read("manifest.csv").decode())))
    assert len(man) == 3
    assert "{r}" in app.editor_text() and "{n}" in app.editor_text()
    # Remove takes {n}'s definition out again
    pick_row(app, "ph-table", "{n}")
    app.page.locator("#ph-undefine").click()
    app.wait_idle()
    rows = {r["label"]: r["defined"] for r in app.prop("ph-table", "data")}
    assert rows["{n}"] == "✕ no values yet"
    assert app.page.locator("#study-generate").is_disabled()
    assert not app.errors
