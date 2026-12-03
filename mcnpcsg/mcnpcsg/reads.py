"""READ cards: ``READ FILE=name [NOECHO] [ENCODE] [DECODE=...]`` puts another file's
lines in the deck where the card is, in any block (MCNP 6.3 manual §5.13.?, "READ").

    expand(text, folder=None) -> (text, notes)    the deck with every READ replaced by
                                                  its file (recursively), and what went
                                                  wrong (file not found, a loop …)

``folder`` is where relative names are looked for (the deck's folder); None:
``FOLDER`` (set by an application to the open deck's folder), else the working
directory. A READ whose file can't be read stays a comment, ``c READ … (not read: …)``,
so the rest of the deck still parses.
"""
from __future__ import annotations

import os
import re
from typing import List, Optional, Tuple

FOLDER: Optional[str] = None
MAX_DEPTH = 10

_READ = re.compile(r"(?i)^ {0,4}read(?=\s|$)")
_FILE = re.compile(r"""(?i)\bfile\s*=?\s*("[^"]+"|'[^']+'|\S+)""")


def has_reads(text: str) -> bool:
    return any(_READ.match(ln) for ln in (text or "").splitlines())


def _name(line: str) -> Optional[str]:
    body = line.split("$", 1)[0]
    m = _FILE.search(body[body.lower().index("read") + 4:])
    return m.group(1).strip("\"'") if m else None


def expand(text: str, folder: Optional[str] = None) -> Tuple[str, List[str]]:
    if not has_reads(text):
        return text, []
    folder = folder or FOLDER or os.getcwd()
    notes: List[str] = []
    out = "\n".join(_expand(text.splitlines(), folder, notes, ()))
    return out + ("\n" if text.endswith("\n") else ""), notes


def _expand(lines, folder, notes, seen) -> List[str]:
    out: List[str] = []
    for ln in lines:
        if not _READ.match(ln):
            out.append(ln)
            continue
        name = _name(ln)
        why = None
        path = os.path.normpath(os.path.join(folder, os.path.expanduser(name))) if name else None
        if not name:
            why = "no FILE="
        elif path in seen or len(seen) >= MAX_DEPTH:
            why = "it reads itself" if path in seen else f"more than {MAX_DEPTH} READs deep"
        else:
            try:
                with open(path, errors="replace") as fh:
                    sub = fh.read().replace("\r\n", "\n").split("\n")
            except OSError as e:
                why = f"{e.strerror or e}: {path}"
        if why:
            notes.append(f"READ {name or ''}: not read ({why})")
            out.append("c " + ln.strip() + f"   (not read: {why})")
            continue
        while sub and not sub[-1].strip():
            sub.pop()
        out += _expand(sub, os.path.dirname(path), notes, seen + (path,))
    return out
