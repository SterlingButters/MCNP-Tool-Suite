"""MCNP surface-source files (WSSA written by SSW, read back by SSR as RSSA).

    read(path)                      -> SurfaceSource (header + raw track records)
    new_header(...)                 a header for MCNP 6.x ("SF_00001"), no template needed
    encode(header, particles)       particle arrays -> raw records for that header's flavour
    write(path, header, records)    the file; counts and summary table recomputed
    decode(header, records)         raw records -> particle arrays

The file is Fortran unformatted sequential: every record is framed by its byte length
(int32 by default; 8-byte markers are recognised). Layout, from LANL's primer (Trahan,
LA-UR-16-20109) and the MCNP 6.3 reader in Kulesza, LA-UR-24-29475, checked here byte by
byte against files written by MCNP6, MCNPX 2.6 and MCNP5 (PyNE's test files):

MCNP6 ("SF_00001", MCNP 6.0 – 6.3, also 6.4):
  1  "SF_00001"
  2  kods(8) vers(5) lods(8) idtm(19) probs(19) aids(80 | 128 from 6.2 on) knod(int32)
       — informational: "filling them with placeholders is sufficient for MCNP" (primer)
  3  np1(int64, < 0: record 4 follows) nrss(int64) nrcd(int32, −11) njsw(int32) niss(int64)
       np1 histories of the writing run (normalisation), nrss tracks, niss histories with
       tracks, njsw surfaces
  4  niwr mipts kjaq (int32) + 17 int32 zeros     cells, particle types (37), facet flag
  5  njsw × [jss (jsq if kjaq) kst n (int32), n coefficients (float64)]
  6  niwr cell records
  7  summary: 8 bytes, then nsl(2 + 4·mipts, njsw + niwr) int32: per surface tracks and
     independent tracks, then per particle type tracks, independent tracks, uncollided
     tracks, uncollided independent tracks (primer); "independent" = the history number
     differs from the previous track's — ``summary`` reproduces real files' tables exactly
  8  nrss × 11 float64: nps wbit wgt erg tme x y z u v surf
       nps     history number, negative when the track is uncollided
       wbit    8 × particle type (MCNP6 numbering, n = 1, p = 2, e = 3 …), the sign is the
               sign of w (w = ±√(1 − u² − v²)); the two lowest bits are flags written 0
       surf    surface number (a facet as a decimal: 4.2 = facet 2 of macrobody 4)
       erg MeV, tme shakes, x y z cm
MCNPX 2.6 / 2.7: one ID record (kods vers lods(28) idtm probs aids knod), counts as five
int32, the same records 4 – 7, tracks of 11: wbit = ±(surface + 10⁶·type) (MCNPX
numbering), the 11th value the cosine to the surface normal. MCNP5: like MCNPX but the
counts as MCNP6 and wbit = ±8·(surface + 10⁶·type). Those two are written only from a
template file (their header is copied).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

MCNP6, MCNPX, MCNP5 = "MCNP6", "MCNPX", "MCNP5"
SF = b"SF_00001"
MIPTS6, MIPTSX = 37, 35

# MCNP6 particle numbering (Table 4.3 order): designator -> type number
PARTICLES6 = {"n": 1, "p": 2, "e": 3, "|": 4, "q": 5, "u": 6, "v": 7, "f": 8, "h": 9,
              "l": 10, "+": 11, "-": 12, "x": 13, "y": 14, "o": 15, "!": 16, "<": 17,
              ">": 18, "g": 19, "/": 20, "z": 21, "k": 22, "%": 23, "^": 24, "b": 25,
              "_": 26, "~": 27, "c": 28, "w": 29, "@": 30, "d": 31, "t": 32, "s": 33,
              "a": 34, "*": 35, "?": 36, "#": 37}
# MCNPX type numbers of the common particles (others: not written)
MCNPX_TYPE = {1: 1, 2: 2, 3: 3, 9: 9, 31: 31, 32: 32, 33: 33, 34: 34}
MCNP5_TYPE = {1: 1, 2: 2, 3: 3}

# Internal surface type numbers (kst) on record 5, for the surfaces written from scratch:
# the mnemonic order of the surface card (PX = 2 and PZ = 4 in MCNP-written files, SO = 5
# in the primer). Coefficients as on the card.
KST = {"p": 1, "px": 2, "py": 3, "pz": 4, "so": 5, "s": 6, "sx": 7, "sy": 8, "sz": 9,
       "c/x": 10, "c/y": 11, "c/z": 12, "cx": 13, "cy": 14, "cz": 15}


@dataclass
class SurfaceRecord:
    id: int
    kst: int
    params: List[float]
    facet: Optional[int] = None


@dataclass
class Header:
    flavour: str
    reclen: int = 4
    kods: str = "mcnp"
    vers: str = "6"
    lods: str = ""
    idtm: str = ""
    probs: str = ""
    aids: str = ""
    knod: int = 1
    aids_len: int = 128
    np1: int = 0                  # signed as in the file
    nrss: int = 0
    nrcd: int = -11               # signed as in the file
    njsw: int = 0
    niss: int = 0
    niwr: int = 0
    mipts: int = MIPTS6
    kjaq: int = 0
    surfaces: List[SurfaceRecord] = field(default_factory=list)
    summary_lead: bytes = b"\0" * 8
    raw: List[bytes] = field(default_factory=list)      # the header records as read
    i_counts: int = 0                                    # their positions in ``raw``
    i_summary: int = 0

    @property
    def histories(self) -> int:
        return abs(self.np1)

    @property
    def nwords(self) -> int:
        return abs(self.nrcd)


@dataclass
class SurfaceSource:
    header: Header
    records: np.ndarray                                  # (nrss, nwords) float64

    def particles(self) -> Dict[str, np.ndarray]:
        return decode(self.header, self.records)


# =============================================================================== reading
def _records(buf: bytes, reclen: int):
    fmt = "<i" if reclen == 4 else "<q"
    i, n = 0, len(buf)
    while i < n:
        if i + reclen > n:
            raise ValueError("truncated file (record marker)")
        ln = struct.unpack_from(fmt, buf, i)[0]
        j = i + reclen + ln
        if ln < 0 or j + reclen > n or struct.unpack_from(fmt, buf, j)[0] != ln:
            raise ValueError(f"bad Fortran record at byte {i}")
        yield buf[i + reclen:j]
        i = j + reclen


def _sniff(buf: bytes) -> Tuple[str, int]:
    for rl in (4, 8):
        fmt = "<i" if rl == 4 else "<q"
        if len(buf) < 3 * rl + 8:
            continue
        first = struct.unpack_from(fmt, buf, 0)[0]
        if first == 8 and buf[rl:rl + 8] == SF:
            return MCNP6, rl
        if first in (163, 167) and 32 <= buf[rl] < 127:
            return MCNPX, rl
        if first == 143 and 32 <= buf[rl] < 127:
            return MCNP5, rl
    raise ValueError("not an MCNP surface source file (WSSA / RSSA)")


def _s(b: bytes) -> str:
    return b.decode("latin1").strip()


def read(path) -> SurfaceSource:
    """A surface-source file (WSSA / RSSA of MCNP 6, 5 or X): its header, surfaces and tracks."""
    with open(path, "rb") as fh:
        buf = fh.read()
    flavour, rl = _sniff(buf)
    recs = list(_records(buf, rl))
    h = Header(flavour=flavour, reclen=rl)
    k = 0
    if flavour == MCNP6:
        k = 1                                   # "SF_00001"
        r = recs[k]
        h.aids_len = len(r) - 63
        h.kods, h.vers, h.lods = _s(r[0:8]), _s(r[8:13]), _s(r[13:21])
        h.idtm, h.probs = _s(r[21:40]), _s(r[40:59])
        h.aids = _s(r[59:59 + h.aids_len])
        h.knod = struct.unpack_from("<i", r, 59 + h.aids_len)[0]
    else:
        r = recs[0]
        ld = 28 if flavour == MCNPX else 8
        h.aids_len = 80
        o = 0
        for name, n in (("kods", 8), ("vers", 5), ("lods", ld), ("idtm", 19),
                        ("probs", 19), ("aids", 80)):
            setattr(h, name, _s(r[o:o + n]))
            o += n
        h.knod = struct.unpack_from("<i", r, o)[0] if len(r) >= o + 4 else 0
    k += 1
    h.i_counts = k
    c = recs[k]
    if flavour == MCNPX:
        h.np1, h.nrss, h.nrcd, h.njsw, h.niss = struct.unpack_from("<5i", c)
    else:
        h.np1, h.nrss, h.nrcd, h.njsw, h.niss = struct.unpack_from("<qqiiq", c)
    k += 1
    if h.np1 < 0:
        h.niwr, h.mipts, h.kjaq = struct.unpack_from("<3i", recs[k])
        k += 1
    else:
        h.mipts = MIPTS6 if flavour == MCNP6 else MIPTSX
    for _ in range(h.njsw):
        r = recs[k]
        k += 1
        if h.kjaq:
            sid, fac, kst, n = struct.unpack_from("<4i", r)
            o = 16
        else:
            sid, kst, n = struct.unpack_from("<3i", r)
            fac, o = None, 12
        h.surfaces.append(SurfaceRecord(sid, kst, list(np.frombuffer(r, "<f8", n, o)), fac))
    k += h.niwr                                 # cell records: kept raw
    h.i_summary = k
    tab = (2 + 4 * h.mipts) * (h.njsw + h.niwr)
    lead = len(recs[k]) - 4 * tab
    h.summary_lead = recs[k][:lead] if lead > 0 else b""
    k += 1
    h.raw = recs[:k]
    tracks = recs[k:]
    if len(tracks) != h.nrss:
        raise ValueError(f"{len(tracks)} track records, the header says {h.nrss}")
    n = h.nwords
    bad = [i for i, t in enumerate(tracks) if len(t) != 8 * n]
    if bad:
        raise ValueError(f"track record {bad[0] + 1} is {len(tracks[bad[0]])} bytes, "
                         f"expected {8 * n}")
    data = (np.frombuffer(b"".join(tracks), "<f8").reshape(-1, n) if tracks
            else np.zeros((0, n)))
    return SurfaceSource(h, data)


def is_surface_source(path) -> bool:
    """Whether a file starts like a surface-source file."""
    try:
        with open(path, "rb") as fh:
            _sniff(fh.read(64))
        return True
    except (OSError, ValueError):
        return False


# =============================================================================== decode
def decode(h: Header, rec: np.ndarray) -> Dict[str, np.ndarray]:
    """Particle arrays: history, uncollided, type (MCNP6 numbering), surface, wgt, erg,
    tme (shakes), x y z, u v w, cosine (MCNPX / MCNP5 only), and ``flags``: what MCNP
    keeps in wbit besides the type (MCNP6 / MCNP5 its two lowest bits, MCNPX 200 when
    the type carries the +200 digit) — passed back to ``encode`` to copy tracks as they
    were."""
    if h.nwords != 11:
        raise ValueError("spherically symmetric surface sources (SYM = 1) are not read")
    nps, wb = rec[:, 0], rec[:, 1]
    a = np.abs(wb).astype(np.int64)
    out = {"history": np.abs(nps).astype(np.int64), "uncollided": nps < 0,
           "wgt": rec[:, 2], "erg": rec[:, 3], "tme": rec[:, 4],
           "x": rec[:, 5], "y": rec[:, 6], "z": rec[:, 7], "u": rec[:, 8], "v": rec[:, 9]}
    if h.flavour == MCNP6:
        out["type"] = a // 8
        out["flags"] = a % 8
        out["surface"] = np.abs(rec[:, 10])
    elif h.flavour == MCNPX:
        t = a // 1_000_000                       # a hundreds digit 2 or 6 is a flag (+200)
        flag = np.isin((t % 1000) // 100, (2, 6))
        out["type"] = np.where(flag, t - 200, t)
        out["flags"] = np.where(flag, 200, 0)
        out["surface"] = (a % 1_000_000).astype(float)
        out["cosine"] = rec[:, 10]
    else:
        out["type"] = (a // 8) // 1_000_000
        out["flags"] = a % 8
        out["surface"] = ((a // 8) % 1_000_000).astype(float)
        out["cosine"] = rec[:, 10]
    out["w"] = np.sqrt(np.clip(1 - out["u"] ** 2 - out["v"] ** 2, 0, None)) * np.sign(wb)
    out["w"][wb == 0] = np.sqrt(np.clip(1 - out["u"] ** 2 - out["v"] ** 2, 0, None))[wb == 0]
    return out


# =============================================================================== encode
def encode(h: Header, *, x, y, z, u, v, w, erg, wgt=None, tme=None, ptype=1,
           surface, cosine=None, history=None, uncollided=True, flags=0) -> np.ndarray:
    """Raw track records for ``h``'s flavour. ``ptype`` in MCNP6 numbering (n = 1, p = 2 …),
    ``surface`` a surface number (array or scalar), ``cosine`` the cosine to the surface
    normal (MCNPX / MCNP5 records; ignored by MCNP6), one history per track unless
    ``history`` is given; tracks are flagged uncollided (SSR COL = −1 selects them).
    ``flags``: from ``decode`` when copying tracks; 0 for new ones."""
    n = np.size(x)
    f = lambda a, d=0.0: np.broadcast_to(np.asarray(d if a is None else a, float), (n,))
    rec = np.zeros((n, 11))
    hist = np.arange(1, n + 1, dtype=float) if history is None else f(history)
    unc = np.broadcast_to(np.asarray(uncollided, bool), (n,))
    rec[:, 0] = np.where(unc, -hist, hist)
    pt = np.broadcast_to(np.asarray(ptype, np.int64), (n,))
    surf = np.broadcast_to(np.asarray(surface, float), (n,))
    fl = np.broadcast_to(np.asarray(flags, np.int64), (n,))
    if h.flavour == MCNP6:
        if (pt < 1).any() or (pt > MIPTS6).any():
            raise ValueError("particle type out of MCNP6 range 1–37")
        code = 8.0 * pt + fl
        rec[:, 10] = surf
    else:
        table = MCNPX_TYPE if h.flavour == MCNPX else MCNP5_TYPE
        bad = sorted({int(p) for p in np.unique(pt) if int(p) not in table})
        if bad:
            raise ValueError(f"particle type(s) {bad} can't be written to an {h.flavour} file")
        if (surf != np.round(surf)).any() or (surf >= 1e6).any():
            raise ValueError(f"{h.flavour} records hold integer surface numbers below 10⁶")
        t = np.vectorize(table.get)(pt).astype(np.int64)
        if h.flavour == MCNP5:
            code = 8.0 * (surf + 1e6 * t) + fl
        else:
            code = surf + 1e6 * (t + fl)
        rec[:, 10] = f(cosine, 1.0)
    w = f(w)
    rec[:, 1] = np.where(w < 0, -code, code)
    rec[:, 2], rec[:, 3], rec[:, 4] = f(wgt, 1.0), f(erg), f(tme, 0.0)
    rec[:, 5], rec[:, 6], rec[:, 7], rec[:, 8], rec[:, 9] = f(x), f(y), f(z), f(u), f(v)
    return rec


# =============================================================================== header
def new_header(surfaces: Sequence[SurfaceRecord], version: str = "6.3", title: str = "",
               probid: str = "") -> Header:
    """An MCNP 6.x header (format SF_00001) with no template: ``version`` "6.0"/"6.1"
    (80-character title) or "6.2"/"6.3"/"6.4" (128). The ID record is informational."""
    import datetime
    now = datetime.datetime.now()
    aids_len = 80 if version in ("6.0", "6.1") else 128
    return Header(flavour=MCNP6, reclen=4, kods="mcnp", vers="6", lods="",
                  idtm=now.strftime("%m/%d/%y %H:%M:%S"),
                  probs=(probid or now.strftime("%m/%d/%y %H:%M:%S"))[:19],
                  aids=(title or "surface source written by mcnp-suite")[:aids_len],
                  knod=1, aids_len=aids_len, np1=-1, nrss=0, nrcd=-11,
                  njsw=len(surfaces), niss=0, niwr=0, mipts=MIPTS6, kjaq=0,
                  surfaces=list(surfaces))


def summary(h: Header, rec: np.ndarray) -> np.ndarray:
    """nsl table (2 + 4·mipts) × (njsw + niwr): per header surface, tracks and histories,
    then per particle type tracks, histories, uncollided tracks, uncollided histories."""
    p = decode(h, rec) if len(rec) else None
    nsurf = h.njsw + h.niwr
    tab = np.zeros((nsurf, 2 + 4 * h.mipts), np.int32)
    if p is None:
        return tab.ravel()
    # "independent": the track's history differs from the previous track's in the file
    # (this reproduces the tables MCNP6, MCNPX and MCNP5 wrote, exactly)
    hist = p["history"]
    new = np.r_[True, hist[1:] != hist[:-1]]
    unc = p["uncollided"]
    ids = [s.id + (s.facet or 0) / 10 for s in h.surfaces]
    for j, sid in enumerate(ids):
        on = np.isclose(p["surface"], sid) if h.njsw > 1 else np.ones(len(rec), bool)
        tab[j, 0], tab[j, 1] = on.sum(), (on & new).sum()
        for t in np.unique(p["type"][on]):
            if not 1 <= t <= h.mipts:
                continue
            m = on & (p["type"] == t)
            c = 2 + 4 * (int(t) - 1)
            tab[j, c:c + 4] = (m.sum(), (m & new).sum(), (m & unc).sum(), (m & unc & new).sum())
    return tab.ravel()


def _frame(payload: bytes, reclen: int) -> bytes:
    m = struct.pack("<i" if reclen == 4 else "<q", len(payload))
    return m + payload + m


def _pad(s: str, n: int) -> bytes:
    return s.encode("latin1", "replace")[:n].ljust(n, b" ")


def header_records(h: Header, rec: np.ndarray, histories: Optional[int] = None,
                   counts: Optional[Tuple[int, int, np.ndarray]] = None) -> List[bytes]:
    """The header records for ``rec``: a template's own records with the counts and the
    summary table updated, or (no template) built from the fields. ``counts`` (tracks,
    histories, summary table) instead of ``rec``: for a file written in pieces."""
    if counts is not None:
        nrss, hist, tab = counts
    else:
        nrss = len(rec)
        hist = len(np.unique(np.abs(rec[:, 0]))) if nrss else 0
        tab = summary(h, rec)
    np1 = histories if histories is not None else max(hist, 1)
    np1 = -abs(np1) if (h.np1 < 0 or not h.raw) else abs(np1)
    if h.raw:                                           # template: keep its records
        out = list(h.raw)
        if h.flavour == MCNPX:
            out[h.i_counts] = struct.pack("<5i", np1, nrss, h.nrcd, h.njsw, hist) \
                + out[h.i_counts][20:]
        else:
            out[h.i_counts] = struct.pack("<qqiiq", np1, nrss, h.nrcd, h.njsw, hist) \
                + out[h.i_counts][32:]
        out[h.i_summary] = h.summary_lead + tab.astype("<i4").tobytes()
        return out
    if h.flavour != MCNP6:
        raise ValueError("only MCNP6 files are written without a template")
    ident = (_pad(h.kods, 8) + _pad(h.vers, 5) + _pad(h.lods, 8) + _pad(h.idtm, 19)
             + _pad(h.probs, 19) + _pad(h.aids, h.aids_len) + struct.pack("<i", h.knod))
    counts = struct.pack("<qqiiq", np1, nrss, -11, len(h.surfaces), hist)
    table2 = struct.pack("<3i", h.niwr, h.mipts, h.kjaq) + b"\0" * 68
    surfs = []
    for s in h.surfaces:
        head = (struct.pack("<4i", s.id, s.facet or 0, s.kst, len(s.params)) if h.kjaq
                else struct.pack("<3i", s.id, s.kst, len(s.params)))
        surfs.append(head + np.asarray(s.params, "<f8").tobytes())
    return [SF, ident, counts, table2, *surfs, b"\0" * 8 + tab.astype("<i4").tobytes()]


def write(path, h: Header, rec: np.ndarray, histories: Optional[int] = None) -> str:
    """Write header + tracks. ``histories`` is np1, the normalisation of the SSR run
    (default: the number of distinct histories in ``rec`` — one per track here)."""
    rec = np.ascontiguousarray(rec, "<f8")
    if rec.ndim != 2 or rec.shape[1] != h.nwords:
        raise ValueError(f"records must be (n, {h.nwords})")
    with open(path, "wb") as fh:
        for r in header_records(h, rec, histories):
            fh.write(_frame(r, h.reclen))
        fh.write(track_bytes(h, rec))
    return str(path)


def track_bytes(h: Header, rec: np.ndarray) -> bytes:
    """Track records as the file holds them: marker + 8·nwords bytes + marker per row."""
    rec = np.ascontiguousarray(rec, "<f8")
    marker = struct.pack("<i" if h.reclen == 4 else "<q", 8 * h.nwords)
    mk = np.frombuffer(marker, np.uint8)
    body = np.empty((len(rec), 2 * len(mk) + 8 * h.nwords), np.uint8)
    body[:, :len(mk)] = mk
    body[:, len(mk):len(mk) + 8 * h.nwords] = rec.view(np.uint8).reshape(len(rec), -1)
    body[:, len(mk) + 8 * h.nwords:] = mk
    return body.tobytes()


def track_size(h_or_reclen=4, nwords: int = 11) -> int:
    """Bytes one track takes in the file (96 for MCNP6's 4-byte markers)."""
    reclen = h_or_reclen.reclen if isinstance(h_or_reclen, Header) else h_or_reclen
    return 8 * nwords + 2 * reclen


def write_pieces(path, h: Header, pieces, histories: Optional[int] = None) -> str:
    """Write header + tracks from ``pieces`` (an iterable of track-record arrays, one
    history per track, histories numbered on from piece to piece by the caller): the
    tracks go to ``path``.part as they come (memory stays at one piece), then the header,
    counted from them all, and the tracks are joined into ``path``."""
    import os
    import shutil
    part = f"{path}.part"
    nrss = hist = 0
    tab = None
    try:
        with open(part, "wb") as fh:
            for rec in pieces:
                rec = np.ascontiguousarray(rec, "<f8")
                if rec.ndim != 2 or rec.shape[1] != h.nwords:
                    raise ValueError(f"records must be (n, {h.nwords})")
                t = summary(h, rec)
                tab = t if tab is None else tab + t
                nrss += len(rec)
                hist += len(np.unique(np.abs(rec[:, 0])))
                fh.write(track_bytes(h, rec))
        if tab is None:
            tab = summary(h, np.zeros((0, h.nwords)))
        with open(path, "wb") as out, open(part, "rb") as src:
            for r in header_records(h, None, histories, counts=(nrss, hist, tab)):
                out.write(_frame(r, h.reclen))
            shutil.copyfileobj(src, out, 64 << 20)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return str(path)
