"""Which table MCNP will load for each material component.

Library selection, in decreasing priority (MCNP 6.3.2 manual §5.6.1):

    1. a full table identifier on the MX card for that physics (neutron, proton)
    2. a full table identifier on the M card            (1001.80c, O-16.12p)
    3. the xLIB keyword on the M card                   (M1 ... nlib=80c)
    4. the xLIB keyword on M0
    otherwise the first matching entry in xsdir (§2.3.1); if nothing matches,
    MCNP stops with an error. xLIB values may omit the period and the physics
    letter ('70', '.70c' and '70c' are the same).

Photoatomic and electron data are atomic: A and S are set to zero (§2.3.1), so
those classes look up ZZZ000 and are chosen per material (PLIB/ELIB). MX can't
substitute them (§5.6.3).
"""
from __future__ import annotations

from dataclasses import dataclass

from .ident import normalize_lib, physics_id, split_table, target_key
from .xsdir import Xsdir


@dataclass(frozen=True)
class DataClass:
    key: str                 # "neutron"
    letters: tuple[str, ...] # class letters this keyword can select
    default: str             # letter MCNP falls back to when choosing itself
    keyword: str             # M-card keyword
    per_element: bool
    mode: str                # MODE letter that requires this class


CLASSES = [
    DataClass("neutron", ("c", "d"), "c", "NLIB", False, "n"),
    DataClass("photon", ("p",), "p", "PLIB", True, "p"),
    DataClass("electron", ("e",), "e", "ELIB", True, "e"),
    DataClass("proton", ("h",), "h", "HLIB", False, "h"),
]
BY_KEY = {c.key: c for c in CLASSES}


def needed(mode: list[str]) -> list[DataClass]:
    """The data classes MODE needs (neutron, photon, electron … tables)."""
    m = {x.lower() for x in (mode or ["n"])}
    return [c for c in CLASSES if c.mode in m]


MX_PARTICLE = {"neutron": "n", "proton": "h"}


def neutron_suffix(comp: dict) -> str:
    """The component's suffix if it selects a neutron table, else ''."""
    s = comp.get("suffix") or ""
    return s if s and physics_id(s) in BY_KEY["neutron"].letters else ""


def mx_entry(mat: dict, dc: DataClass, index: int) -> str | None:
    """The MX-card entry for component ``index`` and this physics, if it changes anything."""
    p = MX_PARTICLE.get(dc.key)
    entries = (mat.get("mx") or {}).get(p) if p else None
    if not entries or index >= len(entries):
        return None
    e = entries[index]
    return None if e.lower() == "j" else e


def _row(comp, dc, key, rule, table, lib, options, status=None):
    return {
        "component": comp["index"], "zaid": comp["zaid"], "key": key,
        "particle": dc.key, "rule": rule,
        "table": table.name if table else "",
        "lib": table.lib if table else (lib or ""),
        "temperature": f"{table.temperature_K:.1f}" if table and table.temperature_K and dc.key == "neutron" else "",
        "status": status or ("ok" if table else "missing"),
        "options": [t.lib for t in options if t.cls in dc.letters],
        "_table": table,
    }


def resolve_component(comp: dict, dc: DataClass, mat_id: int, mat_kw: dict, m0_kw: dict,
                      xs: Xsdir, mx: str | None = None) -> dict:
    """Which table of data class ``dc`` MCNP loads for a material component: from the ZAID's
    suffix, the M card's keywords, M0, MX, and xsdir; with why and the alternatives."""
    za = comp["za"]
    key = (za // 1000) * 1000 if dc.per_element else za
    if mx is not None and not dc.per_element:
        tag = f"MX{mat_id}:{MX_PARTICLE[dc.key]} {mx}"
        if mx.lower() == "model":
            return _row(comp, dc, key, f"{tag}: physics models, no table", None, "model",
                        xs.candidates(key, dc.letters), status="model")
        target, lib = split_table(mx)
        k2 = target_key(target)
        if k2 is None:
            return _row(comp, dc, key, f"{tag}: not a target identifier", None, "", [])
        if lib:                                     # full table identifier: priority 1
            lib = lib.lower()
            return _row(comp, dc, k2, tag, xs.by_name.get(f"{k2}.{lib}"), lib,
                        xs.candidates(k2, dc.letters))
        sub = resolve_component({**comp, "za": k2, "suffix": ""}, dc, mat_id, mat_kw, m0_kw, xs)
        sub["rule"] = f"{tag} substitutes the target; " + (sub["rule"] or "")
        return sub
    suffix = comp.get("suffix") or ""
    kw = dc.keyword
    if suffix and physics_id(suffix) in dc.letters:
        lib, rule = suffix, "table identifier on the M card"
    elif kw in mat_kw:
        lib, rule = normalize_lib(mat_kw[kw], dc.default), f"{kw.lower()}={mat_kw[kw]} on M{mat_id}"
    elif kw in m0_kw:
        lib, rule = normalize_lib(m0_kw[kw], dc.default), f"{kw.lower()}={m0_kw[kw]} on M0"
    else:
        lib, rule = None, None

    options = xs.candidates(key, dc.letters)
    if lib is None:
        first = next((t for t in options if t.cls == dc.default), None)
        table, rule = first, f"first {key}.__{dc.default} in xsdir"
        if first:
            rule += f" (line {first.line})"
        else:
            rule += " — none, MCNP stops with an error"
    else:
        table = xs.by_name.get(f"{key}.{lib}")
    return _row(comp, dc, key, rule, table, lib, options)


def resolve_material(mat: dict, m0_kw: dict, mode: list[str], xs: Xsdir) -> dict[str, list[dict]]:
    """{particle: [row per component (or per element for per-element classes)]}"""
    out: dict[str, list[dict]] = {}
    for dc in needed(mode):
        rows, seen = [], set()
        for comp in mat["components"]:
            r = resolve_component(comp, dc, mat["id"], mat["keywords"], m0_kw, xs,
                                  mx_entry(mat, dc, comp["index"]))
            if dc.per_element:
                if r["key"] in seen:
                    continue
                seen.add(r["key"])
            rows.append(r)
        out[dc.key] = rows
    return out


def element_libraries(rows: list[dict], xs: Xsdir, dc: DataClass) -> list[str]:
    """Libraries available for every element in the material (for PLIB/ELIB choice)."""
    sets = [set(t.lib for t in xs.candidates(r["key"], dc.letters)) for r in rows]
    if not sets:
        return []
    common = set.intersection(*sets)
    order = [t.lib for r in rows[:1] for t in xs.candidates(r["key"], dc.letters)]
    return [lib for lib in dict.fromkeys(order) if lib in common]
