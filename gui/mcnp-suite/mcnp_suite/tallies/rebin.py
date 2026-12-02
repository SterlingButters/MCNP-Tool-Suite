"""Putting a tally's energy / time / cosine bins onto another binning structure (one from
the Modifiers tab's binning library): merging bins, splitting them, or both.

Values. Each new bin collects the tally's bins it overlaps. A tally bin wholly inside the
new bin goes in whole; one only partly inside is split, assuming its tally is spread
evenly within it: per unit lethargy for energy (per MeV for a bin starting at 0), per
unit time, per unit cosine. A split is an assumption, not data: the shape inside a
tally bin was never scored, and splitting can't recover it. A tally bin that can't be
split (time from −∞) leaves the new bins it straddles undefined; new bins reaching past
the tally's range are undefined too.

Errors. A new bin identical to a tally bin keeps MCNP's relative error. Any other gets
one assuming the tally bins are independent: σ² = Σ (f_i σ_i)², f_i the share of tally
bin i taken. MCTAL holds no bin-to-bin covariances, and bins of one tally are positively
correlated (one history scores in many bins), so this understates a merged bin's error,
more so the more bins merged: on a slowing-down test problem with the exact covariance
known (tests/data/rebin_toy.py), 0.68-0.96 of the true error for 2-16 bins merged. A
split bin carries its tally bin's relative error, which says nothing about the assumed
in-bin shape. The exact route: ``copy_tally`` adds the tally with the new binning to the
deck, and the next run scores it per history.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Sequence, Tuple

import numpy as np

AXIS_CARD = {"e": "E", "t": "T", "c": "C"}
AXIS_NAME = {"e": "energy", "t": "time", "c": "cosine"}
FIRST = {"e": 0.0, "t": -np.inf, "c": -1.0}          # where MCNP's first bin starts
RTOL = 1e-5                                          # edges this close are the same edge


@dataclass
class Remap:
    lo: np.ndarray                   # new bins' edges
    up: np.ndarray
    value: np.ndarray                # per new bin (NaN: undefined)
    rel: np.ndarray                  # MCNP's relative error where kept, else NaN
    kind: List[str]                  # same | merged | split | mixed | outside


def target_edges(axis: str, bounds: Sequence[float]) -> Tuple[np.ndarray, np.ndarray]:
    """A binning's (lower, upper) edges from its card bounds (upper bounds, MCNP style)."""
    up = np.asarray(bounds, float)
    lo = np.concatenate([[FIRST[axis]], up[:-1]])
    keep = up > lo                                   # (an E card's leading 0 bin, e.g.)
    return lo[keep], up[keep]


def _snap(x: np.ndarray, ref: np.ndarray) -> np.ndarray:
    """Edges within RTOL of a tally edge become that edge (MCTAL prints 6 digits)."""
    out = x.copy()
    fin = np.isfinite(ref)
    for i, v in enumerate(x):
        if np.isfinite(v):
            d = np.abs(ref[fin] - v)
            k = int(np.argmin(d)) if d.size else -1
            if k >= 0 and d[k] <= RTOL * max(abs(v), abs(ref[fin][k]), 1e-300):
                out[i] = ref[fin][k]
    return out


def _share(lo: float, up: float, a: float, b: float, axis: str) -> float:
    """Fraction of tally bin [lo, up] in [a, b] (a sub-interval), the tally spread evenly
    per lethargy (energy, lo > 0) or per unit (otherwise). NaN: can't be split."""
    if a <= lo and b >= up:
        return 1.0
    if axis == "e" and lo > 0:
        return float(np.log(b / a) / np.log(up / lo))
    if not (np.isfinite(lo) and np.isfinite(up)):
        return np.nan
    return float((b - a) / (up - lo))


def remap(v, rel, src_lo, src_up, axis: str, bounds: Sequence[float]) -> Remap:
    """A tally's values and relative errors on its bins put onto ``bounds`` (overlap weights;
    errors propagated as uncorrelated)."""
    v, rel = np.asarray(v, float), np.asarray(rel, float)
    slo, sup = np.asarray(src_lo, float), np.asarray(src_up, float)
    edges = np.unique(np.r_[slo, sup])
    tlo, tup = target_edges(axis, bounds)
    tlo, tup = _snap(tlo, edges), _snap(tup, edges)
    vals, rels, kinds = [], [], []
    for a, b in zip(tlo, tup):
        if a < slo[0] or b > sup[-1]:
            vals.append(np.nan), rels.append(np.nan), kinds.append("outside")
            continue
        total, var, hit, whole = 0.0, 0.0, [], True
        for i in range(v.size):
            x0, x1 = max(a, slo[i]), min(b, sup[i])
            if not x1 > x0:
                continue
            f = _share(slo[i], sup[i], x0, x1, axis)
            hit.append(i)
            whole &= f == 1.0
            total += f * v[i]                       # NaN propagates: undefined
            var += (f * abs(v[i]) * rel[i]) ** 2     # bins taken as independent
        parts = len(hit)
        if parts == 1 and whole:                    # (bins are contiguous: the same bin)
            vals.append(v[hit[0]]), rels.append(rel[hit[0]]), kinds.append("same")
            continue
        kind = "merged" if whole else ("split" if parts == 1 else "mixed")
        err = np.sqrt(var) / abs(total) if total else (0.0 if np.isfinite(total) else np.nan)
        vals.append(total), rels.append(err), kinds.append(kind)
    return Remap(tlo, tup, np.array(vals), np.array(rels), kinds)


def per_unit(value, lo, up, how: str, axis: str):
    """New-bin values per bin / per unit of the axis / per unit lethargy."""
    value = np.asarray(value, float)
    if how == "bin" or axis not in AXIS_CARD:
        return value
    lo, up = np.asarray(lo, float), np.asarray(up, float)
    with np.errstate(divide="ignore", invalid="ignore"):
        w = np.log(up / lo) if how == "lethargy" and axis == "e" else up - lo
        return np.where(np.isfinite(w) & (w > 0), value / w, np.nan)


WARNING = ("Errors of merged bins assume the tally bins are independent (MCTAL holds no "
           "bin-to-bin covariances). Bins of one tally are positively correlated, so these "
           "errors run low, more so the more bins merged: 0.68–0.96 of the true error for "
           "2–16 bins merged on a test problem. Split bins carry their tally bin's error "
           "and assume the tally is flat inside it. For exact errors, add the tally with "
           "this binning and run it.")


def describe(r: Remap, n_tally: int) -> Tuple[str, bool]:
    """A one-line account of the remap, and whether the warning applies."""
    count = {k: r.kind.count(k) for k in ("same", "merged", "split", "mixed", "outside")}
    words = {"same": "as tallied", "merged": "merged", "split": "split", "mixed":
             "merged and split", "outside": "outside the tally's range (no value)"}
    parts = [f"{n_tally} → {len(r.kind)} bins"] + \
            [f"{n} {words[k]}" for k, n in count.items() if n]
    return " · ".join(parts), any(count[k] for k in ("merged", "split", "mixed"))


# ============================================================================ next run
def copy_tally(text: str, number: int, axis: str, entries: Sequence[str]) -> Tuple[str, int]:
    """Add a copy of tally ``number`` (its F card and every modifier card) under the next
    free number of the same type, with its ``axis`` bin card set to ``entries``. MCNP then
    scores the new bins per history: exact errors."""
    from .. import deck
    card = AXIS_CARD.get(axis)
    if card is None:
        raise ValueError("only energy, time and cosine bins can be rebinned")
    b = deck.syntax.blocks(text)
    if b.data is None:
        raise ValueError("the deck has no data cards")
    fam = [c for c in deck.syntax.cards(b.lines, *b.data)
           if c.number == number and c.name in deck.TALLY_FAMILY]
    if not any(c.name == "F" for c in fam):
        raise ValueError(f"F{number} is not in the editor's deck")
    new_n = deck.next_tally_number(text, number % 10)
    head = re.compile(rf"^(\s*[*+]?[A-Za-z]+){number}(?=[\s:]|$)")
    copied = []
    for c in fam:
        if c.name == card:                        # the bin card is written afresh
            continue
        for i in range(c.start, c.end + 1):
            line = b.lines[i]
            copied.append(head.sub(rf"\g<1>{new_n}", line) if i == c.start else line)
    copied[0] = copied[0].rstrip() + f"   $ F{number} on other {card} bins"
    text = deck.syntax.splice(b, fam[-1].end + 1, copied)
    return deck.set_tally_card(text, [new_n], card, list(entries)), new_n
