"""Project browser model: *.i decks with their outputs grouped by MCNP's naming."""
import os
import shutil
import time

from mcnp_suite.runs import project

HERE = os.path.dirname(__file__)
CORE = "core model\n1 0 -1 imp:n=1\n2 0 1 imp:n=0\n\n1 so 5\n\nnps 10\n"
SHIELD = "shield slab\n1 0 -1 imp:n=1\n2 0 1 imp:n=0\n\n1 px 5\n\nnps 10\n"


def _outp(deck: str) -> str:
    lines = ["1mcnp     version 6.3.0     ld=02/14/24   probid =  11/12/26 18:40:00"]
    lines += [f"{n:10d}-       {ln}" for n, ln in enumerate(deck.splitlines(), 1)]
    return "\n".join(lines + [" print table 10"]) + "\n"


def _write(folder, name, text, mtime=None):
    p = os.path.join(folder, name)
    with open(p, "w") as fh:
        fh.write(text)
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


def test_tree_groups_outputs_by_mcnp_names(tmp_path):
    d = str(tmp_path)
    now = time.time()
    _write(d, "core.i", CORE, now - 600)
    _write(d, "shield.i", SHIELD, now)                       # edited after its run
    _write(d, "core.io", _outp(CORE), now - 300)              # i=core.i (no n=)
    shutil.copy(os.path.join(HERE, "data", "mcnptools", "mctal"), os.path.join(d, "core.im"))
    _write(d, "shield.o", _outp(SHIELD), now - 60)           # n=shield.
    _write(d, "outp", _outp(SHIELD), now - 30)               # default name, shield's title
    _write(d, "wwout", "1 1 1 10\n", now - 30)               # default name
    _write(d, "notes.txt", "hello\n")
    _write(d, "draft.inp", CORE)                             # a deck, but not *.i
    os.mkdir(os.path.join(d, "sub"))
    _write(os.path.join(d, "sub"), "pin.i", CORE)

    t = project.tree(d)
    by = {x["name"]: x for x in t["decks"]}
    assert list(by) == ["core.i", "shield.i"]
    core = {o["name"]: o for o in by["core.i"]["outputs"]}
    shield = {o["name"]: o for o in by["shield.i"]["outputs"]}
    assert set(core) == {"core.io", "core.im"}
    assert core["core.io"]["role"] == "outp" and core["core.im"]["role"] == "mctal"
    assert not core["core.io"]["stale"]
    assert {"shield.o", "outp", "wwout"} <= set(shield)
    assert shield["shield.o"]["stale"]                       # deck saved after the run
    assert shield["outp"].get("default_name")
    other = {o["name"] for o in t["other"]}
    assert {"notes.txt", "draft.inp"} <= other
    assert [s["name"] for s in t["folders"]] == ["sub"]
    assert [x["name"] for x in t["folders"][0]["decks"]] == ["pin.i"]


def test_only_dot_i_opens_and_signature_tracks_changes(tmp_path):
    d = str(tmp_path)
    assert project.is_deck("a.i") and project.is_deck("B.I")
    assert not project.is_deck("a.io") and not project.is_deck("a.inp")
    _write(d, "a.i", CORE)
    s1 = project.signature(d)
    _write(d, "a.io", _outp(CORE))
    assert project.signature(d) != s1
