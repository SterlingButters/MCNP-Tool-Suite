"""Source particles in the plotter: the Source switch and count, the suite's sample, MCNP's
own points through a stand-in MCNP (set in the Run tab), the cut, and errors."""
import os
import stat
import sys

DECK = """Point source in a water ball
1  1 -1.0  -1  imp:n=1
2  0        1  imp:n=0

1  so  20

mode n
sdef pos=0 0 0 rad=d1 erg=d2
si1 0 15
sp2 -3
m1 1001 2 8016 1
nps 1e6
"""


def readout(app):
    return app.page.locator("#src-overlay").inner_text()


def wait_for(app, text, tries=60):
    for _ in range(tries):
        app.wait_idle(200)
        if text in readout(app):
            return readout(app)
        app.page.wait_for_timeout(500)
    raise AssertionError(f"{text!r} not in {readout(app)!r}")


def test_source_switch_count_and_cut(app):
    app.set_editor(DECK)
    assert not app.visible("#src-overlay")
    app.radio("src-on", "Source")
    got = wait_for(app, "1,000 particles")
    assert "the suite's sample" in got and "energy (MeV)" in got
    assert "No MCNP set (Run tab)" in got
    app.page.locator("#src-n").fill("250")
    app.page.locator("#src-n").press("Enter")
    wait_for(app, "250 particles")
    # half the box cut away: about half the points stay
    app.page.evaluate("""dash_clientside.set_props('geo-planes',
        {data: [{n: [1, 0, 0], f: 0.5, k: 1}]})""")
    got = wait_for(app, "on this side of the cut")
    shown = int(got.split("(")[1].split(" on this")[0].replace(",", ""))
    assert 80 < shown < 170
    # the Mesh view has no source points
    app.radio("geo-show", "Mesh")
    assert not app.visible("#src-overlay") and not app.visible("#src-grp")
    app.radio("geo-show", "Deck")
    assert app.visible("#src-overlay")
    app.radio("src-on", "Source")                               # off again
    assert not app.visible("#src-overlay")
    assert not app.errors


def test_mcnp_draws_its_own_points(app, tmp_path):
    fake = os.path.join(os.path.dirname(__file__), "..", "data", "fake_mcnp.py")
    py = os.environ.get("MCNP_SUITE_PYTHON", sys.executable)
    exe = tmp_path / "mcnp6"
    exe.write_text(f"#!/bin/sh\nexec {py} {os.path.abspath(fake)} \"$@\"\n")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    app.set_editor(DECK)
    app.tab("Run")
    box = app.page.locator("#run-mcnp")
    box.fill(str(exe))
    box.press("Enter")
    app.wait_idle()
    assert f"MCNP: {exe}" in app.page.locator("#run-mcnp-status").inner_text()
    app.radio("src-on", "Source")
    got = wait_for(app, "MCNP's own points")
    assert "histories 1–1,000" in got and "1,000 particles" in got
    # a deck MCNP can't run: its message, the suite's sample still drawn
    app.set_editor(DECK.replace("nps 1e6", "nps 1e6\nc FAKE_MCNP_FAIL"))
    got = wait_for(app, "MCNP:")
    assert "bad trouble" in got and "the suite's sample" in got
    box.fill("")
    box.press("Enter")
    app.wait_idle()
    app.radio("src-on", "Source")
    assert not app.errors


def test_a_source_the_suite_cannot_sample(app):
    app.set_editor(DECK.replace("sp2 -3", "si2 1 2\nsp2 1 1"))  # a histogram's SP starts at 0
    app.radio("src-on", "Source")
    got = wait_for(app, "first entry of a histogram must be 0")
    assert "particles" not in got
    app.radio("src-on", "Source")
    assert not app.errors


def test_a_kcode_deck_shows_its_ksrc_points(app):
    """No SDEF, a KSRC card: the plotter draws the KSRC points (MCNP isn't asked)."""
    app.set_editor(DECK.replace("sdef pos=0 0 0 rad=d1 erg=d2\nsi1 0 15\nsp2 -3\n", "")
                   .replace("nps 1e6\n", "kcode 100 1 5 10\nksrc 0 0 0  5 0 0  0 5 0\n"))
    app.radio("src-on", "Source")
    got = wait_for(app, "3 particles")
    assert "the deck's KSRC points" in got and "the 3 KSRC point(s)" in got, got
    assert "MCNP" not in got.replace("MCNP's)", "")
    app.radio("src-on", "Source")
    assert not app.errors
