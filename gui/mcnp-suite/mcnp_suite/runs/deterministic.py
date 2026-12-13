"""The deck as a deterministic (S_N) problem, solved with ``ordinates``.

    settings = defaults(text)                    # mesh, groups, solver ... from the deck
    problem = build(text, settings, xsdir_path, log)
    result = run(problem, settings, log)         # forward tallies, or a .ww file (CADIS)

What is taken from the deck, and how:

* geometry: every voxel of a rectangular mesh is sampled at s x s x s points (mcnpviz's
  CSG locator); a voxel holding several cells gets the volume-fraction mixture of their
  materials, cells of zero importance become a black absorber (MCNP kills there);
* materials: the M cards, with the tables MCNP itself would load (the suite's resolver:
  MX, the suffix, NLIB, M0, xsdir order), collapsed by ``ordinates.Library`` at the
  densities the cells use; MT cards name S(alpha, beta) tables for the nuclide they bind;
* source: SDEF reduced to what a deterministic solve takes -- fixed or distributed POS
  (point sources), CEL and X / Y / Z boxes (volume sources), ERG as a value or a
  distribution (SI L / H / A with SP D, -2 Maxwell, -3 Watt); one particle type;
* tallies: F1 / F2 on PX / PY / PZ planes, F4 on cells, F5 points, FMESH (rectangular),
  with their E bins and DE / DF dose functions.

Geometry "tets": a deck whose geometry is an embedded tet mesh (EMBED, Abaqus) is solved
on that mesh as it is (``ordinates.TetMesh``): each tet takes the material of the cell its
pseudo-cell is mapped to (MATCELL), the mesh placed where its fill cell puts it (FILL and
TRCL transformations). Around the mesh is vacuum. The rectangular mesh of the settings is
then where the flux maps, FMESH tallies and weight windows go.

Repeated structures (U / FILL / LAT, transformed fills) are sampled like any geometry: each
point gets its innermost cell, with that cell's material, density and importance. A cell of
a universe is therefore every instance of it at once, so a tally or CEL source on it covers
all instances; a path to one instance (``(1 < 10[0 0 0] < 20)``) can't be told apart and is
refused rather than read as a list of cells.

Anything else is reported in the notes rather than guessed at.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

KILL_SIGMA = 50.0                 # 1/cm: what an importance-zero cell absorbs
MAX_MIXTURES = 400

from ..nucdata.thermal import SAB_TARGETS  # noqa: E402  (table -> bound nuclide)


# ============================================================================ settings
def defaults(text: str = "") -> dict:
    """The settings the tab starts from (mesh box from the deck's surfaces)."""
    s = {"mode": "cadis", "geometry": "voxels", "scheme_tets": "ld",
         "lo": [-10.0, -10.0, -10.0], "hi": [10.0, 10.0, 10.0],
         "cells": [20, 20, 20], "sample": 2, "groups_n": 27, "thermal_groups": 4,
         "groups_p": 12, "pn": 3, "quadrature": "qr4x4", "scheme": "sc", "solver": "gmres",
         "accel": None, "tol": 1e-4, "self_shielding": "mixture", "thermal": "free_gas",
         "fission": True, "extrapolate": False, "ratio": 5.0, "tallies": [],
         "secondaries": True, "ww_bins": None}
    if text:
        try:
            box = material_box(text)
            if box is not None:
                s["lo"], s["hi"] = box
                L = np.array(s["hi"]) - np.array(s["lo"])
                h = max(L.max() / 30.0, 1e-3)
                s["cells"] = [int(max(1, min(80, round(v / h)))) for v in L]
        except Exception:                                   # noqa: BLE001 - keep defaults
            pass
    return s


def material_box(text: str):
    """The box around the real-world cells that hold material or are filled (rounded out
    to whole cm, with a little room): the union of the extents of the surfaces they are
    made of (and of the cells they name with #), so the outer void and the graveyard are
    left out. Read from the cards alone: a grid of located points cost seconds on a deck
    whose void is the complement of a thousand bodies."""
    from mcnpcsg.expr import ast_refs
    m = _model(text)
    sids: set = set()
    seen: set = set()
    todo = [c.ast for c in m.cells.values() if c.universe == 0 and not c.dead
            and c.ast is not None and (c.mat or c.is_filled)]
    while todo:
        refs, crefs = set(), set()
        ast_refs(todo.pop(), refs, crefs)
        sids |= refs
        for cid in crefs - seen:
            seen.add(cid)
            other = m.cells.get(cid)
            if other is not None and other.ast is not None:
                todo.append(other.ast)
    lo, hi = np.full(3, math.inf), np.full(3, -math.inf)
    for sid in sids:
        sf = m.surfaces.get(sid)
        e = sf.main_extent() if sf is not None and sf.supported else None
        if e is None:
            continue
        for k in range(3):
            v = [x for x in e[k] if math.isfinite(x)]
            if v:
                lo[k], hi[k] = min(lo[k], min(v)), max(hi[k], max(v))
    if not (np.isfinite(lo).all() and np.isfinite(hi).all()) or np.any(hi <= lo):
        return None
    # padded by 1/47 of the model's size (and kept inside it), so a source on the edge of
    # the material is inside the mesh
    b = m.guess_bounds(pad=0.0)
    step = [(b[2 * k + 1] - b[2 * k]) / 47 for k in range(3)]
    return ([float(math.floor(max(lo[k] - step[k], b[2 * k]))) for k in range(3)],
            [float(math.ceil(min(hi[k] + step[k], b[2 * k + 1]))) for k in range(3)])


def apply_preset(settings: dict, mode: str) -> dict:
    """The mode's preset from ``ordinates.options`` on top of the settings."""
    from ordinates import options
    p = options.PRESETS["fw_cadis" if mode == "fw_cadis" else mode]["settings"]
    out = dict(settings, mode=mode)
    for k_in, k_out in (("quadrature", "quadrature"), ("pn", "pn"), ("tol", "tol"),
                        ("thermal", "thermal"), ("scheme_grid", "scheme"),
                        ("extrapolate", "extrapolate")):
        if k_in in p:
            out[k_out] = p[k_in]
    if "extrapolate" not in p:
        out["extrapolate"] = False
    return out


# ============================================================================ deck pieces
def _model(text):
    from mcnpviz import csg
    return csg.MCNPModel.from_string(text)


def _data_cards(text):
    from .. import deck
    b = deck.syntax.blocks(text or "")
    return deck.syntax.cards(b.lines, *b.data) if b.data else []


def _floats(tokens):
    out = []
    for t in tokens:
        try:
            out.append(float(t))
        except ValueError:
            pass
    return out


def tally_choices(text: str) -> List[dict]:
    """[{value, label, ok, why}] for the deck's tallies, as the tab lists them."""
    from .. import deck
    p = deck.parse(text or "")
    out = []
    model = None
    for t in p["tallies"]:
        if not t["in_deck"]:
            continue
        ok, why = True, ""
        if not t["mesh"] and t["type"] not in (1, 2, 4, 5):
            ok, why = False, "only F1, F2, F4, F5 and FMESH"
        elif t["type"] in (1, 2) and not t["mesh"]:
            model = model or _model(text)
            sids = [int(abs(v)) for v in _floats(re.findall(r"[-\d.]+", t["on"]))]
            bad = [s for s in sids if (model.surfaces.get(s) is None
                                       or model.surfaces[s].kind not in ("px", "py", "pz"))]
            if bad:
                ok, why = False, "surface tallies only on PX / PY / PZ planes"
        if ok and _chain(t["on"]):
            ok, why = False, ("a path into a repeated structure (… < …): the solve knows a "
                              "universe's cell only over all its instances")
        on = t["on"][:40]
        what = ("mesh" if t["mesh"] else {1: "surfaces", 2: "surfaces", 4: "cells",
                                          5: "at"}.get(t["type"], ""))
        if what in ("surfaces", "cells") and len(on.split()) == 1:
            what = what[:-1]
        out.append({"value": t["id"], "ok": ok, "why": why, "tally": t["tally"],
                    "on": f"{what} {on}".strip() if on else "",
                    "label": f"{t['tally']} · {what} {on}".rstrip(" ·") if on else t["tally"]})
    return out


# ============================================================================ problem
@dataclass
class Built:
    grid: object
    xs: object
    sources: list
    tallies: list
    cell_of: np.ndarray                 # majority deck cell of each voxel
    materials: List[str]                # names of the cross-section materials
    particle: str
    notes: List[str] = field(default_factory=list)
    timings: Dict[str, float] = field(default_factory=dict)
    sdef_text: str = ""
    # for the secondary-photon breakdown: the library and its materials (one per deck
    # material and density), each voxel's volume fraction of them, the M-card token of
    # each table, and every M-card token of the deck
    lib: object = None
    od_mats: list = field(default_factory=list)
    fractions: Optional[np.ndarray] = None          # (voxels, base materials)
    tokens: Dict[str, str] = field(default_factory=dict)
    all_tokens: List[str] = field(default_factory=list)
    production: list = field(default_factory=list)  # (table, base material, atoms, by MTRP)
    reaction_names: Dict[int, str] = field(default_factory=dict)
    wgrid: object = None                # a tet solve: the Grid for maps and weight windows
    samples: Optional[np.ndarray] = None  # each voxel's sampled deck cells (voxels, s³)


def has_tets(text: str) -> bool:
    """Whether the deck embeds an unstructured mesh (EMBED) that can be solved on."""
    from ..geometry import umesh
    try:
        return any(e.fmt == "abaqus" for e in umesh.embedded_meshes(text or ""))
    except Exception:                                    # noqa: BLE001 - the deck mid-edit
        return False


def tet_mesh(text: str, folder: Optional[str], log: Callable = print):
    """(points (n, 3) cm in the real world, tets (m, 4), deck cell of each tet, notes) of
    the deck's embedded meshes: their tets (second-order ones by their corners), each with
    the cell MATCELL maps its pseudo-cell to, moved as their fill cell's FILL and TRCL say."""
    from ..geometry import transforms as T
    from ..geometry import umesh
    from ..geometry.lattices import _blocks, _cells
    notes: List[str] = []
    lines, (c0, c1), _ = _blocks(text)
    cells = _cells(lines, c0, c1)
    moves = T.read(text)["cells"]
    P, TT, C = [], [], []
    base = 0
    for e in umesh.embedded_meshes(text):
        if e.fmt != "abaqus":
            notes.append(f"EMBED{e.universe}: {e.fmt} meshes aren't read: left out")
            continue
        path = e.file if os.path.isabs(e.file) else os.path.join(folder or os.getcwd(), e.file)
        if not e.file or not os.path.isfile(path):
            raise ValueError(f"{e.file or 'the mesh file'} not found next to the deck"
                             + ("" if folder else " (save the deck first)"))
        holders = [c for c in cells if (c["fill"] or {}).get("single") == e.universe]
        if not holders:
            notes.append(f"EMBED{e.universe}: no cell holds universe {e.universe}: left out")
            continue
        h = holders[0]
        if h["u"]:
            raise ValueError(f"EMBED{e.universe}'s fill cell {h['id']} is inside universe "
                             f"{h['u']}: only a mesh in the real world is solved on")
        if len(holders) > 1:
            notes.append(f"EMBED{e.universe} fills cells "
                         f"{', '.join(str(c['id']) for c in holders)}: solved in cell "
                         f"{h['id']} only")
        log(f"reading {e.file}")
        m = umesh.read_abaqus(path)
        pts = m.points * e.length
        rec = moves.get(h["id"]) or {}
        f = rec.get("fill") or {}
        if f.get("kind") in ("inline", "tr") and not f.get("error"):
            pts = pts @ np.asarray(f["Q"]).T + np.asarray(f["d"])
        if rec.get("kind") in ("inline", "tr") and not rec.get("error"):
            pts = pts @ np.asarray(rec["Q"]).T + np.asarray(rec["d"])
        other = 0
        for k, elems in enumerate(m.cells, start=1):
            cid = e.matcell.get(k)
            for n_corner, conn in elems:
                if n_corner != 4:
                    other += len(conn)
                    continue
                if cid is None:
                    notes.append(f"EMBED{e.universe}: mesh cell {k} not on MATCELL: left out")
                    break
                TT.append(np.asarray(conn)[:, :4] + base)
                C.append(np.full(len(conn), cid, np.int64))
        if other:
            notes.append(f"EMBED{e.universe}: {other:,} wedges / hexahedra left out (tets "
                         "only)")
        P.append(pts)
        base += len(pts)
    if not TT:
        raise ValueError("the deck's embedded meshes have no tets to solve on")
    notes.append("solved on the embedded tet mesh only: around it is vacuum (its "
                 "background cell and the rest of the deck aren't part of the solve)")
    return np.vstack(P), np.vstack(TT), np.concatenate(C), notes


def _edges(lo, hi, n):
    return np.linspace(float(lo), float(hi), int(n) + 1)


def _sample(tracer, grid, s, log):
    """(cells (voxels, s^3) deck cell id at each sample point)."""
    off = (np.arange(s) + 0.5) / s
    k, j, i = np.unravel_index(np.arange(grid.ncell), grid.shape)
    oz, oy, ox = (a.ravel() for a in np.meshgrid(off, off, off, indexing="ij"))
    base = np.stack([grid.x[i], grid.y[j], grid.z[k]], 1)
    size = np.stack([grid.dx[i], grid.dy[j], grid.dz[k]], 1)
    out = np.empty((grid.ncell, s ** 3), np.int64)
    step = max(1, 2_000_000 // s ** 3)
    for a in range(0, grid.ncell, step):
        b = min(grid.ncell, a + step)
        P = base[a:b, None, :] + size[a:b, None, :] * np.stack([ox, oy, oz], 1)[None]
        out[a:b] = tracer.locate(P.reshape(-1, 3)).reshape(b - a, -1)
        log(f"geometry: {b:,} of {grid.ncell:,} voxels sampled")
    return out


def _sab_for(mat_tokens: List[str], targets: List[int]) -> Dict[int, str]:
    """{ZA of the bound nuclide: thermal table} for an MT card."""
    out = {}
    for t in mat_tokens:
        low = t.lower()
        for pat, za in SAB_TARGETS:
            if re.match(pat, low):
                hit = [z for z in targets if z == za or (za % 1000 == 0 and z // 1000 == za // 1000)]
                for z in hit or []:
                    out[z] = t
                break
    return out


def build(text: str, settings: dict, xsdir_path: str, log: Callable = print,
          cache: Optional[str] = None, samples: Optional[np.ndarray] = None,
          role: str = "problem") -> Built:
    """The deck as an S_N problem: a voxel mesh with the materials sampled in it, multigroup
    cross sections collapsed from the ACE tables, the source and the tallies' responses.
    ``samples``: the cells sampled in each voxel by an earlier build of the same geometry
    and mesh (``Built.samples``; the depletion planner rebuilds with new materials only).
    ``role`` "body": a phantom deck for a phantom solve (``build_body``): places in no cell
    or in importance-0 cells are vacuum (the body sits in nothing), there is no source, and
    the particles are ``settings["particles"]`` (the problem's) whatever its MODE says."""
    body = role == "body"
    import ordinates as od
    from mcnpviz import csg, raytrace

    from .. import deck
    from ..nucdata import resolve
    from ..nucdata import xsdir as xsd
    t0 = time.time()
    notes: List[str] = []
    if not xsdir_path:
        raise ValueError("no xsdir: set it in the Data tab (or $DATAPATH)")
    model = csg.MCNPModel.from_string(text)
    lo, hi, n = settings["lo"], settings["hi"], settings["cells"]
    if any(h <= l for l, h in zip(lo, hi)):
        raise ValueError("the mesh box is empty: every upper bound must exceed the lower")
    grid0 = od.Grid(_edges(lo[0], hi[0], n[0]), _edges(lo[1], hi[1], n[1]),
                    _edges(lo[2], hi[2], n[2]))
    tets = settings.get("geometry") == "tets"
    wgrid = None
    if tets:                                 # the deck's own tet mesh, as it is
        pts, tt, tcell, tnotes = tet_mesh(text, settings.get("folder"), log)
        notes += tnotes
        log(f"geometry: {len(tt):,} tets")
        wgrid, grid0 = grid0, od.TetMesh(pts, tt)
        samples = tcell[:, None]
        s = 1
    elif samples is not None:                # the same geometry: its cells already known
        s = round(samples.shape[1] ** (1 / 3))
    else:
        s = int(settings.get("sample") or 2)
        samples = _sample(raytrace.Tracer(model), grid0, s, log)
    timings = {"geometry": time.time() - t0}

    # ---- what each deck cell is
    cells = model.cells
    ids = np.unique(samples)
    kinds: Dict[int, Tuple] = {}           # deck cell -> ("void",) / ("kill",) / ("mat", m, rho)
    for c in ids:
        cell = cells.get(int(c))
        if c == csg.GAP or cell is None or cell.dead:
            kinds[int(c)] = ("void",) if body else ("kill",)
        elif cell.mat == 0:
            kinds[int(c)] = ("void",)
        else:
            kinds[int(c)] = ("mat", int(cell.mat), float(cell.density or 0.0))
    if any(kinds[int(c)] == ("kill",) for c in ids) and \
            any(c == csg.GAP for c in ids):
        notes.append("parts of the mesh lie outside every cell: treated like importance-zero "
                     "cells (black)")

    # ---- materials -> ordinates
    parsed = deck.parse(text)
    mats = {m["id"]: m for m in parsed["materials"]}
    mode = (settings.get("particles") if body else None) or parsed["mode"] or ["n"]
    particle = "p" if mode == ["p"] else "n"
    want_p = "p" in mode
    xs_dir = xsd.load(xsdir_path)
    lib = od.Library(xsdir=xsdir_path, cache=cache)
    gn = od.neutron_groups(int(settings["groups_n"]),
                           thermal_groups=int(settings.get("thermal_groups") or 1)) \
        if particle == "n" else None
    gp = od.photon_groups(int(settings["groups_p"])) if want_p else None
    lib.groups(neutron=gn, photon=gp, pn=int(settings["pn"]),
               self_shielding="none" if settings["self_shielding"] == "none" else "mixture",
               thermal="rest" if settings["thermal"] == "rest" else "free_gas")
    mt = {c.number: c.tokens for c in _data_cards(text) if c.name == "MT" and c.number}
    combos = sorted({k for k in kinds.values() if k[0] == "mat"})
    od_mats, names = [], []
    tokens: Dict[str, str] = {}
    for _, m_id, rho in combos:
        m = mats.get(m_id)
        if m is None:
            raise ValueError(f"cell material M{m_id} has no M card")
        fr: Dict[str, float] = {}
        sab: Dict[str, str] = {}
        rows = resolve.resolve_material(m, parsed["m0"], ["n"] if particle == "n" else ["p"],
                                         xs_dir)
        key = "neutron" if particle == "n" else "photon"
        za_of = {}
        for r, comp in zip(rows[key], m["components"]):
            if not r["table"]:
                raise ValueError(f"M{m_id}: no table for {comp['zaid']} ({r['rule']})")
            fr[r["table"]] = fr.get(r["table"], 0.0) + float(comp["fraction"] or 0.0)
            za_of[r["table"]] = comp["za"]
            tokens.setdefault(r["table"].lower(), comp["zaid"])
        if settings["thermal"] == "sab" and m_id in mt and particle == "n":
            bound = _sab_for(mt[m_id], list(za_of.values()))
            for tab, za in za_of.items():
                if za in bound:
                    name = bound[za]
                    hit = xs_dir.by_name.get(name.lower()) or next(
                        (t for t in xs_dir.tables if t.name.lower().startswith(name.lower())), None)
                    if hit is not None:
                        sab[tab] = hit.name
                    else:
                        notes.append(f"M{m_id}: thermal table {name} not in the xsdir")
        if rho == 0.0:
            raise ValueError(f"a cell with M{m_id} has no density")
        if particle == "p":
            fr = {}
            # photons only: one photoatomic table per element, weighted like the components
            for comp in m["components"]:
                z = comp["za"] // 1000
                pt = lib.photon_table(f"{z * 1000}.00c")
                if pt is None:
                    raise ValueError(f"M{m_id}: no photon table for Z = {z}")
                fr[pt] = fr.get(pt, 0.0) + float(comp["fraction"] or 0.0)
        signs = {v > 0 for v in fr.values() if v}
        if len(signs) > 1:
            raise ValueError(f"M{m_id}: atom and weight fractions mixed")
        log(f"cross sections: M{m_id} at {rho:g}")
        od_mats.append(lib.material(f"M{m_id} {rho:g}", fr, rho, sab=sab or None))
        names.append(f"M{m_id} at {rho:g}")
    t1 = time.time()
    if od_mats:
        xs = lib.build(od_mats)
        for mm in od_mats:
            for n_ in mm.notes:
                if n_ not in notes and len(notes) < 40:
                    notes.append(f"{mm.name}: {n_}")
    else:
        raise ValueError("the mesh holds no material at all")
    timings["cross sections"] = time.time() - t1
    xs = _with_void_and_kill(xs)
    base = {k: i for i, k in enumerate(combos)}
    VOID, KILL = len(combos), len(combos) + 1
    index = {c: (base[k] if k[0] == "mat" else (VOID if k[0] == "void" else KILL))
             for c, k in kinds.items()}
    names += ["void", "importance 0"]

    # ---- voxels: pure or mixed
    lut = np.vectorize(lambda c: index[int(c)])(samples)
    nmat = xs.M
    counts = np.zeros((grid0.ncell, nmat))
    np.add.at(counts, (np.repeat(np.arange(grid0.ncell), samples.shape[1]), lut.ravel()), 1.0)
    frac = counts / samples.shape[1]
    base_fractions = frac[:, :len(combos)].astype(np.float32)
    pure = frac.max(1) == 1.0
    mat = np.argmax(frac, 1)
    mixed = np.flatnonzero(~pure)
    if mixed.size:
        keys, inv = np.unique(np.round(frac[mixed] * samples.shape[1]).astype(int), axis=0,
                              return_inverse=True)
        if keys.shape[0] <= MAX_MIXTURES:
            for k, row in enumerate(keys):
                f = np.zeros(xs.M)
                f[:row.size] = row / row.sum()
                xs = xs.mix(f, name=f"mix {k}")
                names.append("mixture")
            mat[mixed] = nmat + inv.ravel()
        else:
            notes.append(f"{keys.shape[0]} different mixed voxels: each takes its main "
                         "material instead (refine the mesh)")
    from collections import Counter
    cell_of = np.array([Counter(r).most_common(1)[0][0] for r in samples]) \
        if s > 1 else samples[:, 0]
    if tets:
        grid0.mat = np.ascontiguousarray(mat, np.int64)
        grid = grid0
    else:
        grid = od.Grid(grid0.x, grid0.y, grid0.z, mat)
    timings["materials"] = time.time() - t1

    if body:                                          # (a body has no source of its own)
        sources, sdef_text = [], ""
    elif settings.get("source") == "arbitrary":
        sources, sdef_text = _arbitrary(settings.get("arbitrary") or {}, grid, xs, notes)
    elif settings.get("source") == "eigenvalue":      # (KCODE: the fission source itself)
        sources, sdef_text = [], "KCODE: k-eigenvalue"
    else:
        sources, sdef_text = _sources(text, grid, xs, cell_of, particle, notes)
    tallies = _tallies(text, grid, xs, cell_of, model, settings.get("tallies") or [],
                       particle, notes)
    all_tokens = list(dict.fromkeys(c["zaid"] for m in parsed["materials"]
                                    for c in m["components"]))
    # the photon production of each nuclide in each material, by reaction (what the
    # secondary-photon breakdown and PIKMT need from the library, so the solve can run
    # without it), and the reactions' names
    production, reaction_names = [], {}
    if "p" in (xs.particles or []) and "n" in (xs.particles or []):
        for k, mm in enumerate(od_mats):
            for tab, atoms, micro in lib.nuclides(mm):
                if micro.production_by:
                    production.append((tab.lower(), k, atoms, micro.production_by))
                    for r in micro.production_by:
                        reaction_names[int(r)] = _reaction_name(int(r))
    out = Built(grid, xs, sources, tallies, cell_of, names, particle, notes, timings,
                sdef_text, lib, od_mats, base_fractions, tokens, all_tokens, production,
                reaction_names, wgrid)
    out.samples = samples
    out.combos = combos                   # (("mat", M number, density), ...) per od_mats
    out.mode = list(mode)
    dead = {int(c.id) for c in cells.values() if c.dead} | {int(csg.GAP)}
    out.live = ~np.isin(cell_of, list(dead))        # voxels in a live cell (not outside)
    return out


def _with_void_and_kill(xs):
    import ordinates as od
    G = xs.G
    L = xs.L

    def add(a, row):
        return None if a is None else np.concatenate([a, row])
    st = np.concatenate([xs.sigma_t, np.zeros((1, G)), np.full((1, G), KILL_SIGMA)])
    ss = np.concatenate([xs.sigma_s, np.zeros((2, L + 1, G, G))])
    out = od.MGXS(st, ss, add(xs.nu_sigma_f, np.zeros((2, G))), add(xs.chi, np.zeros((2, G))),
                  xs.bounds, list(xs.names) + ["void", "importance 0"], xs.particles,
                  xs.particle_bounds, add(xs.heating, np.zeros((2, G))),
                  add(xs.density, np.zeros(2)))
    return out


# ============================================================================ phantoms
BODY_CELLS = 40                    # voxels across a body's longest side (default)


def body_targets(text: str) -> List[dict]:
    """[{value, label, ok, why}] the tallies of a phantom deck that can be its target: an
    F4 on its cells, whose DE / DF (if any) is the response there."""
    from .. import deck
    p = deck.parse(text or "")
    cards = {(c.name, c.number) for c in _data_cards(text) if c.number is not None}
    out = []
    for t in p["tallies"]:
        if not t["in_deck"]:
            continue
        ok, why = True, ""
        if t["mesh"] or t["type"] != 4:
            ok, why = False, "the target is an F4 on the phantom's cells"
        elif _chain(t["on"]):
            ok, why = False, "a path into a repeated structure: name the cells themselves"
        resp = ("DE", t["id"]) in cards or ("DE", 0) in cards
        out.append({"value": t["id"], "ok": ok, "why": why, "tally": t["tally"],
                    "on": t["on"][:40], "response": "DE / DF" if resp else "flux",
                    "label": f"{t['tally']} · cells {t['on'][:40]}"
                             + (" · DE / DF" if resp else " · flux")})
    return out


def build_body(text: str, tally: int, settings: dict, xsdir_path: str,
               particles: List[str], log: Callable = print,
               cache: Optional[str] = None) -> Built:
    """A phantom deck as a body: its own voxel mesh around the cells that hold material
    (``settings["body_cells"]`` voxels across the longest side), vacuum around it, the
    problem's groups and particles, and its tally ``tally`` (an F4) as the target."""
    box = material_box(text)
    if box is None:
        raise ValueError("the phantom has no cell with material in it")
    lo, hi = np.array(box[0], float), np.array(box[1], float)
    L = hi - lo
    h = L.max() / max(1, int(settings.get("body_cells") or BODY_CELLS))
    n = [int(max(1, round(v / h))) for v in L]
    s = dict(settings, lo=lo.tolist(), hi=hi.tolist(), cells=n,
             sample=int(settings.get("body_sample") or 2), tallies=[int(tally)],
             particles=list(particles), source="sdef")
    b = build(text, s, xsdir_path, log=log, cache=cache, role="body")
    t = next((t for t in b.tallies if t.kind == "cell"), None)
    if t is None:
        raise ValueError(f"tally {tally} of the phantom is not an F4 on its cells "
                         + ("; ".join(b.notes[-2:]) if b.notes else ""))
    return b


def body_provenance(path: Optional[str], text: str) -> dict:
    """Which phantom a solve used: its file, its text's SHA and, when it has a History,
    the revision it is (``r3``) or was changed from (``r3 + changes``)."""
    import hashlib
    out = {"path": path, "sha": hashlib.sha1((text or "").encode()).hexdigest()[:12],
           "revision": None}
    if path:
        try:
            from ..history.store import History
            h = History.load(path)
            if h is not None:
                st, rid = h.status(text)
                lab = h.label(rid) if rid else None
                out["revision"] = (lab if st == "clean" else f"{lab} + changes") if lab else None
        except Exception:                                 # noqa: BLE001 - provenance only
            pass
    return out


def placement(b: Built, cells: Optional[List[int]]) -> np.ndarray:
    """The voxels where a body could be: those whose cell is one of ``cells`` (none given:
    every voxel in a live cell)."""
    if cells:
        return np.isin(b.cell_of, [int(c) for c in cells]) & b.live
    return b.live.copy()


# ============================================================================ source
def _chain(text: str) -> bool:
    """A repeated-structure path (``1 < 10[0 0 0] < 20``), not plain cell numbers."""
    return "<" in (text or "") or "[" in (text or "")


def _dist(cards, n):
    """(SI option, SI values, SP option, SP values) of distribution n."""
    si = cards.get(("SI", n))
    sp = cards.get(("SP", n))
    if si is None and sp is None:
        raise ValueError(f"distribution {n} has no SI / SP card")
    si_t = list(si.tokens) if si else []
    opt = si_t[0].upper() if si_t and si_t[0].upper() in ("H", "L", "A", "S") else "H"
    if si_t and si_t[0].upper() in ("H", "L", "A", "S"):
        si_t = si_t[1:]
    sp_t = list(sp.tokens) if sp else []
    sopt = "D"
    if sp_t and sp_t[0].upper() in ("D", "C", "V", "W"):
        sopt = sp_t[0].upper()
        sp_t = sp_t[1:]
    elif sp_t and sp_t[0].startswith("-"):
        sopt = sp_t[0]
        sp_t = sp_t[1:]
    return opt, si_t, sopt, sp_t


def _spectrum(xs, cards, value, particle, notes):
    import ordinates as od
    if value is None:
        return od.line_spectrum(xs, [14.0], particle=particle)
    if not value.upper().startswith("D"):
        return od.line_spectrum(xs, [float(value)], particle=particle)
    n = int(value[1:])
    opt, si, sopt, sp = _dist(cards, n)
    if sopt in ("-2",):
        a = float(sp[0]) if sp else 1.2895
        return od.maxwell_spectrum(xs, a, particle=particle)
    if sopt in ("-3",):
        a = float(sp[0]) if sp else 0.965
        b = float(sp[1]) if len(sp) > 1 else 2.29
        return od.watt_spectrum(xs, a, b, particle=particle)
    if sopt.startswith("-"):
        notes.append(f"ERG distribution {n}: built-in function {sopt} not supported, "
                     "taken as a Watt spectrum")
        return od.watt_spectrum(xs, particle=particle)
    v, p = _floats(si), _floats(sp)
    if opt == "L":
        return od.line_spectrum(xs, v, p or None, particle=particle)
    if opt == "A":
        return od.tabulated_spectrum(xs, v, p, particle=particle)
    if opt == "H":
        return od.histogram_spectrum(xs, v, p if p else [0] + list(np.diff(v)), particle=particle)
    raise ValueError(f"ERG distribution {n}: SI {opt} not supported")


def _sources(text, grid, xs, cell_of, particle, notes):
    import ordinates as od

    from ..deck import cardio
    cards = {(c.name, c.number): c for c in _data_cards(text) if c.number is not None}
    toks = cardio.get(text, "SDEF")
    if toks is None:
        raise ValueError("the deck has no SDEF card (other sources are not read yet)")
    kw, _ = cardio.read_keywords(toks)
    kw = {k.upper(): v for k, v in kw.items()}
    for k in ("SUR", "NRM", "DIR", "VEC", "RAD", "EXT", "AXS", "TME", "CCC"):
        if k in kw and k not in ("TME",):
            notes.append(f"SDEF {k}= is not used by the deterministic source "
                         "(isotropic sources only)")
    par = kw.get("PAR", "").upper()
    have = set(xs.particles or [particle])
    if par in ("P", "2") and "p" in have:
        particle = "p"
    elif par and par not in ("N", "1", "P", "2"):
        notes.append(f"SDEF PAR={par}: the source is taken as {particle}")
    spec = _spectrum(xs, cards, kw.get("ERG"), particle, notes)
    out = []
    # POS: fixed or a distribution of points
    pos = kw.get("POS")
    points = []
    if pos and pos.upper().startswith("D"):
        opt, si, _, sp = _dist(cards, int(pos[1:]))
        v = _floats(si)
        p = _floats(sp) or [1.0] * (len(v) // 3)
        points = [(tuple(v[3 * i:3 * i + 3]), p[i]) for i in range(len(v) // 3)]
    elif pos:
        points = [(tuple(_floats(pos.split())[:3]), 1.0)]
    else:
        points = [((0.0, 0.0, 0.0), 1.0)]
    box = {}
    for a in "XYZ":
        v = kw.get(a)
        if v and v.upper().startswith("D"):
            opt, si, _, sp = _dist(cards, int(v[1:]))
            vals = _floats(si)
            box[a] = (min(vals), max(vals))
        elif v:
            box[a] = (float(v), float(v))
    cel = kw.get("CEL")
    cell_list = None
    if cel:
        if cel.upper().startswith("D"):
            opt, si, _, sp = _dist(cards, int(cel[1:]))
            if _chain(" ".join(si)):
                raise ValueError("CEL with paths into a repeated structure (… < …): the "
                                 "solve knows a universe's cell only over all its instances")
            cell_list = [int(abs(x)) for x in _floats(si)]
        else:
            cell_list = [int(abs(float(cel)))]
    if box or (cell_list and not pos):
        mask = np.ones(grid.ncell, bool)
        if cell_list:
            mask &= np.isin(cell_of, cell_list)
        c = grid.centers
        for k_, a in enumerate("XYZ"):
            if a not in box:
                continue
            lo_, hi_ = box[a]
            if lo_ == hi_:                                  # a fixed coordinate: one layer
                if grid.kind != "grid":
                    raise ValueError(f"SDEF {a}= a fixed value: a sheet source needs the "
                                     "voxel mesh")
                e = (grid.x, grid.y, grid.z)[k_]
                i = int(np.clip(np.searchsorted(e, lo_) - 1, 0, e.size - 2))
                mask &= np.isclose(c[:, k_], 0.5 * (e[i] + e[i + 1]))
            else:
                mask &= (c[:, k_] >= lo_) & (c[:, k_] <= hi_)
        if not mask.any():
            raise ValueError("the SDEF volume holds no voxel centre: refine the mesh")
        out.append(od.volume_source(mask, spec))
        return out, f"volume source over {int(mask.sum())} voxels"
    for p, w in points:
        if _cell_at(grid, p) < 0:
            raise ValueError(f"the source point {p} is outside the mesh")
        out.append(od.point_source(p, spec, strength=w))
    return out, ", ".join(f"point at ({p[0]:g}, {p[1]:g}, {p[2]:g})" for p, _ in points[:3])


def _cell_at(mesh, p) -> int:
    """The mesh cell (voxel or tet) holding point p, -1 outside."""
    if mesh.kind == "grid":
        return mesh.cell_index(p)
    return int(mesh.locate(np.asarray(p, float)[None])[0])


ARBITRARY_N = 200_000          # particles of the arbitrary source binned on the mesh


def _arbitrary(a: dict, grid, xs, notes):
    """The Sources tab's arbitrary source as a density source: ARBITRARY_N particles
    sampled from its variables, their weights binned by mesh cell and energy group. The
    solve takes sources as isotropic, so their directions are not used."""
    import ordinates as od

    from ..source import generic
    par = (a.get("particle") or "n").lower()
    have = list(xs.particles or ["n"])
    if par not in have:
        raise ValueError(f"the arbitrary source is particle {par}; the solve has "
                         f"{', '.join(have)}")
    n = int(a.get("n") or ARBITRARY_N)
    smp = generic.sample(a.get("model") or [], n, par, a.get("rng") or "pcg64",
                         a.get("seed"), a.get("rng_fn") or "", "", 1.0,
                         folder=a.get("folder"))
    w = smp.weights
    if grid.kind != "grid":                           # tets: the tet holding each one
        cell = np.asarray(grid.locate(np.c_[smp.x, smp.y, smp.z]), np.int64)
        ok = cell >= 0
        cell = np.maximum(cell, 0)
    else:
        ijk, ok = [], np.ones(n, bool)
        for e, c in zip((grid.x, grid.y, grid.z), (smp.x, smp.y, smp.z)):
            i = np.searchsorted(e, c, side="right") - 1
            ok &= (i >= 0) & (i < e.size - 1)
            ijk.append(np.clip(i, 0, e.size - 2))
        cell = (ijk[2] * grid.ny + ijk[1]) * grid.nx + ijk[0]
    idx, bounds = xs.groups_of(par)
    b = np.asarray(bounds, float)[::-1]                      # ascending
    ga = np.searchsorted(b, smp.erg, side="left") - 1
    ok_e = (smp.erg > b[0]) & (smp.erg <= b[-1])
    g = np.asarray(idx)[len(idx) - 1 - np.clip(ga, 0, len(idx) - 1)]
    keep = ok & ok_e
    if not keep.any():
        raise ValueError("no particle of the arbitrary source is inside the mesh and the "
                         "energy groups")
    out_w = w[~ok].sum() / w.sum()
    out_e = w[ok & ~ok_e].sum() / w.sum()
    if out_w > 0:
        notes.append(f"{100 * out_w:.3g} % of the arbitrary source (by weight) is outside "
                     "the mesh: left out")
    if out_e > 0:
        notes.append(f"{100 * out_e:.3g} % of it is outside the energy groups: left out")
    q = np.zeros((xs.G, grid.ncell))
    np.add.at(q, (g[keep], cell[keep]), w[keep])
    notes.append(f"source: the arbitrary source, {n:,} particles binned on the mesh and "
                 "groups (taken as isotropic: their directions are not used)")
    occupied = int((q.sum(0) > 0).sum())
    return [od.density_source(q, strength=float(w[keep].sum() / w.sum()))], \
        f"arbitrary source ({n:,} particles, {occupied} voxels)"


# ============================================================================ tallies
def _ebins(slot):
    if not slot:
        return None
    v = [x for x in _floats(t for t in slot.get("tokens", []) if not re.fullmatch(r"nt|c", t, re.I))]
    return v or None


def _response(text, number, xs, particle, notes):
    """(G,) DE / DF dose function of tally ``number``, or None."""
    import ordinates as od
    cards = {(c.name, c.number): c for c in _data_cards(text) if c.number is not None}
    de = cards.get(("DE", number)) or cards.get(("DE", 0))
    df = cards.get(("DF", number)) or cards.get(("DF", 0))
    if not de or not df:
        if df and any("IC" in t.upper() for t in df.tokens):
            notes.append(f"tally {number}: built-in dose function (DF IC=) not supported, "
                         "reported as flux")
        return None
    def split(tokens):
        opt = "log"
        vals = []
        for t in tokens:
            if t.upper() in ("LIN", "LOG"):
                opt = t.lower()
            else:
                vals += _floats([t])
        return opt, vals
    oe, E = split(de.tokens)
    of, F = split(df.tokens)
    if len(E) != len(F) or len(E) < 2:
        notes.append(f"tally {number}: DE / DF lengths differ, reported as flux")
        return None
    idx, b = xs.groups_of(particle)
    g = od.collapse_response(E, F, b, interpolation=f"{oe}-{of}")
    out = np.zeros(xs.G)
    out[idx] = g
    return out


def _tallies(text, grid, xs, cell_of, model, wanted, particle, notes):
    import ordinates as od

    from .. import deck
    p = deck.parse(text or "")
    out = []
    by_id = {t["id"]: t for t in p["tallies"] if t["in_deck"]}
    fm_cards = {c.number: c for c in _data_cards(text) if c.name == "FMESH"}
    for tid in wanted:
        t = by_id.get(int(tid))
        if t is None:
            notes.append(f"tally {tid} is no longer in the deck")
            continue
        tp = (t["particles"] or [particle])[0].lower()
        have = set(xs.particles or [particle])
        if tp not in have:
            notes.append(f"tally {tid} is for {tp}, the solve carries {', '.join(sorted(have))}"
                         ": left out")
            continue
        name = t["tally"]
        eb = _ebins(t["slots"].get("E"))
        resp = None if t["mesh"] else _response(text, t["id"], xs, tp, notes)
        if t["slots"].get("FM") and t["slots"]["FM"].get("tokens"):
            notes.append(f"{name}: FM multiplier not applied (flux reported)")
        kw = dict(ebins=eb, response=resp, particle=tp)
        if t["mesh"]:
            c = fm_cards.get(t["id"])
            g = _fmesh_grid(c, notes, name) if c else None
            if g is None:
                continue
            out.append(od.mesh_flux(name, g, **kw))
        elif t["type"] == 4:
            if _chain(t["on"]):
                notes.append(f"{name}: a path into a repeated structure: left out (the solve "
                             "knows a universe's cell only over all its instances)")
                continue
            ids = [int(abs(v)) for v in _floats(re.findall(r"-?\d+\.?\d*", t["on"]))]
            mask = np.isin(cell_of, ids)
            if not mask.any():
                notes.append(f"{name}: no voxel has its centre in cells {ids}: left out "
                             "(refine the mesh)")
                continue
            out.append(od.cell_flux(name, mask, **kw))
        elif t["type"] == 5:
            v = _floats(t["on"].replace("ND", "").split())
            if len(v) < 3:
                notes.append(f"{name}: needs a point x y z")
                continue
            out.append(od.point_flux(name, v[:3], **kw))
        elif t["type"] in (1, 2):
            if grid.kind != "grid":
                notes.append(f"{name}: surface tallies need the voxel mesh: left out")
                continue
            sids = [int(abs(v)) for v in _floats(re.findall(r"-?\d+", t["on"]))]
            for sid in sids[:1]:
                s = model.surfaces.get(sid)
                if s is None or s.kind not in ("px", "py", "pz"):
                    notes.append(f"{name}: surface {sid} is not a PX / PY / PZ plane: left out")
                    continue
                if len(sids) > 1:
                    notes.append(f"{name}: only its first surface ({sid}) is tallied")
                ax = "xyz".index(s.kind[1])
                mk = od.surface_current if t["type"] == 1 else od.surface_flux
                out.append(mk(name, ax, s.params[0], **kw))
        else:
            notes.append(f"{name}: tally type not supported")
    return out


def _fmesh_grid(card, notes, name):
    import ordinates as od

    from .. import deck
    kw = deck.fmesh_keywords(card.tokens)
    geom = (kw.get("GEOM") or ["xyz"])[0].lower()
    if geom not in ("xyz", "rec"):
        notes.append(f"{name}: only rectangular FMESH: left out")
        return None
    o = _floats(kw.get("ORIGIN", ["0", "0", "0"]))
    if kw.get("TR"):
        notes.append(f"{name}: its TR transformation is ignored")
    edges = []
    for a, k in zip("IJK", range(3)):
        bounds = _floats(kw.get(a + "MESH", []))
        ints = [int(x) for x in _floats(kw.get(a + "INTS", []))] or [1] * len(bounds)
        e = [o[k]]
        for b, n in zip(bounds, ints):
            e += list(np.linspace(e[-1], b, n + 1)[1:])
        edges.append(np.array(e))
    return od.Grid(*edges)


# ============================================================================ run
def _reaction_name(mtrp: int) -> str:
    """'(n,γ) photons' for a photon-production identifier like 102001."""
    from ..tallies import reactions
    mt = mtrp // 1000
    r = reactions.lookup("n", mt)
    return f"{r.symbol} photons" if r else f"MT {mt} photons"


from .dxsolve import _flux_summary, run, secondaries  # noqa: E402,F401  (solving: dxsolve)


def ww_path_for(deck_path: Optional[str], folder: Optional[str], mode: str) -> str:
    """<deck>.<mode>.ww next to the deck (or in the project folder, or the temp folder)."""
    stem = os.path.splitext(os.path.basename(deck_path))[0] if deck_path else "untitled"
    where = os.path.dirname(deck_path) if deck_path else (folder or os.path.join(
        os.path.expanduser("~"), ".cache", "mcnp-suite"))
    os.makedirs(where, exist_ok=True)
    kind = {"cadis": "cadis", "phantom": "phantom"}.get(mode, "fwcadis")
    return os.path.join(where, f"{stem}.{kind}.ww")


def cache_dir() -> str:
    """Where collapsed cross sections are cached ($MCNP_SUITE_ORDINATES_CACHE, else ~/.cache)."""
    d = os.environ.get("MCNP_SUITE_ORDINATES_CACHE") or os.path.join(
        os.path.expanduser("~"), ".cache", "mcnp-suite", "ordinates")
    os.makedirs(d, exist_ok=True)
    return d


def signature(text: str, settings: dict, xsdir_path: str) -> str:
    """A key for a problem: the deck, the settings and the xsdir."""
    return hashlib.sha1(repr((text, sorted(settings.items()), xsdir_path)).encode()).hexdigest()
