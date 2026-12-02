"""The project browser's model: a folder's MCNP input decks (``*.i``), each with the output
files MCNP wrote for it, and everything else. No Dash here.

    t = project.tree("/path/to/project")
    t["decks"]   [{"path", "name", "mtime", "size", "outputs": [{"path", "name", "role",
                   "mtime", "size", "stale"}]}]
    t["other"]   outputs no deck claims, and every other file: [{"path", "name", ...}]
    t["folders"] sub-folders, each a tree of its own (``depth`` levels down)

Which outputs belong to which deck follows MCNP's naming (manual Table 3.4, as in
``runs.py``): ``i=foo.i`` with no ``n=`` gives ``foo.io``, ``foo.im``, ``foo.ir.h5`` …;
``n=foo.`` gives ``foo.o``, ``foo.m`` …; ``n=foo`` gives ``fooo``, ``foom`` …. Default
names (``outp``, ``mctal``, ``runtpe.h5``, ``ptrac.h5``, ``meshtal``, ``wwout`` …) go to
the deck whose title is the run's, or to the folder's only deck. EEOUT files go to the deck
whose EMBED card names them. An output older than its deck is ``stale`` (the deck was
saved after that run).

Only ``*.i`` files open in the editor; the browser shows the rest greyed out.
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional

from . import runfiles

DECK_EXT = ".i"
# default-named MCNP files that are not sniffed by runs.classify
DEFAULT_EXTRA = {"wwout": "wwout", "wwone": "wwone", "wwinp": "wwinp", "comout": "comout",
                 "srctp": "srctp", "runtpe": "runtape", "dumpn": "dumpn"}   # file -> role
ROLE_LABELS = {**runfiles.ROLE_LABELS, "wwout": "WWOUT", "wwone": "WWONE", "wwinp": "WWINP",
               "comout": "COMOUT", "srctp": "SRCTP", "dumpn": "DUMPN"}
EXTRA_SUFFIXES = {"wwout": ("e",), "srctp": ("x",), "comout": ("c",)}
MAX_FILES = 2000                          # per folder: more is not a project folder

_cache: Dict[str, tuple] = {}             # path -> ((mtime, size), role)


def is_deck(path: str) -> bool:
    """Whether a file is an input deck (*.i)."""
    return os.path.splitext(path)[1].lower() == DECK_EXT


def _stat(path):
    try:
        st = os.stat(path)
        return st.st_mtime, st.st_size
    except OSError:
        return None


def _role(path: str, stat) -> Optional[str]:
    """MCNP output role by content (cached on mtime + size), else by MCNP's file names."""
    hit = _cache.get(path)
    if hit and hit[0] == stat:
        return hit[1]
    role = runfiles.classify(path)
    if role == "input":
        role = None                       # a deck without .i: shown, not opened
    if role is None:
        base = os.path.basename(path).lower()
        if base in DEFAULT_EXTRA:
            role = DEFAULT_EXTRA[base]
    _cache[path] = (stat, role)
    return role


def _run_name(fname: str, role: str) -> Optional[str]:
    """The NAME an output belongs to ('' = default names), or None."""
    name = runfiles.role_name(fname, role)
    if name is not None:
        return name
    if fname.lower() in DEFAULT_EXTRA:
        return ""
    for suf in EXTRA_SUFFIXES.get(role, ()):
        if fname.endswith(suf) and len(fname) > len(suf):
            return fname[:-len(suf)]
    return None


def _deck_for_name(name: str, decks: List[dict]) -> Optional[dict]:
    """i=foo.i -> NAME 'foo.i'; n=foo. -> 'foo.'; n=foo -> 'foo'."""
    for d in decks:
        stem = d["name"][:-len(DECK_EXT)]
        if name in (d["name"], stem, stem + "."):
            return d
    return None


def _title_of(path: str, role: str) -> str:
    try:
        if role == "mctal":
            with open(path, "r", errors="replace") as fh:
                fh.readline()
                return fh.readline().strip()
        if role == "outp":
            return runfiles.outp_title(path)
        if role == "runtape":
            return runfiles.runtape_title(path)
    except OSError:
        pass
    return ""


def _deck_title(path: str) -> str:
    try:
        with open(path, "r", errors="replace") as fh:
            return runfiles.deck_title(fh.read(20000))
    except OSError:
        return ""


def signature(folder: str, depth: int = 1) -> list:
    """What changes when a file is added, removed or rewritten (cheap: names + stat)."""
    out = []
    try:
        with os.scandir(folder) as it:
            for e in sorted(it, key=lambda e: e.name)[:MAX_FILES]:
                if e.name.startswith("."):
                    continue
                if e.is_dir(follow_symlinks=False):
                    if depth > 0:
                        out.append([e.name, signature(e.path, depth - 1)])
                    continue
                st = e.stat()
                out.append([e.name, st.st_mtime, st.st_size])
    except OSError:
        return [["?", folder]]
    return out


def tree(folder: str, depth: int = 1) -> dict:
    """A folder's decks (each with its run's files), other files and subfolders, ``depth``
    levels down."""
    folder = os.path.abspath(os.path.expanduser(folder or ""))
    if not os.path.isdir(folder):
        raise FileNotFoundError(f"no such folder: {folder}")
    decks, files, folders = [], [], []
    with os.scandir(folder) as it:
        entries = sorted(it, key=lambda e: e.name.lower())
    for e in entries[:MAX_FILES]:
        if e.name.startswith("."):
            continue
        if e.is_dir(follow_symlinks=False):
            if depth > 0 and not e.name.startswith(("__", "node_modules")):
                try:
                    sub = tree(e.path, depth - 1)
                except OSError:
                    continue
                if sub["decks"] or sub["folders"]:
                    folders.append(sub)
            continue
        st = _stat(e.path)
        if st is None:
            continue
        item = {"path": e.path, "name": e.name, "mtime": st[0], "size": st[1]}
        if is_deck(e.name):
            decks.append({**item, "outputs": []})
        else:
            files.append(item)
    other = []
    eeouts = []
    defaults = []
    for f in files:
        role = _role(f["path"], (f["mtime"], f["size"]))
        f["role"] = role
        if role is None:
            other.append(f)
            continue
        if role == "eeout":
            eeouts.append(f)
            continue
        name = _run_name(f["name"], role)
        d = _deck_for_name(name, decks) if name else None
        if d is not None:
            d["outputs"].append(f)
        elif name == "":
            defaults.append(f)
        else:
            other.append(f)
    # default file names: the deck with the run's title, else the only deck
    if defaults:
        title = next((t for f in defaults for t in [_title_of(f["path"], f["role"])] if t), "")
        owner = None
        if title:
            owner = next((d for d in decks if runfiles.same_title(_deck_title(d["path"]), title)),
                         None)
        if owner is None and len(decks) == 1:
            owner = decks[0]
        for f in defaults:
            if owner is not None:
                owner["outputs"].append({**f, "default_name": True})
            else:
                other.append(f)
    for f in eeouts:                                        # EMBED meeout=
        owner = next((d for d in decks
                      if f["name"] in runfiles.embed_eeouts(d["path"])
                      or os.path.splitext(f["name"])[0] in runfiles.embed_eeouts(d["path"])), None)
        (owner["outputs"] if owner else other).append(f)
    order = ["outp", "mctal", "runtape", "meshtal", "eeout", "ptrac", "wwout", "wwone", "wwinp"]
    for d in decks:
        for f in d["outputs"]:
            f["stale"] = f["mtime"] < d["mtime"]
        d["outputs"].sort(key=lambda f: (order.index(f["role"]) if f["role"] in order
                                         else len(order), f["name"]))
    return {"folder": folder, "name": os.path.basename(folder) or folder, "decks": decks,
            "other": other, "folders": folders}


def label(role: str) -> str:
    """The project browser's label for a file's role (output, MCTAL, runtape …)."""
    return ROLE_LABELS.get(role, role or "")
