"""mcnpcsg on its own (numpy only). mcnpviz's tests (tests/test_csg.py) cover it in depth
through the plots."""
import numpy as np
import pytest

import mcnpcsg as C

DECK = """sphere in a box, a rotated cylinder, a lattice
1  1 -1.0   -1          imp:n=1   $ water sphere
2  0         1 -2 #3 #4 imp:n=1
3  2 -7.8   -3          imp:n=1   $ steel rod (TR1)
4  0        -4 fill=5   imp:n=1   $ the lattice's window
5  0        -5 lat=1 u=5 fill=6 imp:n=1
6  1 -1.0   -6 u=6      imp:n=1
7  0         6 u=6      imp:n=1
8  0         2          imp:n=0

1  so  2
2  rpp -20 20 -20 20 -20 20
3  1 rcc 0 0 -1  0 0 2  0.5
4  rpp 6 10 -2 2 -2 2
5  rpp -1 1 -1 1 -2 2
6  cz 0.4

tr1  0 8 0
m1  1001 2 8016 1
m2  26000 1
"""


@pytest.fixture(scope="module")
def model():
    return C.MCNPModel.from_string(DECK)


def test_parse(model):
    assert set(model.cells) == {1, 2, 3, 4, 5, 6, 7, 8}
    assert model.cells[1].mat == 1 and model.cells[3].mat == 2
    assert set(model.surfaces) >= {1, 2, 3, 4, 5, 6}


def test_locate_follows_transforms_and_lattices(model):
    assert C.locate(model, 0, 0, 0).cell == 1
    assert C.locate(model, 0, 8, 0.5).cell == 3                 # the rod moved by TR1
    assert C.locate(model, 8.0, 0, 0).cell == 6                 # a pin (element 4, 0)
    assert C.locate(model, 8.7, 0, 0).cell == 7                 # beside it
    assert C.locate(model, 30, 0, 0).cell in (8, C.GAP)


def test_classifier_finds_no_gaps_or_overlaps(model):
    rng = np.random.default_rng(1)
    P = rng.uniform(-19.9, 19.9, (20000, 3))
    ids = C.Classifier(model).run(P[:, 0], P[:, 1], P[:, 2])[0]
    assert not np.any(ids == C.GAP) and not np.any(ids == C.OVERLAP)


def test_overlap_is_reported():
    deck = DECK.replace("2  0         1 -2 #3 #4 imp:n=1", "2  0         -2 imp:n=1")
    m = C.MCNPModel.from_string(deck)
    ids = C.Classifier(m).run(np.zeros(1), np.zeros(1), np.zeros(1))[0]
    assert ids[0] == C.OVERLAP


def test_slice(model):
    sd = C.slice_cells(model, plane="xy", at=0.0, bounds=(-20, 20, -20, 20), resolution=80)
    assert sd.cell_id.shape[0] > 10 and 1 in np.unique(sd.cell_id)


def test_numbers_and_facets():
    assert C.parse_floats("1 3R 0".split(), "t") == [1, 1, 1, 1, 0]
    assert C.parse_floats("0 2I 3".split(), "t") == [0, 1, 2, 3]
    m = C.MCNPModel.from_string("facet\n1 0 -1.1 imp:n=1\n2 0 1.1 imp:n=0\n\n"
                                "1 rpp -1 1 -1 1 -1 1\n\n")
    assert C.locate(m, 0, 0, 0).cell == 1 and C.locate(m, 2, 0, 0).cell == 2


def test_material_names():
    """A material's name: its M card's $ comment, else the comment line above it."""
    m = C.MCNPModel.from_string(DECK.replace("m1  1001 2 8016 1", "c light water\nm1  1001 2 8016 1")
                                .replace("m2  26000 1", "m2  26000 1 $ carbon steel"))
    assert m.material_names == {1: "light water", 2: "carbon steel"}
    assert m.material_label(2) == "carbon steel" and m.material_label(3) == "m3"
    assert C.MCNPModel.from_string(DECK).material_names == {}


def test_read_cards_and_parameters_without_equals(tmp_path):
    """READ FILE= brings in a file's cards in any block (relative to the deck's folder),
    recursively; one that can't be read stays a comment and a warning. Cell parameters
    may leave out "=" (imp:p 1, u 3)."""
    from mcnpcsg import reads
    (tmp_path / "cells").write_text("2 1 -1.0 -1 u=5 imp:n 1 $ in a file\nREAD file=more\n")
    (tmp_path / "more").write_text("3 0 1 imp:n 0\n")
    (tmp_path / "mats").write_text("m1 1001 2 8016 1 $ water\n")
    deck = ("t\n1 0 -2 fill 5 imp:n 1\nREAD file=cells noecho\n\n1 so 1\n2 so 5\n\n"
            "mode n\nREAD FILE=mats\nREAD file=missing\nnps 1\n")
    m = C.MCNPModel.from_string(deck, folder=str(tmp_path))
    assert sorted(m.cells) == [1, 2, 3]
    assert m.cells[2].universe == 5 and m.cells[1].fill is not None
    assert m.cells[2].importance == {"n": 1.0} and m.material_names == {1: "water"}
    assert any("missing" in w for w in m.warnings)
    text, notes = reads.expand(deck, str(tmp_path))
    assert "c READ file=missing   (not read:" in text and len(notes) == 1
    (tmp_path / "loop").write_text("READ file=loop\n")
    _, notes = reads.expand("t\nREAD file=loop\n", str(tmp_path))
    assert "reads itself" in notes[0]
