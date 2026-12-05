"""What the plotter's 3-D view draws (mcnpviz.scene) for the deck, a CAD file or a mesh.

* ``GeometryView``: part surfaces cut by planes, the outlines on the cut, or a mesh's tets,
  coloured by material (or by part).
* ``TracedDeckView`` / ``TracedCadView``: the same views ray traced (mcnpviz.raytrace for
  the deck — nothing is built or flattened — and ``tritrace`` for CAD triangles).

Plain Python (no Dash).
"""
from __future__ import annotations

import re
from dataclasses import replace
from typing import List, Optional, Sequence

import numpy as np

from ..deck import syntax
from .cad import VOID_COLOR, Geometry, as_int, part_colors, void_fillers
from .mesh import MeshResult

# =============================================================================== viewer

# the data cards a drawing of the deck reads: transformations, materials (colours and
# names), importances (zero-importance cells are hidden), cell parameters given as data
# cards, embedded meshes, and MODE (which importances count)
DRAWN_CARDS = {"TR", "M", "IMP", "U", "LAT", "FILL", "TRCL", "EMBED", "MODE", "READ"}


def drawn_text(text: str) -> str:
    """The part of a deck its drawing depends on: the cell and surface blocks and the
    ``DRAWN_CARDS`` (each with the comment line above it, which names it). Editing
    anything else (tallies, the source …) leaves the drawing as it is."""
    b = syntax.blocks(text or "")
    lines = b.lines
    out = lines[b.title + 1:b.surfaces[1]]
    if b.data:
        for c in syntax.cards(lines, *b.data):
            if c.name in DRAWN_CARDS:
                named = c.start > b.data[0] and syntax.COMMENT.match(lines[c.start - 1])
                out += lines[c.start - 1 if named else c.start:c.end + 1]
    from mcnpcsg import reads
    if reads.has_reads(text):                 # READ: the files read in, as they are now
        out.append(reads.expand(text)[0])
    return "\n".join(out)


def _region_legend(regions: Sequence[dict]):
    """Legend groups of a mesh's regions, as the CAD view groups its parts: by material
    when any has one, else one entry per part."""
    items = [(str(i + 1), r["name"], r.get("color") or VOID_COLOR) for i, r in enumerate(regions)]
    if not any(r.get("mat") for r in regions):
        return [(None, None, items)]
    order = sorted({r["mat"] for r in regions if r.get("mat")})
    if any(not r.get("mat") for r in regions):
        order.append(0)
    groups = []
    for m in order:
        its = [it for it, r in zip(items, regions) if (r.get("mat") or 0) == m]
        groups.append((f"m{m}" if m else "void", its[0][2], its))
    return groups


class GeometryView:
    """What the viewer draws for one Geometry (part surfaces) or MeshResult (tets),
    with mcnpviz's scene: back walls, axes, legend, cut plane."""

    LAYERS = ("surf", "caps", "outline", "tets", "tetsflat", "wire")
    traced = False
    style = "solid"                     # a mesh: "solid" | "edges" (tet edges) | "wire"

    def __init__(self, obj, parts_rows: Optional[Sequence[dict]] = None):
        from mcnpviz.csgview import TriangleGeometry
        from mcnpviz.scene import Legend, Scene
        self.obj = obj
        self.is_mesh = isinstance(obj, MeshResult)
        if self.is_mesh:
            mv = obj.view
            self.lo, self.hi = mv.lo, mv.hi
            if all(r.get("color") for r in obj.regions):          # the CAD parts' colours
                groups = _region_legend(obj.regions)
                self.rgb = np.array([_hex(r["color"]) for r in obj.regions], np.uint8)
                self.tcolor = self.rgb[np.asarray(mv.treg, np.int64) - 1]
            else:
                groups = [(g, c, [(str(r), n, mv.part_color[r - 1]) for r, n in items])
                          for g, c, items in mv.legend()]
                self.tcolor = mv.tcolor
            self.title = (f"{obj.mesh.tets.shape[0]:,} tets · {len(obj.regions)} regions · "
                          f"{obj.source}")
        else:
            parts = list(obj.parts)
            if parts_rows:                               # materials typed in the parts table
                parts = [replace(p, mat=as_int(r.get("mat"))) if r.get("mat") not in (None, "")
                         else p for p, r in zip(parts, parts_rows)] + parts[len(parts_rows):]
            self.colors, groups = part_colors(parts, getattr(obj, "mat_names", None))
            tg = TriangleGeometry()
            Vs, Fs, own, base = [], [], [], 0
            for i, p in enumerate(parts):
                Vs.append(p.V)
                Fs.append(p.F + base)
                own.append(np.full(p.F.shape[0], i + 1, np.int64))
                base += p.V.shape[0]
            tg.V = np.concatenate(Vs)
            tg.F = np.concatenate(Fs)
            tg.owner = np.concatenate(own)
            tg.lo, tg.hi = tg.V.min(0), tg.V.max(0)
            self.tg = tg
            self.lo, self.hi = tg.lo, tg.hi
            self.rgb = np.array([_hex(c) for c in self.colors], np.uint8)
            n = len(parts)
            self.title = f"{n} part{'s' if n != 1 else ''} · {obj.source}"
        pad = 1e-6 * float(np.linalg.norm(self.hi - self.lo) + 1)
        self.scene = Scene(self.lo - pad, self.hi + pad, unit="cm")
        self.legend = Legend([{"key": "geo", "title": None, "groups": groups}])

    def layers(self):
        from mcnpviz.scene import LayerSpec, line_property, surface_property
        return [LayerSpec("surf", "polys", surface_property()),
                LayerSpec("caps", "polys", surface_property(0.6, 0.45, 0.0)),
                LayerSpec("outline", "lines", line_property(2.0)),
                LayerSpec("tets", "polys", surface_property(edges=True)),
                LayerSpec("tetsflat", "polys", surface_property()),
                LayerSpec("wire", "lines", line_property(1.0))]

    def cuts(self, planes) -> bool:
        """Whether any plane passes through the parts (a plane at the box's edge does not)."""
        V = self.tg.V
        return any((V @ np.asarray(pn) - pd).max() > 1e-9 * float(np.linalg.norm(self.hi - self.lo))
                   for pn, pd in planes)

    def compute(self, normal, fraction=None, hidden=()) -> dict:
        """Layer payloads for a cut by up to three planes (``normal`` a list of
        {"n": [nx, ny, nz], "f": fraction}), or one plane ``normal``/``fraction``: what is
        kept is the side n.x <= d of every plane."""
        from mcnpviz.cells import clip_segments
        from mcnpviz.colors import OUTLINE
        from mcnpviz.scene import empty_payload, payload
        planes = self.scene.planes(normal, fraction)
        n, d = planes[0]
        hid = {int(h.split(":", 1)[1]) for h in (hidden or []) if str(h).startswith("geo:")}
        out = {k: empty_payload("lines" if k == "outline" else "polys", self.scene.center)
               for k in self.LAYERS}
        info = {"n": n.tolist(), "d": d, "title": self.title,
                "planes": [(pn.tolist(), pd) for pn, pd in planes]}
        if self.is_mesh:
            F, col = _tet_faces(self.obj.view, planes, None, hid, self.tcolor)
            if F.shape[0]:
                if self.style == "wire":                  # the tet edges on show, in colour
                    E = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), 1)
                    ecol = np.concatenate([col, col, col])
                    E, first = np.unique(E, axis=0, return_index=True)
                    out["wire"] = payload(self.obj.view.P, [E], "lines", colors=ecol[first])
                else:
                    key = "tets" if self.style == "edges" else "tetsflat"
                    out[key] = payload(self.obj.view.P, [F], "polys", colors=col)
            return {"payloads": out, **info}
        P, T, O = self.tg.surfaces(planes, None, hid)
        if T.shape[0]:
            out["surf"] = payload(P, [T], "polys", colors=self.rgb[O - 1])
        if self.cuts(planes):                            # solids are solid: fill the cut
            C, CO = self.tg.section_caps(planes, None, hid)
            if C.shape[0]:
                out["caps"] = payload(C.reshape(-1, 3), [np.arange(C.shape[0] * 3).reshape(-1, 3)],
                                      "polys", colors=self.rgb[CO - 1])
        segs = []
        for i, (pn, pd) in enumerate(planes):
            S, _ = self.tg.outlines(pn, pd, hid)
            S, _ = clip_segments(S, [pl for j, pl in enumerate(planes) if j != i])
            if S.shape[0]:
                segs.append(S)
        if segs:
            pts = np.concatenate(segs).reshape(-1, 3)
            idx = np.arange(pts.shape[0]).reshape(-1, 2)
            dark = np.tile(np.array(_hex(OUTLINE), np.uint8), (idx.shape[0], 1))
            out["outline"] = payload(pts, [idx], "lines", colors=dark)
        return {"payloads": out, **info}


def can_trace() -> str:
    """"" when decks can be ray traced here, else what is missing."""
    try:
        from mcnpviz import raytrace, rtview  # noqa: F401
    except Exception as e:                               # noqa: BLE001 - an older mcnpviz
        return f"ray tracing needs mcnpviz with raytrace.py ({type(e).__name__}: {e})"
    return "" if raytrace.HAVE_NUMBA else "ray tracing needs numba: pip install numba"


class TracedDeckView:
    """The deck's cells ray traced (mcnpviz.raytrace / rtview) instead of built as solids.

    The same interface as GeometryView, so the Geometry tab's view, cut planes and legend
    do not care which one they hold.  Nothing is flattened: rays are followed through
    FILLs and lattices, so the cost does not grow with the number of pins.  A coarse
    marching-cubes mesh of the cells (``resolution`` points across the model) stands in
    while the camera moves; the traced picture replaces it whenever the camera rests
    (``shot``)."""

    LAYERS = GeometryView.LAYERS
    STANDINS = ("surf", "caps", "outline")
    traced = True
    is_mesh = False

    def __init__(self, text: str, resolution: int = 64, log=None):
        from mcnpviz import csg, raytrace
        from mcnpviz.views import CSGView
        say = log or (lambda m: None)
        say("reading the deck")
        model = csg.MCNPModel.from_string(text)
        if not model.cells:
            raise ValueError("no cells to show")
        say("a coarse mesh to show while the camera moves")
        self.view = CSGView(model, resolution=resolution)
        if not self.view.can_trace:
            raise ValueError(can_trace() or "this deck cannot be ray traced")
        say("compiling the tracer (the first time takes a few seconds)")
        raytrace.warm_up()
        from mcnpviz.scene import Legend
        self.scene = self.view.scene
        # the viewer's legend (one row per cell, keyed by cell id), with this tab's group
        # names ("m1", as the solid view has them)
        # (cells as "ID: name", their $ comments, as the solid view's)
        from cadcsg.csg2cad import _cell_comments
        names = _cell_comments(text)

        def item(key, label, col):
            c = int(key) if str(key).isdigit() else None
            if c is None or label != f"cell {c}":
                return key, label, col
            return key, f"{c}: {names[c]}" if names.get(c) else str(c), col
        groups = [(re.sub(r"^mat (\d+)$", r"m\1", str(name)) if name else name, col,
                   [item(*it) for it in items])
                  for name, col, items in self.view.legend.sections[0]["groups"]]
        self.legend = Legend([{"key": "geo", "title": None, "groups": groups}])
        self.lo, self.hi = self.scene.lo, self.scene.hi
        self.initial_hidden = list(self.view.initial_hidden)
        tracer = self.view.ray_picture().tracer
        self.cells = tracer.leaves()
        self.all_void = bool(self.cells) and all(model.cells[c].mat == 0 for c in self.cells
                                                 if c in model.cells)
        if self.all_void:
            # every cell is void (CAD parts converted without a material): show them,
            # except the filler space around them
            fill = void_fillers(text)
            if any(c not in fill for c in self.cells):
                self.initial_hidden = [f"geo:{c}" for c in self.cells if c in fill]
        skipped = dict(self.view.ray_picture().skipped)
        self.warnings = [why if str(why).startswith("cell") else f"cell {c}: {why}"
                         for c, why in sorted(skipped.items())] + [str(w) for w in model.warnings]
        n = len(self.cells)
        self.title = f"{n} cell{'s' if n != 1 else ''} · ray traced from the deck"

    def layers(self):
        return GeometryView.layers(self)

    def compute(self, normal, fraction=None, hidden=()) -> dict:
        """The stand-in layers for a cut (see GeometryView.compute)."""
        from mcnpviz.scene import empty_payload
        r = self.view.compute(normal, fraction, list(hidden or []), {})
        planes = self.scene.planes(normal, fraction)
        out = {k: empty_payload("lines" if k == "outline" else "polys", self.scene.center)
               for k in self.LAYERS}
        for theirs, ours in (("cells", "surf"), ("caps", "caps"), ("outline", "outline")):
            out[ours] = r["payloads"][theirs]
        n, d = planes[0]
        return {"payloads": out, "n": np.asarray(n).tolist(), "d": d, "title": self.title,
                "planes": [(np.asarray(pn).tolist(), pd) for pn, pd in planes]}

    def shot(self, cam: dict, view_id: str, planes, hidden=(), cancel=None,
             look: str = "solid") -> dict:
        """The traced picture for the browser's camera (what rtview's script asked for);
        ``look`` "ghost": grey and half see-through, outlines opaque (the source points
        inside show through it)."""
        if look == "ghost":
            return self.view.ray_shot(cam, view_id, planes or [], list(hidden or []),
                                      cancel=cancel, geostyle="solid", draw="volume")
        return self.view.ray_shot(cam, view_id, planes or [], list(hidden or []), cancel=cancel)


class TracedCadView:
    """A CAD file's parts ray traced (mcnp_suite.tritrace: rays through their triangles)
    instead of drawn as vtk.js meshes; the same interface as TracedDeckView.  The meshes
    of the part view stand in while the camera moves."""

    LAYERS = GeometryView.LAYERS
    STANDINS = TracedDeckView.STANDINS
    traced = True
    is_mesh = False

    def __init__(self, obj: Geometry, parts_rows: Optional[Sequence[dict]] = None):
        from . import tritrace
        if not tritrace.HAVE_NUMBA:
            raise ValueError("ray tracing needs numba: pip install numba")
        self.base = GeometryView(obj, parts_rows)
        tg = self.base.tg
        self.scene, self.legend = self.base.scene, self.base.legend
        self.lo, self.hi = self.base.lo, self.base.hi
        self.initial_hidden = []
        self.tracer = tritrace.TriangleTracer(tg.V, tg.F, tg.owner - 1, len(self.base.rgb))
        lo, hi = self.scene.lo, self.scene.hi
        self.picture = tritrace.TrianglePicture(self.tracer, lo, hi, self.base.rgb)
        n = len(self.base.rgb)
        self.title = (f"{n} part{'s' if n != 1 else ''} · {obj.source} · ray traced "
                      f"({tg.F.shape[0]:,} triangles)")

    def layers(self):
        return self.base.layers()

    def compute(self, normal, fraction=None, hidden=()) -> dict:
        out = self.base.compute(normal, fraction, hidden)
        out["title"] = self.title
        return out

    def shot(self, cam: dict, view_id: str, planes, hidden=(), cancel=None) -> dict:
        pl = self.scene.planes(planes, None) if planes and self.scene.cuts(planes) else []
        parts = [int(h.split(":", 1)[1]) - 1 for h in (hidden or []) if str(h).startswith("geo:")]
        return self.picture.shot(cam, view_id, pl, parts, cancel=cancel)


def _hex(c: str) -> List[int]:
    c = c.lstrip("#")
    return [int(c[i:i + 2], 16) for i in (0, 2, 4)]


def _tet_faces(mv, n, d=None, hidden_regions=(), tcolor=None):
    """Visible faces of a tet-mesh cut at the plane n.x = d, or by several planes (``n`` a
    list of (n, d)): tets whose centroid is on the kept side of every plane stay
    (tetforge's MeshView cut, with the planes given directly so every layer shares them)."""
    planes = [(n, d)] if d is not None else n
    kept = np.ones(mv.C.shape[0], bool)
    for pn, pd in planes:
        kept &= mv.C @ np.asarray(pn, np.float32) <= pd
    if hidden_regions:
        show = np.ones(len(mv.mesh.region_names) + 1, bool)
        show[np.asarray(sorted(hidden_regions), np.int64)] = False
        kept &= show[mv.treg]
    k0 = kept[mv.t0]
    k1 = np.zeros_like(k0)
    has1 = mv.t1 >= 0
    k1[has1] = kept[mv.t1[has1]]
    a, b = k0 & ~k1, k1 & ~k0
    F = np.concatenate([mv.F[a], mv.F[b][:, ::-1]])
    tc = mv.tcolor if tcolor is None else tcolor
    col = np.concatenate([tc[mv.t0[a]], tc[mv.t1[b]]])
    return F, col
