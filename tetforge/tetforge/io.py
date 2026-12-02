"""
Reading CAD tessellations (3MF, STL, OBJ) and writing meshes (Abaqus .inp for MCNP, VTK).

Why a tessellated format?
    STEP / Parasolid (x_t) store exact B-rep geometry (NURBS surfaces trimmed by curves).
    Turning that into triangles requires a full geometry kernel.  Every CAD package already
    has an excellent one and exports its triangulation to 3MF/STL, with a user-controlled
    chordal tolerance.  That triangulation is the "truth" this mesher works from, so
    export it fine enough (small deviation / angle tolerance) for your accuracy needs.

Recommended: **3MF** -- one file, many named bodies, units recorded, watertight required
by the spec.  STL (one file per body, or a multi-solid ASCII STL) and OBJ (one group per
body) are supported too; their units are not recorded, so pass ``unit=``.
"""
from __future__ import annotations

import os
import re
import zipfile
import xml.etree.ElementTree as ET

import numpy as np

from .model import Body, Model, UNIT_TO_CM

_3MF_UNITS = {"micron": "um", "millimeter": "mm", "centimeter": "cm", "inch": "in",
              "foot": "ft", "meter": "m"}


# =============================================================================== load
def load(paths, unit=None, names=None) -> Model:
    """Load one or more CAD tessellation files into a :class:`Model`.

    paths : str or list of str
        ``.3mf``, ``.stl`` or ``.obj`` files.  Every body found becomes a separate region.
    unit : str, optional
        Length unit of the file ('mm', 'cm', 'm', 'in', ...).  3MF files carry their own
        unit; STL/OBJ default to 'mm' (what most CAD tools export).
    names : list of str, optional
        Body names overriding the ones in the files (in load order).
    """
    if isinstance(paths, (str, os.PathLike)):
        paths = [paths]
    bodies, units = [], []
    for p in paths:
        ext = os.path.splitext(str(p))[1].lower()
        if ext == ".3mf":
            b, u = _read_3mf(p)
        elif ext == ".stl":
            b, u = _read_stl(p), None
        elif ext == ".obj":
            b, u = _read_obj(p), None
        else:
            raise ValueError(f"unsupported file type {ext!r} (use .3mf, .stl or .obj)")
        bodies += b
        units.append(u)
    file_units = {u for u in units if u}
    if unit is None:
        if len(file_units) > 1:
            raise ValueError(f"files use different units {file_units}; pass unit= explicitly")
        unit = file_units.pop() if file_units else "mm"
    if names is not None:
        if len(names) != len(bodies):
            raise ValueError(f"{len(names)} names given for {len(bodies)} bodies")
        for b, n in zip(bodies, names):
            b.name = n
    # repair right away (weld, orient, report) so what you inspect is what gets meshed
    from .surface import clean_body
    allv = np.vstack([b.vertices for b in bodies])
    tol = 1e-6 * float(np.linalg.norm(allv.max(0) - allv.min(0)))
    for b in bodies:
        clean_body(b, tol)
        if not b.report["watertight"]:
            import warnings
            warnings.warn(f"body {b.name!r}: {b.report['open_edges']} open and "
                          f"{b.report['nonmanifold_edges']} non-manifold edges (not watertight)")
    # make names unique
    seen = {}
    for b in bodies:
        if b.name in seen:
            seen[b.name] += 1
            b.name = f"{b.name}_{seen[b.name]}"
        else:
            seen[b.name] = 0
    return Model(bodies, unit=unit)


def _read_stl(path):
    data = open(path, "rb").read()
    base = os.path.splitext(os.path.basename(str(path)))[0]
    if len(data) >= 84:
        n = int(np.frombuffer(data[80:84], "<u4")[0])
        if len(data) == 84 + 50 * n:
            dt = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
            rec = np.frombuffer(data, dt, count=n, offset=84)
            tri = rec["v"].astype(float)
            return [Body.from_triangles(base, tri)]
    text = data.decode("utf-8", errors="replace")
    bodies = []
    blocks = re.split(r"(?im)^\s*endsolid[^\n]*$", text)
    for blk in blocks:
        m = re.search(r"(?im)^\s*solid[ \t]*([^\n]*)$", blk)
        nums = re.findall(r"(?i)vertex\s+(\S+)\s+(\S+)\s+(\S+)", blk)
        if not nums:
            continue
        tri = np.array(nums, float).reshape(-1, 3, 3)
        name = (m.group(1).strip() if m else "") or base
        bodies.append(Body.from_triangles(name, tri))
    if not bodies:
        raise ValueError(f"no triangles found in {path}")
    if len(bodies) == 1:
        bodies[0].name = bodies[0].name if bodies[0].name != "" else base
    return bodies


def _read_obj(path):
    base = os.path.splitext(os.path.basename(str(path)))[0]
    verts = []
    groups = []          # (name, list of faces)
    cur = None
    for line in open(path, "r", errors="replace"):
        if line.startswith("v "):
            verts.append(line.split()[1:4])
        elif line.startswith(("o ", "g ")):
            name = line[2:].strip() or base
            cur = (name, [])
            groups.append(cur)
        elif line.startswith("f "):
            if cur is None:
                cur = (base, [])
                groups.append(cur)
            idx = [int(tok.split("/")[0]) for tok in line.split()[1:]]
            cur[1].append(idx)
    V = np.array(verts, float)
    nv = V.shape[0]
    bodies = []
    for name, faces in groups:
        if not faces:
            continue
        tris = []
        for f in faces:
            f = [i - 1 if i > 0 else nv + i for i in f]
            for j in range(1, len(f) - 1):            # fan-triangulate polygons
                tris.append((f[0], f[j], f[j + 1]))
        F = np.array(tris, np.int64)
        bodies.append(Body(name, V, F).compacted())
    return bodies


def _read_3mf(path):
    z = zipfile.ZipFile(path)
    part = "3D/3dmodel.model"
    try:
        rels = ET.fromstring(z.read("_rels/.rels"))
        for r in rels:
            if r.get("Type", "").endswith("/3dmodel"):
                part = r.get("Target").lstrip("/")
    except KeyError:
        pass
    root = ET.fromstring(z.read(part))
    ns = root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
    unit = _3MF_UNITS.get(root.get("unit", "millimeter"), "mm")
    objects = {}
    for obj in root.iter(ns + "object"):
        oid = obj.get("id")
        name = obj.get("name") or f"object_{oid}"
        mesh = obj.find(ns + "mesh")
        comps = []
        V = F = None
        if mesh is not None:
            vs = mesh.find(ns + "vertices")
            ts = mesh.find(ns + "triangles")
            V = np.array([(v.get("x"), v.get("y"), v.get("z")) for v in vs], float)
            F = np.array([(t.get("v1"), t.get("v2"), t.get("v3")) for t in ts], np.int64)
        cs = obj.find(ns + "components")
        if cs is not None:
            for c in cs:
                comps.append((c.get("objectid"), _3mf_transform(c.get("transform"))))
        objects[oid] = (name, V, F, comps)

    def flatten(oid, M):
        name, V, F, comps = objects[oid]
        out = []
        if V is not None and F is not None and len(F):
            out.append((V @ M[:3] + M[3], F))
        for cid, CM in comps:
            Mc = np.vstack([CM[:3] @ M[:3], CM[3] @ M[:3] + M[3]])
            out += flatten(cid, Mc)
        return out

    bodies = []
    build = root.find(ns + "build")
    items = list(build) if build is not None else [ET.Element("item", objectid=k) for k in objects]
    for it in items:
        oid = it.get("objectid")
        name = objects[oid][0]
        parts = flatten(oid, _3mf_transform(it.get("transform")))
        if not parts:
            continue
        Vs, Fs, off = [], [], 0
        for V, F in parts:
            Vs.append(V)
            Fs.append(F + off)
            off += V.shape[0]
        bodies.append(Body(name, np.vstack(Vs), np.vstack(Fs)))
    return bodies, unit


def _3mf_transform(s):
    """3MF affine transform as a (4,3) matrix acting on row vectors: p' = p @ M[:3] + M[3]."""
    if not s:
        return np.vstack([np.eye(3), np.zeros(3)])
    return np.array(s.split(), float).reshape(4, 3)


# ============================================================================== write
def write_stl(path, V, F, name="body"):
    """Binary STL."""
    tri = V[F].astype("<f4")
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)
    dt = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec = np.zeros(F.shape[0], dt)
    rec["n"], rec["v"] = n, tri
    with open(path, "wb") as f:
        f.write(name.encode()[:80].ljust(80, b" "))
        f.write(np.uint32(F.shape[0]).tobytes())
        f.write(rec.tobytes())


def write_3mf(path, bodies, unit="millimeter"):
    """Write a list of (name, V, F) as a multi-object 3MF file."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<model unit="{unit}" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">',
             "<resources>"]
    for i, (name, V, F) in enumerate(bodies, 1):
        lines.append(f'<object id="{i}" name="{name}" type="model"><mesh><vertices>')
        lines += [f'<vertex x="{x:.9g}" y="{y:.9g}" z="{z:.9g}"/>' for x, y, z in V]
        lines.append("</vertices><triangles>")
        lines += [f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in F]
        lines.append("</triangles></mesh></object>")
    lines.append("</resources><build>")
    lines += [f'<item objectid="{i}"/>' for i in range(1, len(bodies) + 1)]
    lines.append("</build></model>")
    ct = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/'
          'package/2006/content-types"><Default Extension="rels" ContentType="application/'
          'vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" '
          'ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.'
            'openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.'
            'model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/'
            '3dmodel"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", "\n".join(lines))


def write_vtk(path, mesh):
    """Legacy ASCII VTK unstructured grid (opens in ParaView/VisIt) with region ids and
    per-element quality."""
    P, T = mesh.points, mesh.tets
    from .quality import min_dihedral
    with open(path, "w") as f:
        f.write("# vtk DataFile Version 3.0\ntetforge mesh\nASCII\nDATASET UNSTRUCTURED_GRID\n")
        f.write(f"POINTS {P.shape[0]} double\n")
        np.savetxt(f, P, fmt="%.10g")
        f.write(f"CELLS {T.shape[0]} {5 * T.shape[0]}\n")
        np.savetxt(f, np.column_stack([np.full(T.shape[0], 4), T]), fmt="%d")
        f.write(f"CELL_TYPES {T.shape[0]}\n")
        np.savetxt(f, np.full(T.shape[0], 10), fmt="%d")
        f.write(f"CELL_DATA {T.shape[0]}\nSCALARS region int 1\nLOOKUP_TABLE default\n")
        np.savetxt(f, mesh.region, fmt="%d")
        f.write("SCALARS min_dihedral_deg double 1\nLOOKUP_TABLE default\n")
        np.savetxt(f, min_dihedral(P, T), fmt="%.4f")


def write_abaqus(path, mesh, unit="cm"):
    """Abaqus ``.inp`` for MCNP6 unstructured-mesh (UM) geometry.

    Layout (following LA-UR-17-22442 and LA-UR-23-28515):
      * one ``*Part`` per region (body), each with its own ``*Node`` block (nodes on
        interfaces are duplicated per part, positions identical -- the mesh is conformal),
      * ``*Elset`` ``SET_MATERIAL_<mat#>`` and ``SET_STATISTIC_<region#>`` in each part; every
        (material, statistic) combination becomes one MCNP pseudo-cell,
      * ``*Solid Section`` tying the material elset to ``*Material, name=<NAME>_<mat#>``,
      * an assembly with one ``*Instance`` per part, then ``*Material`` / ``*Density``
        (positive, g/cm^3 -- MCNP's converter turns it into a mass density).

    ``unit`` is the length unit written (MCNP works in cm).  Material names, numbers and
    densities come from the bodies (``Body.material``, ``material_id``, ``density``).
    Map pseudo-cells to MCNP cells with the EMBED card's ``matcell`` pairs.
    """
    f_scale = UNIT_TO_CM[mesh.unit] / UNIT_TO_CM[unit]
    P = mesh.points * f_scale
    nreg = len(mesh.region_names)
    mats = list(mesh.region_materials or [None] * nreg)
    mids = list(mesh.region_material_ids or [None] * nreg)
    dens = list(mesh.region_densities or [None] * nreg)
    # material numbers: explicit ids kept, others numbered after the largest explicit id
    names = [(_abq_name(m or n)).upper() for m, n in zip(mats, mesh.region_names)]
    by_name = {}
    nxt = max([i for i in mids if i] + [0]) + 1
    for i in range(nreg):
        if mids[i]:
            by_name.setdefault(names[i], mids[i])
    for i in range(nreg):
        if not mids[i]:
            if names[i] not in by_name:
                by_name[names[i]] = nxt
                nxt += 1
            mids[i] = by_name[names[i]]
    out = ["*Heading", f"** tetforge mesh: {mesh.tets.shape[0]} tets, length unit {unit}",
           "*Preprint, echo=NO, model=NO, history=NO, contact=NO", "**", "** PARTS", "**"]
    materials = {}
    parts = []
    for r in range(1, nreg + 1):
        T = mesh.tets[mesh.region == r]
        if T.shape[0] == 0:
            continue
        nodes, inv = np.unique(T, return_inverse=True)
        Tl = inv.reshape(T.shape) + 1
        part = _abq_part_name(mesh.region_names[r - 1])
        parts.append(part)
        mname = f"{names[r - 1]}_{mids[r - 1]:03d}"
        if mname not in materials or materials[mname] is None:
            materials[mname] = dens[r - 1]
        mset = f"SET_MATERIAL_{mids[r - 1]:03d}"
        sset = f"SET_STATISTIC_{r:03d}"
        ne = T.shape[0]
        out += [f"*Part, name={part}", "*Node"]
        out += [f"{i + 1}, {x:.10g}, {y:.10g}, {z:.10g}" for i, (x, y, z) in enumerate(P[nodes])]
        out.append("*Element, type=C3D4")
        out += [f"{i + 1}, {a}, {b}, {c}, {d}" for i, (a, b, c, d) in enumerate(Tl)]
        out += [f"*Elset, elset={sset}, generate", f"1, {ne}, 1",
                f"*Elset, elset={mset}, generate", f"1, {ne}, 1",
                f"*Solid Section, elset={mset}, material={mname}", ",", "*End Part", "**"]
    out += ["** ASSEMBLY", "**", "*Assembly, name=Assembly", "**"]
    for p in parts:
        out += [f"*Instance, name={p}-1, part={p}", "*End Instance", "**"]
    out += ["*End Assembly", "**", "** MATERIALS", "**"]
    missing = []
    for mname, d in materials.items():
        out += [f"*Material, name={mname}", "*Density"]
        if d is None:
            missing.append(mname)
            out += ["1.0,", "** density not set for this material: placeholder 1.0 g/cm^3"]
        else:
            out.append(f"{float(d):.8g},")
    with open(path, "w") as f:
        f.write("\n".join(out) + "\n")
    if missing:
        import warnings
        warnings.warn(f"no density set for {missing}; wrote placeholder 1.0 g/cm^3 "
                      "(set Body.density before meshing, or edit the file)")


_RESERVED = re.compile(r"(?i)(material|statistic|tally|source)")


def _abq_part_name(s):
    # MCNP: part names must not contain the elset keywords
    s = _RESERVED.sub(lambda m: m.group(0)[:3] + "_", _abq_name(s))
    return s.upper()


def _abq_name(s):
    s = re.sub(r"[^A-Za-z0-9_\-]", "_", str(s))
    return s if s and s[0].isalpha() else "P_" + s
