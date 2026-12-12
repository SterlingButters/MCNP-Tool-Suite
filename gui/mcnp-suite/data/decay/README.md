# Decay data

Written by `tools/build_decay.py` (lines, SF) and `tools/build_endf.py` (chains, yields, branching, states); read by `mcnp_suite/source/decay.py` and `mcnp_suite/nucdata/nuclide_data.py`.

| file | what | source | terms |
|---|---|---|---|
| `lines.json.gz` | emissions per decay for 1913 radionuclides: gamma, x-ray (incl. 511 keV annihilation photons), discrete electrons (conversion, Auger), β⁻ end points, EC/β⁺ transition energies, alphas, delayed neutrons; MeV | UKAEA **decay_2012** (the FISPACT-II decay library), as packaged in `actigamma` (`actigamma/data/lines_decay_2012.min.json`) | actigamma: Apache-2.0 |
| `chains.json.gz` | half-lives, decay modes, daughters and branching fractions (incl. SF) of 3820 nuclides (3560 radioactive), ground states and isomers (m, n = first, second) | **ENDF/B-VIII.0** decay sublibrary (NNDC, 2018), read by `tools/build_endf.py` with the `bateman` package's ENDF-6 reader | ENDF/B: public |
| `yields.json.gz` | fission product yields, independent and cumulative, per fissioning nuclide: neutron-induced (31 nuclides, at their tabulated incident energies) and spontaneous (9) | **ENDF/B-VIII.0** nfy and sfy sublibraries, read with `bateman.endf.read_nfy` (adapted from OpenMC, MIT) | ENDF/B: public |
| `branching.json.gz` | isomeric branching of neutron reactions: for 100 targets, the fraction of each reaction's residuals left in each state, by incident energy | **ENDF/B-VIII.0** neutron sublibrary, MF8 (final states), MF9 (multiplicities) and MF10 (production cross sections, as fractions of MF3), read by `tools/build_endf.py` | ENDF/B: public |
| `states.json.gz` | every state's level energy (MF1 MT451 ELIS), spin and parity, each decay mode's Q value and the mean decay energies (light, electromagnetic, heavy) | **ENDF/B-VIII.0** decay sublibrary, `tools/build_endf.py --states` | ENDF/B: public |
| `sf.json` | spontaneous fission of the 18 nuclides MCNP's `PAR=SF` knows: Watt *a* (MeV), *b* (1/MeV), SF neutron yield (n/s/g), ν̄ | MCNP 6.3.2 manual (LA-UR-26-23119 Rev. 1), Listing 5.29 (PRINT Table 38) | — |

Rebuild:

    python tools/build_decay.py <site-packages>/actigamma/data/lines_decay_2012.min.json \
        <gui/manual-index>/manual-pages.txt
    python tools/build_endf.py <ENDF-B-VIII.0.zip from https://www.nndc.bnl.gov/endf-b8.0/download.html>

The lines (decay_2012) and the chains (ENDF/B-VIII.0) name isomers the same way (m, n:
first and second). For 129 of the 1913 nuclides with lines the two evaluations' half-lives
differ by more than 5 % (mostly short-lived nuclides far from stability, a few where the
two put the ground state and isomer the other way round, e.g. Mn-58, Y-84, Rh-102); the
half-lives used are ENDF/B-VIII.0's.

Not in the data and therefore not in the sources: β continua (computed: allowed shape,
relativistic Fermi function — forbidden transitions such as Cs-137's main branch differ,
~9 % in mean energy), (α,n) neutrons, bremsstrahlung, activation (only decay and ingrowth).
