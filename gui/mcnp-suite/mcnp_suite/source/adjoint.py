"""Source biasing from the Deterministic Solve's importance (CADIS / FW-CADIS).

The solve's windows say how much a particle at (r, E) is worth to the tally:
I(r, E) = 1 / (the window's centre weight) ∝ φ†(r, E). A source q biased by it,
q̂ = q I / <q, I>, born at weight w = <q, I> / I, puts particles where they matter at the
weight their window expects (Wagner & Haghighat 1998). Two ways to use it:

* **SDEF** (``bias_sdef``): SB cards on the deck's own distributions. MCNP biases each
  distribution on its own (marginal biasing), so each gets SB_j ∝ SP_j × the mean
  importance of the source particles that bin j makes (a sample of the deck's source drawn
  by the suite). Unbiased for any SB; it follows φ† exactly only where φ† is a product of
  one factor per variable. A built-in energy function (Watt, Maxwell …) is binned at the
  solve's group bounds inside its range (SI H; the range and the truncation stay), so it can
  be biased too. Dependent distributions (DS), SI A tables and SB functions are left as
  they are (said so).
* **RSSA** (``resample``): particles of any source the suite samples (the arbitrary
  source's variables) are drawn in proportion to w·I from a pool of true-source particles
  (sampling–importance–resampling) and given w' = mean(w·I) / I. Exact in position and
  energy jointly (no histogram of the source) as the pool grows; the report gives the
  pool's effective size and the share of duplicates.

    Importance.from_store(d) / .at(xyz, E, par)
    bias_sdef(text, imp, n, seed) -> (text, report)
    resample(sample, imp, n, rng, pool_factor) -> (index, weights, report)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np

FLOOR = 1e-3            # zero importance -> this × the mean (keeps every source bin possible)


@dataclass
class Importance:
    x: np.ndarray                    # cell edges, cm
    y: np.ndarray
    z: np.ndarray
    particles: Dict[str, dict]       # p -> {"bounds": (G+1,) MeV descending, "imp": (G, nz, ny, nx)}
    estimate: float = 0.0

    @classmethod
    def from_store(cls, d: Optional[dict]) -> "Importance":
        if not d or not d.get("particles"):
            raise ValueError("no importance: run a CADIS or FW-CADIS solve in the "
                             "Deterministic Solve tab first")
        return cls(np.asarray(d["x"]), np.asarray(d["y"]), np.asarray(d["z"]),
                   d["particles"], float(d.get("estimate") or 0.0))

    def at(self, xyz, E, par="n") -> np.ndarray:
        """I at each point (0 outside the grid, the groups or for another particle)."""
        xyz = np.atleast_2d(np.asarray(xyz, float))
        E = np.asarray(E, float)
        n = xyz.shape[0]
        out = np.zeros(n)
        pars = np.broadcast_to(np.asarray(par, object), (n,))
        for p in set(str(v).lower() for v in pars):
            sel = np.flatnonzero(np.array([str(v).lower() == p for v in pars]))
            m = self.particles.get(p)
            if m is None or not sel.size:
                continue
            imp, b = np.asarray(m["imp"]), np.asarray(m["bounds"], float)
            G = imp.shape[0]
            ba = b[::-1]                                          # ascending
            ga = np.searchsorted(ba, E[sel], side="left") - 1
            ok = (E[sel] > ba[0]) & (E[sel] <= ba[-1]) & np.isfinite(E[sel])
            g = G - 1 - np.clip(ga, 0, G - 1)
            ijk = []
            for a, edges in enumerate((self.x, self.y, self.z)):
                c = xyz[sel, a]
                i = np.searchsorted(edges, c, side="right") - 1
                ok &= (i >= 0) & (i < len(edges) - 1)
                ijk.append(np.clip(i, 0, len(edges) - 2))
            v = imp[g, ijk[2], ijk[1], ijk[0]]
            out[sel] = np.where(ok, v, 0.0)
        return out


# ===================================================================== RSSA: resampling
def resample(xyz, E, w, par, imp: Importance, n: int, rng) -> Tuple[np.ndarray, np.ndarray,
                                                                      List[str]]:
    """Indices of n particles drawn from the pool ∝ w·I, and their new weights
    mean(w·I) / I (so the pool's total weight is kept per particle)."""
    w = np.asarray(w, float)
    I = imp.at(xyz, E, par)
    zero = I <= 0
    rep = []
    if zero.all():
        raise ValueError("the source is nowhere the solve's windows are (outside its mesh, "
                         "its energy groups, or another particle)")
    mean = float((w * I).sum() / w.sum())
    if zero.any():
        rep.append(f"⚠ {100 * w[zero].sum() / w.sum():.3g} % of the source (by weight) is "
                   "where the solve has no window: kept at a low rate "
                   f"({FLOOR:g} × the mean importance), so the source stays complete")
    Ieff = np.where(zero, FLOOR * mean, I)
    s = w * Ieff
    p = s / s.sum()
    # systematic resampling: each pool particle drawn floor or ceil(n p) times
    u = (rng.random() + np.arange(n)) / n
    idx = np.minimum(np.searchsorted(np.cumsum(p), u, side="right"), p.size - 1)
    rng.shuffle(idx)
    neww = float(s.sum() / w.size) / Ieff[idx]
    ess = float(s.sum() ** 2 / (s * s).sum())
    dup = 1 - np.unique(idx).size / n
    rep.append(f"biased by the Deterministic Solve's importance: a pool of {w.size:,} "
               f"true-source particles (effective {ess:,.0f}), {100 * dup:.2g} % of the "
               "drawn particles repeat one already drawn"
               + (" ⚠ raise the pool (more particles) or the windows are too peaked"
                  if dup > 0.2 else ""))
    rep.append(f"weights {neww.min():.3g} … {neww.max():.3g} (mean {neww.mean():.3g}): "
               f"each its window's centre × {mean:.3g} (1 for the source the windows were "
               "made for, at strength 1)")
    return idx, neww, rep


# ===================================================================== SDEF: SB cards
def bias_sdef(text: str, imp: Importance, n: int = 100_000,
              seed: int = 1) -> Tuple[str, List[str]]:
    """The deck with SB cards from the importance on the SDEF's own distributions."""
    from ..deck import cardio
    from . import sampling, sdef
    src = sdef.read(text)
    if src.errors:
        raise ValueError("; ".join(src.errors[:3]))
    if not src.present:
        raise ValueError("the deck has no SDEF to bias")
    smp = sampling.sample(text, n, seed=seed, keep_draws=True)
    par = np.array([str(p).lower() if p is not None else "n" for p in smp.par], object)
    par[par == ""] = "n"
    I = imp.at(smp.xyz, smp.erg, par)
    w = smp.wgt
    if not (I > 0).any():
        raise ValueError("the source is nowhere the solve's windows are")
    mean = float((w * I).sum() / w.sum())
    rep, cards = [], {}
    for var, (dn, k, vals) in smp.draws.items():
        d = src.dists.get(dn)
        if d is None:
            continue
        label = f"D{dn} ({var})"
        if d.sb_fn:
            rep.append(f"{label}: biased by a function already, left as it is")
            continue
        if d.sp_fn and d.si_opt not in ("L", "S", "A"):
            if var != "ERG":
                rep.append(f"{label}: a built-in function, left as it is")
                continue
            lo, hi = float(np.nanmin(vals)), float(np.nanmax(vals))
            edges = [float(x) for x in d.si] if d.has_si else []
            if len(edges) >= 2:
                lo, hi = edges[0], edges[-1]
            else:
                t = sampling._T(sampling.Sampler(src, text), d, var)
                lo, hi = float(t.edges[0]), float(t.edges[-1])
            bounds = np.unique(np.concatenate([np.asarray(m["bounds"], float)
                                               for m in imp.particles.values()]))
            inner = bounds[(bounds > lo) & (bounds < hi)]
            e = np.concatenate([[lo], inner, [hi]])
            kk = np.clip(np.searchsorted(e, vals, side="right") - 1, 0, len(e) - 2)
            from .functions import BuiltIn
            fn = BuiltIn(d.sp_fn[0], d.sp_fn[1], var)
            fn.set_range(lo, hi)
            p = np.array([fn.mass(a, b) for a, b in zip(e[:-1], e[1:])])
            q, note = _sb(p, kk, w, I, mean, len(e) - 1)
            cards[f"SI{dn}"] = ["H"] + [f"{x:.6g}" for x in e]
            cards[f"SB{dn}"] = ["D", "0"] + [f"{x:.5g}" for x in q]
            rep.append(f"{label}: the function binned at {len(e) - 1} group bounds and "
                       f"biased{note}")
            continue
        if d.si_opt not in ("H", "L", "S") or not d.has_si:
            rep.append(f"{label}: SI {d.si_opt or '(none)'} can't take an SB table here, "
                       "left as it is")
            continue
        t = sampling._T(sampling.Sampler(src, text), d, var)
        p = t.p
        q, note = _sb(p, k, w, I, mean, p.size)
        cards[f"SB{dn}"] = (["D", "0"] if d.si_opt == "H" else ["D"]) + \
            [f"{x:.5g}" for x in q]
        rep.append(f"{label}: {p.size} {'bins' if d.si_opt == 'H' else 'entries'} biased"
                   + note)
    for var, s in src.vars.items():
        if s.kind == "dep":
            rep.append(f"{var}: depends on {s.on} (DS), left as it is")
    if not cards:
        raise ValueError("nothing to bias: " + ("; ".join(rep) or "the SDEF has no "
                                                "distributions (only fixed values)"))
    out = text
    for card, toks in cards.items():                     # a new SB goes after its SP / SI
        out = cardio.put(out, card, toks, after=[f"SP{card[2:]}", f"SI{card[2:]}"])
    rep.insert(0, f"SB from the importance at {n:,} source particles drawn by the suite; "
                  "MCNP corrects every particle's weight by SP / SB")
    return out, rep


def _sb(p, k, w, I, mean, m):
    """SB ∝ SP × the bin's mean importance (weighted by the particles' true weights)."""
    num = np.bincount(k, weights=w * I, minlength=m)[:m]
    den = np.bincount(k, weights=w, minlength=m)[:m]
    Ibin = np.where(den > 0, num / np.where(den > 0, den, 1.0), mean)
    low = Ibin <= 0
    Ibin = np.where(low, FLOOR * mean, Ibin)
    q = np.asarray(p, float) * Ibin
    q = q / q.sum() if q.sum() > 0 else np.asarray(p, float)
    note = f" ({int(low.sum())} with no window kept at a low rate)" if low.any() else ""
    return q, note
