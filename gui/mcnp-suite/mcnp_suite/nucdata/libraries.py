"""The nuclear data libraries MCNP reads: LANL's repositories, their archives downloaded,
installed into a data path, and the xsdir files written from the installed libraries in a
chosen order.

A port of LANL's ``nd_manager`` (0.2.0) for the Data tab: the same configuration file and
data-path layout, so a profile or an installation made by either is the other's. Its
prompts are arguments here, its progress bars callbacks, and what it printed comes back as
values.

Configuration (``config_path()``)::

    {"version": "1.0.0", "profile": <active>, "profiles": {<name>: profile}}
    profile: {"data path", "download path", "repositories": [{name, description, path}],
              "offline", "keep downloads", "code support": [{name, path}]}

A repository's ``path`` is its libraries.json (a URL, or a file: then its archives' paths
are relative to it)::

    {"version", "ACE Libraries": {<name>: {"description", "date": "YYYY-MM-DD",
        "production", "files": [{"name", "path", "sha512"}], "errata": [<the same, + name>]}}}

A code's support file holds the rules for each xsdir written::

    {"version", "date", "directories": {<xsdir name>: {"exclusion list":
        {<library>: [{"identifier": <regex on the table name>, "reason"}]}}}}

Download path: ``<repository>/config.json`` and ``<code>/support.json`` (the copies
``sync`` made), ``<repository>/<library>/<archive>``.
Data path: the libraries' files; ``database/database.json`` (what is installed, in xsdir
order: its files, directories, xsdir fragment, whether it is in the xsdir);
``database/awr_data`` (the xsdir's atomic weight ratios); ``database/xsdir_<library>``;
``docs/README_<library>.md``; and the xsdir files written, one per support directory
(e.g. ``xsdir_mcnp6.3``) and ``xsdir_all`` (no exclusions).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import ssl
import stat
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Iterable

APP_VERSION = (1, 0, 0)
SCHEMA_LIMITS = {"libraries": (1, 0, 0), "config": (1, 0, 0), "code support": (1, 0, 0)}
ARCHIVES = ("tar.xz", "txz", "tar.bz2", "tbz2", "tar.gz", "tgz", "zip")   # preferred first
CHUNK = 1 << 20                                                          # 1 MiB
USER_AGENT = f"LANL-nd-manager/{APP_VERSION[0]}.{APP_VERSION[1]}"
ALL_XSDIR = "xsdir_all"            # written too, from every activated library, unfiltered
NEUTRON_MASS = 1.008664967         # u, the AWR unit MCNP's tables use

DEFAULT_REPOSITORY = {"name": "LANL_NDT",
                      "description": "Los Alamos Nuclear Data Team (XCP-5) Online Data",
                      "path": "https://nucleardata.lanl.gov/libraries.json"}
DEFAULT_SUPPORT = {"name": "MCNP", "path": "https://mcnp.lanl.gov/include/mcnp_support.json"}

Progress = Callable[[str, int, int], None]      # (library key, bytes done, bytes in all)


class LibraryError(Exception):
    """Something a library operation couldn't do, said for the user."""


# =============================================================================== config
def config_dir() -> Path:
    """nd_manager's configuration folder (LOCALAPPDATA on Windows, else XDG_CONFIG_HOME or
    ~/.config), ``lanl-nd-manager`` in it."""
    if os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "lanl-nd-manager"


def config_path() -> Path:
    return config_dir() / "config.json"


def new_profile(data_root: str | Path) -> dict:
    """A profile with the default repository and code support, its data in
    ``<data_root>/MCNP_DATA`` and archives in ``<data_root>/Downloads``."""
    root = Path(data_root).expanduser().resolve()
    return {"data path": str(root / "MCNP_DATA"), "download path": str(root / "Downloads"),
            "repositories": [dict(DEFAULT_REPOSITORY)], "offline": False,
            "keep downloads": True, "code support": [dict(DEFAULT_SUPPORT)]}


def default_root() -> Path:
    return Path.home() / "nuclear-data"


def load_config() -> dict:
    """The configuration (a default one, not yet saved, when there is none: ``saved``
    False)."""
    p = config_path()
    if p.is_file():
        cfg = _read_json(p)
        _check_version(cfg.get("version", "1.0.0"), "config")
        cfg["saved"] = True
        return cfg
    return {"version": ".".join(map(str, APP_VERSION)), "profile": "default",
            "profiles": {"default": new_profile(default_root())}, "saved": False}


def save_config(cfg: dict) -> None:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    _write_json(p, {k: v for k, v in cfg.items() if k != "saved"})
    cfg["saved"] = True


def active(cfg: dict) -> tuple[str, dict]:
    """The profile in use: (name, profile)."""
    profiles = cfg["profiles"]
    name = cfg.get("profile") if cfg.get("profile") in profiles else next(iter(profiles))
    return name, profiles[name]


def add_profile(cfg: dict, name: str, data_root: str | Path | None = None) -> None:
    """A new profile, made the one in use."""
    name = (name or "").strip()
    if not name:
        raise LibraryError("a profile needs a name")
    if name in cfg["profiles"]:
        raise LibraryError(f'the profile "{name}" already exists')
    cfg["profiles"][name] = new_profile(data_root or default_root() / name)
    cfg["profile"] = name


def delete_profile(cfg: dict, name: str) -> None:
    """A profile removed (not the last one); the next in use when it was the current."""
    if name not in cfg["profiles"]:
        raise LibraryError(f'the profile "{name}" does not exist')
    if len(cfg["profiles"]) == 1:
        raise LibraryError("the last profile can't be removed")
    del cfg["profiles"][name]
    if cfg.get("profile") == name:
        cfg["profile"] = next(iter(cfg["profiles"]))


# ============================================================================== catalog
def catalog(profile: dict) -> dict[str, dict]:
    """Every library the synced repositories offer, newest first, each library's errata
    just before it. Keyed by lower-case name; an entry is the repository's, plus ``name``,
    ``repo``, ``localPath`` (its folder under the download path) and, for an erratum,
    ``errata_for`` (its library's key) and its library's ``production``."""
    root = Path(profile["download path"])
    libs: list[tuple[str, dict]] = []
    for repo in profile["repositories"]:
        f = root / repo["name"] / "config.json"
        if not f.is_file():
            continue
        for name, info in _read_json(f).get("ACE Libraries", {}).items():
            libs.append((name.lower(), {**info, "repo": repo, "name": name,
                                        "localPath": str(Path(repo["name"]) / name)}))
    libs.sort(key=lambda kv: _date(kv[1].get("date")), reverse=True)
    out: dict[str, dict] = {}
    for key, lib in libs:
        for err in lib.get("errata") or []:
            out[err["name"].lower()] = {
                **err, "repo": lib["repo"], "production": lib.get("production"),
                "localPath": str(Path(lib["repo"]["name"]) / err["name"]),
                "errata_for": key}
        out[key] = lib
    return out


def registry(profile: dict) -> dict[str, dict]:
    """What is installed (``database/database.json``), in xsdir order."""
    f = Path(profile["data path"]) / "database" / "database.json"
    return _read_json(f) if f.is_file() else {}


def save_registry(profile: dict, reg: dict) -> None:
    f = Path(profile["data path"]) / "database" / "database.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    _write_json(f, reg)


def archive(lib: dict) -> dict | None:
    """The library's file to download: the first in the order of ``ARCHIVES``."""
    files = lib.get("files") or []
    for ext in ARCHIVES:
        for f in files:
            if f["name"].lower().endswith(ext):
                return f
    return files[0] if files else None


def downloaded_file(profile: dict, lib: dict) -> Path | None:
    """The library's archive in the download path, if one is there."""
    folder = Path(profile["download path"]) / lib["localPath"]
    for f in lib.get("files") or []:
        p = folder / f["name"]
        if p.is_file():
            return p
    return None


def downloaded(profile: dict, cat: dict) -> set[str]:
    return {k for k, lib in cat.items() if downloaded_file(profile, lib)}


def expand(profile: dict, cat: dict, reg: dict, keys: Iterable[str], action: str) -> list[str]:
    """The libraries an action on ``keys`` takes, each library's errata just before it
    (the order an xsdir lists them in, the erratum's tables first). Download: every
    erratum; install: an erratum downloaded, or with its library still to fetch, or already
    installed; uninstall and xsdir: those installed. Unknown names: LibraryError."""
    keys = [k.lower() for k in keys]
    asked = set(keys)
    out: list[str] = []
    for key in keys:
        if key not in cat:
            raise LibraryError(f"no library {key} in the repositories (Update?)")
        for err in cat[key].get("errata") or []:
            ekey = err["name"].lower()
            if ekey in asked or ekey in out:
                continue
            if action == "download":
                take = True
            elif action == "install":
                take = (ekey in reg or downloaded_file(profile, cat[ekey]) is not None
                        or downloaded_file(profile, cat[key]) is None)
            else:
                take = ekey in reg
            if take:
                out.append(ekey)
        if key not in out:
            out.append(key)
    return out


def errata_due(cat: dict, reg: dict) -> list[str]:
    """Errata published for installed libraries, not installed yet."""
    return [e["name"].lower() for key in reg for e in (cat.get(key, {}).get("errata") or [])
            if e["name"].lower() not in reg]


# ================================================================================= sync
@dataclass
class SupportChange:
    """A code's new xsdir rules, held until accepted (``accept_support``)."""
    code: str
    date: str
    added: list[str] = field(default_factory=list)       # what it changes, in words
    removed: list[str] = field(default_factory=list)


@dataclass
class Synced:
    repositories: list[str] = field(default_factory=list)          # updated
    supports: list[str] = field(default_factory=list)              # written (new or same)
    failed: dict[str, str] = field(default_factory=dict)           # name: why
    pending: list[SupportChange] = field(default_factory=list)     # to review


def sync(profile: dict) -> Synced:
    """Every repository's and code's file fetched at once and kept in the download path. A
    code's rules that differ from the ones kept wait as ``support.pending.json`` for
    ``accept_support`` (nd_manager asked)."""
    if profile.get("offline"):
        raise LibraryError("offline: the repositories can't be updated")
    root = Path(profile["download path"])
    repos = [r for r in profile["repositories"] if r.get("path")]
    codes = [c for c in profile["code support"] if c.get("path")]
    out = Synced()
    jobs = [("libraries", r) for r in repos] + [("code support", c) for c in codes]
    if not jobs:
        return out
    with ThreadPoolExecutor(max_workers=min(8, len(jobs))) as pool:
        futs = {pool.submit(_fetch_json, item["path"]): (kind, item) for kind, item in jobs}
        for fut in as_completed(futs):
            kind, item = futs[fut]
            try:
                data = fut.result()
                _check_version(str(data.get("version", "")), kind)
            except (LibraryError, OSError, ValueError) as err:
                out.failed[item["name"]] = str(err)
                continue
            folder = root / item["name"]
            folder.mkdir(parents=True, exist_ok=True)
            if kind == "libraries":
                _write_json(folder / "config.json", data)
                out.repositories.append(item["name"])
                continue
            kept = folder / "support.json"
            old = _read_json(kept) if kept.is_file() else None
            if old is None or old == data:
                _write_json(kept, data)
                (folder / "support.pending.json").unlink(missing_ok=True)
                out.supports.append(item["name"])
            else:
                _write_json(folder / "support.pending.json", data)
                out.pending.append(support_change(item["name"], old, data))
    return out


def pending_supports(profile: dict) -> list[SupportChange]:
    """Codes' new rules not accepted yet (from an earlier ``sync``)."""
    root = Path(profile["download path"])
    out = []
    for code in profile["code support"]:
        new, old = root / code["name"] / "support.pending.json", root / code["name"] / "support.json"
        if new.is_file():
            out.append(support_change(code["name"], _read_json(old) if old.is_file() else {},
                                      _read_json(new)))
    return out


def accept_support(profile: dict, code: str, take: bool = True) -> None:
    """A code's pending rules kept (``take``) or dropped."""
    folder = Path(profile["download path"]) / code
    new = folder / "support.pending.json"
    if new.is_file():
        if take:
            os.replace(new, folder / "support.json")
        else:
            new.unlink()


def support_change(code: str, old: dict, new: dict) -> SupportChange:
    """What a code's new rules change: exclusions and xsdir files added or removed."""
    ch = SupportChange(code, str(new.get("date", "")))
    old_dirs, new_dirs = old.get("directories", {}), new.get("directories", {})
    for d in new_dirs:
        if d not in old_dirs:
            ch.added.append(f"{d}: written from now on")
    for d in old_dirs:
        if d not in new_dirs:
            ch.removed.append(f"{d}: no longer written")
    for d in new_dirs.keys() & old_dirs.keys():
        a = _pairs(new_dirs[d].get("exclusion list", {}))
        b = _pairs(old_dirs[d].get("exclusion list", {}))
        ch.added += [f"{d} · {lib}: {i} excluded ({r})" for lib, i, r in sorted(a - b)]
        ch.removed += [f"{d} · {lib}: {i} back in (was: {r})" for lib, i, r in sorted(b - a)]
    return ch


# ============================================================================= download
def download(profile: dict, cat: dict, keys: Iterable[str], jobs: int = 4,
             progress: Progress | None = None) -> dict[str, str]:
    """The libraries' archives fetched into the download path (``jobs`` at a time), each
    checked against its SHA-512 before it is kept. ``progress`` is called from the
    download threads; an exception it raises stops that download. Returns the ones that
    failed: {key: why}."""
    keys = [k for k in keys if k in cat]
    failed: dict[str, str] = {}
    if not keys:
        return failed
    with ThreadPoolExecutor(max_workers=max(1, min(jobs, len(keys)))) as pool:
        futs = {pool.submit(fetch_archive, profile, cat[k], progress): k for k in keys}
        for fut in as_completed(futs):
            try:
                fut.result()
            except (LibraryError, OSError) as err:
                failed[futs[fut]] = str(err)
    return failed


def fetch_archive(profile: dict, lib: dict, progress: Progress | None = None) -> Path:
    """The library's archive in the download path (fetched, or copied from a repository on
    disk, unless it is there already)."""
    asset = archive(lib)
    if asset is None:
        raise LibraryError(f"{lib['name']} has no files to download")
    folder = Path(profile["download path"]) / lib["localPath"]
    dest = folder / asset["name"]
    key = lib["name"].lower()
    if dest.is_file():
        return dest
    folder.mkdir(parents=True, exist_ok=True)
    src = locate(lib["repo"]["path"], asset["path"])
    if isinstance(src, Path):
        shutil.copy2(src, dest)
        if progress:
            progress(key, dest.stat().st_size, dest.stat().st_size)
        return dest
    if profile.get("offline"):
        raise LibraryError(f"offline: {lib['name']} can't be downloaded")
    part = dest.with_name(dest.name + ".part")
    digest = hashlib.sha512()
    try:
        with _open_url(src) as resp, open(part, "wb") as out:
            size = resp.headers.get("Content-Length")
            total = int(size) if size and size.isdigit() else 0
            done = 0
            if progress:
                progress(key, 0, total)
            while chunk := resp.read(CHUNK):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress:
                    progress(key, done, total)
        want = asset.get("sha512")
        if want and digest.hexdigest() != want:
            raise LibraryError(f"{asset['name']}: its SHA-512 is not the repository's "
                               "(not kept)")
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)
    return dest


# ============================================================================== install
def install(profile: dict, cat: dict, keys: Iterable[str], progress: Progress | None = None,
            log: Callable[[str], None] | None = None) -> dict[str, str]:
    """The libraries installed into the data path (downloaded first when not yet), each
    kept in the registry as it is done. ``keys``: as ``expand`` gives them. Returns the
    ones that failed: {key: why}."""
    reg = registry(profile)
    data = Path(profile["data path"])
    _init_data_path(data)
    failed: dict[str, str] = {}
    for key in keys:
        if key in reg:
            continue
        lib = cat[key]
        try:
            arch = downloaded_file(profile, lib) or fetch_archive(profile, lib, progress)
            if log:
                log(f"Installing {lib['name']}")
            reg[key] = _deploy(profile, lib, arch, progress)
        except (LibraryError, OSError, tarfile.TarError, zipfile.BadZipFile) as err:
            failed[key] = str(err)
            continue
        save_registry(profile, reg)
    return failed


def uninstall(profile: dict, keys: Iterable[str]) -> list[str]:
    """The libraries' files removed from the data path (and their folders, when that
    leaves them empty). Returns the ones removed."""
    reg = registry(profile)
    data = Path(profile["data path"])
    gone = []
    for key in keys:
        rec = reg.pop(key, None)
        if rec is None:
            continue
        for rel in rec.get("files", []):
            (data / rel).unlink(missing_ok=True)
        for rel in sorted(rec.get("directories", []), key=len, reverse=True):
            try:
                (data / rel).rmdir()
            except OSError:
                pass
        gone.append(key)
    save_registry(profile, reg)
    return gone


def _init_data_path(data: Path) -> None:
    (data / "database").mkdir(parents=True, exist_ok=True)
    (data / "docs").mkdir(parents=True, exist_ok=True)


def _deploy(profile: dict, lib: dict, arch: Path, progress: Progress | None) -> dict:
    """Extract the archive to a staging folder in the data path (the same file system: the
    files then move in place at once), check nothing collides, move them, and return the
    registry record."""
    data = Path(profile["data path"])
    name = lib["name"]
    stage = Path(tempfile.mkdtemp(dir=data, prefix=".staging_"))
    moved: list[Path] = []
    try:
        _extract(arch, stage, name.lower(), progress)
        tops = [p for p in stage.iterdir() if not p.name.startswith(".")]
        if len(tops) != 1 or not tops[0].is_dir():
            raise LibraryError(f"{name}: the archive is not one folder of the library")
        dirs, moves, has_xsdir = _plan(tops[0], data, name)
        rec = {"name": name, "files": [], "directories": [],
               "production": lib.get("production"), "activated": False}
        if has_xsdir:
            rec["xsdir"] = str(Path("database") / f"xsdir_{name}")
        for d in dirs:
            d.mkdir(parents=True, exist_ok=True)
            rec["directories"].append(str(d.relative_to(data)))
        for src, dst in moves:
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.replace(src, dst)
            moved.append(dst)
            rec["files"].append(str(dst.relative_to(data)))
        return rec
    except BaseException:
        for p in moved:                           # (a half-installed library: none of it)
            p.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        if not profile.get("keep downloads", True):
            arch.unlink(missing_ok=True)


def _extract(arch: Path, dest: Path, key: str, progress: Progress | None) -> None:
    """A zip or tar archive unpacked (no member may land outside ``dest``)."""
    total = arch.stat().st_size
    with _Counting(arch, key, total, progress) as fh:
        if arch.name.lower().endswith(".zip"):
            with zipfile.ZipFile(fh) as zf:          # (it drops '..' and leading '/')
                zf.extractall(dest)
        else:
            with tarfile.open(fileobj=fh, mode="r:*") as tf:
                if hasattr(tarfile, "data_filter"):
                    tf.extractall(dest, filter="data")
                else:                                # (Python < 3.12)
                    root = dest.resolve()
                    for m in tf.getmembers():
                        if not (root / m.name).resolve().is_relative_to(root) or \
                                m.issym() or m.islnk():
                            raise LibraryError(f"{arch.name}: unsafe member {m.name}")
                    tf.extractall(dest)
    if os.name != "nt":                              # (archives with read-only files)
        for p in dest.rglob("*"):
            need = stat.S_IRUSR | stat.S_IWUSR | (stat.S_IXUSR if p.is_dir() else 0)
            mode = p.lstat().st_mode
            if not p.is_symlink() and mode & need != need:
                p.chmod(mode | need)


def _plan(top: Path, data: Path, name: str) -> tuple[list[Path], list[tuple[Path, Path]], bool]:
    """Where each of the library's files goes: its xsdir to database/xsdir_<name>
    (xsdir_2.0 to xsdir_2.0_<name>), README.md to docs/README_<name>.md, the rest at the
    same place under the data path. A file already there (but a PDF): LibraryError."""
    db, docs = data / "database", data / "docs"
    dirs, moves, has_xsdir = [], [], False
    for folder, subdirs, files in os.walk(top):
        rel = Path(folder).relative_to(top)
        here = data / rel
        dirs += [here / d for d in subdirs]
        for f in files:
            if f.startswith("."):
                continue
            if f == "xsdir":
                dst, has_xsdir = db / f"xsdir_{name}", True
            elif f == "xsdir_2.0":
                dst = db / f"xsdir_2.0_{name}"
            elif f == "README.md":
                dst = docs / f"README_{name}.md"
            else:
                dst = here / f
            if dst.exists() and dst.suffix.lower() != ".pdf":
                raise LibraryError(f"{name}: {rel / f} is already in the data path "
                                   "(another library's?)")
            moves.append((Path(folder) / f, dst))
    return dirs, moves, has_xsdir


class _Counting:
    """A file read in order that reports how far it has got."""

    def __init__(self, path: Path, key: str, total: int, progress: Progress | None):
        self._fh = open(path, "rb")
        self._key, self._total, self._progress = key, total, progress
        self._last = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._fh.close()

    def read(self, size=-1):
        b = self._fh.read(size)
        if self._progress and self._fh.tell() - self._last >= CHUNK:
            self._last = self._fh.tell()
            self._progress(self._key, self._last, self._total)
        return b

    def __getattr__(self, name):                     # seek, tell, … (zipfile needs them)
        return getattr(self._fh, name)


# ================================================================================ xsdir
@dataclass
class Written:
    files: list[Path] = field(default_factory=list)
    order: list[str] = field(default_factory=list)             # the libraries, as listed
    removed: dict[str, list[str]] = field(default_factory=dict)  # xsdir: what was excluded
    no_xsdir: list[str] = field(default_factory=list)          # activated, without one


def write_xsdir(profile: dict, cat: dict, keys: Iterable[str],
                today: date | None = None) -> Written:
    """The xsdir files written from the installed libraries ``keys`` in that order (each
    library's errata just before it): one per directory of the codes' support files, each
    with its exclusions (and ``xsdir_all`` with none). The order is kept in the registry
    (``activated``)."""
    reg = registry(profile)
    order = [k for k in expand(profile, cat, reg, keys, "xsdir") if k in reg]
    data = Path(profile["data path"])
    new = {k: {**reg[k], "activated": True} for k in order}
    new.update({k: {**r, "activated": False} for k, r in reg.items() if k not in new})
    save_registry(profile, new)
    out = Written(order=order, no_xsdir=[k for k in order if "xsdir" not in new[k]])
    head = awr_text(data).rstrip()
    stamp = (today or date.today()).strftime("%m/%d/%Y")
    fragments: dict[tuple[str, tuple], tuple[str, list[str]]] = {}
    for name, rules in exclusions(profile).items():
        parts = [head, stamp, "directory"]
        removed: list[str] = []
        for key in order:
            rec = new[key]
            if "xsdir" not in rec:
                continue
            these = rules.get(key, [])
            memo = (key, tuple((r["identifier"], r["reason"]) for r in these))
            if memo not in fragments:          # (the same rules in several xsdirs: once)
                fragments[memo] = filter_fragment(data / rec["xsdir"], these)
            text, gone = fragments[memo]
            removed += [f"{rec['name']}: {g}" for g in gone]
            parts += [f"# Library: {rec['name']}", text.rstrip()]
        target = data / name
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text("\n".join(parts) + "\n", encoding="utf-8")
        os.replace(tmp, target)
        out.files.append(target)
        if removed:
            out.removed[name] = removed
    return out


def exclusions(profile: dict) -> dict[str, dict[str, list[dict]]]:
    """Each xsdir to write: {library key: [{identifier, reason}]} (from the codes' support
    files kept; ``xsdir_all``: none)."""
    out: dict[str, dict[str, list[dict]]] = {}
    root = Path(profile["download path"])
    for code in profile["code support"]:
        f = root / code["name"] / "support.json"
        if f.is_file():
            for name, info in _read_json(f).get("directories", {}).items():
                rules = info.get("exclusion list")
                if rules is not None:
                    out[name] = {k.lower(): v for k, v in rules.items()}
    out[ALL_XSDIR] = {}
    return out


def filter_fragment(path: Path, rules: list[dict]) -> tuple[str, list[str]]:
    """A library's xsdir entries without the tables an exclusion's identifier matches (and
    their continuation lines), headed by comments saying what was removed and why. A whole
    xsdir reads from its 'directory' line. Returns (text, ["<identifier>: <reason>", ...])."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    start = next((i + 1 for i, ln in enumerate(lines) if ln.strip().lower() == "directory"), 0)
    try:
        any_rule = re.compile("|".join(f"(?:{r['identifier']})" for r in rules)) \
            if rules else None
        singles = [(r["identifier"], r["reason"], re.compile(r["identifier"])) for r in rules]
    except re.error as err:
        raise LibraryError(f"{path.name}: an exclusion isn't a valid pattern ({err})") from None
    kept, removed, skip = [], {}, False
    for ln in lines[start:]:
        if skip:                                  # (the excluded entry's continuation)
            skip = ln.rstrip().endswith("+")
            continue
        toks = ln.split()
        if toks and any_rule is not None and any_rule.match(toks[0]):
            for ident, reason, rx in singles:     # (which one, for the note)
                if rx.match(toks[0]):
                    removed.setdefault(ident, reason)
                    break
            skip = toks[-1] == "+"
            continue
        kept.append(ln)
    body = "".join(kept)
    if not removed:
        return body, []
    head = "# The following identifiers were removed from this library:\n" + "".join(
        f"# Identifier: {i}\n# Reason: {r}\n" for i, r in removed.items())
    return head + body, [f"{i} ({r})" for i, r in removed.items()]


def awr_text(data: Path) -> str:
    """The xsdir's 'atomic weight ratios' block: the data path's database/awr_data (LANL's,
    as nd_manager installs it), else made from AME2020 masses and IUPAC abundances and kept
    there."""
    f = data / "database" / "awr_data"
    if f.is_file():
        return f.read_text(encoding="utf-8")
    f.parent.mkdir(parents=True, exist_ok=True)
    text = make_awr()
    f.write_text(text, encoding="utf-8")
    return text


def make_awr() -> str:
    """An 'atomic weight ratios' block: every nuclide of AME2020 (ZA = 1000 Z + A) and each
    natural element (ZA = 1000 Z, abundance-weighted), mass / neutron mass, four pairs a
    line."""
    from .elements import natural
    masses: dict[int, float] = {}
    with open(Path(__file__).with_name("isotope_mass_ame2020.txt"), encoding="utf-8") as fh:
        for ln in fh:
            t = ln.split()
            if len(t) == 3 and not ln.startswith("#"):
                masses[int(t[0]) * 1000 + int(t[1])] = float(t[2])
    for z, isos in natural().items():
        got = [(masses.get(z * 1000 + a), f) for a, f in isos]
        if got and all(m is not None for m, _ in got):
            masses[z * 1000] = sum(m * f for m, f in got) / sum(f for _, f in got)
    pairs = [f"{za:>7d} {m / NEUTRON_MASS:12.6f}" for za, m in sorted(masses.items())]
    rows = ["  ".join(pairs[i:i + 4]) for i in range(0, len(pairs), 4)]
    return "atomic weight ratios\n" + "\n".join(" " + r for r in rows) + "\n"


# ============================================================================== helpers
def _read_json(path: str | Path) -> Any:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _write_json(path: str | Path, payload: Any) -> None:
    """Written whole or not at all (a temporary file moved over it)."""
    target = Path(path)
    tmp = target.with_name(target.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    os.replace(tmp, target)


def _check_version(version: str, kind: str) -> None:
    """A file of a newer major schema than this reads: LibraryError."""
    try:
        major = int(version.split(".")[0])
    except ValueError:
        raise LibraryError(f"{kind}: no schema version") from None
    if major > SCHEMA_LIMITS[kind][0]:
        raise LibraryError(f"{kind}: schema {version} is newer than this reads")


def _date(text) -> datetime:
    try:
        return datetime.strptime(str(text), "%Y-%m-%d")
    except ValueError:
        return datetime.min


def _pairs(rules: dict) -> set[tuple[str, str, str]]:
    return {(lib, r["identifier"], r["reason"]) for lib, rs in rules.items() for r in rs}


def _ssl() -> ssl.SSLContext:
    """Verified TLS: certifi's roots when it is installed (a python.org Python on macOS has
    none of its own until 'Install Certificates' is run), else the system's."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _open_url(url: str, timeout: int = 60):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        return urllib.request.urlopen(req, context=_ssl(), timeout=timeout)
    except urllib.error.HTTPError as err:
        raise LibraryError(f"{url}: HTTP {err.code} {err.reason}") from None
    except urllib.error.URLError as err:
        proxy = urllib.request.getproxies().get("https")
        raise LibraryError(f"can't reach {urllib.parse.urlparse(url).netloc} ({err.reason})"
                           + (f"; HTTPS proxy {proxy}" if proxy else "; no HTTPS proxy set")
                           ) from None


def _is_web(location: str) -> bool:
    return urllib.parse.urlparse(location).scheme in ("http", "https")


def _as_path(location: str) -> Path:
    """A file:// URL or a path, as a path."""
    if urllib.parse.urlparse(location).scheme == "file":
        return Path(urllib.request.url2pathname(urllib.parse.urlparse(location).path))
    return Path(location).expanduser()


def locate(repo: str, path: str) -> str | Path:
    """Where a repository's file is: a URL as it is; a relative path beside the
    repository's libraries.json, whether that is on the web (one profile can mix
    repositories on the web and on disk) or on disk."""
    if _is_web(path) or urllib.parse.urlparse(path).scheme == "file":
        return path if _is_web(path) else _as_path(path)
    if _is_web(repo):
        return urllib.parse.urljoin(repo, path)
    return _as_path(repo).parent / path


def _fetch_json(location: str) -> Any:
    """A JSON file from a URL (http, https, file) or from disk."""
    if _is_web(location):
        with _open_url(location) as resp:
            return json.load(resp)
    return _read_json(_as_path(location))
