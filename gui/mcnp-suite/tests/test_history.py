"""A deck's history (history.store, history.diff): commits, branches, checkout, the status
of the working deck, outputs filed by revision and matched by their input echo, and what
changed between revisions said in MCNP's terms."""
import json
import os

import pytest

from mcnp_suite.history import diff as HD
from mcnp_suite.history import store as HS

DECK = open(os.path.join(os.path.dirname(__file__), "gui", "data", "he3.i")).read()


def _outp(path, text):
    lines = "\n".join(f"{n:10d}-       {ln}" for n, ln in enumerate(text.splitlines(), 1))
    path.write_text("1mcnp     version 6.3.0     ld=02/14/24   probid =  11/12/26\n"
                    + lines + "\n warning.  a warning between\n print table 10\n")


def test_commits_branches_and_checkout(tmp_path):
    deck = tmp_path / "he3.i"
    deck.write_text(DECK)
    h = HS.History.start(str(deck), DECK)
    assert h.head == "r1" and os.path.basename(h.path) == "he3.mcnph"
    assert h.commit(DECK + "\n\n", "nothing new") == "r1"      # trailing blank lines: same
    r2 = h.commit(DECK.replace("nps 1e6", "nps 1e7"), "more histories")
    r3 = h.commit(DECK.replace("nps 1e6", "nps 1e8"), "even more")
    assert (r2, r3) == ("r2", "r3") and h.get(r3)["parent"] == "r2"
    assert h.status(DECK.replace("nps 1e6", "nps 1e8")) == ("clean", "r3")
    assert h.status(DECK) == ("other", "r1")
    assert h.status(DECK + "c new\n") == ("modified", "r3")
    text = h.checkout("r1")
    assert HS.normalize(text) == HS.normalize(DECK) and h.head == "r1"
    r4 = h.commit(DECK.replace("m1  2003 1", "m1  2003 2"), "a branch")
    assert h.get(r4)["parent"] == "r1"
    pos, edges = h.layout()
    assert pos["r1"] == (0, 0) and pos["r2"] == (1, 0) and pos["r3"] == (2, 0)
    assert pos["r4"][1] == 1 and ("r1", "r4") in edges           # beside the main line
    h.set_comment("r2", "converged nicely")
    h.save()
    again = HS.History.load(str(deck))
    assert [r["id"] for r in again.revisions] == ["r1", "r2", "r3", "r4"]
    assert again.get("r2")["comment"] == "converged nicely" and again.head == "r4"
    data = json.loads((tmp_path / "he3.mcnph").read_text())
    assert data["format"] == "mcnph" and data["deck"] == "he3.i"
    with pytest.raises(ValueError, match="exists already"):
        HS.History.start(str(deck), DECK)


def test_big_decks_are_packed(tmp_path):
    big = DECK + "".join(f"c filler line {k}\n" for k in range(3000))
    h = HS.History.start(str(tmp_path / "big.i"), big)
    assert "z" in h.get("r1") and HS.normalize(h.text_of("r1")) == HS.normalize(big)


def test_outputs_filed_by_their_echo(tmp_path):
    deck = tmp_path / "he3.i"
    deck.write_text(DECK)
    h = HS.History.start(str(deck), DECK)
    assert h.commit(DECK.replace("nps 1e6", "nps 1e7"), "more") == "r2"
    _outp(tmp_path / "he3.io", DECK)                 # a run of r1 (MCNP's i=he3.i names)
    (tmp_path / "he3.im").write_text("he3 mctal\n")  # (its other files: by name)
    _outp(tmp_path / "outp", DECK.replace("nps 1e6", "nps 1e7"))
    assert HS.echo_text(str(tmp_path / "he3.io")).splitlines()[0] == "He-3 test block"
    found = HS.match_outputs(h, str(deck))
    assert set(found) == {"r1", "r2"}
    assert sorted(os.path.basename(p) for p in found["r1"])[0] == "he3.io"
    recs = h.file_outputs("r2", found["r2"])
    assert recs and recs[0]["file"] == os.path.join("he3.history", "r2", "outp")
    assert not (tmp_path / "outp").exists() and (tmp_path / "he3.history" / "r2" / "outp").exists()
    assert h.check_outputs("r2") == [(recs[0], "ok")]
    (tmp_path / "he3.history" / "r2" / "outp").write_text("tampered")
    assert h.check_outputs("r2")[0][1] == "changed"


def test_what_changed_in_mcnp_terms():
    b = (DECK.replace("nps 1e6", "nps 1e7").replace("E4  1e-6 0.1 2", "E4 1e-6 0.01 0.1 2")
         .replace("F5:n 6 0 0 0\n", "").replace("m1  2003 1", "m1  2003 1\nm2 1001 2 8016 1")
         .replace("3  0         1 -3     imp:n=1", "3  0         1 -3     imp:n=1\n"
                  "5 0 -9 imp:n=1").replace("si1 h 0.5 2", "si1 h 0.5 3"))
    s = HD.summary(DECK, b)
    assert s == ["+1 cell (5)", "F4 energy bins changed", "−F5", "+M2", "source changed",
                 "NPS 1e6 → 1e7"], s
    assert HD.summary(DECK, DECK.replace("1  rpp", "1 rpp")) == ["comments or spacing only"]
    assert HD.short(s, 2) == "+1 cell (5) · F4 energy bins changed · +4 more"
    kinds = {k for k, _ in HD.lines(DECK, b)}
    assert kinds >= {"@", "+", "-", " "}


def test_a_run_commits_and_files_its_outputs(tmp_path):
    from mcnp_suite.tabs import history as TH
    deck = tmp_path / "he3.i"
    deck.write_text(DECK)
    assert TH.before_run(str(deck), DECK) == (None, None)          # no history: nothing
    HS.History.start(str(deck), DECK).save()
    new = DECK.replace("nps 1e6", "nps 2e6")
    deck.write_text(new)
    h, rid = TH.before_run(str(deck), new)
    assert rid == "r2" and h.get("r2")["auto"] and h.get("r2")["message"].startswith("Run")
    _outp(tmp_path / "he3.io", new)                                 # what MCNP writes
    recs = TH.after_run(str(deck), rid, started=0)
    assert [os.path.basename(r["file"]) for r in recs] == ["he3.io"]
    again = HS.History.load(str(deck))
    assert again.get("r2")["outputs"][0]["sha256"] == recs[0]["sha256"]
    assert TH.before_run(str(deck), new)[1] == "r2"                  # unchanged: no commit
    assert TH.badge({"path": str(deck)}, new) == "r2"
    assert TH.badge({"path": str(deck)}, new + "c x\n") == "r2 + changes"
