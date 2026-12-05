"""The arbitrary source's sampler: particles from variables you define.

Every variable is one of

* **independent**: sampled, from
    - *discrete values* with probabilities (one value: a constant), or
    - a *PDF*: an equation p(v) between two limits, divided by its integral over them. The
      X
      the same for every particle — a limit can't be a variable that takes a range of
      values); inside p they are the names v_{min} and v_{max} (only in v's own PDF). p may
      use other variables too (then v is drawn from p given them, per particle);
* **dependent**: an equation of other variables (x = R cos ν cos ς, u = −x / R …);
* **from a joint table**: an array in a .npz file (with each axis' values) over several
  variables, one per axis
  (``source.joint``: each axis a histogram, a pdf or discrete values), sampled together by
  the Rosenblatt transformation. A table is a row of its own (kind "joint"); naming an axis
  after one of the nine below makes the table define it (its own row is then not used).

Variables may use one another in any order, with no loop. Nine are the particle and are
always there: x y z (cm), u v w (direction cosines), E (MeV), t (shakes) and wgt (the
weight, written \\text{wgt} in an equation). Directions are normalised to unit length (the
report says by how much when it mattered).

Sampling is by inverse transform only: each sampled variable takes one uniform number per
particle (its column of an (n, d) table from ``rng``), so a quasi-random generator (Sobol')
works across the variables. A PDF that uses no other variable is tabulated once on
8193 points (log-spaced when its limits span more than three decades) and its piecewise-
linear CDF inverted exactly; one that does is tabulated per particle on 257 points.

    sample(model, n, particle, rng, seed, rng_fn, deck_text, strength, importance, folder)
    order(model) -> [names]         DEFAULTS         an isotropic 1 MeV point source
    table_axes(row, folder) -> (array, [Axis])      a joint table's row read
    VarError(key, message)          what is wrong, and with which variable
Expressions are the equation editor's LaTeX, read by ``equations``.
"""
from __future__ import annotations

import os
import time as _time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

import numpy as np

from . import arbitrary as A
from . import equations as Q
from . import joint as JT
from . import rng as R

REQUIRED = ("x", "y", "z", "u", "v", "w", "E", "t", "wgt")
LATEX = {"wgt": r"\text{wgt}"}            # a required name as an equation writes it
UNITS = {"x": "cm", "y": "cm", "z": "cm", "u": "", "v": "", "w": "", "E": "MeV",
         "t": "shakes", "wgt": ""}
WHAT = {"x": "position x", "y": "position y", "z": "position z",
        "u": "direction cosine along x", "v": "direction cosine along y",
        "w": "direction cosine along z", "E": "energy", "t": "time", "wgt": "weight"}
GRID = 8193                 # an independent PDF's table
GRID_DEP = 257              # a PDF per particle
POOL = 10                   # importance biasing: a pool this many times larger …
POOL_MAX = 5_000_000        # … up to this many particles
GREEK = {"alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε",
         "varepsilon": "ε", "zeta": "ζ", "eta": "η", "theta": "θ", "vartheta": "ϑ",
         "iota": "ι", "kappa": "κ", "varkappa": "ϰ", "lambda": "λ", "mu": "μ", "nu": "ν",
         "xi": "ξ", "omicron": "ο", "pi": "π", "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ",
         "sigma": "σ", "varsigma": "ς", "tau": "τ", "upsilon": "υ", "phi": "φ",
         "varphi": "ϕ", "chi": "χ", "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ",
         "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ",
         "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω", "ell": "ℓ"}


def _row(name, kind="independent", dist="discrete", values=("0",), pdf="1", lo="0", hi="1",
         expr="0", fixed=False):
    return {"name": LATEX.get(name, name), "fixed": fixed, "kind": kind, "dist": dist,
            "rows": [{"value": v, "p": "1"} for v in values], "pdf": pdf, "lo": lo,
            "hi": hi, "expr": expr}


# an isotropic 1 MeV point source at the origin: w uniform on −1 … 1, φ uniform on 0 … 2π
DEFAULTS = [
    _row("x", fixed=True), _row("y", fixed=True), _row("z", fixed=True),
    _row("u", "dependent", expr=r"\sqrt{1-w^{2}}\cos\left(\phi\right)", fixed=True),
    _row("v", "dependent", expr=r"\sqrt{1-w^{2}}\sin\left(\phi\right)", fixed=True),
    _row("w", dist="pdf", pdf="1", lo="-1", hi="1", fixed=True),
    _row("E", values=("1",), fixed=True), _row("t", fixed=True),
    _row("wgt", values=("1",), fixed=True),
    _row(r"\phi", dist="pdf", pdf="1", lo="0", hi=r"2\pi"),
]


class VarError(ValueError):
    """A problem with one variable (``key``: the model row's key, else its name)."""

    def __init__(self, key, message):
        super().__init__(message)
        self.key = key


def pretty(name: str) -> str:
    """ν for nu, ς_min for varsigma_min, wgt for wgt."""
    head, _, sub = name.partition("_")
    head = GREEK.get(head, head)
    return head + (f"_{sub}" if sub else "")


@dataclass
class Var:
    key: object
    name: str
    kind: str                                  # "independent" | "dependent"
    dist: str = "discrete"                     # independent: "discrete" | "pdf"
    values: Optional[np.ndarray] = None
    probs: Optional[np.ndarray] = None
    pdf: Optional[Q.Eq] = None
    lo: Optional[Q.Eq] = None
    hi: Optional[Q.Eq] = None
    expr: Optional[Q.Eq] = None
    uses: Set[str] = field(default_factory=set)
    table: Optional[JT.Joint] = None           # "joint": the table it is an axis of
    bound_uses: Set[str] = field(default_factory=set)  # other variables' B_min / B_max

    @property
    def joint(self) -> bool:
        return self.kind == "joint"

    @property
    def label(self) -> str:
        return pretty(self.name)

    @property
    def lim(self):
        return f"{self.name}_min", f"{self.name}_max"

    @property
    def random(self) -> bool:
        """Takes a uniform number (a PDF, an axis of a joint table, or more than one
        discrete value)."""
        return self.joint or (self.kind == "independent" and
                              (self.dist == "pdf" or len(self.values) > 1))


def name_of(latex: str) -> str:
    """The one name an equation-editor box holds (R, \\nu, E_0, \\text{wgt})."""
    try:
        eq = Q.parse(latex or "")
    except Q.EquationError as e:
        raise ValueError(f"the name: {e}") from None
    if eq.tree[0] != "var":
        raise ValueError("a name is one letter (with a subscript), a Greek letter or "
                         "\\text{…}")
    return eq.tree[1]


def _eq(latex, key, what):
    try:
        return Q.parse(str(latex if latex is not None else ""))
    except Q.EquationError as e:
        raise VarError(key, f"{what}: {e}") from None


def _number(s, key, what):
    try:
        v = float(str(s).strip())
    except (TypeError, ValueError):
        raise VarError(key, f"{what}: '{s}' is not a number") from None
    if not np.isfinite(v):
        raise VarError(key, f"{what}: not finite")
    return v


def axis_names(row) -> List[Optional[str]]:
    """A joint table row's variable per axis as the card holds them (None: integrated
    out), without reading the file."""
    out, i = [], 0
    while f"a{i}.kind" in row:
        latex = str(row.get(f"a{i}.name") or "").strip()
        try:
            out.append(name_of(latex) if latex else None)
        except ValueError:
            out.append(None)
        i += 1
    return out


def table_axes(row, folder: Optional[str] = None):
    """A joint table's row read: (the array, its axes). The file's path is relative to the
    deck's folder, or absolute; each axis' values come from the file."""
    key = row.get("key")
    path = str(row.get("file") or "").strip()
    if not path:
        raise VarError(key, "the joint table: give its .npz file")
    full = os.path.expanduser(path)
    if not os.path.isabs(full) and folder:
        full = os.path.join(folder, full)
    try:
        A, coords = JT.load(full)
    except ValueError as e:
        raise VarError(key, f"the joint table: {e}") from None
    axes = []
    for i, (n, c) in enumerate(zip(A.shape, coords)):
        kind = row.get(f"a{i}.kind") or JT.default_kind(n, c)
        latex = str(row.get(f"a{i}.name") or "").strip()
        try:
            name = name_of(latex) if latex else None
        except ValueError as e:
            raise VarError(key, f"axis {i}: {e}") from None
        why = JT.fits(kind, n, c)
        if why:
            raise VarError(key, f"{pretty(name) if name else f'axis {i}'} (axis{i}): {why}")
        axes.append(JT.Axis(name, kind, c))
    return A, axes


def parse(model, folder: Optional[str] = None) -> List[Var]:
    """The model's rows as variables (checked one by one, then together)."""
    out: List[Var] = []
    seen: Dict[str, object] = {}
    claimed: Dict[str, object] = {}              # required names a joint table defines
    for r in model or []:
        if r.get("kind") == "joint":
            for nm in axis_names(r):
                if nm in REQUIRED:
                    claimed[nm] = r.get("key")
    for k, r in enumerate(model or []):
        key = r.get("key", k)
        if r.get("kind") == "joint":
            A, axes = table_axes(r, folder)
            try:
                jt = JT.Joint(A, axes, density=r.get("hist") == "density")
            except ValueError as e:
                raise VarError(key, f"the joint table: {e}") from None
            for nm in jt.names:
                if nm in seen:
                    raise VarError(key, f"{pretty(nm)} is defined twice (the joint table "
                                        "and another card)")
                seen[nm] = key
                out.append(Var(key, nm, "joint", dist="joint", table=jt))
            continue
        try:
            name = name_of(r.get("name"))
        except ValueError as e:
            raise VarError(key, str(e)) from None
        if name in claimed:                      # a joint table defines it
            continue
        if name in seen:
            raise VarError(key, f"{pretty(name)} is defined twice")
        seen[name] = key
        kind = r.get("kind") or "independent"
        v = Var(key, name, kind)
        if kind == "dependent":
            v.expr = _eq(r.get("expr"), key, f"{pretty(name)} =")
            v.uses = set(v.expr.names)
        elif kind == "independent":
            v.dist = r.get("dist") or "discrete"
            if v.dist == "discrete":
                rows = [x for x in r.get("rows") or []
                        if str(x.get("value") if x.get("value") is not None else "").strip()]
                if not rows:
                    raise VarError(key, f"{pretty(name)}: give at least one value")
                v.values = np.array([_number(x.get("value"), key, f"{pretty(name)} value")
                                     for x in rows])
                v.probs = np.array([_number(x.get("p") if x.get("p") not in (None, "")
                                            else 1, key, f"{pretty(name)} probability")
                                    for x in rows])
                if (v.probs < 0).any() or not v.probs.sum() > 0:
                    raise VarError(key, f"{pretty(name)}: probabilities ≥ 0, not all 0")
            elif v.dist == "pdf":
                v.pdf = _eq(r.get("pdf"), key, f"PDF of {pretty(name)}")
                v.lo = _eq(r.get("lo"), key, f"{pretty(name)} from")
                v.hi = _eq(r.get("hi"), key, f"{pretty(name)} to")
                own = {name, *v.lim}
                bad = (v.lo.names | v.hi.names) & own
                if bad:
                    raise VarError(key, f"{pretty(name)}'s limits can't use "
                                        f"{', '.join(pretty(b) for b in sorted(bad))}")
                plain = sorted(x for x in v.lo.names | v.hi.names
                               if not x.endswith(("_min", "_max")))
                if plain:
                    b0 = pretty(plain[0])
                    raise VarError(key, f"{pretty(name)}'s limits can't use {b0}: it takes a "
                                        f"range of values; use its limits ({b0}_min, "
                                        f"{b0}_max) or a number")
                v.bound_uses = v.lo.names | v.hi.names
                v.uses = v.pdf.names - own
            else:
                raise VarError(key, f"{pretty(name)}: discrete values or a PDF")
        else:
            raise VarError(key, f"{pretty(name)}: independent or dependent")
        out.append(v)
    names = {v.name for v in out}
    for v in out:
        unknown = v.uses - names
        if unknown:
            u = sorted(unknown)[0]
            base = u.rsplit("_", 1)[0]
            hint = (f" ({pretty(u)} is only for {pretty(base)}'s own PDF)"
                    if u.endswith(("_min", "_max")) and base in names else "")
            raise VarError(v.key, f"{v.label} uses {pretty(u)}, which isn't defined{hint}")
    by = {v.name: v for v in out}
    for v in out:
        for b in sorted(v.bound_uses):
            base = b.rsplit("_", 1)[0]
            w = by.get(base)
            if w is None:
                raise VarError(v.key, f"{v.label}'s limits use {pretty(b)}: there is no "
                                      f"{pretty(base)}")
            if not _bounded(w):
                raise VarError(v.key, f"{v.label}'s limits use {pretty(b)}: only a sampled "
                                      "variable (discrete values or a PDF) has limits")
    missing = [n for n in REQUIRED if n not in names]
    if missing:
        raise ValueError("give " + ", ".join(missing) + " (what a particle is made of)")
    return out


def _bounded(v: "Var") -> bool:
    """Has limits another variable's may use: sampled from discrete values or a PDF."""
    return v.kind == "independent" and v.dist in ("discrete", "pdf")


def bounds(vs: List["Var"]) -> Dict[str, float]:
    """Every sampled variable's limits as numbers: {R_min: …, R_max: …} (discrete values:
    the smallest and largest; a PDF: its limits, which may use others' — no loop)."""
    by = {v.name: v for v in vs if _bounded(v)}
    out: Dict[str, float] = {}
    busy: Set[str] = set()

    def get(name: str):
        if f"{name}_min" in out:
            return
        v = by[name]
        if v.dist == "discrete":
            out[f"{name}_min"], out[f"{name}_max"] = float(v.values.min()), float(v.values.max())
            return
        if name in busy:
            raise VarError(v.key, f"{v.label}'s limits lead back to themselves")
        busy.add(name)
        for b in v.bound_uses:
            get(b.rsplit("_", 1)[0])
        env = {b: out[b] for b in v.bound_uses}
        lo = float(_evaluate(v.lo, env, (), v.key, f"{v.label} from"))
        hi = float(_evaluate(v.hi, env, (), v.key, f"{v.label} to"))
        busy.discard(name)
        out[f"{name}_min"], out[f"{name}_max"] = lo, hi
    for name in by:
        get(name)
    return out


def insertable(model) -> Dict[object, List[tuple]]:
    """For each row (by key): the variables its equations may use without a loop, as
    (label, LaTeX) — every other variable that doesn't use it, directly or through others;
    a PDF's own variable and limits first. Rows that don't parse yet are read as far as
    they go."""
    rows, uses, tables = [], {}, []
    for k, r in enumerate(model or []):
        if r.get("kind") == "joint":                  # its axes' variables use nothing
            tables.append(r.get("key", k))
            for i, name in enumerate(axis_names(r)):
                if name and name not in uses:
                    uses[name] = set()
                    rows.append((None, name, str(r.get(f"a{i}.name")).strip(), r))
            continue
        try:
            name = name_of(r.get("name"))
        except ValueError:
            continue
        latex = LATEX.get(name, r.get("name") or name)
        u: Set[str] = set()
        fields = (["expr"] if (r.get("kind") or "independent") == "dependent" else
                  (["pdf"] if (r.get("dist") or "discrete") == "pdf" else []))
        for f_ in fields:
            try:
                u |= Q.parse(str(r.get(f_) or "")).names
            except Q.EquationError:
                pass
        uses[name] = u - {name, f"{name}_min", f"{name}_max"}
        rows.append((r.get("key", k), name, latex, r))
    def reaches(a, b, seen=None):                          # does a use b (through others)?
        seen = seen if seen is not None else set()
        for x in uses.get(a, ()):
            if x == b or (x not in seen and not seen.add(x) and reaches(x, b, seen)):
                return True
        return False
    out = {k: [] for k in tables}                     # a table has no equation
    for key, name, latex, r in rows:
        if key is None:                               # (a table's variable)
            continue
        if (r.get("kind") or "independent") == "independent" and \
                (r.get("dist") or "discrete") != "pdf":
            out[key] = []                                     # discrete: no equation
            continue
        own = []
        if (r.get("kind") or "independent") == "independent" and \
                (r.get("dist") or "discrete") == "pdf":
            own = [(pretty(name), latex)]
            if "_" not in name:
                own += [(pretty(f"{name}_min"), f"{latex}_{{min}}"),
                        (pretty(f"{name}_max"), f"{latex}_{{max}}")]
        others = [(pretty(n2), l2) for _k, n2, l2, _r in rows
                  if n2 != name and not reaches(n2, name)]
        out[key] = own + others
    return out


def limit_insertable(model) -> Dict[object, List[tuple]]:
    """For each PDF row (by key): what its limits may use, as (label, LaTeX) — the limits
    (B_min, B_max) of every other variable sampled from discrete values or a PDF whose own
    limits don't lead back to this one."""
    rows, deps = [], {}
    for k, r in enumerate(model or []):
        if r.get("kind") == "joint" or (r.get("kind") or "independent") != "independent":
            continue
        try:
            name = name_of(r.get("name"))
        except ValueError:
            continue
        d: Set[str] = set()
        if (r.get("dist") or "discrete") == "pdf":
            for f_ in ("lo", "hi"):
                try:
                    d |= {x.rsplit("_", 1)[0] for x in Q.parse(str(r.get(f_) or "")).names}
                except Q.EquationError:
                    pass
        deps[name] = d
        rows.append((r.get("key", k), name, LATEX.get(name, r.get("name") or name), r))

    def reaches(a, b, seen=None):                        # do a's limits use b's?
        seen = seen if seen is not None else set()
        for x in deps.get(a, ()):
            if x == b or (x not in seen and not seen.add(x) and reaches(x, b, seen)):
                return True
        return False
    out = {}
    for key, name, _latex, r in rows:
        if (r.get("dist") or "discrete") != "pdf":
            continue
        out[key] = [item for _k, n2, l2, _r in rows if n2 != name and not reaches(n2, name)
                    for item in ((pretty(f"{n2}_min"), f"{l2}_{{min}}"),
                                 (pretty(f"{n2}_max"), f"{l2}_{{max}}"))]
    return out


def order(model, folder: Optional[str] = None) -> List[str]:
    """The variables in an order where each comes after those it uses."""
    return [v.name for v in _ordered(parse(model, folder))]


def _ordered(vs: List[Var]) -> List[Var]:
    by = {v.name: v for v in vs}
    done: List[str] = []
    left = [v.name for v in vs]
    while left:
        ready = [n for n in left if by[n].uses <= set(done)]
        if not ready:
            loop = _loop({n: by[n].uses for n in left}, left)
            raise VarError(by[loop[0]].key, "a loop: " + " → ".join(pretty(x) for x in loop)
                           + " (each uses the next)")
        done += ready
        left = [n for n in left if n not in ready]
    return [by[n] for n in done]


def _loop(uses, left):
    path, v = [left[0]], left[0]
    for _ in range(len(left) + 1):
        nxt = next((u for u in sorted(uses[v]) if u in left), None)
        if nxt is None:
            break
        if nxt in path:
            return path[path.index(nxt):] + [nxt]
        path.append(nxt)
        v = nxt
    return path


# ------------------------------------------------------------------ inverse transform
def _invert(X, F, u):
    """Rows of a piecewise-linear density F on nodes X: the value whose CDF is u (exact for
    the interpolant: a quadratic inside the bin)."""
    h = np.diff(X, axis=1)
    m = 0.5 * (F[:, :-1] + F[:, 1:]) * h
    C = np.cumsum(m, axis=1)
    tot = C[:, -1]
    t = u * tot
    i = np.minimum((C < t[:, None]).sum(1), X.shape[1] - 2)
    r_ = np.arange(X.shape[0])
    prev = np.where(i > 0, C[r_, np.maximum(i - 1, 0)], 0.0)
    rem = np.clip(t - prev, 0.0, None)
    f0, f1, hh = F[r_, i], F[r_, i + 1], h[r_, i]
    a = 0.5 * (f1 - f0) * hh
    b = f0 * hh
    den = b + np.sqrt(np.maximum(b * b + 4 * a * rem, 0.0))
    s = np.where(den > 0, 2 * rem / np.where(den > 0, den, 1.0), 0.5)
    return X[r_, i] + np.clip(s, 0.0, 1.0) * hh


def _invert_1d(g, f, u):
    """As _invert for one table and many u (searchsorted, no (n, K) arrays)."""
    h = np.diff(g)
    m = 0.5 * (f[:-1] + f[1:]) * h
    C = np.concatenate([[0.0], np.cumsum(m)])
    t = u * C[-1]
    i = np.clip(np.searchsorted(C, t, side="right") - 1, 0, len(g) - 2)
    rem = np.clip(t - C[i], 0.0, None)
    f0, f1, hh = f[i], f[i + 1], h[i]
    a = 0.5 * (f1 - f0) * hh
    b = f0 * hh
    den = b + np.sqrt(np.maximum(b * b + 4 * a * rem, 0.0))
    s = np.where(den > 0, 2 * rem / np.where(den > 0, den, 1.0), 0.5)
    return g[i] + np.clip(s, 0.0, 1.0) * hh


def _density_values(v: Var, F, what):
    F = np.asarray(F, float)
    if not np.isfinite(F).all():
        raise VarError(v.key, f"the PDF of {v.label} is not finite {what}")
    if (F < 0).any():
        raise VarError(v.key, f"the PDF of {v.label} is negative {what}")
    return F


def _evaluate(eq: Q.Eq, env, shape, key, what):
    try:
        val = eq(**env)
    except Q.EquationError as e:
        raise VarError(key, f"{what}: {e}") from None
    return np.broadcast_to(np.asarray(val, float), shape)


def _pdf(v: Var, env, u, notes, lims):
    n = u.size
    a_, b_ = v.lim
    a, b = lims[a_], lims[b_]                            # (numbers: ``bounds``)
    if not v.uses:                                       # one table for every particle
        if not b > a:
            raise VarError(v.key, f"{v.label}: its upper limit ({b:g}) must be above the "
                                  f"lower ({a:g})")
        log = a > 0 and b / a > 1e3
        g = np.geomspace(a, b, GRID) if log else np.linspace(a, b, GRID)
        F = _density_values(v, _evaluate(v.pdf, {v.name: g, a_: a, b_: b}, g.shape, v.key,
                                         f"PDF of {v.label}"), f"on {a:g} … {b:g}")
        I = float(np.trapezoid(F, g))
        if not I > 0:
            raise VarError(v.key, f"the PDF of {v.label} is 0 on {a:g} … {b:g}")
        I2 = float(np.trapezoid(F[::2], g[::2]))
        notes.append(f"{v.label}: PDF on {a:.4g} … {b:.4g}{' (log grid)' if log else ''}, "
                     f"∫p = {I:.4g} (divided out)")
        if abs(I2 - I) > 0.01 * I:
            notes.append(f"⚠ {v.label}: the PDF has features finer than the "
                         f"{GRID}-point table (its integral moves {100 * abs(I2 - I) / I:.2g} "
                         "% at half the points)")
        return _invert_1d(g, F, u)
    s = np.linspace(0.0, 1.0, GRID_DEP)
    out = np.empty(n)
    step = max(1, 2_000_000 // GRID_DEP)
    for k0 in range(0, n, step):
        k1 = min(n, k0 + step)
        e = {k: np.asarray(x)[k0:k1] for k, x in env.items()}
        if not b > a:
            raise VarError(v.key, f"{v.label}: its upper limit ({b:g}) must be above the "
                                  f"lower ({a:g})")
        L, H = np.full(k1 - k0, a), np.full(k1 - k0, b)
        X = L[:, None] + (H - L)[:, None] * s[None, :]
        e2 = {k: x[:, None] for k, x in e.items()}
        e2.update({v.name: X, a_: L[:, None], b_: H[:, None]})
        F = _density_values(v, _evaluate(v.pdf, e2, X.shape, v.key, f"PDF of {v.label}"),
                            "for some particles")
        if not (F.sum(1) > 0).all():
            raise VarError(v.key, f"the PDF of {v.label} is 0 everywhere for some particles")
        out[k0:k1] = _invert(X, F, u[k0:k1])
    notes.append(f"{v.label}: PDF given {', '.join(pretty(x) for x in sorted(v.uses))}, "
                 f"per particle on {GRID_DEP} points")
    if v.name not in v.pdf.names and v.pdf.names - set(v.lim):
        notes.append(f"⚠ {v.label}: its PDF doesn't use {v.label}, so {v.label} is uniform "
                     f"between its limits — to compute {v.label} from other variables, make "
                     "it dependent")
    return out


def _discrete(v: Var, u):
    if len(v.values) == 1:
        return np.full(u.size if u is not None else 0, v.values[0])
    c = np.cumsum(v.probs) / v.probs.sum()
    return v.values[np.minimum(np.searchsorted(c, u, side="right"), len(c) - 1)]


# --------------------------------------------------------------------------- sampling
def sample(model, n: int, particle: str = "n", rng: str = "pcg64",
           seed: Optional[int] = None, rng_fn: str = "", deck_text: str = "",
           strength: float = 1.0, importance=None, folder: Optional[str] = None) -> A.Sample:
    """n particles from the variables. ``importance`` (``adjoint.Importance``): drawn from a
    pool of the source in proportion to wgt × importance, weights corrected
    (``adjoint.resample``). ``folder``: where a joint table's relative path starts (the
    deck's folder). ``by_var`` holds each variable's notes, and a joint table's under its
    row's key."""
    t0 = _time.time()
    n = int(n)
    if not 1 <= n <= 50_000_000:
        raise ValueError("between 1 and 50 000 000 particles")
    vs = _ordered(parse(model, folder))
    lims = bounds(vs)
    rand = [v for v in vs if v.random]
    n_draw = max(n, min(POOL * n, POOL_MAX)) if importance is not None else n
    U, notes = R.uniforms(rng, n_draw, len(rand), seed, rng_fn)
    col = {v.name: k for k, v in enumerate(rand)}
    env: Dict[str, np.ndarray] = {}
    rep: List[str] = []
    by_var: Dict[str, List[str]] = {}
    tables_done: Set[int] = set()
    for v in vs:
        mine: List[str] = []
        if v.joint:
            if id(v.table) not in tables_done:  # the whole table at its first variable
                tables_done.add(id(v.table))
                res = v.table.sample(U[:, [col[nm] for nm in v.table.names]])
                env.update(res)
                notes_t = v.table.notes(pretty)
                if v.table.fallbacks:
                    notes_t.append(f"⚠ {v.table.fallbacks} particle(s) fell where the "
                                   "table's density is 0 on an earlier axis (a quasi-random "
                                   "0?): their later axes were drawn from the marginals")
                by_var[v.key] = notes_t
                rep += notes_t
            if v.name in REQUIRED:
                mine.append(f"{v.label}: from the joint table (this card's own definition "
                            "is not used)")
            by_var[v.name] = mine
            rep += mine
            continue
        if v.kind == "dependent":
            env[v.name] = np.array(_evaluate(v.expr, env, (n_draw,), v.key,
                                             f"{v.label} ="), float)
            if not np.isfinite(env[v.name]).all():
                raise VarError(v.key, f"{v.label} is not finite for some particles")
        elif v.dist == "discrete":
            env[v.name] = _discrete(v, U[:, col[v.name]] if v.random else
                                    np.zeros(n_draw)).astype(float)
        else:
            env[v.name] = _pdf(v, env, U[:, col[v.name]], mine, lims)
        by_var[v.name] = mine
        rep += mine
    d = np.stack([env["u"], env["v"], env["w"]], 1)
    L = np.linalg.norm(d, axis=1)
    if not (L > 0).all():
        raise VarError(next(v.key for v in vs if v.name == "u"),
                       "u, v, w are all 0 for some particles: no direction")
    off = float(np.abs(L - 1).max())
    if off > 1e-6:
        rep.append(f"u, v, w normalised to unit length (they were {L.min():.4g} … "
                   f"{L.max():.4g} long)")
    d = d / L[:, None]
    for name, test, msg in (("E", lambda x: x > 0, "E must be above 0 MeV"),
                            ("wgt", lambda x: x > 0, "wgt (the weight) must be above 0")):
        if not test(env[name]).all():
            raise VarError(next(v.key for v in vs if v.name == name),
                           msg + " for every particle")
    wgt = env["wgt"] * float(strength)
    if importance is not None:
        from .adjoint import resample
        xyz = np.stack([env["x"], env["y"], env["z"]], 1)
        idx, wgt, more = resample(xyz, env["E"], wgt, particle, importance, n,
                                  np.random.default_rng(seed))
        rep += more
        env = {k: np.asarray(x)[idx] for k, x in env.items()}
        d = d[idx]
    rep = notes + rep
    spec = A.Spec(particle=particle, n=n, seed=seed, strength=strength)
    sid = A.dummy_surface(deck_text) if deck_text else 9999
    smp = A.Sample(spec=spec, x=env["x"], y=env["y"], z=env["z"], u=d[:, 0], v=d[:, 1],
                   w=d[:, 2], erg=env["E"], tme=env["t"], cosine=d[:, 2],
                   local=dict(env), report=rep, seconds=_time.time() - t0,
                   wgt=wgt, sid=sid, by_var=by_var)
    smp.order = [v.name for v in vs]
    return smp
