"""Run tab: MCNP's settings, the files a run needs, and a run here and on a cluster."""
import hashlib
import stat

DECK = """Run me
1 0 -1 imp:n=1
2 0 1 imp:n=0

1 so 10

mode n
sdef erg=1
nps 10
"""


def _saved(app, path, text):
    """The editor holding ``path``'s text, saved (as the project browser leaves it)."""
    app.set_editor(text)
    h = hashlib.sha1(text.encode()).hexdigest()
    app.page.evaluate(f"dash_clientside.set_props('editor-file', "
                      f"{{data: {{path: {str(path)!r}, saved: {h!r}}}}})")
    app.wait_idle()


def test_run_here_and_on_a_server(app, tmp_path):
    try:
        _run_here_and_on_a_server(app, tmp_path)
    finally:                                   # the settings outlive the page: put them back
        if app.side_title() != "Run":
            app.tab("Run")
        app.radio("run-where", "This computer")
        box = app.page.locator("#run-mcnp")
        box.fill("")
        box.press("Enter")
        app.wait_idle()
        while app.page.locator("#run-env td.dash-delete-cell").count():
            app.page.locator("#run-env td.dash-delete-cell").first.click()
            app.wait_idle()


def _run_here_and_on_a_server(app, tmp_path):
    deck = tmp_path / "ball.i"
    deck.write_text(DECK)
    exe = tmp_path / "mcnp6"
    exe.write_text("#!/bin/sh\necho \"mcnp ran $* with $GREETING\"\n")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    app.tab("Run")
    box = app.page.locator("#run-mcnp")
    box.fill(str(exe))
    box.press("Enter")
    app.wait_idle()
    # an environment variable for MCNP
    app.page.locator("#run-env-add").click()
    app.wait_idle()
    for col, val in (("name", "GREETING"), ("value", "hi")):
        c = app.page.locator(f'#run-env td[data-dash-column="{col}"]').first
        c.click()
        app.page.keyboard.type(val)
        app.page.keyboard.press("Enter")
        app.wait_idle()
    assert "1 variable set" in app.page.locator("#run-env-msg").inner_text()
    # unsaved: Run waits
    assert app.page.locator("#run-go").is_disabled()
    _saved(app, deck, DECK)
    files = app.prop("run-files", "data")
    assert files[0]["file"] == str(deck) and files[0]["here"] == "✓"
    assert f"{exe} i=ball.i n=ball." in app.page.locator("#run-preview").inner_text()
    app.page.locator("#run-go").click()
    app.page.wait_for_function(
        "() => (document.querySelector('#run-status') || {}).innerText.includes('Done')",
        timeout=20000)
    assert "mcnp ran i=ball.i n=ball. with hi" in app.page.locator("#run-log").inner_text()
    # a cluster (stand-in ssh / scp working on this machine; no scheduler): the plan and
    # the job script shown, the run made there and MCNP's new files copied back
    app.radio("run-where", "A cluster (SSH)")
    app.pick("run-sched", "No scheduler")
    app.page.locator("#run-cluster-block summary").click()       # job script and commands
    for id, val in (("run-user", "me"), ("run-host", "hpc"), ("run-rfolder", "~/runs"),
                    ("run-pollsec", "2")):
        f = app.page.locator(f"#{id}")
        f.fill(val)
        f.press("Enter")
        app.wait_idle()
    plan = app.page.locator("#run-preview").inner_text()
    assert "ssh me@hpc 'mkdir -p ~/runs/NAME" in plan and "job.sh:" in plan
    assert "( export GREETING=hi && mcnp6 i=ball.i n=ball. )" in plan
    assert "echo $? > .done" in plan
    app.page.locator("#run-go").click()
    app.page.wait_for_function(
        "() => (document.querySelector('#run-status') || {}).innerText.includes('on the "
        "cluster') || (document.querySelector('#run-status') || {}).innerText.includes('✕')",
        timeout=60000)
    assert "on the cluster" in app.page.locator("#run-status").inner_text()
    assert "copied back: ball.o" in app.page.locator("#run-log").inner_text()
    assert (tmp_path / "ball.o").read_text() == "outp\n"
    assert not app.errors


def test_the_command_is_kept(app):
    """MCNP's command line as typed is kept in the settings: a new page starts with it."""
    if app.side_title() != "Run":
        app.tab("Run")
    box = app.page.locator("#run-cmd")
    box.fill("{mcnp} i={input} tasks 4")
    box.press("Enter")
    app.wait_idle()
    try:
        app.page.reload()
        app.page.wait_for_selector(".cm-content")
        app.wait_idle(500, 60000)
        assert app.prop("run-cmd", "value") == "{mcnp} i={input} tasks 4"
    finally:
        if app.side_title() != "Run":
            app.tab("Run")
        box = app.page.locator("#run-cmd")
        box.fill("")
        box.press("Enter")
        app.wait_idle()
    assert not app.errors
