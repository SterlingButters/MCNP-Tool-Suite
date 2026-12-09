"""Running the deck: the files a run needs, the command, the remote plan, a local run."""
import time

import pytest

from mcnp_suite import jobs
from mcnp_suite.runs import runner

DECK = """run test
1 0 -1 imp:n=1
2 0 1 imp:n=0

1 so 10

mode n
read file=extra.i
embed1 meshgeo=abaqus mgeoin=part.inp meeout=part.eeout
wwp:n 5 3 5 0 -1
c surface source (written by the MCNP suite): beam_s1.rssa
ssr old=1 new=1
nps 10
"""


def test_needed_files(tmp_path):
    deck = tmp_path / "shield.i"
    deck.write_text(DECK)
    for name in ("extra.i", "part.inp", "beam_s1.rssa"):
        (tmp_path / name).write_text("x")
    ww = tmp_path / "w" / "my.ww"
    files = runner.needed(DECK, str(deck), str(ww))
    roles = [(f.role, f.name, f.arg, f.exists) for f in files]
    assert roles == [("input", "shield.i", "", True), ("mesh", "part.inp", "", True),
                     ("read", "extra.i", "", True), ("wwinp", "my.ww", "wwinp=my.ww", False),
                     ("rssa", "beam_s1.rssa", "rssa=beam_s1.rssa", True)]
    # no VR file: MCNP's default name, nothing on the execution line
    assert [f.arg for f in runner.needed(DECK, str(deck)) if f.role == "wwinp"] == [""]


def test_command_and_remote_paths(tmp_path):
    deck = tmp_path / "shield.i"
    deck.write_text("t\n1 0 -1\n\n1 so 1\n\nnps 1\n")
    files = runner.needed(deck.read_text(), str(deck))
    cmd = runner.command(runner.LOCAL_DEFAULT, "/opt/mcnp/mcnp6", files)
    assert cmd == "/opt/mcnp/mcnp6 i=shield.i n=shield."
    assert runner.command("{mcnp} i={input} {unknown}", "", files) == "mcnp6 i=shield.i {unknown}"
    ssh, scp = runner.tools()
    assert runner._host({"user": "me", "host": "hpc:2222"}) == ("me@hpc", "2222")
    assert runner._remote_path("~/runs/a b") == "~/'runs/a b'"
    with pytest.raises(ValueError, match="host"):
        runner._host({"folder": "x"})
    with pytest.raises(ValueError, match="variable name"):
        runner.check_env([{"name": "1BAD", "value": "x"}])
    assert runner.check_env([{"name": "A", "value": 1}, {"name": "", "value": "y"}]) == {"A": "1"}


def test_cross_sections_are_the_xsdir_the_suite_reads(tmp_path):
    """DATAPATH is the xsdir's folder and the xsdir is named (MCNP 6.3 would otherwise take
    xsdir_mcnp6.3 there even when the suite reads another); the environment can take over."""
    xs = tmp_path / "MCNP DATA" / "xsdir_all"
    dp, f = runner.data(str(xs))
    assert dp == str(tmp_path / "MCNP DATA") and f.role == "xsdir" and f.arg == "xsdir=xsdir_all"
    deck = tmp_path / "shield.i"
    deck.write_text("t\n1 0 -1\n\n1 so 1\n\nnps 1\n")
    files = runner.needed(deck.read_text(), str(deck)) + [f]
    assert runner.command(runner.LOCAL_DEFAULT, "mcnp6", files) == \
        "mcnp6 i=shield.i n=shield. xsdir=xsdir_all"
    assert runner.data(str(xs), {"DATAPATH": "/elsewhere"}) == (None, None)
    assert runner.data(None) == (None, None)


def _wait(jid, s=20):
    t = time.time()
    while jobs.get(jid).status == "running" and time.time() - t < s:
        time.sleep(0.05)
    return jobs.get(jid)


def test_local_runs(tmp_path):
    jid = jobs.start("t", runner.run_local, "echo $GREETING from $(basename $PWD); echo $DATAPATH",
                     str(tmp_path), {"GREETING": "hello"}, "/data")
    j = _wait(jid)
    assert j.status == "done", j.error
    assert f"hello from {tmp_path.name}" in j.lines and "/data" in j.lines
    jid = jobs.start("t", runner.run_local, "exit 3", str(tmp_path), {}, None)
    assert "code 3" in _wait(jid).error
    jid = jobs.start("t", runner.run_local, "sleep 30", str(tmp_path), {}, None)
    time.sleep(0.3)
    jobs.cancel(jid)
    assert _wait(jid, 5).status == "cancelled"
