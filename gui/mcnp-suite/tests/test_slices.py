"""The plotter's 2-D slices (geometry.slices): plane axes, one panel per cutting plane at
the plane's position, material colours as the 3-D views use, overlaps / gaps, hidden
cells, a zoomed window, and the read-out of a point in a lattice."""
import numpy as np
import pytest

from mcnp_suite import siblings

siblings.ensure_path()
pytest.importorskip("mcnpviz")

from mcnp_suite.geometry import slices  # noqa: E402

PINS = """pins
1 0 -1 -2 3 fill=9 imp:n=1 $ core
2 0 1:2:-3 imp:n=0
20  1 -10.4  -20      u=7 imp:n=1
21  2 -6.5   20 -21   u=7 imp:n=1
22  3 -1.0   21       u=7 imp:n=1
30 0 -30 31 -32 33 lat=1 u=9 imp:n=1 fill=7

1 rpp -3.15 3.15 -3.15 3.15 -10 10
2 pz 10
3 pz -10
20 cz 0.41
21 cz 0.475
30 px 0.63
31 px -0.63
32 py 0.63
33 py -0.63

m1 92235 1
m2 40000 1
m3 1001 2 8016 1
"""

OVERLAP = """overlap
1 1 -1.0 -1 imp:n=1
2 2 -2.0 -2 imp:n=1
3 0 -3 #1 #2 imp:n=1
4 0 3 imp:n=0

1 sph -2 0 0 4
2 sph 2 0 0 4
3 so 20

m1 1001 2 8016 1
m2 6000 1
"""


def _maps(fig):
    return [t for t in fig["data"] if t["type"] == "heatmap" and t.get("hoverinfo") != "skip"]


def test_plane_axes():
    for n, lab in (((0, 0, 1), ("x", "y")), ((1, 0, 0), ("y", "z")), ((0, -1, 0), ("x", "z"))):
        u, v, labels = slices.frame(n)
        assert labels == lab
        assert abs(u @ np.asarray(n, float)) < 1e-12 and abs(v @ np.asarray(n, float)) < 1e-12
    u, v, labels = slices.frame((1, 1, 0))
    assert labels == ("u", "v") and np.allclose(v, (0, 0, 1))
    assert np.allclose(np.cross(u, v), np.array([1, 1, 0]) / np.sqrt(2))   # right-handed


def test_panels_at_the_planes():
    sv = slices.SliceView(PINS)
    assert sorted(sv.colors) == [1, 2, 3]
    none = sv.figure([{"n": [0, 0, 1], "f": 1.0, "k": 1}])
    assert none["data"] == [] and "slider" in none["layout"]["annotations"][0]["text"]
    fig = sv.figure([{"n": [0, 0, 1], "f": 0.5, "k": 1}, {"n": [1, 0, 0], "f": 0.5, "k": 2}])
    m = _maps(fig)
    assert [t["xaxis"] for t in m] == ["x", "x2"]
    lay = fig["layout"]
    assert lay["xaxis"]["title"]["text"] == "x (cm)" and lay["yaxis2"]["title"]["text"] == "z (cm)"
    assert "z = 0 cm" in lay["annotations"][0]["text"]
    assert [t["name"] for t in fig["data"] if t["type"] == "scatter"] == ["m1", "m2", "m3"]
    # the z = 0 panel: fuel at a pin centre, water between pins, the box's extent
    sd = sv.cuts[0][0]
    z = np.array(m[0]["z"], dtype=float)
    iu, iv = np.argmin(np.abs(sd.u - 1.26)), np.argmin(np.abs(sd.v))
    assert z[iv, iu] == 20
    iu = np.argmin(np.abs(sd.u - 0.63 * 0.999))
    assert z[iv, iu] == 22
    assert sd.u[0] <= -3.15 and sd.u[-1] >= 3.15
    # the read-out names the lattice element
    assert sv.at(0, 1.26, 0.0).endswith("cell 20 · m1 10.4 g/cm³ · in 30[1,0,0] < 1")


def test_hidden_cells_and_zoom():
    sv = slices.SliceView(PINS)
    planes = [{"n": [0, 0, 1], "f": 0.5, "k": 1}]
    z = np.array(_maps(sv.figure(planes, hidden=[20]))[0]["z"], dtype=float)
    assert 20 not in z and 22 in z
    assert _maps(sv.figure(planes, hidden=[1])) == []          # the core holds everything
    full = _maps(sv.figure(planes))[0]["x"]
    assert sv.zoom_to({"xaxis.range[0]": 0.0, "xaxis.range[1]": 1.26,
                       "yaxis.range[0]": -0.63, "yaxis.range[1]": 0.63})
    x = _maps(sv.figure(planes))[0]["x"]
    assert x[0] >= 0 and x[-1] <= 1.26 and len(x) > 0.5 * len(full)
    assert not sv.zoom_to({"dragmode": "pan"})
    assert sv.zoom_to({"xaxis.autorange": True, "yaxis.autorange": True})
    assert _maps(sv.figure(planes))[0]["x"] == full
    # a new normal for the panel: the zoom no longer applies
    sv.zoom_to({"xaxis.range[0]": 0.0, "xaxis.range[1]": 1.26,
                "yaxis.range[0]": -0.63, "yaxis.range[1]": 0.63})
    x = _maps(sv.figure([{"n": [0, 1, 0], "f": 0.5, "k": 1}]))[0]["x"]
    assert x[0] < -3


def test_overlaps_and_voids():
    sv = slices.SliceView(OVERLAP)
    fig = sv.figure([{"n": [0, 0, 1], "f": 0.5, "k": 1}])
    names = [t["name"] for t in fig["data"] if t["type"] == "scatter"]
    assert names == ["m1", "m2", "void", "overlap"], names
    assert "overlap" in sv.at(0, 0.0, 0.0) and "cells overlap" in sv.at(0, 0.0, 0.0)
    assert sv.at(0, 10.0, 0.0).endswith("cell 3 · void")


def test_material_names_in_the_legend_and_read_out():
    """A material named in the deck (the M card's $ comment, or the comment line above
    it) is called by its name; one without a name by its number."""
    deck = PINS.replace("m1 92235 1", "c UO2 fuel\nm1 92235 1").replace(
        "m3 1001 2 8016 1", "m3 1001 2 8016 1 $ water")
    sv = slices.SliceView(deck)
    fig = sv.figure([{"n": [0, 0, 1], "f": 0.5, "k": 1}])
    assert [t["name"] for t in fig["data"] if t["type"] == "scatter"] == ["UO2 fuel", "m2", "water"]
    assert "cell 20 · UO2 fuel 10.4 g/cm³" in sv.at(0, 1.26, 0.0)


def test_read_cards_are_read_from_the_decks_folder(tmp_path):
    """A deck whose cells and materials are in READ files: the suite's model and the
    slices see them (relative to the open deck's folder)."""
    from mcnpcsg import reads
    from mcnp_suite import deck
    (tmp_path / "cells").write_text("2 1 -1.0 -1 imp:n 1 $ ball\n")
    (tmp_path / "mats").write_text("m1 1001 2 8016 1 $ water\n")
    text = "t\nREAD file=cells noecho\n3 0 1 imp:n 0\n\n1 so 5\n\nmode n\nREAD file=mats\n"
    old, reads.FOLDER = reads.FOLDER, str(tmp_path)
    try:
        md = deck.parse(text)
        assert [c["id"] for c in md["cells"]] == [2, 3] and md["cells"][0]["included"]
        assert [m["label"] for m in md["materials"]] == ["water"]
        sv = slices.SliceView(text)
        sv.figure([{"n": [0, 0, 1], "f": 0.5, "k": 1}])
        assert "water" in sv.at(0, 0.5, 0.5)
    finally:
        reads.FOLDER = old
