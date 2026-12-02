"""The theme editor: preview a role, save a theme of your own, use it (page reloads)."""


def css_var(app, name):
    return app.page.evaluate(
        f"() => getComputedStyle(document.documentElement).getPropertyValue('--{name}').trim()")


def test_theme_preview_save_and_use(app):
    assert css_var(app, "primary").lower() == "#2f5fd0"           # Light, the default
    app.page.locator("#theme-open").click()
    app.wait_idle()
    assert app.visible("#theme-pop")
    app.pick("theme-pick", "Nebula")
    assert css_var(app, "background").lower() == "#100b24"        # previewed at once
    box = app.page.locator('[id*="theme-hex"][id*="primary"]')
    box.fill("#00b0a0")
    box.press("Enter")
    app.wait_idle()
    assert css_var(app, "primary").lower() == "#00b0a0"
    app.page.locator("#theme-use").click()                        # an edited built-in
    app.wait_idle()
    assert "Save as" in app.page.locator("#theme-msg").inner_text()
    app.page.locator("#theme-name").fill("Teal nebula")
    app.page.locator("#theme-save").click()
    app.wait_idle()
    assert app.prop("theme-pick", "value") == "Teal nebula"
    app.page.locator("#theme-close").click()
    app.wait_idle()
    assert css_var(app, "primary").lower() == "#2f5fd0"           # closing drops the preview
    app.page.locator("#theme-open").click()
    app.wait_idle()
    app.pick("theme-pick", "Teal nebula")
    with app.page.expect_navigation():
        app.page.locator("#theme-use").click()
    app.page.wait_for_selector(".cm-content", timeout=180000)
    app.wait_idle(250, 180000)
    assert css_var(app, "primary").lower() == "#00b0a0"
    assert css_var(app, "background").lower() == "#100b24"
    # the plotter follows the theme too (its views are kept across page loads)
    for _ in range(60):
        app.wait_idle()
        bg = app.prop("geo-view", "background")
        if bg and max(bg) < 0.3:
            break
        app.page.wait_for_timeout(500)
    assert bg and max(bg) < 0.3, bg
    # back to Light for the other tests
    app.page.locator("#theme-open").click()
    app.wait_idle()
    app.pick("theme-pick", "Light")
    with app.page.expect_navigation():
        app.page.locator("#theme-use").click()
    app.page.wait_for_selector(".cm-content", timeout=180000)
    assert css_var(app, "primary").lower() == "#2f5fd0"
    for _ in range(60):
        app.wait_idle()
        bg = app.prop("geo-view", "background")
        if bg and min(bg) > 0.9:
            break
        app.page.wait_for_timeout(500)
    assert bg and min(bg) > 0.9, bg
