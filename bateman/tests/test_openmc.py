"""Runs only where OpenMC's Python package is importable."""
import numpy as np
import pytest

od = pytest.importorskip('openmc.data')

import bateman as bt


def test_hdf5_library_and_redundant_mt(tmp_path):
    grid = np.geomspace(1e-5, 2e7, 500)
    nuc = od.IncidentNeutron('Mo98', 42, 98, 0, 97.1, [294 * od.K_BOLTZMANN])
    nuc.energy['294K'] = grid

    def add(mt, y, i=0):
        rx = od.Reaction(mt)
        xs = od.Tabulated1D(grid[i:], y[i:])
        xs._threshold_idx = i
        rx.xs['294K'] = xs
        nuc.reactions[mt] = rx

    add(2, np.full(grid.size, 5.0))
    add(102, 0.13 * np.sqrt(0.0253 / grid))
    i = np.searchsorted(grid, 1e6)
    y = np.where(grid > 1e6, 0.01, 0.0)
    add(600, y, i)
    add(601, y, i)                       # MT 103 is only available as partials
    nuc.export_to_hdf5(str(tmp_path / 'Mo98.h5'), 'w')
    (tmp_path / 'cross_sections.xml').write_text(
        '<?xml version="1.0"?>\n<cross_sections>\n'
        '  <library materials="Mo98" path="Mo98.h5" type="neutron"/>\n</cross_sections>\n')

    data = bt.OpenMCData(cross_sections=tmp_path / 'cross_sections.xml')
    xs = data.cross_sections('Mo98')
    assert set(xs) == {102, 103}
    assert bt.NeutronSpectrum.monoenergetic(0.0253).collapse(xs[102]) == pytest.approx(0.13, rel=1e-4)
    assert bt.NeutronSpectrum.monoenergetic(14.1, 'MeV').collapse(xs[103]) == pytest.approx(0.02)
