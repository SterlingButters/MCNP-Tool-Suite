"""Native reader for ENDF-6 radioactive decay data (MF=8, MT=457).

No OpenMC needed. Follows ENDF-102 and matches openmc.data.Decay: discrete
line intensities are multiplied by the spectrum's discrete normalization FD,
so they are absolute photons per decay.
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
    [(modes, daughter, branching)], lines [(E eV, photons/decay, kind)],
    continua [(kind, E eV, density per decay per eV, interpolation)] and
    positrons_per_decay.
    """
    raw = Path(path).read_text().splitlines()
    lines = [ln for ln in raw if len(ln) >= 75 and ln[70:72].strip() == '8'
             and ln[72:75].strip() == '457']
    if not lines:
        raise ValueError(f'{path}: no MF=8 MT=457 section')
    c = _Cursor(lines)
    za, _awr, _lis, liso, nst, nsp = c.cont()
    z, a = divmod(int(za), 1000)
    name = nuclides.gnds(z, a, liso)
    out = {'nuclide': name, 'half_life': math.inf, 'modes': [], 'lines': [],
           'continua': [], 'positrons_per_decay': 0.0}
    if nst == 1:
        return out
    (half_life, *_), _ = c.list_record()
    out['half_life'] = half_life if half_life > 0 else 0.0
    _, vals = c.list_record()
    for k in range(len(vals) // 6):
        rtyp, rfs, _q, _dq, br, _dbr = vals[6 * k:6 * k + 6]
        modes = decay_modes(rtyp)
        out['modes'].append((tuple(modes), _daughter(z, a, modes, int(rfs)), br))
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
