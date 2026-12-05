"""Every placement of a repeated structure gets its own cells.

A universe placed many times (a pin in every element of a lattice, an assembly in a core)
has one set of cells for all its placements, so a quantity of one of its cells (a tally, a
material that depletes) is the average over all of them. Depleting each placement on its own
needs each to have its own cells:

    text, report = unfold(text, materials={1, 2})
    shared(text, materials) -> [{universe, placements, cells}]   what unfolding would split

Universes are followed down from the real world (universe 0), cards in deck order. The first
placement of a universe keeps it; each later placement gets a copy: a new universe number and
new cell numbers (#n and LIKE n BUT inside the copy renumbered with it), and the cells that
place it (FILL=u, or an element of a lattice's FILL array) name the copy. Copies are made
all the way down, so the pins of a copied assembly are copied too. Only universes that hold
a cell of one of ``materials`` (at any depth) are split; the rest stay shared. The copies
are written at the end of the cell block, each under a comment line saying what it is.

Per-cell data cards (IMP:N, VOL …) get each new cell's value (its original's). A lattice
FILL array is written out element by element. Not done (``ValueError``): U, FILL, LAT or
TRCL in the data block, and FILL arrays with a transformation per element. Lattice elements
filled with the lattice's own universe are the lattice cell itself: they aren't split.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .. import deck as D
from ..deck import cardio
from ..deck.refs import references

LIMIT = 200_000                 # new cells at most
HEADER = "c ---- "
_KEY = re.compile(r"(?<![\w:,/=])(\*?[A-Za-z]+(?::[A-Za-z,/]+)?)\s*=\s*")
_RANGES = re.compile(r"^\s*(-?\d+)\s*:\s*(-?\d+)\s+(-?\d+)\s*:\s*(-?\d+)\s+(-?\d+)\s*:\s*"
                     r"(-?\d+)\s*(.*)$", re.S)
_SINGLE = re.compile(r"^\s*(\d+)\s*(\(.*\))?\s*$", re.S)
_COMPLEMENT = re.compile(r"(?<![\w.])#(\d+)")
_STRUCTURE = {"U", "FILL", "*FILL", "LAT", "TRCL", "*TRCL"}


@dataclass
class _Cell:
    id: int
    card: object                          # deck.syntax.Card
    head: List[str]                       # mat rho geometry …, or LIKE n BUT
    pairs: List[List[str]]                # [[key as written, value]], the card's own
    like: Optional[int] = None
    eff: Dict[str, str] = field(default_factory=dict)   # KEY -> value, LIKE resolved
    mat: int = 0

    def get(self, key: str) -> Optional[str]:
        return self.eff.get(key)

    @property
    def universe(self) -> int:
        v = self.get("U")
        try:
            return abs(int(float(v))) if v is not None else 0
        except ValueError:
            return 0

    @property
    def fill_key(self) -> Optional[str]:
        return "*FILL" if "*FILL" in self.eff else ("FILL" if "FILL" in self.eff else None)


def _split(tokens: Sequence[str]) -> Tuple[str, List[List[str]]]:
    parts = _KEY.split(" ".join(tokens))
    return parts[0], [[k, v.strip()] for k, v in zip(parts[1::2], parts[2::2])]


def _read(text: str) -> Tuple[object, List[_Cell]]:
    b = D.syntax.blocks(text)
    out: List[_Cell] = []
    for c in D.syntax.cards(b.lines, *b.cells):
        try:
            cid = int(c.name) if c.number is None else None
        except ValueError:
            cid = None
        if cid is None:
            try:
                cid = int(b.lines[c.start].split()[0])
            except (ValueError, IndexError):
                continue
        t = c.tokens
        if t and t[0].upper() == "LIKE":
            k = next((i for i, x in enumerate(t) if x.upper() == "BUT"), len(t))
            _, pairs = _split(t[k + 1:])
            try:
                like = int(t[1])
            except (ValueError, IndexError):
                continue
            out.append(_Cell(cid, c, list(t[:k + 1]), pairs, like))
            continue
        try:
            mat = int(t[0])
        except (ValueError, IndexError):
            continue
        rest = t[2:] if mat else t[1:]
        k = next((i for i, tok in enumerate(rest) if D.syntax.PARAM_START.match(tok)), len(rest))
        _, pairs = _split(rest[k:])
        out.append(_Cell(cid, c, list(t[:len(t) - len(rest) + k]), pairs, mat=mat))
    by_id = {c.id: c for c in out}

    def resolve(c: _Cell, seen=()):
        if c.eff or c.id in seen:
            return
        own = {k.upper(): v for k, v in c.pairs}
        if c.like is None:
            c.eff = own
            return
        src = by_id.get(c.like)
        if src is None:
            c.eff = own
            return
        resolve(src, seen + (c.id,))
        c.eff = {**src.eff, **own}
        c.mat = src.mat
        if "MAT" in own:
            try:
                c.mat = int(own["MAT"])
            except ValueError:
                pass
    for c in out:
        resolve(c)
    return b, out


def _check_data_block(text: str) -> None:
    b = D.syntax.blocks(text)
    if b.data is None:
        return
    for c in D.syntax.cards(b.lines, *b.data):
        head = (c.prefix if c.prefix == "*" else "") + c.name
        if head in _STRUCTURE and c.number is None:
            raise ValueError(f"the deck gives {head} in the data block: put it on the cell "
                             "cards to split the repeated structures")


def _fill(value: str):
    """('single', u, transform text) or ('array', ranges, entries) or ('?', why)."""
    m = _RANGES.match(value)
    if m:
        a = [int(m.group(k)) for k in range(1, 7)]
        ranges = [(a[0], a[1]), (a[2], a[3]), (a[4], a[5])]
        body = m.group(7)
        if "(" in body:
            return ("?", "its FILL array gives elements a transformation")
        ent = []
        for t in body.split():
            r = re.fullmatch(r"(\d*)[rR]", t)
            if r and ent:
                ent += [ent[-1]] * int(r.group(1) or 1)
            elif re.fullmatch(r"[+-]?\d+", t):
                ent.append(abs(int(t)))
            else:
                return ("?", f"its FILL array has '{t}'")
        n = 1
        for lo, hi in ranges:
            n *= hi - lo + 1
        if len(ent) != n:
            return ("?", f"its FILL array has {len(ent)} entries for {n} elements")
        return ("array", ranges, ent)
    s = _SINGLE.match(value)
    if s:
        return ("single", int(s.group(1)), s.group(2) or "")
    return ("?", f"FILL={value.strip()} isn't read")


def _index(ranges, n: int) -> Tuple[int, int, int]:
    (i1, i2), (j1, j2), (k1, _) = ranges
    ni, nj = i2 - i1 + 1, j2 - j1 + 1
    return i1 + n % ni, j1 + (n // ni) % nj, k1 + n // (ni * nj)


class _Tree:
    def __init__(self, text: str, materials: Optional[Iterable[int]]):
        _check_data_block(text)
        self.text = text
        self.b, self.cells = _read(text)
        self.by_id = {c.id: c for c in self.cells}
        self.by_u: Dict[int, List[_Cell]] = {}
        for c in self.cells:
            self.by_u.setdefault(c.universe, []).append(c)
        self.deplete = (set(materials) if materials is not None
                        else {c.mat for c in self.cells if c.mat})
        self._rel: Dict[int, bool] = {}
        self.notes: List[str] = []

    def children(self, c: _Cell) -> List[int]:
        k = c.fill_key
        if not k:
            return []
        f = _fill(c.eff[k])
        if f[0] == "single":
            return [f[1]]
        if f[0] == "array":
            return sorted(set(f[2]) - {0, c.universe})
        return []

    def relevant(self, u: int, seen=()) -> bool:
        if u in self._rel:
            return self._rel[u]
        if u in seen:
            return False
        r = False
        for c in self.by_u.get(u, []):
            if c.mat in self.deplete or any(self.relevant(k, seen + (u,))
                                            for k in self.children(c)):
                r = True
                break
        self._rel[u] = r
        return r


def shared(text: str, materials: Optional[Iterable[int]] = None) -> List[dict]:
    """The universes holding a cell of ``materials`` that are placed more than once:
    [{universe, placements, cells (theirs of those materials)}]."""
    t = _Tree(text, materials)
    count: Dict[int, int] = {}
    seen = [0]

    def walk(u: int, depth: int) -> None:
        if depth > 40:
            raise ValueError("universes nest more than 40 deep (a cycle?)")
        for c in t.by_u.get(u, []):
            k = c.fill_key
            if not k:
                continue
            f = _fill(c.eff[k])
            kids = [f[1]] if f[0] == "single" else (
                [e for e in f[2] if e not in (0, c.universe)] if f[0] == "array" else [])
            for e in kids:
                if t.relevant(e):
                    count[e] = count.get(e, 0) + 1
                    seen[0] += 1
                    if seen[0] < LIMIT:
                        walk(e, depth + 1)
    walk(0, 0)
    out = []
    for u, n in sorted(count.items()):
        cells = [c.id for c in t.by_u.get(u, []) if c.mat in t.deplete]
        if n > 1 and cells:
            out.append({"universe": u, "placements": n, "cells": cells})
    return out


PER = "per placement"            # a placement's own copy (unless it is the first)


class _Engine:
    """Claims universes top-down from the real world and copies them where the policy says:
    ``zone`` None (shared: as written), PER (every placement its own) or a zone id (one copy
    of each universe per zone, for the elements of the ``level`` lattice in it)."""

    def __init__(self, text, materials, limit, level=None, zone_of=None):
        self.t = t = _Tree(text, materials)
        self.text, self.limit, self.level, self.zone_of = text, limit, level, zone_of
        self.next_cell = (max(t.by_id, default=0) // 1000 + 1) * 1000 + 1
        used_u = {c.universe for c in t.cells}
        for c in t.cells:
            used_u.update(t.children(c))
        self.state = {"cell": self.next_cell, "u": max(used_u, default=0) + 1, "copies": 0}
        self.claimed: Set[int] = set()
        self.visited: Set[int] = set()
        self.memo: Dict[tuple, int] = {}
        self.rewritten: Dict[int, List[str]] = {}
        self.groups: List[List[str]] = []
        self.source: Dict[int, int] = {}
        self.odd: Set[str] = set()
        self.zone_cells: Dict[object, Set[int]] = {}
        self.elements: Dict[int, dict] = {}

    def claim(self, u: int, zone, where: str, depth: int) -> int:
        t = self.t
        if depth > 40:
            raise ValueError("universes nest more than 40 deep (a cycle?)")
        if u == 0 or not t.relevant(u):
            return u
        if zone is None:                                  # shared: as written, looked into
            if u not in self.visited:
                self.visited.add(u)
                self.claimed.add(u)
                for c in t.by_u.get(u, []):
                    self.place(c, None, u, None, depth)
            return u
        if zone is not PER and (zone, u) in self.memo:
            return self.memo[(zone, u)]
        cells = t.by_u.get(u, [])
        if u not in self.claimed:
            self.claimed.add(u)
            if zone is not PER:
                self.memo[(zone, u)] = u
                self.zone_cells.setdefault(zone, set()).update(c.id for c in cells)
            for c in cells:
                self.place(c, None, u, zone, depth)
            return u
        new = self.state["u"]
        self.state["u"] += 1
        self.state["copies"] += 1
        if self.state["cell"] + len(cells) - self.next_cell > self.limit:
            raise ValueError(f"the copies would be more than {self.limit:,} cells")
        idmap = {}
        for c in cells:
            idmap[c.id] = self.state["cell"]
            self.state["cell"] += 1
        if zone is not PER:
            self.memo[(zone, u)] = new
            self.zone_cells.setdefault(zone, set()).update(idmap.values())
        group = [f"{HEADER}universe {new}: universe {u} {where} (written by the MCNP suite)"]
        self.groups.append(group)
        for c in cells:
            group += self.place(c, idmap, new, zone, depth)
        return new

    def new_fill(self, c: _Cell, cid: int, own_u: int, zone, depth: int) -> Optional[str]:
        t = self.t
        k = c.fill_key
        if not k:
            return None
        f = _fill(c.eff[k])
        if f[0] == "?":
            if t.relevant(c.universe) or any(t.relevant(x) for x in t.children(c)):
                self.odd.add(f"cell {c.id}: {f[1]}, so what it holds isn't split")
            return None
        if f[0] == "single":
            u = self.claim(f[1], zone, f"in cell {cid}", depth + 1)
            return f"{u} {f[2]}".strip()
        ranges, ent = f[1], f[2]
        at_level = zone is None and self.level is not None and cid == self.level
        out = []
        for n, e in enumerate(ent):
            if e == c.universe:
                out.append(own_u)
                if c.mat in t.deplete:
                    self.odd.add(f"cell {c.id}: lattice elements of its own universe are the "
                                 "lattice cell itself, one cell for them all")
            elif e == 0:
                out.append(0)
            else:
                i, j, kk = _index(ranges, n)
                z = zone
                if at_level and t.relevant(e):
                    z = self.zone_of(n) if self.zone_of else n
                    self.elements[n] = {"design": e, "zone": z, "index": (i, j, kk)}
                where = f"in cell {cid} [{i} {j} {kk}]" + (f" (zone {z})" if at_level else "")
                out.append(self.claim(e, z, where, depth + 1))
        head = " ".join(f"{lo}:{hi}" for lo, hi in ranges)
        return head + " " + " ".join(str(x) for x in out)

    def place(self, c: _Cell, idmap, own_u: int, zone, depth: int) -> List[str]:
        """The original cell (idmap None: rewritten if what it holds changed) or its copy."""
        cid = c.id if idmap is None else idmap[c.id]
        fill = self.new_fill(c, cid, own_u, zone, depth)
        k = c.fill_key
        changed = fill is not None and fill.split() != c.eff[k].split()
        if idmap is None:
            if changed:
                self.rewritten[c.id] = _card(c, cid, None, k, fill, None)
            return []
        self.source[cid] = c.id
        return _card(c, cid, own_u, k, fill, idmap)

    def run(self, zone) -> Tuple[str, dict]:
        t = self.t
        for c in t.by_u.get(0, []):
            self.place(c, None, 0, zone, 0)
        notes = sorted(self.odd)
        rep = {"universes": self.state["copies"], "cells": len(self.source),
               "source": dict(self.source), "notes": notes, "elements": self.elements,
               "zones": {z: sorted(v) for z, v in self.zone_cells.items()}}
        if not self.groups and not self.rewritten:
            return self.text, rep
        lines = list(t.b.lines)
        for cid in sorted(self.rewritten, key=lambda i: -t.by_id[i].card.start):
            card = t.by_id[cid].card
            drop = [ln for ln in range(card.start, card.end + 1)
                    if D.syntax.COMMENT.match(lines[ln])]
            lines[card.start:card.end + 1] = self.rewritten[cid] + [lines[ln] for ln in drop]
        stop = t.b.cells[1] + (len(lines) - len(t.b.lines))
        lines[stop:stop] = [ln for g in self.groups for ln in g]
        out = "\n".join(lines)
        out, extended = _per_cell_cards(out, self.source)
        if extended:
            notes.append("per-cell data cards given the new cells' values: "
                         + ", ".join(extended))
        notes += _tally_notes(self.text, self.source)
        return out, rep


def unfold(text: str, materials: Optional[Iterable[int]] = None,
           limit: int = LIMIT) -> Tuple[str, dict]:
    """The deck with every placement of a universe holding one of ``materials`` (all
    materials when None) in cells of its own, and a report: {universes (copies made),
    cells (new cells), source {new cell: original}, notes}."""
    _check_data_block(text)
    e = _Engine(text, materials, limit)
    if not e.t.cells:
        return text, {"universes": 0, "cells": 0, "source": {}, "notes": []}
    return e.run(PER)


def unfold_zones(text: str, level: int, zone_of=None, materials=None,
                 limit: int = LIMIT) -> Tuple[str, dict]:
    """The deck with the elements of lattice cell ``level`` grouped into zones: the elements
    of one zone share one copy of each universe below them (the first zone keeps the
    originals); everything else stays as written. ``zone_of(n)``: the zone of the n-th entry
    of the lattice's FILL array (None: every element its own zone). Report: {elements {n:
    {design, zone, index (i, j, k)}}, zones {zone: its cells}, source {new cell: original},
    universes, cells, notes}."""
    _check_data_block(text)
    e = _Engine(text, materials, limit, level=level, zone_of=zone_of)
    cell = e.t.by_id.get(level)
    if cell is None or not cell.fill_key or _fill(cell.eff[cell.fill_key])[0] != "array":
        raise ValueError(f"cell {level} isn't a lattice with a FILL array")
    if multiplicity(text).get(level, 0) != 1:
        raise ValueError(f"lattice cell {level} is placed more than once: zone its parent")
    return e.run(None)


def multiplicity(text: str) -> Dict[int, int]:
    """How many times each cell is placed in the problem (1 for a cell of the real world;
    a universe's cells as many times as the universe is, nested placements multiplied)."""
    t = _Tree(text, None)
    edges: Dict[int, Dict[int, int]] = {}
    for c in t.cells:
        k = c.fill_key
        if not k:
            continue
        f = _fill(c.eff[k])
        kids = [f[1]] if f[0] == "single" else (
            [e for e in f[2] if e not in (0, c.universe)] if f[0] == "array" else [])
        for e in kids:
            edges.setdefault(c.universe, {})
            edges[c.universe][e] = edges[c.universe].get(e, 0) + 1
    mult: Dict[int, int] = {0: 1}
    indeg: Dict[int, int] = {}
    for u, kids in edges.items():
        for k in kids:
            indeg[k] = indeg.get(k, 0) + 1
    ready = [u for u in set(edges) | {0} if indeg.get(u, 0) == 0]
    while ready:
        u = ready.pop()
        for k, n in edges.get(u, {}).items():
            mult[k] = mult.get(k, 0) + mult.get(u, 0) * n
            indeg[k] -= 1
            if indeg[k] == 0:
                ready.append(k)
    return {c.id: mult.get(c.universe, 0) for c in t.cells}


def levels(text: str, materials: Optional[Iterable[int]] = None) -> List[dict]:
    """The lattices whose elements hold a depleting material and that are placed once,
    outermost first: [{cell, universe, elements (that hold one), designs (their
    universes), label}]."""
    try:
        t = _Tree(text, materials)
        mult = multiplicity(text)
    except ValueError:
        return []
    depth: Dict[int, int] = {0: 0}
    parent: Dict[int, int] = {}
    for c in t.cells:
        for k in t.children(c):
            parent.setdefault(k, c.universe)

    def d(u, seen=()):
        if u in depth:
            return depth[u]
        if u in seen or u not in parent:
            return 99
        depth[u] = d(parent[u], seen + (u,)) + 1
        return depth[u]
    out = []
    for c in t.cells:
        k = c.fill_key
        if not k or mult.get(c.id) != 1:
            continue
        f = _fill(c.eff[k])
        if f[0] != "array":
            continue
        rel = [e for e in f[2] if e not in (0, c.universe) and t.relevant(e)]
        if not rel:
            continue
        designs = sorted(set(rel))
        (i1, i2), (j1, j2), (k1, k2) = f[1]
        size = f"{i2 - i1 + 1}×{j2 - j1 + 1}" + (f"×{k2 - k1 + 1}" if k2 > k1 else "")
        out.append({"cell": c.id, "universe": c.universe, "elements": len(rel),
                    "designs": designs, "depth": d(c.universe),
                    "label": f"elements of lattice cell {c.id} ({size}): {len(rel)} with "
                             f"depleting material, {len(designs)} design"
                             f"{'s' if len(designs) > 1 else ''} (u = "
                             f"{', '.join(map(str, designs[:6]))})"})
    return sorted(out, key=lambda r: (r["depth"], r["cell"]))


def _card(c: _Cell, cid: int, own_u: Optional[int], fill_key: Optional[str],
          fill: Optional[str], idmap: Optional[Dict[int, int]]) -> List[str]:
    """The cell's card numbered ``cid``: U= ``own_u`` (copies), FILL= ``fill``, #n and LIKE n
    renumbered by ``idmap``."""
    head = list(c.head)
    if idmap:
        if c.like is not None:
            head[1] = str(idmap.get(c.like, c.like))
        else:
            head = [_COMPLEMENT.sub(lambda m: "#" + str(idmap.get(int(m.group(1)),
                                                                 int(m.group(1)))), tok)
                    for tok in head]
    pairs = [list(p) for p in c.pairs]
    keys = [k.upper() for k, _ in pairs]

    def put(key: str, value: str, write_as: str):
        if key in keys:
            pairs[keys.index(key)][1] = value
        else:
            pairs.append([write_as, value])
            keys.append(key)
    if own_u is not None:
        sign = "-" if (c.get("U") or "").strip().startswith("-") else ""
        put("U", f"{sign}{own_u}", "u")
    if fill is not None and fill_key:
        put(fill_key, fill, fill_key.lower())
    items = list(head)
    for k, v in pairs:
        vs = v.split()
        items += [f"{k}={vs[0]}" if vs else f"{k}="] + vs[1:]
    return D.syntax.wrap(str(cid), items, c.card.comment)


def _per_cell_cards(text: str, source: Dict[int, int]) -> Tuple[str, List[str]]:
    b = D.syntax.blocks(text)
    if b.data is None:
        return text, []
    order = []
    for c in D.syntax.cards(b.lines, *b.cells):
        try:
            order.append(int(b.lines[c.start].split()[0]))
        except (ValueError, IndexError):
            pass
    originals = [i for i in order if i not in source]
    pos = {cid: n for n, cid in enumerate(originals)}
    done = []
    from .lattices import PER_CELL_CARDS
    for c in D.syntax.cards(b.lines, *b.data):
        if c.name not in PER_CELL_CARDS or c.number is not None or c.prefix == "*":
            continue
        vals = cardio.expand(c.tokens)
        if len(vals) > len(originals):
            continue                            # already has them (or isn't per cell)
        new = [vals[pos[i]] if i not in source and pos[i] < len(vals) else
               (vals[pos[source[i]]] if pos[source[i]] < len(vals) else "J") for i in order]
        head = cardio.head_of(c)
        text = cardio.put(text, head, cardio.compress(new))
        done.append(head)
    return text, done


def _tally_notes(text: str, source: Dict[int, int]) -> List[str]:
    split: Dict[int, List[int]] = {}
    for new, old in source.items():
        split.setdefault(old, []).append(new)
    named: Dict[str, Set[int]] = {}
    for r in references(text):
        if r.kind == "cell" and r.by_kind == "tally" and r.id in split:
            named.setdefault(r.by, set()).add(r.id)
    return [f"{by} names cell{'s' if len(ids) > 1 else ''} "
            f"{', '.join(str(i) for i in sorted(ids))}: now one placement only (the others "
            f"are cells {', '.join(str(n) for i in sorted(ids) for n in split[i][:3])}"
            f"{' …' if any(len(split[i]) > 3 for i in ids) else ''})"
            for by, ids in sorted(named.items())]
