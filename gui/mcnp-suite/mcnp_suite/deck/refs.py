"""Who uses a cell or a surface, what a cell or surface uses, and renumbering them.

Every place a deck names a cell or a surface by number is found with its exact position
(``references``), so the same index answers both questions and drives renumbering:

cells     the cell card itself; ``#n`` and ``LIKE n BUT`` on other cells; cell tallies
          (F4/F6/F7/F8, and the cells after ``<`` in a surface tally); CF; FU with FT ICD;
          SDEF CEL= (and the SI L list of its distribution); SSW / SSR CEL=; PTRAC CELL=;
          PERT CELL=; EMBED BACKGROUND= and MATCELL=
surfaces  the surface card itself; cell geometries (macrobody facets n.k too); periodic
          partners (a negative transformation number); surface tallies (F1/F2); FS; SF;
          SDEF SUR= (and its SI L list); SSW surfaces; SSR OLD= / NEW=; PTRAC SURFACE=

Lattice indices (``[i j k]``) and positional per-cell data cards (IMP, VOL …) don't name
cells, so renumbering leaves them alone (the cards keep their order).

    index = references(text)
    dependents(text, "surface", 5) / precedents(text, "cell", 3) -> nested [Node]
    renumber(text, "cell", {3: 103, 4: 104}) -> (text, [changed line numbers], notes)
    range_map(ids, lo, hi, start) -> {old: new}
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from . import syntax
from .model import parse, stash_cards

NUM = re.compile(r"(#)?([-+]?)(\d+)(?:\.(\d+))?")
MAX_COLUMNS = 128


@dataclass
class Ref:
    kind: str                 # "cell" | "surface"
    id: int
    line: int
    col0: int                 # the id's digits (no sign, no facet)
    col1: int
    by: str = ""              # who names it: "cell 5", "F4", "SDEF CEL=" …
    by_kind: str = ""         # cell | surface | tally | source | card
    by_id: Optional[int] = None
    how: str = ""             # geometry | complement | LIKE | tally | …
    defn: bool = False        # the card that defines it


@dataclass
class Node:
    label: str
    how: str = ""
    kids: List["Node"] = field(default_factory=list)
    more: int = 0             # kids not shown


# ============================================================================ parsing
def blocks(text: str):
    """(lines, cell block, surface block): [start, stop) line ranges."""
    b = syntax.blocks(text or "")
    return b.lines, b.cells, b.surfaces


def _name_span(lines, card) -> Tuple[int, int]:
    m = re.match(r"\s*([*+]?)(\d+)", lines[card.start])
    return (m.start(2), m.end(2)) if m else (0, 0)


def _nums(tok: str, span) -> Iterable[Tuple[bool, str, int, Optional[int], int, int]]:
    """(complement, sign, id, facet, col0, col1) of the numbers in a token."""
    ln, c0, _c1 = span
    for m in NUM.finditer(tok):
        yield (bool(m.group(1)), m.group(2), int(m.group(3)),
               int(m.group(4)) if m.group(4) else None, c0 + m.start(3), c0 + m.end(3))


def references(text: str) -> List[Ref]:
    """Every place the deck names a cell or a surface: definitions, geometry, LIKE n BUT, FILL
    / U, tallies and the other cards listed above."""
    lines, cb, sb = blocks(text)
    out: List[Ref] = []
    # ---- cells
    for c in syntax.cards(lines, *cb):
        try:
            cid = int(c.name)
        except ValueError:
            continue
        a, b = _name_span(lines, c)
        out.append(Ref("cell", cid, c.start, a, b, f"cell {cid}", "cell", cid, "", True))
        t = c.tokens
        me = dict(by=f"cell {cid}", by_kind="cell", by_id=cid)
        if t and t[0].upper() == "LIKE" and len(t) > 1 and t[1].isdigit():
            ln, x0, x1 = c.spans[1]
            out.append(Ref("cell", int(t[1]), ln, x0, x1, how="LIKE … BUT", **me))
            continue
        try:
            mat = int(t[0]) if t else 0
        except ValueError:
            continue
        k = 1 if mat == 0 else 2
        while k < len(t) and not syntax.PARAM_START.match(t[k]):
            for comp, _s, n, _f, x0, x1 in _nums(t[k], c.spans[k]):
                out.append(Ref("cell" if comp else "surface", n, c.spans[k][0], x0, x1,
                               how="complement #" if comp else "geometry", **me))
            k += 1
    # ---- surfaces
    for c in syntax.cards(lines, *sb):
        m = re.match(r"\s*[*+]?(\d+)", lines[c.start])
        if not m:
            continue
        sid = int(m.group(1))
        out.append(Ref("surface", sid, c.start, m.start(1), m.end(1), f"surface {sid}",
                       "surface", sid, "", True))
        if c.tokens and re.fullmatch(r"-\d+", c.tokens[0]):
            ln, x0, _x1 = c.spans[0]
            out.append(Ref("surface", int(c.tokens[0][1:]), ln, x0 + 1, x0 + len(c.tokens[0]),
                           f"surface {sid}", "surface", sid, "periodic partner"))
    # ---- data cards (and the tallies kept out of the deck)
    b = syntax.blocks(text)
    if b.data is not None:
        cards = syntax.cards(b.lines, *b.data)
        stash, _ = stash_cards(b)
        out += _data_refs(cards, "")
        out += _data_refs(stash, " (kept out)")
    return out


def _keyword_values(card, keys: Sequence[str]):
    """(key, token, span, offset of the value in the token) for each value of the keywords."""
    keys = {k.upper() for k in keys}
    cur = None
    toks, spans = card.tokens, card.spans
    i = 0
    while i < len(toks):
        tok = toks[i]
        m = re.match(r"^([A-Za-z]+)\s*(=?)(.*)$", tok)
        if m and (m.group(2) or (i + 1 < len(toks) and toks[i + 1].startswith("="))):
            cur = m.group(1).upper() if m.group(1).upper() in keys else None
            if cur and m.group(3):
                yield cur, m.group(3), spans[i], tok.index("=") + 1
            elif cur and not m.group(2):                # KEY = value / KEY =value
                i += 1
                rest = toks[i][1:]
                if rest:
                    yield cur, rest, spans[i], 1
            i += 1
            continue
        if cur:
            yield cur, tok, spans[i], 0
        i += 1


def _scan_tally(card, main: str, by: str, n: int) -> List[Ref]:
    """Cells / surfaces of a tally card: lattice indices skipped, the cells after < in a
    surface tally's chain taken as cells."""
    out, depth, bracket, after_lt, prev_lt = [], 0, 0, False, False
    for tok, sp in zip(card.tokens, card.spans):
        if "=" in tok:
            continue
        for m in re.finditer(r"\(|\)|\[|\]|<|[-+]?\d+(?:\.\d+)?|[A-Za-z]+", tok):
            s = m.group()
            if s == "(":
                depth += 1
            elif s == ")":
                depth = max(0, depth - 1)
                after_lt = after_lt and depth > 0
            elif s == "[":
                bracket += 1
            elif s == "]":
                bracket = max(0, bracket - 1)
            elif s == "<":
                after_lt = True
            elif s[0].isalpha() or bracket:
                pass
            else:
                if depth == 0 and not prev_lt:
                    after_lt = False                    # a new entry
                mm = NUM.match(s)
                x0 = sp[1] + m.start() + len(mm.group(2) or "")
                kind = "cell" if (main == "cell" or after_lt) else "surface"
                out.append(Ref(kind, int(mm.group(3)), sp[0], x0, x0 + len(mm.group(3)),
                               by, "tally", n, "tally"))
            prev_lt = s == "<"
    return out


def _plain(card, kind, by, by_kind, by_id, how, toks=None) -> List[Ref]:
    out = []
    for tok, sp in toks if toks is not None else zip(card.tokens, card.spans):
        if re.fullmatch(r"[A-Za-z]+", tok):
            continue
        depth = 0
        for m in re.finditer(r"\(|\)|[-+]?\d+(?:\.\d+)?", tok):
            s = m.group()
            if s == "(":
                depth += 1
            elif s == ")":
                depth = max(0, depth - 1)
            elif depth == 0:
                mm = NUM.match(s)
                x0 = sp[1] + m.start() + len(mm.group(2) or "")
                out.append(Ref(kind, int(mm.group(3)), sp[0], x0, x0 + len(mm.group(3)),
                               by, by_kind, by_id, how))
    return out


def _value_refs(card, keys: Dict[str, str], label: str) -> List[Ref]:
    out = []
    for key, val, sp, off in _keyword_values(card, list(keys)):
        kind = keys[key]
        if key == "MATCELL":
            continue
        if re.match(r"(?i)^d\d", val):
            continue                                       # a distribution, see SI
        sub = (sp[0], sp[1] + off, sp[2])
        out += _plain(None, kind, f"{label} {key}=", "source" if label == "SDEF" else "card",
                      None, f"{key}=", [(val, sub)])
    return out


def _data_refs(cards, tag: str) -> List[Ref]:
    out: List[Ref] = []
    ft = {c.number: [t.upper() for t in c.tokens] for c in cards if c.name == "FT"}
    dist = {}                                   # SDEF CEL=Dn / SUR=Dn -> kind
    for c in cards:
        if c.name == "SDEF":
            for key, val, _sp, _o in _keyword_values(c, ["CEL", "SUR"]):
                m = re.match(r"(?i)^d(\d+)$", val)
                if m:
                    dist[int(m.group(1))] = "cell" if key == "CEL" else "surface"
    for c in cards:
        n, name = c.number, c.name
        if name == "F" and n:
            kind = {1: "surface", 2: "surface", 4: "cell", 6: "cell", 7: "cell",
                    8: "cell"}.get(n % 10)
            if kind:
                out += _scan_tally(c, kind, f"F{n}{tag}", n)
        elif name in ("CF", "SF", "FS") and n:
            kind = "cell" if name == "CF" else "surface"
            out += _plain(c, kind, f"{name}{n}{tag}", "tally", n, name)
        elif name == "FU" and n and "ICD" in ft.get(n, []):
            out += _plain(c, "cell", f"FU{n}{tag} (ICD)", "tally", n, "FU")
        elif name == "SDEF":
            out += _value_refs(c, {"CEL": "cell", "SUR": "surface"}, "SDEF")
        elif name == "SI" and n in dist:
            toks = list(zip(c.tokens, c.spans))
            if toks and toks[0][0].upper() == "L":
                out += _plain(c, dist[n], f"SI{n} (SDEF {'CEL' if dist[n] == 'cell' else 'SUR'})",
                              "source", None, "distribution", toks[1:])
        elif name == "SSW":
            lead = []
            for tok, sp in zip(c.tokens, c.spans):
                if "=" in tok or re.match(r"[A-Za-z]", tok):
                    break
                lead.append((tok, sp))
            depth = 0
            for tok, sp in lead:                    # surfaces; (c1 c2) after one: cells
                for m in re.finditer(r"\(|\)|[-+]?\d+(?:\.\d+)?", tok):
                    s = m.group()
                    if s in "()":
                        depth += 1 if s == "(" else -1
                        continue
                    mm = NUM.match(s)
                    x0 = sp[1] + m.start() + len(mm.group(2) or "")
                    out.append(Ref("cell" if depth > 0 else "surface", int(mm.group(3)),
                                   sp[0], x0, x0 + len(mm.group(3)), "SSW", "card", None, "SSW"))
            out += _value_refs(c, {"CEL": "cell"}, "SSW")
        elif name == "SSR":
            out += _value_refs(c, {"OLD": "surface", "NEW": "surface", "CEL": "cell"}, "SSR")
        elif name == "PTRAC":
            out += _value_refs(c, {"CELL": "cell", "SURFACE": "surface"}, "PTRAC")
        elif name == "PERT":
            out += _value_refs(c, {"CELL": "cell"}, f"PERT{n or ''}")
        elif name == "EMBED":
            out += _value_refs(c, {"BACKGROUND": "cell"}, f"EMBED{n or ''}")
            vals = [(v, sp, off) for key, v, sp, off in _keyword_values(c, ["MATCELL"])]
            for k, (v, sp, off) in enumerate(vals):
                if k % 2 == 1 and v.isdigit():     # material, cell, material, cell …
                    out.append(Ref("cell", int(v), sp[0], sp[1] + off, sp[1] + off + len(v),
                                   f"EMBED{n or ''} MATCELL", "card", None, "MATCELL"))
    return out


# ============================================================================ questions
def _label(model, kind, n) -> str:
    if kind == "cell":
        c = next((x for x in model.get("cells", []) if x["id"] == n), None)
        return f"cell {n}" + (f" · {c['comment']}" if c and c.get("comment") else "")
    s = next((x for x in model.get("surfaces", []) if x["id"] == str(n)), None)
    return f"surface {n}" + (f" · {s['kind']}" if s else "") + (
        f" · {s['comment']}" if s and s.get("comment") else "")


def exists(text: str, kind: str) -> set:
    """The cell (``kind`` 'cell') or surface numbers the deck defines."""
    return {r.id for r in references(text) if r.kind == kind and r.defn}


LIMIT = 60                       # nodes listed per level


def dependents(text: str, kind: str, n: int, depth: int = 6) -> List[Node]:
    """What uses ``kind`` n, and (indented) what uses those in turn."""
    refs = references(text)
    model = parse(text)
    filled_by = {}                                # universe -> cells filled with it
    for c in model.get("cells", []):
        for u in c.get("fills", []):
            filled_by.setdefault(u, []).append(c["id"])
    univ = {c["id"]: c.get("universe", 0) for c in model.get("cells", [])}

    def users(k, i):
        got: Dict[Tuple[str, Optional[int], str], str] = {}
        for r in refs:
            if r.kind == k and r.id == i and not r.defn:
                key = (r.by_kind, r.by_id, r.by)
                got.setdefault(key, r.how)
        if k == "cell" and univ.get(i):
            for c in filled_by.get(univ[i], []):
                got.setdefault(("cell", c, f"cell {c}"), f"filled with universe {univ[i]}")
        return got

    def walk(k, i, seen, level) -> List[Node]:
        out, n_more = [], 0
        for (bk, bid, by), how in sorted(users(k, i).items(),
                                         key=lambda kv: (kv[0][0] != "cell", kv[0][2])):
            if len(out) >= LIMIT:
                n_more += 1
                continue
            node = Node(_label(model, bk, bid) if bk in ("cell", "surface") else by, how)
            if bk in ("cell", "surface") and (bk, bid) not in seen and level < depth:
                node.kids = walk(bk, bid, seen | {(bk, bid)}, level + 1)
            out.append(node)
        if n_more and out:
            out[-1].more = n_more
        return out

    return walk(kind, n, {(kind, n)}, 1)


def precedents(text: str, kind: str, n: int, depth: int = 6) -> List[Node]:
    """What ``kind`` n is built from, and (indented) what those are built from."""
    refs = references(text)
    model = parse(text)
    cells = {c["id"]: c for c in model.get("cells", [])}
    in_univ = {}
    for c in model.get("cells", []):
        in_univ.setdefault(c.get("universe", 0), []).append(c["id"])
    lines, _cb, sb = blocks(text)
    surf_tr = {}
    for c in syntax.cards(lines, *sb):
        m = re.match(r"\s*[*+]?(\d+)", lines[c.start])
        if m and c.tokens and re.fullmatch(r"\d+", c.tokens[0]):
            surf_tr[int(m.group(1))] = int(c.tokens[0])

    def uses(k, i):
        out = []
        for r in refs:
            if r.by_kind == k and r.by_id == i and not r.defn:
                if (r.kind, r.id, r.how) not in out:
                    out.append((r.kind, r.id, r.how))
        if k == "cell" and i in cells:
            c = cells[i]
            for u in c.get("fills", []):
                for x in in_univ.get(u, []):
                    out.append(("cell", x, f"in universe {u}, which fills it"))
            if c.get("mat"):
                out.append(("material", c["mat"], "material"))
        if k == "surface" and i in surf_tr:
            out.append(("tr", surf_tr[i], "transformation"))
        return out

    def walk(k, i, seen, level) -> List[Node]:
        out, more = [], 0
        for kk, ii, how in uses(k, i):
            if len(out) >= LIMIT:
                more += 1
                continue
            label = (_label(model, kk, ii) if kk in ("cell", "surface")
                     else f"M{ii}" if kk == "material" else f"TR{ii}")
            node = Node(label, how)
            if kk in ("cell", "surface") and (kk, ii) not in seen and level < depth:
                node.kids = walk(kk, ii, seen | {(kk, ii)}, level + 1)
            out.append(node)
        if more and out:
            out[-1].more = more
        return out

    return walk(kind, n, {(kind, n)}, 1)


# ============================================================================ renumbering
def range_map(ids: Iterable[int], lo: int, hi: int, start: int) -> Dict[int, int]:
    """The ids from lo to hi (those that exist), in order, as start, start + 1, …"""
    picked = sorted(i for i in ids if lo <= i <= hi)
    return {old: start + k for k, old in enumerate(picked)}


def check_map(text: str, kind: str, mapping: Dict[int, int]) -> None:
    """Refuse a renumbering that would give two of them one number."""
    have = exists(text, kind)
    missing = sorted(set(mapping) - have)
    if missing:
        raise ValueError(f"no {kind} {missing[0]} in the deck")
    news = list(mapping.values())
    if len(set(news)) != len(news):
        raise ValueError("two would get the same number")
    if any(v < 1 or v > 99_999_999 for v in news):
        raise ValueError(f"{kind} numbers go from 1 to 99,999,999")
    taken = sorted((have - set(mapping)) & set(news))
    if taken:
        raise ValueError(f"{kind} {taken[0]} is already in the deck (pick numbers no other "
                         f"{kind} has)")


def renumber(text: str, kind: str, mapping: Dict[int, int]) -> Tuple[str, List[int], List[str]]:
    """Every place ``kind`` n is named, renumbered (``mapping`` old -> new). Returns
    (text, the lines changed, notes)."""
    mapping = {int(k): int(v) for k, v in mapping.items() if int(k) != int(v)}
    if not mapping:
        return text, [], []
    check_map(text, kind, mapping)
    lines = (text or "").replace("\r\n", "\n").split("\n")
    edits: Dict[int, List[Tuple[int, int, str]]] = {}
    for r in references(text):
        if r.kind == kind and r.id in mapping:
            edits.setdefault(r.line, []).append((r.col0, r.col1, str(mapping[r.id])))
    notes = []
    for ln, es in edits.items():
        s = lines[ln]
        for c0, c1, new in sorted(set(es), reverse=True):
            s = s[:c0] + new + s[c1:]
        if len(s.split("$")[0].rstrip()) > MAX_COLUMNS:
            notes.append(f"line {ln + 1} is now over {MAX_COLUMNS} columns: wrap it")
        lines[ln] = s
    return "\n".join(lines), sorted(edits), notes
