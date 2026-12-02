"""Read ACE tables (ASCII, "type 1"): the continuous-energy data MCNP itself uses.

``read(path, name=None, line=None)`` returns the table called ``name`` (or the one that
starts at 1-based ``line``, as an xsdir address gives it; or the first one in the file).
``xss`` is padded by one so that the manual's 1-based pointers index it directly:
``t.xss[t.jxs[1]]`` is the first energy.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Dict, Optional

import numpy as np


@dataclass
class AceTable:
    """An ACE table read: header, NXS / JXS / XSS."""
    name: str
    awr: float
    temperature: float              # MeV
    nxs: np.ndarray                 # (17,) 1-based
    jxs: np.ndarray                 # (33,) 1-based
    xss: np.ndarray                 # 1-based

    @property
    def kind(self) -> str:
        """Last letter of the table name: c continuous neutron, p photoatomic, ..."""
        return self.name.strip()[-1].lower()

    def block(self, start: int, n: int) -> np.ndarray:
        return self.xss[int(start):int(start) + int(n)]


def _header(lines, i):
    """(name, awr, temperature, index of the first IZAW line) for a table starting at
    line index i, either header style."""
    first = lines[i].split()
    if re.fullmatch(r"\d+\.\d+\.\d+", first[0]):                 # 2.0.x header
        name = first[1]
        second = lines[i + 1].split()
        awr, temp, ncom = float(second[0]), float(second[1]), int(second[3])
        return name, awr, temp, i + 2 + ncom
    return first[0], float(first[1]), float(first[2]), i + 2


def read(path: str, name: Optional[str] = None, line: Optional[int] = None) -> AceTable:
    """An ACE table from a file (the one named ``name``, or at ``line``)."""
    path = os.path.expanduser(path)
    with open(path, "r", errors="replace") as fh:
        lines = fh.read().split("\n")
    i = 0 if line is None else int(line) - 1
    want = None if name is None else name.strip().lower()
    while True:
        if i >= len(lines) or not lines[i].strip():
            raise ValueError(f"no table {name!r} in {path}")
        nm, awr, temp, j = _header(lines, i)
        ints = " ".join(lines[j + 4:j + 10]).split()
        nxs = np.array([0] + [int(v) for v in ints[:16]])
        jxs = np.array([0] + [int(v) for v in ints[16:48]])
        n = nxs[1]
        nl = (n + 3) // 4
        if want is None or nm.lower() == want or line is not None:
            data = np.array(" ".join(lines[j + 10:j + 10 + nl]).split(), float)
            if data.size < n:
                raise ValueError(f"{path}: table {nm} is cut short")
            return AceTable(nm, awr, temp, nxs, jxs, np.concatenate([[0.0], data[:n]]))
        i = j + 10 + nl


def read_xsdir(path: str) -> Dict[str, dict]:
    """table name -> {awr, file (absolute), line (type-1 address), temperature}. Follows
    the ``datapath`` line if there is one, else paths are taken relative to the xsdir."""
    path = os.path.expanduser(path)
    base = os.path.dirname(os.path.abspath(path))
    out: Dict[str, dict] = {}
    with open(path, "r", errors="replace") as fh:
        text = fh.read()
    m = re.search(r"(?im)^\s*datapath\s*=?\s*(\S+)", text)
    if m and os.path.isdir(os.path.expanduser(m.group(1))):
        base = os.path.expanduser(m.group(1))
    body = text[re.search(r"(?im)^\s*directory\s*$", text).end():] \
        if re.search(r"(?im)^\s*directory\s*$", text) else text
    entry = ""
    for ln in body.splitlines():
        entry += " " + ln.rstrip()
        if entry.rstrip().endswith("+"):                          # continued
            entry = entry.rstrip()[:-1]
            continue
        t = entry.split()
        entry = ""
        if len(t) >= 7 and "." in t[0]:
            try:
                out[t[0].lower()] = dict(awr=float(t[1]), file=os.path.join(base, t[2]),
                                         type=int(t[4]), line=int(t[5]),
                                         temperature=float(t[9]) if len(t) > 9 else 0.0)
            except ValueError:
                continue
    return out
