"""Build the suite's decay chains and fission yields (data/decay/) from ENDF/B-VIII.0.

    python tools/build_endf.py <ENDF-B-VIII.0.zip, or a folder holding its sublibraries>

NNDC's full library (https://www.nndc.bnl.gov/endf-b8.0/download.html, ENDF-B-VIII.0.zip,
or its decay / nfy / sfy zips unpacked in one folder): the decay sublibrary
(dec-ZZZ_Sy_AAA.endf), the neutron-induced fission product yields (nfy-…) and the
spontaneous-fission yields (sfy-…) and, for the isomeric branching of reactions, the
incident-neutron files (n-…; only their MF 1, 8, 9 and 10 are read). Only those are read, with the ``bateman`` package's ENDF-6 readers
(no OpenMC: ``bateman.endf.read_decay`` / ``read_nfy``, the latter adapted from OpenMC's
FissionProductYields, MIT).

Writes data/decay/chains.json.gz (half-life, decay modes, daughters and branchings of
every nuclide in the decay sublibrary), data/decay/yields.json.gz (independent and
cumulative yields per fissioning nuclide: neutron-induced per incident energy, and
spontaneous), data/decay/branching.json.gz (isomeric branching of neutron reactions) and
data/decay/states.json.gz (each state's excitation energy, spin and parity, decay-mode Q
values and mean decay energies). ``--states <folder>`` rebuilds only the last.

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
from bateman.endf import read_decay, read_nfy, read_products   # noqa: E402
from bateman.reactions import CHANNELS                         # noqa: E402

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
                                   if re.search(r"/(dec|nfy|sfy|n)-[^/]+$", n)])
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


def states(src: str) -> dict:
    """Each nuclide's state: excitation energy above its ground state (eV), spin and parity
    (None: not given), each decay mode's Q value (eV) and branching, and the mean energies
    per decay (eV: light particles, electromagnetic, heavy)."""
    out = {}
    for f in files(src, "dec"):
        r = read_decay(f)
        n = name(r["nuclide"])
        if not n:
            continue
        q = [[" ".join(SYMBOL.get(s_, s_) for s_ in seq), qv, br]
             for (seq, _d, br), qv in zip(r["modes"], r["mode_q"]) if br > 0]
        out[n] = {"e": r["excitation"], "j": r["spin"], "p": r["parity"],
                  "q": sorted(q, key=lambda x: -x[2]),
                  "E": [round(v, 6) for v in r["mean_energies"]]}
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


POINTS = 200              # a branching's energy grid at most (log-spaced where thinned)


def branching(src: str, chains_: dict) -> dict:
    """Isomeric branching of the reactions whose products the neutron sublibrary splits
    over final states (MF=9 yields or MF=10 cross sections; MF=8 the states' excitation):
    {target: {MT: {"E": eV, "to": {product: fractions on E}}}}. The final states of one
    product are its ground state (ELFS = 0) and isomers in order of excitation (m, n),
    as the decay sublibrary names them; one the decay data lacks is its ground state."""
    import numpy as np
    out = {}
    for f in files(src, "n"):
        try:
            prods = read_products(f)
        except (ValueError, IndexError):
            continue
        m = re.match(r"n-(\d{3})_([A-Za-z]+)_(\d{3})(?:m(\d))?", f.name)
        if not m or not prods:
            continue
        target = name(f"{m.group(2)}{int(m.group(3))}" + (f"_m{m.group(4)}" if m.group(4)
                                                          else ""))
        for mt, states in prods.items():
            if mt not in CHANNELS or mt == 18:
                continue
            mf3 = next((st for st in states if st["kind"] == "mf3"), None)
            states = [st for st in states if st["kind"] != "mf3"]
            grid = np.unique(np.concatenate([np.asarray(st["energy"], float)
                                             for st in states]))
            grid = grid[grid > 0]
            if grid.size > POINTS:
                grid = np.unique(np.geomspace(grid[0], grid[-1], POINTS))

            def on(st):
                return np.maximum(np.interp(np.log(grid), np.log(np.maximum(
                    st["energy"], 1e-12)), st["values"]), 0.0)

            excited = {}
            for st in states:
                if st["elfs"] > 0:
                    excited.setdefault(st["zap"], set()).add(st["elfs"])
            to = {}
            for st in states:
                Z, A = divmod(st["zap"], 1000)
                if Z < 1 or A < 1 or Z >= len(SYMBOLS):
                    continue
                k = 0 if st["elfs"] <= 0 else 1 + sorted(excited[st["zap"]]).index(st["elfs"])
                nm = f"{SYMBOLS[Z]}-{A}" + {0: "", 1: "m", 2: "n"}.get(k, f"m{k}")
                if nm not in chains_:
                    nm = f"{SYMBOLS[Z]}-{A}"
                to[nm] = to.get(nm, 0) + on(st)
            if not to:
                continue
            total = sum(to.values())
            if states[0]["kind"] == "xs" and mf3 is None:
                ok = total > 0                 # (no MF3 to compare with: the states' shares)
                frac = {k: np.where(ok, v / np.where(ok, total, 1), 0.0) for k, v in to.items()}
            else:
                if states[0]["kind"] == "xs":  # production cross sections / the reaction's
                    sig = on(mf3)
                    ok = sig > 0
                    frac = {k: np.where(ok, v / np.where(ok, sig, 1), 0.0)
                            for k, v in to.items()}
                else:                          # MF9: yields (multiplicities) as they are
                    frac = dict(to)
                over = sum(frac.values())
                over = np.where(over > 1.0, over, 1.0)
                frac = {k: v / over for k, v in frac.items()}
                # what the states listed don't take goes to the residual's ground state
                rest = np.clip(1.0 - sum(frac.values()), 0.0, 1.0)
                g = name(CHANNELS[mt].residual(f"{target.split('-')[0]}"
                                               f"{re.sub('[^0-9]', '', target)}"))
                if rest.max() > 1e-6:
                    frac[g] = frac.get(g, 0.0) + rest
            if len(frac) < 2 and not any(k[-1] in "mn" for k in frac):
                continue                       # all to one ground state: the default residual
            out.setdefault(target, {})[str(mt)] = {
                "E": [float(f"{e:.6g}") for e in grid],
                "to": {k: [float(f"{x:.5g}") for x in v] for k, v in frac.items()}}
    return out


SYMBOLS = ["n", "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne", "Na", "Mg", "Al", "Si",
           "P", "S", "Cl", "Ar", "K", "Ca", "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni",
           "Cu", "Zn", "Ga", "Ge", "As", "Se", "Br", "Kr", "Rb", "Sr", "Y", "Zr", "Nb", "Mo",
           "Tc", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn", "Sb", "Te", "I", "Xe", "Cs", "Ba",
           "La", "Ce", "Pr", "Nd", "Pm", "Sm", "Eu", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb",
           "Lu", "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg", "Tl", "Pb", "Bi", "Po",
           "At", "Rn", "Fr", "Ra", "Ac", "Th", "Pa", "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf",
           "Es", "Fm", "Md", "No", "Lr", "Rf", "Db", "Sg", "Bh", "Hs", "Mt", "Ds", "Rg", "Cn"]


def _dump(name: str, obj: dict) -> None:
    """Gzipped JSON with no timestamp (a rebuild of the same data is the same file)."""
    with gzip.GzipFile(OUT / name, "wb", mtime=0) as gz:
        gz.write(json.dumps(obj, separators=(",", ":")).encode())


def main(src: str) -> None:
    C = chains(src)
    Y = yields(src, "nfy")
    SFY = yields(src, "sfy")
    B = branching(src, C)
    _dump("chains.json.gz", {
        "source": "ENDF/B-VIII.0 decay sublibrary (NNDC), read with bateman.endf.read_decay",
        "units": "hl in s; d = [daughter or SF, branching fraction]; modes largest branch "
                 "first",
        "nuclides": C})
    _dump("yields.json.gz", {
        "source": "ENDF/B-VIII.0 neutron-induced (nfy) and spontaneous (sfy) fission product "
                  "yields (NNDC), read with bateman.endf.read_nfy",
        "units": "energies in eV (incident neutron; 0 for spontaneous); yields per fission",
        "nuclides": Y, "spontaneous": SFY})
    _dump("branching.json.gz", {
        "source": "ENDF/B-VIII.0 incident-neutron sublibrary (NNDC): MF=8 final states, "
                  "MF=9 yields / MF=10 production cross sections, read with "
                  "bateman.endf.read_products",
        "units": "E in eV; fractions of the reaction going to each product",
        "nuclides": B})
    _dump("states.json.gz", {
        "source": "ENDF/B-VIII.0 decay sublibrary (NNDC): MF1 ELIS, MF8 MT457 SPI / PAR, "
                  "decay-mode Q values and mean decay energies, read with "
                  "bateman.endf.read_decay",
        "units": "e (excitation above the ground state), q (Q of each mode) and E (mean "
                 "energies per decay: light, electromagnetic, heavy) in eV; j spin, p parity",
        "nuclides": states(src)})
    print(f"{len(C)} nuclides in the chains ({sum(1 for c in C.values() if c['d'])} "
          f"radioactive), neutron-induced yields for {len(Y)} nuclides, spontaneous for "
          f"{len(SFY)}; isomeric branching for {len(B)} targets")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--states"]:            # (only the states, from the decay files)
        _dump("states.json.gz", {
            "source": "ENDF/B-VIII.0 decay sublibrary (NNDC): MF1 ELIS, MF8 MT457 SPI / "
                      "PAR, decay-mode Q values and mean decay energies, read with "
                      "bateman.endf.read_decay",
            "units": "e (excitation above the ground state), q (Q of each mode) and E "
                     "(mean energies per decay: light, electromagnetic, heavy) in eV; j "
                     "spin, p parity",
            "nuclides": states(sys.argv[2])})
    else:
        main(sys.argv[1])
