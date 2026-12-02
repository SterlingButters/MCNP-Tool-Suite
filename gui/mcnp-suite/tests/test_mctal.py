"""MCTAL reader.  The real-file tests reproduce MCNPTools' own expected values
(python/mcnptools_tests/mctaltests.py) on its test files (tests/data/mcnptools)."""
import math
import os

import numpy as np
import pytest

from mcnp_suite.runs import mctal

DATA = os.path.join(os.path.dirname(__file__), "data", "mcnptools")
REAL = os.path.join(DATA, "mctal")


@pytest.fixture(scope="module")
def m():
    return mctal.read(REAL)


def test_header(m):
    assert (m.code, m.dump, m.nps, m.randoms) == ("mcnp", 2, 248943, 62983502)
    assert m.title.strip() == "Input file to generate Mctal, Meshtal, and Ptrac files for MCNPTools testing"
    assert m.tally_ids == [1, 4] and sorted(m.tallies) == [1, 4] and not m.warnings
    assert m.probid == "06/07/17 09:54:35"


def test_bins_like_mcnptools(m):
    t1, t4 = m.tallies[1], m.tallies[4]
    assert t1.particles == ["n"] and t1.kind == "surface current" and t4.kind == "cell fluence"
    assert t1.axes["f"].listed.tolist() == [101, 102] and t4.axes["f"].listed.tolist() == [1001, 1002]
    assert t1.axes["c"].listed.tolist() == [0.0, 1.0] and t4.axes["c"].n == 1
    assert t1.axes["e"].listed.tolist() == [1e-9, 1e-3, 1e3] and t1.axes["e"].has_total
    assert t1.axes["e"].n == 4 and t1.axes["t"].n == 4
    assert t1.shape == (2, 1, 1, 1, 1, 2, 4, 4)
    assert t1.axes["e"].labels()[-1] == "total" and t1.axes["f"].labels() == ["101", "102"]


def test_tfc_like_mcnptools(m):
    t1 = m.tallies[1]
    assert [t1.tfc_bins()[k] for k in mctal.AXES] == [0, 0, 0, 0, 0, 1, 3, 3]
    nps, mean, err, fom = t1.tfc()[-1]
    assert (nps, mean, err, fom) == pytest.approx((248943, 8.34542e-01, 8.29886e-04, 5.09070e+06))


def test_values_like_mcnptools(m):
    # GetValue(TFC, TFC, TFC, TFC, TFC, TFC, 2, TFC) on tally 1
    assert m.tallies[1].value({"e": 2})[0] == pytest.approx(8.32400e-01)
    # GetError(1, TFC, TFC, TFC, TFC, TFC, 2, 1) on tally 4
    assert m.tallies[4].value({"f": 1, "e": 2, "t": 1})[1] == pytest.approx(0.0012)


def test_fortran_three_digit_exponent(m):
    v = m.tallies[1].values()[0, 0, 0, 0, 0, 1, 1, 3]
    assert v == pytest.approx(2.14182e-103, rel=1e-6)


def test_kcode_like_mcnptools(m):
    k = m.kcode
    assert (k.cycles, k.settle, k.ndat) == (50, 5, 19)
    fin = k.final()
    assert fin["avg keff (col/abs/trk-len)"] == pytest.approx(7.63582e-01)
    assert fin["avg keff (col/abs/trk-len) std"] == pytest.approx(1.72487e-03)
    assert k.column("keff (collision)").shape == (50,)


def test_line_and_normalisation(m):
    t4 = m.tallies[4]
    v, e = t4.line("e", at={"f": 0})                      # t at its TFC bin (total)
    assert v.shape == (3,) and v[-1] == pytest.approx(7.57613e-03)
    vt, _ = t4.line("e", at={"f": 0}, with_total=True)
    assert vt.shape == (4,) and vt[-1] == pytest.approx(7.61011e-03)   # e total
    lo, up = t4.axes["e"].bounds()
    assert lo.tolist() == [0.0, 1e-9, 1e-3] and up.tolist() == [1e-9, 1e-3, 1e3]
    per_mev, _ = mctal.normalise(t4, "e", v, e, "width")
    assert per_mev[2] == pytest.approx(v[2] / (1e3 - 1e-3))
    leth, _ = mctal.normalise(t4, "e", v, e, "lethargy")
    assert math.isnan(leth[0]) and leth[1] == pytest.approx(v[1] / math.log(1e-3 / 1e-9))
    tl, _ = t4.axes["t"].bounds()
    assert tl[0] == -np.inf


def test_second_real_file_reads():
    m = mctal.read(os.path.join(DATA, "mctal_prdmp_neg_1"))
    assert sorted(m.tallies) == [1, 4] and m.tallies[1].shape == (2, 1, 1, 1, 1, 2, 4, 4)
    assert mctal.looks_like_mctal(os.path.join(DATA, "mctal"))
    assert not mctal.looks_like_mctal(os.path.join(DATA, "inpgen"))


MCNP63 = """mcnp6.mpi 6.3      11/06/26 10:00:00     3              1000000         12345678901
 Skeleton deck
ntal     3 npert     1
    4   14   25
tally    4   -2    0    0
 1 1 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0
     water sphere flux
     second comment line
f        2
       1      0
d        1
u        0
s        0
m        2
c        0
e        3
  1.00000E-01  1.00000E+00  2.00000E+00
t        0
vals
  1.0E-03 0.10  2.0E-03 0.05  3.0E-03 0.04  4.0E-03 0.03  5.0E-03 0.03  6.0E-03 0.03
  1.1E-03 0.10  2.1E-03 0.05  3.1E-03 0.04  4.1E-03 0.03  5.1E-03 0.03  6.1E-03 0.03
tfc     2     1     1     1     1     1     1     3     1
     500000  5.90E-03  0.042  1.1E+04
    1000000  6.00E-03  0.030  1.1E+04
vals pert     1
  9.0E-04 0.10  1.9E-03 0.05  2.9E-03 0.04  3.9E-03 0.03  4.9E-03 0.03  5.9E-03 0.03
  1.0E-03 0.10  2.0E-03 0.05  3.0E-03 0.04  4.0E-03 0.03  5.0E-03 0.03  6.0E-03 0.03
tfc     1     1     1     1     1     1     1     3     1
    1000000  5.90E-03  0.031  1.0E+04
tally   14    1    0    0
f        1
       1
d        1
u        0
s        0
m        0
c        0
e        0
t        0
vals
  7.7E-02 0.0100
tfc     1     1     1     1     1     1     1     1     1
    1000000  7.7E-02  0.010  9.9E+03
tally   25    1    1    0
f        2
d        2
u        0
s        0
m        0
c        0
e        0
t        0
vals
  1.0E-05 0.02  4.0E-06 0.03  2.0E-05 0.02  8.0E-06 0.03
tfc     1     1     1     1     1     1     1     1     1
    1000000  1.0E-05  0.020  9.9E+03
"""


def test_mcnp63_style_header_particles_comments_perturbations():
    m = mctal.read(MCNP63)
    assert m.code == "mcnp6.mpi" and m.version == "6.3" and m.npert == 1 and m.nps == 1000000
    t = m.tallies[4]
    assert t.particles == ["n", "p"] and t.name == "F4:n,p"
    assert t.comment == ["water sphere flux", "second comment line"]
    assert t.axes["f"].labels() == ["1", "union"]
    assert t.shape == (2, 1, 1, 1, 2, 1, 3, 1) and t.perturbations == [0, 1]
    assert t.value({"f": 1, "m": 1, "e": 2})[0] == pytest.approx(6.1e-3)
    assert t.value({"f": 0, "m": 0, "e": 0}, pert=1)[0] == pytest.approx(9.0e-4)
    assert t.tfc(1).shape == (1, 4) and t.tfc()[-1][0] == 1000000
    assert m.tallies[14].value()[0] == pytest.approx(0.077)
    d = m.tallies[25]
    assert d.kind == "point" and d.axes["f"].labels() == ["1", "2"] and d.shape[1] == 2


def test_value_count_mismatch_is_an_error():
    bad = MCNP63.replace("  7.7E-02 0.0100\n", "")
    with pytest.raises(ValueError, match="expected 1"):
        mctal.read(bad)


def test_not_a_mctal():
    with pytest.raises(ValueError):
        mctal.read("title\n1 0 -1\n\n1 so 1\n\nnps 1\n")


def test_tally_figure_is_a_step_histogram(m):
    """Raw figure dicts need the step shape inside ``line`` (``line_shape`` is a
    plotly-Python shortcut that dcc.Graph ignores, which drew sloped lines)."""
    from mcnp_suite.ui import plots
    t = m.tallies[1]
    v, e = t.line("e")
    fig = plots.tally_figure([("F1", t.axes["e"].bounds(), v, e)], "e", "tally / bin")
    line = fig["data"][0]
    assert line["line"]["shape"] == "vh" and "line_shape" not in line
    assert fig["layout"]["xaxis"]["type"] == "log"


def test_time_axis_from_zero_is_linear(m):
    from mcnp_suite.ui import plots
    t = m.tallies[4]
    v, e = t.line("t")
    fig = plots.tally_figure([("F4", t.axes["t"].bounds(), v, e)], "t", "tally / bin")
    assert fig["layout"]["xaxis"]["type"] == "linear"
    assert 0.0 in fig["data"][0]["x"]                  # the 0 - 10 sh bin starts at 0
