"""Repeated structures: pins (concentric cylinders: a universe), lattices of them
(assemblies: LAT=1 square or LAT=2 hexagonal), lattices of those (a core), and so on to
any depth — read from the deck and written to it.

A lattice the editor makes is two universes:

    L   the lattice cell (LAT=1 / LAT=2): one element centred on the origin, U=L, and FILL=
        the index ranges with one universe per element
    C   its container: a window cell (the lattice's outer boundary, FILL=L) and a cell of
        the material around it (U=C). C is what goes into the next level, or into a cell
        of the real world.

A square lattice of an even size is shifted half a pitch (the window's FILL=L (dx dy 0))
so it is centred. A lattice of several layers in z (k) has its element and window bounded
by pz planes too (the element's height; the window as many layers high), centred on z = 0
the same way; each layer's elements are filled on their own. A hexagonal lattice of R rings is filled over -R:R with a ring of a pad
universe (the material around) beyond ring R-1: its window, a hexagon of apothem
R·p·√3/2, holds rings 0 … R-1 whole and never reaches an element outside the array.
Hexagonal elements are "pointy" (flats facing ±x, rows along x) or "flat" (turned 30°);
an assembly's window is turned 30° from its elements, so a core of hexagonal assemblies
takes the other orientation.

    m = model(text)                           units (by universe), materials, cells to fill
    add_pin(text, name, regions) -> (text, u)
    add_lattice(text, spec) -> (text, u)      (u: the container)
    update(text, u, spec) -> text             a pin's regions, a lattice's name / pitch /
                                              size / material around (elements kept)
    place(text, u, {(i, j): universe}, k) -> text   (k: a layer, "all", None for one layer)
    set_background(text, u, universe) -> text
    fill_cell(text, cell, u) -> text          a real-world cell filled with a unit
    delete(text, u) -> text
    orbit(unit, i, j, mirror) -> positions    the mirror images of an element
"""
from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Tuple

from .. import deck as D

CONT = D.syntax.CONT
SQ3 = math.sqrt(3.0)
PER_CELL_CARDS = {"IMP", "VOL", "PWT", "EXT", "FCL", "ELPT", "U", "TRCL", "LAT", "FILL",
                  "NONU", "AREA", "TMP", "WWN", "DXC", "PD", "UNC", "COSY", "BFLCL"}
HEADER = "c ---- "              # the comment line the editor puts above what it writes


# ============================================================================ reading
def _blocks(text: str):
    """(lines, cell block, surface block): [start, stop) line ranges."""
    b = D.syntax.blocks(text or "")
    return b.lines, b.cells, b.surfaces


_KEY = re.compile(r"(?<![\w:,/=])(\*?[A-Za-z]+(?::[A-Za-z,/]+)?)\s*=\s*")


def _params(tokens: Sequence[str]) -> Dict[str, str]:
    parts = _KEY.split(" ".join(tokens))
    return {k.upper(): v.strip() for k, v in zip(parts[1::2], parts[2::2])}


def _expand(tokens: Sequence[str]) -> Optional[List[int]]:
    out: List[int] = []
    for t in tokens:
        m = re.fullmatch(r"(\d+)[rR]", t)
        if m:
            if not out:
                return None
            out += [out[-1]] * int(m.group(1))
        elif re.fullmatch(r"-?\d+", t):
            out.append(abs(int(t)))
        else:
            return None
    return out


_RANGES = re.compile(r"^\s*(-?\d+)\s*:\s*(-?\d+)\s+(-?\d+)\s*:\s*(-?\d+)\s+(-?\d+)\s*:\s*"
                     r"(-?\d+)\s*(.*)$", re.S)


def _fill(value: Optional[str]) -> Optional[dict]:
    if value is None:
        return None
    m = _RANGES.match(value)
    if not m:
        s = re.match(r"^\s*(\d+)\s*(?:\(([^)]*)\))?\s*$", value)
        if not s:
            return {"single": None, "why": f"FILL={value.strip()} isn't read here"}
        tr = s.group(2)
        shift = None
        if tr is not None:
            vals = tr.split()
            shift = [float(v) for v in vals[:3]] if len(vals) in (3,) else "tr"
        return {"single": int(s.group(1)), "shift": shift}
    a = [int(m.group(k)) for k in range(1, 7)]
    ranges = [[a[0], a[1]], [a[2], a[3]], [a[4], a[5]]]
    body = m.group(7)
    n = math.prod(r[1] - r[0] + 1 for r in ranges)
    if "(" in body:
        return {"ranges": ranges, "entries": None, "why": "the fill array has transformations"}
    ent = _expand(body.split())
    if ent is None or len(ent) != n:
        return {"ranges": ranges, "entries": None,
                "why": f"the fill array has {len(ent) if ent else '?'} entries for {n} elements"}
    return {"ranges": ranges, "entries": ent}


def _cells(lines, c0, c1) -> List[dict]:
    out = []
    for c in D.syntax.cards(lines, c0, c1):
        try:
            cid = int(c.name)
        except ValueError:
            continue
        t = c.tokens
        rec = {"id": cid, "card": c, "mat": 0, "rho": None, "geo": [], "like": False,
               "like_of": None, "label": D.syntax.card_label(lines, c), "comment": c.comment}
        if t and t[0].upper() == "LIKE":
            rec["like"] = True
            try:
                rec["like_of"] = int(t[1])
            except (ValueError, IndexError):
                pass
            k = next((i for i, x in enumerate(t) if x.upper() == "BUT"), len(t))
            p = _params(t[k + 1:])
        else:
            try:
                rec["mat"] = int(t[0])
                rec["rho"] = float(t[1]) if rec["mat"] else None
            except (ValueError, IndexError):
                continue
            rest = t[2:] if rec["mat"] else t[1:]
            k = next((i for i, tok in enumerate(rest) if D.syntax.PARAM_START.match(tok)), len(rest))
            rec["geo"], p = rest[:k], _params(rest[k:])
        rec["params"] = p
        _derive(rec)
        out.append(rec)
    by_id = {c["id"]: c for c in out}
    for c in out:                              # LIKE n BUT: n's card, with the BUT changes
        if c["like"]:
            _resolve(c, by_id)
    return out


def _derive(rec: dict) -> None:
    """A cell's universe, lattice, fill, importances and move from its parameters."""
    p = rec["params"]
    try:
        rec["u"] = abs(int(p.get("U", "0")))
    except ValueError:
        rec["u"] = 0
    try:
        rec["lat"] = int(p.get("LAT", "0"))
    except ValueError:
        rec["lat"] = 0
    rec["fill"] = _fill(p.get("FILL", p.get("*FILL")))
    rec["imp"] = {k: v for k, v in p.items() if k.startswith("IMP:")}
    rec["trcl"] = p.get("TRCL", p.get("*TRCL"))


def _resolve(c: dict, by_id: Dict[int, dict], seen=()) -> None:
    """A LIKE n BUT cell as MCNP reads it: n's material, geometry and parameters (n itself
    resolved first), then this card's (MAT= and RHO= change the material)."""
    base = by_id.get(c["like_of"])
    if base is None or c["id"] in seen or c.get("resolved"):
        return
    if base["like"]:
        _resolve(base, by_id, (*seen, c["id"]))
    own = c["params"]
    p = {k: v for k, v in base["params"].items() if k not in ("TRCL", "*TRCL")}
    p.update({k: v for k, v in own.items() if k not in ("MAT", "RHO")})
    mat, rho = base["mat"], base["rho"]
    try:
        mat = int(own["MAT"]) if "MAT" in own else mat
        rho = float(own["RHO"]) if "RHO" in own else rho
    except ValueError:
        pass
    c.update(mat=mat, rho=rho if mat else None, geo=list(base["geo"]), params=p,
             resolved=True)
    _derive(c)


def _surfaces(lines, s0, s1) -> Dict[int, dict]:
    out = {}
    for c in D.syntax.cards(lines, s0, s1):
        head = (lines[c.start].split("$")[0].split() or [""])[0]
        m = re.match(r"^([*+]?)(\d+)$", head)
        if not m:
            continue
        toks = list(c.tokens)
        tr = None
        if toks and re.fullmatch(r"-?\d+", toks[0]):
            tr, toks = int(toks[0]), toks[1:]
        try:
            vals = [float(v) for v in toks[1:]]
        except ValueError:
            vals = None
        out[int(m.group(2))] = {"id": int(m.group(2)), "kind": toks[0].lower() if toks else "",
                                "vals": vals, "tr": tr, "card": c}
    return out


def _signed(geo: Sequence[str]) -> Optional[List[Tuple[int, int]]]:
    """[(sign, surface)] of a plain intersection; None for unions, complements, facets."""
    s = " ".join(geo)
    if re.search(r"[:#()]", s):
        return None
    out = []
    for tok in s.split():
        m = re.fullmatch(r"([-+]?)(\d+)", tok)
        if not m:
            return None
        out.append((-1 if m.group(1) == "-" else 1, int(m.group(2))))
    return out


def _cz(s: Optional[dict]) -> Optional[float]:
    if not s or s["tr"] is not None or not s["vals"]:
        return None
    if s["kind"] == "cz" and len(s["vals"]) == 1:
        return s["vals"][0]
    if s["kind"] == "c/z" and len(s["vals"]) == 3 and s["vals"][0] == s["vals"][1] == 0:
        return s["vals"][2]
    return None


def _plane(s: Optional[dict]) -> Optional[Tuple[float, float, float]]:
    """(nx, ny, d) of a plane parallel to z: px, py or p a b 0 d."""
    if not s or s["tr"] is not None or not s["vals"]:
        return None
    v = s["vals"]
    if s["kind"] == "px" and len(v) == 1:
        return 1.0, 0.0, v[0]
    if s["kind"] == "py" and len(v) == 1:
        return 0.0, 1.0, v[0]
    if s["kind"] == "p" and len(v) == 4 and v[2] == 0:
        n = math.hypot(v[0], v[1])
        return (v[0] / n, v[1] / n, v[3] / n) if n else None
    return None


def _pz(s: Optional[dict]) -> Optional[float]:
    if not s or s["tr"] is not None or not s["vals"]:
        return None
    if s["kind"] == "pz" and len(s["vals"]) == 1:
        return s["vals"][0]
    return None


STACK_HEAD = re.compile(r"^c ---- (.*): axial zones of .*\(universe (\d+)\)\s*$", re.I)
SWAP_LINE = re.compile(r"^c\s+zone \d+ swaps (.*)$", re.I)
TEMP_LINE = re.compile(r"^c\s+zone \d+ at ([0-9.eE+-]+) K\b", re.I)
SWAP_ITEM = re.compile(r"^m(\d+)\s+(\S+)\s*>\s*(?:m(\d+)\s+(\S+)|void)\s*$", re.I)
COPY_HEAD = re.compile(r"^c ---- .*universe (\d+) is a copy of universe (\d+)(?: at \S+ K)?\s*$", re.I)


def _comments_above(lines, card) -> List[str]:
    """The comment lines directly above a card, top first."""
    out, k = [], card.start - 1
    while k >= 0 and D.syntax.COMMENT.match(lines[k]):
        out.insert(0, lines[k])
        k -= 1
    return out


def _swap(item: str) -> Optional[list]:
    m = SWAP_ITEM.match(item.strip())
    if not m:
        return None
    try:
        return [int(m.group(1)), float(m.group(2)),
                int(m.group(3)) if m.group(3) else 0,
                float(m.group(4)) if m.group(4) else None]
    except ValueError:
        return None


def _stack(cs: List[dict], surfs: Dict[int, dict], lines) -> Optional[dict]:
    """Zones [{lo, hi, planes, u, cell, swaps}] (bottom up) when a universe is cells cut
    only by pz planes, each filled with a universe and together covering all of z; with
    the stack's name and base from the editor's header line. Else None."""
    if len(cs) < 2:
        return None
    zones = []
    for c in cs:
        f = c["fill"] or {}
        if c["mat"] or c["lat"] or c["like"] or f.get("single") is None or f.get("shift"):
            return None
        g = _signed(c["geo"])
        if not g or len(g) > 2:
            return None
        lo = hi = None
        for sg, sid in g:
            z = _pz(surfs.get(sid))
            if z is None:
                return None
            if sg > 0:
                if lo is not None:
                    return None
                lo = (z, sid)
            else:
                if hi is not None:
                    return None
                hi = (z, sid)
        if lo and hi and lo[0] >= hi[0]:
            return None
        swaps, temp = [], None
        for ln in _comments_above(lines, c["card"]):
            m = SWAP_LINE.match(ln)
            if m:
                sw = _swap(m.group(1))
                if sw:
                    swaps.append(sw)
            t = TEMP_LINE.match(ln)
            if t:
                try:
                    temp = float(t.group(1))
                except ValueError:
                    pass
        zones.append({"lo": lo[0] if lo else None, "hi": hi[0] if hi else None,
                      "below": lo[1] if lo else None, "above": hi[1] if hi else None,
                      "u": f["single"], "cell": c["id"], "swaps": swaps, "T": temp,
                      "start": c["card"].start})
    zones.sort(key=lambda z: -math.inf if z["lo"] is None else z["lo"])
    if zones[0]["lo"] is not None or zones[-1]["hi"] is not None:
        return None
    for a, b in zip(zones, zones[1:]):
        if a["above"] is None or a["above"] != b["below"]:
            return None
    first = min(zones, key=lambda z: z["start"])
    name, base = "", None
    above = _comments_above(lines, next(c for c in cs if c["id"] == first["cell"])["card"])
    for ln in above:
        m = STACK_HEAD.match(ln.strip())
        if m:
            name, base = m.group(1).strip(), int(m.group(2))
    for z in zones:
        z.pop("start")
    return {"zones": zones, "name": name, "base": base,
            "planes": [z["above"] for z in zones[:-1]]}


def _pin(cs: List[dict], surfs: Dict[int, dict]) -> Optional[List[dict]]:
    """Regions [{r, mat, rho, cell}] (r None for the outermost) when a universe is
    concentric z-cylinders about the origin, else None."""
    if len(cs) < 2:
        return None
    inner, outer = {}, {}
    radii = {}
    for c in cs:
        if c["lat"] or c["fill"] or c["like"]:
            return None
        g = _signed(c["geo"])
        if not g or len(g) > 2:
            return None
        ins = [s for sg, s in g if sg > 0]
        outs = [s for sg, s in g if sg < 0]
        if len(ins) > 1 or len(outs) > 1:
            return None
        for s in ins + outs:
            r = _cz(surfs.get(s))
            if r is None or r <= 0:
                return None
            radii[s] = r
        inner[c["id"]] = ins[0] if ins else None
        outer[c["id"]] = outs[0] if outs else None
    order = sorted(radii, key=lambda s: radii[s])
    if len({radii[s] for s in order}) != len(order) or len(order) != len(cs) - 1:
        return None
    chain = [None] + order + [None]
    regions = []
    for k in range(len(cs)):
        c = next((c for c in cs if inner[c["id"]] == chain[k] and outer[c["id"]] == chain[k + 1]),
                 None)
        if c is None:
            return None
        label = (c.get("label") or "").strip()
        regions.append({"r": radii[chain[k + 1]] if chain[k + 1] else None, "mat": c["mat"],
                        "rho": c["rho"], "cell": c["id"], "surface": chain[k + 1],
                        "name": label.split(": ", 1)[1].strip() if ": " in label else ""})
    return regions


def hexdist(i: int, j: int) -> int:
    """The ring of hexagonal-lattice element (i, j) (0: the centre)."""
    return max(abs(i), abs(j), abs(i + j))


def _lattice(cell: dict, surfs: Dict[int, dict]) -> dict:
    """What the editor needs of a lattice cell: its kind, pitch, orientation, ranges and
    elements (by "i,j" for the first k layer)."""
    lat = {"lat": cell["lat"], "lat_cell": cell["id"], "pitch": None, "theta": 0,
           "editable": True, "why": "", "pitch_z": None, "zsurfaces": []}
    g = _signed(cell["geo"])
    zs = [(_pz(surfs.get(s)), s) for _, s in g] if g else []
    zs = [(z, s) for z, s in zs if z is not None]
    if len(zs) == 2:                           # bounded in z: a 3-D lattice's element
        lat["pitch_z"] = abs(zs[0][0] - zs[1][0])
        lat["k_up"] = zs[0][0] > zs[1][0]      # beyond the first listed is +k (MCNP)
        lat["zsurfaces"] = [s for _, s in sorted(zs)]          # bottom, top
        g = [(sg, s) for sg, s in g if s not in lat["zsurfaces"]]
    planes = [(_plane(surfs.get(s)), sg, s) for sg, s in g] if g else []
    if planes and all(p for p, _, _ in planes) and len(planes) >= 4:
        (n1, _, _), (n2, _, _) = planes[0], planes[1]
        if abs(n1[0] - n2[0]) < 1e-9 and abs(n1[1] - n2[1]) < 1e-9:
            lat["pitch"] = abs(n1[2] - n2[2])
            lat["theta"] = round(math.degrees(math.atan2(n1[1], n1[0]))) % 180
            lat["surfaces"] = [s for _, _, s in planes]
            if cell["lat"] == 1:
                n3, n4 = planes[2][0], planes[3][0]
                lat["pitch_j"] = abs(n3[2] - n4[2])
    f = cell["fill"] or {}
    if f.get("single") is not None or "ranges" not in f:
        lat.update(editable=False, why=f.get("why") or "it is filled with one universe "
                   "everywhere (give it a fill array to edit it here)", ranges=None, fill={})
        return lat
    lat["ranges"] = f["ranges"]
    (i1, i2), (j1, j2), (k1, k2) = f["ranges"]
    ent = f.get("entries")
    if ent is None:
        lat.update(editable=False, why=f["why"], fill={})
        return lat
    ni, nj = i2 - i1 + 1, j2 - j1 + 1
    lat["layers"] = {k: {f"{i},{j}": ent[(i - i1) + ni * (j - j1) + ni * nj * (k - k1)]
                         for j in range(j1, j2 + 1) for i in range(i1, i2 + 1)}
                     for k in range(k1, k2 + 1)}
    lat["fill"] = lat["layers"][k1]            # (the first layer: one-layer lattices)
    if k2 != k1 and lat["pitch_z"] is None:
        lat.update(editable=False, why=f"it has {k2 - k1 + 1} layers in k but its element "
                                       "isn't bounded by two pz planes")
    if lat["pitch"] is None:
        lat.update(editable=False, why="its element isn't bounded by planes parallel to z")
    if cell["lat"] == 1 and lat.get("pitch_j") and abs(lat["pitch_j"] - lat["pitch"]) > 1e-9:
        lat.update(editable=False, why="its elements aren't square")
    # hexagonal: the rings (and the pad universe beyond them) of a symmetric array
    lat["rings"], lat["pad"] = None, None
    if cell["lat"] == 2 and i1 == j1 == -i2 == -j2 and i2 > 0:
        R = i2
        out = {v for k, v in lat["fill"].items() if hexdist(*map(int, k.split(","))) >= R}
        if len(out) == 1:
            lat["rings"], lat["pad"] = R, out.pop()
        else:
            lat["rings"] = R + 1
    return lat


def light(m: dict) -> dict:
    """The model without the lattices' elements (what the page keeps)."""
    return {**m, "units": {u: {k: v for k, v in x.items() if k not in ("fill", "layers")}
                           for u, x in m["units"].items()}}


def layers(unit: dict) -> List[int]:
    """A lattice's k layers (one for a 2-D lattice)."""
    return sorted((unit.get("layers") or {0: None}).keys()) if unit.get("ranges") else []


def elements(unit: dict) -> Dict[Tuple[int, int, int], int]:
    """Every element's universe, by (i, j, k)."""
    out = {}
    for k, lay in (unit.get("layers") or {}).items():
        for key, v in lay.items():
            i, j = map(int, key.split(","))
            out[(i, j, k)] = v
    return out


def shown_elements(lat: dict) -> List[Tuple[int, int]]:
    """The elements the editor shows (and changes)."""
    if not lat.get("ranges"):
        return []
    (i1, i2), (j1, j2), _ = lat["ranges"]
    pos = [(i, j) for j in range(j1, j2 + 1) for i in range(i1, i2 + 1)]
    if lat["lat"] == 2 and lat.get("rings"):
        pos = [(i, j) for i, j in pos if hexdist(i, j) < lat["rings"]]
    return pos


def _imp_text(cells: List[dict], cards) -> str:
    for c in cells:
        if c["imp"]:
            return " ".join(f"{k.lower()}=1" for k in c["imp"])
    return ""


def _materials(lines, b) -> List[dict]:
    out = []
    if b is None:
        return out
    for c in D.syntax.cards(lines, *b):
        if c.name == "M" and c.number:
            out.append({"id": c.number, "label": D.syntax.card_label(lines, c)})
    return out


def model(text: str) -> dict:
    """Units by universe: pins, lattices (with their containers), other universes; their
    levels (1 = holds no universe); the deck's materials; the real-world cells a unit can
    fill. Cached per deck text: treat it as read-only."""
    return _model(text or "")


@lru_cache(maxsize=4)
def _model(text: str) -> dict:
    lines, (c0, c1), (s0, s1) = _blocks(text or "")
    cells = _cells(lines, c0, c1)
    surfs = _surfaces(lines, s0, s1)
    b = D.syntax.blocks(text or "")
    mats = _materials(lines, b.data)
    rho_of: Dict[int, float] = {}
    for c in cells:
        if c["mat"] and c["mat"] not in rho_of:
            rho_of[c["mat"]] = c["rho"]
    by_u: Dict[int, List[dict]] = {}
    for c in cells:
        if c["u"]:
            by_u.setdefault(c["u"], []).append(c)
    units: Dict[int, dict] = {}
    lattices: Dict[int, dict] = {}
    for u, cs in by_u.items():
        lat_cells = [c for c in cs if c["lat"]]
        if len(cs) == 1 and lat_cells:
            lattices[u] = _lattice(lat_cells[0], surfs)
            lattices[u]["name"] = _name(cs[0]["label"], " lattice")
    wrapped: Dict[int, int] = {}            # lattice -> its container
    for u, cs in by_u.items():
        if u in lattices:
            continue
        win = [c for c in cs if (c["fill"] or {}).get("single") in lattices]
        rest = [c for c in cs if c not in win]
        if len(win) == 1 and rest and all(not c["fill"] and not c["lat"] and not c["like"]
                                          for c in rest):
            L = win[0]["fill"]["single"]
            if L in wrapped:
                continue
            wrapped[L] = u
            lat = dict(lattices[L])
            g = _signed(rest[0]["geo"]) is None   # the around cell is a union
            lat.update(u=u, kind="lattice", lattice=L, window=win[0]["id"],
                       around={"mat": rest[0]["mat"], "rho": rest[0]["rho"],
                               "cell": rest[0]["id"]},
                       name=_name(win[0]["label"]) or lattice_name(lat, L),
                       shift=(win[0]["fill"].get("shift") or [0, 0, 0]),
                       cells=[c["id"] for c in cs] + [lat["lat_cell"]], ours=g)
            units[u] = lat
    wrapped_by = {L: C for L, C in wrapped.items()}
    for u, lat in lattices.items():
        if u not in wrapped:
            units[u] = dict(lat, u=u, kind="lattice", lattice=u, window=None, around=None,
                            cells=[lat["lat_cell"]], shift=[0, 0, 0], ours=False,
                            name=lat["name"] or lattice_name(lat, u))
    for u, cs in by_u.items():
        if u in units or u in lattices:
            continue
        regions = _pin(cs, surfs)
        first = min(cs, key=lambda c: c["card"].start)
        stack = None if regions else _stack(cs, surfs, lines)
        if stack:
            units[u] = {"u": u, "kind": "stack", **stack, "cells": [z["cell"] for z in
                                                                   stack["zones"]],
                        "name": stack["name"] or f"stack {u}",
                        "uses": sorted({z["u"] for z in stack["zones"]})}
        elif regions:
            units[u] = {"u": u, "kind": "pin", "regions": regions,
                        "cells": [r["cell"] for r in regions],
                        "name": _name(first["label"]).split(": ", 1)[0].strip()
                        or f"pin {u}"}
        else:
            units[u] = {"u": u, "kind": "cells", "cells": [c["id"] for c in cs],
                        "name": _name(first["label"]) or f"universe {u}",
                        "uses": sorted({x for c in cs for x in _fills_of(c)})}
    for u, unit in units.items():
        if unit["kind"] == "lattice":
            shown = set(shown_elements(unit))
            every = elements(unit)
            vals = [v for (i, j, _k), v in every.items() if (i, j) in shown]
            unit["background"] = Counter(vals).most_common(1)[0][0] if vals else None
            unit["uses"] = sorted({v for v in every.values() if v not in (0, unit["lattice"])})
            unit["size"] = _size(unit)
            unit["width"] = _width(unit)
    _levels(units)
    for unit in list(units.values()):          # a hexagonal lattice's pad: not a unit to use
        pad = units.get(unit.get("pad")) if unit["kind"] == "lattice" else None
        if pad is not None and pad["kind"] == "cells" and len(pad["cells"]) <= 2:
            pad["internal"] = True
    for u, cs in by_u.items():                 # an axial zone's copy of a unit: not one either
        first = min(cs, key=lambda c: c["card"].start)
        for ln in _comments_above(lines, first["card"]):
            m = COPY_HEAD.match(ln.strip())
            if m and int(m.group(1)) == u:
                if u in units:
                    units[u].update(internal=True, copy_of=int(m.group(2)))
                elif wrapped_by.get(u) in units:
                    units[wrapped_by[u]]["internal"] = True
    filled = {}
    for c in cells:
        f = c["fill"] or {}
        if not c["u"] and f.get("single") is not None:
            filled[c["id"]] = f["single"]
    moves = _moves(text, cells)
    real = []
    for c in cells:
        if c["u"] or c["lat"]:
            continue
        if c["imp"] and all(_zero(v) for v in c["imp"].values()):
            continue
        real.append({"id": c["id"], "label": c["comment"] or c["label"], "mat": c["mat"],
                     "fill": filled.get(c["id"]), "like": c["like_of"] if c["like"] else None,
                     "at": moves.get(c["id"])})
    for unit in units.values():                # where each copy of a unit is (moved ones)
        placed = [moves[c] for c in unit.get("cells", []) if c in moves]
        if placed:
            unit["moved"] = placed
    return {"units": {str(u): v for u, v in sorted(units.items())},
            "materials": mats, "rho": {str(k): v for k, v in rho_of.items()},
            "real": real, "colors": material_colors(mats)}


def _moves(text: str, cells: List[dict]) -> Dict[int, str]:
    """What moves each moved cell or its fill: "at (x, y, z)" for its TRCL (a LIKE BUT
    copy's included), "fill at (…)" for a FILL=u (…) shift; "rotated" when it turns."""
    if not any(c.get("trcl") or (c["fill"] or {}).get("shift") for c in cells):
        return {}
    from . import transforms as T
    try:
        r = T.read(text)["cells"]
    except Exception:                          # noqa: BLE001 - the deck mid-edit
        return {}
    out = {}
    for c in cells:
        parts = []
        rec = r.get(c["id"]) or {}
        if c.get("trcl") and rec.get("kind") in ("inline", "tr") and not rec.get("error"):
            parts.append(_where(rec["d"], rec["Q"]))
        f = rec.get("fill") or (r.get(c["like_of"]) or {}).get("fill") or {}   # (LIKE: n's)
        if f.get("kind") in ("inline", "tr") and not f.get("error"):
            parts.append("fill " + _where(f["d"], f["Q"]))
        if parts:
            out[c["id"]] = ", ".join(parts)
    return out


def _where(d, Q) -> str:
    import numpy as np
    at = "at (" + ", ".join(f"{v:g}" for v in np.round(d, 6)) + ")"
    return at + ("" if np.allclose(Q, np.eye(3), atol=1e-9) else " rotated")


def _zero(v: str) -> bool:
    try:
        return float(v.split()[0]) == 0
    except (ValueError, IndexError):
        return False


def _fills_of(c: dict) -> List[int]:
    f = c["fill"] or {}
    if f.get("single") is not None:
        return [f["single"]]
    return sorted(set(f.get("entries") or []) - {0})


def _name(label: str, strip: str = "") -> str:
    s = (label or "").strip()
    if strip and s.endswith(strip):
        s = s[:-len(strip)]
    return s


def lattice_name(lat: dict, u: int) -> str:
    """A lattice's default name ('square lattice 3')."""
    return f"{'hexagonal' if lat['lat'] == 2 else 'square'} lattice {u}"


def _size(unit: dict) -> str:
    if not unit.get("ranges"):
        return ""
    (i1, i2), (j1, j2), (k1, k2) = unit["ranges"]
    nz = f" × {k2 - k1 + 1} layers" if k2 > k1 else ""
    if unit["lat"] == 2 and unit.get("rings") and unit.get("pad") is not None:
        return f"{unit['rings']} rings{nz}"
    return f"{i2 - i1 + 1}×{j2 - j1 + 1}{nz}"


def height(unit: dict) -> Optional[Tuple[float, float]]:
    """(bottom, top) z of a lattice of several layers (its window), else None."""
    if unit.get("kind") != "lattice" or not unit.get("pitch_z") or not unit.get("ranges"):
        return None
    (k1, k2) = unit["ranges"][2]
    h = unit["pitch_z"] * (1 if unit.get("k_up", True) else -1)
    dz = (unit.get("shift") or [0, 0, 0])[2] if isinstance(unit.get("shift"), list) else 0
    a, b = dz + (k1 - 0.5) * h, dz + (k2 + 0.5) * h
    return min(a, b), max(a, b)


def _width(unit: dict) -> Optional[float]:
    """The window's width across (square) / across flats (hexagonal)."""
    p = unit.get("pitch")
    if not p or not unit.get("ranges") or unit.get("window") is None:
        return None
    (i1, i2), (j1, j2), _ = unit["ranges"]
    if unit["lat"] == 1:
        return (i2 - i1 + 1) * p
    if unit.get("rings") and unit.get("pad") is not None:
        return unit["rings"] * p * SQ3
    return None


def _levels(units: Dict[int, dict]) -> None:
    memo: Dict[int, int] = {}

    def level(u, seen=()):
        if u in memo:
            return memo[u]
        unit = units.get(u)
        if unit is None or u in seen:
            return 0
        kids = [k for k in unit.get("uses", []) if k != u]
        lv = 1 + max((level(k, seen + (u,)) for k in kids), default=0)
        memo[u] = lv
        return lv

    for u, unit in units.items():
        unit["level"] = level(u)
    for u, unit in units.items():
        unit["inside"] = sorted(_inside(units, u))


def _inside(units, u, seen=None) -> set:
    """Every universe ``u`` holds, at any depth."""
    seen = set() if seen is None else seen
    for k in units.get(u, {}).get("uses", []):
        if k not in seen:
            seen.add(k)
            _inside(units, k, seen)
    return seen


def material_colors(mats: List[dict]) -> Dict[str, str]:
    """A colour per material, as the 3-D view colours them."""
    from mcnpviz.colors import categorical
    return {str(m["id"]): categorical(i) for i, m in enumerate(sorted(mats, key=lambda m: m["id"]))}


# ============================================================================ writing
def _fmt(v: float) -> str:
    s = f"{v:.10g}"
    return "0" if s in ("-0", "0") else s


def _check_cells_can_be_added(text: str) -> None:
    b = D.syntax.blocks(text)
    if b.data is None:
        return
    for c in D.syntax.cards(b.lines, *b.data):
        if c.name in PER_CELL_CARDS:
            raise ValueError(f"the deck gives {c.name} as a data card (an entry per cell): "
                             f"put it on the cell cards first, so new cells can be added")


def _next(used, n: int, step: int = 10) -> List[int]:
    start = (max(used, default=0) // step + 1) * step
    return list(range(start, start + n))


def _used(text: str):
    lines, (c0, c1), (s0, s1) = _blocks(text)
    cells = _cells(lines, c0, c1)
    surfs = _surfaces(lines, s0, s1)
    us = {c["u"] for c in cells} | {x for c in cells for x in _fills_of(c)}
    return cells, surfs, us


def _insert(text: str, cell_lines: List[str], surf_lines: List[str]) -> str:
    lines, (c0, c1), (s0, s1) = _blocks(text)
    if s0 > len(lines) or c1 >= len(lines):
        raise ValueError("the deck needs its cell and surface blocks first")
    lines[s1:s1] = surf_lines
    lines[c1:c1] = cell_lines
    return "\n".join(lines)


def _plane_card(sid: int, deg: float, d: float, comment: str = "") -> str:
    deg = deg % 180
    tag = f"  $ {comment}" if comment else ""
    if abs(deg) < 1e-9:
        return f"{sid:<6} px {_fmt(d)}{tag}"
    if abs(deg - 90) < 1e-9:
        return f"{sid:<6} py {_fmt(d)}{tag}"
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return f"{sid:<6} p {c:.12g} {s:.12g} 0 {_fmt(d)}{tag}"


def _matpart(mat: int, rho) -> str:
    if not mat:
        return "0"
    if rho in (None, ""):
        raise ValueError(f"give m{mat} a density")
    return f"{mat} {_fmt(float(rho))}"


def _cell_line(cid, matpart, geo, params, comment="") -> List[str]:
    head = f"{cid:<6} {matpart:<12} {geo}"
    return D.syntax.wrap(head, params.split(), comment)


def check_regions(regions: List[dict]) -> List[dict]:
    """Rows of the pin form -> regions: radii rising, the last without one."""
    rows = list(regions or [])
    while len(rows) > 1 and all(rows[-1].get(k) in (None, "") for k in ("r", "mat", "name")) \
            and rows[-2].get("r") in (None, ""):
        rows.pop()                               # blank rows at the end
    rows = [r for k, r in enumerate(rows) if k == len(rows) - 1 or any(
        r.get(x) not in (None, "") for x in ("r", "mat", "name"))]
    if len(rows) < 2:
        raise ValueError("a pin needs at least one cylinder and the region outside it")
    out, last = [], 0.0
    for k, r in enumerate(rows):
        rad = r.get("r")
        if k == len(rows) - 1:
            if rad not in (None, ""):
                raise ValueError("the last row is what fills the rest of the element: leave "
                                 "its radius empty")
            rad = None
        else:
            try:
                rad = float(rad)
            except (TypeError, ValueError):
                raise ValueError(f"row {k + 1} needs an outer radius") from None
            if rad <= last:
                raise ValueError("the radii must rise from the centre out")
            last = rad
        try:
            mat = int(r.get("mat") or 0)
        except ValueError:
            raise ValueError(f"row {k + 1}: material '{r.get('mat')}'") from None
        rho = r.get("rho")
        if mat and rho in (None, ""):
            raise ValueError(f"row {k + 1}: give m{mat} a density (negative: g/cm³)")
        out.append({"r": rad, "mat": mat, "rho": float(rho) if mat else None,
                    "name": " ".join(str(r.get("name") or "").replace("$", "").split())})
    return out


def pin_cards(name: str, u: int, regions: List[dict], cids: List[int], sids: List[int],
              imp: str) -> Tuple[List[str], List[str]]:
    """(cell lines, surface lines) of a pin: concentric cylinders (``regions`` from the centre
    out), universe ``u``, with cell and surface numbers ``cids`` / ``sids``."""
    regions = check_regions(regions)
    n = len(regions) - 1
    cells = [f"{HEADER}{name}: universe {u} (pin)"]
    for k, reg in enumerate(regions):
        geo = " ".join(([str(sids[k - 1])] if k else []) + ([f"-{sids[k]}"] if k < n else []))
        cells += _cell_line(cids[k], _matpart(reg["mat"], reg["rho"]), f"{geo:<14}",
                            f"u={u} {imp}".strip(),
                            f"{name}: {reg['name']}" if reg.get("name") else
                            (name if k == 0 else ""))
    surfs = [f"{HEADER}{name}"] + [f"{sids[k]:<6} cz {_fmt(regions[k]['r'])}"
                                   for k in range(n)]
    return cells, surfs


def add_pin(text: str, name: str, regions: List[dict]) -> Tuple[str, int]:
    """The deck with a new pin (a universe of concentric cylinders); returns (text, universe)."""
    name = " ".join((name or "").split())
    if not name:
        raise ValueError("name the pin")
    regions = check_regions(regions)
    _check_cells_can_be_added(text)
    cells, surfs, us = _used(text)
    u = max(us | {0}) + 1
    cids = _next([c["id"] for c in cells], len(regions))
    sids = _next(list(surfs), len(regions) - 1)
    c, s = pin_cards(name, u, regions, cids, sids, _imp_text(cells, None))
    return _insert(text, c, s), u


# ------------------------------------------------------------------ lattices
def index_ranges(spec: dict) -> List[List[int]]:
    """A lattice's index ranges [[i1, i2], [j1, j2], [k1, k2]] (square: centred on 0;
    hexagonal: the rings)."""
    nz = int(spec.get("nz") or 1)
    ks = [-(nz // 2), -(nz // 2) + nz - 1]
    if spec["lat"] == 2:
        R = int(spec["rings"])
        return [[-R, R], [-R, R], ks]
    nx, ny = int(spec["nx"]), int(spec["ny"])
    return [[-(nx // 2), -(nx // 2) + nx - 1], [-(ny // 2), -(ny // 2) + ny - 1], ks]


def check_spec(spec: dict) -> dict:
    """A lattice specification checked and normalised (name, LAT, pitch, size, background);
    ValueError says what's wrong."""
    s = dict(spec)
    s["name"] = " ".join((s.get("name") or "").split())
    if not s["name"]:
        raise ValueError("name the lattice")
    s["lat"] = int(s.get("lat") or 1)
    try:
        s["pitch"] = float(s.get("pitch"))
    except (TypeError, ValueError):
        raise ValueError("give the pitch (cm)") from None
    if s["pitch"] <= 0:
        raise ValueError("the pitch must be positive")
    if s["lat"] == 1:
        for k in ("nx", "ny"):
            try:
                s[k] = int(s.get(k))
            except (TypeError, ValueError):
                raise ValueError("give the number of elements across and up") from None
            if not 1 <= s[k] <= 99:
                raise ValueError("1 to 99 elements across and up")
    else:
        try:
            s["rings"] = int(s.get("rings"))
        except (TypeError, ValueError):
            raise ValueError("give the number of rings") from None
        if not 1 <= s["rings"] <= 40:
            raise ValueError("1 to 40 rings")
        s["theta"] = int(s.get("theta") or 0) % 60
    try:
        s["nz"] = int(s.get("nz") or 1)
    except (TypeError, ValueError):
        raise ValueError("give the number of layers") from None
    if not 1 <= s["nz"] <= 99:
        raise ValueError("1 to 99 layers")
    if s["nz"] > 1:
        try:
            s["pitch_z"] = float(s.get("pitch_z"))
        except (TypeError, ValueError):
            raise ValueError("give the layers' height (cm)") from None
        if s["pitch_z"] <= 0:
            raise ValueError("the layers' height must be positive")
    else:
        s["pitch_z"] = None
    if s.get("background") in (None, ""):
        raise ValueError("pick what fills it (the background)")
    s["background"] = int(s["background"])
    a = s.get("around") or {}
    s["around"] = {"mat": int(a.get("mat") or 0), "rho": a.get("rho")}
    if s["around"]["mat"] and s["around"]["rho"] in (None, ""):
        raise ValueError(f"give m{s['around']['mat']} (around it) a density")
    return s


def element_positions(spec: dict, ranges) -> Tuple[List[Tuple[int, int]], List[Tuple[int, int]]]:
    """(the elements of the lattice proper, the pad ring beyond them)."""
    (i1, i2), (j1, j2), _ = ranges
    pos = [(i, j) for j in range(j1, j2 + 1) for i in range(i1, i2 + 1)]
    if spec["lat"] == 2:
        R = int(spec["rings"])
        return [p for p in pos if hexdist(*p) < R], [p for p in pos if hexdist(*p) >= R]
    return pos, []


def _fill_lines(ranges, entries: Dict[tuple, int]) -> List[str]:
    """The fill array; ``entries`` by (i, j, k), or by (i, j) for every layer alike."""
    (i1, i2), (j1, j2), (k1, k2) = ranges
    out = [f"{CONT}fill={i1}:{i2} {j1}:{j2} {k1}:{k2}"]
    for k in range(k1, k2 + 1):
        for j in range(j1, j2 + 1):
            row = [str(entries[(i, j, k)] if (i, j, k) in entries else entries[(i, j)])
                   for i in range(i1, i2 + 1)]
            line = CONT + " ".join(row)
            if len(line) > D.syntax.WIDTH:
                row = _compress(row)
            out += _wrap_row(row)
    return out


def _compress(row: List[str]) -> List[str]:
    out, k = [], 0
    while k < len(row):
        n = 1
        while k + n < len(row) and row[k + n] == row[k]:
            n += 1
        out += [row[k]] + ([f"{n - 1}R"] if n > 2 else [row[k]] * (n - 1))
        k += n
    return out


def _wrap_row(items: List[str]) -> List[str]:
    out, line = [], CONT
    for it in items:
        if len(line) + len(it) + 1 > D.syntax.WIDTH and line.strip():
            out.append(line.rstrip())
            line = CONT
        line += it + " "
    if line.strip():
        out.append(line.rstrip())
    return out


def lattice_cards(spec: dict, L: int, C: int, P: Optional[int], cids: List[int],
                  sids: List[int], imp: str, entries: Dict[Tuple[int, int], int]):
    """(cell lines, surface lines) of lattice universe L, its container C and (hexagonal)
    its pad universe P. ``cids``: lattice, window, around[, pad, pad]; ``sids``: the
    element's planes then the window's."""
    p, name = spec["pitch"], spec["name"]
    ranges = index_ranges(spec)
    nz, hz = int(spec.get("nz") or 1), spec.get("pitch_z")
    zs = sids[-4:] if nz > 1 else []           # element bottom / top, window bottom / top
    if zs:
        sids = sids[:-4]
    a = spec["around"]
    around = _matpart(a["mat"], a["rho"])
    params = f"{imp}".strip()
    cells = [f"{HEADER}{name}: universes {L} (lattice), {C} (it and what's around it)"
             + (f", {P} (pad)" if P else "")]
    surfs = [f"{HEADER}{name}"]
    if spec["lat"] == 1:
        nx, ny = spec["nx"], spec["ny"]
        X, Y = nx * p / 2, ny * p / 2
        e = sids[:4]
        w = sids[4:8]
        surfs += [_plane_card(e[0], 0, p / 2, "element"), _plane_card(e[1], 0, -p / 2),
                  _plane_card(e[2], 90, p / 2), _plane_card(e[3], 90, -p / 2),
                  _plane_card(w[0], 0, X, "window"), _plane_card(w[1], 0, -X),
                  _plane_card(w[2], 90, Y), _plane_card(w[3], 90, -Y)]
        lat_geo = f"-{e[0]} {e[1]} -{e[2]} {e[3]}"
        win_geo = f"-{w[0]} {w[1]} -{w[2]} {w[3]}"
        out_geo = f"{w[0]}:-{w[1]}:{w[2]}:-{w[3]}"
        dx, dy = (p / 2 if nx % 2 == 0 else 0), (p / 2 if ny % 2 == 0 else 0)
        shift = f" ({_fmt(dx)} {_fmt(dy)} 0)" if dx or dy else ""
    else:
        th = spec.get("theta", 0)
        aw = spec["rings"] * p * SQ3 / 2
        e, w = sids[:6], sids[6:12]
        surfs += [_plane_card(e[0], th, p / 2, "element"), _plane_card(e[1], th, -p / 2),
                  _plane_card(e[2], th + 60, p / 2), _plane_card(e[3], th + 60, -p / 2),
                  _plane_card(e[4], th + 120, p / 2), _plane_card(e[5], th + 120, -p / 2)]
        for k in range(3):                     # (a pair: its normal's sense doesn't matter)
            deg = th + 30 + 60 * k
            surfs += [_plane_card(w[2 * k], deg, aw, "window" if k == 0 else ""),
                      _plane_card(w[2 * k + 1], deg, -aw)]
        lat_geo = " ".join(f"-{e[k]} {e[k + 1]}" for k in (0, 2, 4))
        win_geo = " ".join(f"-{w[k]} {w[k + 1]}" for k in (0, 2, 4))
        out_geo = ":".join(f"{w[k]}:-{w[k + 1]}" for k in (0, 2, 4))
        shift = ""
    if zs:                                     # layers: pz planes on the element and window
        Z = nz * hz / 2
        dz = hz / 2 if nz % 2 == 0 else 0
        surfs += [f"{zs[0]} pz {_fmt(-hz / 2)}   $ element bottom", f"{zs[1]} pz {_fmt(hz / 2)}",
                  f"{zs[2]} pz {_fmt(-Z)}   $ window bottom", f"{zs[3]} pz {_fmt(Z)}"]
        lat_geo += f" -{zs[1]} {zs[0]}"        # (the top first: +k is up)
        win_geo += f" {zs[2]} -{zs[3]}"
        out_geo += f":-{zs[2]}:{zs[3]}"
        if dz:
            m = re.match(r" \((\S+) (\S+) 0\)", shift)
            dx, dy = (m.group(1), m.group(2)) if m else ("0", "0")
            shift = f" ({dx} {dy} {_fmt(dz)})"
    cells += _cell_line(cids[0], "0", f"{lat_geo:<14}", f"lat={spec['lat']} u={L} {params}",
                        f"{name} lattice")
    cells += _fill_lines(ranges, entries)
    cells += _cell_line(cids[1], "0", f"{win_geo:<14}", f"fill={L}{shift} u={C} {params}",
                        name)
    cells += _cell_line(cids[2], around, out_geo, f"u={C} {params}", f"{name}: around")
    if P:
        cells += _cell_line(cids[3], around, f"-{e[0]}", f"u={P} {params}",
                            f"{name}: pad beyond the window")
        cells += _cell_line(cids[4], around, f"{e[0]}", f"u={P} {params}")
    return cells, surfs


def add_lattice(text: str, spec: dict) -> Tuple[str, int]:
    """The deck with a new lattice of ``spec`` filled with its background unit; returns (text,
    universe)."""
    spec = check_spec(spec)
    _check_cells_can_be_added(text)
    cells, surfs, us = _used(text)
    m = model(text)
    if str(spec["background"]) not in m["units"]:
        raise ValueError(f"universe {spec['background']} isn't in the deck")
    top = max(us | {0})
    L, C = top + 1, top + 2
    P = top + 3 if spec["lat"] == 2 else None
    ranges = index_ranges(spec)
    inner, pad = element_positions(spec, ranges)
    entries = {q: spec["background"] for q in inner}
    entries.update({q: P for q in pad})
    cids = _next([c["id"] for c in cells], 5 if P else 3)
    sids = _next(list(surfs), (12 if spec["lat"] == 2 else 8) + (4 if spec["nz"] > 1 else 0))
    c, s = lattice_cards(spec, L, C, P, cids, sids, _imp_text(cells, None), entries)
    return _insert(text, c, s), C


def spec_of(unit: dict) -> dict:
    """The form values of a lattice the editor can rewrite."""
    s = {"name": unit["name"], "lat": unit["lat"], "pitch": unit["pitch"],
         "background": unit["background"], "around": dict(unit.get("around") or {}),
         "theta": unit.get("theta", 0)}
    (i1, i2), (j1, j2), (k1, k2) = unit["ranges"]
    if unit["lat"] == 2:
        s["rings"] = unit["rings"]
    else:
        s["nx"], s["ny"] = i2 - i1 + 1, j2 - j1 + 1
    s["nz"], s["pitch_z"] = k2 - k1 + 1, unit.get("pitch_z")
    return s


def rewritable(unit: dict) -> Optional[str]:
    """Why the editor can't rewrite a lattice's cards (None: it can)."""
    if unit["kind"] != "lattice":
        return None
    if not unit.get("editable"):
        return unit.get("why")
    if unit.get("window") is None or not unit.get("ours"):
        return "it has no window cell of the editor's kind around it (edit it in the deck)"
    if unit["lat"] == 2 and unit.get("pad") is None:
        return "its hexagonal array has no pad ring (edit it in the deck)"
    if len(unit.get("surfaces", [])) != (4 if unit["lat"] == 1 else 6):
        return "its element isn't the editor's (edit it in the deck)"
    (k1, k2) = unit["ranges"][2]
    if k2 > k1 and (unit.get("pitch_z") is None or not unit.get("k_up") or (k1, k2) != tuple(
            index_ranges({"lat": 1, "nx": 1, "ny": 1, "nz": k2 - k1 + 1})[2])):
        return "its layers aren't the editor's (edit it in the deck)"
    return None


def _replace_cards(text: str, cells: Dict[int, List[str]], surfs: Dict[int, List[str]],
                   drop_cells=(), drop_surfs=()) -> str:
    """Replace cell / surface cards by number (the new lines in their place); drop others."""
    lines, (c0, c1), (s0, s1) = _blocks(text)
    edits = []                                 # (first, last, new lines)
    for c in _cells(lines, c0, c1):
        if c["id"] in cells or c["id"] in drop_cells:
            a, b = c["card"].start, c["card"].end
            if c["id"] in drop_cells and a > 0 and lines[a - 1].startswith(HEADER):
                a -= 1
            edits.append((a, b, cells.get(c["id"], [])))
    for sid, s in _surfaces(lines, s0, s1).items():
        if sid in surfs or sid in drop_surfs:
            a, b = s["card"].start, s["card"].end
            if sid in drop_surfs and a > 0 and lines[a - 1].startswith(HEADER):
                a -= 1
            edits.append((a, b, surfs.get(sid, [])))
    for a, b, new in sorted(edits, reverse=True):
        lines[a:b + 1] = new
    return "\n".join(lines)


def _by_number(card_lines: List[str]) -> Dict[int, List[str]]:
    """The lines of each card (by number) in a list of new card lines, header comment
    lines dropped."""
    out: Dict[int, List[str]] = {}
    cur = None
    for ln in card_lines:
        if ln.startswith(HEADER):
            continue
        if ln.startswith(CONT) and cur is not None:
            out[cur].append(ln)
            continue
        cur = int(ln.split()[0])
        out[cur] = [ln]
    return out


def _unit(text: str, u: int) -> Tuple[dict, dict]:
    m = model(text)
    unit = m["units"].get(str(u))
    if unit is None:
        raise ValueError(f"universe {u} isn't in the deck")
    return m, unit


def update(text: str, u: int, spec: dict) -> str:
    """Rewrite a pin (``spec``: name, regions) or a lattice (name, pitch, size, around,
    background) in place: its cell and universe numbers stay; its elements are kept
    where they still fit."""
    m, unit = _unit(text, u)
    lines, (c0, c1), (s0, s1) = _blocks(text)
    cells, surfs, _ = _used(text)
    imp = _imp_text(cells, None)
    if unit["kind"] == "pin":
        regions = check_regions(spec.get("regions"))
        name = " ".join((spec.get("name") or unit["name"]).split())
        old_c = [r["cell"] for r in unit["regions"]]
        old_s = [r["surface"] for r in unit["regions"] if r["surface"]]
        shared = _shared_surfaces(cells, set(old_c), old_s)
        keep_s = [s for s in old_s if s not in shared]
        need_c = len(regions) - len(old_c)
        need_s = len(regions) - 1 - len(keep_s)
        if need_c > 0:
            _check_cells_can_be_added(text)
        cids = old_c[:len(regions)] + _next([c["id"] for c in cells], max(0, need_c))
        sids = keep_s[:len(regions) - 1] + _next(list(surfs), max(0, need_s))
        c, s = pin_cards(name, u, regions, cids, sids, imp)
        new_c, new_s = _by_number(c), _by_number(s)
        drop_c = [x for x in old_c if x not in new_c]
        drop_s = [x for x in keep_s if x not in new_s]
        out = _replace_cards(text, {k: v for k, v in new_c.items() if k in old_c},
                             {k: v for k, v in new_s.items() if k in keep_s}, drop_c, drop_s)
        add_c = [x for k, v in new_c.items() if k not in old_c for x in v]
        add_s = [x for k, v in new_s.items() if k not in keep_s for x in v]
        if add_c or add_s:
            out = _insert_after(out, [x for x in old_c if x in new_c], add_c,
                                [x for x in keep_s if x in new_s], add_s)
        return _rename(out, unit["name"], name)
    why = rewritable(unit)
    if why:
        raise ValueError(f"{unit['name']} can't be rewritten here: {why}")
    new = check_spec({**spec_of(unit), **spec, "lat": unit["lat"]})
    if new["lat"] == 2 and "theta" not in spec:
        new["theta"] = unit.get("theta", 0)
    L, C = unit["lattice"], unit["u"]
    P = unit.get("pad")
    old_bg = unit["background"]
    ranges = index_ranges(new)
    inner, pad = element_positions(new, ranges)
    was = elements(unit)
    shown = set(shown_elements(unit))
    k_new = range(ranges[2][0], ranges[2][1] + 1)
    k_old = layers(unit)
    entries = {}
    for k in k_new:                           # a layer kept where its k still is (one
        src = k if k in k_old else (k_old[0] if len(k_old) == 1 else None)  # layer: all)
        for q in inner:
            v = was.get((*q, src)) if q in shown and src is not None else None
            entries[(*q, k)] = new["background"] if v is None or v == old_bg else v
        entries.update({(*q, k): P for q in pad})
    lat_cell, win = unit["lat_cell"], unit["window"]
    around = unit["around"]["cell"]
    cids = [lat_cell, win, around]
    if P:
        pad_cells = [c["id"] for c in cells if c["u"] == P]
        if len(pad_cells) != 2:
            raise ValueError("its pad universe isn't the editor's (edit it in the deck)")
        cids += pad_cells
    win_cell = next(c for c in cells if c["id"] == win)
    win_planes = [s for _, s in (_signed(win_cell["geo"]) or [])]
    old_z = list(unit.get("zsurfaces") or [])
    all_s = _surfaces(lines, s0, s1)
    win_z = sorted((s for s in win_planes if _pz(all_s.get(s)) is not None),
                   key=lambda s: _pz(all_s[s]))                 # bottom, top
    if bool(old_z) != bool(win_z):
        raise ValueError("its window isn't the editor's (edit it in the deck)")
    sids = list(unit["surfaces"]) + [s for s in win_planes if s not in win_z]
    if len(sids) != (8 if new["lat"] == 1 else 12):
        raise ValueError("its window isn't the editor's (edit it in the deck)")
    drop_s = []
    if new["nz"] > 1:                          # the z planes: kept, or new ones
        zs = old_z + win_z if old_z else _next(list(surfs), 4)
        sids += zs
    else:
        drop_s = [x for x in old_z + win_z
                  if x not in _shared_surfaces(cells, set(unit["cells"]), old_z + win_z)]
    c, s = lattice_cards(new, L, C, P, cids, sids, imp, entries)
    new_s = _by_number(s)
    out = _replace_cards(text, _by_number(c), {k: v for k, v in new_s.items() if k in all_s},
                         (), drop_s)
    add_s = [x for k, v in new_s.items() if k not in all_s for x in v]
    if add_s:
        out = _insert_after(out, [], [], list(unit["surfaces"]), add_s)
    return _rename(out, unit["name"], new["name"])


def _rename(text: str, old: str, new: str) -> str:
    """The editor's header comment lines follow a unit's new name."""
    if old == new:
        return text
    lines = text.split("\n")
    for k, ln in enumerate(lines):
        if ln.startswith(f"{HEADER}{old}:") or ln == f"{HEADER}{old}":
            lines[k] = HEADER + new + ln[len(HEADER) + len(old):]
    return "\n".join(lines)


def _shared_surfaces(cells, own: set, sids: Sequence[int]) -> set:
    out = set()
    for c in cells:
        if c["id"] in own:
            continue
        g = " ".join(c["geo"])
        for s in sids:
            if re.search(rf"(?<![\d.]){s}(?![\d])", g):
                out.add(s)
    return out


def _insert_after(text, cell_ids, cell_lines, surf_ids, surf_lines) -> str:
    """New cards after the last of a unit's cells / surfaces (the blocks' ends if none)."""
    lines, (c0, c1), (s0, s1) = _blocks(text)
    ends = [c["card"].end + 1 for c in _cells(lines, c0, c1) if c["id"] in cell_ids]
    at_c = max(ends) if ends else c1
    ends = [s["card"].end + 1 for sid, s in _surfaces(lines, s0, s1).items() if sid in surf_ids]
    at_s = max(ends) if ends else s1
    lines[at_s:at_s] = surf_lines
    lines[at_c:at_c] = cell_lines
    return "\n".join(lines)


# ------------------------------------------------------------------ elements
_FILL_PARAM = re.compile(r"(?i)(?<![\w*])\*?fill\s*=\s*.*?(?=\s+\*?[A-Za-z][\w:,/]*\s*=|$)")


def _rewrite_fill(text: str, lat_cell: int, ranges, entries) -> str:
    lines, (c0, c1), _ = _blocks(text)
    c = next((x for x in _cells(lines, c0, c1) if x["id"] == lat_cell), None)
    if c is None:
        raise ValueError(f"cell {lat_cell} not found")
    card = c["card"]
    n_head = 2 if c["mat"] else 1
    rest = " ".join(card.tokens[n_head + len(c["geo"]):])
    rest = _FILL_PARAM.sub(" ", rest)
    head = _cell_line(lat_cell, " ".join(card.tokens[:n_head]), f"{' '.join(c['geo']):<14}",
                      " ".join(rest.split()), card.comment)
    new = head + _fill_lines(ranges, entries)
    lines[card.start:card.end + 1] = new
    return "\n".join(lines)


def place(text: str, u: int, changes: Dict[Tuple[int, int], int], k=None) -> str:
    """Put universes in a lattice's elements (``changes`` {(i, j): universe}) of layer
    ``k`` ("all": every layer; None: a lattice of one layer)."""
    m, unit = _unit(text, u)
    if unit["kind"] != "lattice":
        raise ValueError(f"{unit['name']} isn't a lattice")
    if not unit.get("editable"):
        raise ValueError(f"{unit['name']} can't be edited here: {unit['why']}")
    shown = set(shown_elements(unit))
    bad = [q for q in changes if q not in shown]
    if bad:
        raise ValueError(f"element {bad[0]} isn't in {unit['name']}")
    for v in set(changes.values()):
        if v == unit["lattice"] or v == unit["u"]:
            raise ValueError(f"{unit['name']} can't go inside itself")
        if str(v) not in m["units"]:
            raise ValueError(f"universe {v} isn't in the deck")
        if unit["u"] in m["units"][str(v)].get("inside", []) or \
                unit["lattice"] in m["units"][str(v)].get("inside", []):
            raise ValueError(f"{m['units'][str(v)]['name']} holds {unit['name']}: it can't "
                             f"go inside it")
    ks = layers(unit)
    if k is None:
        if len(ks) > 1:
            raise ValueError(f"{unit['name']} has {len(ks)} layers: say which (or all)")
        k = ks[0]
    targets = ks if k == "all" else [int(k)]
    if any(t not in ks for t in targets):
        raise ValueError(f"{unit['name']} has no layer {k}")
    ent = elements(unit)
    for t in targets:
        ent.update({(*q, t): v for q, v in changes.items()})
    return _rewrite_fill(text, unit["lat_cell"], unit["ranges"], ent)


def set_background(text: str, u: int, bg: int) -> str:
    """The lattice's background (the most common element, in every layer) becomes ``bg``."""
    m, unit = _unit(text, u)
    old = unit.get("background")
    if bg == old:
        return text
    shown = set(shown_elements(unit))
    ent = elements(unit)
    ent.update({q: bg for q, v in ent.items() if v == old and q[:2] in shown})
    return _rewrite_fill(text, unit["lat_cell"], unit["ranges"], ent)


def orbit(unit: dict, i: int, j: int, mirror: str = "none") -> List[Tuple[int, int]]:
    """Element (i, j) and its images under the lattice's mirror symmetry: "quarter" /
    "eighth" (square), "sixth" (hexagonal: turned by 60° about the centre)."""
    out = [(i, j)]
    if mirror in ("quarter", "eighth") and unit["lat"] == 1:
        (i1, i2), (j1, j2), _ = unit["ranges"]
        si, sj = i1 + i2, j1 + j2
        out = [(i, j), (si - i, j), (i, sj - j), (si - i, sj - j)]
        if mirror == "eighth" and i2 - i1 == j2 - j1:
            ti, tj = (i - si / 2), (j - sj / 2)
            a, b = round(si / 2 + tj), round(sj / 2 + ti)
            out += [(a, b), (si - a, b), (a, sj - b), (si - a, sj - b)]
    elif mirror == "sixth" and unit["lat"] == 2:
        q = (i, j)
        out = []
        for _ in range(6):
            out.append(q)
            q = (-q[1], q[0] + q[1])
    shown = set(shown_elements(unit))
    seen, res = set(), []
    for q in out:
        if q in shown and q not in seen:
            seen.add(q)
            res.append(q)
    return res


# ------------------------------------------------------------------ into the deck
def fill_cell(text: str, cell: int, u: int) -> str:
    """Fill a cell of the real world with universe ``u`` (the cell becomes void)."""
    m, unit = _unit(text, u)
    lines, (c0, c1), _ = _blocks(text)
    c = next((x for x in _cells(lines, c0, c1) if x["id"] == cell), None)
    if c is None:
        raise ValueError(f"cell {cell} not found")
    if c["u"] or c["lat"] or c["like"]:
        raise ValueError(f"cell {cell} isn't a plain cell of the real world")
    text = D.set_cell_material(text, cell, 0, None)
    lines, (c0, c1), _ = _blocks(text)
    c = next(x for x in _cells(lines, c0, c1) if x["id"] == cell)
    card = c["card"]
    body = " ".join([str(cell)] + card.tokens)
    body = _FILL_PARAM.sub(" ", body).split()
    new = D.syntax.wrap(" ".join(body[:2]), body[2:] + [f"fill={u}"], card.comment)
    lines[card.start:card.end + 1] = new
    return "\n".join(lines)


def default_box(m: dict, u: int, text: str = "") -> Tuple[float, float, float]:
    """(half-width, bottom z, top z) of a box around unit ``u`` at the origin: a lattice's
    window (a hexagon's corners inside), a pin 1.26 × its outer radius, a stack its zones
    (and as much again below and above), anything else 10 cm; 100 cm tall — kept inside
    the world's bounds (with ``text``)."""
    units = m["units"]
    unit = units.get(str(u)) or {}
    z0, z1 = -50.0, 50.0
    if unit.get("kind") == "stack":
        hs = [z["hi"] for z in unit["zones"][:-1]]
        if len(hs) >= 2:
            dz = hs[1] - hs[0]
            z0, z1 = hs[0] - dz, hs[-1] + dz
        unit = units.get(str(unit.get("base"))) or {}
    half = 10.0
    if height(unit):                           # a lattice of layers: its height
        z0, z1 = height(unit)
    if unit.get("kind") == "lattice" and unit.get("width"):
        half = unit["width"] / (SQ3 if unit["lat"] == 2 else 2)
    elif unit.get("kind") == "pin":
        half = 1.26 * unit["regions"][-2]["r"]
    if text:
        try:
            from ..siblings import ensure_path
            ensure_path()
            from . import csg_model
            b = csg_model(text).guess_bounds(pad=0.0)
            lo, hi = b[4], b[5]
            if hi > lo:
                z0 = max(z0, lo + 0.05 * (hi - lo))
                z1 = min(z1, hi - 0.05 * (hi - lo))
        except Exception:                        # noqa: BLE001 - no bounds: keep ±50
            pass
        half, z0, z1 = _fitted(text, half, z0, z1)
    return float(f"{half:.6g}"), float(f"{z0:.6g}"), float(f"{z1:.6g}")


def _fitted(text: str, half: float, z0: float, z1: float):
    """The box made to fit inside the world: lower first (a wide unit in a round world
    reaches out at the box's top and bottom corners: the unit keeps its width), then
    narrower too if lowering alone can't (a unit wider than the world)."""
    if _box_in_world(text, half, z0, z1):
        return half, z0, z1
    zc = 0.5 * (z0 + z1)
    for k in range(1, 30):                       # lower, down to 5 % of the height
        f = 0.9 ** k
        if f < 0.05:
            break
        a, b = zc + (z0 - zc) * f, zc + (z1 - zc) * f
        if _box_in_world(text, half, a, b):
            return half, a, b
    for k in range(1, 40):                       # then narrower and lower together
        f = 0.9 ** k
        if _box_in_world(text, half * f, zc + (z0 - zc) * f, zc + (z1 - zc) * f):
            return half * f, zc + (z0 - zc) * f, zc + (z1 - zc) * f
    return half, z0, z1


def _box_in_world(text: str, half: float, z0: float, z1: float) -> bool:
    """Whether a box at the origin lies in the world: every sample point (7³) in a live
    cell of the real world."""
    try:
        import numpy as np
        from ..siblings import ensure_path
        ensure_path()
        from mcnpcsg.evaluate import PointEval

        from . import csg_model
        model = csg_model(text)
        g = np.linspace(-0.999, 0.999, 7)
        X, Y, Z = np.meshgrid(half * g, half * g, z0 + (z1 - z0) * (g + 1) / 2, indexing="ij")
        ev = PointEval(model, X.ravel(), Y.ravel(), Z.ravel())
        dead = {c["id"] for c in D.parse(text)["cells"] if c.get("imp0")}
        n = 0
        for c in model.cells.values():
            if c.universe == 0 and not c.dead and c.ast is not None and c.id not in dead:
                n += int(np.asarray(ev.cell_region(c), bool).sum())
        return n >= X.size
    except Exception:                            # noqa: BLE001 - can't tell: as it is
        return True


def fill_new_box(text: str, u: int, half: float, z0: float, z1: float,
                 auto: bool = False) -> Tuple[str, int]:
    """Put universe ``u`` in the real world in a new cell: a box (RPP) ``half`` cm either
    side of the z axis from ``z0`` to ``z1``, cut out of the cells it overlaps (found by
    sampling the box). Returns (text, the new cell). ``auto``: the box the editor keeps
    around the largest unit (``auto_place``), marked as such in its header."""
    m, unit = _unit(text, u)
    try:
        half, z0, z1 = float(half), float(z0), float(z1)
    except (TypeError, ValueError):
        raise ValueError("give the box's half-width and its bottom and top (cm)") from None
    if half <= 0 or z1 <= z0:
        raise ValueError("the box needs a half-width above 0 and a top above its bottom")
    _check_cells_can_be_added(text)
    import numpy as np
    from ..siblings import ensure_path
    ensure_path()
    from mcnpcsg.evaluate import PointEval

    from . import csg_model
    model = csg_model(text)
    g = np.linspace(-0.999, 0.999, 7)
    X, Y, Z = np.meshgrid(half * g, half * g, z0 + (z1 - z0) * (g + 1) / 2, indexing="ij")
    ev = PointEval(model, X.ravel(), Y.ravel(), Z.ravel())
    hit, n_in = [], 0
    for c in model.cells.values():
        if c.universe == 0 and not c.dead and c.ast is not None:
            k = int(np.asarray(ev.cell_region(c), bool).sum())
            if k:
                hit.append(c.id)
                n_in += k
    if n_in < X.size:
        raise ValueError("part of the box is outside the world (or in no cell): make the "
                         "box smaller or the world bigger")
    parsed = {c["id"]: c for c in D.parse(text)["cells"]}
    lines, (c0, c1), _ = _blocks(text)
    cells = {c["id"]: c for c in _cells(lines, c0, c1)}
    for cid in hit:
        if parsed.get(cid, {}).get("imp0"):
            raise ValueError(f"the box reaches into cell {cid}, outside the world (zero "
                             f"importance): make the box smaller or the world bigger")
        c = cells.get(cid)
        if c is None or c["like"] or c["lat"] or c["fill"]:
            raise ValueError(f"the box overlaps cell {cid}, which isn't a plain cell (it "
                             f"holds a universe or is LIKE … BUT): place it by hand")
    cs, surfs, _ = _used(text)
    sid = _next(list(surfs), 1)[0]
    new_c = _next([c["id"] for c in cs], 1)[0]
    for cid in sorted(hit, key=lambda i: -cells[i]["card"].start):      # bottom up
        c = cells[cid]
        card = c["card"]
        n_head = 2 if c["mat"] else 1
        geo = " ".join(c["geo"])
        geo = f"({geo}) {sid}" if any(ch in geo for ch in ":#") else f"{geo} {sid}"
        rest = " ".join(card.tokens[n_head + len(c["geo"]):])
        lines[card.start:card.end + 1] = _cell_line(cid, " ".join(card.tokens[:n_head]),
                                                    f"{geo:<14}", rest, card.comment)
    text = "\n".join(lines)
    imp = _imp_text(cs, None)
    name = unit["name"]
    cell_lines = [f"{HEADER}{AUTO + ': ' if auto else ''}{name} in the world"] + _cell_line(
        new_c, "0", f"-{sid:<13}", f"fill={u} {imp}".strip(), f"holds {name}")
    surf = [f"{sid:<6} rpp {_fmt(-half)} {_fmt(half)} {_fmt(-half)} {_fmt(half)} "
            f"{_fmt(z0)} {_fmt(z1)}  $ around {name}"[:D.syntax.WIDTH]]
    return _insert_after(text, hit, cell_lines, [], surf), new_c


# ------------------------------------------------------------------ the automatic box
AUTO = "auto box"           # in the header of the box the editor keeps around the largest unit
_AUTO_HEAD = re.compile(rf"(?im)^{re.escape(HEADER)}{AUTO}: ")


def top_unit(m: dict) -> Optional[int]:
    """The largest structure: of the units nothing else holds, the one whose box is
    widest (a tie: the newest)."""
    units = m.get("units", {})
    held = {v for x in units.values() for v in x.get("uses", [])}
    tops = [int(k) for k, x in units.items()
            if int(k) not in held and x.get("kind") in ("pin", "lattice", "stack")]
    if not tops:
        return None
    return max(tops, key=lambda k: (default_box(m, k)[0], k))


def auto_box(text: str) -> Optional[dict]:
    """The automatic box, if the deck has one: {cell, surface, u}."""
    lines, (c0, c1), _ = _blocks(text)
    heads = [i for i in range(c0, c1) if _AUTO_HEAD.match(lines[i])]
    if not heads:
        return None
    c = next((x for x in _cells(lines, c0, c1) if x["card"].start > heads[0]), None)
    u = (c or {}).get("fill") and c["fill"].get("single")
    if not u or len(c["geo"]) != 1 or not re.fullmatch(r"-\d+", c["geo"][0]):
        return None
    return {"cell": c["id"], "surface": int(c["geo"][0][1:]), "u": int(u)}


def remove_box(text: str, box: dict) -> str:
    """A box cell taken out: its header, its card, its surface, and its surface from the
    cells it was cut out of (``(geometry) s`` / ``geometry s`` back to ``geometry``)."""
    sid = box["surface"]
    lines, (c0, c1), (s0, s1) = _blocks(text)
    cells = _cells(lines, c0, c1)
    edits = []                                   # (start, end, new lines), bottom up
    for c in cells:
        card = c["card"]
        if c["id"] == box["cell"]:              # (with its header line)
            head = card.start > c0 and lines[card.start - 1].startswith(HEADER)
            edits.append((card.start - head, card.end, []))
            continue
        geo = " ".join(c["geo"])
        m = re.fullmatch(rf"\((.*)\)\s+{sid}", geo) or re.fullmatch(rf"(.*\S)\s+{sid}", geo)
        if m is None or c["u"]:
            continue
        n_head = 2 if c["mat"] else 1
        rest = " ".join(card.tokens[n_head + len(c["geo"]):])
        edits.append((card.start, card.end, _cell_line(
            c["id"], " ".join(card.tokens[:n_head]), f"{m.group(1):<14}", rest, card.comment)))
    surf = _surfaces(lines, s0, s1).get(sid)
    if surf is not None:
        edits.append((surf["card"].start, surf["card"].end, []))
    for a, b, new in sorted(edits, key=lambda e: -e[0]):
        lines[a:b + 1] = new
    return "\n".join(lines)


def auto_place(text: str) -> Tuple[str, str]:
    """(text, note): the largest structure in a box at the origin, made as soon as there
    is one and kept around the largest as units are added (moved, resized to fit inside
    the world). Left alone once a unit has been placed by hand (a cell of the world holds
    one) or when nothing can be placed."""
    m = model(text)
    box = auto_box(text)
    by_hand = [c for c in m.get("real", []) if c.get("fill") and
               (box is None or c["id"] != box["cell"])]
    if by_hand:
        return text, ""
    u = top_unit(m)
    if u is None:
        return (remove_box(text, box), "the automatic box went (nothing to hold)") \
            if box else (text, "")
    half, z0, z1 = default_box(m, u, text)
    if box and box["u"] == u and _box_size(text, box["surface"]) == (half, z0, z1):
        return text, ""
    base = remove_box(text, box) if box else text
    name = m["units"][str(u)]["name"]
    for k in range(25):                          # shrunk until it fits inside the world
        f = 0.9 ** k
        try:
            out, c = fill_new_box(base, u, half * f, z0 * f, z1 * f, auto=True)
        except ValueError as e:
            if "outside the world" in str(e):
                continue
            return text, f"{name} could not be placed automatically: {e}"
        note = (f"{name} is in the world in cell {c}, a box {2 * half * f:.4g} cm across "
                f"(z {z0 * f:.4g} to {z1 * f:.4g})")
        if half * f < default_box(m, u)[0] * 0.999:  # narrower than the unit
            note += " — cut to fit inside the world: make the world bigger to hold all of it"
        return out, note + "; Put it in the world moves it elsewhere"
    return text, f"{name} could not be placed automatically: the world is too small"


def _box_size(text: str, sid: int):
    lines, _, (s0, s1) = _blocks(text)
    v = (_surfaces(lines, s0, s1).get(sid) or {}).get("vals") or []
    if len(v) != 6:
        return None
    return tuple(float(f"{x:.6g}") for x in (v[1], v[4], v[5]))


def delete(text: str, u: int) -> str:
    """Take a unit out of the deck (its cells, the surfaces nothing else uses); refused
    while anything holds it."""
    m, unit = _unit(text, u)
    holders = [x["name"] for x in m["units"].values() if u in x.get("uses", [])]
    holders += [f"cell {c['id']}" for c in m["real"] if c["fill"] == u]
    if holders:
        raise ValueError(f"{unit['name']} is in {', '.join(holders[:4])}: take it out first")
    cells, surfs, _ = _used(text)
    gone = set(unit["cells"])
    if unit["kind"] == "lattice" and unit.get("pad"):
        others = [x for x in m["units"].values() if x["u"] != u and unit["pad"] in x.get("uses", [])]
        if not others:
            gone |= {c["id"] for c in cells if c["u"] == unit["pad"]}
    used_by_rest = set()
    mine = set()
    for c in cells:
        ids = {s for _, s in (_signed(c["geo"]) or [])} | {
            int(x) for x in re.findall(r"(?<![#\d.])(\d+)", " ".join(c["geo"]))}
        (mine if c["id"] in gone else used_by_rest).update(ids)
    return _replace_cards(text, {}, {}, gone, (mine - used_by_rest) & set(surfs))


def deck_lines(text: str, u: int) -> List[str]:
    """The cell and surface cards of a unit, for the preview."""
    m, unit = _unit(text, u)
    lines, (c0, c1), (s0, s1) = _blocks(text)
    cells = _cells(lines, c0, c1)
    ids = set(unit["cells"])
    if unit["kind"] == "lattice" and unit.get("pad"):
        ids |= {c["id"] for c in cells if c["u"] == unit["pad"]}
    out, sids = [], []
    for c in cells:
        if c["id"] in ids:
            out += lines[c["card"].start:c["card"].end + 1]
            for x in re.findall(r"(?<![#\d.])(\d+)", " ".join(c["geo"])):
                if int(x) not in sids:
                    sids.append(int(x))
    surfs = _surfaces(lines, s0, s1)
    for s in sorted(sids):
        if s in surfs:
            out += lines[surfs[s]["card"].start:surfs[s]["card"].end + 1]
    return out
