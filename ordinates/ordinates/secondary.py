"""Secondary photons in a coupled neutron-photon problem: what they are worth to a
response, where the response's photons are born, and MCNP photon-production biasing
(PIKMT) from that.

With φ†γ the photon adjoint flux (importance) of a response, φn the forward neutron flux
and P_m(g→g') the photons a neutron makes per unit flux in material m (the n→γ block of
the coupled set, isotropic):

    production importance   I(g, r)     = Σ_g' P(g→g') φ†γ(g', r)
                            I / Σt      = the importance of the photons one neutron
                                          collision makes
    births                  B(g, g', r) = φn(g, r) P(g→g') φ†γ(g', r) V(r)
                            Σ B         = the response's photon part, <q_γ, φ†γ>

The coupled adjoint already puts I into the neutron importance (the n→γ block is
transposed): φ†n = φ†n,direct + φ†n,via. ``direct`` solves the adjoint again with the
neutron part of its source only, which separates the two.

PIKMT samples the photon-production reaction of a nuclide with probability ∝ pmt × σ
instead of σ. ``pikmt`` sets pmt ∝ the mean importance of a reaction's photons where the
problem's neutrons make them (its births / its photon count), scaled to 1 for the
nuclide's best reaction and floored, so that every reaction stays possible: MCNP drops
reactions a PIKMT entry doesn't list, and unlisted nuclides make no photons at all, so
the card lists every nuclide of the problem (those not biased with ipik = 0).
"""
from __future__ import annotations

from dataclasses import replace
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np


def _groups(xs):
    n = xs.groups_of("n")[0]
    p = xs.groups_of("p")[0]
    if not n.size or not p.size:
        raise ValueError("secondary photons need a coupled neutron-photon set")
    return n, p


def production(xs) -> np.ndarray:
    """(M, Gn, Gp) photons made per unit neutron flux in each material (1/cm)."""
    n, p = _groups(xs)
    return xs.sigma_s[:, 0][:, n][:, :, p]


def production_importance(xs, mesh, adjoint_phi: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """(I, I / Σt): (Gn, cells) the importance the photons made per unit neutron flux
    carry, and per neutron collision."""
    n, p = _groups(xs)
    P = production(xs)
    ap = adjoint_phi[p]
    I = np.zeros((n.size, mesh.ncell))
    for m in np.unique(mesh.mat):
        c = mesh.mat == m
        I[:, c] = P[m] @ ap[:, c]
    st = xs.sigma_t[mesh.mat][:, n].T
    with np.errstate(divide="ignore", invalid="ignore"):
        per = np.where(st > 0, I / st, 0.0)
    return I, per


def births(xs, mesh, forward_phi: np.ndarray, adjoint_phi: np.ndarray) -> dict:
    """Where and from what the response's photons are born: per cell (cells,), by the
    parent neutron's group (Gn,) and by the photon's group (Gp,), and the total (the
    response's photon part)."""
    n, p = _groups(xs)
    P = production(xs)
    fn, ap = forward_phi[n], adjoint_phi[p]
    V = mesh.volume
    per_cell = np.zeros(mesh.ncell)
    by_n = np.zeros(n.size)
    by_p = np.zeros(p.size)
    for m in np.unique(mesh.mat):
        c = mesh.mat == m
        q = P[m].T @ fn[:, c]                          # (Gp, cells): photons made
        contrib = q * ap[:, c] * V[c][None, :]
        per_cell[c] = contrib.sum(0)
        by_p += contrib.sum(1)
        by_n += (fn[:, c] * (P[m] @ ap[:, c]) * V[c][None, :]).sum(1)
    return {"per_cell": per_cell, "by_n": by_n, "by_p": by_p, "total": float(per_cell.sum())}


def direct(adjoint, **solve_options):
    """The adjoint solved again with the photon part of its source taken out: the neutron
    importance that doesn't go through photons. None when the source has no neutron part
    (all the importance comes through photons)."""
    from .solver import solve
    prob = adjoint.problem
    n, p = _groups(prob.xs)

    def keep_n(a):
        if a is None:
            return None
        a = np.array(a, copy=True)
        a[p] = 0.0
        return a
    src = keep_n(prob.source)
    mom, unc = keep_n(prob.moments), keep_n(prob.uncollided)
    if not any(a is not None and np.any(a) for a in (src, mom, unc)):
        return None
    return solve(replace(prob, source=src, moments=mom, uncollided=unc), adjoint=True,
                 **solve_options)


def source_parts(prob) -> Tuple[bool, bool]:
    """(has a neutron part, has a photon part) of an adjoint problem's source."""
    n, p = _groups(prob.xs)
    parts = [a for a in (prob.source, prob.moments, prob.uncollided) if a is not None]
    return (any(np.any(a[n]) for a in parts), any(np.any(a[p]) for a in parts))


# ------------------------------------------------------------------ by part
def part_sums(forward_phi: np.ndarray, adjoint_phi: np.ndarray, mesh, xs,
              fractions: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """(A, F) per base material b: A[b] (Gn, Gp) = Σ_r f_b(r) V φn(g) φ†γ(g'), F[b] (Gn,) =
    Σ_r f_b(r) V φn(g); f_b(r) the volume fraction of base material b in cell r
    (``fractions`` (cells, B)). A births / count of a nuclide's reaction in b is then
    N ⟨σ, A[b]⟩ / N Σ_g F[b](g) Σ_g' σ(g, g')."""
    n, p = _groups(xs)
    fn, ap = forward_phi[n], adjoint_phi[p]
    V = mesh.volume
    B = fractions.shape[1]
    A = np.zeros((B, n.size, p.size))
    F = np.zeros((B, n.size))
    for b in range(B):
        w = fractions[:, b] * V
        on = w > 0
        if not on.any():
            continue
        A[b] = (fn[:, on] * w[on]) @ ap[:, on].T
        F[b] = (fn[:, on] * w[on]).sum(1)
    return A, F


def reactions(parts: Iterable[Tuple[str, int, float, Dict[int, np.ndarray]]],
              A: np.ndarray, F: np.ndarray) -> Dict[Tuple[str, int], Tuple[float, float]]:
    """{(nuclide, reaction): (births, photons made)} summed over the base materials the
    nuclide is in. ``parts``: (nuclide, base material index, atoms/b·cm, its production
    by reaction {MTRP: (Gn, Gp) barns})."""
    out: Dict[Tuple[str, int], List[float]] = {}
    for nuc, b, atoms, by in parts:
        for r, sig in by.items():
            births_ = atoms * float((sig * A[b]).sum())
            count = atoms * float((F[b][:, None] * sig).sum())
            acc = out.setdefault((nuc, int(r)), [0.0, 0.0])
            acc[0] += births_
            acc[1] += count
    return {k: (v[0], v[1]) for k, v in out.items()}


def pikmt(rows: Dict[Tuple[str, int], Tuple[float, float]], floor: float = 1e-3,
          all_reactions: Optional[Dict[str, Sequence[int]]] = None) -> Dict[str, Dict[int, float]]:
    """{nuclide: {reaction: pmt}}: pmt ∝ births / photons made (the mean importance of the
    reaction's photons), 1 for the nuclide's best, at least ``floor``. A reaction the
    problem's neutrons never make (count 0) gets 1: it costs nothing and stays fair.
    ``all_reactions``: every reaction of each nuclide (so none is left off the card)."""
    by_nuc: Dict[str, Dict[int, Tuple[float, float]]] = {}
    for (nuc, r), v in rows.items():
        by_nuc.setdefault(nuc, {})[r] = v
    for nuc, rs in (all_reactions or {}).items():
        for r in rs:
            by_nuc.setdefault(nuc, {}).setdefault(int(r), (0.0, 0.0))
    out = {}
    for nuc, rs in by_nuc.items():
        mean = {r: (b / c) if c > 0 else None for r, (b, c) in rs.items()}
        top = max((v for v in mean.values() if v is not None and v > 0), default=0.0)
        if top <= 0:
            out[nuc] = {r: 1.0 for r in rs}
            continue
        out[nuc] = {r: 1.0 if v is None else max(float(v / top), floor)
                    for r, v in sorted(mean.items())}
    return out


def pikmt_tokens(weights: Dict[str, Dict[int, float]], names: Dict[str, str],
                 unbiased: Sequence[str] = ()) -> List[str]:
    """The PIKMT card's entries: each biased nuclide (by its target identifier
    ``names[nuclide]``) with every reaction and its pmt; ``unbiased`` identifiers with
    ipik = 0 (their photons are made as usual)."""
    items: List[str] = []
    for nuc, rs in weights.items():
        items += [names.get(nuc, nuc), str(len(rs))]
        for r, w in rs.items():
            items += [str(r), f"{w:.4g}"]
    for ident in unbiased:
        items += [ident, "0"]
    return items


def pikmt_card(weights: Dict[str, Dict[int, float]], names: Dict[str, str],
               unbiased: Sequence[str] = ()) -> List[str]:
    """PIKMT card lines (``pikmt_tokens`` wrapped)."""
    from .mcnpio import _wrap
    return _wrap("PIKMT", pikmt_tokens(weights, names, unbiased))
