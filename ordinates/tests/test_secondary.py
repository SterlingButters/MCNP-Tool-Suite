"""Secondary photons in coupled problems: production importance, births (they add up to
the response's photon part, which the forward solve gives independently), the direct /
through-photons split of the neutron importance, the breakdown by reaction, PIKMT weights
and card, and weight windows coarsened in energy."""
import os

import numpy as np
import pytest

import ordinates as od
from ordinates import secondary as S

# two neutron groups (fast, slow) and two photon groups (hard, soft)
NB = np.array([20.0, 0.1, 1e-11])
PB = np.array([10.0, 1.0, 0.01])


def _xs(prod_shield, prod_det=0.0):
    """Material 0: a shield that makes photons; 1: the detector region."""
    st = np.array([[0.30, 0.60, 0.10, 0.40],
                   [0.20, 0.40, 0.05, 0.20]])
    ss = np.zeros((2, 1, 4, 4))
    for m, scale in ((0, 1.0), (1, 0.6)):
        ss[m, 0, 0, 0], ss[m, 0, 0, 1], ss[m, 0, 1, 1] = 0.15 * scale, 0.08 * scale, 0.45 * scale
        ss[m, 0, 2, 2], ss[m, 0, 2, 3], ss[m, 0, 3, 3] = 0.03 * scale, 0.04 * scale, 0.10 * scale
    ss[0, 0, :2, 2:] = prod_shield
    ss[1, 0, :2, 2:] = prod_det
    return od.MGXS(st, ss, particles=["n", "n", "p", "p"],
                   particle_bounds={"n": NB, "p": PB})


PROD = np.array([[0.020, 0.010],           # fast neutrons: hard and soft photons
                 [0.004, 0.030]])          # slow neutrons: mostly soft


def _problem():
    x = np.linspace(0.0, 30.0, 61)
    big = np.array([-500.0, 500.0])
    mat = np.where(0.5 * (x[1:] + x[:-1]) < 24.0, 0, 1)
    grid = od.Grid(x, big, big, mat)
    xs = _xs(PROD)
    src = od.volume_source(np.arange(4), np.array([1.0, 0.0, 0.0, 0.0]))
    return grid, xs, src


def test_births_add_up_to_the_photon_response():
    grid, xs, src = _problem()
    det = grid.mat == 1
    tal = od.cell_flux("photons", det, particle="p")
    f = od.forward(grid, xs, [src], [tal], quad="s8", tol=1e-9, normalize=False)
    w = od.weight_windows(grid, xs, [src], [tal], method="cadis", quad="s8", tol=1e-9)
    adj = w.adjoint.scalar()
    b = S.births(xs, grid, f.solution.scalar(), adj)
    response = f.tallies["photons"].value                 # photon flux in the detector
    q = od.modes._sources(grid, xs, [src], od.make_quadrature("s8"), True)
    adj_estimate = float((q.per_cell * adj).sum())          # <q_n, φ†_n>
    assert b["total"] == pytest.approx(response, rel=0.03)
    assert adj_estimate == pytest.approx(response, rel=0.03)
    assert b["total"] == pytest.approx(b["by_n"].sum()) == pytest.approx(b["by_p"].sum())
    assert b["per_cell"][~det].sum() > 0                    # born in the shield too
    # importance per neutron collision: the photons it makes, at their importance
    I, per = S.production_importance(xs, grid, adj)
    assert I.shape == (2, grid.ncell)
    m = grid.mat[10]
    assert I[:, 10] == pytest.approx(PROD @ adj[2:, 10])
    assert per[:, 10] == pytest.approx(I[:, 10] / xs.sigma_t[m, :2])


def test_direct_and_through_photons():
    grid, xs, src = _problem()
    det = grid.mat == 1
    # a response of neutrons and photons both (a total dose, say)
    q_adj = sum(od.modes.adjoint_source(od.cell_flux(k, det, particle=k), grid, xs)[0]
                for k in ("n", "p"))
    adjoint = od.solve(od.Problem(grid, xs, od.make_quadrature("s8"), source=q_adj),
                       adjoint=True, tol=1e-9)
    assert S.source_parts(adjoint.problem) == (True, True)
    d = S.direct(adjoint, tol=1e-9)
    full, direct = adjoint.scalar(), d.scalar()
    assert np.allclose(direct[2:], 0.0)                     # photons make no neutrons
    via = full[:2] - direct[:2]
    assert (via >= -1e-12 * full[:2].max()).all() and via.sum() > 0
    # the split carries over to the response
    q = od.modes._sources(grid, xs, [src], od.make_quadrature("s8"), True).per_cell
    f = od.forward(grid, xs, [src], [od.cell_flux("n", det, particle="n"),
                                     od.cell_flux("p", det, particle="p")],
                   quad="s8", tol=1e-9, normalize=False)
    assert float((q[:2] * direct[:2]).sum()) == pytest.approx(f.tallies["n"].value, rel=0.03)
    assert float((q[:2] * via).sum()) == pytest.approx(f.tallies["p"].value, rel=0.03)
    # a photon-only response has no direct part
    wp = od.weight_windows(grid, xs, [src], [od.cell_flux("p", det, particle="p")],
                           method="cadis", quad="s8", tol=1e-9)
    assert S.source_parts(wp.adjoint.problem) == (False, True) and S.direct(wp.adjoint) is None


def test_reactions_and_pikmt():
    grid, xs, src = _problem()
    det = grid.mat == 1
    tal = od.cell_flux("photons", det, particle="p")
    f = od.forward(grid, xs, [src], [tal], quad="s8", tol=1e-9, normalize=False)
    adj = od.weight_windows(grid, xs, [src], [tal], quad="s8", tol=1e-9).adjoint.scalar()
    # the shield's production split into two "reactions": 1 makes the hard photons,
    # 2 the soft ones (barns at one atom per b·cm: the matrices themselves)
    hard = np.array([[PROD[0, 0], 0.0], [PROD[1, 0], 0.0]])
    soft = PROD - hard
    frac = np.zeros((grid.ncell, 2))
    frac[np.arange(grid.ncell), grid.mat] = 1.0
    A, F = S.part_sums(f.solution.scalar(), adj, grid, xs, frac)
    rows = S.reactions([("26056", 0, 1.0, {4001: hard, 102001: soft})], A, F)
    b = S.births(xs, grid, f.solution.scalar(), adj)
    assert rows[("26056", 4001)][0] + rows[("26056", 102001)][0] == pytest.approx(b["total"])
    w = S.pikmt(rows, floor=1e-3, all_reactions={"26056": [4001, 102001, 16001]})
    pm = w["26056"]
    hard_imp = rows[("26056", 4001)][0] / rows[("26056", 4001)][1]
    soft_imp = rows[("26056", 102001)][0] / rows[("26056", 102001)][1]
    assert hard_imp > soft_imp                              # hard photons get through
    assert pm[4001] == 1.0 and pm[102001] == pytest.approx(max(soft_imp / hard_imp, 1e-3))
    assert pm[16001] == 1.0                                 # never made here: left fair
    card = S.pikmt_card(w, {"26056": "26056.80c"}, unbiased=["8016.80c"])
    text = " ".join(card)
    assert text.startswith("PIKMT 26056.80c 3 ") and text.endswith("8016.80c 0")
    assert all(len(ln) <= 80 for ln in card)


def test_coarsened_windows():
    rng = np.random.default_rng(3)
    base = rng.uniform(1, 2, 50)
    # groups 0-1 alike, 2-3-4 alike, 5 different
    imp = np.stack([base, base * 1.01, base * 30, base * 31, base * 29, base * 1000])
    lower = 1.0 / imp
    bounds = np.array([20, 10, 5, 1, 0.1, 1e-3, 1e-9])
    low, nb, members = od.coarsen(lower, bounds, 3)
    assert members == [[0, 1], [2, 3, 4], [5]]
    assert nb.tolist() == [20, 5, 1e-3, 1e-9]
    assert low[1] == pytest.approx(1.0 / imp[2:5].mean(0))   # harmonic mean of the bounds
    same, nb2, _ = od.coarsen(lower, bounds, 10)
    assert same is lower and nb2 is bounds or np.array_equal(nb2, bounds)


BIG = os.environ.get("ORDINATES_ACE_DIR", "")


@pytest.mark.skipif(not os.path.exists(os.path.join(BIG, "92235.710nc")),
                    reason="set ORDINATES_ACE_DIR to a folder with 92235.710nc")
def test_production_by_reaction_adds_up():
    from ordinates import ace, collapse as C
    t = ace.read(os.path.join(BIG, "92235.710nc"))
    m = C.collapse_neutron(t, od.neutron_groups(12), 1, None, od.photon_groups(8))
    assert len(m.production_by) == int(t.nxs[6]) or len(m.production_by) > 10
    total = sum(m.production_by.values())
    assert total == pytest.approx(m.production, rel=1e-10, abs=1e-14)
    assert all(k > 1000 for k in m.production_by)          # MTRP identifiers (e.g. 102001)
