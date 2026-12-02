"""Outputs › Reactor: a KCODE run with the core tallies — keff, ν̄ and the core's shape
read in, tallies per second at a power (list and plot), and the buckling table; a deck
without the tallies gets them from the button."""
import math


def _open(app, folder):
    app.tab("Outputs")
    app.page.locator("#out-path input, input#out-path").first.fill(str(folder))
    app.page.locator("#out-open").click()
    app.wait_idle(800)


def _value(app, tally):
    row = app.page.locator("#out-tallies tr").filter(has_text=tally)
    return float(row.locator('td[data-dash-column="value"]').inner_text())


def test_power_and_buckling(app):
    _open(app, app.server["dir"] / "kcoderun")
    assert app.visible("#rx-section")
    nubar = app.prop("rx-nubar", "value")
    assert nubar == round((0.12 * 40 + 0.006 * 100) / (0.05 * 40 + 0.002 * 100), 5)
    assert app.prop("rx-shape", "value") == "cylinder"
    assert app.prop("rx-d1", "value") == 50 and app.prop("rx-d2", "value") == 100
    assert "Shape from input deck core.i" in app.page.locator("#rx-shape-note").inner_text()
    table = app.page.locator("#rx-results").inner_text()
    assert "material buckling" in table and "0.98765" in table
    # the equations used, typeset (MathJax), with this run's numbers
    eq = app.page.locator("#rx-equations")
    eq.scroll_into_view_if_needed()
    app.page.wait_for_selector("#rx-equations mjx-container", timeout=20000)
    assert eq.locator("mjx-container").count() >= 10
    assert "B_g^2" in app.prop("rx-equations", "children")
    # per second at 3 GW: the list and the plot follow
    before = _value(app, "F14")
    app.page.locator("#rx-power").fill("3000")
    app.page.locator("#rx-power").press("Enter")
    app.wait_idle()
    rate = app.page.locator("#rx-rate").inner_text()
    s = 3e9 * nubar / (200 * 1.602176634e-13 * 0.98765)
    assert "S = P ν̄ / (Q keff)" in rate and f"{s:.4e}" in rate, rate
    app.radio("rx-mode", "per second at this power")
    app.wait_idle(600)
    assert math.isclose(_value(app, "F14"), before * s, rel_tol=1e-4)
    row = app.page.locator("#out-tallies tr").filter(has_text="F14")
    row.locator("td.dash-select-cell input").check(force=True)
    app.wait_idle(600)
    fig = app.prop("out-graph", "figure")
    assert "per second at 3000 MW" in fig["layout"]["yaxis"]["title"]["text"]
    app.radio("rx-mode", "per source neutron")
    app.wait_idle(600)
    assert math.isclose(_value(app, "F14"), before, rel_tol=1e-4)
    assert not app.errors


def test_core_tallies_added(app):
    app.set_editor("""bare
1 1 -2.0 -1 imp:n=1
2 0 1 imp:n=0

1 so 40

m1 92235 0.01 1001 2 8016 1
kcode 100 1 5 20
""")
    run = app.server["dir"] / "kcoderun"
    folder = app.server["dir"] / "kcode-bare"      # the same run without the core tallies
    if not folder.exists():
        folder.mkdir()
        text = (run / "core.im").read_text()
        head, _, rest = text.partition("tally")
        kcode = rest[rest.index("kcode"):]
        (folder / "bare.im").write_text(head.replace("ntal 2\n    14   24\n", "ntal 0\n") + kcode)
        (folder / "bare.i").write_text((run / "core.i").read_text().split("c ----")[0])
    _open(app, folder)
    assert app.visible("#rx-none") and not app.visible("#rx-shape-row")
    app.page.locator("#rx-add").click()
    app.settle_editor()
    text = app.editor_text()
    assert "c ---- reactor tallies" in text and "f14:n (1)" in text, text
    assert not app.errors
