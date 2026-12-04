"""Native readers for ENDF-6 radioactive decay data (MF=8, MT=457) and fission
product yields (MF=8, MT=454 / 459).

No OpenMC needed. Follows ENDF-102 and matches openmc.data.Decay: discrete
line intensities are multiplied by the spectrum's discrete normalization FD,
so they are absolute photons per decay. ``read_nfy`` follows
openmc.data.FissionProductYields (OpenMC, MIT licence: see LICENSE-OpenMC in this
package), without the uncertainties.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from . import nuclides

# RTYP digit -> (name, ΔA, ΔZ); None = no single daughter (sf, unknown)
_MODES = {0: ('gamma', 0, 0), 1: ('beta-', 0, 1), 2: ('ec/beta+', 0, -1), 3: ('IT', 0, 0),
          4: ('alpha', -4, -2), 5: ('n', -1, 0), 6: ('sf', None, None), 7: ('p', -1, -1),
          8: ('e-', 0, 0), 9: ('xray', 0, 0), 10: ('unknown', None, None)}
_RADIATION = {0: 'gamma', 1: 'beta-', 2: 'ec/beta+', 4: 'alpha', 5: 'n', 6: 'sf', 7: 'p',
              8: 'e-', 9: 'xray', 10: 'anti-neutrino', 11: 'neutrino'}


def _float(field: str) -> float:
    s = field.strip()
    if not s:
        return 0.0
    try:
        return float(s)
    except ValueError:
        pass
    # ENDF shorthand: 1.234567+8, -1.2-3 (exponent sign without 'E')
    for i in range(len(s) - 1, 0, -1):
        if s[i] in '+-' and s[i - 1] not in 'eE':
            return float(s[:i] + 'e' + s[i:])
    raise ValueError(f'bad ENDF number {field!r}')


class _Cursor:
    def __init__(self, lines):
        self.lines, self.i = lines, 0

    def _fields(self):
        line = self.lines[self.i].ljust(66)
        self.i += 1
        return [line[k:k + 11] for k in range(0, 66, 11)]

    def cont(self):
        f = self._fields()
        return (_float(f[0]), _float(f[1]), int(_float(f[2])), int(_float(f[3])),
                int(_float(f[4])), int(_float(f[5])))

    def values(self, n):
        out = []
        while len(out) < n:
            out.extend(_float(x) for x in self._fields())
        return out[:n]

    def list_record(self):
        head = self.cont()
        return head, self.values(head[4])

    def tab1(self):
        head = self.cont()
        nr, npts = head[4], head[5]
        interp = [int(v) for v in self.values(2 * nr)]
        xy = np.array(self.values(2 * npts)).reshape(-1, 2)
        return head, interp[1::2], xy[:, 0], xy[:, 1]


def decay_modes(rtyp: float) -> list:
    """Successive decay modes from an ENDF RTYP value (1.5 -> beta-, n)."""
    if int(rtyp) == 10:
        return ['unknown']
    digits = f'{rtyp:.6f}'.rstrip('0').replace('.', '')
    return [_MODES[int(d)][0] for d in digits]


def _daughter(z, a, modes, state):
    for m in modes:
        entry = next(v for v in _MODES.values() if v[0] == m)
        if entry[1] is None:
            return None
        a += entry[1]
        z += entry[2]
    if z < 1 or a < 1:
        return None
    return nuclides.gnds(z, a, state)


def read_decay(path):
    """Parse one ENDF-6 decay file.

    Returns a dict with keys: nuclide, half_life [s] (inf if stable), modes
    [(modes, daughter, branching)], mode_q [Q eV of each mode], lines [(E eV,
    photons/decay, kind)], continua [(kind, E eV, density per decay per eV,
    interpolation)], positrons_per_decay, excitation (the state's energy above the
    ground state, eV: MF1 ELIS), spin and parity (None when not given) and
    mean_energies (eV per decay: light particles, electromagnetic, heavy).
    """
    raw = Path(path).read_text().splitlines()
    lines = [ln for ln in raw if len(ln) >= 75 and ln[70:72].strip() == '8'
             and ln[72:75].strip() == '457']
    if not lines:
        raise ValueError(f'{path}: no MF=8 MT=457 section')
    head = [ln for ln in raw if len(ln) >= 75 and ln[70:72].strip() == '1'
            and ln[72:75].strip() == '451']
    c = _Cursor(lines)
    za, _awr, _lis, liso, nst, nsp = c.cont()
    z, a = divmod(int(za), 1000)
    name = nuclides.gnds(z, a, liso)
    out = {'nuclide': name, 'half_life': math.inf, 'modes': [], 'mode_q': [],
           'lines': [], 'continua': [], 'positrons_per_decay': 0.0,
           'excitation': _float(head[1][:11]) if len(head) > 1 else 0.0,
           'spin': None, 'parity': None, 'mean_energies': (0.0, 0.0, 0.0)}
    (half_life, *_), ev = c.list_record()
    if len(ev) >= 6:
        out['mean_energies'] = (ev[0], ev[2], ev[4])
    (spi, par, *_), vals = c.list_record()
    if spi >= 0 and not (nst == 1 and spi == 0 and par == 0):
        out['spin'], out['parity'] = spi, (1 if par >= 0 else -1)
    if nst == 1:
        return out
    out['half_life'] = half_life if half_life > 0 else 0.0
    for k in range(len(vals) // 6):
        rtyp, rfs, q, _dq, br, _dbr = vals[6 * k:6 * k + 6]
        modes = decay_modes(rtyp)
        out['modes'].append((tuple(modes), _daughter(z, a, modes, int(rfs)), br))
        out['mode_q'].append(q)
    for _ in range(nsp):
        (_, styp, lcon, _, _, ner), sv = c.list_record()
        kind = _RADIATION.get(int(styp), f'type{styp}')
        fd, fc = sv[0], sv[4]
        if lcon != 1:
            for _ in range(ner):
                (er, _der, _, _, _nt, _), dv = c.list_record()
                ri = dv[2] if len(dv) > 2 else 0.0
                if kind in ('gamma', 'xray'):
                    out['lines'].append((er, fd * ri, kind))
                elif kind == 'ec/beta+' and len(dv) > 4:
                    out['positrons_per_decay'] += fd * dv[4]
        if lcon != 0:
            (_, _, _, lcov, _, _), interp, e, p = c.tab1()
            if kind in ('gamma', 'xray'):
                law = 'histogram' if interp and interp[0] == 1 else 'linear-linear'
                out['continua'].append((kind, e, fc * p, law))
            if lcov != 0:
                c.list_record()
    return out


def _section(path, mt):
    raw = Path(path).read_text().splitlines()
    return [ln for ln in raw if len(ln) >= 75 and ln[70:72].strip() == '8'
            and ln[72:75].strip() == str(mt)]


def read_nfy(path):
    """Parse one ENDF-6 neutron (or spontaneous) fission product yield file.

    Returns a dict with keys: nuclide (the fissioning one), energies [eV] (incident
    neutron energies the yields are given at), independent and cumulative (one dict
    per energy: product name -> yield per fission). Adapted from OpenMC's
    ``FissionProductYields`` (MIT).
    """
    def yields(lines):
        c = _Cursor(lines)
        za, _awr, le1, _, _, _ = c.cont()
        energies, data = [], []
        for _ in range(le1):                    # (OpenMC: LE+1 sets, one per energy)
            (e, _, _, _, nn, nfp), vals = c.list_record()
            energies.append(e)
            out = {}
            for j in range(nfp):
                zafp, fps, y = vals[4 * j], vals[4 * j + 1], vals[4 * j + 2]
                z, a = divmod(int(zafp), 1000)
                if y > 0:
                    name = nuclides.gnds(z, a, int(fps))
                    out[name] = out.get(name, 0.0) + y
            data.append(out)
        return int(za), energies, data

    ind, cum = _section(path, 454), _section(path, 459)
    if not ind and not cum:
        raise ValueError(f'{path}: no MF=8 MT=454 / 459 section')
    za, energies, independent = yields(ind) if ind else (None, [], [])
    za2, e2, cumulative = yields(cum) if cum else (za, energies, [])
    za = za if za is not None else za2
    z, a = divmod(za, 1000)
    mf1 = [ln for ln in Path(path).read_text().splitlines()
           if len(ln) >= 75 and ln[70:72].strip() == '1' and ln[72:75].strip() == '451']
    liso = int(_float(mf1[1][33:44])) if len(mf1) > 1 else 0   # (MF1 MT451's LISO)
    return {'nuclide': nuclides.gnds(z, a, liso), 'energies': energies or e2,
            'independent': independent, 'cumulative': cumulative}


def read_products(path):
    """Radioactive-product data of an incident-neutron ENDF-6 file: for each reaction (MT)
    with final states given in MF=9 (multiplicities) or MF=10 (cross sections), its
    states. Returns {mt: [{zap, lfs, elfs (eV), kind 'yield'|'xs', energy (eV), values}]},
    the states in MF=8's order, then the reaction's own cross section (kind 'mf3') when
    the file has it. MF=8 gives each state's excitation energy (ELFS); MF=9 /
    MF=10 the yield or production cross section of each (ENDF-102, §8.3, §9, §10)."""
    raw = Path(path).read_text().splitlines()

    def section(mf, mt):
        return [ln for ln in raw if len(ln) >= 75 and ln[70:72].strip() == str(mf)
                and ln[72:75].strip() == str(mt)]

    mts = sorted({int(ln[72:75]) for ln in raw if len(ln) >= 75 and ln[70:72].strip() in
                  ('9', '10') and ln[72:75].strip() not in ('', '0')})
    out = {}
    for mt in mts:
        elfs_of = {}
        s8 = section(8, mt)
        if s8:
            c = _Cursor(s8)
            _za, _awr, _lis, _liso, ns, no = c.cont()
            for _ in range(ns):
                zap, elfs, _lmf, lfs, nd6, _ = c.cont()
                elfs_of[(int(zap), int(lfs))] = elfs
                if no == 0 and nd6 > 0:
                    c.values(nd6)
        states = []
        for mf, kind in ((9, 'yield'), (10, 'xs')):
            s = section(mf, mt)
            if not s:
                continue
            c = _Cursor(s)
            _za, _awr, _lis, _liso, ns, _ = c.cont()
            for _ in range(ns):
                (_qm, _qi, izap, lfs, _nr, _np), _interp, e, y = c.tab1()
                states.append({'zap': int(izap), 'lfs': int(lfs),
                               'elfs': float(elfs_of.get((int(izap), int(lfs)), 0.0)),
                               'kind': kind, 'energy': e, 'values': y})
        if states:
            s3 = section(3, mt)
            xs3 = None
            if s3:
                c = _Cursor(s3)
                c.cont()
                _h, _i, e3, v3 = c.tab1()
                xs3 = (e3, v3)
            out[mt] = states if xs3 is None else states + [{'kind': 'mf3', 'energy': xs3[0],
                                                             'values': xs3[1]}]
    return out
