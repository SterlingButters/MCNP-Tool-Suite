"""FMESH results from MCNP's text MESHTAL file, as ``h5io.MeshTally`` objects.

    read(path)        {tally id: MeshTally}
    is_meshtal(path)  the file looks like a MESHTAL file

The runtape holds processed mesh results only for ``out=xdmf`` meshes (``h5io``); every
other FMESH output goes to MESHTAL, in the layout set by the FMESH card's OUT keyword
(MCNP 6.3 manual §5.11.2):

  COL (default)   one line per voxel: [Time] [Energy] x y z (or R Z Th) Result Rel Error
  CF              COL plus Volume and Rslt * Vol
  IJ / IK / JK    per energy (and time) bin and per plane of the third axis, a matrix of
                  results ("X (across) by Y (down)") followed by a matrix of rel. errors

Each tally block starts with ``Mesh Tally Number n``, names its particle ("neutron  mesh
tally.", "This is a photon mesh tally."), and lists the bin boundaries::

    X direction: ...                      (or, cylindrical: the origin / axis / VEC line,
    Y direction: ...                       R direction, Z direction, Theta direction
    Z direction: ...                       (revolutions))
    Energy bin boundaries: ...
    Time bin boundaries: ...              (only with time bins)

Voxels are placed by their centre coordinates, energy / time rows by their upper bound
(``Total`` = the total bin), so the order of the lines and of the leading columns does not
matter. Not read: cell-under-voxel (UKAEA CuV) and source-importance blocks, user-bin
columns other than energy / time (nuclide, cell …): such a tally is skipped with a note.
"""
from __future__ import annotations

import os
import re
from typing import Dict, List, Optional

import numpy as np

from .h5io import MeshTally, PARTICLE_NAMES

FLOAT = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_FLOAT = re.compile(FLOAT)
_TOKEN = re.compile(r"Total|" + FLOAT, re.I)
_HEAD = re.compile(r"^\s*Mesh Tally Number\s+(\d+)", re.M)
_CYL = re.compile(r"origin at\s+(%s)\s+(%s)\s+(%s),?\s*axis in\s+(%s)\s+(%s)\s+(%s)\s+direction"
                  r"(?:,?\s*VEC direction\s+(%s)\s+(%s)\s+(%s))?" % ((FLOAT,) * 9), re.I)
_PARTICLE = re.compile(r"^\s*(?:This is an? )?([a-z][a-z \-]*?)\s+mesh tally\.", re.I | re.M)
_NAME_TO_NUMBER = {v.lower().replace("_", " "): k for k, v in PARTICLE_NAMES.items()}
_NAME_TO_NUMBER.update({"decay photon": 2, "decay neutron": 1, "mu minus": 4,
                        "anti-neutron": 5, "antineutron": 5, "positron": 8})
TOTAL = "total"


def is_meshtal(path) -> bool:
    """A text file with a 'Mesh Tally Number' line near the top."""
    try:
        with open(path, "r", errors="replace") as fh:
            head = fh.read(20000)
    except (OSError, UnicodeError):
        return False
    return "\0" not in head and bool(_HEAD.search(head))


def read(path) -> Dict[int, MeshTally]:
    """The mesh tallies of a MESHTAL text file, by tally number."""
    with open(path, "r", errors="replace") as fh:
        text = fh.read()
    starts = [m.start() for m in _HEAD.finditer(text)]
    if not starts:
        raise ValueError(f"{os.path.basename(path)}: no 'Mesh Tally Number' block — not a "
                         "MESHTAL file")
    out: Dict[int, MeshTally] = {}
    skipped = []
    for a, b in zip(starts, starts[1:] + [len(text)]):
        block = text[a:b]
        tid = int(_HEAD.match(block).group(1))
        try:
            out[tid] = _tally(tid, block)
        except _Skip as why:
            skipped.append(f"FMESH {tid}: {why}")
    if not out:
        raise ValueError(f"{os.path.basename(path)}: no mesh tally could be read"
                         + (" (" + "; ".join(skipped) + ")" if skipped else ""))
    if skipped:
        next(iter(out.values())).notes.extend(skipped)
    return out


class _Skip(ValueError):
    pass


# =============================================================================== one tally
def _floats(s: str) -> List[float]:
    return [float(x) for x in _FLOAT.findall(s)]


def _bounds(lines, key) -> Optional[np.ndarray]:
    """Values after '<key>:' on the bin-boundaries line (may wrap onto lines that hold
    numbers only)."""
    pat = re.compile(r"^\s*" + key + r"[^:]*:(.*)$", re.I)
    for n, ln in enumerate(lines):
        m = pat.match(ln)
        if m:
            vals = _floats(m.group(1))
            for nxt in lines[n + 1:]:
                if nxt.strip() and re.fullmatch(r"[\s0-9eE.+\-]+", nxt):
                    vals += _floats(nxt)
                else:
                    break
            return np.asarray(vals, float)
    return None


def _particle(block: str) -> int:
    m = _PARTICLE.search(block)
    if not m:
        return 0
    name = re.sub(r"\s+", " ", m.group(1).strip().lower())
    if name in _NAME_TO_NUMBER:
        return _NAME_TO_NUMBER[name]
    for k, v in _NAME_TO_NUMBER.items():                 # "cell-under-voxel neutron" …
        if name.endswith(k):
            return v
    return 0


def _tally(tid: int, block: str) -> MeshTally:
    if re.search(r"cell-under-voxel|source importance mesh|INDEX\s+X\s+Y\s+Z", block, re.I):
        raise _Skip("cell-under-voxel / source-importance layout is not read")
    lines = block.splitlines()
    notes: List[str] = []
    cyl = _CYL.search(block)
    if cyl:
        v = [float(x) if x is not None else None for x in cyl.groups()]
        origin, axis = np.array(v[0:3]), np.array(v[3:6])
        vec = np.array(v[6:9]) if v[6] is not None else _perpendicular(axis)
        if v[6] is None:
            notes.append("no VEC on the cylinder line (MCNP 6.1 MESHTAL): θ = 0 direction "
                         "assumed")
        ei, ej, ek = (_bounds(lines, r"R direction"), _bounds(lines, r"Z direction"),
                      _bounds(lines, r"Theta direction"))
        geometry = "cyl"
    else:
        ei, ej, ek = (_bounds(lines, r"X direction"), _bounds(lines, r"Y direction"),
                      _bounds(lines, r"Z direction"))
        origin, axis, vec = np.zeros(3), np.array([0.0, 0, 1]), np.array([1.0, 0, 0])
        geometry = "xyz"
    if any(e is None or e.size < 2 for e in (ei, ej, ek)):
        raise _Skip("bin boundaries not found")
    energy = _bounds(lines, r"Energy bin boundaries")
    if energy is None or energy.size < 2:
        energy = np.array([0.0, np.inf])
    time = _bounds(lines, r"(?:Time bin boundaries|Decay times)")
    if time is None or time.size < 1:
        time = np.array([-np.inf, np.inf])
    elif _bounds(lines, r"Time bin boundaries") is None:          # D1S 'Decay times': values
        time = np.concatenate([[-np.inf], time])
    ne, nt = energy.size - 1, time.size - 1
    e_total, t_total = ne > 1, nt > 1
    shape = (nt + t_total, ne + e_total, ei.size - 1, ej.size - 1, ek.size - 1)
    mean = np.full(shape, np.nan)
    err = np.full(shape, np.nan)
    if re.search(r"Tally Results:\s+\w+ \(across\)", block):
        _matrix(block, (ei, ej, ek), energy, time, mean, err, geometry)
        layout = "matrix"
    else:
        _columns(lines, (ei, ej, ek), energy, time, mean, err)
        layout = "column"
    missing = int(np.isnan(mean).sum())
    if missing == mean.size:
        raise _Skip("no result lines")
    if missing:
        notes.append(f"{missing} of {mean.size} values not in the file (set to 0)")
        err[np.isnan(mean)] = 0.0
        mean[np.isnan(mean)] = 0.0
    m = re.search(r"^\s{4,}(\S.*?)\s*$", block.splitlines()[1]) if len(lines) > 1 else None
    title = m.group(1) if m and "mesh tally" not in m.group(1).lower() else ""
    mt = MeshTally(id=tid, geometry=geometry, particle=_particle(block), quantity="",
                   tally_type=title or "flux", edges=(ei, ej, ek), energy=energy, time=time,
                   energy_total=e_total, time_total=t_total, mean=mean, rel_err=err,
                   origin=origin, axis=axis / (np.linalg.norm(axis) or 1.0),
                   vector=vec / (np.linalg.norm(vec) or 1.0),
                   attrs={"source": "meshtal", "layout": layout}, notes=notes)
    return mt


def _perpendicular(axis):
    a = np.asarray(axis, float)
    t = np.array([1.0, 0, 0]) if abs(a[0]) < 0.9 else np.array([0.0, 1, 0])
    v = t - a * (t @ a) / (a @ a)
    return v / np.linalg.norm(v)


def _index(edges, value):
    """Bin of a centre coordinate (tolerant to the printed rounding)."""
    i = int(np.searchsorted(edges, value, side="right")) - 1
    return min(max(i, 0), edges.size - 2)


def _group(edges, token, has_total):
    """Energy / time bin from its printed upper bound, or the total bin."""
    if token.lower() == TOTAL:
        return edges.size - 1 if has_total else 0
    v = float(token)
    k = int(np.argmin(np.abs(np.log(np.abs(edges[1:]) + 1e-300) - np.log(abs(v) + 1e-300))
                     if v > 0 else np.abs(edges[1:] - v)))
    return k


# ----------------------------------------------------------------------------- COL / CF
def _columns(lines, E, energy, time, mean, err):
    hdr = next((n for n, ln in enumerate(lines) if re.search(r"\bResult\b", ln)
                and re.search(r"Rel\s*Error", ln)), None)
    if hdr is None:
        raise _Skip("no result table header")
    names = re.sub(r"Rel\s+Error", "RelError", re.sub(r"Rslt \* Vol", "RsltVol",
                                                       lines[hdr])).split()
    lead = names[:names.index("Result") - 3]                     # before the 3 coordinates
    for c in lead:
        if c not in ("Energy", "Time"):
            raise _Skip(f"user-bin column '{c}' is not read")
    i_res = names.index("Result")
    ne, nt = energy.size - 1, time.size - 1
    e_tot, t_tot = mean.shape[1] > ne, mean.shape[0] > nt
    nl = len(lead)
    for ln in lines[hdr + 1:]:
        # by number pattern, not whitespace: fixed-width Fortran runs a negative value
        # into the column before it ("12.500-1.57688E-11")
        tok = _TOKEN.findall(ln)
        if len(tok) < i_res + 2:
            continue
        try:
            e = t = 0
            for c, s in zip(lead, tok[:nl]):
                if c == "Energy":
                    e = _group(energy, s, e_tot)
                else:
                    t = _group(time, s, t_tot)
            x, y, z = (float(s) for s in tok[nl:nl + 3])
            v, r = float(tok[i_res]), float(tok[i_res + 1])
        except ValueError:
            continue
        i, j, k = _index(E[0], x), _index(E[1], y), _index(E[2], z)
        mean[t, e, i, j, k] = v
        err[t, e, i, j, k] = r


# ----------------------------------------------------------------------------- IJ / IK / JK
_AXES = {"X": 0, "Y": 1, "Z": 2, "R": 0, "Th": 2, "Theta": 2}


def _matrix(block, E, energy, time, mean, err, geometry):
    e_tot, t_tot = mean.shape[1] > energy.size - 1, mean.shape[0] > time.size - 1
    e = t = 0
    plane = None                               # (axis index, bin)
    lines = block.splitlines()
    n = 0
    while n < len(lines):
        ln = lines[n]
        s = ln.strip()
        if s.startswith("Total Energy Bin"):
            e = mean.shape[1] - 1
        elif s.startswith("Energy Bin:"):
            vals = _floats(s)
            e = _group(energy, repr(vals[-1]), e_tot) if vals else 0
        elif s.startswith("Total Time Bin"):
            t = mean.shape[0] - 1
        elif s.startswith("Time Bin:"):
            vals = _floats(s)
            t = _group(time, repr(vals[-1]), t_tot) if vals else 0
        else:
            m = re.match(r"(X|Y|Z|R|Th|Theta) bin:\s*(%s)\s*-\s*(%s)" % (FLOAT, FLOAT), s)
            if m:
                ax = _ax(m.group(1), geometry)
                lo, hi = float(m.group(2)), float(m.group(3))
                plane = (ax, _index(E[ax], 0.5 * (lo + hi)))
            m = re.match(r"Tally Results:\s+(\w+) \(across\) by (\w+) \(down\)", s)
            if m and plane is not None:
                across, down = _ax(m.group(1), geometry), _ax(m.group(2), geometry)
                vals, n = _grid(lines, n + 1)
                n_err = next((q for q in range(n, len(lines))
                              if lines[q].strip().startswith("Relative Errors")), None)
                errs, n = _grid(lines, n_err + 1) if n_err is not None else (None, n)
                _place(mean, err, t, e, plane, across, down, vals, errs)
                continue
        n += 1


def _ax(name, geometry):
    if geometry == "cyl":
        return {"R": 0, "Z": 1, "Th": 2, "Theta": 2}[name]
    return {"X": 0, "Y": 1, "Z": 2}[name]


def _grid(lines, n):
    """Rows under a matrix header: the across-centres line, then 'down-centre values…'.
    Returns (rows of values, next line index)."""
    while n < len(lines) and not lines[n].strip():
        n += 1
    n += 1                                                       # across centres
    rows = []
    while n < len(lines) and lines[n].strip() and _FLOAT.match(lines[n].strip()):
        rows.append(_floats(lines[n])[1:])
        n += 1
    return rows, n


def _place(mean, err, t, e, plane, across, down, vals, errs):
    ax, b = plane
    for r, row in enumerate(vals):
        for c, v in enumerate(row):
            idx = [0, 0, 0]
            idx[ax], idx[across], idx[down] = b, c, r
            try:
                mean[(t, e, *idx)] = v
                if errs is not None and r < len(errs) and c < len(errs[r]):
                    err[(t, e, *idx)] = errs[r][c]
            except IndexError:
                continue
