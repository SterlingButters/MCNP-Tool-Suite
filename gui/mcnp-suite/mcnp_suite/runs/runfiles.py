"""Finding the files of an MCNP run, and the geometry to draw with its results.

    runs = find_runs("/path/to/folder/or/any/file")     # [Run], best match first
    r = runs[0]
    r.files["mctal"], r.files["runtape"], r.files["eeout"]  # paths (eeout / ptrac: lists)
    text, origin = r.geometry("input")                  # or "outp"; None if not there

Which files belong together follows MCNP's naming (manual Table 3.4): with ``name=foo``
(or ``i=foo`` and no ``n=``) the outputs are ``foo`` + one letter — ``fooo`` (OUTP),
``foor.h5`` (runtape), ``foom`` (MCTAL), ``foop.h5`` (PTRAC) — and without a name the
defaults ``outp``, ``runtpe.h5``, ``mctal``, ``ptrac.h5``.  EEOUT files are named on the
input's EMBED cards (``meeout=``).  Every file is also checked by its content, never by
name alone.

Geometry for the 3-D results view, in order of preference:
1. the input deck itself, next to the outputs (``foo`` for ``fooo`` / ``foor.h5``; for
   default-named outputs, a deck whose title matches the run's title);
2. the listing of the input that MCNP prints at the top of OUTP ("a listing of the input
   file" is printed automatically, manual §5.13.3) — read back from its numbered lines;
3. (in the GUI) the deck in the Inputs editor.
The run's title (MCTAL line 2 / runtape ``problem_info/problem_title`` / the listing's
first line) is compared with the deck's, so a deck from another problem is flagged.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ..deck import syntax
from . import mctal as _mctal

HDF5_MAGIC = b"\x89HDF\r\n\x1a\n"
OUTPUT_SUFFIXES = {"outp": ("o",), "mctal": ("m",), "runtape": ("r.h5", "r"),
                   "ptrac": ("p.h5", "p"), "meshtal": ("s",)}
DEFAULT_NAMES = {"outp": "outp", "mctal": "mctal", "runtape": "runtpe.h5",
                 "ptrac": "ptrac.h5", "meshtal": "meshtal"}
ROLE_LABELS = {"input": "input", "outp": "OUTP", "mctal": "MCTAL", "runtape": "runtape",
               "eeout": "EEOUT", "ptrac": "PTRAC", "meshtal": "MESHTAL"}
MAX_DECK_BYTES = 20_000_000              # larger text files are not treated as decks
_SKIP_EXT = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".gz", ".tgz", ".xz", ".py",
             ".pyc", ".js", ".css", ".html", ".json", ".md", ".step", ".stp", ".stl",
             ".3mf", ".obj", ".brep", ".vtk", ".vtu", ".csv", ".xlsx", ".docx", ".ds_store"}


# =============================================================================== sniffing
def classify(path: str) -> Optional[str]:
    """'runtape' | 'eeout' | 'ptrac' | 'mctal' | 'outp' | 'meshtal' | 'input' | None."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            return None
        with open(path, "rb") as fh:
            head = fh.read(4096)
    except OSError:
        return None
    if head.startswith(HDF5_MAGIC):
        try:
            from mcnpviz import h5io
            k = h5io.kind(path)
        except Exception:                                    # noqa: BLE001
            return None
        return {"runtape": "runtape", "um": "eeout", "ptrac": "ptrac"}.get(k)
    if os.path.splitext(path)[1].lower() in _SKIP_EXT or b"\0" in head:
        return None
    text = head.decode("latin-1")
    lines = text.splitlines()
    if not lines:
        return None
    if _mctal.looks_like_mctal(path):
        return "mctal"
    first = "\n".join(lines[:6]).lower()
    low = text.lower()
    if "mesh tally number" in low and "number of histories used for normalizing" in low:
        return "meshtal"                         # any code banner (d1sune …) or none
    if lines[0].lstrip("1").lower().startswith("mcnp") and ("probid" in first or "ld=" in first):
        return "meshtal" if "mesh tally number" in text.lower() else "outp"
    if os.path.getsize(path) <= MAX_DECK_BYTES and _looks_like_deck(path):
        return "input"
    return None


def _looks_like_deck(path: str) -> bool:
    try:
        with open(path, "r", errors="replace") as fh:
            text = fh.read(400_000)
    except OSError:
        return False
    blocks = re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n"), maxsplit=3)
    if len(blocks) < 3:
        return False
    cell = re.search(r"(?m)^ {0,4}\d+\s+(\d+\s+[-+.\deE]+|0|like\s+\d+)\s", blocks[0], re.I)
    surf = re.search(r"(?m)^ {0,4}[*+]?\d+\s+(-?\d+\s+)?[a-z]{1,3}\b", blocks[1], re.I)
    return bool(cell and surf)


def deck_title(text: str) -> str:
    """A deck's title line (after a message block)."""
    b = syntax.blocks(text)
    return b.lines[b.title].strip() if b.title < len(b.lines) else ""


def same_title(a: str, b: str) -> bool:
    """Whether two titles are the same as MCNP keeps them (80 columns, any case)."""
    a, b = (a or "").strip()[:79].strip().lower(), (b or "").strip()[:79].strip().lower()
    return bool(a) and a == b


# =============================================================================== OUTP
_ECHO = re.compile(r"^\s{0,12}(\d+)-( *)(.*)$")


def input_listing(path: str, max_lines: int = 2_000_000) -> Tuple[Optional[str], List[str]]:
    """The input deck as MCNP listed it at the top of OUTP: lines ``   n-       text``,
    numbered from 1.  The fixed padding after the dash is taken as the smallest one seen,
    so continuation lines keep their leading blanks.  Returns (deck text or None, notes)."""
    notes: List[str] = []
    rows: Dict[int, Tuple[int, str]] = {}
    expect, misses = 1, 0
    try:
        with open(path, "r", errors="replace") as fh:
            for k, ln in enumerate(fh):
                if k > max_lines:
                    break
                ln = ln.rstrip("\n").rstrip("\r")
                m = _ECHO.match(ln)
                if m and int(m.group(1)) == expect:
                    rows[expect] = (len(m.group(2)), m.group(3))
                    expect += 1
                    misses = 0
                    continue
                if rows:
                    misses += 1
                    if misses > 400 or "print table" in ln:   # the listing is over
                        break
    except OSError as e:
        return None, [f"could not read {os.path.basename(path)}: {e}"]
    if len(rows) < 3:
        return None, ["no input listing found in OUTP"]
    gaps = [g for g, txt in rows.values() if txt.strip()]
    pad = min(gaps) if gaps else 0
    out = []
    for n in range(1, expect):
        g, txt = rows[n]
        out.append((" " * max(g - pad, 0) + txt) if txt.strip() else "")
    text = "\n".join(out).rstrip() + "\n"
    if deck_title(text).lower() == "continue":
        notes.append("OUTP lists a CONTINUE deck: it has no cells or surfaces")
    notes.append(f"from the input listing in {os.path.basename(path)} ({len(out)} lines)")
    return text, notes


def outp_title(path: str) -> str:
    """The title of the deck an output file lists."""
    text, _ = input_listing(path, max_lines=20000)
    return deck_title(text) if text else ""


# =============================================================================== runs
@dataclass
class Run:
    folder: str
    name: str                                  # MCNP's NAME ("" = default file names)
    files: Dict[str, object] = field(default_factory=dict)
    title: str = ""
    notes: List[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.name or "(default file names)"

    def has(self, role: str) -> bool:
        v = self.files.get(role)
        return bool(v)

    def results(self) -> List[Tuple[str, str]]:
        """3-D results files: [(path, label)]: runtape and MESHTAL (FMESH), EEOUT(s),
        PTRAC(s)."""
        out = []
        if self.files.get("runtape"):
            out.append((self.files["runtape"], f"FMESH · {os.path.basename(self.files['runtape'])}"))
        if self.files.get("meshtal"):
            out.append((self.files["meshtal"], f"FMESH · {os.path.basename(self.files['meshtal'])}"))
        for p in self.files.get("eeout", []) or []:
            out.append((p, f"EEOUT · {os.path.basename(p)}"))
        for p in self.files.get("ptrac", []) or []:
            out.append((p, f"PTRAC · {os.path.basename(p)}"))
        return out

    def geometry(self, source: str) -> Tuple[Optional[str], str]:
        """(deck text, where it came from) for source 'input' or 'outp'."""
        if source == "input" and self.files.get("input"):
            p = self.files["input"]
            with open(p, "r", errors="replace") as fh:
                return fh.read(), f"input deck {os.path.basename(p)}"
        if source == "outp" and self.files.get("outp"):
            text, notes = input_listing(self.files["outp"])
            return text, (notes[-1] if text else "; ".join(notes))
        return None, ""

    def geometry_sources(self) -> List[Tuple[str, str]]:
        out = []
        if self.files.get("input"):
            out.append(("input", f"input deck · {os.path.basename(self.files['input'])}"))
        if self.files.get("outp"):
            out.append(("outp", f"input listing in {os.path.basename(self.files['outp'])}"))
        return out


def role_name(fname: str, role: str) -> Optional[str]:
    """The NAME a file of this role belongs to ('' for the default name), or None."""
    if fname == DEFAULT_NAMES.get(role):
        return ""
    for suf in OUTPUT_SUFFIXES.get(role, ()):
        if fname.endswith(suf) and len(fname) > len(suf):
            return fname[:-len(suf)]
    return None


def embed_eeouts(deck_path: str) -> List[str]:
    """EEOUT file names on the deck's EMBED cards (``meeout=name``)."""
    try:
        with open(deck_path, "r", errors="replace") as fh:
            text = fh.read(MAX_DECK_BYTES)
    except OSError:
        return []
    return re.findall(r"(?i)\bmeeout\s*=\s*(\S+)", text)


def runtape_title(path: str) -> str:
    """The problem title in an HDF5 runtape ('' when it can't be read)."""
    try:
        import h5py
        from mcnpviz.h5io import _text
        with h5py.File(path, "r") as f:
            if "problem_info" in f:
                return _text(f["problem_info"].attrs.get("problem_title", "")).strip()
    except Exception:                                        # noqa: BLE001
        pass
    return ""


def scan_folder(folder: str) -> Dict[str, str]:
    """{path: role} of the MCNP files in a folder (not recursive)."""
    out = {}
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for n in names:
        if n.startswith("."):
            continue
        p = os.path.join(folder, n)
        role = classify(p)
        if role:
            out[p] = role
    return out


def find_runs(path: str) -> List[Run]:
    """The runs in a folder, or the run a file belongs to (first in the list)."""
    path = os.path.abspath(os.path.expanduser((path or "").strip()))
    if not os.path.exists(path):
        raise FileNotFoundError(f"no such file or folder: {path}")
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    found = scan_folder(folder)
    if os.path.isfile(path) and path not in found:
        role = classify(path)
        if role is None:
            raise ValueError(f"{os.path.basename(path)} is not an MCNP input, OUTP, MCTAL or "
                             "HDF5 output that I recognise")
        found[path] = role

    runs: Dict[str, Run] = {}
    decks = {p: os.path.basename(p) for p, r in found.items() if r == "input"}
    eeouts = [p for p, r in found.items() if r == "eeout"]
    for p, role in found.items():
        if role in ("input", "eeout"):
            continue
        name = role_name(os.path.basename(p), role)
        if name is None:                       # an output with another name: its own run
            name = os.path.splitext(os.path.basename(p))[0]
        run = runs.setdefault(name, Run(folder, name))
        if role == "ptrac":
            run.files.setdefault("ptrac", []).append(p)
        elif role in run.files:
            run.notes.append(f"two {ROLE_LABELS[role]} files; using {os.path.basename(run.files[role])}")
        else:
            run.files[role] = p
    # titles
    for run in runs.values():
        if run.files.get("mctal"):
            try:
                with open(run.files["mctal"], "r", errors="replace") as fh:
                    fh.readline()
                    run.title = fh.readline().strip()
            except OSError:
                pass
        if not run.title and run.files.get("runtape"):
            run.title = runtape_title(run.files["runtape"])
        if not run.title and run.files.get("outp"):
            run.title = outp_title(run.files["outp"])
    # the input deck of each run: NAME itself, else a deck with the same title
    for run in runs.values():
        cand = [p for p, b in decks.items() if run.name and b == run.name]
        if not cand:
            titled = []
            for p in decks:
                try:
                    with open(p, "r", errors="replace") as fh:
                        if same_title(deck_title(fh.read(20000)), run.title):
                            titled.append(p)
                except OSError:
                    pass
            cand = titled
            if len(titled) > 1:
                run.notes.append("several decks have this run's title; using "
                                 f"{os.path.basename(titled[0])}")
        if cand:
            run.files["input"] = cand[0]
            with open(cand[0], "r", errors="replace") as fh:
                t = deck_title(fh.read(20000))
            if run.title and not same_title(t, run.title):
                run.notes.append(f"the deck's title ({t!r}) is not the run's ({run.title!r})")
    # a run still without a deck, and exactly one deck no run claims: take it, and say so
    free = [p for p in decks if not any(r.files.get("input") == p for r in runs.values())]
    lone = [r for r in runs.values() if not r.files.get("input")]
    if len(free) == 1 and len(lone) == 1:
        lone[0].files["input"] = free[0]
        lone[0].notes.append(f"{os.path.basename(free[0])} is the only deck in the folder, so "
                             "it is taken as this run's input (its name does not follow "
                             "MCNP's naming and no title matched)")
    # EEOUT files: named on the deck's EMBED cards, else sharing the run's name
    used = set()
    for run in runs.values():
        names = embed_eeouts(run.files["input"]) if run.files.get("input") else []
        mine = [p for p in eeouts if os.path.basename(p) in names
                or os.path.splitext(os.path.basename(p))[0] in names
                or (run.name and os.path.basename(p).startswith(run.name))]
        if mine:
            run.files["eeout"] = mine
            used.update(mine)
    for p in eeouts:                           # an EEOUT on its own
        if p not in used:
            r = runs.setdefault(os.path.basename(p), Run(folder, os.path.basename(p)))
            r.files.setdefault("eeout", []).append(p)
    # decks without outputs are runs too (geometry only)
    for p in decks:
        if not any(r.files.get("input") == p for r in runs.values()):
            r = Run(folder, os.path.basename(p), {"input": p})
            with open(p, "r", errors="replace") as fh:
                r.title = deck_title(fh.read(20000))
            runs[f"deck:{p}"] = r

    def rank(r: Run):
        mine = 0 if (os.path.isfile(path) and path in _all_paths(r)) else 1
        has = -sum(bool(r.files.get(k)) for k in ("mctal", "runtape", "eeout", "outp", "ptrac"))
        newest = -max((os.path.getmtime(p) for p in _all_paths(r)), default=0)
        return (mine, has, newest)
    return sorted(runs.values(), key=rank)


def _all_paths(r: Run) -> List[str]:
    out = []
    for v in r.files.values():
        out += v if isinstance(v, list) else [v]
    return out


def pick(runs: list, key) -> Optional[dict]:
    """The run of ``key`` in the Outputs tab's list of runs (dicts with a "key"), or the
    first one when ``key`` isn't there; None for no runs."""
    if not runs:
        return None
    return next((d for d in runs if d["key"] == key), runs[0])


def describe(r: Run) -> List[Tuple[str, str, str]]:
    """[(role label, file name, detail)] for the run summary."""
    out = []
    for role in ("input", "outp", "mctal", "runtape", "eeout", "ptrac", "meshtal"):
        v = r.files.get(role)
        for p in (v if isinstance(v, list) else [v] if v else []):
            detail = ""
            try:
                if role == "mctal":
                    with open(p, "r", errors="replace") as fh:
                        head = fh.readline().split()
                    detail = f"nps {int(head[-2]):,}" if len(head) >= 3 else ""
                elif role == "runtape":
                    import h5py
                    with h5py.File(p, "r") as f:
                        g = f.get("results/mesh_tally")
                        n = len(g.keys()) if g is not None else 0
                    detail = f"{n} FMESH" if n else "no FMESH results (out=xdmf?)"
                elif role == "meshtal":
                    with open(p, "r", errors="replace") as fh:
                        n = sum(1 for ln in fh if ln.lstrip().startswith("Mesh Tally Number"))
                    detail = f"{n} FMESH"
            except Exception:                                # noqa: BLE001
                pass
            out.append((ROLE_LABELS[role], os.path.basename(p), detail))
    return out
