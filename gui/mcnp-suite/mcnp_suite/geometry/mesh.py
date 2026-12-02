"""Tet meshes (tetforge) of CAD or the deck's cells, and putting them into a deck.

* tetforge's options as the Geometry tab shows them, and the mesh itself.
* Abaqus / VTK export for MCNP's unstructured mesh, the EMBED / pseudo-cell cards that go
  with it, and placing the mesh in the deck: replacing the geometry, or in a universe
  with the cells it overlaps carved (``carve`` / ``uncarve``, ``place_mesh`` / ``unplace``).

Plain Python (no Dash).
"""
from __future__ import annotations

import inspect
import os
import re
import tempfile
from dataclasses import dataclass, replace
from typing import Dict, List, Sequence, Tuple

import numpy as np

from ..deck.syntax import CONT
from .cad import PLACEHOLDER, Geometry, as_float, as_int, drop_tr_cards, part_colors, split_deck

# tetforge options shown in the panel: (key, label, default, unit / note)
MESH_OPTIONS = [
    ("h_max", "Max edge", None, "cm (default: model diagonal / 20)"),
    ("h_min", "Min edge", None, "cm (default: max / 50)"),
    ("curvature_angle", "Curvature", 15.0, "° of arc per element on curved faces"),
    ("cells_across", "Cells across", 2.0, "elements through thin walls"),
    ("gradation", "Gradation", 0.3, "size growth per unit distance"),
    ("feature_angle", "Feature angle", 35.0, "° between faces kept as a sharp edge"),
]
MESH_ADVANCED = [
    ("surface_tol", "Surface tol.", 0.1, "boundary-to-CAD distance / local size"),
    ("max_radius_edge", "Radius-edge", 2.0, "Delaunay quality bound"),
    ("min_dihedral", "Min dihedral", 10.0, "° below which tets are improved"),
    ("smooth", "Smoothing", 1, "passes"),
    ("gap_tol", "Gap tol.", None, "cm (default: 3 × tessellation sag)"),
]


# =============================================================================== meshing
def mesh_defaults() -> Dict[str, object]:
    """tetforge's mesher options and their defaults."""
    from tetforge.mesher import mesh as _mesh
    sig = inspect.signature(_mesh)
    return {k: v.default for k, v in sig.parameters.items() if k != "model"}


@dataclass
class MeshResult:
    mesh: object                         # tetforge.Mesh (cm)
    view: object                         # tetforge.vtkview.MeshView (face adjacency)
    source: str
    rows: List[dict]                     # per region: quality table
    check: Dict[str, int]
    regions: List[dict]                  # per region: name, mat, density, cell


def mesh_inputs(geo: Geometry, rows: Sequence[dict], options: Dict[str, object]):
    """(tetforge Model, mesher options, regions) for the parts marked for meshing; part
    sizes / materials from ``rows``. What the mesher needs, here or on a cluster."""
    import tetforge as tf
    bodies, regions = [], []
    for k, (p, r) in enumerate(zip(geo.parts, rows)):
        if r.get("mesh", "yes") == "no":
            continue
        mat = as_int(r.get("mat")) if r.get("mat") not in (None, "") else p.mat
        rho = as_float(r.get("density")) if r.get("density") not in (None, "") else p.density
        # the part's own settings (blank: the "All parts" ones)
        own = {name: as_float(r.get(key)) for key, name in (
            ("size", "size"), ("surface", "surface_size"), ("curv", "curvature_angle"),
            ("across", "cells_across"))}
        own = {name: v for name, v in own.items() if v is not None and v > 0}
        b = tf.Body(p.name, p.V.copy(), p.F.copy(), **own,
                    material=f"m{mat}" if mat else "void", material_id=mat or None,
                    density=-rho if rho is not None and rho < 0 else None)
        bodies.append(b)
        regions.append({"name": p.name, "mat": mat, "density": rho, "cell": p.cell,
                        "part": k, **own})
    if not bodies:
        raise ValueError("no parts selected for meshing")
    opt = mesh_defaults()
    for k, v in (options or {}).items():
        if k in opt and v is not None and v != "":
            opt[k] = int(float(v)) if isinstance(opt[k], int) and not isinstance(opt[k], bool) \
                else float(v)
    # each region keeps its part's colour in the CAD view (by material, else by part)
    typed = [replace(p, mat=as_int(r.get("mat"))) if r.get("mat") not in (None, "") else p
             for p, r in zip(geo.parts, rows)] + list(geo.parts[len(rows):])
    cols, _ = part_colors(typed)
    for reg in regions:
        reg["color"] = cols[reg["part"]]
    opt["verbose"] = True
    return tf.Model(bodies, unit="cm"), opt, regions


def mesh_result(mesh, source: str, regions: List[dict], log=None) -> MeshResult:
    """A finished tetforge mesh as the suite shows and exports it."""
    from tetforge.vtkview import MeshView
    if log:
        log("preparing the view")
    return MeshResult(mesh, MeshView(mesh), source, mesh.quality(), mesh.check(), regions)


def mesh_geometry(geo: Geometry, rows: Sequence[dict], options: Dict[str, object],
                  log=None) -> MeshResult:
    """tetforge on the parts marked for meshing, here (threads)."""
    from tetforge.mesher import Mesher
    model, opt, regions = mesh_inputs(geo, rows, options)
    m = Mesher(model, **opt)
    if log is not None:
        m.log = log
    return mesh_result(m.run(), geo.source, regions, log)


def abaqus_bytes(res: MeshResult) -> bytes:
    """A mesh as an Abaqus .inp file (what MCNP's EMBED reads)."""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "mesh.inp")
        res.mesh.write_abaqus(p)
        with open(p, "rb") as fh:
            return fh.read()


def vtk_bytes(res: MeshResult) -> bytes:
    """A mesh as a VTK file (for ParaView)."""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "mesh.vtk")
        res.mesh.write_vtk(p)
        with open(p, "rb") as fh:
            return fh.read()


def embed_cards(res: MeshResult, stem: str, text: str = "") -> str:
    """Cards to use the mesh in MCNP (manual §5.5.6): one pseudo-cell per region (the
    unstructured-mesh library numbers pseudo-cells 1, 2, ... in the order of the Abaqus
    file, one per region here), a background pseudo-cell, the fill cell to write, and the
    EMBED card.  Cell and universe numbers are chosen above those in the deck."""
    from .. import deck
    model = deck.parse(text or "")
    cells = [int(c["id"]) for c in model.get("cells", []) if str(c.get("id", "")).isdigit()]
    cells += [int(m.group(1)) for m in re.finditer(r"(?m)^ {0,4}(\d+)\s", text or "")]
    base = (max(cells, default=0) // 100 + 1) * 100
    u = base // 100 + 90
    lines = [f"c --- unstructured mesh {stem}.inp (tetforge): universe {u} ---",
             "c pseudo-cells, in the cell block:"]
    pairs = []
    for i, r in enumerate(res.regions, 1):
        c = base + i
        pairs += [str(i), str(c)]
        if r["mat"]:
            rho = "" if r["density"] is None else f" {r['density']:g}"
            lines.append(f"{c:<6d}{r['mat']}{rho} 0 u={u} imp:n=1   $ {r['name']}")
        else:
            lines.append(f"{c:<6d}0 0 u={u} imp:n=1   $ {r['name']}")
    bg = base + 99
    lines.append(f"{bg:<6d}0 0 u={u} imp:n=1   $ background (everything outside the mesh)")
    lines.append(f"c fill cell: a cell around the mesh (not touching it) with  fill={u}")
    lines.append("c in the data block:")
    lines.append(f"embed{u} meshgeo=abaqus mgeoin={stem}.inp meeout={stem}.eeout length=1.0")
    lines.append(f"{CONT}background={bg} matcell=" + " ".join(pairs))
    return "\n".join(lines)


# ======================================================================= mesh into the deck
def cell_card_lines(lines: Sequence[str]) -> List[List[str]]:
    """The cell block as cards: lists of lines (a card with its continuation lines and
    the comment lines before it)."""
    cards: List[List[str]] = []
    pending: List[str] = []
    for ln in lines:
        if re.match(r"^ {0,4}[cC](\s|$)", ln):
            pending.append(ln)
            continue
        cont = cards and (ln.startswith(CONT) or cards[-1][-1].split("$")[0].rstrip().endswith("&"))
        if cont and not pending:
            cards[-1].append(ln)
        else:
            cards.append(pending + [ln])
            pending = []
    if pending:
        cards.append(pending)
    return cards


_PARAM = re.compile(r"^\*?(imp|vol|pwt|ext|fcl|wwn|dxc|nonu|pd|tmp|u|trcl|lat|fill|elpt|cosy|"
                    r"bflcl|unc|mat|rho)\b", re.I)


_COMMENT = re.compile(r"^ {0,4}[cC](\s|$)")


def _card_tokens(card: List[str]):
    """[(line index, start, end, token)] of a cell card's code (comment lines, $ notes and
    the continuation & left out)."""
    out = []
    for li, ln in enumerate(card):
        if _COMMENT.match(ln):
            continue
        for m in re.finditer(r"\S+", ln.split("$")[0]):
            if m.group() != "&":
                out.append((li, m.start(), m.end(), m.group()))
    return out


def _geometry_span(toks: List[str]):
    """(first, end) token indices of a cell card's geometry, or None (LIKE n BUT)."""
    if len(toks) < 3 or toks[1].lower() == "like":
        return None
    start = 2 if toks[1] == "0" else 3                     # number, material[, density]
    end = next((i for i in range(start, len(toks)) if _PARAM.match(toks[i]) and
                ("=" in toks[i] or ":" in toks[i] or (i + 1 < len(toks) and toks[i + 1] == "="))),
               len(toks))
    return (start, end) if end > start else None


def carve(card: List[str], surface: int) -> List[str]:
    """A cell card with its region intersected with "outside surface": `` geometry S``, or
    `` (geometry) S`` when the geometry has a union.  The space of a fill cell placed inside
    it is cut out; the card keeps its layout (the text goes in where the geometry ends).
    LIKE n BUT cards (no geometry of their own) are returned unchanged."""
    T = _card_tokens(card)
    span = _geometry_span([t[3] for t in T])
    if span is None:
        return card
    start, end = span
    wrap = any(":" in t[3] for t in T[start:end])
    out = list(card)
    li, _, e, _ = T[end - 1]
    out[li] = out[li][:e] + (")" if wrap else "") + f" {surface}" + out[li][e:]
    if wrap:
        l0, s0, _, _ = T[start]
        out[l0] = out[l0][:s0] + "(" + out[l0][s0:]
    if any(len(ln) > 128 for ln in out):                   # MCNP reads 128 columns
        toks = [t[3] for t in T]
        geo = " ".join(toks[start:end])
        tail = next((ln.split("$", 1)[1].strip() for ln in reversed(card)
                     if "$" in ln and not _COMMENT.match(ln)), "")
        new = toks[:start] + ([f"({geo})"] if wrap else toks[start:end]) + [str(surface)] \
            + toks[end:]
        return [ln for ln in card if _COMMENT.match(ln)] + _wrap_tokens(new, tail)
    return out


def _card_id(card: List[str]):
    m = next((re.match(r"^ {0,4}(\d+)\s", ln) for ln in card
              if not re.match(r"^ {0,4}[cC](\s|$)", ln)), None)
    return int(m.group(1)) if m else None


def _card_code(card: List[str]) -> str:
    return " ".join(ln.split("$")[0].rstrip().rstrip("&") for ln in card
                    if not re.match(r"^ {0,4}[cC](\s|$)", ln))


def uncarve(card: List[str], surface: int) -> List[str]:
    """Undo ``carve``: the card as it was, when its geometry ends with the surface (else it
    is returned unchanged)."""
    T = _card_tokens(card)
    span = _geometry_span([t[3] for t in T])
    if span is None:
        return card
    start, end = span
    if end - start < 2 or T[end - 1][3] != str(surface):
        return card
    out = list(card)
    li, s0, e0, _ = T[end - 1]
    j = s0
    while j > 0 and out[li][j - 1] == " ":
        j -= 1
    out[li] = out[li][:j] + out[li][e0:]
    geo = " ".join(t[3] for t in T[start:end - 1])
    if ":" in geo and geo.startswith("(") and geo.endswith(")"):
        depth = 0
        for i, ch in enumerate(geo):                       # does the first ( close last?
            depth += {"(": 1, ")": -1}.get(ch, 0)
            if depth == 0:
                break
        if i == len(geo) - 1:                               # carve's parentheses: drop them
            lp, _, ep, _ = T[end - 2]
            out[lp] = out[lp][:ep - 1] + out[lp][ep:]
            l0, s1, _, _ = T[start]
            out[l0] = out[l0][:s1] + out[l0][s1 + 1:]
    return out


def _wrap_tokens(toks: List[str], tail: str = "") -> List[str]:
    out, line = [], ""
    for t in toks:                                         # 80-column lines, & continued
        if line and len(line) + 1 + len(t) > 76:
            out.append(line + " &")
            line = "     " + t
        else:
            line = f"{line} {t}" if line else t
    out.append(line + (f"  $ {tail}" if tail else ""))
    return out


def unplace(text: str, stem: str) -> Tuple[str, bool]:
    """The deck without an earlier ``place_mesh`` of ``stem`` into a universe: its EMBED
    card, pseudo-cells, fill cell and box go, and the cells it carved get their geometry
    back.  (text, whether there was one)."""
    m = re.search(rf"(?im)^ {{0,4}}embed(\d+)\b[^\n]*mgeoin={re.escape(stem)}\.inp", text or "")
    if not m:
        return text, False
    U = int(m.group(1))
    head, title, cells, surfs, data, rest = split_deck(text)
    box = None
    for ln in surfs:
        b = re.match(rf"^ {{0,4}}(\d+)\s+RPP\b.*\$ box around the mesh {re.escape(stem)}\.inp",
                     ln, re.I)
        if b:
            box = int(b.group(1))
    out_cells: List[str] = []
    header = re.compile(rf"^c --- unstructured mesh {re.escape(stem)}\.inp\b", re.I)
    for card in cell_card_lines(cells):
        code = _card_code(card)
        if re.search(rf"(?i)\b(u|fill)\s*=\s*{U}(?=\s|$|\()", code):
            continue
        card = [ln for ln in card if not header.match(ln)]
        if box is not None:
            card = uncarve(card, box)
        out_cells += card
    out_surfs = [ln for ln in surfs if box is None or
                 not re.match(rf"^ {{0,4}}{box}\s", ln)]
    out_data, skip = [], False
    for ln in data or []:
        if re.match(rf"(?i)^ {{0,4}}embed{U}\b", ln):
            skip = True
            continue
        if skip and ln.startswith(CONT):
            continue
        skip = False
        out_data.append(ln)
    out = head + [title] + out_cells + [""] + out_surfs + [""] + out_data
    tail = [""] + rest if rest and any(x.strip() for x in rest) else [""]
    return "\n".join(out + tail).rstrip("\n") + "\n", True


def _box_misses(text: str, u0: int, lo, hi, n: int = 17) -> set:
    """Cells of universe u0 that no particle enters (zero importance: the graveyard) and
    that the box [lo, hi] does not reach (sampled on an n³ grid): they need not be carved.
    Empty when the deck can't be evaluated."""
    try:
        from mcnpviz.csg import MCNPModel, PointEval
        model = MCNPModel.from_string(text if text.endswith("\n") else text + "\n")
        g = [np.linspace(lo[i], hi[i], n) for i in range(3)]
        X, Y, Z = (a.ravel() for a in np.meshgrid(*g, indexing="ij"))
        ev = PointEval(model, X, Y, Z)
        return {c.id for c in model.universes.get(u0, [])
                if c.dead and not np.any(ev.cell_region(c))}
    except Exception:                                      # noqa: BLE001 - carve them all
        return set()


def mesh_universes(text: str) -> List[Tuple[int, List[int]]]:
    """[(universe, its cells)] of a deck, universe 0 (the problem itself) first."""
    try:
        from mcnpviz.csg import MCNPModel
        model = MCNPModel.from_string(text if text.endswith("\n") else text + "\n")
    except Exception:                                      # noqa: BLE001 - nothing to offer
        return []
    by: Dict[int, List[int]] = {}
    for cid, c in model.cells.items():
        by.setdefault(int(c.universe or 0), []).append(cid)
    return sorted(by.items())


def place_mesh(text: str, res: "MeshResult", stem: str, where="replace",
               particles: str = "n") -> Tuple[str, Dict[str, object]]:
    """The deck with the mesh in it (manual §5.5.6): one pseudo-cell per region (in the
    order of the Abaqus file), a background pseudo-cell, a fill cell around the mesh
    (an RPP a little larger than it), and the EMBED card.

    ``where``: "replace" -- the mesh is the whole geometry (fill cell + graveyard; the old
    cells and surfaces go, the data cards stay);  an int u -- the fill cell goes into
    universe u of the deck (0: the problem itself) and every other cell of u gets the box
    cut out of it; an earlier placement of the same file is taken out first.  Returns
    (new text, facts for the message)."""
    again = False
    if where != "replace":
        text, again = unplace(text or "", stem)
    head, title, cells, surfs, data, rest = split_deck(text or "")
    cell_ids = [int(m.group(1)) for ln in cells for m in [re.match(r"^ {0,4}(\d+)\s", ln)] if m]
    surf_ids = [int(m.group(1)) for ln in surfs for m in [re.match(r"^ {0,4}\*?(\d+)\s", ln)] if m]
    used_u = {u for u, _ in mesh_universes(text)} if cells else set()
    n = len(res.regions)
    keep = where != "replace" and cells
    step = 10 ** max(2, len(str(n + 3)))
    base = (max(cell_ids, default=0) // step + 1) * step if keep else 0
    u = next(k for k in range(max(used_u | {0}) + 1, 10 ** 6) if k not in used_u)
    if not keep:
        u = 1
    imp = f"imp:{particles}=1"
    bg, fill, grave = base + n + 1, base + n + 2, base + n + 3
    S = (max(surf_ids, default=0) + 1) if keep else 1
    P = res.mesh.points
    lo, hi = P.min(0), P.max(0)
    pad = 0.01 * float(np.linalg.norm(hi - lo)) + 0.01
    lo, hi = lo - pad, hi + pad
    rpp = (f"{S:<6d}RPP {lo[0]:.6g} {hi[0]:.6g} {lo[1]:.6g} {hi[1]:.6g} "
           f"{lo[2]:.6g} {hi[2]:.6g}  $ box around the mesh {stem}.inp")
    new_cells = [f"c --- unstructured mesh {stem}.inp (tetforge): universe {u} ---"]
    pairs = []
    for i, r in enumerate(res.regions, 1):
        c = base + i
        pairs += [str(i), str(c)]
        if r["mat"]:
            rho = "" if r["density"] is None else f" {r['density']:g}"
            new_cells.append(f"{c:<6d}{r['mat']}{rho} 0 u={u} {imp}   $ {r['name']}")
        else:
            new_cells.append(f"{c:<6d}0 0 u={u} {imp}   $ {r['name']}")
    new_cells.append(f"{bg:<6d}0 0 u={u} {imp}   $ background: the box outside the mesh")
    if keep:
        u0 = int(where)
        members = set(dict(mesh_universes(text)).get(u0, [])) - _box_misses(text, u0, lo, hi)
        out_cells: List[str] = []
        carved = []
        for card in cell_card_lines(cells):
            cid = _card_id(card)
            if cid in members:
                new = carve(card, S)
                if new is not card:
                    carved.append(cid)
                out_cells += new
            else:
                out_cells += card
        uu = f" u={u0}" if u0 else ""
        out_cells += new_cells + [f"{fill:<6d}0 -{S} fill={u}{uu} {imp}   $ holds the mesh"]
        out_surfs = list(surfs) + [rpp]
        out_data = list(data or [])
        facts = {"universe": u, "into": u0, "carved": carved, "cells": len(res.regions),
                 "fill": fill, "again": again}
    else:
        out_cells = new_cells + [f"{fill:<6d}0 -{S} fill={u} {imp}   $ holds the mesh",
                                 f"{grave:<6d}0 {S} imp:{particles}=0   $ graveyard"]
        out_surfs = [rpp]
        out_data = [ln for ln in drop_tr_cards(data or []) if not PLACEHOLDER.match(ln)]
        if not any(re.match(r"^ {0,4}mode\b", ln, re.I) for ln in out_data):
            out_data = [f"mode {particles.replace(',', ' ')}"] + out_data
        facts = {"universe": u, "into": None, "carved": [], "cells": len(res.regions),
                 "fill": fill, "again": False}
    # the EMBED card (an earlier one for the same file is replaced)
    kept, skip = [], False
    for ln in out_data:
        if re.match(rf"^ {{0,4}}embed\d+\b.*mgeoin={re.escape(stem)}\.inp", ln, re.I):
            skip = True
            continue
        if skip and ln.startswith(CONT):
            continue
        skip = False
        kept.append(ln)
    embed = [f"embed{u} meshgeo=abaqus mgeoin={stem}.inp meeout={stem}.eeout length=1.0",
             f"{CONT}background={bg} matcell=" + " ".join(pairs)]
    out = head + [title] + out_cells + [""] + out_surfs + [""] + kept + embed
    tail = [""] + rest if rest and any(x.strip() for x in rest) else [""]
    return "\n".join(out + tail).rstrip("\n") + "\n", facts
