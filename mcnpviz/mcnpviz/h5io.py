"""
Readers for the HDF5 files MCNP 6.3 writes (manual LA-UR-26-23119 Rev. 1, Appendix D).

    kind(path)            "runtape" | "um" | "ptrac" | "unknown", from the file's content
    read_fmesh(path)      {tally id: MeshTally}   /results/mesh_tally   of a runtape (§D.4)
    read_um(path)         UMModel                 /unstructured_mesh    of an EEOUT h5 (§D.6)
    read_ptrac(path)      Ptrac                   /ptrack               of a ptrac h5  (§D.3)
    describe(path)        text tree of groups, datasets (shape, dtype) and attributes

File names are not trusted.  MCNP names these files after the input (``n=`` prefix), so a
runtape may be ``runtpe.h5``, ``inpr.h5`` or ``case.ir.h5``; the EEOUT file is whatever
``HDF5FILE=`` says on the EMBED card; PTRAC is ``ptrac.h5`` or ``<name>p.h5``.  ``kind``
looks inside instead.

What the manual does not pin down, and what is assumed here
-----------------------------------------------------------
Appendix D lists the names of the mesh-tally datasets but not their dimension order.
The reader therefore *checks* every assumption against the array shapes and records what
it did in ``MeshTally.notes`` (shown in the viewer).  The assumptions:

* ``mean`` / ``relative_standard_error`` are 5-D, seen by h5py as (time, energy, k, j, i)
  -- the reverse of MCNP's Fortran order (i, j, k, e, t).  This is what LANL's own example
  reader does (LA-UR-21-26363: "transpose converts indices to x, y, z, e, t").  If the sizes
  only fit another order, that order is used and noted.
* ``grid_*`` are bin *edges* (n + 1 values).  ``grid_energy`` starts at 0 MeV (§5.11.2
  note 1).  A total bin, when MCNP writes one, is one extra entry at the end of the energy or
  time axis (§D.4.2: "labeled energy_total / time_total").
* Cylindrical meshes: i = r, j = z, k = theta (FMESH card, §5.11.2).  ``grid_z`` and
  ``grid_r`` are measured from the mesh origin; theta is in revolutions (converted when the
  last edge is 2 pi or 360).  The origin, axis and theta = 0 direction come from ``coords``
  (fitted, which also reveals its index order) and ``basis_*``; failing that from
  ``/variable/<latest>/fmesh/<n>/{org,axs,vec}``.
* ``transformation_matrix`` (§D.4.2.9): rotation = entries 5-13, translation = the last
  three, entry 14 read as TR's m flag when it is +-1.  The manual's own example does not
  match its TR card, so a transformed mesh is flagged in the notes.

Processed mesh-tally results exist only when the FMESH card has ``out=xdmf`` (§5.11.2);
without it there is nothing to read and ``read_fmesh`` says so.
"""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

try:
    import h5py
except ImportError as e:                                   # pragma: no cover
    raise ImportError("mcnpviz needs h5py:  pip install h5py") from e

INF_ABS = 1e30          # |t| or |E| at or above this is shown as infinite


# =============================================================================== helpers
def _text(v) -> str:
    """An HDF5 string attribute/dataset (fixed-length bytes, padded) as a clean str."""
    if v is None:
        return ""
    if isinstance(v, np.ndarray):
        if v.size == 1:
            v = v.reshape(-1)[0]
        else:
            return " ".join(_text(x) for x in v.reshape(-1))
    if isinstance(v, (bytes, np.bytes_)):
        v = bytes(v).decode("utf-8", "replace")
    return str(v).replace("\x00", "").strip()


def _flag(v) -> bool:
    """Boolean attributes may be bool, int, an HDF5 enum, or strings like 'T' / 'true'."""
    if v is None:
        return False
    if isinstance(v, (bytes, np.bytes_, str)):
        return _text(v).lower() in ("t", "true", ".true.", "yes", "1")
    a = np.asarray(v).reshape(-1)
    return bool(a.size and a[0])


def _num(v, default=None):
    if v is None:
        return default
    a = np.asarray(v).reshape(-1)
    return a[0].item() if a.size else default


def _attrs(obj) -> dict:
    out = {}
    for k, v in obj.attrs.items():
        try:
            if isinstance(v, (bytes, np.bytes_, str)) or (
                    isinstance(v, np.ndarray) and v.dtype.kind in "SUO"):
                out[k] = _text(v)
            else:
                a = np.asarray(v)
                out[k] = a.item() if a.size == 1 else a.tolist()
        except Exception:                                  # pragma: no cover
            out[k] = repr(v)
    return out


def kind(path) -> str:
    """'runtape', 'um', 'ptrac' or 'unknown', decided by what the file contains."""
    with h5py.File(path, "r") as f:
        kf = _text(f["config_control"].attrs.get("kind_file")) if "config_control" in f else ""
        if "ptrack" in f:
            return "ptrac"
        if "unstructured_mesh" in f:                        # root level: an EEOUT / UM file
            return "um"
        if "results" in f or "variable" in f or kf.lower() == "runtape":
            return "runtape"
        if kf.lower() == "um_model":
            return "um"
    return "unknown"


def describe(path, max_attr_len=60) -> str:
    """A text tree of the file (like ``h5dump -H``): use it to check a real file's layout."""
    lines = []
    with h5py.File(path, "r") as f:
        def attr_text(obj, pad):
            for k, v in obj.attrs.items():
                s = _text(v) if not isinstance(v, np.ndarray) or v.dtype.kind in "SUO" \
                    else np.array2string(np.asarray(v).reshape(-1)[:8], threshold=8)
                s = str(s)
                lines.append(f"{pad}  @{k} = {s[:max_attr_len]}{'...' if len(s) > max_attr_len else ''}")

        def walk(name, obj, depth):
            pad = "  " * depth
            if isinstance(obj, h5py.Dataset):
                dt = obj.dtype
                dts = ("compound(" + ", ".join(dt.names) + ")") if dt.names else str(dt)
                lines.append(f"{pad}{name}  dataset {obj.shape} {dts}")
                attr_text(obj, pad)
            else:
                lines.append(f"{pad}{name}/")
                attr_text(obj, pad)
                for k in obj:
                    walk(k, obj[k], depth + 1)
        walk("/", f, 0)
    return "\n".join(lines)


# =============================================================================== FMESH
@dataclass
class MeshTally:
    """One FMESH tally from ``/results/mesh_tally/mesh_tally_<id>``.

    ``mean`` and ``rel_err`` are ordered ``[time, energy, i, j, k]`` with i, j, k =
    x, y, z (``geometry == "xyz"``) or r, z, theta (``"cyl"``).  When a total bin exists it
    is the last entry of its axis (``energy_total`` / ``time_total``)."""
    id: int
    geometry: str
    particle: int
    quantity: str
    tally_type: str
    edges: Tuple[np.ndarray, np.ndarray, np.ndarray]    # i, j, k bin edges (theta in revolutions)
    energy: np.ndarray                                   # energy bin edges, MeV
    time: np.ndarray                                     # time bin edges, shakes
    energy_total: bool
    time_total: bool
    mean: np.ndarray
    rel_err: np.ndarray
    origin: np.ndarray = field(default_factory=lambda: np.zeros(3))
    axis: np.ndarray = field(default_factory=lambda: np.array([0.0, 0.0, 1.0]))
    vector: np.ndarray = field(default_factory=lambda: np.array([1.0, 0.0, 0.0]))
    transform: Optional[Tuple[np.ndarray, np.ndarray]] = None   # (R rows = aux axes, O); main = O + R.T @ aux
    attrs: dict = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    @property
    def shape(self):
        return self.mean.shape[2:]

    @property
    def n_energy(self):
        return self.mean.shape[1]

    @property
    def n_time(self):
        return self.mean.shape[0]

    def energy_labels(self) -> List[str]:
        return _bin_labels(self.energy, self.energy_total, "MeV", self.n_energy)

    def time_labels(self) -> List[str]:
        return _bin_labels(self.time, self.time_total, "sh", self.n_time)

    def label(self) -> str:
        pname = PARTICLE_NAMES.get(self.particle, f"particle {self.particle}").lower()
        q = self.quantity.replace("_", " ") if self.quantity else self.tally_type
        return f"FMESH {self.id} : {pname} {q}".strip()


def _fmt(v: float) -> str:
    if not np.isfinite(v) or abs(v) >= INF_ABS:
        return "∞" if v > 0 else "−∞"
    return f"{v:.4g}"


def _bin_labels(edges, has_total, unit, n) -> List[str]:
    nb = n - 1 if has_total else n
    out = []
    for b in range(nb):
        if b + 1 < len(edges):
            lo, hi = edges[b], edges[b + 1]
            inf_lo = not np.isfinite(lo) or abs(lo) >= INF_ABS
            inf_hi = not np.isfinite(hi) or abs(hi) >= INF_ABS
            if inf_lo and inf_hi:
                out.append("all")
            elif inf_lo:
                out.append(f"< {_fmt(hi)} {unit}")
            elif not np.isfinite(hi) or abs(hi) >= INF_ABS:
                out.append(f"> {_fmt(lo)} {unit}")
            else:
                out.append(f"{_fmt(lo)} – {_fmt(hi)} {unit}")
        else:                                                # pragma: no cover
            out.append(f"bin {b + 1}")
    if has_total:
        out.append("total")
    return out


def _edges_from(grid, n_axis, name, notes, lower=0.0):
    """Bin edges for an energy/time axis of length n_axis (maybe incl. a total bin)."""
    g = np.asarray(grid, float).reshape(-1)
    if g.size == 0:
        return np.array([lower, np.inf]), n_axis == 2
    if g.size >= 2 and n_axis in (g.size - 1, g.size):
        nb = g.size - 1
        total = n_axis == nb + 1 and nb > 1
        if n_axis == g.size and nb == 1:
            # one bin + "total": MCNP prints no total for a single bin, so read it as
            # upper bounds instead
            notes.append(f"{name}: {g.size} values for {n_axis} bins; read as upper bounds")
            return np.concatenate([[lower], g]), False
        return g, total
    if n_axis in (g.size, g.size + 1):                      # upper bounds only
        notes.append(f"{name}: read as upper bin bounds (lower bound {lower:g} added)")
        e = np.concatenate([[lower], g])
        return e, n_axis == g.size + 1 and g.size > 1
    notes.append(f"{name}: {g.size} values do not fit {n_axis} bins; bins numbered instead")
    return np.arange(n_axis + 1, dtype=float), False


def read_fmesh(path) -> Dict[int, MeshTally]:
    """All mesh tallies with processed results in a runtape (``out=xdmf``)."""
    out: Dict[int, MeshTally] = {}
    with h5py.File(path, "r") as f:
        if "results/mesh_tally" not in f:
            raise ValueError(
                f"{path}: no /results/mesh_tally group.  MCNP writes processed FMESH results "
                "to the runtape only for mesh tallies with out=xdmf on the FMESH card "
                "(manual §5.11.2, §D.4); add it and rerun (a restart with out=xdmf also works).")
        var = _latest_variable(f)
        for name, g in f["results/mesh_tally"].items():
            m = re.fullmatch(r"mesh_tally_(\d+)", name)
            if not m or not isinstance(g, h5py.Group):
                continue
            out[int(m.group(1))] = _read_mesh_tally(int(m.group(1)), g, var)
    if not out:
        raise ValueError(f"{path}: /results/mesh_tally holds no mesh_tally_<n> groups")
    return dict(sorted(out.items()))


def _latest_variable(f):
    try:
        v = f["variable"]
        latest = _num(v["latest"][()]) if "latest" in v else None
        keys = sorted((k for k in v if k.isdigit()), key=int)
        if not keys:
            return None
        k = str(int(latest)) if latest is not None and str(int(latest)) in v else keys[-1]
        return v[k]
    except Exception:
        return None


def _fmesh_variable_entry(var, tally_id):
    """The /variable/<latest>/fmesh/<n> group whose ``id`` is tally_id (for org/axs/vec)."""
    if var is None or "fmesh" not in var:
        return None
    for k, g in var["fmesh"].items():
        if isinstance(g, h5py.Group) and "id" in g and int(_num(g["id"][()], -1)) == tally_id:
            return g
    return None


def _read_mesh_tally(tid, g, var) -> MeshTally:
    notes: List[str] = []
    attrs = _attrs(g)
    cs = attrs.get("coordinate_system", "").lower()
    cyl = cs.startswith("cyl") or "grid_r" in g
    names = ("grid_r", "grid_z", "grid_t") if cyl else ("grid_x", "grid_y", "grid_z")
    for n in names:
        if n not in g:
            raise ValueError(f"mesh_tally_{tid}: dataset {n} missing")
    sp = [np.asarray(g[n][()], float).reshape(-1) for n in names]
    if cyl:
        sp[2], how = _theta_revolutions(sp[2])
        if how:
            notes.append(f"grid_t: {how}")
    nsp = [len(e) - 1 for e in sp]
    mean = np.asarray(g["mean"][()], float)
    err = np.asarray(g["relative_standard_error"][()], float) if "relative_standard_error" in g \
        else np.zeros_like(mean)
    if "relative_standard_error" not in g:
        notes.append("no relative_standard_error dataset: errors shown as 0")
    ge = g["grid_energy"][()] if "grid_energy" in g else np.array([0.0, np.inf])
    gt = g["grid_time"][()] if "grid_time" in g else np.array([-np.inf, np.inf])
    ne_b = max(np.asarray(ge).size - 1, 1)
    nt_b = max(np.asarray(gt).size - 1, 1)

    perm = None
    coords_fit = None
    if cyl and "coords" in g:
        coords_fit = _fit_cyl_coords(np.asarray(g["coords"][()], float), sp, g)
        if coords_fit is not None:
            perm = coords_fit["perm"]                  # h5 spatial axes -> (r, z, theta)
    mean, err, order = _canonical(mean, err, nsp, ne_b, nt_b, perm, notes, tid)
    energy, etot = _edges_from(ge, mean.shape[1], "grid_energy", notes, 0.0)
    time, ttot = _edges_from(gt, mean.shape[0], "grid_time", notes, -np.inf)

    mt = MeshTally(id=tid, geometry="cyl" if cyl else "xyz",
                   particle=int(_num(attrs.get("particle_number"), 0) or 0),
                   quantity=attrs.get("tally_quantity", ""), tally_type=attrs.get("tally_type", ""),
                   edges=tuple(sp), energy=energy, time=time, energy_total=etot, time_total=ttot,
                   mean=mean, rel_err=err, attrs=attrs, notes=notes)
    if cyl:
        _cyl_frame(mt, g, var, coords_fit)
    if _flag(attrs.get("has_transformation")):
        if "transformation_matrix" in g:
            mt.transform = _tr_from_matrix(np.asarray(g["transformation_matrix"][()], float))
            notes.append("TR applied from transformation_matrix (rotation = entries 5-13, "
                         "translation = last 3; check against the deck's TR card)")
        else:
            notes.append("has_transformation is set but transformation_matrix is missing: "
                         "mesh drawn untransformed")
    return mt


def _theta_revolutions(t):
    last = float(t[-1]) if t.size else 1.0
    if abs(last - 1.0) < 1e-6 or last <= 1.0 + 1e-6:
        return t, ""
    if abs(last - 2 * np.pi) < 1e-4:
        return t / (2 * np.pi), "radians converted to revolutions"
    if abs(last - 360.0) < 1e-3:
        return t / 360.0, "degrees converted to revolutions"
    return t / last, f"last edge {last:g} taken as one revolution"


def _canonical(mean, err, nsp, ne_b, nt_b, perm, notes, tid):
    """Reorder to [t, e, i, j, k].  Default h5 order: (t, e, k, j, i)."""
    ni, nj, nk = nsp
    if mean.ndim < 5:
        # missing leading axes -> single time / energy bins
        mean = mean.reshape((1,) * (5 - mean.ndim) + mean.shape)
        err = err.reshape(mean.shape)
    if mean.ndim != 5:
        raise ValueError(f"mesh_tally_{tid}: mean has {mean.ndim} dimensions, expected 5")
    shp = mean.shape

    def fits(order):
        # order[a] = which canonical axis (0 t, 1 e, 2 i, 3 j, 4 k) h5 axis a holds
        want = {2: ni, 3: nj, 4: nk}
        for a, c in enumerate(order):
            n = shp[a]
            if c in want and n != want[c]:
                return False
            if c == 1 and n not in (ne_b, ne_b + 1, 1):
                return False
            if c == 0 and n not in (nt_b, nt_b + 1, 1):
                return False
        return True

    default = (0, 1, 4, 3, 2)
    if perm is not None:                     # spatial order known from coords: h5 axes 2..4
        cand = (0, 1) + tuple(2 + p for p in perm)
        if fits(cand):
            default = cand
    if fits(default):
        order = default
    else:
        hits = [p for p in itertools.permutations(range(5)) if fits(p)]
        if not hits:
            raise ValueError(
                f"mesh_tally_{tid}: mean shape {shp} does not fit the grids "
                f"(i, j, k bins {ni}, {nj}, {nk}; energy {ne_b}; time {nt_b})")
        order = hits[0]
        notes.append(f"mean shape {shp} did not fit the assumed (t, e, k, j, i) order; "
                     f"used h5 axes as {[('t', 'e', 'i', 'j', 'k')[c] for c in order]}")
    inv = np.argsort(order)                   # canonical axis c lives at h5 axis inv[c]
    return np.transpose(mean, inv), np.transpose(err, inv), order


def _fit_cyl_coords(coords, sp, g):
    """Fit P = o + z a + r (cos th v + sin th c) to the coords grid; returns the h5 axis
    order (h5 axis -> 0 r, 1 z, 2 theta) and o, a, v, c, or None."""
    r, z, t = sp
    th = 2 * np.pi * t
    sizes = (len(r), len(z), len(t))
    C = coords
    if C.ndim == 2 and C.shape[1] == 3:
        grids = []
        for order in itertools.permutations(range(3)):
            dims = tuple(sizes[o] for o in order)
            if np.prod(dims) == C.shape[0]:
                grids.append((order, C.reshape(dims + (3,))))
    elif C.ndim == 4 and C.shape[-1] == 3:
        grids = []
        for order in itertools.permutations(range(3)):
            if tuple(sizes[o] for o in order) == C.shape[:3]:
                grids.append((order, C))
    elif C.ndim == 4 and C.shape[0] == 3:
        return _fit_cyl_coords(np.moveaxis(C, 0, -1), sp, g)
    else:
        return None
    best = None
    for order, P in grids:
        axes = [None, None, None]
        for a, o in enumerate(order):
            axes[o] = a
        R, Z, T = np.meshgrid(r, z, th, indexing="ij")             # (nr+1, nz+1, nt+1)
        Pc = np.transpose(P, (axes[0], axes[1], axes[2], 3)).reshape(-1, 3)
        A = np.stack([np.ones(R.size), Z.ravel(), (R * np.cos(T)).ravel(),
                      (R * np.sin(T)).ravel()], 1)                 # P = A @ [o; a; v; c]
        sol, *_ = np.linalg.lstsq(A, Pc, rcond=None)
        res = float(np.sqrt(np.mean((A @ sol - Pc) ** 2)))
        if best is None or res < best["res"]:
            best = {"perm": tuple(order), "res": res, "o": sol[0], "a": sol[1],
                    "v": sol[2], "c": sol[3]}
    if best is None:
        return None
    scale = max(float(np.ptp(coords)), 1e-12)
    best["ok"] = best["res"] < 1e-5 * scale + 1e-9
    return best


def _cyl_frame(mt: MeshTally, g, var, fit):
    def unit(v):
        v = np.asarray(v, float).reshape(-1)[:3]
        n = np.linalg.norm(v)
        return v / n if n > 0 else None
    axis = unit(g["basis_axis"][()]) if "basis_axis" in g else None
    vec = unit(g["basis_vector"][()]) if "basis_vector" in g else None
    origin = None
    if fit is not None and fit["ok"]:
        origin = np.asarray(fit["o"], float)
        if axis is None:
            axis = unit(fit["a"])
        if vec is None:
            vec = unit(fit["v"])
    ent = _fmesh_variable_entry(var, mt.id)
    if ent is not None:
        if origin is None and "org" in ent:
            origin = np.asarray(ent["org"][()], float).reshape(-1)[:3]
        if axis is None and "axs" in ent:
            axis = unit(ent["axs"][()])
        if vec is None and "vec" in ent:
            vec = unit(ent["vec"][()])
    if origin is None:
        origin = np.zeros(3)
        mt.notes.append("cylinder origin not found (no coords, no /variable fmesh org): "
                        "assumed (0, 0, 0)")
    elif fit is not None and fit["ok"]:
        mt.notes.append("cylinder origin / axis fitted to coords "
                        f"(rms {fit['res']:.2g} cm)")
    axis = np.array([0.0, 0.0, 1.0]) if axis is None else axis
    vec = np.array([1.0, 0.0, 0.0]) if vec is None else vec
    vec = vec - np.dot(vec, axis) * axis                  # half-plane theta = 0 (§5.11.2 note 2)
    if np.linalg.norm(vec) < 1e-9:
        raise ValueError(f"mesh_tally_{mt.id}: AXS and VEC are parallel")
    mt.origin, mt.axis, mt.vector = origin, axis, vec / np.linalg.norm(vec)


def _tr_from_matrix(m):
    m = m.reshape(-1)
    if m.size >= 17:
        R = m[4:13].reshape(3, 3)
        flag = m[13]
        O = m[14:17]
    elif m.size >= 12:                                     # plain TR entries o(3) + B(9)
        O, R, flag = m[:3], m[3:12].reshape(3, 3), 1.0
    else:
        raise ValueError(f"transformation_matrix has {m.size} entries")
    U, _, Vt = np.linalg.svd(R)
    R = U @ Vt
    if abs(flag + 1) < 1e-9:                    # m = -1: O = main origin in aux coordinates
        O = -R.T @ O
    return R, O


# =============================================================================== EEOUT / UM
# XDMF element types (§D.6.2.1) -> (name, corner nodes, total nodes)
XDMF_TYPES = {6: ("tet", 4, 4), 38: ("tet", 4, 10), 8: ("wedge", 6, 6), 40: ("wedge", 6, 15),
              9: ("hex", 8, 8), 48: ("hex", 8, 20)}
# number_of_elements order (§D.6.2): tet4, wedge6, hex8, tet10, wedge15, hex20
NOE_ORDER = (6, 8, 9, 38, 40, 48)


@dataclass
class UMEdit:
    """An elemental edit: values per element (global element order) per (energy, time) bin."""
    number: int
    particles: Tuple[int, ...]
    energy_labels: List[str]
    time_labels: List[str]
    energy_total: bool
    time_total: bool
    values: np.ndarray                     # (n_time, n_energy, n_elements)
    errors: Optional[np.ndarray]           # same, or None when ERRORS=NO
    comment: str = ""

    def label(self):
        p = "+".join(PARTICLE_NAMES.get(q, str(q)).lower() for q in self.particles)
        return f"edit {self.number} : {p}" + (f" ({self.comment})" if self.comment else "")


@dataclass
class UMModel:
    """The unstructured mesh: welded nodes, elements (corner nodes), pseudo-cells, edits."""
    nodes: np.ndarray                      # (n, 3) cm, coincident nodes of different cells merged
    elem_type: np.ndarray                  # (m,) XDMF type
    conn: np.ndarray                       # (m, 8) corner node ids into nodes, -1 padded
    elem_cell: np.ndarray                  # (m,) index into cell_names
    volume: np.ndarray                     # (m,) cm^3 (NaN when absent)
    cell_names: List[str]
    cell_ids: List[int]
    part_names: List[str]
    cell_material: List[int]
    cell_density: List[float]
    edits: Dict[int, UMEdit]
    histories: Optional[int] = None
    notes: List[str] = field(default_factory=list)


_EDIT_RE = re.compile(r"edit_(\d+)_particle_([\d_]+?)"
                      r"(?:_energy_(?:bin_(\d+)|(total)))?(?:_time_(?:bin_(\d+)|(total)))?$")


def read_um(path) -> UMModel:
    """An EEOUT / UM HDF5 file: the mesh's nodes, elements, parts and edit results."""
    notes: List[str] = []
    with h5py.File(path, "r") as f:
        if "unstructured_mesh" not in f:
            raise ValueError(f"{path}: no /unstructured_mesh group (not an EEOUT/UM HDF5 file)")
        um = f["unstructured_mesh"]
        names = [_text(x) for x in um["cell_name"][()]] if "cell_name" in um else \
            [k for k in um if isinstance(um[k], h5py.Group)]
        hist = _num(um.attrs.get("number_of_histories"))
        node_blocks, types, conns, ecell, vols = [], [], [], [], []
        cids, parts, mats, dens = [], [], [], []
        edit_parts: Dict[str, list] = {}
        edit_meta: Dict[str, dict] = {}
        offset = 0
        for ci, name in enumerate(names):
            if name not in um:
                raise ValueError(f"cell group '{name}' listed in cell_name is missing")
            c = um[name]
            P = np.asarray(c["mesh/node_point"][()], float)
            if P.ndim != 2 or P.shape[1] != 3:
                if P.ndim == 2 and P.shape[0] == 3:
                    P = P.T
                    notes.append(f"{name}: node_point stored (3, n); transposed")
                else:
                    raise ValueError(f"{name}: node_point has shape {P.shape}")
            node_ids = np.asarray(c["mesh/node_id"][()], np.int64) if "mesh/node_id" in c else None
            noe = np.asarray(c.attrs.get("number_of_elements", [0] * 6), np.int64).reshape(-1)
            t, cn = _parse_connectivity(np.asarray(c["mesh/XDMF_connectivity"][()], np.int64),
                                        noe, name)
            if node_ids is not None and node_ids.size and cn.size and cn.max() >= P.shape[0]:
                # connectivity given in node ids rather than zero-based indices
                lut = {int(v): i for i, v in enumerate(node_ids)}
                cn = np.vectorize(lambda v: lut.get(int(v), -1) if v >= 0 else -1)(cn)
                notes.append(f"{name}: connectivity mapped through node_id")
            m = t.size
            node_blocks.append(P)
            types.append(t)
            conns.append(np.where(cn >= 0, cn + offset, -1))
            ecell.append(np.full(m, ci, np.int32))
            vol = np.asarray(c["volume/element_volume"][()], float) if "volume/element_volume" in c \
                else np.full(m, np.nan)
            vols.append(vol if vol.size == m else np.full(m, np.nan))
            offset += P.shape[0]
            cids.append(int(_num(c["cell_id"][()], ci + 1)) if "cell_id" in c else ci + 1)
            parts.append(_text(c.attrs.get("part_name", name)))
            mats.append(int(_num(c["material/material_id"][()], 0)) if "material/material_id" in c else 0)
            dens.append(float(_num(c["material/mass_density"][()], np.nan))
                        if "material/mass_density" in c else np.nan)
            if "edit" in c:
                for ename, eg in c["edit"].items():
                    if not isinstance(eg, h5py.Group) or "value" not in eg:
                        continue
                    v = np.asarray(eg["value"][()], float).reshape(-1)
                    er = np.asarray(eg["error"][()], float).reshape(-1) if "error" in eg else None
                    if v.size != m:
                        raise ValueError(f"{name}/edit/{ename}: {v.size} values for {m} elements")
                    edit_parts.setdefault(ename, [None] * len(names))[ci] = (v, er)
                    if ename not in edit_meta:
                        edit_meta[ename] = _attrs(eg)
        nodes = np.concatenate(node_blocks) if node_blocks else np.zeros((0, 3))
        conn = np.concatenate(conns) if conns else np.zeros((0, 8), np.int64)
        etype = np.concatenate(types) if types else np.zeros(0, np.int64)
        elem_cell = np.concatenate(ecell) if ecell else np.zeros(0, np.int32)
        volume = np.concatenate(vols) if vols else np.zeros(0)
    nodes, conn = _weld(nodes, conn)
    counts = [b.shape[0] for b in types]
    edits = _assemble_edits(edit_parts, edit_meta, counts, notes)
    return UMModel(nodes=nodes, elem_type=etype, conn=conn, elem_cell=elem_cell, volume=volume,
                   cell_names=names, cell_ids=cids, part_names=parts, cell_material=mats,
                   cell_density=dens, edits=edits,
                   histories=int(hist) if hist is not None else None, notes=notes)


def _parse_connectivity(flat, noe, name):
    """XDMF mixed connectivity [type, nodes..., type, nodes...] -> (types, corner conn)."""
    types_out, conn_out = [], []
    pos = 0
    blocks = [(t, int(noe[i])) for i, t in enumerate(NOE_ORDER) if i < noe.size and noe[i] > 0]
    if not blocks:                     # no counts: walk the array (slow path, small files)
        while pos < flat.size:
            t = int(flat[pos])
            if t not in XDMF_TYPES:
                raise ValueError(f"{name}: unknown XDMF element type {t} at {pos}")
            nn = XDMF_TYPES[t][2]
            blocks.append((t, 1))
            pos += 1 + nn
        pos = 0
        merged = []
        for t, n in blocks:
            if merged and merged[-1][0] == t:
                merged[-1] = (t, merged[-1][1] + 1)
            else:
                merged.append((t, n))
        blocks = merged
    for t, n in blocks:
        _, nc, nn = XDMF_TYPES[t]
        blk = flat[pos:pos + n * (nn + 1)]
        if blk.size != n * (nn + 1):
            raise ValueError(f"{name}: XDMF_connectivity is shorter than number_of_elements says")
        blk = blk.reshape(n, nn + 1)
        if not np.all(blk[:, 0] == t):
            raise ValueError(f"{name}: XDMF_connectivity element types do not follow "
                             "number_of_elements (expected all {t} in this block)")
        c = np.full((n, 8), -1, np.int64)
        c[:, :nc] = blk[:, 1:1 + nc]                      # corner nodes come first
        types_out.append(np.full(n, t, np.int64))
        conn_out.append(c)
        pos += n * (nn + 1)
    if pos != flat.size:
        raise ValueError(f"{name}: {flat.size - pos} unread XDMF_connectivity entries")
    if not types_out:
        return np.zeros(0, np.int64), np.zeros((0, 8), np.int64)
    return np.concatenate(types_out), np.concatenate(conn_out)


def _weld(nodes, conn, rel_tol=1e-9):
    """Merge coincident nodes (each pseudo-cell stores its own copy of shared nodes), so
    faces between pseudo-cells are shared and plane cuts look inside cleanly."""
    if nodes.shape[0] == 0:
        return nodes, conn
    span = float(np.ptp(nodes, axis=0).max()) or 1.0
    q = np.round(nodes / (span * rel_tol)).astype(np.int64)
    _, first, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    inv = inv.reshape(-1)
    welded = nodes[first]
    c = conn.copy()
    m = c >= 0
    c[m] = inv[c[m]]
    return welded, c


def _assemble_edits(parts, meta, counts, notes) -> Dict[int, UMEdit]:
    groups: Dict[Tuple[int, Tuple[int, ...]], dict] = {}
    for ename, per_cell in parts.items():
        m = _EDIT_RE.fullmatch(ename)
        if not m:
            notes.append(f"edit group '{ename}' not recognised; skipped")
            continue
        num = int(m.group(1))
        pts = tuple(int(p) for p in m.group(2).split("_") if p)
        eb = "total" if m.group(4) else (int(m.group(3)) if m.group(3) else None)
        tb = "total" if m.group(6) else (int(m.group(5)) if m.group(5) else None)
        g = groups.setdefault((num, pts), {"bins": {}, "meta": {}})
        g["bins"][(eb, tb)] = per_cell
        g["meta"][(eb, tb)] = meta.get(ename, {})
    out: Dict[int, UMEdit] = {}
    for (num, pts), g in sorted(groups.items()):
        ebins = sorted({k[0] for k in g["bins"] if isinstance(k[0], int)})
        tbins = sorted({k[1] for k in g["bins"] if isinstance(k[1], int)})
        # Table D.21: on an axis that has bins, a group without that axis' suffix is the
        # sum over it, i.e. the total (an explicit "..._total" wins if both exist)
        bins: Dict[tuple, list] = {}
        meta2: Dict[tuple, dict] = {}
        for (ek, tk), per_cell in sorted(g["bins"].items(), key=lambda kv: (
                kv[0][0] is None, kv[0][1] is None)):
            ek2 = "total" if (ek is None and ebins) else ek
            tk2 = "total" if (tk is None and tbins) else tk
            bins.setdefault((ek2, tk2), per_cell)
            meta2.setdefault((ek2, tk2), g["meta"][(ek, tk)])
        etot = bool(ebins) and any(k[0] == "total" for k in bins)
        ttot = bool(tbins) and any(k[1] == "total" for k in bins)
        e_keys = (ebins + (["total"] if etot else [])) if ebins else [None]
        t_keys = (tbins + (["total"] if ttot else [])) if tbins else [None]
        n = int(sum(counts))
        vals = np.full((len(t_keys), len(e_keys), n), np.nan)
        errs = np.full_like(vals, np.nan)
        have_err = False
        for ti, tk in enumerate(t_keys):
            for ei, ek in enumerate(e_keys):
                per_cell = bins.get((ek, tk))
                if per_cell is None:
                    continue
                pos = 0
                for ci, cnt in enumerate(counts):
                    item = per_cell[ci]
                    if item is not None:
                        vals[ti, ei, pos:pos + cnt] = item[0]
                        if item[1] is not None:
                            errs[ti, ei, pos:pos + cnt] = item[1]
                            have_err = True
                    pos += cnt
        e_lab = _um_labels(ebins, etot, meta2, "energy", "MeV", axis=0)
        t_lab = _um_labels(tbins, ttot, meta2, "time", "sh", axis=1)
        comment = ""
        for md in meta2.values():
            if md.get("comment"):
                comment = str(md["comment"])
                break
        if num in out:
            notes.append(f"edit {num} appears for several particle lists; kept the first")
            continue
        out[num] = UMEdit(number=num, particles=pts, energy_labels=e_lab, time_labels=t_lab,
                          energy_total=etot, time_total=ttot,
                          values=vals, errors=errs if have_err else None, comment=comment)
    return out


def _um_labels(bins, has_total, meta, what, unit, axis):
    if not bins:
        return ["all"]
    uppers = {}
    for key, md in meta.items():
        b = key[axis]
        if isinstance(b, int) and f"bin_{what}_upper" in md:
            uppers[b] = float(_num(md[f"bin_{what}_upper"]))
    labels = []
    prev = 0.0 if what == "energy" else None
    for b in bins:
        hi = uppers.get(b)
        if hi is None:
            labels.append(f"bin {b}")
        elif prev is None:
            labels.append(f"< {_fmt(hi)} {unit}")
        else:
            labels.append(f"{_fmt(prev)} – {_fmt(hi)} {unit}")
        prev = hi
    if has_total:
        labels.append("total")
    return labels


# =============================================================================== PTRAC
PARTICLE_NAMES = {1: "NEUTRON", 2: "PHOTON", 3: "ELECTRON", 4: "MU_MINUS", 5: "ANEUTRON",
                  6: "NU_E", 7: "NU_M", 8: "POSITRON", 9: "PROTON", 10: "LAMBDA0",
                  11: "SIGMA_PLUS", 12: "SIGMA_MINUS", 13: "XI0", 14: "XI_MINUS",
                  15: "OMEGA_MINUS", 16: "MU_PLUS", 17: "ANU_E", 18: "ANU_M", 19: "APROTON",
                  20: "PI_PLUS", 21: "PI_ZERO", 22: "K_PLUS", 23: "K0_SHORT", 24: "K0_LONG",
                  25: "ALAMBDA0", 26: "ASIGMA_PLUS", 27: "ASIGMA_MINUS", 28: "AXI0",
                  29: "XI_PLUS", 30: "AOMEGA_MINUS", 31: "DEUTERON", 32: "TRITON",
                  33: "HELION", 34: "ALPHA", 35: "PI_MINUS", 36: "K_MINUS", 37: "HEAVY_ION",
                  -1: "SIGMA_ZERO", -2: "ASIGMA_ZERO", -3: "PIDROGEN"}        # Table D.4
EVENT_CODES = {"source": 1000, "bank": 2000, "surface_crossing": 3000, "collision": 4000,
               "termination": 5000}                                          # Table D.2
EVENT_DATASETS = {"source": "Source", "bank": "Bank", "surface_crossing": "SurfaceCrossing",
                  "collision": "Collision", "termination": "Termination"}


@dataclass
class Tracks:
    """Particle tracks in drawing order: track t is points[start[t]:start[t+1]]."""
    points: np.ndarray        # (n, 3) cm
    energy: np.ndarray        # (n,) MeV, particle energy at each event (after it)
    time: np.ndarray          # (n,) shakes
    cell: np.ndarray          # (n,) cell id at each event
    event: np.ndarray         # (n,) event code (Table D.2)
    start: np.ndarray         # (n_tracks + 1,) offsets
    particle: np.ndarray      # (n_tracks,) particle number of the track
    nps: np.ndarray           # (n_tracks,) history of the track

    @property
    def n_tracks(self):
        return self.start.size - 1


@dataclass
class Ptrac:
    """A PTRAC HDF5 file read: the record log and its events by kind."""
    record: np.ndarray                    # RecordLog structured array
    events: Dict[str, np.ndarray]         # 'source', 'bank', ... -> structured arrays
    particle_names: Dict[int, str]
    event_codes: Dict[str, int]
    attrs: dict = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    @property
    def histories(self) -> np.ndarray:
        return np.unique(self.record["nps"]) if self.record.size else np.zeros(0, np.int64)

    def present_events(self) -> List[str]:
        return [k for k, a in self.events.items() if a.size]

    def tracks(self, max_histories: Optional[int] = None, nps_range=None) -> Tracks:
        """Tracks of the first ``max_histories`` histories (by NPS), or those in
        ``nps_range=(lo, hi)``.  Events are taken in RecordLog order within each history;
        a track starts at a source or bank event (or a new history) and ends at a
        termination.  With PTRAC event filters (EVENT=, FILTER=) only the written events
        are joined, so lines then skip what was not recorded."""
        rec = self.record
        if rec.size == 0:
            z = np.zeros(0)
            return Tracks(np.zeros((0, 3)), z, z, z.astype(int), z.astype(int),
                          np.zeros(1, np.int64), z.astype(int), z.astype(int))
        nps = rec["nps"].astype(np.int64)
        order = np.argsort(nps, kind="stable")             # keep the log order within a history
        if nps_range is not None:
            lo, hi = nps_range
            keep = (nps[order] >= lo) & (nps[order] <= hi)
            order = order[keep]
        elif max_histories is not None:
            hs = np.unique(nps)[:int(max_histories)]
            order = order[np.isin(nps[order], hs)]
        r = rec[order]
        code = r["type"].astype(np.int64)
        idx = r["event_array_index"].astype(np.int64)
        n = r.size
        P = np.full((n, 3), np.nan)
        E = np.full(n, np.nan)
        T = np.full(n, np.nan)
        C = np.zeros(n, np.int64)
        part = np.zeros(n, np.int64)
        for name, arr in self.events.items():
            c = self.event_codes[name]
            sel = np.flatnonzero(code == c)
            if not sel.size:
                continue
            if arr.size == 0:
                raise ValueError(f"RecordLog refers to {name} events but that dataset is empty")
            j = idx[sel]
            if j.max() >= arr.size or j.min() < 0:
                raise ValueError(f"RecordLog {name} index out of range ({j.max()} >= {arr.size})")
            a = arr[j]
            P[sel, 0], P[sel, 1], P[sel, 2] = a["x"], a["y"], a["z"]
            E[sel] = a["energy"]
            T[sel] = a["time"]
            if "cell_id" in a.dtype.names:
                C[sel] = a["cell_id"]
            part[sel] = a["particle_type"]
        known = np.isin(code, list(self.event_codes.values()))
        if not known.all():
            self.notes.append(f"{int((~known).sum())} RecordLog entries of unknown type skipped")
            keep = known
            P, E, T, C, part, code, r = P[keep], E[keep], T[keep], C[keep], part[keep], code[keep], r[keep]
            n = r.size
        hist = r["nps"].astype(np.int64)
        start_ev = np.isin(code, [self.event_codes["source"], self.event_codes["bank"]])
        new = np.zeros(n, bool)
        if n:
            new[0] = True
            new[1:] = (hist[1:] != hist[:-1]) | start_ev[1:] | \
                (code[:-1] == self.event_codes["termination"])
        starts = np.flatnonzero(new)
        start = np.concatenate([starts, [n]]).astype(np.int64)
        return Tracks(points=P, energy=E, time=T, cell=C, event=code, start=start,
                      particle=part[starts], nps=hist[starts])


def read_ptrac(path) -> Ptrac:
    """A PTRAC HDF5 file: its record log and events."""
    notes: List[str] = []
    with h5py.File(path, "r") as f:
        if "ptrack" not in f:
            raise ValueError(f"{path}: no /ptrack group (not an HDF5 PTRAC file; "
                             "use FILE=HDF5 on the PTRAC card, §5.13.6)")
        g = f["ptrack"]
        if "RecordLog" not in g:
            raise ValueError(f"{path}: /ptrack/RecordLog missing")
        rl = g["RecordLog"]
        record = rl[()]
        codes = dict(EVENT_CODES)
        try:
            enum = h5py.check_enum_dtype(rl.dtype["type"])
        except Exception:                                  # pragma: no cover
            enum = None
        if enum:
            low = {k.lower(): int(v) for k, v in enum.items()}
            for k in list(codes):
                if k in low:
                    codes[k] = low[k]
        names = dict(PARTICLE_NAMES)
        events = {}
        for key, dname in EVENT_DATASETS.items():
            if dname in g:
                d = g[dname]
                events[key] = d[()]
                if d.dtype.names and "particle_type" in d.dtype.names:
                    try:
                        pe = h5py.check_enum_dtype(d.dtype["particle_type"])
                    except Exception:                      # pragma: no cover
                        pe = None
                    if pe:
                        for k, v in pe.items():
                            names[int(v)] = str(k)
            else:
                events[key] = np.zeros(0)
                notes.append(f"/ptrack/{dname} missing (treated as empty)")
        attrs = _attrs(f["problem_info"]) if "problem_info" in f else {}
    return Ptrac(record=record, events=events, particle_names=names, event_codes=codes,
                 attrs=attrs, notes=notes)


def main(argv=None) -> int:                                    # python -m mcnpviz.h5io file.h5
    """``python -m mcnpviz.h5io file.h5``: the file's layout."""
    import argparse
    ap = argparse.ArgumentParser(prog="mcnpviz.h5io",
                                 description="Show the layout of an MCNP HDF5 file.")
    ap.add_argument("files", nargs="+")
    a = ap.parse_args(argv)
    for p in a.files:
        print(f"== {p}  ({kind(p)})")
        print(describe(p))
    return 0


if __name__ == "__main__":                                     # pragma: no cover
    raise SystemExit(main())
