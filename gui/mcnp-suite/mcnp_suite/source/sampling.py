"""The suite's own sample of a deck's general source (manual §5.8): source particles drawn
from the SDEF / SI / SP / SB / DS cards with the same distributions MCNP samples, for
drawing them. They are *not* MCNP's points: which random number MCNP spends on which
variable is set by an internal scheme the manual doesn't give (§5.8.1), so only MCNP
itself draws MCNP's own points (``srcrun``).

    sample(text, n, seed=None) -> SourceSample

What it does, in MCNP's terms:

* variables are sampled independent ones first, each dependent one (DS) after the one it
  depends on; the position variables (POS RAD EXT AXS X Y Z) last before the direction, so
  that CEL / CCC rejection resamples them (and only them) until the point is accepted;
* distributions: SI H / L / A / S with SP D / C / V / W and their SB biases; built-in
  functions -2 … -41, truncated or binned by an SI card and biased by an SB table or by
  -21 / -31 on SB; embedded distributions (D11 < D12 < D13); DS H / L / S / T / Q;
* positions: Cartesian (X Y Z), cylindrical (POS AXS RAD EXT) and spherical (POS RAD)
  volumes; on a sphere (uniform, or EXT = cosine from AXS), on a plane (POS RAD), on a
  spheroid (uniform in area), and degenerate volumes for other surfaces; CCC and CEL
  rejection with EFF; repeated-structure CEL paths (levels, lattice elements and ranges,
  U=m, the position-and-direction-sampling level's coordinates); TR = n / Dn;
* directions: DIR about VEC (default isotropic for a volume, cosine about the surface
  normal × NRM for a surface), azimuth uniform;
* weights: SP / SB ratios, the truncation of a built-in function by its SI range (not for
  -21 / -31), SP W intensities, WGT.

Each chunk of 1,000 particles has its own random stream, so asking for more particles keeps
the ones already drawn.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import sdef
from .functions import BuiltIn, SourceError, Tabulated
from .sdef import Dist, Source

CHUNK = 1000
MIN_TRIES = 2000                 # rejection attempts before the efficiency is judged


@dataclass
class SourceSample:
    xyz: np.ndarray                  # (n, 3) cm
    uvw: np.ndarray                  # (n, 3)
    erg: np.ndarray                  # (n,) MeV (NaN where MCNP's own data decide)
    tme: np.ndarray                  # (n,) shakes
    wgt: np.ndarray                  # (n,)
    par: np.ndarray                  # (n,) particle designators
    origin: str = "suite"            # "suite" | "mcnp" | "ksrc" (the deck's KSRC points)
    efficiency: float = 1.0          # accepted / tried positions
    tries: int = 0
    nps: Optional[np.ndarray] = None  # MCNP's history numbers (origin "mcnp")
    notes: List[str] = field(default_factory=list)
    # keep_draws: var -> (distribution, bin / entry index, value) for each variable drawn
    # straight from one distribution (for biasing: source.adjoint)
    draws: Dict[str, tuple] = field(default_factory=dict)

    @property
    def n(self) -> int:
        return int(self.xyz.shape[0])


# ============================================================================ typed dists
@dataclass
class _Draw:
    values: object                   # (m,) float | (m, 3) float | (m,) object
    k: np.ndarray                    # entry / bin index
    f: np.ndarray                    # fraction within the bin
    w: np.ndarray                    # weight factor


def _norm(p, what) -> np.ndarray:
    p = np.asarray(p, float)
    if p.size == 0 or not np.isfinite(p).all() or (p < 0).any() or p.sum() <= 0:
        raise SourceError(f"{what}: probabilities must be non-negative and not all zero")
    return p / p.sum()


class _T:
    """A distribution typed for the variable it serves."""

    def __init__(self, s: "Sampler", d: Dist, var: str):
        self.s, self.d, self.var, self.n = s, d, var, d.n
        self.kind = d.si_opt or "F"
        self.wscale = 1.0
        if d.sp_fn and d.si_opt not in ("L", "S", "A"):
            self._init_fn()
            return
        if not d.has_si:
            raise SourceError(f"distribution {d.n} ({var}): no SI card")
        if d.si_opt == "S":
            self.subs = [tuple(int(x) for x in e.split("<")) for e in d.si]
            self.values = self.subs
            m = len(self.subs)
        elif d.si_opt == "L":
            self.values = s.typed_list(d.si, var, f"SI{d.n}")
            m = len(self.values)
        else:
            self.edges = np.array([float(x) for x in d.si])
            m = len(self.edges) - 1 if d.si_opt == "H" else len(self.edges)
            if (d.si_opt == "H" and m < 1) or (d.si_opt == "A" and m < 2):
                raise SourceError(f"SI{d.n}: too few entries")
        self.p = self._probs(d.sp_opt, d.sp, m, "SP", var)
        if d.sb_fn:
            raise SourceError(f"SB{d.n}: a function can't bias a table")
        self.q = self._probs(d.sb_opt, d.sb, m, "SB", var) if d.sb is not None else self.p
        if self.kind == "A":
            self.true = Tabulated(self.edges, self.p_raw)
            self.bias = Tabulated(self.edges, self.q_raw) if d.sb is not None else self.true
            if self.true.total <= 0 or self.bias.total <= 0:
                raise SourceError(f"SP{d.n}: the density is zero everywhere")

    def _probs(self, opt, vals, m, card, var):
        d = self.d
        if vals is None:
            if opt == "V" or d.si_opt == "S" or card == "SP":
                vals = []
            else:
                return None
        v = list(vals)
        if opt == "V":
            vols = self.s.cell_volumes(self.values)
            v = [vol * (v[i] if i < len(v) else 1.0) for i, vol in enumerate(vols)]
        if not v:
            v = [0.0] + [1.0] * m if self.kind == "H" else [1.0] * m
        if opt == "W":
            if any(x < 0 for x in v):
                raise SourceError(f"{card}{d.n} W: negative entries (activities of cells) are "
                                  "computed by MCNP from its decay data")
            if card == "SP":
                self.wscale *= float(sum(v))
        if self.kind == "H":
            if len(v) != m + 1:
                raise SourceError(f"{card}{d.n}: {m + 1} entries expected for {m} bins, "
                                  f"got {len(v)}")
            if opt == "C":
                v = list(np.diff(v, prepend=0.0))
            p = np.asarray(v[1:], float)
        elif self.kind == "A":
            if len(v) != m:
                raise SourceError(f"{card}{d.n}: {m} densities expected, got {len(v)}")
            setattr(self, "p_raw" if card == "SP" else "q_raw", np.asarray(v, float))
            return None
        else:
            if len(v) != m:
                raise SourceError(f"{card}{d.n}: {m} entries expected, got {len(v)}")
            if opt == "C":
                v = list(np.diff(v, prepend=0.0))
            p = np.asarray(v, float)
        return _norm(p, f"{card}{d.n}")

    def _init_fn(self):
        d, var = self.d, self.var
        f, params = d.sp_fn
        self.kind = "F"
        self.fn = BuiltIn(f, params, var)
        if d.has_si and d.si_opt in ("H", ""):
            self.edges = np.array([float(x) for x in d.si])
            if len(self.edges) < 2:
                raise SourceError(f"SI{d.n}: a range needs two entries")
        else:
            self.edges = np.array(self.fn.full_range())
        lo, hi = float(self.edges[0]), float(self.edges[-1])
        if not hi > lo:
            raise SourceError(f"SI{d.n}: empty range")
        self.fn.set_range(lo, hi)
        if f not in (-21, -31):                       # truncation lowers the weight
            full = self.fn.full_range()
            whole = self.fn.mass(min(full[0], lo), max(full[1], hi))
            part = self.fn.mass(lo, hi)
            if whole <= 0 or part <= 0:
                raise SourceError(f"SP{d.n} {f}: the function is zero on SI{d.n}'s range")
            self.wscale *= part / whole
        self.bins = None
        if d.sb is not None:                          # SB table over SI bins
            m = len(self.edges) - 1
            mass = np.array([self.fn.mass(a, b) for a, b in zip(self.edges[:-1], self.edges[1:])])
            self.kind_bins = "H"
            saved = self.kind
            self.kind = "H"
            q = self._probs(d.sb_opt, d.sb, m, "SB", var)
            self.kind = saved
            self.bins = (_norm(mass, f"SP{d.n}"), q)
        self.bias_fn = None
        if d.sb_fn:
            self.bias_fn = BuiltIn(d.sb_fn[0], d.sb_fn[1], var)
            self.bias_fn.set_range(lo, hi)

    # -- sampling ------------------------------------------------------------------------
    def draw(self, m: int, rng) -> _Draw:
        ones = np.ones(m)
        if self.kind == "F":
            lo, hi = float(self.edges[0]), float(self.edges[-1])
            w = ones * self.wscale
            if self.bins is not None:
                p, q = self.bins
                k = rng.choice(len(q), size=m, p=q)
                a, b = self.edges[k], self.edges[k + 1]
                x = self.fn.sample(a, b, rng.random(m))
                w = w * p[k] / q[k]
            elif self.bias_fn is not None:
                x = self.bias_fn.sample(lo, hi, rng.random(m))
                k = np.zeros(m, np.int64)
                ptrue = self.fn.pdf(x) / self.fn.mass(lo, hi)
                pbias = self.bias_fn.pdf(x) / self.bias_fn.mass(lo, hi)
                w = w * ptrue / np.maximum(pbias, 1e-300)
            else:
                x = self.fn.sample(lo, hi, rng.random(m))
                k = np.zeros(m, np.int64)
            frac = (x - lo) / (hi - lo)
            if self.bins is not None:
                frac = (x - self.edges[k]) / np.maximum(self.edges[k + 1] - self.edges[k], 1e-300)
            return _Draw(x, k, frac, w)
        if self.kind == "A":
            c = rng.random(m) * self.bias.total
            x = self.bias.inv(c)
            k = np.clip(np.searchsorted(self.edges, x, side="right") - 1, 0,
                        len(self.edges) - 2)
            h = self.edges[k + 1] - self.edges[k]
            frac = (x - self.edges[k]) / np.where(h > 0, h, 1.0)
            w = ones * self.wscale
            if self.bias is not self.true:
                w = w * (self.true.pdf(x) / self.true.total) / \
                    np.maximum(self.bias.pdf(x) / self.bias.total, 1e-300)
            return _Draw(x, k, frac, w)
        q = self.q
        k = rng.choice(len(q), size=m, p=q)
        w = ones * self.wscale * (self.p[k] / q[k])
        if self.kind == "H":
            frac = rng.random(m)
            x = self.edges[k] + frac * (self.edges[k + 1] - self.edges[k])
            return _Draw(x, k, frac, w)
        if self.kind == "L":
            return _Draw(self.s.take(self.values, k, self.var), k, np.zeros(m), w)
        # S: a distribution of distributions
        vals = self.s.empty(self.var, m)
        for j in np.unique(k).tolist():
            sel = np.flatnonzero(k == j)
            sub = self.subs[j]
            if sub == (0,):
                v, ww = self.s.default_values(self.var, sel.size, rng)
            else:
                dr = self.s.draw_chain(sub, self.var, sel.size, rng)
                v, ww = dr.values, dr.w
            self.s.put(vals, sel, v)
            w[sel] *= ww
        return _Draw(vals, k, np.zeros(m), w)


# ============================================================================ sampler
class Sampler:
    def __init__(self, src: Source, text: str, model=None):
        self.src, self.text = src, text
        self._model = model
        self._typed: Dict[int, _T] = {}
        self._vols: Dict[int, float] = {}
        self.notes: List[str] = []

    # -- geometry ------------------------------------------------------------------
    @property
    def model(self):
        if self._model is None:
            from mcnpviz import csg
            self._model = csg.MCNPModel.from_string(self.text)
        return self._model

    def cell_volumes(self, entries) -> List[float]:
        """Volumes for SP V: VOL entries, else estimated from the CSG (one instance)."""
        from . import decay
        out, need = [], []
        for e in entries:
            c = _entry_cell(e)
            v = decay.cell_volume(self.text, c)
            if v is None:
                need.append(c)
            out.append(v)
        if need:
            est = self._estimate_volumes(set(need))
            out = [est.get(_entry_cell(e), 0.0) if v is None else v
                   for e, v in zip(entries, out)]
            self.notes.append("SP V: volumes of cells " + ", ".join(map(str, sorted(set(need))))
                              + " estimated from the geometry (no VOL entry)")
        return out

    def _estimate_volumes(self, cells) -> Dict[int, float]:
        from mcnpviz import csg
        m = self.model
        b = m.guess_bounds(pad=0.0)
        rng = np.random.default_rng(12345)
        n = 400_000
        P = np.column_stack([rng.uniform(b[0], b[1], n), rng.uniform(b[2], b[3], n),
                             rng.uniform(b[4], b[5], n)])
        cl = csg.Classifier(m)
        leaf, inst, _ = cl.run(P[:, 0], P[:, 1], P[:, 2])
        box = (b[1] - b[0]) * (b[3] - b[2]) * (b[5] - b[4])
        out = {}
        for c in cells:
            hit = np.zeros(n, bool)
            ninst = set()
            for i, path in enumerate(cl.paths.paths):
                if any(cid == c for cid, _ in path):
                    sel = inst == i
                    hit |= sel
                    ninst.add(tuple(p for p in path[:[cid for cid, _ in path].index(c) + 1]))
            out[c] = box * hit.mean() / max(1, len(ninst))
        return out

    # -- values ----------------------------------------------------------------------
    def typed_list(self, toks: List[str], var: str, what: str) -> list:
        if var in sdef.VECTOR:
            nums = sdef.read_numbers(toks, what, [])
            if len(nums) % 3:
                raise SourceError(f"{what}: vectors need three numbers each")
            return [tuple(nums[i:i + 3]) for i in range(0, len(nums), 3)]
        if var == "CEL":
            return self._cells(toks, what)
        if var == "PAR":
            return [t for t in toks if t not in ("(", ")")]
        if var in ("TR", "CCC"):
            return [int(x) for x in sdef.read_numbers(toks, what, [])]
        if var == "SUR":
            return sdef.read_numbers(toks, what, [])
        return sdef.read_numbers(toks, what, [])

    def _cells(self, toks: List[str], what: str) -> list:
        """Cells and repeated-structure paths, a multi-entry path split into its paths
        (§5.8.1.6: the leftmost level varies fastest)."""
        out, i = [], 0
        while i < len(toks):
            t = toks[i]
            if t == "(":
                levels, i = sdef.parse_path(toks, i)
                out += self._expand(levels)
                continue
            try:
                out.append(("cell", int(sdef.fortran_float(t))))
            except ValueError:
                raise SourceError(f"{what}: '{t}' is not a cell") from None
            i += 1
        return out

    def _expand(self, levels) -> list:
        opts = []
        for lv in levels:
            choices = []
            for cell, idx in lv:
                choices += [(cell, ijk) for ijk in self._indices(cell, idx)]
            opts.append(choices)
        out = [[]]
        for choices in opts:               # innermost first; leftmost varies fastest
            out = [o + [c] for c in choices for o in out]
        return [("path", tuple(p)) for p in out]

    def _indices(self, cell, idx):
        if idx is None:
            return [None]
        kind, v = idx
        if kind == "ijk":
            return [tuple(v)]
        if kind == "range":
            (i1, i2), (j1, j2), (k1, k2) = v
            return [(i, j, k) for k in range(k1, k2 + 1) for j in range(j1, j2 + 1)
                    for i in range(i1, i2 + 1)]
        c = self.model.cells.get(abs(cell))
        spec = c.fill_spec if c is not None else None
        if spec is None or spec.ranges is None:
            raise SourceError(f"cell {abs(cell)}[…]: a lattice element by number or by U= needs "
                              "the lattice's fully specified FILL array")
        (i0, i1), (j0, j1), (k0, k1) = spec.ranges
        all_ijk = [(i, j, k) for k in range(k0, k1 + 1) for j in range(j0, j1 + 1)
                   for i in range(i0, i1 + 1)]
        if kind == "n":
            if not 1 <= v <= len(all_ijk):
                raise SourceError(f"cell {abs(cell)}[{v}]: element {v} is not in the FILL array")
            return [all_ijk[v - 1]]
        return [ijk for ijk, (u, _T) in zip(all_ijk, spec.entries) if u == v]   # U=m

    def empty(self, var, m):
        if var in sdef.VECTOR:
            return np.full((m, 3), np.nan)
        if var in ("CEL", "PAR"):
            return np.empty(m, object)
        return np.full(m, np.nan)

    @staticmethod
    def put(arr, sel, v):
        if arr.dtype == object:
            for j, i in enumerate(sel):
                arr[i] = v[j]
        else:
            arr[sel] = v

    def take(self, values, k, var):
        if var in sdef.VECTOR:
            return np.asarray(values, float)[k]
        if var in ("CEL", "PAR"):
            out = np.empty(len(k), object)
            for j, i in enumerate(k):
                out[j] = values[i]
            return out
        return np.asarray(values, float)[k]

    def default_values(self, var, m, rng):
        """The variable's default (§5.8.1), as values and unit weights."""
        w = np.ones(m)
        if var == "PAR":
            out = np.empty(m, object)
            out[:] = self.src.particle_default()
            return out, w
        if var == "CEL":
            return np.full(m, None, object), w
        if var in ("AXS", "VEC"):
            return np.full((m, 3), np.nan), w
        if var in ("DIR", "TR", "CCC"):
            return np.full(m, np.nan), w
        d = sdef.DEFAULTS.get(var, 0.0)
        if var in sdef.VECTOR:
            return np.tile(np.asarray(d, float), (m, 1)), w
        return np.full(m, float(d)), w

    def typed(self, n: int, var: str) -> _T:
        t = self._typed.get(n)
        if t is None:
            d = self.src.dists.get(n)
            if d is None:
                raise SourceError(f"{var}: distribution {n} has no SI, SP or DS card")
            if d.has_ds:
                raise SourceError(f"{var}: distribution {n} is a DS card; D{n} must be "
                                  "independent")
            t = self._typed[n] = _T(self, d, var)
        return t

    def draw_chain(self, chain: Tuple[int, ...], var: str, m: int, rng) -> _Draw:
        """One distribution, or an embedded chain (D11 < D12 < D13): the inner ranges repeat
        to fill the outer ones (§5.8.1.4)."""
        if len(chain) == 1:
            return self.typed(chain[0], var).draw(m, rng)
        outer = self.typed(chain[-1], var).draw(m, rng)
        x, w = np.asarray(outer.values, float), outer.w.copy()
        prev_lo = np.full(m, self._lo(chain[-1], var))
        for n in reversed(chain[:-1]):
            t = self.typed(n, var)
            lo, hi = self._lo(n, var), self._hi(n, var)
            if abs(lo) > 1e-12:
                raise SourceError(f"embedded distribution {n} must start at zero")
            period = hi - lo
            base = prev_lo + np.floor((x - prev_lo) / period) * period
            inner = t.draw(m, rng)
            x = base + np.asarray(inner.values, float)
            w = w * inner.w
            prev_lo = base
        return _Draw(x, np.zeros(m, np.int64), np.zeros(m), w)

    def _lo(self, n, var):
        t = self.typed(n, var)
        return float(t.edges[0]) if hasattr(t, "edges") else 0.0

    def _hi(self, n, var):
        t = self.typed(n, var)
        return float(t.edges[-1]) if hasattr(t, "edges") else 0.0

    # -- dependent distributions -------------------------------------------------------
    def dependent(self, n: int, var: str, on: str, ctx: "_Ctx", sel: np.ndarray, rng):
        d = self.src.dists.get(n)
        if d is None or not d.has_ds:
            raise SourceError(f"{var}=F{on}=D{n}: no DS{n} card")
        m = sel.size
        if on not in ctx.k:
            raise SourceError(f"{var} depends on {on}, which is not sampled from a "
                              "distribution")
        k, f = ctx.k[on][sel], ctx.f[on][sel]
        w = np.ones(m)
        opt = d.ds_opt
        if opt in ("H", "L"):
            if opt == "H" and var not in sdef.VECTOR and var not in ("CEL", "PAR"):
                j = np.array(sdef.read_numbers(d.ds, f"DS{n}", []), float)
                ind = self.src.dists.get(self.src.vars[on].dist) if \
                    self.src.vars[on].kind == "dist" else None
                cont = ind is not None and ind.si_opt in ("H", "A") and not ind.sp_fn
                if cont and len(j) >= int(k.max(initial=0)) + 2:
                    return j[k] + f * (j[k + 1] - j[k]), w
                if len(j) <= int(k.max(initial=0)):
                    raise SourceError(f"DS{n}: too few entries for {on}'s distribution")
                return j[k], w
            vals = self.typed_list(d.ds, var, f"DS{n}")
            if len(vals) <= int(k.max(initial=0)):
                raise SourceError(f"DS{n}: too few entries for {on}'s distribution")
            return self.take(vals, k, var), w
        if opt == "S":
            subs = [int(str(t).lstrip("dD")) for t in d.ds]
            if len(subs) <= int(k.max(initial=0)):
                raise SourceError(f"DS{n}: too few distributions for {on}'s distribution")
            out = self.empty(var, m)
            for j in np.unique(k).tolist():
                s = np.flatnonzero(k == j)
                if subs[j] == 0:
                    v, ww = self.default_values(var, s.size, rng)
                else:
                    dr = self.draw_chain((subs[j],), var, s.size, rng)
                    v, ww = dr.values, dr.w
                self.put(out, s, v)
                w[s] *= ww
            return out, w
        indep = ctx.vals[on][sel]
        if opt == "T":
            toks = d.ds
            out, _w = self.default_values(var, m, rng)
            step = 1 + (3 if var in sdef.VECTOR else 1)
            if len(toks) % step:
                raise SourceError(f"DS{n} T: entries must come in pairs")
            for i in range(0, len(toks), step):
                key = _key(self.typed_list([toks[i]], on, f"DS{n}")[0] if on in
                           ("CEL", "PAR", "TR", "CCC", "SUR") else sdef.fortran_float(toks[i]))
                hit = np.array([_key(v) == key for v in indep], bool)
                if not hit.any():
                    continue
                val = self.typed_list(toks[i + 1:i + step], var, f"DS{n}")[0]
                self.put(out, np.flatnonzero(hit), [val] * int(hit.sum()) if
                         out.dtype == object else np.asarray(val))
            return out, w
        if opt == "Q":
            toks = d.ds
            if len(toks) % 2:
                raise SourceError(f"DS{n} Q: entries must come in pairs")
            vs = [sdef.fortran_float(t) for t in toks[0::2]]
            ss = [int(str(t).lstrip("dD")) for t in toks[1::2]]
            x = np.asarray(indep, float)
            which = np.searchsorted(np.asarray(vs), x, side="left")
            if (which >= len(vs)).any():
                raise SourceError(f"DS{n} Q: {on} goes above the last bin {vs[-1]:g}")
            out = self.empty(var, m)
            for j in np.unique(which).tolist():
                s = np.flatnonzero(which == j)
                if ss[j] == 0:
                    v, ww = self.default_values(var, s.size, rng)
                else:
                    dr = self.draw_chain((ss[j],), var, s.size, rng)
                    v, ww = dr.values, dr.w
                self.put(out, s, v)
                w[s] *= ww
            return out, w
        raise SourceError(f"DS{n}: option {opt} is not known")

    # -- one variable ----------------------------------------------------------------
    def sample_var(self, var: str, ctx: "_Ctx", sel: np.ndarray, rng) -> None:
        spec = self.src.vars.get(var)
        m = sel.size
        if spec is None:
            v, w = self.default_values(var, m, rng)
            self.put(ctx.vals[var], sel, v)
            return
        if spec.kind == "value":
            v = spec.value
            if var in sdef.VECTOR and v != "VOLUMER":
                ctx.vals[var][sel] = np.asarray(v, float)
            elif var in ("CEL", "PAR"):
                val = v
                if var == "CEL" and isinstance(v, tuple) and v[0] == "path":
                    paths = self._expand(v[1])
                    if len(paths) > 1:
                        raise SourceError("CEL=(…): a path that stands for several paths needs "
                                          "a distribution (SI L with SP)")
                    val = paths[0]
                elif var == "CEL":
                    val = ("cell", int(v))
                for i in sel:
                    ctx.vals[var][i] = val
            else:
                ctx.vals[var][sel] = float(v)
            ctx.k[var][sel] = 0
            ctx.f[var][sel] = 0.0
            return
        if spec.kind in ("dist", "embedded"):
            chain = spec.chain if spec.kind == "embedded" else (spec.dist,)
            dr = self.draw_chain(chain, var, m, rng)
            self.put(ctx.vals[var], sel, dr.values)
            ctx.k[var][sel], ctx.f[var][sel] = dr.k, dr.f
            ctx.w[sel] *= dr.w
            return
        v, w = self.dependent(spec.dist, var, spec.on, ctx, sel, rng)
        self.put(ctx.vals[var], sel, v)
        ctx.k[var][sel] = 0
        ctx.f[var][sel] = 0.0
        ctx.w[sel] *= w

    # -- the order of sampling ----------------------------------------------------------
    def phases(self):
        src = self.src
        on = {v: s.on for v, s in src.vars.items() if s.kind == "dep"}
        for v, o in on.items():
            if o not in src.vars:
                raise SourceError(f"{v}=F{o}: {o} is not on the SDEF card")
            if src.vars[o].kind == "dep":
                raise SourceError(f"{v}=F{o}: {o} is itself dependent (one level of dependence "
                                  "only)")

        def needs_position(v, seen=()):
            o = on.get(v)
            return o is not None and (o in sdef.POSITION or needs_position(o, seen + (v,)))

        vars_ = [v for v in sdef.VARS if v in src.vars and v not in sdef.EXPLICIT_ONLY]
        for v in ("PAR", "ERG", "TME", "CEL", "SUR", "TR", "CCC"):
            if v not in vars_:
                vars_.append(v)

        def topo(vs):
            out, left = [], list(vs)
            while left:
                ready = [v for v in left if on.get(v) not in left]
                if not ready:
                    raise SourceError("the SDEF variables depend on each other in a circle")
                for v in ready:
                    out.append(v)
                    left.remove(v)
            return out
        a = topo([v for v in vars_ if v not in sdef.POSITION and not needs_position(v)])
        b = topo([v for v in sdef.POSITION if v in src.vars or v in ("POS", "RAD", "EXT", "X",
                                                                      "Y", "Z")])
        c = topo([v for v in vars_ if v not in a and v not in b])
        return a, b, c

    # -- one chunk -------------------------------------------------------------------
    def run_chunk(self, m: int, rng) -> Tuple[dict, int]:
        a, b, c = self.phases()
        ctx = _Ctx(self, m, rng)
        for v in a:
            self.sample_var(v, ctx, np.arange(m), rng)
        geo = _Positions(self, ctx)
        pending = np.arange(m)
        tries = 0
        eff = float(self.src.vars["EFF"].value) if "EFF" in self.src.vars else 0.01
        xyz = np.full((m, 3), np.nan)
        normal = np.full((m, 3), np.nan)
        while pending.size:
            wsave = ctx.w[pending].copy()
            for v in b:
                self.sample_var(v, ctx, pending, rng)
            p, nrm = geo.place(pending, rng)
            ok = geo.accept(pending, p)
            tries += pending.size
            keep = pending[ok]
            xyz[keep], normal[keep] = p[ok], nrm[ok]
            # the position variables' bias weights count once, for the accepted point
            ctx.w[pending[~ok]] = wsave[~ok]
            pending = pending[~ok]
            if pending.size and tries >= MIN_TRIES and (m - pending.size) / tries < eff:
                raise SourceError(
                    f"source rejection efficiency {(m - pending.size) / tries:.3g} is below "
                    f"EFF = {eff:g}: MCNP stops here too (the CEL / CCC region is a small part "
                    "of the sampled volume, or not in it at all)")
            if tries > 200 * m + 10 * MIN_TRIES:
                raise SourceError("source rejection did not converge")
        for v in c:
            self.sample_var(v, ctx, np.arange(m), rng)
        uvw = geo.directions(xyz, normal, rng)
        xyz, uvw = geo.transform(xyz, uvw)
        out = {"xyz": xyz, "uvw": uvw, "erg": ctx.number("ERG"), "tme": ctx.number("TME"),
               "wgt": ctx.w * (float(self.src.vars["WGT"].value) if "WGT" in self.src.vars
                               else 1.0),
               "par": ctx.vals["PAR"]}
        for v, spec in self.src.vars.items():
            if spec.kind == "dist":
                out[f"k:{v}"] = ctx.k[v].copy()
                try:                                   # scalar values (ERG, TME, RAD …)
                    val = ctx.number(v) if np.ndim(ctx.vals[v]) == 1 else np.zeros(m)
                except (TypeError, ValueError):
                    val = np.zeros(m)
                out[f"v:{v}"] = val
        return out, tries


@dataclass
class _Ctx:
    s: Sampler
    m: int
    rng_lat: object = None

    def __post_init__(self):
        self.vals = {v: self.s.empty(v, self.m) for v in sdef.VARS}
        self.k = {v: np.zeros(self.m, np.int64) for v in sdef.VARS}
        self.f = {v: np.zeros(self.m) for v in sdef.VARS}
        self.w = np.ones(self.m)

    def number(self, var):
        a = self.vals[var]
        if a.dtype == object:
            return np.array([float(x) if x is not None else np.nan for x in a])
        return np.asarray(a, float)


def _entry_cell(e) -> int:
    if isinstance(e, tuple) and e and e[0] == "cell":
        return abs(int(e[1]))
    if isinstance(e, tuple) and e and e[0] == "path":
        return abs(int(e[1][0][0]))
    return abs(int(e))


def _key(v):
    if isinstance(v, tuple) and v and v[0] == "cell":
        return ("cell", abs(int(v[1])))
    if isinstance(v, tuple):
        return v
    if isinstance(v, str):
        return v.lower()
    try:
        return round(float(v), 9)
    except (TypeError, ValueError):
        return v


def _unit(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.where(n > 0, n, 1.0)


def _basis(axis):
    """Two unit vectors perpendicular to each row of ``axis`` (m, 3)."""
    a = _unit(axis)
    t = np.where(np.abs(a[:, :1]) < 0.9, np.array([[1.0, 0, 0]]), np.array([[0, 1.0, 0]]))
    e1 = _unit(np.cross(a, t))
    e2 = np.cross(a, e1)
    return e1, e2


def _iso(m, rng):
    mu = 2.0 * rng.random(m) - 1.0
    phi = 2.0 * math.pi * rng.random(m)
    s = np.sqrt(np.maximum(0.0, 1.0 - mu * mu))
    return np.column_stack([s * np.cos(phi), s * np.sin(phi), mu])


def _about(ref, mu, rng):
    """Directions at cosine ``mu`` from ``ref`` (m, 3), azimuth uniform."""
    e1, e2 = _basis(ref)
    phi = 2.0 * math.pi * rng.random(len(mu))
    s = np.sqrt(np.maximum(0.0, 1.0 - mu * mu))[:, None]
    return _unit(_unit(ref) * mu[:, None] + s * (np.cos(phi)[:, None] * e1 +
                                                 np.sin(phi)[:, None] * e2))


SPHERES = {"so", "s", "sx", "sy", "sz", "sph"}
PLANES = {"p", "px", "py", "pz"}


class _Positions:
    """Where the source points go: the position schemes, rejection, the PDS frames of
    repeated-structure paths, the direction and TR."""

    def __init__(self, s: Sampler, ctx: _Ctx):
        self.s, self.ctx, self.src = s, ctx, s.src
        self._frames: Dict[tuple, tuple] = {}
        self._lat_pick: Dict[int, np.ndarray] = {}

    # -- surfaces -------------------------------------------------------------------
    def _surface(self, sid):
        sid_i = int(abs(sid))
        surf = self.s.model.surfaces.get(sid_i)
        if surf is None:
            raise SourceError(f"SUR={sid:g}: surface {sid_i} is not in the deck")
        return surf

    def _sphere(self, surf):
        k, p = surf.kind, surf.params
        c = {"so": (0, 0, 0), "s": p[:3], "sx": (p[0], 0, 0), "sy": (0, p[0], 0),
             "sz": (0, 0, p[0]), "sph": p[:3]}[k]
        return np.asarray(c, float), float(p[-1])

    def _plane_normal(self, surf):
        k, p = surf.kind, surf.params
        if k == "px":
            return np.array([1.0, 0, 0])
        if k == "py":
            return np.array([0, 1.0, 0])
        if k == "pz":
            return np.array([0, 0, 1.0])
        if len(p) == 4:
            return _unit(np.asarray(p[:3], float))
        q = np.asarray(p[:9], float).reshape(3, 3)
        return _unit(np.cross(q[1] - q[0], q[2] - q[0]))

    def _to_main(self, surf, pts, vec=False):
        T = surf.transform
        if T is None:
            return pts
        if vec:
            return pts @ T.A
        return (pts - T.b) @ T.A

    def normals(self, sids, pts):
        """Unit normals (toward the surface's positive side) at points on the surfaces."""
        out = np.full(pts.shape, np.nan)
        for sid in np.unique(sids).tolist():
            sel = np.flatnonzero(sids == sid)
            surf = self._surface(sid)
            piece = int(round((abs(sid) - int(abs(sid))) * 10)) - 1 if surf.macro else 0
            piece = max(piece, 0)
            P = pts[sel]
            h = 1e-6 * max(1.0, float(np.abs(P).max(initial=1.0)))
            g = np.zeros_like(P)
            for ax in range(3):
                dp = np.zeros(3)
                dp[ax] = h
                f1 = surf.eval_piece(piece, *(P + dp).T)
                f0 = surf.eval_piece(piece, *(P - dp).T)
                g[:, ax] = (np.asarray(f1, float) - np.asarray(f0, float)) / (2 * h)
            out[sel] = _unit(g)
        return out

    # -- positions ----------------------------------------------------------------------
    def place(self, sel: np.ndarray, rng):
        """Positions (PDS frame mapped to the real world, before TR) and, on a surface, the
        normal there."""
        V = self.ctx.vals
        m = sel.size
        pts = np.full((m, 3), np.nan)
        nrm = np.full((m, 3), np.nan)
        sur = np.asarray(V["SUR"][sel], float)
        sur = np.where(np.isnan(sur), 0.0, sur)
        vol = sur == 0
        if vol.any():
            pts[vol] = self._volume(sel[vol], rng)
        for sid in np.unique(sur[~vol]).tolist():
            s = np.flatnonzero(sur == sid)
            surf = self._surface(sid)
            idx = sel[s]
            if any(self.src.has(v) for v in ("X", "Y", "Z")):
                p = self._volume(idx, rng)
            elif surf.kind in SPHERES:
                c, r = self._sphere(surf)
                if self.src.has("AXS"):
                    ax = _unit(V["AXS"][idx])
                    mu = np.clip(np.asarray(V["EXT"][idx], float), -1, 1)
                    d = _about(ax, mu, rng)
                else:
                    d = _iso(s.size, rng)
                p = self._to_main(surf, c + r * d)
            elif surf.kind in PLANES:
                n = self._to_main(surf, self._plane_normal(surf)[None, :], vec=True)
                n = np.repeat(n, s.size, axis=0)
                e1, e2 = _basis(n)
                rad = np.asarray(V["RAD"][idx], float)
                phi = 2 * math.pi * rng.random(s.size)
                p = V["POS"][idx] + rad[:, None] * (np.cos(phi)[:, None] * e1 +
                                                    np.sin(phi)[:, None] * e2)
            elif surf.kind == "sq" and all(abs(x) < 1e-12 for x in surf.params[3:6]):
                p = self._spheroid(surf, s.size, rng)
            else:
                p = self._volume(idx, rng)
            pts[s] = p
            nrm[s] = self.normals(np.full(s.size, sid), p)
        pts = self._pds(sel, pts)
        return pts, nrm

    def _spheroid(self, surf, m, rng):
        A, B, C, _D, _E, _F, G = surf.params[:7]
        x0 = np.asarray(surf.params[7:10] if len(surf.params) >= 10 else (0, 0, 0), float)
        if min(A, B, C) <= 0 or G >= 0:
            raise SourceError(f"SUR={surf.id}: not an ellipsoid")
        ax = np.sqrt(-G / np.array([A, B, C]))
        out = np.empty((0, 3))
        while out.shape[0] < m:
            u = _iso(2 * (m - out.shape[0]) + 16, rng)
            g = np.sqrt((ax[1] * ax[2] * u[:, 0]) ** 2 + (ax[0] * ax[2] * u[:, 1]) ** 2 +
                        (ax[0] * ax[1] * u[:, 2]) ** 2)
            gmax = max(ax[1] * ax[2], ax[0] * ax[2], ax[0] * ax[1])
            keep = rng.random(len(g)) * gmax < g
            out = np.vstack([out, x0 + u[keep] * ax])
        return self._to_main(surf, out[:m])

    def _volume(self, idx, rng):
        V = self.ctx.vals
        m = idx.size
        scheme = self.src.scheme
        if scheme == "cartesian":
            return np.column_stack([np.asarray(V[c][idx], float) for c in ("X", "Y", "Z")])
        pos = np.asarray(V["POS"][idx], float)
        rad = np.asarray(V["RAD"][idx], float)
        if scheme == "cylinder":
            ax = np.asarray(V["AXS"][idx], float)
            if np.isnan(ax).any():
                raise SourceError("AXS has no value for some particles")
            ext = np.asarray(V["EXT"][idx], float)
            e1, e2 = _basis(ax)
            phi = 2 * math.pi * rng.random(m)
            return pos + ext[:, None] * _unit(ax) + rad[:, None] * (
                np.cos(phi)[:, None] * e1 + np.sin(phi)[:, None] * e2)
        return pos + rad[:, None] * _iso(m, rng)

    # -- repeated structures: the PDS frame --------------------------------------------
    def _path(self, i):
        v = self.ctx.vals["CEL"][i]
        return v[1] if isinstance(v, tuple) and v and v[0] == "path" else None

    def _pds(self, sel, pts):
        """Points given in the coordinates of the path's position-and-direction-sampling
        level (§5.8.1.5) mapped to the real world; lattice entries above it without an
        index get an element, uniformly from the FILL array, once per particle."""
        if "CEL" not in self.src.vars:
            return pts
        out = pts.copy()
        self._A = getattr(self, "_A", {})
        for j, i in enumerate(sel):
            path = self._path(i)
            if path is None or len(path) == 1:
                continue
            levels = list(reversed(path))               # level 0 first
            neg = [L for L, (c, _ijk) in enumerate(levels) if c <= 0]
            pds = neg[0] if neg else len(levels) - 1
            key = []
            for L in range(pds + 1):
                c, ijk = levels[L]
                cell = self.s.model.cells.get(abs(c)) if c else None
                if cell is not None and cell.lattice is not None and ijk is None:
                    ijk = self._pick_element(i, L, cell)
                key.append((c, ijk))
            key = tuple(key)
            self.ctx.vals.setdefault("_pathkey", {})[i] = key
            A, b = self._frame(key, pds)
            out[j] = A @ pts[j] + b
            self._A[i] = A
        return out

    def _pick_element(self, i, L, cell):
        picks = self._lat_pick.setdefault((i, L), None)
        if picks is not None:
            return picks
        spec = cell.fill_spec
        if spec is None or spec.ranges is None:
            raise SourceError(f"source path: lattice cell {cell.id} needs a lattice index or a "
                              "fully specified FILL array")
        (i0, i1), (j0, j1), (k0, k1) = spec.ranges
        n = (i1 - i0 + 1) * (j1 - j0 + 1) * (k1 - k0 + 1)
        e = int(self.ctx.rng_lat.integers(n))
        ni, nj = i1 - i0 + 1, j1 - j0 + 1
        ijk = (i0 + e % ni, j0 + (e // ni) % nj, k0 + e // (ni * nj))
        self._lat_pick[(i, L)] = ijk
        return ijk

    def _frame(self, key, pds):
        """(A, b): PDS-level coordinates -> real world, for the levels above the PDS."""
        got = self._frames.get(key)
        if got is not None:
            return got
        A, b = np.eye(3), np.zeros(3)          # global -> local:  x_l = A x + b
        for L in range(pds):
            c, ijk = key[L]
            if c == 0:
                raise SourceError("source path: every level above the PDS level needs its "
                                  "cell (§5.8.1.5)")
            cell = self.s.model.cells.get(abs(c))
            if cell is None:
                raise SourceError(f"source path: cell {abs(c)} is not in the deck")
            if cell.trcl is not None and cell.is_filled:
                A, b = cell.trcl.A @ A, cell.trcl.A @ b + cell.trcl.b
            if cell.lattice is not None:
                if ijk is None:
                    raise SourceError(f"source path: lattice cell {abs(c)} has no element")
                off = cell.lattice.vectors.T @ np.asarray(ijk, float)
                b = b - off
                e = int(cell.fill_spec.index(np.array([ijk[0]]), np.array([ijk[1]]),
                                             np.array([ijk[2]]))[0])
                if e < 0:
                    raise SourceError(f"source path: element {list(ijk)} of lattice {abs(c)} "
                                      "is outside its FILL array")
                T = cell.fill_spec.entries[e][1]
            elif cell.is_filled:
                T = cell.fill_spec.entries[0][1]
            else:
                raise SourceError(f"source path: cell {abs(c)} is not filled, so nothing is "
                                  "below it")
            if T is not None:
                A, b = T.A @ A, T.A @ b + T.b
        Ainv = np.linalg.inv(A)
        got = self._frames[key] = (Ainv, -Ainv @ b)
        return got

    # -- rejection ---------------------------------------------------------------------
    def accept(self, sel, pts):
        ok = np.ones(sel.size, bool)
        if np.isnan(pts).any():
            raise SourceError("some source positions have no value (a distribution gave none)")
        V = self.ctx.vals
        if self.src.has("CCC"):
            from mcnpviz.csg import PointEval
            ccc = np.asarray(V["CCC"][sel], float)
            for c in np.unique(ccc[~np.isnan(ccc)]).tolist():
                s = np.flatnonzero(ccc == c)
                cell = self.s.model.cells.get(int(c))
                if cell is None:
                    raise SourceError(f"CCC={int(c)}: cell {int(c)} is not in the deck")
                ev = PointEval(self.s.model, pts[s, 0], pts[s, 1], pts[s, 2], "bool")
                ok[s] &= np.asarray(ev.cell_region(cell)).ravel()
        if self.src.has("CEL") and not self.src.surface:
            cel = V["CEL"][sel]
            if any(c is not None for c in cel):
                from mcnpviz import csg
                cl = csg.Classifier(self.s.model)
                leaf, inst, _ = cl.run(pts[:, 0], pts[:, 1], pts[:, 2])
                keys = V.get("_pathkey", {})
                for j, i in enumerate(sel):
                    c = cel[j]
                    if c is None:
                        continue
                    found = cl.paths.paths[inst[j]] if inst[j] >= 0 else ()
                    if leaf[j] < 0:
                        ok[j] = False
                    elif c[0] == "cell":
                        ok[j] &= any(cid == abs(c[1]) for cid, _ in found)
                    else:
                        want = keys.get(i)
                        levels = list(reversed(c[1]))
                        if want is not None:
                            levels[:len(want)] = list(want)
                        ok[j] &= _matches(levels, found)
        return ok

    # -- direction and TR ----------------------------------------------------------------
    def directions(self, xyz, normal, rng):
        V, src = self.ctx.vals, self.src
        m = xyz.shape[0]
        dir_given = src.has("DIR")
        mu = np.asarray(V["DIR"], float) if dir_given else np.full(m, np.nan)
        ref = np.asarray(V["VEC"], float) if src.has("VEC") else np.full((m, 3), np.nan)
        nrm_sign = float(src.vars["NRM"].value) if src.has("NRM") else 1.0
        on_surface = ~np.isnan(normal).any(axis=1)
        ref = np.where(np.isnan(ref).any(axis=1)[:, None] & on_surface[:, None],
                       normal * nrm_sign, ref)
        out = np.empty((m, 3))
        none = np.isnan(ref).any(axis=1)
        if none.any():
            if dir_given:
                note = "DIR without VEC on a volume source: MCNP needs VEC; drawn isotropic"
                if note not in self.s.notes:
                    self.s.notes.append(note)
            out[none] = _iso(int(none.sum()), rng)
        have = ~none
        if have.any():
            mm = mu[have]
            miss = np.isnan(mm)
            if miss.any():                      # cosine about the normal: p(mu) = 2 mu
                surf = on_surface[have] & miss
                mm[surf] = np.sqrt(rng.random(int(surf.sum())))
                vol = miss & ~surf
                mm[vol] = 2.0 * rng.random(int(vol.sum())) - 1.0
            out[have] = _about(ref[have], np.clip(mm, -1, 1), rng)
        A = getattr(self, "_A", {})
        for i, Ai in A.items():                 # PDS frame -> real world
            out[i] = _unit(Ai @ out[i])
        return out

    def transform(self, xyz, uvw):
        if not self.src.has("TR"):
            return xyz, uvw
        tr = np.asarray(self.ctx.vals["TR"], float)
        for t in np.unique(tr[~np.isnan(tr)]).tolist():
            T = self.s.model.transforms.get(int(t))
            if T is None:
                raise SourceError(f"TR={int(t)}: no TR{int(t)} card")
            s = np.flatnonzero(tr == t)
            xyz[s] = (xyz[s] - T.b) @ T.A             # T maps main -> auxiliary
            uvw[s] = _unit(uvw[s] @ T.A)
        return xyz, uvw


def _matches(levels, found) -> bool:
    """Does an instance path (outermost first, (cell, ijk)) match a source path given by
    level (level 0 first, (cell or 0, ijk or None))?"""
    if len(found) < len(levels):
        return False
    for L, (c, ijk) in enumerate(levels):
        fc, fijk = found[L]
        if c and abs(c) != fc:
            return False
        if ijk is not None and (fijk is None or tuple(fijk) != tuple(ijk)):
            return False
    return True


# ============================================================================ entry
def _ksrc_sample(text: str, n: int, seed: Optional[int], src: Source) -> SourceSample:
    """A KCODE deck without SDEF: its first cycle starts at the KSRC points (manual
    §5.8.10), so those are the points: the first n, each once. Directions isotropic;
    energies are MCNP's (the fission spectrum): NaN."""
    from . import ksrc
    try:
        pts = ksrc.read(text)
    except ValueError as e:
        raise SourceError(str(e)) from None
    if not len(pts):
        raise SourceError("a KCODE problem starts from fission sites: give KSRC points (or "
                          "an SRCTP file, which isn't read here)")
    m = len(pts)
    pts = pts[:int(n)]
    k = len(pts)
    rng = np.random.default_rng(0 if seed is None else int(seed) & 0xFFFFFFFF)
    w = rng.uniform(-1, 1, k)
    ph = rng.uniform(0, 2 * np.pi, k)
    r = np.sqrt(1 - w * w)
    uvw = np.column_stack([r * np.cos(ph), r * np.sin(ph), w])
    notes = [f"the KSRC points: {k} of {m}" if k < m else f"the {m} KSRC point(s)",
             "energies from the fission spectrum (MCNP's)"]
    return SourceSample(pts.astype(float), uvw, np.full(k, np.nan), np.zeros(k), np.ones(k),
                        np.array(["n"] * k, object), origin="ksrc", notes=notes)


def sample(text: str, n: int, seed: Optional[int] = None, model=None,
           src: Optional[Source] = None, keep_draws: bool = False) -> SourceSample:
    """``n`` source particles of the deck's general source, sampled by the suite."""
    src = src or sdef.read(text)
    if src.errors:
        raise SourceError("; ".join(src.errors[:3]))
    if src.kcode and not src.present:
        return _ksrc_sample(text, n, seed, src)
    if any("VOLUMER" in u or "BEM" in u for u in src.unsupported):
        raise SourceError(next(u for u in src.unsupported if "VOLUMER" in u or "BEM" in u))
    s = Sampler(src, text, model)
    if seed is None:
        try:
            seed = int(src.rand.get("SEED", "0"))
        except ValueError:
            seed = 0
    parts, tries = [], 0
    for c in range(0, int(n), CHUNK):
        # whole chunks (cut at the end), so a chunk's particles don't depend on n
        rng = np.random.default_rng([int(seed) & 0xFFFFFFFF, c // CHUNK])
        out, t = s.run_chunk(CHUNK, rng)
        keep = min(CHUNK, int(n) - c)
        parts.append({k: v[:keep] for k, v in out.items()})
        tries += t * keep // CHUNK
    if not parts:
        z = np.zeros((0, 3))
        return SourceSample(z, z, np.zeros(0), np.zeros(0), np.zeros(0),
                            np.zeros(0, object), notes=list(src.unsupported))
    cat = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
    special = {"sf", "-sf", "sn", "sp", "sb", "st", "sa", "sd", "cr", "-cr", "ch", "-ch",
               "ca", "-ca", "bg", "-bg", "bn", "-bn", "bp", "-bp"}
    par = np.array([str(p).lower() if p is not None else "" for p in cat["par"]], object)
    mask = np.isin(par, list(special))
    erg = cat["erg"].astype(float)
    erg[mask] = np.nan
    total = int(n)
    notes = list(dict.fromkeys(src.unsupported + src.notes + s.notes))
    draws = {}
    if keep_draws:
        for v, spec in src.vars.items():
            if spec.kind == "dist" and f"k:{v}" in cat:
                draws[v] = (spec.dist, cat[f"k:{v}"].astype(np.int64), cat[f"v:{v}"])
    return SourceSample(cat["xyz"], cat["uvw"], erg, cat["tme"].astype(float),
                        cat["wgt"].astype(float), cat["par"], origin="suite",
                        efficiency=total / tries if tries else 1.0, tries=tries, notes=notes,
                        draws=draws)

