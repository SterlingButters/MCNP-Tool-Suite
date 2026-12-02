"""Unstructured meshes embedded in a deck (EMBED, manual §5.5.6 and §8.3), for drawing.

    embedded_meshes(text)            the deck's EMBED cards: universe, file, LENGTH,
                                     BACKGROUND, MATCELL (mesh pseudo-cell -> deck cell)
    read_abaqus(path)                an Abaqus .inp mesh: points and, per mesh pseudo-cell,
                                     its elements
    boundary(points, cells)          a pseudo-cell's outer surface: outward triangles
    without_pseudo_cells(text, U)    the deck for the CSG builders: the pseudo-cells of
                                     universes U out, their fill cells empty
    mesh_parts(text, folder)         the deck's meshes as triangle surfaces, one per
                                     pseudo-cell, with the deck cell's material

Pseudo-cell numbering follows the manual (§8.3.2): consecutively from 1, in the order the
parts are instanced in the assembly; within a part, one per statistic element set
("statistic" / "tally" in its name), in the order of the number in its name; a part with
none is one pseudo-cell. MATCELL then maps mesh pseudo-cell k to a deck cell.

Element types: first- and second-order tetrahedra (C3D4, C3D10), wedges (C3D6, C3D15)
and hexahedra (C3D8, C3D20); a second-order element is drawn by its corner nodes.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

KEYWORDS = ("background", "matcell", "meshgeo", "mgeoin", "meeout", "meein", "length",
            "calc_vols", "debug", "filetype", "gmvfile", "mcnpumfile", "hdf5file",
            "overlap", "eltypes")


@dataclass
class Embed:
    universe: int
    file: str
    fmt: str = "abaqus"
    length: float = 1.0                          # cm per mesh length unit
    background: Optional[int] = None
    matcell: Dict[int, int] = field(default_factory=dict)   # mesh pseudo-cell -> cell


def _data_cards(text: str) -> List[str]:
    """The data block as cards (continuation lines joined, $ comments dropped)."""
    from .cad import split_deck
    data = split_deck(text or "")[4] or []
    cards: List[str] = []
    for ln in data:
        if re.match(r"^ {0,4}[cC](\s|$)", ln):
            continue
        body = ln.split("$")[0].rstrip()
        cont = cards and (re.match(r"^ {5,}\S", ln) or cards[-1].endswith("&"))
        if cont:
            cards[-1] = cards[-1].rstrip("&") + " " + body.strip()
        elif body.strip():
            cards.append(body)
    return cards


def embedded_meshes(text: str) -> List[Embed]:
    """The deck's EMBED cards: universe, mesh file and their keywords."""
    out = []
    for card in _data_cards(text):
        m = re.match(r"^ {0,4}embed(\d+)\b(.*)$", card, re.I)
        if not m:
            continue
        toks = m.group(2).replace("=", " = ").split()
        kw: Dict[str, List[str]] = {}
        key = None
        for t in toks:
            if t.lower() in KEYWORDS:
                key = t.lower()
                kw[key] = []
            elif t != "=" and key is not None:
                kw[key].append(t)
        mc = [int(float(v)) for v in kw.get("matcell", []) if re.match(r"^-?\d", v)]
        e = Embed(int(m.group(1)), (kw.get("mgeoin") or [""])[0],
                  (kw.get("meshgeo") or ["abaqus"])[0].lower())
        try:
            e.length = float((kw.get("length") or ["1"])[0])
        except ValueError:
            pass
        if kw.get("background"):
            e.background = int(float(kw["background"][0]))
        e.matcell = {mc[i]: abs(mc[i + 1]) for i in range(0, len(mc) - 1, 2)}
        out.append(e)
    return out


# ============================================================================ Abaqus
CORNERS = {"C3D4": 4, "C3D10": 4, "C3D6": 6, "C3D15": 6, "C3D8": 8, "C3D20": 8}
# faces by corner count (the winding is fixed later, from the element's centroid)
FACES = {4: [(0, 1, 2), (0, 1, 3), (1, 2, 3), (0, 2, 3)],
         6: [(0, 1, 2), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)],
         8: [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6),
             (3, 0, 4, 7)]}
_STAT = re.compile(r"statistic|tally", re.I)


def _opts(line: str) -> Dict[str, str]:
    out = {}
    for part in line.split(",")[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip().lower()] = v.strip()
        elif part.strip():
            out[part.strip().lower()] = ""
    return out


def _rotation(a, b, angle_deg):
    """Rotation matrix about the axis a -> b by angle (right hand)."""
    k = np.asarray(b, float) - np.asarray(a, float)
    k /= np.linalg.norm(k) or 1.0
    t = np.radians(angle_deg)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(t) * K + (1 - np.cos(t)) * (K @ K)


@dataclass
class AbaqusMesh:
    points: np.ndarray                                   # (n, 3), mesh length units
    # per mesh pseudo-cell: [(corner count, (m, corners) global point indices)]
    cells: List[List[Tuple[int, np.ndarray]]]
    names: List[str]                                     # per pseudo-cell (part / elset)


def read_abaqus(path: str) -> AbaqusMesh:
    """An Abaqus .inp file's parts, element sets and instances (what MCNP reads of it)."""
    parts: Dict[str, dict] = {}
    order: List[str] = []
    instances: List[Tuple[str, List[List[float]]]] = []
    cur = None                     # the part being read
    mode, opts, inst = None, {}, None

    def new_part(name):
        p = {"nodes": {}, "elements": {}, "elsets": {}}
        parts[name] = p
        order.append(name)
        return p

    pending = ""
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("**"):
            continue
        if line.startswith("*"):
            pending = ""
            low = line.lower()
            opts = _opts(line)
            word = low[1:].split(",")[0].strip()
            if word == "part":
                cur = new_part(opts.get("name", f"part{len(parts) + 1}"))
                mode = None
            elif word == "end part":
                cur, mode = None, None
            elif word == "instance":
                inst = (opts.get("part", ""), [])
                instances.append(inst)
                mode = "instance"
            elif word == "end instance":
                inst, mode = None, None
            elif word == "node":
                if cur is None:
                    cur = parts.get("") or new_part("")
                mode = "node"
            elif word == "element":
                if cur is None:
                    cur = parts.get("") or new_part("")
                etype = opts.get("type", "").upper()
                mode = ("element", CORNERS.get(etype), opts.get("elset"))
            elif word == "elset":
                if cur is None:
                    cur = parts.get("") or new_part("")
                name = opts.get("elset", "")
                cur["elsets"].setdefault(name, [])
                mode = ("elset", name, "generate" in opts)
            else:
                mode = None
            continue
        if mode is None:
            continue
        if line.endswith(",") and mode != "instance" and isinstance(mode, tuple) \
                and mode[0] == "element":
            pending += line                              # an element on several lines
            continue
        line, pending = pending + line, ""
        vals = [v for v in line.split(",") if v.strip()]
        if mode == "node":
            cur["nodes"][int(vals[0])] = [float(v) for v in vals[1:4]]
        elif mode == "instance":
            inst[1].append([float(v) for v in vals])
        elif mode[0] == "element":
            if mode[1] is None:
                continue                                  # not a solid element we draw
            ids = [int(v) for v in vals]
            cur["elements"][ids[0]] = (mode[1], ids[1:1 + mode[1]])
            if mode[2]:
                cur["elsets"].setdefault(mode[2], []).append(ids[0])
        elif mode[0] == "elset":
            ids = [int(float(v)) for v in vals]
            if mode[2] and len(ids) >= 2:
                cur["elsets"][mode[1]].extend(range(ids[0], ids[1] + 1,
                                                    ids[2] if len(ids) > 2 else 1))
            else:
                cur["elsets"][mode[1]].extend(ids)
    if not instances:                                     # no assembly: every part once
        instances = [(name, []) for name in order]
    pts: List[np.ndarray] = []
    cells: List[List[Tuple[int, np.ndarray]]] = []
    names: List[str] = []
    base = 0
    for pname, tf in instances:
        p = parts.get(pname)
        if p is None or not p["nodes"]:
            continue
        nid = np.array(sorted(p["nodes"]))
        P = np.array([p["nodes"][i] for i in nid], float)
        if tf:                                            # translation, then rotation
            P = P + np.asarray(tf[0][:3], float)
            if len(tf) > 1 and len(tf[1]) >= 7:
                a, b = tf[1][0:3], tf[1][3:6]
                P = (P - a) @ _rotation(a, b, tf[1][6]).T + a
        index = {int(i): base + k for k, i in enumerate(nid)}
        pts.append(P)
        base += len(nid)
        stats = sorted((n for n in p["elsets"] if _STAT.search(n)),
                       key=lambda n: (int(re.findall(r"\d+", n)[-1]) if re.findall(r"\d+", n)
                                      else 0, n))
        groups = [(n, p["elsets"][n]) for n in stats] or [(pname or "mesh",
                                                           list(p["elements"]))]
        for gname, eids in groups:
            by: Dict[int, List[List[int]]] = {}
            for e in eids:
                el = p["elements"].get(e)
                if el is not None:
                    by.setdefault(el[0], []).append([index[i] for i in el[1]])
            cells.append([(k, np.asarray(v, np.int64)) for k, v in sorted(by.items())])
            names.append(gname if gname != pname else pname)
    points = np.vstack(pts) if pts else np.zeros((0, 3))
    return AbaqusMesh(points, cells, names)


def boundary(points: np.ndarray, elems: Sequence[Tuple[int, np.ndarray]]):
    """The outer surface of a set of elements: (V, F) with outward triangles (faces that
    belong to one element of the set only)."""
    tri_faces, quad_faces, tri_c, quad_c = [], [], [], []
    for k, E in elems:
        if E.size == 0:
            continue
        cen = points[E].mean(axis=1)                      # (m, 3)
        for f in FACES[k]:
            F = E[:, f]
            (tri_faces if len(f) == 3 else quad_faces).append(F)
            (tri_c if len(f) == 3 else quad_c).append(cen)
    tris = []
    for faces, cens in ((tri_faces, tri_c), (quad_faces, quad_c)):
        if not faces:
            continue
        F = np.vstack(faces)
        C = np.vstack(cens)
        _, first, count = np.unique(np.sort(F, axis=1), axis=0, return_index=True,
                                    return_counts=True)
        keep = first[count == 1]
        F, C = F[keep], C[keep]
        if F.shape[1] == 4:                               # quads: two triangles each
            F = np.vstack([F[:, [0, 1, 2]], F[:, [0, 2, 3]]])
            C = np.vstack([C, C])
        a, b, c = points[F[:, 0]], points[F[:, 1]], points[F[:, 2]]
        n = np.cross(b - a, c - a)
        out = np.einsum("ij,ij->i", n, (a + b + c) / 3 - C) < 0
        F[out] = F[out][:, [0, 2, 1]]
        tris.append(F)
    if not tris:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    F = np.vstack(tris)
    used, inv = np.unique(F, return_inverse=True)
    return points[used], inv.reshape(F.shape).astype(np.int64)


def closed_volume(V: np.ndarray, F: np.ndarray) -> float:
    """The volume a closed, outward-oriented triangle surface encloses."""
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


# ============================================================================ the deck
def _cell_param(card: str, name: str) -> Optional[str]:
    m = re.search(rf"(?i)(?<![\w*]){name}\s*=\s*(-?\d+)", card.split("$")[0])
    return m.group(1) if m else None


def without_pseudo_cells(text: str, universes: Set[int]) -> Tuple[str, List[str]]:
    """The deck without the pseudo-cells of ``universes`` and with their fill cells
    empty: what the CSG builders can draw. Notes say what was changed."""
    from .cad import split_deck
    from .mesh import cell_card_lines
    head, title, cells, surfs, data, rest = split_deck(text or "")
    notes: List[str] = []
    out: List[str] = []
    for card in cell_card_lines(cells):
        body = " ".join(ln.split("$")[0] for ln in card
                        if not re.match(r"^ {0,4}[cC](\s|$)", ln))
        u = _cell_param(body, "u")
        if u is not None and abs(int(u)) in universes:
            continue                                         # a pseudo-cell
        f = _cell_param(body, r"\*?fill")
        if f is not None and abs(int(f)) in universes:
            pat = re.compile(rf"(?i)\*?fill\s*=\s*{f}\b(\s*\([^)]*\))?")
            if pat.search(" ".join(card)) and pat.search(" ".join(card)).group(1):
                notes.append("the mesh's fill transformation isn't applied in the view")
            card = [pat.sub("", ln) for ln in card]
        out.extend(card)
    blocks = head + [title] + out + [""] + surfs + [""] + (data or [])
    return "\n".join(blocks + (rest or [])) + ("\n" if not rest else ""), notes


def mesh_parts(text: str, folder: Optional[str], include_void: bool = False,
               log=None):
    """(parts, notes): the deck's embedded meshes as Parts (one per mesh pseudo-cell with
    elements, named and coloured by the deck cell MATCELL maps it to), and what couldn't
    be drawn."""
    from .. import deck
    from .cad import Part
    say = log or (lambda m: None)
    cells = {c["id"]: c for c in deck.parse(text or "").get("cells", [])}
    comments = _cell_comments(text)
    parts: List[Part] = []
    notes: List[str] = []
    for e in embedded_meshes(text):
        if e.fmt != "abaqus":
            notes.append(f"EMBED{e.universe}: {e.fmt} meshes aren't drawn")
            continue
        path = e.file if os.path.isabs(e.file) else os.path.join(folder or os.getcwd(), e.file)
        if not e.file or not os.path.isfile(path):
            notes.append(f"{e.file or 'the mesh file'} not found next to the deck: "
                         "the mesh isn't drawn")
            continue
        say(f"reading {e.file}")
        mesh = read_abaqus(path)
        pts = mesh.points * e.length
        for k, elems in enumerate(mesh.cells, start=1):
            cid = e.matcell.get(k)
            c = cells.get(cid, {})
            mat = int(c.get("mat") or 0)
            if mat == 0 and not include_void:
                continue
            say(f"the surface of mesh cell {k}")
            V, F = boundary(pts, elems)
            if F.size == 0:
                continue
            name = comments.get(cid) or (f"cell {cid}" if cid else mesh.names[k - 1])
            parts.append(Part(name, V, F, abs(closed_volume(V, F)), cell=cid, mat=mat,
                              density=c.get("rho")))
        missing = [k for k in range(1, len(mesh.cells) + 1) if k not in e.matcell]
        if missing:
            notes.append(f"EMBED{e.universe}: mesh cell{'s' if len(missing) > 1 else ''} "
                         f"{', '.join(map(str, missing))} not on MATCELL")
    return parts, notes


def _cell_comments(text: str) -> Dict[int, str]:
    from .cad import split_deck
    from .mesh import cell_card_lines
    out = {}
    for card in cell_card_lines(split_deck(text or "")[2]):
        lines = [ln for ln in card if not re.match(r"^ {0,4}[cC](\s|$)", ln)]
        if not lines:
            continue
        m = re.match(r"^ {0,4}(\d+)\s", lines[0])
        com = next((ln.split("$", 1)[1].strip() for ln in lines if "$" in ln), "")
        if m and com:
            out[int(m.group(1))] = com.split(":")[0].strip()
    return out


def file_stamps(text: str, folder: Optional[str]) -> str:
    """The deck's mesh files' change times (a re-mesh under the same name redraws)."""
    out = []
    for e in embedded_meshes(text):
        path = e.file if os.path.isabs(e.file) else os.path.join(folder or os.getcwd(), e.file)
        try:
            out.append(f"{path}:{os.stat(path).st_mtime_ns}")
        except OSError:
            out.append(f"{path}:-")
    return "|".join(out)
