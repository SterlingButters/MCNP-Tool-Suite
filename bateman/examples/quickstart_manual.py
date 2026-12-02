"""Runs anywhere (no nuclear data library needed).

Pulse on 1 g natural Mo with a 1 mg Co impurity, then 80 h of decay, using
typed-in data. Decay values and one-group cross sections are illustrative
round numbers — use OpenMCData for real work (see triga_mo_pulse.py).
All times are seconds; all energies are eV.
"""
from pathlib import Path

import numpy as np

import bateman as bt

H = 3600.0
data = bt.ManualData()
data.add_decay('Mo99', 65.94 * H, {'Tc99_m1': 0.876, 'Tc99': 0.124},
               photons=[(739.5e3, 0.121), (181.1e3, 0.060), (777.9e3, 0.043), (140.5e3, 0.045)])
data.add_decay('Tc99_m1', 6.0067 * H, {'Tc99': 1.0}, photons=[(140.511e3, 0.885)])
data.add_decay('Tc99', 2.111e5 * 3.15576e7, {'Ru99': 1.0})
data.add_decay('Mo101', 14.61 * 60, {'Tc101': 1.0},
               photons=[(590.9e3, 0.19), (1012.5e3, 0.13), (191.9e3, 0.18)])
data.add_decay('Tc101', 14.02 * 60, {'Ru101': 1.0}, photons=[(306.8e3, 0.89)])
data.add_decay('Co60', 5.2714 * 3.15576e7, {'Ni60': 1.0},
               photons=[(1173.2e3, 0.9985), (1332.5e3, 0.9998)])
data.add_stable('Mo92', 'Mo94', 'Mo95', 'Mo96', 'Mo97', 'Mo98', 'Mo100', 'Ru99', 'Ru101',
                'Co59', 'Ni60')
data.add_xs('Mo98', '(n,gamma)', 0.13)
data.add_xs('Mo100', '(n,gamma)', 0.199)
data.add_xs('Co59', '(n,gamma)', 37.2)

problem = bt.Problem(data)
sample = bt.composition({'Mo': 1.0, 'Co59': 1e-3})          # grams -> atoms
history = [bt.Irradiate.pulse(fluence=1e13, width=0.012),   # 12 ms pulse
           bt.Decay(80 * H)]
times = np.concatenate([[0.0, 0.012], 0.012 + np.geomspace(1, 80 * H, 80)])
result = problem.run(sample, history, times)

# A simple air-kerma-like response for the demo (illustrative μen/ρ, cm²/g vs MeV)
response = bt.Response.from_mu_en([0.01, 0.1, 1.0, 10.0], [4.6, 0.0233, 0.0279, 0.0145])
t_report = 0.012 + 24 * H                                    # 24 h after the pulse

print(result)
print(result.contributors(t_report, quantity='dose', response=response, distance=100.0))
print(result.origins_of(t_report, quantity='dose', response=response, distance=100.0,
                        group='element'))
print(result.flows().head(10).to_string())

bins = np.array([100, 150, 200, 300, 400, 500, 600, 800, 1000, 1250, 1500]) * 1e3
figs = [result.plot_concentration('atoms'),
        result.plot_concentration('activity'),
        result.plot_spectrum(fwhm=0.002),
        result.plot_histogram(bins),
        result.plot_dose_rate(response, distance=100.0),
        result.plot_dose_rate(response, distance=100.0, by='origin', group='element'),
        result.plot_contributors(t_report, quantity='dose', response=response, distance=100.0),
        result.plot_sankey()]
out = Path(__file__).with_name('quickstart_plots.html')
with open(out, 'w') as f:
    f.write('<html><head><meta charset="utf-8"></head><body>')
    for k, fig in enumerate(figs):
        f.write(fig.to_html(full_html=False, include_plotlyjs='cdn' if k == 0 else False))
    f.write('</body></html>')
print('wrote', out)
