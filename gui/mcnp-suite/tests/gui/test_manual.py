"""The Manual tab: its contents (one HTML block) open the PDF at the picked section."""
import pytest


def test_contents_open_the_pdf_at_a_section(app):
    app.tab("MCNP Manual")
    app.page.wait_for_selector("#man-tree .man-link")     # (Markdown's own code loads first)
    links = app.page.locator("#man-tree .man-link")
    assert links.count() > 100                            # the whole outline, as HTML
    app.page.locator("#man-filter").fill("weight window")
    app.page.locator("#man-filter").press("Enter")
    app.wait_idle()
    hit = app.page.locator("#man-hits .man-link").first
    assert "eight" in hit.inner_text().lower()
    if not app.page.locator("#panel-Manual").get_attribute("data-url"):
        pytest.skip("no MCNP manual PDF here")
    page = hit.get_attribute("data-page")
    hit.click()
    app.wait_idle()
    assert app.page.locator("#man-pdf").get_attribute("src").endswith(f"#page={page}")
    first = links.first                                   # a folder's title: opens, keeps it folded
    opened = first.evaluate("a => a.closest('details') && a.closest('details').open")
    first.click()
    app.wait_idle()
    assert first.evaluate("a => a.closest('details') && a.closest('details').open") == opened
    assert app.page.locator("#man-pdf").get_attribute("src").endswith(
        "#page=" + first.get_attribute("data-page"))
