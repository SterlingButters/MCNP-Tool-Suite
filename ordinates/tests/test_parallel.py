"""MPI over directions (ordinates.parallel): mirror families stay on one rank, the work is
dealt out evenly, and a run on three ranks gives the serial answers (forward with GMRES +
DSA and with source iteration, surface and point tallies, upscatter, one-sided and
two-sided mirrors, CADIS windows)."""
import os
import shutil
import subprocess
import sys

import numpy as np
import pytest

import ordinates as od
from ordinates import parallel
from ordinates import quadrature as Q

HERE = os.path.dirname(os.path.abspath(__file__))


def test_families_and_shares():
    q = Q.make("qr4x4")
    m = q.mirror()
    assert (parallel.families(m, []) == np.arange(q.n)).all()     # no mirrors: one each
    fam = parallel.families(m, [0, 2])
    for i in range(q.n):                                  # a direction and its x / z images
        assert fam[i] == fam[m[i, 0]] == fam[m[i, 2]]
    assert len(set(fam)) == q.n // 4
    parts = [parallel.share(fam, ranks=3, me=r) for r in range(3)]
    assert (sum(p.astype(int) for p in parts) == 1).all()           # each direction once
    sizes = [int(p.sum()) for p in parts]
    assert max(sizes) - min(sizes) <= 4                              # one family apart
    for p in parts:                                                   # families not split
        assert all(p[i] == p[m[i, 0]] == p[m[i, 2]] for i in range(q.n))
    assert parallel.size() == 1 and parallel.comm() is None


def test_same_answers_on_three_ranks(tmp_path):
    pytest.importorskip("mpi4py")
    exe = shutil.which("mpiexec") or os.path.join(os.path.dirname(sys.executable), "mpiexec")
    if not os.path.exists(exe):
        pytest.skip("mpiexec not found")
    script = os.path.join(HERE, "data", "mpi_check.py")
    env = dict(os.environ, PYTHONPATH=os.path.dirname(HERE) + os.pathsep
               + os.environ.get("PYTHONPATH", ""), NUMBA_NUM_THREADS="1")
    subprocess.run([exe, "-n", "3", sys.executable, script, str(tmp_path / "mpi.npz"), "mpi"],
                   check=True, env=env, timeout=900)
    sys.path.insert(0, os.path.dirname(script))
    try:
        import mpi_check
    finally:
        sys.path.pop(0)
    ref = mpi_check.problems()
    got = np.load(tmp_path / "mpi.npz")
    assert int(got["ranks"]) == 3
    for k, v in ref.items():
        assert np.allclose(got[k], v, rtol=1e-12, atol=1e-300), k
