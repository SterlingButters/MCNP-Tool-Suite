"""Geometry in and out: CAD files, the deck's cells as solids, and CAD -> CSG.

* CAD in: STEP / BREP (exact solids, via cadcsg's OpenCASCADE reader, mm -> cm) or
  3MF / STL / OBJ (triangles only, via tetforge's reader); STEP out.
* The deck's geometry as solids (cadcsg.csg_to_cad, repeated structures flattened).
* CAD -> CSG (cadcsg.cad_to_csg) and the text edit that puts the new cells and surfaces
  into the editor's deck, keeping its data cards.

Plain Python (no Dash).
"""
from __future__ import annotations

import glob as _glob
import os
import re
import tempfile
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from ..deck import syntax
from ..deck.syntax import CONT

CAD_EXACT = (".step", ".stp", ".brep", ".brp")
CAD_TRIANGLES = (".3mf", ".stl", ".obj")
UNITS = {"mm": 0.1, "cm": 1.0, "m": 100.0, "in": 2.54}          # file unit -> cm


# =============================================================================== data
@dataclass
class Part:
    """One solid: its triangles (cm) for viewing / meshing, and its exact shape when it
    came from STEP / BREP or the deck."""
    name: str
    V: np.ndarray
    F: np.ndarray
    volume: float
    shape: object = None
    cell: Optional[int] = None          # deck cell number
    mat: int = 0
    density: Optional[float] = None     # MCNP sign convention: < 0 g/cm³, > 0 atoms/b·cm


@dataclass
class Geometry:
    kind: str                           # "cad" | "deck"
    source: str
    parts: List[Part]
    warnings: List[str] = field(default_factory=list)
    report: Dict[str, object] = field(default_factory=dict)
    mat_names: Dict[int, str] = field(default_factory=dict)    # the deck's material names

    @property
    def exact(self) -> bool:
        return all(p.shape is not None for p in self.parts)

    @property
    def bounds(self) -> Tuple[np.ndarray, np.ndarray]:
        V = np.concatenate([p.V for p in self.parts if p.V.size]) if self.parts else np.zeros((1, 3))
        return V.min(0), V.max(0)


def _unique_names(parts: Sequence[Part]) -> None:
    seen: Dict[str, int] = {}
    for p in parts:
        n = seen.get(p.name, 0)
        seen[p.name] = n + 1
        if n:
            p.name = f"{p.name} ({n + 1})"


# =============================================================================== CAD in
def load_cad(path: str, filename: Optional[str] = None, unit: str = "mm",
             sag: Optional[float] = None, log=None) -> Geometry:
    """Read a CAD file.  STEP / BREP give exact solids (cadcsg, always mm in the file
    -> cm); 3MF / STL / OBJ give triangles (tetforge), in ``unit``."""
    say = log or (lambda m: None)
    name = filename or os.path.basename(path)
    ext = os.path.splitext(name)[1].lower()
    parts: List[Part] = []
    if ext in CAD_EXACT:
        from cadcsg import occ
        say(f"reading {name}")
        named = occ.read_cad(path, scale=UNITS["mm"] if ext in (".step", ".stp") else UNITS[unit])
        for nm, shp in named:
            for k, s in enumerate(occ.solids_of(shp) or [shp]):
                pname = nm if k == 0 else f"{nm} #{k + 1}"
                say(f"tessellating {pname}")
                V, F = occ.tessellate(s, sag)
                parts.append(Part(pname, V, F, occ.volume(s), shape=s))
    elif ext in CAD_TRIANGLES:
        import tetforge as tf
        say(f"reading {name}")
        model = tf.load(path, unit=None if ext == ".3mf" else unit)   # 3MF carries its unit
        scale = _to_cm(getattr(model, "unit", unit))
        for b in model.bodies:
            V = np.asarray(b.vertices, float) * scale
            parts.append(Part(b.name, V, np.asarray(b.faces, np.int64), b.volume * scale ** 3))
    else:
        raise ValueError(f"{name}: unknown CAD format (use STEP, BREP, 3MF, STL or OBJ)")
    if not parts:
        raise ValueError(f"{name}: no solids found")
    _unique_names(parts)
    return Geometry("cad", name, parts)


def _to_cm(unit: str) -> float:
    from tetforge.model import UNIT_TO_CM
    return float(UNIT_TO_CM.get(unit, 1.0))


def load_cad_bytes(data: bytes, filename: str, **kw) -> Geometry:
    """``load_cad`` for an uploaded file's bytes (written to a temporary file)."""
    ext = os.path.splitext(filename)[1].lower()
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "upload" + ext)
        with open(p, "wb") as fh:
            fh.write(data)
        return load_cad(p, filename, **kw)


# =============================================================================== deck -> solids
def deck_geometry(text: str, include_void: bool = False, sag: Optional[float] = None,
                  log=None, folder: Optional[str] = None, meshes: bool = True,
                  max_solids: Optional[int] = None) -> Geometry:
    """The deck's cells as exact solids (cadcsg; universes and lattices flattened), and
    its embedded unstructured meshes (EMBED) as one triangle surface per mesh
    pseudo-cell, read from the mesh file in ``folder`` (the deck's; ``meshes`` False:
    left out, as for a STEP export). With ``max_solids``, cadcsg.TooManySolids is raised
    before a lattice that would pass it is built."""
    from cadcsg import CadOptions, csg_to_cad, occ

    from . import umesh
    say = log or (lambda m: None)
    if not (text or "").strip():
        raise ValueError("the deck is empty")
    mparts, mnotes = [], []
    embeds = umesh.embedded_meshes(text)
    if embeds:                         # pseudo-cells aren't CSG: drawn from the mesh file
        full = text
        text, mnotes = umesh.without_pseudo_cells(text, {e.universe for e in embeds})
        if meshes:
            mparts, more = umesh.mesh_parts(full, folder, include_void, log=say)
            mnotes += more
    say("building the deck's cells as solids")
    # always text: csg_to_cad reads a string without a newline as a file name
    limit = {"max_solids": max_solids} if max_solids else {}
    res = csg_to_cad(text if "\n" in text else text + "\n",
                     options=CadOptions(verify=0, include_void=include_void, progress=say,
                                        **limit))
    notes = []
    if not res.solids and not include_void and not mparts:
        # every cell is void (CAD parts converted without a material, say): draw the void
        # cells, but not the fillers around them (cadcsg's "void box", the graveyard)
        say("no cell has a material: drawing the void cells")
        res = csg_to_cad(text if "\n" in text else text + "\n",
                         options=CadOptions(verify=0, include_void=True, progress=say,
                                            **limit))
        fillers = void_fillers(text)
        if any(s.cell not in fillers for s in res.solids):
            res.solids = [s for s in res.solids if s.cell not in fillers]
        notes.append("no cell has a material, so the void cells are drawn")
    parts = []
    for s in res.solids:
        say(f"tessellating {s.name}")
        V, F = occ.tessellate(s.shape, sag)
        parts.append(Part(s.name, V, F, s.volume, shape=s.shape, cell=s.cell, mat=s.mat,
                          density=s.density))
    parts += mparts
    warns = list(mnotes) + list(res.warnings)
    if not parts:
        raise ValueError("no cells to show" + (f" ({warns[0]})" if warns else ""))
    _unique_names(parts)
    from mcnpcsg.model import _material_names
    from mcnpcsg.cards import split_input
    g = Geometry("deck", "editor deck", parts, warnings=warns,
                 mat_names=_material_names(split_input(text)[3]))
    g.report = {"cad": res, "notes": notes}
    return g


_FILLER = re.compile(r"\$\s*(void\b|graveyard|outside)", re.I)


def void_fillers(text: str) -> set:
    """Cells whose $ comment calls them filler space: cadcsg's "void box …" cells and the
    graveyard (what a CAD → CSG conversion puts around the parts)."""
    lines = (text or "").splitlines()[1:]                 # past the title
    cards: List[str] = []
    for ln in lines:
        if not ln.strip():
            break                                           # the end of the cell block
        if re.match(r"^ {0,4}[cC](\s|$)", ln):
            continue
        if cards and (re.match(r"^ {5,}\S", ln) or cards[-1].split("$")[0].rstrip().endswith("&")):
            cards[-1] += " " + ln
        else:
            cards.append(ln)
    out = set()
    for card in cards:
        m = re.match(r"^ {0,4}(\d+)\s", card)
        if m and _FILLER.search(card):
            out.add(int(m.group(1)))
    return out


def step_bytes(geo: Geometry) -> bytes:
    """STEP (mm) of exact parts, solid names = part names, one colour per material."""
    from cadcsg import occ
    from cadcsg.csg2cad import _material_colors
    if not geo.exact:
        raise ValueError("these parts are triangles only (STL / 3MF / OBJ); STEP needs exact solids")
    cols = _material_colors(sorted({p.mat for p in geo.parts}))
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "geometry.step")
        occ.write_step([(p.name, p.shape) for p in geo.parts], path, scale=10.0,
                       colors=[cols[p.mat] for p in geo.parts])
        with open(path, "rb") as fh:
            return fh.read()


# =============================================================================== CAD -> CSG
def convert(geo: Geometry, rows: Sequence[dict], particles: str = "n", margin: float = 0.05,
            void_max: int = 8, macrobodies: bool = True, verify: int = 3000, title: str = "",
            log=None):
    """cadcsg.cad_to_csg on the parts; ``rows`` carry each part's material and density
    (MCNP sign convention).  Returns the Conversion (deck text in ``.deck``)."""
    from cadcsg import Options, cad_to_csg
    if not geo.exact:
        raise ValueError("CAD → CSG needs exact solids (STEP or BREP); STL / 3MF / OBJ "
                         "files hold triangles only")
    mats = {}
    for p, r in zip(geo.parts, rows):
        m = as_int(r.get("mat"))
        if m:
            mats[_glob.escape(p.name)] = (m, as_float(r.get("density")) or -1.0)
    opts = Options(materials=mats, particles=particles, margin=margin, void_max=int(void_max),
                   macrobodies=bool(macrobodies), verify=int(verify), progress=log,
                   title=title or f"{geo.source} (converted by cadcsg)")
    return cad_to_csg([(p.name, p.shape) for p in geo.parts], options=opts)


def as_int(v) -> int:
    """A table cell's value as an int (0 for blanks and junk)."""
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def as_float(v) -> Optional[float]:
    """A table cell's value as a float (None for blanks and junk)."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


VOID_COLOR = "#e1e0d9"

def legend_name(p: Part) -> str:
    """A part's legend entry: a deck cell as "ID: name" (its $ comment; "ID" alone without
    one, and "(in …)" when it sits inside fills), a CAD part by its name."""
    cell = getattr(p, "cell", None)
    if cell is None:
        return p.name
    name = p.name or ""
    plain = f"cell {cell}"
    if name == plain or not name:
        return str(cell)
    if name.startswith(plain + " "):                    # "cell 3 (in 10 < 20)"
        return f"{cell}{name[len(plain):]}"
    return f"{cell}: {name}"


def part_colors(parts: Sequence[Part], names: Optional[Dict[int, str]] = None):
    """(colour per part, legend groups).  By material (its name in ``names``, else
    "m<n>") when any part has one, else one colour per part."""
    from mcnpviz.colors import categorical
    if any(p.mat for p in parts):
        mats = sorted({p.mat for p in parts if p.mat})
        mcol = {m: categorical(i) for i, m in enumerate(mats)}
        col = [VOID_COLOR if not p.mat else mcol[p.mat] for p in parts]
        groups = []
        for m in mats + ([0] if any(not p.mat for p in parts) else []):
            items = [(str(i + 1), legend_name(p), col[i]) for i, p in enumerate(parts)
                     if p.mat == m]
            label = ((names or {}).get(m) or f"m{m}") if m else "void"
            groups.append((label, mcol.get(m, VOID_COLOR), items))
        return col, groups
    col = [categorical(i) for i in range(len(parts))]
    return col, [(None, None, [(str(i + 1), legend_name(p), col[i])
                               for i, p in enumerate(parts)])]


# --------------------------------------------------------------------------- deck text
_TR = re.compile(r"^ {0,4}\*?tr\d+\b", re.I)
PLACEHOLDER = re.compile(r"^c m\d+\s+<composition of material")     # cadcsg's material notes


def split_deck(text: str):
    """(head lines incl. message block, title, cells, surfaces, data, rest) of a deck;
    data / rest are None when the deck stops early."""
    b = syntax.blocks(text)
    lines, n = b.lines, len(b.lines)
    data = rest = None
    if b.data is not None and b.data[0] < n:
        data, rest = lines[slice(*b.data)], lines[b.data[1] + 1:]
    return (lines[:b.title], lines[b.title] if b.title < n else "",
            lines[slice(*b.cells)], lines[slice(*b.surfaces)], data, rest or [])


def drop_tr_cards(data: List[str]) -> List[str]:
    """Data-block lines without the TR / *TR cards (a converted geometry brings its own)."""
    out, dropping = [], False
    for ln in data:
        if _TR.match(ln):
            dropping = True
            continue
        if dropping and (ln.startswith(CONT) or (out and out[-1].rstrip().endswith("&"))):
            continue
        dropping = False
        out.append(ln)
    return out


def replace_geometry(text: str, new_deck: str) -> str:
    """The editor's deck with its cells and surfaces replaced by ``new_deck``'s.  The
    title, data cards and anything after the data block (a parameter study) stay; the
    old TR cards go (they belonged to the old surfaces) and the new ones are added, plus
    a comment for every material the new cells use that the deck does not define."""
    head, title, _, _, data, rest = split_deck(text or "")
    _, ntitle, ncells, nsurf, ndata, _ = split_deck(new_deck)
    ndata = ndata or []
    new_tr, in_tr = [], False
    for ln in ndata:
        in_tr = bool(_TR.match(ln)) or (in_tr and ln.startswith(CONT))
        if in_tr:
            new_tr.append(ln)
    if data is None:                                 # nothing to keep
        data = [ln for ln in drop_tr_cards(ndata) if not PLACEHOLDER.match(ln)]
    else:
        data = [ln for ln in drop_tr_cards(data) if not PLACEHOLDER.match(ln)]
    defined = {int(m.group(1)) for ln in data for m in [re.match(r"^ {0,4}m(\d+)\b", ln, re.I)] if m}
    used = [ln for ln in ndata if re.match(r"^c m(\d+)\s", ln)]
    notes = [ln for ln in used if int(re.match(r"^c m(\d+)", ln).group(1)) not in defined]
    if not any(re.match(r"^ {0,4}mode\b", ln, re.I) for ln in data):
        data = [ln for ln in ndata if re.match(r"^ {0,4}mode\b", ln, re.I)] + data
    out = head + [title if title.strip() else ntitle] + ncells + [""] + nsurf + [""] \
        + data + new_tr + notes
    tail = [""] + rest if rest and any(x.strip() for x in rest) else [""]
    return "\n".join(out + tail).rstrip("\n") + "\n"
