"""PNNL-15870 Rev. 2 compendium -> data/pnnl15870r2.json.

    pdftotext -layout PNNL-15870Rev2.pdf pnnl.txt
    python tools/pnnl_extract.py pnnl.txt data/pnnl15870r2.json

Reads each "n. Name" entry: formula, molecular weight, density, total atom density,
CAS, the density-accuracy note, the Isotopic and Elemental tables (ZAID, weight,
atom fraction, atom density) and the Comments and References text. Page headers,
footers and page numbers are dropped. Weight fractions are stored positive.
"""
import json, re, sys

text = open(sys.argv[1]).read().splitlines()
start = next(i for i, l in enumerate(text) if re.match(r"^1\. A-150", l))
NOISE = re.compile(r"^\s*(200-DMAMC-128170|PNNL-15870, Rev\. 2|\d{1,3})\s*$|^\f")
lines = [l.replace("\f", "") for l in text[start:] if not NOISE.match(l)]
HEAD = re.compile(r"^(\d{1,3})\.\s+(\S.*)$")
ROW = re.compile(r"^\s*([A-Z][a-z]?-?\d*m?\d?)\s+(\d{4,6})\s+(-?[\d.Ee+-]+)\s+(\d{4,6})\s+([\d.Ee+-]+)\s+(\d{4,6})\s+([\d.Ee+-]+)\s*$")
NUM = r"([-\d.Ee+]+)?"

entries, cur, part = [], None, None
expect = 1
for l in lines:
    m = HEAD.match(l)
    if m and int(m.group(1)) == expect and not ROW.match(l):
        cur = {"number": expect, "name": m.group(2).strip(), "formula": "", "mol_weight": None,
               "density": None, "atom_density": None, "cas": "", "isotopic": [], "elemental": [],
               "comments": []}
        entries.append(cur); expect += 1; part = "head"; continue
    if cur is None:
        continue
    s = l.strip()
    if part == "head" and s and not s.startswith(("Formula", "Density", "CAS", "Weight Fractions")) \
            and not cur["formula"] and cur["density"] is None:
        cur["name"] += " " + s; continue                     # wrapped title
    if s.startswith("Formula ="):
        f = re.match(r"Formula =\s*(.*?)\s*Molecular Weight \(g/mole\) =\s*(\S*)", s)
        cur["formula"], mw = f.group(1).strip(), f.group(2)
        cur["mol_weight"] = float(mw) if mw else None; continue
    if s.startswith("Density (g/cm3)"):
        f = re.match(r"Density \(g/cm3\) =\s*(\S*)\s*Total Atom (?:Weight|Density) \(atoms/b-cm\) =\s*(\S*)", s)
        cur["density"] = float(f.group(1)) if f.group(1) else None
        cur["atom_density"] = float(f.group(2)) if f.group(2) else None; continue
    if s.startswith("CAS number"):
        cur["cas"] = s[len("CAS number"):].strip(); continue
    if s == "Isotopic": part = "isotopic"; continue
    if s == "Elemental": part = "elemental"; continue
    if s.startswith("Comments and References"): part = "comments"; continue
    r = ROW.match(l)
    if r and part in ("isotopic", "elemental"):
        cur[part].append({"label": r.group(1), "zaid": int(r.group(2)), "weight": -float(r.group(3)),
                          "atom": float(r.group(5)), "density": float(r.group(7))})
        continue
    if part == "comments" and s:
        cur["comments"].append(s)
    elif part == "head" and s and cur["density"] is not None and not s.startswith("Weight Fractions"):
        cur.setdefault("notes", []).append(s)
    elif part == "head" and s.startswith("Weight Fractions"):
        pass

for e in entries:
    e["comments"] = " ".join(e["comments"]).strip()
    e["notes"] = " ".join(e.get("notes", [])).strip()
materials = []
for e in entries:
    iso = e["isotopic"] or e["elemental"]          # U/Pu grades are listed by element only
    row = lambda r: [r["zaid"], r["label"], r["weight"], r["atom"]]
    materials.append({
        "id": f"pnnl-{e['number']}", **{k: e[k] for k in ("number", "name", "formula", "density",
                                                         "atom_density", "mol_weight", "cas",
                                                         "notes", "comments")},
        "isotopic": [row(r) for r in iso], "elemental": [row(r) for r in e["elemental"]]})
doc = {"source": "PNNL-15870 Rev. 2, Compendium of Material Composition Data for Radiation "
                 "Transport Modeling (April 2021)",
       "extracted_with": "tools/pnnl_extract.py (pdftotext -layout)",
       "columns": ["zaid", "label", "weight_fraction", "atom_fraction"], "materials": materials}
json.dump(doc, open(sys.argv[2], "w"), separators=(",", ":"))
print(len(materials), "materials")
