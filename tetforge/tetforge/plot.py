"""
Plotly rendering.

    model.plot()                         input CAD surfaces + detected sharp edges
    mesh.plot()                          region boundaries with element edges
    mesh.plot(clip="x")                  cut away half the mesh to see inside (tets whose
                                         centroid lies beyond the plane are hidden)
    mesh.plot(clip=("z", 5.0))           cut at z = 5
    mesh.plot(color="quality")           colour faces by min dihedral angle of their tet
    mesh.plot_quality()                  histogram of element quality per region
"""
from __future__ import annotations

import numpy as np
import plotly.graph_objects as go

# Categorical palette (fixed order; validated for colour-vision deficiency on adjacent pairs)
PALETTE = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
OTHER = "#9a9890"
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
SEQ = [[0.0, "#cde2fb"], [0.5, "#3987e5"], [1.0, "#0d366b"]]   # sequential blue (light->dark)


def region_color(i):
    """Colour of region i (0-based): the palette repeats, as Plotly's colorway does."""
    return PALETTE[i % len(PALETTE)]


_color = region_color


def _layout(fig, title, camera=None):
    fig.update_layout(
        title=dict(text=title, x=0.01, font=dict(size=15, color=INK)),
        template="plotly_white", paper_bgcolor="#fcfcfb",
        margin=dict(l=0, r=0, t=40, b=0), legend=dict(itemsizing="constant", font=dict(color=INK2)),
        scene=dict(aspectmode="data", camera=camera or dict(eye=dict(x=1.7, y=-1.7, z=1.4)),
                   xaxis=dict(gridcolor=GRID, color=INK2, backgroundcolor="#fcfcfb"),
                   yaxis=dict(gridcolor=GRID, color=INK2, backgroundcolor="#fcfcfb"),
                   zaxis=dict(gridcolor=GRID, color=INK2, backgroundcolor="#fcfcfb")))
    return fig


def _edges_trace(P, F, name="edges", color="#1d1d1b", width=1.5, opacity=0.6):
    """Element edges of the shown faces, lifted slightly off each face along its normal so
    they are not hidden by the faces they lie on (z-fighting)."""
    n = np.cross(P[F[:, 1]] - P[F[:, 0]], P[F[:, 2]] - P[F[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
    eps = 2e-3 * float(np.linalg.norm(P.max(0) - P.min(0)))
    Q = P[F] + eps * n[:, None, :]                       # (m,3,3) lifted corners
    seg = np.concatenate([Q[:, [0, 1]], Q[:, [1, 2]], Q[:, [2, 0]]])
    xyz = np.full((seg.shape[0] * 3, 3), np.nan)
    xyz[0::3] = seg[:, 0]
    xyz[1::3] = seg[:, 1]
    return go.Scatter3d(x=xyz[:, 0], y=xyz[:, 1], z=xyz[:, 2], mode="lines", name=name,
                        line=dict(color=color, width=width), opacity=opacity,
                        hoverinfo="skip", showlegend=False)


def _mesh3d(P, F, name, color, opacity=1.0, intensity=None, cmin=None, cmax=None, show_scale=False,
            legend=True):
    kw = dict(color=color) if intensity is None else dict(
        intensity=intensity, intensitymode="cell", colorscale=SEQ, reversescale=True, cmin=cmin,
        cmax=cmax, showscale=show_scale,
        colorbar=dict(title="min dihedral (deg)<br>darker = worse", thickness=12))
    return go.Mesh3d(x=P[:, 0], y=P[:, 1], z=P[:, 2], i=F[:, 0], j=F[:, 1], k=F[:, 2],
                     name=name, opacity=opacity, flatshading=True, showlegend=legend,
                     lighting=dict(ambient=0.55, diffuse=0.75, specular=0.05, roughness=0.9,
                                   facenormalsepsilon=0, vertexnormalsepsilon=0),
                     lightposition=dict(x=3e4, y=6e4, z=9e4),
                     hovertemplate=f"{name}<extra></extra>", **kw)


# ============================================================================ model
def plot_model(model, feature_angle=35.0, opacity=0.6, title=None):
    """A model's bodies as Plotly surfaces, feature edges drawn."""
    from .surface import Surface, clean_body
    import copy
    bodies = [copy.deepcopy(b) for b in model.bodies]
    lo, hi = model.bbox
    tol = 1e-6 * float(np.linalg.norm(hi - lo))
    for b in bodies:
        clean_body(b, tol)
    s = Surface(bodies, tol, feature_angle, feature_angle)
    fig = go.Figure()
    for i, b in enumerate(bodies):
        F = s.F[s.face_body == i]
        fig.add_trace(_mesh3d(s.V, F, b.name, _color(i), opacity=opacity))
    if len(s.feature_edges):
        E = s.feature_edges
        xyz = np.full((E.shape[0] * 3, 3), np.nan)
        xyz[0::3], xyz[1::3] = s.V[E[:, 0]], s.V[E[:, 1]]
        fig.add_trace(go.Scatter3d(x=xyz[:, 0], y=xyz[:, 1], z=xyz[:, 2], mode="lines",
                                   name="sharp edges", line=dict(color=INK, width=3), hoverinfo="skip"))
    if len(s.corners):
        C = s.V[s.corners]
        fig.add_trace(go.Scatter3d(x=C[:, 0], y=C[:, 1], z=C[:, 2], mode="markers", name="corners",
                                   marker=dict(size=3, color=INK), hoverinfo="skip"))
    return _layout(fig, title or f"Input: {len(bodies)} bodies, {s.F.shape[0]} triangles ({model.unit})")


# ============================================================================ mesh
def _clip_mask(mesh, clip):
    if clip is None:
        return np.ones(mesh.tets.shape[0], bool)
    C = mesh.points[mesh.tets].mean(1)
    if isinstance(clip, str):
        clip = (clip, None)
    if isinstance(clip, tuple) and isinstance(clip[0], str):
        ax = "xyz".index(clip[0].lower())
        val = clip[1] if clip[1] is not None else float(np.median(mesh.points[:, ax]))
        n = np.zeros(3)
        n[ax] = 1.0
        o = np.zeros(3)
        o[ax] = val
    else:                                      # dict(normal=..., origin=...)
        n = np.asarray(clip["normal"], float)
        o = np.asarray(clip.get("origin", mesh.points.mean(0)), float)
    return (C - o) @ n <= 0


def _clip_normal(mesh, clip):
    if isinstance(clip, str):
        clip = (clip, None)
    if isinstance(clip, tuple) and isinstance(clip[0], str):
        n = np.zeros(3)
        n["xyz".index(clip[0].lower())] = 1.0
        return n
    n = np.asarray(clip["normal"], float)
    return n / np.linalg.norm(n)


def plot_mesh(mesh, clip=None, color="region", edges=None, regions=None, opacity=1.0, title=None):
    """Render the mesh.

    clip   : None, 'x'|'y'|'z' (cut at the median), (axis, value), or
             dict(normal=(nx,ny,nz), origin=(x,y,z)).  Tets beyond the plane are hidden,
             so the cut face shows the interior elements.
    color  : 'region' or 'quality' (min dihedral angle of each face's tet)
    edges  : draw element edges (default: on when fewer than 150k faces are shown)
    regions: list of region names to show (default all)
    """
    from .quality import min_dihedral
    keep = _clip_mask(mesh, clip)
    if regions is not None:
        ids = [mesh.region_names.index(r) + 1 for r in regions]
        keep &= np.isin(mesh.region, ids)
    fig = go.Figure()
    # faces of the visible tets that are either on a region boundary or on the cut
    F, owner = _visible_faces(mesh, keep)
    P = mesh.points
    if edges is None:
        edges = F.shape[0] < 120000
    md = min_dihedral(P, mesh.tets) if color == "quality" else None
    first = True
    for r, name in enumerate(mesh.region_names, start=1):
        m = mesh.region[owner] == r
        if not m.any():
            continue
        if color == "quality":
            fig.add_trace(_mesh3d(P, F[m], name, None, opacity, intensity=md[owner[m]], cmin=0,
                                  cmax=70.5, show_scale=first, legend=False))
            first = False
        else:
            fig.add_trace(_mesh3d(P, F[m], name, _color(r - 1), opacity))
    if edges and F.shape[0]:
        fig.add_trace(_edges_trace(P, F))
    if clip is not None:
        # look at the cut face: from the side that was removed
        n = _clip_normal(mesh, clip)
        up = np.array([0, 0, 1.0]) if abs(n[2]) < 0.9 else np.array([0, 1.0, 0])
        side = np.cross(up, n)
        eye = 2.0 * n + 0.9 * side + 0.9 * up
        camera = dict(eye=dict(x=eye[0], y=eye[1], z=eye[2]), up=dict(x=up[0], y=up[1], z=up[2]))
    else:
        camera = None
    n_shown = int(keep.sum())
    t = title or (f"{mesh.tets.shape[0]:,} tets, {mesh.points.shape[0]:,} nodes"
                  + (f" - cut view, {n_shown:,} tets shown" if clip is not None else ""))
    return _layout(fig, t, camera)


def _visible_faces(mesh, keep):
    """Faces of kept tets that bound a different region, the outside, or a hidden tet."""
    T = mesh.tets
    F = np.concatenate([T[:, [1, 2, 3]], T[:, [0, 3, 2]], T[:, [0, 1, 3]], T[:, [0, 2, 1]]])
    owner = np.tile(np.arange(T.shape[0]), 4)
    key = np.sort(F, axis=1)
    order = np.lexsort(key.T[::-1])
    ks = key[order]
    same = np.zeros(order.size, bool)
    same[1:] = np.all(ks[1:] == ks[:-1], axis=1)
    partner = np.full(F.shape[0], -1)
    a, b = order[:-1][same[1:]], order[1:][same[1:]]
    partner[a], partner[b] = b, a
    po = np.where(partner >= 0, owner[np.maximum(partner, 0)], -1)
    vis = keep[owner] & ((po < 0) | ~keep[np.maximum(po, 0)] |
                         (mesh.region[owner] != mesh.region[np.maximum(po, 0)]))
    return F[vis], owner[vis]


# ============================================================================ quality
def plot_quality(mesh, title=None):
    """Stacked histogram of the minimum dihedral angle per element, by region."""
    from .quality import min_dihedral
    md = min_dihedral(mesh.points, mesh.tets)
    bins = np.arange(0, 72, 2.0)
    fig = go.Figure()
    for r, name in enumerate(mesh.region_names, start=1):
        m = mesh.region == r
        if not m.any():
            continue
        cnt, _ = np.histogram(md[m], bins)
        fig.add_trace(go.Bar(x=0.5 * (bins[1:] + bins[:-1]), y=cnt, width=1.8, name=name,
                             marker=dict(color=_color(r - 1), line=dict(width=0)),
                             hovertemplate=f"{name}<br>%{{x:.0f}}° ± 1°: %{{y:,}} tets<extra></extra>"))
    fig.update_layout(barmode="stack", bargap=0.1, template="plotly_white", paper_bgcolor="#fcfcfb",
                      plot_bgcolor="#fcfcfb", title=dict(text=title or "Element quality", x=0.01,
                                                         font=dict(size=15, color=INK)),
                      xaxis=dict(title="min dihedral angle (degrees, 70.5 = regular tet)",
                                 gridcolor=GRID, color=INK2, range=[0, 72]),
                      yaxis=dict(title="tets", gridcolor=GRID, color=INK2),
                      legend=dict(font=dict(color=INK2)), hovermode="closest",
                      margin=dict(l=60, r=20, t=50, b=50))
    return fig
