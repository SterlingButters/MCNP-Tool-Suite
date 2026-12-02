"""A deck's revision history: ``foo.mcnph`` beside ``foo.i``, its runs' outputs filed in
``foo.history/<revision>/``.

``foo.i`` stays the deck MCNP reads (the working copy); ``foo.mcnph`` (JSON) holds every
committed text, which revision is checked out (``head``) and, per revision, its message,
comment and the output files filed for it with their SHA-256. A revision's parent is the
one checked out when it was committed, so committing after checking out an older one
starts a branch. Which revision ``foo.i`` is, is worked out by comparing texts (CRLF,
trailing spaces and trailing blank lines don't count): it is the head's, another
revision's, or one with changes not committed yet.

An MCNP output echoes its input deck (``    12-       line``): the echo is read back and
compared with the revisions, so an output can be filed under the revision that made it
however it got into the folder.

    h = History.start(deck_path, text)            # foo.mcnph with r1
    h = History.load(deck_path)                   # None when the deck has no history
    rid = h.commit(text, "message")               # (no change: the head, nothing added)
    text = h.checkout(rid)
    h.status(text) -> ("clean" | "modified", head) or ("other", rid)
    h.file_outputs(rid, paths) -> [record]        # moved into foo.history/<rid>/
    match_outputs(h, deck_path) -> {rid: [paths]} # the folder's outputs, by their echo
    h.save()
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import zlib
from typing import Dict, List, Optional, Tuple

SUFFIX = ".mcnph"
FORMAT = "mcnph"
VERSION = 1
PACK_OVER = 16_000                 # texts longer than this are stored zlib-compressed
ECHO = re.compile(r"^\s{0,12}(\d+)-(?:\s{7}(.*))?$")


# ------------------------------------------------------------------ texts
def normalize(text: str) -> str:
    """The text as compared: LF line ends, no trailing spaces, no trailing blank lines."""
    lines = [ln.rstrip() for ln in (text or "").replace("\r\n", "\n").replace("\r", "\n")
             .split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def sha(text: str) -> str:
    return hashlib.sha1(normalize(text).encode("utf-8", "replace")).hexdigest()


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def path_for(deck_path: str) -> str:
    """foo.i -> foo.mcnph"""
    return os.path.splitext(deck_path)[0] + SUFFIX


def outputs_dir(deck_path: str, rid: str) -> str:
    """foo.i, r3 -> foo.history/r3"""
    return os.path.join(os.path.splitext(deck_path)[0] + ".history", rid)


def echo_text(path: str, limit: int = 200_000) -> Optional[str]:
    """The input deck an MCNP output echoes: its lines numbered 1, 2, 3 … (``    12-
    line``), other lines between them (warnings) skipped; None when there are none."""
    lines, expect = [], 1
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for k, ln in enumerate(fh):
                if k > limit:
                    break
                m = ECHO.match(ln.rstrip("\n"))
                if not m:
                    continue
                if int(m.group(1)) != expect:
                    if lines:
                        break
                    continue
                lines.append(m.group(2) or "")
                expect += 1
    except OSError:
        return None
    return "\n".join(lines) if lines else None


# ------------------------------------------------------------------ the history
class History:
    def __init__(self, path: str, data: dict):
        self.path = path
        self.data = data

    # ---- files
    @classmethod
    def load(cls, deck_path: str) -> Optional["History"]:
        p = path_for(deck_path)
        if not os.path.isfile(p):
            return None
        with open(p, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("format") != FORMAT:
            raise ValueError(f"{os.path.basename(p)} isn't a deck history")
        return cls(p, data)

    @classmethod
    def start(cls, deck_path: str, text: str, message: str = "History started") -> "History":
        if os.path.exists(path_for(deck_path)):
            raise ValueError(f"{os.path.basename(path_for(deck_path))} exists already")
        h = cls(path_for(deck_path), {"format": FORMAT, "version": VERSION,
                                      "deck": os.path.basename(deck_path), "head": None,
                                      "revisions": []})
        h.commit(text, message)
        return h

    def save(self) -> None:
        """Written whole to a temporary file first, then moved over the old one."""
        folder = os.path.dirname(os.path.abspath(self.path))
        fd, tmp = tempfile.mkstemp(prefix=".mcnph-", dir=folder)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=1, ensure_ascii=False)
        os.replace(tmp, self.path)

    @property
    def deck_path(self) -> str:
        return os.path.join(os.path.dirname(os.path.abspath(self.path)), self.data["deck"])

    # ---- revisions
    @property
    def revisions(self) -> List[dict]:
        return self.data["revisions"]

    @property
    def head(self) -> Optional[str]:
        return self.data.get("head")

    def get(self, rid: str) -> dict:
        for r in self.revisions:
            if r["id"] == rid:
                return r
        raise KeyError(f"no revision {rid}")

    def text_of(self, rid: str) -> str:
        r = self.get(rid)
        if "z" in r:
            return zlib.decompress(base64.b64decode(r["z"])).decode("utf-8")
        return r["text"]

    def by_sha(self, s: str) -> Optional[str]:
        """The newest revision with this text."""
        for r in reversed(self.revisions):
            if r["sha"] == s:
                return r["id"]
        return None

    def children(self, rid: str) -> List[str]:
        return [r["id"] for r in self.revisions if r.get("parent") == rid]

    def _next_id(self) -> str:
        n = max((int(r["id"][1:]) for r in self.revisions if r["id"][1:].isdigit()),
                default=0)
        return f"r{n + 1}"

    def commit(self, text: str, message: str = "", auto: bool = False) -> str:
        """A new revision of ``text`` on the head (the head itself when the text is the
        head's); it becomes the head."""
        s = sha(text)
        if self.head and self.get(self.head)["sha"] == s:
            return self.head
        rid = self._next_id()
        body = normalize(text) + "\n"
        rec = {"id": rid, "parent": self.head, "time": time.time(),
               "message": (message or "").strip() or ("Run" if auto else "(no message)"),
               "comment": "", "sha": s, "outputs": []}
        if auto:
            rec["auto"] = True
        if len(body) > PACK_OVER:
            rec["z"] = base64.b64encode(zlib.compress(body.encode("utf-8"), 9)).decode()
        else:
            rec["text"] = body
        self.revisions.append(rec)
        self.data["head"] = rid
        return rid

    def checkout(self, rid: str) -> str:
        text = self.text_of(rid)
        self.data["head"] = rid
        return text

    def set_comment(self, rid: str, comment: str) -> None:
        self.get(rid)["comment"] = (comment or "").rstrip()

    def status(self, text: str) -> Tuple[str, Optional[str]]:
        """("clean", head): the text is the head's; ("other", rid): another revision's;
        ("modified", head): changes not committed yet."""
        s = sha(text)
        if self.head and self.get(self.head)["sha"] == s:
            return "clean", self.head
        other = self.by_sha(s)
        if other:
            return "other", other
        return "modified", self.head

    # ---- outputs
    def file_outputs(self, rid: str, paths: List[str], move: bool = True) -> List[dict]:
        """The files moved (or copied) into foo.history/<rid>/ and recorded with their
        SHA-256 (a name taken there gets a number)."""
        rec = self.get(rid)
        dest = outputs_dir(self.deck_path, rid)
        os.makedirs(dest, exist_ok=True)
        out = []
        for p in paths:
            if not os.path.isfile(p):
                continue
            name = os.path.basename(p)
            target = os.path.join(dest, name)
            k = 1
            while os.path.exists(target):
                stem, ext = os.path.splitext(name)
                target = os.path.join(dest, f"{stem}.{k}{ext}")
                k += 1
            (shutil.move if move else shutil.copy2)(p, target)
            r = {"file": os.path.relpath(target, os.path.dirname(self.path)),
                 "sha256": file_sha256(target), "size": os.path.getsize(target),
                 "time": os.path.getmtime(target)}
            rec.setdefault("outputs", []).append(r)
            out.append(r)
        return out

    def check_outputs(self, rid: str) -> List[Tuple[dict, str]]:
        """Each filed output with "ok", "changed" or "missing"."""
        base = os.path.dirname(self.path)
        out = []
        for r in self.get(rid).get("outputs", []):
            p = os.path.join(base, r["file"])
            if not os.path.isfile(p):
                out.append((r, "missing"))
            elif os.path.getsize(p) != r.get("size") or file_sha256(p) != r["sha256"]:
                out.append((r, "changed"))
            else:
                out.append((r, "ok"))
        return out

    # ---- the drawing
    def layout(self) -> Tuple[Dict[str, Tuple[int, int]], List[Tuple[str, str]]]:
        """{rid: (row, lane)} oldest at row 0, and the (parent, child) edges. A revision
        goes on in its parent's lane when the parent is that lane's tip; otherwise it
        branches into the first lane free since before its parent (or a new one)."""
        pos: Dict[str, Tuple[int, int]] = {}
        tip: Dict[int, str] = {}                     # lane -> the revision at its end
        edges = []
        for row, r in enumerate(self.revisions):
            p = r.get("parent")
            if p in pos:
                edges.append((p, r["id"]))
                pr, pl = pos[p]
                if tip.get(pl) == p:
                    lane = pl
                else:
                    lane = next((k for k in sorted(tip) if k != pl and pos[tip[k]][0] < pr),
                                max(tip) + 1)
            else:
                lane = next((k for k in sorted(tip) if pos[tip[k]][0] < row), len(tip)) \
                    if tip else 0
            pos[r["id"]] = (row, lane)
            tip[lane] = r["id"]
        return pos, edges


def match_outputs(h: History, deck_path: str) -> Dict[str, List[str]]:
    """The deck's outputs in its folder (as the project browser groups them), by the
    revision their input echo matches: each output (MCNP's printed output) with the files
    of the same run (same name, other roles)."""
    from ..runs import project
    folder = os.path.dirname(os.path.abspath(deck_path))
    t = project.tree(folder, depth=0)
    d = next((d for d in t["decks"] if os.path.abspath(d["path"]) == os.path.abspath(deck_path)),
             None)
    if d is None:
        return {}
    out: Dict[str, List[str]] = {}
    outs = d["outputs"]
    for o in outs:
        if o["role"] != "outp":
            continue
        echo = echo_text(o["path"])
        rid = h.by_sha(sha(echo)) if echo else None
        if rid is None:
            continue
        stem = project._run_name(o["name"], "outp")
        group = [o["path"]] + [f["path"] for f in outs if f is not o and f["role"] != "outp"
                               and project._run_name(f["name"], f["role"]) == stem
                               and abs(f["mtime"] - o["mtime"]) < 7 * 86400]
        out.setdefault(rid, []).extend(p for p in group if p not in out.get(rid, []))
    return out


def run_outputs(deck_path: str, since: float) -> List[str]:
    """The deck's outputs (project browser's grouping) written at or after ``since``."""
    from ..runs import project
    folder = os.path.dirname(os.path.abspath(deck_path))
    t = project.tree(folder, depth=0)
    d = next((d for d in t["decks"] if os.path.abspath(d["path"]) == os.path.abspath(deck_path)),
             None)
    return [o["path"] for o in (d or {}).get("outputs", []) if o["mtime"] >= since - 1]
