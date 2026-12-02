"""Collapse of continuous-energy ACE tables to multigroup data: kinematics against brute
force, real tables against their own point data and known physics, materials."""
import math
import os

import numpy as np
import pytest

import ordinates as od
from ordinates import ace, collapse as C

DATA = os.path.join(os.path.dirname(__file__), "data")
BIG = os.environ.get("ORDINATES_ACE_DIR", "")
needs_big = pytest.mark.skipif(not os.path.exists(os.path.join(BIG, "92235.710nc")),
                               reason="set ORDINATES_ACE_DIR to a folder with 92235.710nc")


class Isotropic:
    iso = True

    def pdf(self, E, mu):
        return np.full_like(mu, 0.5)


@pytest.mark.parametrize("A", [0.9992, 11.9, 236.0])
def test_two_body_kinematics_against_brute_force(A):
    b = od.neutron_groups(14, top=10, thermal=1e-4)
    E = np.array([3.0, 0.02])
    sh = C._two_body(E, E * (A / (A + 1)) ** 2, A, Isotropic(), b, 3)
    mc = (np.arange(400_000) + 0.5) / 200_000 - 1            # CM cosines, evenly
    for k, e in enumerate(E):
        ep, ml = C._to_lab(np.full_like(mc, e * (A / (A + 1)) ** 2), mc, e, A)
        ref = C._deposit(ep, np.full(mc.size, 1 / mc.size), ml, b, 3)
        assert np.abs(sh[k] - ref).max() < 2e-5
        assert sh[k, 0].sum() == pytest.approx(1)
        assert sh[k, 1].sum() == pytest.approx(2 / (3 * A), rel=1e-5)   # mean lab cosine
    # hydrogen reaches every lower group in one collision; uranium barely leaves its own
    g = int(np.argmax(sh[0, 0]))
    assert (sh[0, 0, g:] > 0).all() if A < 2 else sh[0, 0, g] > 0.9


def test_he3_against_its_own_table():
    t = ace.read(os.path.join(DATA, "2003.710nc"))
    assert t.name == "2003.710nc" and t.awr == pytest.approx(2.989032)
    b = od.neutron_groups(30)
    m = C.collapse_neutron(t, b, L=3, thermal="rest")       # (the table and kinematics)
    nes = t.nxs[3]
    E, tot, el = (t.block(t.jxs[1] + k * nes, nes) for k in (0, 1, 3))
    W = C.standard_weight(t.temperature)
    for g in range(30):
        x = np.unique(np.concatenate([np.geomspace(b[g + 1], b[g], 4000),
                                      E[(E > b[g + 1]) & (E < b[g])]]))
        num = np.trapezoid(np.interp(x, E, tot) * W(x), x) / np.trapezoid(W(x), x)
        assert m.total[g] == pytest.approx(num, rel=2e-3)
        nel = np.trapezoid(np.interp(x, E, el) * W(x), x) / np.trapezoid(W(x), x)
        assert m.scatter[0, g].sum() == pytest.approx(nel, rel=2e-3)   # only elastic scatters
    assert (m.absorption > 0).all()                          # (n,p) and (n,d)
    low = slice(10, 29)                                      # isotropic in the CM below ~50 keV
    mubar = m.scatter[1, low].sum(1) / m.scatter[0, low].sum(1)
    assert mubar == pytest.approx(2 / (3 * t.awr), rel=2e-3)
    assert (m.scatter[1, 2].sum() / m.scatter[0, 2].sum()) > 0.4      # forward at MeV energies
    assert np.triu(m.scatter[0], 0).sum() == pytest.approx(m.scatter[0].sum())   # no upscatter
    assert m.scatter[0, 29, 29] == pytest.approx(m.scatter[0, 29].sum())
    # thermal group: the 1/v absorber averaged over a Maxwellian (and the 1/E tail to 0.625 eV)
    assert 2000 < m.total[29] < 5330


def test_slowing_down_lethargy_gain():
    """Mean lethargy gain per elastic collision, xi = 1 + alpha ln(alpha) / (1 - alpha)."""
    t = ace.read(os.path.join(DATA, "2003.710nc"))
    b = od.lethargy_groups(240, 1e-3, 1e-7)                  # fine groups, isotropic-CM range
    m = C.collapse_neutron(t, b, L=0, W=C.flat_lethargy)
    u = -np.log(np.sqrt(b[1:] * b[:-1]))
    g = 60
    p = m.scatter[0, g] / m.scatter[0, g].sum()
    A = t.awr
    alpha = ((A - 1) / (A + 1)) ** 2
    xi = 1 + alpha * math.log(alpha) / (1 - alpha)
    assert (p * (u - u[g])).sum() == pytest.approx(xi, rel=0.01)
    assert p[u - u[g] > -math.log(alpha) + 0.03].sum() < 1e-12       # nothing below alpha E


def test_photon_tables_both_layouts():
    b = od.photon_groups(18)
    assert 0.512 in b
    old = C.collapse_photon(ace.read(os.path.join(DATA, "1000.01p")), b, L=5)
    new = C.collapse_photon(ace.read(os.path.join(DATA, "1000.12p")), b, L=5)
    mid = np.sqrt(b[1:] * b[:-1])
    g1 = int(np.argmin(np.abs(mid - 1.0)))
    # Klein-Nishina per electron: 0.2112 b at 1 MeV, 0.2866 b at 0.5 MeV
    assert 0.2112 < new.total[g1] < 0.26
    hi = (mid > 0.05) & (mid < 10)
    assert old.total[hi] == pytest.approx(new.total[hi], rel=0.02)
    assert old.scatter[1][hi].sum(1) == pytest.approx(new.scatter[1][hi].sum(1), rel=0.03)
    mubar = new.scatter[1].sum(1) / new.scatter[0].sum(1)
    up = mubar[(mid > 0.1) & (mid < 3)][::-1]                 # the Compton range (below:
    assert (np.diff(up) > 0).all() and up[-1] > 0.4           # coherent; above: pairs)
    assert new.absorption[g1] == pytest.approx(0, abs=1e-5)          # hydrogen at 1 MeV
    assert np.tril(new.scatter[0], -1).sum() == 0                    # photons only lose energy
    mg = C.collapse_photon(ace.read(os.path.join(DATA, "12000.84p")), b, L=3)
    assert mg.total[g1] == pytest.approx(12 * new.total[g1], rel=0.02)   # Z electrons
    assert mg.absorption[0] < 0 < mg.absorption[-1]          # pair production; photoelectric
    g511 = int(np.argmax(mg.scatter[0, 0]))
    assert b[g511] == 0.512 or b[g511 + 1] < 0.511 < b[g511]


def test_library_material_and_a_balanced_solve(tmp_path):
    lib = od.Library(tables={"2003.71c": os.path.join(DATA, "2003.710nc")},
                     cache=str(tmp_path))
    lib.groups(neutron=od.neutron_groups(12), pn=1)
    gas = lib.material("He-3", {"2003.71c": 1.0}, density=-0.05)
    n = gas.atoms["2003.71c"]
    assert n == pytest.approx(0.05 * 0.602214076 / (2.989032 * 1.00866491595), rel=1e-9)
    assert lib.material("He-3", {"2003.71c": -1.0}, density=n).atoms["2003.71c"] == pytest.approx(n)
    xs = lib.build([gas])
    assert xs.G == 12 and xs.L == 1 and xs.particles == ["n"] * 12 and not xs.fissile
    assert os.listdir(tmp_path)                               # cached
    lib2 = od.Library(tables={"2003.71c": os.path.join(DATA, "2003.710nc")}, cache=str(tmp_path))
    lib2.groups(neutron=od.neutron_groups(12), pn=1)
    assert lib2.build([gas]).sigma_s == pytest.approx(xs.sigma_s)    # from the cache
    e = np.linspace(0, 20, 11)
    src = np.zeros((12, 1000))
    src[1, 444] = 1.0
    s = od.solve(od.Problem(od.Grid(e, e, e), xs, od.make_quadrature("s4"), source=src),
                 tol=1e-8)
    b = s.balance
    assert b["relative"] < 1e-6 and b["absorption"] > 0 and b["leakage"] > 0
    assert b["source"] == pytest.approx(b["absorption"] + b["leakage"], rel=1e-6)
    assert s.scalar()[11].max() > 0                           # neutrons reach thermal


@needs_big
def test_heu_multiplication_and_coupled_photons():
    lib = od.Library(tables={"92235.71c": os.path.join(BIG, "92235.710nc"),
                             "92238.69c": os.path.join(BIG, "92238.69c"),
                             "92000.84p": os.path.join(DATA, "12000.84p")})   # (stand-in Z)
    lib.groups(neutron=od.neutron_groups(30), photon=od.photon_groups(12), pn=1)
    heu = lib.material("HEU", {"92235.71c": 0.93, "92238.69c": 0.07}, density=-18.75)
    xs = lib.build([heu])
    assert xs.G == 42 and xs.particles.count("p") == 12
    St, S0 = xs.sigma_t[0, :30], xs.sigma_s[0, 0, :30, :30]
    k = np.abs(np.linalg.eigvals(np.linalg.solve(
        np.diag(St) - S0.T, np.outer(xs.chi[0, :30], xs.nu_sigma_f[0, :30])))).max()
    assert 2.2 < k < 2.35                                     # k-infinity of HEU metal
    assert xs.chi[0].sum() == pytest.approx(1) and xs.sigma_s[0, 0, :30, 30:].sum() > 0
    assert xs.sigma_s[0, 0, 30:, :30].sum() == 0              # photons make no neutrons
    e = np.linspace(-3, 3, 9)
    src = np.zeros((42, 8, 8, 8))
    src[2, 3:5, 3:5, 3:5] = 1.0
    s = od.solve(od.Problem(od.Grid(e, e, e), xs, od.make_quadrature("s4"),
                            source=src.reshape(42, -1)), groups="krylov", tol=1e-7)
    b = s.balance
    assert s.converged and np.abs(b["group"]["residual"]).max() < 1e-5 * b["source"]
    M = 1 + b["production"] / b["source"]
    assert 1.5 < M < 3.5                                      # subcritical multiplication
    assert s.scalar()[30:].sum() > 0                          # photons from fission/capture


# ------------------------------------------------------------------ thermal scattering
KT = 2.53e-8


@pytest.mark.parametrize("A", [1.0, 3.0, 12.0, 236.0])
def test_free_gas_kernel(A):
    """Detailed balance, Wigner-Wilkins for A = 1, Maxwellian equilibrium, and the
    target-at-rest limit far above kT."""
    e = np.array([0.3, 1.0, 2.5, 7.0, 20.0]) * KT
    k = np.array([[C.free_gas_density(a, b, A, KT) for b in e] for a in e])
    m = e * np.exp(-e / KT)
    F = m[:, None] * k
    assert F == pytest.approx(F.T, rel=1e-9)                 # M(E) k(E->E') = M(E') k(E'->E)
    if A == 1.0:
        from scipy.special import erf
        assert k[3, 1] == pytest.approx(erf(np.sqrt(e[1] / KT)) / e[3], rel=1e-12)
        assert k[1, 3] == pytest.approx(np.exp((e[1] - e[3]) / KT) * erf(1.0) / e[1], rel=1e-12)
    bb = np.geomspace(2e-6, 1e-10, 31)
    G = bb.size - 1
    P = np.zeros((G, G))
    xg, wg = np.polynomial.legendre.leggauss(6)
    from scipy.special import erf
    for g in range(G):                                       # Maxwellian collision rates
        ee = 0.5 * (bb[g] + bb[g + 1]) + 0.5 * (bb[g] - bb[g + 1]) * xg
        x = np.sqrt(A * ee / KT)
        sig = (1 + 1 / (2 * x * x)) * erf(x) + np.exp(-x * x) / (x * np.sqrt(np.pi))
        P[g] = (ee * np.exp(-ee / KT) * wg * sig) @ C.free_gas(ee, A, KT, bb, 0)[:, 0] \
            * 0.5 * (bb[g] - bb[g + 1])
    assert abs(P - P.T).max() < 2e-4 * P.max()
    K = P / P.sum(1, keepdims=True)
    w, v = np.linalg.eig(K.T)
    r = np.abs(v[:, np.argmax(w.real)].real)
    ok = P.sum(1) > 1e-3 * P.sum(1).max()
    assert (r / r.sum())[ok] == pytest.approx((P.sum(1) / P.sum())[ok], rel=0.02)
    hot = np.array([300 * KT])                               # far above kT: target at rest
    bh = np.geomspace(2e-5, 1e-9, 21)
    fg = C.free_gas(hot, A, KT, bh, 1)[0]
    rest = C._two_body(hot, hot * (A / (A + 1)) ** 2, A, Isotropic(), bh, 1)[0]
    assert C.free_gas(hot, A, KT, bb, 0)[0, 0].sum() == pytest.approx(1)   # (off the top)
    if A <= 12:                    # (a heavy nucleus still Doppler-broadens E' at 300 kT)
        assert np.abs(fg[0] - rest[0]).max() < 0.03
    assert fg[1].sum() == pytest.approx(rest[1].sum(), abs=0.02)


def test_free_gas_gives_upscatter_and_a_balanced_coupled_solve():
    t = ace.read(os.path.join(DATA, "2003.710nc"))
    b = od.neutron_groups(16, thermal_groups=6)
    assert b.size == 17 and (np.diff(b) < 0).all() and b[10] == 6.25e-7
    rest = C.collapse_neutron(t, b, L=1, thermal="rest")
    gas = C.collapse_neutron(t, b, L=1)
    assert rest.total == pytest.approx(gas.total, rel=1e-12)       # same reaction rates
    assert rest.scatter[0].sum(1) == pytest.approx(gas.scatter[0].sum(1), rel=1e-9)
    assert np.tril(rest.scatter[0], -1).sum() == 0
    up = np.tril(gas.scatter[0], -1).sum(1) / gas.scatter[0].sum(1)
    assert up[11] > 0.01 and up[12:15].min() > 0.2 and up[:8].max() < 1e-6   # near thermal
    assert any("free-gas" in n for n in gas.notes)
    # a scatterer with the He-3 kernel but little absorption: upscatter iterations
    st = gas.scatter[0].sum(1) * 1.002
    xs = od.MGXS(st[None], gas.scatter[None], bounds=b)
    e = np.linspace(0, 6, 7)
    g = od.Grid(e, e, e)
    src = np.zeros((16, g.ncell))
    src[9, :36] = 1
    p = od.Problem(g, xs, od.make_quadrature("s4"), source=src)
    kw = dict(tol=1e-7, max_iter=5000, max_outer=3000)
    kr = od.solve(p, groups="krylov", **kw)
    tg = od.solve(p, groups="gs", two_grid=True, **kw)
    gs = od.solve(p, groups="gs", **kw)
    assert kr.balance["relative"] < 1e-5 and tg.converged
    assert tg.balance["absorption"] == pytest.approx(kr.balance["absorption"], rel=1e-4)
    assert tg.iterations["outer"] <= gs.iterations["outer"]
    assert kr.scalar()[11:].sum() > 0                               # a thermal spectrum


def test_thermal_table_discrete_format_and_library_plumbing(tmp_path):
    t = ace.read(os.path.join(DATA, "d-lid.10t"))
    th = C.Thermal(t)
    assert th.ifeng == 1 and th.nieb == 20 and th.nil == 19 and th.el[0] == "coherent"
    assert th.emax == pytest.approx(9.85e-6) and (th.sig > 0).all()
    bb = np.geomspace(th.emax, 1e-10, 25)
    for e in (1e-8, 1e-7, 2e-6):
        s = th.shape(e, bb, 2)
        assert s[0].sum() == pytest.approx(1) and (s[0] >= 0).all() and abs(s[1].sum()) < 1
    assert th.shape(2e-9, bb, 0)[0][bb[1:] > 4e-9].sum() > 0.5      # cold neutrons gain energy
    el = th.elastic(np.array([1e-9, 1e-7, 2e-5]))
    assert el[0] == 0 and el[1] > 0 and el[2] == 0                   # Bragg edges; cut-off
    f = th.elastic_moments(1e-7, 3)
    assert f[0] == pytest.approx(1) and (np.abs(f) <= 1 + 1e-12).all()
    # in a material: bound scattering replaces the free-atom elastic below the cut-off
    lib = od.Library(tables={"2003.71c": os.path.join(DATA, "2003.710nc"),
                             "d-lid.10t": os.path.join(DATA, "d-lid.10t")})
    lib.groups(neutron=od.neutron_groups(14, thermal_groups=5), pn=1)
    free = lib.build([lib.material("free", {"2003.71c": 1.0}, -0.01)])
    m = lib.material("bound", {"2003.71c": 1.0}, -0.01, sab={"2003.71c": "d-lid.10t"})
    bound = lib.build([m])
    assert any("bound-atom scattering below 9.85 eV from d-lid.10t" in n for n in m.notes)
    assert bound.sigma_s[0, 0, :7] == pytest.approx(free.sigma_s[0, 0, :7])   # above: same
    assert not np.allclose(bound.sigma_s[0, 0, 10:], free.sigma_s[0, 0, 10:])
    assert (bound.sigma_a[0] > 0).all()                               # He-3 still absorbs
    assert bound.sigma_a[0, 3] == pytest.approx(free.sigma_a[0, 3], rel=1e-9)


def test_lump_formulas():
    assert od.mean_chord(np.pi * 0.5 ** 2 * 10, 2 * np.pi * 0.5 * 10) == pytest.approx(1.0)  # d
    assert od.escape_cross_section(2.0, bell=1.0) == pytest.approx(0.5)        # Wigner: 1 / l
    assert od.escape_cross_section(2.0, dancoff=1.0) == 0                      # fully shadowed
    a = od.escape_cross_section(1.0, 0.0), od.escape_cross_section(1.0, 0.5)
    assert a[0] == pytest.approx(1.16) and 0 < a[1] < a[0]


@needs_big
def test_self_shielding_of_u238_against_known_resonance_integrals():
    """Absorption resonance integral of U-238 between 0.625 eV and 100 keV: 275 - 280 b
    at infinite dilution; for metal lumps Hellstrand's fit 2.95 + 25.8 sqrt(S/M) b."""
    b = od.neutron_groups(30)
    sel = (b[:-1] <= 0.1) & (b[1:] >= 6.25e-7)
    du = np.log(b[:-1] / b[1:])

    def integral(shield, **kw):
        lib = od.Library(tables={"92238.69c": os.path.join(BIG, "92238.69c")})
        lib.groups(neutron=b, pn=0, self_shielding=shield)
        m = lib.material("u", {"92238.69c": 1.0}, -19.0, **kw)
        xs = lib.build([m])
        return ((xs.sigma_a[0] / m.atoms["92238.69c"]) * du)[sel].sum(), m

    dilute, _ = integral("none")
    bulk, mb = integral("mixture")
    rod, _ = integral("mixture", mean_chord=1.0)
    packed, _ = integral("mixture", mean_chord=1.0, dancoff=0.6)
    foil, _ = integral("mixture", mean_chord=0.01)
    assert dilute == pytest.approx(277, rel=0.02)
    assert bulk < packed < rod < foil < dilute and bulk < 0.06 * dilute
    hellstrand = lambda chord: 2.95 + 25.8 * np.sqrt(4 / (chord * 19.0))
    assert rod == pytest.approx(hellstrand(1.0), rel=0.2)
    assert foil == pytest.approx(hellstrand(0.01), rel=0.2)
    note = [n for n in mb.notes if "unresolved" in n]
    assert note and "probability tables" in note[0]


@needs_big
def test_bound_hydrogen_kernel_reaches_a_maxwellian():
    path = os.path.join(BIG, "h-h2o.40t")
    if not os.path.exists(path):
        pytest.skip("no h-h2o.40t")
    th = C.Thermal(ace.read(path))
    assert th.ifeng == 2 and np.interp(2.53e-8, th.E, th.sig) == pytest.approx(51.7, rel=0.02)
    bb = np.geomspace(2e-6, 1e-10, 21)
    P = np.zeros((20, 20))
    xg, wg = np.polynomial.legendre.leggauss(8)
    for g in range(20):
        for ee, ww in zip(0.5 * (bb[g] + bb[g + 1]) + 0.5 * (bb[g] - bb[g + 1]) * xg, wg):
            P[g] += ww * ee * np.exp(-ee / th.kT) * np.interp(ee, th.E, th.sig) \
                * th.shape(ee, bb, 0)[0] * 0.5 * (bb[g] - bb[g + 1])
    K = P / P.sum(1, keepdims=True)
    w, v = np.linalg.eig(K.T)
    r = np.abs(v[:, np.argmax(w.real)].real)
    ok = P.sum(1) > 1e-3 * P.sum(1).max()
    assert (r / r.sum())[ok] == pytest.approx((P.sum(1) / P.sum())[ok], rel=0.06)
    lo, hi = th.shape(2.53e-8, bb, 1)[1].sum(), th.shape(1e-6, bb, 1)[1].sum()
    assert 0.1 < lo < 0.3 < hi < 0.667                      # bound: less forward than free H


def test_reaction_responses_and_heating(tmp_path):
    """Tally responses from the tables: the partial reactions add up to their sums, the
    heating is the table's, and the Library hands them out over the coupled groups."""
    t = ace.read(os.path.join(DATA, "2003.710nc"))
    nb = od.neutron_groups(12, thermal_groups=2)
    m = C.collapse_neutron(t, nb, 1)
    r = m.responses
    parts = sum(r[k] for k in r if k.isdigit() and 102 <= int(k) <= 117)
    assert parts == pytest.approx(r["101"], rel=1e-6)
    assert r["1"] == pytest.approx(m.total)
    # He-3(n,p): 0.764 MeV per reaction goes into heating at thermal energies
    assert r["heating"][-1] / r["103"][-1] == pytest.approx(0.764, rel=0.01)
    lib = od.Library(tables={"2003.71c": os.path.join(DATA, "2003.710nc"),
                             "1000.12p": os.path.join(DATA, "1000.12p")}, cache=str(tmp_path))
    lib.groups(nb, od.photon_groups(6), pn=1)
    gas = lib.material("He-3", {"2003.71c": 1.0}, density=-0.05)
    assert gas.density == pytest.approx(0.05)
    xs = lib.build([gas])
    assert xs.heating.shape == (1, 18) and (xs.heating[0, :12] > 0).all()
    np_ = lib.response("2003.71c", 103, gas)
    assert np_.shape == (18,) and (np_[12:] == 0).all() and np_[-7] > 0
    with pytest.raises(KeyError):
        lib.response("2003.71c", 18)
    # an absorption tally made from it agrees with the material's own absorption
    a = gas.atoms["2003.71c"] * lib.response("2003.71c", 101, gas)
    assert a[:12] == pytest.approx(xs.sigma_a[0, :12], rel=0.02)
    # cached responses come back
    lib2 = od.Library(tables={"2003.71c": os.path.join(DATA, "2003.710nc")}, cache=str(tmp_path))
    lib2.groups(nb, od.photon_groups(6), pn=1)
    assert lib2.response("2003.71c", 103, gas) == pytest.approx(np_)
