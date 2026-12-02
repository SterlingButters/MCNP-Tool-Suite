"""The RSSA reader / writer against surface sources written by MCNP5, MCNPX and MCNP6
(tests/data/rssa, from PyNE — see NOTICE.txt there)."""
from pathlib import Path

import numpy as np
import pytest

from mcnp_suite.source import rssa

DATA = Path(__file__).parent / "data" / "rssa"
FILES = ["mcnp6_surfsrc.w", "mcnpx_surfsrc.w", "mcnp5_surfsrc.w", "mcnp_surfsrc_onetrack.w"]


@pytest.mark.parametrize("name", FILES)
def test_rewrite_is_byte_identical(name, tmp_path):
    src = DATA / name
    f = rssa.read(src)
    out = rssa.write(tmp_path / name, f.header, f.records, histories=f.header.histories)
    assert Path(out).read_bytes() == src.read_bytes()


@pytest.mark.parametrize("name", FILES)
def test_decode_encode_round_trip(name):
    f = rssa.read(DATA / name)
    d = rssa.decode(f.header, f.records)
    assert np.allclose(d["u"] ** 2 + d["v"] ** 2 + d["w"] ** 2, 1, atol=1e-6)
    back = rssa.encode(f.header, **{k: d[k] for k in ("x", "y", "z", "u", "v", "w", "erg",
                                                      "wgt", "tme")},
                       ptype=d["type"], surface=d["surface"], cosine=d.get("cosine"),
                       history=d["history"], uncollided=d["uncollided"], flags=d["flags"])
    assert np.array_equal(back, f.records)


@pytest.mark.parametrize("name", FILES)
def test_summary_matches_mcnp(name):
    f = rssa.read(DATA / name)
    h = f.header
    mine = rssa.summary(h, f.records)
    theirs = np.frombuffer(h.raw[h.i_summary], "<i4")[-len(mine):]
    assert np.array_equal(mine, theirs)


def test_flavours_and_headers():
    six, x, five = (rssa.read(DATA / n).header for n in FILES[:3])
    assert (six.flavour, x.flavour, five.flavour) == (rssa.MCNP6, rssa.MCNPX, rssa.MCNP5)
    assert six.mipts == rssa.MIPTS6 and six.histories > 0 and six.nwords == 11
    assert all(s.kst in rssa.KST.values() for h in (six, x, five) for s in h.surfaces)


def test_new_header_matches_mcnp6():
    """A header made from scratch has MCNP's own records but the ID text."""
    f = rssa.read(DATA / "mcnp6_surfsrc.w")
    h = f.header
    mine = rssa.new_header(h.surfaces, version="6.0" if h.aids_len == 80 else "6.3")
    a = rssa.header_records(mine, f.records, histories=h.histories)
    b = rssa.header_records(h, f.records, histories=h.histories)
    assert len(a) == len(b) and a[0] == b[0] == rssa.SF
    assert a[2:] == b[2:]
    assert len(a[1]) == len(b[1])


def test_from_scratch_file(tmp_path):
    h = rssa.new_header([rssa.SurfaceRecord(3, rssa.KST["pz"], [2.0])], title="t")
    n = 10
    rec = rssa.encode(h, x=np.zeros(n), y=np.zeros(n), z=np.full(n, 2.0), u=np.zeros(n),
                      v=np.zeros(n), w=np.ones(n), erg=np.full(n, 14.0), ptype=1, surface=3)
    p = rssa.write(tmp_path / "s.w", h, rec)
    assert rssa.is_surface_source(p) and not rssa.is_surface_source(DATA / "NOTICE.txt")
    g = rssa.read(p)
    assert g.header.np1 == -n and len(g.records) == n
    assert len(rssa.header_records(g.header, g.records)[1]) == 8 + 5 + 8 + 19 + 19 + 128 + 4
