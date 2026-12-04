"""Nuclear data backends.

Every backend answers four questions about a nuclide:

* ``decay(nuclide)``            -> :class:`DecayData` or None (no data)
* ``cross_sections(nuclide)``   -> {MT: CrossSection} pointwise, barns vs eV
* ``reaction_products(nuc, mt)``-> [(product or None, fraction)] or None (use default residual)
* ``fission_yields(nuc, energy)``-> {product: independent yield} or None

Backends: :class:`ManualData` (values typed in code), :class:`OpenMCData`
(ENDF decay files or an OpenMC depletion chain, plus an OpenMC HDF5 neutron
library). :class:`Stack` layers several backends.
"""
from __future__ import annotations

import math
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import nuclides
from .reactions import CHANNELS, FISSION, TRANSMUTATION_MTS, mt_of
from .spectrum import CrossSection

ANNIHILATION_ENERGY = 510998.95  # eV
_trapezoid = getattr(np, 'trapezoid', None) or np.trapz


# --------------------------------------------------------------------------- containers
@dataclass(frozen=True)
class DecayMode:
    """One way a nuclide decays: the modes, the daughter and the branching ratio."""
    modes: tuple            # e.g. ('beta-',), ('beta-', 'n'), ('sf',)
    daughter: str | None    # None for spontaneous fission / unknown
    branching_ratio: float


@dataclass
class PhotonContinuum:
    """A continuous photon spectrum (photons per decay per eV)."""
    energy: np.ndarray      # eV
    density: np.ndarray     # photons per decay per eV
    interpolation: str      # 'histogram' | 'linear-linear'
    kind: str = 'gamma'

    def total(self) -> float:
        """Photons per decay in this continuum."""
        e, d = self.energy, self.density
        if self.interpolation == 'histogram':
            return float(np.sum(d[:-1] * np.diff(e)))
        return float(_trapezoid(d, e))


@dataclass
class DecayData:
    """A nuclide's decay data: half-life, modes and emissions."""
    nuclide: str
    half_life: float                        # s, math.inf if stable
    modes: list = field(default_factory=list)
    line_energy: np.ndarray = field(default_factory=lambda: np.zeros(0))     # eV
    line_intensity: np.ndarray = field(default_factory=lambda: np.zeros(0))  # per decay
    line_kind: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=object))
    continua: list = field(default_factory=list)

    @property
    def stable(self) -> bool:
        return not math.isfinite(self.half_life)

    @property
    def decay_constant(self) -> float:
        return 0.0 if self.stable else math.log(2.0) / self.half_life


def _nominal(x) -> float:
    return float(getattr(x, 'nominal_value', x))


def _merge_modes(modes):
    """Sum branching ratios of modes that share a daughter."""
    merged = {}
    for m in modes:
        key = m.daughter
        if key in merged:
            prev = merged[key]
            merged[key] = DecayMode(prev.modes, key, prev.branching_ratio + m.branching_ratio)
        else:
            merged[key] = m
    return list(merged.values())


# --------------------------------------------------------------------------- base class
class NuclearData:
    """Interface; subclasses override what they provide."""

    def decay(self, nuclide: str) -> DecayData | None:
        return None

    def cross_sections(self, nuclide: str) -> dict:
        return {}

    def reaction_products(self, nuclide: str, mt: int):
        return None

    def fission_yields(self, nuclide: str, energy: float):
        return None


class Stack(NuclearData):
    """Query backends in order; the first one with an answer wins.

    ``Stack(ManualData(...), OpenMCData(...))`` lets typed-in values override a
    library.
    """

    def __init__(self, *backends):
        self.backends = backends

    def _first(self, method, *args):
        for b in self.backends:
            out = getattr(b, method)(*args)
            if out:
                return out
        return None

    def decay(self, nuclide):
        return self._first('decay', nuclide)

    def cross_sections(self, nuclide):
        merged = {}
        for b in reversed(self.backends):
            merged.update(b.cross_sections(nuclide))
        return merged

    def reaction_products(self, nuclide, mt):
        return self._first('reaction_products', nuclide, mt)

    def fission_yields(self, nuclide, energy):
        return self._first('fission_yields', nuclide, energy)


# --------------------------------------------------------------------------- manual data
class ManualData(NuclearData):
    """Nuclear data typed in code, for quick studies and tests.

    Examples
    --------
    >>> d = ManualData()
    >>> d.add_decay('Mo99', half_life=65.94*3600,
    ...             daughters={'Tc99_m1': 0.8773, 'Tc99': 0.1227},
    ...             photons=[(739.5e3, 0.121)])
    >>> d.add_xs('Mo98', '(n,gamma)', 0.13)            # constant 0.13 b
    >>> d.add_xs('Fe56', '(n,p)', energy=E, xs=sigma)   # pointwise
    """

    def __init__(self):
        self._decay = {}
        self._xs = {}
        self._products = {}
        self._yields = {}

    def add_decay(self, nuclide, half_life=math.inf, daughters=None, photons=(),
                  energy_units='eV'):
        """``daughters``: {daughter: branching ratio}; None key = no tracked daughter
        (e.g. spontaneous fission). ``photons``: [(energy, intensity per decay)]."""
        nuc = nuclides.name(nuclide)
        modes = [DecayMode(('manual',), None if d is None else nuclides.name(d), float(br))
                 for d, br in (daughters or {}).items()]
        scale = {'eV': 1.0, 'keV': 1e3, 'MeV': 1e6}[energy_units]
        e = np.array([p[0] for p in photons], dtype=float) * scale
        i = np.array([p[1] for p in photons], dtype=float)
        self._decay[nuc] = DecayData(nuc, float(half_life), modes, e, i,
                                     np.array(['gamma'] * len(e), dtype=object))
        return self

    def add_stable(self, *nuclide_names):
        for n in nuclide_names:
            self.add_decay(n)
        return self

    def add_xs(self, nuclide, reaction, value=None, *, energy=None, xs=None):
        """Constant cross section ``value`` [b], or pointwise ``energy`` [eV] / ``xs`` [b]."""
        nuc, mt = nuclides.name(nuclide), mt_of(reaction)
        if value is not None:
            cs = CrossSection([1e-11, 1e9], [float(value)] * 2)
        else:
            cs = CrossSection(energy, xs)
        self._xs.setdefault(nuc, {})[mt] = cs
        return self

    def set_products(self, nuclide, reaction, products):
        """Product branching, e.g. ``{'Ag110': 0.95, 'Ag110_m1': 0.05}``."""
        nuc, mt = nuclides.name(nuclide), mt_of(reaction)
        self._products[nuc, mt] = [(None if p is None else nuclides.name(p), float(f))
                                   for p, f in products.items()]
        return self

    def add_fission_yields(self, nuclide, yields):
        self._yields[nuclides.name(nuclide)] = {nuclides.name(k): float(v)
                                                for k, v in yields.items()}
        return self

    def decay(self, nuclide):
        return self._decay.get(nuclide)

    def cross_sections(self, nuclide):
        return dict(self._xs.get(nuclide, {}))

    def reaction_products(self, nuclide, mt):
        return self._products.get((nuclide, mt))

    def fission_yields(self, nuclide, energy):
        return self._yields.get(nuclide)


# --------------------------------------------------------------------------- OpenMC backend
def _import_openmc_data():
    try:
        import openmc.data
    except ImportError as err:            # pragma: no cover
        raise ImportError('This feature needs OpenMC (openmc.data). Install OpenMC or '
                          'use a depletion chain XML / ManualData instead.') from err
    return openmc.data


_ENDF_FILE_RE = re.compile(r'^(?:dec|nfy)-(\d{3})_([A-Za-z]{1,2})_(\d{3})(?:m(\d))?', re.I)


def _index_endf_dir(directory):
    index = {}
    for p in Path(directory).iterdir():
        m = _ENDF_FILE_RE.match(p.name)
        if m:
            z, _, a, iso = m.groups()
            index[nuclides.gnds(int(z), int(a), int(iso or 0))] = p
    if not index:
        raise FileNotFoundError(f'No dec-/nfy- ENDF files found in {directory}')
    return index


class _EndfDecayLibrary:
    """Directory of ENDF-6 decay sublibrary files (dec-042_Mo_099.endf ...)."""

    def __init__(self, directory, annihilation=True):
        self.directory = Path(directory)
        self.index = _index_endf_dir(directory)
        self.annihilation = annihilation
        self._cache = {}

    def decay(self, nuclide):
        if nuclide in self._cache:
            return self._cache[nuclide]
        path = self.index.get(nuclide)
        out = None if path is None else self._load(nuclide, path)
        self._cache[nuclide] = out
        return out

    def _load(self, nuclide, path):
        from .endf import read_decay
        rec = read_decay(path)                      # native ENDF-6 reader, no OpenMC
        if math.isinf(rec['half_life']):
            return DecayData(nuclide, math.inf)
        half_life = rec['half_life']
        if half_life <= 0:
            # ENDF/B-VIII.0 flags some observationally stable nuclides (double-beta
            # emitters such as Xe136, Te130, W182) as unstable with T1/2 = 0
            return DecayData(nuclide, math.inf)
        modes = [DecayMode(m, d, br) for m, d, br in rec['modes']]
        energies = [e for e, _, _ in rec['lines']]
        intensities = [i for _, i, _ in rec['lines']]
        kinds = [k for _, _, k in rec['lines']]
        continua = [PhotonContinuum(np.asarray(e, float), np.asarray(p, float), law, kind)
                    for kind, e, p, law in rec['continua']]
        positrons = rec['positrons_per_decay']
        if self.annihilation and positrons > 0 and not any(
                abs(e - ANNIHILATION_ENERGY) < 50 for e in energies):
            energies.append(ANNIHILATION_ENERGY)
            intensities.append(2.0 * positrons)
            kinds.append('annihilation')
        return DecayData(nuclide, half_life, _merge_modes(modes),
                         np.array(energies, float), np.array(intensities, float),
                         np.array(kinds, dtype=object), continua)


def _xml_get(elem, key, default=None):
    if key in elem.attrib:
        return elem.attrib[key]
    child = elem.find(key)
    return child.text if child is not None and child.text is not None else default


class _ChainLibrary:
    """OpenMC depletion chain XML (decay, photon sources, isomer branching, yields)."""

    _REACTION_MT = {ch.label: mt for mt, ch in CHANNELS.items()}

    def __init__(self, path):
        self.path = Path(path)
        root = ET.parse(self.path).getroot()
        self._elements = {e.get('name'): e for e in root.iter('nuclide')}
        self._root = root
        self._cache = {}

    def decay(self, nuclide):
        if nuclide in self._cache:
            return self._cache[nuclide]
        elem = self._elements.get(nuclide)
        out = None if elem is None else self._parse_decay(nuclide, elem)
        self._cache[nuclide] = out
        return out

    def _parse_decay(self, nuclide, elem):
        hl = _xml_get(elem, 'half_life')
        if hl is None:
            return DecayData(nuclide, math.inf)
        half_life = float(hl)
        lam = math.log(2) / half_life
        modes = []
        for d in elem.iter('decay'):
            target = _xml_get(d, 'target')
            if target is not None and target.lower() == 'nothing':
                target = None
            kinds = tuple(k.strip() for k in _xml_get(d, 'type', '').split(','))
            modes.append(DecayMode(kinds, target, float(_xml_get(d, 'branching_ratio', 1.0))))
        energies, intensities, line_kinds, continua = [], [], [], []
        for src in elem.iter('source'):
            if _xml_get(src, 'particle') != 'photon':
                continue
            self._parse_dist(src, 1.0, lam, energies, intensities, line_kinds, continua)
        return DecayData(nuclide, half_life, _merge_modes(modes),
                         np.array(energies, float), np.array(intensities, float),
                         np.array(line_kinds, dtype=object), continua)

    def _parse_dist(self, elem, weight, lam, energies, intensities, kinds, continua):
        dtype = _xml_get(elem, 'type')
        if dtype == 'mixture':
            for pair in elem.findall('pair'):
                p = float(pair.get('probability', 1.0))
                self._parse_dist(pair.find('dist'), weight * p, lam,
                                 energies, intensities, kinds, continua)
            return
        params = np.array(_xml_get(elem, 'parameters', '').split(), dtype=float)
        n = params.size // 2
        x, p = params[:n], params[n:] * weight / lam      # chain rates are per atom: /λ -> per decay
        if dtype == 'discrete':
            energies.extend(x)
            intensities.extend(p)
            kinds.extend(['gamma'] * n)
        elif dtype == 'tabular':
            interp = _xml_get(elem, 'interpolation', 'linear-linear')
            continua.append(PhotonContinuum(x, p, interp))

    def reaction_products(self, nuclide, mt):
        elem = self._elements.get(nuclide)
        if elem is None:
            return None
        out = []
        for r in elem.iter('reaction'):
            if self._REACTION_MT.get(_xml_get(r, 'type')) != mt or mt == FISSION:
                continue
            target = _xml_get(r, 'target')
            if target is not None and target.lower() == 'nothing':
                target = None
            out.append((target, float(_xml_get(r, 'branching_ratio', 1.0))))
        return out or None

    def fission_yields(self, nuclide, energy):
        elem = self._elements.get(nuclide)
        fpy = None if elem is None else elem.find('neutron_fission_yields')
        if fpy is None:
            return None
        parent = _xml_get(fpy, 'parent')
        if parent is not None:
            fpy = self._root.find(f'.//nuclide[@name="{parent}"]/neutron_fission_yields')
        table = {}
        for y in fpy.iter('fission_yields'):
            prods = _xml_get(y, 'products', '').split()
            vals = [float(v) for v in _xml_get(y, 'data', '').split()]
            table[float(_xml_get(y, 'energy'))] = dict(zip(prods, vals))
        if not table:
            return None
        e_best = min(table, key=lambda e: abs(math.log(max(e, 1e-5) / max(energy, 1e-5))))
        return table[e_best]


class _OpenMCNeutronLibrary:
    """OpenMC HDF5 incident-neutron library listed in cross_sections.xml."""

    def __init__(self, cross_sections_xml, temperature=294.0):
        self.xml = Path(cross_sections_xml)
        root = ET.parse(self.xml).getroot()
        base = self.xml.parent
        directory = root.find('directory')
        if directory is not None and directory.text:
            base = (base / directory.text.strip()).resolve()
        self.paths = {}
        for lib in root.iter('library'):
            if lib.get('type') == 'neutron':
                for mat in lib.get('materials', '').split():
                    self.paths[mat] = base / lib.get('path')
        self.temperature = float(temperature)
        self._cache = {}

    def cross_sections(self, nuclide):
        if nuclide in self._cache:
            return self._cache[nuclide]
        path = self.paths.get(nuclide)
        out = {} if path is None else self._load(path)
        self._cache[nuclide] = out
        return out

    def _load(self, path):
        od = _import_openmc_data()
        nuc = od.IncidentNeutron.from_hdf5(str(path))
        temps = nuc.temperatures
        t_key = min(temps, key=lambda t: abs(float(t.rstrip('K')) - self.temperature))
        grid = np.asarray(nuc.energy[t_key], float)
        out = {}
        for mt in TRANSMUTATION_MTS + (FISSION,):
            try:
                rx = nuc[mt]
            except KeyError:
                continue
            xs = rx.xs.get(t_key)
            if xs is None:
                continue
            if hasattr(xs, 'x') and hasattr(xs, 'y'):
                interp = np.asarray(getattr(xs, 'interpolation', [2]))
                code = 2 if np.all(interp == 2) else 0
                out[mt] = CrossSection(np.asarray(xs.x, float), np.asarray(xs.y, float),
                                       code, xs)
            else:
                out[mt] = CrossSection(grid, np.asarray(xs(grid), float))
        return out


class _NfyLibrary:
    def __init__(self, directory):
        self.index = _index_endf_dir(directory)
        self._cache = {}

    def fission_yields(self, nuclide, energy):
        path = self.index.get(nuclide)
        if path is None:
            return None
        if nuclide not in self._cache:
            from .endf import read_nfy
            self._cache[nuclide] = read_nfy(path)          # native ENDF-6 reader, no OpenMC
        fpy = self._cache[nuclide]
        energies = np.asarray(fpy['energies'], float)
        i = int(np.argmin(np.abs(np.log(np.maximum(energies, 1e-5) / max(energy, 1e-5)))))
        return dict(fpy['independent'][i])


class OpenMCData(NuclearData):
    """Nuclear data from the OpenMC ecosystem.

    Parameters
    ----------
    decay : directory of ENDF-6 decay files (``dec-042_Mo_099.endf`` ...) or an
        OpenMC depletion chain XML. A chain also supplies isomeric branching
        ratios for reactions and fission yields. Default: the package's
        ``decay/`` folder (see :mod:`bateman.paths`). ENDF files are read
        natively; OpenMC is not needed for decay data.
    cross_sections : ``cross_sections.xml`` of an OpenMC HDF5 library.
        Defaults to ``$OPENMC_CROSS_SECTIONS``; pass False to disable.
    temperature : K; the nearest temperature in each file is used.
    fission_yields : directory of ENDF NFY files (``nfy-092_U_235.endf``), read
        natively too (``bateman.endf.read_nfy``).
    branching : depletion chain XML used only for isomeric branching ratios
        (handy when ``decay`` is an ENDF directory).
    annihilation : add 511 keV photons from β+ decay (ENDF decay files list
        positron intensities, not annihilation photons). Ignored for chains.
    """

    def __init__(self, decay=None, cross_sections=None, *, temperature=294.0,
                 fission_yields=None, branching=None, annihilation=True):
        self._decay_lib = None
        self._chain = None
        if decay is None:
            from .paths import DECAY_DIR
            decay = DECAY_DIR if DECAY_DIR.is_dir() else None
        if decay is not None:
            decay = Path(decay)
            if decay.is_dir():
                self._decay_lib = _EndfDecayLibrary(decay, annihilation)
            else:
                self._chain = _ChainLibrary(decay)
                self._decay_lib = self._chain
        self._branching = _ChainLibrary(branching) if branching else self._chain
        if cross_sections is None:
            cross_sections = os.environ.get('OPENMC_CROSS_SECTIONS') or False
        self._neutron = (_OpenMCNeutronLibrary(cross_sections, temperature)
                         if cross_sections else None)
        self._nfy = _NfyLibrary(fission_yields) if fission_yields else None

    def decay(self, nuclide):
        return self._decay_lib.decay(nuclide) if self._decay_lib else None

    def cross_sections(self, nuclide):
        return self._neutron.cross_sections(nuclide) if self._neutron else {}

    def reaction_products(self, nuclide, mt):
        return self._branching.reaction_products(nuclide, mt) if self._branching else None

    def fission_yields(self, nuclide, energy):
        if self._nfy is not None:
            out = self._nfy.fission_yields(nuclide, energy)
            if out:
                return out
        return self._chain.fission_yields(nuclide, energy) if self._chain else None
