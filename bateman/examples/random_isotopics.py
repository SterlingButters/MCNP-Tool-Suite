"""Random, complicated initial isotopics drawn from the real decay library.

Picks unstable nuclides (ground and metastable states) from decay/ across the
whole chart, spread over half-lives from seconds to gigayears, and gives each
a log-uniform random atom count.
"""
import math

import numpy as np

import bateman as bt


def random_isotopics(n=150, seed=0, atoms=(1e10, 1e20), half_life=(1.0, 1e17),
                     data=None):
    """{nuclide: atoms} with ``n`` unstable nuclides, half-lives in ``half_life`` [s]."""
    data = data or bt.OpenMCData(cross_sections=False)
    lib = data._decay_lib
    candidates = []
    for nuc in lib.index:
        d = lib.decay(nuc)
        if d is not None and not d.stable and half_life[0] <= d.half_life <= half_life[1]:
            candidates.append((nuc, d.half_life))
    rng = np.random.default_rng(seed)
    # stratify by log half-life so short, medium and very long lives all appear
    candidates.sort(key=lambda x: x[1])
    bins = np.array_split(np.arange(len(candidates)), n)
    picks = [candidates[rng.choice(b)][0] for b in bins if len(b)]
    lo, hi = math.log10(atoms[0]), math.log10(atoms[1])
    return {nuc: float(10 ** rng.uniform(lo, hi)) for nuc in picks}


if __name__ == '__main__':
    initial = random_isotopics(n=150, seed=42)
    print(len(initial), 'nuclides, e.g.', list(initial.items())[:5])
    problem = bt.Problem(bt.OpenMCData(cross_sections=False))
    times = np.geomspace(1, 10 * 3.15576e7, 120)            # 1 s to 10 y
    result = problem.run(initial, [bt.Decay(times[-1])], times)
    print(result.network)
    print(result.inventory(86400.0).head(10))
    result.plot_concentration('activity').show()
