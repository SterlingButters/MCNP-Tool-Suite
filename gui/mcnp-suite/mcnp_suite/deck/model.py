"""The deck read for the tabs: ``parse(text)`` -> its materials, tallies, cells and
surfaces as plain dicts (what every tab shows), and the questions asked of it (which
cells / surfaces a tally can name, the lines of a tally, stray modifier cards).

Plain Python (no Dash).
"""
from __future__ import annotations

import re
import threading
from collections import OrderedDict

from . import syntax

_RESPONSE_TAG = re.compile(r"response\s*=\s*(.+?)\s*$", re.I)
_TAGS = {"E": "bins", "T": "bins", "C": "bins", "FM": "fm", "DE": "response"}


def _tag(card, key: str) -> str | None:
    """A ``key=value`` tag in the card's $ comment (tags separated by ';')."""
    m = re.search(rf"(?:^|;)\s*{key}\s*=\s*([^;]+?)\s*(?:;|$)", card.comment or "", re.I)
    return m.group(1) if m else None

TALLY_KINDS = {
    1: ("surface current", "surfaces"),
    2: ("surface fluence", "surfaces"),
    4: ("cell fluence", "cells"),
    5: ("point detector", "x y z R0"),
    6: ("energy deposition", "cells"),
    7: ("fission energy", "cells"),
    8: ("pulse height", "cells"),
}

# Cards that hang off a tally number; a new DE/DF goes after the last of these.
TALLY_FAMILY = {"F", "FMESH", "FC", "E", "T", "C", "FM", "DE", "DF", "EM", "TM", "CM",
                "CF", "SF", "FS", "SD", "FU", "FT", "TF", "FQ", "DD"}
# FMESH keywords (manual §5.11.2) and the mesh / energy / time keyword per axis
FMESH_KEYWORDS = ("GEOM", "ORIGIN", "AXS", "VEC", "IMESH", "IINTS", "JMESH", "JINTS",
                  "KMESH", "KINTS", "EMESH", "EINTS", "ENORM", "TMESH", "TINTS", "TNORM",
                  "FACTOR", "OUT", "TR", "INC", "TYPE", "KCLEAR", "TALLY")
FMESH_AXIS = {"E": ("EMESH", "EINTS"), "T": ("TMESH", "TINTS")}


# --------------------------------------------------------------------------
# Material cards
# --------------------------------------------------------------------------
# M card keywords and how many values each takes (manual §5.6.1)
M_KEYWORDS = {"GAS": 1, "ESTEP": 1, "HSTEP": 1, "NLIB": 1, "PLIB": 1, "PNLIB": 1, "ELIB": 1,
              "HLIB": 1, "ALIB": 1, "SLIB": 1, "TLIB": 1, "DLIB": 1, "COND": 1, "REFI": 1,
              "REFC": 4, "REFS": 6}


def material_record(card: syntax.Card) -> dict:
    """Components and keywords of an M card, with token indices for editing.
    Targets may be ZAID, SZAID or name format, optionally with a table suffix."""
    from ..nucdata.ident import split_table, target_key
    comps, kws, bad = [], {}, []
    t, i = card.tokens, 0
    while i < len(t):
        tok = t[i]
        key = re.match(r"^([A-Za-z]+)\s*(=?)(.*)$", tok)
        if key and key.group(1).upper() in M_KEYWORDS:
            k = key.group(1).upper()
            nvals = M_KEYWORDS[k]
            if key.group(3):                      # nlib=80c
                vals, j = [key.group(3)], i + 1
            else:
                j = i + 1
                if not key.group(2) and j < len(t) and t[j].startswith("="):
                    if t[j] != "=":               # nlib =80c
                        vals, j = [t[j][1:]], j + 1
                    else:                         # nlib = 80c
                        j += 1
                        vals = []
                else:
                    vals = []
            while len(vals) < nvals and j < len(t):
                vals.append(t[j])
                j += 1
            kws[k] = {"value": " ".join(vals), "tokens": list(range(i, j)),
                      "joined": bool(key.group(3)) and nvals == 1}
            i = j
            continue
        target, lib = split_table(tok)
        za = target_key(target)
        if za is not None and i + 1 < len(t):
            try:
                frac = float(t[i + 1])
            except ValueError:
                frac = None
            comps.append({"index": len(comps), "token": i, "zaid": tok, "target": target,
                          "za": za, "suffix": lib.lower(), "fraction": frac})
            i += 2
            continue
        bad.append(tok)
        i += 1
    return {"id": card.number, "components": comps,
            "keywords": {k: v["value"].lower() for k, v in kws.items()},
            "_kw": kws, "unparsed": bad}


def _expand_jumps(tokens: list[str]) -> list[str]:
    """nJ / J shorthand -> that many 'j' entries (manual §4.4.5.1)."""
    out = []
    for tok in tokens:
        m = re.fullmatch(r"(\d*)j", tok, re.I)
        out += ["j"] * int(m.group(1) or 1) if m else [tok]
    return out


def material_cards(text: str) -> tuple[syntax.Blocks, dict[int, tuple[syntax.Card, dict]]]:
    """(blocks, {number: (M card, its record)}) for the deck's materials."""
    b = syntax.blocks(text)
    if b.data is None:
        return b, {}
    out = {}
    for c in syntax.cards(b.lines, *b.data):
        if c.name == "M" and c.number is not None:
            out[c.number] = (c, material_record(c))
    return b, out


def bin_count(tokens: list[str]) -> int:
    """Number of entries, expanding MCNP shorthand (Ni, Nilog, Nlog, Nr)."""
    n = 0
    for t in tokens:
        m = re.fullmatch(r"(\d*)(ilog|i|log|r)", t, re.I)       # bare R/I/LOG mean n = 1
        n += int(m.group(1) or 1) if m else 1
    return n


# --------------------------------------------------------------------------
# View model
# --------------------------------------------------------------------------
_PARSED: OrderedDict = OrderedDict()          # text -> model, the last few decks
_PARSED_LOCK = threading.Lock()


def parse(text: str) -> dict:
    """The deck as the tabs read it: materials, tallies (kept-out ones too), cells,
    surfaces, MODE, the AWTAB / XS cards, and whether it has a data block (``ok``).

    Every callback of an edit reads the same text, so models are kept for the last few
    texts: the result is shared, so read it and don't change it."""
    text = text or ""
    with _PARSED_LOCK:
        model = _PARSED.get(text)
        if model is not None:
            _PARSED.move_to_end(text)
            return model
    model = _parse(text)
    model = _with_reads(text, model)
    with _PARSED_LOCK:
        _PARSED[text] = model
        while len(_PARSED) > 8:
            _PARSED.popitem(last=False)
    return model


def _with_reads(text: str, model: dict) -> dict:
    """A deck with READ cards: its cells, surfaces and materials are those of the deck
    with the files read in (mcnpcsg.reads; relative to the open deck's folder), the ones
    from a file marked ``included`` (shown, but not edited here: they aren't in this
    text). Tallies and the rest stay this text's own (their lines are this text's)."""
    from mcnpcsg import reads
    if not reads.has_reads(text):
        return model
    full, notes = reads.expand(text)
    fm = _parse(full)
    if not fm["ok"]:
        return model
    out = dict(model)
    for key in ("cells", "surfaces", "materials"):
        own = {x.get("id") for x in model.get(key, [])}
        out[key] = [x if x.get("id") in own else {**x, "included": True} for x in fm[key]]
    out["reads"] = notes
    return out


def _parse(text: str) -> dict:
    b = syntax.blocks(text)
    if b.data is None:
        return {"tallies": [], "materials": [], "cells": [], "surfaces": [], "m0": {}, "mode": ["n"],
                "awtab": {}, "xs_cards": [], "ok": False}
    cards = syntax.cards(b.lines, *b.data)
    by_key: dict[tuple[str, int], syntax.Card] = {}
    for c in cards:
        if c.number is not None:
            by_key[(c.name, c.number)] = c

    def entries(name: str, n: int, inherit: bool = False):
        c = by_key.get((name, n))
        if c:
            return c.tokens, False
        if inherit and (name, 0) in by_key:
            return by_key[(name, 0)].tokens, True
        return None, False

    tallies = tally_records(cards, by_key, by_key, True)
    stashed, _ = stash_cards(b)
    if stashed:
        sk = {(c.name, c.number): c for c in stashed if c.number is not None}
        tallies += tally_records(stashed, {**{k: v for k, v in by_key.items() if k[1] == 0}, **sk},
                            by_key, False)
        tallies.sort(key=lambda t: t["line"])           # in deck order, kept-out ones in place

    cells = syntax.cells(b.lines)
    used: dict[int, list[dict]] = {}
    for cell in cells:
        if cell["mat"]:
            used.setdefault(cell["mat"], []).append({"cell": cell["id"], "rho": cell["rho"]})

    materials, m0 = [], {}
    for c in cards:
        if c.name != "M" or c.number is None:
            continue
        m = material_record(c)
        if c.number == 0:
            m0 = m["keywords"]
            continue
        zaids = [x["zaid"] for x in m["components"]]
        kw = " ".join(f"{k.lower()}={v}" for k, v in m["keywords"].items())
        materials.append({"id": c.number, "card": f"M{c.number}",
                          "label": syntax.card_label(b.lines, c),
                          "library": library_ref(b.lines, c),
                          "components": m["components"], "keywords": m["keywords"],
                          "count": len(zaids), "libs": kw,
                          "used_in": used.get(c.number, []),
                          "zaids": " ".join(zaids[:5]) + (" …" if len(zaids) > 5 else "")})
    from ..nucdata.ident import target_key
    mx: dict[int, dict[str, list[str]]] = {}
    for c in cards:
        if c.name == "MX" and c.number is not None:
            for part in (c.particles or "n").split(","):
                mx.setdefault(c.number, {})[part] = _expand_jumps(c.tokens)
    for m in materials:
        m["mx"] = mx.get(m["id"], {})
    awtab = {}
    for c in cards:
        if c.name == "AWTAB":
            for z, a in zip(c.tokens[0::2], c.tokens[1::2]):
                key = target_key(z)
                try:
                    if key is not None:
                        awtab[str(key)] = float(a)
                except ValueError:
                    pass
    xs_cards = [" ".join(c.tokens) for c in cards if c.name == "XS"]
    mode = next((c.tokens for c in cards if c.name == "MODE"), ["n"])
    return {"tallies": tallies, "materials": materials, "m0": m0, "cells": cells,
            "surfaces": syntax.surfaces(b.lines),
            "mode": [p.lower() for p in mode], "awtab": awtab, "xs_cards": xs_cards, "ok": True}


def fmesh_keywords(tokens: list[str]) -> dict[str, list[str]]:
    """FMESH entries by keyword: 'IMESH=5 10', 'IMESH= 5 10' and 'IMESH = 5 10'."""
    out: dict[str, list[str]] = {}
    key = None
    for tok in tokens:
        k, eq, v = tok.partition("=")
        if k.upper() in FMESH_KEYWORDS and (eq or tok.upper() == k.upper()):
            key = k.upper()
            out.setdefault(key, [])
            if v:
                out[key].append(v)
        elif key and tok.strip("="):
            out[key].append(tok.lstrip("="))
    return out


def _fine(kw: dict, mesh: str, ints: str) -> int:
    """Fine bins along one mesh axis (or energy / time): Σ INTS, default 1 per coarse value."""
    n = len(kw.get(mesh, []))
    counts = kw.get(ints) or ["1"] * n
    try:
        return sum(int(float(x)) for x in counts)
    except ValueError:
        return n


def mesh_tag(card, key: str) -> str | None:
    """The value of ``key=`` in a card's $-comment (the editor's tags: bins=, fm= …), or None."""
    m = re.search(rf"{key}\s*=\s*([^;]+)", card.comment or "", re.I)
    return m.group(1).strip() if m else None


def tally_records(cards: list[syntax.Card], by_key: dict, live: dict, in_deck: bool) -> list[dict]:
    """Tally rows from F / FMESH cards and the cards that hang off their numbers.
    ``by_key``: the cards to read modifiers from; ``live``: the deck's own (E0 / DE0 …)."""
    out = []
    for c in cards:
        if c.name not in ("F", "FMESH") or not c.number:
            continue
        n = c.number
        mesh = c.name == "FMESH"
        slots: dict = {}
        if mesh:
            kw = fmesh_keywords(c.tokens)
            for letter in ("E", "T"):
                key, ints = FMESH_AXIS[letter]
                vals = kw.get(key, [])
                slots[letter] = ({"name": mesh_tag(c, key.lower()), "tokens": vals,
                                  "inherited": False, "n": _fine(kw, key, ints), "mesh": True}
                                 if vals else {})
            slots["C"] = {}
            geom = (kw.get("GEOM") or ["xyz"])[0].lower()
            geom = {"rec": "xyz", "rzt": "cyl"}.get(geom, geom)
            dims = [_fine(kw, a + "MESH", a + "INTS") for a in "IJK"]
            on = f"{geom} " + "×".join(str(d) for d in dims)
            kind = "mesh tally"
        else:
            for letter in ("E", "T", "C"):
                own = by_key.get((letter, n))
                dflt = live.get((letter, 0))
                src = own or dflt
                slots[letter] = ({"name": _tag(src, "bins"), "tokens": src.tokens,
                                  "inherited": own is None, "n": bin_count(
                                      [t for t in src.tokens if not re.fullmatch(r"nt|t|c|\*", t, re.I)])}
                                 if src else {})
            on = " ".join(c.tokens)
            kind = TALLY_KINDS.get(n % 10, ("unknown", ""))[0]
        fmc = by_key.get(("FM", n))
        slots["FM"] = {"name": _tag(fmc, "fm"), "tokens": fmc.tokens} if fmc else {}
        if fmc:                         # the multiplier part and the attenuator part
            from ..tallies.attenuators import split_fm
            try:
                mpart, apart = split_fm(fmc.tokens)
            except ValueError:
                mpart, apart = list(fmc.tokens), []
            slots["FM"].update(mult=mpart, att=apart, att_name=_tag(fmc, "att"))
            if not mpart:
                slots["FM"]["name"] = None
        slots["DE"] = _response_slot({**live, **by_key} if not in_deck else by_key, n)
        slots["FT"] = _special_slot(c, by_key, n, mesh)
        for card in ("EM", "TM", "CM"):            # multipliers per bin (library: em= …)
            x = by_key.get((card, n))
            slots[card] = {"name": _tag(x, card.lower()), "tokens": list(x.tokens)} if x \
                else {}
        fc = by_key.get(("FC", n))
        e, t_ = slots["E"], slots["T"]
        head = "FMESH" if mesh else "F"
        out.append({
            "id": n, "type": 4 if mesh else n % 10, "prefix": c.prefix, "mesh": mesh,
            "in_deck": in_deck, "line": c.start, "key": n if in_deck else -n,
            "particles": [p for p in c.particles.split(",") if p],
            "tally": f"{c.prefix}{head}{n}:{c.particles}" if c.particles else f"{c.prefix}{head}{n}",
            "kind": kind,
            "on": on,
            "energy": _slot_text(e, "E0"),
            "time": _slot_text(t_, "T0"),
            "cosine": _slot_text(slots["C"], "C0"),
            "multiplier": (slots["FM"].get("name") or " ".join(slots["FM"].get("mult", [])))
            if slots["FM"].get("mult") else "",
            "attenuator": (slots["FM"].get("att_name") or " ".join(slots["FM"].get("att", [])))
            if slots["FM"].get("att") else "",
            "response": _response_text(slots["DE"]),
            "special": (slots["FT"].get("name") or slots["FT"].get("text", ""))
            if slots["FT"].get("tokens") else "",
            **{card.lower(): (slots[card].get("name") or " ".join(slots[card]["tokens"]))
               if slots[card] else "" for card in ("EM", "TM", "CM")},
            "comment": " ".join(fc.tokens) if fc else "",
            "slots": slots,
        })
    return out


def _special_slot(card: syntax.Card, by_key: dict, n: int, mesh: bool) -> dict:
    """The tally's special treatments (``tallies.special``): its FT card (and FU), or an
    FMESH's INC keyword, with the configuration's name when the suite wrote it."""
    from ..tallies import collisions, special
    if mesh:
        vals = fmesh_keywords(card.tokens).get("INC")
        if not vals:
            return {}
        try:
            r = collisions.from_inc(vals)
        except ValueError:
            r = []
        return {"name": mesh_tag(card, "inc"), "tokens": ["INC"] + list(vals),
                "text": "INC " + collisions.text(r), "mesh": True, "fu": False}
    return special.slot(by_key.get(("FT", n)), by_key.get(("FU", n)), _tag)


def stash_cards(b: syntax.Blocks) -> tuple[list[syntax.Card], list[int]]:
    """The cards of the tallies kept out of the deck (``c ~ `` lines in the data block),
    with their line numbers mapped back to the deck's (``syntax.Card.start`` / ``end`` /
    ``spans`` index the deck's lines). Returns (cards, deck line of each stash line)."""
    if b.data is None:
        return [], []
    where = [i for i in range(*b.data) if syntax.STASH_RE.match(b.lines[i])]
    if not where:
        return [], []
    mini = [b.lines[i][len(syntax.STASH):] for i in where]
    cards = syntax.cards(mini, 0, len(mini))
    for c in cards:
        c.start, c.end = where[c.start], where[c.end]
        c.spans = [(where[ln], c0 + len(syntax.STASH), c1 + len(syntax.STASH)) for ln, c0, c1 in c.spans]
    return cards, where


def library_ref(lines: list[str], card: syntax.Card) -> str:
    """Material-database id ('pnnl-392', 'user-3f2a1b9c') from the comment lines
    written above a library M card ('c PNNL-15870 Rev. 2, #392 …', 'c library user-… …')."""
    i = card.start - 1
    while i >= 0 and syntax.COMMENT.match(lines[i]):
        m = re.search(r"\blibrary (user-[0-9a-f]+)", lines[i])     # yours (may cite PNNL)
        if m:
            return m.group(1)
        m = re.search(r"PNNL-15870 Rev\. 2, #(\d+)", lines[i])
        if m:
            return f"pnnl-{m.group(1)}"
        i -= 1
    return ""


def tally_targets(model: dict, what: str) -> list[dict]:
    """Options for a new tally's cells or surfaces: those the deck defines, the ones not
    part of the geometry disabled (a cell of a universe nothing fills; a surface no cell
    uses), labelled with their $-comments."""
    cells = model.get("cells", [])
    filled = {u for c in cells for u in c.get("fills", [])}
    if what == "cells":
        out = []
        for c in cells:
            u = c.get("universe", 0)
            reach = u == 0 or u in filled
            bits = [str(c["id"])] + ([c["comment"]] if c.get("comment") else [])
            if u:
                bits.append(f"universe {u}" + ("" if reach else ", filled nowhere"))
            if c.get("imp0"):
                bits.append("importance 0")
            out.append({"label": " · ".join(bits), "value": str(c["id"]), "disabled": not reach,
                        "search": " ".join(bits)})
        return out
    used = {s for c in cells for s in c.get("surfaces", [])}
    bodies = {s.split(".")[0] for s in used}
    out = []
    for srf in model.get("surfaces", []):
        n, kind = srf["id"], srf["kind"]
        note = [kind] + ([srf["comment"]] if srf.get("comment") else [])
        facets = syntax.MACROBODY_FACETS.get(kind, 0)
        if facets:
            for k in range(1, facets + 1):
                f = f"{n}.{k}"
                ok = n in bodies or f in used
                out.append({"label": " · ".join([f, f"{kind} facet {k}"] + note[1:]
                                                 + ([] if ok else ["on no cell"])),
                            "value": f, "disabled": not ok})
        else:
            ok = n in used
            out.append({"label": " · ".join([n] + note + ([] if ok else ["on no cell"])),
                        "value": n, "disabled": not ok})
    return out


def tally_lines(text: str, key: int) -> str:
    """The deck's lines of a tally and its modifier cards (key n: in the deck; −n: kept
    out, its ``c ~`` lines), in deck order."""
    b = syntax.blocks(text)
    if b.data is None:
        return ""
    n = abs(key)
    if key > 0:
        cards = syntax.cards(b.lines, *b.data)
    else:
        cards, _ = stash_cards(b)
    own = [c for c in cards if c.number == n and c.name in TALLY_FAMILY]
    rows = sorted({i for c in own for i in range(c.start, c.end + 1)})
    return "\n".join(b.lines[i] for i in rows)


def entity_names(model: dict, tally: dict) -> str:
    """The $-comments of the cells (cell tallies) or surfaces (surface tallies) a tally is
    on, in its order: what the Tallies table shows as Names."""
    kind = TALLY_KINDS.get(tally.get("type") or 0, ("", ""))[1]
    if tally.get("mesh") or kind not in ("cells", "surfaces"):
        return ""
    if kind == "cells":
        names = {str(c["id"]): c.get("comment") or "" for c in model.get("cells", [])}
    else:
        names = {s["id"]: s.get("comment") or "" for s in model.get("surfaces", [])}
    on = re.sub(r"\[[^\]]*\]", " ", tally.get("on") or "")     # lattice indices
    out = []
    for tok in re.findall(r"\d+(?:\.\d+)?", on):
        name = names.get(tok) or (names.get(tok.split(".")[0]) if kind == "surfaces" else "")
        if name and name not in out:
            out.append(name)
    return ", ".join(out)


# tally cards and the cards that hang off a tally by number (not the tally cards themselves)
MODIFIER_CARDS = TALLY_FAMILY - {"F", "FMESH"}


def live_cards(text: str) -> tuple[list[str], list[syntax.Card]]:
    """(lines, data cards) of the deck; no cards without a data block."""
    b = syntax.blocks(text)
    if b.data is None:
        return b.lines, []
    return b.lines, syntax.cards(b.lines, *b.data)


def stray_modifiers(text: str) -> dict[int, list[syntax.Card]]:
    """Modifier cards (E4, FM4, DE4 …) whose tally number no tally card in the deck has,
    by number (n = 0 cards are defaults for every tally, never stray)."""
    _, cards = live_cards(text)
    tallies = {c.number for c in cards if c.name in ("F", "FMESH") and c.number}
    out: dict[int, list[syntax.Card]] = {}
    for c in cards:
        if c.name in MODIFIER_CARDS and c.number and c.number not in tallies:
            out.setdefault(c.number, []).append(c)
    return out


def tally_sequence(text: str) -> list[int]:
    """The deck's tally numbers (F and FMESH) in the order they are written."""
    _, cards = live_cards(text)
    return [c.number for c in cards if c.name in ("F", "FMESH") and c.number]


def _response_slot(by_key: dict, n: int) -> dict:
    """DE/DF for tally n, else DE0/DF0 (§5.9.8: n = 0 applies to every tally
    without its own). DFn IC=… with no DE card is a built-in response."""
    for num, inherited in ((n, False), (0, True)):
        de, df = by_key.get(("DE", num)), by_key.get(("DF", num))
        if not (de or df):
            continue
        kw = {}
        for tok in (df.tokens if df else []):
            k, eq, v = tok.partition("=")
            if eq:
                kw[k.upper()] = v
        if "IC" in kw and not de:
            return {"name": f"IC={kw['IC']}", "present": True, "builtin": kw, "inherited": inherited}
        name = _tag(de, "response") if de else None
        return {"name": name, "present": True, "inherited": inherited}
    return {}


def _response_text(slot: dict) -> str:
    if not slot:
        return ""
    name = slot.get("name") or "custom"
    return f"{name} · DE0" if slot.get("inherited") else name


def _slot_text(slot: dict, default_name: str) -> str:
    if not slot:
        return ""
    if slot.get("name") and not slot.get("inherited"):
        return slot["name"]
    return f"{default_name} · {slot['n']}" if slot.get("inherited") else f"{slot['n']} bins"


MESH_TAGS = ("emesh", "tmesh", "inc")       # library names in an FMESH card's comment
