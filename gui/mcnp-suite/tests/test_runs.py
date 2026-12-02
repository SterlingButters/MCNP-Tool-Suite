"""Run discovery (which files belong to one MCNP run) and the geometry sources for the
3-D results: the input deck next to the outputs, or the listing of it in OUTP."""
import os
import shutil

import numpy as np
import pytest

from mcnp_suite import siblings
from mcnp_suite.runs import runfiles

DATA = os.path.join(os.path.dirname(__file__), "data", "mcnptools")
DECK = open(os.path.join(DATA, "inpgen")).read()
TITLE = DECK.split("\n")[0].strip()


def fake_outp(deck: str) -> str:
    """An OUTP head as MCNP 6 writes it: banner, then the numbered input listing."""
    head = ["1mcnp     version 6.3.0     ld=10/31/26                     11/06/26 10:00:00",
            " *************************************************************************"
            "                 probid =  11/06/26 10:00:00",
            " i=inpgen n=inpgen", ""]
    lst = [f"{n:>10}-       {ln}".rstrip() for n, ln in enumerate(deck.rstrip("\n").split("\n"), 1)]
    tail = ["", " warning.  a made-up warning after the listing.", "",
            "1cells                                                     print table 60"]
    return "\n".join(head + lst + tail) + "\n"


def _runtape(path, title):
    siblings.ensure_path()
    import h5py
    from mcnpviz import testing
    rng = np.random.default_rng(0)
    edges = tuple(np.linspace(-10, 10, n + 1) for n in (3, 4, 5))
    testing.write_runtape(path, [dict(id=14, geometry="xyz", edges=edges,
                                      energy=np.r_[0.0, 20.0], time=np.r_[-1e36, 1e36],
                                      mean=rng.random((1, 1, 3, 4, 5)),
                                      rel_err=rng.random((1, 1, 3, 4, 5)) * 0.1)])
    with h5py.File(path, "a") as f:
        f["problem_info"].attrs["problem_title"] = np.array(title.ljust(256).encode(), "S256")


@pytest.fixture
def named_run(tmp_path):
    """name=inpgen: inpgen, inpgeno, inpgenm, inpgenr.h5 (+ an unrelated file)."""
    shutil.copy(os.path.join(DATA, "inpgen"), tmp_path / "inpgen")
    shutil.copy(os.path.join(DATA, "mctal"), tmp_path / "inpgenm")
    (tmp_path / "inpgeno").write_text(fake_outp(DECK))
    _runtape(str(tmp_path / "inpgenr.h5"), TITLE)
    (tmp_path / "notes.txt").write_text("just some notes\n")
    return tmp_path


def test_classify(named_run):
    c = runfiles.classify
    assert c(str(named_run / "inpgen")) == "input"
    assert c(str(named_run / "inpgenm")) == "mctal"
    assert c(str(named_run / "inpgeno")) == "outp"
    assert c(str(named_run / "inpgenr.h5")) == "runtape"
    assert c(str(named_run / "notes.txt")) is None


def test_named_run_from_folder_or_any_file(named_run):
    for p in (named_run, named_run / "inpgenm", named_run / "inpgenr.h5", named_run / "inpgeno"):
        r = runfiles.find_runs(str(p))[0]
        assert r.name == "inpgen"
        assert {k: os.path.basename(v) for k, v in r.files.items()} == {
            "input": "inpgen", "outp": "inpgeno", "mctal": "inpgenm", "runtape": "inpgenr.h5"}
        assert r.title == TITLE and not r.notes
    labels = [d[0] for d in runfiles.describe(r)]
    assert labels == ["input", "OUTP", "MCTAL", "runtape"]
    assert runfiles.describe(r)[3][2] == "1 FMESH"


def test_outp_listing_is_the_deck(named_run):
    r = runfiles.find_runs(str(named_run))[0]
    text, origin = r.geometry("outp")
    trim = lambda t: "\n".join(ln.rstrip() for ln in t.rstrip("\n").split("\n"))
    assert trim(text) == trim(DECK)                       # continuation blanks kept
    assert "      8016.70c  1.0" in text and "input listing" in origin
    src, _ = r.geometry("input")
    assert src == DECK
    assert [s for s, _ in r.geometry_sources()] == ["input", "outp"]


def test_listing_parses_as_geometry(named_run):
    siblings.ensure_path()
    from mcnpviz import csg
    text, _ = runfiles.find_runs(str(named_run))[0].geometry("outp")
    m = csg.MCNPModel.from_string(text)
    assert sorted(m.cells) == [1001, 1002, 1003] and sorted(m.surfaces) == [101, 102]


def test_default_names_match_the_deck_by_title(tmp_path):
    shutil.copy(os.path.join(DATA, "inpgen"), tmp_path / "case.i")
    shutil.copy(os.path.join(DATA, "mctal"), tmp_path / "mctal")
    (tmp_path / "outp").write_text(fake_outp(DECK))
    other = DECK.replace(TITLE, "Some other problem", 1)
    (tmp_path / "other.i").write_text(other)
    rs = runfiles.find_runs(str(tmp_path / "mctal"))
    r = rs[0]
    assert r.name == "" and os.path.basename(r.files["input"]) == "case.i"
    assert os.path.basename(r.files["outp"]) == "outp"
    assert any(x.files.get("input", "").endswith("other.i") for x in rs[1:])   # deck-only run


def test_title_mismatch_is_noted(tmp_path):
    (tmp_path / "foo").write_text(DECK.replace(TITLE, "edited title", 1))
    shutil.copy(os.path.join(DATA, "mctal"), tmp_path / "foom")
    r = runfiles.find_runs(str(tmp_path))[0]
    assert os.path.basename(r.files["input"]) == "foo"
    assert any("not the run's" in n for n in r.notes)


def test_eeout_from_embed_card(tmp_path):
    siblings.ensure_path()
    from mcnpviz import testing
    deck = DECK.replace("c --- ptrac file ---",
                        "embed91 meshgeo=abaqus mgeoin=m.inp meeout=part.eeout length=1\n"
                        "c --- ptrac file ---")
    (tmp_path / "bar").write_text(deck)
    shutil.copy(os.path.join(DATA, "mctal"), tmp_path / "barm")
    nodes, tets, _ = testing.box_tets((0, 0, 0), (1, 1, 1), (2, 2, 2))
    testing.write_eeout(str(tmp_path / "part.eeout"),
                        [dict(name="c1", part="p1", cell_id=1, material=1, density=1.0,
                              nodes=nodes, blocks=[(6, tets)], edits={})])
    r = runfiles.find_runs(str(tmp_path / "barm"))[0]
    assert [os.path.basename(p) for p in r.files.get("eeout", [])] == ["part.eeout"]


def test_missing_and_foreign_paths(tmp_path):
    with pytest.raises(FileNotFoundError):
        runfiles.find_runs(str(tmp_path / "nope"))
    (tmp_path / "a.txt").write_text("hello\n")
    with pytest.raises(ValueError):
        runfiles.find_runs(str(tmp_path / "a.txt"))


def test_real_ptrac_runs(tmp_path):
    T = "/home/claude/ref/mcnptools/libmcnptools/tests/test_files/testing.h5"
    if not os.path.exists(T):
        pytest.skip("MCNPTools test files not here")
    shutil.copy(T, tmp_path / "testing.h5")
    r = runfiles.find_runs(str(tmp_path))[0]
    assert [os.path.basename(p) for p in r.files["ptrac"]] == ["testing.h5"]
    assert r.results()[0][1].startswith("PTRAC") and not r.files.get("input")
    shutil.copy(T.replace("testing.h5", "hdf5_ptrack_testing.inp"), tmp_path / "deck.inp")
    rs = runfiles.find_runs(str(tmp_path))
    assert len(rs) == 1 and os.path.basename(rs[0].files["input"]) == "deck.inp"
    assert "only deck" in rs[0].notes[0]
