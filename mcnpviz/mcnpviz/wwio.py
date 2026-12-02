"""Mesh-based weight-window files: WWINP, WWOUT, WWONE (MCNP 6.3.2 manual, Appendix A).

ASCII, three blocks:
  1  if iv ni nr probid                 (4i10, 20x, a19)
     nt(1..ni)                          only if iv = 2 (time-dependent windows)
     ne(1..ni)
     nfx nfy nfz x0 y0 z0
     ncx ncy ncz nwg                    nr = 10 (rectangular)
     ncx ncy ncz x1 y1 z1 / x2 y2 z2 nwg   nr = 16 (cylindrical, spherical)
  2  x0 (sx px qx, i = 1..ncx)          coarse meshes: fine count, upper bound, ratio (1)
     y0 (...), z0 (...)
  3  per particle i with ne(i) > 0:
     t(i, 1..nt)                        only if nt(i) > 1
     e(i, 1..ne)                        upper energy bounds (MeV)
     w(i, cell, e, t)                   cells fastest, then energies, then times

Cells are numbered i + (j−1)·I + (k−1)·I·J (A.1). Geometry nwg: 1 = (x, y, z) with
corner (x0, y0, z0); 2 = (r, z, θ) from the bottom centre (x0, y0, z0) with axis to
(x1, y1, z1) and θ = 0 toward (x2, y2, z2), θ in revolutions; 3 = (r, φ, θ) spherical.
A lower bound of 0 means no window there; negative values are read as given.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, List

import numpy as np

# MCNP particle numbers (Table 4.3), for labels
PARTICLES = {1: "n", 2: "p", 3: "e", 4: "|", 5: "q", 6: "u", 7: "v", 8: "f", 9: "h",
             10: "l", 11: "+", 12: "-", 13: "x", 14: "y", 15: "o", 16: "!", 17: "<", 18: ">",
             19: "g", 20: "/", 21: "z", 22: "k", 23: "%", 24: "^", 25: "b", 26: "_", 27: "~",
             28: "c", 29: "w", 30: "@", 31: "d", 32: "t", 33: "s", 34: "a", 35: "*", 36: "?",
             37: "#"}
GEOMETRY = {1: "xyz", 2: "cyl", 3: "sph"}


@dataclass
class WWParticle:
    """One particle's weight windows: energy and time bounds and the lower bounds per mesh
    cell."""
    number: int
    energies: np.ndarray            # upper bounds (MeV), (ne,)
    times: np.ndarray               # upper bounds (shakes), (nt,) — empty if one group
    bounds: np.ndarray              # (nt, ne, cells) in mcnpviz voxel order (k fastest)

    @property
    def symbol(self):
        return PARTICLES.get(self.number, str(self.number))


@dataclass
class WWMesh:
    """A weight-window file: its mesh (xyz, cylindrical or spherical) and windows per particle."""
    path: str
    probid: str
    geometry: str                   # xyz | cyl | sph
    edges: tuple                    # fine-mesh edges along i, j, k (absolute for xyz)
    origin: np.ndarray
    axis: np.ndarray
    vector: np.ndarray
    particles: Dict[int, WWParticle] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    @property
    def shape(self):
        return tuple(e.size - 1 for e in self.edges)


_FORTRAN_EXP = re.compile(r"(?<=[0-9.])([+-]\d{2,3})$")


def _num(tok: str) -> float:
    try:
        return float(tok)
    except ValueError:
        return float(_FORTRAN_EXP.sub(r"E\1", tok))      # 1.0-105 -> 1.0E-105


def is_ww(path) -> bool:
    """Header looks like '  1  1  N  10|16  probid'."""
    try:
        with open(path, "r", errors="replace") as fh:
            first = fh.readline()
    except OSError:
        return False
    toks = first.split()
    return (len(toks) >= 4 and all(t.lstrip("-").isdigit() for t in toks[:4])
            and toks[0] == "1" and toks[1] in ("1", "2") and toks[3] in ("10", "16"))


def _edges(start, triples):
    """x0 + (s, p, q) per coarse mesh -> fine edges."""
    out = [start]
    lo = start
    for s, p, _q in triples:
        n = max(int(round(s)), 1)
        out += list(np.linspace(lo, p, n + 1)[1:])
        lo = p
    return np.asarray(out, float)


def read(path) -> WWMesh:
    """A WWINP / WWOUT / WWONE file."""
    with open(path, "r", errors="replace") as fh:
        lines = fh.read().splitlines()
    if not lines:
        raise ValueError(f"{path}: empty file")
    head = lines[0].split()
    if len(head) < 4:
        raise ValueError(f"{os.path.basename(path)}: not a mesh-based weight-window file")
    iv, ni, nr = int(head[1]), int(head[2]), int(head[3])
    probid = lines[0][60:].strip() if len(lines[0]) > 60 else " ".join(head[4:])
    if nr not in (10, 16):
        raise ValueError(f"{os.path.basename(path)}: nr = {nr}; only mesh-based files "
                         "(nr = 10 or 16) can be drawn — cell-based windows have no mesh")
    pos = 1

    def ints(count):
        nonlocal pos
        vals = []
        while len(vals) < count:
            vals += [int(_num(t)) for t in lines[pos].split()]
            pos += 1
        return vals[:count]

    nt = ints(ni) if iv == 2 else [1] * ni
    ne = ints(ni)
    toks = [t for ln in lines[pos:] for t in ln.split()]
    it = iter(toks)

    def nxt(k=1):
        v = [_num(next(it)) for _ in range(k)]
        return v if k > 1 else v[0]

    nfx, nfy, nfz, x0, y0, z0 = nxt(6)
    if nr == 10:
        ncx, ncy, ncz, nwg = nxt(4)
        p1 = p2 = None
    else:
        ncx, ncy, ncz, x1, y1, z1 = nxt(6)
        x2, y2, z2, nwg = nxt(4)
        p1, p2 = np.array([x1, y1, z1]), np.array([x2, y2, z2])
    geo = GEOMETRY.get(int(nwg), "xyz")
    E = []
    for nc in (ncx, ncy, ncz):
        start = nxt()
        trip = [tuple(nxt(3)) for _ in range(int(nc))]
        E.append(_edges(start, trip))
    origin = np.array([x0, y0, z0], float)
    shape = tuple(e.size - 1 for e in E)
    notes = []
    if shape != (int(nfx), int(nfy), int(nfz)):
        notes.append(f"fine-mesh counts {shape} differ from the header "
                     f"({int(nfx)}, {int(nfy)}, {int(nfz)})")
    if geo == "cyl":
        axis = p1 - origin
        vector = p2 - origin
    else:
        axis, vector = np.array([0.0, 0, 1]), np.array([1.0, 0, 0])
    mesh = WWMesh(path=path, probid=probid, geometry=geo, edges=tuple(E), origin=origin,
                  axis=axis, vector=vector, notes=notes)
    ncell = int(np.prod(shape))
    for i in range(ni):
        if ne[i] <= 0:
            continue
        times = np.asarray(nxt(nt[i]) if nt[i] > 1 else [], float).reshape(-1)
        energies = np.asarray([nxt() for _ in range(ne[i])], float)
        w = np.asarray([nxt() for _ in range(ncell * ne[i] * nt[i])], float)
        # file order: cells (i fastest), energies, times -> (t, e, k, j, i)
        w = w.reshape(nt[i], ne[i], shape[2], shape[1], shape[0])
        bounds = w.transpose(0, 1, 4, 3, 2).reshape(nt[i], ne[i], ncell)   # (i, j, k) order
        mesh.particles[i + 1] = WWParticle(i + 1, energies, times, bounds)
    if not mesh.particles:
        mesh.notes.append("no particle has weight windows in this file")
    return mesh


def coarse_runs(edges, rtol=1e-9):
    """Fine edges -> [(fine count, coarse upper bound)]: consecutive intervals of equal
    width share one coarse mesh (what ``_edges`` rebuilds with linspace)."""
    e = np.asarray(edges, float)
    w = np.diff(e)
    out = []
    i = 0
    while i < w.size:
        j = i + 1
        while j < w.size and abs(w[j] - w[i]) <= rtol * max(abs(w[i]), abs(e[-1] - e[0]), 1e-30):
            j += 1
        out.append((j - i, float(e[j])))
        i = j
    return out


def write(mesh: WWMesh, path, coarse=None) -> None:
    """Write a WWMesh in the Appendix A layout. Runs of equal-width fine intervals are
    written as one coarse mesh each (block 2: x0, then fine count, coarse bound, ratio 1
    per coarse mesh)."""
    nr = 10 if mesh.geometry == "xyz" else 16
    nwg = {"xyz": 1, "cyl": 2, "sph": 3}[mesh.geometry]
    ni = max(mesh.particles) if mesh.particles else 1
    iv = 2 if any(p.bounds.shape[0] > 1 for p in mesh.particles.values()) else 1

    def g(vals):
        vals = list(vals)
        return "\n".join("".join(f"{v:13.5E}" for v in vals[i:i + 6])
                         for i in range(0, len(vals), 6))

    def ints(vals):
        vals = list(vals)
        return "\n".join("".join(f"{v:10d}" for v in vals[i:i + 7]) for i in range(0, len(vals), 7))

    out = [f"{1:10d}{iv:10d}{ni:10d}{nr:10d}{'':20s}{mesh.probid[:19]}"]
    nts = [mesh.particles[i].bounds.shape[0] if i in mesh.particles else 0 for i in range(1, ni + 1)]
    nes = [mesh.particles[i].energies.size if i in mesh.particles else 0 for i in range(1, ni + 1)]
    if iv == 2:
        out.append(ints(nts))
    out.append(ints(nes))
    shape = mesh.shape
    E = mesh.edges
    runs = [coarse_runs(e) for e in E]
    nc = [len(r) for r in runs]
    if nr == 10:
        out.append(g([*shape, *mesh.origin]))
        out.append(g([nc[0], nc[1], nc[2], nwg]))
    else:
        p1, p2 = mesh.origin + mesh.axis, mesh.origin + mesh.vector
        out.append(g([*shape, *mesh.origin]))
        out.append(g([nc[0], nc[1], nc[2], *p1]))
        out.append(g([*p2, nwg]))
    for e, r in zip(E, runs):
        out.append(g([e[0]] + [v for n, b in r for v in (n, b, 1)]))
    for i in range(1, ni + 1):
        p = mesh.particles.get(i)
        if p is None:
            continue
        nt = p.bounds.shape[0]
        if nt > 1:
            out.append(g(p.times))
        out.append(g(p.energies))
        w = p.bounds.reshape(nt, p.energies.size, *shape).transpose(0, 1, 4, 3, 2)
        out.append(g(w.ravel()))
    with open(path, "w") as fh:
        fh.write("\n".join(out) + "\n")
