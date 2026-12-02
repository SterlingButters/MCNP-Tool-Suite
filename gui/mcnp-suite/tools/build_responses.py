"""Build the suite's built-in dose responses (data/responses/*.json).

Two sources, both read from files rather than typed in:

1. The MCNP 6.3.2 manual (LA-UR-26-23119 Rev. 1), Appendix F.1: the flux-to-dose factors
   that used to be built into MCNP, published there as DE/DF input (Listings F.1–F.38):
   ANSI/ANS-6.1.1-1977 and -1991, ICRP-21 (1973), ICRP-74 (1996, incl. H*(10) and
   Hp,slab(10, α)) and ICRP-116 (2010), neutrons and photons. Read from the paged text
   of the manual (gui/manual-index/mcnp-manual-index.zip -> manual-pages.txt).
2. OpenMC's tables (openmc/data/dose, MIT licence; values from ICRP Publications 74 and
   116) for what Appendix F does not list: ICRP-116 effective dose for electrons,
   positrons, protons, μ±, π± and He ions; ICRP-74 effective dose and H*(10) for photons.

    python tools/build_responses.py <manual-pages.txt> <openmc/data/dose>

Writes data/responses/mcnp_appendix_f.json and data/responses/openmc_icrp.json, each
{"items": [response, ...]} in the library's response format.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "responses"
MANUAL = "MCNP 6.3.2 manual (LA-UR-26-23119 Rev. 1), Appendix F.1"

GEOM = {"Anterior-Posterior_AP": "AP", "Posterior-Anterior_PA": "PA", "Lateral_LAT": "LAT",
        "Rotational_ROT": "ROT", "Isotropic_ISO": "ISO", "L-Lateral_LLAT": "LLAT",
        "R-Lateral_RLAT": "RLAT", "Left_Lateral_LLAT": "LLAT", "Right_Lateral_RLAT": "RLAT"}
QUANTITY = {"ANSIANS-611-1977": ("ANSI-1977", "ANSI/ANS-6.1.1-1977 flux-to-dose rate"),
            "ANSIANS-611-1991": ("ANSI-1991", "ANSI/ANS-6.1.1-1991 effective dose equivalent"),
            "ICRP21-1973": ("ICRP-21", "ICRP-21 (1973) flux-to-dose rate"),
            "ICRP74-1996": ("ICRP-74", "ICRP-74 (1996)"),
            "ICRP116-2010": ("ICRP-116", "ICRP-116 (2010) effective dose")}
PARTICLE = {"Neutron": ("n", "neutrons"), "Photon": ("p", "photons")}
_ROW = re.compile(r"^\s{0,4}(\d{1,3})\s+(.*)$")
_NUM = re.compile(r"^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$")


def _units(header: str) -> str:
    h = header.replace("$", "").replace("\\cdot", "·")
    if "mrem" in h:
        return "mrem·cm²·s/h"          # (mrem/h) per (particles/cm²/s)
    if "rem" in h:
        return "rem·cm²·s/h"           # (rem/h) per (particles/cm²/s)
    if "pSv" in h:
        return "pSv·cm²"
    if "Sv" in h:
        return "Sv·cm²"
    return ""


def _name_parts(fname: str):
    """'Neutron_ICRP74-1996_H_p_slab_10_15_Phi_dedf.txt' -> (particle, standard, quantity)."""
    stem = fname.replace("_dedf.txt", "")
    kind, rest = stem.split("_", 1)
    std = next(k for k in QUANTITY if rest.startswith(k))
    tail = rest[len(std):].lstrip("_")
    if not tail:
        q = ""
    elif tail in GEOM:
        q = f"E {GEOM[tail]}" if std != "ANSIANS-611-1991" else f"{GEOM[tail]}"
    elif tail == "H_10_Phi":
        q = "H*(10)"
    else:
        m = re.match(r"H_p_slab_10_(\d+)_Phi", tail)
        q = f"Hp,slab(10,{m.group(1)}deg)" if m else tail
    return kind, std, q


def manual_listings(pages: str) -> list[dict]:
    lines = pages.splitlines()
    starts = [(i, m.group(1), m.group(2)) for i, ln in enumerate(lines)
              for m in [re.search(r"Listing (F\.\d+): (\S+_dedf\.txt)", ln)] if m]
    end_all = next(i for i, ln in enumerate(lines) if ln.startswith("F.2 ") and "Silicon" in ln)
    items = []
    for k, (i, label, fname) in enumerate(starts):
        stop = starts[k + 1][0] if k + 1 < len(starts) else end_all
        rows, header, interp, comments = [], "", None, []
        for ln in lines[i + 1:stop]:
            m = _ROW.match(ln)
            if not m:
                continue
            body = m.group(2).strip()
            if body.lower().startswith("c"):
                comments.append(body[1:].strip())
                if "[" in body and "MeV" in body:
                    header = body
                continue
            if body.startswith("#"):
                continue
            toks = body.split("$")[0].split()
            if len(toks) == 2 and all(t.lower() in ("log", "lin") for t in toks):
                interp = [t.lower() for t in toks]
                continue
            if len(toks) == 2 and all(_NUM.match(t) for t in toks):
                rows.append((float(toks[0]), float(toks[1])))
        kind, std, q = _name_parts(fname)
        p, pname = PARTICLE[kind]
        short, long = QUANTITY[std]
        name = " ".join(x for x in (short, q, pname) if x)
        what = {"": "", "H*(10)": ", ambient dose equivalent H*(10)"}.get(q, None)
        if what is None:
            what = (f", personal dose equivalent {q.replace('deg', '°')}" if q.startswith("Hp")
                    else f", {q.replace('E ', 'effective dose, ')} irradiation")
        energies = [e for e, _ in rows]
        if energies != sorted(energies) or len(rows) < 3:
            raise ValueError(f"{label} {fname}: {len(rows)} rows, energies not increasing")
        items.append({
            "name": name,
            "label": f"{long}{what}, {pname}",
            "source": f"{MANUAL}, Listing {label} ({fname})",
            "units": _units(header),
            "particle": p,
            "interp": interp or ["log", "log"],
            "energy": energies,
            "values": [v for _, v in rows],
            "family": "dose",
        })
    return items


OPENMC = {   # file -> (particle designator, particle name, energy factor, standard)
    "icrp116/electrons.txt": ("e", "electrons", 1.0, "ICRP-116"),
    "icrp116/positrons.txt": ("f", "positrons", 1.0, "ICRP-116"),
    "icrp116/protons.txt": ("h", "protons", 1.0, "ICRP-116"),
    "icrp116/negative_muons.txt": ("|", "negative muons", 1.0, "ICRP-116"),
    "icrp116/positive_muons.txt": ("!", "positive muons", 1.0, "ICRP-116"),
    "icrp116/negative_pions.txt": ("*", "negative pions", 1.0, "ICRP-116"),
    "icrp116/positive_pions.txt": ("/", "positive pions", 1.0, "ICRP-116"),
    # He ions are tabulated per nucleon (MeV/u); MCNP alphas carry total kinetic energy
    "icrp116/helium_ions.txt": ("a", "alphas (He-4 ions)", 4.002602, "ICRP-116"),
    "icrp74/photons.txt": ("p", "photons", 1.0, "ICRP-74"),
    "icrp74/photons_H10.txt": ("p", "photons", 1.0, "ICRP-74"),
}


def openmc_tables(root: Path) -> list[dict]:
    items = []
    for rel, (p, pname, efac, std) in OPENMC.items():
        text = (root / rel).read_text()
        lines = [ln for ln in text.splitlines() if ln.strip()]
        head = next(i for i, ln in enumerate(lines) if ln.strip().startswith("Energy"))
        cols = lines[head].split(")", 1)[1].split()          # after "Energy (MeV)"
        data = [[float(x) for x in ln.split()] for ln in lines[head + 1:]]
        h10 = "H10" in rel
        for j, col in enumerate(cols):
            q = "H*(10)" if h10 else f"E {col}"
            what = (", ambient dose equivalent H*(10)" if h10
                    else f", effective dose, {col} irradiation")
            note = ""
            if rel == "icrp74/photons.txt":
                note = (" (OpenMC: ICRP-74 Table A.1 air kerma per fluence × Table A.17 "
                        "effective dose per air kerma)")
            if efac != 1.0:
                note = " (tabulated per nucleon; energies here × 4.0026 = total kinetic energy)"
            items.append({
                "name": f"{std} {q} {pname.split(' (')[0]}",
                "label": f"{std} {'(1996)' if std == 'ICRP-74' else '(2010)'}{what}, {pname}",
                "source": f"OpenMC openmc/data/dose/{rel} (MIT licence), from ICRP Publication "
                          f"{std.split('-')[1]}{note}",
                "units": "pSv·cm²",
                "particle": p,
                "interp": ["log", "log"],
                "energy": [float(f"{r[0] * efac:.6g}") for r in data],
                "values": [r[j + 1] for r in data],
                "family": "dose",
            })
    return items


def main(manual_pages: str, openmc_dose: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    a = manual_listings(Path(manual_pages).read_text(errors="replace"))
    b = openmc_tables(Path(openmc_dose))
    names = [x["name"] for x in a + b]
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise SystemExit(f"duplicate names: {sorted(dup)}")
    (OUT / "mcnp_appendix_f.json").write_text(json.dumps({"items": a}, indent=1))
    (OUT / "openmc_icrp.json").write_text(json.dumps({"items": b}, indent=1))
    print(f"{len(a)} responses from the manual, {len(b)} from OpenMC")


if __name__ == "__main__":
    main(*sys.argv[1:3])
