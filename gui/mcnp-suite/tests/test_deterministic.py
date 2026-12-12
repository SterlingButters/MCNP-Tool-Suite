"""The deck as an S_N problem: mesh, materials, source and tallies taken from the deck,
a forward solve and a CADIS weight-window file."""
import os
import re
from pathlib import Path

import numpy as np
import pytest

from mcnp_suite.runs import deterministic as D

ACE = Path(__file__).resolve().parents[3] / "ordinates" / "tests" / "data"
DECK = (Path(__file__).parent / "gui" / "data" / "he3.i").read_text()
pytestmark = pytest.mark.skipif(not (ACE / "2003.710nc").exists(),
                                reason="needs the ordinates package's test tables")


@pytest.fixture
def xsdir(tmp_path):
    p = tmp_path / "xsdir"
    p.write_text(f"datapath={ACE}\natomic weight ratios\n 2003 2.989032\ndirectory\n"
                 " 2003.71c 2.989032 2003.710nc 0 1 1 0 0 0 2.5301e-08\n")
    return str(p)


def small(mode, tallies):
    s = D.apply_preset(D.defaults(DECK), mode)
    s.update(cells=[10, 10, 10], groups_n=6, thermal_groups=1, pn=1, quadrature="qr2x2",
             extrapolate=False, tallies=tallies, tol=1e-6)
    return s


def test_defaults_and_tally_choices():
    s = D.defaults(DECK)
    assert s["lo"][0] <= -10 and s["lo"][0] >= -13            # the He-3 box, not the sphere
    assert s["hi"][0] >= 10 and max(s["cells"]) <= 80
    ch = {c["value"]: c for c in D.tally_choices(DECK)}
    assert ch[4]["ok"] and ch[5]["ok"] and ch[14]["ok"] and ch[2]["ok"] and ch[1]["ok"]
    bad = DECK.replace("F2:n 5", "F2:n 3")             # a sphere: not a plane
    assert not {c["value"]: c for c in D.tally_choices(bad)}[2]["ok"]


def test_build_materials_source_tallies(xsdir, tmp_path):
    s = dict(small("forward", [4, 5, 14, 1, 2]), lo=[-10.0] * 3, hi=[10.0] * 3)
    b = D.build(DECK, s, xsdir, log=lambda m: None, cache=str(tmp_path / "c"))
    g = b.grid
    assert g.ncell == 1000
    # He-3 everywhere inside the box: one material (+ void and kill rows), no mixtures
    assert b.xs.M == 3 and (g.mat == 0).all()
    assert b.xs.sigma_t[2].min() == D.KILL_SIGMA and not b.xs.sigma_t[1].any()
    assert len(b.sources) == 1 and b.sources[0].kind == "point"
    sp = b.sources[0].spectrum
    assert sp.sum() == pytest.approx(1.0) and sp[:2].sum() == pytest.approx(1.0, abs=0.02)
    kinds = sorted(t.kind for t in b.tallies)
    assert kinds == ["cell", "current", "mesh", "point", "surface"]
    f4 = next(t for t in b.tallies if t.kind == "cell")
    assert set(np.unique(b.cell_of[f4.cells])) == {2}
    # a mesh that pokes out of the geometry: outside = black, boundary voxels mixed
    s2 = dict(s, lo=[-12.0] * 3, hi=[12.0] * 3, cells=[6, 6, 6], sample=3)
    b2 = D.build(DECK, s2, xsdir, log=lambda m: None, cache=str(tmp_path / "c"))
    assert b2.xs.M > 3 and (b2.grid.mat >= 3).any()


def test_forward_and_cadis(xsdir, tmp_path):
    s = small("forward", [4])
    b = D.build(DECK, s, xsdir, log=lambda m: None, cache=str(tmp_path / "c"))
    r = D.run(b, s, log=lambda m: None)
    assert r["converged"] and r["balance"] < 1e-5
    f4 = r["tallies"][0]
    assert f4["value"] > 0 and len(f4["bins"]) == 3          # E4 1e-6 0.1 2
    s = small("cadis", [4])
    b = D.build(DECK, s, xsdir, log=lambda m: None, cache=str(tmp_path / "c"))
    ww = D.ww_path_for(None, str(tmp_path), "cadis")
    c = D.run(b, s, log=lambda m: None, ww_path=ww)
    assert c["path"] == ww and Path(ww).exists()
    assert c["estimate"] == pytest.approx(f4["value"], rel=0.15)
    from mcnp_suite.runs import wwgen
    assert wwgen.file_particles(ww) == [1]
    # the windows as an importance map: the deck's source sees a mean importance of 1
    # (windows are R / φ† per source particle), its energy bins get SB cards
    from mcnp_suite.source import adjoint, sampling
    imp = adjoint.Importance.from_store(c["imp"])
    smp = sampling.sample(DECK, 4000, seed=3)
    assert imp.at(smp.xyz, smp.erg, "n").mean() == pytest.approx(1.0, rel=0.1)
    text, rep = adjoint.bias_sdef(DECK, imp, n=4000)
    assert re.search(r"^SB1 D 0 ", text, re.M | re.I) and "D1 (ERG)" in rep[1]
    two = small("cadis", [4, 5])
    with pytest.raises(ValueError, match="one tally"):
        D.run(D.build(DECK, two, xsdir, log=lambda m: None, cache=str(tmp_path / "c")), two)


def test_arbitrary_source_in_the_solve(xsdir, tmp_path):
    """The Sources tab's arbitrary source as the solve's source: the deck's point source
    written as variables (x = −6, E uniform 0.5 … 2) gives the SDEF's answer (to the point
    source's own treatment: first-collision there, spread over its voxel here)."""
    from mcnp_suite.source import generic as G
    m = [dict(r) for r in G.DEFAULTS]
    for r in m:
        if r["name"] == "x":
            r["rows"] = [{"value": "-6", "p": "1"}]
        if r["name"] == "E":
            r.update(dist="pdf", pdf="1", lo="0.5", hi="2")
    s = small("forward", [4])
    sdef = D.run(D.build(DECK, s, xsdir, log=lambda m: None, cache=str(tmp_path / "c")), s,
                 log=lambda m: None)["tallies"][0]["value"]
    s2 = dict(s, source="arbitrary", arbitrary={"model": m, "particle": "n", "seed": 1})
    b = D.build(DECK, s2, xsdir, log=lambda m: None, cache=str(tmp_path / "c"))
    assert len(b.sources) == 1 and b.sources[0].kind == "density"
    assert b.sources[0].q.astype(bool).sum() == 2           # one voxel, two groups
    assert any("directions are not used" in n for n in b.notes)
    arb = D.run(b, s2, log=lambda m: None)["tallies"][0]["value"]
    assert arb == pytest.approx(sdef, rel=0.2)
    with pytest.raises(ValueError, match="particle p"):
        D.build(DECK, dict(s2, arbitrary=dict(s2["arbitrary"], particle="p")), xsdir,
                log=lambda m: None, cache=str(tmp_path / "c"))


def test_solve_as_a_cluster_job(xsdir, tmp_path):
    """The solve run as a cluster job runs it: dxsolve.py and the job's pickle alone (no
    suite on the path), on two MPI ranks, give the answers and the .ww file of a run
    here."""
    import pickle
    import shutil
    import subprocess
    import sys
    pytest.importorskip("mpi4py")
    exe = shutil.which("mpiexec") or os.path.join(os.path.dirname(sys.executable), "mpiexec")
    if not os.path.exists(exe):
        pytest.skip("mpiexec not found")
    from mcnp_suite.runs import dxsolve
    for mode in ("forward", "cadis"):
        s = small(mode, [4])
        b = D.build(DECK, s, xsdir, log=lambda m: None, cache=str(tmp_path / "c"))
        here = D.run(b, s, log=lambda m: None, ww_path=str(tmp_path / "here.ww"))
        job = tmp_path / mode
        job.mkdir()
        shutil.copy(dxsolve.__file__, job / "dxsolve.py")
        with open(job / "dx_job.pkl", "wb") as fh:
            pickle.dump(dxsolve.job(b, s, "x.ww" if mode == "cadis" else None), fh)
        ordinates = Path(__file__).resolve().parents[3] / "ordinates"
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env.update(PYTHONPATH=str(ordinates), NUMBA_NUM_THREADS="1")
        subprocess.run([exe, "-n", "2", sys.executable, "dxsolve.py", "dx_job.pkl"],
                       cwd=job, env=env, check=True, timeout=600, capture_output=True)
        with open(job / "dx_result.pkl", "rb") as fh:
            there = pickle.load(fh)
        assert there["ranks"] == 2
        if mode == "forward":
            assert there["tallies"][0]["value"] == pytest.approx(here["tallies"][0]["value"],
                                                                 rel=1e-10)
        else:
            assert there["estimate"] == pytest.approx(here["estimate"], rel=1e-10)
            assert (job / "x.ww").read_text() == (tmp_path / "here.ww").read_text()


# ------------------------------------------------------------------ secondary photons
BIG = Path(os.environ.get("ORDINATES_ACE_DIR", "/nonexistent"))
COUPLED = """coupled: a U-235 ball making photons, a void shell where they are counted
1 1 -18.75 -1 imp:n=1 imp:p=1
2 0 1 -2 imp:n=1 imp:p=1
3 0 2 imp:n=0 imp:p=0

1 so 2
2 so 6

mode n p
m1 92235.71c 1
sdef pos=0 0 0 erg=2 par=1
f4:p 2
f14:n 2
nps 1000
"""


@pytest.mark.skipif(not (BIG / "92235.710nc").exists(),
                    reason="set ORDINATES_ACE_DIR to a folder with 92235.710nc")
def test_secondary_photons(tmp_path):
    """A photon response from a neutron source: all of it comes through photons the
    neutrons make, so the births (forward neutron flux × production × photon importance)
    add up to the forward solve's photon tally — exactly, on the same mesh — and to the
    CADIS estimate within the discretisation (25 % here at 8³ voxels; 3 % at 24³ with more
    directions). The breakdown names the U-235 reactions; PIKMT lists them all."""
    xd = tmp_path / "xsdir"
    xd.write_text(f"datapath={BIG}\natomic weight ratios\n 92235 233.0248\ndirectory\n"
                  " 92235.71c 233.0248 92235.710nc 0 1 1 0 0 0 2.5301e-08\n"
                  f" 92000.84p 236.0 {ACE / '12000.84p'} 0 1 1 0 0 0 0\n")
    s = D.apply_preset(D.defaults(COUPLED), "cadis")
    s.update(lo=[-6.0] * 3, hi=[6.0] * 3, cells=[8, 8, 8], groups_n=6, thermal_groups=1,
             groups_p=4, pn=1, quadrature="qr2x2", tallies=[4], tol=1e-6, ww_bins=3)
    b = D.build(COUPLED, s, str(xd), log=lambda m: None, cache=str(tmp_path / "c"))
    assert set(b.xs.particles) == {"n", "p"} and b.tokens == {"92235.71c": "92235.71c"}
    r = D.run(b, s, log=lambda m: None, ww_path=str(tmp_path / "t.ww"))
    head = (tmp_path / "t.ww").read_text().split("\n")
    assert head[0].split()[:3] == ["1", "1", "2"] and head[1].split() == ["3", "3"]
    sec = r["secondary"]
    assert sec["neutron_part"] == 0.0 and sec["photon_part"] > 0
    fwd = D.run(b, dict(s, mode="forward"), log=lambda m: None)
    assert sec["photon_part"] == pytest.approx(fwd["tallies"][0]["value"], rel=1e-5)
    assert sec["photon_part"] == pytest.approx(r["estimate"], rel=0.3)
    assert [m["what"] for m in sec["by_material"]] == ["M1 at -18.75"]
    assert sum(x["share"] for x in sec["by_cell"]) == pytest.approx(1.0, rel=1e-6)
    assert sum(sec["by_n"]) == pytest.approx(1.0, rel=1e-6) and len(sec["by_n"]) == 6
    assert all(x["what"].startswith("92235.71c · ") for x in sec["by_reaction"])
    toks = sec["pikmt"]
    assert toks[0] == "92235.71c" and int(toks[1]) == (len(toks) - 2) // 2 > 1
    pmt = [float(v) for v in toks[3::2]]
    assert max(pmt) == 1.0 and min(pmt) >= 1e-3
    f = r["phi"]["fields"]
    assert f["via"].shape == (512,) and f["births"].max() > 0
    # FW-CADIS on the photons and the neutrons in the shell: the neutron importance is
    # split into its direct part and the part that goes through photons
    s = dict(s, tallies=[4, 14], mode="fw_cadis")
    b = D.build(COUPLED, s, str(xd), log=lambda m: None, cache=str(tmp_path / "c"))
    r = D.run(b, s, log=lambda m: None)
    sec = r["secondary"]
    assert sec["neutron_part"] > 0 and sec["photon_part"] > 0
    via = r["phi"]["fields"]["via"]
    assert 0 <= via.min() and via.max() <= 1 and 0 < via.mean() < 1


LATTICE = """pins in a lattice
1 1 -10 -1 u=1 imp:n=1
2 2 -1 1 u=1 imp:n=1
10 0 -11 12 -13 14 lat=1 u=2 fill=1 imp:n=1
20 0 -21 22 -23 24 -25 26 fill=2 imp:n=1
30 0 #20 imp:n=0

1 cz 0.4
11 px 1
12 px -1
13 py 1
14 py -1
21 px 3
22 px -3
23 py 3
24 py -3
25 pz 1
26 pz -1

m1 92235 1
m2 1001 2 8016 1
F4:n 1
F14:n (1 < 10[0 0 0] < 20)
"""


def test_repeated_structures_sample_the_innermost_cell():
    """A lattice of pins: every pin of the 3 x 3 lattice is cell 1 (u=1), the water around
    them cell 2 — never the lattice or its container; a path tally is refused."""
    import ordinates as od
    from mcnpviz import csg, raytrace
    tracer = raytrace.Tracer(csg.MCNPModel.from_string(LATTICE))
    e = np.linspace(-3, 3, 61)
    grid = od.Grid(e, e, np.array([-0.5, 0.5]))
    cells = D._sample(tracer, grid, 1, lambda *_: None)[:, 0].reshape(60, 60)
    assert set(np.unique(cells)) == {1, 2}
    for x in (-2, 0, 2):                                          # the nine pin centres
        for y in (-2, 0, 2):
            assert cells[int((y + 3) / 0.1), int((x + 3) / 0.1)] == 1
    assert (cells == 1).mean() == pytest.approx(9 * np.pi * 0.4 ** 2 / 36, abs=0.02)
    ch = {c["tally"]: c for c in D.tally_choices(LATTICE)}
    assert ch["F4:n"]["ok"] and not ch["F14:n"]["ok"] and "instances" in ch["F14:n"]["why"]


def _tet_inp(path, shift=(0.0, 0.0, 0.0)):
    """The He-3 box (-10 … 10 cm) as tets in an Abaqus file: mesh cell 1 the box around the
    block, mesh cell 2 the block (x 4 … 8, y and z -2 … 2), in a part placed at ``shift``."""
    import ordinates as od
    e = np.arange(-10.0, 10.01, 2.0)
    m = od.box_mesh(e, e, e)
    c = m.centers
    block = (c[:, 0] > 4) & (c[:, 0] < 8) & (np.abs(c[:, 1]) < 2) & (np.abs(c[:, 2]) < 2)
    out = ["*Part, name=BOX", "*Node"]
    out += [f"{i + 1}, {x - shift[0]:g}, {y - shift[1]:g}, {z - shift[2]:g}"
            for i, (x, y, z) in enumerate(m.points)]
    out.append("*Element, type=C3D4")
    out += [f"{k + 1}, " + ", ".join(str(v + 1) for v in t) for k, t in enumerate(m.tets)]
    for name, sel in (("SET_STATISTIC_001", ~block), ("SET_STATISTIC_002", block)):
        ids = np.flatnonzero(sel) + 1
        out.append(f"*Elset, elset={name}")
        out += [", ".join(map(str, ids[i:i + 16])) for i in range(0, len(ids), 16)]
    out += ["*End Part", "*Assembly, name=A", "*Instance, name=BOX-1, part=BOX",
            "*End Instance", "*End Assembly"]
    path.write_text("\n".join(out) + "\n")
    return int(block.sum()), len(m.tets)


TET_DECK = """He-3 on tets
1  0 -1 fill=1 (3 0 0) imp:n=1 $ holds the mesh (moved back by 3 cm)
3  0  1 -3 imp:n=1
4  0  3 imp:n=0
11 1 -0.4 0 u=1 imp:n=1 $ He-3 around the block
12 1 -0.4 0 u=1 imp:n=1 $ the block
13 0 0 u=1 imp:n=1 $ background

1  rpp -10 10 -10 10 -10 10
3  so 30

mode n
sdef pos=-6 0 0 erg=d1
si1 h 0.5 2
sp1 0 1
m1  2003 1
F4:n 12
E4  1e-6 0.1 2
FMESH14:n origin=-10 -10 -10 imesh=10 iints=4 jmesh=10 jints=4 kmesh=10 kints=4
F2:n 5
embed1 meshgeo=abaqus mgeoin=box.inp length=1.0 background=13 matcell=1 11 2 12
nps 1e6
"""


def test_a_deck_s_tet_mesh_solved_as_it_is(xsdir, tmp_path):
    nb, nt = _tet_inp(tmp_path / "box.inp", shift=(3.0, 0.0, 0.0))
    deck = TET_DECK.replace("F2:n 5", "F2:n 1")
    assert D.has_tets(deck) and not D.has_tets(DECK)
    s = dict(small("forward", [4, 14, 2]), geometry="tets", folder=str(tmp_path),
             scheme_tets="ld", lo=[-10.0] * 3, hi=[10.0] * 3, cells=[10, 10, 10])
    b = D.build(deck, s, xsdir, log=lambda m: None, cache=str(tmp_path / "c"))
    assert b.grid.kind == "tets" and b.grid.ncell == nt and b.wgrid.ncell == 1000
    assert (b.cell_of == 12).sum() == nb
    lo = b.grid.points.min(0)
    assert np.allclose(lo, -10.0)                          # FILL=1 (3 0 0) put it back
    assert any("surface tallies need the voxel mesh" in n for n in b.notes)
    assert any("around it is vacuum" in n for n in b.notes)
    r = D.run(b, s, log=lambda m: None)
    assert r["converged"] and r["phi"]["shape"] == [10, 10, 10]
    f4 = next(t for t in r["tallies"] if t["tally"].startswith("F4"))
    assert f4["value"] > 0
    # the point source (first-collision source on both) and a volume source: the same
    # problem on voxels and on tets (F4 on the block)
    sv = dict(small("forward", [4]), lo=[-10.0] * 3, hi=[10.0] * 3, cells=[10, 10, 10])
    rp = D.run(D.build(DECK, sv, xsdir, log=lambda m: None, cache=str(tmp_path / "c")), sv,
               log=lambda m: None)
    assert f4["value"] == pytest.approx(rp["tallies"][0]["value"], rel=0.08)
    vol = ("sdef x=d2 y=d3 z=d4 erg=d1\nsi2 h -10 -2\nsp2 0 1\nsi3 h -10 10\nsp3 0 1\n"
           "si4 h -10 10\nsp4 0 1")
    rv = D.run(D.build(DECK.replace("sdef pos=-6 0 0 erg=d1", vol), sv, xsdir,
                       log=lambda m: None, cache=str(tmp_path / "c")), sv, log=lambda m: None)
    st = dict(s, tallies=[4])
    rt = D.run(D.build(deck.replace("sdef pos=-6 0 0 erg=d1", vol), st, xsdir,
                       log=lambda m: None, cache=str(tmp_path / "c")), st, log=lambda m: None)
    assert rt["tallies"][0]["value"] == pytest.approx(rv["tallies"][0]["value"], rel=0.05)
    # CADIS: the windows on the rectangular mesh
    sc = dict(s, mode="cadis", tallies=[4])
    sc = D.apply_preset(sc, "cadis") | {"geometry": "tets", "folder": str(tmp_path),
                                         "tallies": [4], "groups_n": 6, "thermal_groups": 1,
                                         "pn": 1, "quadrature": "qr2x2", "cells": [10] * 3,
                                         "lo": [-10.0] * 3, "hi": [10.0] * 3}
    ww = D.ww_path_for(None, str(tmp_path), "cadis")
    c = D.run(D.build(deck, sc, xsdir, log=lambda m: None, cache=str(tmp_path / "c")), sc,
              log=lambda m: None, ww_path=ww)
    # (the estimate is the adjoint flux at the source point: with the block's response as
    # a volume adjoint source and only qr2x2 that flux has ray effects of its own, ±20 %)
    assert Path(ww).exists() and c["estimate"] == pytest.approx(f4["value"], rel=0.25)


def test_the_solve_as_a_cluster_job(xsdir, tmp_path):
    """The Run tab's cluster jobs copy runs/dxsolve.py and a pickle of the problem to the
    job folder and run ``python dxsolve.py job.pkl`` there (no suite, no Dash): its
    result is the same solve's."""
    import pickle
    import shutil
    import subprocess
    import sys
    from mcnp_suite.runs import dxsolve
    s = small("cadis", [4])
    b = D.build(DECK, s, xsdir, log=lambda m: None, cache=str(tmp_path / "c"))
    here = D.run(b, s, log=lambda m: None, ww_path=str(tmp_path / "here.ww"))
    job = tmp_path / "job"
    job.mkdir()
    with open(job / "dx_job.pkl", "wb") as fh:
        pickle.dump(dxsolve.job(b, s, "there.ww"), fh)
    shutil.copy(dxsolve.__file__, job / "dxsolve.py")
    ordinates = Path(__file__).resolve().parents[3] / "ordinates"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ordinates)] + sys.path)}
    r = subprocess.run([sys.executable, "dxsolve.py", "dx_job.pkl"], cwd=job, env=env,
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "solving on 1 rank(s)" in r.stdout and "done in" in r.stdout
    with open(job / "dx_result.pkl", "rb") as fh:
        there = pickle.load(fh)
    assert there["ranks"] == 1 and (job / "there.ww").exists()
    assert there["estimate"] == pytest.approx(here["estimate"], rel=1e-9)
