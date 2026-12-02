"""MCTAL reader (MCNP 6.3 manual §6.3.4; LANL MCNPTools' ``Mctal.cpp`` as the reference
for what real files look like).

    m = read("runm")                    # path, or the file's text
    m.nps, m.title, m.tally_ids         # header
    t = m.tallies[4]
    t.axes["e"].bounds()                # (lower, upper) of the energy bins (no total)
    v, err = t.line("e")                # values / rel. errors along e; other axes at
                                        # their TFC bin (MCNP's own choice, usually totals)
    v, err = t.line("e", at={"f": 1})   # ... for the second cell / surface
    t.tfc()                             # (n, 4): nps, mean, rel. error, FOM
    m.kcode.final()                     # last-cycle averages, if KCODE

What a MCTAL file holds (per tally): the particle(s); FC comment lines; eight bin axes in
the order f d u s m c e t (cell / surface / detector, total-vs-direct or flagged, user,
segment, multiplier, cosine — ``r`` for radiography — energy, time); a vals block of
value / relative-error pairs with t fastest and f slowest (the 9-D Fortran array
(2, NT, NE, ..., NF)); the tally-fluctuation-chart bins and rows.  An axis line ``et``
means its last bin is a total bin; ``ec`` cumulative bins; ``n = 0`` a single unbounded
bin.  Values are exactly those printed in OUTP (§6.3.4: no further normalisation).
``vals pert n`` blocks hold perturbation results.  TMESH tallies (``tally n -j -type``)
have a voxel list on their f axis.  Fortran's 3-digit exponents without ``E``
(``2.14182-103``) are read too.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

AXES = ("f", "d", "u", "s", "m", "c", "e", "t")
AXIS_NAMES = {"f": "cell / surface / detector", "d": "total / direct or flagged",
              "u": "user", "s": "segment", "m": "multiplier", "c": "cosine",
              "r": "radiograph", "e": "energy", "t": "time"}
AXIS_UNITS = {"e": "MeV", "t": "shakes", "c": ""}
KINDS = {1: "surface current", 2: "surface fluence", 4: "cell fluence", 5: "detector fluence",
         6: "energy deposition", 7: "fission energy deposition", 8: "pulse height"}
DETECTORS = {0: "", 1: "point", 2: "ring", 3: "pinhole radiograph (FIP)",
             4: "transmitted image radiograph (FIR)",
             5: "transmitted image radiograph (FIC)"}
MESH_TYPES = {1: "rectangular", 2: "cylindrical", 3: "spherical"}
# manual Table 4.3, in order (the 37-entry particle lists of the tally line)
PARTICLES = ["n", "p", "e", "|", "q", "u", "v", "f", "h", "l", "+", "-", "x", "y", "o", "!",
             "<", ">", "g", "/", "z", "k", "%", "^", "b", "_", "~", "c", "w", "@", "d", "t",
             "s", "a", "*", "?", "#"]
# the tally line's particle code when it is positive (§6.3.4.1.2)
PARTICLE_CODES = {1: ["n"], 2: ["p"], 3: ["n", "p"], 4: ["e"], 5: ["n", "e"], 6: ["p", "e"],
                  7: ["n", "p", "e"]}
KCODE_NAMES = ["keff (collision)", "keff (absorption)", "keff (track length)",
               "prompt removal lifetime (collision)", "prompt removal lifetime (absorption)",
               "avg keff (collision)", "avg keff (collision) std",
               "avg keff (absorption)", "avg keff (absorption) std",
               "avg keff (track length)", "avg keff (track length) std",
               "avg keff (col/abs/trk-len)", "avg keff (col/abs/trk-len) std",
               "avg keff (col/abs/trk-len) by cycles skipped",
               "avg keff (col/abs/trk-len) by cycles skipped std",
               "prompt removal lifetime (col/abs/trk-len)",
               "prompt removal lifetime (col/abs/trk-len) std",
               "histories in cycle", "keff (col/abs/trk-len) FOM"]

_AXIS_LINE = re.compile(r"^(f|d|u|s|m|c|r|e|t)(c|t)?\s+(\d+)(?:\s+(-?\d+))?")
_TALLY_LINE = re.compile(r"^tally\s+(\d+)\s+(-?\d+)\s*(-?\d+)?\s*(-?\d+)?")
_VALS_LINE = re.compile(r"^vals(?:\s+pert\s+(\d+))?")
_TFC_LINE = re.compile(r"^tfc\s+(\d+)((?:\s+\d+){8})")
_NO_E = re.compile(r"(\d)([+-])")                       # 2.14182-103 -> 2.14182e-103


def _num(s: str) -> float:
    try:
        return float(s)
    except ValueError:
        return float(_NO_E.sub(r"\1e\2", s.replace("D", "E").replace("d", "e")))


def _nums(tokens: Sequence[str]) -> np.ndarray:
    try:
        return np.array(tokens, float)
    except ValueError:
        return np.array([_num(t) for t in tokens], float)


# ============================================================================= model
@dataclass
class Axis:
    key: str                      # f d u s m c e t   ("c" also for a radiograph's "r")
    n: int                        # bins in the value array (>= 1)
    kind: str = ""                # "" | "t" (last bin is the total) | "c" (cumulative)
    listed: np.ndarray = field(default_factory=lambda: np.zeros(0))
    letter: str = ""              # the letter in the file ("r" for radiographs)
    flag: int = 0                 # the optional integer after n (c, e, t lines)

    @property
    def name(self) -> str:
        return AXIS_NAMES.get(self.letter or self.key, self.key)

    @property
    def has_total(self) -> bool:
        return self.kind == "t"

    @property
    def n_regular(self) -> int:
        """Bins that are not the total."""
        return self.n - (1 if self.has_total else 0)

    def bounds(self) -> Tuple[np.ndarray, np.ndarray]:
        """(lower, upper) edges of the regular bins of a c / e / t axis.  The file lists
        upper bounds; the first bin starts at -1 (cosine), 0 (energy) or -inf (time) as in
        MCNP, unless the list's first entry is itself a lower bound (one more bound than
        bins)."""
        up = np.asarray(self.listed, float)
        nr = self.n_regular
        if up.size == nr + 1:                       # first entry is the lower bound
            return up[:-1], up[1:]
        up = up[:nr]
        first = {"c": -1.0, "e": 0.0, "t": -np.inf}.get(self.key, np.nan)
        lo = np.concatenate([[first], up[:-1]]) if up.size else up
        return lo, up

    def labels(self) -> List[str]:
        """One label per bin of the value array."""
        out = []
        if self.key in ("c", "e", "t") and self.listed.size:
            lo, up = self.bounds()
            unit = AXIS_UNITS.get(self.key, "")
            for a, b in zip(lo, up):
                out.append(f"{fmt(a)} – {fmt(b)}{' ' + unit if unit else ''}")
        elif self.listed.size:
            out = [fmt(v) if self.key != "f" else (str(int(v)) if v else "union")
                   for v in self.listed[:self.n_regular]]
        while len(out) < self.n_regular:
            out.append(str(len(out) + 1))
        if self.has_total:
            out.append("total")
        return out[:self.n]


def fmt(v: float) -> str:
    """A tally value as text (∞ / −∞ for infinite ones)."""
    if not np.isfinite(v):
        return "−∞" if v < 0 else "∞"
    return f"{v:.6g}"


@dataclass
class Tally:
    id: int
    particle_code: int
    particles: List[str]
    detector: int = 0
    modifier: int = 0
    comment: List[str] = field(default_factory=list)
    axes: Dict[str, Axis] = field(default_factory=dict)
    _vals: Dict[int, np.ndarray] = field(default_factory=dict)     # pert -> (..8.., 2)
    _tfc_bins: Dict[int, Tuple[int, ...]] = field(default_factory=dict)
    _tfc: Dict[int, np.ndarray] = field(default_factory=dict)
    mesh: Optional[dict] = None                                    # TMESH only

    # -------------------------------------------------------------- what it is
    @property
    def kind(self) -> str:
        if self.mesh is not None:
            return f"TMESH ({self.mesh.get('type', '?')})"
        k = KINDS.get(self.id % 10, "?")
        if self.detector and self.id % 10 == 5:
            k = DETECTORS.get(self.detector, k) or k
        return k

    @property
    def name(self) -> str:
        star = "*" if self.modifier == 1 else ("+" if self.modifier == 2 else "")
        parts = ",".join(self.particles)
        return f"{star}F{self.id}" + (f":{parts}" if parts else "")

    @property
    def perturbations(self) -> List[int]:
        return sorted(self._vals)

    @property
    def shape(self) -> Tuple[int, ...]:
        return tuple(self.axes[k].n for k in AXES)

    # -------------------------------------------------------------- data
    def values(self, pert: int = 0) -> np.ndarray:
        return self._vals[pert][..., 0]

    def errors(self, pert: int = 0) -> np.ndarray:
        return self._vals[pert][..., 1]

    def tfc_bins(self, pert: int = 0) -> Dict[str, int]:
        """MCNP's TFC bin on each axis (0-based)."""
        b = self._tfc_bins.get(pert)
        if b is None:                                 # no TFC: last bin (the total if any)
            return {k: self.axes[k].n - 1 for k in AXES}
        return {k: min(max(int(i), 0), self.axes[k].n - 1) for k, i in zip(AXES, b)}

    def tfc(self, pert: int = 0) -> np.ndarray:
        return self._tfc.get(pert, np.zeros((0, 4)))

    def index(self, at: Optional[Dict[str, int]] = None, pert: int = 0) -> List[int]:
        idx = self.tfc_bins(pert)
        for k, i in (at or {}).items():
            n = self.axes[k].n
            idx[k] = int(i) % n if i is not None and i < 0 else min(int(i or 0), n - 1)
        return [idx[k] for k in AXES]

    def value(self, at: Optional[Dict[str, int]] = None, pert: int = 0) -> Tuple[float, float]:
        i = tuple(self.index(at, pert))
        return float(self.values(pert)[i]), float(self.errors(pert)[i])

    def line(self, axis: str, at: Optional[Dict[str, int]] = None, pert: int = 0,
             with_total: bool = False) -> Tuple[np.ndarray, np.ndarray]:
        """Values and relative errors along one axis (its total bin left out unless
        ``with_total``); the other axes at ``at`` or else their TFC bin."""
        idx = self.index(at, pert)
        a = AXES.index(axis)
        sl = list(idx)
        sl[a] = slice(None)
        v, e = self.values(pert)[tuple(sl)], self.errors(pert)[tuple(sl)]
        if not with_total and self.axes[axis].has_total:
            v, e = v[:-1], e[:-1]
        return np.asarray(v, float), np.asarray(e, float)

    def varying(self) -> List[str]:
        """Axes with more than one bin."""
        return [k for k in AXES if self.axes[k].n > 1]

    def summary(self, pert: int = 0) -> str:
        parts = []
        for k in AXES:
            a = self.axes[k]
            if a.n > 1:
                parts.append(f"{a.n_regular}{k}{'+tot' if a.has_total else ''}")
        return " · ".join(parts) or "1 bin"


@dataclass
class Kcode:
    cycles: int
    settle: int
    ndat: int
    data: np.ndarray                                   # (cycles, ndat)

    def column(self, name_or_index: Union[str, int]) -> np.ndarray:
        i = KCODE_NAMES.index(name_or_index) if isinstance(name_or_index, str) else name_or_index
        return self.data[:, i] if i < self.data.shape[1] else np.zeros(0)

    def final(self) -> Dict[str, float]:
        if not self.data.size:
            return {}
        last = self.data[-1]
        return {n: float(last[i]) for i, n in enumerate(KCODE_NAMES[:self.ndat])}


@dataclass
class Mctal:
    code: str
    version: str
    probid: str
    dump: int
    nps: int
    randoms: int
    title: str
    tally_ids: List[int]
    npert: int
    tallies: Dict[int, Tally]
    kcode: Optional[Kcode]
    warnings: List[str]
    path: str = ""


# ============================================================================= reading
def read(src: str) -> Mctal:
    """A MCTAL file: a path, or the text itself."""
    path = ""
    if "\n" not in src and os.path.isfile(src):
        path = src
        with open(src, "r", errors="replace") as fh:
            src = fh.read()
    lines = src.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if len(lines) < 3:
        raise ValueError("not a MCTAL file (too short)")
    head = lines[0].split()
    warnings: List[str] = []
    if len(head) == 3:                                 # older / hand-written: knod nps rnr
        code, ver, probid = "mcnp", "?", ""
        knod, nps, rnr = head
    elif len(head) >= 7:
        code, ver = head[0], head[1]
        probid = " ".join(head[2:-3])
        knod, nps, rnr = head[-3:]
    else:
        raise ValueError("not a MCTAL file: the first line should be "
                         "'code version probid dump nps randoms'")
    try:
        dump, nps_, randoms = int(knod), int(nps), int(rnr)
    except ValueError as e:
        raise ValueError(f"not a MCTAL file: bad header numbers ({e})") from None
    title = lines[1][1:].rstrip() if lines[1].startswith(" ") else lines[1].rstrip()

    i, tally_ids, npert = 2, [], 0
    m = re.match(r"^ntal\s+(\d+)(?:\s+npert\s+(\d+))?", lines[i])
    if m:
        ntal, npert = int(m.group(1)), int(m.group(2) or 0)
        i += 1
        while len(tally_ids) < ntal and i < len(lines):
            tally_ids += [int(x) for x in lines[i].split()]
            i += 1

    tallies: Dict[int, Tally] = {}
    kcode = None
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("tally"):
            t, i = _read_tally(lines, i, warnings)
            tallies[t.id] = t
        elif ln.startswith("kcode"):
            kcode, i = _read_kcode(lines, i)
        else:
            i += 1
    missing = [t for t in tally_ids if t not in tallies]
    if missing:
        warnings.append(f"listed on the ntal line but not in the file: {missing}")
    return Mctal(code, ver, probid, dump, nps_, randoms, title, tally_ids, npert, tallies,
                 kcode, warnings, path)


def _read_tally(lines: List[str], i: int, warnings: List[str]) -> Tuple[Tally, int]:
    m = _TALLY_LINE.match(lines[i])
    if not m:
        raise ValueError(f"line {i + 1}: bad tally line {lines[i]!r}")
    tid, ipt = int(m.group(1)), int(m.group(2))
    j = int(m.group(3) or 0)
    k = int(m.group(4) or 0)
    i += 1
    is_mesh = j < 0                                    # TMESH: tally n -npart -meshtype
    if ipt < 0:                                        # 37 (or 40) 0/1 flags follow
        flags = [int(x) for x in lines[i].split()]
        parts = [PARTICLES[n] for n, f in enumerate(flags[:len(PARTICLES)]) if f]
        i += 1
    else:
        parts = PARTICLE_CODES.get(ipt, [])
    t = Tally(tid, ipt, parts, detector=0 if is_mesh else j, modifier=k)
    if is_mesh:
        t.mesh = {"type": MESH_TYPES.get(-j, str(-j))}
    # FC comment lines (5 blanks), anything up to the first axis line
    while i < len(lines) and not _AXIS_LINE.match(lines[i]) and not lines[i].startswith(
            ("tally", "vals", "kcode")):
        if lines[i].strip():
            t.comment.append(lines[i].strip())
        i += 1
    pert = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith(("tally", "kcode")):
            break
        am = _AXIS_LINE.match(ln)
        vm = _VALS_LINE.match(ln)
        cm = _TFC_LINE.match(ln)
        if vm:
            pert = int(vm.group(1) or 0)
            i = _read_vals(lines, i + 1, t, pert)
        elif cm:
            t._tfc_bins[pert] = tuple(int(x) - 1 for x in cm.group(2).split())
            rows, i = [], i + 1
            while i < len(lines) and lines[i].strip() and not re.match(
                    r"^(tally|kcode|vals|tfc)", lines[i]):
                tok = lines[i].split()
                if len(tok) >= 3:
                    r = [_num(x) for x in tok[:4]] + [0.0] * (4 - len(tok[:4]))
                    rows.append(r)
                i += 1
            t._tfc[pert] = np.array(rows, float).reshape(-1, 4)
        elif am:
            letter, kind, n = am.group(1), am.group(2) or "", int(am.group(3))
            key = "c" if letter == "r" else letter
            extra = [int(x) for x in ln.split()[2:] if re.fullmatch(r"-?\d+", x)]
            i += 1
            data: List[str] = []
            while i < len(lines) and not (_AXIS_LINE.match(lines[i]) or lines[i].startswith(
                    ("vals", "tfc", "tally", "kcode"))):
                data += lines[i].split()
                i += 1
            listed = _nums(data) if data else np.zeros(0)
            if key == "f" and t.mesh is not None:      # f mxgc 0 ng1 ng2 ng3 + CORA/B/C lists
                ng = extra[1:4] if len(extra) >= 4 else []
                t.mesh.update(_mesh_grid(listed, ng))
                listed = np.zeros(0)
            t.axes[key] = Axis(key, max(n, 1), kind, listed, letter,
                               extra[0] if extra and key in "cet" else 0)
        else:
            i += 1
    for kk in AXES:                                    # hand-written files may omit axes
        t.axes.setdefault(kk, Axis(kk, 1))
    if not t._vals:
        warnings.append(f"tally {tid}: no vals block")
        t._vals[0] = np.zeros(t.shape + (2,))
    return t, i


def _mesh_grid(listed: np.ndarray, ng: List[int]) -> dict:
    out: dict = {"n": ng}
    if len(ng) == 3:
        sizes = None
        if listed.size == sum(ng) + 3:
            sizes = [g + 1 for g in ng]                # boundaries
        elif listed.size == sum(ng):
            sizes = list(ng)
        if sizes:
            a, b = sizes[0], sizes[0] + sizes[1]
            out.update(cora=listed[:a], corb=listed[a:b], corc=listed[b:])
    return out


def _read_vals(lines: List[str], i: int, t: Tally, pert: int) -> int:
    for kk in AXES:
        t.axes.setdefault(kk, Axis(kk, 1))
    shape = t.shape
    need = 2 * int(np.prod(shape))
    tok: List[str] = []
    while i < len(lines) and len(tok) < need:
        if re.match(r"^(tfc|tally|kcode|vals)", lines[i]):
            break
        tok += lines[i].split()
        i += 1
    if len(tok) != need:
        raise ValueError(f"tally {t.id}: vals has {len(tok) // 2} value / error pairs, "
                         f"expected {need // 2} ({' × '.join(map(str, shape))})")
    t._vals[pert] = _nums(tok).reshape(shape + (2,))
    return i


def _read_kcode(lines: List[str], i: int) -> Tuple[Kcode, int]:
    m = re.match(r"^kcode\s+(\d+)\s+(\d+)\s+(\d+)", lines[i])
    if not m:
        raise ValueError(f"line {i + 1}: bad kcode line")
    cyc, settle, ndat = int(m.group(1)), int(m.group(2)), int(m.group(3))
    i += 1
    tok: List[str] = []
    while i < len(lines) and len(tok) < cyc * ndat and not lines[i].startswith("tally"):
        tok += lines[i].split()
        i += 1
    data = _nums(tok[:cyc * ndat])
    return Kcode(cyc, settle, ndat, data.reshape(-1, ndat) if ndat else data.reshape(0, 0)), i


def looks_like_mctal(path: str) -> bool:
    """Cheap content check: header line with dump / nps / randoms, then ntal."""
    try:
        with open(path, "r", errors="replace") as fh:
            first = [fh.readline() for _ in range(3)]
    except OSError:
        return False
    head = first[0].split()
    if len(head) not in (3,) and len(head) < 7:
        return False
    if not all(re.fullmatch(r"\d+", x) for x in head[-3:]):
        return False
    return first[2].startswith("ntal") or first[2].startswith("tally") or len(head) == 3


# ============================================================================= plotting helpers
def normalise(t: Tally, axis: str, v: np.ndarray, err: np.ndarray, how: str):
    """Values per bin ("bin"), per unit of the axis ("width", e.g. per MeV), or per unit
    lethargy ("lethargy", energy only).  Bins whose width / lethargy is not finite come
    back as NaN.  Relative errors are unchanged."""
    if how == "bin" or axis not in ("e", "t", "c"):
        return v, err
    lo, up = t.axes[axis].bounds()
    lo, up = lo[:v.size], up[:v.size]
    with np.errstate(divide="ignore", invalid="ignore"):
        if how == "lethargy" and axis == "e":
            w = np.log(up / lo)
        else:
            w = up - lo
        out = np.where(np.isfinite(w) & (w > 0), v / w, np.nan)
    return out, err
