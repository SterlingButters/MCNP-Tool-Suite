"""The deck's syntax: its blocks, its cards, and the primitives every edit is made of.

    blocks(text) -> Blocks       message, title, cell, surface and data blocks (line ranges)
    cards(lines, a, b) -> [Card] the cards of a block: name, number, tokens, comment, lines
    cells(lines) / surfaces(lines)   cell and surface records (number, material, geometry …)
    wrap(head, items, comment)   card lines within 80 columns (continuations: 5 spaces)
    splice(blocks, data_lines)   a deck with its data block replaced

Comment lines (``c``), ``$`` comments and continuation (5 leading spaces or a trailing
``&``) follow the manual (§4.4). Plain Python (no Dash).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

WIDTH = 80          # classic MCNP line limit; continuation = 5 leading spaces
CONT = " " * 5

COMMENT = re.compile(r"^ {0,4}[cC](\s|$)")
NAME = re.compile(r"^([*+]?)([A-Za-z]+)(\d*)(?::([A-Za-z,#]+))?$")
STASH = "c ~ "                    # prefix of the lines of a tally kept out of the deck
STASH_RE = re.compile(r"^[cC] ~ ")


# --------------------------------------------------------------------------
# Low-level structure
# --------------------------------------------------------------------------
@dataclass
class Card:
    name: str               # letters only, upper case: "F", "FM", "DE", "M"
    number: int | None
    prefix: str             # "*" or "+" or ""
    particles: str          # "p", "n,p", ...
    tokens: list[str]       # entries after the card name
    start: int              # first line index
    end: int                # last line index (inclusive)
    comment: str = ""       # $-comment on the first line
    spans: list[tuple[int, int, int]] = field(default_factory=list)  # (line, col0, col1) per token


@dataclass
class Blocks:
    """A deck's lines and where its blocks are, as [start, stop) line ranges (``stop``: the
    blank line that ends the block, or the end). ``data`` is None while the deck has no
    data block (fewer than two blank lines after the title)."""
    lines: list[str]
    data: tuple[int, int] | None
    title: int = 0                  # the title line (after a message block)
    cells: tuple[int, int] = (0, 0)
    surfaces: tuple[int, int] = (0, 0)


def is_blank(line: str) -> bool:
    """Whether a line is blank (a block delimiter)."""
    return not line.strip()


def blocks(text: str) -> Blocks:
    """Where the blocks of a deck's text are."""
    return blocks_of(text.replace("\r\n", "\n").split("\n"))


def blocks_of(lines: list[str]) -> Blocks:
    """Where the blocks of a deck's lines are: message (optional), title, cells, surfaces,
    data, each block ended by a blank line."""
    n = len(lines)
    i = 0
    if lines and lines[0].lower().lstrip().startswith("message:"):
        while i < n and not is_blank(lines[i]):
            i += 1
        i += 1

    def block(start):
        stop = start
        while stop < n and not is_blank(lines[stop]):
            stop += 1
        return start, stop
    title = min(i, n)
    cells = block(min(title + 1, n))
    surfaces = block(min(cells[1] + 1, n))
    data = block(surfaces[1] + 1) if surfaces[1] < n else None
    return Blocks(lines, data, title, cells, surfaces)


def cards(lines: list[str], start: int, stop: int) -> list[Card]:
    """The cards in lines [start, stop): comment lines skipped, continuation lines (5 spaces or
    a trailing &) joined, each entry's position kept. (The cards of the last few blocks read
    are kept: the views of one edit read the same blocks many times. Each call gets its own
    copies, which it may change.)"""
    return [Card(c.name, c.number, c.prefix, c.particles, list(c.tokens), c.start, c.end,
                 c.comment, list(c.spans))
            for c in _cards(tuple(lines[start:stop]), start)]


@lru_cache(maxsize=32)
def _cards(chunk: tuple[str, ...], start: int) -> tuple[Card, ...]:
    cards: list[Card] = []
    prev_amp = False
    for k, raw in enumerate(chunk):
        idx = start + k
        if COMMENT.match(raw):
            continue
        body, _, comment = raw.partition("$")
        stripped = body.rstrip()
        amp = stripped.endswith("&")
        if amp:
            stripped = stripped[:-1]
        is_cont = cards and (prev_amp or raw.startswith(CONT))
        prev_amp = amp
        found = [(m.group(), (idx, m.start(), m.end())) for m in re.finditer(r"\S+", stripped)]
        if is_cont:
            cards[-1].tokens += [t for t, _ in found]
            cards[-1].spans += [s for _, s in found]
            cards[-1].end = idx
            continue
        if not found:
            continue
        toks = [t for t, _ in found]
        m = NAME.match(toks[0])
        if m:
            pre, letters, num, parts = m.groups()
            name, number = letters.upper(), (int(num) if num else None)
        else:
            pre, name, number, parts = "", toks[0].upper(), None, None
        cards.append(Card(name, number, pre, (parts or "").lower(), toks[1:],
                          idx, idx, comment.strip(), [s for _, s in found[1:]]))
    return tuple(cards)


def replace_span(b: Blocks, span: tuple[int, int, int], new: str) -> str:
    """The deck with the entry at ``span`` (line, col0, col1) replaced by ``new``."""
    lines = list(b.lines)
    ln, c0, c1 = span
    lines[ln] = lines[ln][:c0] + new + lines[ln][c1:]
    return "\n".join(lines)


def wrap(head: str, items: list[str], comment: str = "") -> list[str]:
    """Wrap a card at WIDTH; the $-comment (if any) rides on the first line."""
    tag = f" $ {comment}" if comment else ""
    out, line, limit = [], head, WIDTH - len(tag)
    for it in items:
        if len(line) + 1 + len(it) > limit:
            out.append(line + (tag if not out else ""))
            line, limit = CONT + it, WIDTH
        else:
            line = f"{line} {it}"
    out.append(line + (tag if not out else ""))
    return out


def ensure_data_block(text: str) -> Blocks:
    """Return blocks with a data block, appending blank separators if missing."""
    b = blocks(text)
    if b.data is not None:
        return b
    t = text.rstrip("\n")
    for k in range(1, 4):
        probe = blocks(t + "\n" * k + "X")
        if probe.data and probe.lines[probe.data[0]] == "X":
            return blocks(t + "\n" * k)
    raise ValueError("could not locate or create a data block")


def splice(b: Blocks, at: int, new: list[str], drop: tuple[int, int] | None = None) -> str:
    """The deck with ``new`` lines inserted at line ``at`` (and lines ``drop`` = (first, last)
    removed first)."""
    lines = list(b.lines)
    if drop:
        del lines[drop[0]:drop[1] + 1]
    lines[at:at] = new
    return "\n".join(lines)


def card_label(lines: list[str], card: Card) -> str:
    """Name for a card: its $-comment, else a 'c' comment line directly above it."""
    if card.comment:
        return card.comment
    if card.start > 0 and COMMENT.match(lines[card.start - 1]):
        return lines[card.start - 1].strip()[1:].strip()
    return ""


def cells(lines: list[str]) -> list[dict]:
    """Cell number, material and density (negative g/cm3, positive atoms/b-cm).
    LIKE n BUT inherits and applies MAT= / RHO= overrides."""
    out, by_id = [], {}
    for c in cards(lines, *blocks_of(lines).cells):
        try:
            cid = int(c.name)
        except ValueError:
            continue
        t = c.tokens
        cell = {"id": cid, "mat": 0, "rho": None, "comment": c.comment}
        if t and t[0].upper() == "LIKE" and len(t) >= 2:
            base = by_id.get(int(t[1]) if t[1].isdigit() else -1, {})
            cell.update({"mat": base.get("mat", 0), "rho": base.get("rho")})
            facts = cell_params(t[2:])
            cell.update({k: base.get(k, v) for k, v in (("surfaces", []), ("universe", 0),
                                                         ("fills", []), ("imp0", False))})
            cell.update({k: v for k, v in facts.items() if k in facts.get("given", ())})
            for tok in t[2:]:
                k, _, v = tok.partition("=")
                try:
                    if k.upper() == "MAT":
                        cell["mat"] = int(v)
                    elif k.upper() == "RHO":
                        cell["rho"] = float(v)
                except ValueError:
                    pass
        elif t:
            try:
                cell["mat"] = int(t[0])
                if cell["mat"] and len(t) > 1:
                    cell["rho"] = float(t[1])
            except ValueError:
                continue
            rest = t[2:] if cell["mat"] else t[1:]
            k = next((i for i, tok in enumerate(rest) if PARAM_START.match(tok)), len(rest))
            cell["surfaces"] = geometry_surfaces(rest[:k])
            facts = cell_params(rest[k:])
            cell.update({key: facts[key] for key in ("universe", "fills", "imp0")})
        by_id[cid] = cell
        out.append(cell)
    return out


PARAM_START = re.compile(r"^\*?[A-Za-z]")         # cell parameters follow the geometry


def geometry_surfaces(tokens: list[str]) -> list[str]:
    """The surfaces (and macrobody facets, "5.2") a cell's geometry names, without signs;
    #n (the complement of cell n) is not a surface."""
    geo = re.sub(r"#\s*\d+", " ", " ".join(tokens))
    out = []
    for m in re.finditer(r"[-+]?(\d+(?:\.\d+)?)", geo):
        if m.group(1) not in out:
            out.append(m.group(1))
    return out


def cell_params(tokens: list[str]) -> dict:
    """U, the universes FILL / *FILL names, and whether an IMP is 0, from a cell's
    parameters (``given``: which of them the card sets)."""
    text = " ".join(tokens)
    out: dict = {"universe": 0, "fills": [], "imp0": False, "given": []}
    m = re.search(r"(?i)(?<![\w:])U\s*=\s*(-?\d+)", text)
    if m:
        out["universe"], _ = abs(int(m.group(1))), out["given"].append("universe")
    m = re.search(r"(?i)\*?FILL\s*=\s*(.*?)(?=\s+\*?[A-Za-z][\w:,]*\s*=|$)", text)
    if m:
        body = re.sub(r"\([^)]*\)", " ", m.group(1))          # transformations
        body = re.sub(r"-?\d+\s*:\s*-?\d+", " ", body)          # lattice index ranges
        out["fills"] = sorted({abs(int(x)) for x in body.split() if re.fullmatch(r"-?\d+", x)})
        out["given"].append("fills")
    for m in re.finditer(r"(?i)\bIMP:[^=\s]+\s*=\s*(\S+)", text):
        out["given"].append("imp0")
        try:
            out["imp0"] = out["imp0"] or float(m.group(1)) == 0
        except ValueError:
            pass
    return out


# macrobodies and how many facets each has (manual Table 5.2; SPH and ELL have none)
MACROBODY_FACETS = {"box": 6, "rpp": 6, "sph": 0, "rcc": 3, "rhp": 8, "hex": 8, "rec": 3,
                    "trc": 3, "ell": 0, "wed": 5, "arb": 6}


def surfaces(lines: list[str]) -> list[dict]:
    """The surface cards: number, mnemonic, boundary mark (* reflecting, + white) and
    $-comment."""
    out = []
    for c in cards(lines, *blocks_of(lines).surfaces):
        head = (c.prefix + c.name) if c.name.isdigit() else ""
        if not head:
            m = re.match(r"^([*+]?)(\d+)$", lines[c.start].split("$")[0].split()[0]
                         if lines[c.start].split() else "")
            if not m:
                continue
            mark, num = m.groups()
        else:
            mark, num = c.prefix, c.name
        toks = c.tokens
        if toks and re.fullmatch(r"-?\d+", toks[0]):
            toks = toks[1:]                       # a transformation (or periodic) number
        kind = toks[0].lower() if toks else ""
        out.append({"id": num, "kind": kind, "mark": mark, "comment": c.comment})
    return out
