"""Sample positions uniformly in a cell: the SDEF position keywords and distributions.

MCNP samples a volume source exactly when it is told the shape (manual §5.8.1, SDEF and
SI/SP, Table 5.15 function -21): a ball or a spherical shell as POS + RAD with
p(r) ∝ r² (SP -21 2), a cylinder or an annulus as POS + AXS + RAD + EXT with p(r) ∝ r
(SP -21 1) and a uniform EXT, a box as uniform X, Y and Z. Any other cell is sampled in
a box around it with CEL rejecting the points outside (efficiency = volume / box volume;
MCNP stops when it falls below EFF, 0.01 by default).

    plan(text, cell) -> Plan                    the shape found and how it is sampled
    write(text, cell) -> new text               the SDEF's position keywords set (POS RAD
                                                EXT AXS X Y Z CEL), the rest kept

The shape is read from the cell's own surfaces: an intersection of surfaces (no unions,
no complements), none with a TR, in the real world (U=0). Recognised: SO / S / SX / SY /
SZ / SPH (ball; with an outer sense on a second concentric sphere, a shell); RCC; CX / CY
/ CZ / C/X / C/Y / C/Z between two planes across their axis (PX / PY / PZ), with a second
coaxial cylinder outside it, an annulus; RPP; six PX / PY / PZ planes (box).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

TAG = "---- position sampling"
KEYS = ("POS", "RAD", "EXT", "AXS", "X", "Y", "Z", "CEL", "CCC")
MIN_EFFICIENCY = 0.01                     # MCNP's EFF default


@dataclass
class Plan:
    cell: int
    shape: str                            # ball, shell, cylinder, annulus, box, cell
    volume: Optional[float]
    keywords: List[Tuple[str, str]] = field(default_factory=list)
    dists: List[Tuple[str, List[str], List[str]]] = field(default_factory=list)
    # (keyword whose value is "Dn", SI tokens, SP tokens), numbered when written
    note: str = ""
    efficiency: Optional[float] = None


def _g(x: float) -> str:
    return f"{x:.6g}"


def _refs(ast) -> Optional[List[Tuple[int, int]]]:
    """[(sense, surface)] when the region is an intersection of half-spaces, else None."""
    if ast is None:
        return None
    if ast[0] == "ref":
        return [(ast[1], ast[2])] if ast[3] is None else None
    if ast[0] == "and":
        out = []
        for a in ast[1]:
            r = _refs(a)
            if r is None:
                return None
            out += r
        return out
    return None


_SPHERES = {"so": lambda p: ((0, 0, 0), p[0]), "s": lambda p: (tuple(p[:3]), p[3]),
            "sx": lambda p: ((p[0], 0, 0), p[1]), "sy": lambda p: ((0, p[0], 0), p[1]),
            "sz": lambda p: ((0, 0, p[0]), p[1]), "sph": lambda p: (tuple(p[:3]), p[3])}
# cylinder kind -> (axis index, centre in the other two axes from params, radius)
_CYLS = {"cx": (0, lambda p: (0, 0), lambda p: p[0]), "cy": (1, lambda p: (0, 0), lambda p: p[0]),
         "cz": (2, lambda p: (0, 0), lambda p: p[0]),
         "c/x": (0, lambda p: (p[0], p[1]), lambda p: p[2]),
         "c/y": (1, lambda p: (p[0], p[1]), lambda p: p[2]),
         "c/z": (2, lambda p: (p[0], p[1]), lambda p: p[2])}
_PLANES = {"px": 0, "py": 1, "pz": 2}


def _shape(refs, surfs):
    """The shape these half-spaces make, or None."""
    got = [(sense, surfs[s]) for sense, s in refs]
    if any(s is None or s.tr is not None or s.transform is not None for _, s in got):
        return None
    kinds = sorted(s.kind.lower() for _, s in got)
    # balls and shells
    sph = [(sense,) + _SPHERES[s.kind.lower()](s.params) for sense, s in got
           if s.kind.lower() in _SPHERES]
    if len(sph) == len(got) and len(got) in (1, 2):
        ins = [x for x in sph if x[0] < 0]
        outs = [x for x in sph if x[0] > 0]
        if len(ins) == 1 and len(outs) == len(got) - 1:
            c, R = ins[0][1], ins[0][2]
            if outs:
                c2, r0 = outs[0][1], outs[0][2]
                if not np.allclose(c, c2) or not 0 <= r0 < R:
                    return None
                return "shell", dict(c=c, r0=r0, R=R)
            return "ball", dict(c=c, r0=0.0, R=R)
    # macrobodies
    if len(got) == 1 and got[0][0] < 0:
        s = got[0][1]
        k, p = s.kind.lower(), s.params
        if k == "rcc" and len(p) >= 7:
            h = np.array(p[3:6], float)
            L = float(np.linalg.norm(h))
            return "cylinder", dict(base=tuple(p[:3]), axis=tuple(h / L), H=L, r0=0.0, R=p[6])
        if k == "rpp" and len(p) >= 6:
            return "box", dict(lo=(p[0], p[2], p[4]), hi=(p[1], p[3], p[5]))
    # axis cylinders between two planes, and boxes of planes
    cyl = [(sense, _CYLS[s.kind.lower()], s.params) for sense, s in got
           if s.kind.lower() in _CYLS]
    pl = [(sense, _PLANES[s.kind.lower()], s.params[0]) for sense, s in got
          if s.kind.lower() in _PLANES]
    if len(cyl) + len(pl) != len(got):
        return None
    if not cyl and len(pl) == 6:
        lo, hi = [None] * 3, [None] * 3
        for sense, ax, v in pl:
            if sense > 0:
                lo[ax] = v if lo[ax] is None else None
            else:
                hi[ax] = v if hi[ax] is None else None
        if None in lo or None in hi or any(a >= b for a, b in zip(lo, hi)):
            return None
        return "box", dict(lo=tuple(lo), hi=tuple(hi))
    if cyl and len(pl) == 2 and len(cyl) in (1, 2):
        axes = {c[1][0] for c in cyl}
        if len(axes) != 1:
            return None
        ax = axes.pop()
        ins = [c for c in cyl if c[0] < 0]
        outs = [c for c in cyl if c[0] > 0]
        if len(ins) != 1 or len(outs) != len(cyl) - 1:
            return None
        cen, R = ins[0][1][1](ins[0][2]), ins[0][1][2](ins[0][2])
        r0 = 0.0
        if outs:
            if not np.allclose(outs[0][1][1](outs[0][2]), cen):
                return None
            r0 = outs[0][1][2](outs[0][2])
            if not 0 <= r0 < R:
                return None
        if any(a != ax for _, a, _ in pl):
            return None
        bot = [v for sense, _, v in pl if sense > 0]
        top = [v for sense, _, v in pl if sense < 0]
        if len(bot) != 1 or len(top) != 1 or bot[0] >= top[0]:
            return None
        base = [0.0, 0.0, 0.0]
        others = [i for i in range(3) if i != ax]
        base[others[0]], base[others[1]], base[ax] = cen[0], cen[1], bot[0]
        axis = [0.0, 0.0, 0.0]
        axis[ax] = 1.0
        return ("annulus" if r0 > 0 else "cylinder",
                dict(base=tuple(base), axis=tuple(axis), H=top[0] - bot[0], r0=r0, R=R))
    return None


def plan(text: str, cell: int) -> Plan:
    """How to sample positions uniformly in ``cell``."""
    from ..siblings import ensure_path
    ensure_path()
    from mcnpcsg import MCNPModel
    m = MCNPModel.from_string((text or "") + "\n")
    c = m.cells.get(int(cell))
    if c is None:
        raise ValueError(f"no cell {cell}")
    if c.universe:
        raise ValueError(f"cell {cell} is in universe {c.universe}: its coordinates are "
                         "that universe's, not the problem's; sample the cell that holds "
                         "it, or give CEL a path by hand")
    refs = _refs(c.ast)
    found = _shape(refs, m.surfaces) if refs else None
    if found is not None:
        kind, d = found
        p = Plan(int(cell), kind, None)
        if kind in ("ball", "shell"):
            p.volume = 4 / 3 * math.pi * (d["R"] ** 3 - d["r0"] ** 3)
            p.keywords = [("POS", " ".join(_g(v) for v in d["c"])), ("RAD", None)]
            p.dists = [("RAD", [_g(d["r0"]), _g(d["R"])], ["-21", "2"])]
            p.note = (f"a {'spherical shell' if kind == 'shell' else 'ball'}: radius "
                      + (f"{_g(d['r0'])} to " if kind == "shell" else "")
                      + f"{_g(d['R'])} cm about ({', '.join(_g(v) for v in d['c'])}), "
                      "p(r) ∝ r²")
        elif kind in ("cylinder", "annulus"):
            p.volume = math.pi * (d["R"] ** 2 - d["r0"] ** 2) * d["H"]
            p.keywords = [("POS", " ".join(_g(v) for v in d["base"])),
                          ("AXS", " ".join(_g(v) for v in d["axis"])), ("RAD", None),
                          ("EXT", None)]
            p.dists = [("RAD", [_g(d["r0"]), _g(d["R"])], ["-21", "1"]),
                       ("EXT", ["0", _g(d["H"])], ["0", "1"])]
            p.note = (f"a {'cylindrical annulus' if kind == 'annulus' else 'cylinder'}: "
                      + (f"radius {_g(d['r0'])} to " if kind == "annulus" else "radius ")
                      + f"{_g(d['R'])} cm, {_g(d['H'])} cm along "
                      f"({', '.join(_g(v) for v in d['axis'])}) from "
                      f"({', '.join(_g(v) for v in d['base'])}); p(r) ∝ r, uniform along")
        else:
            lo, hi = d["lo"], d["hi"]
            p.volume = float(np.prod(np.subtract(hi, lo)))
            p.keywords = [("X", None), ("Y", None), ("Z", None)]
            p.dists = [(k, [_g(a), _g(b)], ["0", "1"]) for k, a, b in zip("XYZ", lo, hi)]
            p.note = ("a box: " + " × ".join(f"{_g(a)} to {_g(b)}" for a, b in zip(lo, hi))
                      + " cm, uniform")
        p.efficiency = 1.0
        return p
    # anything else: a box around it, CEL rejecting what falls outside
    from . import decay
    geo = _box(text, int(cell))
    if geo is None:
        raise ValueError(f"cell {cell} couldn't be drawn to find a box around it")
    box, vol = geo
    vdeck = decay.cell_volume(text, int(cell))
    p = Plan(int(cell), "cell", vdeck or vol)
    p.keywords = [("CEL", str(int(cell))), ("X", None), ("Y", None), ("Z", None)]
    p.dists = [(k, [_g(a), _g(b)], ["0", "1"]) for k, (a, b) in zip("XYZ", box)]
    vbox = float(np.prod([b - a for a, b in box]))
    p.efficiency = (p.volume or 0) / vbox if vbox > 0 else None
    p.note = ("not a shape MCNP samples directly: uniform in the box "
              + " × ".join(f"{_g(a)} to {_g(b)}" for a, b in box)
              + f" cm, CEL={cell} keeping the points inside")
    if p.efficiency is not None and p.efficiency < MIN_EFFICIENCY:
        p.note += (f"; only {100 * p.efficiency:.2g} % of the box is the cell, under MCNP's "
                   "EFF (1 %): MCNP would stop — set EFF lower, or sample a smaller region")
    return p


def _box(text: str, cell: int, resolution: int = 64):
    """(box around the cell, its volume estimate): the cell's iso-surface over the whole
    model, then again over that box only, so the box hugs the cell to a fine step."""
    try:
        from mcnpviz import csg
        model = csg.MCNPModel.from_string(text)
        b = list(model.guess_bounds(pad=0.02))
    except Exception:                                    # noqa: BLE001
        return None
    out = None
    for _ in range(2):
        try:
            mesh = csg.cell_mesh(model, int(cell), bounds=tuple(b), resolution=resolution)
        except Exception:                                # noqa: BLE001
            break
        if mesh is None or not len(mesh[0]):
            break
        V, F = np.asarray(mesh[0], float), np.asarray(mesh[1], int)
        step = max(b[1] - b[0], b[3] - b[2], b[5] - b[4]) / resolution
        lo, hi = V.min(0) - step, V.max(0) + step
        tri = V[F]
        vol = abs(float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum())
                  / 6)
        out = (tuple((float(f"{a:.6g}"), float(f"{c:.6g}")) for a, c in zip(lo, hi)), vol)
        b = [lo[0], hi[0], lo[1], hi[1], lo[2], hi[2]]
    return out


_PART = {"RAD": "radius", "EXT": "along the axis", "X": "x", "Y": "y", "Z": "z"}


def numbers(text: str) -> List[int]:
    """The distributions the SDEF's position keywords use."""
    import re
    from . import sdefedit
    return [int(n) for k, v in sdefedit.pairs(text) if k in KEYS
            for n in re.findall(r"(?i)\bD(\d+)\b", v)]


def write(text: str, cell: int, name: str = "") -> Tuple[str, Plan]:
    """The deck with the SDEF's position keywords set to sample ``cell`` uniformly; the
    distributions named ``name`` (SC cards: "name: radius", …)."""
    from . import sdefedit
    p = plan(text, cell)
    base = sdefedit.set_keywords(text, KEYS, [], tag=TAG)
    nums = sdefedit.free_numbers(base, len(p.dists))
    kws, cards, k = [], [], 0
    from ..deck import syntax
    for key, val in p.keywords:
        if val is None:
            _, si, sp = p.dists[k]
            n = nums[k]
            k += 1
            kws.append((key, f"D{n}"))
            if name:
                cards.append(f"SC{n} {name}: {_PART.get(key, key.lower())}"
                             .encode("ascii", "replace").decode())
            cards += syntax.wrap(f"SI{n}", si) + syntax.wrap(f"SP{n}", sp)
        else:
            kws.append((key, val))
    head = [f"c {TAG}: uniform in cell {cell} (written by the MCNP suite) ----",
            "c   " + p.note.encode("ascii", "replace").decode()]
    if p.volume:
        head.append(f"c   volume {p.volume:.6g} cm3")
    return sdefedit.set_keywords(base, [], kws, cards, head, tag=TAG), p
