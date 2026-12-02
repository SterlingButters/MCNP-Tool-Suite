"""
Transformations end to end: a deck whose cells use every TR form the manual allows
(§5.5.3 Detail 3, §5.5.4, §5.5.5.3 FILL), and each cell's exact volume, centroid and
second moments worked out from the definitions alone -- not from mcnpviz.csg -- so any
engine (point location, ray tracing, marching cubes, cadcsg's OpenCASCADE solids) can be
checked against it.

Definitions used (§5.5.3): the entries are xx' yx' zx' xy' yy' zy' xz' yz' zz', i.e. the
rows of R are the auxiliary axes written in main coordinates, so a main point x has
auxiliary coordinates  x' = R (x - O)  (m = 1, O = auxiliary origin in main coordinates)
or  x' = R x + O  (m = -1, O = main origin in auxiliary coordinates).  A surface with TR n
is written in auxiliary coordinates; TRCL moves a cell the same way, and a filled cell's
universe inherits it unless the FILL has a transformation of its own; a FILL
transformation maps the filled cell's coordinates to the universe's (universe =
auxiliary).  Bodies are boxes 1 x 2 x 4 (and similar) so that a wrong rotation, a
transposed matrix or a wrong m changes the moments.
"""
import numpy as np


def rot(a, b, c):
    """A rotation (Z-X-Z Euler angles, degrees); rows are the auxiliary axes."""
    a, b, c = np.deg2rad([a, b, c])
    Rz = lambda t: np.array([[np.cos(t), -np.sin(t), 0], [np.sin(t), np.cos(t), 0], [0, 0, 1]])
    Rx = lambda t: np.array([[1, 0, 0], [0, np.cos(t), -np.sin(t)], [0, np.sin(t), np.cos(t)]])
    return Rz(a) @ Rx(b) @ Rz(c)


def f(v):
    return " ".join(f"{x:.15g}" for x in np.ravel(v))


def deg(R):
    return np.degrees(np.arccos(np.clip(R, -1, 1)))


def to_main(R, O, m=1):
    """(Q, p) with x = Q x' + p for the transformation (R, O, m)."""
    R, O = np.asarray(R, float), np.asarray(O, float)
    return (R.T, O) if m == 1 else (R.T, -R.T @ O)


def compose(outer, inner):
    """x = outer(inner(x'')): inner maps the innermost coordinates to the next level."""
    (Q1, p1), (Q2, p2) = outer, inner
    return Q1 @ Q2, Q1 @ p2 + p1


# bodies in their own coordinates: (volume, centroid, second moment about the centroid)
def box(lo, hi):
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    s = hi - lo
    V = float(np.prod(s))
    return V, 0.5 * (lo + hi), V * np.diag(s ** 2) / 12.0


def cyl_x(L, r):                                    # RCC 0 0 0  L 0 0  r
    V = np.pi * r * r * L
    return V, np.array([L / 2, 0, 0]), V * np.diag([L * L / 12, r * r / 4, r * r / 4])


def sphere(c, r):
    V = 4 / 3 * np.pi * r ** 3
    return V, np.asarray(c, float), V * np.eye(3) * r * r / 5


def place(body, Qp):
    V, c, C = body
    Q, p = Qp
    return V, Q @ c + p, Q @ C @ Q.T


def union(parts):
    """Moments of disjoint pieces together."""
    V = sum(v for v, _, _ in parts)
    c = sum(v * cc for v, cc, _ in parts) / V
    C = sum(CC + v * np.outer(cc - c, cc - c) for v, cc, CC in parts)
    return V, c, C


BOX = ((0, 0, 0), (1, 2, 4))           # sides 1, 2, 4: every rotation shows

R1 = rot(30, 50, 20)
R2 = rot(-40, 70, 110)
R3 = rot(15, 100, -60)
R4 = rot(60, 35, 10)
R5 = rot(-25, 80, 45)
R6 = rot(120, 25, -30)
R7 = rot(10, 60, 75)
R8 = rot(-70, 45, 160)
R9 = rot(45, 30, 60)
R10 = rot(-30, 120, 15)
R10s = rot(80, 40, -20)
R11 = rot(20, 65, -35)
L12 = rot(35, 55, 25) @ np.diag([1, 1, -1])          # left-handed (all nine entries)

O1, O2, O3, O4, O5, O6 = (20, 0, 0), (-3, 4, 2), (0, 20, 0), (0, -20, 0), (0, 0, 20), (0, 0, -20)
O7, O8, O9, O10, O10s, O11, O12 = (20, 20, 0), (-20, 20, 0), (20, -20, 0), (-20, -20, 0), (1, -2, 0.5), (20, 0, 20), (-20, 0, 20)
O2main = to_main(R2, O2, -1)[1]                       # (where cell 2 ends up)

J3 = "J J J"
DECK = f"""every TR form
c  cell 1: *TR (degrees, all nine), m = 1
1  1 -1  -1         imp:n=1
c  cell 2: TR (cosines, all nine), m = -1
2  1 -1  -2         imp:n=1
c  cell 3: two vectors (rows) -- six values
3  1 -1  -3         imp:n=1
c  cell 4: one vector each way (a row and a column) -- five values, J for the rest
4  1 -1  -4         imp:n=1
c  cell 5: one vector (three values): a cylinder about it
5  1 -1  -5         imp:n=1
c  cell 6: two columns, J for the rest
6  1 -1  -6         imp:n=1
c  cell 7: TRCL = n  (the box is written at the origin)
7  1 -1  -70        imp:n=1 trcl=7
c  cell 8: LIKE BUT *TRCL=( ... )
8  like 7 but *trcl=({f(O8)} {f(deg(R8))})
c  cell 9: FILL with its own transformation; the universe's box at its origin
c  (a FILL transformation moves the contents only: the container is placed by hand)
9  0     -90        imp:n=1 fill=1 ({f(O9)} {f(R9)})
91 1 -1  -91        imp:n=1 u=1
92 0      91        imp:n=1 u=1
c  cell 10: TRCL on a filled cell (the universe inherits it) + a TR'd surface inside
10 0     -100       imp:n=1 trcl=({f(O10)} {f(R10)}) fill=2
101 1 -1  -101      imp:n=1 u=2
102 0      101      imp:n=1 u=2
c  cell 11: a lattice (pitch 2 x 3 x 5, element [0,0,0] = 0..2, 0..3, 0..5) in a rotated
c  FILL; a sphere in the middle of each element; the container keeps the eight around 0
11 0     -110       imp:n=1 fill=3 ({f(O11)} {f(R11)})
111 0  -111 112 -113 114 -115 116  imp:n=1 u=3 lat=1 fill=4
112 1 -1  -117      imp:n=1 u=4
113 0      117      imp:n=1 u=4
c  cell 12: a left-handed transformation (all nine entries)
12 1 -1  -12        imp:n=1
c  the rest: TRCL'd cells are excluded through their generated surfaces (surface +
c  1000 x cell, §5.5.4 Detail 1)
99 0  -999 1 2 3 4 5 6 7070 8070 90 10100 110 12  imp:n=1
999 0  999          imp:n=0

1  1 RPP 0 1 0 2 0 4
2  2 RPP 0 1 0 2 0 4
3  3 RPP 0 1 0 2 0 4
4  4 RPP 0 1 0 2 0 4
5  5 RCC 0 0 0  3 0 0  0.5
6  6 RPP 0 1 0 2 0 4
70   RPP 0 1 0 2 0 4
90   S {f(O9)} 6
91   RPP 0 1 0 2 0 4
100  SO 6
101 10 RPP 0 1 0 2 0 4
110  S {f(O11)} 3.6
111  PX 2
112  PX 0
113  PY 3
114  PY 0
115  PZ 5
116  PZ 0
117  S 1 1.5 2.5 0.4
12 12 RPP 0 1 0 2 0 4
999  SO 60

*TR1 {f(O1)} {f(deg(R1))}
TR2 {f(O2)} {f(R2)} -1
TR3 {f(O3)} {f(R3[:2])}
TR4 {f(O4)} {f(R4[0])} {R4[1, 0]:.15g} J J {R4[2, 0]:.15g} J J
TR5 {f(O5)} {f(R5[0])}
TR6 {f(O6)} {R6[0, 0]:.15g} {R6[0, 1]:.15g} J {R6[1, 0]:.15g} {R6[1, 1]:.15g} J {R6[2, 0]:.15g} {R6[2, 1]:.15g} J
TR7 {f(O7)} {f(R7)}
TR10 {f(O10s)} {f(R10s)}
TR12 {f(O12)} {f(L12)}
m1 1001 1
"""

_lat = []
for i in (-1, 1):
    for j in (-1.5, 1.5):
        for k in (-2.5, 2.5):
            _lat.append(place(sphere((i, j, k), 0.4), to_main(R11, O11)))

EXPECT = {
    1: place(box(*BOX), to_main(R1, O1)),
    2: place(box(*BOX), to_main(R2, O2, -1)),
    3: place(box(*BOX), to_main(R3, O3)),
    4: place(box(*BOX), to_main(R4, O4)),
    5: place(cyl_x(3.0, 0.5), to_main(R5, O5)),
    6: place(box(*BOX), to_main(R6, O6)),
    7: place(box(*BOX), to_main(R7, O7)),
    8: place(box(*BOX), to_main(R8, O8)),
    91: place(box(*BOX), to_main(R9, O9)),
    101: place(box(*BOX), compose(to_main(R10, O10), to_main(R10s, O10s))),
    112: union(_lat),
    12: place(box(*BOX), to_main(L12, O12)),
}
CENTERS = {c: v[1] for c, v in EXPECT.items()}
RADIUS = {c: 3.2 for c in EXPECT}
RADIUS[112] = 3.7


def moments_of_points(P, w):
    """(volume, centroid, second moment about it) of weighted points."""
    V = float(w.sum())
    c = (P * w[:, None]).sum(0) / V
    d = P - c
    return V, c, (d * w[:, None]).T @ d


def mesh_moments(V, F):
    """Exact moments of the solid a closed, outward triangle mesh bounds."""
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    det = np.einsum("ij,ij->i", a, np.cross(b, c))          # 6 x signed tetra volumes
    vol = det.sum() / 6.0
    cen = (det[:, None] * (a + b + c)).sum(0) / 24.0 / vol
    # second moment of each tetra (0, a, b, c): det/120 * (sum v v^T + (sum v)(sum v)^T)
    s = a + b + c
    S = (np.einsum("i,ij,ik->jk", det, a, a) + np.einsum("i,ij,ik->jk", det, b, b)
         + np.einsum("i,ij,ik->jk", det, c, c) + np.einsum("i,ij,ik->jk", det, s, s)) / 120.0
    return vol, cen, S - vol * np.outer(cen, cen)


def compare(got, want, rel_v, abs_c, rel_C):
    """Problems (empty when the moments agree within the tolerances)."""
    (V, c, C), (V0, c0, C0) = got, want
    out = []
    if abs(V - V0) > rel_v * V0:
        out.append(f"volume {V:.4g}, expected {V0:.4g}")
    if np.linalg.norm(c - c0) > abs_c:
        out.append(f"centroid {np.round(c, 3)}, expected {np.round(c0, 3)}")
    if np.abs(C - C0).max() > rel_C * np.abs(C0).max():
        out.append(f"second moments off by {np.abs(C - C0).max() / np.abs(C0).max():.1%}")
    return out
