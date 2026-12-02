# Decay data

Written by `tools/build_decay.py`; read by `mcnp_suite/decay.py`.

| file | what | source | terms |
|---|---|---|---|
| `lines.json.gz` | emissions per decay for 1913 radionuclides: gamma, x-ray (incl. 511 keV annihilation photons), discrete electrons (conversion, Auger), β⁻ end points, EC/β⁺ transition energies, alphas, delayed neutrons; MeV | UKAEA **decay_2012** (the FISPACT-II decay library), as packaged in `actigamma` (`actigamma/data/lines_decay_2012.min.json`) | actigamma: Apache-2.0 |
| `chains.json.gz` | half-lives, daughters and branching fractions (incl. SF) of 1252 radionuclides + their stable progeny | **ICRP Publication 107** (2008), Endo & Eckerman, as packaged in `radioactivedecay` (`icrp107_ame2020_nubase2020`) | ICRP-07 licence: use, copy and distribute for educational, research and not-for-profit purposes — see `LICENSE-ICRP107.txt` (must travel with the data) |
| `sf.json` | spontaneous fission of the 18 nuclides MCNP's `PAR=SF` knows: Watt *a* (MeV), *b* (1/MeV), SF neutron yield (n/s/g), ν̄ | MCNP 6.3.2 manual (LA-UR-26-23119 Rev. 1), Listing 5.29 (PRINT Table 38) | — |

Rebuild (after `pip install actigamma radioactivedecay`):

    python tools/build_decay.py <site-packages>/actigamma/data/lines_decay_2012.min.json \
        <site-packages>/radioactivedecay <gui/manual-index>/manual-pages.txt

Not in the data and therefore not in the sources: β continua (computed: allowed shape,
relativistic Fermi function — forbidden transitions such as Cs-137's main branch differ,
~9 % in mean energy), (α,n) neutrons, bremsstrahlung, activation (only decay and ingrowth).
