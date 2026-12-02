"""Materials from ACE tables: collapse each nuclide in the material it sits in, mix by
atom density.

    lib = Library(xsdir="/path/to/xsdir")              # or Library(tables={name: path})
    lib.groups(neutron=neutron_groups(30, thermal_groups=6), photon=photon_groups(18), pn=3)
    water = lib.material("water", {"1001.80c": 2, "8016.80c": 1}, density=-1.0,
                         sab={"1001.80c": "h-h2o.40t"})
    pin = lib.material("fuel", {"92235.80c": 0.05, "92238.80c": 0.95, "8016.80c": 2},
                       density=-10.4, mean_chord=0.82, dancoff=0.3)
    xs = lib.build([water, pin])                       # an MGXS, coupled if photon groups

Atom densities come from MCNP-style input: fractions > 0 are atom fractions, < 0 weight
fractions; density < 0 is g/cm^3, > 0 atoms/barn-cm.

Self-shielding (``groups(self_shielding=...)``): "mixture" weights every nuclide with the
flux of its own material, W / Sigma_t(E); a material given a ``mean_chord`` is a lump and
gets the escape cross section added to the background; "none" is infinite dilution.
Thermal scattering (``groups(thermal=...)``): "free_gas", "rest", and S(alpha, beta)
tables for the nuclides named in a material's ``sab``.

Collapsed nuclides are cached in ``cache`` (a folder of .npz files) keyed by table,
groups, order, weighting and the material's make-up.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from . import ace
from .collapse import Micro, collapse_neutron, collapse_photon
from .xs import MGXS

NEUTRON_MASS = 1.00866491595            # u
AVOGADRO = 0.602214076                  # atoms/barn-cm per mol/cm^3


@dataclass
class Material:
    """A material as tables and atom densities (atoms/b·cm)."""
    name: str
    atoms: Dict[str, float]             # table name -> atoms/barn-cm
    notes: List[str] = field(default_factory=list)
    escape: float = 0.0                 # 1/cm: escape cross section of a lump (0 = bulk)
    sab: Dict[str, str] = field(default_factory=dict)    # nuclide table -> thermal table
    density: float = 0.0                # g/cm^3


def escape_cross_section(mean_chord: float, dancoff: float = 0.0, bell: float = 1.16) -> float:
    """Sigma_e = a (1 - C) / (l [1 + (a - 1) C]): what a lump of mean chord l (cm) adds to
    the background of its own nuclides. a is the Bell factor (1.16 suits cylinders, 1.0
    is Wigner's rational approximation), C the Dancoff factor: the chance that a neutron
    leaving the lump enters another lump before colliding in between (0 for one alone)."""
    return bell * (1 - dancoff) / (mean_chord * (1 + (bell - 1) * dancoff))


def mean_chord(volume: float, surface: float) -> float:
    """4 V / S: the average chord of a convex body (cylinder: its diameter; sphere: 4R/3;
    slab: twice its thickness)."""
    return 4.0 * volume / surface


class Library:
    """ACE tables from an xsdir, collapsed to multigroup and cached."""
    def __init__(self, xsdir: Optional[str] = None, tables: Optional[Dict[str, str]] = None,
                 cache: Optional[str] = None):
        self.dir = ace.read_xsdir(xsdir) if xsdir else {}
        for k, v in (tables or {}).items():
            self.dir[k.lower()] = dict(file=v, line=1, awr=None)    # the file's first table
        self.cache = os.path.expanduser(cache) if cache else None
        self.nb = self.pb = None
        self.pn = 3
        self.W = None
        self.shielding, self.thermal = "mixture", "free_gas"
        self._micro: Dict[str, Micro] = {}
        self._table: Dict[str, ace.AceTable] = {}

    def groups(self, neutron=None, photon=None, pn: int = 3, weight=None,
               self_shielding: str = "mixture", thermal: str = "free_gas"):
        """Set the group bounds (MeV, descending) for neutrons and/or photons, the
        Legendre order kept, the neutron weighting spectrum (None: the standard one),
        the self-shielding ("mixture" or "none") and the thermal treatment ("free_gas"
        or "rest"; S(alpha, beta) tables are named per material)."""
        if self_shielding not in ("mixture", "none") or thermal not in ("free_gas", "rest"):
            raise ValueError('self_shielding: "mixture" / "none"; thermal: "free_gas" / "rest"')
        self.nb = None if neutron is None else np.asarray(neutron, float)
        self.pb = None if photon is None else np.asarray(photon, float)
        self.pn, self.W = pn, weight
        self.shielding, self.thermal = self_shielding, thermal
        self._micro.clear()
        return self

    # ------------------------------------------------------------------ tables
    def table(self, name: str) -> ace.AceTable:
        k = name.lower()
        if k not in self._table:
            if k not in self.dir:
                raise KeyError(f"no table {name} in the library")
            e = self.dir[k]
            self._table[k] = ace.read(e["file"], line=e["line"])
        return self._table[k]

    def awr(self, name: str) -> float:
        e = self.dir.get(name.lower())
        if e and e.get("awr"):
            return e["awr"]
        return self.table(name).awr

    def photon_table(self, name: str) -> Optional[str]:
        """The photoatomic table for a nuclide's element: the newest Z000.nnp there is."""
        z = int(name.split(".")[0]) // 1000
        own = [k for k in self.dir if k.endswith("p") and k.split(".")[0] == f"{z}000"]
        return sorted(own, key=lambda k: k.split(".")[1])[-1] if own else None

    def micro(self, name: str, background=None, sab: Optional[str] = None,
              tag: str = "") -> Micro:
        """One nuclide collapsed. ``background``: (E, sigma0) for self-shielding, ``sab``
        a thermal table; ``tag`` names that context in the cache."""
        k = name.lower()
        key0 = (k, tag, sab or "")
        if key0 in self._micro:
            return self._micro[key0]
        t_kind = k[-1]
        bounds = self.pb if t_kind == "p" else self.nb
        if bounds is None:
            raise ValueError("call groups() first")
        key = hashlib.sha1(repr((k, bounds.tolist(), None if self.pb is None else self.pb.tolist(),
                                 self.pn, self.thermal, sab, tag, 5)).encode()).hexdigest()[:16]
        path = os.path.join(self.cache, f"{k}-{key}.npz") if self.cache and self.W is None else None
        if path and os.path.exists(path):
            d = np.load(path, allow_pickle=True)
            m = Micro(k, str(d["particle"]), d["bounds"], d["total"], d["scatter"],
                      d["nu_fission"] if "nu_fission" in d else None,
                      d["chi"] if "chi" in d else None,
                      d["production"] if "production" in d else None,
                      d["photon_bounds"] if "photon_bounds" in d else None,
                      float(d["awr"]), list(d["notes"]))
            m.responses = {str(k): v for k, v in zip(d["resp_keys"], d["resp_vals"])}
            if "pby_keys" in d:
                m.production_by = {int(k): v for k, v in zip(d["pby_keys"], d["pby_vals"])}
        else:
            t = self.table(k)
            if t_kind == "p":
                m = collapse_photon(t, bounds, self.pn)
            else:
                m = collapse_neutron(t, bounds, self.pn, self.W, self.pb,
                                     background=background, thermal=self.thermal,
                                     sab=self.table(sab) if sab else None)
            if path:
                os.makedirs(self.cache, exist_ok=True)
                extra = {a: getattr(m, a) for a in ("nu_fission", "chi", "production",
                                                    "photon_bounds") if getattr(m, a) is not None}
                if m.production_by:
                    extra["pby_keys"] = np.array(list(m.production_by), int)
                    extra["pby_vals"] = np.array(list(m.production_by.values()))
                np.savez_compressed(path, particle=m.particle, bounds=m.bounds, total=m.total,
                                    scatter=m.scatter, awr=m.awr,
                                    notes=np.array(m.notes, dtype=object),
                                    resp_keys=np.array(list(m.responses), dtype=object),
                                    resp_vals=np.array(list(m.responses.values())), **extra)
        self._micro[key0] = m
        return m

    def point_total(self, name: str):
        """(E, sigma_t) of a neutron table, pointwise."""
        t = self.table(name)
        n = int(t.nxs[3])
        return t.xss[t.jxs[1]:t.jxs[1] + n], t.xss[t.jxs[1] + n:t.jxs[1] + 2 * n]

    def backgrounds(self, mat: "Material"):
        """table -> (E, sigma0) for every neutron table of a material: everything else in
        the material, plus the escape cross section of a lump, per atom of the nuclide."""
        nuc = [k for k in mat.atoms if k.lower()[-1] != "p" and mat.atoms[k] > 0]
        pts = {k: self.point_total(k) for k in nuc}
        grid = np.unique(np.concatenate([e for e, _ in pts.values()])) if pts else np.zeros(0)
        tot = {k: mat.atoms[k] * np.interp(grid, *pts[k]) for k in nuc}
        mix = sum(tot.values()) if tot else 0.0
        return {k: (grid, (mix - tot[k] + mat.escape) / mat.atoms[k]) for k in nuc}

    # ------------------------------------------------------------------ materials
    def material(self, name: str, fractions: Dict[str, float], density: float,
                 mean_chord: Optional[float] = None, dancoff: float = 0.0, bell: float = 1.16,
                 sab: Optional[Dict[str, str]] = None) -> Material:
        """fractions: table -> atom fraction (> 0) or weight fraction (< 0), all of one
        sign; density: g/cm^3 if negative, atoms/barn-cm if positive.

        mean_chord (cm): the material is a lump of that mean chord (4 V / S) sitting in
        something else; ``dancoff`` and ``bell`` as in ``escape_cross_section``.
        sab: nuclide table -> thermal S(alpha, beta) table for bound atoms."""
        f = np.array(list(fractions.values()), float)
        if not ((f > 0).all() or (f < 0).all()):
            raise ValueError(f"{name}: atom (+) and weight (-) fractions cannot be mixed")
        mass = np.array([self.awr(k) * NEUTRON_MASS for k in fractions])
        atom = np.abs(f) if f[0] > 0 else np.abs(f) / mass
        atom = atom / atom.sum()
        if density > 0:
            n = density * atom
        else:
            n = -density * AVOGADRO / (atom * mass).sum() * atom
        esc = escape_cross_section(mean_chord, dancoff, bell) if mean_chord else 0.0
        return Material(name, dict(zip(fractions, n)), escape=esc,
                        sab={k: v for k, v in (sab or {}).items()},
                        density=float((n * mass).sum() / AVOGADRO))

    def _context(self, mat: "Material"):
        """(backgrounds, cache tag) of a material's neutron tables."""
        if self.nb is None or self.shielding != "mixture" or not mat.atoms:
            return {}, "dilute"
        tag = hashlib.sha1(repr((sorted((k, float(f"{v:.6g}")) for k, v in mat.atoms.items()),
                                 float(f"{mat.escape:.6g}"))).encode()).hexdigest()[:12]
        return self.backgrounds(mat), tag

    def response(self, table: str, reaction="1", material: Optional["Material"] = None):
        """(G,) group-averaged microscopic response of one nuclide over all the groups of
        the set ``build`` makes (zero in the other particle's groups): barns, or
        MeV-barns for "heating". ``reaction``: an MT number (102 capture, 18 fission, 103
        (n,p), 107 (n,alpha), 16 (n,2n), 1 total, 2 elastic, 101 disappearance) or, for a
        photon table, "incoherent" / "coherent" / "photoelectric" / "pair".
        ``material``: the material the nuclide sits in (its self-shielding and thermal
        table are used); None: infinitely dilute.

        A tally of flux x atom density x this is the reaction rate MCNP's FM card gives."""
        Gn = 0 if self.nb is None else self.nb.size - 1
        Gp = 0 if self.pb is None else self.pb.size - 1
        out = np.zeros(Gn + Gp)
        key = str(reaction)
        if table.lower()[-1] == "p":
            m = self.micro(table)
            sl = slice(Gn, Gn + Gp)
        else:
            if material is not None and table in material.atoms:
                bg, tag = self._context(material)
                m = self.micro(table, bg.get(table), material.sab.get(table), tag)
            else:
                m = self.micro(table)
            sl = slice(0, Gn)
        if key not in m.responses:
            raise KeyError(f"{table} has no reaction {reaction}: it has {sorted(m.responses)}")
        out[sl] = m.responses[key]
        return out

    def nuclides(self, mat: Material):
        """[(table, atoms/b·cm, Micro)] of a material's neutron tables, collapsed in the
        material as ``build`` does: what a breakdown by nuclide or reaction multiplies."""
        bg, tag = self._context(mat) if self.nb is not None else ({}, "dilute")
        return [(tab, n, self.micro(tab, bg.get(tab), mat.sab.get(tab), tag))
                for tab, n in mat.atoms.items() if tab.lower()[-1] != "p"]

    def build(self, materials: List[Material]) -> MGXS:
        """The macroscopic set for these materials: neutron groups, then photon groups if
        both were asked for (neutrons make photons; photons make no neutrons)."""
        Gn = 0 if self.nb is None else self.nb.size - 1
        Gp = 0 if self.pb is None else self.pb.size - 1
        G, L = Gn + Gp, self.pn
        st = np.zeros((len(materials), G))
        ss = np.zeros((len(materials), L + 1, G, G))
        nf = np.zeros((len(materials), G))
        chi = np.zeros((len(materials), G))
        heat = np.zeros((len(materials), G))
        for i, mat in enumerate(materials):
            prod = 0.0
            bg, tag = self._context(mat) if Gn else ({}, "dilute")
            for tab, n in mat.atoms.items():
                kind = tab.lower()[-1]
                if kind != "p" and Gn:
                    m = self.micro(tab, bg.get(tab), mat.sab.get(tab), tag)
                    st[i, :Gn] += n * m.total
                    ss[i, :, :Gn, :Gn] += n * m.scatter
                    heat[i, :Gn] += n * m.responses.get("heating", 0.0)
                    if m.nu_fission is not None and m.chi is not None:
                        nf[i, :Gn] += n * m.nu_fission
                        chi[i, :Gn] += n * m.nu_fission.sum() * m.chi
                        prod += n * m.nu_fission.sum()
                    if Gp and m.production is not None:
                        ss[i, 0, :Gn, Gn:] += n * m.production
                    for note in m.notes:
                        if note not in mat.notes:
                            mat.notes.append(note)
                if Gp:
                    pt = tab if kind == "p" else self.photon_table(tab)
                    if pt is None:
                        mat.notes.append(f"no photon table for {tab}: transparent to photons")
                        continue
                    m = self.micro(pt)
                    st[i, Gn:] += n * m.total
                    ss[i, :, Gn:, Gn:] += n * m.scatter
                    heat[i, Gn:] += n * m.responses.get("heating", 0.0)
            if prod > 0:
                chi[i] /= prod
        fissile = nf.any()
        bounds = self.nb if Gn and not Gp else (self.pb if Gp and not Gn else None)
        xs = MGXS(st, ss, nf if fissile else None, chi if fissile else None, bounds,
                  [m.name for m in materials], ["n"] * Gn + ["p"] * Gp)
        xs.particle_bounds = {k: v for k, v in (("n", self.nb), ("p", self.pb)) if v is not None}
        xs.heating = heat
        xs.density = np.array([m.density for m in materials])
        return xs
