"""Uniform random numbers for the arbitrary source: an (n, d) table, one row per particle and
one column per sampled variable. Every variable is sampled by inverting its CDF with its own
column, so a quasi-random sequence (Sobol, Halton) keeps its low discrepancy across the
variables, and a generator is the only source of randomness.

    GENERATORS                       key -> label
    uniforms(kind, n, d, seed, fn) -> (U, notes)

kind:
    pcg64 philox sfc64 mt19937      numpy's bit generators (pseudo-random)
    sobol / sobol-plain             Sobol' sequence, Owen-scrambled or not (scipy.stats.qmc)
    halton                          Halton sequence, scrambled
    lhs                             Latin hypercube (each column stratified in n strata)
    custom                          your function: "module:function" or "path/file.py:function",
                                    called as function(n, d, seed) -> array (n, d) in [0, 1)
"""
from __future__ import annotations

import importlib
import importlib.util
import os
import warnings
from typing import List, Optional, Tuple

import numpy as np

GENERATORS = {
    "pcg64": "PCG64 (numpy's default)",
    "philox": "Philox",
    "sfc64": "SFC64",
    "mt19937": "Mersenne Twister (MT19937)",
    "sobol": "Sobol' (scrambled)",
    "sobol-plain": "Sobol' (not scrambled)",
    "halton": "Halton (scrambled)",
    "lhs": "Latin hypercube",
    "custom": "Your function …",
}
QUASI = ("sobol", "sobol-plain", "halton")
_BIT = {"pcg64": np.random.PCG64, "philox": np.random.Philox, "sfc64": np.random.SFC64,
        "mt19937": np.random.MT19937}


def load(spec: str):
    """The function a "module:function" or "path/file.py:function" names."""
    spec = (spec or "").strip()
    if ":" not in spec:
        raise ValueError("your generator: module:function or path/to/file.py:function")
    mod, _, name = spec.rpartition(":")
    path = os.path.expanduser(mod)
    try:
        if path.endswith(".py"):
            if not os.path.isfile(path):
                raise ValueError(f"your generator: no file {path}")
            sp = importlib.util.spec_from_file_location(
                "mcnp_suite_user_rng_" + os.path.splitext(os.path.basename(path))[0], path)
            m = importlib.util.module_from_spec(sp)
            sp.loader.exec_module(m)
        else:
            m = importlib.import_module(mod)
    except ValueError:
        raise
    except Exception as err:                       # noqa: BLE001 - the user's code
        raise ValueError(f"your generator: can't load {mod} ({err})") from None
    fn = getattr(m, name, None)
    if not callable(fn):
        raise ValueError(f"your generator: {mod} has no function {name}")
    return fn


def uniforms(kind: str, n: int, d: int, seed: Optional[int] = None,
             fn: str = "") -> Tuple[np.ndarray, List[str]]:
    """n points in [0, 1)^d from the generator ``kind``."""
    kind = (kind or "pcg64").lower()
    n, d = int(n), int(d)
    notes: List[str] = []
    if d == 0:
        return np.zeros((n, 0)), notes
    if kind in _BIT:
        U = np.random.Generator(_BIT[kind](seed)).random((n, d))
    elif kind in ("sobol", "sobol-plain", "halton", "lhs"):
        from scipy.stats import qmc
        scramble = kind != "sobol-plain"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")               # scipy: n not a power of 2
            if kind.startswith("sobol"):
                U = qmc.Sobol(d, scramble=scramble, seed=seed).random(n)
                if n & (n - 1):
                    k = int(np.log2(n))
                    notes.append(f"Sobol' points are balanced in powers of 2: {2 ** k:,} or "
                                 f"{2 ** (k + 1):,} particles would keep it")
                if not scramble:
                    notes.append("not scrambled: the same points every time (the seed is "
                                 "not used), and the first is 0 in every column")
            elif kind == "halton":
                U = qmc.Halton(d, scramble=True, seed=seed).random(n)
            else:
                U = qmc.LatinHypercube(d, seed=seed).random(n)
        if kind in QUASI and d > 1:
            notes.append(f"{GENERATORS[kind]}: {d} dimensions, one per sampled variable in "
                         "the order they are sampled")
    elif kind == "custom":
        f = load(fn)
        try:
            U = np.asarray(f(n, d, seed), float)
        except Exception as err:                   # noqa: BLE001 - the user's code
            raise ValueError(f"your generator raised: {err}") from None
        if U.shape != (n, d):
            if U.shape == (n,) and d == 1:
                U = U[:, None]
            else:
                raise ValueError(f"your generator returned shape {U.shape}, not ({n}, {d})")
        if not np.isfinite(U).all() or (U < 0).any() or (U >= 1).any():
            raise ValueError("your generator's numbers must lie in [0, 1)")
        notes.append(f"numbers from {fn.strip()}")
    else:
        raise ValueError(f"random numbers: one of {', '.join(GENERATORS)}")
    return np.minimum(U, np.nextafter(1.0, 0.0)), notes
