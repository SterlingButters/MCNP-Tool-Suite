"""Neutron reaction channels: MT numbers, labels and residual nuclides."""
from __future__ import annotations

from dataclasses import dataclass

from . import nuclides

# Light ejectiles: symbol -> (Z, A, GNDS name or None for the neutron)
_LIGHT = {'n': (0, 1, None), 'p': (1, 1, 'H1'), 'd': (1, 2, 'H2'),
          't': (1, 3, 'H3'), 'h': (2, 3, 'He3'), 'a': (2, 4, 'He4')}


@dataclass(frozen=True)
class Channel:
    """A neutron-induced transmutation channel."""
    mt: int
    label: str
    ejectiles: tuple[str, ...]          # light particles emitted, e.g. ('n', 'n')

    def residual(self, target: str) -> str:
        """Ground-state residual nucleus of ``target`` for this channel."""
        if self.mt == FISSION:
            raise ValueError('Fission has no single residual nucleus')
        z, a, _ = nuclides.zam(target)
        dz = sum(_LIGHT[e][0] for e in self.ejectiles)
        da = sum(_LIGHT[e][1] for e in self.ejectiles)
        z_r, a_r = z - dz, a + 1 - da
        if z_r < 1 or a_r < z_r:
            raise ValueError(f'{self.label} on {target} gives an impossible residual')
        return nuclides.gnds(z_r, a_r)

    def light_products(self) -> list[str]:
        """Charged light products (for gas-production tracking)."""
        return [_LIGHT[e][2] for e in self.ejectiles if e != 'n']


FISSION = 18

# MT -> (label, ejectiles). Summed MTs are used (103 = sum of 600-649, etc.);
# the OpenMC backend builds them from partials when only partials are present.
_TABLE = {
    # (n,n') leaves the nuclide itself: a channel only where data split it over isomers
    # (e.g. In-115 -> In-115m), when the products say so
    4: ("(n,n')", 'n'),
    11: ('(n,2nd)', 'nnd'), 16: ('(n,2n)', 'nn'), 17: ('(n,3n)', 'nnn'),
    22: ('(n,na)', 'na'), 23: ('(n,n3a)', 'naaa'), 24: ('(n,2na)', 'nna'),
    25: ('(n,3na)', 'nnna'), 28: ('(n,np)', 'np'), 29: ('(n,n2a)', 'naa'),
    30: ('(n,2n2a)', 'nnaa'), 32: ('(n,nd)', 'nd'), 33: ('(n,nt)', 'nt'),
    34: ('(n,n3He)', 'nh'), 35: ('(n,nd2a)', 'ndaa'), 36: ('(n,nt2a)', 'ntaa'),
    37: ('(n,4n)', 'nnnn'), 41: ('(n,2np)', 'nnp'), 42: ('(n,3np)', 'nnnp'),
    44: ('(n,n2p)', 'npp'), 45: ('(n,npa)', 'npa'),
    102: ('(n,gamma)', ''), 103: ('(n,p)', 'p'), 104: ('(n,d)', 'd'),
    105: ('(n,t)', 't'), 106: ('(n,3He)', 'h'), 107: ('(n,a)', 'a'),
    108: ('(n,2a)', 'aa'), 109: ('(n,3a)', 'aaa'), 111: ('(n,2p)', 'pp'),
    112: ('(n,pa)', 'pa'), 113: ('(n,t2a)', 'taa'), 114: ('(n,d2a)', 'daa'),
    115: ('(n,pd)', 'pd'), 116: ('(n,pt)', 'pt'), 117: ('(n,da)', 'da'),
    152: ('(n,5n)', 'nnnnn'), 153: ('(n,6n)', 'nnnnnn'), 154: ('(n,2nt)', 'nnt'),
    155: ('(n,ta)', 'ta'), 156: ('(n,4np)', 'nnnnp'), 157: ('(n,3nd)', 'nnnd'),
    158: ('(n,nda)', 'nda'),
    FISSION: ('fission', ''),
}

CHANNELS: dict[int, Channel] = {
    mt: Channel(mt, label, tuple(ej)) for mt, (label, ej) in _TABLE.items()}
TRANSMUTATION_MTS = tuple(mt for mt in CHANNELS if mt != FISSION)

_ALIASES = {'ng': 102, 'ny': 102, 'nγ': 102, 'gamma': 102, 'capture': 102,
            'nf': FISSION, 'f': FISSION, 'fission': FISSION, 'nalpha': 107,
            'nhe3': 106, 'n3he': 106}
_BY_KEY = {label.strip('()').replace(',', '').lower(): mt
           for mt, (label, _) in _TABLE.items()}


def mt_of(reaction) -> int:
    """MT number from an int or a label such as ``'(n,gamma)'``, ``'n,g'``, ``'ng'``."""
    if isinstance(reaction, int):
        if reaction not in CHANNELS:
            raise ValueError(f'MT {reaction} is not a supported transmutation channel')
        return reaction
    key = str(reaction).lower().replace(' ', '').replace('(', '').replace(')', '').replace(',', '')
    key = key.replace('alpha', 'a')
    if key in _ALIASES:
        return _ALIASES[key]
    if key in _BY_KEY:
        return _BY_KEY[key]
    if key.isdigit():
        return mt_of(int(key))
    raise ValueError(f'Unknown reaction {reaction!r}')


def label(mt: int) -> str:
    """A reaction's name for its MT number."""
    return CHANNELS[mt].label if mt in CHANNELS else f'MT{mt}'
