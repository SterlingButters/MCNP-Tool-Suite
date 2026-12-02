"""The editor marks a parameter study's placeholders ({name}, {name:format}), and only
those ({{literal}} braces are not one)."""

DECK = """study
1 1 -{rho} -1 imp:n=1
2 0 1 imp:n=0

1 so {r:.3f}

m1 1001 1
c {{not a placeholder}}
nps 10
"""


def test_placeholders_marked(app):
    """The editor's grammar reads a placeholder as one token wherever a number goes (a
    signed one too), drawn on a tinted ground; {{literal}} braces are not one."""
    app.set_editor(DECK)
    app.wait_idle()
    app.page.wait_for_timeout(800)
    marked = app.page.evaluate("""() => Array.from(document.querySelectorAll('.cm-line span'))
        .filter(s => !s.children.length && getComputedStyle(s).backgroundColor !== 'rgba(0, 0, 0, 0)'
                && s.textContent.includes('{'))
        .map(s => s.textContent)""")
    assert sorted(marked) == ["-{rho}", "{r:.3f}"], marked
    assert not app.errors
