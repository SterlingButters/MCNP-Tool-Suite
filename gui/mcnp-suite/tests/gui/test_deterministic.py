"""Deterministic Solve tab: a forward solve of the deck's tallies, then a CADIS solve whose
.ww file the Variance Reduction tab picks up."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ACE = ROOT.parents[1] / "ordinates" / "tests" / "data"
pytestmark = pytest.mark.skipif(not (ACE / "2003.710nc").exists(),
                                reason="needs the ordinates package's test tables")


@pytest.fixture
def he3(app, server):
    xsdir = server["dir"] / "xsdir"
    xsdir.write_text(f"datapath={ACE}\natomic weight ratios\n 2003 2.989032\ndirectory\n"
                     " 2003.71c 2.989032 2003.710nc 0 1 1 0 0 0 2.5301e-08\n")
    app.tab("Materials")
    box = app.page.locator("#xsdir-path")
    box.fill(str(xsdir))
    box.press("Enter")
    app.wait_idle()
    app.set_editor((ROOT / "tests" / "gui" / "data" / "he3.i").read_text())
    app.tab("Deterministic Solve")
    for a, n in zip("xyz", (10, 10, 10)):
        f = app.page.locator(f"#ds-n-{a}")
        f.fill(str(n))
        f.press("Enter")
    for i, v in (("#ds-gn", 6), ("#ds-gth", 1), ("#ds-pn", 1)):
        app.page.locator(i).fill(str(v))
        app.page.locator(i).press("Enter")
    app.wait_idle()
    return app


def _solve(app, timeout=240000):
    """Solve in the Run tab → Run; back to the tab once it's done."""
    app.page.locator("#ds-go").click()
    app.wait_idle()
    assert app.side_title() == "Run" and app.prop("run-what", "value") == "dx"
    if app.prop("run-where", "value") != "local":
        app.radio("run-where", "This computer")
    app.page.locator("#run-go").click()
    # (wait for this run to start: the last one's "Done" is still there until it does)
    app.page.wait_for_function(
        "() => !(document.querySelector('#ds-status') || {}).innerText.startsWith('Done')",
        timeout=30000)
    app.page.wait_for_function(
        "() => (document.querySelector('#ds-status') || {}).innerText.startsWith('Done') || "
        "(document.querySelector('#ds-status') || {}).innerText.startsWith('✕')",
        timeout=timeout)
    app.wait_idle()
    assert "Done" in app.page.locator("#run-status").inner_text() or \
        "✕" in app.page.locator("#run-status").inner_text()
    app.tab("Deterministic Solve")
    return app.page.locator("#ds-status").inner_text()


def _tick(app, tally, on=True):
    row = app.page.locator("#ds-tallies tbody tr", has_text=tally).first
    box = row.locator("td.dash-select-cell input")
    box.check() if on else box.uncheck()
    app.wait_idle()


def test_forward_then_cadis_to_variance_reduction(he3):
    app = he3
    rows = app.page.locator("#ds-tallies tbody tr").all_inner_texts()
    assert any("F4:n" in t for t in rows) and any("FMESH14" in t for t in rows), rows
    # Select all ticks every usable tally; then back to just F4
    app.page.locator("#ds-tally-all").click()
    app.wait_idle()
    n_ok = sum(r["ok"] == "yes" for r in app.prop("ds-tallies", "data"))
    assert len(app.prop("ds-tallies", "selected_rows")) == n_ok > 1
    assert app.page.locator("#ds-tally-note").inner_text().startswith(f"{n_ok} of {n_ok}")
    for t in ("F5:n", "FMESH14", "F2:n", "F1:n"):
        _tick(app, t, False)
    assert app.page.locator("#ds-tally-note").inner_text().startswith(f"1 of {n_ok}")
    # forward: every supported tally, with the preset (no extrapolation, to keep it quick)
    app.page.locator("#ds-mode label", has_text="Forward").click()
    app.wait_idle()
    assert "deterministic stand-in" in app.page.locator("#ds-mode-hint").inner_text() or \
        "tallies" in app.page.locator("#ds-mode-hint").inner_text()
    if app.page.locator("#ds-extrap input").is_checked():
        app.page.locator("#ds-extrap input").uncheck()
    for t in ("F5:n", "FMESH14", "F2:n"):
        _tick(app, t)
    status = _solve(app)
    assert status.startswith("Done"), status
    rows = app.page.locator("#ds-table tbody tr").all_inner_texts()
    assert any("F4:n" in r for r in rows) and any("F5:n" in r for r in rows), rows
    assert app.visible("#ds-slice") and app.visible("#ds-spectrum")
    # CADIS for the F4 tally
    app.page.locator("#ds-mode label", has_text="CADIS").first.click()
    app.wait_idle()
    for t in ("F5:n", "FMESH14", "F2:n"):
        _tick(app, t, False)
    status = _solve(app)
    assert status.startswith("Done"), status
    assert ".cadis.ww" in app.page.locator("#ds-summary").inner_text()
    # the same windows bias the deck's SDEF (SB on its energy histogram) …
    app.page.locator("#ds-bias").click()
    app.settle_editor()
    assert re.search(r"^SB1 D 0 ", app.editor_text(), re.M | re.I), app.editor_text()
    assert "D1 (ERG)" in app.page.locator("#ds-bias-msg").inner_text()
    # … and an arbitrary source (RSSA) drawn by their importance
    app.tab("Source")
    app.page.locator("#ss-section").scroll_into_view_if_needed()
    app.radio("ss-bias", "the Deterministic Solve's importance")
    app.page.wait_for_function("() => (document.querySelector('#ss-report') || {})"
                               ".innerText.includes('Deterministic Solve')", timeout=60000)
    app.tab("Deterministic Solve")
    app.page.locator("#ds-to-vr").click()
    app.wait_idle()
    assert app.side_title() == "Variance Reduction"
    assert app.prop("ww-path", "value").endswith(".cadis.ww")
    assert not app.errors, app.errors


BIG = Path(__import__("os").environ.get("ORDINATES_ACE_DIR", "/nonexistent"))
COUPLED = """coupled: a U-235 ball making photons, a void shell where they are counted
1 1 -18.75 -1 imp:n=1 imp:p=1
2 0 1 -2 imp:n=1 imp:p=1
3 0 2 imp:n=0 imp:p=0

1 so 2
2 so 6

mode n p
m1 92235.71c 1
sdef pos=0 0 0 erg=2 par=1
f4:p 2
nps 1000
"""


@pytest.mark.skipif(not (BIG / "92235.710nc").exists(),
                    reason="set ORDINATES_ACE_DIR to a folder with 92235.710nc")
def test_secondary_photons(app, server):
    """CADIS on a photon tally of a neutron source: where its photons are born (by
    reaction, material, cell; by the parent neutron's energy), the maps on the slice, and
    the PIKMT copy of the deck next to it."""
    xsdir = server["dir"] / "xsdir-u5"
    xsdir.write_text(f"datapath={BIG}\natomic weight ratios\n 92235 233.0248\ndirectory\n"
                     " 92235.71c 233.0248 92235.710nc 0 1 1 0 0 0 2.5301e-08\n"
                     f" 92000.84p 236.0 {ACE / '12000.84p'} 0 1 1 0 0 0 0\n")
    app.tab("Materials")
    box = app.page.locator("#xsdir-path")
    box.fill(str(xsdir))
    box.press("Enter")
    app.wait_idle()
    folder = server["dir"] / "coupled"
    folder.mkdir(exist_ok=True)
    (folder / "coupled.i").write_text(COUPLED)
    app.page.locator("#files-strip").click()            # open it from the project browser
    app.wait_idle()
    path = app.page.locator("#files-path input, input#files-path").first
    path.fill(str(folder))
    path.press("Enter")
    app.wait_idle()
    app.page.locator(".files-deck").filter(has_text="coupled.i").first.click()
    app.settle_editor()
    if app.visible("#files-fold"):
        app.page.locator("#files-fold").click()
        app.wait_idle()
    app.tab("Deterministic Solve")
    for a in "xyz":
        for k, v in (("lo", -6), ("hi", 6), ("n", 8)):
            f = app.page.locator(f"#ds-{k}-{a}")
            f.fill(str(v))
            f.press("Enter")
    for i, v in (("#ds-gn", 6), ("#ds-gth", 1), ("#ds-gp", 4), ("#ds-pn", 1),
                 ("#ds-wwbins", 3)):
        app.page.locator(i).fill(str(v))
        app.page.locator(i).press("Enter")
    app.wait_idle()
    # the tally ticked by default (no click) is the one solved for
    assert app.prop("ds-tallies", "selected_rows") == [0]
    assert _solve(app).startswith("Done")
    assert app.visible("#ds-sec")
    summary = app.page.locator("#ds-sec-summary").inner_text()
    assert "100.0 % from photons the neutrons make" in summary, summary
    rows = app.prop("ds-sec-table", "data")
    assert rows and all(r["what"].startswith("92235.71c · ") for r in rows)
    assert "PIKMT 92235.71c" in app.page.locator("#ds-pikmt").inner_text()
    app.radio("ds-sec-by", "by material")
    app.wait_idle()
    assert [r["what"] for r in app.prop("ds-sec-table", "data")] == ["M1 at -18.75"]
    app.pick("ds-field", "through photons")
    app.wait_idle()
    assert "through photons" in app.prop("ds-slice", "figure")["layout"]["title"]["text"]
    # the .ww file: three energy bins per particle
    path = Path(app.prop("ds-result", "data")["path"])
    head = path.read_text().split("\n")[:3]
    assert head[0].split()[2] == "2"                       # two particles
    app.page.locator("#ds-pikmt-copy").click()
    app.wait_idle()
    copy = folder / "coupled-pikmt.i"
    assert copy.exists() and "pikmt 92235.71c" in copy.read_text().lower()
    assert "coupled-pikmt.i" in app.page.locator("#ds-pikmt-msg").inner_text()
    assert not app.errors


def test_forward_from_the_arbitrary_source(he3):
    """Source: the arbitrary source (Sources tab: an isotropic 1 MeV point at the origin to
    start) — binned on the mesh and groups."""
    app = he3
    app.page.locator("#ds-mode label", has_text="Forward").click()
    app.wait_idle()
    if app.page.locator("#ds-extrap input").is_checked():
        app.page.locator("#ds-extrap input").uncheck()
    if not app.prop("ds-tallies", "selected_rows"):
        _tick(app, "F4:n")
    app.radio("ds-source", "the arbitrary source")
    status = _solve(app)
    assert status.startswith("Done"), status
    notes = app.page.locator("#ds-notes").inner_text()
    assert "the arbitrary source, 200,000 particles" in notes, notes


def test_a_deck_with_a_tet_mesh_offers_it(app):
    """A deck that embeds a mesh (EMBED) can be solved on it: picked when the tab opens,
    with the tet schemes; a deck without one can't."""
    deck = (ROOT / "tests" / "gui" / "data" / "um_deck.i").read_text()
    app.set_editor(deck)
    app.tab("Deterministic Solve")
    app.wait_idle()
    opts = {o["value"]: o.get("disabled") for o in app.prop("ds-geom", "options")}
    assert opts == {"voxels": False, "tets": False}
    assert app.prop("ds-geom", "value") == "tets"
    assert "embedded tet mesh" in app.page.locator("#ds-mesh-hint").inner_text()
    assert app.visible("#ds-scheme-tets") and not app.visible("#ds-scheme-grid")
    assert not app.visible("#ds-sample-box")
    app.radio("ds-geom", "Voxels")
    assert app.visible("#ds-scheme-grid") and app.visible("#ds-sample-box")
    assert not app.errors
