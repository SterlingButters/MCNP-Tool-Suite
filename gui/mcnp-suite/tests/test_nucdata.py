import numpy as np
import pytest

from mcnp_suite import deck
from mcnp_suite.nucdata import ace, resolve, xsdir, xsview


@pytest.fixture
def xs(datadir):
    return xsdir.load(str(datadir / "xsdir"))


def mat(text):
    return deck.parse(text)["materials"]


DECK = """t
1 1 -1.0 -1 imp:n=1
2 0 1 imp:n=0

1 so 1

mode n p
{m0}m1 1001 2 8016 1 {kw}
nps 10
"""


def model(kw="", m0=""):
    return deck.parse(DECK.format(kw=kw, m0=m0 + "\n" if m0 else ""))


def test_xsdir_parse(xs, datadir):
    assert xs.datapath == str(datadir)
    assert xs.awr["8000"] == pytest.approx(15.861942)
    assert len(xs.tables) == 11 and not xs.warnings
    h00 = xs.by_name["1001.00c"]                      # '+' continuation joined
    assert h00.ptable and h00.address == 4
    assert h00.temperature_K == pytest.approx(293.6, abs=0.1)
    assert xs.by_name["lwtr.20t"].kind == "thermal S(a,b)"
    assert xs.by_name["1001.80c"].filename == "h1.80c"   # first occurrence wins
    assert [t.lib for t in xs.candidates(1001, ("c",))] == ["80c", "00c", "80c"]


def test_precedence_chain(xs):
    m = model()
    r = resolve.resolve_material(m["materials"][0], m["m0"], m["mode"], xs)
    n = {x["zaid"]: x for x in r["neutron"]}
    assert n["1001"]["table"] == "1001.80c" and n["1001"]["rule"].startswith("first 1001.__c")
    assert [x["key"] for x in r["photon"]] == [1000, 8000]
    assert r["photon"][1]["table"] == "8000.84p"

    m = model(kw="nlib=00c")
    n = resolve.resolve_material(m["materials"][0], m["m0"], m["mode"], xs)["neutron"]
    assert n[0]["table"] == "1001.00c" and n[0]["rule"] == "nlib=00c on M1"
    assert n[1]["status"] == "missing" and n[1]["lib"] == "00c"

    m = model(m0="m0 nlib=00c")
    n = resolve.resolve_material(m["materials"][0], m["m0"], m["mode"], xs)["neutron"]
    assert n[0]["rule"] == "nlib=00c on M0"

    m = deck.parse(DECK.format(kw="nlib=00c", m0="").replace("1001 2", "1001.80c 2"))
    n = resolve.resolve_material(m["materials"][0], m["m0"], m["mode"], xs)["neutron"]
    assert n[0]["table"] == "1001.80c" and n[0]["rule"] == "table identifier on the M card"


def test_photon_is_per_element_and_plib(xs):
    m = model(kw="plib=12p")
    r = resolve.resolve_material(m["materials"][0], m["m0"], m["mode"], xs)["photon"]
    assert r[0]["table"] == "1000.12p" and r[1]["status"] == "missing"
    rows = resolve.resolve_material(model()["materials"][0], {}, ["p"], xs)["photon"]
    assert resolve.element_libraries(rows, xs, resolve.BY_KEY["photon"]) == ["84p"]


def test_ace_headers_and_photo_zeros(xs):
    t = xs.by_name["1001.00c"]
    d = ace.neutron(ace.read(str(xs.file_path(t)), t.address, t.name))   # 2.0.0 header
    assert list(d["total"]) == [31.0, 21.0, 4.1, 0.6]
    t = xs.by_name["8000.84p"]
    p = ace.photoatomic(ace.read(str(xs.file_path(t)), t.address, t.name))  # 2nd table in file
    assert p["pair"][0] == 0.0 and p["pair"][-1] == pytest.approx(16.0)
    assert p["energy"][0] == pytest.approx(1e-3)


def test_ace_reaction_block_fission_and_inelastic(xs):
    t = xs.by_name["92235.80c"]
    d = ace.neutron(ace.read(str(xs.file_path(t)), t.address, t.name))
    assert list(d["fission"]) == [60.0, 25.0, 1.2, 1.5]
    assert d["inelastic"] == pytest.approx([10.0, 3.0, 1.7, 1.49])
    h = xs.by_name["1001.80c"]
    assert "fission" not in ace.neutron(ace.read(str(xs.file_path(h)), h.address, h.name))


BREAK = """t
1 1 -1.0 -1 imp:n=1
2 2 0.08 1 -2 imp:n=1
3 0 2 imp:n=0

1 so 1
2 so 2

mode n p
m1 1001 2 8016 1
m2 8000 1 6000 1
nps 10
"""


def _leaves(xs, mat_id, text=BREAK):
    model = deck.parse(text)
    mat = next(m for m in model["materials"] if m["id"] == mat_id)
    return xsview.constituents(mat, model, xs)


def test_natural_breakout_and_elemental_table(xs):
    leaves, notes = _leaves(xs, 2)
    assert not notes
    by = {l.id: l for l in leaves}
    assert [l.label for l in leaves] == ["O-16", "O-17", "O-18", "C (nat)"]
    assert by["c0:8016"].origin == "natural" and by["c1"].origin == "elemental"
    assert by["c0:8016"].atom_frac == pytest.approx(0.5 * 0.99757)
    assert by["c0:8018"].neutron["status"] == "missing"       # no 8018 table in xsdir
    assert by["c0:8016"].neutron["table"] == "8016.80c"
    assert sum(l.atom_frac for l in leaves) == pytest.approx(1.0)


def test_breakout_inherits_element_suffix(xs):
    leaves, _ = _leaves(xs, 2, BREAK.replace("m2 8000 1", "m2 8000.80c 1"))
    assert [l.neutron["rule"] for l in leaves[:2]] == ["table identifier on the M card"] * 2


def test_number_density_weight_and_atom(xs):
    leaves, _ = _leaves(xs, 1)
    N = xsview.number_densities(leaves, -1.0)
    # water at 1 g/cc: ~0.0669 H and ~0.0334 O atoms/b-cm
    assert N == pytest.approx([0.06687, 0.03343], rel=1e-3)
    assert xsview.number_densities(leaves, 0.1) == pytest.approx([0.1 * 2 / 3, 0.1 / 3])
    assert xsview.number_densities(leaves, None) is None


def test_macroscopic_is_sum_of_N_sigma(xs):
    leaves, _ = _leaves(xs, 1)
    N = xsview.number_densities(leaves, -1.0)
    c = xsview.neutron_curves(leaves, N, xs)
    i = list(c.macro["energy"]).index(1.0)
    assert c.macro["total"][i] == pytest.approx(N[0] * 4.0 + N[1] * 8.0)
    assert c.macro["elastic"][i] == pytest.approx(N[0] * 2.0 + N[1] * 4.0)
    model = deck.parse(BREAK)
    p = xsview.photon_curves(model["materials"][0], model, leaves, N, xs)
    assert [label for _, label, _ in p.micro] == ["H", "O"]
    j = int(np.argmin(np.abs(p.macro["energy"] - 10.0)))
    assert p.macro["pair"][j] == pytest.approx(N[0] * 0.5 + N[1] * 4.0)
    assert p.macro["pair"][0] == 0.0                          # below threshold stays zero


def test_missing_isotope_excluded_from_sigma_with_note(xs):
    leaves, _ = _leaves(xs, 2)
    c = xsview.neutron_curves(leaves, xsview.number_densities(leaves, 0.08), xs)
    assert [label for _, label, _ in c.micro] == ["O-16", "O-17", "C (nat)"]
    assert c.notes == ["no neutron table for O-18 — Σ excludes 0.103 at.%"]


def test_xs_figure_structure(xs):
    """Every trace is a curve (no placeholder legend traces); each nuclide's and each
    material's first curve is its legend entry; line style per reaction."""
    from mcnp_suite.ui import plots
    leaves, _ = _leaves(xs, 1)
    c = xsview.neutron_curves(leaves, xsview.number_densities(leaves, -1.0), xs)
    groups = {lid: label.split("-")[0] for lid, label, _ in c.micro}
    fig = plots.xs_figure(c.micro, [("M1", c.macro)], ["elastic", "total"], "mfp",
                          groups=groups)
    assert all(t["x"] != [None] and len(t["x"]) > 1 for t in fig["data"])
    assert len(fig["data"]) == 2 * 2 + 2
    mix = [t for t in fig["data"] if t.get("yaxis") == "y2"]
    assert [t["meta"] for t in mix] == ["M1 · total", "M1 · elastic"]       # total first
    i = mix[0]["x"].index(1.0)
    assert mix[0]["y"][i] == pytest.approx(1 / c.macro["total"][list(c.macro["energy"]).index(1.0)])
    assert fig["layout"]["yaxis2"]["overlaying"] == "y"
    shown = [t["name"] for t in fig["data"] if t["showlegend"]]
    assert shown == ["H-1", "O-16", "M1"]
    assert {t["line"]["dash"] for t in fig["data"]} == {plots.DASH["total"], plots.DASH["elastic"]}
    only_h = plots.xs_figure([m for m in c.micro if m[1] == "H-1"], [], ["total"], "sigma",
                             groups=groups)
    assert "yaxis2" not in only_h["layout"]
    assert only_h["data"][0]["line"]["color"] == plots.SERIES[0]


def test_shares_and_choices(xs):
    from mcnp_suite.tabs import data_xs
    model = deck.parse(BREAK)
    entries = [{"mat": 1, "rho": -1.0, "cells": [1]}]
    opts, tops, zas = data_xs.choices(model, xs, entries)
    assert zas["1001.80c"] == 1001
    assert [o["value"] for o in opts][:2] == ["1001.80c", "8016.80c"]       # H has most of Σ
    assert "% of Σ in M1" in opts[0]["label"]
    assert tops[(1, -1.0)][0] == "1001.80c"
    assert sum(float(o["label"].split(" · ")[1].split(" %")[0]) for o in opts) == \
        pytest.approx(100, rel=1e-3)


def test_decimate_keeps_peaks():
    from mcnp_suite.ui import plots
    E = np.logspace(-11, 1, 200_000)
    y = np.ones_like(E)
    y[123_456] = 1e4
    Ed, yd = plots.decimate(E, y, bins=500)
    assert len(Ed) <= 1002 and yd.max() == 1e4


def test_inelastic_drops_rounding_residue(xs):
    t = xs.by_name["1001.80c"]
    d = ace.neutron(ace.read(str(xs.file_path(t)), t.address, t.name))
    # fixture: total - elastic - absorption is a real reaction at low E, ~0 nowhere
    assert np.all(d["inelastic"] >= 0)
    raw = d["total"] - d["elastic"] - d["absorption"]
    assert np.all((d["inelastic"] == 0) | (raw > 1e-5 * d["total"]))


def test_missing_reactions_from_mtr(xs):
    model = deck.parse(BREAK.replace("m1 1001 2 8016 1", "m1 1001 2 92235 1"))
    mat = model["materials"][0]
    miss = xsview.missing_reactions(mat, model, xs, [18, 102, 16])
    assert ("92235.80c", 16) in miss and ("92235.80c", 18) not in miss
    assert ("1001.80c", 18) in miss                    # H-1 table has no reaction block
