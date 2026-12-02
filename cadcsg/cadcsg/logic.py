"""
Boolean minimisation for CAD -> CSG.

A solid is known by its sign vectors: ON = the sign vectors (over the solid's
own surfaces) of the space cells inside it, OFF = those of the cells outside it.
Every other vector does not occur in the domain, so it is a don't-care.  We
look for a short expression that is true on ON and false on OFF:

1. expand every ON vector into a prime implicant (drop literals while the cube
   still misses every OFF vector),
2. choose a small set of primes covering ON (greedy set cover),
3. factor the sum of products into nested AND / OR,
4. also try "body minus holes": M and not(H1) and not(H2) ..., where M is the
   literals shared by every ON vector and the H are cubes covering the OFF
   vectors inside M; keep whichever form is shorter.

Expression trees: ("lit", j, sign) | ("and", [..]) | ("or", [..]) | ("not", tree)
with j an index into the solid's surface list and sign -1 / +1.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

Cube = Dict[int, int]            # literal index -> required sign


class NotSeparable(ValueError):
    """Some sign vector occurs both inside and outside the solid."""

    def __init__(self, vectors):
        super().__init__(f"{len(vectors)} sign vector(s) occur both inside and outside")
        self.vectors = vectors


def _unique_rows(A: np.ndarray) -> np.ndarray:
    if A.size == 0:
        return A.reshape(0, A.shape[1] if A.ndim == 2 else 0)
    return np.unique(A, axis=0)


def check_separable(on: np.ndarray, off: np.ndarray) -> None:
    """Raise ValueError when the same sign vector is both in and out of a solid (the surfaces
    can't tell them apart)."""
    if on.size == 0 or off.size == 0:
        return
    both = {tuple(r) for r in on.tolist()} & {tuple(r) for r in off.tolist()}
    if both:
        raise NotSeparable(sorted(both))


def expand(m: np.ndarray, off: np.ndarray, order: Sequence[int]) -> Cube:
    """Prime implicant grown from minterm m, dropping literals in ``order``."""
    n = m.size
    fixed = np.ones(n, bool)
    if off.shape[0] == 0:
        return {}
    mism = (off != m).sum(axis=1)                 # per OFF row: fixed literals that differ
    if (mism == 0).any():
        raise NotSeparable([tuple(m.tolist())])
    for i in order:
        differs = off[:, i] != m[i]
        # dropping i is safe if every row that literal i separates is separated twice
        if np.all(mism[differs] >= 2):
            fixed[i] = False
            mism = mism - differs
    return {int(i): int(m[i]) for i in np.nonzero(fixed)[0]}


def covers(cube: Cube, rows: np.ndarray) -> np.ndarray:
    """Which sign vectors a cube (fixed surface signs) covers."""
    ok = np.ones(rows.shape[0], bool)
    for i, s in cube.items():
        ok &= rows[:, i] == s
    return ok


def minimise(on: np.ndarray, off: np.ndarray, prefer_keep: Optional[np.ndarray] = None,
             tries: int = 3, seed: int = 0) -> List[Cube]:
    """Small sum of products: list of cubes covering every ON row and no OFF row.

    ``prefer_keep`` (per literal, higher = keep) biases which literals survive,
    e.g. real faces of the solid over auxiliary planes.
    """
    on = _unique_rows(np.asarray(on, np.int8))
    off = _unique_rows(np.asarray(off, np.int8))
    check_separable(on, off)
    n = on.shape[1]
    if on.shape[0] == 0:
        return []
    if off.shape[0] == 0:
        return [{}]                                    # true everywhere it matters
    keep = np.zeros(n) if prefer_keep is None else np.asarray(prefer_keep, float)
    rng = np.random.default_rng(seed)
    primes: List[Cube] = []
    seen = set()
    for m in on:
        # literal strength: OFF rows it separates from m (weak ones are dropped first)
        strength = (off != m).sum(axis=0) + 1e6 * keep
        orders = [np.argsort(strength, kind="stable"), np.argsort(-strength, kind="stable")]
        for _ in range(max(0, tries - 2)):
            orders.append(rng.permutation(n))
        for order in orders:
            c = expand(m, off, order)
            k = tuple(sorted(c.items()))
            if k not in seen:
                seen.add(k)
                primes.append(c)
    cov = np.array([covers(c, on) for c in primes])          # primes x ON
    chosen: List[int] = []
    left = np.ones(on.shape[0], bool)
    while left.any():
        gain = (cov & left).sum(axis=1)
        best = int(np.max(gain))
        cand = [i for i in range(len(primes)) if gain[i] == best]
        i = min(cand, key=lambda j: len(primes[j]))
        chosen.append(i)
        left &= ~cov[i]
    # drop cubes made redundant by later picks
    for i in list(chosen):
        others = [j for j in chosen if j != i]
        if others and cov[others].any(axis=0).all():
            chosen.remove(i)
    return [primes[i] for i in chosen]


# --------------------------------------------------------------------------
# factoring and size
# --------------------------------------------------------------------------
def lit(j: int, s: int):
    """A literal: surface ``j`` on side ``s``."""
    return ("lit", int(j), int(s))


def factor(cubes: List[Cube]):
    """Algebraic factoring of a sum of products into an AND/OR tree."""
    cubes = [dict(c) for c in cubes]
    if not cubes:
        return ("or", [])                                    # false
    if any(len(c) == 0 for c in cubes):
        return ("and", [])                                   # true
    if len(cubes) == 1:
        c = cubes[0]
        items = [lit(j, s) for j, s in sorted(c.items())]
        return items[0] if len(items) == 1 else ("and", items)
    common = set(cubes[0].items())
    for c in cubes[1:]:
        common &= set(c.items())
    if common:
        rest = [{j: s for j, s in c.items() if (j, s) not in common} for c in cubes]
        inner = factor(rest)
        items = [lit(j, s) for j, s in sorted(common)]
        if inner == ("and", []):
            return items[0] if len(items) == 1 else ("and", items)
        return ("and", items + [inner])
    counts: Dict[Tuple[int, int], int] = {}
    for c in cubes:
        for kv in c.items():
            counts[kv] = counts.get(kv, 0) + 1
    (j, s), k = max(counts.items(), key=lambda kv: (kv[1], -kv[0][0]))
    if k < 2:
        return ("or", [factor([c]) for c in cubes])
    with_l = [{a: b for a, b in c.items() if a != j} for c in cubes if c.get(j) == s]
    without = [c for c in cubes if c.get(j) != s]
    left = _flatten(("and", [lit(j, s), factor(with_l)]))
    if not without:
        return left
    right = factor(without)
    items = [left] + (right[1] if right[0] == "or" else [right])
    return ("or", items)


def _flatten(t):
    if t[0] in ("and", "or"):
        items = []
        for x in t[1]:
            x = _flatten(x)
            if x[0] == t[0]:
                items.extend(x[1])
            elif x == ("and", []) and t[0] == "and":
                continue
            else:
                items.append(x)
        if len(items) == 1:
            return items[0]
        return (t[0], items)
    if t[0] == "not":
        return ("not", _flatten(t[1]))
    return t


def size(t) -> int:
    """Literal count plus one per operator group (a proxy for length)."""
    if t[0] == "lit":
        return 1
    if t[0] == "not":
        return 1 + size(t[1])
    return sum(size(x) for x in t[1]) + (1 if t[0] == "or" and len(t[1]) > 1 else 0)


def literals(t) -> List[Tuple[int, int]]:
    """The literals of a Boolean expression tree."""
    if t[0] == "lit":
        return [(t[1], t[2])]
    if t[0] == "not":
        return literals(t[1])
    out = []
    for x in t[1]:
        out.extend(literals(x))
    return out


def evaluate(t, rows: np.ndarray) -> np.ndarray:
    """Truth of a tree on sign vectors (rows x literals)."""
    if t[0] == "lit":
        return rows[:, t[1]] == t[2]
    if t[0] == "not":
        return ~evaluate(t[1], rows)
    if t[0] == "and":
        out = np.ones(rows.shape[0], bool)
        for x in t[1]:
            out &= evaluate(x, rows)
        return out
    out = np.zeros(rows.shape[0], bool)
    for x in t[1]:
        out |= evaluate(x, rows)
    return out


def best_expression(on: np.ndarray, off: np.ndarray, prefer_keep=None):
    """Shortest of: factored sum of products, or body-minus-holes."""
    on = _unique_rows(np.asarray(on, np.int8))
    off = _unique_rows(np.asarray(off, np.int8))
    sop = _flatten(factor(minimise(on, off, prefer_keep)))
    best = sop
    # body minus holes: M = literals constant over ON that still exclude something
    const = np.all(on == on[0], axis=0)
    M = {int(j): int(on[0, j]) for j in np.nonzero(const)[0]}
    if M:
        inside = covers(M, off)
        holes_off = off[inside]                     # outside cells within the body
        if 0 < holes_off.shape[0]:
            try:
                holes = minimise(holes_off, on, prefer_keep)
                body_cubes = minimise(on, off[~inside], prefer_keep) if (~inside).any() else [{}]
                body = _flatten(factor(body_cubes)) if body_cubes != [{}] else ("and", [])
                parts = ([body] if body != ("and", []) else []) + \
                    [("not", _flatten(factor([h]))) for h in holes]
                cand = _flatten(("and", parts)) if len(parts) > 1 else parts[0]
                if size(cand) < size(sop) and np.array_equal(evaluate(cand, on), np.ones(len(on), bool)) \
                        and not evaluate(cand, off).any():
                    best = cand
            except Exception:
                pass
    assert evaluate(best, on).all() and not evaluate(best, off).any()
    return best


def render(t, name, top: bool = True) -> str:
    """MCNP geometry text.  ``name(j, sign)`` gives the literal text, e.g. '-12'."""
    if t[0] == "lit":
        return name(t[1], t[2])
    if t[0] == "not":
        inner = t[1]
        if inner[0] == "lit":                       # #(single literal) is just the flip
            return name(inner[1], -inner[2])
        return "#(" + render(inner, name, top=True) + ")"
    if t[0] == "and":
        return " ".join(render(x, name, top=False) for x in t[1])
    s = ":".join(render(x, name, top=False) for x in t[1])
    return s if top else "(" + s + ")"
