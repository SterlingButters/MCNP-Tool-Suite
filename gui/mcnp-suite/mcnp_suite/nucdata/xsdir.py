"""xsdir reader.

Layout (MCNP data directory):

    [datapath=/path]                       optional
    atomic weight ratios
      ZA AWR  ZA AWR ...                   pairs, any number per line
    directory
      name awr file access type address length [reclen entries temperature ptable]
      a line ending in '+' continues on the next line

Directory fields (LA-UR-25-26264):
  name       ZAID.nnX table identifier
  awr        atomic weight ratio (mass / neutron mass)
  file       path relative to the data path
  access     access route (directory) or 0
  type       1 = ASCII (Type 1), 2 = binary (Type 2)
  address    Type 1: line number where the table starts; Type 2: record number
  length     length of the XSS block
  reclen, entries   0 for Type 1
  temperature       kT in MeV (neutron data)
  ptable     present if URR probability tables exist

Order matters: when MCNP has to choose a table itself, it takes the first
matching entry in the directory.
"""
from __future__ import annotations

import copy
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

K_PER_MEV = 1.0 / 8.617333262e-11          # Boltzmann: kT[MeV] -> T[K]

# Class letter -> particle data class. Two-letter forms are ACE 2.0 names.
CLASSES = {
    "c": "neutron", "nc": "neutron", "d": "neutron (discrete)", "y": "dosimetry",
    "t": "thermal S(a,b)", "nt": "thermal S(a,b)", "p": "photoatomic",
    "u": "photonuclear", "e": "electron", "h": "proton", "o": "deuteron",
    "r": "triton", "s": "helion", "a": "alpha", "m": "multigroup neutron",
    "g": "multigroup photon",
}

from .ident import physics_id, split_table, target_key


@dataclass(frozen=True)
class Table:
    name: str           # as written in xsdir: "1001.80c", "U-238.Lib80x-293.6K.c"
    za: str             # canonical target: ZAID key "1001", or "lwtr" / "h-h2o" for S(a,b)
    lib: str            # library + physics, lower case: "80c", "lib80x-293.6k.c"
    cls: str            # physics identifier: "c"
    awr: float
    filename: str
    access: str
    filetype: int
    address: int
    length: int
    temperature_K: float | None
    ptable: bool
    order: int          # position in the directory (0 = first)
    line: int           # line number in xsdir (1-based) for the explainer

    @property
    def kind(self) -> str:
        return CLASSES.get(self.cls, self.cls)


class Xsdir:
    def __init__(self, text: str, path: str | None = None):
        self.path = path
        self.datapath: str | None = None
        self.awr: dict[str, float] = {}
        self.tables: list[Table] = []
        self.by_name: dict[str, Table] = {}
        self._by_za: dict[tuple[str, str], list[Table]] = {}
        self.warnings: list[str] = []
        self._parse(text)

    # ---------------------------------------------------------------- parse
    def _parse(self, text: str) -> None:
        lines = text.splitlines()
        section = None
        pending, pending_line = "", 0
        for n, raw in enumerate(lines, start=1):
            line = raw.strip()
            low = line.lower()
            if section is None and n == 1 and len(raw) - len(raw.lstrip()) < 5 \
                    and low.startswith("datapath"):             # columns 1-5, first line
                rest = line[len("datapath"):].strip()          # '=' is optional (App. B)
                self.datapath = rest[1:].strip() if rest.startswith("=") else (rest or None)
                continue
            if low.startswith("atomic weight ratios"):
                section = "awr"
                continue
            if section != "dir" and low == "directory":
                section = "dir"
                continue
            if not line or line.startswith("#"):   # (nd_manager's notes: '# Library: …')
                continue
            if section == "awr":
                toks = line.split()
                for za, w in zip(toks[0::2], toks[1::2]):
                    key = target_key(za)                       # any target format (App. B)
                    try:
                        self.awr[str(key) if key is not None else za.lower()] = float(w)
                    except ValueError:
                        self.warnings.append(f"line {n}: bad AWR pair {za} {w}")
            elif section == "dir":
                if not pending:
                    pending_line = n
                if line.endswith("+"):
                    pending += line[:-1] + " "
                    continue
                self._entry(pending + line, pending_line)
                pending = ""
            # anything before the sections (dates, comments) is ignored

    def _entry(self, entry: str, line: int) -> None:
        f = entry.split()
        if len(f) < 7:
            self.warnings.append(f"line {line}: short entry '{entry[:40]}'")
            return
        target, lib = split_table(f[0])
        cls = physics_id(lib)
        if not lib or not cls:
            self.warnings.append(f"line {line}: unrecognised table name {f[0]}")
            return
        key = target_key(target)
        za = str(key) if key is not None else target.lower()
        try:
            temp = float(f[9]) * K_PER_MEV if len(f) > 9 else None
            t = Table(
                name=f[0], za=za, lib=lib.lower(), cls=cls,
                awr=float(f[1]), filename=f[2], access=f[3], filetype=int(f[4]),
                address=int(f[5]), length=int(f[6]), temperature_K=temp,
                ptable=len(f) > 10 and f[10].lower() == "ptable",
                order=len(self.tables), line=line)
        except ValueError as err:
            self.warnings.append(f"line {line}: {err}")
            return
        self.tables.append(t)
        self.by_name.setdefault(f"{t.za}.{t.lib}", t)   # first match wins (manual §2.3.1)
        self._by_za.setdefault((t.za, t.cls), []).append(t)

    def with_tables(self, entries: list[str]) -> "Xsdir":
        """Copy with XS-card entries appended (manual §5.6.9: same fields as xsdir,
        no '+' continuation)."""
        if not entries:
            return self
        other = copy.copy(self)
        other.tables = list(self.tables)
        other.by_name = dict(self.by_name)
        other._by_za = {k: list(v) for k, v in self._by_za.items()}
        other.warnings = list(self.warnings)
        for e in entries:
            other._entry(e, 0)
        return other

    # ---------------------------------------------------------------- query
    def candidates(self, za: str | int, classes: str | tuple[str, ...]) -> list[Table]:
        """All tables for a ZA in the given class letters, in directory order."""
        classes = (classes,) if isinstance(classes, str) else classes
        out = [t for c in classes for t in self._by_za.get((str(za), c), [])]
        return sorted(out, key=lambda t: t.order)

    def file_path(self, t: Table, message_datapath: str | None = None) -> Path:
        """Where the data file is, following the manual's search order (App. B):
        message-block DATAPATH, the xsdir DATAPATH line, the DATAPATH environment
        variable, then the access route. (MCNP also looks in its working directory,
        which the GUI can't know; the xsdir's own folder stands in for it last.)"""
        name = Path(t.filename)
        if name.is_absolute():
            return name
        bases = [message_datapath, self.datapath, os.environ.get("DATAPATH"),
                 t.access if t.access not in ("0", "") else None,
                 str(Path(self.path).parent) if self.path else None]
        found = [Path(b) / name for b in bases if b]
        return next((p for p in found if p.exists()), found[0] if found else name)

    def atomic_weight_ratio(self, za: str | int) -> float | None:
        za = str(za)
        if za in self.awr:
            return self.awr[za]
        t = next((t for t in self.tables if t.za == za), None)
        return t.awr if t else None


# -------------------------------------------------------------------- cache
@lru_cache(maxsize=4)
def _load(path: str, mtime: float) -> Xsdir:
    return Xsdir(Path(path).read_text(errors="replace"), path)


def load(path: str) -> Xsdir:
    """An xsdir file read (cached until the file changes)."""
    p = Path(path).expanduser()
    return _load(str(p), p.stat().st_mtime)


def default_path() -> str:
    """$DATAPATH/xsdir_mcnp6.3 (the 6.3 default name, manual Table 3.4), else older names."""
    dp = os.environ.get("DATAPATH", "")
    for name in ("xsdir_mcnp6.3", "xsdir", "xsdir_mcnp6.2", "xsdir_mcnp6.1"):
        p = Path(dp) / name
        if dp and p.exists():
            return str(p)
    return str(Path(dp) / "xsdir") if dp else ""
