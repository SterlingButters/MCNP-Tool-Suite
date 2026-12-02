"""Benchmark the pin-cell example.

    python bench.py [cells_across] [smooth]
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tetforge as tf  # noqa: E402

ca = float(sys.argv[1]) if len(sys.argv) > 1 else 1
sm = int(sys.argv[2]) if len(sys.argv) > 2 else 1
here = os.path.dirname(os.path.abspath(__file__))
m = tf.load(os.path.join(here, "examples", "data", "pincell.3mf"))
t = time.time()               # first use compiles the kernels (cached on disk afterwards)
tf.mesh(m, h_max=6.0, cells_across=1, smooth=1, verbose=False)
print(f"warm-up (includes compilation on first ever run): {time.time() - t:.1f} s")
t = time.time()
M = tf.mesh(m, h_max=3.0, cells_across=ca, smooth=sm, verbose=False)
print(f"{time.time() - t:.1f} s  {M}")
print(M.summary())
print({k: round(v, 1) for k, v in M.stats["timings"].items()})
print(M.check())
