"""Bateman tab › Irradiate the deck: the S_N plan from the Run tab, then the MCNP steps (step
1's deck, a run's MCTAL, the next step's deck)."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ACE = ROOT.parents[1] / "ordinates" / "tests" / "data"
pytestmark = pytest.mark.skipif(not (ACE / "2003.710nc").exists(),
                                reason="needs the ordinates package's test tables")


def _fill(app, id, value):
    box = app.page.locator(f"#{id}")
    box.fill(str(value))
    box.press("Enter")
    app.wait_idle()


def _mctal(tallies):
    out = ["mcnp       6.3   01/01/26 00:00:00     2          1000        0", " t",
           f"ntal {len(tallies)}", "  " + " ".join(str(t[0]) for t in tallies)]
    for tid, vals in tallies:
        out += [f"tally {tid:>4}    1    0    0", "     x", "f        1", "    0",
                "d        1", "u        0", "s        0", f"m        {len(vals)}",
                "c        0", "e        0", "t        0", "vals"]
        vv = [f"{v:.6E} 0.0100" for v in vals]
        out += ["  " + "  ".join(vv[k:k + 4]) for k in range(0, len(vv), 4)]
        out += ["tfc    1       1       1       1       1       1       1       1       1",
                "         1000  1.0E+00  1.0E-03  1.0E+00"]
    return "\n".join(out) + "\n"


def test_plan_then_mcnp_steps(app, server):
    xsdir = server["dir"] / "xsdir"
    xsdir.write_text(f"datapath={ACE}\natomic weight ratios\n 2003 2.989032\ndirectory\n"
                     " 2003.71c 2.989032 2003.710nc 0 1 1 0 0 0 2.5301e-08\n")
    app.tab("Materials")
    _fill(app, "xsdir-path", xsdir)
    app.set_editor((ROOT / "tests" / "gui" / "data" / "he3.i").read_text())
    app.tab("Deterministic Solve")                 # the plan's mesh and groups are set here
    for a in "xyz":
        _fill(app, f"ds-n-{a}", 8)
    for i, v in (("ds-gn", 6), ("ds-gth", 1), ("ds-pn", 1)):
        _fill(app, i, v)
    app.tab("Bateman")
    _fill(app, "bt-dep-s", "1e19")
    _fill(app, "bt-dep-t", "1")
    app.page.locator("#bt-dep-go").click()
    app.wait_idle()
    assert app.side_title() == "Run" and app.prop("run-what", "value") == "plan"
    assert "Bateman tab" in app.page.locator("#run-what-info").inner_text()
    if app.prop("run-where", "value") != "local":
        app.radio("run-where", "This computer")
    app.page.locator("#run-go").click()
    app.page.wait_for_function(
        "() => /Done|✕/.test((document.querySelector('#run-status') || {}).innerText || '')",
        timeout=240000)
    app.wait_idle(800)
    assert "the steps are in the Bateman tab" in app.page.locator("#run-status").inner_text()
    app.page.locator("#run-to-bt").click()
    app.wait_idle()
    assert app.side_title() == "Bateman"
    assert app.page.locator("#bt-dep-status").inner_text().startswith("Planned")
    steps = app.prop("bt-dep-steps", "data")
    assert len(steps) >= 4 and steps[0]["start"] == "0" and "cell 1" in steps[0]["by"]
    assert app.visible("#bt-dep-plot")
    # MCNP steps: step 1's deck, a run of it, the next step's deck
    app.page.locator("#bt-dep-start").click()
    app.settle_editor()
    text = app.editor_text()
    assert "depletion materials (written by the MCNP suite): step 1 of" in text
    st = app.prop("bt-dep-state", "data")
    vals = [1e-3] * len(st["bins"]["1"])
    m = server["dir"] / "step1.m"
    m.write_text(_mctal([(st["tally"], vals)]))
    _fill(app, "bt-dep-mctal", m)
    app.page.locator("#bt-dep-next").click()
    app.settle_editor()
    assert "step 2 of" in app.editor_text()
    assert app.prop("bt-dep-state", "data")["step"] == 1
    assert "Transmuted over step 1" in app.page.locator("#bt-dep-msg").inner_text()
    assert "Step 2 of" in app.page.locator("#bt-dep-where").inner_text()
