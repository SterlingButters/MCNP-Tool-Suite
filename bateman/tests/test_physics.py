"""Checks against closed-form Bateman solutions and hand calculations."""
import math

import numpy as np
import pytest
import scipy.sparse as sp

import bateman as bt
from bateman.solver import Reduction, cram48, expm_dense

H = 3600.0
LN2 = math.log(2)


def chain3(t_a, t_b, br=1.0):
    d = bt.ManualData()
    d.add_decay('Mo99', t_a, {'Tc99_m1': br, 'Tc99': 1 - br} if br < 1 else {'Tc99_m1': 1.0})
    d.add_decay('Tc99_m1', t_b, {'Tc99': 1.0})
    d.add_stable('Tc99')
    return d


def bateman_two(n0, l1, l2, br, t):
    return n0 * br * l1 / (l2 - l1) * (np.exp(-l1 * t) - np.exp(-l2 * t))


def test_two_member_chain_with_branching():
    d = chain3(65.94 * H, 6.0067 * H, br=0.8773)
    r = bt.Problem(d).run({'Mo99': 1e20}, [bt.Decay(200 * H)], points=80)
    l1, l2 = LN2 / (65.94 * H), LN2 / (6.0067 * H)
    t = r.times[1:]
    np.testing.assert_allclose(r['Mo99'][1:], 1e20 * np.exp(-l1 * t), rtol=1e-11)
    np.testing.assert_allclose(r['Tc99m'][1:], bateman_two(1e20, l1, l2, 0.8773, t), rtol=1e-9)
    np.testing.assert_allclose(r.atoms.sum(axis=1), 1e20, rtol=1e-12)   # atoms conserved
    # Tc-99m activity peaks ~22.8 h after separation (textbook value)
    fine = bt.Problem(d).run({'Mo99': 1e20}, [bt.Decay(48 * H)], times=np.linspace(0, 48 * H, 2881))
    t_peak = math.log(l2 / l1) / (l2 - l1)
    assert fine.times[np.argmax(fine.activity('Tc99m'))] == pytest.approx(t_peak, abs=60)


def test_extreme_stiffness_ns_to_gigayears():
    """1 ns and 1e9 y half-lives in one matrix, no special treatment."""
    d = bt.ManualData()
    d.add_decay('U238', 4.468e9 * 3.15576e7, {'Th234': 1.0})
    d.add_decay('Th234', 24.1 * 86400, {'Pa234_m1': 1.0})
    d.add_decay('Pa234_m1', 1e-9, {'U234': 1.0})
    d.add_decay('U234', 2.455e5 * 3.15576e7, {})
    r = bt.Problem(d).run({'U238': 1e24}, [bt.Decay(1 * 3.15576e7)], points=20)
    # After ~15 Th234 half-lives Th234 and Pa234m are in secular equilibrium with U238
    a, i, t = r.activity(), r.index_of, r.times[-1]
    l_u, l_th = LN2 / (4.468e9 * 3.15576e7), LN2 / (24.1 * 86400)
    a_th = 1e24 * l_u * l_th / (l_th - l_u) * (np.exp(-l_u * t) - np.exp(-l_th * t))
    assert a[-1, i['Th234']] == pytest.approx(a_th, rel=1e-9)
    assert a[-1, i['Pa234_m1']] == pytest.approx(a[-1, i['Th234']], rel=1e-9)
    np.testing.assert_allclose(r.atoms.sum(axis=1), 1e24, rtol=1e-10)


def test_irradiation_with_decay_analytic():
    """Target burn-up r=φσ plus product decay: N_p = N0 r/(λ-r)(e^{-rt}-e^{-λt})."""
    d = bt.ManualData()
    d.add_stable('Mo98')
    d.add_decay('Mo99', 65.94 * H, {'Tc99': 1.0})
    d.add_stable('Tc99')
    d.add_xs('Mo98', '(n,gamma)', 0.13)
    flux, n0 = 1e14, 1e22
    r = bt.Problem(d).run({'Mo98': n0}, [bt.Irradiate(10 * 86400, flux=flux)], points=40)
    rate = flux * 0.13e-24
    lam = LN2 / (65.94 * H)
    t = r.times
    np.testing.assert_allclose(r['Mo98'], n0 * np.exp(-rate * t), rtol=1e-12)
    np.testing.assert_allclose(r['Mo99'][1:],
                               n0 * rate / (lam - rate) * (np.exp(-rate * t[1:]) - np.exp(-lam * t[1:])),
                               rtol=1e-9)


def test_pulse_then_decay_matches_closed_form():
    d = bt.ManualData()
    d.add_stable('Au197')
    d.add_decay('Au198', 2.6941 * 86400, {'Hg198': 1.0})
    d.add_stable('Hg198')
    d.add_xs('Au197', 'n,g', 98.7)
    fluence, width = 1e13, 0.012
    r = bt.Problem(d).run({'Au197': 1e21},
                          [bt.Irradiate.pulse(fluence, width), bt.Decay(10 * 86400)], points=30)
    lam = LN2 / (2.6941 * 86400)
    rate = fluence / width * 98.7e-24
    n_eoi = 1e21 * rate / (lam - rate) * (np.expm1(-rate * width) - np.expm1(-lam * width))
    assert r.eoi == pytest.approx(width)
    assert r.state(width)[r.index_of['Au198']] == pytest.approx(n_eoi, rel=1e-9)
    assert r.activity('Au198')[-1] == pytest.approx(lam * n_eoi * np.exp(-lam * 10 * 86400), rel=1e-9)


def test_user_rates_override_and_step_xs():
    d = bt.ManualData().add_stable('Co59').add_decay('Co60', 5.2714 * 3.15576e7, {'Ni60': 1})
    d.add_stable('Ni60')
    rate = 3e-9   # per atom per second, e.g. from an MCNP FM tally
    r = bt.Problem(d).run({'Co59': 1e20}, [bt.Irradiate(1 * H, rates={'Co59': {'(n,gamma)': rate}})],
                          points=5)
    assert r['Co59'][-1] == pytest.approx(1e20 * math.exp(-rate * H), rel=1e-12)
    r2 = bt.Problem(d).run({'Co59': 1e20}, [bt.Irradiate(1 * H, flux=1e12, xs={'Co59': {102: 37.2}})],
                           points=5)
    assert r2['Co59'][-1] == pytest.approx(1e20 * math.exp(-1e12 * 37.2e-24 * H), rel=1e-12)


def test_short_lived_equilibrium_reduction():
    """QSS: A -> B (1 µs) -> {C 30%, D -> short E -> F 70%}."""
    d = bt.ManualData()
    d.add_decay('Cs137', 30.08 * 3.15576e7, {'Ba137_m1': 0.946, 'Ba137': 0.054})
    d.add_decay('Ba137_m1', 153.12, {'Ba137': 1.0}, photons=[(661.657e3, 0.8998)])
    d.add_stable('Ba137')
    full = bt.Problem(d).run({'Cs137': 1e20}, [bt.Decay(1 * 3.15576e7)], points=10)
    red = bt.Problem(d, short_lived=1 * H).run({'Cs137': 1e20}, [bt.Decay(1 * 3.15576e7)], points=10)
    np.testing.assert_allclose(red['Cs137'], full['Cs137'], rtol=1e-12)
    np.testing.assert_allclose(red['Ba137'][-1], full['Ba137'][-1], rtol=1e-9)
    # Ba-137m reconstructed in equilibrium -> 662 keV source survives the reduction
    assert red.activity('Ba137_m1')[-1] == pytest.approx(full.activity('Ba137_m1')[-1], rel=1e-6)


def test_reduction_branching_through_short_chain():
    # A -> S1 (short) -> S2 (short, 40%) / C (60%);  S2 -> D
    lam = np.array([1e-3, 1e6, 5e5, 0.0, 0.0])
    A = np.zeros((5, 5))
    A[0, 0] = -lam[0]; A[1, 0] = lam[0]
    A[1, 1] = -lam[1]; A[2, 1] = 0.4 * lam[1]; A[3, 1] = 0.6 * lam[1]
    A[2, 2] = -lam[2]; A[4, 2] = lam[2]
    red = Reduction(sp.csc_matrix(A), np.array([False, True, True, False, False]))
    Ar = red.A.toarray()                                # rows/cols A, C, D
    np.testing.assert_allclose(Ar[:, 0], [-1e-3, 0.6e-3, 0.4e-3], rtol=1e-12)
    np.testing.assert_allclose(Ar.sum(axis=0), 0, atol=1e-18)   # conservation
    n_full = red.expand_state(np.array([1.0, 0.5, 0.5]), 5)
    assert n_full[1] == pytest.approx(1e-3 / 1e6)          # λ_A N_A / λ_S1
    assert n_full.sum() == pytest.approx(2.0, rel=1e-14)   # in-transit atoms not double counted


def test_cram_matches_expm_on_mild_system():
    rng = np.random.default_rng(1)
    n = 12
    A = np.zeros((n, n))
    lam = 10 ** rng.uniform(-6, -2, n)
    for i in range(n - 1):
        A[i, i] = -lam[i]
        A[i + 1, i] = lam[i]
    n0 = rng.uniform(0, 1, n)
    for dt in (1.0, 1e3, 1e5):
        np.testing.assert_allclose(cram48(sp.csc_matrix(A), n0, dt), expm_dense(A, n0, dt),
                                   rtol=1e-10, atol=1e-14)


def test_sparse_path_matches_dense(monkeypatch):
    import bateman.solver as s
    d = chain3(65.94 * H, 6.0067 * H, 0.8773)
    dense = bt.Problem(d).run({'Mo99': 1.0}, [bt.Decay(50 * H)], points=5)
    monkeypatch.setattr(s, 'DENSE_LIMIT', 0)
    sparse = bt.Problem(d).run({'Mo99': 1.0}, [bt.Decay(50 * H)], points=5)
    np.testing.assert_allclose(sparse.atoms, dense.atoms, rtol=1e-12, atol=1e-30)


def test_reaction_products_and_gas():
    d = bt.ManualData().add_stable('Al27', 'He4').add_decay('Na24', 14.997 * H, {'Mg24': 1})
    d.add_stable('Mg24').add_xs('Al27', '(n,a)', 0.1)
    net = bt.Problem(d, track_gas=True).network({'Al27': 1.0}, [bt.Irradiate(1, flux=1e14)])
    assert {'Al27', 'Na24', 'Mg24', 'He4'} <= set(net.nuclides)
    from bateman.reactions import CHANNELS
    assert CHANNELS[25].residual('Mo100') == 'Zr94'      # (n,3na): 3n + alpha
    assert CHANNELS[16].residual('Mo100') == 'Mo99'
    assert CHANNELS[103].residual('Fe56') == 'Mn56'
    assert bt.mt_of('n,gamma') == bt.mt_of('(n,γ)') == bt.mt_of('ng') == 102
    assert bt.mt_of('(n,alpha)') == 107 and bt.mt_of('n,2n') == 16


def test_isomer_branching_and_pruning():
    d = bt.ManualData()
    d.add_stable('Ag109', 'Cd110')
    d.add_decay('Ag110', 24.56, {'Cd110': 0.997, 'Pd110': 0.003})
    d.add_decay('Ag110_m1', 249.83 * 86400, {'Cd110': 0.9867, 'Ag110': 0.0133})
    d.add_stable('Pd110')
    d.add_xs('Ag109', 'n,g', 90.0)
    d.set_products('Ag109', 'n,g', {'Ag110': 0.95, 'Ag110_m1': 0.05})
    r = bt.Problem(d).run({'Ag109': 1e20}, [bt.Irradiate(1, flux=1e10)], points=3)
    made = r['Ag110'][-1] + r['Ag110_m1'][-1] + r['Cd110'][-1] + r['Pd110'][-1]
    assert r['Ag110_m1'][-1] / made == pytest.approx(0.05, rel=1e-3)
    # A tight cutoff removes the reaction path entirely
    net = bt.Problem(d, cutoff=1e-3).network({'Ag109': 1.0}, [bt.Irradiate(1, flux=1e10)])
    assert 'Ag110_m1' not in net.nuclides


def test_flux_profile_preserves_fluence():
    t = np.linspace(0, 0.05, 51)
    phi = 1e15 * np.exp(-0.5 * ((t - 0.025) / 0.005) ** 2)
    steps = bt.flux_profile(t, phi)
    assert sum(s.fluence for s in steps) == pytest.approx(np.trapezoid(phi, t), rel=1e-12)


def test_composition_natural_molybdenum():
    atoms = bt.composition({'Mo': 1.0})
    assert sum(atoms.values()) == pytest.approx(6.02214076e23 / 95.95, rel=2e-3)
    assert atoms['Mo98'] / sum(atoms.values()) == pytest.approx(0.2429, rel=1e-2)
    assert bt.composition({'Co59': 1}, units='mol')['Co59'] == pytest.approx(6.02214076e23)


def test_dose_rate_single_line():
    d = bt.ManualData().add_decay('Co60', 5.2714 * 3.15576e7, {'Ni60': 1.0},
                                  photons=[(1173.228e3, 0.9985), (1332.492e3, 0.999826)])
    d.add_stable('Ni60')
    r = bt.Problem(d).run({'Co60': 1e18}, [bt.Decay(1)], points=2)
    resp = bt.Response.from_mu_en([1.0, 1.5], [0.0296, 0.0270], energy_units='MeV')
    a = r.activity('Co60')[0]
    expected = 0
    for e, i in ((1.173228, 0.9985), (1.332492, 0.999826)):
        mu = math.exp(np.interp(math.log(e), np.log([1.0, 1.5]), np.log([0.0296, 0.0270])))
        expected += a * i * e * mu * 1.602176634e-13 * 1e3
    expected /= 4 * math.pi * 100.0 ** 2
    assert r.dose_rate(resp, distance=100.0)[1][-1] == pytest.approx(expected * math.exp(-LN2 / (5.2714 * 3.15576e7)), rel=1e-9)


def test_broadening_preserves_area():
    grid = np.geomspace(1e3, 2e6, 50000)
    dens = bt.broaden([140.5e3, 661.7e3], [10.0, 3.0], grid, fwhm=0.003)
    assert np.trapezoid(dens, grid) == pytest.approx(13.0, rel=1e-4)
    dens2 = bt.broaden([661.7e3], [1.0], grid, fwhm=bt.geb(-0.0001, 0.002, 0.5))
    assert np.trapezoid(dens2, grid) == pytest.approx(1.0, rel=1e-4)


def test_exact_state_between_output_points():
    d = chain3(65.94 * H, 6.0067 * H, 0.8773)
    r = bt.Problem(d).run({'Mo99': 1e20}, [bt.Decay(100 * H)], points=7)
    l1, l2 = LN2 / (65.94 * H), LN2 / (6.0067 * H)
    n = r.state(13.7 * H)
    assert n[r.index_of['Tc99_m1']] == pytest.approx(bateman_two(1e20, l1, l2, 0.8773, 13.7 * H), rel=1e-10)
    # extrapolation past the last decay step
    n = r.state(150 * H)
    assert n[r.index_of['Mo99']] == pytest.approx(1e20 * math.exp(-l1 * 150 * H), rel=1e-10)
    inv = r.inventory(13.7 * H)
    assert list(inv.index[:2]) == ['Mo-99', 'Tc-99m']
