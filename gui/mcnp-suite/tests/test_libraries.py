"""nucdata/libraries.py: nd_manager's repository → download → install → xsdir, on a
repository kept on disk (its archives' paths relative to its libraries.json)."""
import json
import sys
from datetime import date
from pathlib import Path

import pytest

from mcnp_suite.nucdata import libraries as L
from mcnp_suite.nucdata.xsdir import Xsdir

sys.path.insert(0, str(Path(__file__).parent))
from nd_repo import FRAG_80, build  # noqa: E402

@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    r, prof = build(tmp_path)
    return prof, r


def test_sync_and_catalog(repo):
    prof, _ = repo
    s = L.sync(prof)
    assert s.repositories == ["local"] and s.supports == ["MCNP"] and not s.failed
    cat = L.catalog(prof)
    assert list(cat) == ["lib81_e1", "lib81", "lib80x"]       # newest first, erratum first
    assert cat["lib81_e1"]["errata_for"] == "lib81"
    assert L.expand(prof, cat, {}, ["Lib81"], "download") == ["lib81_e1", "lib81"]
    with pytest.raises(L.LibraryError):
        L.expand(prof, cat, {}, ["nope"], "install")


def test_download_install_xsdir_uninstall(repo):
    prof, _ = repo
    L.sync(prof)
    cat = L.catalog(prof)
    seen = {}
    assert L.download(prof, cat, ["lib80x"], progress=lambda k, d, t: seen.update({k: d})) == {}
    assert L.downloaded(prof, cat) == {"lib80x"} and seen["lib80x"] > 0

    keys = L.expand(prof, cat, {}, ["lib81", "lib80x"], "install")
    assert keys == ["lib81_e1", "lib81", "lib80x"]
    assert L.install(prof, cat, keys) == {}
    reg = L.registry(prof)
    data = Path(prof["data path"])
    assert set(reg) == {"lib81_e1", "lib81", "lib80x"}
    assert (data / "Lib80x/H/1001.800nc").read_text() == "h1"
    assert (data / "database/xsdir_Lib80x").read_text() == FRAG_80
    assert (data / "docs/README_Lib80x.md").is_file()

    w = L.write_xsdir(prof, cat, ["lib81", "lib80x"], today=date(2026, 12, 9))
    assert w.order == ["lib81_e1", "lib81", "lib80x"]
    assert {p.name for p in w.files} == {"xsdir_mcnp6.3", "xsdir_all"}
    six = (data / "xsdir_mcnp6.3").read_text()
    assert "12/09/2026\ndirectory\n" in six and "# Reason: bad H-2" in six
    x = Xsdir(six)
    assert [t.name for t in x.tables] == ["1001.82c", "1001.81c", "1001.80c", "8016.80c"]
    assert not x.warnings and x.awr["1001"] == pytest.approx(0.9991, abs=1e-3)
    assert len(Xsdir((data / "xsdir_all").read_text()).tables) == 5   # (none excluded)
    assert w.removed == {"xsdir_mcnp6.3": [r"Lib80x: ^1002\.80c (bad H-2)"]}
    assert [k for k, r in L.registry(prof).items() if r["activated"]] == w.order

    assert L.uninstall(prof, L.expand(prof, cat, L.registry(prof), ["lib81"], "uninstall")) \
        == ["lib81_e1", "lib81"]
    assert not (data / "Lib81").exists() and (data / "Lib80x/H").is_dir()
    assert set(L.registry(prof)) == {"lib80x"}


def test_a_bad_archive_is_not_kept(repo):
    prof, r = repo
    L.sync(prof)
    libs = json.loads((r / "libraries.json").read_text())
    libs["ACE Libraries"]["Lib80x"]["files"][0]["path"] = "https://example.invalid/x.tgz"
    (Path(prof["download path"]) / "local/config.json").write_text(json.dumps(libs))
    prof["offline"] = True
    cat = L.catalog(prof)
    assert "offline" in L.download(prof, cat, ["lib80x"])["lib80x"]
    assert L.downloaded(prof, cat) == set()


def test_collision_and_errata_due(repo):
    prof, _ = repo
    L.sync(prof)
    cat = L.catalog(prof)
    data = Path(prof["data path"])
    (data / "Lib80x/O").mkdir(parents=True)
    (data / "Lib80x/O/8016.800nc").write_text("someone else's")
    assert "already in the data path" in L.install(prof, cat, ["lib80x"])["lib80x"]
    assert L.registry(prof) == {} and not (data / "Lib80x/H/1001.800nc").exists()
    L.install(prof, cat, ["lib81"])
    assert L.errata_due(cat, L.registry(prof)) == ["lib81_e1"]


def test_new_code_rules_wait_for_review(repo):
    prof, r = repo
    L.sync(prof)
    s = json.loads((r / "support.json").read_text())
    s["date"] = "2026-01-01"
    s["directories"]["xsdir_mcnp6.3"]["exclusion list"]["Lib81"] = [
        {"identifier": r"^1001\.81c", "reason": "superseded"}]
    (r / "support.json").write_text(json.dumps(s))
    pend = L.sync(prof).pending
    assert [p.code for p in pend] == ["MCNP"]
    assert pend[0].added == [r"xsdir_mcnp6.3 · Lib81: ^1001\.81c excluded (superseded)"]
    assert "lib81" not in L.exclusions(prof)["xsdir_mcnp6.3"]       # not until accepted
    assert [p.code for p in L.pending_supports(prof)] == ["MCNP"]
    L.accept_support(prof, "MCNP")
    assert "lib81" in L.exclusions(prof)["xsdir_mcnp6.3"] and not L.pending_supports(prof)


def test_profiles(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    cfg = L.load_config()
    assert cfg["saved"] is False and L.active(cfg)[0] == "default"
    L.add_profile(cfg, "cluster", tmp_path / "c")
    assert L.active(cfg)[0] == "cluster"
    assert L.active(cfg)[1]["data path"] == str(tmp_path / "c" / "MCNP_DATA")
    L.save_config(cfg)
    again = L.load_config()
    assert again["saved"] and set(again["profiles"]) == {"default", "cluster"}
    assert "saved" not in json.loads(L.config_path().read_text())
    L.delete_profile(again, "cluster")
    assert L.active(again)[0] == "default"
    with pytest.raises(L.LibraryError):
        L.delete_profile(again, "default")


def test_awr_block():
    x = Xsdir(L.make_awr() + "directory\n")
    assert x.awr["1001"] == pytest.approx(0.99916733, rel=1e-6)    # MCNP's own value
    assert x.awr["92238"] == pytest.approx(236.0058, rel=1e-5)
    assert x.awr["6000"] == pytest.approx(11.9078, rel=1e-4)       # natural carbon
