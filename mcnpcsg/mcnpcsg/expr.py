"""Cell geometry expressions: tokens, the expression tree (intersection, union,
complement, facets) and the surfaces a tree refers to."""
from __future__ import annotations

import re
from typing import List, Set

from .common import MCNPParseError

# ==========================================================================
# 2. cell geometry expressions  ->  small AST
#    ('ref', sign, surface, facet|None) ('and', [..]) ('or', [..])
#    ('not', node) ('cell', id)
# ==========================================================================
_GEO_TOKEN = re.compile(r"\s*(\(|\)|:|#|[+-]?\d+(?:\.\d+)?)")
_REF_RE = re.compile(r"^([+-]?)(\d+)(?:\.(\d+))?$")


def _tokenize_geometry(text: str) -> List[str]:
    pos, toks = 0, []
    while pos < len(text):
        if not text[pos:].strip():
            break
        m = _GEO_TOKEN.match(text, pos)
        if not m:
            raise MCNPParseError(f"cannot parse geometry near '{text[pos:pos + 12]}'")
        toks.append(m.group(1))
        pos = m.end()
    return toks


def _parse_geometry(text: str) -> tuple:
    toks = _tokenize_geometry(text)
    if not toks:
        raise MCNPParseError("cell has no geometry")
    pos = 0

    def peek():
        return toks[pos] if pos < len(toks) else None

    def take():
        nonlocal pos
        t = toks[pos]
        pos += 1
        return t

    def union():
        items = [intersection()]
        while peek() == ":":
            take()
            items.append(intersection())
        return items[0] if len(items) == 1 else ("or", items)

    def intersection():
        items = []
        while peek() not in (None, ":", ")"):
            items.append(term())
        if not items:
            raise MCNPParseError("empty operand in geometry")
        return items[0] if len(items) == 1 else ("and", items)

    def term():
        t = take()
        if t == "#":
            if peek() == "(":
                take()
                node = union()
                if peek() != ")":
                    raise MCNPParseError("missing ')' after '#('")
                take()
                return ("not", node)
            if peek() is None or not re.fullmatch(r"\+?\d+", peek()):
                raise MCNPParseError("'#' must be followed by a cell number or '('")
            return ("not", ("cell", int(take())))
        if t == "(":
            node = union()
            if peek() != ")":
                raise MCNPParseError("missing ')'")
            take()
            return node
        m = _REF_RE.match(t)
        if not m:
            raise MCNPParseError(f"unexpected '{t}' in geometry")
        sign = -1 if m.group(1) == "-" else 1
        return ("ref", sign, int(m.group(2)),
                int(m.group(3)) if m.group(3) else None)

    node = union()
    if pos != len(toks):
        raise MCNPParseError("unbalanced ')' in geometry")
    return node


def ast_refs(node, surfaces: Set[int], cells: Set[int]) -> None:
    """Add the surfaces and cells (#n) a geometry expression refers to into ``surfaces`` and
    ``cells``."""
    t = node[0]
    if t == "ref":
        surfaces.add(node[2])
    elif t == "cell":
        cells.add(node[1])
    elif t in ("and", "or"):
        for c in node[1]:
            ast_refs(c, surfaces, cells)
    elif t == "not":
        ast_refs(node[1], surfaces, cells)
