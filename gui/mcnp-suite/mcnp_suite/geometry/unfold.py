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


def unfold(text: str, materials: Optional[Iterable[int]] = None,
           limit: int = LIMIT) -> Tuple[str, dict]:
    """The deck with every placement of a universe holding one of ``materials`` (all
    materials when None) in cells of its own, and a report: {universes (copies made),
    cells (new cells), source {new cell: original}, notes}."""
    t = _Tree(text, materials)
    if not t.cells:
        return text, {"universes": 0, "cells": 0, "source": {}, "notes": []}
    next_cell = (max(t.by_id) // 1000 + 1) * 1000 + 1
    used_u = {c.universe for c in t.cells}
    for c in t.cells:
        used_u.update(t.children(c))
    next_u = max(used_u) + 1
    claimed: Set[int] = set()
    rewritten: Dict[int, List[str]] = {}          # original cell -> its new card lines
    groups: List[List[str]] = []
    source: Dict[int, int] = {}
    state = {"cell": next_cell, "u": next_u, "copies": 0}
    odd: Set[str] = set()

    def claim(u: int, where: str, depth: int) -> int:
        if depth > 40:
            raise ValueError("universes nest more than 40 deep (a cycle?)")
        if u == 0 or not t.relevant(u):
            return u
        if u not in claimed:
            claimed.add(u)
            for c in t.by_u.get(u, []):
                place(c, None, u, depth)
            return u
        new = state["u"]
        state["u"] += 1
        state["copies"] += 1
        cells = t.by_u.get(u, [])
        if state["cell"] + len(cells) - next_cell > limit:
            raise ValueError(f"giving every placement its own cells would write more than "
                             f"{limit:,} cells")
        idmap = {}
        for c in cells:
            idmap[c.id] = state["cell"]
            state["cell"] += 1
        group = [f"{HEADER}universe {new}: universe {u} {where} (written by the MCNP suite)"]
        groups.append(group)
        for c in cells:
            group += place(c, idmap, new, depth)
        return new

    def new_fill(c: _Cell, cid: int, own_u: int, depth: int) -> Optional[str]:
        k = c.fill_key
        if not k:
            return None
        f = _fill(c.eff[k])
        if f[0] == "?":
            if t.relevant(c.universe) or any(t.relevant(x) for x in t.children(c)):
                odd.add(f"cell {c.id}: {f[1]}, so what it holds isn't split")
            return None
        if f[0] == "single":
            u = claim(f[1], f"in cell {cid}", depth + 1)
            return f"{u} {f[2]}".strip()
        ranges, ent = f[1], f[2]
        out = []
        for n, e in enumerate(ent):
            if e == c.universe:
                out.append(own_u)
                if c.mat in t.deplete:
                    odd.add(f"cell {c.id}: lattice elements of its own universe are the "
                            "lattice cell itself, one cell for them all")
            elif e == 0:
                out.append(0)
            else:
                i, j, kk = _index(ranges, n)
                out.append(claim(e, f"in cell {cid} [{i} {j} {kk}]", depth + 1))
        head = " ".join(f"{lo}:{hi}" for lo, hi in ranges)
        return head + " " + " ".join(str(x) for x in out)

    def place(c: _Cell, idmap: Optional[Dict[int, int]], own_u: int, depth: int) -> List[str]:
        """The original cell (idmap None: rewritten if what it holds changed) or its copy."""
        cid = c.id if idmap is None else idmap[c.id]
        fill = new_fill(c, cid, own_u, depth)
        k = c.fill_key
        changed = fill is not None and fill.split() != c.eff[k].split()
        if idmap is None:
            if changed:
                rewritten[c.id] = _card(c, cid, None, k, fill, None)
            return []
        source[cid] = c.id
        return _card(c, cid, own_u, k, fill, idmap)

    for c in t.by_u.get(0, []):
        place(c, None, 0, 0)
    notes = sorted(odd)
    if not groups:
        return text, {"universes": 0, "cells": 0, "source": {}, "notes": notes}
    lines = list(t.b.lines)
    for cid in sorted(rewritten, key=lambda i: -t.by_id[i].card.start):
        card = t.by_id[cid].card
        drop = [ln for ln in range(card.start, card.end + 1) if D.syntax.COMMENT.match(lines[ln])]
        lines[card.start:card.end + 1] = rewritten[cid] + [lines[ln] for ln in drop]
    stop = t.b.cells[1] + (len(lines) - len(t.b.lines))
    new_lines = [ln for g in groups for ln in g]
    lines[stop:stop] = new_lines
    out = "\n".join(lines)
    out, extended = _per_cell_cards(out, source)
    if extended:
        notes.append("per-cell data cards given the new cells' values: " + ", ".join(extended))
    notes += _tally_notes(text, source)
    return out, {"universes": state["copies"], "cells": len(source), "source": source,
                 "notes": notes}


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
