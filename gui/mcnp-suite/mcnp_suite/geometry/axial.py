"""Axial zones: a unit stacked in z, with materials or densities swapped zone by zone
(enrichment zones, coolant density by height, a plenum …).

A stack is a universe whose cells are cut only by pz planes, each filled with a universe.
The zones cover all of z (the first goes down without end, the last up), so a stack fills
a cell, or the elements of a lattice, like any other unit; z is that cell's frame:

    c ---- core by height: axial zones of core (universe 40)
    700   0  -701             fill=40 u=60 imp:n=1  $ zone 1
    c      zone 2 swaps m3 -0.74 > m3 -0.7
    701   0  701 -702         fill=61 u=60 imp:n=1  $ zone 2
    702   0  702              fill=40 u=60 imp:n=1  $ zone 3

The base (40) is the unit as built. A zone with swaps holds a copy of it in which those
materials / densities are replaced: only the universes that hold a swapped material are
copied (with the ones above them), the rest are shared with the base. The swaps (the
comment lines above each zone) and the base are the state; the copies are rewritten from
them after every change, keeping their universe and cell numbers so tallies on them stay
valid. Zones with the same swaps share one copy.

    add(text, base, name, bottom, top, n) -> (text, S)   n equal zones between two planes
                                                        (and one below, one above)
    set_planes(text, S, planes) -> text      move / add / remove planes; swaps kept by place
    set_swaps(text, S, zones, changes) -> text   {(mat, rho): (mat, rho) or None (undo)}
    set_temperatures(text, S, zones, T, xs) -> text   zones at T kelvin (None: as built)
    rebuild(text, S) / follow(text) -> text  copies brought in line with their base
    stale(text, S) -> bool
    base_materials(text, S) -> [{mat, rho, cells}]
    delete(text, S) -> text                  the stack, its planes and its copies
"""
from __future__ import annotations

import math
import re
from typing import Dict, List, Optional, Sequence, Tuple

from . import lattices as L
from ..materials import temperature

Key = Tuple[int, Optional[float]]                # (material, density); (0, None) is void
_U_PARAM = re.compile(r"(?i)(?<![\w*:])u\s*=\s*-?\d+")
_ONE_FILL = re.compile(r"(?i)(\*?fill)\s*=\s*(\d+)(\s*\([^)]*\))?")


# ------------------------------------------------------------------ reading
def _deck(text: str):
    lines, (c0, c1), (s0, s1) = L._blocks(text or "")
    cells = L._cells(lines, c0, c1)
    surfs = L._surfaces(lines, s0, s1)
    by_u: Dict[int, List[dict]] = {}
    for c in cells:
        by_u.setdefault(c["u"], []).append(c)
    for cs in by_u.values():
        cs.sort(key=lambda c: c["card"].start)
    return lines, cells, surfs, by_u


def _kids(by_u, x: int) -> List[int]:
    out: List[int] = []
    for c in by_u.get(x, []):
        for k in L._fills_of(c):
            if k not in out and k != x:
                out.append(k)
    return out


def _tree(by_u, x: int) -> List[int]:
    """``x`` and every universe inside it."""
    out, todo = [], [x]
    while todo:
        u = todo.pop()
        if u in out or u not in by_u:
            continue
        out.append(u)
        todo += _kids(by_u, u)
    return out


def _stack(text: str, s: int) -> dict:
    unit = L.model(text)["units"].get(str(s))
    if unit is None or unit["kind"] != "stack":
        raise ValueError(f"universe {s} isn't a stack of axial zones")
    return unit


def _same(a: Optional[float], b: Optional[float]) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= 1e-9 * max(1.0, abs(a))


def _key(c: dict) -> Key:
    return (c["mat"], c["rho"] if c["mat"] else None)


def _lookup(swaps: Dict[Key, Key], k: Key) -> Optional[Key]:
    for a, b in swaps.items():
        if a[0] == k[0] and _same(a[1], k[1]):
            return b
    return None


def _swaps_of(zone: dict) -> Dict[Key, Key]:
    return {(m, r): (m2, r2 if m2 else None) for m, r, m2, r2 in zone["swaps"]}


def base_materials(text: str, s: int) -> List[dict]:
    """The materials (and densities) in the stack's base unit: what a zone can swap, with
    how many cell cards hold each."""
    unit = _stack(text, s)
    if unit["base"] is None:
        return []
    _, _, _, by_u = _deck(text)
    seen: Dict[Key, int] = {}
    for u in _tree(by_u, unit["base"]):
        for c in by_u.get(u, []):
            if c["mat"] and not c["like"]:
                k = next((x for x in seen if x[0] == c["mat"] and _same(x[1], c["rho"])),
                         _key(c))
                seen[k] = seen.get(k, 0) + 1
    return [{"mat": m, "rho": r, "cells": n} for (m, r), n in sorted(
        seen.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0))]


# ------------------------------------------------------------------ copies
def _fill_array(ranges, entries: Sequence[int]) -> List[str]:
    (i1, i2), (j1, j2), (k1, k2) = ranges
    out = [f"{L.CONT}fill={i1}:{i2} {j1}:{j2} {k1}:{k2}"]
    ni = i2 - i1 + 1
    for r in range(0, len(entries), ni):
        row = [str(v) for v in entries[r:r + ni]]
        if len(L.CONT + " ".join(row)) > L.D.syntax.WIDTH:
            row = L._compress(row)
        out += L._wrap_row(row)
    return out


_TMP = re.compile(r"(?i)(?<![\w*:])tmp\d*\s*=\s*\S+")


def _card(c: dict, cid: int, u: int, swaps, kidmap: Dict[int, int],
          ids: Dict[int, int], T: Optional[float] = None) -> List[str]:
    """Cell ``c`` written as cell ``cid`` of universe ``u``: its material swapped, the
    universes it holds mapped, its #n complements renumbered."""
    if c["like"]:
        raise ValueError(f"cell {c['id']} is LIKE … BUT: write it out in full to give it an "
                         f"axial zone")
    toks = c["card"].tokens
    n_head = 2 if c["mat"] else 1
    rest = " ".join(toks[n_head + len(c["geo"]):])
    new = _lookup(swaps, _key(c)) if c["mat"] else None
    mat, rho = new if new is not None else _key(c)
    geo = " ".join(re.sub(r"#(\d+)", lambda m: f"#{ids.get(int(m.group(1)), m.group(1))}", g)
                   for g in c["geo"])
    f = c["fill"] or {}
    array = None
    if f.get("single") is not None:
        rest = _ONE_FILL.sub(lambda m: f"{m.group(1)}={kidmap.get(int(m.group(2)), m.group(2))}"
                             f"{m.group(3) or ''}", rest)
    elif f.get("ranges"):
        if f.get("entries") is None:
            raise ValueError(f"cell {c['id']}: {f.get('why')} (copying it needs a plain one)")
        array = _fill_array(f["ranges"], [kidmap.get(v, v) for v in f["entries"]])
        rest = L._FILL_PARAM.sub(" ", rest)
    rest = _U_PARAM.sub(" ", rest)
    if T is not None:                            # the zone's temperature (free-gas kT)
        rest = _TMP.sub(" ", rest) + f" tmp={temperature.KT(T):.4e}"
    lines = L._cell_line(cid, L._matpart(mat, rho), f"{geo:<14}",
                         " ".join([f"u={u}"] + rest.split()), c["comment"])
    return lines + (array or [])


def _plan(by_u, base: int, swaps: Dict[Key, Key], pool: Dict[int, int], claimed: set,
          new_u, shared: dict) -> Tuple[int, Dict[int, Tuple[int, Dict[int, int]]]]:
    """The universe a zone with ``swaps`` holds (``base`` itself if nothing changes), and
    the copies it needs: {copy: (original, its universes mapped)}. ``pool``: copies that
    can be reused, by original; ``shared``: copies made for other zones, by (original, the
    swaps that reach into it), so zones whose swaps differ elsewhere still share them."""
    memo: Dict[int, int] = {}
    copies: Dict[int, Tuple[int, Dict[int, int]]] = {}
    inside: Dict[int, set] = {}

    def keys(x: int) -> set:                     # the (material, density) pairs in x's tree
        if x not in inside:
            inside[x] = set()
            inside[x] = {_key(c) for c in by_u.get(x, []) if c["mat"]}.union(
                *(keys(k) for k in _kids(by_u, x)))
        return inside[x]

    def version(x: int) -> int:
        if x in memo:
            return memo[x]
        memo[x] = x                              # (a loop: MCNP would refuse it anyway)
        reach = _swkey({a: b for a, b in swaps.items()
                        if any(k[0] == a[0] and _same(k[1], a[1]) for k in keys(x))})
        if not reach:
            return x
        if (x, reach) in shared:
            memo[x] = shared[(x, reach)]
            return memo[x]
        kidmap = {k: version(k) for k in _kids(by_u, x)}
        y = pool.get(x)
        if y is None or y in claimed:
            y = new_u()
        claimed.add(y)
        copies[y] = (x, kidmap)
        shared[(x, reach)] = y
        memo[x] = y
        return y

    return version(base), copies


def _swkey(swaps: Dict[Key, Key]) -> tuple:
    return tuple(sorted((a[0], a[1] or 0.0, b[0], b[1] or 0.0) for a, b in swaps.items()))


def _sig(by_u, x: int, swaps: Dict[Key, Key], memo: dict):
    """What universe ``x`` holds, with ``swaps`` applied, as a comparable value (cell and
    universe numbers left out)."""
    mk = (x, _swkey(swaps))
    if mk in memo:
        return memo[mk]
    memo[mk] = None
    ids = {c["id"]: k for k, c in enumerate(by_u.get(x, []))}
    out = []
    for c in by_u.get(x, []):
        k = _lookup(swaps, _key(c)) if c["mat"] else None
        mat, rho = k if k is not None else _key(c)
        geo = tuple(re.sub(r"#(\d+)", lambda m: f"#@{ids.get(int(m.group(1)), m.group(1))}", g)
                    for g in c["geo"])
        params = tuple(sorted((a, b) for a, b in c["params"].items()
                              if a not in ("U", "FILL", "*FILL") and not a.startswith("TMP")))
        f = c["fill"] or {}
        if f.get("single") is not None:
            kids = (_sig(by_u, f["single"], swaps, memo), str(f.get("shift")))
        elif f.get("entries"):
            subs = {v: _sig(by_u, v, swaps, memo) for v in set(f["entries"])}
            kids = (tuple(map(tuple, f["ranges"])), tuple(subs[v] for v in f["entries"]))
        else:
            kids = None
        out.append((mat, None if rho is None else round(rho, 9), geo, params, kids))
    res = hash(tuple(out))
    memo[mk] = res
    return res


def stale(text: str, s: int) -> bool:
    """Whether the stack's zone copies differ from its base with their swaps (the base was
    changed since)."""
    unit = _stack(text, s)
    if unit["base"] is None:
        return False
    _, _, _, by_u = _deck(text)
    memo: dict = {}
    keys = set()
    for u in _tree(by_u, unit["base"]):
        keys |= {_key(c) for c in by_u.get(u, []) if c["mat"]}
    for z in unit["zones"]:
        sw = _swaps_of(z)
        if z.get("T") is not None:               # its materials at the zone's temperature
            eff = {}
            for k in keys:
                m2, r2 = _lookup(sw, k) or k
                hot = temperature._find(text, m2, z["T"]) if m2 else 0
                if m2 and hot is None:
                    return True
                eff[k] = (hot, r2) if m2 else (0, None)
            sw = eff
        if _sig(by_u, z["u"], {}, memo) != _sig(by_u, unit["base"], sw, memo):
            return True
    return False


# ------------------------------------------------------------------ writing
def _zone_lines(name: str, base_name: str, base: int, s: int, zones: List[dict],
                cids: List[int], sids: List[int], imp: str) -> List[str]:
    out = [f"{L.HEADER}{name}: axial zones of {base_name} (universe {base})"]
    n = len(zones)
    for k, z in enumerate(zones):
        for (m, r), (m2, r2) in z["swaps"].items():
            to = f"m{m2} {L._fmt(r2)}" if m2 else "void"
            out.append(f"c      zone {k + 1} swaps m{m} {L._fmt(r)} > {to}")
        if z.get("T") is not None:
            out.append(f"c      zone {k + 1} at {z['T']:g} K")
        geo = " ".join(([str(sids[k - 1])] if k else []) + ([f"-{sids[k]}"] if k < n - 1 else []))
        out += L._cell_line(cids[k], "0", f"{geo:<14}", f"fill={z['u']} u={s} {imp}".strip(),
                            f"{base_name}, zone {k + 1}" + (f", {z['T']:g} K"
                                                            if z.get("T") is not None else ""))
    return out


def _write(text: str, s: Optional[int], name: str, base: int, planes: Sequence[float],
           swaps: Sequence[Dict[Key, Key]], temps: Optional[Sequence[Optional[float]]] = None,
           xs=None) -> Tuple[str, int]:
    """The deck with stack ``s`` (None: a new one) written as ``planes`` (z, rising), a
    swap list and a temperature (K, None: as the base) per zone, and its copies made to
    match: a zone at a temperature holds its materials at that temperature (written by
    ``materials.temperature``) with TMP set on its cells."""
    planes, swaps = list(planes), [dict(x) for x in swaps]
    temps = list(temps) if temps is not None else [None] * len(swaps)
    if any(b <= a for a, b in zip(planes, planes[1:])) or not planes:
        raise ValueError("the planes must rise, and a stack needs at least one")
    if len(swaps) != len(planes) + 1 or len(temps) != len(swaps):
        raise ValueError("one swap list and one temperature per zone")
    for t in temps:
        if t is not None and not 0 < t < 1e5:
            raise ValueError(f"{t:g} K: a temperature is above 0 K (and below 100 000 K)")
    lines, cells, surfs, by_u = _deck(text)
    if base not in by_u:
        raise ValueError(f"universe {base} isn't in the deck")
    # the materials at the zones' temperatures, from the base's (rewritten every time:
    # the base's composition may have changed)
    hot: Dict[Tuple[int, float], int] = {}
    if any(t is not None for t in temps):
        mats = {c["mat"] for u in _tree(by_u, base) for c in by_u.get(u, []) if c["mat"]}
        for sw in swaps:
            mats |= {b[0] for b in sw.values() if b[0]}
        for t in sorted({t for t in temps if t is not None}):
            for mt in sorted(mats):
                text, hot[(mt, t)] = temperature.ensure(text, mt, t, xs)
        lines, cells, surfs, by_u = _deck(text)
    keys = set()
    for u in _tree(by_u, base):
        keys |= {_key(c) for c in by_u.get(u, []) if c["mat"]}
    effective = []
    for sw, t in zip(swaps, temps):
        if t is None:
            effective.append(sw)
            continue
        eff = {}
        for k in keys:
            m2, r2 = _lookup(sw, k) or k
            eff[k] = (hot[(m2, t)], r2) if m2 else (0, None)
        effective.append(eff)
    m = L.model(text)
    old = m["units"].get(str(s)) if s is not None else None
    if s is not None and (old is None or old["kind"] != "stack"):
        raise ValueError(f"universe {s} isn't a stack of axial zones")
    L._check_cells_can_be_added(text)
    used_u = {c["u"] for c in cells} | {x for c in cells for x in L._fills_of(c)}
    top = [max(used_u | {0})]

    def new_u():
        top[0] += 1
        return top[0]

    if s is None:
        s = new_u()
    if s in _tree(by_u, base):
        raise ValueError("a stack can't go inside its own base")

    # copies that exist now (in this stack's zones), by original
    holders: Dict[int, set] = {}                 # universe -> the cells that fill it
    for c in cells:
        for x in L._fills_of(c):
            holders.setdefault(x, set()).add(c["id"])
    copy_of: Dict[int, int] = {}
    for u, cs in by_u.items():
        for ln in L._comments_above(lines, cs[0]["card"]):
            mm = L.COPY_HEAD.match(ln.strip())
            if mm and int(mm.group(1)) == u:
                copy_of[u] = int(mm.group(2))
    zones_old = old["zones"] if old else []
    mine = set()                                 # this stack's copies, reachable from it
    for z in zones_old:
        mine |= {y for y in _tree(by_u, z["u"]) if y in copy_of}
    inside_mine = {c["id"] for y in mine for c in by_u.get(y, [])} | {z["cell"] for z in zones_old}
    mine = {y for y in mine if holders.get(y, set()) <= inside_mine}   # nobody else holds it

    # plan: zones with the same swaps share a copy; reuse copies by original
    claimed: set = set()
    shared: dict = {}
    plans: Dict[int, Tuple[int, Dict[int, int]]] = {}
    plan_sw: Dict[int, Dict[Key, Key]] = {}
    plan_t: Dict[int, Optional[float]] = {}
    fills: List[int] = []
    by_swaps: Dict[tuple, int] = {}
    for k, (sw, t) in enumerate(zip(effective, temps)):
        swaps[k] = {a: b for a, b in swaps[k].items()
                    if not (a[0] == b[0] and _same(a[1], b[1]))}
        sw = {a: b for a, b in sw.items() if not (a[0] == b[0] and _same(a[1], b[1]))}
        key = (tuple(sorted((a[0], a[1] or 0, b[0], b[1] or 0) for a, b in sw.items())), t)
        if key in by_swaps:
            fills.append(by_swaps[key])
            continue
        if t is not None:
            shared = {}                          # (copies at a temperature aren't shared)
        pool: Dict[int, int] = {}
        old_k = zones_old[k]["u"] if k < len(zones_old) else None
        for zz in zones_old:                     # the zone's own copies first, then any
            if zz["u"] == old_k:
                for y in _tree(by_u, zz["u"]):
                    if y in mine:
                        pool.setdefault(copy_of[y], y)
        for y in sorted(mine):
            pool.setdefault(copy_of[y], y)
        v, copies = _plan(by_u, base, sw, pool, claimed, new_u, shared)
        plans.update(copies)
        plan_sw.update({y: sw for y in copies})
        plan_t.update({y: t for y in copies})
        by_swaps[key] = v
        fills.append(v)

    # numbers: zone cells and planes keep theirs; copies keep theirs
    all_ids = [c["id"] for c in cells]
    nxt = [max(all_ids, default=0) // 10 * 10 + 10]

    def new_ids(n):
        out = list(range(nxt[0], nxt[0] + n))
        nxt[0] += n
        return out

    old_cids = [z["cell"] for z in zones_old]
    zcids = old_cids[:len(fills)] + new_ids(max(0, len(fills) - len(old_cids)))
    old_planes = {surfs[sid]["vals"][0]: sid for sid in (old["planes"] if old else [])}
    free = [sid for z, sid in old_planes.items() if not any(math.isclose(z, p) for p in planes)]
    sids, new_planes = [], []
    next_sid = [max(set(surfs) | {0}) // 10 * 10 + 10]
    for p in planes:
        sid = next((i for z, i in old_planes.items() if math.isclose(z, p)), None)
        if sid is None:
            if free:
                sid = free.pop(0)
            else:
                sid, next_sid[0] = next_sid[0], next_sid[0] + 1
                new_planes.append(sid)
        sids.append(sid)

    imp = L._imp_text(cells, None)
    base_name = (m["units"].get(str(base)) or {}).get("name") or f"universe {base}"
    zones = [{"u": u, "swaps": sw, "T": t} for u, sw, t in zip(fills, swaps, temps)]
    block = _zone_lines(name, base_name, base, s, zones, zcids, sids, imp)
    for y, (x, kidmap) in plans.items():
        src = by_u[x]
        ids_old = [c["id"] for c in by_u.get(y, [])] if y in mine else []
        ids = ids_old[:len(src)] + new_ids(max(0, len(src) - len(ids_old)))
        idmap = {c["id"]: i for c, i in zip(src, ids)}
        block.append(f"{L.HEADER}{name}: universe {y} is a copy of universe {x}"
                     + (f" at {plan_t[y]:g} K" if plan_t[y] is not None else ""))
        for c, i in zip(src, ids):
            block += _card(c, i, y, plan_sw[y], kidmap, idmap, plan_t[y])

    # out: the old stack, the copies no longer needed or rewritten; the old planes moved
    drop = set(old_cids) | {c["id"] for y in mine for c in by_u.get(y, [])}
    ranges = []
    for c in cells:
        if c["id"] in drop:
            a = c["card"].start
            while a > 0 and L.D.syntax.COMMENT.match(lines[a - 1]) and (
                    lines[a - 1].startswith(L.HEADER) or L.SWAP_LINE.match(lines[a - 1])
                    or L.TEMP_LINE.match(lines[a - 1])):
                a -= 1
            ranges.append((a, c["card"].end))
    anchor = min((a for a, _ in ranges), default=None)
    out = list(lines)
    if anchor is None:
        anchor = L._blocks(text)[1][1]
    removed_before = 0
    for a, b in sorted(ranges, reverse=True):
        del out[a:b + 1]
    for a, b in ranges:
        if a < anchor:
            removed_before += b - a + 1
    at = anchor - removed_before
    out[at:at] = block
    text = "\n".join(out)

    # planes
    plane_lines = {sid: [f"{sid:<6} pz {L._fmt(p)}"] for sid, p in zip(sids, planes)}
    gone = [sid for sid in (old["planes"] if old else []) if sid not in sids]
    text = L._replace_cards(text, {}, {sid: v for sid, v in plane_lines.items()
                                       if sid not in new_planes}, (), _unused(text, gone))
    add = [ln for sid in new_planes for ln in plane_lines[sid]]
    if add:
        text = L._insert_after(text, [], [], [x for x in sids if x not in new_planes],
                               ([f"{L.HEADER}{name}"] if not old else []) + add)
    return temperature.prune(text), s


def _unused(text: str, sids: Sequence[int]) -> List[int]:
    """Of ``sids``, the surfaces no cell uses."""
    _, cells, _, _ = _deck(text)
    used = set()
    for c in cells:
        used |= {int(x) for x in re.findall(r"(?<![#\d.])(\d+)", " ".join(c["geo"]))}
    return [s for s in sids if s not in used]


# ------------------------------------------------------------------ the operations
def add(text: str, base: int, name: str, bottom: float, top: float, n: int) -> Tuple[str, int]:
    """The deck with a new stack of unit ``base``: ``n`` equal zones from ``bottom`` to
    ``top`` (cm), a zone below and one above; no swaps yet. Returns (text, universe)."""
    name = " ".join((name or "").split())
    if not name:
        raise ValueError("name the stack")
    try:
        bottom, top, n = float(bottom), float(top), int(n)
    except (TypeError, ValueError):
        raise ValueError("give the bottom and top (cm) and how many zones") from None
    if not top > bottom or not 1 <= n <= 200:
        raise ValueError("the top must be above the bottom, with 1 to 200 zones between")
    unit = L.model(text)["units"].get(str(base))
    if unit is None:
        raise ValueError(f"universe {base} isn't in the deck")
    planes = [round(bottom + (top - bottom) * k / n, 6) for k in range(n + 1)]
    return _write(text, None, name, base, planes, [{} for _ in range(n + 2)],
                  [None] * (n + 2))


def _spec(unit: dict):
    if unit["base"] is None:
        raise ValueError(f"{unit['name']}: its base isn't named in its header line "
                         f"(\"… axial zones of … (universe n)\"); edit it in the deck")
    planes = [z["hi"] for z in unit["zones"][:-1]]
    return planes, [_swaps_of(z) for z in unit["zones"]], [z.get("T") for z in unit["zones"]]


def set_planes(text: str, s: int, planes: Sequence[float], xs=None) -> str:
    """Move, add or remove the stack's planes: each new zone keeps the swaps and the
    temperature of the old zone at its middle (a split zone's halves both keep them)."""
    unit = _stack(text, s)
    old_planes, old_swaps, old_t = _spec(unit)
    planes = sorted(float(p) for p in planes)
    if len(set(planes)) != len(planes):
        raise ValueError("two planes at the same height")
    new_swaps, new_t = [], []
    for k in range(len(planes) + 1):
        lo = planes[k - 1] if k else None
        hi = planes[k] if k < len(planes) else None
        mid = (lo + hi) / 2 if lo is not None and hi is not None else (
            hi - 1e-6 if lo is None else lo + 1e-6)
        j = sum(1 for p in old_planes if mid > p)
        new_swaps.append(dict(old_swaps[j]))
        new_t.append(old_t[j])
    return _write(text, s, unit["name"], unit["base"], planes, new_swaps, new_t, xs)[0]


def set_swaps(text: str, s: int, zones: Sequence[int], changes: Dict[Key, Optional[Key]]) -> str:
    """Swap materials / densities in zones ``zones`` (0 = the bottom one): {base (mat, rho):
    the zone's (mat, rho), or None to take the swap back}."""
    unit = _stack(text, s)
    planes, swaps, temps = _spec(unit)
    for k in zones:
        if not 0 <= k < len(swaps):
            raise ValueError(f"the stack has no zone {k + 1}")
        sw = swaps[k]
        for a, b in changes.items():
            hit = next((x for x in sw if x[0] == a[0] and _same(x[1], a[1])), None)
            if hit is not None:
                del sw[hit]
            if b is not None and not (b[0] == a[0] and _same(b[1], a[1])):
                if b[0] and b[1] is None:
                    raise ValueError(f"give m{b[0]} a density")
                sw[a] = (b[0], b[1] if b[0] else None)
    return _write(text, s, unit["name"], unit["base"], planes, swaps, temps)[0]


def set_temperatures(text: str, s: int, zones: Sequence[int], T: Optional[float],
                     xs=None) -> str:
    """Zones ``zones`` (0 = the bottom one) at ``T`` kelvin (None: as the base): their
    materials at T by stochastic mixing of the libraries' temperatures, TMP = kT on their
    cells."""
    unit = _stack(text, s)
    planes, swaps, temps = _spec(unit)
    for k in zones:
        if not 0 <= k < len(temps):
            raise ValueError(f"the stack has no zone {k + 1}")
        temps[k] = None if T in (None, "") else float(T)
    return _write(text, s, unit["name"], unit["base"], planes, swaps, temps, xs)[0]


def rebuild(text: str, s: int, xs=None) -> str:
    """The stack's copies written again from its base, swaps and temperatures."""
    unit = _stack(text, s)
    planes, swaps, temps = _spec(unit)
    return _write(text, s, unit["name"], unit["base"], planes, swaps, temps, xs)[0]


def follow(text: str, xs=None) -> str:
    """Every stack whose copies no longer match its base (after the base was edited)
    rebuilt; materials at a temperature rewritten from their base materials."""
    for n, (mat, t) in temperature.derived(text).items():
        try:
            text = temperature.ensure(text, mat, t, xs)[0]
        except ValueError:                       # its base material is gone
            pass
    for u, unit in L.model(text)["units"].items():
        if unit["kind"] == "stack" and unit["base"] is not None and stale(text, int(u)):
            text = rebuild(text, int(u), xs)
    return text


def delete(text: str, s: int) -> str:
    """Take the stack out of the deck with its planes and its copies (refused while
    anything holds it)."""
    unit = _stack(text, s)
    m = L.model(text)
    holders = [x["name"] for x in m["units"].values() if s in x.get("uses", [])]
    holders += [f"cell {c['id']}" for c in m["real"] if c["fill"] == s]
    if holders:
        raise ValueError(f"{unit['name']} is in {', '.join(holders[:4])}: take it out first")
    lines, cells, _, by_u = _deck(text)
    copies = set()
    for z in unit["zones"]:
        for y in _tree(by_u, z["u"]):
            first = by_u[y][0]["card"]
            if any(L.COPY_HEAD.match(ln.strip()) and f"universe {y} is a copy" in ln
                   for ln in L._comments_above(lines, first)):
                copies.add(y)
    holders_of = {}
    for c in cells:
        for x in L._fills_of(c):
            holders_of.setdefault(x, set()).add(c["u"])
    keep = {y for y in copies if holders_of.get(y, set()) - copies - {s}}
    gone = {z["cell"] for z in unit["zones"]} | {c["id"] for y in copies - keep
                                                  for c in by_u[y]}
    out = list(lines)
    ranges = []
    for c in cells:
        if c["id"] in gone:
            a = c["card"].start
            while a > 0 and L.D.syntax.COMMENT.match(out[a - 1]) and (
                    out[a - 1].startswith(L.HEADER) or L.SWAP_LINE.match(out[a - 1])
                    or L.TEMP_LINE.match(out[a - 1])):
                a -= 1
            ranges.append((a, c["card"].end))
    for a, b in sorted(ranges, reverse=True):
        del out[a:b + 1]
    text = "\n".join(out)
    return L._replace_cards(text, {}, {}, (), _unused(text, unit["planes"]))
