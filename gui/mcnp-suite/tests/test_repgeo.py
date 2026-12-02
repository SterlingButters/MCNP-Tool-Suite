"""Repeated structures: pins, square and hexagonal lattices, nesting, the deck they make
(checked by locating points with the plotter's classifier), and the edits."""
import math
import re

import numpy as np
import pytest

from mcnp_suite import siblings
from mcnp_suite.geometry import lattices as R

DECK = """repeated
1 0 -1 -2 3 imp:n=1 $ core region
2 0 1:2:-3 imp:n=0

1 cz 100
2 pz 10
3 pz -10

m1 92235 1 $ fuel
m2 40000 1 $ clad
m3 1001 2 8016 1 $ water
nps 10
"""
FUEL = [{"r": 0.41, "mat": 1, "rho": -10.4}, {"r": 0.475, "mat": 2, "rho": -6.5},
        {"r": None, "mat": 3, "rho": -1.0}]
TUBE = [{"r": 0.56, "mat": 3, "rho": -1.0}, {"r": 0.6, "mat": 2, "rho": -6.5},
        {"r": None, "mat": 3, "rho": -1.0}]


def _classifier(text):
    siblings.ensure_path()
    from mcnpviz import csg
    clf = csg.Classifier(csg.MCNPModel.from_string(text + "\n"))

    def at(x, y):
        leaf, _, _ = clf.run(np.array([[[x]]]), np.array([[[y]]]), np.array([[[0.0]]]))
        return int(leaf.ravel()[0])
    return at


def _pins():
    t, fuel = R.add_pin(DECK, "fuel pin", FUEL)
    t, tube = R.add_pin(t, "guide tube", TUBE)
    return t, fuel, tube


def _cell_of(text, u, mat):
    return next(c for c in R.model(text)["units"][str(u)]["regions"] if c["mat"] == mat)["cell"]


def test_pins_written_and_recognised():
    t, fuel, tube = _pins()
    m = R.model(t)
    assert m["units"][str(fuel)]["kind"] == "pin" and m["units"][str(fuel)]["name"] == "fuel pin"
    assert [r["r"] for r in m["units"][str(tube)]["regions"]] == [0.56, 0.6, None]
    assert m["units"][str(fuel)]["level"] == 1
    assert "c ---- fuel pin: universe 1 (pin)" in t
    # a hand-written universe that isn't concentric stays "cells"
    odd = t.replace("1 cz 100", "1 cz 100\n90 px 0").replace(
        "2 0 1:2:-3 imp:n=0", "2 0 1:2:-3 imp:n=0\n95 3 -1 -90 u=50 imp:n=1\n96 3 -1 90 u=50 imp:n=1")
    assert R.model(odd)["units"]["50"]["kind"] == "cells"
    with pytest.raises(ValueError, match="radii must rise"):
        R.add_pin(DECK, "bad", [{"r": 0.5, "mat": 1, "rho": -1}, {"r": 0.4, "mat": 1, "rho": -1},
                                {"r": None, "mat": 0}])


@pytest.mark.parametrize("n", [5, 4])
def test_square_lattice_odd_and_even(n):
    t, fuel, tube = _pins()
    t, A = R.add_lattice(t, {"name": "assembly", "lat": 1, "nx": n, "ny": n, "pitch": 1.26,
                             "background": fuel, "around": {"mat": 3, "rho": -1.0}})
    m = R.model(t)
    unit = m["units"][str(A)]
    assert unit["kind"] == "lattice" and unit["size"] == f"{n}×{n}" and unit["level"] == 2
    assert unit["width"] == pytest.approx(n * 1.26)
    lo = -(n // 2)
    corner = (lo, lo)
    t = R.place(t, A, {q: tube for q in R.orbit(unit, *corner, "quarter")})
    t = R.fill_cell(t, 1, A)
    at = _classifier(t)
    fuel_cell, tube_cell = _cell_of(t, fuel, 1), _cell_of(t, tube, 3)
    # element (i, j) sits at (i·p, j·p), shifted half a pitch when n is even
    shift = 0.63 if n % 2 == 0 else 0.0
    xy = lambda i, j: (i * 1.26 + shift, j * 1.26 + shift)       # noqa: E731
    assert at(*xy(*corner)) == tube_cell
    assert at(*xy(lo + n - 1, lo)) == tube_cell                    # its mirror
    assert at(*xy(0, 0)) == fuel_cell
    assert at(n * 0.63 + 0.5, 0) == m["units"][str(A)]["around"]["cell"]


def test_hexagonal_core_of_hexagonal_assemblies():
    t, fuel, tube = _pins()
    p = 1.275
    t, A = R.add_lattice(t, {"name": "hex assembly", "lat": 2, "rings": 3, "pitch": p,
                             "background": fuel, "around": {"mat": 3, "rho": -1.0}})
    unit = R.model(t)["units"][str(A)]
    assert unit["rings"] == 3 and unit["size"] == "3 rings" and unit["pad"]
    assert R.model(t)["units"][str(unit["pad"])].get("internal")
    ring1 = R.orbit(unit, 1, 0, "sixth")
    assert sorted(ring1) == sorted([(1, 0), (0, 1), (-1, 1), (-1, 0), (0, -1), (1, -1)])
    t = R.place(t, A, {q: tube for q in ring1})
    W = unit["width"] + 0.2
    t, core = R.add_lattice(t, {"name": "hex core", "lat": 2, "rings": 2, "pitch": W,
                                "background": A, "around": {"mat": 3, "rho": -1.0},
                                "theta": 30})
    assert R.model(t)["units"][str(core)]["level"] == 3
    t = R.fill_cell(t, 1, core)
    at = _classifier(t)
    fuel_cell, tube_cell = _cell_of(t, fuel, 1), _cell_of(t, tube, 3)
    s3 = math.sqrt(3)
    assert at(0, 0.01) == fuel_cell and at(p, 0.01) == tube_cell
    assert at(p / 2, p * s3 / 2) == tube_cell and at(2 * p, 0.01) == fuel_cell
    cx, cy = W * s3 / 2, W / 2                        # core element (1, 0), along 30°
    assert at(cx, cy + 0.01) == fuel_cell and at(cx + p, cy + 0.01) == tube_cell
    gap = R.model(t)["units"][str(A)]["around"]["cell"]
    assert at(W / 2 * s3 / 2, W / 4) == gap           # between two assemblies


def test_edits_background_update_delete():
    t, fuel, tube = _pins()
    t, A = R.add_lattice(t, {"name": "asm", "lat": 1, "nx": 3, "ny": 3, "pitch": 1.3,
                             "background": fuel, "around": {"mat": 3, "rho": -1.0}})
    t = R.place(t, A, {(0, 0): tube})
    t = R.set_background(t, A, tube)                 # the outliers swap roles
    u = R.model(t)["units"][str(A)]
    assert u["background"] == tube and u["fill"]["0,0"] == tube
    t = R.place(t, A, {(1, 1): fuel})
    # bigger: elements kept, the new ring is background
    t = R.update(t, A, {"nx": 5, "ny": 5, "pitch": 1.26, "name": "asm big"})
    u = R.model(t)["units"][str(A)]
    assert u["size"] == "5×5" and u["fill"]["1,1"] == fuel and u["fill"]["2,2"] == tube
    assert u["name"] == "asm big" and "c ---- asm big: universes" in t
    assert re.search(r"^\d+\s+px 3\.15\s+\$ window", t, re.M)
    # a pin with another ring: its cells keep their numbers
    before = [r["cell"] for r in R.model(t)["units"][str(fuel)]["regions"]]
    t = R.update(t, fuel, {"name": "fuel pin", "regions": [FUEL[0], {"r": 0.418, "mat": 0},
                                                           FUEL[1], FUEL[2]]})
    regs = R.model(t)["units"][str(fuel)]["regions"]
    assert [r["r"] for r in regs] == [0.41, 0.418, 0.475, None]
    assert [r["cell"] for r in regs][:3] == before
    # deleting: refused while held, then the lattice, then the pins
    with pytest.raises(ValueError, match="take it out first"):
        R.delete(t, fuel)
    with pytest.raises(ValueError, match="inside itself"):
        R.place(t, A, {(0, 0): A})
    t = R.delete(t, A)
    assert "asm big" not in t and "lat=1" not in t
    t = R.delete(R.delete(t, fuel), tube)
    assert t.split("\n")[1:3] == DECK.split("\n")[1:3]
    assert not re.search(r"^\d+\s+cz 0\.", t, re.M)


def test_per_cell_data_cards_refused():
    with pytest.raises(ValueError, match="VOL"):
        R.add_pin(DECK.replace("nps 10", "vol 1 1\nnps 10"), "p", FUEL)


def _geo(text, cid):
    lines, (c0, c1), _ = R._blocks(text)
    return next(c["geo"] for c in R._cells(lines, c0, c1) if c["id"] == cid)


def test_automatic_box_holds_the_largest_unit():
    """A unit is in the world at once, in a box around the largest one; it follows as
    units are added, fits inside the world, and goes when a unit is placed by hand."""
    t, fuel = R.add_pin(DECK, "fuel pin", FUEL)
    t, note = R.auto_place(t)
    box = R.auto_box(t)
    assert box["u"] == fuel and "fuel pin is in the world" in note
    assert _geo(t, 1) == ["-1", "-2", "3", str(box["surface"])]       # cut out of the core
    assert _classifier(t)(0, 0) == _cell_of(t, fuel, 1)              # fuel at the centre
    assert R.auto_place(t) == (t, "")                                 # nothing to change
    # a lattice of the pins: the box moves to it, sized to its window
    t, lat = R.add_lattice(t, {"name": "A", "lat": 1, "pitch": 1.26, "nx": 5, "ny": 5,
                               "background": fuel})
    t, note = R.auto_place(t)
    box = R.auto_box(t)
    assert box["u"] == lat and R._box_size(t, box["surface"])[0] == pytest.approx(3.15)
    assert t.count("auto box") == 1 and _geo(t, 1)[-1] == str(box["surface"])
    assert _classifier(t)(1.26, 1.26) == _cell_of(t, fuel, 1)          # an element's fuel
    # bigger than the world (r 100): cut to fit, and said so
    t2, core = R.add_lattice(t, {"name": "core", "lat": 1, "pitch": 6.3, "nx": 41,
                                 "ny": 41, "background": lat})
    t2, note = R.auto_place(t2)
    assert R.auto_box(t2)["u"] == core and "cut to fit" in note
    # taken out: the cells it was cut from are as they were
    back = R.remove_box(t, R.auto_box(t))
    assert R.auto_box(back) is None and _geo(back, 1) == ["-1", "-2", "3"]
    assert "rpp" not in back
    # placed by hand (here: the core cell filled): no automatic box any more
    by_hand = R.fill_cell(back, 1, lat)
    assert R.auto_place(by_hand) == (by_hand, "")


def test_the_default_box_fits_a_round_world():
    """A wide unit in a sphere: the box's top corners would reach out of the world (Put
    it in the world refused it). The default is lowered to fit, keeping the unit's width;
    a world narrower than the unit narrows it too."""
    sph = DECK.replace("1 0 -1 -2 3 imp:n=1 $ core region\n2 0 1:2:-3 imp:n=0",
                       "1 0 -1 imp:n=1 $ core region\n2 0 1 imp:n=0") \
              .replace("1 cz 100\n2 pz 10\n3 pz -10", "1 so 60")
    t, fuel = R.add_pin(sph, "fuel pin", FUEL)
    t, a = R.add_lattice(t, {"name": "A", "lat": 1, "pitch": 1.26, "nx": 17, "ny": 17,
                             "background": fuel})
    t, core = R.add_lattice(t, {"name": "core", "lat": 1, "pitch": 21.42, "nx": 3, "ny": 3,
                                "background": a})
    m = R.model(t)
    half, z0, z1 = R.default_box(m, core, t)
    assert half == pytest.approx(32.13) and z1 - z0 < 100
    out, cell = R.fill_new_box(t, core, half, z0, z1)               # not refused
    assert R.auto_box(out) is None and f"fill={core}" in out.lower().replace(" ", "")
    t, big = R.add_lattice(t, {"name": "big", "lat": 1, "pitch": 21.42, "nx": 7, "ny": 7,
                               "background": a})
    half, z0, z1 = R.default_box(R.model(t), big, t)                # 150 cm wide, r 60
    assert half < 60 / 2 ** 0.5
    R.fill_new_box(t, big, half, z0, z1)


def _classifier3(text):
    siblings.ensure_path()
    from mcnpviz import csg
    clf = csg.Classifier(csg.MCNPModel.from_string(text + "\n"))

    def at(x, y, z):
        leaf, _, _ = clf.run(np.array([[[x]]]), np.array([[[y]]]), np.array([[[z]]]))
        return int(leaf.ravel()[0])
    return at


@pytest.mark.parametrize("nz", [3, 2])
def test_a_lattice_of_layers(nz):
    t, fuel, tube = _pins()
    t, A = R.add_lattice(t, {"name": "stack", "lat": 1, "nx": 3, "ny": 3, "pitch": 1.3,
                             "nz": nz, "pitch_z": 4.0, "background": fuel,
                             "around": {"mat": 3, "rho": -1.0}})
    u = R.model(t)["units"][str(A)]
    ks = R.layers(u)
    assert len(ks) == nz and u["pitch_z"] == 4.0 and u["editable"], u["why"]
    assert u["size"] == f"3×3 × {nz} layers" and R.rewritable(u) is None
    assert R.height(u) == pytest.approx((-2.0 * nz, 2.0 * nz))
    with pytest.raises(ValueError, match="say which"):
        R.place(t, A, {(0, 0): tube})
    top = ks[-1]
    t = R.place(t, A, {(0, 0): tube}, k=top)              # one layer
    t = R.place(t, A, {(1, 1): tube}, k="all")            # every layer
    u = R.model(t)["units"][str(A)]
    assert u["layers"][top]["0,0"] == tube and u["layers"][ks[0]]["0,0"] == fuel
    assert all(u["layers"][k]["1,1"] == tube for k in ks)
    t = R.fill_cell(t, 1, A)
    at = _classifier3(t)
    fuel_cell, tube_cell = _cell_of(t, fuel, 1), _cell_of(t, tube, 3)
    zc = lambda k: (k + (0.5 if nz % 2 == 0 else 0)) * 4.0       # noqa: E731
    assert at(0, 0, zc(top)) == tube_cell and at(0, 0, zc(ks[0])) == fuel_cell
    assert at(1.3, 1.3, zc(ks[0])) == tube_cell
    assert at(0, 0, 2.0 * nz + 0.5) == u["around"]["cell"]   # above the window
    # more layers: the ones kept keep their elements, the new ones are background
    t = R.update(t, A, {"nz": nz + 2})
    v = R.model(t)["units"][str(A)]
    assert len(R.layers(v)) == nz + 2 and v["size"] == f"3×3 × {nz + 2} layers"
    kept = [k for k in R.layers(v) if k in ks]
    assert all(v["layers"][k]["1,1"] == tube for k in kept)
    # one layer again: the z planes go
    n_pz = len(re.findall(r"^\d+\s+pz ", t, re.M))
    t = R.update(t, A, {"nz": 1})
    w = R.model(t)["units"][str(A)]
    assert R.layers(w) == [0] and w["pitch_z"] is None and w["size"] == "3×3"
    assert len(re.findall(r"^\d+\s+pz ", t, re.M)) == n_pz - 4


def test_layers_added_to_a_flat_lattice():
    t, fuel, tube = _pins()
    t, A = R.add_lattice(t, {"name": "flat", "lat": 2, "rings": 2, "pitch": 1.3,
                             "background": fuel, "around": {"mat": 3, "rho": -1.0}})
    t = R.place(t, A, {(0, 0): tube})
    t = R.update(t, A, {"nz": 3, "pitch_z": 5.0})
    u = R.model(t)["units"][str(A)]
    assert R.layers(u) == [-1, 0, 1] and u["editable"]
    assert all(u["layers"][k]["0,0"] == tube for k in (-1, 0, 1))   # copied to each layer


def test_like_but_copies_and_moves_are_recognised():
    """A universe of LIKE n BUT TRCL copies of a filled cell (an arrangement without a
    lattice) uses what n holds; a world cell copied and moved holds it too, at its place."""
    t, fuel, tube = _pins()
    t, A = R.add_lattice(t, {"name": "asm", "lat": 1, "nx": 3, "ny": 3, "pitch": 1.3,
                             "background": fuel, "around": {"mat": 3, "rho": -1.0}})
    core = """c ---- two assemblies side by side, by copies
70 0 -70 fill=%d u=40 imp:n=1 $ left
71 like 70 but trcl=(5 0 0)
72 3 -1 70 #71 u=40 imp:n=1
""" % A
    t = t.replace("c ---- fuel pin: universe", core + "c ---- fuel pin: universe", 1)
    t = re.sub(r"(c ---- fuel pin\n)", r"70 rpp -2 2 -2 2 -10 10\n\1", t, count=1)
    t = t.replace("1 0 -1 -2 3 imp:n=1 $ core region",
                  "1 0 -1 -2 3 imp:n=1 fill=40 $ core region\n"
                  "5 like 1 but trcl=(0 0 300) mat=0", 1)
    t = t.replace("2 0 1:2:-3 imp:n=0", "2 0 1:2:-3 #5 imp:n=0", 1)
    m = R.model(t)
    u40 = m["units"]["40"]
    assert u40["kind"] == "cells" and A in u40["uses"] and u40["moved"] == ["at (5, 0, 0)"]
    assert m["units"][str(A)]["level"] < u40["level"]
    five = next(c for c in m["real"] if c["id"] == 5)
    assert five["fill"] == 40 and five["like"] == 1 and five["at"] == "at (0, 0, 300)"
    # the like copy's cell, resolved: the base's geometry and fill, the BUT's changes
    lines, (c0, c1), _ = R._blocks(t)
    c71 = next(c for c in R._cells(lines, c0, c1) if c["id"] == 71)
    assert c71["geo"] == ["-70"] and c71["u"] == 40 and c71["fill"]["single"] == A
    # a fill moved inside its cell
    from mcnp_suite.geometry import transforms as T
    t2 = T.set_fill(t, 70, np.array([0.0, 0.65, 0.0]), np.eye(3))
    m2 = R.model(t2)
    assert m2["units"]["40"]["moved"] == ["fill at (0, 0.65, 0)",
                                          "at (5, 0, 0), fill at (0, 0.65, 0)"]
