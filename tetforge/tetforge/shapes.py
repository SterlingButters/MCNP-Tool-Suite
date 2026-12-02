"""
Simple CAD-like triangulated primitives for testing (tessellated the way CAD exporters
do it: few, often long and skinny triangles on flat faces).  All return (V, F) with
outward-facing triangles.
"""
from __future__ import annotations

import numpy as np


def box(lo, hi):
    """A box's triangle surface (vertices, faces) from its corners."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    V = np.array([[lo[0], lo[1], lo[2]], [hi[0], lo[1], lo[2]], [hi[0], hi[1], lo[2]], [lo[0], hi[1], lo[2]],
                  [lo[0], lo[1], hi[2]], [hi[0], lo[1], hi[2]], [hi[0], hi[1], hi[2]], [lo[0], hi[1], hi[2]]])
    F = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
                  [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])
    return V, F


def cylinder(center, radius, height, n=48, axis=2):
    """Closed cylinder; caps are fan-triangulated from one rim vertex (CAD style)."""
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    ring = np.stack([radius * np.cos(th), radius * np.sin(th)], 1)
    z0, z1 = -height / 2, height / 2
    V = np.vstack([np.column_stack([ring, np.full(n, z0)]), np.column_stack([ring, np.full(n, z1)])])
    F = []
    for i in range(n):
        j = (i + 1) % n
        F += [[i, j, n + j], [i, n + j, n + i]]
    for i in range(1, n - 1):
        F.append([0, i + 1, i])                 # bottom (outward = -z)
        F.append([n, n + i, n + i + 1])         # top
    V = _orient_axis(V, axis) + np.asarray(center, float)
    return V, np.array(F)


def tube(center, r_in, r_out, height, n=64, axis=2):
    """Hollow cylinder (annular caps)."""
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    c, s = np.cos(th), np.sin(th)
    z0, z1 = -height / 2, height / 2
    rings = [np.column_stack([r * c, r * s, np.full(n, z)]) for r, z in
             [(r_out, z0), (r_out, z1), (r_in, z0), (r_in, z1)]]
    V = np.vstack(rings)
    ob, ot, ib, it = 0, n, 2 * n, 3 * n
    F = []
    for i in range(n):
        j = (i + 1) % n
        F += [[ob + i, ob + j, ot + j], [ob + i, ot + j, ot + i]]      # outer wall
        F += [[ib + i, it + j, ib + j], [ib + i, it + i, it + j]]      # inner wall (faces axis)
        F += [[ot + i, ot + j, it + j], [ot + i, it + j, it + i]]      # top annulus
        F += [[ob + i, ib + j, ob + j], [ob + i, ib + i, ib + j]]      # bottom annulus
    V = _orient_axis(V, axis) + np.asarray(center, float)
    return V, np.array(F)


def sphere(center, radius, n_lat=16, n_lon=32):
    """UV sphere."""
    V = [[0, 0, radius]]
    for i in range(1, n_lat):
        t = np.pi * i / n_lat
        for j in range(n_lon):
            p = 2 * np.pi * j / n_lon
            V.append([radius * np.sin(t) * np.cos(p), radius * np.sin(t) * np.sin(p), radius * np.cos(t)])
    V.append([0, 0, -radius])
    V = np.array(V) + np.asarray(center, float)
    F = []
    last = len(V) - 1
    for j in range(n_lon):
        F.append([0, 1 + j, 1 + (j + 1) % n_lon])
    for i in range(n_lat - 2):
        a, b = 1 + i * n_lon, 1 + (i + 1) * n_lon
        for j in range(n_lon):
            k = (j + 1) % n_lon
            F += [[a + j, b + j, b + k], [a + j, b + k, a + k]]
    a = 1 + (n_lat - 2) * n_lon
    for j in range(n_lon):
        F.append([a + j, last, a + (j + 1) % n_lon])
    return V, np.array(F)


def plate_with_hole(size, thickness, hole_radius, n=48):
    """Square plate (size x size x thickness, centred at the origin) with a through hole."""
    h = size / 2
    th = np.linspace(0, 2 * np.pi, n, endpoint=False) + np.pi / 4
    circ = np.column_stack([hole_radius * np.cos(th), hole_radius * np.sin(th)])
    # square boundary points matching the circle angles (projected outward)
    d = np.column_stack([np.cos(th), np.sin(th)])
    sq = d * (h / np.max(np.abs(d), axis=1))[:, None]
    corners = np.array([[h, h], [-h, h], [-h, -h], [h, -h]])
    z0, z1 = -thickness / 2, thickness / 2
    # Insert the 4 square corners into the boundary ring at the right angular positions
    ang_sq = np.mod(np.arctan2(sq[:, 1], sq[:, 0]), 2 * np.pi)
    ang_c = np.mod(np.arctan2(corners[:, 1], corners[:, 0]), 2 * np.pi)
    outer = np.vstack([sq, corners])
    ang = np.concatenate([ang_sq, ang_c])
    o = np.argsort(ang, kind="stable")
    outer, ang = outer[o], ang[o]
    _, ui = np.unique(np.round(outer, 9), axis=0, return_index=True)
    keep = np.sort(ui)
    outer, ang = outer[keep], ang[keep]
    m = outer.shape[0]
    ang_circ = np.mod(th, 2 * np.pi)
    # triangulate the annulus between circle (n) and outer ring (m) by merging angles
    tri2 = []
    i = j = 0
    oc = np.argsort(ang_circ)
    circ, ang_circ = circ[oc], ang_circ[oc]
    while i < n or j < m:
        ci, cj = i % n, j % m
        if j >= m or (i < n and ang_circ[(i + 1) % n if i + 1 < n else 0] + (2 * np.pi if i + 1 >= n else 0)
                      < ang[(j + 1) % m] + (2 * np.pi if j + 1 >= m else 0)):
            tri2.append(("c", ci, (i + 1) % n, cj))
            i += 1
        else:
            tri2.append(("o", ci, cj, (j + 1) % m))
            j += 1
    V = []
    for z in (z0, z1):
        V += [[x, y, z] for x, y in circ] + [[x, y, z] for x, y in outer]
    V = np.array(V)
    nb = n + m
    F = []
    for kind, a, b, c in tri2:
        if kind == "c":       # circle edge a->b with outer vertex c
            t = [a, b, n + c]
        else:                 # outer edge b->c with circle vertex a
            t = [a, n + c, n + b]
        F.append([t[0], t[2], t[1]])                  # bottom faces -z
        F.append([nb + t[0], nb + t[1], nb + t[2]])   # top faces +z
    for i in range(n):        # hole wall (normals toward axis)
        j = (i + 1) % n
        F += [[i, nb + j, j], [i, nb + i, nb + j]]
    for i in range(m):        # outer walls
        j = (i + 1) % m
        a, b = n + i, n + j
        F += [[a, b, nb + b], [a, nb + b, nb + a]]
    return V, np.array(F)


def _orient_axis(V, axis):
    if axis == 2:
        return V
    if axis == 0:
        return V[:, [2, 0, 1]]
    return V[:, [1, 2, 0]]
