"""
Numba is required: the hot loops in ``_kernels.py`` are compiled to machine code the first
time they run and cached on disk (``__pycache__``), so later runs start immediately.
"""
from __future__ import annotations

try:
    import numba  # noqa: F401
    from numba import njit, prange  # noqa: F401
except ImportError as e:            # pragma: no cover - depends on the environment
    raise ImportError("tetforge needs Numba:  conda install numba   (or  pip install numba)") from e
