"""Bateman tab › Irradiate the deck, on a deck of three He-3 cells: the history (an
irradiation, then cooling), the S_N plan from the Run tab, then the MCNP steps (step 1's deck,
each run's MCTAL with E bins, the next step's deck; the cooling step without a run); and a
core's assemblies grouped into zones."""
from pathlib import Path

import pytest

from test_burn import _type
from test_editor_tallies import table_pick

ROOT = Path(__file__).resolve().parents[2]
ACE = ROOT.parents[1] / "ordinates" / "tests" / "data"
he3 = pytest.mark.skipif(not (ACE / "2003.710nc").exists(),
                         reason="needs the ordinates package's test tables")


def _fill(app, id, value):
    box = app.page.locator(f"#{id}")
    box.fill(str(value))
    box.press("Enter")
    app.wait_idle()


def _mctal(tallies, ebins):
    out = ["mcnp       6.3   01/01/26 00:00:00     2          1000        0", " t",
           f"ntal {len(tallies)}", "  " + " ".join(str(t[0]) for t in tallies)]
    for tid, nm in tallies:
        out += [f"tally {tid:>4}    1    0    0", "f        1", "    0",
                "d        1", "u        0", "s        0", f"m        {nm}",
                "c        0", f"et       {len(ebins) + 1}",
                "  " + " ".join(f"{e:.5E}" for e in ebins), "t        0", "vals"]
        vv = [f"{v:.6E} 0.0100" for _ in range(nm) for v in [1e-4] * len(ebins)
              + [1e-4 * len(ebins)]]
        out += ["  " + "  ".join(vv[k:k + 4]) for k in range(0, len(vv), 4)]
        out += [f"tfc    1       1       1       1       1       1       1       "
                f"{len(ebins) + 1}       1", "         1000  1.0E+00  1.0E-03  1.0E+00"]
    return "\n".join(out) + "\n"


@he3
def test_plan_then_mcnp_steps(app, server):
    xsdir = server["dir"] / "xsdir"
    xsdir.write_text(f"datapath={ACE}\natomic weight ratios\n 2003 2.989032\ndirectory\n"
                     " 2003.71c 2.989032 2003.710nc 0 1 1 0 0 0 2.5301e-08\n")
    app.tab("Materials")
    _fill(app, "xsdir-path", xsdir)
    app.set_editor((ROOT / "tests" / "data" / "depletion3.i").read_text())
    app.tab("Deterministic Solve")                 # the plan's mesh and groups are set here
    for a in "xyz":
        _fill(app, f"ds-n-{a}", 8)
    for i, v in (("ds-gn", 6), ("ds-gth", 1), ("ds-pn", 1)):
        _fill(app, i, v)
    app.tab("Bateman")
    app.page.locator("#bt-dep").scroll_into_view_if_needed()
    # a fixed source: a strength (no energy per fission), nothing repeated to split
    assert app.page.locator("#bt-dep-s-label").text_content() == "Source strength (particles/s)"
    assert not app.visible("#bt-dep-q-field") and not app.visible("#bt-dep-split")
    assert [o["value"] for o in app.prop("bt-dep-mats", "options")] == [1]
    _fill(app, "bt-dep-s", "1e19")
    # the history: irradiate 30 d, then cool 1 y (Add a period: cooling after irradiation)
    table_pick(app, "bt-dep-hist", 0, "unit", "d")
    _type(app, "bt-dep-hist", 0, "time", "30")
    app.page.locator("#bt-dep-add").click()
    app.wait_idle()
    hist = app.prop("bt-dep-hist", "data")
    assert [(r["kind"], r["time"], r["unit"]) for r in hist] == [("irradiate", 30, "d"),
                                                                 ("cool", 1, "d")]
    table_pick(app, "bt-dep-hist", 1, "unit", "y")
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
    assert len(steps) >= 3 and steps[0]["start"] == "0"
    assert steps[-1]["period"] == "cool" and steps[-1]["by"] == "no transport"
    assert all(s["period"] == "irradiate" for s in steps[:-1])
    assert "3 cells deplete (1, 2, 3)" in app.page.locator("#bt-dep-notes").inner_text()
    assert app.visible("#bt-dep-plot")
    # MCNP steps: each irradiation step's deck, a run of it, the next step's deck
    app.page.locator("#bt-dep-start").click()
    app.settle_editor()
    assert "depletion materials (written by the MCNP suite): step 1 of" in app.editor_text()
    k = 0
    while "its deck is written" in app.page.locator("#bt-dep-where").inner_text():
        st = app.prop("bt-dep-state", "data")
        eb = [e / 1e6 for e in sorted(st["bounds"])[1:]]
        tal = [(st["tally"] + 10 * j, len(st["bins"][str(c)]))
               for j, c in enumerate(sorted(int(c) for c in st["numbers"]))]
        m = server["dir"] / f"step{k}.m"
        m.write_text(_mctal(tal, eb))
        _fill(app, "bt-dep-mctal", m)
        app.page.locator("#bt-dep-next").click()
        app.settle_editor()
        k += 1
        assert f"Transmuted over step {k}" in app.page.locator("#bt-dep-msg").inner_text()
        assert app.prop("bt-dep-state", "data")["step"] == k
    # the cooling step: no run, no tallies
    assert k == len(steps) - 1
    assert "cooling, no run needed" in app.page.locator("#bt-dep-where").inner_text()
    assert app.page.locator("#bt-dep-next").inner_text() == "Decay to the next step"
    assert "depletion rate tallies" not in app.editor_text()
    _fill(app, "bt-dep-mctal", "")
    app.page.locator("#bt-dep-next").click()
    app.settle_editor()
    assert f"Decayed over step {k + 1}: the deck holds the materials at the end" in \
        app.page.locator("#bt-dep-msg").inner_text()
    assert f"All {len(steps)} steps done" in app.page.locator("#bt-dep-where").inner_text()


@he3
def test_zones_of_a_core(app, server):
    """A 5×5 core of assemblies: zoned by its lattice (the default), planned, and step 1's
    deck written zoned."""
    xsdir = server["dir"] / "xsdir"
    xsdir.write_text(f"datapath={ACE}\natomic weight ratios\n 2003 2.989032\ndirectory\n"
                     " 2003.71c 2.989032 2003.710nc 0 1 1 0 0 0 2.5301e-08\n")
    app.tab("Materials")
    _fill(app, "xsdir-path", xsdir)
    app.set_editor((ROOT / "tests" / "data" / "core_zones.i").read_text())
    app.tab("Deterministic Solve")
    for a, n in (("x", 20), ("y", 20), ("z", 2)):
        _fill(app, f"ds-n-{a}", n)
    for i, v in (("ds-gn", 4), ("ds-gth", 1), ("ds-pn", 1), ("ds-sample", 4)):
        _fill(app, i, v)
    app.tab("Bateman")
    app.page.locator("#bt-dep").scroll_into_view_if_needed()
    app.wait_idle()
    assert app.visible("#bt-dep-zones")
    assert app.prop("bt-dep-level", "value") == 40               # the core's lattice
    assert app.prop("bt-dep-ztol", "value") == 10
    app.pick("bt-dep-mats", "M1")                                # the fuel depletes
    _fill(app, "bt-dep-s", "1e19")
    app.page.locator("#bt-dep-go").click()
    app.wait_idle()
    if app.prop("run-where", "value") != "local":
        app.radio("run-where", "This computer")
    app.page.locator("#run-go").click()
    app.page.wait_for_function(
        "() => /Done|✕/.test((document.querySelector('#run-status') || {}).innerText || '')",
        timeout=240000)
    app.wait_idle(800)
    app.page.locator("#run-to-bt").click()
    app.wait_idle()
    notes = app.page.locator("#bt-dep-notes").inner_text()
    assert "Zones: 21 elements of lattice cell 40 (2 designs) →" in notes, notes
    assert " in [" in app.prop("bt-dep-steps", "data")[0]["by"]
    app.page.locator("#bt-dep-start").click()
    app.settle_editor()
    text = app.editor_text()
    assert "(zone " in text and "step 1 of" in text
