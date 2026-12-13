"""Phantoms: a phantom deck made in the Geometry tab (the library, Add a body), READ files
as documents, and the Deterministic Solve's Phantom mode aimed at it."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ACE = ROOT.parents[1] / "ordinates" / "tests" / "data"


def open_project(app, folder):
    app.page.locator("#files-strip").click()
    app.wait_idle()
    path = app.page.locator("#files-path input, input#files-path").first
    path.fill(str(folder))
    path.press("Enter")
    app.wait_idle()


def open_deck(app, name):
    """A deck of the project opened from the browser, which then folds away."""
    app.page.locator(".files-deck").filter(has_text=name).first.click()
    app.settle_editor()
    app.page.locator("#files-fold").click()
    app.wait_idle()


def show(app, tab):
    """Open ``tab`` (clicking the open tab would fold it)."""
    if app.side_title() != tab:
        app.tab(tab)


def add_body(app, kind, params, mat=None, rho=None, name=""):
    if app.prop("geo-body-kind", "value") != kind:
        app.pick("geo-body-kind", kind, exact=True)
    app.page.locator("#geo-body-params").fill(params)
    if mat is not None:
        app.pick("geo-body-mat", mat)
    if rho is not None:
        app.page.locator("#geo-body-rho").fill(str(rho))
    app.page.locator("#geo-body-name").fill(name)
    app.page.locator("#geo-body-add").click()
    app.settle_editor()


def test_a_phantom_made_in_the_geometry_tab(app, server):
    proj = server["dir"] / "phproject"
    proj.mkdir(exist_ok=True)
    (proj / "ambient.i").write_text((ROOT / "tests" / "gui" / "data" / "he3.i").read_text())
    open_project(app, proj)
    open_deck(app, "ambient.i")
    app.tab("Geometry")
    assert "No phantoms yet" in app.page.locator("#geo-ph-list").inner_text()
    app.page.locator("#geo-ph-name").fill("vehicle")
    app.page.locator("#geo-ph-new").click()
    app.settle_editor()
    assert app.editor_text().startswith("Phantom: vehicle")
    assert (proj / "phantoms" / "vehicle.i").exists()
    # the ambient deck waits in its tab; the phantom is marked as one
    assert app.page.locator(".doc-tab").filter(has_text="ambient.i").count() == 1
    assert app.page.locator(".ph-row").filter(has_text="vehicle").count() == 1
    # its material, then its bodies: hull, cabin (void), target
    app.set_editor(app.editor_text() + "m1  2003 1\n")
    show(app, "Geometry")
    add_body(app, "RPP", "-5 5 -4 4 -4 4", mat="M1", rho=-0.4, name="hull")
    add_body(app, "RPP", "-4 4 -3 3 -3 3", mat="void", name="cabin")
    add_body(app, "RPP", "-1 1 -1 1 -1 1", mat="M1", rho=-0.4, name="target")
    t = app.editor_text()
    assert "rpp -5 5 -4 4 -4 4" in t and "$ target" in t and "Added cell" in app.status()
    # a body outside the world is refused, with why
    add_body(app, "SPH", "0 0 0 5000", mat="void")
    assert "outside" in app.status()
    # its target: an F4 on the target's cell with a response
    cid = re.search(r"^(\d+)\s+1\s+-0\.4\s+-\d+\s.*\$ target", app.editor_text(), re.M).group(1)
    app.set_editor(app.editor_text() + f"F4:n {cid}\nDE4 1e-8 1 20\nDF4 1 0.5 0.2\n")
    app.page.locator("#save").click()
    app.wait_idle()
    assert "F4:n" in (proj / "phantoms" / "vehicle.i").read_text()
    show(app, "Geometry")
    assert "F4:n target" in app.page.locator(".ph-row").filter(has_text="vehicle").inner_text()
    assert not app.errors, app.errors


def test_read_files_open_as_documents(app, server):
    proj = server["dir"] / "readproj"
    proj.mkdir(exist_ok=True)
    (proj / "mats.inc").write_text("m1  2003 1\n")
    deck = (ROOT / "tests" / "gui" / "data" / "he3.i").read_text().replace(
        "m1  2003 1\n", "read file=mats.inc\n")
    (proj / "withread.i").write_text(deck)
    open_project(app, proj)
    open_deck(app, "withread.i")
    chip = app.page.locator(".doc-read").filter(has_text="mats.inc")
    assert chip.count() == 1
    chip.click()
    app.settle_editor()
    assert app.editor_text().startswith("m1  2003 1")
    assert app.page.locator(".doc-tab").filter(has_text="withread.i").count() == 1


@pytest.mark.skipif(not (ACE / "2003.710nc").exists(),
                    reason="needs the ordinates package's test tables")
def test_phantom_mode_aims_windows_at_the_vehicle(app, server):
    import shutil
    proj = server["dir"] / "phsolve"
    (proj / "phantoms").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "tests" / "gui" / "data" / "vehicle.i", proj / "phantoms" / "vehicle.i")
    (proj / "ambient.i").write_text((ROOT / "tests" / "gui" / "data" / "he3.i").read_text())
    xsdir = server["dir"] / "xsdir"
    xsdir.write_text(f"datapath={ACE}\natomic weight ratios\n 2003 2.989032\ndirectory\n"
                     " 2003.71c 2.989032 2003.710nc 0 1 1 0 0 0 2.5301e-08\n")
    app.load_xsdir(xsdir, then="Materials")      # (the Data tab's view covers the editor)
    open_project(app, proj)
    open_deck(app, "ambient.i")
    app.tab("Deterministic Solve")
    app.page.locator("#ds-mode label", has_text="Phantom").click()
    app.wait_idle()
    assert app.visible("#ds-ph-section") and not app.visible("#ds-tallies-section")
    assert "wherever" in app.page.locator("#ds-mode-hint").inner_text()
    for a, n in zip("xyz", (8, 8, 8)):
        f = app.page.locator(f"#ds-n-{a}")
        f.fill(str(n))
        f.press("Enter")
    for i, v in (("#ds-gn", 6), ("#ds-gth", 1), ("#ds-pn", 1), ("#ds-ph-cells", 10)):
        app.page.locator(i).fill(str(v))
        app.page.locator(i).press("Enter")
    app.wait_idle()
    app.pick("ds-ph-pick", "vehicle")
    assert app.prop("ds-ph-target", "value") == 4
    app.page.locator("#ds-ph-add").click()
    app.wait_idle()
    rows = app.prop("ds-ph-table", "data")
    assert len(rows) == 1 and rows[0]["name"] == "vehicle" and rows[0]["response"] == "DE / DF"
    app.pick("ds-ph-region", "3")
    app.pick("ds-ph-quad", "4×4")
    # solve from the Run tab
    app.page.locator("#ds-go").click()
    app.wait_idle()
    if app.prop("run-where", "value") != "local":
        app.radio("run-where", "This computer")
    app.page.locator("#run-go").click()
    app.page.wait_for_function(
        "() => { const t = (document.querySelector('#ds-status') || {}).innerText || '';"
        " return t.startsWith('Done') || t.startsWith('✕'); }", timeout=240000)
    app.wait_idle()
    app.tab("Deterministic Solve")
    status = app.page.locator("#ds-status").inner_text()
    assert status.startswith("Done"), status + app.page.locator("#ds-log").inner_text()
    summ = app.page.locator("#ds-summary").inner_text()
    assert "vehicle" in summ and ".phantom.ww" in summ
    assert (proj / "ambient.phantom.ww").exists()
    assert app.visible("#ds-ph-results") and app.visible("#ds-ph-abar")
    assert "target F4:n" in app.page.locator("#ds-ph-summary").inner_text()
    assert app.prop("ds-field", "value") == "phantom:vehicle"
    app.pick("ds-ph-group", "group 1")
    assert app.page.locator("#ds-ph-angle .main-svg").count() >= 1
    assert app.visible("#ds-cadis-actions")
    assert not app.errors, app.errors
