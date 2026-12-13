"""Project browser, Outputs, Geometry loading, cut planes."""
import base64
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]            # gui/mcnp-suite

CUBE_STL = """solid cube
""" + "".join(
    "facet normal 0 0 0\n outer loop\n" + "".join(f"  vertex {x} {y} {z}\n" for x, y, z in tri)
    + " endloop\nendfacet\n"
    for tri in [
        [(0, 0, 0), (10, 10, 0), (10, 0, 0)], [(0, 0, 0), (0, 10, 0), (10, 10, 0)],
        [(0, 0, 10), (10, 0, 10), (10, 10, 10)], [(0, 0, 10), (10, 10, 10), (0, 10, 10)],
        [(0, 0, 0), (10, 0, 0), (10, 0, 10)], [(0, 0, 0), (10, 0, 10), (0, 0, 10)],
        [(0, 10, 0), (10, 10, 10), (10, 10, 0)], [(0, 10, 0), (0, 10, 10), (10, 10, 10)],
        [(0, 0, 0), (0, 0, 10), (0, 10, 10)], [(0, 0, 0), (0, 10, 10), (0, 10, 0)],
        [(10, 0, 0), (10, 10, 0), (10, 10, 10)], [(10, 0, 0), (10, 10, 10), (10, 0, 10)],
    ]) + "endsolid cube\n"


def rows(app, table):
    return app.prop(table, "data") or []


# ------------------------------------------------------------------ project browser
def open_project(app):
    app.page.locator("#files-strip").click()
    app.wait_idle()
    path = app.page.locator("#files-path input, input#files-path").first
    path.fill(str(app.server["dir"] / "project"))
    path.press("Enter")
    app.wait_idle()


def deck_button(app, name):
    return app.page.locator(".files-deck").filter(has_text=name).first


def test_project_tree(app):
    open_project(app)
    tree = app.page.locator("#files-tree")
    assert deck_button(app, "sphere.i").is_visible() and deck_button(app, "slab.i").is_visible()
    assert "2 decks" in app.page.locator("#files-note").inner_text()
    out = app.page.locator(".files-out").filter(has_text="sphere.io")
    assert out.count() == 1                                  # listed under its deck, greyed
    assert out.evaluate("e => e.tagName") == "LI"
    assert "notes.txt" in tree.text_content()                # under "Other files"
    before = app.editor_text()
    out.click()                                              # outputs do nothing
    app.wait_idle()
    assert app.editor_text() == before


def test_project_open_keeps_each_deck_as_a_document(app):
    open_project(app)
    deck_button(app, "slab.i").click()
    app.settle_editor()
    assert app.editor_text().startswith("Slab test deck")
    assert app.page.locator("#filename-label").inner_text().strip() == "slab.i"
    assert "open" in deck_button(app, "slab.i").get_attribute("class")
    # an edit, then another deck: no question, the edited one waits in its tab
    app.set_editor(app.editor_text().replace("nps  1e6", "nps  2e6"))
    assert "●" in app.page.locator("#filename-label").inner_text()
    deck_button(app, "sphere.i").click()
    app.settle_editor()
    assert not app.dialogs
    assert app.editor_text().startswith("Sphere test deck")
    tab = app.page.locator(".doc-tab").filter(has_text="slab.i")
    assert tab.count() == 1 and "●" in tab.inner_text()
    # back to it (the browser folded: it lies over the editor's head): the edit is still
    # there, still unsaved
    app.page.locator("#files-fold").click()
    app.wait_idle()
    tab.click()
    app.settle_editor()
    assert "nps  2e6" in app.editor_text() and app.editor_text().startswith("Slab")
    assert "●" in app.page.locator("#filename-label").inner_text()
    # the browser's button for an open deck switches to it too
    app.page.locator("#files-strip").click()
    app.wait_idle()
    deck_button(app, "sphere.i").click()
    app.settle_editor()
    assert app.editor_text().startswith("Sphere test deck")
    app.page.locator("#files-fold").click()
    app.wait_idle()
    # closing a document with unsaved changes asks; "Cancel" keeps it
    app.page.locator(".doc-tab").filter(has_text="slab.i").click()
    app.settle_editor()
    app.answer = False
    app.page.locator("#doc-close").click()
    app.page.wait_for_timeout(400)
    app.wait_idle()
    assert app.dialogs and "unsaved" in app.dialogs[-1]
    assert app.editor_text().startswith("Slab")
    app.answer = True
    app.page.locator("#doc-close").click()
    app.page.wait_for_timeout(400)
    app.settle_editor()
    assert not app.page.locator(".doc-tab").filter(has_text="slab.i").count()
    assert "slab.i" not in app.page.locator("#filename-label").inner_text()


def test_project_save_writes_the_file(app):
    open_project(app)
    deck_button(app, "slab.i").click()
    app.settle_editor()
    app.set_editor(app.editor_text().replace("nps  1e6", "nps  3e6"))
    app.page.locator("#save").click()
    app.wait_idle()
    on_disk = (app.server["dir"] / "project" / "slab.i").read_text()
    assert "nps  3e6" in on_disk
    assert "●" not in app.page.locator("#filename-label").inner_text()
    (app.server["dir"] / "project" / "slab.i").write_text(on_disk.replace("nps  3e6", "nps  1e6"))


def test_project_bad_folder(app):
    app.page.locator("#files-strip").click()
    app.wait_idle()
    path = app.page.locator("#files-path input, input#files-path").first
    path.fill("/no/such/folder")
    path.press("Enter")
    app.wait_idle()
    assert "no such folder" in app.page.locator("#files-note").inner_text()


# ------------------------------------------------------------------ Outputs
def test_outputs_open_run(app):
    app.tab("Outputs")
    path = app.page.locator("#out-path input, input#out-path").first
    path.fill(str(app.server["dir"] / "run" / "mctal"))
    app.page.locator("#out-open").click()
    app.wait_idle(800)
    tallies = rows(app, "out-tallies")
    assert tallies, app.page.locator("#panel-Outputs").inner_text()[:500]
    app.page.locator("#out-tallies td.dash-select-cell input").first.check(force=True)
    app.wait_idle(600)
    assert app.visible("#out-graph")
    assert app.page.locator("#out-graph .main-svg").count() >= 1
    # convergence: the fluctuation chart and the ten checks (from MCTAL: VOV and the
    # slope can't be told)
    assert app.visible("#out-tfc") and app.visible("#out-checks")
    checks = rows(app, "out-checks")
    assert len(checks) == 10 and {c["mark"] for c in checks} <= {"✓", "✕", "–"}
    assert "of 10 checks passed" in app.page.locator("#out-tfc-summary").inner_text()
    app.radio("out-ylog", "linear")
    app.radio("out-norm", app.page.locator("#out-norm label").nth(1).inner_text())


def test_outputs_missing_path(app):
    app.tab("Outputs")
    path = app.page.locator("#out-path input, input#out-path").first
    path.fill("/no/such/run")
    app.page.locator("#out-open").click()
    app.wait_idle()
    assert rows(app, "out-tallies") == []
    assert app.page.locator("#panel-Outputs").inner_text().strip()


# ------------------------------------------------------------------ Geometry
NEW_GEO = """New geometry
10  0  -5      imp:n=1
11  0   5 -6   imp:n=1
12  0   6      imp:n=0

5  rpp -1 1 -1 1 -1 1
6  so  20

nps 10
"""


def upload_geometry(app, tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text)
    app.page.locator("#geo-cad-upload input[type=file]").set_input_files(str(p))
    app.page.wait_for_timeout(600)
    app.wait_idle()


def test_geometry_deck_replace_confirmed(app, tmp_path):
    app.tab("Geometry")
    upload_geometry(app, tmp_path, "new.i", NEW_GEO)
    assert app.dialogs and "replace" in app.dialogs[-1].lower()
    app.settle_editor()
    text = app.editor_text()
    assert re.search(r"^10\s+0\s+-5", text, re.M) and "rpp -1 1" in text, text
    assert "1  so  10" not in text
    assert re.search(r"^F4:p", text, re.M) and "nps  1e6" in text        # data cards stay
    assert "check the tallies" in app.status()


def test_geometry_deck_replace_cancelled(app, tmp_path):
    app.tab("Geometry")
    before = app.editor_text()
    app.answer = False
    upload_geometry(app, tmp_path, "new.i", NEW_GEO)
    assert app.dialogs
    app.page.wait_for_timeout(500)
    assert app.editor_text() == before


def test_geometry_not_a_deck(app, tmp_path):
    app.tab("Geometry")
    upload_geometry(app, tmp_path, "empty.i", "just words\n")
    assert not app.dialogs
    assert "no cell cards" in app.page.locator("#geo-view-msg").inner_text()


def test_geometry_cad(app, tmp_path):
    app.tab("Geometry")
    app.pick("geo-cad-unit", "cm")
    upload_geometry(app, tmp_path, "cube.stl", CUBE_STL)
    app.page.wait_for_function(
        "() => { const s = window.store.getState(); return true; }")
    for _ in range(40):                                # the CAD job runs in the background
        if rows(app, "geo-parts"):
            break
        app.page.wait_for_timeout(500)
    assert len(rows(app, "geo-parts")) == 1
    assert not app.dialogs
    assert app.prop("geo-show", "value") == "cad"


def test_mesh_cad_parts_and_replace_geometry(app, tmp_path):
    """Mesh the CAD file's parts (all-parts settings plus one part's own), see it as a
    wireframe, then put it in the deck as its whole geometry (EMBED + fill cell)."""
    test_geometry_cad(app, tmp_path)
    app.page.locator("#panel-Geometry details summary", has_text="Unstructured mesh").click()
    assert "1 part of" in app.page.locator("#geo-mesh-what").inner_text()
    assert app.visible("#geo-mesh-parts-block")
    assert app.prop("geo-mesh-src", "value") == "cad"           # the deck's cells: an option
    assert not app.visible("#geo-mesh-src")                      # under More options
    for key, v in (("h_max", "4"), ("h_min", "2")):
        box = app.page.locator(f"#geo-opt-{key}")
        if box.count():
            box.fill(v)
            box.press("Enter")
    mp = rows(app, "geo-mesh-parts")
    assert len(mp) == 1 and mp[0]["mesh"] == "yes"
    app.pick("geo-mp-col", "Max edge")
    app.page.locator("#geo-mp-val").fill("3")
    app.page.locator("#geo-mp-apply").click()
    app.wait_idle()
    assert float(rows(app, "geo-mesh-parts")[0]["size"]) == 3
    app.page.locator("#geo-mesh-go").click()            # meshing runs from the Run tab
    app.wait_idle()
    assert app.side_title() == "Run" and app.prop("run-what", "value") == "mesh"
    assert "Meshes the CAD parts" in app.page.locator("#run-what-info").inner_text()
    assert app.visible("#run-to-geo") and not app.visible("#run-to-ds")
    if app.prop("run-where", "value") != "local":
        app.radio("run-where", "This computer")
    app.page.locator("#run-go").click()
    for _ in range(120):
        if "tets" in (app.prop("geo-mesh-report", "children") and
                      app.page.locator("#geo-mesh-report").text_content() or ""):
            break
        app.page.wait_for_timeout(500)
    app.page.wait_for_function(
        "() => (document.querySelector('#run-status') || {}).innerText.includes('Done')",
        timeout=30000)
    assert "the mesh is in the plotter" in app.page.locator("#run-status").inner_text()
    app.tab("Geometry")
    assert "tets" in app.page.locator("#geo-mesh-report").inner_text()
    app.wait_idle()                          # (the toolbar follows the view a moment later)
    assert app.prop("geo-show", "value") == "mesh" and app.visible("#geo-mesh-style-grp")
    app.radio("geo-mesh-style", "Wireframe")
    app.radio("geo-mesh-style", "Solid")
    # the mesh as a file: Abaqus (what MCNP embeds) and VTK (ParaView)
    for button, ext, head in (("#geo-dl-inp", ".inp", b"*Heading"), ("#geo-dl-vtk", ".vtk",
                                                                      b"# vtk DataFile")):
        app.page.locator(button).click()
        app.wait_idle()
        d = app.prop("geo-download", "data")
        assert d["filename"].endswith(ext), d["filename"]
        body = base64.b64decode(d["content"]) if d.get("base64") else d["content"].encode()
        assert body.lstrip().startswith(head), body[:60]
    assert app.visible("#geo-mesh-use")
    assert app.prop("geo-mesh-where", "value") == "replace"
    assert any(o["value"] == "0" or o["value"] == 0
               for o in app.prop("geo-mesh-where", "options"))   # or into universe 0
    app.page.locator("#geo-mesh-replace").click()
    app.page.wait_for_timeout(500)
    app.wait_idle()
    app.settle_editor()
    text = app.editor_text()
    assert re.search(r"^embed1 meshgeo=abaqus mgeoin=cube\.inp", text, re.M | re.I), text
    assert re.search(r"fill=1\b", text) and re.search(r"^1\s+RPP\b", text, re.M | re.I)
    assert "cube.inp" in app.page.locator("#geo-mesh-place-msg").inner_text()


def test_cad_ray_trace(app, tmp_path):
    test_geometry_cad(app, tmp_path)
    assert app.visible("#geo-render-grp")                  # Solids | Ray trace for CAD too
    app.radio("geo-render", "Ray trace")
    for _ in range(40):
        if "ray traced" in app.page.locator("#geo-title").inner_text():
            break
        app.page.wait_for_timeout(500)
    assert "ray traced" in app.page.locator("#geo-title").inner_text()
    app.radio("geo-render", "Solids")


def test_plotter_points_to_the_geometry_tab(app):
    app.radio("geo-show", "CAD")
    assert "Geometry tab" in app.page.locator("#geo-placeholder-text").inner_text()
    app.page.locator("#geo-goto").click()
    app.wait_idle()
    assert app.prop("panel-tabs", "data") == "Geometry"
    app.radio("geo-show", "Mesh")
    assert "Geometry tab" in app.page.locator("#geo-placeholder-text").inner_text()
    assert app.visible("#geo-goto")


STEP = ROOT.parent.parent / "cadcsg" / "examples" / "hard.step"


@pytest.mark.skipif(not STEP.exists(), reason="needs cadcsg's examples next to the suite")
def test_cad_to_csg_shows_the_parts(app):
    app.tab("Geometry")
    app.page.locator("#geo-cad-upload input[type=file]").set_input_files(str(STEP))
    for _ in range(120):
        if rows(app, "geo-parts"):
            break
        app.page.wait_for_timeout(500)
    assert len(rows(app, "geo-parts")) == 9
    app.page.locator("#geo-convert").click()                # no materials typed
    for _ in range(240):
        if "converted" in app.page.locator("#geo-convert-report").inner_text():
            break
        app.page.wait_for_timeout(500)
    app.settle_editor()
    rep = app.page.locator("#geo-convert-report").inner_text()
    assert "9 of 9 solids converted" in rep and "no material" in rep, rep
    assert app.prop("geo-show", "value") == "deck"          # the plotter shows the result
    for _ in range(120):
        if "drawn" in app.page.locator("#geo-view-msg").inner_text():
            break
        app.page.wait_for_timeout(500)
    msg = app.page.locator("#geo-view-msg").inner_text()
    assert "9 void cells drawn" in msg, msg                  # not "no cells to show"


def test_cut_planes(app):
    app.page.locator(".stage-drawer summary").click()
    app.page.wait_for_timeout(300)
    bar = app.page.locator(".stage-drawer")
    assert bar.locator("input").count() >= 1
    planes = app.prop("geo-planes", "data")
    assert isinstance(planes, list) and planes
    # the presets: plane 1 across x, then turned over
    app.page.locator("#geo-p1-x").click()
    app.wait_idle()
    assert [float(app.prop(f"geo-p1-n{a}", "value")) for a in "xyz"] == [1, 0, 0]
    app.page.locator("#geo-p1-flip").click()
    app.wait_idle()
    assert [float(app.prop(f"geo-p1-n{a}", "value")) for a in "xyz"] == [-1, 0, 0]
    app.page.locator("#geo-p1-z").click()
    app.wait_idle()
    assert [float(app.prop(f"geo-p1-n{a}", "value")) for a in "xyz"] == [0, 0, 1]
    app.page.locator(".stage-drawer summary").click()


def test_a_cell_hidden_from_the_legend(app):
    """A click on a cell in the plotter's legend hides it (and a second shows it)."""
    for _ in range(60):
        items = app.page.locator("[id*='\"type\":\"geo-item\"']")
        if items.count():
            break
        app.page.wait_for_timeout(500)
    items.first.click()
    app.wait_idle()
    hidden = app.prop("geo-hidden", "data")
    assert hidden and len(hidden) == 1
    items.first.click()
    app.wait_idle()
    assert not app.prop("geo-hidden", "data")
    assert not app.errors


def test_render_switch(app):
    app.radio("geo-render", "Ray trace")
    msg = app.page.locator("#geo-view-msg").inner_text()
    app.radio("geo-render", "Solids")
    assert "✕" not in msg or "trace" in msg.lower()


# ------------------------------------------------------------------ weight windows
def test_weight_windows_from_fmesh_and_link(app):
    app.tab("Outputs")
    run = app.server["dir"] / "wwrun"
    app.page.locator("#out-path input, input#out-path").first.fill(str(run))
    app.page.locator("#out-open").click()
    app.wait_idle(800)
    src = rows(app, "wwg-src")
    assert [r["tally"] for r in src] == ["FMESH14"] and src[0]["particle"] == "neutron"
    assert app.prop("wwg-src", "selected_rows") == [0]
    assert "(0, 0, 0) from SDEF in point.i" in app.page.locator("#wwg-src-point").inner_text()
    assert app.prop("wwg-out", "value").endswith("point.ww")
    app.radio("wwg-holes", "fill")
    app.page.locator("#wwg-go").click()
    app.wait_idle(800)
    assert "Wrote point.ww from FMESH14" in app.page.locator("#wwg-msg").inner_text()
    st = rows(app, "wwg-stats")
    assert st[0]["coverage"] == "100.0 %" and st[0]["source"] == "0.5"
    assert (run / "point.ww").exists()
    # opened in the plotter and handed to the VR tab
    assert app.prop("stage-view", "data") == "ww" and app.visible("#stage-ww")
    assert app.prop("ww-path", "value") == str(run / "point.ww")
    app.page.locator("#wwg-to-vr").click()
    app.wait_idle()
    assert app.side_title() == "Variance Reduction"
    assert app.prop("stage-view", "data") == "ww"      # the VR tab keeps showing them
    app.tab("Physics")
    app.wait_idle()
    assert app.prop("stage-view", "data") == "model"   # other tabs: the model
    app.tab("Variance Reduction")
    app.wait_idle()
    assert app.prop("stage-view", "data") == "ww"
    assert "File: n" in app.page.locator("#ww-link-status").inner_text()
    assert "wwinp=" in app.page.locator("#ww-run-line").inner_text()
    app.page.locator("#ww-link").click()
    app.settle_editor()
    assert re.search(r"^WWP:N\s+5 3 5 0 -1\s*$", app.editor_text(), re.M | re.I), app.editor_text()
    assert "SWITCHN" in app.status()
    assert "✓" in app.page.locator("#ww-link-status").inner_text()
    assert app.page.locator("#ww-link").is_disabled()


def test_a_runs_deck_into_the_editor(app):
    """The plotter's Results view: the run's own deck (beside its outputs) opens in the
    editor, named as the file it came from."""
    app.set_editor("placeholder\n")
    if app.side_title() != "Outputs":
        app.tab("Outputs")
    run = app.server["dir"] / "wwrun"
    app.page.locator("#out-path input, input#out-path").first.fill(str(run))
    app.page.locator("#out-open").click()
    app.wait_idle(800)
    assert app.prop("stage-view", "data") == "results"
    assert app.prop("out-3d-geo", "value") == "input"
    btn = app.page.locator("#out-3d-to-editor")
    assert not btn.is_disabled()
    btn.click()
    app.settle_editor()
    assert app.editor_text().startswith("Point source in water")
    assert "point.i" in app.page.locator("#filename-label").inner_text()
    assert not app.errors


def test_weight_windows_need_a_tally(app):
    app.tab("Outputs")
    app.page.locator("#out-path input, input#out-path").first.fill(
        str(app.server["dir"] / "wwrun"))
    app.page.locator("#out-open").click()
    app.wait_idle(800)
    app.page.locator("#wwg-src td.dash-select-cell input").first.uncheck(force=True)
    app.wait_idle()
    app.page.locator("#wwg-go").click()
    app.wait_idle()
    assert "tick at least one FMESH" in app.page.locator("#wwg-msg").inner_text()


def test_outputs_rebin(app):
    """Show F4 on a library binning: the bin it shares with the tally keeps MCNP's error,
    merged / split ones get one assuming independent bins, and the warning says so; Add as a tally copies F4 with
    the binning's E card into the editor's deck."""
    app.set_editor("t\n1 0 -1\n2 0 1\n\n1 so 5\n\nF4:n 1\nE4 1 5 20\nnps 10\n")
    app.tab("Outputs")
    path = app.page.locator("#out-path input, input#out-path").first
    path.fill(str(app.server["dir"] / "run" / "mctal"))
    app.page.locator("#out-open").click()
    app.wait_idle(800)
    row = app.page.locator("#out-tallies tr").filter(has_text="F4:n")
    row.locator("td.dash-select-cell input").check(force=True)
    app.wait_idle(600)
    if app.page.locator("#out-axis").inner_text().strip().lower() != "energy":
        app.pick("out-axis", "energy")
    assert app.visible("#out-rebin-wrap") and not app.visible("#out-rebin-row")
    app.pick("out-rebin", "Energy decades")
    app.wait_idle(600)
    note = app.page.locator("#out-rebin-note").inner_text()
    assert "1 as tallied" in note and "split" in note, note
    assert "independent" in app.page.locator("#out-rebin-warn").inner_text()
    app.page.locator("#out-values-box summary").click()
    errs = app.page.locator("#out-values td[data-dash-column='err']").all_inner_texts()
    how = app.page.locator("#out-values td[data-dash-column='how']").all_inner_texts()
    assert how[0] == "as tallied" and errs[0] != "—"
    assert all(e != "—" for e, h in zip(errs, how) if h != "outside the tally")
    app.page.locator("#out-rebin-add").click()
    app.settle_editor()
    text = app.editor_text()
    assert "F14:n 1" in text and re.search(r"^E14\s+1e-09", text, re.M), text
    assert "F14 added" in app.page.locator("#out-rebin-note").inner_text()


def test_plot_a_deck_holding_a_mesh(app):
    """A deck with an EMBED card is drawn from the deck: its mesh read from the file next
    to it, one surface per pseudo-cell, coloured as the cell MATCELL gives it; in ray
    trace mode it is drawn as solids, and says so."""
    app.page.locator("#files-strip").click()
    app.wait_idle()
    path = app.page.locator("#files-path input, input#files-path").first
    path.fill(str(app.server["dir"] / "umproject"))
    path.press("Enter")
    app.wait_idle()
    deck_button(app, "um_deck.i").click()
    app.settle_editor()
    assert app.editor_text().startswith("Deck with an embedded mesh")
    app.page.locator("#files-fold").click()                 # the drawer closed again
    app.wait_idle()

    def view_msg(word):
        for _ in range(120):
            msg = app.page.locator("#geo-view-msg").inner_text()
            if word in msg:
                return msg
            app.page.wait_for_timeout(500)
        return app.page.locator("#geo-view-msg").inner_text()
    msg = view_msg("drawn")
    assert "2 material cells drawn" in msg and "not found" not in msg, msg
    legend = app.page.locator("#stage-model").inner_text()
    assert "steel" in legend and "aluminium" in legend, legend
    app.radio("geo-render", "Ray trace")
    msg = view_msg("as solids")
    assert "drawn as solids" in msg, msg
    app.radio("geo-render", "Solids")
