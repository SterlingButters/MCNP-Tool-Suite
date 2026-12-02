"""Reactor calculations from a KCODE run: tallies at a power, and the core's buckling —
geometric (from its shape) next to material (from its homogenized group constants).

The core is the cells of the real world that hold fissile (actinide) material, at any
depth of their fills. ``tallies(text)`` adds what the comparison reads, between two
marker comments so that it can be replaced or taken out whole:

    c ---- reactor tallies (Outputs › Reactor reads them) ----
    fc104 reactor core flux
    f104:n (1)                        $ the core cells: ∫φ dV (SD 1), two groups
    sd104 1
    e104 6.25e-7 100
    fc114 reactor m1
    f114:n (10 50)                    $ every cell of m1 in the core, all instances
    sd114 1
    e114 6.25e-7 100
    fm114 (-1 1 -1) (-1 1 -2) (-1 1 -6) (-1 1 -6 -7) (-0.0167 9001 2) (-0.000561 9002 2) …
    m9001 1001.80c 1                  $ one nuclide per helper material
    c ---- end of reactor tallies ----

Each material tally's multiplier bins are Σt, Σa, Σf, νΣf (MCNP's −1, −2, −6, −6 −7, with
c = −1: the cell's atom density) and, per nuclide i, f_i·μ̄_i·Σel,i (c = −f_i μ̄_i on a
helper material holding nuclide i alone; f_i its atom fraction, μ̄_i = 2/(3A_i)), so the
sum of those bins is the transport correction μ̄Σs. Bins: below / above 0.625 eV, and
MCNP's total. MCNP's FM cross sections leave S(α,β) out ("without thermal", Table 5.19),
so thermal D is that of free atoms.

``analyse(m, keff, shape)`` → one- and two-group constants, k∞, L² / M², B_m², B_g² and
the diffusion keff, with MCNP's keff and non-leakage probability next to them:

    one group   Σ_x = R_x / ∫φ;  D = 1 / (3 (Σt − μ̄Σs));  k∞ = νΣf / Σa;  L² = D / Σa;
                B_m² = (k∞ − 1) / L²;  keff ≈ k∞ / (1 + L² B_g²)
    two groups  Σ12 = (Σa2 + D2 B_g²) φ2 / φ1 (the thermal balance in the fundamental mode;
                B_g² = 0 without a shape); Σr1 = Σa1 + Σ12;
                k∞ = (νΣf1 + νΣf2 Σ12 / Σa2) / Σr1;  L1² = D1 / Σr1;  L2² = D2 / Σa2;
                B_m²: (1 + L1² B²)(1 + L2² B²) = k∞;  keff ≈ k∞ / ((1 + L1² B_g²)(1 + L2² B_g²))
    MCNP        P_NL = keff / k∞ (the core's neutron balance: production / k = absorption +
                leakage);  B_eff² = (k∞ / keff − 1) / L²: the buckling that gives MCNP's
                keff with the core's own constants

``shape(text)`` reads the core's shape (cylinder, box, sphere; a hexagonal prism as the
cylinder of the same area); ``geometric_buckling(shape, d)`` with the extrapolation
distance d = 2.1312 D (0.7104 λtr).

Power: ``source_rate(P, Q, ν̄, keff)`` = P ν̄ / (Q keff) neutrons per second — what a KCODE
tally per source neutron is multiplied by; ν̄ is νΣf / Σf of the core tallies when present.
"""
from __future__ import annotations

import math
import re
from typing import Dict, List, Optional

from .. import deck as D
from ..deck import syntax

START = "c ---- reactor tallies (Outputs › Reactor reads them) ----"
END = "c ---- end of reactor tallies ----"
THERMAL = 6.25e-7                           # MeV: the two groups' boundary
MEV = 1.602176634e-13                       # J
NEUTRON_MASS = 1.00866491595                # u
J01 = 2.404825557695773                     # the first zero of J0
EXTRAPOLATION = 2.1312                      # d / D  (0.7104 λtr, λtr = 3D)
CORE_TAG = "reactor core flux"


# ------------------------------------------------------------------ the core
def _cells_and_universes(text: str):
    from ..geometry import lattices as L
    lines, (c0, c1), (s0, s1) = L._blocks(text or "")
    cells = L._cells(lines, c0, c1)
    surfs = L._surfaces(lines, s0, s1)
    by_u: Dict[int, List[dict]] = {}
    for c in cells:
        by_u.setdefault(c["u"], []).append(c)
    return cells, surfs, by_u, L


def _fissile(text: str) -> set:
    """The materials with an actinide (Z ≥ 90) in them."""
    _, mats = D.material_cards(text or "")
    return {n for n, (_, rec) in mats.items() if any(c["za"] // 1000 >= 90
                                                      for c in rec["components"])}


def core(text: str) -> dict:
    """{cells: the real world's core cells, materials: {m: [its cells in the core]},
    fissile: [m]}. Raises ValueError when no cell holds fissile material."""
    _, _, by_u, L = _cells_and_universes(text)
    fissile = _fissile(text)
    if not fissile:
        raise ValueError("no material has an actinide in it (Z ≥ 90): there is no core")

    def tree(c):                               # the cells inside a cell, itself included
        out, todo, seen = [c], list(L._fills_of(c)), set()
        while todo:
            u = todo.pop()
            if u in seen:
                continue
            seen.add(u)
            for x in by_u.get(u, []):
                out.append(x)
                todo += L._fills_of(x)
        return out

    core_cells, mats = [], {}
    for c in by_u.get(0, []):
        if c["like"] or c["lat"]:
            continue
        if c["imp"] and all(L._zero(v) for v in c["imp"].values()):
            continue
        inside = tree(c)
        if not any(x["mat"] in fissile for x in inside):
            continue
        core_cells.append(c["id"])
        for x in inside:
            if x["mat"] and not x["like"]:
                mats.setdefault(x["mat"], [])
                if x["id"] not in mats[x["mat"]]:
                    mats[x["mat"]].append(x["id"])
    if not core_cells:
        raise ValueError("no cell of the real world holds fissile material")
    return {"cells": core_cells, "materials": {m: sorted(v) for m, v in sorted(mats.items())},
            "fissile": sorted(fissile)}


def _atom_fractions(rec: dict) -> List[tuple]:
    """[(component token, atom fraction, A in neutron masses)] of an M card."""
    from ..materials.matdb import element_mass, mass
    rows = []
    for c in rec["components"]:
        f = c["fraction"]
        if f is None:
            continue
        Z = c["za"] // 1000
        mu = (element_mass(Z) if c["za"] % 1000 == 0 else mass(c["za"])) or (c["za"] % 1000 or 1)
        rows.append((c["zaid"], f, float(mu)))
    if not rows:
        return []
    weight = rows[0][1] < 0
    rel = [(abs(f) / mu if weight else abs(f)) for _, f, mu in rows]
    s = sum(rel)
    return [(tok, r / s, mu / NEUTRON_MASS) for (tok, _, mu), r in zip(rows, rel)]


# ------------------------------------------------------------------ the tallies
def _strip(text: str) -> str:
    lines = (text or "").split("\n")
    try:
        a = next(k for k, ln in enumerate(lines) if ln.strip() == START)
        b = next(k for k in range(a, len(lines)) if lines[k].strip() == END)
    except StopIteration:
        return text
    return "\n".join(lines[:a] + lines[b + 1:])


def has_tallies(text: str) -> bool:
    return START in (text or "")


def tallies(text: str) -> str:
    """The deck with the reactor tallies (replacing any it has)."""
    text = _strip(text or "")
    c = core(text)
    _, mats = D.material_cards(text)
    used_t = {t["id"] for t in D.parse(text)["tallies"]}
    n = (max(used_t | {0}) // 10 + 1) * 10 + 4
    numbers = []
    while len(numbers) < len(c["materials"]) + 1:
        if n not in used_t:
            numbers.append(n)
        n += 10
    used_m = set(mats)
    helper, next_m = {}, max(9000, (max(used_m | {0}) // 1000 + 1) * 1000) + 1
    out = [START]

    def tally(num, tag, cells, fm=None):
        out.append(f"fc{num} {tag}")
        out.extend(syntax.wrap(f"f{num}:n", ["(" + " ".join(map(str, cells)) + ")"]))
        out.append(f"sd{num} 1")
        out.append(f"e{num} {THERMAL:g} 100")
        if fm:
            out.extend(syntax.wrap(f"fm{num}", fm))

    tally(numbers[0], CORE_TAG, c["cells"])
    for num, (m, cells) in zip(numbers[1:], c["materials"].items()):
        rec = mats[m][1]
        nlib = rec["keywords"].get("NLIB")
        fm = [f"(-1 {m} -1)", f"(-1 {m} -2)", f"(-1 {m} -6)", f"(-1 {m} -6 -7)"]
        for tok, frac, A in _atom_fractions(rec):
            key = (tok.lower(), nlib)
            if key not in helper:
                while next_m in used_m:
                    next_m += 1
                helper[key] = next_m
                used_m.add(next_m)
            mubar = 2.0 / (3.0 * A)
            fm.append(f"({-frac * mubar:.6g} {helper[key]} 2)")
        tally(num, f"reactor m{m}", cells, fm)
    for (tok, nlib), h in helper.items():
        out.append(f"m{h} {tok} 1" + (f" nlib={nlib}" if nlib else "")
                   + "  $ one nuclide, for the transport correction")
    out.append(END)
    b = syntax.ensure_data_block(text)
    return syntax.splice(b, b.data[1], out)


def remove_tallies(text: str) -> str:
    return _strip(text)


# ------------------------------------------------------------------ the shape
def shape(text: str) -> dict:
    """{kind: cylinder | box | sphere | slab, the dimensions (cm), note} of the core, or
    {kind: None, why} when it isn't one cell of those shapes."""
    try:
        c = core(text)
    except ValueError as e:
        return {"kind": None, "why": str(e)}
    cells, surfs, _, L = _cells_and_universes(text)
    if len(c["cells"]) != 1:
        return {"kind": None, "why": f"the core is {len(c['cells'])} cells (" + ", ".join(
            map(str, c["cells"][:6])) + "): give its shape"}
    cell = next(x for x in cells if x["id"] == c["cells"][0])
    g = L._signed(cell["geo"])
    if not g:
        return {"kind": None, "why": f"cell {cell['id']} isn't an intersection of surfaces: "
                                     f"give its shape"}
    radial, planes, body = [], {"x": [], "y": [], "z": []}, []
    for sign, sid in g:
        s = surfs.get(sid)
        if s is None or not s["vals"] or s["tr"] is not None:
            return {"kind": None, "why": f"surface {sid} is transformed or unknown: give the "
                                         f"core's shape"}
        k, v = s["kind"], s["vals"]
        if k in ("cz", "c/z") and sign < 0:
            radial.append(v[-1])
        elif k in ("px", "py", "pz"):
            planes[k[1]].append(v[0])
        elif k in ("so", "s", "sph") and sign < 0:
            body.append(("sphere", {"r": v[-1]}))
        elif k == "rcc" and sign < 0 and len(v) == 7:
            body.append(("cylinder", {"r": v[6], "h": math.sqrt(sum(x * x for x in v[3:6]))}))
        elif k == "rpp" and sign < 0 and len(v) == 6:
            body.append(("box", {"a": v[1] - v[0], "b": v[3] - v[2], "c": v[5] - v[4]}))
        elif k in ("rhp", "hex") and sign < 0 and len(v) >= 9:
            h = math.sqrt(sum(x * x for x in v[3:6]))
            a = math.sqrt(sum(x * x for x in v[6:9]))
            r = math.sqrt(2 * math.sqrt(3) * a * a / math.pi)
            body.append(("cylinder", {"r": r, "h": h,
                                      "note": "a hexagonal prism, as the cylinder of the same "
                                              "cross-section"}))
        else:
            return {"kind": None, "why": f"surface {sid} ({k}) doesn't bound a cylinder, box "
                                         f"or sphere: give the core's shape"}
    span = {a: (max(p) - min(p)) if len(p) == 2 else None for a, p in planes.items()}
    if any(len(p) not in (0, 2) for p in planes.values()):
        return {"kind": None, "why": "its planes don't come in pairs: give the core's shape"}
    if body and not radial and not any(planes.values()) and len(body) == 1:
        kind, dims = body[0]
        return {"kind": kind, **dims}
    if len(radial) == 1 and not planes["x"] and not planes["y"] and not body:
        return {"kind": "cylinder", "r": radial[0], "h": span["z"]}
    if not radial and not body and any(planes.values()):
        dims = {k: span[a] for k, a in (("a", "x"), ("b", "y"), ("c", "z"))}
        n = sum(1 for v in dims.values() if v)
        return {"kind": "box" if n > 1 else "slab", **dims}
    return {"kind": None, "why": "not a cylinder, box or sphere: give the core's shape"}


def geometric_buckling(sh: dict, d: float = 0.0) -> Optional[float]:
    """B_g² (1/cm²) of a bare core of shape ``sh`` with extrapolation distance ``d`` (cm);
    infinite dimensions (None) add nothing."""
    k = (sh or {}).get("kind")
    if k == "sphere" and sh.get("r"):
        return (math.pi / (sh["r"] + d)) ** 2
    if k == "cylinder" and sh.get("r"):
        b = (J01 / (sh["r"] + d)) ** 2
        return b + ((math.pi / (sh["h"] + 2 * d)) ** 2 if sh.get("h") else 0.0)
    if k in ("box", "slab"):
        sides = [sh.get(x) for x in ("a", "b", "c") if sh.get(x)]
        return sum((math.pi / (s + 2 * d)) ** 2 for s in sides) if sides else None
    return None


# ------------------------------------------------------------------ the results
def _find(m, tag: str):
    for t in m.tallies.values():
        if any(tag == c.strip().lower() for c in t.comment):
            return t
    return None


def rates(m) -> Optional[dict]:
    """The core tallies of a MCTAL file, summed over materials: per group (0: < 0.625 eV,
    1: above, 2: all) φ, Σt, Σa, Σf, νΣf, μ̄Σs reaction rates (per source neutron), and the
    largest relative error among them. None when the run has no core flux tally."""
    import numpy as np
    flux = _find(m, CORE_TAG)
    if flux is None:
        return None
    mats = [t for t in m.tallies.values()
            if any(re.fullmatch(r"reactor m\d+", c.strip().lower()) for c in t.comment)]

    def e_line(t, mbin=None):
        at = {"m": mbin} if mbin is not None else {}
        v, e = t.line("e", at=at, with_total=True)
        return np.asarray(v, float), np.asarray(e, float)

    phi, ephi = e_line(flux)
    if phi.size != 3:
        raise ValueError("the core flux tally should have two energy bins and a total")
    R = {k: np.zeros(3) for k in ("t", "a", "f", "nf", "tr")}
    worst = float(np.max(ephi))
    for t in mats:
        nb = t.axes["m"].n
        for j, k in enumerate(("t", "a", "f", "nf")):
            v, e = e_line(t, j)
            R[k] += v
            worst = max(worst, float(np.max(e[v > 0])) if np.any(v > 0) else 0.0)
        for j in range(4, nb):
            v, _ = e_line(t, j)
            R["tr"] += v
    # the groups the other way round from MCNP's (energy rising): 1 fast, 2 thermal
    order = [1, 0, 2]
    return {"phi": phi[order], **{k: v[order] for k, v in R.items()}, "worst": worst,
            "materials": len(mats)}


def analyse(r: dict, keff: Optional[float], sh: Optional[dict] = None,
            d: Optional[float] = None) -> dict:
    """Group constants, buckling and the diffusion estimates (see the module notes).
    ``d``: the extrapolation distance (cm); None: 2.1312 D of the one-group constants."""
    phi = r["phi"]
    sig = {k: r[k] / phi for k in ("t", "a", "f", "nf", "tr")}
    tr = sig["t"] - sig["tr"]
    Dg = 1.0 / (3.0 * tr)
    out = {"phi": phi, "sigma": sig, "D": Dg, "worst": r["worst"]}
    # one group (index 2: all energies)
    Sa, nSf, D1 = sig["a"][2], sig["nf"][2], Dg[2]
    kinf = nSf / Sa
    L2 = D1 / Sa
    out["one"] = {"kinf": kinf, "L2": L2, "Bm2": (kinf - 1.0) / L2, "D": D1,
                  "nubar": r["nf"][2] / r["f"][2] if r["f"][2] else None}
    dist = EXTRAPOLATION * D1 if d is None else float(d)
    Bg2 = geometric_buckling(sh, dist) if sh else None
    out["Bg2"], out["d"] = Bg2, dist
    # two groups: 0 fast, 1 thermal
    B = Bg2 or 0.0
    S12 = (sig["a"][1] + Dg[1] * B) * phi[1] / phi[0]
    Sr1 = sig["a"][0] + S12
    k2 = (sig["nf"][0] + sig["nf"][1] * S12 / sig["a"][1]) / Sr1
    L1, L2t = Dg[0] / Sr1, Dg[1] / sig["a"][1]
    a, b, c = L1 * L2t, L1 + L2t, 1.0 - k2
    disc = b * b - 4 * a * c
    Bm2_2 = (-b + math.sqrt(disc)) / (2 * a) if disc >= 0 and a > 0 else None
    out["two"] = {"kinf": k2, "S12": S12, "Sr1": Sr1, "L1": L1, "L2": L2t, "M2": L1 + L2t,
                  "Bm2": Bm2_2, "D": (Dg[0], Dg[1])}
    if Bg2 is not None:
        out["one"]["keff"] = kinf / (1.0 + L2 * Bg2)
        out["one"]["PNL"] = 1.0 / (1.0 + L2 * Bg2)
        out["two"]["keff"] = k2 / ((1.0 + L1 * Bg2) * (1.0 + L2t * Bg2))
    if keff:
        out["mcnp"] = {"keff": keff, "PNL": keff / kinf,
                       "Beff2": (kinf / keff - 1.0) / L2}
    return out


def source_rate(power_w: float, q_mev: float, nubar: float, keff: float) -> float:
    """Neutrons per second at ``power_w`` watts: P ν̄ / (Q keff) — a KCODE tally per source
    neutron times this is per second."""
    if not (power_w and q_mev and nubar and keff) or q_mev <= 0 or keff <= 0:
        raise ValueError("give the power, the energy per fission, ν̄ and keff")
    return power_w * nubar / (q_mev * MEV * keff)


# units of a tally per source particle, and per second after scaling (by tally type)
PER_SECOND = {1: "particles / s", 2: "particles / cm² / s", 4: "particles / cm² / s",
              5: "particles / cm² / s", 6: "MeV / g / s", 7: "MeV / g / s"}


def scalable(tally_id: int) -> bool:
    """Whether a tally per source particle scales with the source rate (F8, pulse height,
    doesn't)."""
    return tally_id % 10 != 8
