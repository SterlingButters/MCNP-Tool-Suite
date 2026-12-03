"""Materials › Cell assignments: the cell table, its filters and bulk assignment."""
import re

from mcnp_suite import deck
from mcnp_suite.tabs import materials_cells as C

DECK = """cells and a mesh
1  1 -2.3   -1         imp:n=1  $ concrete wall
2  0         1 -2      imp:n=1
3  like 1 but rho=-2.0 trcl=(0 0 5)
10 2 -7.8   0 u=5      imp:n=1  $ steel part
11 0         0 u=5      imp:n=1  $ background
12 0        -3 fill=5  imp:n=1
4  0         2 3       imp:n=0

1  so 10
2  so 50
3  rpp -1 1 -1 1 -1 1

m1  1001 2 8016 1   $ concrete
m2  26056 1         $ steel
embed5 meshgeo=abaqus mgeoin=part.inp background=11 matcell=1 10
"""


def test_rows_kinds_and_surfaces():
    r = {x["id"]: x for x in C.cell_rows(DECK)}
    assert r[1]["material"].startswith("M1") and r[1]["density"] == "2.3 g/cm³"
    assert r[2]["material"] == "void" and r[2]["surfaces"] == "1 2"
    assert r[3]["kind"] == "LIKE" and r[3]["density"] == "2 g/cm³"
    assert r[10]["kind"] == "UM pseudo-cell" and r[10]["universe"] == 5
    assert r[11]["kind"] == "UM pseudo-cell" and r[11]["comment"] == "background"
    assert r[12]["kind"] == "fill"
    assert C.embedded_universes(DECK) == {5}


def test_filters():
    rows = C.cell_rows(DECK)
    ids = lambda q: sorted(x["id"] for x in C.filtered(rows, C.filters(q)))
    # (the table's filter_query, as Dash writes what is typed in the filter row)
    assert ids('{surfaces} scontains 1') == [1, 2, 3]            # LIKE 1 inherits surface 1
    assert ids('{surfaces} scontains "1 2"') == [2]
    assert ids('{material} scontains void') == [2, 4, 11, 12]
    assert ids('{universe} s= 5') == [10, 11]
    assert ids('{material} scontains "M1, M2" && {kind} scontains cell') == [1]
    assert ids('{kind} scontains pseudo') == [10, 11]
    assert ids('{cell} s> 10') == [11, 12] and ids('{cell} s= 2-4') == [2, 3, 4]
    assert ids('{cell} s= "1, 4"') == [1, 4]


def test_assign_and_void():
    new, msg = C.assign(DECK, [2, 11, 12], 1, -2.3)
    cells = {c["id"]: c for c in deck.parse(new)["cells"]}
    assert cells[2]["mat"] == 1 and cells[2]["rho"] == -2.3
    assert cells[11]["mat"] == 1                        # the pseudo-cell keeps "0 u=5"
    assert re.search(r"^11\s+1 -2.3\s+0 u=5", new, re.M)
    assert cells[12]["mat"] == 0 and "left alone" in msg
    new, msg = C.assign(new, [1, 3], 0, None)
    cells = {c["id"]: c for c in deck.parse(new)["cells"]}
    assert cells[1]["mat"] == 0 and cells[1]["rho"] is None and cells[3]["mat"] == 0
    assert msg.startswith("2 cells → void")


def test_default_density():
    model = deck.parse(DECK)
    assert C.default_density(model, 1) == (2.3, "g")
    assert C.default_density(model, 2) == (7.8, "g")
    assert C.default_density(model, 9) == (None, "g")
