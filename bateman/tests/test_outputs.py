"""Histograms, contributors, origin tracing, integrated flows and figures."""
import math

import numpy as np
import pytest

import bateman as bt

H = 3600.0
LN2 = math.log(2)


@pytest.fixture
def mo_co():
    """Natural Mo + Co59 pulse-activated, with typed-in data."""
    d = bt.ManualData()
    d.add_decay('Mo99', 65.94 * H, {'Tc99_m1': 0.876, 'Tc99': 0.124},
                photons=[(739.5e3, 0.121), (181.1e3, 0.060)])
    d.add_decay('Tc99_m1', 6.0067 * H, {'Tc99': 1.0}, photons=[(140.511e3, 0.885)])
    d.add_decay('Tc99', 2.111e5 * 3.15576e7, {'Ru99': 1.0})
    d.add_decay('Co60', 5.2714 * 3.15576e7, {'Ni60': 1.0},
                photons=[(1173.2e3, 0.9985), (1332.5e3, 0.9998)])
    d.add_stable('Mo92', 'Mo94', 'Mo95', 'Mo96', 'Mo97', 'Mo98', 'Mo100', 'Ru99', 'Ni60', 'Co59')
    d.add_xs('Mo98', 'n,g', 0.13).add_xs('Co59', 'n,g', 37.2)
    times = np.array([0.0, 0.012, 60.0, H, 6 * H, 24 * H, 80 * H])
    r = bt.Problem(d).run(bt.composition({'Mo': 1.0, 'Co59': 1e-3}),
                          [bt.Irradiate.pulse(1e13, 0.012), bt.Decay(80 * H)], times)
    return r


def test_outputs_exactly_at_requested_times(mo_co):
    np.testing.assert_array_equal(mo_co.times, [0.0, 0.012, 60.0, H, 6 * H, 24 * H, 80 * H])
    assert mo_co.atoms.shape == (7, len(mo_co.nuclides))


def test_origin_columns_sum_and_attribute(mo_co):
    r = mo_co
    np.testing.assert_allclose(r.atoms_by_origin.sum(axis=2), r.atoms)
    k_co, k_mo98 = r.origins.index('Co59'), r.origins.index('Mo98')
    i_co60, i_tc = r.index_of['Co60'], r.index_of['Tc99_m1']
    assert r.atoms_by_origin[-1, i_co60, k_co] == pytest.approx(r.atoms[-1, i_co60])
    assert r.atoms_by_origin[-1, i_tc, k_mo98] == pytest.approx(r.atoms[-1, i_tc])
    assert r.atoms_by_origin[-1, i_tc, k_co] == 0.0


def test_histogram_bins_lines_exactly(mo_co):
    t, upper, vals = mo_co.histogram([150e3, 200e3, 1e6, 1.2e6, 2e6], [H])
    act = mo_co.state(H) * mo_co._lam
    a = lambda n: act[mo_co.index_of[n]]
    np.testing.assert_allclose(vals[0], [
        a('Tc99_m1') * 0.885,                      # (0, 150] keV
        a('Mo99') * 0.060,                         # (150, 200]
        a('Mo99') * 0.121,                         # (200, 1000]
        a('Co60') * 0.9985,                        # (1000, 1200]
        a('Co60') * 0.9998], rtol=1e-12)           # (1200, 2000]


def test_histogram_flux_and_dose(mo_co):
    resp = bt.Response.from_mu_en([0.01, 10.0], [4.5, 0.02])
    _, _, emis = mo_co.histogram([2e6], [H])
    _, _, flux = mo_co.histogram([2e6], [H], quantity='flux', distance=50.0)
    assert flux[0, 0] == pytest.approx(emis[0, 0] / (4 * math.pi * 2500))
    _, _, dose = mo_co.histogram([2e6], [H], quantity='dose', response=resp, distance=100.0)
    _, total = mo_co.dose_rate(resp, [H], distance=100.0)
    assert dose[0, 0] == pytest.approx(total[0])
    with pytest.raises(ValueError):
        mo_co.histogram([2e6], quantity='dose')


def test_contributors_and_origins(mo_co):
    top = mo_co.contributors(24 * H, energy=(1e6, 2e6))
    assert list(top['nuclide']) == ['Co-60']
    assert 'Co-59 100.0%' in top['from_initial'][0]
    low = mo_co.contributors(24 * H, energy=(100e3, 200e3))
    assert set(low['nuclide']) == {'Tc-99m', 'Mo-99'}
    org = mo_co.origins_of(24 * H, energy=(100e3, 200e3), group='element')
    assert org['origin'][0] == 'Mo' and org['fraction'][0] == pytest.approx(1.0)
    assert org['initial_mass_g'][0] == pytest.approx(1.0)
    total = mo_co.contributors(24 * H)['fraction'].sum()
    assert total == pytest.approx(1.0)


def test_flows_match_closed_form():
    d = bt.ManualData().add_decay('Sr90', 100.0, {'Y90': 1.0}).add_stable('Y90')
    r = bt.Problem(d).run({'Sr90': 1e10}, [bt.Decay(1000.0)], [0, 250.0, 1000.0])
    f = r.flows(250.0)
    assert f['atoms'][0] == pytest.approx(1e10 * (1 - 2 ** -2.5), rel=1e-10)
    f = r.flows()                                   # default: last output time
    assert f['atoms'][0] == pytest.approx(1e10 * (1 - 2 ** -10), rel=1e-10)


def test_flows_include_reactions_and_losses():
    d = bt.ManualData().add_stable('Co59').add_decay('Co60', 5.27 * 3.15576e7, {'Ni60': 1})
    d.add_stable('Ni60').add_decay('Cf252', 8.3e7, {'Cm248': 0.969, None: 0.031})
    d.add_stable('Cm248')
    rate = 1e-6
    r = bt.Problem(d).run({'Co59': 1e12, 'Cf252': 1e12},
                          [bt.Irradiate(100.0, rates={'Co59': {'n,g': rate}})], [100.0])
    f = r.flows()
    rx = f[(f['source'] == 'Co59') & (f['target'] == 'Co60')]
    assert rx['atoms'].iloc[0] == pytest.approx(1e12 * (1 - math.exp(-rate * 100)), rel=1e-9)
    assert (f['target'] == 'lost (manual)').any()        # spontaneous fission branch


def test_every_figure_builds(mo_co):
    resp = bt.Response.from_mu_en([0.01, 10.0], [4.5, 0.02])
    figs = [mo_co.plot_concentration(), mo_co.plot_concentration('activity'),
            mo_co.plot_lines(H), mo_co.plot_spectrum(), mo_co.plot_histogram([200e3, 1e6, 2e6]),
            mo_co.plot_dose_rate(resp, distance=100.0),
            mo_co.plot_dose_rate(resp, by='origin', group='element'),
            mo_co.plot_contributors(H, quantity='dose', response=resp, energy=(1e5, 2e6)),
            mo_co.plot_sankey()]
    assert len(figs[3].frames) == len(mo_co.times)
    assert figs[-1].data[0].type == 'sankey'
