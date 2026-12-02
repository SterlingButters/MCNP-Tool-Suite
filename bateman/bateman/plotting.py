"""Plotly figures for every :class:`~bateman.result.Result` output.

Time axes are seconds from the start of the history; energy axes are keV.
"""
from __future__ import annotations

import math

import numpy as np
import plotly.graph_objects as go
from plotly.colors import qualitative
from plotly.subplots import make_subplots

from . import nuclides

PALETTE = qualitative.Plotly + qualitative.D3 + qualitative.Set2
_UNITS = {'atoms': 'Atoms', 'activity': 'Activity [Bq]', 'mass': 'Mass [g]'}


# ---------------------------------------------------------------- helpers
def axis_buttons(fig, x=True, y=True):
    """Lin/log toggles that only change the axis type."""
    buttons = []
    if x:
        buttons += [dict(label='lin x', method='relayout', args=[{'xaxis.type': 'linear'}]),
                    dict(label='log x', method='relayout', args=[{'xaxis.type': 'log'}])]
    if y:
        buttons += [dict(label='lin y', method='relayout', args=[{'yaxis.type': 'linear'}]),
                    dict(label='log y', method='relayout', args=[{'yaxis.type': 'log'}])]
    menus = list(fig.layout.updatemenus or [])
    menus.append(dict(type='buttons', direction='right', buttons=buttons, x=1, y=1.02,
                      xanchor='right', yanchor='bottom', showactive=False,
                      pad=dict(r=0, t=0), font=dict(size=11)))
    fig.update_layout(updatemenus=menus, margin=dict(t=90))
    return fig


def _log_range(fig, ymax, decades):
    if ymax > 0 and decades:
        top = math.log10(ymax) + 0.3
        fig.update_yaxes(range=[top - 0.3 - decades, top])


def _quantity_label(quantity, response, distance):
    if quantity == 'emission':
        return 'Emission [photons/s]'
    if quantity == 'flux':
        return f'Flux at {distance:g} cm [photons/cm²/s]'
    base = response.units.split('·')[0] if response is not None and response.units else 'dose'
    return (f'Dose rate at {distance:g} cm [{base}/s]' if distance is not None
            else f'Dose rate × 4πr² [{response.units or "dose·cm²"}/s]')


def _time_frames(fig, labels, frames, title_fmt):
    """Attach frames, a play/pause control and a time slider."""
    fig.frames = [go.Frame(data=data, name=lab, layout=go.Layout(title=title_fmt.format(lab)))
                  for data, lab in zip(frames, labels)]
    fig.update_layout(
        updatemenus=[dict(type='buttons', x=0, y=1.02, xanchor='left', yanchor='bottom',
                          direction='right', pad=dict(r=0, t=0), buttons=[
            dict(label='▶ Play', method='animate',
                 args=[None, dict(frame=dict(duration=400, redraw=True), fromcurrent=True,
                                  transition=dict(duration=0))]),
            dict(label='❚❚ Pause', method='animate',
                 args=[[None], dict(frame=dict(duration=0, redraw=False), mode='immediate')])])],
        sliders=[dict(active=0, currentvalue=dict(prefix='t = '), pad=dict(t=40), steps=[
            dict(label=lab, method='animate',
                 args=[[lab], dict(mode='immediate', frame=dict(duration=0, redraw=True))])
            for lab in labels])],
        margin=dict(t=90))
    return fig


def _pick_times(result, times, max_frames):
    t = result.times if times is None else np.atleast_1d(np.asarray(times, float))
    if t.size > max_frames:
        t = t[np.unique(np.linspace(0, t.size - 1, max_frames).round().astype(int))]
    return t


def _fmt_t(t):
    return f'{t:.4g} s'


# ---------------------------------------------------------------- concentration
def plot_concentration(result, quantity='atoms', show=None, *, total=None, log_x=True,
                       log_y=True, decades=12, min_value=0.0, title=None):
    """Every nuclide's atoms / activity / mass vs time (one line per nuclide).

    ``show`` restricts to a list of nuclides; by default all nuclides with a
    non-zero value are drawn (click legend entries to hide them).
    """
    q = result.quantity(quantity)
    t = result.times
    keep = t > 0 if log_x else np.ones_like(t, bool)
    idx = ([result.index_of[nuclides.name(n)] for n in show] if show else
           [i for i in np.argsort(q.max(axis=0))[::-1] if q[:, i].max() > min_value])
    fig = go.Figure()
    if total if total is not None else quantity != 'atoms':
        fig.add_trace(go.Scatter(x=t[keep], y=q[keep].sum(axis=1), name='Total',
                                 line=dict(color='black', width=3)))
    for j, i in enumerate(idx):
        fig.add_trace(go.Scatter(x=t[keep], y=q[keep, i], name=nuclides.pretty(result.nuclides[i]),
                                 mode='lines+markers', marker=dict(size=3),
                                 line=dict(color=PALETTE[j % len(PALETTE)])))
    for s in result.steps:
        if s['irradiation']:
            x0 = max(s['start'], t[keep].min()) if log_x and keep.any() else s['start']
            fig.add_vrect(x0=x0, x1=s['end'], fillcolor='orange', opacity=0.15, line_width=0)
    fig.update_layout(title=title or f'{_UNITS[quantity].split(" [")[0]} vs time',
                      xaxis_title='Time [s]', yaxis_title=_UNITS[quantity],
                      template='plotly_white', hovermode='x unified')
    fig.update_xaxes(type='log' if log_x else 'linear', exponentformat='power')
    fig.update_yaxes(type='log' if log_y else 'linear', exponentformat='power')
    if log_y and idx:
        _log_range(fig, float(q[keep].sum(axis=1).max() if quantity != 'atoms'
                              else q[keep][:, idx].max()), decades)
    return axis_buttons(fig)


# ---------------------------------------------------------------- lines
def plot_lines(result, t, *, top=10, min_rate=0.0, log_y=True, title=None):
    """Stem plot of discrete photon lines at ``t`` [s], coloured by nuclide."""
    df = result.photon_lines(t, min_rate)
    fig = go.Figure()
    if df.empty:
        return fig.update_layout(title=f'No photon lines at t = {_fmt_t(t)}')
    df['energy_keV'] = df['energy_eV'] / 1e3
    leaders = list(df.groupby('nuclide')['rate'].sum().sort_values(ascending=False).index[:top])
    df['group'] = np.where(df['nuclide'].isin(leaders), df['nuclide'], 'other')
    floor = df['rate'].min() / 10 if log_y else 0.0
    groups = leaders + (['other'] if (df['group'] == 'other').any() else [])
    for g, name in enumerate(groups):
        color = 'gray' if name == 'other' else PALETTE[g % len(PALETTE)]
        sub = df[df['group'] == name]
        x = np.repeat(sub['energy_keV'].to_numpy(float), 3)
        x[2::3] = np.nan
        y = np.column_stack([np.full(len(sub), floor), sub['rate'], np.full(len(sub), np.nan)]).ravel()
        text = [f'{n} {e:.2f} keV<br>{r:.3e} /s ({k}, I={i:.3g})'
                for n, e, r, k, i in zip(sub['nuclide'], sub['energy_keV'], sub['rate'],
                                         sub['kind'], sub['intensity'])]
        fig.add_trace(go.Scatter(x=x, y=y, mode='lines', name=name, hoverinfo='skip',
                                 line=dict(color=color), legendgroup=name))
        fig.add_trace(go.Scatter(x=sub['energy_keV'], y=sub['rate'], mode='markers', name=name,
                                 showlegend=False, text=text, hoverinfo='text',
                                 marker=dict(size=5, color=color), legendgroup=name))
    fig.update_layout(title=title or f'Photon lines at t = {_fmt_t(t)}',
                      xaxis_title='Energy [keV]', yaxis_title='Emission rate [photons/s]',
                      template='plotly_white')
    fig.update_yaxes(type='log' if log_y else 'linear', exponentformat='power')
    return axis_buttons(fig)


# ---------------------------------------------------------------- spectra
def plot_spectrum(result, times=None, *, fwhm=0.0025, e_min=1e3, e_max=None, distance=None,
                  log_y=True, decades=6, max_frames=60, title=None):
    """Broadened photon spectrum, one frame per time (play button + slider)."""
    t = _pick_times(result, times, max_frames)
    t, grid, dens = result.spectrum(t, fwhm=fwhm, e_min=e_min, e_max=e_max, distance=distance)
    dens = dens * 1e3                                       # per keV
    ymax = float(dens.max()) or 1.0
    floor = ymax * 10.0 ** (-decades - 1)
    y = np.maximum(dens, floor)
    unit = 'photons/s/keV' if distance is None else 'photons/cm²/s/keV'
    fig = go.Figure(go.Scatter(x=grid / 1e3, y=y[0], mode='lines', line=dict(width=1.2),
                               name='spectrum'))
    labels = [_fmt_t(x) for x in t]
    _time_frames(fig, labels, [[go.Scatter(y=row)] for row in y],
                 (title or 'Photon spectrum') + ' at t = {}')
    fig.update_layout(title=(title or 'Photon spectrum') + f' at t = {labels[0]}',
                      xaxis_title='Energy [keV]', yaxis_title=f'Emission [{unit}]',
                      template='plotly_white')
    if log_y:
        fig.update_yaxes(type='log', exponentformat='power')
        _log_range(fig, ymax, decades)
    return fig


def plot_histogram(result, upper_edges, times=None, *, quantity='emission', response=None,
                   distance=None, log_y=True, decades=8, max_frames=60, title=None):
    """Binned photon output (bins end at ``upper_edges`` [eV]), one frame per time."""
    t = _pick_times(result, times, max_frames)
    t, upper, vals = result.histogram(upper_edges, t, quantity=quantity, response=response,
                                      distance=distance)
    edges = np.concatenate([[0.0], upper]) / 1e3
    ymax = float(vals.max()) or 1.0
    floor = ymax * 10.0 ** (-decades - 1)

    def steps(row):
        return np.append(np.maximum(row, floor), max(row[-1], floor))

    fig = go.Figure(go.Scatter(x=edges, y=steps(vals[0]), mode='lines', line_shape='hv',
                               name=quantity, fill='tozeroy' if not log_y else None))
    labels = [_fmt_t(x) for x in t]
    _time_frames(fig, labels, [[go.Scatter(y=steps(r))] for r in vals],
                 (title or 'Binned photon ' + quantity) + ' at t = {}')
    fig.update_layout(title=(title or 'Binned photon ' + quantity) + f' at t = {labels[0]}',
                      xaxis_title='Energy [keV] (bin upper edges)',
                      yaxis_title=_quantity_label(quantity, response, distance) + ' per bin',
                      template='plotly_white')
    if log_y:
        fig.update_yaxes(type='log', exponentformat='power')
        _log_range(fig, ymax, decades)
    return fig


# ---------------------------------------------------------------- dose
def plot_dose_rate(result, response, *, distance=None, by='nuclide', top=10, log_x=True,
                   group='nuclide', title=None):
    """Dose rate vs time: total plus the leading nuclides (or initial constituents)."""
    if by == 'origin':
        t, contrib = result.dose_rate(response, distance=distance, by='origin')
        keys = result._origin_keys(group)
        merged = {}
        for k, key in enumerate(keys):
            merged[key] = merged.get(key, 0) + contrib[:, k]
        names, cols = list(merged), np.column_stack(list(merged.values()))
    else:
        t, cols = result.dose_rate(response, distance=distance, by='nuclide')
        names = [nuclides.pretty(n) for n in result.nuclides]
    keep = t > 0 if log_x else np.ones_like(t, bool)
    fig = go.Figure(go.Scatter(x=t[keep], y=cols[keep].sum(axis=1), name='Total',
                               line=dict(color='black', width=3)))
    for j, i in enumerate(np.argsort(cols.max(axis=0))[::-1][:top]):
        if cols[:, i].max() > 0:
            label = names[i] + (' (origin)' if by == 'origin' else '')
            fig.add_trace(go.Scatter(x=t[keep], y=cols[keep, i], name=label,
                                     mode='lines+markers', marker=dict(size=3),
                                     line=dict(color=PALETTE[j % len(PALETTE)])))
    fig.update_layout(title=title or f'Dose rate — {response.name}',
                      xaxis_title='Time [s]',
                      yaxis_title=_quantity_label('dose', response, distance),
                      template='plotly_white', hovermode='x unified')
    fig.update_xaxes(type='log' if log_x else 'linear', exponentformat='power')
    fig.update_yaxes(type='log', exponentformat='power')
    return axis_buttons(fig)


# ---------------------------------------------------------------- contributors
def plot_contributors(result, t, *, quantity='emission', energy=None, response=None,
                      distance=None, top=10, group='nuclide', title=None):
    """Bar charts: leading nuclides, and the initial constituents they came from."""
    nuc = result.contributors(t, quantity=quantity, energy=energy, response=response,
                              distance=distance, top=top)
    org = result.origins_of(t, quantity=quantity, energy=energy, response=response,
                            distance=distance, group=group)
    org = org[org['value'] > 0].head(top)
    fig = make_subplots(rows=1, cols=2, horizontal_spacing=0.18,
                        subplot_titles=('Contributing nuclides', 'From initial constituents'))
    fig.add_trace(go.Bar(y=nuc['nuclide'][::-1], x=nuc['value'][::-1], orientation='h',
                         marker_color=PALETTE[0], name='nuclides',
                         customdata=np.column_stack([nuc['fraction'][::-1],
                                                     nuc['from_initial'][::-1]]),
                         hovertemplate='%{y}: %{x:.3e} (%{customdata[0]:.1%})<br>'
                                       'from %{customdata[1]}<extra></extra>'), 1, 1)
    fig.add_trace(go.Bar(y=org['origin'][::-1], x=org['value'][::-1], orientation='h',
                         marker_color=PALETTE[1], name='origins',
                         customdata=np.column_stack([org['fraction'][::-1],
                                                     org['initial_mass_g'][::-1]]),
                         hovertemplate='%{y}: %{x:.3e} (%{customdata[0]:.1%})<br>'
                                       'initial mass %{customdata[1]:.3g} g<extra></extra>'), 1, 2)
    window = '' if energy is None else f', {energy[0] / 1e3:g}–{energy[1] / 1e3:g} keV'
    label = _quantity_label(quantity, response, distance)
    fig.update_layout(title=title or f'{label.split(" [")[0]} contributors at t = {_fmt_t(t)}{window}',
                      template='plotly_white', showlegend=False)
    fig.update_xaxes(title_text=label, type='log', exponentformat='power')
    return fig


# ---------------------------------------------------------------- sankey
def plot_sankey(result, t=None, *, min_fraction=1e-6, title=None):
    """Sankey of every decay and reaction, integrated from 0 to ``t`` [s].

    Link widths are the number of atoms that made each transition (default:
    up to the last output time). Links below ``min_fraction`` of the largest
    are hidden.
    """
    df = result.flows(t)
    t = float(result.times.max() if t is None else t)
    if df.empty:
        return go.Figure().update_layout(title='No transitions')
    df = df[df['atoms'] >= df['atoms'].max() * min_fraction]
    names = list(dict.fromkeys(list(df['source']) + list(df['target'])))
    idx = {n: i for i, n in enumerate(names)}
    label = [nuclides.pretty(n) if not n.startswith('lost') else n for n in names]
    color = []
    for n in names:
        if n.startswith('lost'):
            color.append('lightgray')
        elif n in result.initial:
            color.append('#1f77b4')
        else:
            d = result.network.decay.get(n)
            color.append('#2ca02c' if d is None or d.stable else '#d62728')
    is_rx = df['process'].str.startswith('(n') | (df['process'] == 'fission')
    link_color = np.where(is_rx, 'rgba(255,127,14,0.45)', 'rgba(100,100,200,0.35)')
    fig = go.Figure(go.Sankey(
        arrangement='snap',
        node=dict(label=label, color=color, pad=14, thickness=16,
                  hovertemplate='%{label}<br>%{value:.3e} atoms<extra></extra>'),
        link=dict(source=[idx[s] for s in df['source']], target=[idx[x] for x in df['target']],
                  value=df['atoms'], color=link_color, customdata=df['process'],
                  hovertemplate='%{source.label} → %{target.label}<br>%{customdata}: '
                                '%{value:.3e} atoms<extra></extra>')))
    fig.update_layout(title=title or f'Integrated transitions, 0 – {_fmt_t(t)} '
                      '(blue: initial, red: radioactive, green: stable; orange links: reactions)',
                      template='plotly_white', font=dict(size=11))
    return fig
