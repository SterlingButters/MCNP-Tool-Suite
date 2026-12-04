"""Build the suite's decay chains and fission yields (data/decay/) from ENDF/B-VIII.0.

    python tools/build_endf.py <ENDF-B-VIII.0.zip, or a folder holding its sublibraries>

NNDC's full library (https://www.nndc.bnl.gov/endf-b8.0/download.html, ENDF-B-VIII.0.zip,
or its decay / nfy / sfy zips unpacked in one folder): the decay sublibrary
(dec-ZZZ_Sy_AAA.endf), the neutron-induced fission product yields (nfy-…) and the
spontaneous-fission yields (sfy-…). Only those three are read, with the ``bateman`` package's ENDF-6 readers
(no OpenMC: ``bateman.endf.read_decay`` / ``read_nfy``, the latter adapted from OpenMC's
FissionProductYields, MIT).

Writes data/decay/chains.json.gz (half-life, decay modes, daughters and branchings of
every nuclide in the decay sublibrary) and data/decay/yields.json.gz (independent and
cumulative yields per fissioning nuclide: neutron-induced per incident energy, and
spontaneous).

Choices, as OpenMC's chain builder makes them:
* the daughter of each mode follows its RTYP sequence (beta- then n: A-1, Z+1 …) and the
  final state RFS; a daughter isomer the sublibrary doesn't have is its ground state;
* SF has no daughter (its products are the yields'), nor does an "unknown" mode;
* a nuclide flagged unstable with a zero half-life (double-beta emitters such as Te-130,
  Xe-136 in ENDF/B-VIII.0) is taken as stable, as is one with no decay mode.
"""
from __future__ import annotations

import gzip
import json
import math
import re
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT.parent.parent / "bateman"))
from bateman.endf import read_decay, read_nfy        # noqa: E402

OUT = ROOT / "data" / "decay"
SYMBOL = {"beta-": "β-", "ec/beta+": "β+ & EC", "alpha": "α", "IT": "IT", "sf": "SF",
          "n": "n", "p": "p", "gamma": "γ", "e-": "e-", "xray": "x", "unknown": "?"}


def name(g: str) -> str:
    """bateman's 'Tc99_m1' -> the suite's 'Tc-99m' (m2: 'n')."""
    m = re.fullmatch(r"([A-Z][a-z]?)(\d+)(?:_m(\d))?", g)
    if m is None:                                      # (the free neutron, dec-000_Nn_001)
        return None
    iso = {None: "", "0": "", "1": "m", "2": "n"}.get(m.group(3), f"m{m.group(3)}")
    return f"{m.group(1)}-{int(m.group(2))}{iso}"


_UNPACKED: dict[str, Path] = {}


def files(src: str, prefix: str) -> list[Path]:
    p = Path(src)
    if p.is_file():
        if src not in _UNPACKED:
            tmp = Path(tempfile.mkdtemp())
            with zipfile.ZipFile(p) as z:          # (only the three sublibraries read)
                z.extractall(tmp, [n for n in z.namelist()
                                   if re.search(r"/(dec|nfy|sfy)-[^/]+$", n)])
            _UNPACKED[src] = tmp
        p = _UNPACKED[src]
    out = sorted(f for f in p.rglob(f"{prefix}-*.endf") if f.is_file())
    if not out:
        raise SystemExit(f"no {prefix}-*.endf files in {src}")
    return out


def chains(src: str) -> dict:
    recs = {}
    for f in files(src, "dec"):
        r = read_decay(f)
        if name(r["nuclide"]):
            recs[name(r["nuclide"])] = r
    out = {}
    for n, r in recs.items():
        hl = r["half_life"]
        if not math.isfinite(hl) or hl <= 0 or not r["modes"]:
            out[n] = {"hl": math.inf, "d": [], "modes": []}
            continue
        d: dict[str, float] = {}
        modes = []
        for seq, daughter, br in sorted(r["modes"], key=lambda m: -m[2]):
            if br <= 0:
                continue
            modes.append(" ".join(SYMBOL.get(s, s) for s in seq))
            if daughter is None:
                key = "SF" if "sf" in seq else None
            else:
                key = name(daughter)
                if key and key not in recs:                     # an isomer it doesn't have
                    key = re.sub(r"[mn]\d?$", "", key)
            if key:
                d[key] = d.get(key, 0.0) + br
        out[n] = {"hl": hl, "d": [[k, v] for k, v in d.items()],
                  "modes": list(dict.fromkeys(modes))}
    return out


def yields(src: str, prefix: str = "nfy") -> dict:
    out = {}
    for f in files(src, prefix):
        r = read_nfy(f)
        out[name(r["nuclide"])] = {
            "energies": r["energies"],
            "independent": [{name(k): v for k, v in e.items()} for e in r["independent"]],
            "cumulative": [{name(k): v for k, v in e.items()} for e in r["cumulative"]]}
    return out


def main(src: str) -> None:
    C = chains(src)
    Y = yields(src, "nfy")
    SFY = yields(src, "sfy")
    with gzip.open(OUT / "chains.json.gz", "wt") as fh:
        json.dump({"source": "ENDF/B-VIII.0 decay sublibrary (NNDC), read with "
                             "bateman.endf.read_decay",
                   "units": "hl in s; d = [daughter or SF, branching fraction]; modes "
                            "largest branch first",
                   "nuclides": C}, fh, separators=(",", ":"))
    with gzip.open(OUT / "yields.json.gz", "wt") as fh:
        json.dump({"source": "ENDF/B-VIII.0 neutron-induced (nfy) and spontaneous (sfy) "
                             "fission product yields (NNDC), read with bateman.endf.read_nfy",
                   "units": "energies in eV (incident neutron; 0 for spontaneous); yields "
                            "per fission",
                   "nuclides": Y, "spontaneous": SFY}, fh, separators=(",", ":"))
    print(f"{len(C)} nuclides in the chains ({sum(1 for c in C.values() if c['d'])} "
          f"radioactive), neutron-induced yields for {len(Y)} nuclides, spontaneous for "
          f"{len(SFY)}")


if __name__ == "__main__":
    main(sys.argv[1])
