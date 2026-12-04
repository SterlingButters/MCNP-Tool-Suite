"""Libraries. Plain JSON on disk so import scripts (PNNL compendium, NIST tables)
stay separate from the GUI.

data/pnnl15870r2.json         PNNL-15870 Rev. 2 materials compendium (411 materials), from
                              tools/pnnl_extract.py: {id, number, name, formula, density,
                              atom_density, mol_weight, cas, notes, comments,
                              isotopic / elemental: [[zaid, label, weight, atom], ...]}
data/responses/*.json         built-in responses (read-only): one response per file, or
                              {"items": [...]} (mcnp_appendix_f.json: the manual's
                              Appendix F dose factors; openmc_icrp.json: ICRP-116/-74 for
                              other particles; both written by tools/build_responses.py)
<user library>/<kind>/*.json  items saved from the GUI; $MCNP_SUITE_LIBRARY,
                              default ~/.mcnp-suite;  kind = responses | binning | multipliers

response    {name, label, source, units, particle, energy:[MeV], values:[...],
             interp: [log|lin, log|lin], family: dose|damage|...}
binning     {name, axis: energy|time|cosine, bounds:[...], total: bool, source}
multiplier  {name, particle: n|p|h, constant: {mode: density|value, value, units},
             reactions:[R...], op: "product"|"sum", source}            (FM)
            {name, card: EM|TM|CM, binning, bounds:[...], values:[...]}  (per bin)
attenuator  {name, constant, layers: [{material, thickness, density}], source}
special     {name, keywords: [{k, params}], ranges?, fu?, source}   (tallies/special.py;
             the old collisions/ folder of {name, ranges} is read in as INC configurations)
distribution {name, recipe: {...}, source}                     (dists.py)
             {name, decay: {components, wgt, note, total}, source}  a decay source (the
             Bateman tab): PAR / ERG (and WGT) as a whole, added to the SDEF at once

A saved item never shadows a built-in of the same name.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path

import numpy as np

DATA = Path(__file__).resolve().parent.parent / "data"
FOLDERS = {"response": "responses", "binning": "binning", "multiplier": "multipliers",
           "attenuator": "attenuators", "collision": "collisions",
           "distribution": "distributions", "special": "special"}
# multipliers per bin: an item of the multiplier library with "card" EM / TM / CM
BIN_CARDS = {"EM": "energy", "TM": "time", "CM": "cosine"}

AXES = {   # axis -> (card letter, unit, what the numbers are)
    "energy": ("E", "MeV", "upper energy bounds (MeV)"),
    "time": ("T", "sh", "upper time bounds (shakes, 10⁻⁸ s)"),
    "cosine": ("C", "", "upper cosine bounds (last = 1)"),
}


def user_dir() -> Path:
    """Where your libraries are kept ($MCNP_SUITE_LIBRARY, else ~/.mcnp-suite)."""
    return Path(os.environ.get("MCNP_SUITE_LIBRARY", "~/.mcnp-suite")).expanduser()


COMPENDIUM = DATA / "pnnl15870r2.json"


@lru_cache(maxsize=1)
def _compendium() -> dict:
    return json.loads(COMPENDIUM.read_text()) if COMPENDIUM.exists() else {"materials": []}


def materials() -> list[dict]:
    """Raw compendium entries in report order (as extracted; see matdb for the
    material database the app uses)."""
    return _compendium()["materials"]


def material(key: str) -> dict | None:
    """Raw compendium entry by id ("pnnl-392") or name. The suite uses matdb, which
    expands natural elements and adds the user's own materials."""
    return next((m for m in materials() if key in (m["id"], m["name"])), None)


def generate_bounds(axis: str, spacing: str, start: float, stop: float, count: int) -> list[float]:
    """Upper bounds for ``count`` equal (log or linear) bins between start and stop.

    The first bound is ``start`` itself, so MCNP's first bin collects everything
    below it (energy/time); cosine bins always start at −1 and end at 1."""
    if count < 1:
        raise ValueError("need at least one bin")
    if axis == "cosine":
        return [round(float(x), 10) for x in np.linspace(-1.0, 1.0, count + 1)[1:]]
    if not stop > start:
        raise ValueError("stop must be greater than start")
    if spacing == "log":
        if start <= 0:
            raise ValueError("log spacing needs start > 0")
        b = np.logspace(np.log10(start), np.log10(stop), count + 1)
    else:
        b = np.linspace(start, stop, count + 1)
    return [float(f"{x:.6g}") for x in b]


def _builtin_binnings() -> list[dict]:
    src = "generated (see bounds)"
    return [
        {"name": "Energy decades 1e-9 to 20 MeV", "axis": "energy", "total": True, "source": src,
         "bounds": [1e-9, 1e-8, 1e-7, 1e-6, 1e-5, 1e-4, 1e-3, 1e-2, 1e-1, 1.0, 10.0, 20.0]},
        {"name": "Energy 100 log 1e-11 to 20 MeV", "axis": "energy", "total": True, "source": src,
         "bounds": generate_bounds("energy", "log", 1e-11, 20.0, 100)},
        {"name": "Energy photon 50 log 0.01 to 10 MeV", "axis": "energy", "total": True,
         "source": src, "bounds": generate_bounds("energy", "log", 0.01, 10.0, 50)},
        {"name": "Time decades 1 to 1e8 sh", "axis": "time", "total": True, "source": src,
         "bounds": [1.0, 10.0, 1e2, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8]},
        {"name": "Cosine 10 equal", "axis": "cosine", "total": True, "source": src,
         "bounds": generate_bounds("cosine", "linear", -1, 1, 10)},
    ]


def _builtin_multipliers() -> list[dict]:
    d = {"mode": "density", "value": 1.0, "units": ""}
    rows = [
        ("Rate total (n)", "n", [-1]),
        ("Rate absorption (n)", "n", [-2]),
        ("Rate fission (n)", "n", [-6]),
        ("Fission neutron production (n)", "n", [-6, -7]),
        ("Fission energy release (n)", "n", [-6, -8]),
        ("Neutron heating (n)", "n", [-4, 1]),          # "-4 1", manual §5.9.7.7
        ("Rate (n,gamma) capture", "n", [102]),
        ("Rate (n,2n)", "n", [16]),
        ("Rate (n,p)", "n", [103]),
        ("Rate (n,alpha)", "n", [107]),
        ("Rate total (photon)", "p", [-5]),
        ("Photon heating", "p", [-5, -6]),
    ]
    return [{"name": n, "particle": p, "constant": dict(d), "reactions": r, "op": "product",
             "source": "built-in"} for n, p, r in rows]


# -------------------------------------------------------------------- storage
def _load(kind: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    from .tallies import special as _special
    builtin = {"binning": _builtin_binnings, "multiplier": _builtin_multipliers,
               "special": _special.builtins}.get(kind)
    for item in (builtin() if builtin else []):
        out[item["name"]] = {**item, "origin": "built-in"}
    folders = [("saved", user_dir() / FOLDERS[kind])]
    if kind == "response":
        folders.insert(0, ("built-in", DATA / "responses"))
    if kind == "special":                    # the old Collisions library, folded in
        folders.append(("saved", user_dir() / FOLDERS["collision"]))
    for origin, folder in folders:
        for p in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            try:
                data = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            for r in (data.get("items", []) if isinstance(data, dict) and "items" in data
                      else [data]):
                if kind == "special" and "ranges" in r and "keywords" not in r:
                    r = _special.from_collision(r)
                if r.get("name") and r["name"] not in out:
                    out[r["name"]] = {**r, "origin": origin}
    return out


@lru_cache
def items(kind: str) -> dict[str, dict]:
    """The library of a kind (response, binning, multiplier, attenuator, special,
    distribution): built-in items, then yours, by name."""
    return _load(kind)


def responses() -> dict[str, dict]:
    """The response library (dose and damage functions), by name."""
    return items("response")


def binnings() -> dict[str, dict]:
    """The binning library (energy, time and cosine bins), by name."""
    return items("binning")


def multipliers() -> dict[str, dict]:
    """The multiplier library (FM reaction products), by name."""
    return items("multiplier")


def attenuators() -> dict[str, dict]:
    """The attenuator library (layers on an FM card), by name."""
    return items("attenuator")


def specials() -> dict[str, dict]:
    """Special-treatment configurations (FT keywords, collision bins among them), by name."""
    return items("special")


def fm_multipliers() -> dict[str, dict]:
    """The multipliers that go on FM (reaction products), by name."""
    return {k: v for k, v in multipliers().items() if not v.get("card")}


def bin_multipliers(card: str | None = None) -> dict[str, dict]:
    """The multipliers per bin (EM / TM / CM), by name; ``card``: of that card only."""
    return {k: v for k, v in multipliers().items()
            if v.get("card") and (card is None or v["card"] == card)}


_GENERATION = [0]


def clear_cache() -> None:
    """Read the libraries from disk again (after a save or delete)."""
    items.cache_clear()
    _GENERATION[0] += 1


def generation() -> int:
    """Changes whenever the libraries may have (what is drawn from them can be kept until
    it does)."""
    return _GENERATION[0]


# keep the old name used by tests / callers
responses.cache_clear = clear_cache          # type: ignore[attr-defined]


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_") or "item"


def check_name(name: str) -> str:
    """Names are written into the MCNP input as $ comments, so keep them ASCII."""
    name = (name or "").strip()
    if not name:
        raise ValueError("give it a name")
    bad = sorted({ch for ch in name if not (32 <= ord(ch) < 127)})
    if bad:
        raise ValueError("names go into the MCNP input, so use plain ASCII "
                         f"(not {' '.join(bad)}); e.g. 'gamma' for γ")
    if "$" in name or "&" in name:
        raise ValueError("names can't contain $ or &")
    return name


def _save(kind: str, body: dict) -> str:
    name = check_name(body.get("name"))
    existing = items(kind).get(name)
    if existing and existing["origin"] == "built-in":
        raise ValueError(f"'{name}' is a built-in {kind}; choose another name")
    folder = user_dir() / FOLDERS[kind]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{_slug(name)}.json").write_text(json.dumps({**body, "name": name}, indent=1))
    clear_cache()
    return name


def save_response(r: dict) -> str:
    """Save a response (energies, values, units …) to your library; returns its file's path."""
    validate(r["energy"], r["values"])
    body = {k: r[k] for k in ("name", "label", "source", "units", "particle", "energy", "values",
                              "interp", "family")
            if k in r}
    body["label"] = body.get("label") or body.get("name", "")
    return _save("response", body)


def save_binning(b: dict) -> str:
    """Save a binning (axis, bounds) to your library; returns its file's path."""
    validate_bounds(b["axis"], b["bounds"])
    return _save("binning", {k: b[k] for k in ("name", "axis", "bounds", "total", "source") if k in b})


def save_multiplier(m: dict) -> str:
    """Save a multiplier (checked for consistent units) to your library; returns its file's
    path. With ``card`` EM / TM / CM: a value per bin of a binning of that axis."""
    if m.get("card"):
        return _save("multiplier", check_bin_multiplier(m))
    from .tallies.tallycheck import multiplier_units  # avoid a cycle at import time
    multiplier_units(m)                                # raises on inconsistent sums
    return _save("multiplier", {k: m[k] for k in ("name", "particle", "constant", "reactions",
                                                  "op", "source") if k in m})


def check_bin_multiplier(m: dict) -> dict:
    """An EM / TM / CM item made whole: its binning's bounds copied in, one value per bin."""
    card = str(m.get("card") or "").upper()
    if card not in BIN_CARDS:
        raise ValueError("a multiplier per bin is EM, TM or CM")
    b = binnings().get(m.get("binning") or "")
    if not b:
        raise ValueError("pick the binning its values are for")
    if b["axis"] != BIN_CARDS[card]:
        raise ValueError(f"{card} goes with {BIN_CARDS[card]} bins; {m['binning']} is "
                         f"{b['axis']}")
    try:
        values = [float(v) for v in m.get("values") or []]
    except (TypeError, ValueError):
        raise ValueError("the multipliers must be numbers") from None
    if len(values) != len(b["bounds"]):
        raise ValueError(f"{len(values)} values for {len(b['bounds'])} bins")
    return {"name": m.get("name"), "card": card, "binning": m["binning"],
            "bounds": list(b["bounds"]), "values": values, "source": m.get("source", "GUI")}


def save_special(c: dict) -> str:
    """Save a special-treatment configuration (checked) to your library."""
    from .tallies import special as _special
    _special.validate(c)
    body = {"name": c.get("name"), "source": c.get("source", "GUI"),
            "keywords": [{"k": k, "params": " ".join(p)} for k, p in _special.keywords(c)]}
    if any(k == "INC" for k, _ in _special.keywords(c)):
        body["ranges"] = c["ranges"]
    elif str(c.get("fu") or "").strip():
        body["fu"] = " ".join(str(c["fu"]).split())
    return _save("special", body)


def save_attenuator(a: dict) -> str:
    """Save an attenuator (its layers checked) to your library; returns its file's path."""
    from .tallies.attenuators import validate as check  # (matdb imports this module)
    check(a)
    body = {"name": a.get("name"), "constant": float(a.get("constant", 1.0) or 1.0),
            "layers": [{"material": L["material"], "thickness": float(L["thickness"]),
                        "density": float(L["density"])} for L in a["layers"]],
            "source": a.get("source", "GUI")}
    return _save("attenuator", body)


def save_distribution(d: dict) -> str:
    """A source distribution's recipe (dists.py), checked by building it."""
    from .source import distributions as _dists
    _dists.build(d["recipe"])
    return _save("distribution", {"name": d.get("name"), "recipe": d["recipe"],
                                  "source": d.get("source", "GUI")})


def save_decay_source(d: dict) -> str:
    """A decay source from the Bateman tab: its spectra (``decay.components``), WGT or not,
    and notes on what it is; checked by writing its cards."""
    from .source import decay as _decay
    comps = d["decay"]["components"]
    if not comps:
        raise ValueError("the decay source emits nothing")
    _decay.component_cards(comps, range(1, _decay.n_for(comps) + 1))
    body = {"components": comps, "wgt": bool(d["decay"].get("wgt")),
            "note": [str(x) for x in d["decay"].get("note") or []],
            "total": float(sum(c["rate"] for c in comps))}
    return _save("distribution", {"name": d.get("name"), "decay": body,
                                  "source": d.get("source", "Bateman tab")})


def delete(kind: str, name: str) -> None:
    """Delete one of the user's own items (built-ins can't be)."""
    it = items(kind).get(name)
    if it is None:
        raise ValueError(f"no {kind} '{name}'")
    if it["origin"] != "saved":
        raise ValueError(f"'{name}' is built in")
    (user_dir() / FOLDERS[kind] / f"{_slug(name)}.json").unlink(missing_ok=True)
    if kind == "special":                         # (an item of the old Collisions library)
        (user_dir() / FOLDERS["collision"] / f"{_slug(name)}.json").unlink(missing_ok=True)
    clear_cache()


# ----------------------------------------------------------------- validation
def validate(energy, values) -> None:
    """Raise ValueError unless (energy, value) pairs make a response: two or more, positive
    increasing energies."""
    if len(energy) < 2 or len(energy) != len(values):
        raise ValueError("need at least two (energy, value) pairs of equal length")
    if any(e <= 0 for e in energy):
        raise ValueError("energies must be positive (MeV)")
    if any(b <= a for a, b in zip(energy, energy[1:])):
        raise ValueError("energies must be strictly increasing")


# ------------------------------------------------------------- ASTM E722
E722_REFERENCE = 95.0        # MeV·mb: silicon displacement kerma of 1-MeV neutrons (E722)


def astm_e722(text: str, edition: str = "E722-19", reference: float = E722_REFERENCE,
              energy_unit: str = "MeV") -> list[dict]:
    """The two E722 responses from the standard's silicon damage table, pasted from the
    user's copy of the standard (ASTM tables are copyrighted, so none ship with the suite,
    as in MCNP's own Appendix F.2): rows of ``energy  kerma`` (kerma in MeV·mb; extra
    columns, headers and footnotes ignored; ``energy_unit`` MeV | keV | eV).

    Returns [displacement kerma (MeV·mb), 1-MeV(Si) equivalent (kerma / reference)];
    F4 × the second = 1-MeV(Si) equivalent fluence (manual §5.9.8 DE/DF, ASTM E722)."""
    scale = {"MeV": 1.0, "keV": 1e-3, "eV": 1e-6}[energy_unit]
    rows = []
    for line in (text or "").splitlines():
        toks = [t for t in re.split(r"[,\s;]+", line.strip()) if t]
        nums = [float(t) for t in toks if NUMBER.match(t)]
        if len(nums) >= 2 and len(nums) == len(toks[:len(nums)]) and nums[0] > 0:
            rows.append((nums[0] * scale, nums[1]))
    rows.sort()
    dedup = []
    for e, v in rows:
        if dedup and e == dedup[-1][0]:
            continue
        dedup.append((e, v))
    if len(dedup) < 10:
        raise ValueError(f"found {len(dedup)} (energy, kerma) rows; paste the whole table "
                         "(energy and silicon displacement kerma per line)")
    energy = [e for e, _ in dedup]
    kerma = [v for _, v in dedup]
    validate(energy, kerma)
    if any(v < 0 for v in kerma):
        raise ValueError("negative kerma values")
    at1 = float(np.interp(1.0, energy, kerma)) if energy[0] <= 1.0 <= energy[-1] else None
    note = (f"; table value at 1 MeV ≈ {at1:.4g} MeV·mb (lin interpolation)" if at1 else "")
    src = f"ASTM {edition}, silicon displacement damage function (pasted from the user's copy)"
    # zero kerma below the displacement threshold: lin-lin keeps the zeros exact
    return [
        {"name": f"ASTM {edition} Si displacement kerma", "units": "MeV·mb", "particle": "n",
         "label": f"ASTM {edition} silicon displacement kerma (MeV·mb){note}",
         "source": src, "interp": ["lin", "lin"], "energy": energy, "values": kerma,
         "family": "damage"},
        {"name": f"ASTM {edition} 1-MeV(Si) equivalent", "units": "1", "particle": "n",
         "label": f"ASTM {edition} 1-MeV(Si) equivalent fluence: kerma / {reference:g} MeV·mb",
         "source": src + f"; divided by the {reference:g} MeV·mb reference",
         "interp": ["lin", "lin"], "energy": energy,
         "values": [float(f"{v / reference:.6g}") for v in kerma], "family": "damage"},
    ]


def bin_tokens(item: dict) -> list[str]:
    """Card entries for a binning. E and T cards add a total bin unless NT ends
    the card; a C card adds one only when T ends it (manual §5.9.3–5.9.5)."""
    toks = [f"{x:.6g}" for x in item["bounds"]]
    total = item.get("total", True)
    if item["axis"] == "cosine":
        return toks + (["T"] if total else [])
    return toks + ([] if total else ["NT"])


def validate_bounds(axis: str, bounds) -> None:
    """Raise ValueError unless ``bounds`` are increasing bin bounds for ``axis``."""
    if axis not in AXES:
        raise ValueError(f"unknown axis {axis}")
    if not bounds:
        raise ValueError("need at least one bound")
    if any(b <= a for a, b in zip(bounds, bounds[1:])):
        raise ValueError("bounds must be strictly increasing")
    if axis == "energy" and bounds[0] < 0:
        raise ValueError("energy bounds can't be negative (MeV)")   # 0 is the F8 zero bin
    if axis == "cosine" and (bounds[0] <= -1 or abs(bounds[-1] - 1.0) > 1e-12):
        raise ValueError("cosine bounds must lie in (−1, 1] and end at 1")


NUMBER = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")


def parse_numbers(text: str) -> list[float]:
    """The numbers in pasted text (separated by spaces, commas or semicolons; other words
    skipped)."""
    return [float(t) for t in re.split(r"[,\s;]+", text or "") if NUMBER.match(t)]


def parse_response(text: str, filename: str = "") -> dict:
    """JSON (this library's format), MCNP DE/DF cards, or two numeric columns
    (energy MeV, value; comma/space/tab separated, '#' or non-numeric lines skipped)."""
    stem = Path(filename).stem or "uploaded"
    s = text.strip()
    if s.startswith("{"):
        r = json.loads(s)
        validate(r["energy"], r["values"])
        return {"name": r.get("name", stem), "units": r.get("units", ""),
                "particle": r.get("particle", ""), "source": r.get("source", filename),
                "energy": r["energy"], "values": r["values"],
                "interp": r.get("interp", ["log", "log"])}

    cards: dict[str, list[float]] = {}
    interp = {"DE": "log", "DF": "log"}                 # manual §5.9.8 default: LOG
    current, amp = None, False
    for raw in s.splitlines():
        line = raw.split("$", 1)[0].rstrip()
        m = re.match(r"^\s{0,4}(DE|DF)(\d*)\s+(.*)$", line, re.I)
        if m:
            current = m.group(1).upper()
            cards[current] = []
            line = m.group(3)
        elif not (current and (amp or raw.startswith("     "))):
            current, amp = None, False
            continue
        amp = line.endswith("&")
        for t in line.rstrip("&").split():
            if t.lower() in ("lin", "log"):
                interp[current] = t.lower()
            elif NUMBER.match(t):
                cards[current].append(float(t))
    if "DE" in cards and "DF" in cards:
        validate(cards["DE"], cards["DF"])
        return {"name": stem, "units": "", "particle": "", "source": filename,
                "energy": cards["DE"], "values": cards["DF"],
                "interp": [interp["DE"], interp["DF"]]}

    E, V = [], []
    for raw in s.splitlines():
        toks = [t for t in re.split(r"[,\s;]+", raw.split("#", 1)[0].strip()) if t]
        if len(toks) >= 2 and NUMBER.match(toks[0]) and NUMBER.match(toks[1]):
            E.append(float(toks[0]))
            V.append(float(toks[1]))
    validate(E, V)
    return {"name": stem, "units": "", "particle": "", "source": filename, "energy": E, "values": V}
