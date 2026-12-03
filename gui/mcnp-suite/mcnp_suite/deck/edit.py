"""Edits of the deck text: tallies (add, keep out / back in, their cells, FMESH, E / T /
C / FM / DE / DF cards and responses), materials (add, keywords, ZAID suffixes, a cell's
material), comments, and stray modifier cards moved to the tally that took their place.
Each takes the deck text and returns the new text; refusals are ValueErrors.

Plain Python (no Dash).
"""
from __future__ import annotations

import re

from . import syntax
from .model import (FMESH_AXIS, MESH_TAGS, TALLY_FAMILY, TALLY_KINDS, fmesh_keywords, live_cards,
                    material_cards, mesh_tag, parse, stash_cards, stray_modifiers, tally_sequence)


def _no_placeholders(b: syntax.Blocks, card: syntax.Card, what: str) -> None:
    if any("{" in b.lines[i] for i in range(card.start, card.end + 1)):
        raise ValueError(f"{what} uses study parameters; edit it in the editor")


def set_zaid_suffix(text: str, mat: int, component: int, suffix: str) -> str:
    """Rewrite one ZAID on M<mat> as ZZZAAA.suffix (or bare ZZZAAA if suffix is empty)."""
    b, mats = material_cards(text)
    if mat not in mats:
        raise ValueError(f"M{mat} not found")
    card, m = mats[mat]
    _no_placeholders(b, card, f"M{mat}")
    comp = m["components"][component]
    new = f"{comp['target']}.{suffix}" if suffix else comp["target"]
    return syntax.replace_span(b, card.spans[comp["token"]], new)


def set_material_keyword(text: str, mat: int, key: str, value: str | None) -> str:
    """Set (or remove, when value is falsy) a keyword such as PLIB on M<mat>."""
    key = key.upper()
    b, mats = material_cards(text)
    if mat not in mats:
        raise ValueError(f"M{mat} not found")
    card, m = mats[mat]
    _no_placeholders(b, card, f"M{mat}")
    kw = m["_kw"].get(key)
    lines = list(b.lines)
    if kw:
        first, last = card.spans[kw["tokens"][0]], card.spans[kw["tokens"][-1]]
        if first[0] != last[0]:
            raise ValueError(f"{key} on M{mat} spans lines; edit it in the editor")
        ln, c0, c1 = first[0], first[1], last[2]
        if value:
            lines[ln] = lines[ln][:c0] + f"{key.lower()}={value}" + lines[ln][c1:]
        else:
            s = lines[ln]
            if s[:c0].strip():                  # not first on the line: eat space before
                while c0 > 0 and s[c0 - 1] == " ":
                    c0 -= 1
            else:                               # first on the line: keep indentation
                while c1 < len(s) and s[c1] == " ":
                    c1 += 1
            lines[ln] = s[:c0] + s[c1:]
            if not lines[ln].strip():
                del lines[ln]
        return "\n".join(lines)
    if not value:
        return text
    ln, _, c1 = card.spans[-1]
    item = f" {key.lower()}={value}"
    if c1 + len(item) > syntax.WIDTH:
        lines[ln + 1:ln + 1] = [syntax.CONT + item.strip()]
    else:
        lines[ln] = lines[ln][:c1] + item + lines[ln][c1:]
    return "\n".join(lines)


def set_card_comment(text: str, block: str, number: int, comment: str) -> str:
    """Put ``$ comment`` on the first line of cell (``block`` "cells"), surface
    ("surfaces") or material ("materials": the M card, whose $ comment names the
    material) card ``number``; an empty comment removes it."""
    b = syntax.blocks(text)
    lines = b.lines
    if block == "materials":
        card = next((c for c in (syntax.cards(lines, *b.data) if b.data else [])
                     if c.name == "M" and c.number == number), None)
    else:
        card = next((c for c in syntax.cards(lines, *(b.surfaces if block == "surfaces"
                                                     else b.cells))
                     if re.fullmatch(rf"[*+]?{number}", (lines[c.start].split() or [""])[0])),
                    None)
    if card is None:
        raise ValueError(f"{block[:-1]} {number} not found")
    comment = " ".join((comment or "").split())
    body = lines[card.start].partition("$")[0].rstrip()
    new = body + (f" $ {comment}" if comment else "")
    if len(new) > MAX_COLUMNS:
        raise ValueError(f"the comment makes {block[:-1]} {number}'s line {len(new)} columns "
                         f"long (MCNP reads {MAX_COLUMNS}): shorten it")
    lines[card.start] = new
    return "\n".join(lines)


MAX_COLUMNS = 128


def reassign_strays(before, text: str) -> tuple[str, list[str], list[str]]:
    """When a tally was renumbered in the editor (F4 -> F14), its modifier cards (E4, FM4,
    DE4 …) still carry the old number: renumber them to follow it. ``before`` is the deck
    as it last was with no stray modifier (or its ``tally_sequence``). Returns (text, what was moved, what is still
    stray). A stray whose tally can't be told (the tally was deleted, or several changed
    at once out of order) is left as it is and listed."""
    strays = stray_modifiers(text)
    if not strays:
        return text, [], []
    old = list(before) if isinstance(before, (list, tuple)) else tally_sequence(before)
    new = tally_sequence(text)
    pairs: dict[int, int] = {}
    if before and len(old) == len(new):
        pairs = {a: b for a, b in zip(old, new) if a != b}
    elif before:
        lost, gained = sorted(set(old) - set(new)), sorted(set(new) - set(old))
        if len(lost) == len(gained) == 1:
            pairs = {lost[0]: gained[0]}
    lines, cards = live_cards(text)
    have = {(c.name, c.number) for c in cards}
    moved, left = [], []
    for n, group in sorted(strays.items()):
        to = pairs.get(n)
        if to is None or to in strays or to not in new:
            left += [f"{c.name}{n}" for c in group]
            continue
        for c in group:
            if (c.name, to) in have:
                left.append(f"{c.name}{n} ({c.name}{to} is there already)")
                continue
            line = lines[c.start]
            m = re.match(rf"^(\s*[*+]?{c.name})({n})(?=\D|$)", line, re.I)
            if not m:
                left.append(f"{c.name}{n}")
                continue
            lines[c.start] = m.group(1) + str(to) + line[m.end():]
            have.add((c.name, to))
            moved.append(f"{c.name}{n} → {c.name}{to}")
    return "\n".join(lines), moved, left


# --------------------------------------------------------------------------
# Edits: text in -> text out
# --------------------------------------------------------------------------
def next_tally_number(text: str, ttype: int) -> int:
    """Lowest free number ending in ``ttype`` (F and FMESH, in the deck or kept out)."""
    used = {t["id"] for t in parse(text)["tallies"]}
    n = ttype
    while n in used:
        n += 10
    return n


def add_tally(text: str, ttype: int, particle: str, entities: str) -> tuple[str, int]:
    """The deck with a new F<n> tally of type ``ttype`` on ``entities`` (cells, surfaces or a
    point), numbered after the deck's tallies of that type; returns (text, n)."""
    if ttype not in TALLY_KINDS:
        raise ValueError(f"F{ttype} is not a tally type")
    if not entities.strip():
        raise ValueError("tally needs at least one cell/surface")
    n = next_tally_number(text, ttype)
    b = syntax.ensure_data_block(text)
    cards = syntax.cards(b.lines, *b.data)
    family = [c for c in cards if c.name in TALLY_FAMILY and c.number]
    at = (family[-1].end + 1) if family else b.data[1]
    new = syntax.wrap(f"F{n}:{particle.lower()}", entities.split())
    return syntax.splice(b, at, new), n


# ------------------------------------------------------------------ in / out of the deck
def _family(cards: list[syntax.Card], numbers: set[int]) -> list[syntax.Card]:
    return [c for c in cards if c.number in numbers and c.number and c.name in TALLY_FAMILY]


def stash_tallies(text: str, numbers) -> str:
    """Take tallies out of the deck: every line of their cards becomes ``c ~ <line>``."""
    numbers = set(numbers)
    b = syntax.blocks(text)
    if b.data is None:
        return text
    lines = list(b.lines)
    for c in _family(syntax.cards(b.lines, *b.data), numbers):
        for i in range(c.start, c.end + 1):
            if not syntax.COMMENT.match(lines[i]):
                lines[i] = syntax.STASH + lines[i]
    return "\n".join(lines)


def unstash_tallies(text: str, numbers) -> str:
    """Put tallies kept out of the deck back (their ``c ~`` prefix removed). Refused when
    the deck already has a tally with that number."""
    numbers = set(numbers)
    b = syntax.blocks(text)
    if b.data is None:
        return text
    live = {c.number for c in syntax.cards(b.lines, *b.data) if c.name in ("F", "FMESH")}
    clash = sorted(numbers & live)
    if clash:
        raise ValueError(f"tally {', '.join(map(str, clash))} is already in the deck: renumber "
                         "one of them first")
    stashed, _ = stash_cards(b)
    lines = list(b.lines)
    for c in _family(stashed, numbers):
        for i in range(c.start, c.end + 1):
            if syntax.STASH_RE.match(lines[i]):
                lines[i] = lines[i][len(syntax.STASH):]
    return "\n".join(lines)


def set_tally_entities(text: str, number: int, entities: str) -> str:
    """Rewrite the cells / surfaces / detector entries of the F card of tally ``number``."""
    toks = entities.split()
    if not toks:
        raise ValueError("a tally needs at least one cell / surface")
    b = syntax.blocks(text)
    if b.data is None:
        raise ValueError("no data block")
    for c in syntax.cards(b.lines, *b.data):
        if c.name == "F" and c.number == number:
            head = b.lines[c.start].split()[0]
            new = syntax.wrap(head, toks, c.comment)
            return syntax.splice(b, c.start, new, drop=(c.start, c.end))
    raise ValueError(f"F{number} is not in the deck")


# ------------------------------------------------------------------ FMESH
def add_fmesh(text: str, particle: str, geom: str, spec: dict) -> tuple[str, int]:
    """A new FMESHn:p (n ends in 4 and is free among F4 / FMESH numbers, §5.11.2).

    geom "xyz": spec lo (x y z), hi (x y z), ints (i j k).
    geom "cyl": spec origin (bottom centre), axis (u v w), radius, height, ints (r z θ),
    vec (θ = 0 direction; default a direction perpendicular to the axis)."""
    def nums(key, n, positive=False):
        v = spec.get(key)
        if v is None or len(v) != n:
            raise ValueError(f"{key}: give {n} number{'s' if n > 1 else ''}")
        v = [float(x) for x in v]
        if positive and any(x <= 0 for x in v):
            raise ValueError(f"{key}: must be positive")
        return v
    g = lambda x: f"{x:g}"
    if geom == "xyz":
        lo, hi = nums("lo", 3), nums("hi", 3)
        ints = [int(x) for x in nums("ints", 3, True)]
        if any(h <= l for l, h in zip(lo, hi)):
            raise ValueError("the upper corner must be above the lower corner on every axis")
        toks = ["GEOM=XYZ", "ORIGIN=" + " ".join(map(g, lo))]
        for a, h, k in zip("IJK", hi, ints):
            toks += [f"{a}MESH={g(h)}", f"{a}INTS={k}"]
    elif geom == "cyl":
        o, ax = nums("origin", 3), nums("axis", 3)
        r, h = nums("radius", 1, True)[0], nums("height", 1, True)[0]
        ints = [int(x) for x in nums("ints", 3, True)]
        if not any(ax):
            raise ValueError("the axis can't be zero")
        vec = spec.get("vec")
        if vec is None:                                 # any direction not along the axis
            vec = [1.0, 0.0, 0.0] if abs(ax[0]) < 0.9 * max(abs(x) for x in ax) else [0.0, 1.0, 0.0]
        toks = ["GEOM=CYL", "ORIGIN=" + " ".join(map(g, o)), "AXS=" + " ".join(map(g, ax)),
                "VEC=" + " ".join(map(g, vec)), f"IMESH={g(r)}", f"IINTS={ints[0]}",
                f"JMESH={g(h)}", f"JINTS={ints[1]}", "KMESH=1", f"KINTS={ints[2]}"]
    else:
        raise ValueError(f"unknown mesh geometry {geom}")
    n = next_tally_number(text, 4)
    b = syntax.ensure_data_block(text)
    cards = syntax.cards(b.lines, *b.data)
    family = [c for c in cards if c.name in TALLY_FAMILY and c.number]
    at = (family[-1].end + 1) if family else b.data[1]
    new = syntax.wrap(f"FMESH{n}:{particle.lower()}", toks)
    return syntax.splice(b, at, new), n


def set_fmesh_bins(text: str, numbers, letter: str, bounds, name: str | None = None) -> str:
    """EMESH (letter "E") or TMESH ("T") on the FMESH cards of ``numbers``: the bin upper
    bounds (MCNP's lowest energy is 0, lowest time −∞), or None to remove them (one bin).
    The library name rides in the card's comment (``$ emesh=<name>``)."""
    key, ints = FMESH_AXIS[letter]
    tag = key.lower()
    for n in numbers:
        b = syntax.blocks(text)
        card = next((c for c in syntax.cards(b.lines, *b.data) if c.name == "FMESH" and c.number == n),
                    None)
        if card is None:
            raise ValueError(f"FMESH{n} is not in the deck")
        kw = fmesh_keywords(card.tokens)
        kw.pop(key, None)
        kw.pop(ints, None)
        toks = []
        for k, vals in kw.items():
            toks += [f"{k}={vals[0]}" if vals else f"{k}="] + vals[1:]
        if bounds is not None:
            vals = [f"{float(x):.6g}" for x in bounds]
            toks += [f"{key}={vals[0]}"] + vals[1:]
        tags = {t: mesh_tag(card, t) for t in MESH_TAGS}
        tags[tag] = name if bounds is not None else None
        comment = "; ".join(f"{t}={v}" for t, v in tags.items() if v)
        head = b.lines[card.start].split()[0]
        new = syntax.wrap(head, toks, comment)
        text = syntax.splice(b, card.start, new, drop=(card.start, card.end))
    return text


def set_fmesh_keyword(text: str, n: int, key: str, values, tag=None) -> str:
    """Set (or with None remove) one keyword of FMESHn, e.g. INC 0 INFINITE; ``tag``
    (name, value) keeps a library name in the card's comment."""
    b = syntax.blocks(text)
    card = next((c for c in syntax.cards(b.lines, *b.data) if c.name == "FMESH" and c.number == n),
                None)
    if card is None:
        raise ValueError(f"FMESH{n} is not in the deck")
    kw = fmesh_keywords(card.tokens)
    kw.pop(key.upper(), None)
    toks = []
    for k, vals in kw.items():
        toks += [f"{k}={vals[0]}" if vals else f"{k}="] + vals[1:]
    if values is not None:
        toks += [f"{key.upper()}={values[0]}"] + list(values[1:])
    tags = {t: mesh_tag(card, t) for t in MESH_TAGS}
    if tag is not None:
        tags[tag[0]] = tag[1]
    comment = "; ".join(f"{t}={v}" for t, v in tags.items() if v)
    head = b.lines[card.start].split()[0]
    return syntax.splice(b, card.start, syntax.wrap(head, toks, comment), drop=(card.start, card.end))


def drop_cards(text: str, names: set[str], numbers: set[int]) -> str:
    """The deck without the data cards named ``names`` with a number in ``numbers``
    (continuation lines too)."""
    while True:
        b = syntax.blocks(text)
        if b.data is None:
            return text
        hit = next((c for c in syntax.cards(b.lines, *b.data)
                    if c.name in names and c.number in numbers), None)
        if hit is None:
            return text
        text = syntax.splice(b, hit.start, [], drop=(hit.start, hit.end))


def set_tally_card(text: str, numbers: list[int], name: str, entries,
                   comment: str = "", follow: list[tuple[str, list[str]]] = ()) -> str:
    """Replace (or add) card ``name`` + n for each tally n. ``entries`` is a token
    list or a function n -> token list. ``follow`` adds more cards right after
    (DF after DE). Passing entries=None removes the card(s)."""
    names = {name} | {f for f, _ in follow}
    text = drop_cards(text, names, set(numbers))
    if entries is None:
        return text
    for n in numbers:
        b = syntax.blocks(text)
        own = [c for c in syntax.cards(b.lines, *b.data) if c.number == n and c.name in TALLY_FAMILY]
        if not own:
            continue
        toks = entries(n) if callable(entries) else entries
        new = syntax.wrap(f"{name}{n}", list(toks), comment)
        for fname, ftoks in follow:
            new += syntax.wrap(f"{fname}{n}", list(ftoks))
        text = syntax.splice(b, own[-1].end + 1, new)
    return text


def set_prefix(text: str, numbers: list[int], prefix: str) -> str:
    """'*' (energy-weighted), '+' or '' on the F card of each tally."""
    b = syntax.blocks(text)
    if b.data is None:
        return text
    lines = list(b.lines)
    for c in syntax.cards(b.lines, *b.data):
        if c.name == "F" and c.number in numbers:
            lines[c.start] = re.sub(r"^(\s*)[*+]?(F\d+)", rf"\g<1>{prefix}\2", lines[c.start],
                                    count=1, flags=re.I)
        elif c.name == "FMESH" and c.number in numbers:
            lines[c.start] = re.sub(r"^(\s*)[*+]?(FMESH\d+)", rf"\g<1>{prefix}\2",
                                    lines[c.start], count=1, flags=re.I)
    return "\n".join(lines)


def set_response(text: str, numbers: list[int], response: dict) -> str:
    """Write DE/DF for every tally in ``numbers`` (replacing any existing)."""
    ie, iv = (response.get("interp") or ["log", "log"])[:2]
    energies = (["LIN"] if ie == "lin" else []) + [f"{e:.5g}" for e in response["energy"]]
    values = (["LIN"] if iv == "lin" else []) + [f"{v:.5e}" for v in response["values"]]
    if len(response["energy"]) != len(response["values"]):
        raise ValueError("response energy/value length mismatch")
    text = drop_cards(text, {"DE", "DF"}, set(numbers))
    for n in numbers:
        b = syntax.blocks(text)
        cards = syntax.cards(b.lines, *b.data)
        own = [c for c in cards if c.number == n and c.name in TALLY_FAMILY]
        if not own:
            continue
        new = (syntax.wrap(f"DE{n}", energies, f"response={response['name']}")
               + syntax.wrap(f"DF{n}", values))
        text = syntax.splice(b, own[-1].end + 1, new)
    return text


def clear_response(text: str, numbers: list[int]) -> str:
    """The deck without the DE / DF cards of tallies ``numbers``."""
    return drop_cards(text, {"DE", "DF"}, set(numbers))


def material_card(material: dict, n: int) -> list[str]:
    """Comment header + M card for a material from the database (matdb): isotopes only,
    weight fractions written negative (MCNP's convention) with 6 significant digits so
    minor isotopes keep their precision; the header carries the source and the density
    to use on the cell card."""
    from ..materials import matdb
    items = []
    for r in material["rows"]:
        items.append(f"{r['zaid']} -{r['w']:.6g}")       # one item per pair: never split
    rho = material.get("density")
    head = [matdb.header(material)[:syntax.WIDTH]]
    if rho:
        head.append(f"c   rho = {rho:g} g/cm3" + (f" = {material['atom_density']:.4e} atoms/b-cm"
                                                 if material.get("atom_density") else ""))
    name = material["name"].replace("$", "").encode("ascii", "replace").decode()
    name = name if len(name) <= 40 else name[:37].rstrip() + "..."   # keep ZAIDs on line 1
    return head + syntax.wrap(f"M{n}", items, name)


def next_material_number(text: str) -> int:
    """The lowest material number the deck doesn't use."""
    b = syntax.blocks(text)
    used = ({c.number for c in syntax.cards(b.lines, *b.data) if c.name == "M" and c.number is not None}
            if b.data else set())
    n = 1
    while n in used:
        n += 1
    return n


def add_material(text: str, material: dict) -> tuple[str, int]:
    """Append an M card after the last one (or at the end of the data block)."""
    b = syntax.ensure_data_block(text)
    cards = syntax.cards(b.lines, *b.data)
    n = next_material_number(text)
    mats = [c for c in cards if c.name == "M"]
    at = (mats[-1].end + 1) if mats else b.data[1]
    return syntax.splice(b, at, material_card(material, n)), n


def set_cell_material(text: str, cell: int, mat: int, rho: float | None) -> str:
    """Make a cell use material ``mat`` at density ``rho`` (negative = g/cm3); ``mat`` 0
    makes it void (its density goes). A LIKE n BUT cell gets MAT= / RHO= set (added if
    absent)."""
    b = syntax.blocks(text)
    lines = b.lines
    card = next((c for c in syntax.cards(lines, *b.cells) if c.name == str(cell)), None)
    if card is None:
        raise ValueError(f"cell {cell} not found")
    _no_placeholders(b, card, f"cell {cell}")
    t, sp = card.tokens, card.spans

    def put(span, new):
        ln, c0, c1 = span
        lines[ln] = lines[ln][:c0] + new + lines[ln][c1:]

    if t and t[0].upper() == "LIKE":
        if mat == 0:
            k = next((j for j, tok in enumerate(t) if tok.upper().startswith("RHO=")), None)
            if k is not None:
                put(sp[k], "")
            m = next((j for j, tok in enumerate(t) if tok.upper().startswith("MAT=")), None)
            if m is not None:
                put(sp[m], "MAT=0")
            else:
                ln, _, c1 = sp[-1]
                lines[ln] = lines[ln][:c1] + " MAT=0" + lines[ln][c1:]
            return "\n".join(lines)
        for key, val in (("RHO", f"{rho:g}"), ("MAT", str(mat))):
            k = next((j for j, tok in enumerate(t) if tok.upper().startswith(key + "=")), None)
            if k is not None:
                put(sp[k], f"{key}={val}")
            else:
                ln, _, c1 = sp[-1]
                lines[ln] = lines[ln][:c1] + f" {key}={val}" + lines[ln][c1:]
        return "\n".join(lines)
    if mat == 0:                                          # -> void
        if t[0] != "0":
            ln1, c0, _ = sp[1]
            ln0, _, c1 = sp[0]
            if ln0 == ln1:                                # "3 -2.3" -> "0" (one token)
                lines[ln0] = lines[ln0][:sp[0][1]] + "0" + lines[ln0][sp[1][2]:]
            else:
                put(sp[1], "")
                put(sp[0], "0")
        return "\n".join(lines)
    if t[0] == "0":                                       # void -> filled
        put(sp[0], f"{mat} {rho:g}")
    else:                                                 # density first: spans stay valid
        put(sp[1], f"{rho:g}")
        put(sp[0], str(mat))
    return "\n".join(lines)
