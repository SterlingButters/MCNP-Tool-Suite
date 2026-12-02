"""
Tests for mcnpviz.csg (formerly mcnp_plotly).  Run with ``python tests/test_csg.py``
(no pytest needed) or ``pytest tests/test_csg.py``.

Everything except the ``test_plotly_*`` functions needs only numpy (+ scikit-image
for the mesh tests).  The expected answers are written independently here with
plain numpy formulas, never by calling the module under test.
"""
import math
import os
import sys
import tempfile
import traceback
import warnings

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import mcnpviz.csg as mp  # noqa: E402

class Skip(Exception):
    """Raised by a test that cannot run in this environment."""


try:
    import skimage  # noqa: F401
    HAVE_SKIMAGE = True
except ImportError:                                           # pragma: no cover
    HAVE_SKIMAGE = False
try:
    import plotly  # noqa: F401
    HAVE_PLOTLY = True
except ImportError:
    HAVE_PLOTLY = False

# --------------------------------------------------------------------------
# decks
# --------------------------------------------------------------------------
DECK1 = """MESSAGE: datapath=/nonexistent

Deck one: a complete partition of space
c ------------- cells -------------
1  1 -10.0  -1                      $ fuel sphere
2  2 -2.7   1 -2
3  3 -1.0   -3 2
     4                              $ continuation line
     $ a comment-only continuation line is ignored
4  4 -0.5   -4 2
5  0        3

c ------------- surfaces -------------
1  SO 3
2  SO 6
3  RPP -10 10 -10 10 -10 10
4  RCC 0 0 -10 &
   0 0 20 1.5

c ------------- data -------------
M1 92235 1
M2 13027 1
IMP:N 1 3R 0
"""

DECK2 = """Feature deck: Booleans, quadrics, macrobodies, transformations
101 1 -1 10 -11 12 -13                    imp:n=1
102 1 -1 (-10 : 11) 12 -13                imp:n=1
103 1 -1 #101                             imp:n=1
104 1 -1 #(-14 : 15)                      imp:n=1
105 1 -1 -16 -20                          imp:n=1
106 1 -1 -19 -22                          imp:n=1
107 1 -1 -21                              imp:n=1
110 2 -1 -23                              imp:n=1
111 2 -1 -24                              imp:n=1
112 2 -1 -25                              imp:n=1
113 2 -1 -26                              imp:n=1
114 2 -1 -27                              imp:n=1
117 3 -1 -30.1 -30.2                       imp:n=1
118 3 -1 30.2                              imp:n=1
119 3 -1 30.5                              imp:n=1
120 3 -1 -40                               imp:n=1
121 3 -1 -41                               imp:n=1
122 3 -1 -42                               imp:n=1
130 like 101 but mat=7 rho=-3.3
131 like 130 but imp:n=0
140 4 -1 -31.4                             imp:n=1
141 4 -1 -99                               imp:n=1
142 4 -1 -50                               imp:n=1
143 4 -1 (-10                              imp:n=1
150 5 -1 -60                              imp:n=1
151 5 -1 -61                              imp:n=1
152 5 -1 -62                              imp:n=1
153 5 -1 -63                              imp:n=1
154 5 -1 -64                              imp:n=1
155 5 -1 65                               imp:n=1
156 5 -1 -66 -67                          imp:n=1
157 5 -1 -68 -20                          imp:n=1
160 6 -1 -69                              imp:n=1
161 6 -1 -70                              imp:n=1
162 6 -1 -71                              imp:n=1
163 6 -1 -72                              imp:n=1
164 6 -1 -73                              imp:n=1
166 6 -1 -74                              imp:n=1
167 6 -1 -75                              imp:n=1
168 6 -1 -76                              imp:n=1
169 6 -1 -77                              imp:n=1
170 6 -1 -78                              imp:n=1
171 6 -1 -79                              imp:n=1
172 6 -1 +80                              imp:n=1
180 7 -1 -81.1                            imp:n=1
181 7 -1 -81.2                            imp:n=1
182 7 -1 -81.3                            imp:n=1
183 7 -1  81.2                            imp:n=1
184 8 -1 -82.1                            imp:n=1
185 8 -1 -82.2                            imp:n=1
186 8 -1  82.4                            imp:n=1
187 8 -1 -82.5                            imp:n=1
188 8 -1 -82                              imp:n=1

10 PX 1
11 PX 4
12 PY -2
13 PY 2
14 CZ 1
15 S 5 5 5 2
16 KZ 0 1
19 SQ 0.25 0.1111111111111111 1 0 0 0 -1 0 0 0
20 GQ 1 1 1 0 0 0 0 0 0 -4
21 TZ 0 0 0 4 1 0.5
22 P 1 1 0 3
23 BOX 0 0 0 2 0 0 0 3 0 0 0 4
24 TRC 0 0 0 0 0 5 2 1
25 RHP 0 0 0 0 0 4 2 0 0
26 REC 0 0 0 0 0 5 3 0 0 0 1.5 0
27 SPH 10 0 0 1
30 RPP -1 1 -2 2 -3 3
31 TRC 0 0 0 0 0 1 1 0.5
40 1 PX 2
41 2 SO 1
42 3 SO 1
50 ELL 0 0 0 1 1 1 0.5
60 SQ 1 1 1 0 0 0 -4 1 2 3
61 SQ 1 1 1 -1 0 0 0 0 0 0
62 GQ 1 1 0 -2 0 0 0 0 0 -1
63 GQ 0 1 1 0 2 0 0 0 0 -4
64 GQ 1 0 1 0 0 2 0 0 0 -4
65 GQ 0 0 0 0 0 0 1 2 3 -6
66 K/X 1 2 3 0.5
67 S 1 2 3 5
68 KX 0 1 +1
69 C/Y 2 3 1.5
70 CX 2
71 CY 1
72 SX 3 2
73 SZ -3 2
74 TX 0 0 0 4 1 0.5
75 TY 1 2 3 3 0.8 0.4
76 RCC 1 1 1 2 2 2 1
77 BOX 0 0 0 1 1 0 -1 1 0 0 0 2
78 REC 0 0 0 0 0 5 3 0 0 1.5
79 RHP 0 0 0 0 0 4 2 0 0 1 1.7320508075688772 0 -1 1.7320508075688772 0
80 PZ 1
81 RCC 0 0 -1 0 0 3 1.5
82 BOX 1 1 0  2 2 0  -1 1 0  0 0 3

*TR1 0 0 0 90 180 90 0 90 90 90 90 0
TR2 5 0 0
TR3 5 0 0 1 0 0 0 1 0 0 0 1 -1
M1 1001 2 8016 1
"""

DECK3 = """Deck three: one overlap and one hole
1 1 -1 -1          imp:n=1
2 1 -1 -2          imp:n=1
3 0    1 2 -3 4    imp:n=1
4 0    3           imp:n=0

1 SO 4
2 S 5 0 0 4
3 RPP -20 20 -20 20 -20 20
4 S 0 12 0 2
"""

DECK4 = """Deck four: infinite cylinder, cut by the window
1 1 -1 -1 imp:n=1
2 0    1  imp:n=0

1 CZ 2
"""

RNG = np.random.default_rng(12345)


def pts(n, lo, hi):
    return tuple(RNG.uniform(lo, hi, n) for _ in range(3))


def evaluator(model, X, Y, Z):
    return mp.PointEval(model, X, Y, Z, "bool")


def region(ev, model, cid):
    return np.asarray(ev.cell_region(model.cells[cid]))


# --------------------------------------------------------------------------
# parsing
# --------------------------------------------------------------------------
def test_parse_structure():
    m = mp.MCNPModel.from_string(DECK1)
    assert m.title == "Deck one: a complete partition of space"     # MESSAGE block skipped
    assert list(m.cells) == [1, 2, 3, 4, 5]
    assert sorted(m.surfaces) == [1, 2, 3, 4]
    assert m.cells[3].geometry == "-3 2 4"                          # continuation joined
    assert m.surfaces[4].params == [0, 0, -10, 0, 0, 20, 1.5]       # '&' continuation joined
    assert sorted(m.materials) == [1, 2]
    assert m.cells[1].density == -10.0 and m.cells[1].mat == 1
    assert m.cells[5].is_void
    assert m.surfaces[3].macro and m.surfaces[3].facets == (1, 2, 3, 4, 5, 6)


def test_data_card_importance_with_repeat_shortcut():
    m = mp.MCNPModel.from_string(DECK1)          # IMP:N 1 3R 0 -> 1 1 1 1 0
    assert [c.dead for c in m.cells.values()] == [False, False, False, False, True]
    m2 = mp.MCNPModel.from_string(DECK2)
    assert m2.cells[131].dead and not m2.cells[130].dead


def test_numeric_shortcuts():
    assert mp.parse_floats("1 3R 0".split(), "t") == [1, 1, 1, 1, 0]
    assert mp.parse_floats("0 2I 3".split(), "t") == [0, 1, 2, 3]
    assert mp.parse_floats("1.5E+2 2d1".split(), "t") == [150.0, 20.0]
    for bad in (["R"], ["1", "2I"], ["abc"]):
        try:
            mp.parse_floats(bad, "t")
        except mp.MCNPParseError:
            pass
        else:
            raise AssertionError(f"{bad} should fail")


def test_comment_and_blank_handling():
    deck = ("title\n"
            "c a comment card\n"
            "1 0 -1 imp:n=1  $ trailing comment\n"
            "C   another comment\n"
            "2 0 1 imp:n=0\n"
            "\n"
            "1 so 5\n"
            "\n"
            "mode n\n")
    m = mp.MCNPModel.from_string(deck)
    assert list(m.cells) == [1, 2] and m.surfaces[1].kind == "so"
    assert m.cells[1].geometry == "-1"


def test_geometry_precedence_and_complement():
    # intersection binds tighter than union: "1 -2 : 3" == (1 and -2) or 3
    pts_ = {"a": (1, 0, 0), "b": (-1, 0, 0), "c": (0, 3, 0)}
    deck = ("t\n1 0 1 -2 : 3 imp:n=1\n2 0 #1 imp:n=1\n3 0 #(1 : -3) imp:n=1\n\n"
            "1 PX 0\n2 PX 5\n3 PY 2\n\n")
    m = mp.MCNPModel.from_string(deck)
    X = np.array([p[0] for p in pts_.values()], float)
    Y = np.array([p[1] for p in pts_.values()], float)
    Z = np.zeros(3)
    ev = evaluator(m, X, Y, Z)
    x, y = X, Y
    c1 = ((x > 0) & (x < 5)) | (y > 2)
    assert (region(ev, m, 1) == c1).all()
    assert (region(ev, m, 2) == ~c1).all()
    assert (region(ev, m, 3) == ~((x > 0) | (y <= 2))).all()


def test_geometry_errors_are_per_cell():
    m = mp.MCNPModel.from_string(DECK2)
    assert m.cells[143].error and "')'" in m.cells[143].error      # unbalanced paren
    assert m.cells[101].error is None                              # others unaffected
    assert m.surfaces[50].error and "ELL" in m.surfaces[50].error  # unsupported kind recorded
    assert any("surface 50" in w for w in m.warnings)


def test_structural_errors_raise():
    for deck in ("", "title\n1 0 -1\n\n1 so 5\n1 so 6\n\n"):
        try:
            mp.MCNPModel.from_string(deck)
        except mp.MCNPParseError:
            continue
        raise AssertionError("expected MCNPParseError")
    # surface cards run straight into the cell block (no blank line): say so
    try:
        mp.MCNPModel.from_string("title\n1 0 -1\n1 so 5\n")
    except mp.MCNPParseError as e:
        assert "blank line" in str(e), e
    else:
        raise AssertionError("expected MCNPParseError")


# --------------------------------------------------------------------------
# cell classification against independent numpy truth
# --------------------------------------------------------------------------
def test_deck1_partition_matches_truth():
    m = mp.MCNPModel.from_string(DECK1)
    X, Y, Z = pts(300_000, -14, 14)
    ev = evaluator(m, X, Y, Z)
    r2 = X ** 2 + Y ** 2 + Z ** 2
    rho = np.sqrt(X ** 2 + Y ** 2)
    in_box = (np.abs(X) < 10) & (np.abs(Y) < 10) & (np.abs(Z) < 10)
    truth = {1: r2 < 9, 2: (r2 > 9) & (r2 < 36),
             3: in_box & (r2 > 36) & (rho > 1.5),
             4: in_box & (r2 > 36) & (rho < 1.5),
             5: ~in_box}
    total = np.zeros(X.shape, int)
    for cid, t in truth.items():
        got = region(ev, m, cid)
        assert t.sum() > 100, f"cell {cid} test is vacuous"
        assert (got == t).all(), f"cell {cid}: {np.count_nonzero(got != t)} mismatches"
        total += got
    assert (total == 1).all(), "deck 1 should partition space exactly"


def test_deck2_features_match_truth():
    m = mp.MCNPModel.from_string(DECK2)
    X, Y, Z = pts(400_000, -12, 12)
    ev = evaluator(m, X, Y, Z)
    x, y, z = X, Y, Z
    rho = np.sqrt(x * x + y * y)
    c101 = (x > 1) & (x < 4) & (y > -2) & (y < 2)
    # RHP: hexagon with apothem 2, facet normals at 0, 60, 120 degrees
    hexa = np.ones(x.shape, bool)
    for ang in (0, 60, 120):
        a = math.radians(ang)
        hexa &= np.abs(x * math.cos(a) + y * math.sin(a)) < 2
    d = np.stack([x - 1, y - 1, z - 1])                          # RCC 1 1 1 | 2 2 2 | R=1
    u = np.array([1, 1, 1]) / math.sqrt(3)
    ax = (d * u[:, None]).sum(axis=0)
    tilted_cyl = (ax > 0) & (ax < 2 * math.sqrt(3)) & (np.sqrt(np.maximum((d * d).sum(axis=0) - ax * ax, 0)) < 1)
    al, be = (x + y) / 2, (-x + y) / 2                            # BOX 0 | (1,1,0) (-1,1,0) (0,0,2)
    s1 = ((x - 1) + (y - 1)) / math.sqrt(2)                       # along a1 = (2,2,0) from (1,1,0)
    s2 = (-(x - 1) + (y - 1)) / math.sqrt(2)                      # along a2 = (-1,1,0)
    rot_box = (al > 0) & (al < 1) & (be > 0) & (be < 1) & (z > 0) & (z < 2)
    truth = {
        101: c101,
        102: ((x < 1) | (x > 4)) & (y > -2) & (y < 2),
        103: ~c101,
        104: (rho > 1) & ((x - 5) ** 2 + (y - 5) ** 2 + (z - 5) ** 2 < 4),
        105: (x * x + y * y - z * z < 0) & (x * x + y * y + z * z < 4),
        106: (0.25 * x * x + y * y / 9 + z * z < 1) & (x + y < 3),
        107: z ** 2 + ((rho - 4) / 0.5) ** 2 < 1,
        110: (x > 0) & (x < 2) & (y > 0) & (y < 3) & (z > 0) & (z < 4),
        111: (z > 0) & (z < 5) & (rho < 2 - z / 5),
        112: hexa & (z > 0) & (z < 4),
        113: ((x / 3) ** 2 + (y / 1.5) ** 2 < 1) & (z > 0) & (z < 5),
        114: (x - 10) ** 2 + y * y + z * z < 1,
        117: (x < 1) & (x > -1),                 # -30.1 -30.2 : facets 1 (+x) and 2 (-x)
        118: x < -1,                             # +30.2 : outside the -x face
        119: z > 3,                              # +30.5 : outside the +z face
        120: y > -2,                             # *TR1: x' axis = (cos90, cos180, cos90) = -y, so x' < 2 is y > -2
        121: (x - 5) ** 2 + y * y + z * z < 1,   # TR2: pure translation
        122: (x + 5) ** 2 + y * y + z * z < 1,   # TR3 with M = -1
        130: c101, 131: c101,                    # LIKE copies the geometry
        150: (x - 1) ** 2 + (y - 2) ** 2 + (z - 3) ** 2 < 4,          # SQ with centre
        151: (x - 1) ** 2 + y * y + z * z < 1,                        # SQ with linear term (the 2D factor)
        152: (x - y) ** 2 < 1,                                        # GQ xy term
        153: (y + z) ** 2 < 4,                                        # GQ yz term
        154: (x + z) ** 2 < 4,                                        # GQ zx term
        155: x + 2 * y + 3 * z - 6 > 0,                               # GQ linear terms, positive sense
        156: ((y - 2) ** 2 + (z - 3) ** 2 - 0.5 * (x - 1) ** 2 < 0)
             & ((x - 1) ** 2 + (y - 2) ** 2 + (z - 3) ** 2 < 25),     # K/X
        157: (np.sqrt(y * y + z * z) < x) & (x * x + y * y + z * z < 4),  # KX one sheet (+1): x > 0 nappe
        160: (x - 2) ** 2 + (z - 3) ** 2 < 2.25,                      # C/Y
        161: y * y + z * z < 4,                                       # CX
        162: x * x + z * z < 1,                                       # CY
        163: (x - 3) ** 2 + y * y + z * z < 4,                        # SX
        164: x * x + y * y + (z + 3) ** 2 < 4,                        # SZ
        166: x * x + ((np.sqrt(y * y + z * z) - 4) / 0.5) ** 2 < 1,   # TX
        167: ((y - 2) / 0.8) ** 2
             + ((np.sqrt((x - 1) ** 2 + (z - 3) ** 2) - 3) / 0.4) ** 2 < 1,   # TY off-origin
        168: tilted_cyl,                                              # RCC along (1,1,1)
        169: rot_box,                                                 # BOX turned 45 deg
        170: ((x / 3) ** 2 + (y / 1.5) ** 2 < 1) & (z > 0) & (z < 5),     # REC, 10-value form
        171: hexa & (z > 0) & (z < 4),                                # RHP, 15-value form
        172: z > 1,                                                   # PZ, '+80'
        # RCC 0 0 -1 | h = (0,0,3) | R 1.5: .1 cylinder, .2 plane at end of h (z=2), .3 at start (z=-1)
        180: x * x + y * y < 2.25, 181: z < 2, 182: z > -1, 183: z > 2,
        # BOX corner (1,1,0), a1 = (2,2,0), a2 = (-1,1,0), a3 = (0,0,3): .1/.2 end/start of a1, ...
        184: s1 < 2 * math.sqrt(2), 185: s1 > 0, 186: s2 < 0, 187: z < 3,
        188: (s1 > 0) & (s1 < 2 * math.sqrt(2)) & (s2 > 0) & (s2 < math.sqrt(2)) & (z > 0) & (z < 3),
    }
    for cid, t in truth.items():
        got = region(ev, m, cid)
        assert t.sum() > 30, f"cell {cid} test is vacuous ({t.sum()} points)"
        assert (got == t).all(), f"cell {cid}: {np.count_nonzero(got != t)} mismatches"
    assert m.cells[130].mat == 7 and m.cells[130].density == -3.3
    assert m.cells[131].mat == 7 and m.cells[131].dead


def test_unsupported_things_are_reported_not_drawn():
    m = mp.MCNPModel.from_string(DECK2)
    sd = mp.slice_cells(m, "xy", 0.0, bounds=(-6, 6, -6, 6), resolution=60)
    for cid in (140, 141, 142, 143):
        assert cid in sd.skipped, f"cell {cid} should have been skipped"
    assert "facet" in sd.skipped[140] and "not defined" in sd.skipped[141]
    assert 101 not in sd.skipped


def test_surface_transform_rotation_about_z():
    # MCNP TR entries are xx' yx' zx' xy' yy' zy' xz' yz' zz': the first three are the
    # cosines between the auxiliary x' axis and main x, y, z, i.e. x' in main coordinates.
    # Here x' = (cos 90, cos 180, cos 90) = (0, -1, 0), so "PX 2" (x' = 2) is the plane y = -2
    # and its negative side x' < 2 is y > -2.
    deck = ("t\n1 0 -1 imp:n=1\n\n1 1 PX 2\n\n*TR1 0 0 0 90 180 90 0 90 90 90 90 0\n")
    m = mp.MCNPModel.from_string(deck)
    X, Y, Z = pts(20000, -5, 5)
    got = region(evaluator(m, X, Y, Z), m, 1)
    assert (got == (Y > -2)).all()


def test_surface_transform_general_rotation_and_origin():
    """Non-symmetric rotation (30 deg about z) plus an offset origin, both M = 1 and M = -1.
    Truth straight from the definition: x' = (cos 30, cos 60, cos 90) in main coordinates,
    and with M = 1 the auxiliary origin sits at O, so x'(p) = x'_axis . (p - O)."""
    xa = np.array([math.cos(math.radians(30)), math.cos(math.radians(60)), 0.0])
    O = np.array([1.0, 2.0, 0.5])
    deck = ("t\n1 0 -1 imp:n=1\n2 0 -2 imp:n=1\n3 0 -3 imp:n=1\n\n"
            "1 1 PX 2\n2 2 PX 2\n3 3 PX 2\n\n"
            "*TR1 1 2 0.5 30 60 90 120 30 90 90 90 0\n"
            "*TR2 1 2 0.5 30 60 90 120 30 90 90 90 0 -1\n"
            "*TR3 1 2 0.5 30 60 90 120 30 90\n")          # two-vector form, z' = x' cross y'
    m = mp.MCNPModel.from_string(deck)
    X, Y, Z = pts(50000, -6, 6)
    P = np.stack([X, Y, Z])
    ev = evaluator(m, X, Y, Z)
    assert (region(ev, m, 1) == (xa @ (P - O[:, None]) < 2)).all()
    # M = -1: O is the main origin in auxiliary coordinates, so x'(p) = x'_axis . p + O_x
    assert (region(ev, m, 2) == (xa @ P + O[0] < 2)).all()
    assert (region(ev, m, 3) == region(ev, m, 1)).all()


def test_tr_without_definition_marks_surface():
    m = mp.MCNPModel.from_string("t\n1 0 -1 imp:n=1\n\n1 7 PX 2\n\n")
    assert m.surfaces[1].error and "TR7" in m.surfaces[1].error


# --------------------------------------------------------------------------
# bounds, colours, colour scale
# --------------------------------------------------------------------------
def test_guess_bounds_ignores_zero_importance_world():
    m = mp.MCNPModel.from_string(DECK1)
    lo_hi = m.guess_bounds()
    assert np.allclose(lo_hi, (-11, 11) * 3), lo_hi
    deck = ("t\n1 0 -1 imp:n=1\n2 0 1 -2 imp:n=1\n3 0 2 -3 imp:n=0\n4 0 3 imp:n=0\n\n"
            "1 so 5\n2 so 7\n3 so 1e6\n\n")
    m = mp.MCNPModel.from_string(deck)
    assert np.allclose(m.guess_bounds()[:2], (-7.7, 7.7))            # dead cells' 1e6 sphere ignored
    assert m.guess_bounds(live_only=False)[1] > 1e6                    # ...and it is what live_only excludes


def test_guess_bounds_unbounded_geometry_raises_clearly():
    m = mp.MCNPModel.from_string("t\n1 0 -1 imp:n=1\n\n1 p 1 1 1 3\n\n")
    try:
        m.guess_bounds()
    except ValueError as e:
        assert "bounds=" in str(e)
    else:
        raise AssertionError("expected ValueError")


def test_colors_follow_the_model_not_the_view():
    m = mp.MCNPModel.from_string(DECK1)
    cm = mp._ColorMap(m, "material", None, "light")
    pal = mp._CAT["light"]
    assert cm.info(1)[2] == pal[0] and cm.info(2)[2] == pal[1]       # cell 1 mat 1, cell 2 mat 2
    assert cm.info(5)[2] == mp._THEME["light"]["void"]
    assert cm.info(mp.OVERLAP)[2] == mp._THEME["light"]["overlap"]
    assert cm.info(2)[1] == "mat 2" and cm.info(5)[1] == "void"
    deck = "t\n" + "".join(f"{i} {i} -1 -{i} imp:n=1\n" for i in range(1, 11)) + "\n" \
           + "".join(f"{i} so {i}\n" for i in range(1, 11)) + "\n"
    cm = mp._ColorMap(mp.MCNPModel.from_string(deck), "material", None, "light")
    assert cm.info(8)[2] == pal[7] and cm.info(9)[2] == mp._THEME["light"]["other"]
    cm = mp._ColorMap(m, "material", {2: "#123456"}, "light")
    assert cm.info(2)[2] == "#123456"


def test_banded_colorscale_maps_each_id_to_its_colour():
    ids = np.array([-2.0, -1.0, 3.0, 4.0, 10.0, 11.0, 5000.0])
    cols = [f"c{i}" for i in range(len(ids))]
    scale, zmin, zmax = mp._banded_colorscale(ids, cols)
    stops = [s[0] for s in scale]
    assert stops[0] == 0.0 and stops[-1] == 1.0 and stops == sorted(stops)
    for v, c in zip(ids, cols):
        pos = (v - zmin) / (zmax - zmin)
        hit = [col for (lo, col), (hi, col2) in zip(scale[0::2], scale[1::2]) if lo <= pos <= hi]
        assert hit == [c], (v, hit)


# --------------------------------------------------------------------------
# 2-D slices
# --------------------------------------------------------------------------
def _area(sd, mask):
    du = sd.u[1] - sd.u[0]
    dv = sd.v[1] - sd.v[0]
    return float(np.count_nonzero(mask)) * du * dv


def test_slice_areas_xy_and_xz():
    m = mp.MCNPModel.from_string(DECK1)
    sd = mp.slice_cells(m, "xy", 0.0, bounds=(-12, 12, -12, 12), resolution=900)
    assert sd.overlap_fraction == 0 and sd.gap_fraction == 0
    for cid, area in {1: math.pi * 9, 2: math.pi * 27, 3: 400 - math.pi * 36, 5: 576 - 400}.items():
        got = _area(sd, sd.cell_id == cid)
        assert abs(got - area) / area < 0.01, (cid, got, area)
    assert not (sd.cell_id == 4).any()                 # the cylinder is inside the sphere at z = 0
    # xz at y = 0: cylinder part of cell 4 is |x| < 1.5, sqrt(36 - x^2) < |z| < 10
    sd = mp.slice_cells(m, "xz", 0.0, bounds=(-12, 12, -12, 12), resolution=900)
    xs = np.linspace(-1.5, 1.5, 200001)
    integrate = getattr(np, "trapezoid", None) or np.trapz        # numpy >= 2 / < 2
    expect = 2 * integrate(10 - np.sqrt(36 - xs ** 2), xs)
    got = _area(sd, sd.cell_id == 4)
    assert abs(got - expect) / expect < 0.02, (got, expect)
    assert sd.labels == ("x", "z") and sd.normal_name == "y"


def test_slice_orientation_is_not_mirrored():
    deck = ("t\n1 0 -1 imp:n=1\n2 0 1 imp:n=1\n\n1 RPP 1 3 4 5 6 7\n\n")
    m = mp.MCNPModel.from_string(deck)
    sd = mp.slice_cells(m, "xz", 4.5, bounds=(0, 4, 5, 8), resolution=(41, 31))   # y = 4.5 is inside 4..5
    j, i = np.nonzero(sd.cell_id == 1)
    assert sd.u[i].min() >= 1 - 0.11 and sd.u[i].max() <= 3 + 0.11     # x range 1..3
    assert sd.v[j].min() >= 6 - 0.11 and sd.v[j].max() <= 7 + 0.11     # z range 6..7
    # 'yz' puts y horizontal, z vertical; a slice outside the body sees none of it
    sd = mp.slice_cells(m, "yz", 5.0, bounds=(0, 8, 0, 8), resolution=(41, 41))
    assert not (sd.cell_id == 1).any()


def test_custom_plane_matches_named_plane():
    m = mp.MCNPModel.from_string(DECK1)
    a = mp.slice_cells(m, "xy", 2.0, bounds=(-12, 12, -12, 12), resolution=200)
    b = mp.slice_cells(m, ((1, 0, 0), (0, 1, 0)), bounds=(-12, 12, -12, 12),
                       resolution=200, origin=(0, 0, 2.0))
    assert (a.cell_id == b.cell_id).all()
    c = mp.slice_cells(m, ((1, 1, 0), (0, 0, 1)), bounds=(-12, 12, -12, 12), resolution=100)
    assert c.labels == ("u", "v") and (c.cell_id == 1).any()


def test_overlap_and_gap_detection():
    m = mp.MCNPModel.from_string(DECK3)
    sd = mp.slice_cells(m, "xy", 0.0, bounds=(-20, 20, -20, 20), resolution=1000)
    r, d = 4.0, 5.0
    lens = 2 * r * r * math.acos(d / (2 * r)) - (d / 2) * math.sqrt(4 * r * r - d * d)
    got_ov = _area(sd, sd.cell_id == mp.OVERLAP)
    got_gap = _area(sd, sd.cell_id == mp.GAP)
    assert abs(got_ov - lens) / lens < 0.02, (got_ov, lens)
    assert abs(got_gap - math.pi * 4) / (math.pi * 4) < 0.02, (got_gap, math.pi * 4)
    assert (1, 2) in sd.overlaps and len(sd.overlaps) == 1
    assert "cells 1 and 2 overlap" in sd.report()


def test_universe_cells_are_not_drawn():
    deck = ("t\n1 0 -1 u=1 imp:n=1\n2 0 -1 imp:n=1\n\n1 so 3\n\n")
    m = mp.MCNPModel.from_string(deck)
    assert m.cells[1].universe == 1 and any("universe" in w for w in m.warnings)
    sd = mp.slice_cells(m, "xy", 0, bounds=(-4, 4, -4, 4), resolution=50)
    assert not (sd.cell_id == 1).any() and (sd.cell_id == 2).any() and sd.overlap_fraction == 0


# --------------------------------------------------------------------------
# 3-D meshes
# --------------------------------------------------------------------------
def mesh_volume(verts, faces):
    v0, v1, v2 = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
    return abs(float(np.einsum("ij,ij->i", v0, np.cross(v1, v2)).sum())) / 6.0


def test_field_sign_agrees_with_boolean_regions():
    m = mp.MCNPModel.from_string(DECK2)
    # offset grid so no sample lies exactly on a boundary plane
    xs = np.linspace(-9.0123, 12.0371, 46)
    ys = np.linspace(-8.0457, 11.0211, 44)
    zs = np.linspace(-6.0319, 9.0173, 42)
    X, Y, Z = xs[:, None, None], ys[None, :, None], zs[None, None, :]
    sp = (xs[1] - xs[0], ys[1] - ys[0], zs[1] - zs[0])
    fe = mp.PointEval(m, X, Y, Z, "field", spacing=sp, limit=100.0)
    be = mp.PointEval(m, X, Y, Z, "bool")
    n = 0
    for cid in (101, 102, 103, 104, 105, 106, 107, 110, 111, 112, 113, 114, 117, 120, 121):
        f = np.asarray(fe.cell_region(m.cells[cid]))
        b = np.asarray(be.cell_region(m.cells[cid]))
        assert ((f < 0) == b).all(), f"cell {cid}"
        n += int(b.any())
    assert n >= 12


def test_mesh_volumes_match_analytic():
    if not HAVE_SKIMAGE:
        raise Skip("scikit-image not installed")
    m = mp.MCNPModel.from_string(DECK1)
    box = (-8, 8) * 3
    v, f = mp.cell_mesh(m, 1, box, 100)
    assert abs(mesh_volume(v, f) - 4 / 3 * math.pi * 27) / (4 / 3 * math.pi * 27) < 0.01
    assert np.allclose(v.min(axis=0), -3, atol=0.1) and np.allclose(v.max(axis=0), 3, atol=0.1)
    v, f = mp.cell_mesh(m, 2, box, 100)          # shell: two surfaces, opposite orientation
    shell = 4 / 3 * math.pi * (216 - 27)
    assert abs(mesh_volume(v, f) - shell) / shell < 0.01
    # window clips cell 3 (box minus sphere minus cylinder): closed at the window edge
    win = (-10, 10, -10, 10, -10, 10)
    v, f = mp.cell_mesh(m, 3, win, 140)
    cyl_in_sphere = 4 * math.pi / 3 * (216 - (36 - 2.25) ** 1.5)
    expect = 8000 - 4 / 3 * math.pi * 216 - (math.pi * 2.25 * 20 - cyl_in_sphere)
    assert abs(mesh_volume(v, f) - expect) / expect < 0.015, (mesh_volume(v, f), expect)
    assert mp.cell_mesh(m, 1, (20, 30, 20, 30, 20, 30), 20) is None   # window misses the cell


def test_field_normalisation_improves_curved_surface_accuracy():
    if not HAVE_SKIMAGE:
        raise Skip("scikit-image not installed")

    def err(model, cid, bounds, exact, raw):         # raw: same field without the |grad| scaling
        v, f = mp.cell_mesh(model, cid, bounds, 30, normalize=not raw)
        return abs(mesh_volume(v, f) - exact) / exact

    m1, m4 = mp.MCNPModel.from_string(DECK1), mp.MCNPModel.from_string(DECK4)
    sph, cyl = 4 / 3 * math.pi * 27, math.pi * 4 * 10
    assert err(m1, 1, (-8, 8) * 3, sph, False) < 0.8 * err(m1, 1, (-8, 8) * 3, sph, True)
    assert err(m4, 1, (-5, 5) * 3, cyl, False) < 0.5 * err(m4, 1, (-5, 5) * 3, cyl, True)


def test_mesh_closed_at_window_edge_and_cutaway():
    if not HAVE_SKIMAGE:
        raise Skip("scikit-image not installed")
    m = mp.MCNPModel.from_string(DECK4)           # infinite cylinder, r = 2
    v, f = mp.cell_mesh(m, 1, (-5, 5) * 3, 100)
    expect = math.pi * 4 * 10
    assert abs(mesh_volume(v, f) - expect) / expect < 0.015
    assert np.isclose(v[:, 2].min(), -5, atol=0.1) and np.isclose(v[:, 2].max(), 5, atol=0.1)
    m1 = mp.MCNPModel.from_string(DECK1)
    v, f = mp.cell_mesh(m1, 1, (-8, 8) * 3, 100, clip=("y", 0.0))
    half = 0.5 * 4 / 3 * math.pi * 27
    assert abs(mesh_volume(v, f) - half) / half < 0.015
    assert v[:, 1].max() <= 0.1
    v, f = mp.cell_mesh(m1, 1, (-8, 8) * 3, 100, clip=("y", 0.0, "above"))
    assert v[:, 1].min() >= -0.1


def test_cutaway_caps_have_the_right_shape():
    """Cut faces are the exact cross-sections: disc, annulus, and a square with a hole."""
    if not HAVE_SKIMAGE:
        raise Skip("scikit-image not installed")
    m = mp.MCNPModel.from_string(DECK1)
    expect = {1: (0.0, 3.0), 2: (3.0, 6.0), 3: (6.0, 14.2), 4: (6.0, 10.0)}   # radius range in (x, z)
    for cid, (rmin, rmax) in expect.items():
        v, f = mp.cell_mesh(m, cid, (-10, 10) * 3, 90, clip=("y", 0.0))
        tri = v[f]
        cap = np.all(np.abs(tri[:, :, 1]) < 1e-4, axis=1)          # triangles lying in y = 0
        assert cap.sum() > 100, cid
        c = tri[cap].mean(axis=1)
        r = np.hypot(c[:, 0], c[:, 2])
        assert r.min() >= rmin - 0.1 and r.max() <= rmax + 0.1, (cid, r.min(), r.max())
        if cid in (2, 3):                                            # the hole / inner radius is empty
            assert not (r < rmin - 0.3).any()


def test_macrobody_and_torus_mesh_volumes():
    if not HAVE_SKIMAGE:
        raise Skip("scikit-image not installed")
    m = mp.MCNPModel.from_string(DECK2)
    pi = math.pi
    cases = {   # cell: (window, exact volume)
        110: ((-1, 3, -1, 4, -1, 5), 2 * 3 * 4),                                 # BOX
        111: ((-3, 3, -3, 3, -1, 6), pi * 5 / 3 * (4 + 2 + 1)),                  # TRC frustum
        112: ((-3, 3, -3, 3, -1, 5), 2 * math.sqrt(3) * 2 ** 2 * 4),             # RHP, apothem 2
        113: ((-4, 4, -3, 3, -1, 6), pi * 3 * 1.5 * 5),                          # REC
        107: ((-6, 6, -6, 6, -2, 2), 2 * pi * 4 * pi * 1 * 0.5),                 # TZ (Pappus)
        166: ((-2, 2, -5, 5, -5, 5), 2 * pi * 4 * pi * 1 * 0.5),                 # TX
        168: ((-0.5, 4.5) * 3, pi * 1 * 2 * math.sqrt(3)),                       # tilted RCC
        169: ((-2, 2, -1, 3, -1, 3), 2 * 2),                                     # BOX turned 45 degrees
        150: ((-2, 4, -1, 5, 0, 6), 4 / 3 * pi * 8),                             # SQ sphere at (1,2,3)
        114: ((8.5, 11.5, -1.5, 1.5, -1.5, 1.5), 4 / 3 * pi),                    # SPH
    }
    for cid, (win, exact) in cases.items():
        v, f = mp.cell_mesh(m, cid, win, 90)
        got = mesh_volume(v, f)
        assert abs(got - exact) / exact < 0.02, f"cell {cid}: mesh {got:.3f} vs exact {exact:.3f}"


def test_unsupported_cell_mesh_raises_valueerror():
    if not HAVE_SKIMAGE:
        raise Skip("scikit-image not installed")
    m = mp.MCNPModel.from_string(DECK2)
    try:
        mp.cell_mesh(m, 140, (-5, 5) * 3, 20)
    except ValueError as e:
        assert "facet" in str(e)
    else:
        raise AssertionError("expected ValueError")


# --------------------------------------------------------------------------
# command line / summary
# --------------------------------------------------------------------------
def test_summary_and_cli_summary():
    m = mp.MCNPModel.from_string(DECK2)
    s = m.summary()
    assert "cells" in s and "warnings" in s and "ELL" in s
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "deck.i")
        with open(p, "w") as fh:
            fh.write(DECK1)
        assert mp.main([p, "--summary"]) == 0


# --------------------------------------------------------------------------
# repeated structures: universes, FILL, lattices, TRCL
# (truth: floor division for square lattices, nearest hex centre for LAT=2,
#  transformations applied by hand from the TR-card definition)
# --------------------------------------------------------------------------
DECK_LAT = """Square pin lattice
1  1 -10   -1           u=1 imp:n=1        $ fuel, r = 0.5
2  2 -1     1           u=1 imp:n=1        $ water
3  3 -6    -2           u=3 imp:n=1        $ thick rod, r = 0.8
4  2 -1     2           u=3 imp:n=1
10 4 -2.7  -11 12 -13 14 lat=1 u=2 imp:n=1
           fill=-1:1 -1:1 0:0  1 3 1
                               1 2 1 (5)
                               3 2R
100 0  -20 fill=2 imp:n=1
101 0   20        imp:n=0

1  cz 0.5
2  cz 0.8
11 px 1
12 px -1
13 py 1
14 py -1
20 rpp -3 3 -3 3 -2 2

tr5 0.4 0 0
m1 92235 1
m2 1001 2 8016 1
m3 26000 1
m4 13027 1
"""
LAT_TABLE = {(-1, -1): (1, 0.0), (0, -1): (3, 0.0), (1, -1): (1, 0.0),
             (-1, 0): (1, 0.0), (0, 0): (2, 0.0), (1, 0): (1, 0.4),
             (-1, 1): (3, 0.0), (0, 1): (3, 0.0), (1, 1): (3, 0.0)}


def lat_truth(X, Y, Z, half=3.0):
    out = np.full(X.shape, 101)
    inside = (np.abs(X) < half) & (np.abs(Y) < half) & (np.abs(Z) < 2)
    i = np.floor((X + 1) / 2).astype(int)
    j = np.floor((Y + 1) / 2).astype(int)
    lx, ly = X - 2 * i, Y - 2 * j
    for (a, b), (u, shift) in LAT_TABLE.items():
        sel = inside & (i == a) & (j == b)
        r = np.hypot(lx - shift, ly)
        if u == 1:
            out[sel] = np.where(r[sel] < 0.5, 1, 2)
        elif u == 3:
            out[sel] = np.where(r[sel] < 0.8, 3, 4)
        else:
            out[sel] = 10
    return out


def cell_inside(model, cid, P):
    ev = mp.PointEval(model, P[:, 0], P[:, 1], P[:, 2], "bool")
    return np.asarray(ev.cell_region(model.cells[cid])).ravel()


def classify(model, X, Y, Z):
    return mp.Classifier(model).run(X, Y, Z)[0]


def hex_deck(order=(1, 2, 3, 4, 5, 6), rmax=2.75):
    """LAT=2, pitch 2 (flat-to-flat), side planes listed in ``order`` (MCNP order is 1..6)."""
    c, s = 0.5, math.sqrt(3) / 2
    planes = {1: "px 1", 2: "px -1", 3: f"p {c} {s} 0 1", 4: f"p {c} {s} 0 -1",
              5: f"p {-c} {s} 0 1", 6: f"p {-c} {s} 0 -1"}
    geom = " ".join(("-" if k % 2 else "") + str(10 + k) for k in order)
    fill = " ".join(str(hex_univ(i, j)) for j in range(-2, 3) for i in range(-2, 3))
    return (f"hex lattice\n"
            f"1 1 -10 -1 u=1 imp:n=1\n2 2 -1 1 u=1 imp:n=1\n"
            f"3 3 -6 -2 u=3 imp:n=1\n4 2 -1 2 u=3 imp:n=1\n"
            f"10 4 -2.7 {geom} lat=2 u=2 imp:n=1 fill=-2:2 -2:2 0:0 {fill}\n"
            f"100 0 -20 fill=2 imp:n=1\n101 0 20 imp:n=0\n\n"
            f"1 cz 0.5\n2 cz 0.6\n"
            + "".join(f"{10 + k} {planes[k]}\n" for k in range(1, 7))
            + f"20 rcc 0 0 -1 0 0 2 {rmax}\n\nm1 92235 1\nm2 1001 2 8016 1\nm3 26000 1\nm4 13027 1\n")


def hex_univ(i, j):
    return 2 if (i, j) == (0, 0) else (1 if (i + j) % 2 == 0 else 3)


def hex_truth(X, Y, Z, rmax=2.75):
    a, b = np.array([2.0, 0.0]), np.array([1.0, math.sqrt(3)])
    idx = [(i, j) for i in range(-4, 5) for j in range(-4, 5)]
    centres = np.array([i * a + j * b for i, j in idx])
    d2 = (X[:, None] - centres[:, 0]) ** 2 + (Y[:, None] - centres[:, 1]) ** 2
    near = np.argmin(d2, axis=1)                         # Voronoi cell = the hexagon
    out = np.full(X.shape, 101)
    inside = (X ** 2 + Y ** 2 < rmax ** 2) & (np.abs(Z) < 1)
    for n, (i, j) in enumerate(idx):
        sel = inside & (near == n)
        if not sel.any():
            continue
        r = np.hypot(X - centres[n, 0], Y - centres[n, 1])
        u = hex_univ(i, j)
        out[sel] = 10 if u == 2 else np.where(r[sel] < (0.5 if u == 1 else 0.6),
                                              1 if u == 1 else 3, 2 if u == 1 else 4)
    return out


DECK_NEST = """Nested universes, TRCL and FILL transformations
1  1 -10  -1                 u=1 imp:n=1          $ pin r = 0.3
2  2 -1    1                 u=1 imp:n=1
10 4 -2.7 -11 12 -13 14 lat=1 u=2 imp:n=1 fill=0:1 0:1 0:0  1 1 1 2
100 0  -20 fill=2                        imp:n=1
101 like 100 but trcl=(10 0 0)
102 like 100 but *trcl=(0 20 0  90 0 90  180 90 90  90 90 0)
103 0  -21 *fill=2 (30 0 0  90 0 90  180 90 90  90 90 0)  imp:n=1
110 3 -7  -50                            imp:n=1
111 like 110 but trcl=(0 2 0)
120 0  #100 #101 #102 #103 #110 #111     imp:n=0

1  cz 0.3
11 px 0.5
12 px -0.5
13 py 0.5
14 py -0.5
20 rpp -0.5 1.5 -0.5 1.5 -1 1
21 rpp 28.5 30.5 -0.5 1.5 -1 1
50 s 40 0 0 0.5

m1 92235 1
m2 1001 2 8016 1
m3 26000 1
m4 13027 1
"""


def nest_truth(X, Y, Z):
    out = np.full(X.shape, 120)

    def fill_lattice(qx, qy, sel):
        i, j = np.floor(qx + 0.5), np.floor(qy + 0.5)
        pin = np.hypot(qx - i, qy - j) < 0.3
        res = np.where((i == 1) & (j == 1), 10, np.where(pin, 1, 2))
        out[sel] = res[sel]

    def box(qx, qy, qz):
        return (qx > -0.5) & (qx < 1.5) & (qy > -0.5) & (qy < 1.5) & (np.abs(qz) < 1)

    for qx, qy in ((X, Y), (X - 10, Y), (Y - 20, -X)):  # 100, 101 (moved), 102 (rotated + moved)
        fill_lattice(qx, qy, box(qx, qy, Z))
    # 103: container fixed in main coordinates, universe rotated into it: u = (y, 30 - x)
    sel = (X > 28.5) & (X < 30.5) & (Y > -0.5) & (Y < 1.5) & (np.abs(Z) < 1)
    fill_lattice(Y, 30 - X, sel)
    out[(X - 40) ** 2 + Y ** 2 + Z ** 2 < 0.25] = 110
    out[(X - 40) ** 2 + (Y - 2) ** 2 + Z ** 2 < 0.25] = 111
    return out


def boxes(n, *centres, half=1.6):
    pts = [np.stack([RNG.uniform(c - half, c + half, n) for c in cen]) for cen in centres]
    P = np.concatenate(pts, axis=1)
    return P[0], P[1], P[2]


def test_square_lattice_matches_truth():
    m = mp.MCNPModel.from_string(DECK_LAT)
    assert m.cells[10].lattice is not None and not m.cells[10].error
    assert m.cells[10].fill_spec.entries[5][1] is not None              # (5) attached to entry 6
    X, Y, Z = pts(200_000, -3.5, 3.5)
    got, want = classify(m, X, Y, Z), lat_truth(X, Y, Z)
    for cid in (1, 2, 3, 4, 10, 101):
        assert (want == cid).sum() > 200, cid
    assert (got == want).all(), f"{np.count_nonzero(got != want)} mismatches"


def test_lattice_elements_outside_fill_array_are_reported():
    m = mp.MCNPModel.from_string(DECK_LAT.replace("20 rpp -3 3 -3 3 -2 2", "20 rpp -5 5 -5 5 -2 2"))
    sd = mp.slice_cells(m, "xy", 0.0, (-5.5, 5.5, -5.5, 5.5), 220)
    assert sd.lattice_misses.get(10, 0) > 0 and "outside its FILL array" in sd.report()
    X = np.array([4.0, 0.2]); Y = np.array([0.0, 0.3]); Z = np.zeros(2)
    assert list(classify(m, X, Y, Z)) == [mp.GAP, 10]
    assert "outside the FILL array" in str(m.locate(4.0, 0.0, 0.0))


def test_hex_lattice_matches_truth():
    m = mp.MCNPModel.from_string(hex_deck())
    assert not m.cells[10].error, m.cells[10].error
    X, Y, Z = pts(200_000, -3.2, 3.2)
    got, want = classify(m, X, Y, Z), hex_truth(X, Y, Z)
    for cid in (1, 2, 3, 4, 10):
        assert (want == cid).sum() > 200, cid
    assert (got == want).all(), f"{np.count_nonzero(got != want)} mismatches"


def test_hex_lattice_in_wrong_surface_order_is_an_error():
    for order in ((1, 2, 3, 4, 6, 5), (1, 2, 5, 6, 3, 4)):
        m = mp.MCNPModel.from_string(hex_deck(order))
        assert m.cells[10].error and "5th surface" in m.cells[10].error, (order, m.cells[10].error)
        sd = mp.slice_cells(m, "xy", 0.0, (-3, 3, -3, 3), 60)
        assert 10 in sd.skipped


def test_nested_universes_trcl_and_fill_transforms():
    m = mp.MCNPModel.from_string(DECK_NEST)
    assert not any(c.error for c in m.cells.values()), [c.error for c in m.cells.values()]
    X, Y, Z = boxes(60_000, (0.5, 0.5, 0), (10.5, 0.5, 0), (-0.5, 20.5, 0), (29.5, 0.5, 0),
                    (40, 1, 0))
    got, want = classify(m, X, Y, Z), nest_truth(X, Y, Z)
    for cid in (1, 2, 10, 110, 111, 120):
        assert (want == cid).sum() > 100, cid
    assert (got == want).all(), f"{np.count_nonzero(got != want)} mismatches"
    loc = m.locate(-1.0, 20.0, 0.0)                        # rotated copy, element [0,1,0], pin centre
    assert loc.cell == 1 and loc.path[0] == (102, None) and loc.path[1] == (10, (0, 1, 0)), loc


def test_universe_data_cards():
    deck = ("data cards\n1 1 -10 -1 imp:n=1\n2 2 -1 1 imp:n=1\n100 0 -20 imp:n=1\n101 0 20 imp:n=0\n\n"
            "1 cz 0.3\n20 rpp -1 1 -1 1 -1 1\n\nU 1 1 2J\nFILL 2J 1 (7) J\ntr7 0.25 0 0\n"
            "m1 92235 1\nm2 1001 2 8016 1\n")
    m = mp.MCNPModel.from_string(deck)
    assert [c.universe for c in m.cells.values()] == [1, 1, 0, 0] and m.cells[100].fill == 1
    X, Y, Z = pts(50_000, -1.5, 1.5)
    inside = (np.abs(X) < 1) & (np.abs(Y) < 1) & (np.abs(Z) < 1)
    want = np.where(inside, np.where(np.hypot(X - 0.25, Y) < 0.3, 1, 2), 101)
    assert (classify(m, X, Y, Z) == want).all()


def test_overlaps_and_gaps_inside_a_universe():
    deck = ("u overlap\n1 1 -1 -1 u=1 imp:n=1\n2 2 -1 -2 u=1 imp:n=1\n3 0 2 -3 u=1 imp:n=1\n"
            "100 0 -20 fill=1 imp:n=1\n101 0 20 imp:n=0\n\n"
            "1 cz 0.3\n2 c/z 0.2 0 0.3\n3 cz 0.8\n20 rpp -1 1 -1 1 -1 1\n\nm1 1001 1\nm2 8016 1\n")
    m = mp.MCNPModel.from_string(deck)
    sd = mp.slice_cells(m, "xy", 0.0, (-1.2, 1.2, -1.2, 1.2), 300)
    rep = sd.report()
    assert (1, 2) in sd.overlaps and sd.overlap_universe[(1, 2)] == 1 and "(universe 1)" in rep
    assert sd.gaps.get(1, 0) > 0 and "universe 1:" in rep     # outside r = 0.8 inside the box
    # gap pixels inside the container keep the container on their path (so hiding it hides them)
    gap_inst = sd.instance[sd.cell_id == mp.GAP]
    assert gap_inst.size and all(sd.paths[i][0][0] == 100 for i in gap_inst.tolist())


def test_universe_errors_are_reported():
    base = "e\n1 1 -1 -1 u=1 imp:n=1\n2 2 -1 1 u=1 imp:n=1\n{cells}\n\n1 cz 0.3\n{surfs}\n\nm1 1001 1\nm2 8016 1\n"
    cases = {
        "universe 7": ("100 0 -20 fill=7 imp:n=1", "20 rpp -1 1 -1 1 -1 1"),
        "circular": ("3 0 -20 fill=5 u=4 imp:n=1\n4 0 -20 fill=4 u=5 imp:n=1\n100 0 -20 fill=4 imp:n=1",
                     "20 rpp -1 1 -1 1 -1 1"),
        "3 entries": ("10 0 -11 12 -13 14 lat=1 u=2 fill=0:1 0:1 0:0 1 1 1 imp:n=1",
                      "11 px 1\n12 px -1\n13 py 1\n14 py -1"),
        "whole TRC": ("10 0 -30 lat=2 u=2 fill=1 imp:n=1", "30 trc 0 0 0 0 0 1 1 0.5"),
        "needs a lattice": ("100 0 -20 fill=0:1 0:0 0:0 1 1 imp:n=1", "20 rpp -1 1 -1 1 -1 1"),
        "5th surface": ("10 0 -11 12 -13 14 -15 16 lat=2 u=2 fill=1 imp:n=1",
                      "11 px 1\n12 px -1\n13 py 1\n14 py -1\n15 p 1 1 0 1\n16 p 1 1 0 -1"),
        "whole RCC": ("10 0 -30 lat=1 u=2 fill=1 imp:n=1", "30 rcc 0 0 0 0 0 1 1"),
        "not a plane": ("10 0 -30.1 -30.2 -30.3 -31 lat=1 u=2 fill=1 imp:n=1",
                        "30 rcc 0 0 0 0 0 1 1\n31 px 1"),
        "has no facet 4": ("10 0 -30.4 -11 12 lat=1 u=2 fill=1 imp:n=1",
                           "30 rcc 0 0 0 0 0 1 1\n11 px 1\n12 px -1"),
    }
    for needle, (cells, surfs) in cases.items():
        m = mp.MCNPModel.from_string(base.format(cells=cells, surfs=surfs))
        errs = " | ".join(c.error for c in m.cells.values() if c.error)
        assert needle in errs, (needle, errs)


def test_hiding_a_container_hides_its_contents():
    m = mp.MCNPModel.from_string(DECK_NEST)
    sd = mp.slice_cells(m, "xy", 0.0, (-1, 11.5, -0.6, 1.6), 400)
    hidden = mp._hidden_mask(m, sd, True, [101], None)
    xs = sd.u[None, :].repeat(sd.v.size, 0)
    in101 = (xs > 9.6) & (xs < 11.4) & (sd.cell_id != 120)
    in100 = (xs > -0.4) & (xs < 1.4) & (sd.cell_id != 120)
    assert hidden[in101].all() and not hidden[in100].any()
    only = mp._hidden_mask(m, sd, True, (), [100])
    assert not only[in100].any() and only[in101].all()


def test_3d_lattice_mesh_volumes():
    if not HAVE_SKIMAGE:
        raise Skip("scikit-image not installed")
    m = mp.MCNPModel.from_string(DECK_LAT)
    pi = math.pi
    exact = {1: 4 * pi * 0.25 * 4, 3: 4 * pi * 0.64 * 4, 10: 16.0,
             2: 4 * (4 - pi * 0.25) * 4, 4: 4 * (4 - pi * 0.64) * 4}
    # first grid: points land exactly on element faces; second: offset from them
    for win in ((-3, 3, -3, 3, -2, 2), (-3.013, 3.017, -3.011, 3.019, -2.02, 2.01)):
        grid = mp._make_grid3d(m, win, 121)
        w = mp._FieldWalker(m, grid).run()
        assert set(w.fields) == set(exact), sorted(w.fields)
        for cid, ex in exact.items():
            v, f = mp._mesh_for(grid, w.fields[cid], None)
            got = mesh_volume(v, f)
            assert abs(got - ex) / ex < 0.006, f"cell {cid}: mesh {got:.3f} vs exact {ex:.3f}"


def test_3d_nested_mesh_follows_transforms():
    if not HAVE_SKIMAGE:
        raise Skip("scikit-image not installed")
    m = mp.MCNPModel.from_string(DECK_NEST)
    win = (-1.7, 0.7, 19.3, 21.7, -1.2, 1.2)                # around the rotated copy (cell 102)
    grid = mp._make_grid3d(m, win, 120)
    w = mp._FieldWalker(m, grid, explicit={102}).run()
    assert set(w.fields) == {1, 2, 10}
    v, f = mp._mesh_for(grid, w.fields[1], None)
    exact = 3 * math.pi * 0.09 * 2                          # three pins, element [1,1,0] is lattice material
    assert abs(mesh_volume(v, f) - exact) / exact < 0.02
    lo, hi = v.min(axis=0), v.max(axis=0)                    # pins at (0,20), (0,21), (-1,20)
    assert np.allclose(lo[:2], [-1.3, 19.7], atol=0.06) and np.allclose(hi[:2], [0.3, 21.3], atol=0.06)
    v, f = mp._mesh_for(grid, w.fields[10], None)           # lattice material: unit cube at (-1, 21)
    assert abs(mesh_volume(v, f) - 2.0) / 2.0 < 0.02
    assert np.allclose(v.mean(axis=0)[:2], [-1.0, 21.0], atol=0.05)
    mesh = mp.cell_mesh(m, 102, win, 60)                    # the container itself
    assert abs(mesh_volume(*mesh) - 8.0) / 8.0 < 0.02


def test_3d_hex_lattice_pin_volumes():
    if not HAVE_SKIMAGE:
        raise Skip("scikit-image not installed")
    m = mp.MCNPModel.from_string(hex_deck())
    grid = mp._make_grid3d(m, (-3, 3, -3, 3, -1.1, 1.1), 150)
    w = mp._FieldWalker(m, grid).run()
    # elements whose pin lies wholly inside the r = 2.75 container: ring 0 and ring 1
    a, b = np.array([2.0, 0.0]), np.array([1.0, math.sqrt(3)])
    n1 = n3 = 0
    for i in range(-2, 3):
        for j in range(-2, 3):
            c = i * a + j * b
            u = hex_univ(i, j)
            r = 0.5 if u == 1 else 0.6
            if u == 2:
                continue
            if np.hypot(*c) + r < 2.75:
                n1, n3 = (n1 + 1, n3) if u == 1 else (n1, n3 + 1)
            else:
                assert np.hypot(*c) - r > 2.75                     # no pin partly cut
    assert n1 >= 2 and n3 >= 2, (n1, n3)
    for cid, n, r in ((1, n1, 0.5), (3, n3, 0.6)):
        v, f = mp._mesh_for(grid, w.fields[cid], None)
        exact = n * math.pi * r * r * 2
        assert abs(mesh_volume(v, f) - exact) / exact < 0.02, (cid, mesh_volume(v, f), exact)


def test_hex_lattice_from_a_whole_rhp():
    """LAT=2 element given as one (infinite) RHP: facet order r, -r, s, -s, t, -t is the
    LAT=2 surface order, so it must place elements exactly as the six-plane version."""
    planes = hex_deck()
    body = planes.replace("-11 12 -13 14 -15 16 lat=2", "-30 lat=2").replace(
        "20 rcc", "30 rhp 0 0 -1e6 0 0 2e6 1 0 0\n20 rcc")
    rng = np.random.default_rng(7)
    P = rng.uniform(-3, 3, (4000, 3)) * [1, 1, 0.4]
    a = classify(mp.MCNPModel.from_string(planes), P[:, 0], P[:, 1], P[:, 2])
    b = classify(mp.MCNPModel.from_string(body), P[:, 0], P[:, 1], P[:, 2])
    assert np.array_equal(a, b) and np.array_equal(a, hex_truth(P[:, 0], P[:, 1], P[:, 2]))


def test_trc_rhp_rec_facet_references():
    """Each body equals the intersection of the negative sides of its facets (Table 5.2),
    and a neighbour bounded by facets fits the body exactly."""
    bodies = {"trc": "0 0 0  0 0 2  1 0.5", "rhp": "0 0 0  0 0 2  0.8 0 0",
              "rec": "0 0 0  0 0 2  1 0 0  0 0.5 0", "rcc": "0 0 0  0 0 2  1",
              "box": "0 0 0  1 0 0  0 2 0  0 0 2", "rpp": "0 1 0 2 0 2"}
    nf = {"trc": 3, "rhp": 8, "rec": 3, "rcc": 3, "box": 6, "rpp": 6}
    rng = np.random.default_rng(3)
    P = rng.uniform(-1.5, 2.5, (6000, 3))
    for kind, par in bodies.items():
        facets = " ".join(f"-30.{k}" for k in range(1, nf[kind] + 1))
        top = 2 if kind in ("trc", "rhp", "rec", "rcc") else (6 if kind == "box" else 5)
        deck = (f"facets\n1 0 -30 imp:n=1\n2 0 {facets} imp:n=1\n3 0 30.{top} -40 imp:n=1\n"
                f"9 0 #1 #3 imp:n=0\n\n30 {kind} {par}\n40 so 5\n\n")
        m = mp.MCNPModel.from_string(deck)
        r1 = cell_inside(m, 1, P)
        assert r1.any() and np.array_equal(r1, cell_inside(m, 2, P)), kind
        assert not (r1 & cell_inside(m, 3, P)).any(), kind



def test_like_but_overrides_fill_and_star_keywords():
    deck = ("lb\n1 1 -1 -1 u=1 imp:n=1\n2 2 -1 1 u=1 imp:n=1\n"
            "100 0 -20 *fill=1 (0.2 0 0 0 90 90 90 0 90 90 90 0) imp:n=1\n"
            "101 like 100 but fill=1 trcl=(5 0 0)\n102 0 #100 #101 imp:n=0\n\n"
            "1 cz 0.3\n20 rpp -1 1 -1 1 -1 1\n\nm1 1001 1\nm2 8016 1\n")
    m = mp.MCNPModel.from_string(deck)
    assert m.cells[100].fill_spec.entries[0][1] is not None        # *FILL kept its transform
    assert m.cells[101].fill_spec.entries[0][1] is None            # plain FILL replaced *FILL
    X, Y, Z = boxes(30_000, (0, 0, 0), (5, 0, 0), half=1.2)
    got = classify(m, X, Y, Z)
    in100 = (np.abs(X) < 1) & (np.abs(Y) < 1) & (np.abs(Z) < 1)
    in101 = (np.abs(X - 5) < 1) & (np.abs(Y) < 1) & (np.abs(Z) < 1)
    want = np.full(X.shape, 102)
    want[in100] = np.where(np.hypot(X - 0.2, Y) < 0.3, 1, 2)[in100]
    want[in101] = np.where(np.hypot(X - 5, Y) < 0.3, 1, 2)[in101]
    assert (got == want).all()


def box_lattice_deck():
    """LAT=1 lattice whose element is a BOX turned 30 degrees about z (unit pitch),
    centred on the origin; container is a BOX spanning elements 0..1 in i and j."""
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    a1, a2, a3 = (c, s, 0.0), (-s, c, 0.0), (0.0, 0.0, 10.0)
    corner = tuple(-(a1[k] + a2[k] + a3[k]) / 2 for k in range(3))
    f = lambda v: " ".join(f"{x:.12g}" for x in v)                       # noqa: E731
    return ("rotated BOX lattice\n"
            "1 1 -1 -1 u=1 imp:n=1\n2 2 -1 1 u=1 imp:n=1\n3 3 -1 -99 u=3 imp:n=1\n"
            "10 4 -2 -90 lat=1 u=2 imp:n=1 fill=0:1 0:1 0:0  1 3 1 2\n"
            "100 0 -91 fill=2 imp:n=1\n101 0 91 imp:n=0\n\n"
            f"1 cz 0.3\n90 box {f(corner)}  {f(a1)}  {f(a2)}  {f(a3)}\n"
            f"91 box {f(corner)}  {f([2 * x for x in a1])}  {f([2 * x for x in a2])}  {f(a3)}\n"
            "99 so 100\n\nm1 92235 1\nm2 1001 2 8016 1\nm3 26000 1\nm4 13027 1\n")


def test_box_lattice_rotated():
    m = mp.MCNPModel.from_string(box_lattice_deck())
    assert not any(c.error for c in m.cells.values()), [c.error for c in m.cells.values()]
    X, Y, Z = pts(150_000, -2.5, 2.5)
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    qx, qy = c * X + s * Y, -s * X + c * Y          # coordinates along the BOX edges a1, a2
    inside = (qx > -0.5) & (qx < 1.5) & (qy > -0.5) & (qy < 1.5) & (np.abs(Z) < 5)
    i, j = np.floor(qx + 0.5), np.floor(qy + 0.5)
    pin = np.hypot(qx - i, qy - j) < 0.3
    want = np.where((i == 1) & (j == 0), 3, np.where((i == 1) & (j == 1), 10, np.where(pin, 1, 2)))
    want = np.where(inside, want, 101)
    for cid in (1, 2, 3, 10, 101):
        assert (want == cid).sum() > 200, cid
    got = classify(m, X, Y, Z)
    assert (got == want).all(), f"{np.count_nonzero(got != want)} mismatches"


DECK_CORE = """Lattice of lattices: 2x2 core of 3x3 pin assemblies
1  1 -10  -1      u=1 imp:n=1         $ pin, r = 0.3
2  2 -1    1      u=1 imp:n=1
3  2 -1   -99     u=4 imp:n=1         $ water-only universe
5  3 -7   -99     u=5 imp:n=1         $ steel block universe
10 0  -11 12 -13 14  lat=1 u=2 imp:n=1  fill=-1:1 -1:1 0:0  1 1 1  1 4 1  1 1 1
20 0  -21 22 -23 24  lat=1 u=3 imp:n=1  fill=0:1 0:1 0:0  2 2 2 5
100 0 -30 fill=3  imp:n=1
101 0  30         imp:n=0

1  cz 0.3
11 px 0.5
12 px -0.5
13 py 0.5
14 py -0.5
21 px 1.5
22 px -1.5
23 py 1.5
24 py -1.5
30 rpp -1.5 4.5 -1.5 4.5 -1 1
99 so 1000

m1 92235 1
m2 1001 2 8016 1
m3 26000 1
"""


def core_truth(X, Y, Z):
    out = np.full(X.shape, 101)
    inside = (X > -1.5) & (X < 4.5) & (Y > -1.5) & (Y < 4.5) & (np.abs(Z) < 1)
    I, J = np.floor((X + 1.5) / 3), np.floor((Y + 1.5) / 3)
    qx, qy = X - 3 * I, Y - 3 * J
    i, j = np.floor(qx + 0.5), np.floor(qy + 0.5)
    pin = np.hypot(qx - i, qy - j) < 0.3
    res = np.where((I == 1) & (J == 1), 5, np.where((i == 0) & (j == 0), 3, np.where(pin, 1, 2)))
    out[inside] = res[inside]
    return out


def test_lattice_inside_lattice():
    m = mp.MCNPModel.from_string(DECK_CORE)
    assert not any(c.error for c in m.cells.values())
    X, Y, Z = pts(150_000, -2.0, 5.0)
    got, want = classify(m, X, Y, Z), core_truth(X, Y, Z)
    for cid in (1, 2, 3, 5, 101):
        assert (want == cid).sum() > 200, cid
    assert (got == want).all(), f"{np.count_nonzero(got != want)} mismatches"
    loc = m.locate(3.0, 0.0, 0.0)                       # core element [1,0,0], centre of its assembly
    assert loc.cell == 3 and [p[1] for p in loc.path] == [None, (1, 0, 0), (0, 0, 0), None], loc
    labels = mp._instance_labels(m, [loc.path])
    assert labels[0] == "<br>u=4, in 10[0,0,0] < 20[1,0,0]", labels[0]


# --------------------------------------------------------------------------
# plotly layer (skipped when plotly is not installed)
# --------------------------------------------------------------------------
def test_plotly_figures_build():
    if not HAVE_PLOTLY:
        raise Skip("plotly not installed")
    m = mp.MCNPModel.from_string(DECK1)
    fig = mp.plot_slice(m, "xz", 0.0, resolution=120)
    assert fig.data[0].type == "heatmap" and len(fig.data) >= 3     # heatmap, outline, legend
    fig.to_dict()
    mp.plot_slice(m, "xy", 1.0, resolution=80, color_by="cell", theme="dark", legend=False)
    figs = mp.plot_slices(m, resolution=80)
    assert len([t for t in figs.data if t.type == "heatmap"]) == 6
    if HAVE_SKIMAGE:
        f3 = mp.plot_3d(m, resolution=40, clip=("y", 0.0))
        assert all(t.type == "mesh3d" for t in f3.data) and len(f3.data) >= 2
        f3.to_dict()


def test_plotly_repeated_structure_figures():
    if not HAVE_PLOTLY:
        raise Skip("plotly not installed")
    m = mp.MCNPModel.from_string(DECK_LAT)
    fig = mp.plot_slice(m, "xy", 0.0, resolution=150)
    hm, ol = fig.data[0], fig.data[1]
    assert "%{customdata}" in hm.hovertemplate
    labels = set(np.asarray(hm.customdata, dtype=object).ravel().tolist())
    assert "<br>u=1, in 10[1,0,0]" in labels and "<br>u=2, in 10[0,0,0]" in labels
    assert set(np.unique(np.asarray(ol.z)).tolist()) == {0, 1}          # outline mask
    z = np.asarray(hm.z, float)
    assert set(np.unique(z[~np.isnan(z)]).tolist()) == {1, 2, 3, 4, 10}
    lean = mp.plot_slice(m, "xy", 0.0, resolution=150, hover_path=False, color_by="universe")
    assert lean.data[0].customdata is None and "customdata" not in lean.data[0].hovertemplate
    assert {t.name for t in lean.data if t.type == "scatter"} == {"universe 1", "universe 2",
                                                                    "universe 3"}
    fig.to_dict()
    saved = mp._HOVER_BUDGET                     # "auto" drops the hover text past the size budget
    try:
        mp._HOVER_BUDGET = 1000
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            capped = mp.plot_slice(m, "xy", 0.0, resolution=150)
        assert capped.data[0].customdata is None and any("hover path" in str(x.message) for x in w)
        forced = mp.plot_slice(m, "xy", 0.0, resolution=150, hover_path=True)
        assert forced.data[0].customdata is not None
    finally:
        mp._HOVER_BUDGET = saved
    if HAVE_SKIMAGE:
        f3 = mp.plot_3d(m, resolution=40, mesh_by="material")
        assert [t.name for t in f3.data] == ["mat 1", "mat 2", "mat 3", "mat 4"]
        f3 = mp.plot_3d(m, resolution=40, cells=[10])
        assert {t.hovertext.split()[1] for t in f3.data} == {"1", "2", "3", "4", "10"}
        f3.to_dict()


# --------------------------------------------------------------------------
# the manual's TR examples (from the earlier mcnpviz suite)
def test_tr_manual_5_5_3_example_1():
    # §5.5.3.1: RCC along +y, *TR4 rotates it 45 deg counter-clockwise about z and moves it
    # to (20, 0, 0); its axis therefore points along (-1, 1, 0)/sqrt(2)
    deck = ("t\n1 0 -17 imp:n=1\n\n17 4 RCC 0 0 0 0 12 0 5\n\n"
            "*TR4 20 0 0 45 -45 90 135 45 90 90 90 0\n")
    m = mp.MCNPModel.from_string(deck)
    s = 1 / math.sqrt(2)
    inside = np.array([[20 - 6 * s, 6 * s, 0.0], [20 - 11 * s, 11 * s, 4.0]])
    outside = np.array([[20 + 6 * s, 6 * s, 0.0],          # the clockwise (transposed) reading
                        [20 - 13 * s, 13 * s, 0.0], [20 + 1 * s, -1 * s, 0.0]])
    for P, want in ((inside, True), (outside, False)):
        got = region(evaluator(m, P[:, 0], P[:, 1], P[:, 2]), m, 1)
        assert (np.asarray(got) == want).all(), (P, got)

def test_tr_manual_10_1_2_example_15():
    # §10.1.2 Example 15: a can (CY 4, PY -7, PY 7) whose axis is in the y-z plane, 30 deg
    # from y toward +z, centred at (0, 10, 15)
    deck = ("t\n1 0 -1 2 -3 imp:n=1\n\n1 1 CY 4\n2 1 PY -7\n3 1 PY 7\n\n"
            "TR1 0 10 15 1 0 0 0 0.866 0.5 0 -0.5 0.866\n")
    m = mp.MCNPModel.from_string(deck)
    c = np.array([0.0, 10.0, 15.0])
    ax = np.array([0.0, math.cos(math.pi / 6), math.sin(math.pi / 6)])
    inside = np.array([c + 6 * ax, c - 6 * ax, c + 3.5 * np.array([1.0, 0, 0])])
    outside = np.array([c + 6 * np.array([0.0, ax[1], -ax[2]]),   # the transposed reading
                        c + 7.5 * ax, c + 4.5 * np.array([1.0, 0, 0])])
    for P, want in ((inside, True), (outside, False)):
        got = region(evaluator(m, P[:, 0], P[:, 1], P[:, 2]), m, 1)
        assert (np.asarray(got) == want).all(), (P, got)


def _run():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = skipped = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS  {name}")
        except Skip as why:
            skipped += 1
            print(f"SKIP  {name}  ({why})")
        except Exception:                                     # noqa: BLE001
            failed += 1
            print(f"FAIL  {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - failed - skipped} passed, {skipped} skipped, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_run())
