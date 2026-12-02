"""Type 1 (ASCII) ACE reader — just enough for cross-section plots.

Legacy header (12 lines):  HZ AW0 TZ HD / HK HM / 4 lines IZ,AW / 2 lines NXS / 4 lines JXS
2.0.x header:  VERS SZAID SOURCE / AWR TEMP DATE N / N comment lines / then IZ,AW, NXS, JXS
XSS follows. NXS/JXS/XSS are kept 1-based to match the ACE documentation.

Only the lines of the requested table are read, so a multi-element file such as
eprdata is not loaded whole.

Neutron (class c):
  ESZ   JXS(1), NES = NXS(3): E, σt, σa (disappearance, excl. fission), σel, heating
  MTR   JXS(3), NTR = NXS(4): reaction MT numbers
  LSIG  JXS(6): locators into SIG, relative to JXS(7)
  SIG   JXS(7): per reaction IE (first ESZ index, 1-based), NE, then NE values
Photoatomic (class p):
  ESZG  JXS(1), NES = NXS(3): ln E, ln σ_incoh, ln σ_coh, ln σ_pe, ln σ_pair
        (a stored 0.0 means σ = 0, not ln σ = 0)
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from itertools import islice

import numpy as np

FISSION_PARTIALS = (19, 20, 21, 38)


@dataclass(eq=False)          # hash by identity; read() caches instances
class AceTable:
    name: str
    awr: float
    kT: float
    nxs: np.ndarray     # index 0 unused
    jxs: np.ndarray     # index 0 unused
    xss: np.ndarray     # index 0 unused

    def block(self, start: int, n: int) -> np.ndarray:
        return self.xss[start:start + n]


class _Lines:
    """Lazy, forward-only window onto a text file starting at a given line."""

    def __init__(self, fh, first: int):
        self._it = islice(fh, first, None)
        self.buf: list[str] = []

    def __getitem__(self, i: int) -> str:
        while len(self.buf) <= i:
            nxt = next(self._it, None)
            if nxt is None:
                raise IndexError(i)
            self.buf.append(nxt.rstrip("\n"))
        return self.buf[i]


def _ints(lines):
    return [int(x) for ln in lines for x in ln.split()]


def _parse_at(lines: _Lines, i: int, name: str) -> AceTable | None:
    try:
        head = lines[i].split()
    except IndexError:
        return None
    if not head:
        return None
    if head[0].startswith("2.0."):
        awr, kT, _date, ncom = lines[i + 1].split()[:4]
        j = i + 2 + int(ncom)
        tname = head[1]
    elif head[0].lower() == name.lower():
        tname, awr, kT = head[0], head[1], head[2]
        j = i + 2
    else:
        return None
    nxs = [0] + _ints(lines[k] for k in range(j + 4, j + 6))
    jxs = [0] + _ints(lines[k] for k in range(j + 6, j + 10))
    n = nxs[1]
    vals: list[float] = []
    k = j + 10
    try:
        while len(vals) < n:
            vals += [float(x) for x in lines[k].split()]
            k += 1
    except IndexError:
        raise ValueError(f"{name}: XSS truncated ({len(vals)} of {n})") from None
    return AceTable(tname, float(awr), float(kT), np.array(nxs), np.array(jxs),
                    np.concatenate([[0.0], np.array(vals[:n])]))


@lru_cache(maxsize=256)
def read(path: str, address: int, name: str) -> AceTable:
    """Read the table that xsdir says starts at line ``address`` of ``path``.

    xsdir addresses differ by header style (1 legacy, 4 for 2.0.0, 3 for 2.0.1),
    so look up to five lines back for the header that names this table."""
    first = max(0, address - 6)
    with open(path, errors="replace") as fh:
        lines = _Lines(fh, first)
        for back in range(0, 6):
            i = address - 1 - back - first
            if i < 0:
                break
            t = _parse_at(lines, i, name)
            if t is not None:
                return t
    raise ValueError(f"no ACE header for {name} near line {address} of {path}")


# ------------------------------------------------------------------ neutron
NEUTRON_REACTIONS = ("total", "elastic", "inelastic", "absorption", "fission")


def _sig(t: AceTable, nes: int) -> dict[int, np.ndarray]:
    ntr = int(t.nxs[4]) if len(t.nxs) > 4 else 0
    if ntr <= 0:
        return {}
    mts = t.block(int(t.jxs[3]), ntr).astype(int)
    lsig = t.block(int(t.jxs[6]), ntr).astype(int)
    out = {}
    for mt, loc in zip(mts, lsig):
        p = int(t.jxs[7]) + loc - 1
        ie, ne = int(t.xss[p]), int(t.xss[p + 1])
        full = np.zeros(nes)
        full[ie - 1:ie - 1 + ne] = t.block(p + 2, ne)
        out[int(mt)] = full
    return out


@lru_cache(maxsize=256)
def neutron(t: AceTable) -> dict:
    """σ in barns on the table's energy grid (MeV).

    inelastic = σt − σel − σa − σf: every non-elastic reaction that emits a
    neutron ((n,n'), (n,2n), ...), with rounding residue below 1e-5 σt dropped. absorption is the ACE disappearance cross
    section, which excludes fission."""
    n, s = int(t.nxs[3]), int(t.jxs[1])
    b = lambda k: t.block(s + k * n, n)
    E, total, absorption, elastic = b(0), b(1), b(2), b(3)
    sig = _sig(t, n)
    if 18 in sig:
        fission = sig[18]
    elif any(mt in sig for mt in FISSION_PARTIALS):
        fission = sum(sig[mt] for mt in FISSION_PARTIALS if mt in sig)
    else:
        fission = None
    inelastic = total - elastic - absorption - (fission if fission is not None else 0.0)
    # the difference of tabulated values carries their rounding (~7 digits in ACE);
    # anything below 1e-5 of the total is that residue, not a reaction
    inelastic = np.where(inelastic > 1e-5 * total, inelastic, 0.0)
    out = {"energy": E, "total": total, "elastic": elastic, "inelastic": inelastic,
           "absorption": absorption}
    if fission is not None:
        out["fission"] = fission
    return out


# --------------------------------------------------------------- photoatomic
PHOTON_REACTIONS = ("total", "coherent", "incoherent", "photoelectric", "pair")


@lru_cache(maxsize=256)
def photoatomic(t: AceTable) -> dict:
    """A photoatomic table's energies and cross sections (incoherent, coherent, photoelectric,
    pair, total), barns."""
    n, s = int(t.nxs[3]), int(t.jxs[1])

    def xs(k):
        raw = t.block(s + k * n, n)
        out = np.zeros(n)
        nz = raw != 0.0
        out[nz] = np.exp(raw[nz])
        return out

    inc, coh, pe, pair = xs(1), xs(2), xs(3), xs(4)
    return {"energy": np.exp(t.block(s, n)), "incoherent": inc, "coherent": coh,
            "photoelectric": pe, "pair": pair, "total": inc + coh + pe + pair}


@lru_cache(maxsize=256)
def reaction_mts(t: AceTable) -> frozenset[int]:
    """MT numbers a neutron table can serve to an FM card: its MTR list plus
    MT 1 and 2, which come from the ESZ block (manual §5.9.7.2: "The total and
    elastic cross sections, MT=1 and MT=2, are adjusted for temperature
    dependence. All other reactions are interpolated directly from the library
    data tables"). Absorption is R = −2, not an assumed MT 101."""
    ntr = int(t.nxs[4]) if len(t.nxs) > 4 else 0
    mts = set(t.block(int(t.jxs[3]), ntr).astype(int).tolist()) if ntr > 0 else set()
    return frozenset(mts | {1, 2})
