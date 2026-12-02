"""Units and consistency for a tally and its modifiers.

result units = base tally units  ×  FM factor (C × R)  ×  DF units
(everything per source particle)

Base units (manual Table 5.18):
    F1 particles     *F1 MeV
    F2/F4/F5 1/cm²   *F2/*F4/*F5 MeV/cm²      (fluence; flux if the source is per second)
    F6/F7 MeV/g      *F6/*F7 jerk/g      +F6 MeV/g (collision heating)
    F8 pulses        *F8 MeV             +F8 charge
FM (§5.9.7):  c × R. Negative c on a type-4 tally means |c| × atom density of the
     cell [atoms/(b·cm)]; elsewhere it is just a negative constant. Within a
     reaction list R's are multiplied (space) first, then added (:) or
     subtracted (#); each R carries the units in tallydata.reactions and only
     like units can be added. Disallowed on F8; constant only on F6/F7.

Issue levels: "error" (MCNP won't accept it, or the units can't be right),
"warn" (legal but usually unintended, or a combination to confirm in the
manual), "info" (how MCNP will interpret it).
"""
from __future__ import annotations

import re

from .. import library
from . import reactions as RX
from .units import ONE, U, Unit
from .units import parse as parse_units

BASE = {
    (1, ""): ("current", ONE, "particles"), (1, "*"): ("energy current", U(MeV=1), None),
    (2, ""): ("surface fluence", U(cm=-2), None), (2, "*"): ("energy surface fluence", U(MeV=1, cm=-2), None),
    (4, ""): ("cell fluence", U(cm=-2), None), (4, "*"): ("energy cell fluence", U(MeV=1, cm=-2), None),
    (5, ""): ("point fluence", U(cm=-2), None), (5, "*"): ("energy point fluence", U(MeV=1, cm=-2), None),
    (6, ""): ("energy deposition", U(MeV=1, g=-1), None), (6, "*"): ("energy deposition", U(jerk=1, g=-1), None),
    (6, "+"): ("collision heating", U(MeV=1, g=-1), None),
    (7, ""): ("fission energy", U(MeV=1, g=-1), None), (7, "*"): ("fission energy", U(jerk=1, g=-1), None),
    (8, ""): ("pulse height", ONE, "pulses"), (8, "*"): ("energy deposition", U(MeV=1), None),
    (8, "+"): ("charge deposition", U(charge=1), None),
}
DENSITY = U(b=-1, cm=-1)


def base_units(t: int, prefix: str) -> tuple[str, Unit, str | None]:
    """(name, units, word) of tally type ``t`` with prefix ``prefix`` ('*': energy-weighted)."""
    return BASE.get((t, prefix), BASE.get((t, ""), ("tally", ONE, None)))


def show(u: Unit, word: str | None = None) -> str:
    """Units as shown: the word for dimensionless ones ('particles'), else the units."""
    return word if (word and u.dimensionless) else str(u)


# ----------------------------------------------------------------- FM parsing
# Grammar (manual §5.9.7):
#   FMn (bin set 1) (bin set 2) ... [T] [C]
#   bin set        = ((multiplier set 1) (multiplier set 2) ... (attenuator set))
#   multiplier set = c m (reaction list 1) (reaction list 2) ...
#   special set    = c k            k = -1 (1/weight), -2 (1/velocity), -3 (σ of 1st interaction)
#   attenuator set = c -1 m1 px1 m2 px2 ...
#   reaction list  = R's joined by space (multiply), ':' (add), '#' (subtract);
#                    multiply first; no parentheses inside; one bin per list.
# Parentheses may be dropped around a lone reaction list, and around a card that
# is a single bin set holding a single multiplier set (§5.9.7.1).

def token_tree(tokens: list[str]):
    """An FM card's entries as nested lists (parentheses as levels; ':' and '#' kept)."""
    text = " ".join(tokens)
    for ch in "():#":
        text = text.replace(ch, f" {ch} ")
    root, stack = [], []
    cur = root
    for tok in text.split():
        if tok == "(":
            stack.append(cur)
            cur.append([])
            cur = cur[-1]
        elif tok == ")":
            if not stack:
                raise ValueError("unbalanced ')'")
            cur = stack.pop()
        else:
            cur.append(tok)
    if stack:
        raise ValueError("unbalanced '('")
    return root


def _num(tok: str) -> float:
    try:
        return float(tok)
    except ValueError:
        raise ValueError(f"'{tok}' is not a number") from None


def _reaction_list(toks: list) -> list[tuple[int, list[int]]]:
    """'16 : 17' -> [(+1, [16]), (+1, [17])];  '1 -2 # 3' -> [(+1, [1, -2]), (-1, [3])]."""
    if any(isinstance(t, list) for t in toks):
        raise ValueError("parentheses aren't allowed inside a reaction list")
    terms, sign, cur = [], 1, []
    for t in toks + [":"]:
        if t in (":", "#"):
            if not cur:
                raise ValueError("empty term in a reaction list")
            terms.append((sign, cur))
            sign, cur = (1 if t == ":" else -1), []
            continue
        try:
            cur.append(int(t))
        except ValueError:
            raise ValueError(f"reaction number '{t}' is not an integer") from None
    return terms


def _set(node: list) -> dict:
    """One multiplier / special / attenuator set."""
    bare = [t for t in node if not isinstance(t, list)]
    subs = [t for t in node if isinstance(t, list)]
    if not bare:
        raise ValueError("a multiplier set must start with its constant c")
    c = _num(bare[0])
    if len(bare) == 1 and not subs:
        return {"kind": "constant", "c": c, "m": None, "lists": []}
    m = int(_num(bare[1]))
    if m < 0:
        if m == -1 and (len(bare) > 2 or subs):
            pairs = bare[2:]
            if subs or len(pairs) < 2 or len(pairs) % 2:
                raise ValueError("attenuator set needs pairs: c -1 m1 px1 m2 px2 …")
            layers = [(int(_num(a)), _num(b)) for a, b in zip(pairs[0::2], pairs[1::2])]
            return {"kind": "attenuator", "c": c, "m": None, "layers": layers, "lists": []}
        if len(bare) == 2 and not subs and m in (-1, -2, -3):
            return {"kind": "special", "c": c, "m": None, "k": m, "lists": []}
        raise ValueError(f"'{bare[1]}' after c must be a material number, -1 (attenuator) "
                         "or a special multiplier k = -1, -2, -3")
    lists = []
    if len(bare) > 2:
        lists.append(_reaction_list(bare[2:]))
    lists += [_reaction_list(s) for s in subs]
    return {"kind": "reactions" if lists else "material", "c": c, "m": m, "lists": lists}


def parse_fm(tokens: list[str]) -> dict:
    """FM card entries -> {bins, total, cumulative, error}.

    Each bin: {c, m, kind, lists (one reaction list), k, attenuated}. Kinds:
    constant, material (c m, no reactions), reactions, special, attenuator."""
    toks = list(tokens)
    flags = set()
    while toks and toks[-1].upper() in ("T", "C") and toks[-1].upper() not in flags:
        flags.add(toks.pop().upper())
    out = {"bins": [], "total": "T" in flags, "cumulative": "C" in flags, "error": None}
    try:
        root = token_tree(toks)
        if any(not isinstance(t, list) for t in root):
            bin_sets = [[root]]                                # one bin set, one set
        else:
            bin_sets = [[b] if any(not isinstance(t, list) for t in b) else b for b in root]
        for bs in bin_sets:
            sets = [_set(node) for node in bs]
            att = any(s["kind"] == "attenuator" for s in sets)
            for s in sets:
                if s["kind"] == "attenuator" and len(sets) > 1:
                    continue                                   # applies to the other bins
                for lst in (s["lists"] or [None]):
                    out["bins"].append({**{k: v for k, v in s.items() if k != "lists"},
                                        "terms": lst or [], "attenuated": att})
    except ValueError as err:
        out["error"] = str(err)
    return out


def fm_reactions(b: dict) -> list[int]:
    """The reaction numbers of a parsed FM bin."""
    return [r for _, prod in b.get("terms", []) for r in prod]


def fm_tokens(item: dict, material: int | None) -> list[str]:
    """Library multiplier + material -> FM card entries."""
    const = item.get("constant", {})
    v = float(const.get("value", 1.0) or 1.0)
    c = -abs(v) if const.get("mode") == "density" else v
    toks = [f"{c:g}"]
    rs = item.get("reactions", [])
    if rs:
        toks.append(str(material if material is not None else 0))
        if item.get("op") == "sum":
            toks.append(":".join(str(r) for r in rs))
        else:
            toks += [str(r) for r in rs]
    return toks


SPECIAL_K = {   # special multiplier c k (§5.9.7): unit and label
    -1: (ONE, "1/weight [–] (tally counts tracks; collisions on F5)"),
    -2: (U(sh=1, cm=-1), "1/velocity [sh/cm]"),
    -3: (U(b=1), "σ of the first interaction [b]"),
}


def _r_unit(particle: str, r: int) -> tuple[Unit, str]:
    x = RX.lookup(particle, r)
    if x:
        return parse_units(x.units)[0], x.symbol
    if particle in ("p", "h") and r > 1000:          # 1000·k + R: yield of particle k
        return ONE, "yield"
    return U(b=1), "R"                               # an MT looked up in the table: barns


def reaction_units(terms: list[tuple[int, list[int]]], particle: str) -> tuple[Unit, list[str]]:
    """Units of one reaction list (products, then sums/differences) and its factor labels.
    Raises ValueError when terms with unlike units are added."""
    if not terms:
        return ONE, []
    units, labels = [], []
    for sign, prod in terms:
        u, parts = ONE, []
        for r in prod:
            ru, sym = _r_unit(particle, r)
            u = u * ru
            parts.append((f"{sym}({r})", ru))
        units.append(u)
        labels.append((sign, parts))
    if len(terms) == 1:
        return units[0], [f"{name} [{ru}]" for name, ru in labels[0][1]]
    if any(u != units[0] for u in units[1:]):
        kinds = ", ".join(f"{' '.join(n for n, _ in parts)} [{u}]"
                          for (_, parts), u in zip(labels, units))
        raise ValueError(f"can't add reactions with different units: {kinds}")
    text = ""
    for i, (sign, parts) in enumerate(labels):
        op = "" if i == 0 else (" + " if sign > 0 else " − ")
        text += op + "·".join(n for n, _ in parts)
    return units[0], [f"({text}) [{units[0]}]"]


def multiplier_units(item: dict, tally_type: int | None = None) -> tuple[Unit, list[str]]:
    """Units a library multiplier contributes, and the factor labels for a derivation.
    Raises ValueError when a sum adds unlike units."""
    particle = item.get("particle", "n")
    const = item.get("constant", {})
    factors, unit = [], ONE
    if const.get("mode") == "density":
        v = abs(float(const.get("value", 1.0) or 1.0))
        unit = DENSITY
        factors.append(("" if v == 1 else f"{v:g}·") + "N atom density [1/(b·cm)]")
    else:
        v = float(const.get("value", 1.0) or 1.0)
        cu, _ = parse_units(const.get("units", ""))
        unit = cu
        if v != 1 or not cu.dimensionless:
            factors.append(f"C = {v:g} [{cu}]")
    rs = item.get("reactions", [])
    terms = [(1, [r]) for r in rs] if item.get("op") == "sum" else ([(1, list(rs))] if rs else [])
    ru, rf = reaction_units(terms, particle)
    return unit * ru, factors + rf


def bin_units(b: dict, particle: str, t: int) -> tuple[Unit, list[str]]:
    """Units one FM bin contributes (constant, density, reactions, special k)."""
    factors, unit = [], ONE
    if b["c"] < 0 and t == 4:
        unit = DENSITY
        v = abs(b["c"])
        factors.append(("" if v == 1 else f"{v:g}·") + "N atom density [1/(b·cm)]")
    elif b["c"] != 1:
        factors.append(f"C = {b['c']:g} [–]")
    if b["kind"] == "special":
        ku, label = SPECIAL_K[b["k"]]
        return unit * ku, factors + [label]
    if b["kind"] == "attenuator":
        return unit, factors + ["attenuation exp(−Σ σt·px) [–]"]
    ru, rf = reaction_units(b.get("terms", []), particle)
    if b.get("attenuated"):
        rf = rf + ["attenuation [–]"]
    return unit * ru, factors + rf


# ------------------------------------------------------------------ evaluate
def _cells_of(tally: dict) -> list[int]:
    return [int(x) for x in re.findall(r"(?<![.\w-])(\d+)(?![.\w])", tally.get("on", ""))]


def cell_material(tally: dict, model: dict) -> tuple[int | None, str | None]:
    """The single material of a cell tally's cells, or (None, reason). On FMESH it is
    material 0: "the material through which the particle travels" (§5.11.2.1.1)."""
    if tally.get("mesh"):
        return 0, None
    t = tally["type"]
    if t not in (4, 6, 7, 8):
        return None, f"F{t} has no cell material; pick the multiplier's “@ M…” entry"
    by_id = {c["id"]: c for c in model.get("cells", [])}
    mats = {by_id[c]["mat"] for c in _cells_of(tally) if c in by_id}
    if not mats:
        return None, "tally cells not found in the cell block"
    if mats == {0}:
        return None, "tally cell is void (material 0); pick an “@ M…” entry"
    if len(mats) > 1:
        return None, f"cells use different materials ({', '.join(f'M{m}' for m in sorted(mats))}); pick an “@ M…” entry"
    return mats.pop(), None


def _fm_checks(fm, tally, model, particle, parts, t, unit, steps, issues, mt_missing):
    if t == 8:
        issues.append(("error", "FM is disallowed for tally type 8 (manual §5.9.7)"))
        return unit, steps
    p = parse_fm(fm["tokens"])
    if p["error"]:
        issues.append(("error", f"FM card: {p['error']}"))
        return unit, steps
    bins = p["bins"]
    if not bins:
        return unit, steps
    rp = fm.get("item_particle") or particle
    if fm.get("item_particle") and fm["item_particle"] != particle:
        issues.append(("error", f"multiplier is for {fm['item_particle']} reactions; tally scores {particle}"))
    if t in (6, 7) and any(b["kind"] != "constant" for b in bins):
        issues.append(("error", f"on F{t} only the multiplicative constant can be given (manual §5.9.7)"))
    if len(bins) > 1:
        issues.append(("info", f"{len(bins)} multiplier bins" + (" plus a total" if p["total"] else "")
                       + "; units shown for the first"))
    if any(b["c"] < 0 for b in bins) and t != 4:
        c = next(b["c"] for b in bins if b["c"] < 0)
        issues.append(("warn", f"negative c means atom density only on F4; on F{t} it is the constant {c:g}"))
    if len(parts) > 1 and any(fm_reactions(b) or b["kind"] == "special" for b in bins):
        issues.append(("warn", f"reaction numbers are particle-specific; this tally scores {','.join(parts)}"))
    mats = {m["id"] for m in model.get("materials", [])}
    seen_r = set()
    for b in bins:
        if b["kind"] == "special" and b["k"] == -3 and particle == "e":
            issues.append(("error", "special multiplier k = −3 works for every particle except electrons"))
        if b["kind"] == "special" and b["k"] == -3 and particle not in ("n", "p", "e"):
            issues.append(("warn", "k = −3 on a charged particle may use maximum, not actual, cross sections"))
        if b["kind"] == "attenuator" or b.get("attenuated"):
            if not any("thin" in why for _, why in issues):
                issues.append(("info", "attenuation exp(−Σ σt·px) assumes thin layers: particles "
                                       "scattered in them are lost, none come back (§5.9.7)"))
        if b["kind"] == "attenuator":
            for m, _ in b["layers"]:
                if m not in mats and not fm.get("att_new"):
                    issues.append(("error", f"attenuator material M{m} is not in the deck"))
        if b["m"] is not None:
            if b["m"] == 0:
                issues.append(("error", "m = 0 (material the particle is in) is for FMESH tallies only"))
            elif b["m"] not in mats:
                issues.append(("error", f"M{b['m']} is not in the deck"))
        for r in fm_reactions(b):
            if r in seen_r:
                continue
            seen_r.add(r)
            if RX.lookup(rp, r) is not None:
                continue
            if RX.table_lookup(rp, r):
                issues.append(("info", f"R = {r} is looked up in the {'proton' if rp == 'h' else ('photonuclear' if rp == 'p' else 'nuclide')} table"))
            else:
                issues.append(("error", f"R = {r} is not a {rp} reaction number (manual Table 5.19)"))
    b0 = bins[0]
    if b0["m"] and b0["m"] in mats and fm_reactions(b0) and t == 4:
        cm, why = cell_material(tally, model)
        if cm is not None and cm != b0["m"]:
            issues.append(("info", f"multiplier uses M{b0['m']}; the tally cell is M{cm}"))
        elif cm is None and why and "different" in why:
            issues.append(("info", f"one material for all cells: M{b0['m']} is used in every cell of this tally"))
    if mt_missing and rp == "n":
        for b in bins:
            if b["m"] in mats:
                miss = mt_missing(b["m"], sorted({r for r in fm_reactions(b) if r > 0}))
                for nuc, r in miss[:4]:
                    issues.append(("warn", f"MT {r} is not in {nuc}"))
    try:
        fu, factors = bin_units(b0, rp, t)
        unit = unit * fu
        steps = steps + factors
        others = set()
        for b in bins[1:]:
            others.add(str(bin_units(b, rp, t)[0]))
        if others - {str(fu)}:
            issues.append(("info", "other multiplier bins have units: " + ", ".join(sorted(others - {str(fu)}))))
    except ValueError as err:
        issues.append(("error", str(err)))
    return unit, steps


def evaluate(tally: dict, model: dict, mt_missing=None) -> dict:
    """tally: a row from deck.parse()["tallies"].  mt_missing(m, [R]) -> [(nuclide, R)]."""
    t, prefix = tally["type"], tally["prefix"]
    parts = tally.get("particles", [])
    particle = parts[0] if parts else "n"
    issues: list[tuple[str, str]] = []
    qty, unit, word = base_units(t, prefix)
    mesh = bool(tally.get("mesh"))
    if mesh:
        qty = qty.replace("cell", "mesh")
    steps = [f"{'FMESH' if mesh else 'F' + str(t)} {qty} [{show(unit, word)}]"]
    if prefix == "*":
        issues.append(("info", "*F: every score is multiplied by the particle energy (MeV)"))

    if t == 7 and parts and parts != ["n"]:
        issues.append(("error", "tally type 7 allows neutrons only (manual §5.9.1)"))
    if t == 6 and prefix == "+" and parts:
        issues.append(("warn", "+F6 applies to all particles and takes no particle designator (§5.9.1)"))

    slots = tally.get("slots", {})
    # binning ------------------------------------------------------------------
    cos = slots.get("C", {})
    if mesh and cos.get("tokens"):
        issues.append(("error", "FMESH has no cosine bins (§5.11.2)"))
    elif cos.get("tokens") and not cos.get("inherited") and t not in (1, 2):
        issues.append(("error", f"cosine bins apply to F1 and F2 only (this is F{t})"))
    if cos.get("tokens") and t == 2:
        issues.append(("warn", "MCNP warns about cosine bins on F2: the grazing-angle approximation "
                               "can make some bins inaccurate (§5.9.5)"))
    e = slots.get("E", {})
    if e.get("tokens") and t == 8:
        first = next((float(x) for x in e["tokens"] if library.NUMBER.match(x)), None)
        msg = "on F8 the energy bins are pulse-height (deposited energy) bins"
        if first is not None and first > 0:
            msg += "; the manual recommends a zero bin and an epsilon bin first (E8 0 1e-5 …)"
        issues.append(("info", msg))

    # multiplier ---------------------------------------------------------------
    fm = slots.get("FM", {})
    if fm.get("tokens"):
        unit, steps = _fm_checks(fm, tally, model, particle, parts, t, unit, steps, issues,
                                 mt_missing)

    # response -----------------------------------------------------------------
    de = slots.get("DE", {})
    if de.get("present"):
        r = library.responses().get(de.get("name") or "")
        ru = None
        if de.get("builtin"):
            ic = de["builtin"]
            if ic.get("IC") == "99":
                u = "rem" if ic.get("IU") == "1" else "Sv"
                unit, ru = Unit({u: 1, "h": -1}), True
                steps = [steps[0], f"DF IC=99 ICRP-60 dose → {u}/h (source in particles/s)"]
                if t not in (6, 8) or prefix:
                    issues.append(("warn", "IC=99 applies ICRP-60 factors to energy deposition tallies (§5.9.8)"))
            else:
                issues.append(("info", f"built-in response IC={ic.get('IC')} (manual Table 5.21); units not tracked here"))
                unit = unit * Unit({"[DF]": 1})
                steps.append(f"DF IC={ic.get('IC')} [?]")
        elif r is None:
            issues.append(("info", "response not in the library; its units are unknown"))
            unit = unit * Unit({"[DF]": 1})
            steps.append("DF [?]")
        else:
            ru, ok = parse_units(r.get("units", ""))
            if not ok:
                issues.append(("warn", f"couldn't read the response units '{r.get('units')}'"))
            if not r.get("units"):
                issues.append(("warn", "response has no units; result units are incomplete"))
            unit = unit * ru
            steps.append(f"DF {r['name']} [{ru}]")
            rp = r.get("particle") or ""
            if rp and rp not in parts:
                issues.append(("error", f"response is for {rp}; tally scores {','.join(parts) or '?'}"))
            lo, hi = min(r["energy"]), max(r["energy"])
            issues.append(("info", f"outside {lo:g}–{hi:g} MeV the response holds its end values (§5.9.8)"))
        if de.get("inherited"):
            issues.append(("info", "response comes from DE0/DF0 (applies to every tally without its own)"))
        if prefix == "*" and isinstance(ru, Unit):
            if ru.p.get("g", 0) < 0:
                issues.append(("info", "*F × a per-mass coefficient (e.g. μen/ρ): energy fluence × "
                                       "coefficient gives dose"))
            else:
                issues.append(("warn", "*F × response: energy weighting and the response both apply; "
                                       "fluence-to-dose factors expect F, not *F"))
    if unit.p.get("MeV", 0) >= 2:
        issues.append(("warn", "MeV appears twice (e.g. *F with a heating or Q multiplier)"))
    if t in (2, 4, 5) and unit.p.get("b", 0) > 0 and unit.p.get("cm", 0) == -2:
        issues.append(("info", "barns remain: C is a plain constant, so this is a per-atom rate; "
                               "use atom density (C = −1 on F4) for reactions/cm³"))
    final = show(unit, word if len(steps) == 1 else None)
    return {"units": final, "derivation": " × ".join(steps) + f" = {final} per source particle",
            "issues": issues,
            "level": "error" if any(l == "error" for l, _ in issues) else
                     "warn" if any(l == "warn" for l, _ in issues) else "ok"}


# ------------------------------------------------------------- what-if apply
def with_action(tally: dict, action: str, model: dict, material: str | None) -> tuple[dict, str | None]:
    """Copy of ``tally`` as if ``action`` were applied. Returns (tally, error)."""
    kind, _, name = action.partition(":")
    t = {**tally, "slots": {k: dict(v) for k, v in tally.get("slots", {}).items()}}
    if kind == "binning":
        b = library.binnings()[name]
        letter = library.AXES[b["axis"]][0]
        t["slots"][letter] = {"name": name, "tokens": [str(x) for x in b["bounds"]], "inherited": False}
    elif kind == "multiplier":
        item = library.fm_multipliers()[name]
        m, err = resolve_material(tally, model, material, item)
        if err:
            return t, err
        old = t["slots"].get("FM", {})
        mult = fm_tokens(item, m)
        t["slots"]["FM"] = {**old, "name": name, "mult": mult, "item_particle": item["particle"],
                            "tokens": _compose(mult, old.get("att", []))}
    elif kind == "attenuator":
        from . import attenuators
        item = library.attenuators()[name]
        old = t["slots"].get("FM", {})
        att = attenuators.tokens(item, attenuators.numbers_for(model, item))
        t["slots"]["FM"] = {**old, "att": att, "att_name": name,
                            "tokens": _compose(old.get("mult", []), att), "att_new": True}
    elif kind == "response":
        t["slots"]["DE"] = {"name": name, "present": True}
    elif kind == "special":
        from . import special
        item = library.specials()[name]
        err, _notes = special.check_on(tally, item)
        if err:
            return t, err
        t["slots"]["FT"] = {"name": name, "tokens": special.ft_tokens(item),
                            "fu": special.fu_tokens(item) is not None}
    elif kind == "binmult":
        item = library.bin_multipliers()[name]
        letter = item["card"][0]
        slot = t["slots"].get(letter) or {}
        if tally.get("mesh"):
            return t, f"an FMESH takes no {item['card']}"
        if not slot:
            return t, (f"the tally has no {letter} bins ({letter}{tally.get('id')} or "
                       f"{letter}0): give it {item['binning']} first")
        if slot.get("n") != len(item["values"]):
            return t, (f"{item['card']} {name} has {len(item['values'])} values; the tally has "
                       f"{slot.get('n')} {letter} bins (its binning: {slot.get('name') or '?'})")
        t["slots"][item["card"]] = {"name": name, "tokens": [str(v) for v in item["values"]]}
    elif kind == "star":
        t["prefix"] = "*" if name == "on" else ""
    elif kind == "remove":
        if name == "star":
            t["prefix"] = ""
        elif name in ("FM", "ATT"):                 # the other part of the card stays
            old = t["slots"].get("FM", {})
            keep = {"FM": "att", "ATT": "mult"}[name]
            rest = old.get(keep, [])
            t["slots"]["FM"] = ({keep: rest, "tokens": _compose(*(
                ([], rest) if keep == "att" else (rest, []))),
                "name": old.get("name") if keep == "mult" else None,
                "att_name": old.get("att_name") if keep == "att" else None} if rest else {})
        else:
            t["slots"][name] = {}
    return t, None


def _compose(mult, att) -> list:
    from .attenuators import compose_fm
    return compose_fm(mult, att) or []


def resolve_material(tally: dict, model: dict, material: str | None, item: dict):
    """(material number, error) a multiplier uses on a tally: the one picked, or the cell's
    ('cell')."""
    if not item.get("reactions"):
        return None, None
    if material and material != "cell":
        return int(material), None
    return cell_material(tally, model)
