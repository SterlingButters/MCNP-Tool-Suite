"""Tour of the bateman package, one section per feature.

Sections 1-11 use typed-in data (ManualData) and a small depletion chain
written on the fly. Section 12 uses the real ENDF/B-VIII.0 decay files in
decay/. Responses come from photon_xs/.

Units everywhere: time [s], energy [eV], cross section [b], flux [n/cm²/s].
Figures are written to ./demo_output/*.html.

The decay data and cross sections below are illustrative round numbers, not
evaluated data.
"""
import tempfile
from pathlib import Path

import numpy as np

import bateman as bt

H, DAY, YEAR = 3600.0, 86400.0, 3.15576e7
HERE = Path(__file__).parent
OUT = HERE / 'demo_output'
OUT.mkdir(exist_ok=True)


def section(title):
    print(f'\n{"=" * 78}\n{title}\n{"=" * 78}')


def save(fig, name):
    path = OUT / f'{name}.html'
    fig.write_html(path, include_plotlyjs='cdn')
    print(f'  figure -> {path.name}')


# =============================================================================
section('1. Nuclide names and MCNP ZAIDs')
# Any common spelling or ZAID maps to one internal GNDS name.
for spelling in ['Tc-99m', 'tc99m', 43499, '43499.80c', 'Ag110m2', 'Mo-99']:
    print(f'  {spelling!r:>12} -> {bt.name(spelling):10} ZAID {bt.zaid(spelling):6}  '
          f'{bt.pretty(spelling)}')
print('  from_zaid(95642) =', bt.from_zaid(95642), '(Z, A, metastable state)')
print('  reaction labels: n,g ->', bt.mt_of('n,g'), '| (n,alpha) ->', bt.mt_of('(n,alpha)'),
      '| n,2n ->', bt.mt_of('n,2n'))


# =============================================================================
section('2. Sample composition (grams -> atoms)')
# Elements expand by natural abundance; nuclides are taken as given.
sample = bt.composition({'Mo': 1.0, 'Co59': 1e-3})           # 1 g Mo + 1 mg Co
for nuc, atoms in sample.items():
    print(f'  {nuc:6} {atoms:.4e} atoms')
print('  1 mol of Co59 =', f"{bt.composition({'Co59': 1}, units='mol')['Co59']:.6e}", 'atoms')


# =============================================================================
section('3. Nuclear data typed in code (ManualData)')
data = bt.ManualData()
# add_decay(nuclide, half-life [s], {daughter: branching}, photons=[(E eV, per decay)])
data.add_decay('Mo99', 65.94 * H, {'Tc99_m1': 0.876, 'Tc99': 0.124},
               photons=[(739.5e3, 0.121), (181.1e3, 0.060), (777.9e3, 0.043)])
data.add_decay('Tc99_m1', 6.0067 * H, {'Tc99': 1.0}, photons=[(140.511e3, 0.885)])
data.add_decay('Tc99', 2.111e5 * YEAR, {'Ru99': 1.0})
data.add_decay('Mo101', 14.61 * 60, {'Tc101': 1.0}, photons=[(590.9e3, 0.19), (191.9e3, 0.18)])
data.add_decay('Tc101', 14.02 * 60, {'Ru101': 1.0}, photons=[(306.8e3, 0.89)])
data.add_decay('Co60', 5.2714 * YEAR, {'Ni60': 1.0},
               photons=[(1173.2e3, 0.9985), (1332.5e3, 0.9998)])
data.add_stable('Mo92', 'Mo94', 'Mo95', 'Mo96', 'Mo97', 'Mo98', 'Mo100',
                'Ru99', 'Ru101', 'Co59', 'Ni60')
# Constant (one-group) cross sections ...
data.add_xs('Mo100', '(n,gamma)', 0.199)
data.add_xs('Co59', '(n,gamma)', 37.2)
# ... or pointwise data (here a 1/v capture cross section, 0.13 b at 0.0253 eV)
E = np.geomspace(1e-5, 2e7, 400)
data.add_xs('Mo98', '(n,gamma)', energy=E, xs=0.13 * np.sqrt(0.0253 / E))
print('  decay data for Mo99:', data.decay('Mo99').half_life / H, 'h,',
      [(m.daughter, m.branching_ratio) for m in data.decay('Mo99').modes])


# =============================================================================
section('4. Neutron spectra and one-group cross sections')
triga = bt.NeutronSpectrum.from_csv(HERE / 'data' / 'ut_austin_triga_89group.csv',
                                    lower='lower', upper='upper', value='number_fraction',
                                    energy_units='MeV')
print(' ', triga, f'mean energy {triga.mean_energy / 1e6:.3f} MeV')
thermal = bt.NeutronSpectrum.monoenergetic(0.0253)                   # eV
dt_14 = bt.NeutronSpectrum.monoenergetic(14.1, energy_units='MeV')   # D-T generator
custom = bt.NeutronSpectrum([1e-5, 0.625, 1e5, 2e7], [0.6, 0.25, 0.15],
                            kind='flux', within_group='1/E')         # 3-group, eV
mo98_capture = data.cross_sections('Mo98')[102]
for label, spec in [('TRIGA', triga), ('thermal', thermal), ('14.1 MeV', dt_14),
                    ('3-group', custom)]:
    print(f'  σ(n,γ) Mo98, {label:8}: {spec.collapse(mo98_capture):.4g} b')


# =============================================================================
section('5. History and solve at a user time array')
pulse = 0.012                                                        # s
history = [bt.Irradiate.pulse(fluence=1e13, width=pulse),            # 1e13 n/cm² in 12 ms
           bt.Decay(80 * H)]
times = np.concatenate([[0.0, pulse], pulse + np.geomspace(1.0, 80 * H, 80)])
problem = bt.Problem(data, triga)
result = problem.run(sample, history, times)
print(' ', result)
print(' ', result.network)
print('  collapsed Mo98 cross sections [b]:', problem.one_group_xs('Mo98'))
print('  how Tc-99m is made and lost:\n   ', result.network.describe('Tc99m').replace('\n', '\n    '))


# =============================================================================
section('6. Compositions: arrays, exact states, tables')
print('  result.times shape', result.times.shape, '| atoms', result.atoms.shape,
      '| atoms_by_origin', result.atoms_by_origin.shape)
print('  Mo99 atoms at the output times (first 4):', result['Mo99'][:4])
t_check = pulse + 13.7 * H                         # not in the time array: solved exactly
print(f'  exact Tc-99m atoms at {t_check:.0f} s:',
      f"{result.state(t_check)[result.index_of['Tc99_m1']]:.4e}")
print('  activity [Bq] 24 h after the pulse:')
print(result.inventory(pulse + 24 * H, 'activity').head(5).to_string())
result.to_dataframe('activity').to_csv(OUT / 'activity.csv', index=False)
print('  activity table -> activity.csv')
save(result.plot_concentration('atoms'), '06_atoms_vs_time')
save(result.plot_concentration('activity'), '06_activity_vs_time')
save(result.plot_concentration('mass', show=['Mo99', 'Tc99_m1', 'Co60']), '06_mass_selected')


# =============================================================================
section('7. Photon lines and spectra (broadened and binned)')
t1 = pulse + 1 * H
print(result.photon_lines(t1).head(6).to_string())
save(result.plot_lines(t1), '07_lines_1h')

# Broadened spectrum: fwhm as a fraction of E, or MCNP GEB parameters (a, b, c)
t_spec, grid, density = result.spectrum([t1], fwhm=0.002)
print(f'  broadened spectrum: {grid.size} energies, peak {density.max():.3e} photons/s/eV')
save(result.plot_spectrum(fwhm=0.002), '07_spectrum_timelapse')
save(result.plot_spectrum(fwhm=bt.geb(-0.0001, 0.002, 0.5)), '07_spectrum_geb')

# Histogram: you give the UPPER bin edges [eV]; bins are (previous edge, edge]
upper_edges = np.linspace(0, 1500, 1000) * 1e3
_, _, counts = result.histogram(upper_edges, [t1])
for hi, c in zip(upper_edges, counts[0]):
    if c > 0:
        print(f'  bin ≤ {hi / 1e3:6.0f} keV: {c:.3e} photons/s')
save(result.plot_histogram(upper_edges), '07_histogram_timelapse')
save(result.plot_histogram(upper_edges, quantity='flux', distance=100.0), '07_flux_histogram')


# =============================================================================
section('8. Dose response and dose rate vs time')
# From μen/ρ [cm²/g] vs E [MeV] -> kerma per fluence [Gy·cm²]
air = bt.Response.from_mu_en([0.01, 0.1, 1.0, 10.0], [4.6, 0.0233, 0.0279, 0.0145])
# From the photon_xs folder: by material name, element symbol or Z
tissue = bt.Response.from_xs('Tissue')                  # photon_xs/Tissue.xs
lead = bt.Response.from_xs('Pb')                        # photon_xs/82.xs
print(' ', air, '|', tissue, '|', lead)
print('  available responses:', ', '.join(bt.Response.available()[:8]), '...')
_, dose = result.dose_rate(tissue, distance=100.0)              # Gy/s at 1 m
print(f'  tissue kerma at 1 m: {dose[1]:.3e} Gy/s at end of pulse, '
      f'{dose[-1] * H:.3e} Gy/h at 80 h')
print(f'  exact at an arbitrary time: {result.dose_rate(tissue, [t_check], 100.0)[1][0]:.3e} Gy/s')
save(result.plot_dose_rate(tissue, distance=100.0), '08_dose_by_nuclide')
save(result.plot_dose_rate(tissue, distance=100.0, by='origin', group='element'),
     '08_dose_by_initial_element')
save(result.plot_histogram(upper_edges, quantity='dose', response=tissue, distance=100.0),
     '08_dose_histogram')


# =============================================================================
section('9. Who contributes, and which part of the sample they came from')
t24 = pulse + 24 * H
print('  dose at 1 m, 24 h, all energies:')
print(result.contributors(t24, quantity='dose', response=tissue, distance=100.0).to_string())
print('\n  photon emission in the 100-200 keV window at 24 h:')
print(result.contributors(t24, energy=(100e3, 200e3)).to_string())
print('\n  initial constituents behind the dose (by element, with value per gram):')
print(result.origins_of(t24, quantity='dose', response=tissue, distance=100.0,
                        group='element').to_string())
save(result.plot_contributors(t24, quantity='dose', response=tissue, distance=100.0),
     '09_dose_contributors')
save(result.plot_contributors(t24, quantity='flux', distance=100.0, energy=(1e6, 1.5e6)),
     '09_flux_contributors_1-1.5MeV')


# =============================================================================
section('10. Integrated decay and reaction flows (Sankey)')
print(result.flows().head(8).to_string())
print('  flows up to 1 h only:')
print(result.flows(t1).head(4).to_string())
save(result.plot_sankey(), '10_sankey_to_end')
save(result.plot_sankey(t1), '10_sankey_to_1h')


# =============================================================================
section('11. Other inputs: overrides, flux shapes, chain files, options')
# 11a. One-group cross sections or per-atom reaction rates for one step
#      (rates as you would get them from an MCNP tally with FM multipliers)
steps = [bt.Irradiate(10 * H, flux=1e12, xs={'Co59': {'(n,gamma)': 20.0}}),
         bt.Irradiate(10 * H, rates={'Co59': {'n,g': 4e-11}}),
         bt.Decay(1 * DAY)]
r = problem.run({'Co59': 1e20}, steps, np.linspace(0, 20 * H + DAY, 25))
print(f'  11a. Co60 after two overridden steps: {r["Co60"][-1]:.4e} atoms')

# 11b. A tabulated pulse shape -> constant-flux steps that preserve fluence
t_shape = np.linspace(0, 0.05, 41)
phi = 1e15 * np.exp(-0.5 * ((t_shape - 0.025) / 0.006) ** 2)
shaped = bt.flux_profile(t_shape, phi) + [bt.Decay(1 * H)]
r = problem.run(bt.composition({'Mo': 1.0}), shaped,
                np.concatenate([t_shape, 0.05 + np.geomspace(1, H, 30)]))
print(f'  11b. Gaussian pulse in {len(shaped) - 1} steps, fluence '
      f'{sum(s.fluence for s in shaped[:-1]):.3e} n/cm²')
save(r.plot_concentration('activity'), '11b_shaped_pulse')

# 11c. A depletion chain file supplies decay, photons and isomeric branching
chain = Path(tempfile.gettempdir()) / 'demo_chain.xml'
chain.write_text("""<?xml version="1.0"?>
<depletion_chain>
  <nuclide name="Ag109"><reaction type="(n,gamma)" Q="0" target="Ag110" branching_ratio="0.95"/>
    <reaction type="(n,gamma)" Q="0" target="Ag110_m1" branching_ratio="0.05"/></nuclide>
  <nuclide name="Ag110" half_life="24.56"><decay type="beta-" target="Cd110" branching_ratio="1.0"/>
    <source type="discrete" particle="photon"><parameters>657760.0 1.3e-3</parameters></source></nuclide>
  <nuclide name="Ag110_m1" half_life="2.1585e7">
    <decay type="beta-" target="Cd110" branching_ratio="0.9867"/>
    <decay type="IT" target="Ag110" branching_ratio="0.0133"/>
    <source type="discrete" particle="photon"><parameters>657760.0 884680.0 3.0e-8 2.4e-8</parameters></source></nuclide>
  <nuclide name="Cd110"/>
</depletion_chain>
""")
chain_data = bt.OpenMCData(decay=chain, cross_sections=False)
silver = bt.Stack(bt.ManualData().add_xs('Ag109', 'n,g', 90.0), chain_data)  # xs + chain
r = bt.Problem(silver).run({'Ag109': 1e20}, [bt.Irradiate(H, flux=1e12), bt.Decay(30 * DAY)],
                           [H, H + 10 * 60, H + 30 * DAY])
print('  11c. isomeric branching from the chain:', chain_data.reaction_products('Ag109', 102))
print(r.inventory(H + 30 * DAY).to_string())

# 11d. Problem options
#   short_lived: equilibrium for nuclides with T1/2 below this [s] (smaller network)
#   cutoff / max_generations: prune unlikely reaction paths
#   track_gas: follow H/He produced by (n,p), (n,α) and α decay
#   solver: 'cram48' (default) or 'expm'
qss = bt.Problem(data, triga, short_lived=3600.0, cutoff=1e-20, max_generations=2)
r_qss = qss.run(sample, history, times)
i = result.index_of['Mo99']
print(f'  11d. Mo99 at 80 h, full vs short-lived reduction: {result.atoms[-1, i]:.6e} vs '
      f'{r_qss.atoms[-1, i]:.6e}')


# =============================================================================
section('12. Real decay data (ENDF/B-VIII.0 in decay/)')
# OpenMCData() reads the package's decay/ folder natively (no OpenMC install
# needed). Neutron cross sections come from $OPENMC_CROSS_SECTIONS when it is
# set; otherwise give one-group values with ManualData and Stack them on top.
endf = bt.OpenMCData(cross_sections=False)
print('  Mo99 from ENDF:', round(endf.decay('Mo99').half_life / H, 3), 'h,',
      [(m.daughter, round(m.branching_ratio, 4)) for m in endf.decay('Mo99').modes])
real = bt.Stack(bt.ManualData().add_xs('Mo98', 'n,g', 0.13).add_xs('Mo100', 'n,g', 0.199)
                .add_xs('Co59', 'n,g', 37.2), endf)
real_result = bt.Problem(real).run(sample, history, times)
print(' ', real_result.network)
print(real_result.contributors(t24, quantity='dose', response=tissue, distance=100.0)
      .head(8).to_string())
print(real_result.origins_of(t24, quantity='dose', response=tissue, distance=100.0,
                             group='element').to_string())
save(real_result.plot_concentration('activity'), '12_real_activity')
save(real_result.plot_spectrum(fwhm=0.002), '12_real_spectrum')
save(real_result.plot_dose_rate(tissue, distance=100.0), '12_real_dose')
save(real_result.plot_sankey(), '12_real_sankey')

print(f'\nDone. Figures are in {OUT}')
