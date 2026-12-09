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
    assert [o["label"] for o in app.prop("nd-order", "options")] == ["Lib81", "Lib80x"]

    for lab in ("Lib80x", "Lib81"):                               # Lib80x first
        app.page.locator("#nd-order").click()
        app.page.locator(".dash-dropdown-content .dash-dropdown-option").filter(
            has_text=lab).first.click()
        app.page.keyboard.press("Escape")
        app.wait_idle()
    app.page.locator("#nd-write").click()
    _done(app)
    msg = app.page.locator("#nd-msg").inner_text()
    assert "Wrote xsdir_mcnp6.3, xsdir_all from Lib80x › Lib81_e1 › Lib81" in msg, msg
    assert "xsdir_mcnp6.3: 1 excluded" in msg
    assert app.prop("xsdir-path", "value") == prof["data path"] + "/xsdir_mcnp6.3"
    assert app.page.locator("#xsdir-status").inner_text().startswith("4 tables")  # (5 − 1002.80c)
    order = {r["name"]: r["order"] for r in app.prop("nd-libs", "data")}
    assert order == {"Lib80x": 1, "↳ Lib81_e1": 2, "Lib81": 3}
