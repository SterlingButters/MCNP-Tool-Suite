"""The deck's history: switched on in the project browser (r1 started), drawn in the
plotter; a commit, a checkout of an older revision (the editor and the file follow), a
branch, changes not committed asked about, a comment, and an output filed by its echo."""
import json
import os
import shutil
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
    # an output of r1 lying in the folder: filed by its echo
    lines = "\n".join(f"{n:10d}-       {ln}" for n, ln in enumerate(deck.splitlines(), 1))
    (d / "sphere.io").write_text("1mcnp     version 6.3.0     ld=02/14/24   probid =  "
                                 "11/12/26\n" + lines + "\n print table 10\n")
    app.page.locator("#hist-file").click()
    app.wait_idle()
    assert "1 to r1" in app.page.locator("#hist-msgline").inner_text()
    assert (d / "sphere.history" / "r1" / "sphere.io").exists()
    app.page.locator("#files-fold").click()
    app.wait_idle()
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
