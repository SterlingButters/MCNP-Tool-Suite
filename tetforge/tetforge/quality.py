"""
Element quality measures.

* min dihedral angle  -- smallest angle between two faces of a tet (ideal 70.5 deg).
  Small values (< 5-10 deg) mean "slivers": flat tets that hurt solvers and trackers.
* radius ratio        -- 3 * inradius / circumradius, 1 for a regular tet, 0 when flat.
* edge length         -- compared with the requested sizes h_min / h_max.
"""
from __future__ import annotations

import numpy as np

_EDGES = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))


def dihedral_angles(P, T):
    """All 6 dihedral angles (degrees) of each tet, shape (m,6)."""
    X = P[T]
    # face normals (outward-ish), face k opposite vertex k
    faces = ((1, 2, 3), (0, 3, 2), (0, 1, 3), (0, 2, 1))
    N = []
    for a, b, c in faces:
        n = np.cross(X[:, b] - X[:, a], X[:, c] - X[:, a])
        N.append(n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300))
    N = np.stack(N, 1)
    out = []
    # edge (i,j) is shared by the faces opposite the two other vertices
    for i, j in _EDGES:
        k, l = [v for v in range(4) if v not in (i, j)]
        c = np.einsum("ij,ij->i", N[:, k], N[:, l])
        out.append(180.0 - np.degrees(np.arccos(np.clip(c, -1, 1))))
    return np.stack(out, 1)


def min_dihedral(P, T):
    """Each tet's smallest dihedral angle (degrees)."""
    return dihedral_angles(P, T).min(1)


def radius_ratio(P, T):
    """Each tet's radius ratio (3 × inradius / circumradius: 1 regular, 0 flat)."""
    X = P[T]
    a = X[:, 0]
    u, v, w = X[:, 1] - a, X[:, 2] - a, X[:, 3] - a
    vol = np.abs(np.einsum("ij,ij->i", u, np.cross(v, w))) / 6.0
    faces = ((1, 2, 3), (0, 3, 2), (0, 1, 3), (0, 2, 1))
    area = sum(0.5 * np.linalg.norm(np.cross(X[:, b] - X[:, a_], X[:, c] - X[:, a_]), axis=1)
               for a_, b, c in faces)
    r_in = 3 * vol / np.maximum(area, 1e-300)
    vw, wu, uv = np.cross(v, w), np.cross(w, u), np.cross(u, v)
    den = 2 * np.einsum("ij,ij->i", u, vw)
    num = (np.einsum("ij,ij->i", u, u)[:, None] * vw + np.einsum("ij,ij->i", v, v)[:, None] * wu
           + np.einsum("ij,ij->i", w, w)[:, None] * uv)
    with np.errstate(divide="ignore", invalid="ignore"):
        R = np.linalg.norm(num / den[:, None], axis=1)
    rr = 3 * r_in / R
    return np.nan_to_num(rr, nan=0.0)


def edge_lengths(P, T):
    """Each tet's six edge lengths."""
    X = P[T]
    return np.stack([np.linalg.norm(X[:, i] - X[:, j], axis=1) for i, j in _EDGES], 1)


def quality_table(mesh):
    """Per-region statistics as a list of dicts."""
    P, T = mesh.points, mesh.tets
    md = min_dihedral(P, T)
    rr = radius_ratio(P, T)
    el = edge_lengths(P, T)
    vol = mesh.volumes()
    rows = []
    for r, name in enumerate(mesh.region_names, start=1):
        m = mesh.region == r
        if not m.any():
            rows.append({"region": name, "tets": 0})
            continue
        rows.append({"region": name, "tets": int(m.sum()), "volume": float(vol[m].sum()),
                     "min_dihedral": float(md[m].min()), "dihedral_p1": float(np.percentile(md[m], 1)),
                     "mean_radius_ratio": float(rr[m].mean()),
                     "edge_min": float(el[m].min()), "edge_mean": float(el[m].mean()),
                     "edge_max": float(el[m].max()),
                     "slivers_lt5deg": int(np.sum(md[m] < 5)), "lt10deg": int(np.sum(md[m] < 10))})
    return rows


def summary_text(mesh):
    """A mesh's size and quality in a few lines."""
    rows = quality_table(mesh)
    vin = mesh.stats.get("expected_volumes") if mesh.stats else None
    lines = [f"{mesh.points.shape[0]} nodes, {mesh.tets.shape[0]} tets, unit {mesh.unit}",
             f"{'region':<16}{'tets':>9}{'volume':>13}{'vol err':>9}{'min dih':>9}{'1% dih':>8}"
             f"{'<10deg':>8}{'edge mean':>11}{'edge min/max':>18}"]
    for i, r in enumerate(rows):
        if r["tets"] == 0:
            lines.append(f"{r['region']:<16}{0:>9}")
            continue
        err = ""
        if vin:
            err = f"{100 * (r['volume'] - vin[i]) / vin[i]:+.2f}%"
        lines.append(f"{r['region']:<16}{r['tets']:>9}{r['volume']:>13.6g}{err:>9}"
                     f"{r['min_dihedral']:>9.2f}{r['dihedral_p1']:>8.2f}{r['lt10deg']:>8}"
                     f"{r['edge_mean']:>11.4g}{r['edge_min']:>9.3g}/{r['edge_max']:<8.3g}")
    return "\n".join(lines)
