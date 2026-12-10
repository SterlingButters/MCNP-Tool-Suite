"""A deck's revision history: ``foo.mcnph`` beside ``foo.i``, its runs' outputs filed in
``foo.history/<revision>/``.

``foo.i`` stays the deck MCNP reads (the working copy); ``foo.mcnph`` (JSON) holds every
committed text, which one is checked out (``head``) and, per record, its name, comment and
the output files filed for it with their SHA-256.

Two kinds of record (the user says which at each commit):

- a **revision** (``r4``): a fundamental change — vertical, a child of what was checked
  out (a revision, or one of its configurations). Two children of one record are a fork:
  parallel lines of development.
- a **configuration** of a revision (``r4.2``): the same revision set up another way —
  lateral, in its revision's row: a named variant (rods in / rods out), a parameter
  study's case (``case``) or a depletion step (``step``). It is always of a revision (one
  committed while a configuration is checked out is another configuration of the same
  revision, ``from`` that one), and any configuration can be checked out and committed
  from as a new revision.

A study's cases are not stored until they are used: ``cases(nid)`` generates them from
the record's text (deck.study), ``case(nid, n)`` commits one as a configuration (when it
is checked out, run or its output filed).

Which record ``foo.i`` is, is worked out by comparing texts (CRLF, trailing spaces and
trailing blank lines don't count): the head's, another record's, or one with changes not
committed yet. Version 1 files (revisions only) read as they are.

An MCNP output echoes its input deck (``    12-       line``): the echo is read back and
compared with the revisions, so an output can be filed under the revision that made it
however it got into the folder.

    h = History.start(deck_path, text)            # foo.mcnph with r1
    h = History.load(deck_path)                   # None when the deck has no history
    rid = h.commit(text, "message")               # a revision (no change: the head)
    cid = h.commit(text, "rods out", config=True) # a configuration of the head's revision
    h.cases(nid) -> [Case]; h.case(nid, n) -> cid # a study's cases; one committed
    text = h.checkout(rid)
    h.layout() -> Layout                          # rows, lanes, configuration slots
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
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

SUFFIX = ".mcnph"
FORMAT = "mcnph"
VERSION = 2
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
        if any(kind(r) == "config" for r in self.revisions):
            self.data["version"] = VERSION       # (version 1 knows no configurations)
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
        """The revisions committed from ``rid`` (a revision or a configuration)."""
        return [r["id"] for r in self.revisions
                if r.get("parent") == rid and kind(r) == "revision"]

    def revision_of(self, nid: str) -> str:
        """A configuration's revision; a revision itself."""
        r = self.get(nid)
        return r.get("of") or nid if kind(r) == "config" else nid

    def configs_of(self, rid: str) -> List[str]:
        return [r["id"] for r in self.revisions if kind(r) == "config" and r.get("of") == rid]

    def label(self, nid: str) -> str:
        """``r4`` or ``r4.2 (rods out)``."""
        r = self.get(nid)
        return f"{nid} ({r['message']})" if kind(r) == "config" else nid

    def _next_id(self, of: Optional[str] = None) -> str:
        if of:
            n = max((int(r["id"].rsplit(".", 1)[1]) for r in self.revisions
                     if kind(r) == "config" and r.get("of") == of
                     and r["id"].rsplit(".", 1)[-1].isdigit()), default=0)
            return f"{of}.{n + 1}"
        n = max((int(r["id"][1:]) for r in self.revisions if r["id"][1:].isdigit()),
                default=0)
        return f"r{n + 1}"

    def commit(self, text: str, message: str = "", auto: bool = False, config: bool = False,
               source: Optional[dict] = None, base: Optional[str] = None) -> str:
        """``text`` committed on ``base`` (the head by default) and checked out: a new
        revision (a child of ``base``) or, with ``config``, a configuration of
        ``base``'s revision (its name, ``message``, is needed). Nothing new when the text
        is ``base``'s: ``base`` itself."""
        base = base if base is not None else self.head
        s = sha(text)
        if base and self.get(base)["sha"] == s:
            self.data["head"] = base
            return base
        message = (message or "").strip()
        if config:
            if not base:
                raise ValueError("a configuration needs a revision to be of")
            if not message:
                raise ValueError("name the configuration (e.g. rods out)")
            of = self.revision_of(base)
            rid = self._next_id(of)
            rec = {"id": rid, "kind": "config", "of": of, "parent": of,
                   "from": base if base != of else None}
        else:
            rid = self._next_id()
            rec = {"id": rid, "parent": base}
        body = normalize(text) + "\n"
        rec.update({"time": time.time(),
                    "message": message or ("Run" if auto else "(no message)"),
                    "comment": "", "sha": s, "outputs": []})
        if source:
            rec["source"] = source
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

    # ---- a study's cases
    def cases(self, nid: str) -> List["Case"]:
        """The cases of the study in ``nid``'s text (none without one): each one's number,
        name (its file name, without the extension), values and deck as Generate writes it
        (deck.study), and the configuration it is committed as, if it is."""
        r = self.get(nid)
        key = r["sha"]
        if key in _NO_STUDY:
            return []
        if key not in _CASES:
            found = _study_cases(self.text_of(nid))
            if not found:
                _NO_STUDY.add(key)
                return []
            _CASES[key] = found
            while len(_CASES) > 32:
                _CASES.pop(next(iter(_CASES)))
        out = []
        done = {(c.get("source") or {}).get("case"): c["id"] for c in self.revisions
                if kind(c) == "config" and (c.get("source") or {}).get("kind") == "case"
                and (c.get("source") or {}).get("from_sha") == r["sha"]}
        for n, name, label, values, text in _CASES[key]:
            out.append(Case(n, name, label, values, text, done.get(n)))
        return out

    def case(self, nid: str, n: int) -> str:
        """Case ``n`` of ``nid``'s study, committed as a configuration of its revision (from
        ``nid``) if it isn't yet; checked out."""
        c = next((c for c in self.cases(nid) if c.n == n), None)
        if c is None:
            raise KeyError(f"{nid} has no case {n}")
        if c.cid:
            self.data["head"] = c.cid
            return c.cid
        src = {"kind": "case", "case": n, "label": c.label, "values": c.values,
               "from_sha": self.get(nid)["sha"]}
        of = self.revision_of(nid)
        rid = self._next_id(of)
        body = normalize(c.text) + "\n"
        rec = {"id": rid, "kind": "config", "of": of, "parent": of,
               "from": nid if nid != of else None, "time": time.time(),
               "message": f"case {n}" + (f": {c.label}" if c.label else ""), "comment": "",
               "sha": sha(c.text), "outputs": [], "source": src}
        if len(body) > PACK_OVER:
            rec["z"] = base64.b64encode(zlib.compress(body.encode("utf-8"), 9)).decode()
        else:
            rec["text"] = body
        self.revisions.append(rec)
        self.data["head"] = rid
        return rid

    def find_case(self, text: str, nids: Optional[List[str]] = None) -> Optional[Tuple[str, int]]:
        """(record, case number) whose study generates ``text``, among ``nids`` (the head
        and its revision's records by default)."""
        s = sha(text)
        if nids is None:
            if not self.head:
                return None
            rev = self.revision_of(self.head)
            nids = [self.head, rev] + self.configs_of(rev)
        for nid in dict.fromkeys(nids):
            for c in self.cases(nid):
                if sha(c.text) == s:
                    return nid, c.n
        return None

    # ---- the drawing
    def layout(self) -> "Layout":
        """Revisions top to bottom (oldest at row 0), each in a lane (its configurations
        are drawn in its row: tabs.history). A revision goes on in its parent's lane (the lane
        of the parent's revision, for one committed from a configuration) when that
        revision is the lane's tip; otherwise it forks into the first lane free since
        before its parent (or a new one). Edges: (parent record, revision)."""
        lay = Layout()
        tip: Dict[int, str] = {}                     # lane -> the revision at its end
        row = 0
        for r in self.revisions:
            if kind(r) == "config":
                continue
            p = r.get("parent")
            prev = self.revision_of(p) if p and self._has(p) else None
            if prev in lay.rev:
                lay.edges.append((p, r["id"]))
                pr, pl = lay.rev[prev]
                if tip.get(pl) == prev:
                    lane = pl
                else:
                    lane = next((k for k in sorted(tip)
                                 if k != pl and lay.rev[tip[k]][0] < pr), max(tip) + 1)
            else:
                lane = next((k for k in sorted(tip) if lay.rev[tip[k]][0] < row),
                            len(tip)) if tip else 0
            lay.rev[r["id"]] = (row, lane)
            tip[lane] = r["id"]
            row += 1
        lay.lanes = max((ln for _, ln in lay.rev.values()), default=0) + 1
        lay.rows = row
        return lay

    def _has(self, nid: str) -> bool:
        return any(r["id"] == nid for r in self.revisions)


def kind(r: dict) -> str:
    """A record's kind: "revision" (version 1 records are) or "config"."""
    return r.get("kind") or "revision"


@dataclass
class Case:
    n: int
    name: str                                    # its file name, without the extension
    label: str                                   # its rows' labels (deck.study.Case.label)
    values: Dict[str, str]
    text: str
    cid: Optional[str] = None                    # the configuration it is committed as


@dataclass
class Layout:
    rev: Dict[str, Tuple[int, int]] = field(default_factory=dict)   # rid: (row, lane)
    edges: List[Tuple[str, str]] = field(default_factory=list)
    lanes: int = 1
    rows: int = 0


_CASES: Dict[str, list] = {}                     # text sha: its study's cases
_NO_STUDY: set = set()                           # text shas without one


def _study_cases(text: str) -> list:
    """[(n, name, label, values, deck)] of the study in ``text`` (none without one, or
    when it can't be generated)."""
    from ..deck import study
    if study.BEGIN not in text:
        return []
    try:
        st = study.parse(text)
        if not any(g.rows for g in st.groups) or st.count() > study.MAX_DECKS:
            return []
        gen = study.generate(text, st)
        cs = study.cases(st)
    except (ValueError, KeyError):
        return []
    return [(c.n, os.path.splitext(name)[0], c.label, dict(c.values), body)
            for c, (name, body) in zip(cs, gen.files)]


def match_outputs(h: History, deck_path: str) -> Dict[str, List[str]]:
    """The outputs in the deck's folder (as the project browser groups them: the deck's
    own and, for a study's cases, the generated decks'), by the record their input echo
    matches: each output (MCNP's printed output) with the files of the same run (same
    name, other roles). A study's case is committed as a configuration when an output of
    it is found."""
    from ..runs import project
    folder = os.path.dirname(os.path.abspath(deck_path))
    t = project.tree(folder, depth=0)
    studied = [r["id"] for r in h.revisions if h.cases(r["id"])]
    out: Dict[str, List[str]] = {}
    for d in t["decks"]:
        outs = d["outputs"]
        own = os.path.abspath(d["path"]) == os.path.abspath(deck_path)
        for o in outs:
            if o["role"] != "outp":
                continue
            echo = echo_text(o["path"])
            if not echo:
                continue
            rid = h.by_sha(sha(echo))
            if rid is None and studied:
                hit = h.find_case(echo, studied)
                if hit:
                    head = h.head
                    rid = h.case(*hit)
                    h.data["head"] = head            # (filing checks nothing out)
            if rid is None or (not own and not (h.get(rid).get("source") or {}).get("case")):
                continue
            stem = project._run_name(o["name"], "outp")
            group = [o["path"]] + [f["path"] for f in outs
                                   if f is not o and f["role"] != "outp"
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
