"""assets/desktop.js against a stand-in for pywebview's bridge: ready() once the page is
drawn and settled, unsaved(flag) as the deck's ● comes and goes; nothing without it."""

STUB = """window.__calls = []; window.pywebview = {api: {
  ready: function () { window.__calls.push('ready'); },
  unsaved: function (f) { window.__calls.push('unsaved:' + f); },
  quit: function () {} }};"""


def test_bridge_reports(app):
    page = app.page.context.new_page()
    page.add_init_script(STUB)
    page.goto(app.server["url"])
    page.wait_for_function("window.__calls.indexOf('ready') >= 0", timeout=150000)
    assert page.evaluate("document.title").find("Updating") < 0
    assert page.evaluate("!!document.querySelector('.cm-content')")
    page.wait_for_function("window.__calls.indexOf('unsaved:false') >= 0", timeout=10000)
    page.evaluate("""() => { const v = document.querySelector('.cm-content').cmTile.view;
        v.dispatch({changes: {from: 0, insert: 'c edit\\n'}, userEvent: 'input'}); }""")
    page.wait_for_function("window.__calls.indexOf('unsaved:true') >= 0", timeout=10000)
    calls = page.evaluate("window.__calls")
    assert calls.count("ready") == 1
    page.close()


def test_nothing_without_the_bridge(app):
    assert app.page.evaluate("typeof window.pywebview") == "undefined"
    assert app.page.evaluate("!!document.querySelector('.cm-content')")
