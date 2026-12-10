"""The deck's history: switched on in the project browser (r1 started), drawn in the
plotter; a commit, a checkout of an older revision (the editor and the file follow), a
fork, changes not committed asked about, a comment, a configuration (named) beside its
revision and a revision committed from it, an output filed by its echo; a run of a deck
with changes asks whether they are a revision or a configuration."""
import hashlib
import json
import os
import shutil
import stat
import time

ROOT_DATA = os.path.join(os.path.dirname(__file__), "data")


def _project(app):
    d = app.server["dir"] / f"hist{int(time.time() * 1000)}"
    d.mkdir()
    deck = open(os.path.join(ROOT_DATA, "sphere.i")).read()
    (d / "sphere.i").write_text(deck)
    app.page.locator("#files-strip").click()
    app.wait_idle()
    path = app.page.locator("#files-path input, input#files-path").first
    path.fill(str(d))
    path.press("Enter")
    app.wait_idle()
    app.page.locator(".files-deck").filter(has_text="sphere.i").first.click()
    app.settle_editor()
    return d, deck


def _points(app):
    fig = app.prop("hist-graph", "figure")
    tr = next(t for t in fig["data"] if t.get("mode") == "markers" and t.get("customdata"))
    return dict(zip(tr["customdata"], zip(tr["x"], tr["y"])))


def _status(app, text):
    app.page.wait_for_function(
        f"() => document.querySelector('#hist-status').innerText.includes({text!r})",
        timeout=15000)


def _node(app, rid):
    """Click revision ``rid``'s point in the drawing."""
    fig = app.prop("hist-graph", "figure")
    tr = next(t for t in fig["data"] if t.get("mode") == "markers" and t.get("customdata"))
    k = tr["customdata"].index(rid)
    app.page.evaluate(
        """([k]) => {
            const g = document.querySelector('#hist-graph .js-plotly-plot');
            const tr = g.data.findIndex(t => t.mode === 'markers' && t.customdata);
            g.emit('plotly_click', {points: [{curveNumber: tr, pointNumber: k,
                    customdata: g.data[tr].customdata[k]}]});
        }""", [k])
    app.wait_idle()


def test_history(app):
    d, deck = _project(app)
    app.page.locator("#hist-on label").first.click()
    app.settle_editor()
    app.wait_idle()
    assert (d / "sphere.mcnph").exists()
    assert app.prop("stage-view", "data") == "history"
    assert app.page.locator("#hist-status").inner_text() == "sphere.i is r1"
    assert "· r1" in app.page.locator("#filename-label").inner_text()
    app.page.locator("#files-fold").click()                         # (the drawer covers it)
    app.wait_idle()
    # an edit: shown as not committed, then committed with a message
    app.set_editor(deck.replace("nps", "c a comment\nnps"))
    app.page.wait_for_function(
        "() => document.querySelector('#hist-status').innerText.includes('not committed')",
        timeout=15000)
    app.page.locator("#hist-msg").fill("a comment card")
    app.page.locator("#hist-commit").click()
    app.settle_editor()
    app.wait_idle()
    assert app.page.locator("#hist-status").inner_text() == "sphere.i is r2"
    assert "c a comment" in (d / "sphere.i").read_text()          # saved with it
    # r1 checked out: the editor and the file get its text
    _node(app, "r1")
    app.settle_editor()
    app.wait_idle()
    assert "c a comment" not in app.editor_text()
    assert "c a comment" not in (d / "sphere.i").read_text()
    assert app.page.locator("#hist-status").inner_text() == "sphere.i is r1"
    # a branch from r1
    app.set_editor(deck.replace("nps", "c another way\nnps"))
    app.page.wait_for_function(
        "() => document.querySelector('#hist-status').innerText.includes('not committed')",
        timeout=15000)
    app.page.locator("#hist-commit").click()
    app.settle_editor()
    app.wait_idle()
    data = json.loads((d / "sphere.mcnph").read_text())
    assert [(r["id"], r["parent"]) for r in data["revisions"]] == [
        ("r1", None), ("r2", "r1"), ("r3", "r1")]
    # changes not committed, then r2 clicked: asked first; discarded
    app.set_editor(deck.replace("nps", "c not kept\nnps"))
    app.page.wait_for_function(
        "() => document.querySelector('#hist-status').innerText.includes('not committed')",
        timeout=15000)
    _node(app, "r2")
    assert app.visible("#hist-dirty")
    app.page.locator("#hist-dirty-drop").click()
    app.settle_editor()
    app.wait_idle()
    assert "c a comment" in app.editor_text() and "c not kept" not in app.editor_text()
    assert not app.visible("#hist-dirty")
    # a comment on r2
    app.page.locator("#hist-comment").fill("the first try")
    app.page.locator("#hist-comment-save").click()
    app.wait_idle()
    assert json.loads((d / "sphere.mcnph").read_text())["revisions"][1]["comment"] == \
        "the first try"
    # a configuration of r2: it needs a name; drawn in r2's row
    r2 = app.editor_text()
    app.set_editor(r2.replace("nps", "c rods out\nnps"))
    _status(app, "not committed")
    assert app.page.locator("#hist-commit-cfg").inner_text() == "Configuration of r2 →"
    app.page.locator("#hist-commit-cfg").click()
    app.wait_idle()
    assert "name the configuration" in app.page.locator("#hist-msgline").inner_text()
    app.page.locator("#hist-msg").fill("rods out")
    app.page.locator("#hist-commit-cfg").click()
    app.settle_editor()
    app.wait_idle()
    _status(app, "sphere.i is r2.1 (rods out)")
    rec = json.loads((d / "sphere.mcnph").read_text())["revisions"][-1]
    assert (rec["id"], rec["kind"], rec["of"], rec["message"]) == ("r2.1", "config", "r2",
                                                                    "rods out")
    pts = _points(app)
    assert pts["r2.1"][0] > pts["r2"][0] and pts["r2"][1] < pts["r2.1"][1] < pts["r3"][1]
    # a revision committed from the configuration (named by what changed)
    app.set_editor(app.editor_text().replace("nps", "c thicker shield\nnps"))
    _status(app, "not committed")
    app.page.locator("#hist-commit").click()
    app.settle_editor()
    app.wait_idle()
    _status(app, "sphere.i is r4")
    rec = json.loads((d / "sphere.mcnph").read_text())["revisions"][-1]
    assert rec["parent"] == "r2.1" and "kind" not in rec
    pts = _points(app)
    assert pts["r4"][1] > pts["r2.1"][1] and pts["r4"][0] == pts["r2"][0]     # r2's lane
    _node(app, "r2.1")
    app.settle_editor()
    app.wait_idle()
    _status(app, "sphere.i is r2.1 (rods out)")
    assert "c rods out" in (d / "sphere.i").read_text()
    # an output of r1 lying in the folder: filed by its echo
    lines = "\n".join(f"{n:10d}-       {ln}" for n, ln in enumerate(deck.splitlines(), 1))
    (d / "sphere.io").write_text("1mcnp     version 6.3.0     ld=02/14/24   probid =  "
                                 "11/12/26\n" + lines + "\n print table 10\n")
    app.page.locator("#hist-file").click()
    app.wait_idle()
    assert "1 to r1" in app.page.locator("#hist-msgline").inner_text()
    assert (d / "sphere.history" / "r1" / "sphere.io").exists()
    app.page.screenshot(path=str(app.server["dir"] / "history.png"))
    app.page.locator("#files-strip").click()
    app.wait_idle()
    shutil.copy(app.server["dir"] / "history.png", "/tmp/claude-0/-home-claude/"
                "11c8bf22-002b-56fb-a519-231dcbcd5cb0/scratchpad/history.png")
    # switched off: the model again
    app.page.locator("#hist-on label").first.click()
    app.wait_idle()
    assert app.prop("stage-view", "data") == "model"
    assert not app.errors


def test_a_run_asks_revision_or_configuration(app):
    d, deck = _project(app)
    app.page.locator("#hist-on label").first.click()
    app.settle_editor()
    app.wait_idle()
    exe = d / "mcnp6"
    exe.write_text("#!/bin/sh\n(echo '1mcnp     version 6.3.0     ld=02/14/24'; "
                   "awk '{printf \"%10d-       %s\\n\", NR, $0}' sphere.i) > sphere.io\n")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    new = deck.replace("nps", "c a longer run\nnps")
    (d / "sphere.i").write_text(new)
    app.set_editor(new)
    h = hashlib.sha1(new.encode()).hexdigest()
    app.page.evaluate(f"dash_clientside.set_props('editor-file', "
                      f"{{data: {{path: {str(d / 'sphere.i')!r}, saved: {h!r}}}}})")
    app.wait_idle()
    app.tab("Run")
    box = app.page.locator("#run-mcnp")
    try:
        box.fill(str(exe))
        box.press("Enter")
        app.wait_idle()
        app.page.locator("#run-go").click()
        app.wait_idle()
        assert app.visible("#run-hist")
        assert "changes since r1 not committed" in app.page.locator("#run-hist").inner_text()
        assert app.page.locator("#run-hist-cfg").inner_text() == "Configuration of r1"
        app.page.locator("#run-hist-cfg").click()                  # no name: asked for one
        app.wait_idle()
        assert "name the configuration" in app.page.locator("#run-hist-text").inner_text()
        app.page.locator("#run-hist-name").fill("long run")
        app.page.locator("#run-hist-cfg").click()
        app.page.wait_for_function(
            "() => (document.querySelector('#run-status') || {}).innerText.includes('Done')",
            timeout=20000)
        assert not app.visible("#run-hist")
        assert "history: this run is of r1.1 (long run)" in \
            app.page.locator("#run-log").inner_text()
        rec = json.loads((d / "sphere.mcnph").read_text())["revisions"][-1]
        assert (rec["id"], rec["kind"]) == ("r1.1", "config")
        assert [os.path.basename(o["file"]) for o in rec["outputs"]] == ["sphere.io"]
        assert (d / "sphere.history" / "r1.1" / "sphere.io").exists()
        # the next question defaults to the last answer
        new2 = new.replace("nps", "c again\nnps")
        (d / "sphere.i").write_text(new2)
        app.set_editor(new2)
        h = hashlib.sha1(new2.encode()).hexdigest()
        app.page.evaluate(f"dash_clientside.set_props('editor-file', "
                          f"{{data: {{path: {str(d / 'sphere.i')!r}, saved: {h!r}}}}})")
        app.wait_idle()
        app.page.locator("#run-go").click()
        app.wait_idle()
        assert "primary" in app.page.locator("#run-hist-cfg").get_attribute("class")
        app.page.locator("#run-hist-cancel").click()
        app.wait_idle()
        assert not app.visible("#run-hist")
    finally:
        box.fill("")
        box.press("Enter")
        app.wait_idle()
        from mcnp_suite import settings
        settings.put("hist_choice", None)
    assert not app.errors
