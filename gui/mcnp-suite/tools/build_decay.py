"""Build the suite's emission lines and spontaneous-fission data (data/decay/); the
chains and fission yields come from ENDF/B-VIII.0 (tools/build_endf.py).

1. Emission lines per decay — UKAEA decay_2012 (FISPACT-II decay library), as packaged
   in actigamma's lines_decay_2012.min.json (pip install actigamma; Apache-2.0):
   gamma, x-ray (incl. 511 keV annihilation photons), discrete electrons (conversion,
   Auger), beta-minus end points, EC/beta-plus transition energies, alphas, neutrons.
2. Spontaneous fission — the MCNP 6.3.2 manual, Listing 5.29 (PRINT Table 38): Watt
   a, b and the spontaneous-fission neutron yield (n/s/g) of the 18 nuclides MCNP's
   PAR=SF source knows, and ν̄ (given, or from the cumulative multiplicity table).

    python tools/build_decay.py <lines_decay_2012.min.json> <manual-pages.txt>

Writes data/decay/lines.json.gz, sf.json.
"""
from __future__ import annotations

import gzip
import json
import re
import sys
from pathlib import Path


OUT = Path(__file__).resolve().parent.parent / "data" / "decay"
SECOND = {"s": 1.0, "ms": 1e-3, "us": 1e-6, "μs": 1e-6, "ns": 1e-9, "ps": 1e-12,
          "m": 60.0, "h": 3600.0, "d": 86400.0}
KIND = {"gamma": "g", "x-ray": "x", "electron": "e", "beta": "b-", "ec": "ec", "alpha": "a",
        "neutron": "n"}
MIN_I = 1e-9            # lines below this yield per decay are dropped


def name(n: str) -> str:
    """'Pa234m' / 'Pa-234m' -> 'Pa-234m'."""
    m = re.fullmatch(r"([A-Z][a-z]?)-?(\d+)([mn]\d?)?", n)
    if not m:
        return n
    return f"{m.group(1)}-{m.group(2)}{m.group(3) or ''}"


def lines(src: str) -> dict:
    d = json.loads(Path(src).read_text())
    out = {}
    for key, v in d.items():
        rec = {"zai": v["zai"], "hl": v["halflife"]}
        for k, short in KIND.items():
            s = v.get(k)
            if not s:
                continue
            L = s["lines"]
            rows = []
            for e, i, nn in zip(L["energies"], L["intensities"], L["norms"]):
                y = i * nn
                if y >= MIN_I and e > 0:
                    rows.append([float(f"{e * 1e-6:.6g}"), float(f"{y:.5g}")])
            if rows:
                rec[short] = sorted(rows)
            if k == "beta":
                rec["b-mean"] = float(f"{s['mean_energy'] * 1e-6:.6g}")   # MeV per decay
        out[name(key)] = rec
    return out


def sf_table(manual_pages: str) -> dict:
    text = Path(manual_pages).read_text(errors="replace")
    i = text.index("Listing 5.29: Default Fission Multiplicity Constants")
    block = text[i:i + 12000]
    out = {}
    for ln in block.splitlines():
        m = re.match(r"^\s*\d+\s+\*?\s*(\d{5,6})\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.E+-]+)\s+(.*)$", ln)
        if not m:
            continue
        zaid = int(m.group(1))
        a, b, y = float(m.group(3)), float(m.group(4)), float(m.group(5))
        rest = [float(x) for x in m.group(6).split()]
        if a <= 0 or y <= 0:
            continue                                   # "not available" in MCNP
        if len(rest) == 1:
            nubar = rest[0]
        else:                                          # cumulative P(ν ≤ k), k = 0..9
            nubar = float(sum(1.0 - p for p in rest))
        Z, A = divmod(zaid, 1000)
        from_sym = SYMBOLS[Z]
        out[f"{from_sym}-{A}"] = {"zaid": zaid, "watt_a": a, "watt_b": b, "yield_n_s_g": y,
                                  "nubar": round(nubar, 4)}
    if len(out) < 15:
        raise SystemExit(f"Listing 5.29: parsed only {len(out)} rows")
    return out


SYMBOLS = ["n", "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne", "Na", "Mg", "Al", "Si",
           "P", "S", "Cl", "Ar", "K", "Ca", "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu",
           "Zn", "Ga", "Ge", "As", "Se", "Br", "Kr", "Rb", "Sr", "Y", "Zr", "Nb", "Mo", "Tc",
           "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn", "Sb", "Te", "I", "Xe", "Cs", "Ba", "La",
           "Ce", "Pr", "Nd", "Pm", "Sm", "Eu", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb", "Lu",
           "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg", "Tl", "Pb", "Bi", "Po", "At",
           "Rn", "Fr", "Ra", "Ac", "Th", "Pa", "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es",
           "Fm", "Md", "No", "Lr"]


def main(lines_json: str, manual_pages: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    L = lines(lines_json)
    S = sf_table(manual_pages)
    with gzip.open(OUT / "lines.json.gz", "wt") as fh:
        json.dump({"source": "UKAEA decay_2012 (FISPACT-II), via actigamma "
                             "lines_decay_2012.min.json (Apache-2.0)",
                   "units": "MeV, emissions per decay; hl in s", "nuclides": L},
                  fh, separators=(",", ":"))
    (OUT / "sf.json").write_text(json.dumps(
        {"source": "MCNP 6.3.2 manual (LA-UR-26-23119 Rev. 1), Listing 5.29: Watt a (MeV), "
                   "b (1/MeV), spontaneous-fission neutron yield (n/s/g), nubar",
         "nuclides": S}, indent=1))
    print(f"{len(L)} nuclides with lines, {len(S)} SF nuclides")


if __name__ == "__main__":
    main(*sys.argv[1:3])
