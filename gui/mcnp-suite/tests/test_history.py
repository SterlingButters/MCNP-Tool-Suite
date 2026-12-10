"""A deck's history (history.store, history.diff): revisions and forks, configurations
(named, a study's cases, depletion steps), checkout, the status of the working deck,
outputs filed by record and matched by their input echo, and what changed between
records said in MCNP's terms."""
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
    lay = h.layout()
    pos, edges = lay.rev, lay.edges
    assert pos["r1"] == (0, 0) and pos["r2"] == (1, 0) and pos["r3"] == (2, 0)
    assert pos["r4"][1] == 1 and ("r1", "r4") in edges           # a fork: its own lane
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


def test_configurations_beside_their_revision(tmp_path):
    deck = tmp_path / "he3.i"
    deck.write_text(DECK)
    h = HS.History.start(str(deck), DECK)
    with pytest.raises(ValueError, match="name the configuration"):
        h.commit(DECK + "c x\n", "", config=True)
    out = h.commit(DECK.replace("nps 1e6", "nps 2e6"), "rods out", config=True)
    assert out == "r1.1" and h.head == "r1.1" and h.label(out) == "r1.1 (rods out)"
    rec = h.get(out)
    assert (HS.kind(rec), rec["of"], rec["parent"], rec["from"]) == ("config", "r1", "r1", None)
    # a configuration committed from a configuration: another of the same revision
    out2 = h.commit(DECK.replace("nps 1e6", "nps 3e6"), "rods half", config=True)
    assert out2 == "r1.2" and h.get(out2)["of"] == "r1" and h.get(out2)["from"] == "r1.1"
    assert h.configs_of("r1") == ["r1.1", "r1.2"] and h.revision_of("r1.2") == "r1"
    # a revision committed from a configuration: its child, in the revision's lane
    r2 = h.commit(DECK.replace("nps 1e6", "nps 3e6").replace("m1  2003 1", "m1  2003 2"),
                  "denser gas")
    assert r2 == "r2" and h.get(r2)["parent"] == "r1.2" and h.children("r1.2") == ["r2"]
    lay = h.layout()
    assert lay.rev == {"r1": (0, 0), "r2": (1, 0)} and lay.edges == [("r1.2", "r2")]
    assert h.status(DECK.replace("nps 1e6", "nps 2e6")) == ("other", "r1.1")
    h.save()
    assert json.loads((tmp_path / "he3.mcnph").read_text())["version"] == 2


def test_version_1_files_read_as_revisions(tmp_path):
    deck = tmp_path / "he3.i"
    deck.write_text(DECK)
    old = {"format": "mcnph", "version": 1, "deck": "he3.i", "head": "r3", "revisions": [
        {"id": "r1", "parent": None, "time": 1, "message": "a", "comment": "",
         "sha": HS.sha(DECK), "outputs": [], "text": DECK},
        {"id": "r2", "parent": "r1", "time": 2, "message": "b", "comment": "",
         "sha": HS.sha(DECK + "c 2"), "outputs": [], "text": DECK + "c 2\n"},
        {"id": "r3", "parent": "r1", "time": 3, "message": "c", "comment": "",
         "sha": HS.sha(DECK + "c 3"), "outputs": [], "text": DECK + "c 3\n"}]}
    (tmp_path / "he3.mcnph").write_text(json.dumps(old))
    h = HS.History.load(str(deck))
    lay = h.layout()
    assert lay.rev["r3"][1] == 1 and lay.lanes == 2              # its branch: a fork
    assert h.configs_of("r1") == [] and h.commit(DECK + "c 4\n", "d") == "r4"


def test_a_studys_cases_are_configurations_when_used(tmp_path):
    from test_study import with_study
    t = with_study()
    deck = tmp_path / "pin.i"
    deck.write_text(t)
    h = HS.History.start(str(deck), t)
    cases = h.cases("r1")
    assert [(c.n, c.label, c.cid) for c in cases[:2]] == [(1, "UO2_1", None), (2, "UO2_2", None)]
    assert len(cases) == 6 and len(h.revisions) == 1              # not stored
    cid = h.case("r1", 5)                                         # checked out: committed
    rec = h.get(cid)
    assert cid == "r1.1" and h.head == cid and rec["source"]["case"] == 5
    assert rec["message"] == "case 5: MOX_2" and "{" not in h.text_of(cid)
    assert h.case("r1", 5) == cid and h.cases("r1")[4].cid == cid  # once
    assert h.find_case(h.cases("r1")[2].text) == ("r1", 3)
    # a revision committed from a case freezes it (no study block: no cases)
    r2 = h.commit(h.text_of(cid) + "c frozen\n", "MOX at r = 1")
    assert h.get(r2)["parent"] == cid and h.cases(r2) == []
    # an output of a case run elsewhere (Generate's decks) is matched and filed
    other = h.cases("r1")[0]
    (tmp_path / f"{other.name}.i").write_text(other.text)
    _outp(tmp_path / f"{other.name}.io", other.text)
    found = HS.match_outputs(h, str(deck))
    (rid, paths), = found.items()
    assert h.get(rid)["source"]["case"] == 1 and h.head == r2     # filing checks nothing out
    assert [os.path.basename(p) for p in paths] == [f"{other.name}.io"]


def test_depletion_steps_hang_from_what_was_checked_out(tmp_path):
    from mcnp_suite.tabs import history as TH
    deck = tmp_path / "he3.i"
    deck.write_text(DECK)
    assert TH.depletion_base(str(deck), DECK) == {}              # no history: the editor
    HS.History.start(str(deck), DECK).save()
    with pytest.raises(ValueError, match="not committed"):
        TH.depletion_base(str(deck), DECK + "c x\n")
    base = TH.depletion_base(str(deck), DECK)
    assert base["base"] == "r1" and base["run"].startswith("dep-")
    s1, hist = TH.commit_step(str(deck), DECK + "c step 1\n", base, 1, 3, "step 1: t = 0 s")
    s2, hist = TH.commit_step(str(deck), DECK + "c step 2\n", hist, 2, 3, "step 2: t = 30 d")
    h = HS.History.load(str(deck))
    assert (s1, s2) == ("r1.1", "r1.2") and h.head == "r1.2"
    assert h.get(s2)["from"] == "r1.1" and h.get(s2)["source"] == {
        "kind": "step", "step": 2, "of_steps": 3, "run": base["run"]}
    assert deck.read_text() == DECK + "c step 2\n"               # foo.i is the step's deck
    assert TH.human_seconds(30 * 86400) == "30 d"


def test_a_run_asks_about_changes_first(tmp_path):
    from mcnp_suite.tabs import history as TH
    deck = tmp_path / "he3.i"
    deck.write_text(DECK)
    assert TH.run_question(str(deck), DECK + "c x\n") is None     # no history
    HS.History.start(str(deck), DECK).save()
    assert TH.run_question(str(deck), DECK) is None
    head, rev, what = TH.run_question(str(deck), DECK.replace("nps 1e6", "nps 4e6"))
    assert (head, rev, what) == ("r1", "r1", "NPS 1e6 → 4e6")
    with pytest.raises(ValueError):
        TH.commit_for_run(str(deck), DECK + "c y\n", "", True)
    cid = TH.commit_for_run(str(deck), DECK.replace("nps 1e6", "nps 4e6"), "long run", True)
    assert cid == "r1.1"
    assert TH.before_run(str(deck), DECK.replace("nps 1e6", "nps 4e6"))[1] == "r1.1"
    rid = TH.commit_for_run(str(deck), DECK.replace("nps 1e6", "nps 5e6"), "", False)
    assert HS.History.load(str(deck)).get(rid)["message"] == "NPS 4e6 → 5e6"   # its summary


def test_a_case_clicked_in_the_drawing(tmp_path):
    """The drawing: the study's cases behind a chip (closed), shown when it is flipped
    open; a case clicked is committed and checked out (foo.i written)."""
    from test_study import with_study
    from mcnp_suite.tabs import history as TH
    t = with_study()
    deck = tmp_path / "pin.i"
    deck.write_text(t)
    HS.History.start(str(deck), t).save()
    h = HS.History.load(str(deck))

    def ids(fig):
        tr = next(x for x in fig["data"] if x.get("mode") == "markers" and x.get("customdata"))
        return tr["customdata"]
    shut = ids(TH.figure(h, t))
    assert "grp:study:r1" in shut and not any(c.startswith("case:") for c in shut)
    shown = ids(TH.figure(h, t, ["study:r1"], 500))
    assert shown.count("case:r1:1") == 1 and len([c for c in shown if c.startswith("case:")]) == 6
    opened, state = TH._checkout({"path": str(deck)}, "case:r1:3", {"v": 1, "flip": ["study:r1"]})
    assert opened["message"] == "Checked out r1.1 (case 3: UO2_3)" and state["flip"] == ["study:r1"]
    assert HS.normalize(deck.read_text()) == HS.normalize(opened["text"])
    assert "r1.1" in ids(TH.figure(HS.History.load(str(deck)), opened["text"], ["study:r1"]))
