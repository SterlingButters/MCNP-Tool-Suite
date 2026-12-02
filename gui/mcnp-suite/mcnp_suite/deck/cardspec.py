"""Catalogue of the source, physics and variance-reduction cards the GUI edits.

A rough first pass over MCNP 6.3.2 manual §5.7 (physics), §5.8 (sources) and
§5.12 (variance reduction): every field has the manual's name, a short label, its
default (shown as the placeholder; blank = MCNP's default), listed choices where
the manual gives them, and the section and page. Adding a card or a field here is
all it takes for it to appear in its tab.

Card styles
  positional   entries in order, blanks written as J            (PHYS:N, CUT:P, KCODE)
  keyword      KEY=value entries                                (SDEF, KOPTS, TROPT)
  list         one free list of entries                         (KSRC, WWE:P, MODE)
Per-particle cards (``particle=True``) appear once for each particle on MODE.
Cell parameters (``CELL_PARAMS``) are columns of a per-cell table.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class F:
    name: str                 # manual's entry name
    label: str = ""
    default: str = ""         # placeholder text: MCNP's default
    options: tuple = ()       # (value, label) pairs -> dropdown
    help: str = ""
    kind: str = "text"        # text | number


@dataclass(frozen=True)
class Card:
    key: str                  # mnemonic, upper case, no particle: "PHYS", "SDEF"
    title: str
    ref: str                  # "§5.7.2, p. 338"
    style: str                # positional | keyword | list
    fields: tuple = ()
    particle: bool = False    # one card per MODE particle (PHYS:N, CUT:P, …)
    particles: tuple = ()     # restrict to these designators (empty = any)
    group: str = ""
    note: str = ""
    after: tuple = ()         # place a new card after these mnemonics
    lead: bool = False        # shown first, set apart (NPS, CTME in the VR tab; the first open)


def O(*pairs):
    """Dropdown options from (value, label) pairs: (value, 'value – label')."""
    return tuple((str(v), f"{v} – {lab}" if lab else str(v)) for v, lab in pairs)


ONOFF = O((0, "off"), (1, "on"))

# ======================================================================= SOURCES
SOURCES = [
    Card("SDEF", "General source", "§5.8.1, p. 394", "keyword", group="Source", fields=(
        F("PAR", "Particle(s)", "n (lowest on MODE)",
          help="Symbol or number; several allowed (PAR = n p). Cosmic: CR, CH, CA, BG, BN, BP"),
        F("ERG", "Energy (MeV)", "14", help="Value, Dn, or Fvar=Dn"),
        F("POS", "Position x y z", "0 0 0", help="Reference point for position sampling"),
        F("CEL", "Cell", "from position"),
        F("SUR", "Surface", "0 (volume source)"),
        F("TME", "Time (shakes)", "0"),
        F("DIR", "Direction cosine μ", "isotropic / cosine on surface",
          help="Cosine of the angle to VEC; azimuth is always uniform"),
        F("VEC", "Reference vector", "surface normal",
          help="Required for a directional volume source"),
        F("NRM", "Normal sign", "+1", options=O((1, ""), (-1, ""))),
        F("RAD", "Radius", "0", help="From POS or AXS"),
        F("EXT", "Extent", "0", help="Volume: distance along AXS; surface: cosine from AXS"),
        F("AXS", "Axis vector", "none"),
        F("X", "x", "0"), F("Y", "y", "0"), F("Z", "z", "0"),
        F("CCC", "Cookie-cutter cell", "none"),
        F("ARA", "Surface area", "none", help="Only for point-detector contributions from a plane source"),
        F("WGT", "Weight", "1"),
        F("TR", "Transformation", "none", help="n or Dn"),
        F("EFF", "Rejection efficiency", "0.01"),
        F("BEM", "Beam emittance", "", help="exn eyn bml"),
        F("BAP", "Beam aperture", "", help="ba1 ba2 u"),
        F("LOC", "Cosmic location", "", help="lat lng alt (with PAR = CR/CH/CA)"),
        F("DAT", "Cosmic date", "", help="m d y"),
    ), note="A field that takes a distribution lists the deck's (Dn): pick one, or type a "
            "value. A library distribution is added to the deck in Distributions first."),
    Card("KCODE", "Criticality source", "§5.8.10, p. 435", "positional", group="Criticality",
         fields=(F("nsrck", "Histories per cycle", "1000"), F("rkk", "Initial keff", "1.0"),
                 F("ikz", "Cycles skipped", "30"), F("kct", "Total cycles", "ikz + 100"),
                 F("msrk", "Source-point storage", "max(4500, 2·nsrck)"),
                 F("knrm", "Normalization", "0", options=O((0, "by weight"), (1, "by histories"))),
                 F("mrkp", "Max cycle values kept", "6500"),
                 F("kc8", "Summary cycles", "1", options=O((0, "all cycles"), (1, "active only"))))),
    Card("KSRC", "Initial fission source points", "§5.8.11, p. 436", "list", group="Criticality",
         fields=(F("points", "x y z triples", "", help="x1 y1 z1 x2 y2 z2 …"),)),
    Card("KOPTS", "Criticality options", "§5.8.12, p. 437", "keyword", group="Criticality", fields=(
        F("BLOCKSIZE", "Cycles per outer iteration", "10"),
        F("KINETICS", "Point-kinetics parameters", "NO", options=O(("YES", ""), ("NO", ""))),
        F("PRECURSOR", "Precursor details", "NO", options=O(("YES", ""), ("NO", ""))),
        F("KSENTAL", "Sensitivity output", "", options=O(("MCTAL", ""))),
        F("FMAT", "Fission matrix", "NO", options=O(("YES", ""), ("NO", ""))),
        F("FMATNX", "Fission matrix nx", ""), F("FMATNY", "ny", ""), F("FMATNZ", "nz", ""),
    )),
    Card("HSRC", "Shannon-entropy mesh", "§5.8.13, p. 440", "positional", group="Criticality",
         fields=(F("nx", "nx"), F("xmin", "x min"), F("xmax", "x max"),
                 F("ny", "ny"), F("ymin", "y min"), F("ymax", "y max"),
                 F("nz", "nz"), F("zmin", "z min"), F("zmax", "z max")),
         note="Absent or incomplete: MCNP picks a mesh from the source points."),
    Card("SSW", "Surface source write", "§5.8.8, p. 428", "keyword", group="Surface source",
         fields=(F("_lead", "Surfaces (cells)", "", help="s1 s2 (c1 … cJ) s3 … with signs"),
                 F("SYM", "Symmetry", "0", options=O((0, "none"), (1, "spherical"), (2, "spherical, both senses"))),
                 F("PTY", "Particle types", "all"), F("CEL", "Fission-source cells", ""))),
    Card("SSR", "Surface source read", "§5.8.9, p. 429", "keyword", group="Surface source", fields=(
        F("OLD", "Old surfaces", "all"), F("CEL", "Old cells", "all"),
        F("NEW", "New surfaces", "same as OLD"), F("PTY", "Particle types", "all"),
        F("COL", "Collision option", "0", options=O((-1, "uncollided only"), (0, "all"),
                                                    (1, "collided only"))),
        F("WGT", "Weight multiplier", "1"), F("TR", "Transformation", "none"),
        F("PSC", "Point-detector constant", ""), F("AXS", "Axis", ""), F("EXT", "Extent", ""),
        F("POA", "Polar-angle cutoff", "0"), F("BCW", "Spherical cylinder window", ""))),
]
# (SC, the source comment, isn't offered: distributions are named in Distributions, and
# that name is written as their SCn card)

# ======================================================================= PHYSICS
PHYS_N = Card("PHYS", "Neutron physics", "§5.7.2, p. 338", "positional", particle=True,
              particles=("N",), group="Particle physics", fields=(
    F("emax", "Max energy (MeV)", "100"), F("emcnf", "Analog below (MeV)", "0"),
    F("iunr", "Unresolved probability tables", "0", options=O((0, "on"), (1, "off"))),
    F("J"), F("J"), F("J"),
    F("coilf", "Light-ion recoil / NCIA", "0", options=O((0, "off"), (3, "recoil"), (5, "NCIA"))),
    F("cutn", "Table/model cutoff (MeV)", "-1", help="−1: use tables up to their limit"),
    F("ngam", "Secondary photons", "1", options=O((0, "none"), (1, "from tables"), (2, "CGM model"))),
    F("J"), F("J"),
    F("i_int_model", "Nuclear interactions", "0",
      options=O((-1, "none"), (0, "on"), (1, "attenuation only"), (2, "remove"))),
    F("i_els_model", "Nuclear elastic", "0", options=O((-1, "off"), (0, "on"))),
))
PHYS_P = Card("PHYS", "Photon physics", "§5.7.2, p. 342", "positional", particle=True,
              particles=("P",), group="Particle physics", fields=(
    F("emcpf", "Detailed physics below (MeV)", "100"),
    F("ides", "Electrons from photons", "0", options=O((0, "on"), (1, "off"))),
    F("nocoh", "Coherent scattering", "0", options=O((0, "on"), (1, "off"))),
    F("ispn", "Photonuclear", "0", options=O((-1, "biased"), (0, "off"), (1, "analog"))),
    F("nodop", "Doppler broadening", "0", options=O((0, "on"), (1, "off"))),
    F("J"), F("fism", "Photofission method", "0", options=O((0, "average"), (1, "sampled"))),
))
PHYS_E = Card("PHYS", "Electron physics", "§5.7.2, p. 345", "positional", particle=True,
              particles=("E",), group="Particle physics", fields=(
    F("emax", "Max energy (MeV)", "100"),
    F("ides", "Photons from electrons", "0", options=O((0, "on"), (1, "off"))),
    F("iphot", "Electrons from photons", "0", options=O((0, "on"), (1, "off"))),
    F("ibad", "Bremsstrahlung angles", "0", options=O((0, "full"), (1, "simple"))),
    F("istrg", "Straggling", "0", options=O((0, "sampled"), (1, "expected value"))),
    F("bnum", "Bremsstrahlung photons", "1"), F("xnum", "X-rays", "1"),
    F("rnok", "Knock-on electrons", "1"), F("enum", "Photon-induced electrons", "1"),
    F("numb", "Bremsstrahlung on every substep", "0"),
    F("i_mcs_model", "Multiple scattering", "0", options=O((-1, "off"), (0, "on"))),
    F("mode_electron_elastic", "Elastic model", "0"), F("J"),
    F("efac", "Stopping-power spacing", "0.917", help="0.8 ≤ efac ≤ 0.99"),
    F("electron_method_boundary", "Single-event below (MeV)", "0.001"),
    F("ckvnum", "Cerenkov fraction", "0"),
))
PHYS_H = Card("PHYS", "Proton physics", "§5.7.2, p. 350", "positional", particle=True,
              particles=("H",), group="Particle physics", fields=(
    F("emax", "Max energy (MeV)", "100"), F("ean", "Analog below (MeV)", "0"),
    F("tabl", "Table/model cutoff (MeV)", "-1"), F("J"),
    F("istrg", "Straggling", "0", options=O((0, "Vavilov"), (1, "continuous"))), F("J"),
    F("recl", "Light-ion recoil", "0"), F("J"), F("J"), F("J"),
    F("i_mcs_model", "Multiple scattering", "0", options=O((-1, "off"), (0, "on"))),
    F("i_int_model", "Nuclear interactions", "0",
      options=O((-1, "none"), (0, "on"), (1, "attenuation only"), (2, "remove"))),
    F("i_els_model", "Nuclear elastic", "0", options=O((-1, "off"), (0, "on"))),
    F("efac", "Stopping-power spacing", "0.917"), F("J"),
    F("ckvnum", "Cerenkov fraction", "0"), F("drp", "Delta-ray cutoff", "0"),
))
PHYS_OTHER = Card("PHYS", "Physics (other particles)", "§5.7.2, p. 353", "positional",
                  particle=True, group="Particle physics", fields=(
    F("emax", "Max energy (MeV)", "100"), F("J"), F("tabl", "Table/model cutoff", "-1"), F("J"),
    F("istrg", "Straggling", "0", options=O((0, "Vavilov"), (1, "continuous"))), F("J"),
    F("xmunum", "Muon x-rays", "0"), F("xmugam", "Muon capture gammas", "0"), F("J"), F("J"),
    F("i_mcs_model", "Multiple scattering", "0", options=O((-1, "off"), (0, "on"))),
    F("i_int_model", "Nuclear interactions", "0",
      options=O((-1, "none"), (0, "on"), (1, "attenuation only"), (2, "remove"))),
    F("i_els_model", "Nuclear elastic", "0", options=O((-1, "off"), (0, "on"))),
    F("efac", "Stopping-power spacing", "0.917"), F("J"),
    F("ckvnum", "Cerenkov fraction", "0"), F("drp", "Delta-ray cutoff", "0"),
))
PHYSICS = [
    Card("MODE", "Particles transported", "§5.7.1, p. 337", "list", group="Problem",
         fields=(F("particles", "Particles", "n", help="e.g. n p e"),)),
    PHYS_N, PHYS_P, PHYS_E, PHYS_H, PHYS_OTHER,
    Card("CUT", "Time, energy and weight cutoffs", "§5.7.4, p. 356", "positional", particle=True,
         group="Cutoffs", fields=(
        F("t", "Time cutoff (shakes)", "very large"), F("e", "Energy cutoff (MeV)",
                                                       "n: 0, p/e: 0.001"),
        F("wc1", "Weight cutoff 1", "-0.5", help="Negative: relative to source weight"),
        F("wc2", "Weight cutoff 2", "-0.25"), F("swtm", "Min source weight", "auto"))),
    Card("TMP", "Free-gas temperatures (all cells)", "§5.7.5, p. 359", "list", group="Thermal",
         fields=(F("values", "kT per cell (MeV)", "2.53e-8"),),
         note="Per-cell values are also in the cell table; THTME sets the times."),
    Card("THTME", "Thermal times", "§5.7.6, p. 361", "list", group="Thermal",
         fields=(F("values", "Times (shakes)", "0"),)),
    Card("DBRC", "Doppler-broadening resonance correction", "§5.7.7, p. 362", "keyword",
         group="Thermal", fields=(F("ENDF", "ENDF version", "", options=O((7, ""), (8, ""))),
                                  F("EMAX", "Up to (MeV)", "2.1e-4"),
                                  F("ISOS", "Nuclides", "", help="target identifiers"))),
    Card("TOTNU", "Total ν (prompt + delayed)", "§5.7, p. 337", "list", group="Fission",
         fields=(F("value", "Prompt only?", "", options=O(("NO", "prompt ν only"))),),
         note="Present without an entry: total ν (the default)."),
    Card("FMULT", "Fission multiplicity", "§5.7.9, p. 374", "keyword", group="Fission", fields=(
        F("_lead", "Target", "", help="target identifier, e.g. 94240"),
        F("SFNU", "Spontaneous ν", ""), F("WIDTH", "Gaussian width", ""),
        F("SFYIELD", "SF yield (n/s·g)", ""), F("WATT", "Watt a b", ""),
        F("METHOD", "Sampling method", "", options=O((0, "Gaussian, Terrell"), (1, "Gaussian, Lestone"),
                                                     (3, "LLNL"), (5, "FREYA"), (6, "CGMF"), (7, "FIER"))),
        F("DATA", "Multiplicity data", "", options=O((0, ""), (1, ""), (2, ""), (3, ""))),
        F("SHIFT", "ν shift", "", options=O((0, ""), (1, ""), (2, ""), (3, ""), (4, ""))))),
    Card("ACT", "Delayed particles (activation)", "§5.7.3, p. 353", "keyword", group="Fission",
         fields=(
        F("FISSION", "From fission", "n", options=O(("none", ""), ("all", ""), ("n", ""), ("p", ""))),
        F("NONFISS", "From other reactions", "none", options=O(("none", ""), ("all", ""), ("n", ""), ("p", ""))),
        F("DN", "Delayed neutrons", "", options=O(("model", ""), ("library", ""), ("both", ""), ("prompt", ""))),
        F("DG", "Delayed gammas", "none", options=O(("lines", ""), ("mg", ""), ("none", ""))),
        F("THRESH", "Line fraction kept", "0.95"), F("DNBIAS", "Delayed neutrons per event", ""),
        F("NAP", "Activation products listed", "10"), F("PECUT", "Gamma cutoff (MeV)", "0"),
        F("HLCUT", "Half-life cutoff (s)", "0"),
        F("SAMPLE", "Sampling", "", options=O(("correlate", ""), ("uncorrelate", ""))))),
    Card("MPHYS", "Model physics", "§5.7.8, p. 363", "list", group="Models",
         fields=(F("toggle", "Models", "on above tables", options=O(("ON", ""), ("OFF", ""))),)),
    Card("LCA", "Intranuclear cascade (LCA)", "§5.7.8, p. 364", "positional", group="Models",
         fields=(F("ielas", "Elastic", "", options=O((0, "off"), (1, "neutrons"), (2, "n and p"))),
                 F("ipreq", "Pre-equilibrium", "", options=ONOFF),
                 F("iexisa", "Model choice", "", options=O((0, "Bertini"), (1, "Bertini + ISABEL"), (2, "ISABEL"))),
                 F("ichoic", "ISABEL controls", "0023"), F("jcoul", "Coulomb barrier", "1", options=ONOFF),
                 F("nexite", "Subtract recoil", "1", options=ONOFF), F("npidk", "Pion termination", ""),
                 F("noact", "Transport options", "1"),
                 F("icem", "Alternative model", "", options=O((0, "Bertini/ISABEL"), (1, "CEM03"), (2, "INCL4"))),
                 F("ilaq", "Light ions", ""), F("nevtype", "GEM2 evaporation particles", "66"))),
    Card("LCB", "Model energy boundaries", "§5.7.8, p. 367", "positional", group="Models",
         fields=(F("flenb1", "", "3500"), F("flenb2", "", "3500"), F("flenb3", "", "2500"),
                 F("flenb4", "", "2500"), F("flenb5", "", "800"), F("flenb6", "", "800"),
                 F("ctofe", "INC escape cutoff", "-1.0"), F("flim0", "Max correction", "-1"))),
    Card("LCC", "INCL / ABLA", "§5.7.8, p. 369", "positional", group="Models",
         fields=(F("stincl", "Cascade time scale", "1.0"), F("v0incl", "Potential depth (MeV)", "45"),
                 F("xfoisaincl", "Pauli impact", "8.0"), F("npaulincl", "Pauli blocking", "0"),
                 F("nosurfincl", "Diffuse surface", ""), F("J"), F("J"),
                 F("ecutincl", "Bertini below (MeV)", "0"), F("ebankincl", "INCL bank cutoff", ""),
                 F("ebankabla", "ABLA bank cutoff", ""))),
    Card("LEA", "Evaporation and de-excitation", "§5.7.8, p. 370", "positional", group="Models",
         fields=(F("ipht", "De-excitation photons", "", options=ONOFF),
                 F("icc", "PHT physics level", ""), F("nobalc", "Cascade balance", ""),
                 F("nobale", "Evaporation balance", ""), F("ifbrk", "Fermi breakup", ""),
                 F("ilvden", "Level density", ""), F("ievap", "Evaporation/fission", ""),
                 F("nofis", "Fission", "1", options=ONOFF))),
    Card("LEB", "Level-density parameters", "§5.7.8, p. 372", "positional", group="Models",
         fields=(F("yzere", "Y0 (Z ≤ 70)", "1.5"), F("bzere", "B0 (Z ≤ 70)", "8"),
                 F("yzero", "Y0 (Z ≥ 71)", "1.5"), F("bzero", "B0 (Z ≥ 71)", "10"))),
    Card("TROPT", "Transport options", "§5.7.10, p. 379", "keyword", group="Models", fields=(
        F("MCSCAT", "Multiple Coulomb scattering", "fnal1",
          options=O(("off", ""), ("fnal1", ""), ("gaussian", ""), ("fnal2", ""))),
        F("ELOSS", "Energy loss", "strag1", options=O(("off", ""), ("strag1", ""), ("csda", ""))),
        F("NREACT", "Nuclear reactions", "on", options=O(("off", ""), ("on", ""), ("atten", ""), ("remove", ""))),
        F("NESCAT", "Nuclear elastic", "on", options=O(("off", ""), ("on", ""))),
        F("GENXS", "Cross-section generation", "", help="filename (default inxc)"))),
    Card("FIELD", "Gravitational field", "§5.7.13, p. 391", "keyword", group="Fields",
         fields=(F("_lead", "Entries", "", help="see §5.7.13"),)),
    Card("COSYP", "COSY map prefix", "§5.7.12, p. 386", "list", group="Fields",
         fields=(F("values", "prefix axsh axsv emap…"),)),
    Card("RAND", "Random numbers", "§5.13.2, p. 588", "keyword", group="Random numbers",
         note="SFC64 (GEN=8) is the manual's recommendation for every use; a different SEED "
              "(or HIST) gives an independent run of the same problem.",
         fields=(F("GEN", "Generator", "1", options=O(
                     (1, "1: Lehmer 48-bit LCG"), (2, "2: L'Ecuyer 63-bit LCG 1"),
                     (3, "3: L'Ecuyer LCG 2"), (4, "4: L'Ecuyer LCG 3"),
                     (5, "5: L'Ecuyer LCG 4"), (6, "6: L'Ecuyer LCG 5"),
                     (7, "7: L'Ecuyer LCG 6"), (8, "8: SFC64 (recommended)"))),
                 F("SEED", "Seed", "19073486328125",
                   help="for generators 1–7 it must end in an odd digit"),
                 F("STRIDE", "Stride", "152917",
                   help="random numbers between source particles (not used by SFC64)"),
                 F("HIST", "First history", "1",
                   help="start with the random numbers of history n (debugging, or another "
                        "sequence for the same problem)"))),
    Card("LOST", "Lost particles", "§5.13.12, p. 620", "positional", group="Debugging",
         note="Losing more than 10 particles is rarely justifiable.", fields=(
        F("lost1", "Lost particles before stopping", "10"),
        F("lost2", "Debug prints of lost particles", "10"))),
    Card("DBCN", "Debug information", "§5.13.11, p. 611", "positional", group="Debugging",
         note="Meant for MCNP developers: change an entry only knowing its side effects. "
              "Obsolete (1, 8, 13, 14: use RAND) and unused entries are left out.",
         fields=(
        F("J"),
        F("x2", 'Debug print interval', '0', help='print a line for every x2-th history'),
        F("x3", 'Event log from history', '0', help='event-log printing for histories x3 .. x4'),
        F("x4", 'Event log to history', '0', help=''),
        F("x5", 'Events per history in the log', '600', help=''),
        F("x6", 'Detector/DXTRAN underflow limit', '80', help="50 ≤ x6 ≤ 200: a point-detector (F5) or DXTRAN contribution whose attenuation λ (mean free paths to the detector or sphere) exceeds x6 is dropped as 'underflow in transmission'. Change only with care (manual, Note 2)."),
        F("J"),
        F("J"),
        F("x9", 'Coincident-surface tolerance (cm)', '1e-4', help='repeated structures'),
        F("x10", 'Stable half-life threshold (s)', '1.5768e16', help=''),
        F("x11", 'Collision lines in lost-particle logs', '0', help='non-zero: print them'),
        F("x12", 'Expected random numbers', '0', help='compare with the count used, on the last line'),
        F("J"),
        F("J"),
        F("x15", 'Print shifted CI and VOV per bin', '0', help='non-zero: print them (not in a restart)'),
        F("x16", 'History-score grid scale (tables 161/162)', '1', help='negative: accrue negative scores'),
        F("x17", 'Secondary-electron angle treatment', '0', help='0 default, >0 alternate, <0 MCNP4A'),
        F("x18", 'Electron energy indexing', '2', help='0 MCNP (bin-centred), 1 ITS, 2 Landau sampling'),
        F("J"),
        F("J"),
        F("J"),
        F("J"),
        F("x23", 'Pulse-height VR trees', '0', help='0 when needed, 1 always, -1 never'),
        F("x24", 'Surface-flux grazing cut-off |μ|', '0.001', help='0 = 0.001'),
        F("J"),
        F("J"),
        F("x27", 'Promote antiparticles', '0', help='1: lump particle / antiparticle (MCNPX)'),
        F("x28", 'Bank size', '2048', help='128 for KCODE, 16384 high-energy'),
        F("J"),
        F("J"),
        F("J"),
        F("x32", 'GENXS internal bremsstrahlung (CEM/LAQGSM)', '0', help=''),
        F("x33", 'Heavy-ion stopping-power smoothing', '0', help=''),
        F("J"),
        F("x35", 'No spreading of μ- capture excitation', '0', help=''),
        F("x36", 'Old μ- induced gamma data', '0', help=''),
        F("x37", 'GENXS bremsstrahlung minimum (MeV)', '30', help=''),
        F("x38", 'Old BARPOL.dat (1996)', '0', help='non-zero: MCNPX default'),
        F("x39", 'MacFarlane/Little S(α,β) sampling', '0', help='non-zero: MCNPX default'),
        F("x40", 'Write MCPLIB and xsdir lines', '0', help=''),
        F("x41", 'Print photon/electron data', '0', help=''),
        F("x42", 'Model cross-section method', '0', help='>0 MCNPX, <0 earlier MCNP6'),
        F("x43", 'Photon form-factor interpolation', '2', help='0 linear (MCNPX), 2 log-log'),
        F("x44", 'Force one photon interaction', '0', help='1 incoherent, 2 coherent, 3 photoelectric, 4 pair'),
        F("x45", 'MCNPX elastic scattering method', '0', help=''),
        F("x46", 'CEM-to-LAQGSM photonuclear boundary (MeV)', '0', help='0: default'),
        F("x47", 'Lal cosmic-ray spectra', '0', help='0: CLEM'),
        F("x48", 'Insist on threading', '0', help=''),
        F("x49", 'Skip some lattice input checks', '0', help='expert option for very large problems'),
        F("x50", 'Tally fluctuation chart format', '0', help='1 scientific + VOV, 2 also more digits'),
        F("x51", 'No photon-induced fluorescence', '0', help=''),
        F("x52", 'No Compton-induced relaxation', '0', help='1: MCNPX Auger emission'),
        F("x53", 'Traditional photoelectric fluorescence', '0', help=''),
        F("x54", 'ENDF law 9 sampling', '0', help=''),
        F("x55", 'Spontaneous decay integration time (s)', '20', help=''),
        F("J"),
        F("J"),
        F("J"),
        F("J"),
        F("x60", 'Count successes per high-energy model', '0', help=''),
        F("x61", 'Knock-on electron angle model', '0', help=''),
        F("J"),
        F("J"),
        F("J"),
        F("J"),
        F("x66", 'Single-event bremsstrahlung angles', '0', help=''),
        F("x67", 'Histories for the detector/DXTRAN average', '0', help="0: the TFC's NPS; >0 the first x67 histories set the average contribution for the DD roulette"),
        F("J"),
        F("x69", 'LJA array size', '', help='only when MCNP asks for it'),
        F("J"),
        F("x71", 'No model photonuclear', '0', help=''),
        F("x72", 'ELXS_MOD interpolation', '0', help='non-zero: random linear'),
        F("J"),
        F("J"),
        F("x75", 'Print F-matrix information', '0', help=''),
        F("x76", 'Print array storage after setup', '0', help=''),
        F("x77", 'Cross-section hash bins', '8192', help=''),
        F("J"),
        F("x79", 'PTRAC absorption / fission MTs', '0', help='non-zero: MT=2 for both'),
        F("J"),
        F("x81", 'Electron elastic: log-log within a table', '0', help=''),
        F("x82", 'Electron elastic: log-log between tables', '0', help=''),
        F("x83", 'Electron partial σ: log-log', '0', help=''),
        F("x84", 'Bremsstrahlung energy: log-log within a table', '0', help=''),
        F("x85", 'Bremsstrahlung energy: log-log between tables', '0', help=''),
        F("x86", 'Excitation energy: log-log', '0', help=''),
        F("x87", 'Knock-on energy: log-log within a table', '0', help=''),
        F("x88", 'Knock-on energy: log-log between tables', '0', help=''),
        F("x89", 'Ionization σ: log-log', '0', help=''),
        F("x90", 'Goudsmit-Saunderson terms', '240', help=''),
        F("x91", 'ROC curve minimum count', '', help=''),
        F("x92", 'ROC curve maximum count', '', help=''),
        F("J"),
        F("J"),
        F("J"),
        F("J"),
        F("J"),
        F("J"),
        F("J"),
        F("x100", 'Old coincident-surface method', '0', help='1: old method'))),
]

# ============================================================ VARIANCE REDUCTION
# SDEF variables that can be a distribution (Dn), §5.8.1
DIST_VARS = {"PAR", "ERG", "POS", "CEL", "SUR", "TME", "DIR", "VEC", "RAD", "EXT", "AXS", "X",
             "Y", "Z", "CCC", "ARA", "WGT", "TR"}

VR = [
    # how long the run is: first in the tab, since every VR choice is judged per history
    Card("NPS", "Histories", "§5.13.1.1, p. 586", "positional", group="Run length", lead=True,
         note="The run stops after this many histories (or earlier at CTME). A KCODE problem "
              "runs KCODE's cycles instead and ignores NPS.",
         fields=(F("npp", "Histories", "no limit", kind="number",
                   help="the total number of histories (cumulative on a restart; negative: "
                        "print an output at the last history and stop)"),
                 F("npsmg", "FIR direct-contribution histories", "all",
                   help="after this many, radiography (FIR) direct contributions use the "
                        "average so far"),
                 F("n_per_batch", "Histories per batch", "none",
                   help="for tallies with batch statistics; NPP is rounded up to a multiple"))),
    Card("CTME", "Computer time cutoff", "§5.13.1.2, p. 587", "positional", group="Run length",
         lead=True,
         fields=(F("tme", "Minutes", "no limit", kind="number",
                   help="computer time for the Monte Carlo part, in minutes (not cumulative on "
                        "a restart)"),)),
    Card("STOP", "Stop at a precision", "§5.13.1.3, p. 587", "keyword", group="Run length",
         lead=True,
         note="The run ends at the first of these that is met (NPS / CTME here, if given, act "
              "as those cards). The precision is checked at rendezvous points, on the tally's "
              "TF bin, so it may stop a little below the error asked for.",
         fields=(F("_lead", "Tally precision", "none",
                   help="F<k> <e>: stop when tally k's fluctuation-chart bin has a relative "
                        "error below e (e.g. F14 0.01)"),
                 F("NPS", "Histories", "", help="npp [npsmg], as the NPS card"),
                 F("CTME", "Minutes", "", help="computer time, as the CTME card"))),
    Card("VAR", "Variance reduction control", "§5.12.2, p. 554", "keyword", group="Control",
         fields=(F("RR", "Weight-window roulette", "ON", options=O(("ON", ""), ("OFF", ""))),)),
    Card("WWP", "Weight-window parameters", "§5.12.3, p. 557", "positional", particle=True,
         group="Weight windows", fields=(
        F("wupn", "Upper bound factor", "5"), F("wsurvn", "Survival factor", "3"),
        F("mxspln", "Max splits", "5"),
        F("mwhere", "Check at", "0", options=O((-1, "collisions"), (0, "both"), (1, "surfaces"))),
        F("switchn", "Lower bounds from", "0",
          options=O((-2, "IMP card"), (-1, "wwinp file"), (0, "WWN cards"), (1, "cell importances"))),
        F("mtime", "WWE holds", "0", options=O((0, "energies"), (1, "times"))),
        F("wnorm", "Normalization", "1"),
        F("etsplt", "Energy/time splitting", "0", options=ONOFF),
        F("wu", "Max lower bound", "none"), F("nmfp", "Mean free paths between checks", "1"))),
    Card("WWE", "Weight-window energies", "§5.12.3, p. 555", "list", particle=True,
         group="Weight windows", fields=(F("values", "Upper energies (MeV)", "one interval"),)),
    Card("WWT", "Weight-window times", "§5.12.3, p. 556", "list", particle=True,
         group="Weight windows", fields=(F("values", "Upper times (shakes)", "one interval"),)),
    Card("WWG", "Weight-window generator", "§5.12.4, p. 560", "positional", group="Generator",
         fields=(F("it", "Tally"), F("ic", "Cell (0 = mesh)", "0"), F("wg", "Lower bound", "0"),
                 F("J"), F("J"), F("J"), F("J"),
                 F("ie", "WWGE holds", "0", options=O((0, "energies"), (1, "times"))))),
    Card("WWGE", "Generator energies", "§5.12.4, p. 562", "list", particle=True, group="Generator",
         fields=(F("values", "Upper energies (MeV)", "10 groups"),)),
    Card("WWGT", "Generator times", "§5.12.4, p. 563", "list", particle=True, group="Generator",
         fields=(F("values", "Upper times (shakes)"),)),
    Card("MESH", "Weight-window mesh", "§5.12.4, p. 563", "keyword", group="Generator", fields=(
        F("GEOM", "Geometry", "XYZ", options=O(("XYZ", "rectangular"), ("CYL", "cylindrical"), ("SPH", "spherical"))),
        F("REF", "Reference point", "", help="required for the generator"),
        F("ORIGIN", "Origin", "0 0 0"), F("AXS", "Axis", "0 0 1"), F("VEC", "θ = 0 vector", "1 0 0"),
        F("IMESH", "x / r coarse meshes"), F("IINTS", "x / r fine counts", "1 each"),
        F("JMESH", "y / z coarse meshes"), F("JINTS", "y / z fine counts", "1 each"),
        F("KMESH", "z / θ coarse meshes"), F("KINTS", "z / θ fine counts", "1 each"))),
    Card("ESPLT", "Energy splitting and roulette", "§5.12.5, p. 567", "list", particle=True,
         group="Splitting", fields=(F("values", "r1 e1 r2 e2 …", "", help="r > 1 splits, r < 1 roulettes, below energy e"),)),
    Card("TSPLT", "Time splitting and roulette", "§5.12.6, p. 570", "list", particle=True,
         group="Splitting", fields=(F("values", "r1 t1 r2 t2 …"),)),
    Card("VECT", "Exponential-transform vectors", "§5.12.8, p. 574", "list", group="Transforms",
         fields=(F("values", "Vm xm ym zm …"),)),
    Card("DXT", "DXTRAN spheres", "§5.12.10, p. 576", "list", particle=True, group="DXTRAN",
         fields=(F("values", "x y z ri ro … dwc1 dwc2 dpwt"),)),
    Card("DD", "Detector diagnostics", "§5.12.11, p. 578", "list", group="DXTRAN",
         note="Applies to every detector and DXTRAN sphere (DD0). k: roulette contributions "
              "below k × the average (k < 0: below |k|; 0: no roulette); m: print the m "
              "largest contributions. The attenuation cut-off is DBCN x6 (Physics › Debugging).",
         fields=(F("values", "k1 m1 k2 m2 …", "0.1 1000 per detector"),)),
    Card("BBREM", "Bremsstrahlung biasing", "§5.12.14, p. 581", "list", group="Biasing",
         fields=(F("values", "b1 … b49 m1 …mK"),)),
    Card("PIKMT", "Photon-production biasing", "§5.12.15, p. 582", "list", group="Biasing",
         fields=(F("values", "target ipik mt pmt …"),)),
    Card("SPABI", "Secondary particle biasing", "§5.12.16, p. 583", "list", particle=True,
         group="Biasing", fields=(F("values", "P2 e1 s1 e2 s2 …"),)),
]

# Per-cell parameters: key (mnemonic), particle-dependent?, label, default, tab, ref
CELL_PARAMS = [
    ("IMP", True, "Importance", "1", "VR", "§5.12.1, p. 553"),
    ("WWN1", True, "Window lower bound (1st group)", "", "VR", "§5.12.3, p. 556"),
    ("FCL", True, "Forced collisions", "0", "VR", "§5.12.9, p. 574"),
    ("EXT", True, "Exponential transform", "0", "VR", "§5.12.7, p. 572"),
    ("PWT", False, "Photon weight", "-1", "VR", "§5.12.17, p. 584"),
    ("DXC1", True, "DXTRAN 1 contribution", "1", "VR", "§5.12.13, p. 581"),
    ("PD5", False, "Detector 5 contribution", "1", "VR", "§5.12.12, p. 580"),
    ("TMP", False, "Temperature kT (MeV)", "2.53e-8", "Physics", "§5.7.5, p. 359"),
    ("ELPT", True, "Energy cutoff (MeV)", "CUT", "Physics", "§5.7.4, p. 358"),
    # UNC (uncollided secondaries) is set per particle in Modifiers › Collisions
    ("NONU", False, "Fission (0 = capture)", "1", "Physics", "§5.7, p. 337"),
    ("COSY", False, "COSY map", "", "Physics", "§5.7.12, p. 386"),
    ("BFLCL", False, "Magnetic field", "", "Physics", "§5.7.12, p. 389"),
]
# what each cell parameter is and what goes in its cells (shown on hover over the header)
CELL_HINTS = {
    "IMP": "Cell importance (IMP:p = x). A number ≥ 0: particles entering a cell split (higher "
           "importance) or play roulette (lower); 0 kills them (the outside world). Ratios of "
           "neighbouring cells of 2–4 work best. §5.12.1",
    "WWN1": "Weight-window lower bound for the first energy (or time) window (WWN1:p). A weight: "
            "> 0 = the bound itself; 0 = no window game in that cell; −1 = kill particles there. "
            "Windows replace importances for that particle. §5.12.3",
    "FCL": "Forced collisions (FCL:p, neutrons and photons). A number from −1 to 1: > 0 forces "
           "collisions of every particle entering the cell (weight games after), < 0 only of "
           "particles entering it, without the games; 0 = off (default). §5.12.9",
    "EXT": "Exponential transform (EXT:p). 0 = off (default); a number 0 < p < 1 = a constant "
           "stretching parameter; S = p = Σc/Σt; optionally followed by Vm (towards the VECT "
           "vector m), e.g. 0.7V2 or SV1. §5.12.7",
    "PWT": "Photon weight (PWT): threshold weight of photons made at neutron collisions in the "
           "cell. > 0: relative to the source weight; < 0: also scaled by the importances "
           "(default −1); 0: one photon per collision; −1e6 = no photon production. §5.12.17",
    "DXC1": "DXTRAN contribution (DXC:p): probability (0–1) that a collision in this cell "
            "contributes to the DXTRAN sphere(s); 1 = always (default), small values save time "
            "in cells far away. §5.12.13",
    "PD5": "Point-detector contribution (PDn, n ending in 5): probability (0–1) that a collision "
           "in this cell contributes to detector n; 1 = always (default). Avoid 0 unless no "
           "contribution is possible. §5.12.12",
    "TMP": "Free-gas temperature kT of the cell in MeV (not kelvin): 2.53e-8 MeV = 293.6 K "
           "(default); kT = 8.617e-11 × T[K]. Use with the matching cross-section "
           "temperatures. §5.7.5",
    "ELPT": "Cell energy cutoff (ELPT:p) in MeV: particles below it are killed in this cell. The "
            "higher of this and CUT:p's energy cutoff applies. §5.7.4.6",
    "UNC": "Uncollided secondaries (UNC:p): 1 = secondaries born in this cell count as "
           "uncollided (default); 0 = as collided. Matters for the FT INC / FU uncollided "
           "flux bins. §5.7.11",
    "NONU": "Fission (NONU): 1 = real fission (default); 0 = treated as capture, fission gammas "
            "still made; 2 = as capture, no gammas (use with SSR sources from KCODE runs, whose "
            "fission is already in the source). §5.6.7",
    "COSY": "COSY map number for the cell (COSY = m): charged particles in it are moved through "
            "a COSY INFINITY transfer map (needs the COSYP card). §5.7.12",
    "BFLCL": "Magnetic field in the cell (BFLCL = m): the BFLD field m acts on charged particles "
             "in this cell; 0 = none. §5.7.12",
}

# MCNP 6.3 Table 4.3 (Particle Identifiers and Parameters): ipt, name, symbol, mass (MeV),
# default cutoff (MeV). Positrons (f) can't be on MODE: they come with electrons (e).
PARTICLES = [
    (1, "neutron", "n", 939.56563, 0.0), (2, "photon", "p", 0.0, 1e-3),
    (3, "electron", "e", 0.511008, 1e-3), (4, "negative muon", "|", 105.658389, 0.11261),
    (5, "anti-neutron", "q", 939.56563, 0.0), (6, "electron neutrino", "u", 0.0, 0.0),
    (7, "muon neutrino", "v", 0.0, 0.0), (8, "positron (with e)", "f", 0.511008, 1e-3),
    (9, "proton", "h", 938.27231, 1.0), (10, "lambda baryon", "l", 1115.684, 1.0),
    (11, "positive sigma baryon", "+", 1189.37, 1.2676),
    (12, "negative sigma baryon", "-", 1197.436, 1.2676),
    (13, "cascade (xi) baryon", "x", 1314.9, 1.0),
    (14, "negative cascade (xi) baryon", "y", 1321.32, 1.4082),
    (15, "omega baryon", "o", 1672.45, 1.7825), (16, "positive muon", "!", 105.658389, 0.11261),
    (17, "anti electron neutrino", "<", 0.0, 0.0), (18, "anti muon neutrino", ">", 0.0, 0.0),
    (19, "anti-proton", "g", 938.27231, 1.0), (20, "positive pion", "/", 139.56995, 0.14875),
    (21, "neutral pion", "z", 134.9764, 0.0), (22, "positive kaon", "k", 493.677, 0.52614),
    (23, "kaon, short", "%", 497.672, 0.0), (24, "kaon, long", "^", 497.672, 0.0),
    (25, "anti lambda baryon", "b", 1115.684, 1.0),
    (26, "anti positive sigma baryon", "_", 1189.37, 1.2676),
    (27, "anti negative sigma baryon", "~", 1197.436, 1.2676),
    (28, "anti cascade (xi) baryon", "c", 1314.9, 1.0),
    (29, "positive cascade (xi) baryon", "w", 1321.32, 1.4082),
    (30, "anti omega", "@", 1672.45, 1.7825), (31, "deuteron", "d", 1875.627, 2.0),
    (32, "triton", "t", 2808.951, 3.0), (33, "helion (³He)", "s", 2808.421, 3.0),
    (34, "alpha", "a", 3727.418, 4.0), (35, "negative pion", "*", 139.56995, 0.14875),
    (36, "negative kaon", "?", 493.677, 0.52614), (37, "heavy ions", "#", float("nan"), 5.0),
]
NOT_ON_MODE = {"f"}

VR_PARTICLES = {"FCL": ("N", "P"), "EXT": None, "IMP": None, "WWN1": None, "DXC1": None,
                "ELPT": None, "UNC": None}

# ===================================================== OUTPUT CONTROL
REPORTS = [
    Card("PRDMP", "Print and dump cycle", "§5.13.5, p. 599", "positional", group="Output", fields=(
        F("ndp", "Print tallies every", "end only",
          help="> 0 histories (cycles / batches); < 0 minutes"),
        F("ndm", "Dump to runtape every", "end only",
          help="> 0 histories (cycles / batches); < 0 minutes"),
        F("mct", "MCTAL file", "0", options=O((0, "none"), (1, "at the end"),
                                               (-1, "without dates (for comparisons)"),
                                               (-2, "at every print"))),
        F("ndmp", "Dumps kept on the runtape", "all"),
        F("dmmp", "TFC / rendezvous interval", "1000",
          help="histories (cycles) between tally-fluctuation entries and rendezvous"))),
    Card("PTRAC", "Particle track file", "§5.13.6, p. 601", "keyword", group="Particle tracks",
         note="Events written to a file (ptrac / ptrac.h5). Without filters the file is very "
              "large: limit the events, particles, histories or what the histories must do. "
              "ASC / BIN / MAX / BUFFER / WRITE are deprecated: prefer HDF5.",
         fields=(F("FILE", "Format", "BIN", options=O(("HDF5", "HDF5 (recommended)"),
                                                       ("BIN", "binary"), ("ASC", "ASCII"))),
                 F("EVENT", "Events", "all",
                   help="any of SRC BNK SUR COL TER, comma separated (e.g. SRC,COL)"),
                 F("TYPE", "Particles", "all", help="particle designators, e.g. N,P"),
                 F("NPS", "Histories", "all", help="one number (that history) or a range m,n"),
                 F("FILTER", "Event filter", "",
                   help="one or two values and a variable (Table 5.28), e.g. 0,1,X"),
                 F("CELL", "Histories entering cells", "", help="cell numbers, e.g. 1,2"),
                 F("SURFACE", "Histories crossing surfaces", "", help="surface numbers"),
                 F("TALLY", "Histories scoring to tallies", "",
                   help="tally numbers (negative: VALUE is a multiple of the mean)"),
                 F("VALUE", "Scoring at least", "", help="one per TALLY entry"),
                 F("MEPH", "Events per history at most", "all"),
                 F("FLUSHNPS", "Write every (histories, HDF5)", ""),
                 F("MAX", "Events at most (not HDF5)", "10000"),
                 F("WRITE", "What (not HDF5)", "POS", options=O(("POS", "position"),
                                                             ("ALL", "everything"))))),
    Card("TALNP", "No bin prints for tallies", "§5.13.4, p. 598", "list", group="Output",
         note="Blank: no bin prints for any tally; else the tally numbers listed.",
         fields=(F("values", "Tallies", "all"),)),
]

TABS = {"Sources": SOURCES, "Physics": PHYSICS, "VR": VR, "Reports": REPORTS}


def phys_for(particle: str) -> Card:
    """The PHYS card of a particle (N, P, E, H have their own fields; the others share one)."""
    return {"N": PHYS_N, "P": PHYS_P, "E": PHYS_E, "H": PHYS_H}.get(particle.upper(), PHYS_OTHER)


def instances(tab: str, mode: list[str]) -> list[tuple[str, Card]]:
    """(card head, spec) for a tab given the MODE particles, in display order."""
    parts = [p.upper() for p in (mode or ["n"])]
    out, seen = [], set()
    for c in TABS[tab]:
        if c.key == "PHYS":
            if "PHYS" in seen:
                continue
            seen.add("PHYS")
            out += [(f"PHYS:{p}", phys_for(p)) for p in parts]
        elif c.particle:
            out += [(f"{c.key}:{p}", c) for p in parts if not c.particles or p in c.particles]
        else:
            out.append((c.key, c))
    return out


# Fields whose default isn't written as a number but that take one number all the same
NUMERIC = {"KCODE.kct", "KCODE.msrk", "KOPTS.FMATNX", "KOPTS.FMATNY", "KOPTS.FMATNZ",
           "HSRC.nx", "HSRC.xmin", "HSRC.xmax", "HSRC.ny", "HSRC.ymin", "HSRC.ymax",
           "HSRC.nz", "HSRC.zmin", "HSRC.zmax", "CUT.t", "CUT.e", "CUT.swtm",
           "FMULT.WIDTH", "FMULT.SFYIELD", "ACT.DNBIAS", "LCA.npidk", "LCA.ilaq",
           "LCC.nosurfincl", "LCC.ebankincl", "LCC.ebankabla", "LEA.icc", "LEA.nobalc",
           "LEA.nobale", "LEA.ifbrk", "LEA.ilvden", "LEA.ievap", "DBCN.x69", "DBCN.x91",
           "DBCN.x92", "NPS.npp", "NPS.npsmg", "NPS.n_per_batch", "CTME.tme", "STOP.NPS",
           "STOP.CTME", "WWP.wu", "WWG.it", "PRDMP.ndp", "PRDMP.ndm", "PRDMP.ndmp",
           "PTRAC.MEPH", "PTRAC.FLUSHNPS", "SSR.PSC", "SDEF.ERG", "SDEF.TME", "SDEF.WGT",
           "SDEF.EFF", "SDEF.NRM", "SDEF.RAD", "SDEF.EXT", "SDEF.X", "SDEF.Y", "SDEF.Z"}
# (SDEF's variables can also be a distribution, Dn / FVAR Dn: those are let through)


def numeric(card: "Card", f: F) -> bool:
    """Whether a field takes one number (its box refuses anything else)."""
    if f.options or f.kind == "text_only":
        return False
    if f.kind == "number" or f"{card.key}.{f.name}" in NUMERIC:
        return True
    try:
        float(f.default.strip())
        return True
    except ValueError:
        return False


def find(head: str) -> Card | None:
    """The catalogue's card for a head ('PHYS:N', 'CUT:P', 'NPS'), or None."""
    name, _, p = head.upper().partition(":")
    if name == "PHYS":
        return phys_for(p)
    return next((c for cards in TABS.values() for c in cards if c.key == name), None)
