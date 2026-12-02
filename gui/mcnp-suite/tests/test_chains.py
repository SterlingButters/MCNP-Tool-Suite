"""Repeated-structure tally chains, an FMESH's TR, and a unit placed in a new box cell."""
import re

from mcnp_suite.geometry import lattices as L
from mcnp_suite.tallies import chains as C
from mcnp_suite.tallies import details as TD

NEST = """nest
1 0 -1 fill=10 imp:n=1 $ core
2 0 1 imp:n=0
c ---- assembly: universes 9 (lattice), 10
30  0  -30 31 -32 33  lat=1 u=9 imp:n=1 fill=-1:1 -1:1 0:0 8 8 8 8 7 8 8 8 8
31  0  -34 35 -36 37  fill=9 u=10 imp:n=1
32  0  34:-35:36:-37 u=10 imp:n=1
10  0  -10 u=8 imp:n=1
11  0  10 u=8 imp:n=1
20  0  -20 u=7 imp:n=1
21  0  20 u=7 imp:n=1

1 so 50
10 cz 0.4
20 cz 0.5
30 px 0.63
31 px -0.63
32 py 0.63
33 py -0.63
34 px 1.89
35 px -1.89
36 py 1.89
37 py -1.89

nps 10
"""


def test_chain_levels():
    st = C.structure(NEST)
    assert C.parents(st, [10]) == [30] and C.parents(st, [30]) == [31]
    assert C.parents(st, [31]) == [1]
    lv = [{"cells": [10, 11]}, {"cells": [30], "elements": "0 0 0"}, {"cells": [31]},
          {"cells": [1]}]
    assert C.chain(lv, st) == "(10 11 < 30[0 0 0] < 31 < 1)" and C.bins(lv) == 2
    lv[0]["union"] = True
    assert C.chain(lv, st).startswith("((10 11) <") and C.bins(lv) == 1
    assert C.check_elements("-1:1 -1:1 0:0") == "" and C.check_elements("0 0 0, 1 0 0") == ""
    assert C.check_elements("a") != ""


def test_fmesh_tr():
    t = NEST.replace("nps 10", "FMESH14:n GEOM=xyz ORIGIN=-1 -1 -1 IMESH=1 IINTS=2 "
                               "JMESH=1 JINTS=2 KMESH=1 KINTS=2\ntr1 1 0 0\nnps 10")
    t2 = TD.set_mesh_tr(t, 14, 1)
    assert TD.mesh_tr(t2, 14) == 1 and TD.mesh_tr(TD.set_mesh_tr(t2, 14, None), 14) is None


def test_new_box_cell():
    t = """box
1 1 -1.0 -1 imp:n=1 $ water
2 0 1 -2 imp:n=1
3 0 2 imp:n=0

1 so 10
2 so 50

m1 1001 2 8016 1
nps 10
"""
    t, u = L.add_pin(t, "fuel pin", [{"r": 0.4, "name": "fuel"}, {"name": "coolant"}])
    half, z0, z1 = L.default_box(L.model(t), u, t)
    assert half == 0.504 and -50 < z0 < 0 < z1 < 50            # inside the world (r 50)
    out, c = L.fill_new_box(t, u, half, -5, 5)
    s = re.search(r"^(\d+)\s+rpp -0\.504 0\.504 -0\.504 0\.504 -5 5", out, re.M).group(1)
    assert re.search(rf"^1\s+1 -1(\.0)?\s+-1 {s}\s+imp:n=1 \$ water", out, re.M), out
    assert re.search(rf"^{c}\s+0\s+-{s}\s+fill={u} imp:n=1", out, re.M), out
