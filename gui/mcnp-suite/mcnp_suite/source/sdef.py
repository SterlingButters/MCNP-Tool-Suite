"""The general source of a deck, read as MCNP reads it (manual §5.8.1–5.8.6).

    read(text) -> Source        SDEF variables, SI / SP / SB / DS distributions, MODE, RAND

A variable on the SDEF card is one of (§5.8.1)

    Spec("value", value)                     ERG=2.5, POS=0 0 6, CEL=(1 < 10[0 0 0] < 11)
    Spec("dist", dist=n)                     ERG=D1
    Spec("dep", dist=n, on="CEL")            POS=FCEL=D2  (DS n holds the dependence)
    Spec("embedded", chain=[11, 12, 13])     TME=(D11 < D12 < D13): 11 repeats inside 12 ...

A distribution n is SI n / SP n / SB n, or DS n for a dependent variable. Its entries are
kept as text here and typed by the sampler, which knows the variable they serve: cell
numbers and repeated-structure paths for CEL, triples for POS / VEC / AXS, particle
designators for PAR, numbers otherwise. MCNP's shorthand (nR, nI, nILOG, xM, nJ) is
expanded on numeric entries. Special defaults the manual gives are applied by
``Source.resolved`` (§5.8.3.1: SI only for RAD / EXT -> SP -21; SP -21 / -31 only for
DIR / EXT -> SI 0 1 / -1 1; a single SI entry for RAD / EXT -> 0 x / -x x; SB f without
SP -> SP f with its defaults).

Errors MCNP would stop on are listed in ``Source.errors``; what the suite can't sample
itself (cosmic and background sources, beams, mesh volume sources, decay particles, ...)
in ``Source.unsupported``. Nothing here needs the geometry.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ..deck import syntax
from ..deck.cardio import expand

VARS = ("CEL", "SUR", "ERG", "TME", "DIR", "VEC", "NRM", "POS", "RAD", "EXT", "AXS", "X",
        "Y", "Z", "CCC", "ARA", "WGT", "TR", "EFF", "PAR", "DAT", "LOC", "BEM", "BAP")
VECTOR = {"POS", "VEC", "AXS"}
POSITION = ("POS", "RAD", "EXT", "AXS", "X", "Y", "Z")       # resampled on rejection
EXPLICIT_ONLY = {"WGT", "EFF", "ARA", "NRM", "DAT", "LOC", "BEM", "BAP"}
DEFAULTS = {"SUR": 0.0, "ERG": 14.0, "TME": 0.0, "NRM": 1.0, "POS": (0.0, 0.0, 0.0),
            "RAD": 0.0, "EXT": 0.0, "X": 0.0, "Y": 0.0, "Z": 0.0, "WGT": 1.0, "EFF": 0.01}
# built-in functions (Table 5.15): default parameters and the variables they serve
BUILTIN = {-2: ((1.2895,), {"ERG"}), -3: ((0.965, 2.29), {"ERG"}),
           -4: ((-0.01, -1.0), {"ERG"}), -5: ((1.2895,), {"ERG"}),
           -6: ((-0.01, -1.0), {"ERG"}), -7: ((1.0,), {"TME"}),
           -21: ((None,), {"DIR", "RAD", "EXT"}), -31: ((0.0,), {"DIR", "EXT"}),
           -41: ((None, 0.0), {"TME", "X", "Y", "Z"})}
_TOKEN = re.compile(r"\(|\)|<|\[|\]|=|[^\s=()<\[\]]+")
_DIST = re.compile(r"^[dD](\d+)$")
_NUMBER = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")


@dataclass
class Spec:
    kind: str                              # "value" | "dist" | "dep" | "embedded"
    value: object = None
    dist: Optional[int] = None
    on: Optional[str] = None
    chain: Tuple[int, ...] = ()


@dataclass
class Dist:
    n: int
    si_opt: str = ""                       # "H" "L" "A" "S" ("" = no SI card)
    si: List[str] = field(default_factory=list)
    sp_opt: str = ""                       # "" "D" "C" "V" "W"
    sp: Optional[List[float]] = None
    sp_fn: Optional[Tuple[int, List[float]]] = None
    sb_opt: str = ""
    sb: Optional[List[float]] = None
    sb_fn: Optional[Tuple[int, List[float]]] = None
    ds_opt: str = ""                       # "" (no DS) "H" "L" "S" "T" "Q"
    ds: List[str] = field(default_factory=list)
    has_si: bool = False
    has_ds: bool = False


@dataclass
class Source:
    vars: Dict[str, Spec]
    dists: Dict[int, Dist]
    mode: List[str]
    rand: Dict[str, str]
    serves: Dict[int, str] = field(default_factory=dict)    # distribution -> variable
    errors: List[str] = field(default_factory=list)
    unsupported: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    kcode: bool = False
    present: bool = False                  # an SDEF card is in the deck

    # -- what kind of source this is ------------------------------------------------
    def has(self, var: str) -> bool:
        return var in self.vars

    @property
    def surface(self) -> bool:
        s = self.vars.get("SUR")
        return s is not None and not (s.kind == "value" and float(s.value or 0) == 0)

    @property
    def scheme(self) -> str:
        """The volume (or degenerate) distribution of position (§5.8.1.1): "cartesian"
        when X, Y or Z is given, "cylinder" when AXS is (and the source isn't on a
        sphere, where AXS / EXT place it in polar angle), else "sphere"."""
        if any(self.has(v) for v in ("X", "Y", "Z")):
            return "cartesian"
        if self.has("AXS"):
            return "cylinder"
        return "sphere"

    def particle_default(self) -> str:
        """PAR's default: the lowest particle number on the MODE card, else N."""
        from ..deck.cardspec import PARTICLES
        order = {sym: num for num, _n, sym, *_ in PARTICLES}
        mode = [m.lower() for m in self.mode if m.lower() in order]
        return min(mode, key=lambda s: order[s]) if mode else "n"


def fortran_float(tok: str) -> float:
    """A number as MCNP reads it (Fortran's 1.5-3 = 1.5e-3 too)."""
    t = tok.strip()
    if re.match(r"^[-+]?(\d+\.?\d*|\.\d+)[-+]\d+$", t):      # Fortran 1.5-3
        t = re.sub(r"(\d)([-+]\d+)$", r"\1e\2", t)
    return float(t)


def _is_number(tok: str) -> bool:
    try:
        fortran_float(tok)
        return True
    except ValueError:
        return False


def read_numbers(tokens: List[str], what: str, errors: List[str]) -> List[float]:
    """The numbers of a card's entries (nR / nI / nM / nJ expanded; J skipped); what can't be
    read goes to ``errors``."""
    out = []
    for t in expand(list(tokens)):
        if t.upper() == "J":
            continue
        try:
            out.append(fortran_float(t))
        except ValueError:
            errors.append(f"{what}: '{t}' is not a number")
    return out


# ============================================================================ SDEF card
def _tokens(raw: List[str]) -> List[str]:
    return _TOKEN.findall(" ".join(raw))


def parse_path(toks: List[str], i: int) -> Tuple[list, int]:
    """A repeated-structure path ``( c < c c[...] < 0 < c )`` starting at toks[i] == "(".
    Returns ([level, ...] innermost first, each [(cell, index), ...], next i); index is
    None | ("n", k) | ("ijk", (i, j, k)) | ("range", ((i1, i2), (j1, j2), (k1, k2))) |
    ("u", m)."""
    assert toks[i] == "("
    i += 1
    levels, cur = [], []
    while i < len(toks) and toks[i] != ")":
        t = toks[i]
        if t == "<":
            levels.append(cur)
            cur = []
            i += 1
            continue
        if t == "(":
            raise ValueError("a source path can't hold inner parentheses")
        cell = int(fortran_float(t))
        i += 1
        idx = None
        if i < len(toks) and toks[i] == "[":
            j = toks.index("]", i)
            idx = _lattice_index(toks[i + 1:j])
            i = j + 1
        cur.append((cell, idx))
    if i >= len(toks):
        raise ValueError("a source path is missing its closing parenthesis")
    levels.append(cur)
    if any(not lv for lv in levels):
        raise ValueError("a level of the source path is empty")
    return levels, i + 1


def _lattice_index(toks: List[str]):
    s = " ".join(toks)
    m = re.match(r"^\s*u\s*=\s*(\d+)\s*$", s, re.I)
    if m:
        return ("u", int(m.group(1)))
    if ":" in s or len(toks) not in (1, 3):
        parts = s.split()
        if len(parts) != 3:
            raise ValueError(f"lattice index [{s}]: expected i j k, ranges i1:i2 j1:j2 k1:k2, "
                             "one element number or U=m")
        rng = []
        for p in parts:
            a, _, b = p.partition(":")
            rng.append((int(a), int(b) if b else int(a)))
        return ("range", tuple(rng))
    if len(toks) == 1:
        return ("n", int(toks[0]))
    return ("ijk", tuple(int(t) for t in toks))


def _sdef(raw: List[str], src: Source) -> None:
    toks = _tokens(raw)
    i = 0
    while i < len(toks):
        kw = toks[i].upper()
        if kw not in VARS:
            src.errors.append(f"SDEF: '{toks[i]}' is not an SDEF keyword")
            i += 1
            continue
        i += 1
        if i < len(toks) and toks[i] == "=":
            i += 1
        if i >= len(toks):
            src.errors.append(f"SDEF {kw}: no value")
            break
        t = toks[i]
        try:
            # dependent: FVAR[=]Dn
            m = re.match(r"^[fF]([A-Za-z]+)$", t)
            if m and m.group(1).upper() in VARS and kw not in EXPLICIT_ONLY:
                on = m.group(1).upper()
                i += 1
                if i < len(toks) and toks[i] == "=":
                    i += 1
                d = _DIST.match(toks[i]) if i < len(toks) else None
                if not d:
                    raise ValueError(f"F{on} must be followed by a distribution Dn")
                src.vars[kw] = Spec("dep", dist=int(d.group(1)), on=on)
                i += 1
                continue
            # embedded: (Dn < Dm < ...) or Dn < Dm
            j = i + 1 if t == "(" else i
            if _DIST.match(toks[j] if j < len(toks) else "") and j + 1 < len(toks) and \
                    toks[j + 1] == "<":
                chain, j2 = [], j
                while j2 < len(toks):
                    d = _DIST.match(toks[j2])
                    if not d:
                        break
                    chain.append(int(d.group(1)))
                    if j2 + 1 < len(toks) and toks[j2 + 1] == "<":
                        j2 += 2
                    else:
                        j2 += 1
                        break
                if t == "(":
                    if j2 >= len(toks) or toks[j2] != ")":
                        raise ValueError("embedded distribution: missing ')'")
                    j2 += 1
                src.vars[kw] = Spec("embedded", chain=tuple(chain))
                i = j2
                continue
            d = _DIST.match(t)
            if d and kw not in EXPLICIT_ONLY:
                src.vars[kw] = Spec("dist", dist=int(d.group(1)))
                i += 1
                continue
            if kw == "CEL" and t == "(":
                path, i = parse_path(toks, i)
                src.vars[kw] = Spec("value", value=("path", path))
                continue
            if kw in VECTOR or kw in ("DAT", "LOC", "BEM", "BAP"):
                if kw == "POS" and t.upper() == "VOLUMER":
                    src.vars[kw] = Spec("value", value="VOLUMER")
                    i += 1
                    continue
                vals = []
                while i < len(toks) and toks[i].upper() not in VARS and _is_number(toks[i]):
                    vals.append(fortran_float(toks[i]))
                    i += 1
                want = 3
                if len(vals) != want:
                    raise ValueError(f"needs {want} numbers, got {len(vals)}")
                src.vars[kw] = Spec("value", value=tuple(vals))
                continue
            if kw == "PAR":
                src.vars[kw] = Spec("value", value=t)
                i += 1
                continue
            src.vars[kw] = Spec("value", value=fortran_float(t))
            i += 1
        except (ValueError, IndexError) as e:
            src.errors.append(f"SDEF {kw}: {e}")
            while i < len(toks) and toks[i].upper() not in VARS:
                i += 1


# ============================================================================ SI SP SB DS
def _si(n: int, raw: List[str], d: Dist, errors: List[str]) -> None:
    toks = _tokens(raw)
    opt = "H"
    if toks and toks[0].upper() in ("H", "L", "A", "S"):
        opt, toks = toks[0].upper(), toks[1:]
    d.si_opt, d.has_si = opt, True
    if opt in ("H", "A"):
        d.si = [f"{v!r}" for v in read_numbers(toks, f"SI{n}", errors)]
    elif opt == "S":
        d.si = _s_entries(toks, f"SI{n}", errors)
    else:                                   # L: kept as tokens (paths grouped later)
        d.si = toks


def _s_entries(toks: List[str], what: str, errors: List[str]) -> List[str]:
    """Distribution numbers of an S list; an embedded group (D11 < D12) is one entry,
    written "11<12"."""
    out, i = [], 0
    toks = [t for t in toks if t not in ("(", ")")]
    while i < len(toks):
        t = toks[i]
        m = re.match(r"^[dD]?(\d+)$", t)
        if not m:
            errors.append(f"{what}: '{t}' is not a distribution number")
            i += 1
            continue
        group = [m.group(1)]
        while i + 2 < len(toks) and toks[i + 1] == "<":
            mm = re.match(r"^[dD]?(\d+)$", toks[i + 2])
            if not mm:
                break
            group.append(mm.group(1))
            i += 2
        out.append("<".join(group))
        i += 1
    return out


def _probs(n: int, card: str, raw: List[str], errors: List[str]):
    """(option, values or None, built-in (f, params) or None) of an SP / SB card."""
    toks = list(raw)
    opt = ""
    if toks and toks[0].upper() in ("D", "C", "V", "W"):
        opt, toks = toks[0].upper(), toks[1:]
    if toks and not opt and _is_number(toks[0]) and fortran_float(toks[0]) < 0 and \
            int(fortran_float(toks[0])) in BUILTIN and float(fortran_float(toks[0])).is_integer():
        f = int(fortran_float(toks[0]))
        params = read_numbers(toks[1:], f"{card}{n}", errors)
        return "", None, (f, params)
    return opt, read_numbers(toks, f"{card}{n}", errors), None


def _ds(n: int, raw: List[str], d: Dist) -> None:
    toks = _tokens(raw)
    opt = "H"
    if toks and toks[0].upper() in ("H", "L", "S", "T", "Q"):
        opt, toks = toks[0].upper(), toks[1:]
    d.ds_opt, d.has_ds = opt, True
    d.ds = toks


# ============================================================================ read
def read(text: str) -> Source:
    """The deck's general source. An absent SDEF card gives MCNP's default source (a
    14 MeV isotropic point at the origin) with ``present`` False."""
    src = Source(vars={}, dists={}, mode=["n"], rand={})
    b = syntax.blocks(text or "")
    if b.data is None:
        src.errors.append("the deck has no data block")
        return src
    for c in syntax.cards(b.lines, *b.data):
        name = c.name
        if name == "SDEF":
            if src.present:
                src.errors.append("more than one SDEF card")
                continue
            src.present = True
            _sdef(c.tokens, src)
        elif name in ("SI", "SP", "SB", "DS") and c.number is not None:
            n = c.number
            if not 1 <= n <= 999:
                src.errors.append(f"{name}{n}: distribution numbers are 1–999")
                continue
            d = src.dists.setdefault(n, Dist(n))
            if name == "SI":
                _si(n, c.tokens, d, src.errors)
            elif name == "DS":
                _ds(n, c.tokens, d)
            else:
                opt, vals, fn = _probs(n, name, c.tokens, src.errors)
                if name == "SP":
                    d.sp_opt, d.sp, d.sp_fn = opt, vals, fn
                else:
                    d.sb_opt, d.sb, d.sb_fn = opt, vals, fn
        elif name == "MODE":
            src.mode = [t.lower() for t in c.tokens] or ["n"]
        elif name == "RAND":
            toks = _tokens(c.tokens)
            k = 0
            while k < len(toks):
                if k + 2 < len(toks) and toks[k + 1] == "=":
                    src.rand[toks[k].upper()] = toks[k + 2]
                    k += 3
                elif k + 1 < len(toks):
                    src.rand[toks[k].upper()] = toks[k + 1]
                    k += 2
                else:
                    k += 1
        elif name in ("KCODE",):
            src.kcode = True
    _link(src)
    _resolve(src)
    _check(src)
    return src


def _sub_dists(d: Dist) -> List[int]:
    """Distribution numbers a distribution points at (S lists, DS S / Q, embedded)."""
    out = []
    if d.si_opt == "S":
        for e in d.si:
            out += [int(x) for x in e.split("<")]
    if d.ds_opt == "S":
        out += [int(re.sub(r"^[dD]", "", t)) for t in d.ds if re.match(r"^[dD]?\d+$", t)]
    if d.ds_opt == "Q":
        out += [int(re.sub(r"^[dD]", "", t)) for t in d.ds[1::2]
                if re.match(r"^[dD]?\d+$", t)]
    return [x for x in out if x != 0]


def _link(src: Source) -> None:
    """Which variable each distribution serves; a distribution serves one variable."""
    for var, s in src.vars.items():
        roots = list(s.chain) if s.kind == "embedded" else ([s.dist] if s.dist else [])
        todo = list(roots)
        while todo:
            n = todo.pop()
            if n in src.serves and src.serves[n] != var:
                src.errors.append(f"distribution {n} is used for both {src.serves[n]} and {var} "
                                  "(a distribution may serve only one source variable)")
                continue
            if n in src.serves:
                continue
            src.serves[n] = var
            d = src.dists.get(n)
            if d is None:
                src.errors.append(f"{var}: distribution {n} has no SI, SP or DS card")
                continue
            todo += _sub_dists(d)
    for n in src.dists:
        if n not in src.serves:
            src.notes.append(f"distribution {n} is not used by the SDEF card")


def _resolve(src: Source) -> None:
    """The defaults of §5.8.3.1 for built-in functions, in place."""
    for n, d in src.dists.items():
        var = src.serves.get(n)
        if var is None or d.has_ds:
            continue
        if d.sb_fn and not d.sp_fn and d.sp is None:              # SB f, no SP: SP f
            d.sp_fn = (d.sb_fn[0], [])
        if var in ("RAD", "EXT") and d.has_si and d.sp is None and d.sp_fn is None and \
                d.si_opt in ("H", ""):
            d.sp_fn = (-21, [])                                   # SI only: SP -21
        if d.sp_fn and d.sp_fn[0] in (-21, -31) and var in ("DIR", "EXT") and not d.has_si:
            d.si_opt, d.has_si = "H", True                        # SP -21 / -31 only
            d.si = ["0.0", "1.0"] if (d.sp_fn[0] == -21 and var == "DIR") else ["-1.0", "1.0"]
        if d.sp_fn and d.sp_fn[0] == -21 and d.has_si and len(d.si) == 1:
            x = float(d.si[0])                                    # SI x with SP -21
            d.si = ["0.0", repr(x)] if var == "RAD" else [repr(-x), repr(x)]
            d.si_opt = "H"
        if d.sp_fn and d.sp_fn[0] == -31 and d.has_si and len(d.si) == 1 and var == "EXT":
            x = float(d.si[0])
            d.si, d.si_opt = [repr(-x), repr(x)], "H"
        for fn_attr in ("sp_fn", "sb_fn"):                        # parameter defaults
            fn = getattr(d, fn_attr)
            if not fn:
                continue
            f, params = fn
            defaults = list(BUILTIN[f][0])
            if f == -21 and defaults[0] is None:
                defaults[0] = (1.0 if var == "DIR" else 0.0 if var == "EXT" else
                               1.0 if (src.has("AXS") or src.surface) else 2.0)
            full = list(params) + defaults[len(params):]
            if any(p is None for p in full):
                src.errors.append(f"{'SP' if fn_attr == 'sp_fn' else 'SB'}{n} {f}: "
                                  "parameter a has no default; give it")
                full = [1.0 if p is None else p for p in full]
            setattr(d, fn_attr, (f, full))


def _check(src: Source) -> None:
    from ..deck.cardspec import PARTICLES
    if src.kcode and not src.present:
        src.unsupported.append("a KCODE problem starts from fission sites (KSRC / SRCTP), "
                               "not from an SDEF source")
    for n, d in src.dists.items():
        var = src.serves.get(n)
        if var is None:
            continue
        if d.has_ds and (d.has_si or d.sp is not None or d.sp_fn):
            src.errors.append(f"distribution {n}: a DS card can't have SI, SP or SB cards")
        if d.has_ds:
            continue
        for fn in (d.sp_fn, d.sb_fn):
            if fn and var not in BUILTIN[fn[0]][1]:
                src.errors.append(f"SP{n} {fn[0]}: that function is not for {var} "
                                  f"(Table 5.15)")
        if d.sb_fn and d.sb_fn[0] not in (-21, -31):
            src.errors.append(f"SB{n} {d.sb_fn[0]}: only -21 and -31 can bias")
        if d.sb_fn and d.sp_fn and d.sb_fn[0] != d.sp_fn[0]:
            src.errors.append(f"SB{n}: a function on SB needs the same function on SP")
        if d.sb_fn and d.sp is not None:
            src.errors.append(f"SB{n}: a table on SI / SP can't be biased by a function")
        if not d.has_si and not d.sp_fn:
            src.errors.append(f"distribution {n} ({var}): no SI card")
        if d.has_si and d.sp is None and not d.sp_fn and d.si_opt != "S" and \
                var not in ("RAD", "EXT"):
            src.errors.append(f"distribution {n} ({var}): no SP card")
        if d.si_opt == "H" and d.sp is not None and d.sp_opt in ("", "D") and d.sp and \
                d.sp[0] != 0:
            src.errors.append(f"SP{n}: the first entry of a histogram must be 0")
        if d.si_opt in ("H", "A"):
            v = [float(x) for x in d.si]
            if any(b < a for a, b in zip(v, v[1:])):
                src.errors.append(f"SI{n}: entries must not decrease")
        if d.sp_opt == "V" and var != "CEL":
            src.errors.append(f"SP{n} V: only for a distribution of cells")
        if d.sp_opt == "W" and var != "PAR":
            src.errors.append(f"SP{n} W: only for a distribution of particles")
    par = src.vars.get("PAR")
    known = {sym for _n, _name, sym, *_ in PARTICLES}
    if par is not None and par.kind == "value":
        p = str(par.value).lstrip("-").upper()
        special = {"SF": "spontaneous fission", "SN": "decay neutrons", "SP": "decay photons",
                   "SB": "decay betas", "ST": "decay positrons", "SA": "decay alphas",
                   "SD": "all decay particles", "CR": "cosmic rays", "CH": "cosmic protons",
                   "CA": "cosmic alphas", "BG": "background", "BN": "background neutrons",
                   "BP": "background photons"}
        if p in special:
            src.unsupported.append(f"PAR={par.value} ({special[p]}): MCNP samples the "
                                   "particles and energies from its own data; the suite "
                                   "draws the positions and directions only")
        elif not (p.lower() in known or p.isdigit() or re.match(r"^[A-Z][a-z]?-?\d+", str(
                par.value).lstrip("-")) or re.match(r"^C\d+$", p)):
            src.errors.append(f"PAR={par.value}: not a particle designator (Table 4.3)")
    if src.has("BEM") or src.has("BAP"):
        src.unsupported.append("beam emittance and aperture (BEM / BAP, §10.3.2) are not "
                               "sampled by the suite")
    pos = src.vars.get("POS")
    if pos is not None and pos.kind == "value" and pos.value == "VOLUMER":
        src.unsupported.append("POS=VOLUMER (unstructured-mesh volume source) is not "
                               "sampled by the suite")
    if src.has("SUR") and src.has("CEL"):
        src.notes.append("CEL rejection is not used for a surface source (§5.8.1.2)")
    gen = src.rand.get("GEN")
    if gen is not None and gen not in [str(k) for k in range(1, 9)]:
        src.errors.append(f"RAND GEN={gen}: generators are 1–8")
