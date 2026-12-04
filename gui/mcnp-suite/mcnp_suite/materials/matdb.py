"""Material database: the PNNL-15870 Rev. 2 compendium plus the user's own materials.

Every material is held as isotopes. Natural elements (ZZZ000) — which the report
keeps in its "isotopic" lists for C, Si, Fe, Ca, … — are expanded with IUPAC 2016
abundances (nucdata/abundance_iupac2016.txt):

    a_i = a_el · f_i            w_i = w_el · f_i m_i / Σ_j f_j m_j

with isotope masses m from AME2020 (nucdata/isotope_mass_ame2020.txt). Elements
without a natural composition (Tc, Pm, …) stay elemental and are flagged.

Weight and atom fractions are both kept and always sum to 1; converting one to the
other uses the masses:  a_i = (w_i/m_i) / Σ w_j/m_j,   w_i = a_i m_i / Σ a_j m_j.

Built-ins are read-only. The user's materials live in $MCNP_SUITE_LIBRARY/materials
as one JSON file each: {id, name, density, formula, based_on, rows: [[zaid, w, a]]}.
Names are unique across built-ins and user materials (case-insensitive).
"""
from __future__ import annotations

import json
import re
import uuid
from functools import lru_cache
from pathlib import Path

from .. import library
from ..nucdata.elements import natural, nuclide_label, symbol
from ..nucdata.ident import decode_zaid, target_key

PNNL_SOURCE = "PNNL-15870 Rev. 2"


# ------------------------------------------------------------------ masses
@lru_cache(maxsize=1)
def isotope_masses() -> dict[tuple[int, int], float]:
    """Atomic masses (u) by (Z, A), AME2020."""
    out = {}
    path = Path(__file__).resolve().parents[1] / "nucdata" / "isotope_mass_ame2020.txt"
    for line in path.read_text().splitlines():
        if line and not line.startswith("#"):
            z, a, m = line.split()
            out[int(z), int(a)] = float(m)
    return out


def element_mass(Z: int) -> float | None:
    """An element's mean atomic mass (u) over its natural isotopes, or None."""
    iso = natural().get(Z)
    if not iso:
        return None
    return sum(f * isotope_masses().get((Z, A), A) for A, f in iso) / sum(f for _, f in iso)


def mass(zaid: int) -> float | None:
    """The atomic mass (u) of a ZAID (an element's mean for ZZZ000)."""
    Z, A, _ = decode_zaid(zaid)
    if A == 0:
        return element_mass(Z)
    return isotope_masses().get((Z, A), float(A))


def _row_masses(rows: list[dict]) -> list[float]:
    """Masses per row; an element with no natural composition gets the mass implied
    by its own weight/atom fractions against a row whose mass is known."""
    ms = [mass(r["zaid"]) for r in rows]
    known = [(m, r) for m, r in zip(ms, rows) if m and r["w"] > 0 and r["a"] > 0]
    mbar = known[0][0] * known[0][1]["a"] / known[0][1]["w"] if known else None
    out = []
    for m, r in zip(ms, rows):
        if m is None:
            Z = r["zaid"] // 1000
            m = (mbar * r["w"] / r["a"]) if (mbar and r["w"] > 0 and r["a"] > 0) else 2.5 * Z
        out.append(m)
    return out


def _sync(rows: list[dict], basis: str) -> list[dict]:
    """Normalize ``basis`` and recompute the other fraction from it."""
    rows = [dict(r) for r in rows if r[basis] > 0]
    tot = sum(r[basis] for r in rows)
    if not rows or tot <= 0:
        return []
    for r in rows:
        r[basis] /= tot
    ms = _row_masses(rows)
    if basis == "w":
        s = sum(r["w"] / m for r, m in zip(rows, ms))
        for r, m in zip(rows, ms):
            r["a"] = (r["w"] / m) / s
    else:
        s = sum(r["a"] * m for r, m in zip(rows, ms))
        for r, m in zip(rows, ms):
            r["w"] = r["a"] * m / s
    return rows


# --------------------------------------------------------------- breakout
def expand(rows: list[dict]) -> tuple[list[dict], list[int], list[int]]:
    """Natural elements -> isotopes. Returns (rows, expanded Z, unexpandable Z)."""
    out, done, kept = [], [], []
    for r in rows:
        Z, A, _ = decode_zaid(r["zaid"])
        iso = natural().get(Z) if A == 0 else None
        if A != 0:
            out.append(dict(r))
            continue
        if not iso:
            out.append(dict(r))
            kept.append(Z)
            continue
        fm = [(Ai, f, isotope_masses().get((Z, Ai), Ai)) for Ai, f in iso]
        norm = sum(f * m for _, f, m in fm)
        for Ai, f, m in fm:
            out.append({"zaid": Z * 1000 + Ai, "w": r["w"] * f * m / norm, "a": r["a"] * f,
                        "from": Z})
        done.append(Z)
    merged: dict[int, dict] = {}
    for r in out:                       # an isotope listed and also produced by expansion
        if r["zaid"] in merged:
            merged[r["zaid"]]["w"] += r["w"]
            merged[r["zaid"]]["a"] += r["a"]
        else:
            merged[r["zaid"]] = r
    rows = sorted(merged.values(), key=lambda r: (r["zaid"] // 1000, decode_zaid(r["zaid"])[1]))
    return rows, done, kept


# ------------------------------------------------------------- materials
def _builtin(m: dict) -> dict:
    raw = [{"zaid": z, "w": w, "a": a} for z, _, w, a in m["isotopic"] if w > 0 or a > 0]
    rows, done, kept = expand(raw)
    for col in ("w", "a"):                     # the report rounds to 6 decimals
        tot = sum(r[col] for r in rows)
        for r in rows:
            r[col] /= tot
    return {"id": m["id"], "name": m["name"], "density": m["density"], "formula": m["formula"],
            "builtin": True, "number": m["number"], "based_on": None,
            "source": f"{PNNL_SOURCE}, #{m['number']}", "atom_density": m["atom_density"],
            "mol_weight": m["mol_weight"], "cas": m["cas"], "notes": m["notes"],
            "comments": m["comments"], "rows": rows, "expanded": done, "elemental": kept,
            "reported_sum_w": sum(r["w"] for r in raw)}


def _folder() -> Path:
    return library.user_dir() / "materials"


def _user(d: dict) -> dict:
    rows = [{"zaid": int(z), "w": float(w), "a": float(a)} for z, w, a in d["rows"]]
    based = d.get("based_on")
    src = materials_by_id(builtins_only=True).get(based or "")
    dec = d.get("decay")
    how = (f", decayed {dec['label']} from {len(dec['from'])} nuclide"
           f"{'s' if len(dec['from']) != 1 else ''}" if dec else "")
    return {"id": d["id"], "name": d["name"], "density": d.get("density"),
            "formula": d.get("formula", ""), "builtin": False, "number": None, "decay": dec,
            "based_on": based, "source": "your material" + (f", from {src['source']}" if src else "")
            + how,
            "atom_density": None, "mol_weight": None, "cas": "", "notes": "", "comments": "",
            "rows": rows, "expanded": [], "elemental": [r["zaid"] // 1000 for r in rows
                                                       if r["zaid"] % 1000 == 0],
            "reported_sum_w": 1.0}


@lru_cache(maxsize=1)
def _builtins() -> tuple[dict, ...]:
    return tuple(_builtin(m) for m in library.materials())


@lru_cache(maxsize=1)
def _users() -> tuple[dict, ...]:
    out = []
    folder = _folder()
    for p in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            out.append(_user(json.loads(p.read_text())))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return tuple(sorted(out, key=lambda m: m["name"].lower()))


def clear_cache() -> None:
    """Read your materials from disk again (after a change)."""
    _users.cache_clear()


def materials() -> list[dict]:
    """Your materials first (alphabetical), then the compendium in report order."""
    return list(_users()) + list(_builtins())


def materials_by_id(builtins_only: bool = False) -> dict[str, dict]:
    """Materials by id (``builtins_only``: the compendium's only)."""
    pool = _builtins() if builtins_only else materials()
    return {m["id"]: m for m in pool}


def get(mid: str | None) -> dict | None:
    """The material of an id, or None."""
    return materials_by_id().get(mid or "")


def _check_unique(name: str, own_id: str | None = None) -> str:
    name = library.check_name(name)
    for m in materials():
        if m["name"].lower() == name.lower() and m["id"] != own_id:
            raise ValueError(f"'{name}' is already a material name")
    return name


def _write(d: dict) -> None:
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    body = {"id": d["id"], "name": d["name"], "density": d["density"],
            "formula": d.get("formula", ""), "based_on": d.get("based_on"),
            "rows": [[r["zaid"], float(f"{r['w']:.10g}"), float(f"{r['a']:.10g}")]
                     for r in d["rows"]]}
    if d.get("decay"):
        body["decay"] = d["decay"]
    (folder / f"{d['id']}.json").write_text(json.dumps(body, indent=1))
    clear_cache()


def _unique_copy_name(name: str) -> str:
    names = {m["name"].lower() for m in materials()}
    base = re.sub(r" \(copy( \d+)?\)$", "", name)
    for k in range(1, 1000):
        cand = f"{base} (copy)" if k == 1 else f"{base} (copy {k})"
        if cand.lower() not in names:
            return cand
    raise ValueError("too many copies")


def duplicate(mid: str) -> str:
    """A copy of a material in your library (named '… copy'); returns the copy's id."""
    m = get(mid)
    if m is None:
        raise ValueError("no such material")
    new = {"id": f"user-{uuid.uuid4().hex[:8]}", "name": _unique_copy_name(m["name"]),
           "density": m["density"], "formula": m.get("formula", ""),
           "based_on": m["id"] if m["builtin"] else m.get("based_on"),
           "rows": [dict(r) for r in m["rows"]]}
    _write(new)
    return new["id"]


def zaid_of(name: str) -> int:
    """'Co-60' -> 27060, 'Tc-99m' -> 43499, 'Am-242m' -> 95642 (MCNP's A + 300 + 100·S
    for isomers)."""
    from ..nucdata.elements import SYMBOLS
    from ..source.decay import NUCLIDE_NAME
    m = NUCLIDE_NAME.match(name or "")
    if not m or m.group(1).capitalize() not in SYMBOLS:
        raise ValueError(f"'{name}' isn't a nuclide")
    Z, A = SYMBOLS.index(m.group(1).capitalize()), int(m.group(2))
    iso = (m.group(3) or "").lower()
    S = {"": 0, "m": 1, "m1": 1, "n": 2, "m2": 2}.get(iso, 1)
    return Z * 1000 + (A + 300 + 100 * S if S else A)


def decay_composition(parts: list[tuple[str, float]], basis: str, seconds: float,
                      floor: float = 1e-14) -> list[dict]:
    """Rows (zaid, w, a) of nuclides ``parts`` [(name, fraction)] after ``seconds`` of
    decay with daughters grown in (bateman). Fractions are atom (``basis`` "a") or weight
    ("w"); nuclides below ``floor`` of the atoms are dropped (none that is active enough
    to matter: a nuclide is kept while its share of the activity is above it too)."""
    from ..source import decay
    if not parts:
        raise ValueError("pick at least one nuclide")
    atoms = {}
    for name, f in parts:
        n = decay.nuclide(name) or name
        if not (f and f > 0):
            raise ValueError(f"{name}: give a positive fraction")
        atoms[n] = atoms.get(n, 0.0) + (f / decay.mass_u(n) if basis == "w" else f)
    tot = sum(atoms.values())
    atoms = {n: v / tot for n, v in atoms.items()}
    if seconds and seconds > 0:
        atoms = decay.age(atoms, float(seconds))
    act = decay.activities(atoms)
    a_tot, n_tot = sum(act.values()), sum(atoms.values())
    rows = []
    for n, v in atoms.items():
        keep = v / n_tot >= floor or (a_tot > 0 and act.get(n, 0) / a_tot >= floor)
        if v > 0 and keep:
            rows.append({"zaid": zaid_of(n), "a": v, "w": v})
    return _sync(rows, "a")


def create(name: str, density: float | None, parts: list[tuple[str, float]], basis: str = "a",
           seconds: float = 0.0, label: str = "") -> str:
    """A new material of the nuclides ``parts``, optionally decayed for ``seconds`` (its
    radionuclides' daughters grown in); kept with how it was made."""
    name = _check_unique(name)
    if density not in (None, "") and not float(density) > 0:
        raise ValueError("the density must be > 0 (or left out: a cell's density is set "
                         "when the material is assigned to it)")
    rows = decay_composition(parts, basis, seconds)
    new = {"id": f"user-{uuid.uuid4().hex[:8]}", "name": name,
           "density": float(density) if density not in (None, "") else None,
           "formula": "", "based_on": None, "rows": rows}
    if seconds and seconds > 0:
        new["decay"] = {"from": [[n, float(f)] for n, f in parts], "basis": basis,
                        "seconds": float(seconds), "label": label or f"{seconds:g} s"}
    _write(new)
    return new["id"]


def from_inventory(name: str, atoms: dict[str, float], inert=(), start=(),
                   seconds: float = 0.0, label: str = "") -> str:
    """A new material of an inventory at some time (the Bateman tab): ``atoms``
    {nuclide: atoms}, plus ``inert`` [(zaid, atoms)] rows kept as they were (a library
    material's natural elements); ``start`` [(nuclide, atoms)] and ``seconds`` / ``label``:
    what it was made from and when (shown as how it was made). No density: a cell's is set
    when the material is assigned to it."""
    name = _check_unique(name)
    merged: dict[int, float] = {}
    for n, v in atoms.items():
        if v > 0:
            z = zaid_of(n)
            merged[z] = merged.get(z, 0.0) + float(v)
    for z, v in inert:
        if v > 0:
            merged[int(z)] = merged.get(int(z), 0.0) + float(v)
    rows = _sync([{"zaid": z, "a": v, "w": v} for z, v in merged.items()], "a")
    if not rows:
        raise ValueError("the inventory is empty at that time")
    new = {"id": f"user-{uuid.uuid4().hex[:8]}", "name": name, "density": None,
           "formula": "", "based_on": None, "rows": rows}
    if start:
        new["decay"] = {"from": [[n, float(v)] for n, v in start], "basis": "a",
                        "seconds": float(seconds), "label": label or f"{seconds:g} s"}
    _write(new)
    return new["id"]


def specific_activity(m: dict) -> float:
    """Bq per gram of a material (its radionuclides as listed)."""
    from ..nucdata.elements import SYMBOLS
    from ..source import decay
    total, mbar = 0.0, 0.0
    for r in m["rows"]:
        Z, A, S = decode_zaid(r["zaid"])
        mu = isotope_masses().get((Z, A), float(A or 1))
        mbar += r["a"] * mu
        if A and Z < len(SYMBOLS):
            n = f"{SYMBOLS[Z]}-{A}" + {0: "", 1: "m", 2: "n"}.get(S, "m")
            lam = decay.decay_constant(n)
            if lam:
                total += lam * r["a"]
    if mbar <= 0:
        return 0.0
    return total * decay.N_A / mbar            # (λ · atoms per gram)


def _own(mid: str) -> dict:
    m = get(mid)
    if m is None:
        raise ValueError("no such material")
    if m["builtin"]:
        raise ValueError(f"{m['source']} is built in and can't be changed; duplicate it first")
    return m


def delete(mid: str) -> None:
    """Delete one of your materials (the compendium's can't be)."""
    _own(mid)
    (_folder() / f"{mid}.json").unlink(missing_ok=True)
    clear_cache()


def update(mid: str, *, name: str | None = None, density: float | None = None,
           rows: list[dict] | None = None) -> dict:
    """Change one of your materials' name, density (g/cm³) or nuclides; returns it."""
    m = dict(_own(mid))
    if name is not None:
        m["name"] = _check_unique(name, mid)
    if density is not None:
        if not density > 0:
            raise ValueError("density must be positive (g/cm³)")
        m["density"] = float(density)
    if rows is not None:
        if not rows:
            raise ValueError("a material needs at least one nuclide")
        m["rows"] = rows
    _write(m)
    return get(mid)


# ----------------------------------------------------------- row edits
def _targets(rows: list[dict], key: int) -> list[int]:
    """Rows a key refers to: an isotope's own row, or every row of an element."""
    if key % 1000 == 0:
        Z = key // 1000
        return [i for i, r in enumerate(rows) if r["zaid"] // 1000 == Z and
                decode_zaid(r["zaid"])[0] == Z]
    return [i for i, r in enumerate(rows) if r["zaid"] == key]


def set_fraction(rows: list[dict], key: int, value: float, basis: str = "w") -> list[dict]:
    """Set an isotope's (or a whole element's) fraction to ``value``; the other rows are
    scaled to take up the rest, so the edited value stays as typed. Within an element
    the isotope ratios are kept."""
    if not 0 <= value <= 1:
        raise ValueError("fractions are between 0 and 1")
    rows = [dict(r) for r in rows]
    idx = _targets(rows, key)
    if not idx:
        raise ValueError(f"{nuclide_label(key)} is not in this material")
    cur = sum(rows[i][basis] for i in idx)
    rest = 1 - cur
    if value < 1 and rest <= 1e-15:
        raise ValueError("it's the only constituent; add another one first")
    for i, r in enumerate(rows):
        if i in idx:
            r[basis] = r[basis] * value / cur if cur > 0 else value / len(idx)
        else:
            r[basis] = r[basis] * (1 - value) / rest if rest > 0 else 0.0
    return _sync(rows, basis)


def remove(rows: list[dict], key: int) -> list[dict]:
    """Composition rows without nuclide (or element) ``key``, renormalised."""
    idx = set(_targets(rows, key))
    left = [r for i, r in enumerate(rows) if i not in idx]
    if not left:
        raise ValueError("a material needs at least one nuclide")
    return _sync(left, "w")


def parse_nuclide(text: str) -> int:
    """'B-10', 'B10', '5010', 'B' (natural), 'Tc-99m1' -> ZAID key."""
    t = (text or "").strip()
    if re.fullmatch(r"[A-Za-z]{1,2}", t):
        t += "-0"
    key = target_key(t)
    if key is None or key < 1000:
        raise ValueError(f"'{text}' isn't a nuclide (try B-10, 5010 or B)")
    return key


def insert(rows: list[dict], nuclide: str, value: float, basis: str = "w") -> list[dict]:
    """Add a nuclide (an element is added as its natural isotopes) at ``value``;
    the rest is scaled to 1 − value. An existing nuclide is just set to ``value``."""
    key = parse_nuclide(nuclide)
    if not rows:
        value = 1.0
    elif not 0 < value < 1:
        raise ValueError("give a fraction between 0 and 1 (exclusive)")
    if _targets(rows, key):
        return set_fraction(rows, key, value, basis)
    rows = [{**r, basis: r[basis] * (1 - value)} for r in rows]
    new, _, _ = expand([{"zaid": key, "w": value, "a": value}])   # split by abundance
    rows += [{"zaid": r["zaid"], "w": r["w"], "a": r["a"]} for r in new]
    return _sync(rows, basis)


# ------------------------------------------------------------- display
def element_rows(m: dict) -> list[dict]:
    """Grouped for the composition table: element row, then its isotopes."""
    out = []
    by_Z: dict[int, list[dict]] = {}
    for r in m["rows"]:
        by_Z.setdefault(decode_zaid(r["zaid"])[0], []).append(r)
    for Z, rs in by_Z.items():
        elemental = len(rs) == 1 and rs[0]["zaid"] % 1000 == 0
        out.append({"key": Z * 1000, "kind": "element", "nuclide": symbol(Z),
                    "zaid": f"{Z * 1000}" if elemental else "",
                    "w": sum(r["w"] for r in rs), "a": sum(r["a"] for r in rs),
                    "note": "no natural composition: stays elemental" if elemental and
                    Z in m.get("elemental", []) else ""})
        if not elemental:
            for r in rs:
                out.append({"key": r["zaid"], "kind": "isotope",
                            "nuclide": nuclide_label(r["zaid"]), "zaid": str(r["zaid"]),
                            "w": r["w"], "a": r["a"], "note": ""})
    return out


# ---------------------------------------------------------------- filters
_OPS = {">=": lambda x, v: x >= v, "<=": lambda x, v: x <= v, ">": lambda x, v: x > v,
        "<": lambda x, v: x < v, "=": lambda x, v: abs(x - v) <= 1e-9 + 1e-6 * abs(v),
        "≥": lambda x, v: x >= v, "≤": lambda x, v: x <= v}
_TERM = re.compile(r"^\s*(?P<nuc>[A-Za-z]{1,2}(?:-?\d{1,3}(?:m\d?)?)?|\d{4,7})\s*"
                   r"(?P<op>>=|<=|≥|≤|=|>|<)\s*(?P<val>[\d.]+(?:[eE][+-]?\d+)?)\s*(?P<pct>%?)\s*"
                   r"(?P<basis>weight|atom|wt|at|w|a)?\s*$", re.I)


def parse_filter(text: str) -> list[tuple[int, str, float, str]]:
    """'Fe >= 0.5, B-10 > 1e-3 atom, Gd > 0' -> [(key, op, value, basis)].
    A symbol alone means the element (all its isotopes); weight is the default basis;
    a trailing % divides by 100."""
    out = []
    for part in [p for p in re.split(r"[,;]| and ", text or "") if p.strip()]:
        m = _TERM.match(part)
        if not m:
            raise ValueError(f"can't read '{part.strip()}' (e.g. Fe >= 0.5, B-10 > 1e-3 atom)")
        key = parse_nuclide(m["nuc"])
        val = float(m["val"]) / (100 if m["pct"] else 1)
        basis = "a" if (m["basis"] or "w").lower().startswith("a") else "w"
        out.append((key, m["op"], val, basis))
    return out


def fraction_of(m: dict, key: int, basis: str) -> float:
    """A material's fraction of nuclide or element ``key`` (``basis`` 'w' weight, 'a' atom)."""
    return sum(m["rows"][i][basis] for i in _targets(m["rows"], key))


def matches(m: dict, terms: list[tuple[int, str, float, str]]) -> bool:
    """Whether a material meets every (key, operator, value, basis) term of a composition
    search."""
    return all(_OPS[op](fraction_of(m, key, basis), val) for key, op, val, basis in terms)


# ------------------------------------------------------------- deck text
def header(m: dict) -> str:
    """The comment line written above a library M card; deck.library_ref reads it back."""
    if m["builtin"]:
        exp = (", natural " + " ".join(symbol(Z) for Z in m["expanded"]) + " expanded"
               if m["expanded"] else "")
        return f"c {m['source']}{exp}"
    return f"c library {m['id']} ({m['source']})"


def label(key: int) -> str:
    """'Fe' for an element key, 'Fe-56' for an isotope."""
    return symbol(key // 1000) if key % 1000 == 0 else nuclide_label(key)
