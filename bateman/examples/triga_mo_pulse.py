"""Pulse activation of 1 g natural Mo in the UT Austin TRIGA, then 80 h of decay.

Data: ENDF/B-VIII.0 decay files from ``decay/`` and the tissue response from
``photon_xs/`` (both next to the package). Neutron cross sections come from the
OpenMC HDF5 library in $OPENMC_CROSS_SECTIONS; without it, uncomment the
one-group values below. Times in seconds, energies in eV.
"""
from pathlib import Path

import numpy as np

import bateman as bt

HERE = Path(__file__).parent
data = bt.OpenMCData()             # decay/ folder + $OPENMC_CROSS_SECTIONS (if set)
# No neutron library? Supply one-group cross sections [b] instead:
# data = bt.Stack(bt.ManualData().add_xs('Mo98', 'n,g', 0.13).add_xs('Mo100', 'n,g', 0.199),
#                 bt.OpenMCData(cross_sections=False))
spectrum = bt.NeutronSpectrum.from_csv(HERE / 'data' / 'ut_austin_triga_89group.csv',
                                       lower='lower', upper='upper', value='number_fraction',
                                       energy_units='MeV')
problem = bt.Problem(data, spectrum)

H = 3600.0
pulse = 0.012
sample = bt.composition({'Mo': 1.0})                          # 1 g natural Mo -> atoms
history = [bt.Irradiate.pulse(fluence=1e13, width=pulse), bt.Decay(80 * H)]
times = np.concatenate([np.linspace(0, pulse, 5), pulse + np.geomspace(1e-2, 80 * H, 150)])
result = problem.run(sample, history, times)

tissue = bt.Response.from_xs('Tissue')                      # photon_xs/Tissue.xs
t1h = pulse + H

print(result.network)
for nuc in ('Mo98', 'Mo100'):
    print(nuc, {bt.reactions.label(mt): v for mt, v in problem.one_group_xs(nuc).items() if v > 1e-6})
print(result.inventory(t1h).head(10))
print(result.contributors(t1h, quantity='dose', response=tissue, distance=100.0).head(10))
print(result.origins_of(t1h, quantity='dose', response=tissue, distance=100.0))

bins = np.arange(50e3, 3.0e6 + 1, 50e3)                       # 50 keV bins, upper edges
result.plot_concentration('atoms').show()
result.plot_concentration('activity').show()
result.plot_spectrum(fwhm=0.002).show()                       # frames over the time array
result.plot_histogram(bins).show()
result.plot_dose_rate(tissue, distance=100.0).show()
result.plot_contributors(t1h, quantity='dose', response=tissue, distance=100.0,
                         energy=(100e3, 200e3)).show()
result.plot_sankey().show()                                   # integrated to the last time
result.to_dataframe('activity').to_csv(HERE / 'mo_activity.csv', index=False)
