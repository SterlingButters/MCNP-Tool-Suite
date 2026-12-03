"""Reading the deck: its blocks, cards and numbers (comments, continuation lines,
``nR`` / ``nI`` shortcuts)."""
from __future__ import annotations

import re
from typing import List, Sequence, Tuple

from .common import MCNPParseError

_COMMENT_RE = re.compile(r"^ {0,4}[cC](?:\s|$)")
_SHORT_RE = re.compile(r"^(\d*)([rRiI])$")
_PARAM_START = re.compile(r"^[A-Za-z*]")
# a cell parameter's keyword: any word before "=", or a known cell keyword before its value
# without the "=" (MCNP lets it out: "imp:p 1", "u 3", "fill 2")
_CELL_KEYS = (r"imp|vol|pwt|ext|fcl|wwn\d*|dxc\d*|nonu|pd\d*|tmp\d*|u|trcl|lat|fill|"
              r"elpt|cosy|bflcl|unc|mat|rho")
_KEY_RE = re.compile(r"(?:(?<=\s)|^)(\*?[A-Za-z][A-Za-z0-9_]*(?::[A-Za-z0-9#,]+)?)\s*=|"
                     r"(?:(?<=\s)|^)(\*?(?:" + _CELL_KEYS + r")(?::[A-Za-z0-9#,]+)?)(?=\s+[-+\d.(*])",
                     re.I)
_SURF_ID = re.compile(r"^([*+]?)(\d+)$")


def split_input(text: str):
    """Return (title, cell_lines, surface_lines, data_lines) with line numbers."""
    numbered = [(i, ln.expandtabs(8)) for i, ln in enumerate(text.splitlines(), 1)]
    i = 0
    while i < len(numbered) and not numbered[i][1].strip():
        i += 1
    if i < len(numbered) and numbered[i][1].lstrip().lower().startswith("message:"):
        while i < len(numbered) and numbered[i][1].strip():
            i += 1
        while i < len(numbered) and not numbered[i][1].strip():
            i += 1
    if i >= len(numbered):
        raise MCNPParseError("input is empty")
    title = numbered[i][1]
    i += 1
    blocks: List[list] = [[]]
    for item in numbered[i:]:
        if not item[1].strip():
            if len(blocks) == 3:
                break
            blocks.append([])
        else:
            blocks[-1].append(item)
    while len(blocks) < 3:
        blocks.append([])
    return title, blocks[0], blocks[1], blocks[2]


def _cards(block) -> List[Tuple[int, str]]:
    """Join continuation lines, drop comments; returns [(line_no, card_text)]."""
    cards: List[list] = []
    amp = False
    for no, raw in block:
        if _COMMENT_RE.match(raw):
            continue
        text = raw.split("$", 1)[0].rstrip()
        if not text.strip():
            continue
        continuation = amp or (raw.startswith("     ") and bool(cards))
        amp = text.endswith("&")
        if amp:
            text = text[:-1].rstrip()
        if continuation and cards:
            cards[-1][1] += " " + text.strip()
        else:
            cards.append([no, text.strip()])
    return [(n, t) for n, t in cards]


def _to_float(tok: str, ctx: str) -> float:
    t = re.sub(r"(?<=[\d.])[dD](?=[+-]?\d)", "e", tok)
    try:
        return float(t)
    except ValueError:
        raise MCNPParseError(f"{ctx}: '{tok}' is not a number") from None


def parse_floats(tokens: Sequence[str], ctx: str) -> List[float]:
    """Floats with the MCNP ``nR`` (repeat) and ``nI`` (interpolate) shortcuts."""
    out: List[float] = []
    toks = list(tokens)
    i = 0
    while i < len(toks):
        m = _SHORT_RE.match(toks[i])
        if m:
            cnt = int(m.group(1) or 1)
            if not out:
                raise MCNPParseError(f"{ctx}: '{toks[i]}' has nothing to repeat")
            if m.group(2).lower() == "r":
                out.extend([out[-1]] * cnt)
            else:
                if i + 1 >= len(toks):
                    raise MCNPParseError(f"{ctx}: '{toks[i]}' needs a following value")
                a, b = out[-1], _to_float(toks[i + 1], ctx)
                step = (b - a) / (cnt + 1)
                out.extend(a + step * (k + 1) for k in range(cnt))
            i += 1
            continue
        out.append(_to_float(toks[i], ctx))
        i += 1
    return out
