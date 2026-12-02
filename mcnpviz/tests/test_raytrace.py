"""
The ray tracer (mcnpviz.raytrace) against the CSG evaluator it must agree with
(mcnpviz.csg): surface senses and gradients, point location through universes and
lattices, the cells along a ray (checked by dense sampling), pictures (camera rays, cuts,
hidden cells, normals), shading, and what mcnpviz.rtview sends to the browser.
"""
import base64
import io
import math
import os
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from mcnpviz import csg, raytrace as rt, rtview  # noqa: E402
import test_csg as T  # noqa: E402  (its decks)

pytestmark = pytest.mark.skipif(not rt.HAVE_NUMBA, reason="needs numba (plain Python is too slow)")

ZOO = """every surface kind the tracer knows, plain and transformed
1  1 -1  -1                imp:n=1    $ sphere so
2  1 -1  -2                imp:n=1    $ s
3  1 -1  -3 -30            imp:n=1    $ sz, cut by a general plane
4  2 -1  -4 5 -6           imp:n=1    $ c/z between pz
5  2 -1  -7 -8 9           imp:n=1    $ cx between px
6  3 -1  -10 11 -12        imp:n=1    $ two-sheet cone kz, both nappes
7  3 -1  -13 -32           imp:n=1    $ one-sheet k/x, closed by a plane
8  4 -1  -14               imp:n=1    $ sq ellipsoid
9  4 -1  -15               imp:n=1    $ gq (a tilted ellipsoid)
10 5 -1  -16               imp:n=1    $ torus tz
11 5 -1  -17               imp:n=1    $ elliptical torus ty with a TR
12 6 -1  -18               imp:n=1    $ rpp
13 6 -1  -19               imp:n=1    $ box (skewed)
14 6 -1  -20               imp:n=1    $ rcc (tilted)
15 7 -1  -21               imp:n=1    $ trc
16 7 -1  -22               imp:n=1    $ rhp
17 7 -1  -23               imp:n=1    $ rec
18 8 -1  -24               imp:n=1    $ sph
19 8 -1  -25 -33           imp:n=1    $ cylinder c/y with a TR, inside a sphere
20 8 -1  -26.1 -26.3 -26.2 imp:n=1    $ facets of an rcc
21 9 -1  -27 28            imp:n=1    $ trc shell (two nested cones)
22 9 -1  -29 : -31         imp:n=1    $ union of two spheres
90 0  -99 #1 #2 #3 #4 #5 #6 #7 #8 #9 #10 #11 #12 #13 #14 #15 #16 #17 #18 #19 #20 #21 #22 imp:n=1
91 0   99                  imp:n=0

1  so 1.5
2  s 5 0 0 1.2
3  sz 5 1.4
30 p 1 1 1 5.5
4  c/z 5 5 1
5  pz -1
6  pz 1.5
7  cx 0.8
8  px -4
9  px -7
10 kz 9 0.25
11 pz 7.5
12 pz 10.5
13 k/x -9 6 0 0.09 1
14 sq 1 4 9 0 0 0 -4 -5 -5 0
15 gq 1 2 3 0.5 0.4 0.3 14 -4 30 120
16 tz 0 -6 0 2 0.5 0.5
17 4 ty 0 0 0 1.6 0.7 0.4
18 rpp 8 10 -1 1 -1 1
19 box 8 3 -1  2 0.5 0  -0.5 2 0  0 0.3 2
20 rcc -1 -8 -5  1 1 2  0.8
21 trc 8 -6 -2  0 0 4  1.5 0.4
22 rhp 0 6 -1  0 0 2  1 0 0
23 rec -5 8 -1  0 0 2  1.5 0 0  0 0.7 0
24 sph 5 -6 4 1
25 5 c/y 0 0 0.6
26 rcc 9 9 -2  0 0 4  1
27 trc -9 -6 -2  0 0 4  1.6 0.8
28 trc -9 -6 -2  0 0 4  1.2 0.4
29 s -6 0 8 1
31 s -4.8 0 8 1
32 px -5
33 s -9 3 5 2
99 rpp -12 12 -10 11 -6 12

tr4 3 -3 6   0.8660254 0.5 0   -0.5 0.8660254 0   0 0 1
*tr5 -9 3 5  30 60 90   120 30 90   90 90 0
m1 1001 1
m2 1001 1
m3 1001 1
m4 1001 1
m5 1001 1
m6 1001 1
m7 1001 1
m8 1001 1
m9 1001 1
"""


DECKS = {
    "zoo": ZOO,
    "deck1": T.DECK1,
    "features": T.DECK2,
    "overlap": T.DECK3,
    "lattice": T.DECK_LAT,
    "hex": T.hex_deck(),
    "nested": T.DECK_NEST,
    "box lattice": T.box_lattice_deck(),
    "core": T.DECK_CORE,
}
BOUNDS = {"nested": (-2, 42, -2, 24, -2, 2)}
SHELLS = ("shells\n1 1 -1 -1 imp:n=1\n2 2 -1 1 -2 imp:n=1\n3 3 -1 2 -3 imp:n=1\n4 0 3 imp:n=0\n\n"
          "1 so 1\n2 so 2\n3 so 3\n\nm1 1001 1\nm2 1001 1\nm3 1001 1\n")


class Case:
    def __init__(self, name, text=None, bounds=None):
        self.name = name
        self.m = csg.MCNPModel.from_string(text or DECKS[name])
        try:
            b = bounds or BOUNDS.get(name) or self.m.guess_bounds()
        except ValueError:
            b = (-10, 10, -10, 10, -10, 10)
        self.lo, self.hi = np.array(b[0::2], float), np.array(b[1::2], float)
        self.L = float(np.linalg.norm(self.hi - self.lo))
        self.tr = rt.Tracer(self.m)
        self.drawn = sorted(c for c in self.tr.leaves() if self.m.cells[c].mat != 0)

    def points(self, n, seed):
        return self.lo + np.random.default_rng(seed).random((n, 3)) * (self.hi - self.lo)

    def classify(self, P):
        c = csg.Classifier(self.m)
        leaf, _, count = c.run(P[:, 0], P[:, 1], P[:, 2])
        return np.asarray(leaf), np.asarray(count)

    def looking(self, direction, view_up=(0, 0, 1), **kw):
        """A camera outside the box, aimed at its middle."""
        d = np.asarray(direction, float)
        c = 0.5 * (self.lo + self.hi)
        return rt.Camera(c + 1.3 * self.L * d / np.linalg.norm(d), c, view_up, **kw)

    def render(self, cam, w, h, hidden=(), planes=(), show_void=False):
        v, hd = self.tr.flags(hidden, show_void=show_void)
        return self.tr.render(cam, w, h, box=(self.lo, self.hi), planes=planes, visible=v, hide=hd)

    def first(self, o, d, tmax):
        """(cell, t) of the first drawn cell along one ray, by walking its segments."""
        t0, _, ids, _ = self.tr.segments(o, d, tmax, scale=self.L)
        k = np.flatnonzero(np.isin(ids, self.drawn))
        return (int(ids[k[0]]), float(t0[k[0]])) if k.size else (-1, math.inf)


@pytest.fixture(scope="module", params=list(DECKS))
def case(request):
    return Case(request.param)


# ------------------------------------------------------------------------------ surfaces
def test_every_piece_has_the_sense_and_gradient_csg_gives_it():
    m = csg.MCNPModel.from_string(ZOO)
    assert not any(c.error for c in m.cells.values()), [c.error for c in m.cells.values() if c.error]
    c = rt.Tracer(m).c
    assert not c.skipped
    P = np.random.default_rng(0).uniform(-13, 13, (4000, 3))
    seen, h = set(), 1e-6
    for i, (sid, facet) in enumerate(c.psrc):
        s = m.surfaces[sid]
        kind, q = int(c.ptype[i]), c.pdata[i]
        ref = np.asarray(s.eval_piece(max(facet - 1, 0), P[:, 0], P[:, 1], P[:, 2]), float)
        got = np.array([rt._pval(kind, q, x, y, z) for x, y, z in P])
        # only points within round-off of the surface may differ
        assert ((got > 0) == (ref > 0))[np.abs(ref) > 1e-9].all(), f"surface {sid} ({s.kind})"
        for x, y, z in P[:60]:
            g = np.array(rt._pgrad(kind, q, x, y, z))
            fd = np.array([rt._pval(kind, q, x + h, y, z) - rt._pval(kind, q, x - h, y, z),
                           rt._pval(kind, q, x, y + h, z) - rt._pval(kind, q, x, y - h, z),
                           rt._pval(kind, q, x, y, z + h) - rt._pval(kind, q, x, y, z - h)]) / (2 * h)
            np.testing.assert_allclose(g, fd, rtol=2e-5, atol=2e-5 * (1 + np.abs(fd).max()),
                                       err_msg=f"surface {sid} ({s.kind})")
        seen.add(s.kind)
    assert {"so", "s", "sz", "p", "c/z", "pz", "cx", "px", "kz", "k/x", "sq", "gq", "tz", "ty",
            "rpp", "box", "rcc", "trc", "rhp", "rec", "sph", "c/y"} <= seen
    assert set(c.ptype.tolist()) == {0, 1, 2, 3}       # plane, quadric, one-sheet cone, torus


def test_torus_ray_through_the_hole_and_the_tube():
    k = Case("torus", "torus\n1 1 -1 -1 imp:n=1\n2 0 1 -2 imp:n=1\n3 0 2 imp:n=0\n\n"
             "1 tz 0 0 0 3 1 1\n2 so 9\n\nm1 1001 1\n", (-5, 5, -5, 5, -2, 2))
    assert k.first((-8, 0, 0), (1, 0, 0), 20) == (1, pytest.approx(4.0, abs=1e-7))     # outer equator
    assert k.first((0, 0, 8), (0, 0, -1), 20)[0] == -1                                 # down the hole
    assert k.first((-8, 0, 0.5), (1, 0, 0), 20)[1] == pytest.approx(8 - (3 + math.sqrt(0.75)), abs=1e-7)
    assert k.first((0, 0, 0), (0, 1, 0), 20) == (1, pytest.approx(2.0, abs=1e-7))      # inner equator
    t0, t1, ids, _ = k.tr.segments((-8, 0, 0), (1, 0, 0), 16.0)
    assert ids.tolist() == [2, 1, 2, 1, 2]                                             # both tubes
    np.testing.assert_allclose(t0[1:], [4, 6, 10, 12], atol=1e-7)
    fr = k.render(rt.Camera((-8, 0, 0), (0, 0, 0)), 1, 1)
    assert fr.cell[0, 0] == 1 and fr.t[0, 0] == pytest.approx(4.0, abs=1e-7)
    np.testing.assert_allclose(fr.normal[0, 0], [-1, 0, 0], atol=1e-6)


# ------------------------------------------------------------------------------ location
def test_point_location_matches_the_classifier(case):
    k = case
    P = k.points(40000, 2)
    leaf, count = k.classify(P)
    got = k.tr.locate(P)
    one = count == 1
    assert (got[one] == leaf[one]).all(), f"{k.name}: {np.count_nonzero(got[one] != leaf[one])} differ"
    gap = leaf == csg.GAP
    assert (got[gap] == csg.GAP).all()
    over = leaf == csg.OVERLAP
    if k.name in ("features", "overlap"):             # flat decks with overlapping cells:
        ev = csg.PointEval(k.m, P[:, 0], P[:, 1], P[:, 2], "bool")    # one of the cells there
        assert over.any() and (got[over] > 0).all()
        for cid in np.unique(got[over]).tolist():
            inside = np.asarray(ev.cell_region(k.m.cells[cid])).ravel()
            assert inside[over & (got == cid)].all(), cid
    else:
        assert one.sum() > 0.5 * one.size and not over.any()


# ------------------------------------------------------------------------------ rays
def test_cells_along_a_ray_agree_with_dense_sampling(case):
    k = case
    n, ns = 300, 1500
    O = k.points(n, 4)
    D = k.points(n, 3) - O                            # towards another point of the box
    D /= np.linalg.norm(D, axis=1)[:, None]
    eps = 1e-6 * k.L
    s = (np.arange(ns) + 0.5) / ns * k.L
    S = O[:, None, :] + s[None, :, None] * D[:, None, :]
    leaf, count = k.classify(S.reshape(-1, 3))
    leaf, count = leaf.reshape(n, ns), count.reshape(n, ns)
    crossings = bad = hits = 0
    for i in range(n):
        t0, t1, ids, _ = k.tr.segments(O[i], D[i], k.L, scale=k.L)
        assert t0[0] == 0 and t1[-1] == pytest.approx(k.L) and (t1 >= t0).all()
        np.testing.assert_array_equal(t0[1:], t1[:-1])                  # no holes in the track
        j = np.clip(np.searchsorted(t1, s, side="right"), 0, len(ids) - 1)
        clear = (np.minimum(s - t0[j], t1[j] - s) > eps) & (count[i] == 1)
        bad += int(np.count_nonzero(ids[j][clear] != leaf[i][clear]))
        crossings += len(ids) - 1
        hits += k.first(O[i], D[i], k.L)[0] > 0
    assert bad == 0, f"{k.name}: {bad} samples in another cell than the track says"
    assert crossings > n and hits > 10, k.name


def test_a_picture_is_its_camera_s_rays(case):
    k = case
    cam = k.looking((1.0, -0.7, 0.9))
    w, h = 64, 48
    fr = k.render(cam, w, h)
    assert fr.cell.shape == (h, w) and fr.hit.sum() > 30, k.name
    assert set(np.unique(fr.cell[fr.hit]).tolist()) <= set(k.drawn)
    O, D = cam.rays(w, h)
    np.testing.assert_allclose(np.linalg.norm(D, axis=-1), 1.0, atol=1e-12)
    P = O + fr.t[..., None] * D
    lo, hi = k.lo - 1e-6 * k.L, k.hi + 1e-6 * k.L
    assert ((P[fr.hit] >= lo) & (P[fr.hit] <= hi)).all()               # inside the box
    leaf, count = k.classify(P[fr.hit] + 1e-6 * k.L * D[fr.hit])        # just behind each hit
    same = (leaf == fr.cell[fr.hit]) | (count != 1)
    assert same.mean() > 0.995, f"{k.name}: {np.count_nonzero(~same)} pixels show another cell"
    assert (np.einsum("ijk,ijk->ij", fr.normal.astype(float), D)[fr.hit] <= 1e-6).all()  # facing us
    # ray by ray: enter the box, then the first drawn cell of the track
    jj, ii = np.nonzero(fr.hit)
    pick = list(zip(jj, ii))[::max(1, len(jj) // 150)]
    jj, ii = np.nonzero(~fr.hit)
    pick += list(zip(jj, ii))[::max(1, len(jj) // 40)]
    checked = 0
    for j, i in pick:
        o, d = O[j, i], D[j, i]
        with np.errstate(divide="ignore", invalid="ignore"):
            a, b = (k.lo - o) / d, (k.hi - o) / d
        t_in, t_out = np.nanmax(np.minimum(a, b)), np.nanmin(np.maximum(a, b))
        if not t_out > t_in + 1e-6 * k.L:               # misses the box (or only grazes it)
            assert not fr.hit[j, i] or t_out > t_in - 1e-6 * k.L
            continue
        cell, t = k.first(o + t_in * d, d, t_out - t_in)
        if cell < 0:
            assert not fr.hit[j, i], f"{k.name}: pixel ({j}, {i}) shows {fr.cell[j, i]}, the track nothing"
        elif _unique(k, o + (t_in + t + 1e-6 * k.L) * d):                 # (not in an overlap)
            assert fr.cell[j, i] == cell, f"{k.name}: pixel ({j}, {i})"
            assert fr.t[j, i] == pytest.approx(t_in + t, abs=1e-6 * k.L)
            checked += 1
    assert checked > 25 or k.name == "features", k.name     # (that deck is mostly overlaps)


def _unique(k, p):
    return k.classify(np.asarray(p, float)[None])[1][0] == 1


def test_normals_are_the_surface_gradient():
    k = Case("zoo")
    cam = k.looking((1.0, -1.1, 0.7))
    w, h = 120, 90
    fr = k.render(cam, w, h)
    O, D = cam.rays(w, h)
    P = O + fr.t[..., None] * D
    on = fr.hit & (fr.code >= 0)                       # hits on a surface (not a box face)
    assert on.sum() > 400 and len(np.unique(fr.code[on])) > 25
    c = k.tr.c
    for j, i in zip(*np.nonzero(on)):
        kind, q = int(c.ptype[fr.code[j, i]]), c.pdata[fr.code[j, i]]
        x, y, z = P[j, i]
        g = np.array(rt._pgrad(kind, q, x, y, z))
        assert abs(rt._pval(kind, q, x, y, z)) < 1e-6 * (1 + np.linalg.norm(g)) * k.L   # on it
        g /= np.linalg.norm(g)
        n = fr.normal[j, i].astype(float)
        assert abs(abs(g @ n) - 1) < 1e-5 and n @ D[j, i] <= 1e-6


# ------------------------------------------------------------------------------ pictures
def test_cuts_are_filled_and_numbered():
    k = Case("lattice")
    cam = k.looking((1.0, -0.7, 1.4))
    zc = 0.5 * (k.lo[2] + k.hi[2])
    nz = np.array([0.0, 0.0, 1.0])
    fr = k.render(cam, 96, 72, planes=[(nz, zc)])
    O, D = cam.rays(96, 72)
    P = (O + fr.t[..., None] * D)[fr.hit]
    assert fr.hit.sum() > 500 and (P @ nz <= zc + 1e-6).all()          # nothing beyond the cut
    on_cut = np.abs(P @ nz - zc) < 1e-6
    assert on_cut.sum() > 200                                         # the cut face is filled
    np.testing.assert_allclose(fr.normal[fr.hit][on_cut], np.tile(nz, (on_cut.sum(), 1)), atol=1e-6)
    assert (fr.code[fr.hit][on_cut] == rt.CODE_PLANE - rt.N_BOX).all()  # first plane after the box
    leaf, count = k.classify(P + 1e-6 * D[fr.hit])                     # ... with the cells cut
    assert (leaf == fr.cell[fr.hit])[count == 1].all()
    assert len(np.unique(fr.cell[fr.hit][on_cut])) >= 2
    # a plane twice as long is the same cut
    fr2 = k.render(cam, 96, 72, planes=[(2 * nz, 2 * zc)])
    np.testing.assert_array_equal(fr2.cell, fr.cell)
    # the kept side of two planes is their intersection
    nx = np.array([1.0, 0.0, 0.0])
    xc = 0.5 * (k.lo[0] + k.hi[0])
    fr3 = k.render(cam, 96, 72, planes=[(nz, zc), (nx, xc)])
    P3 = (O + fr3.t[..., None] * D)[fr3.hit]
    assert fr3.hit.sum() > 100 and (P3 @ nz <= zc + 1e-6).all() and (P3 @ nx <= xc + 1e-6).all()


def test_hidden_cells_let_the_ray_through_and_the_camera_cell_is_see_through():
    k = Case("shells", SHELLS, (-4, 4, -4, 4, -4, 4))
    assert k.tr.leaves() == [1, 2, 3]                  # the zero-importance world is not drawn
    cam = rt.Camera((-10, 0, 0), (0, 0, 0))
    for hidden, cell, t in (((), 3, 7.0), ((3,), 2, 8.0), ((3, 2), 1, 9.0)):
        fr = k.render(cam, 1, 1, hidden=hidden)
        assert fr.cell[0, 0] == cell and fr.t[0, 0] == pytest.approx(t, abs=1e-7)
        np.testing.assert_allclose(fr.normal[0, 0], [-1, 0, 0], atol=1e-6)
    assert not k.render(cam, 1, 1, hidden=(1, 2, 3)).hit.any()
    # a camera inside cell 3 looks out of it: it sees cell 2, not a wall of 3 at its nose
    fr = k.render(rt.Camera((-2.5, 0, 0), (0, 0, 0)), 9, 9)
    assert fr.cell[4, 4] == 2 and fr.t[4, 4] == pytest.approx(0.5, abs=1e-6)
    # void cells are drawn only when asked for
    m = csg.MCNPModel.from_string(SHELLS.replace("2 2 -1 1 -2", "2 0 1 -2"))
    tr = rt.Tracer(m)
    box = ((-4,) * 3, (4,) * 3)
    v, h = tr.flags((3,))
    assert tr.render(cam, 1, 1, box=box, visible=v, hide=h).cell[0, 0] == 1
    v, h = tr.flags((3,), show_void=True)
    assert tr.render(cam, 1, 1, box=box, visible=v, hide=h).cell[0, 0] == 2


def test_big_lattice_costs_no_more_than_a_small_one():
    def deck(n):
        h = n * 1.26 / 2
        return (f"lattice\n1 1 -10 -1 u=1 imp:n=1\n2 2 -6 1 -2 u=1 imp:n=1\n3 3 -1 2 u=1 imp:n=1\n"
                f"4 0 -3 4 -5 6 lat=1 u=2 fill=1 imp:n=1\n10 0 -10 fill=2 imp:n=1\n11 0 10 imp:n=0\n\n"
                f"1 cz 0.41\n2 cz 0.475\n3 px 0.63\n4 px -0.63\n5 py 0.63\n6 py -0.63\n"
                f"10 rpp -{h} {h} -{h} {h} 0 20\n\nm1 92235 1\nm2 40000 1\nm3 1001 2 8016 1\n")
    import time
    steps = {}
    for n in (4, 400):                                 # 16 and 160,000 pins
        k = Case(f"{n} x {n}", deck(n))
        t0 = time.perf_counter()
        fr = k.render(k.looking((1, -1, 1.2)), 200, 150, hidden=[3])
        assert time.perf_counter() - t0 < 20
        assert set(np.unique(fr.cell).tolist()) == {-1, 1, 2}
        steps[n] = fr.steps / (200 * 150)
    assert steps[400] < 400                            # a ray crosses pins, it does not visit them all


def test_parallel_projection():
    k = Case("lattice")
    c0 = 0.5 * (k.lo + k.hi)
    cam = rt.Camera(c0 + [0, 0, 50], c0, (0, 1, 0), parallel=True,
                    parallel_scale=0.6 * float(k.hi[1] - k.lo[1]))
    fr = k.render(cam, 64, 64)
    assert fr.hit.sum() > 500
    top = c0[2] + 50 - fr.t[fr.hit]                    # looking straight down at the flat top
    assert np.ptp(top) < 1e-9 and top[0] == pytest.approx(2.0)        # the lattice's lid
    O, D = cam.rays(64, 64)
    assert np.ptp(D.reshape(-1, 3), axis=0).max() == 0 and np.ptp(O[..., 0]) > 0
    sh = rt.shade(fr, np.full((len(k.tr.c.cells), 3), 200, np.uint8))
    np.testing.assert_allclose(sh.z[fr.hit], fr.t[fr.hit])             # depth = distance here


# ------------------------------------------------------------------------------ shading
def _two_balls():
    k = Case("two balls", "two balls\n1 1 -1 -1 imp:n=1\n2 1 -1 -2 imp:n=1\n3 0 1 2 -3 imp:n=1\n"
             "4 0 3 imp:n=0\n\n1 so 2\n2 s 0 7 0 2\n3 so 12\n\nm1 1001 1\n", (-3, 3, -3, 10, -3, 3))
    cam = rt.Camera((40, 3.5, 0), (0, 3.5, 0))
    colors = np.zeros((len(k.tr.c.cells), 3), np.uint8)
    colors[k.tr.c.cindex[1]] = (200, 100, 50)
    colors[k.tr.c.cindex[2]] = (50, 100, 200)
    return k, cam, colors


def test_shading_lights_faces_and_outlines_cells():
    k, cam, colors = _two_balls()
    fr = k.render(cam, 160, 120)
    sh = rt.shade(fr, colors)
    hit = fr.hit
    assert sh.solid and sh.rgb.shape == (120, 160, 3) and sh.alpha.shape == (120, 160)
    assert (sh.alpha[~hit] == 0).all() and (sh.alpha[hit] == 255).all()
    j, i = np.nonzero(fr.cell == 1)
    cj, ci = int(j.mean()), int(i.mean())
    # the middle of a ball is smooth and faces the camera: its own colour, fully lit
    patch = sh.rgb[cj - 1:cj + 2, ci - 1:ci + 2].reshape(-1, 3).astype(int)
    assert np.abs(patch - [200, 100, 50]).max() <= 6
    assert sh.rgb[cj, ci - 8, 0] < sh.rgb[cj, ci, 0]   # ... and darker as it turns away
    # the silhouette is outlined (dark) all the way round, the inside is not
    inner = hit & np.roll(hit, 1, 0) & np.roll(hit, -1, 0) & np.roll(hit, 1, 1) & np.roll(hit, -1, 1)
    rim = hit & ~inner
    one = fr.cell == 1                                 # (200, 100, 50): red unless outlined
    line = sh.rgb[..., 2].astype(int) > sh.rgb[..., 0]
    assert line[rim & one].mean() > 0.95 and line[inner & one].mean() < 0.1
    # depth is measured along the camera's axis, as vtk.js's depth buffer does
    O, D = cam.rays(160, 120)
    fwd = np.array([-1.0, 0.0, 0.0])
    np.testing.assert_allclose(sh.z[hit], (fr.t[..., None] * D)[hit] @ fwd, rtol=1e-12)


def test_overlay_style_is_see_through_with_opaque_outlines():
    k, cam, colors = _two_balls()
    fr = k.render(cam, 160, 120)
    sh = rt.shade(fr, colors, style="overlay", flat=(138, 148, 166), outline=(51, 65, 92))
    hit = fr.hit
    assert not sh.solid and (sh.alpha[~hit] == 0).all()
    inner = hit & np.roll(hit, 1, 0) & np.roll(hit, -1, 0) & np.roll(hit, 1, 1) & np.roll(hit, -1, 1)
    assert 30 < np.median(sh.alpha[inner]) < 90        # faces tint what is behind them
    assert (sh.alpha[hit & ~inner] > 200).mean() > 0.9  # outlines do not
    assert np.abs(sh.rgb[inner].astype(int) - [138, 148, 166]).max() <= 60


def test_depth_bytes_and_halving_round_trip():
    k, cam, colors = _two_balls()
    fr = k.render(cam, 160, 120)
    sh = rt.shade(fr, colors)
    aux, z0, z1 = sh.aux()
    assert aux.shape == (120, 160, 3) and aux.dtype == np.uint8
    hit = sh.alpha > 0
    np.testing.assert_array_equal(aux[..., 2], sh.alpha)
    q = aux[..., 0].astype(float) * 256 + aux[..., 1]
    z = z0 + q / 65535.0 * (z1 - z0)                   # what the fragment shader computes
    assert np.abs(z - sh.z)[hit].max() <= 0.5001 * (z1 - z0) / 65535
    assert z0 == pytest.approx(sh.z[hit].min()) and z1 == pytest.approx(sh.z[hit].max())
    half = sh.halved()
    assert half.rgb.shape == (60, 80, 3) and half.solid
    blocks = hit.reshape(60, 2, 80, 2)
    assert ((half.alpha > 0) == blocks.any((1, 3))).all()              # no sliver lost
    full = blocks.all((1, 3))
    assert (half.alpha[full] == 255).all()
    zb = np.where(hit, sh.z, np.inf).reshape(60, 2, 80, 2).min((1, 3))
    np.testing.assert_allclose(half.z[half.alpha > 0], zb[half.alpha > 0])   # the nearest depth
    # an empty picture still has a depth range
    empty = rt.Shaded(np.zeros((4, 4, 3), np.uint8), np.zeros((4, 4), np.uint8), np.zeros((4, 4)))
    a, e0, e1 = empty.aux()
    assert not a.any() and e1 > e0


def test_png_is_readable():
    Image = pytest.importorskip("PIL.Image")
    a = np.random.default_rng(5).integers(0, 256, (37, 53, 3), dtype=np.uint8)
    for level in (0, 1, 6):
        img = Image.open(io.BytesIO(rt.png_rgb(a, level)))
        assert img.mode == "RGB" and img.size == (53, 37)
        np.testing.assert_array_equal(np.asarray(img), a)


# ------------------------------------------------------------------------------ rtview
def test_plan_spends_the_budget():
    assert rtview.plan(800, 600, 0.6e6, 2.4e6) == (800, 600, False, True)        # quick; finer to come
    assert rtview.plan(800, 600, 0.6e6, 2.4e6, True) == (1600, 1200, True, False)  # 2 x 2 per pixel
    w, h, halve, more = rtview.plan(1600, 1200, 0.25e6, 2.0e6)
    assert w * h <= 0.26e6 and abs(w / h - 4 / 3) < 0.01 and not halve and more
    assert rtview.plan(1600, 1200, 0.25e6, 2.0e6, True) == (1600, 1200, False, False)
    assert rtview.plan(800, 600, 1e5, 1.1e5, True)[2:] == (False, False)         # nothing to gain
    assert rtview.plan(0, 0, 1e5, 1e6)[:2] == (1, 1)


def test_latest_request_wins():
    L = rtview.Latest()
    a = L.take("v", 1)
    assert not a()
    b = L.take("v", 3)
    assert a() and not b()
    late = L.take("v", 2)                              # arrives after a newer one
    assert late() and not b()
    other = L.take("w", 1)                             # another view counts for itself
    assert not other() and not b()
    # a reloaded page counts from 1 again: it must not be taken for an old request
    old = rtview.latest("v", {"seq": 40, "page": "a"})
    new = rtview.latest("v", {"seq": 1, "page": "b"})
    assert not new() and not old()
    assert rtview.latest("v", {"seq": 39, "page": "a"})() and not old()
    small = rtview.Latest(keep=3)                      # pages long gone are forgotten
    for k in range(6):
        small.take(f"p{k}", 1)
    assert len(small._top) == 3 and not small.take("p0", 1)()


def _decode(url):
    Image = pytest.importorskip("PIL.Image")
    assert url.startswith("data:image/png;base64,")
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))))


def test_shot_is_what_the_browser_needs():
    k = Case("lattice")
    colour = {c.id: "#%02x%02x%02x" % (40 + 20 * (i % 10), 90, 200 - 15 * (i % 10))
              for i, c in enumerate(k.tr.c.cells)}
    pic = rtview.RayPicture(k.m, k.lo, k.hi, colour.get)
    d = np.array([1.0, -0.7, 1.4])
    c0 = 0.5 * (k.lo + k.hi)
    cam = {"position": (c0 + 2.2 * k.L * d / np.linalg.norm(d)).tolist(), "focalPoint": c0.tolist(),
           "viewUp": [0, 0, 1], "viewAngle": 30, "parallel": False, "parallelScale": 1,
           "w": 120, "h": 90, "seq": 7, "key": "abc", "pass": 1}
    hidden = [c for c in k.tr.leaves() if k.m.cells[c].mat == 0]
    out = pic.shot(cam, "the-view", [], hidden, show_void=False)
    assert out["view"] == "the-view" and out["key"] == "abc" and out["cam"] is cam
    assert (out["w"], out["h"]) == (120, 90) and out["solid"] and out["bias"] == 0
    assert out["hits"] > 500 and out["note"].startswith("ray traced · 120×90")
    rgb, aux = _decode(out["color"]), _decode(out["aux"])
    assert rgb.shape == aux.shape == (90, 120, 3)
    assert (aux[..., 2] > 0).sum() == out["hits"] and out["z1"] > out["z0"] > 0
    assert pic.rate and pic.budgets()[0] >= rtview.MIN_PIXELS
    # the picture's pixels are the legend's colours (lit), cell by cell
    fr = pic.last
    j, i = np.nonzero(fr.hit)
    lit = rgb[j, i].astype(float) / np.maximum(pic.colors[fr.index[j, i]].astype(float), 1)
    assert np.median(lit.max(1)) <= 1.06
    # read-out under the pointer: the cell and the point on it
    cid, p = pic.probe((i[0] + 0.5) / 120, (j[0] + 0.5) / 90)
    assert cid == fr.cell[j[0], i[0]] and ((p >= k.lo - 1e-6) & (p <= k.hi + 1e-6)).all()
    O, D = fr.camera.rays(fr.width, fr.height)         # ... on that pixel's own ray
    np.testing.assert_allclose(p, (O + fr.t[..., None] * D)[j[0], i[0]], atol=1e-9)
    assert pic.probe(0.0, 0.0) is None or fr.hit[0, 0]
    assert pic.probe(1.5, 0.5) is None
    # the fine pass: twice the rays each way, averaged back to the canvas
    pic.rate = 1e9
    fine = pic.shot({**cam, "pass": 2}, "the-view", [], hidden, show_void=False)
    assert fine["rays"] == [240, 180] and (fine["w"], fine["h"]) == (120, 90) and not fine["more"]
    assert "↓2" in fine["note"]
    # the overlay over results is see-through and drawn a hair nearer
    over = pic.shot(cam, "the-view", [], hidden, style="overlay", show_void=False, bias=0.01)
    assert not over["solid"] and over["bias"] == 0.01
    # a superseded request stops
    with pytest.raises(rt.Cancelled):
        pic.shot(cam, "the-view", cancel=lambda: True)
    msg = rtview.failed("the-view", cam, ValueError("no"))
    assert msg["error"] == "no" and msg["key"] == "abc"


def test_views_offer_tracing_and_hide_what_the_legend_hides():
    from mcnpviz import views
    v = views.CSGView(csg.MCNPModel.from_string(DECKS["lattice"]), resolution=40)
    assert v.can_trace and v.ray_style == "solid" and v.ray_standins == ("cells", "caps", "outline")
    k = Case("lattice")
    assert set(v.geo.legend_cells) >= set(k.drawn)     # every material cell can be switched off
    cam = {"position": (k.hi + 2 * k.L).tolist(), "focalPoint": (0.5 * (k.lo + k.hi)).tolist(),
           "viewUp": [0, 0, 1], "w": 80, "h": 60, "seq": 1, "key": "k"}
    all_ = v.ray_shot(cam, "v", [], v.initial_hidden)
    one = k.drawn[0]
    fewer = v.ray_shot(cam, "v", [], list(v.initial_hidden) + [f"geo:{one}"])
    assert one not in np.unique(v.ray_picture().last.cell)
    cut = v.ray_shot(cam, "v", [{"n": [0, 0, 1], "f": 0.5, "k": 1}], v.initial_hidden)
    assert 0 < cut["hits"] <= all_["hits"] and fewer["hits"] <= all_["hits"]
    # the read-out under the pointer: the point and the cell's label
    fr = v.ray_picture().last
    j, i = np.argwhere(fr.hit)[len(np.argwhere(fr.hit)) // 2]
    where, label = v.ray_probe((i + 0.5) / fr.width, (j + 0.5) / fr.height)
    assert where.endswith(" cm") and label == v.geo.cell_label(int(fr.cell[j, i]))
    assert v.ray_probe(0.001, 0.001) == [] or fr.hit[0, 0]
    assert rtview.config("mv", "mv-view", True, ["a"], "k", hover=True) == {
        "store": "mv", "view": "mv-view", "on": True, "standins": ["a"], "key": "k", "hover": True}


# ------------------------------------------------------------------------------ with results
def test_ghost_is_grey_half_see_through_with_opaque_outlines():
    k, cam, colors = _two_balls()
    fr = k.render(cam, 160, 120)
    sh = rt.shade(fr, colors, style="ghost")
    hit = fr.hit
    assert not sh.solid and (sh.alpha[~hit] == 0).all()
    inner = hit & np.roll(hit, 1, 0) & np.roll(hit, -1, 0) & np.roll(hit, 1, 1) & np.roll(hit, -1, 1)
    a = sh.alpha[inner].astype(int)
    assert np.median(a) == round(255 * rt.GHOST_ALPHA)          # faces: half see-through
    assert (sh.alpha[hit & ~inner] > 200).mean() > 0.9          # outlines: opaque (into depth)
    face = inner & (sh.alpha == np.median(a))
    c = sh.rgb[face].astype(int)
    assert (np.ptp(c, axis=1) <= 1).all()                       # grey
    one, two = c[fr.cell[face] == 1], c[fr.cell[face] == 2]
    assert np.median(one[:, 0]) != np.median(two[:, 0])         # cells still tell apart
    # the depth bytes carry the alpha: the browser keeps faces out of the fog's depth
    aux, _, _ = sh.aux()
    np.testing.assert_array_equal(aux[..., 2], sh.alpha)


def test_geometry_look_over_results(tmp_path):
    from mcnpviz import app as viewer, testing, views
    import test_views as TV
    assert views.geometry_look() == views.geometry_look("faint", "volume") == "faint"
    assert views.geometry_look("solid", "cells") == "solid"
    assert views.geometry_look("solid", "volume") == "ghost"
    ops = {look: viewer.geometry_property(look)["opacity"] for look in ("faint", "solid", "ghost")}
    assert ops == {"faint": 0.18, "solid": 1.0, "ghost": rt.GHOST_ALPHA}
    assert viewer._opts(1, 0, None, None, None, None, None, None)["geostyle"] == "faint"
    assert viewer._opts(1, 0, None, None, None, None, None, None, geostyle="x")["geostyle"] == "faint"
    # an FMESH view with a deck: the traced and the meshed geometry follow the same look
    e = np.linspace(-2, 2, 5)
    mean = np.ones((1, 1, 4, 4, 4))
    rtp = testing.write_runtape(tmp_path / "c.ir.h5", [dict(
        id=4, geometry="xyz", edges=(e, e, e), energy=[0, 20], time=[-1e36, 1e36],
        mean=mean, rel_err=np.full_like(mean, 0.05))])
    deck = tmp_path / "c.i"
    deck.write_text(TV.DECK)
    v = views.open_view(str(rtp), str(deck))
    assert v.can_trace and viewer._has_overlay(v)
    assert [v.ray_style_for(g, d) for g, d in (("faint", "volume"), ("solid", "cells"),
                                               ("solid", "volume"))] == ["overlay", "solid", "ghost"]
    pl = [{"n": [0, 0, 1], "f": 0.9, "k": 1}]
    rgb = {}
    for g, d in (("faint", "cells"), ("solid", "cells"), ("solid", "volume")):
        r = v.compute(pl, None, [], viewer._opts(v.default_item(), 0, None, "log", None, None,
                                                 None, None, draw=d, geostyle=g))
        geo = r["payloads"]["geo"]
        rgb[g, d] = np.frombuffer(base64.b64decode(geo["colors"]), np.uint8).reshape(-1, 3) \
            if isinstance(geo.get("colors"), str) else np.asarray(geo["colors"], np.uint8).reshape(-1, 3)
    rod = np.array(views.hex_rgb(v.geo.color(1)))
    assert (rgb["solid", "cells"] == rod).all(1).any()          # cells in their legend colours
    assert not (rgb["faint", "cells"] == rod).all(1).any()
    g = rgb["solid", "volume"].astype(int)
    assert (np.ptp(g, axis=1) <= 1).all()                       # with fog: grey
    c = v.geo.cell_ids[0]
    cam = {"position": [9.0, -12.0, 15.0], "focalPoint": [0.0, 0.0, 0.0], "viewUp": [0, 0, 1],
           "w": 60, "h": 45, "seq": 1, "key": "k"}
    assert not v.ray_shot(cam, "v", [], [], geostyle="solid", draw="volume")["solid"]
    assert v.ray_shot(cam, "v", [], [], geostyle="solid", draw="cells")["solid"]
    # the read-out on a traced picture over results: the value there and the exact cell
    fr = v.ray_picture().last
    j, i = np.argwhere(fr.hit)[len(np.argwhere(fr.hit)) // 2]
    lines = v.ray_probe((i + 0.5) / fr.width, (j + 0.5) / fr.height,
                        viewer._opts(v.default_item(), 0, None, None, None, None, None, None), 0)
    assert any(t.startswith("voxel") for t in lines) and any(t.startswith("value") for t in lines)
    assert lines[-1] == v.geo.cell_label(int(fr.cell[j, i]))
    assert sum(t.startswith("cell") for t in lines) == 1


def test_fog_is_not_pickable():
    pytest.importorskip("dash_vtk")
    from mcnpviz import scene
    sc = scene.Scene(np.zeros(3), np.ones(3))
    vw = sc.view("v", [scene.LayerSpec("fog", "volume", {}, mapper={})])
    vols = [c for c in vw.children if type(c).__name__ == "VolumeRepresentation"]
    assert vols and all(c.volume == {"pickable": False} for c in vols)


def test_the_vtk_js_frame_is_what_the_compositor_expects():
    """The browser half draws the picture into vtk.js's own frame by watching the forward
    pass's current operation and writing depth the way vtk.js's opaque z-buffer pass does.
    If a dash-vtk upgrade changes either, this fails (the picture would then fall back to
    being drawn on top, without fog occlusion)."""
    dash_vtk = pytest.importorskip("dash_vtk")
    src = open(os.path.join(os.path.dirname(dash_vtk.__file__), "async-ReactVTK.js")).read()
    for op in ("opaqueZBufferPass", "cameraPass", "opaquePass", "translucentPass", "volumePass"):
        assert f'setCurrentOperation("{op}")' in src, op
    assert "getZBufferTexture=function(){return t.framebuffer?t.framebuffer.getColorTexture()" in src
    assert "float iz = floor(gl_FragCoord.z*65535.0 + 0.1);" in src
    assert "float zdepth = (depthVec.r*256.0 + depthVec.g)/257.0;" in src
    assert "getGLFramebuffer=function" in src and 'ln.c.get(e,t,["framebuffer"])' in src
    js = rtview.RT_JS
    assert "floor(d * 65535.0 + 0.1)" in js and "mod(iz, 256.0) / 255.0" in js
    for op in ("opaqueZBufferPass", "translucentPass", "volumePass"):
        assert f'"{op}"' in js
