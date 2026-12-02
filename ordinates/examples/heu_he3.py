"""A worked example with cross sections collapsed from real ACE tables:

    an HEU block (a fission-spectrum source inside it), a depleted-uranium slab, a gap,
    and a He-3 tube counting neutrons on the far side.

Forward solve, adjoint solve, the response both ways, CADIS weight windows (a WWINP
file), a biased source, and a Plotly report. Needs the folder with 92235.710nc and
92238.69c (ACEtk's test resources have them):

    ORDINATES_ACE_DIR=/path/to/tables python examples/heu_he3.py [output folder]
"""
import os
import sys
import time

import numpy as np

import ordinates as od

here = os.path.dirname(os.path.abspath(__file__))
big = os.environ.get("ORDINATES_ACE_DIR", "")
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "out")
os.makedirs(out, exist_ok=True)
if not os.path.exists(os.path.join(big, "92235.710nc")):
    sys.exit("set ORDINATES_ACE_DIR to the folder holding 92235.710nc and 92238.69c")

# ---- cross sections: 16 neutron groups, P1, collapsed here from the ACE tables
t0 = time.time()
lib = od.Library(tables={"92235.71c": os.path.join(big, "92235.710nc"),
                         "92238.69c": os.path.join(big, "92238.69c"),
                         "2003.71c": os.path.join(here, "..", "tests", "data", "2003.710nc")},
                 cache=os.path.join(out, "xs"))
bounds = od.neutron_groups(16)
lib.groups(neutron=bounds, pn=1)
mats = [od.Material("void", {}),
        lib.material("HEU (93 %)", {"92235.71c": 0.93, "92238.69c": 0.07}, -18.75),
        lib.material("depleted U", {"92235.71c": 0.002, "92238.69c": 0.998}, -19.0),
        lib.material("He-3, 4 atm", {"2003.71c": 1.0}, -5.0e-4)]
xs = lib.build(mats)
print(f"cross sections: {xs.G} groups x {xs.M} materials in {time.time() - t0:.1f} s")

# ---- geometry: 2 cm cells, 60 x 32 x 32 cm
x = np.linspace(0, 60, 31)
y = z = np.linspace(-16, 16, 17)
grid = od.Grid(x, y, z)
C = grid.centers
mat = np.zeros(grid.ncell, int)
heu = (np.abs(C[:, 0] - 9) < 3) & (np.abs(C[:, 1]) < 3) & (np.abs(C[:, 2]) < 3)
mat[heu] = 1
mat[(C[:, 0] > 20) & (C[:, 0] < 28) & (np.abs(C[:, 1]) < 12) & (np.abs(C[:, 2]) < 12)] = 2
det = (np.abs(C[:, 0] - 51) < 3) & (np.abs(C[:, 1]) < 2) & (np.abs(C[:, 2]) < 10)
mat[det] = 3
grid = od.Grid(x, y, z, mat)
quad = od.make_quadrature("qr4x4")
TOL = float(os.environ.get("ORDINATES_TOL", "1e-6"))

# ---- source: 1 neutron/s with the fission spectrum, uniform in the HEU
src = np.zeros((xs.G, grid.ncell))
src[:, heu] = xs.chi[1][:, None] / grid.volume[heu].sum()
# ---- detector response: absorptions in the He-3 (per unit flux)
resp = np.zeros((xs.G, grid.ncell))
resp[:, det] = xs.sigma_a[3][:, None]

fwd = od.solve(od.Problem(grid, xs, quad, source=src), groups="krylov", tol=TOL)
print(fwd.summary())
adj = od.solve(od.Problem(grid, xs, quad, source=resp), adjoint=True, groups="krylov", tol=TOL)
print(adj.summary())
Rf, Ra = fwd.integral(resp), adj.integral(src)
print(f"He-3 absorptions per source neutron: forward {Rf:.5e}, adjoint {Ra:.5e} "
      f"(difference {abs(Rf / Ra - 1):.1e})")

c = od.cadis(adj, src, ratio=5.0)
wwinp = od.mcnpio.write_wwinp(os.path.join(out, "wwinp"), grid, {"n": c.lower}, {"n": bounds})
cards = [od.mcnpio.wwp_card("n", 5.0)] + od.mcnpio.mesh_source(c, first=1, tr0=1)
with open(os.path.join(out, "cadis_cards.txt"), "w") as fh:
    fh.write("\n".join(cards) + "\n")
print(f"wrote {wwinp} and {len(cards)} card lines; {c.notes}")

# ---- the report
try:
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
except ImportError:
    sys.exit("plotly is not installed: no report")
k = grid.nz // 2
sl = lambda a: a.reshape(grid.shape)[k]                    # the z = 0 slice (y, x)
fast, slow = 2, xs.G - 1
E = lambda g: f"{bounds[g + 1]:.3g} - {bounds[g]:.3g} MeV"
fig = make_subplots(
    rows=3, cols=2, vertical_spacing=0.09, horizontal_spacing=0.1,
    subplot_titles=[f"forward flux, group {fast + 1} ({E(fast)})",
                    f"adjoint flux (importance), group {fast + 1}",
                    f"weight-window lower bound, group {fast + 1}",
                    f"weight-window lower bound, group {slow + 1} ({E(slow)})",
                    "balance by group (forward)", "biased source spectrum in the HEU"])
cx, cy = 0.5 * (x[1:] + x[:-1]), 0.5 * (y[1:] + y[:-1])


def heat(a, row, col, title, scale):
    a = np.where(a > 0, np.log10(np.maximum(a, 1e-300)), np.nan)
    fig.add_trace(go.Heatmap(x=cx, y=cy, z=a, colorscale=scale, coloraxis=None,
                             colorbar=dict(title=title, len=0.26, y=1 - (row - 0.5) / 3 * 1.04 + 0.02,
                                           x=0.45 if col == 1 else 1.0, thickness=12),
                             hovertemplate="x %{x:.0f} cm, y %{y:.0f} cm<br>10^%{z:.2f}<extra></extra>"),
                  row, col)
    for name, m in (("HEU", heu), ("DU", grid.mat == 2), ("He-3", det)):
        pts = C[m & (np.abs(C[:, 2] - C[:, 2][np.argmin(np.abs(C[:, 2]))]) < 1.1)]
        fig.add_shape(type="rect", x0=pts[:, 0].min() - 1, x1=pts[:, 0].max() + 1,
                      y0=pts[:, 1].min() - 1, y1=pts[:, 1].max() + 1,
                      line=dict(color="white", width=1.5), row=row, col=col)
    fig.update_xaxes(title_text="x (cm)", row=row, col=col)
    fig.update_yaxes(title_text="y (cm)", row=row, col=col)


heat(sl(fwd.scalar()[fast]), 1, 1, "log10 flux", "Viridis")
heat(sl(adj.scalar()[fast]), 1, 2, "log10 phi+", "Magma")
heat(sl(c.lower[fast]), 2, 1, "log10 w", "Cividis")
heat(sl(c.lower[slow]), 2, 2, "log10 w", "Cividis")
gb = fwd.balance["group"]
g = np.arange(1, xs.G + 1)
for name, v, colr in (("source", gb["source"], "#2a78d6"), ("in-scatter + fission", gb["gain"], "#1baf7a"),
                      ("removal", -gb["removal"], "#e34f4f"), ("leakage", -gb["leakage"], "#eda100")):
    fig.add_trace(go.Bar(x=g, y=v, name=name, marker_color=colr, legendgroup="b"), 3, 1)
fig.update_xaxes(title_text="group (1 = highest energy)", row=3, col=1)
fig.update_yaxes(title_text="neutrons per source neutron", row=3, col=1)
p, b = c.source[:, heu].sum(1), c.biased[:, heu].sum(1)
for name, v, colr, dash in (("true spectrum", p / p.sum(), "#5b6470", "dot"),
                            ("biased (CADIS)", b / b.sum(), "#4a67d6", "solid")):
    fig.add_trace(go.Scatter(x=g, y=v, name=name, mode="lines+markers",
                             line=dict(color=colr, dash=dash, shape="hvh")), 3, 2)
fig.update_xaxes(title_text="group", row=3, col=2)
fig.update_yaxes(title_text="probability", type="log", range=[-6, 0], row=3, col=2)
bal = fwd.balance
fig.update_layout(
    barmode="relative", height=1150, width=1250, template="plotly_white",
    legend=dict(orientation="h", y=-0.05),
    title=dict(text=(f"HEU block, depleted-uranium slab, He-3 tube: {xs.G} groups collapsed "
                     f"from ACE, {quad.name}, {grid.ncell} cells<br><sup>response {Rf:.4e} "
                     f"(forward) = {Ra:.4e} (adjoint) absorptions per source neutron; balance: "
                     f"source {bal['source']:.4f} + fission {bal['production']:.4f} = absorption "
                     f"{bal['absorption']:.4f} + leakage {bal['leakage']:.4f} "
                     f"(residual {bal['residual']:+.1e})</sup>")))
fig.write_html(os.path.join(out, "heu_he3.html"),
               include_plotlyjs=os.environ.get("ORDINATES_PLOTLYJS", "cdn") == "inline" or "cdn")
print("report:", os.path.join(out, "heu_he3.html"))
