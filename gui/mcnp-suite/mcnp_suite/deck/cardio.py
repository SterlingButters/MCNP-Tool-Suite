"""Generic reading and writing of data cards and cell parameters.

Used by the Sources, Physics and Variance Reduction tabs: the catalogue in
cardspec.py says what each card holds; this module turns deck text into field
values and back, touching only the card being edited.

Data cards are matched on mnemonic, number and particle list ("PHYS:N",
"SI3", "SDEF"). Entries the catalogue doesn't know are kept when a card is
rewritten, so editing one field never drops something typed in the editor.

Cell parameters (IMP:N, FCL:P, PWT, TMP, NONU, ...) can be on the cell cards
(`imp:n=1`) or on one data card (`IMP:N 1 1 0`, §5.12.1). Whichever form the
deck already uses is the one edited; a new parameter goes on the cell cards.
"""
from __future__ import annotations

import re
from functools import lru_cache

from . import syntax
from .syntax import CONT, WIDTH, Card

# ----------------------------------------------------------------- shorthand
_REP = re.compile(r"^(\d*)([RIJM]|ILOG)$", re.I)


def expand(tokens: list[str]) -> list[str]:
    """nR (repeat), nJ (default), nI / nILOG (interpolate), xM (multiply), §4.4.5."""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        m = _REP.match(t)
        if not m:
            mm = re.match(r"^([-+.\deE]+)M$", t, re.I)
            if mm and out:
                try:
                    out.append(f"{float(out[-1]) * float(mm.group(1)):g}")
                    i += 1
                    continue
                except ValueError:
                    pass
            out.append(t)
            i += 1
            continue
        n, kind = int(m.group(1) or 1), m.group(2).upper()
        if kind == "R" and out:
            out += [out[-1]] * n
        elif kind == "J":
            out += ["J"] * n
        elif kind in ("I", "ILOG") and out and i + 1 < len(tokens):
            try:
                a, b = float(out[-1]), float(tokens[i + 1])
                import math
                for k in range(1, n + 1):
                    f = k / (n + 1)
                    v = math.exp(math.log(a) + f * (math.log(b) - math.log(a))) if kind == "ILOG" \
                        else a + f * (b - a)
                    out.append(f"{v:g}")
            except ValueError:
                out.append(t)
        else:
            out.append(t)
        i += 1
    return out


def compress(values: list[str]) -> list[str]:
    """Write repeats as nR and runs of J as nJ (keeps per-cell cards short)."""
    out: list[str] = []
    i = 0
    while i < len(values):
        v = values[i]
        j = i
        while j + 1 < len(values) and values[j + 1] == v:
            j += 1
        run = j - i
        if v.upper() == "J":
            out.append(f"{run + 1}J" if run else "J")
        elif run >= 2:
            out += [v, f"{run}R"]
        else:
            out += values[i:j + 1]
        i = j + 1
    return out


# ----------------------------------------------------------------- data cards
def head_of(c: Card) -> str:
    """A card's head as written on it: name, number and particles ('IMP:N', 'F14:P')."""
    h = c.name + (str(c.number) if c.number is not None else "")
    return h + (f":{c.particles.upper()}" if c.particles else "")


def norm_head(head: str) -> str:
    """'phys:n' -> 'PHYS:N'; 'imp:p,n' -> 'IMP:N,P'."""
    head = head.strip().upper()
    if ":" in head:
        a, b = head.split(":", 1)
        return f"{a}:{','.join(sorted(b.split(',')))}"
    return head


def data_cards(text: str) -> dict[str, Card]:
    """The deck's data cards by normalised head (the first of a head wins). (Kept for the
    last few texts: a tab asks for many cards of one deck; the cards are not to be
    changed.)"""
    return dict(_data_cards(text))


@lru_cache(maxsize=4)
def _data_cards(text: str) -> dict[str, Card]:
    b = syntax.blocks(text)
    if b.data is None:
        return {}
    out = {}
    for c in syntax.cards(b.lines, *b.data):
        out.setdefault(norm_head(head_of(c)), c)
    return out


def get(text: str, head: str) -> list[str] | None:
    """The entries of data card ``head`` (any spelling: 'phys:n', 'PHYS:N'), or None when the
    deck has no such card."""
    c = data_cards(text).get(norm_head(head))
    return list(c.tokens) if c else None


def _wrap(head: str, items: list[str], comment: str = "") -> list[str]:
    return syntax.wrap(head, items, comment)


def put(text: str, head: str, tokens: list[str] | None, after: list[str] | None = None) -> str:
    """Replace the card ``head`` (e.g. 'PHYS:N') with ``tokens``; None removes it. A new
    card goes after the last card whose mnemonic is in ``after`` (else at the end of the
    data block); ``after`` may name whole heads too ('M1', 'MT1'). The card's $-comment is
    kept."""
    b = syntax.ensure_data_block(text)
    cards = syntax.cards(b.lines, *b.data)
    key = norm_head(head)
    cur = next((c for c in cards if norm_head(head_of(c)) == key), None)
    if tokens is None:
        if cur is None:
            return text
        return syntax.splice(b, cur.start, [], drop=(cur.start, cur.end))
    lines = _wrap(head, [t for t in tokens if t != ""], cur.comment.strip() if cur else "")
    if cur is not None:
        return syntax.splice(b, cur.start, lines, drop=(cur.start, cur.end))
    at = b.data[1]
    names = {a.upper() for a in (after or [])}          # mnemonics ('M') or whole heads ('M1')
    near = [c for c in cards if c.name in names or norm_head(head_of(c)) in names]
    if near:
        at = near[-1].end + 1
    else:                                    # before trailing comments/blank of the block
        while at > b.data[0] and b.lines[at - 1].strip() == "":
            at -= 1
    return syntax.splice(b, at, lines)


# ------------------------------------------------------------ field mapping
def read_positional(tokens: list[str] | None, n: int) -> tuple[list[str], list[str]]:
    """First ``n`` entries (J -> '') and whatever follows them, as written."""
    if tokens is None:
        return [""] * n, []
    ex = expand(tokens)
    vals = [("" if t.upper() == "J" else t) for t in ex[:n]]
    return vals + [""] * (n - len(vals)), ex[n:]


def write_positional(values: list[str], extra: list[str] | None = None) -> list[str]:
    """Card entries from positional values: blanks become J, trailing blanks go, repeats are
    compressed (nR / nJ)."""
    vals = [str(v).strip() if v not in (None,) else "" for v in values]
    if extra:
        vals = vals + list(extra)
    while vals and vals[-1] == "":
        vals.pop()
    return compress(["J" if v == "" else v for v in vals])


_KW = re.compile(r"(?<![=\w])([A-Za-z_][A-Za-z0-9_]*)\s*=")   # (ERG=FPOS=D4: FPOS is the value)


def read_keywords(tokens: list[str] | None) -> tuple[dict[str, str], str]:
    """'POS=0 0 0 ERG = D1 par=n' -> ({'POS': '0 0 0', 'ERG': 'D1', 'PAR': 'n'}, leading text).
    Keys are upper case; values keep their spelling. Text before the first keyword
    (SSW surfaces, FMULT target) is returned separately."""
    if not tokens:
        return {}, ""
    text = " ".join(tokens)
    marks = list(_KW.finditer(text))
    lead = text[:marks[0].start()].strip() if marks else text.strip()
    out: dict[str, str] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out[m.group(1).upper()] = text[m.end():end].strip()
    return out, lead


def write_keywords(values: dict[str, str], lead: str = "") -> list[str]:
    """Card entries from keyword values (KEY=value, blanks left out), after the lead entries."""
    items = [lead] if lead else []
    for k, v in values.items():
        v = (v or "").strip()
        if v:
            items.append(f"{k}={v}" if " " not in v else f"{k}={v}")
    return " ".join(items).split() if items else []


# ------------------------------------------------------------ cell parameters
_PARAM = re.compile(r"^\*?([A-Za-z]+)(\d*)(?::([A-Za-z,]+))?$")


def _cell_params(card: Card) -> list[tuple[str, str, list[int]]]:
    """[(KEY, value, token indexes)] for 'imp:n=1', 'imp:n = 1', 'IMP:N,P=2', 'tmp=2.5e-8'."""
    t = card.tokens
    out = []
    i = 0
    while i < len(t):
        tok = t[i]
        if "=" in tok or (i + 1 < len(t) and t[i + 1].startswith("=")):
            name, eq, val = tok.partition("=")
            idx = [i]
            if not eq:                        # 'imp:n' '=' '1' or 'imp:n' '=1'
                nxt = t[i + 1]
                idx.append(i + 1)
                val = nxt[1:]
                if not val and i + 2 < len(t):
                    val = t[i + 2]
                    idx.append(i + 2)
            elif not val and i + 1 < len(t):
                val = t[i + 1]
                idx.append(i + 1)
            m = _PARAM.match(name)
            if m and val:
                out.append((norm_head(name), val, idx))
                i = idx[-1] + 1
                continue
        i += 1
    return out


def cells(text: str) -> list[dict]:
    """[{id, params: {'IMP:N': '1', ...}}] from the cell cards (cell-card form only)."""
    return [{"id": c["id"], "params": dict(c["params"])} for c in _cells(text)]


@lru_cache(maxsize=4)                    # (a tab reads every parameter of one deck)
def _cells(text: str) -> list[dict]:
    lines = text.replace("\r\n", "\n").split("\n")
    out = []
    for c in syntax.cards(lines, *syntax.blocks_of(lines).cells):
        try:
            cid = int(c.name)
        except ValueError:
            continue
        params = {}
        for key, val, _ in _cell_params(c):
            name, _, parts = key.partition(":")
            for p in (parts.split(",") if parts else [""]):
                params[f"{name}:{p}" if p else name] = val
        out.append({"id": cid, "params": params})
    return out


def cell_values(text: str, key: str) -> tuple[dict[int, str], str]:
    """Per-cell values of a parameter and the form found: 'data', 'cell' or ''."""
    key = norm_head(key)
    cl = cells(text)
    dc = data_cards(text)
    name, _, part = key.partition(":")
    card = next((c for h, c in dc.items()
                 if h.split(":")[0] == name and (not part or part in h.partition(":")[2].split(","))),
                None)
    if card is not None:
        vals = expand(card.tokens)
        return {c["id"]: (vals[i] if i < len(vals) else "") for i, c in enumerate(cl)}, "data"
    got = {c["id"]: c["params"].get(key, "") for c in cl}
    return got, ("cell" if any(got.values()) else "")


def set_cell_values(text: str, key: str, values: dict[int, str]) -> str:
    """Write a parameter for the given cells, in the form the deck already uses."""
    key = norm_head(key)
    current, form = cell_values(text, key)
    if form == "data":
        name, _, part = key.partition(":")
        dc = data_cards(text)
        head = next(h for h, c in dc.items()
                    if h.split(":")[0] == name and (not part or part in h.partition(":")[2].split(",")))
        merged = {**current, **values}
        ordered = [merged[c["id"]] or "J" for c in cells(text)]
        return put(text, head, compress(ordered))
    for cid, val in values.items():
        text = _set_cell_param(text, cid, key, val)
    return text


def _set_cell_param(text: str, cell: int, key: str, value: str) -> str:
    lines = text.replace("\r\n", "\n").split("\n")
    card = next((c for c in syntax.cards(lines, *syntax.blocks_of(lines).cells) if c.name == str(cell)), None)
    if card is None:
        raise ValueError(f"cell {cell} not found")
    name, _, part = key.partition(":")
    keep: dict[str, str] = {}
    drop: list[int] = []
    for k, v, idx in _cell_params(card):
        kn, _, kp = k.partition(":")
        if kn != name:
            continue
        parts = kp.split(",") if kp else [""]
        if part in parts or not part:
            drop += idx
            for p in parts:                   # 'imp:n,p=1' editing n keeps p=1
                if p != part:
                    keep[p] = v
    group: dict[str, list[str]] = {}
    for p, v in keep.items():
        group.setdefault(v, []).append(p)
    if value not in ("", None):
        group.setdefault(str(value), []).append(part)
    new = [f"{name.lower()}{(':' + ','.join(sorted(ps)).lower()) if any(ps) else ''}={v}"
           for v, ps in group.items()]
    for i in sorted(drop, reverse=True):      # remove old tokens right to left
        ln, c0, c1 = card.spans[i]
        lines[ln] = (lines[ln][:c0].rstrip() + " " + lines[ln][c1:].lstrip()).rstrip() \
            if lines[ln][c1:].strip() else lines[ln][:c0].rstrip()
    if new:
        rest = [i for i in range(len(card.tokens)) if i not in drop]
        ln = card.spans[rest[-1]][0] if rest else card.start
        body, dollar, comment = lines[ln].partition("$")
        add = " " + " ".join(new)
        if len(body.rstrip()) + len(add) > WIDTH:
            lines.insert(ln + 1, CONT + " ".join(new))
        else:
            lines[ln] = body.rstrip() + add + ((" " + dollar + comment) if dollar else "")
    return "\n".join(lines)
