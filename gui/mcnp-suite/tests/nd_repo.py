"""A nuclear data repository on disk, in the schema of LANL's libraries.json and code
support (its archives' paths relative to it), for the tests of nucdata.libraries and the
Data tab's Nuclear data libraries. Standard library only (the browser tests import it)."""
import hashlib
import io
import json
import tarfile
import zipfile
from pathlib import Path

FRAG_80 = (" 1001.80c 0.999167 Lib80x/H/1001.800nc 0 1 1 100 0 0 2.5301e-08\n"
           " 1002.80c 1.996300 Lib80x/H/1002.800nc 0 1 1 100 0 0 +\n"
           "     2.5301e-08\n"
           " 8016.80c 15.857510 Lib80x/O/8016.800nc 0 1 1 100 0 0 2.5301e-08\n")
FRAG_81 = " 1001.81c 0.999167 Lib81/H/1001.810nc 0 1 1 100 0 0 2.5301e-08\n"
FRAG_E = " 1001.82c 0.999167 Lib81/H/1001.810nc_e 0 1 1 100 0 0 2.5301e-08\n"


def _tar(path: Path, top: str, files: dict[str, str], mode="w:gz"):
    with tarfile.open(path, mode) as tf:
        for name, text in files.items():
            b = text.encode()
            info = tarfile.TarInfo(f"{top}/{name}")
            info.size = len(b)
            tf.addfile(info, io.BytesIO(b))


def _zip(path: Path, top: str, files: dict[str, str]):
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in files.items():
            zf.writestr(f"{top}/{name}", text)


def _sha(p: Path) -> str:
    return hashlib.sha512(p.read_bytes()).hexdigest()


def build(root: Path) -> tuple[Path, dict]:
    """The repository in ``root/repo`` (Lib80x, Lib81 and its erratum Lib81_e1; MCNP's
    rules leave 1002.80c out of xsdir_mcnp6.3) and a profile using it, its data and
    downloads under ``root/nd``."""
    r = root / "repo"
    r.mkdir(parents=True, exist_ok=True)
    _tar(r / "Lib80x.tgz", "Lib80x", {"xsdir": FRAG_80, "README.md": "lib80x",
                                      "Lib80x/H/1001.800nc": "h1", "Lib80x/H/1002.800nc": "h2",
                                      "Lib80x/O/8016.800nc": "o16"})
    _tar(r / "Lib81.tar.xz", "Lib81", {"xsdir": FRAG_81, "Lib81/H/1001.810nc": "h1"},
         mode="w:xz")
    _zip(r / "Lib81_e1.zip", "Lib81_e1", {"xsdir": FRAG_E, "Lib81/H/1001.810nc_e": "h1e"})
    libs = {"version": "1.0.0", "ACE Libraries": {
        "Lib80x": {"description": "ENDF/B-VIII.0", "date": "2018-05-01", "production": True,
                   "files": [{"name": "Lib80x.tgz", "path": "Lib80x.tgz",
                              "sha512": _sha(r / "Lib80x.tgz")}]},
        "Lib81": {"description": "ENDF/B-VIII.1", "date": "2025-01-01", "production": None,
                  "files": [{"name": "Lib81.tar.xz", "path": "Lib81.tar.xz",
                             "sha512": _sha(r / "Lib81.tar.xz")}],
                  "errata": [{"name": "Lib81_e1", "date": "2025-06-01",
                              "description": "H-1 fix",
                              "files": [{"name": "Lib81_e1.zip", "path": "Lib81_e1.zip",
                                         "sha512": _sha(r / "Lib81_e1.zip")}]}]}}}
    (r / "libraries.json").write_text(json.dumps(libs))
    support = {"version": "1.0.0", "date": "2025-01-01", "directories": {
        "xsdir_mcnp6.3": {"exclusion list": {"Lib80x": [
            {"identifier": r"^1002\.80c", "reason": "bad H-2"}]}}}}
    (r / "support.json").write_text(json.dumps(support))
    nd = (root / "nd").resolve()
    prof = {"data path": str(nd / "MCNP_DATA"), "download path": str(nd / "Downloads"),
            "repositories": [{"name": "local", "description": "test repository",
                              "path": str(r / "libraries.json")}],
            "offline": False, "keep downloads": True,
            "code support": [{"name": "MCNP", "path": str(r / "support.json")}]}
    return r, prof
