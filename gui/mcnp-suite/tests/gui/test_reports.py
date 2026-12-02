"""Reports tab: the print-table ticks write the PRINT card. Physics › Debugging: DBCN's
detector / DXTRAN underflow limit (x6) goes on the card in its place."""
import re

DECK = "reports test\n1 0 -1 imp:n=1\n2 0 1 imp:n=0\n\n1 so 5\n\nnps 100\n"


def block(app, tab, head):
    heads = app.page.locator(f"#cards-{tab} .card-block")
    return heads.filter(has=app.page.locator(".card-head", has_text=re.compile(f"^{re.escape(head)}$")))


def tick(app, n):
    row = app.page.locator("#rp-table tr").filter(
        has=app.page.locator("td[data-dash-column='n']", has_text=re.compile(f"^{n}$")))
    row.locator("input[type=checkbox]").click()
    app.settle_editor()


def print_line(app):
    m = re.search(r"^PRINT\b.*$", app.editor_text(), re.M | re.I)
    return m.group(0).split()[1:] if m else None


def test_print_tables(app):
    app.set_editor(DECK)
    app.tab("Reports")
    app.wait_idle()
    assert app.side_title() == "Reports"
    assert "No PRINT card" in app.page.locator("#rp-card").inner_text()
    tick(app, 40)                                        # optional, on: PRINT -> all but …
    words = print_line(app)
    assert words is not None and "-40" not in words
    tick(app, 40)                                        # back to the defaults: no card
    assert print_line(app) is None
    app.page.locator("#rp-every").click()
    app.settle_editor()
    assert print_line(app) == []                         # a blank PRINT card
    app.page.locator("#rp-default").click()
    app.settle_editor()
    assert print_line(app) is None
    tick(app, 60)                                        # "always": stays ticked, no card
    assert print_line(app) is None
    assert app.page.locator("#rp-table tr").filter(
        has=app.page.locator("td[data-dash-column='n']", has_text=re.compile("^60$"))
    ).locator("input[type=checkbox]").is_checked()


def test_dbcn_underflow_limit(app):
    app.set_editor(DECK)
    app.tab("Reports")
    app.wait_idle()
    assert app.page.locator("#cards-Reports .card-head").all_inner_texts() == [
        "PRDMP", "PTRAC", "TALNP"]
    app.tab("Physics")                                   # debugging cards: foot of Physics
    app.wait_idle()
    assert app.page.locator("#cards-Physics .card-head").all_inner_texts()[-2:] == \
        ["LOST", "DBCN"]
    dbcn = block(app, "Physics", "DBCN")
    dbcn.locator("summary").click()
    x6 = dbcn.locator("input[placeholder='default 80']")
    x6.fill("120")
    x6.press("Enter")
    app.settle_editor()
    m = re.search(r"^DBCN\b(.*)$", app.editor_text(), re.M | re.I)
    assert m, app.editor_text()
    words = []                                       # expand MCNP's nJ shorthand
    for w in m.group(1).split():
        n = re.fullmatch(r"(\d*)J", w, re.I)
        words += ["J"] * int(n.group(1) or 1) if n else [w]
    assert words == ["J"] * 5 + ["120"], m.group(0)
