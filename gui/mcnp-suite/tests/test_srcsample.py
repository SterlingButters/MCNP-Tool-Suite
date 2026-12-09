"""The general source read and sampled as the manual says (§5.8.1–5.8.6): the SDEF reader
(sdef.py), the suite's sampler (srcsample.py) checked against the densities it must give,
and MCNP's own points (srcrun.py) through a stand-in MCNP."""
import math
import os
import stat
import sys

import numpy as np
import pytest

from mcnp_suite import jobs
from mcnp_suite.source import mcnp_sample, sampling, sdef

GEO = """t
1 0 -1 imp:n=1
2 0 1 -2 imp:n=1
3 0 2 imp:n=0

1 so 10
2 so 50

"""


def S(data, n=20000, **kw):
    return sampling.sample(GEO + data, n, **kw)


def close(x, want, sigma, k=4.5):
    assert abs(x - want) <= k * sigma, (x, want, sigma)


# ============================================================================ reading
def test_reads_variables_dependence_and_shorthand():
    s = sdef.read(GEO + "mode n p\nsdef cel = d1 pos = fcel = d2 erg d6 tme=(d11<d12<d13) "
                        "par=p\nsi1 l 1 2\nsp1 1 1\nds2 s 20 21\nsi20 l 0 0 0\nsp20 1\n"
                        "si21 l 0 0 5\nsp21 1\nsi6 0.1 3i 0.5\nsp6 0 4r\nsi11 0 1\nsp11 0 1\n"
                        "si12 0 4\nsp12 0 1\nsi13 0 8\nsp13 0 1\nrand gen=2 seed=77\n")
    assert s.vars["CEL"] == sdef.Spec("dist", dist=1)
    assert s.vars["POS"] == sdef.Spec("dep", dist=2, on="CEL")
    assert s.vars["ERG"] == sdef.Spec("dist", dist=6)
    assert s.vars["TME"].chain == (11, 12, 13)
    assert [float(x) for x in s.dists[6].si] == pytest.approx([0.1, 0.2, 0.3, 0.4, 0.5])
    assert s.dists[6].sp == [0, 0, 0, 0, 0]
    assert s.serves[20] == s.serves[21] == "POS" and s.serves[13] == "TME"
    assert s.rand == {"GEN": "2", "SEED": "77"} and s.mode == ["n", "p"]
    assert not s.errors and s.particle_default() == "n"


def test_manual_defaults_for_built_in_functions():
    """§5.8.3.1: SI only for RAD -> SP -21 (a = 2, or 1 with AXS / a surface); SI x for RAD
    -> 0 x, for EXT -> -x x; SP -21 / -31 only for DIR / EXT -> SI 0 1 / -1 1; SB f
    without SP -> SP f."""
    s = sdef.read(GEO + "sdef rad=d1 ext=d2 dir=d3 vec=0 0 1\nsi1 5\nsi2 3\nsp3 -21\n")
    assert s.dists[1].sp_fn == (-21, [2.0]) and s.dists[1].si == ["0.0", "5.0"]
    assert s.dists[2].sp_fn == (-21, [0.0]) and s.dists[2].si == ["-3.0", "3.0"]
    assert s.dists[3].si == ["0.0", "1.0"] and s.dists[3].sp_fn == (-21, [1.0])
    s = sdef.read(GEO + "sdef axs=0 0 1 rad=d1 ext=d2\nsi1 0 2\nsb2 -31 1.5\n")
    assert s.dists[1].sp_fn == (-21, [1.0])
    assert s.dists[2].sp_fn == (-31, [0.0]) and s.dists[2].sb_fn == (-31, [1.5])
    assert s.dists[2].si == ["-1.0", "1.0"]


@pytest.mark.parametrize("cards, says", [
    ("sdef erg=d1\nsi1 1 2\nsp1 1 1 1\n", "first entry of a histogram must be 0"),
    ("sdef erg=d1 tme=d1\nsi1 1 2\nsp1 0 1\n", "used for both"),
    ("sdef erg=d1\nsp1 -21 2\n", "not for ERG"),
    ("sdef erg=d1\nsi1 1 2\nsp1 0 1\nsb1 -3 1 1\n", "only -21 and -31 can bias"),
    ("sdef erg=d4\n", "has no SI, SP or DS card"),
    ("sdef foo=1\n", "not an SDEF keyword"),
    ("sdef pos=0 0\n", "needs 3 numbers"),
])
def test_errors_mcnp_stops_on(cards, says):
    s = sdef.read(GEO + cards)
    assert any(says in e for e in s.errors), s.errors
    with pytest.raises(sampling.SourceError):
        sampling.sample(GEO + cards, 10)


def test_what_the_suite_does_not_sample_is_said():
    s = sdef.read(GEO + "sdef par=sf cel=1\n")
    assert any("PAR=sf" in u for u in s.unsupported)
    r = S("sdef par=sf pos=0 0 0 rad=d1\nsi1 0 10\n", 50)
    assert np.isnan(r.erg).all() and any("PAR=sf" in n for n in r.notes)
    with pytest.raises(sampling.SourceError, match="KSRC"):           # neither SDEF nor KSRC
        sampling.sample("t\n1 0 -1 imp:n=1\n2 0 1 imp:n=0\n\n1 so 1\n\nkcode 100 1 5 10\n",
                        10)


def test_a_kcode_deck_shows_its_ksrc_points():
    deck = ("t\n1 0 -1 imp:n=1\n2 0 1 imp:n=0\n\n1 so 1\n\nkcode 100 1 5 10\n"
            "ksrc 0 0 0  0.5 0 0 $ two\n     0 0.25 -0.25\n")
    r = sampling.sample(deck, 10)
    assert r.origin == "ksrc" and r.n == 3
    assert np.allclose(r.xyz, [[0, 0, 0], [0.5, 0, 0], [0, 0.25, -0.25]])
    assert np.isnan(r.erg).all() and np.allclose(np.linalg.norm(r.uvw, axis=1), 1)
    assert sampling.sample(deck, 2).n == 2 and "2 of 3" in sampling.sample(deck, 2).notes[0]
    with pytest.raises(sampling.SourceError, match="triples"):
        sampling.sample(deck.replace("-0.25", ""), 10)


# ============================================================================ distributions
def test_histogram_bins_and_uniform_within():
    r = S("sdef erg=d1\nsi1 h 0 1 2\nsp1 0 1 3\n")
    close((r.erg > 1).mean(), 0.75, math.sqrt(0.75 * 0.25 / r.n))
    lo = r.erg[r.erg < 1]
    close(lo.mean(), 0.5, 1 / math.sqrt(12 * lo.size))
    assert (r.wgt == 1).all()


def test_cumulative_and_discrete():
    r = S("sdef erg=d1\nsi1 l 1 2 3\nsp1 c 0.2 0.5 1\n")
    for v, p in ((1, 0.2), (2, 0.3), (3, 0.5)):
        close((r.erg == v).mean(), p, math.sqrt(p * (1 - p) / r.n))


def test_bias_keeps_the_weighted_density():
    """SB: sampled by the bias, weighted by true / bias, so weighted counts are the SP
    probabilities (§2.5.5.2)."""
    r = S("sdef erg=d1\nsi1 l 1 2\nsp1 0.9 0.1\nsb1 0.5 0.5\n", 40000)
    close((r.erg == 2).mean(), 0.5, 0.0025)
    assert set(np.round(r.wgt[r.erg == 2], 9)) == {0.2}
    close(r.wgt[r.erg == 2].sum() / r.wgt.sum(), 0.1, 0.004)


def test_linear_interpolated_table():
    r = S("sdef erg=d1\nsi1 a 0 1 2\nsp1 0 1 0\n", 40000)        # a triangle on [0, 2]
    close(r.erg.mean(), 1.0, math.sqrt(1 / 6 / r.n))
    close((r.erg < 0.5).mean(), 0.125, math.sqrt(0.125 * 0.875 / r.n))


@pytest.mark.parametrize("sp, mean", [
    ("-2", 1.5 * 1.2895),                         # Maxwell: 3a/2
    ("-3", 1.5 * 0.965 + 0.965 ** 2 * 2.29 / 4),  # Watt: 3a/2 + a²b/4
    ("-5 1.2", 2 * 1.2),                          # evaporation: 2a
    ("-4 0.3 2", 2.0),                            # Gaussian centred on b
])
def test_built_in_energy_spectra(sp, mean):
    r = S(f"sdef erg=d1\nsp1 {sp}\n", 60000)
    close(r.erg.mean(), mean, r.erg.std() / math.sqrt(r.n))


def test_fusion_gaussian_from_a_temperature():
    """-4 with a = -T (MeV), b = -1: D-T neutrons at 14.05 MeV, FWHM 177 √T(keV) keV."""
    r = S("sdef erg=d1\nsp1 -4 -0.01 -1\n", 60000)
    fwhm = 0.177 * math.sqrt(10.0)
    close(r.erg.mean(), 14.05, 0.01)
    assert r.erg.std() == pytest.approx(fwhm / (2 * math.sqrt(2 * math.log(2))), rel=0.03)


def test_truncated_function_lowers_the_weight():
    """A built-in function cut by its SI range: the weight is the fraction kept (not for
    -21 / -31)."""
    r = S("sdef erg=d1\nsi1 0 1.2895\nsp1 -5 1.2895\n", 2000)
    assert r.erg.max() <= 1.2895
    assert r.wgt == pytest.approx(1 - 2 / math.e, rel=1e-4)       # ∫0^a E e^(-E/a)


def test_time_decay_and_gaussian():
    r = S("sdef tme=d1\nsp1 -7 2\n", 60000)
    close(r.tme.mean(), 2 / math.log(2), r.tme.std() / math.sqrt(r.n))
    r = S("sdef tme=d1\nsp1 -41 2.35482 5\n", 60000)                 # FWHM 2.355: σ = 1
    close(r.tme.mean(), 5, 0.01)
    assert r.tme.std() == pytest.approx(1.0, rel=0.02)


def test_distribution_of_distributions_and_embedded():
    r = S("sdef erg=d1\nsi1 s 2 3\nsp1 1 3\nsi2 l 1\nsp2 1\nsp3 -3\n")
    close((r.erg == 1).mean(), 0.25, math.sqrt(0.25 * 0.75 / r.n))
    # micro pulses (D11: [0, 1) of every 2) inside a macro range D12 of 0..16
    r = S("sdef tme=(d11<d12)\nsi11 0 1 2\nsp11 0 1 0\nsi12 0 16\nsp12 0 1\n")
    assert r.tme.min() >= 0 and r.tme.max() < 16
    assert ((r.tme % 2) < 1).all()
    close((r.tme < 8).mean(), 0.5, 0.01)


# ============================================================================ dependence
def test_dependent_distributions():
    r = S("sdef pos=d1 erg=fpos=d2\nsi1 l -5 0 0 5 0 0\nsp1 0.3 0.7\nds2 s 3 4\n"
          "si3 h 2 10\nsp3 0 1\nsp4 -3\n")
    left = r.xyz[:, 0] < 0
    close(left.mean(), 0.3, math.sqrt(0.21 / r.n))
    assert r.erg[left].min() >= 2 and r.erg[left].max() <= 10
    r = S("sdef erg=d1 tme=ferg=d2\nsi1 h 0 1 2\nsp1 0 1 1\nds2 h 10 20 30\n")
    assert np.allclose(r.tme, 10 + 10 * r.erg)                    # DS H follows the bin
    r = S("sdef cel=d1 erg=fcel=d2 pos=0 0 0 rad=d3\nsi1 l 1 2\nsp1 1 1\nds2 t 2 7.5\n"
          "si3 0 50\n", 4000)
    inner = np.linalg.norm(r.xyz, axis=1) < 10
    assert set(r.erg[~inner]) == {7.5} and set(r.erg[inner]) == {14.0}
    r = S("sdef erg=d1 dir=ferg=d2 vec=0 0 1\nsi1 0 1 2\nsp1 0 1 1\nds2 q 1 3 2 0\n"
          "si3 l 1\nsp3 1\n", 4000)
    assert np.allclose(r.uvw[r.erg <= 1], [0, 0, 1])


# ============================================================================ positions
def test_volume_schemes():
    r = S("sdef pos=1 2 3 rad=d1\nsi1 0 10\n")
    d = np.linalg.norm(r.xyz - [1, 2, 3], axis=1)
    close((d ** 3).mean(), 500.0, 1000 / math.sqrt(12 * r.n))     # uniform in volume
    r = S("sdef pos=0 0 0 axs=0 0 1 rad=d1 ext=d2\nsi1 0 5\nsi2 -3 3\n")
    rho2 = r.xyz[:, 0] ** 2 + r.xyz[:, 1] ** 2
    close(rho2.mean(), 12.5, 25 / math.sqrt(12 * r.n))
    assert -3 <= r.xyz[:, 2].min() and r.xyz[:, 2].max() <= 3
    r = S("sdef x=d1 y=2 z=d2\nsi1 -1 1\nsp1 0 1\nsp2 -41 2.35482 0\n")
    assert (r.xyz[:, 1] == 2).all() and abs(r.xyz[:, 0]).max() <= 1
    assert r.xyz[:, 2].std() == pytest.approx(1.0, rel=0.03)


def test_rejection_and_efficiency():
    r = S("sdef cel=1 x=d1 y=d2 z=d3\nsi1 -10 10\nsp1 0 1\nsi2 -10 10\nsp2 0 1\n"
          "si3 -10 10\nsp3 0 1\n", 20000)
    assert np.linalg.norm(r.xyz, axis=1).max() <= 10
    close(r.efficiency, math.pi / 6, 0.01)
    with pytest.raises(sampling.SourceError, match="EFF"):
        S("sdef cel=1 pos=0 0 0 rad=d1\nsi1 0 1000\n", 3000)


def test_cookie_cutter_and_transform():
    g = ("t\n1 0 -1 imp:n=1\n99 0 -99 imp:n=1\n2 0 1 99 imp:n=0\n\n1 so 50\n"
         "99 rcc 0 0 -1 0 0 2 1\n\n")
    r = sampling.sample(g + "sdef dir=1 vec=0 0 1 x=d1 y=d2 z=0 ccc=99 tr=1\n"
                         "sp1 -41 2.35 0\nsp2 -41 2.35 0\n"
                         "tr1 0.5 0.5 -2 0.4 0.3 0 -0.3 0.4 0\n", 4000)
    # the cut is round in the beam's own frame, then moved and turned (§5.8.6.14)
    local = r.xyz - [0.5, 0.5, -2]
    assert np.hypot(local[:, 0], local[:, 1]).max() <= 1 + 1e-9
    assert np.allclose(r.xyz[:, 2], -2) and np.allclose(r.uvw, [0, 0, 1])
    # the beam's x' axis is (0.8, 0.6, 0) in the real world
    x_aux = np.array([0.8, 0.6, 0])
    assert abs(np.corrcoef(local @ x_aux, r.xyz[:, 0])[0, 1]) > 0.5


def test_surface_sources():
    r = S("sdef sur=2 nrm=-1\n", 20000)
    rad = np.linalg.norm(r.xyz, axis=1)
    assert np.allclose(rad, 50)
    mu = -(r.xyz / rad[:, None] * r.uvw).sum(1)                  # inward cosine law
    assert mu.min() >= 0
    close(mu.mean(), 2 / 3, math.sqrt(1 / 18 / r.n))
    g = "t\n1 0 -5 -6 7 imp:n=1\n2 0 #1 -50 imp:n=1\n3 0 50 imp:n=0\n\n5 cz 3\n6 pz 4\n" \
        "7 pz -4\n50 so 100\n\n"
    r = sampling.sample(g + "sdef sur=6 pos=0 0 4 rad=d1\nsi1 3\n", 10000)
    assert np.allclose(r.xyz[:, 2], 4) and (r.uvw[:, 2] > 0).all()
    close((r.xyz[:, 0] ** 2 + r.xyz[:, 1] ** 2).mean(), 4.5, 9 / math.sqrt(12 * r.n))
    r = sampling.sample(g + "sdef sur=5 pos=0 0 0 axs=0 0 1 rad=3 ext=d1 nrm=-1\n"
                         "si1 -4 4\n", 10000)
    rho = np.hypot(r.xyz[:, 0], r.xyz[:, 1])
    assert np.allclose(rho, 3)
    inward = -(r.xyz[:, 0] * r.uvw[:, 0] + r.xyz[:, 1] * r.uvw[:, 1]) / rho
    close(inward.mean(), 2 / 3, math.sqrt(1 / 18 / r.n))
    g = "t\n1 0 -1 imp:n=1\n3 0 1 imp:n=0\n\n1 sq 1 0.25 0.25 0 0 0 -4 0 0 0\n\n"
    r = sampling.sample(g + "sdef sur=1\n", 20000)
    q = r.xyz
    assert np.allclose(q[:, 0] ** 2 + 0.25 * (q[:, 1] ** 2 + q[:, 2] ** 2), 4)
    # uniform in area on an oblate spheroid (2 along x, 4 across): the caps |x| > 1.8 hold
    # 13.95 % of the area (∫ 2π r ds), where points uniform in direction would give 10 %
    close((np.abs(q[:, 0]) > 1.8).mean(), 0.13953, math.sqrt(0.14 * 0.86 / r.n))


def test_biased_polar_angle_on_a_sphere():
    r = S("sdef sur=1 axs=0 0 1 ext=d1\nsb1 -31 1.5\n", 40000)
    z = r.xyz[:, 2] / 10
    assert z.mean() > 0.3                                          # sampled toward +z
    close((r.wgt * z).sum() / r.wgt.sum(), 0.0, 0.01)              # weighted: uniform


LAT = """lattice of pins
1 0 -1 u=1 imp:n=1
2 0 1 u=1 imp:n=1
10 0 -10 11 -12 13 lat=1 u=2 fill=-1:1 -1:1 0:0 1 8r imp:n=1
20 0 -20 fill=2 imp:n=1
30 0 20 -30 imp:n=1
40 0 30 imp:n=0

1 cz 0.4
10 px 1
11 px -1
12 py 1
13 py -1
20 rpp -3 3 -3 3 -5 5
30 so 100

"""


def test_repeated_structure_paths():
    """§5.8.1.5: positions in the PDS level's coordinates (here each pin's own), lattice
    elements sampled uniformly from the FILL array, or given, or as ranges."""
    r = sampling.sample(LAT + "sdef cel=(1<10<20) pos=0 0 0 axs=0 0 1 rad=d1 ext=d2\n"
                         "si1 0 0.4\nsi2 -5 5\n", 9000)
    ij = np.round(r.xyz[:, :2] / 2).astype(int)
    assert len({tuple(x) for x in ij}) == 9
    counts = np.unique(ij, axis=0, return_counts=True)[1]
    assert counts.min() > 850 and counts.max() < 1150
    assert np.hypot(*(r.xyz[:, :2] - 2 * ij).T).max() <= 0.4 + 1e-9
    r = sampling.sample(LAT + "sdef cel=d3 pos=0 0 0 axs=0 0 1 rad=d1 ext=d2\nsi1 0 0.4\n"
                         "si2 -5 5\nsi3 L (1<10[1 0 0]<20) (1<10[-1:0 1 0]<20)\nsp3 1 1 1\n",
                         3000)
    got = {tuple(x) for x in np.round(r.xyz[:, :2] / 2).astype(int)}
    assert got == {(1, 0), (-1, 1), (0, 1)}


def test_cell_volumes_weight_a_cell_distribution():
    r = S("sdef cel=d1 pos=0 0 0 rad=d2\nsi1 l 1 2\nsp1 v\nsi2 0 50\n", 40000)
    p = 1000 / 125000
    close((np.linalg.norm(r.xyz, axis=1) < 10).mean(), p, math.sqrt(p * (1 - p) / r.n))
    assert any("estimated" in n for n in r.notes)


def test_particles_with_intensities():
    r = S("mode n p h\nsdef par=d1\nsi1 l n p h\nsp1 w 3e9 5e9 2e9\n", 20000)
    for k, p in (("n", 0.3), ("p", 0.5), ("h", 0.2)):
        close((r.par == k).mean(), p, math.sqrt(p * (1 - p) / r.n))
    assert np.allclose(r.wgt, 1e10)                                  # the sum of the W entries


def test_more_particles_keep_the_first_ones():
    a = S("sdef pos=0 0 0 rad=d1 erg=d2\nsi1 0 10\nsp2 -3\n", 1500)
    b = S("sdef pos=0 0 0 rad=d1 erg=d2\nsi1 0 10\nsp2 -3\n", 2600)
    assert np.array_equal(a.xyz, b.xyz[:1500]) and np.array_equal(a.erg, b.erg[:1500])
    c = S("rand seed=12345\nsdef pos=0 0 0 rad=d1 erg=d2\nsi1 0 10\nsp2 -3\n", 1500)
    assert not np.array_equal(a.xyz, c.xyz)


def test_default_source_is_14_mev_isotropic_point():
    r = S("nps 1\n", 4000)
    assert np.allclose(r.xyz, 0) and np.allclose(r.erg, 14)
    assert np.allclose(np.linalg.norm(r.uvw, axis=1), 1)
    assert abs(r.uvw.mean(axis=0)).max() < 0.05


# ============================================================================ MCNP's points
def test_source_only_deck():
    deck = GEO + "mode n p\nsdef erg=d1 tme=d2\nsi1 1 2\nsp1 0 1\nsi2 0 10\nsp2 0 1\n" \
                 "cut:p j 0.01\nnps 1e6\nctme 30\nptrac file=asc event=bnk\nrand seed=5\n"
    out = mcnp_sample.source_deck(deck, 500)
    from mcnp_suite.deck import cardio
    assert cardio.get(out, "NPS") == ["500"] and cardio.get(out, "CTME") is None
    assert cardio.get(out, "PTRAC") == ["FILE=HDF5", "EVENT=SRC"]
    assert cardio.get(out, "CUT:p") == ["10.000001", "0.01"]       # the time only
    assert cardio.get(out, "CUT:n") == ["10.000001"]
    assert cardio.get(out, "RAND") == ["seed=5"]                     # same histories
    with pytest.raises(sampling.SourceError, match="KCODE"):
        mcnp_sample.source_deck(GEO + "kcode 100 1 5 10\nksrc 0 0 0\n", 10)


@pytest.fixture
def fake_mcnp(tmp_path):
    here = os.path.join(os.path.dirname(__file__), "data", "fake_mcnp.py")
    exe = tmp_path / "mcnp6"
    exe.write_text(f"#!/bin/sh\nexec {sys.executable} {here} \"$@\"\n")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return str(exe)


def test_mcnp_points_through_a_stand_in(fake_mcnp, tmp_path, monkeypatch):
    (tmp_path / "deck").mkdir()
    (tmp_path / "deck" / "mesh.inp").write_text("*heading\n")
    deck = GEO + "sdef pos=0 0 0 rad=d1 erg=d2\nsi1 0 10\nsp2 -3\nnps 1e9\n"
    r = mcnp_sample.run(jobs.Job("t"), deck, 300, str(tmp_path / "deck"), fake_mcnp,
                        "/xs/xsdir_mcnp6.3")
    assert r.origin == "mcnp" and r.n == 300
    assert list(r.nps[:3]) == [1, 2, 3] and set(r.par) == {"n"}
    assert np.linalg.norm(r.xyz, axis=1).max() <= 10
    monkeypatch.setenv("FAKE_MCNP_FAIL", "1")
    with pytest.raises(sampling.SourceError, match="bad trouble"):
        mcnp_sample.run(jobs.Job("t"), deck, 30, None, fake_mcnp)


def test_finding_mcnp(fake_mcnp, monkeypatch):
    assert mcnp_sample.find_mcnp(fake_mcnp) == (fake_mcnp, "set in the suite")
    monkeypatch.setenv("MCNP_SUITE_MCNP", fake_mcnp)
    assert mcnp_sample.find_mcnp("") == (fake_mcnp, "$MCNP_SUITE_MCNP")
    path, how = mcnp_sample.find_mcnp("/nowhere/mcnp6")
    assert path is None and "not an executable" in how
