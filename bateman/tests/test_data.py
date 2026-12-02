"""Naming, cross-section collapse and data-backend adapters."""
import json
import math
from pathlib import Path

import numpy as np
import pytest

import bateman as bt
from bateman.spectrum import CrossSection, group_average

DATA = Path(__file__).parent / 'data'


# ------------------------------------------------------------------ names
def test_names_and_zaids():
    for spelling in ('Tc99_m1', 'Tc-99m', 'tc99m', 'Tc99m1', 'TC 99m', 43499, '43499.80c'):
        assert bt.name(spelling) == 'Tc99_m1'
    assert bt.name('Mo-99') == bt.name(42099) == bt.name('42099.80c') == 'Mo99'
    assert bt.name('Ag110m2') == 'Ag110_m2'
    assert bt.zaid('Tc99_m1') == 43499 and bt.zaid('Ag110_m2') == 47610
    assert bt.pretty('Ag110_m1') == 'Ag-110m'
    assert bt.from_zaid(26000) == (26, 0, 0)


def test_metastable_zaids_match_original_lookup_table():
    """The 738-entry table from the original script, decoded algorithmically."""
    table = json.loads((DATA / 'mcnp_metastable_zaids.json').read_text())
    for zaid, zam in table.items():
        assert bt.from_zaid(int(zaid)) == tuple(zam), zaid
        assert bt.zaid(bt.name(int(zaid))) == int(zaid)


def test_symbols_match_periodictable():
    import periodictable
    from bateman.nuclides import SYMBOLS
    for el in periodictable.elements:
        if 0 < el.number <= 118:
            assert SYMBOLS[el.number] == el.symbol


# ------------------------------------------------------------------ collapse
def test_group_average_exact_for_linear_and_1v():
    e = np.array([1.0, 3.0, 10.0])
    s = np.array([2.0, 4.0, 4.0])
    avg = group_average(e, s, [1.0, 2.0, 5.0, 10.0])
    np.testing.assert_allclose(avg, [2.5, (3.5 * 1 + 4 * 2) / 3, 4.0])
    # 1/v extension below the data: ∫_a^b c E^-1/2 dE = 2c(√b-√a)
    avg = group_average(np.array([1.0, 2.0]), np.array([1.0, 1.0 / math.sqrt(2)]), [0.25, 1.0])
    assert avg[0] == pytest.approx(2 * (1 - 0.5) / 0.75)
    # 1/E weighting of a constant is the constant
    np.testing.assert_allclose(group_average(e, np.full(3, 7.0), [1, 4, 10], '1/E'), 7.0)


def test_spectrum_collapse_and_units():
    edges_mev = [1e-11, 1e-6, 1.0, 20.0]
    spec = bt.NeutronSpectrum(edges_mev, [0.5, 0.3, 0.2], energy_units='MeV')
    assert spec.edges[-1] == 20e6
    const = CrossSection([1e-5, 2e7], [3.0, 3.0])
    assert spec.collapse(const) == pytest.approx(3.0, rel=1e-12)
    # threshold reaction above 1 MeV only sees the top group
    thr = CrossSection([1e6, 1e6 + 1, 2e7], [0.0, 0.1, 0.1])
    assert spec.collapse(thr) == pytest.approx(0.2 * 0.1, rel=1e-6)
    # a threshold reaction whose first tabulated point is non-zero stays zero below it
    thr2 = CrossSection([1.2e6, 2e7], [0.02, 0.02])
    assert spec.collapse(thr2) == pytest.approx(0.2 * 0.02 * (2e7 - 1.2e6) / (2e7 - 1e6), rel=1e-9)
    assert bt.NeutronSpectrum.monoenergetic(0.0253).collapse(thr2) == 0.0
    mono = bt.NeutronSpectrum.monoenergetic(14.1, 'MeV')
    assert mono.collapse(thr) == pytest.approx(0.1)


def test_triga_spectrum_csv():
    path = Path(__file__).parents[1] / 'examples' / 'data' / 'ut_austin_triga_89group.csv'
    spec = bt.NeutronSpectrum.from_csv(path, lower='lower', upper='upper',
                                       value='number_fraction', energy_units='MeV')
    assert spec.edges.size == 90 and spec.edges[0] == pytest.approx(1e-4)
    # 1/v capture: σ(E) = σ0 √(0.0253/E)
    e = np.geomspace(1e-5, 2e7, 2000)
    sig = CrossSection(e, 1.0 * np.sqrt(0.0253 / e))
    val = spec.collapse(sig)
    assert 0.05 < val < 1.0


# ------------------------------------------------------------------ chain XML backend
CHAIN = """<?xml version="1.0"?>
<depletion_chain>
  <nuclide name="Ag109" reactions="2">
    <reaction type="(n,gamma)" Q="0" target="Ag110" branching_ratio="0.95"/>
    <reaction type="(n,gamma)" Q="0" target="Ag110_m1" branching_ratio="0.05"/>
  </nuclide>
  <nuclide name="Ag110" half_life="24.56" decay_modes="2">
    <decay type="beta-" target="Cd110" branching_ratio="0.997"/>
    <decay type="ec/beta+" target="Pd110" branching_ratio="0.003"/>
    <source type="discrete" particle="photon">
      <parameters>657760.0 818000.0 0.0013546 0.0000846</parameters>
    </source>
  </nuclide>
  <nuclide name="Cf252" half_life="8.3e7" decay_modes="2">
    <decay type="alpha" target="Cm248" branching_ratio="0.969"/>
    <decay type="sf" branching_ratio="0.031"/>
    <source type="mixture" particle="photon">
      <pair probability="1.0"><dist type="tabular" interpolation="histogram">
        <parameters>1e5 1e6 2e6 1e-9 1e-9 0.0</parameters></dist></pair>
    </source>
  </nuclide>
  <nuclide name="U235" reactions="1">
    <reaction type="fission" Q="1.9e8"/>
    <neutron_fission_yields>
      <energies>0.0253 500000.0</energies>
      <fission_yields energy="0.0253"><products>I135 Xe135</products><data>0.06 0.002</data></fission_yields>
      <fission_yields energy="500000.0"><products>I135 Xe135</products><data>0.05 0.003</data></fission_yields>
    </neutron_fission_yields>
  </nuclide>
  <nuclide name="U238" reactions="1">
    <reaction type="fission" Q="1.9e8"/>
    <neutron_fission_yields parent="U235"/>
  </nuclide>
  <nuclide name="Cd110"/>
</depletion_chain>
"""


def test_chain_backend(tmp_path):
    path = tmp_path / 'chain.xml'
    path.write_text(CHAIN)
    data = bt.OpenMCData(decay=path, cross_sections=False)
    ag = data.decay('Ag110')
    lam = math.log(2) / 24.56
    np.testing.assert_allclose(ag.line_intensity, [0.0013546 / lam, 0.0000846 / lam])
    assert {m.daughter for m in ag.modes} == {'Cd110', 'Pd110'}
    assert data.decay('Cd110').stable
    cf = data.decay('Cf252')
    assert any(m.daughter is None for m in cf.modes)          # sf: loss only
    assert cf.continua and cf.continua[0].interpolation == 'histogram'
    assert data.reaction_products('Ag109', 102) == [('Ag110', 0.95), ('Ag110_m1', 0.05)]
    assert data.fission_yields('U235', 0.0253)['I135'] == 0.06
    assert data.fission_yields('U235', 1e6)['I135'] == 0.05
    assert data.fission_yields('U238', 0.0253)['I135'] == 0.06   # parent reference


def test_stack_overrides(tmp_path):
    path = tmp_path / 'chain.xml'
    path.write_text(CHAIN)
    manual = bt.ManualData().add_decay('Ag110', 30.0, {'Cd110': 1.0})
    stack = bt.Stack(manual, bt.OpenMCData(decay=path, cross_sections=False))
    assert stack.decay('Ag110').half_life == 30.0
    assert stack.decay('Cf252').half_life == pytest.approx(8.3e7)


# ------------------------------------------------------------------ native ENDF reader
# Reference values below were checked against openmc.data.Decay on the same files.
ENDF = DATA / 'decay'


def test_endf_reader_real_files():
    data = bt.OpenMCData(decay=ENDF, cross_sections=False)
    mo = data.decay('Mo99')
    assert mo.half_life == pytest.approx(237513.6)                       # ENDF/B-VIII.0 value
    br = {m.daughter: m.branching_ratio for m in mo.modes}
    assert br['Tc99_m1'] == pytest.approx(0.8788641) and br['Tc99'] == pytest.approx(0.1211359)
    i = np.argmin(abs(mo.line_energy - 739.5e3))
    assert mo.line_intensity[i] == pytest.approx(0.1212, rel=0.02)     # absolute per decay
    tc = data.decay('Tc99_m1')
    i = np.argmin(abs(tc.line_energy - 140.511e3))
    assert tc.line_intensity[i] == pytest.approx(0.885, rel=0.01)
    co = data.decay('Co60')
    big = sorted(co.line_intensity)[-2:]
    assert big[0] == pytest.approx(0.9985, rel=1e-3) and big[1] == pytest.approx(0.99988, rel=1e-3)
    cu = data.decay('Cu64')            # ENDF already lists 511 keV: must not be added twice
    near = abs(cu.line_energy - 511e3) < 2e3
    assert near.sum() == 1 and cu.line_intensity[near][0] == pytest.approx(0.352, rel=0.01)
    cf = data.decay('Cf252')
    assert {m.daughter for m in cf.modes} == {'Cm248', None}             # sf: loss only
    assert data.decay('Mo98').stable
    assert data.decay('Ni64') is None                                    # no file -> None


def test_endf_numbers():
    from bateman.endf import _float, decay_modes
    assert _float(' 1.234567+8') == 1.234567e8
    assert _float('-1.2-3') == -1.2e-3
    assert _float(' 2.37384E+5') == 2.37384e5
    assert decay_modes(1.0) == ['beta-'] and decay_modes(1.5) == ['beta-', 'n']
    assert decay_modes(10.0) == ['unknown']


def test_photon_xs_responses():
    tissue = bt.Response.from_xs('Tissue', DATA / 'photon_xs')
    lead = bt.Response.from_xs('Pb', DATA / 'photon_xs')
    assert lead.name == 'Pb' and lead.units == 'Gy·cm²'
    # last column is E·μen/ρ in rad·cm²: check against E × μen/ρ column at 1 MeV
    raw = np.loadtxt(DATA / 'photon_xs' / 'Tissue.xs', delimiter=',')
    k = np.argmin(abs(raw[:, 0] - 1.0))
    expected = raw[k, 0] * raw[k, 2] * 1.602176634e-13 * 1e3          # Gy·cm²
    assert tissue(raw[k, 0] * 1e6) == pytest.approx(expected, rel=1e-4)
    assert set(bt.Response.available(DATA / 'photon_xs')) == {'82', 'Tissue'}
