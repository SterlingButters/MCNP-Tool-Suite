"""
Writers for small HDF5 files laid out like MCNP 6.3's (Appendix D), for tests and demos.

They encode the reader's assumptions (see ``h5io``), so a mismatch with a real MCNP file
shows up as a difference between ``describe(real)`` and ``describe(synthetic)``.

    write_runtape(path, [fmesh_spec, ...])   /results/mesh_tally   (§D.2.7.2, §D.4)
    write_eeout(path, [cell_spec, ...])      /unstructured_mesh    (§D.6)
    write_ptrac(path, histories)             /ptrack               (§D.3)
    box_tets(...)                            a structured tet mesh of a box (for UM tests)
"""
from __future__ import annotations

import numpy as np
import h5py

from .h5io import EVENT_CODES, PARTICLE_NAMES, XDMF_TYPES


def _s(text, n=256):
    """Fixed-length, blank-padded string, as MCNP's Fortran writes them."""
    return np.array(str(text).ljust(n)[:n].encode("ascii"), dtype=f"S{n}")


def _config(f, kind, version=(1, 0, 0)):
    g = f.create_group("config_control")
    g.attrs["kind_file"] = _s(kind)
    g.attrs["version_file"] = np.array(version, np.int32)
    g.attrs["code_name"] = _s("mcnp6 (synthetic test file)")
    p = f.create_group("problem_info")
    p.attrs["problem_title"] = _s("synthetic file written by mcnpviz.testing")


# ---------------------------------------------------------------------------- runtape
def write_runtape(path, tallies):
    """tallies: list of dicts with keys
        id, geometry ('xyz' | 'cyl'), edges (i, j, k edges; theta in revolutions),
        energy (edges), time (edges), mean / rel_err [t, e, i, j, k] (incl. total bins),
        particle (1), quantity, origin / axis / vector (cyl), tr ((R, O) or None),
        fortran_order (default True: h5 sees (t, e, k, j, i))."""
    with h5py.File(path, "w") as f:
        _config(f, "runtape")
        mt = f.create_group("results").create_group("mesh_tally")
        var = f.create_group("variable")
        var.create_dataset("latest", data=np.array([1], np.int32))
        fm = var.create_group("1").create_group("fmesh")
        for n, t in enumerate(tallies, 1):
            g = mt.create_group(f"mesh_tally_{t['id']}")
            cyl = t["geometry"] == "cyl"
            g.attrs["coordinate_system"] = _s("cylindrical" if cyl else "Cartesian")
            for flag in ("has_collision_binning", "has_comment_lines", "has_dose_response_function",
                         "has_flagged_cells", "has_flagged_surfaces", "has_score_multiplier",
                         "is_isotopic_reaction_rate_tally"):
                g.attrs[flag] = np.bool_(False)
            g.attrs["has_transformation"] = np.bool_(t.get("tr") is not None)
            g.attrs["multiplicative_factor"] = 1.0
            g.attrs["particle_number"] = np.int32(t.get("particle", 1))
            g.attrs["tally_quantity"] = _s(t.get("quantity", "track_length_particle_flux"))
            g.attrs["tally_type"] = _s("flux")
            g.attrs["number_of_normalizing_histories"] = np.int64(t.get("nps", 1000000))
            ei, ej, ek = (np.asarray(e, float) for e in t["edges"])
            names = ("grid_r", "grid_z", "grid_t") if cyl else ("grid_x", "grid_y", "grid_z")
            for nm, e in zip(names, (ei, ej, ek)):
                g.create_dataset(nm, data=e)
            g.create_dataset("grid_energy", data=np.asarray(t["energy"], float))
            g.create_dataset("grid_time", data=np.asarray(t["time"], float))
            perm = (0, 1, 4, 3, 2) if t.get("fortran_order", True) else (0, 1, 2, 3, 4)
            g.create_dataset("mean", data=np.transpose(np.asarray(t["mean"], float), perm))
            g.create_dataset("relative_standard_error",
                             data=np.transpose(np.asarray(t["rel_err"], float), perm))
            if cyl:
                o = np.asarray(t.get("origin", (0, 0, 0)), float)
                a = np.asarray(t.get("axis", (0, 0, 1)), float)
                a = a / np.linalg.norm(a)
                v = np.asarray(t.get("vector", (1, 0, 0)), float)
                v = v - v @ a * a
                v /= np.linalg.norm(v)
                c = np.cross(a, v)
                R, Z, TH = np.meshgrid(ei, ej, 2 * np.pi * ek, indexing="ij")
                P = (o + Z[..., None] * a + R[..., None] * (np.cos(TH)[..., None] * v
                                                            + np.sin(TH)[..., None] * c))
                # same index order as mean's spatial axes: (theta, z, r)
                g.create_dataset("coords", data=np.transpose(P, (2, 1, 0, 3)))
                g.create_dataset("basis_axis", data=a)
                g.create_dataset("basis_vector", data=v)
                g.create_dataset("basis_cross", data=c)
            if t.get("tr") is not None:
                R, O = t["tr"]
                m = np.zeros(17)
                m[0] = -n
                m[4:13] = np.asarray(R, float).reshape(-1)
                m[13] = 1
                m[14:17] = O
                g.create_dataset("transformation_matrix", data=m)
            v = fm.create_group(str(n))
            v.create_dataset("id", data=np.array([t["id"]], np.int32))
            v.create_dataset("org", data=np.asarray(t.get("origin", (ei[0], ej[0], ek[0])), float))
            v.create_dataset("axs", data=np.asarray(t.get("axis", (0, 0, 1)), float))
            v.create_dataset("vec", data=np.asarray(t.get("vector", (1, 0, 0)), float))
    return path


# ---------------------------------------------------------------------------- EEOUT
def write_eeout(path, cells, histories=1000000):
    """cells: list of dicts with keys
        name, part, cell_id, material, density,
        nodes (n, 3), blocks [(xdmf_type, conn (m, nn)), ...] in number_of_elements order,
        edits {group name: (values (m_total,), errors or None, attrs dict)}."""
    with h5py.File(path, "w") as f:
        _config(f, "um_model", (1, 0, 2))
        um = f.create_group("unstructured_mesh")
        um.attrs["model_description"] = _s("synthetic", 128)
        um.attrs["total_cells"] = np.int32(len(cells))
        m_tot = sum(sum(c.shape[0] for _, c in cell["blocks"]) for cell in cells)
        um.attrs["total_elements"] = np.int32(m_tot)
        um.attrs["total_parts"] = np.int32(len({c["part"] for c in cells}))
        um.attrs["total_part_elements"] = np.int32(m_tot)
        um.attrs["number_of_histories"] = np.int64(histories)
        um.create_dataset("cell_name", data=np.array([_s(c["name"], 128) for c in cells]))
        order = (6, 8, 9, 38, 40, 48)
        for cell in cells:
            g = um.create_group(cell["name"])
            g.attrs["part_name"] = _s(cell["part"], 128)
            g.create_dataset("cell_id", data=np.array([cell["cell_id"]], np.int32))
            nodes = np.asarray(cell["nodes"], float)
            g.attrs["number_of_nodes"] = np.int32(nodes.shape[0])
            noe = np.zeros(6, np.int32)
            flat, vols = [], []
            for t, conn in cell["blocks"]:
                noe[order.index(t)] += conn.shape[0]
                assert conn.shape[1] == XDMF_TYPES[t][2]
                flat.append(np.concatenate([np.full((conn.shape[0], 1), t), conn], 1).reshape(-1))
                if XDMF_TYPES[t][0] == "tet":
                    P = nodes[conn[:, :4]]
                    vols.append(np.abs(np.einsum("ij,ij->i", P[:, 1] - P[:, 0], np.cross(
                        P[:, 2] - P[:, 0], P[:, 3] - P[:, 0]))) / 6)
                else:
                    vols.append(np.full(conn.shape[0], np.nan))
            g.attrs["number_of_elements"] = noe
            mesh = g.create_group("mesh")
            mesh.create_dataset("node_point", data=nodes)
            mesh.create_dataset("XDMF_connectivity", data=np.concatenate(flat).astype(np.int32))
            vg = g.create_group("volume")
            vol = np.concatenate(vols)
            vg.attrs["cell_volume"] = float(np.nansum(vol))
            vg.create_dataset("element_volume", data=vol)
            mg = g.create_group("material")
            mg.create_dataset("material_id", data=np.array([cell["material"]], np.int32))
            mg.create_dataset("mass_density", data=np.array([cell["density"]], float))
            eg = g.create_group("edit")
            for ename, (vals, errs, attrs) in cell.get("edits", {}).items():
                sg = eg.create_group(ename)
                sg.create_dataset("value", data=np.asarray(vals, float))
                if errs is not None:
                    sg.create_dataset("error", data=np.asarray(errs, float))
                for k, v in (attrs or {}).items():
                    sg.attrs[k] = v
    return path


def box_tets(lo, hi, n):
    """Tets filling a box: n = (nx, ny, nz) hexes, each split into 6 tets.
    Returns (nodes (N, 3), tets (M, 4), hex index of each tet)."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    nx, ny, nz = n
    xs, ys, zs = (np.linspace(lo[a], hi[a], k + 1) for a, k in enumerate(n))
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    nodes = np.stack([X.ravel(), Y.ravel(), Z.ravel()], 1)
    nid = np.arange(nodes.shape[0]).reshape(nx + 1, ny + 1, nz + 1)
    i, j, k = (a.ravel() for a in np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz),
                                              indexing="ij"))
    c = [nid[i + a, j + b, k + d] for a, b, d in
         ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1))]
    # Kuhn split of the cube along diagonal 0-6
    split = ((0, 1, 2, 6), (0, 2, 3, 6), (0, 3, 7, 6), (0, 7, 4, 6), (0, 4, 5, 6), (0, 5, 1, 6))
    tets = np.concatenate([np.stack([c[a], c[b], c[d], c[e]], 1) for a, b, d, e in split])
    hexid = np.tile(np.arange(i.size), 6)
    return nodes, tets, hexid


# ---------------------------------------------------------------------------- PTRAC
def _ptrac_dtypes():
    ptype = h5py.enum_dtype({v: k for k, v in PARTICLE_NAMES.items()}, basetype="i4")
    etype = h5py.enum_dtype(dict(EVENT_CODES), basetype="i4")
    common = [("x", "f8"), ("y", "f8"), ("z", "f8"), ("u", "f8"), ("v", "f8"), ("w", "f8"),
              ("energy", "f8"), ("weight", "f8"), ("time", "f8"), ("nps", "i8"), ("node", "i4"),
              ("material_id", "i4"), ("cell_id", "i4"), ("num_collisions_this_branch", "i4")]
    bank_t = h5py.enum_dtype({"BANK_N_XG": 8, "BANK_N_XN_F": 7, "BANK_DXT_TRACK": 1}, basetype="i4")
    return {
        "RecordLog": np.dtype([("nps", "i8"), ("node", "i4"), ("event_array_index", "i8"),
                               ("type", etype)]),
        "Source": np.dtype(common + [("source_type", "i4"), ("particle_type", ptype)]),
        "Bank": np.dtype(common + [("reaction_type", "i4"), ("bank_type", bank_t),
                                   ("zaid", "i4"), ("particle_type", ptype)]),
        "Collision": np.dtype(common + [("reaction_type", "i4"), ("zaid", "i4"),
                                        ("particle_type", ptype)]),
        "SurfaceCrossing": np.dtype(common + [("surface_id", "f8"), ("surface_normal_cosine", "f8"),
                                              ("particle_type", ptype)]),
        "Termination": np.dtype(common + [("termination_type", "i4"), ("particle_type", ptype)]),
    }


def write_ptrac(path, histories):
    """histories: {nps: [event, ...]} with each event a dict
        kind ('source' | 'bank' | 'collision' | 'surface_crossing' | 'termination'),
        x, y, z, energy, time, cell, particle (1 n, 2 photon, ...)
    in the order MCNP processes them (primary track, then banked tracks last-in-first-out)."""
    dts = _ptrac_dtypes()
    names = {"source": "Source", "bank": "Bank", "collision": "Collision",
             "surface_crossing": "SurfaceCrossing", "termination": "Termination"}
    rows = {k: [] for k in names}
    log = []
    for nps, events in histories.items():
        for ev in events:
            k = ev["kind"]
            d = dts[names[k]]
            r = np.zeros((), d)
            for fld in ("x", "y", "z", "energy", "time"):
                r[fld] = ev.get(fld, 0.0)
            r["u"], r["v"], r["w"] = ev.get("dir", (0.0, 0.0, 1.0))
            r["weight"] = 1.0
            r["nps"] = nps
            r["cell_id"] = ev.get("cell", 0)
            r["particle_type"] = ev.get("particle", 1)
            log.append((nps, 0, len(rows[k]), EVENT_CODES[k]))
            rows[k].append(r)
    with h5py.File(path, "w") as f:
        _config(f, "ptrac")
        g = f.create_group("ptrack")
        rec = np.array(log, dtype=dts["RecordLog"]) if log else np.zeros(0, dts["RecordLog"])
        g.create_dataset("RecordLog", data=rec)
        for k, dname in names.items():
            arr = np.array(rows[k], dtype=dts[dname]) if rows[k] else np.zeros(0, dts[dname])
            g.create_dataset(dname, data=arr)
    return path


# ---------------------------------------------------------------------------- MESHTAL
def write_meshtal(path, tallies, nps=1e6, banner=True):
    """A text MESHTAL file in MCNP's layouts (as read by ``meshtal``).

    Each tally spec: dict(id, particle="neutron", geometry="xyz"|"cyl", edges=(i, j, k),
    energy=[edges], time=[edges] or None, mean, rel_err (shape [t, e, i, j, k] including
    total bins when there is more than one bin), layout="col"|"cf"|"ij"|"ik"|"jk",
    origin, axis, vec (cylindrical)). Values are written as MCNP does: upper bounds in the
    Energy / Time columns, 'Total' for the total bin, Fortran fixed width (a negative
    value runs into the column before it)."""
    out = []
    if banner:
        out.append("mcnp   version 6.3.0 ld=02/14/24  probid =  11/13/26 12:00:00 ")
    out += [" synthetic MESHTAL written by mcnpviz.testing",
            f" Number of histories used for normalizing tallies = {nps:24.2f}", ""]
    for t in tallies:
        out += _meshtal_block(t)
    with open(path, "w") as fh:
        fh.write("\n".join(out) + "\n")


def _meshtal_block(t):
    geo = t.get("geometry", "xyz")
    ei, ej, ek = (np.asarray(e, float) for e in t["edges"])
    energy = np.asarray(t.get("energy", [0.0, 1e36]), float)
    time = t.get("time")
    mean, err = np.asarray(t["mean"], float), np.asarray(t["rel_err"], float)
    lay = t.get("layout", "col")
    L = [f" Mesh Tally Number{t['id']:10d}", f" {t.get('particle', 'neutron')}  mesh tally.", "",
         " Tally bin boundaries:"]
    row = lambda v, w=10, p=2: "".join(f"{x:{w}.{p}f}" for x in v)
    if geo == "cyl":
        o, a, v = (t.get(k, d) for k, d in (("origin", (0, 0, 0)), ("axis", (0, 0, 1)),
                                            ("vec", (1, 0, 0))))
        L.append("               origin at " + " ".join(f"{x:10.2E}" for x in o) + " axis in "
                 + " ".join(f"{x:10.2E}" for x in a) + " direction, VEC direction "
                 + " ".join(f"{x:10.2E}" for x in v))
        L += [f"    R direction:{row(ei)}", f"    Z direction:{row(ej)}",
              f"    Theta direction (revolutions):{row(ek, 10, 3)}"]
        names = ("R", "Z", "Th")
    else:
        L += [f"    X direction:{row(ei)}", f"    Y direction:{row(ej)}",
              f"    Z direction:{row(ek)}"]
        names = ("X", "Y", "Z")
    L.append("    Energy bin boundaries: " + " ".join(f"{x:.2E}" for x in energy))
    if time is not None:
        L.append("    Time bin boundaries: " + " ".join(f"{x:.2E}" for x in time))
    L.append("")
    ne, nt = energy.size - 1, (len(time) - 1 if time is not None else 1)
    e_lab = [f"{energy[k + 1]:.3E}" for k in range(ne)] + (["Total"] if ne > 1 else [])
    t_lab = ([f"{time[k + 1]:.3E}" for k in range(nt)] + (["Total"] if nt > 1 else [])
             if time is not None else [None])
    ci, cj, ck = (0.5 * (e[1:] + e[:-1]) for e in (ei, ej, ek))
    if lay in ("col", "cf"):
        head = ("   Time   " if time is not None else "") + ("   Energy   " if ne > 1 else "")
        head += f"      {names[0]}         {names[1]}         {names[2]}     Result     Rel Error"
        if lay == "cf":
            head += "     Volume    Rslt * Vol"
        L.append(head)
        for ti, tl in enumerate(t_lab):
            for e, el in enumerate(e_lab):
                for i, x in enumerate(ci):
                    for j, y in enumerate(cj):
                        for k, z in enumerate(ck):
                            s = (f"{tl:>10} " if tl else "") + (f"{el:>10} " if ne > 1 else "")
                            v, r = mean[ti, e, i, j, k], err[ti, e, i, j, k]
                            s += f"{x:10.3f}{y:10.3f}{z:10.3f}{v:12.5E}{r:12.5E}"
                            if lay == "cf":
                                s += f"{1.0:12.5E}{v:12.5E}"
                            L.append(s)
        L.append("")
        return L
    across, down = {"ij": (0, 1), "ik": (0, 2), "jk": (1, 2)}[lay]
    plane = 3 - across - down
    C = (ci, cj, ck)
    E = (ei, ej, ek)
    for ti, tl in enumerate(t_lab):
        if tl is not None:
            L += ["Total Time Bin" if tl == "Total" else
                  f"Time Bin: {time[ti]:.2E} - {time[ti + 1]:.2E} sh", ""]
        for e, el in enumerate(e_lab):
            L += ["Total Energy Bin" if el == "Total" else
                  f"Energy Bin: {energy[e]:.2E} - {energy[e + 1]:.2E} MeV", ""]
            for b in range(C[plane].size):
                L += [f"  {names[plane]} bin: {E[plane][b]:10.2f}   - {E[plane][b + 1]:10.2f}", "",
                      f"     Tally Results:  {names[across]} (across) by {names[down]} (down)",
                      "              " + "".join(f"{c:12.2f}" for c in C[across])]
                for what in ("mean", "err"):
                    if what == "err":
                        L += ["", "     Relative Errors",
                              "              " + "".join(f"{c:12.2f}" for c in C[across])]
                    for r_, cd in enumerate(C[down]):
                        vals = []
                        for c_ in range(C[across].size):
                            idx = [0, 0, 0]
                            idx[plane], idx[across], idx[down] = b, c_, r_
                            a = (mean if what == "mean" else err)[(ti, e, *idx)]
                            vals.append(f"{a:12.5E}" if what == "mean" else f"{a:12.5f}")
                        L.append(f"   {cd:10.2f}" + "".join(vals))
                L.append("")
    L.append("")
    return L
