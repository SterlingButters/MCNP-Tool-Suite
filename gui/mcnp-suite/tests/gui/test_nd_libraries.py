"""Data › Nuclear data libraries: a repository on disk updated, two libraries installed
(an erratum with one), the xsdir written in an order, and the suite reading it."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import nd_repo  # noqa: E402


def _done(app, timeout=60):
    """Wait for the section's job to end."""
    t0 = time.time()
    app.page.wait_for_timeout(500)
    while app.prop("nd-busy", "data") and time.time() - t0 < timeout:
        app.page.wait_for_timeout(300)
    app.wait_idle(400)


def _tick(app, name):
    rows = app.prop("nd-libs", "data")
    i = next(k for k, r in enumerate(rows) if r["name"] == name)
    app.page.locator("#nd-libs td.dash-select-cell input").nth(i).click()
    app.wait_idle()


def test_update_install_write(app, server):
    root = server["dir"] / "nd"
    _, prof = nd_repo.build(root)
    cfg = server["dir"] / "config" / "lanl-nd-manager"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "config.json").write_text(json.dumps(
        {"version": "1.0.0", "profile": "test", "profiles": {"test": prof}}))
    if app.side_title() != "Data":
        app.tab("Data")
    app.page.locator("#nd-section").scroll_into_view_if_needed()
    app.page.locator("#nd-update").click()
    _done(app)
    assert "3 libraries" in app.page.locator("#nd-msg").inner_text()
    assert [r["name"] for r in app.prop("nd-libs", "data")] == ["↳ Lib81_e1", "Lib81", "Lib80x"]
    assert app.page.locator("#nd-install").is_disabled()          # nothing ticked

    _tick(app, "Lib81")
    _tick(app, "Lib80x")
    app.page.locator("#nd-install").click()
    _done(app)
    status = {r["name"]: r["status"] for r in app.prop("nd-libs", "data")}
    assert set(status.values()) == {"Installed"}, status          # the erratum came along
    items = app.page.locator("#nd-order-list .sort-item")
    assert items.evaluate_all("els => els.map(e => e.dataset.key)") == ["lib81", "lib80x"]
    assert app.page.locator("#nd-write").is_disabled()            # nothing ticked to write
    for key in ("lib81", "lib80x"):                               # ticked: in this order
        app.page.locator(f'#nd-order-list .sort-item[data-key="{key}"] .sort-inc').click()
        app.wait_idle()
    assert app.prop("nd-order", "data") == ["lib81", "lib80x"]
    a, b = (app.page.locator(f'#nd-order-list .sort-item[data-key="{k}"]').bounding_box()
            for k in ("lib81", "lib80x"))
    app.page.mouse.move(b["x"] + 200, b["y"] + b["height"] / 2)  # Lib80x dragged above
    app.page.mouse.down()
    for f in (0.3, 0.7, 1.0):
        app.page.mouse.move(b["x"] + 200, b["y"] + b["height"] / 2 - f * (b["y"] - a["y"] + 6))
        app.page.wait_for_timeout(50)
    app.page.mouse.up()
    app.wait_idle()
    assert app.prop("nd-order", "data") == ["lib80x", "lib81"]
    assert items.evaluate_all("els => els.map(e => e.dataset.key + (e.classList.contains('on')"
                              " ? '+' : '') + e.style.transform)") == ["lib80x+", "lib81+"]
    app.page.locator("#nd-write").click()
    _done(app)
    msg = app.page.locator("#nd-msg").inner_text()
    assert "Wrote xsdir_mcnp6.3, xsdir_all from Lib80x › Lib81_e1 › Lib81" in msg, msg
    assert "xsdir_mcnp6.3: 1 excluded" in msg
    assert app.prop("xsdir-path", "value") == prof["data path"] + "/xsdir_mcnp6.3"
    assert app.page.locator("#xsdir-status").inner_text().startswith("4 tables")  # (5 − 1002.80c)
    order = {r["name"]: r["order"] for r in app.prop("nd-libs", "data")}
    assert order == {"Lib80x": 1, "↳ Lib81_e1": 2, "Lib81": 3}


def test_profile_delete_asks_first(app, server):
    cfg = server["dir"] / "config" / "lanl-nd-manager"
    if app.side_title() != "Data":
        app.tab("Data")
    app.page.locator("#nd-new-name").fill("spare")
    app.page.locator("#nd-add-profile").click()
    app.wait_idle()
    assert app.prop("nd-profile", "value") == "spare"
    app.answer = False                                            # Cancel
    app.page.locator("#nd-del-profile").click()
    app.wait_idle()
    assert app.dialogs and app.dialogs[-1].startswith("Delete the profile spare?")
    assert "spare" in json.loads((cfg / "config.json").read_text())["profiles"]   # kept
    app.answer = True                                             # OK
    app.page.locator("#nd-del-profile").click()
    app.wait_idle()
    assert "spare" not in json.loads((cfg / "config.json").read_text())["profiles"]
    assert app.prop("nd-profile", "value") != "spare"


def test_new_rules_reviewed_and_all_shown(app, server):
    """A code's new xsdir rules (its support file changed) wait after Update, listed, for
    Use the new rules / Keep the current; All shown ticks what the table's filter shows."""
    root = server["dir"] / "nd2"
    repo, prof = nd_repo.build(root)
    cfg = server["dir"] / "config" / "lanl-nd-manager"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "config.json").write_text(json.dumps(
        {"version": "1.0.0", "profile": "two", "profiles": {"two": prof}}))
    app.page.reload()
    app.page.wait_for_selector(".cm-content")
    app.wait_idle(500, 60000)
    if app.side_title() != "Data":
        app.tab("Data")
    app.page.locator("#nd-section").scroll_into_view_if_needed()
    app.page.locator("#nd-update").click()
    _done(app)
    assert not app.visible("#nd-pending")
    # the support file changes: another table left out
    sup = json.loads((repo / "support.json").read_text())
    sup["date"] = "2026-01-01"
    sup["directories"]["xsdir_mcnp6.3"]["exclusion list"]["Lib80x"].append(
        {"identifier": r"^8016\.80c", "reason": "test"})
    (repo / "support.json").write_text(json.dumps(sup))
    for button, said in (("#nd-keep", "The current rules kept."),
                         ("#nd-accept", "New rules kept: Write XSDIR to apply them.")):
        app.page.locator("#nd-update").click()
        _done(app)
        assert app.visible("#nd-pending")
        pend = app.page.locator("#nd-pending").inner_text().lower()   # (heading in caps)
        assert "mcnp: new xsdir rules (2026-01-01)" in pend and "8016" in pend, pend
        app.page.locator(button).click()
        app.wait_idle()
        assert said in app.page.locator("#nd-msg").inner_text()
        assert not app.visible("#nd-pending")
    # All shown: what the filter leaves (production only), then everything
    app.page.locator("#nd-libs .dash-filter input").first.fill("Lib8")
    app.page.keyboard.press("Enter")
    app.wait_idle()
    app.page.locator("#nd-all").click()
    app.wait_idle()
    shown = len(app.prop("nd-libs", "derived_virtual_data"))
    assert len(app.prop("nd-libs", "selected_rows")) == shown >= 2
    assert not app.page.locator("#nd-download").is_disabled()
    assert not app.errors
