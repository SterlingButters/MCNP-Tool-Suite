"""bateman — activation and decay with reaction-rate terms in the Bateman matrix.

Quick start::

    import bateman as bt

    data = bt.OpenMCData(decay='endf/decay', cross_sections='cross_sections.xml')
    spectrum = bt.NeutronSpectrum.from_csv('triga.csv', value='Number Fraction',
                                           energy_units='MeV')
    problem = bt.Problem(data, spectrum)
    times = np.geomspace(1e-3, 80 * 3600, 200)                     # seconds
    result = problem.run(bt.composition({'Mo': 1.0}),            # 1 g natural Mo
                         [bt.Irradiate.pulse(1e13, 0.012), bt.Decay(80 * 3600)], times)
    result.plot_concentration('activity').show()
"""
from .data import DecayData, DecayMode, ManualData, NuclearData, OpenMCData, Stack
from .network import Network, build_network
from .nuclides import from_zaid, name, pretty, zaid, zam
from .problem import (Decay, Irradiate, Problem, atomic_mass, composition, flux_profile,
                      natural_abundance)
from .reactions import mt_of
from .response import Response, broaden, geb
from .result import Result
from .solver import cram48, expm_dense
from .spectrum import CrossSection, NeutronSpectrum

Cool = Decay

__all__ = [
    'CrossSection', 'Cool', 'Decay', 'DecayData', 'DecayMode', 'Irradiate', 'ManualData',
    'Network', 'NeutronSpectrum', 'NuclearData', 'OpenMCData', 'Problem', 'Response',
    'Result', 'Stack', 'atomic_mass', 'broaden', 'build_network', 'composition', 'cram48',
    'expm_dense', 'flux_profile', 'from_zaid', 'geb', 'mt_of', 'name', 'natural_abundance',
    'pretty', 'zaid', 'zam',
]
__version__ = '0.1.0'
