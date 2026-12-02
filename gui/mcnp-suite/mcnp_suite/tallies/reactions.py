"""Reaction numbers usable on an FM card, with definitions and units.

Special reaction numbers (MCNP 6.3.2 manual §5.9.7.2, Table 5.19) depend on the
tally particle:
  neutron       −1 … −9
  photon        −1 … −6 photoatomic; positive R are photonuclear (1 total,
                2 non-elastic, 3 elastic, 4 heating, > 4 reactions such as 18 (γ,f))
  proton        ±1 … ±4 (and MT 5 with its multiplicities on LA150H)
  electron      1 … 13 (stopping powers, range, yields)
Positive R on a neutron tally is an ENDF MT number looked up in each nuclide's
table (ENDF-6 formats manual, Appendix B; symbols as in OpenMC's REACTION_NAME).
Yields: 1000 × secondary-particle number + R (e.g. 1018 neutrons from fission);
photon production: MT × 1000 + photon index (102001 …). These are looked up in
the table and aren't listed here.

``units`` is what one R contributes to the product: "b" for cross sections,
"MeV" for per-collision/per-fission energies, "eV·b" for ENDF energy-production
cross sections, "" for dimensionless multiplicities.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Reaction:
    r: int
    particle: str          # "n" | "p" | "h"
    symbol: str
    definition: str
    units: str
    special: bool = False

    @property
    def label(self) -> str:
        u = f" [{self.units}]" if self.units else " [–]"
        return f"{self.r} · {self.symbol} — {self.definition}{u}"


SPECIAL = [
    Reaction(-1, "n", "σt", "total cross section without thermal", "b", True),
    Reaction(-2, "n", "σa", "absorption cross section (capture, (n,0n))", "b", True),
    Reaction(-3, "n", "σel", "elastic cross section without thermal", "b", True),
    Reaction(-4, "n", "H", "average neutron heating number (MeV/collision)", "MeV", True),
    Reaction(-5, "n", "σγ", "gamma-ray production cross section", "b", True),
    Reaction(-6, "n", "σf", "total fission cross section", "b", True),
    Reaction(-7, "n", "ν", "fission ν, prompt or total (per TOTNU)", "", True),
    Reaction(-8, "n", "Q", "fission Q (MeV/fission)", "MeV", True),
    Reaction(-9, "n", "νd", "fission ν, delayed", "", True),
    Reaction(-1, "p", "σinc", "incoherent scattering cross section", "b", True),
    Reaction(-2, "p", "σcoh", "coherent scattering cross section", "b", True),
    Reaction(-3, "p", "σpe", "photoelectric cross section, with fluorescence", "b", True),
    Reaction(-4, "p", "σpp", "pair production cross section", "b", True),
    Reaction(-5, "p", "σt", "total cross section", "b", True),
    Reaction(-6, "p", "H", "average photon heating number (MeV/collision)", "MeV", True),
    Reaction(1, "p", "σt,γn", "photonuclear total cross section", "b", True),
    Reaction(2, "p", "σne,γn", "photonuclear non-elastic cross section", "b", True),
    Reaction(3, "p", "σel,γn", "photonuclear elastic cross section", "b", True),
    Reaction(4, "p", "Hγn", "average photonuclear heating number (MeV/collision)", "MeV", True),
    Reaction(18, "p", "(γ,f)", "photofission cross section", "b", True),
] + [
    Reaction(sign * r, "h", sym, d, u, True)
    for sign in (1, -1)
    for r, sym, d, u in [(1, "σt", "total cross section", "b"),
                         (2, "σne", "non-elastic cross section", "b"),
                         (3, "σel", "elastic cross section", "b"),
                         (4, "H", "average proton heating number (MeV/collision)", "MeV")]
] + [
    Reaction(r, "e", sym, d, u, True) for r, sym, d, u in [
        (1, "S_col", "de/dx electron collision stopping power", "MeV·cm²/g"),
        (2, "S_rad", "de/dx electron radiative stopping power", "MeV·cm²/g"),
        (3, "S_tot", "de/dx total electron stopping power", "MeV·cm²/g"),
        (4, "range", "electron range", "g/cm²"),
        (5, "Y", "electron radiation yield", ""),
        (6, "β²", "relativistic β²", ""),
        (7, "δ", "stopping power density correction", ""),
        (8, "rad/col", "ratio of radiative to collision stopping powers", ""),
        (9, "drange", "drange", "?"),
        (10, "dyield", "dyield", "?"),
        (11, "MG", "MG array values", "?"),
        (12, "QAV", "QAV array values", "?"),
        (13, "EAR", "EAR array values", "?"),
    ]
]
# Units of the electron entries are not given in Table 5.19; the stopping-power
# and range units above are the conventional ones, and "?" means unknown.

_MT: list[tuple[int, str, str, str]] = [
    (1, "(n,total)", "total", "b"),
    (2, "(n,elastic)", "elastic scattering", "b"),
    (3, "(n,nonelastic)", "nonelastic (total − elastic)", "b"),
    (4, "(n,n')", "total inelastic scattering (sum of 50–91)", "b"),
    (5, "(n,anything)", "sum of reactions not given explicitly", "b"),
    (10, "(n,continuum)", "total continuum reaction", "b"),
    (11, "(n,2nd)", "two neutrons and a deuteron", "b"),
    (16, "(n,2n)", "two neutrons out", "b"),
    (17, "(n,3n)", "three neutrons out", "b"),
    (18, "(n,f)", "total fission (19+20+21+38)", "b"),
    (19, "(n,f)", "first-chance fission", "b"),
    (20, "(n,nf)", "second-chance fission", "b"),
    (21, "(n,2nf)", "third-chance fission", "b"),
    (22, "(n,nα)", "neutron and alpha", "b"),
    (23, "(n,n3α)", "neutron and three alphas", "b"),
    (24, "(n,2nα)", "two neutrons and an alpha", "b"),
    (25, "(n,3nα)", "three neutrons and an alpha", "b"),
    (27, "(n,abs)", "absorption (18 + 101)", "b"),
    (28, "(n,np)", "neutron and proton", "b"),
    (29, "(n,n2α)", "neutron and two alphas", "b"),
    (30, "(n,2n2α)", "two neutrons and two alphas", "b"),
    (32, "(n,nd)", "neutron and deuteron", "b"),
    (33, "(n,nt)", "neutron and triton", "b"),
    (34, "(n,n³He)", "neutron and helium-3", "b"),
    (35, "(n,nd2α)", "neutron, deuteron and two alphas", "b"),
    (36, "(n,nt2α)", "neutron, triton and two alphas", "b"),
    (37, "(n,4n)", "four neutrons out", "b"),
    (38, "(n,3nf)", "fourth-chance fission", "b"),
    (41, "(n,2np)", "two neutrons and a proton", "b"),
    (42, "(n,3np)", "three neutrons and a proton", "b"),
    (44, "(n,n2p)", "neutron and two protons", "b"),
    (45, "(n,npα)", "neutron, proton and alpha", "b"),
    (91, "(n,n'c)", "inelastic scattering to the continuum", "b"),
    (101, "(n,disap)", "disappearance: sum of 102–117 (no neutron out)", "b"),
    (102, "(n,γ)", "radiative capture", "b"),
    (103, "(n,p)", "proton out", "b"),
    (104, "(n,d)", "deuteron out", "b"),
    (105, "(n,t)", "triton out", "b"),
    (106, "(n,³He)", "helium-3 out", "b"),
    (107, "(n,α)", "alpha out", "b"),
    (108, "(n,2α)", "two alphas out", "b"),
    (109, "(n,3α)", "three alphas out", "b"),
    (111, "(n,2p)", "two protons out", "b"),
    (112, "(n,pα)", "proton and alpha", "b"),
    (113, "(n,t2α)", "triton and two alphas", "b"),
    (114, "(n,d2α)", "deuteron and two alphas", "b"),
    (115, "(n,pd)", "proton and deuteron", "b"),
    (116, "(n,pt)", "proton and triton", "b"),
    (117, "(n,dα)", "deuteron and alpha", "b"),
    (152, "(n,5n)", "five neutrons out", "b"),
    (153, "(n,6n)", "six neutrons out", "b"),
    (154, "(n,2nt)", "two neutrons and a triton", "b"),
    (155, "(n,tα)", "triton and alpha", "b"),
    (156, "(n,4np)", "four neutrons and a proton", "b"),
    (157, "(n,3nd)", "three neutrons and a deuteron", "b"),
    (158, "(n,ndα)", "neutron, deuteron and alpha", "b"),
    (159, "(n,2npα)", "two neutrons, proton and alpha", "b"),
    (160, "(n,7n)", "seven neutrons out", "b"),
    (161, "(n,8n)", "eight neutrons out", "b"),
    (162, "(n,5np)", "five neutrons and a proton", "b"),
    (163, "(n,6np)", "six neutrons and a proton", "b"),
    (164, "(n,7np)", "seven neutrons and a proton", "b"),
    (165, "(n,4nα)", "four neutrons and an alpha", "b"),
    (166, "(n,5nα)", "five neutrons and an alpha", "b"),
    (167, "(n,6nα)", "six neutrons and an alpha", "b"),
    (168, "(n,7nα)", "seven neutrons and an alpha", "b"),
    (169, "(n,4nd)", "four neutrons and a deuteron", "b"),
    (170, "(n,5nd)", "five neutrons and a deuteron", "b"),
    (171, "(n,6nd)", "six neutrons and a deuteron", "b"),
    (172, "(n,3nt)", "three neutrons and a triton", "b"),
    (173, "(n,4nt)", "four neutrons and a triton", "b"),
    (174, "(n,5nt)", "five neutrons and a triton", "b"),
    (175, "(n,6nt)", "six neutrons and a triton", "b"),
    (176, "(n,2n³He)", "two neutrons and helium-3", "b"),
    (177, "(n,3n³He)", "three neutrons and helium-3", "b"),
    (178, "(n,4n³He)", "four neutrons and helium-3", "b"),
    (179, "(n,3n2p)", "three neutrons and two protons", "b"),
    (180, "(n,3n3α)", "three neutrons and three alphas", "b"),
    (181, "(n,3npα)", "three neutrons, proton and alpha", "b"),
    (182, "(n,dt)", "deuteron and triton", "b"),
    (183, "(n,npd)", "neutron, proton and deuteron", "b"),
    (184, "(n,npt)", "neutron, proton and triton", "b"),
    (185, "(n,ndt)", "neutron, deuteron and triton", "b"),
    (186, "(n,np³He)", "neutron, proton and helium-3", "b"),
    (187, "(n,nd³He)", "neutron, deuteron and helium-3", "b"),
    (188, "(n,nt³He)", "neutron, triton and helium-3", "b"),
    (189, "(n,ntα)", "neutron, triton and alpha", "b"),
    (190, "(n,2n2p)", "two neutrons and two protons", "b"),
    (191, "(n,p³He)", "proton and helium-3", "b"),
    (192, "(n,d³He)", "deuteron and helium-3", "b"),
    (193, "(n,³Heα)", "helium-3 and alpha", "b"),
    (194, "(n,4n2p)", "four neutrons and two protons", "b"),
    (195, "(n,4n2α)", "four neutrons and two alphas", "b"),
    (196, "(n,4npα)", "four neutrons, proton and alpha", "b"),
    (197, "(n,3p)", "three protons out", "b"),
    (198, "(n,n3p)", "neutron and three protons", "b"),
    (199, "(n,3n2pα)", "three neutrons, two protons and alpha", "b"),
    (200, "(n,5n2p)", "five neutrons and two protons", "b"),
    (201, "(n,Xn)", "total neutron production (σ × multiplicity)", "b"),
    (202, "(n,Xγ)", "total photon production (σ × multiplicity)", "b"),
    (203, "(n,Xp)", "total proton production", "b"),
    (204, "(n,Xd)", "total deuteron production", "b"),
    (205, "(n,Xt)", "total triton production", "b"),
    (206, "(n,X³He)", "total helium-3 production", "b"),
    (207, "(n,Xα)", "total alpha production (helium production)", "b"),
    (301, "heating", "energy-release (heating) cross section, KERMA", "eV·b"),
    (443, "kerma", "kinematic KERMA", "eV·b"),
    (444, "damage", "damage-energy production cross section", "eV·b"),
    (452, "ν total", "total neutrons per fission", ""),
    (455, "ν delayed", "delayed neutrons per fission", ""),
    (456, "ν prompt", "prompt neutrons per fission", ""),
]

_LEVELS = [  # (first MT, ground-state MT, continuum MT, outgoing particle, name)
    (50, 51, 91, "n", "neutron"), (600, 600, 649, "p", "proton"), (650, 650, 699, "d", "deuteron"),
    (700, 700, 749, "t", "triton"), (750, 750, 799, "³He", "helium-3"), (800, 800, 849, "α", "alpha"),
    (875, 875, 891, "2n", "two neutrons"),
]


def _level_reactions() -> list[tuple[int, str, str, str]]:
    out = []
    for base, first, cont, sym, name in _LEVELS:
        for mt in range(first, cont):
            i = mt - base
            state = "ground state" if i == 0 else f"excited level {i}"
            out.append((mt, f"(n,{sym}{i})", f"{name} out, residual in {state}", "b"))
        if base != 50:                                  # 91 is listed explicitly
            out.append((cont, f"(n,{sym}c)", f"{name} out, residual in the continuum", "b"))
    return out


MT = sorted([Reaction(mt, "n", s, d, u) for mt, s, d, u in _MT + _level_reactions()],
            key=lambda r: r.r)


def catalog(particle: str) -> list[Reaction]:
    """Everything an FM on a tally of this particle can reference, special first."""
    special = [r for r in SPECIAL if r.particle == particle]
    return special + (MT if particle == "n" else [])


def table_lookup(particle: str, r: int) -> bool:
    """True when MCNP resolves R from the nuclide's table rather than this list:
    any positive R on neutron, photonuclear or proton tallies (MTs, yields
    1000·k + R, photon-production MT·1000 + i)."""
    return r > 0 and particle in ("n", "p", "h")


def lookup(particle: str, r: int) -> Reaction | None:
    """Reaction ``r`` for a particle, or None."""
    return next((x for x in catalog(particle) if x.r == r), None)
