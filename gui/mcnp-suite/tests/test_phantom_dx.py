"""The Deterministic Solve's phantom mode: a phantom deck built as a body (its own mesh,
vacuum around it, its F4 the target) and FW-CADIS for it anywhere in a region."""
import os
from pathlib import Path

import numpy as np
import pytest

from mcnp_suite.runs import deterministic as D
from mcnp_suite.runs import dxsolve

ACE = Path(__file__).resolve().parents[3] / "ordinates" / "tests" / "data"
DATA = Path(__file__).parent / "gui" / "data"
DECK = (DATA / "he3.i").read_text()
VEHICLE = (DATA / "vehicle.i").read_text()
pytestmark = pytest.mark.skipif(not (ACE / "2003.710nc").exists(),
                                reason="needs the ordinates package's test tables")


@pytest.fixture
def xsdir(tmp_path):
    p = tmp_path / "xsdir"
    p.write_text(f"datapath={ACE}\natomic weight ratios\n 2003 2.989032\ndirectory\n"
                 " 2003.71c 2.989032 2003.710nc 0 1 1 0 0 0 2.5301e-08\n")
    return str(p)


def settings():
    s = D.apply_preset(D.defaults(DECK), "phantom")
    s.update(cells=[8, 8, 8], lo=[-12.0] * 3, hi=[12.0] * 3, groups_n=6, thermal_groups=1,
             pn=1, quadrature="qr2x2", body_quadrature="qr4x4", body_cells=10, tol=1e-6,
             tallies=[])
    return s


def test_a_phantom_deck_s_targets():
    t = {r["value"]: r for r in D.body_targets(VEHICLE)}
    assert t[4]["ok"] and t[4]["response"] == "DE / DF"
    assert not t[5]["ok"] and "F4" in t[5]["why"]


def test_a_phantom_deck_built_as_a_body(xsdir, tmp_path):
    s = settings()
    bb = D.build_body(VEHICLE, 4, s, xsdir, ["n"], log=lambda m: None,
                      cache=str(tmp_path / "c"))
    g = bb.grid
    # fitted to the hull (10 x 8 x 8 cm), 10 voxels across its longest side
    assert g.x[0] <= -5 and g.x[-1] >= 5 and g.y[0] <= -4 and max(g.nx, g.ny, g.nz) == 10
    assert not bb.sources
    # vacuum around it: no importance-0 absorber anywhere
    kill = bb.materials.index("importance 0")
    assert not np.isin(g.mat, [kill]).any()
    t = bb.tallies[0]
    assert t.kind == "cell" and t.response is not None
    assert set(np.unique(bb.cell_of[t.cells])) == {3}


def test_phantom_windows_for_the_vehicle_anywhere_in_the_void(xsdir, tmp_path):
    s = settings()
    cache = str(tmp_path / "c")
    b = D.build(DECK, s, xsdir, log=lambda m: None, cache=cache)
    bb = D.build_body(VEHICLE, 4, s, xsdir, b.mode, log=lambda m: None, cache=cache)
    prov = D.body_provenance(str(DATA / "vehicle.i"), VEHICLE)
    assert prov["sha"] and prov["revision"] is None
    region = D.placement(b, [3])                    # the void around the He-3 block
    assert region.any() and not region[np.isin(b.cell_of, [1, 2])].any()
    ww = str(tmp_path / "he3.phantom.ww")
    r = dxsolve.phantom(b, [("vehicle", bb, prov)], region, s, log=lambda m: None, ww_path=ww)
    assert r["mode"] == "phantom" and os.path.exists(ww)
    body = r["bodies"][0]
    abar = np.array(body["abar"])
    assert abar.shape == (b.xs.G,) and (abar > 0).all()
    # in a void-filled cabin the target's response per unit fluence is at most its volume
    # times the largest response weight (the hull and the target only take away)
    assert abar.max() <= 8.0 * 1.0 * 1.05
    assert body["A"].shape == (b.xs.G, len(body["dirs"]))
    est = r["phi"]["fields"]["phantom:vehicle"]
    assert (est[~region] == 0).all() and est[region].max() > 0
    assert r["covered"] > 0
