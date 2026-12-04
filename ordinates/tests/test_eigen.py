"""k-eigenvalue by power iteration (``eigenvalue``): a bare one-group cube against
diffusion theory, the growth of k with size, and a warm start (the depletion planner's
guess from its last step)."""
import math

import numpy as np
import pytest

import ordinates as od

XS = od.MGXS([[0.5]], np.array([[[[0.4]]]]), nu_sigma_f=np.array([[0.12]]),
             chi=np.array([[1.0]]), bounds=np.array([10, 1e-6]))      # k_inf = 1.2


def cube(L, n=8):
    e = np.linspace(0, L, n + 1)
    return od.Grid(e, e, e)


def diffusion_k(L):
    D, sa = 1 / (3 * 0.5), 0.1
    Le = L + 2 * 0.7104 / 0.5                       # extrapolated size
    return 1.2 / (1 + D / sa * 3 * (math.pi / Le) ** 2)


def test_bare_cube_against_diffusion_and_warm_start():
    small, big = (od.eigenvalue(cube(L), XS, quad="qr2x2") for L in (20, 40))
    assert small.converged and big.converged
    assert small.k < big.k < 1.2                    # leakage falls with size
    for r, L in ((small, 20), (big, 40)):
        assert r.k == pytest.approx(diffusion_k(L), rel=0.1)   # (coarse: 2.5-5 cm cells)
    again = od.eigenvalue(cube(40), XS, quad="qr2x2", k0=big.k, phi0=big.solution.scalar())
    assert again.outers <= 2 and again.k == pytest.approx(big.k, rel=1e-4)


def test_no_fission_is_refused():
    xs = od.MGXS([[0.5]], np.array([[[[0.4]]]]), bounds=np.array([10, 1e-6]))
    with pytest.raises(ValueError, match="fissile"):
        od.eigenvalue(cube(10, 4), xs, quad="qr2x2")
