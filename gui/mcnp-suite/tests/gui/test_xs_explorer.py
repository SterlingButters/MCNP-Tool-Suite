"""The cross-section explorer (Data tab, the plotter's Cross sections view): materials of the
cells ticked in Cell assignments (View in Data; at their densities) or of the new material,
the σ of the nuclides ticked in Constituents, line styles keyed under the reaction toggles,
and no placeholder legend traces."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DECK = """xs explorer
1 1 -1.0 -1 imp:n,p=1   $ water
2 1 -0.5 1 -2 imp:n,p=1   $ light water
3 2 0.08 2 -3 imp:n,p=1   $ fuel
4 0 3 imp:n,p=0

1 so 1
2 so 2
3 so 3

mode n p
m1 1001 2 8016 1
m2 92235 1 8016 2
nps 10
"""


@pytest.fixture
def xsdata(tmp_path):
    spec = importlib.util.spec_from_file_location("unit_conftest", ROOT / "conftest.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.make_datadir(tmp_path)


def tick(app, n):
    app.page.locator("#ca-table td.dash-select-cell input").nth(n).click()
    app.wait_idle()


def figure(app, kind="n"):
    return app.prop(f"xs-{kind}-plot", "figure")


def test_explorer(app, xsdata):
    if app.side_title() != "Materials":
        app.tab("Materials")
    box = app.page.locator("#xsdir-path")
    box.fill(str(xsdata / "xsdir"))
    box.press("Enter")
    app.wait_idle()
    app.set_editor(DECK)
    assert app.page.locator("#iso-table td.dash-select-cell").count() == 0   # no ticks there
    tick(app, 0)                                       # cell 1: M1 at 1.0 g/cm³
    tick(app, 2)                                       # cell 3: M2
    app.page.locator("#ca-to-data").click()            # Cell assignments › View in Data
    app.wait_idle(600)
    assert app.side_title() == "Data" and app.prop("da-mode", "value") == "cells"
    assert app.prop("da-cells", "value") == [1, 3]
    cells = app.prop("da-cellparts", "data")
    assert [(r["cell"], r["nuclide"]) for r in cells] == [(1, "H-1"), ("", "O-16"),
                                                          (3, "U-235"), ("", "O-16")]
    shapes = app.prop("da-chart", "figure")["layout"]["shapes"]
    # every row ticked: all three filled, and the plotter shows them (Cross sections first)
    assert app.prop("da-sel", "data") == ["H-1", "O-16", "U-235"]
    assert len([s for s in shapes if s.get("fillcolor")]) == 3
    assert app.visible("#da-v-xs") and not app.visible("#da-v-decay")
    assert app.page.locator("#xs-n-block .xs-key-item").count() >= 4          # the line key
    fig = figure(app)
    assert all(t["x"] and t["x"] != [None] for t in fig["data"])     # every trace a curve
    legend = [t["name"] for t in fig["data"] if t.get("showlegend")]
    assert "M1" in legend and "M2" in legend
    micro = lambda: {t["meta"].split(" · ")[0] for t in figure(app)["data"]   # noqa: E731
                     if t.get("yaxis") != "y2"}
    before = micro()
    # U-235's row unticked: its σ goes (and its square is outlined only)
    app.page.locator("#da-cellparts td.dash-select-cell input").nth(2).click()
    app.wait_idle()
    assert app.prop("da-sel", "data") == ["H-1", "O-16"]
    after = micro()
    assert after and after < before, (before, after)
    # M1 at its second density too: two M1 curves, told apart by density
    app.pick("da-cells", "cell 2")
    names = [t["name"] for t in figure(app)["data"] if t.get("showlegend")]
    assert {"M1 · 1 g/cm³", "M1 · 0.5 g/cm³", "M2"} <= set(names), names
    # a new material: its nuclides' σ, and its Σ once it has a density
    app.radio("da-mode", "New material")
    app.page.locator("#da-z").fill("92")
    app.page.locator("#da-z").press("Enter")
    app.page.locator("#da-n").fill("143")
    app.page.locator("#da-n").press("Enter")
    app.wait_idle()
    b = app.box("#da-chart .nsewdrag")
    app.page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    app.wait_idle()
    assert [r["nuclide"] for r in app.prop("da-parts", "data")] == ["U-235", ""]
    assert "Give a density" in app.page.locator("#xs-hint").inner_text()
    assert not [t for t in figure(app)["data"] if t.get("yaxis") == "y2"]   # σ only
    app.page.locator("#da-rho").fill("1")
    app.page.locator("#da-rho").press("Enter")
    app.wait_idle()
    names = [t["name"] for t in figure(app)["data"] if t.get("showlegend")]
    assert "new material" in names, names


def test_thermal_scattering_card(app, xsdata):
    """M1 is H + O: lwtr.20t is suggested; picking it writes MT1 right after M1, and the
    material list shows it; clearing the pick removes the card."""
    if app.side_title() != "Materials":
        app.tab("Materials")
    box = app.page.locator("#xsdir-path")
    box.fill(str(xsdata / "xsdir"))
    box.press("Enter")
    app.wait_idle()
    app.set_editor(DECK)
    app.page.locator("#mat-list td.dash-select-cell input").first.click()
    app.wait_idle()
    opts = app.prop("mat-mt", "options")
    assert [o["value"] for o in opts] == ["lwtr.20t"] and "suggested" in opts[0]["label"]
    assert "water" in app.page.locator("#mat-mt-note").inner_text()
    app.pick("mat-mt", "lwtr.20t")
    app.settle_editor()
    lines = app.editor_text().splitlines()
    assert lines[lines.index("m1 1001 2 8016 1") + 1] == "MT1 lwtr.20t"
    assert app.prop("mat-list", "data")[0]["sab"] == "lwtr.20t"
    app.page.locator("#mat-mt .dash-dropdown-clear, #mat-mt [aria-label='Clear all']").first.click()
    app.wait_idle()
    app.settle_editor()
    assert "MT1" not in app.editor_text()
