"""Remapping a tally onto a library binning: merged / split / same / outside bins, values,
which bins keep an error, and the copy of the tally for an exact run."""
from pathlib import Path

import numpy as np
import pytest

from mcnp_suite import deck, library
from mcnp_suite.tallies import rebin

# a 4-bin energy tally: 0-1e-6, 1e-6-1e-3, 1e-3-1, 1-20 MeV
UP = np.array([1e-6, 1e-3, 1.0, 20.0])
LO = np.r_[0.0, UP[:-1]]
V = np.array([1.0, 2.0, 4.0, 8.0])
R = np.array([0.1, 0.05, 0.02, 0.01])


def test_same_binning_keeps_values_and_errors():
    r = rebin.remap(V, R, LO, UP, "e", list(UP))
    assert r.kind == ["same"] * 4 and np.allclose(r.value, V) and np.allclose(r.rel, R)
    note, changed = rebin.describe(r, 4)
    assert not changed and "4 as tallied" in note


def test_six_digit_edges_are_the_same_edges():
    r = rebin.remap(V, R, LO, UP, "e", [1.000001e-6, 1e-3, 0.9999995, 20])
    assert r.kind == ["same"] * 4


def test_merge_sums_with_independent_errors():
    r = rebin.remap(V, R, LO, UP, "e", [1e-3, 20])
    assert r.kind == ["merged", "merged"] and np.allclose(r.value, [3.0, 12.0])
    s = V * R
    assert np.allclose(r.rel, [np.hypot(s[0], s[1]) / 3, np.hypot(s[2], s[3]) / 12])
    assert rebin.describe(r, 4)[1]


def test_split_is_flat_per_lethargy_and_per_mev_from_zero():
    r = rebin.remap(V, R, LO, UP, "e", [1e-6, 1e-3, 1e-2, 1.0, 20])
    assert r.kind == ["same", "same", "split", "split", "same"]
    assert np.allclose(r.value[2:4], [4 / 3, 8 / 3])           # 1 and 2 decades of 3
    assert np.allclose(r.rel[2:4], R[2]) and r.rel[0] == R[0]     # a split keeps R
    r = rebin.remap(V, R, LO, UP, "e", [5e-7, 1e-6, 1e-3, 1, 20])
    assert np.allclose(r.value[:2], [0.5, 0.5])                # 0 - 1e-6 MeV: per MeV


def test_mixed_and_outside():
    r = rebin.remap(V, R, LO, UP, "e", [1e-2, 30])
    assert r.kind == ["mixed", "outside"]
    assert r.value[0] == pytest.approx(1 + 2 + 4 / 3) and np.isnan(r.value[1])
    s = np.array([1 * 0.1, 2 * 0.05, 4 / 3 * 0.02])
    assert r.rel[0] == pytest.approx(np.sqrt((s ** 2).sum()) / (1 + 2 + 4 / 3))
    assert np.isnan(r.rel[1])


def test_time_from_minus_infinity_cannot_be_split():
    up = np.array([10.0, 100.0])
    lo = np.r_[-np.inf, up[:-1]]
    r = rebin.remap([1.0, 2.0], [0.1, 0.1], lo, up, "t", [5.0, 100.0])
    assert np.isnan(r.value).all()                              # both take part of -inf..10
    r = rebin.remap([1.0, 2.0], [0.1, 0.1], lo, up, "t", [10.0, 50.0, 100.0])
    assert r.kind == ["same", "split", "split"]
    assert np.allclose(r.value, [1.0, 2 * 40 / 90, 2 * 50 / 90])


def test_cosine():
    up = np.array([0.0, 1.0])
    r = rebin.remap([2.0, 4.0], [0.1, 0.1], np.r_[-1.0, up[:-1]], up, "c", [-0.5, 0, 1])
    assert np.allclose(r.value, [1.0, 1.0, 4.0]) and r.kind == ["split", "split", "same"]


def test_library_binnings_work_as_targets():
    b = library.binnings()["Energy decades 1e-9 to 20 MeV"]
    up = np.logspace(-9, 1, 41)[1:]
    v = np.ones(up.size)
    r = rebin.remap(v, np.full(up.size, 0.05), np.r_[0.0, up[:-1]], up, "e", b["bounds"])
    assert set(r.kind) <= {"merged", "outside", "same", "split", "mixed"}
    assert np.nansum(r.value) <= v.sum() + 1e-9


def test_independent_errors_run_low():
    """On a slowing-down problem with the exact covariance known (tests/data/rebin_toy.py),
    the error of merged bins taken as independent understates the true error, and more
    the more bins are merged: positive correlation between bins of one tally."""
    d = np.load(Path(__file__).parent / "data" / "rebin_covariance.npz")
    for case in ("thin", "deep"):
        mean, cov = d[f"{case}_mean"], d[f"{case}_cov"]
        keep = mean > 0
        cov = cov[np.ix_(keep, keep)]
        ratios = []
        for k in (2, 8, 16):
            r = []
            for g in range(0, cov.shape[0] - k + 1, k):
                i = np.arange(g, g + k)
                r.append(np.sqrt(np.diag(cov)[i].sum() / cov[np.ix_(i, i)].sum()))
            ratios.append(np.median(r))
        assert ratios[0] < 1 and ratios[2] < ratios[0] and ratios[2] < 0.8


def test_copy_tally_with_a_library_binning():
    text = ("t\n1 0 -1\n2 0 1\n\n1 so 5\n\nF4:n 1   $ flux\nE4 1e-6 1e-3 0.1 1 20\n"
            "FM4 2 0 -1\nnps 10\n")
    b = {"axis": "energy", "bounds": [1e-3, 20.0], "total": True}
    new, n = rebin.copy_tally(text, 4, "e", library.bin_tokens(b))
    assert n == 14
    assert "F14:n 1" in new and "FM14 2 0 -1" in new and "E4 1e-6 1e-3 0.1 1 20" in new
    assert any(line.split() == ["E14", "0.001", "20"] for line in new.splitlines())
    assert [t["id"] for t in deck.parse(new)["tallies"]] == [4, 14]
    with pytest.raises(ValueError):
        rebin.copy_tally(text, 24, "e", ["20"])
