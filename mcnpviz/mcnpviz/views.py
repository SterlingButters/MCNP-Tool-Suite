"""
The four views.  Each one turns (cut plane, hidden legend entries, its own options) into
layer payloads for ``scene``; ``app.build_app`` wires any of them into Dash.

    FmeshView(runtape.h5 | meshtal, deck=None)  FMESH voxels coloured by value (xyz or
                                         cylindrical), from the runtape or the MESHTAL text
    UMView(eeout.h5, deck=None)          UM elements coloured by an elemental edit
    PtracView(ptrac.h5, deck=None)       particle tracks as lines
    WWView(wwout, deck=None)             mesh weight-window lower bounds (WWINP / WWOUT / WWONE)
    CSGView(deck)                        the CSG geometry itself, cut away

Volume views (FMESH, UM) share the rules the request asked for:
* the whole voxel / element takes the colour of its value (no interpolation);
* cells whose relative error is above the threshold -- and cells with no score -- are
  grey and stay out of the colour scale;
* one energy bin at a time (selector); time bins are frames: the slider steps through them,
  Play animates them, and the colour range is fixed over all frames so they compare;
* the plane cut is exact: crossed cells are clipped and their cross-sections fill the cut
  face, so the CSG outlines drawn on that face line up with the values beneath.
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional

import numpy as np

from . import h5io
from .cells import (StructuredCells, UnstructuredCells, cell_edges, cell_of_grid, clip_segments, exact_cut, fog_grid)
from .colors import (Colormap, GEOMETRY, MASKED, OUTLINE, auto_range, categorical,
                     hex_rgb)
from .scene import (Legend, LayerSpec, Scene, b64_f32, cells_payload, empty_payload,
                    line_property,
                    payload, surface_property, value_property, volume_payload)

EDGE_LIMIT = 40000          # draw cell edges when fewer faces than this are visible
FRAME_BUDGET = 12e6         # bytes of frame data sent at once (above: one frame at a time)
FOG_POINTS = 300_000        # samples of the volume-rendering ("fog") grid
EDGE_FAINT = "#c3c7cf"      # cell edges on grey (see-through) faces


def _union_bounds(boxes):
    lo = np.min([b[0] for b in boxes], 0)
    hi = np.max([b[1] for b in boxes], 0)
    return lo, hi


def _pad(lo, hi, f=0.05):
    p = f * (hi - lo)
    return lo - p, hi + p


def _load_deck(deck):
    if deck is None:
        return None
    from . import csg
    return deck if isinstance(deck, csg.MCNPModel) else csg.MCNPModel.from_file(deck)


def _is_um_file(path) -> bool:
    """An HDF5 file holding an unstructured mesh (EEOUT or UM input) -- the "CAD" kind of
    reference geometry, as opposed to an input deck's CSG."""
    if not isinstance(path, str) or not os.path.isfile(path):
        return False
    import h5py
    if not h5py.is_hdf5(path):
        return False
    return h5io.kind(path) == "um"


class BaseView:
    """Common parts: scene, geometry overlay, payload helpers."""
    kind = "base"
    layers: List[LayerSpec] = []
    legend: Optional[Legend] = None
    notes: List[str]

    def __init__(self):
        self.notes = []
        self.geo = None

    # geometry overlay ---------------------------------------------------------------
    def _overlay(self, deck, lo, hi, resolution, model=None):
        """Reference geometry: an input deck (CSG) or a UM HDF5 file (its pseudo-cells)."""
        if _is_um_file(deck):
            from .csgview import UMGeometry
            self.geo = UMGeometry(deck)
            self.notes += [f"geometry (UM): {x}" for x in self.geo.um.notes]
            return
        model = model if model is not None else _load_deck(deck)
        if model is None:
            return
        from .csgview import CSGGeometry
        glo, ghi = _pad(lo, hi, 0.1)
        self.geo = CSGGeometry(model, bounds=(glo[0], ghi[0], glo[1], ghi[1], glo[2], ghi[2]),
                               resolution=resolution)
        if self.geo.skipped:
            ids = sorted(self.geo.skipped)
            self.notes.append(f"{len(ids)} CSG cell(s) not drawn: {ids[:8]} "
                              f"({self.geo.skipped[ids[0]]})")
        for w in model.warnings:
            self.notes.append(f"deck: {w}")

    def overlay_layers(self):
        if self.geo is None:
            return []
        return [LayerSpec("geo", "polys", surface_property(0.5, 0.6, 0.0, opacity=0.18)),
                LayerSpec("outline", "lines", line_property(2.0))]

    def overlay_legend_section(self):
        if self.geo is None:
            return []
        return [{"key": "geo", "title": "Geometry", "groups": self.geo.legend_groups()}]

    def overlay_payloads(self, planes, hidden, offset, style="faint"):
        """Reference geometry on the kept side and its outlines on every cut face (each
        set of outlines nudged in front of its own plane).  ``style`` "faint": one
        see-through tint (the layer's opacity); "solid": each cell in its legend colour,
        opaque (see ``geometry_property``), so the results show only where cells are
        hidden in the legend or cut away; "ghost" (solid with fog on): grey, half
        see-through.  See ``geometry_look``."""
        if self.geo is None:
            return {}
        hid = {int(k.split(":", 1)[1]) for k in hidden if k.startswith("geo:")}
        solid = style in ("solid", "ghost")
        model = getattr(self.geo, "model", None)
        if solid and model is not None:              # (voids are not drawn solid: as traced)
            hid |= {c for c in self.geo.surf if model.cells[c].mat == 0}
        P, T, O = self.geo.surfaces(planes, None, hid)
        if solid:
            cache = {}

            def rgb(cids):
                """Legend colour per cell; grey (luminance, lifted) for the ghost."""
                for c in np.unique(cids):
                    if int(c) not in cache:
                        cache[int(c)] = np.array(hex_rgb(self.geo.color(int(c))), float)
                pal = np.array([cache[int(c)] for c in cids], float).reshape(-1, 3)
                if style == "ghost":                     # as raytrace.shade's "ghost"
                    pal = np.repeat((70.0 + 0.75 * (pal @ [0.2126, 0.7152, 0.0722]))[:, None], 3, 1)
                return np.round(pal).astype(np.uint8)

            col = rgb(np.asarray(O))
            # solid cells are solid: their cut faces are filled too, not hollow shells
            # (CSG: the cells found on the plane; UM: each pseudo-cell's closed surface)
            caps = getattr(self.geo, "caps", None) or getattr(self.geo, "section_caps", None)
            if caps is not None and _cuts_box(planes, self.scene.lo, self.scene.hi):
                Q, QO = caps(planes, None, hid)
                Q, QO = np.asarray(Q, float), np.asarray(QO)
                if Q.shape[0]:
                    if Q.shape[1] == 4:                  # quads: two triangles each
                        Q, QO = np.concatenate([Q[:, [0, 1, 2]], Q[:, [0, 2, 3]]]), np.concatenate([QO, QO])
                    base = P.shape[0]
                    P = np.concatenate([P, Q.reshape(-1, 3)])
                    T = np.concatenate([T, base + np.arange(Q.shape[0] * 3).reshape(-1, 3)])
                    col = np.concatenate([col, rgb(QO)])
        else:
            col = np.tile(np.array(hex_rgb(GEOMETRY), np.uint8), (T.shape[0], 1))
        out = {"geo": payload(P, [T], "polys", colors=col) if T.size else self._empty()}
        segs = []
        for i, (n, d) in enumerate(planes):
            seg, _ = self.geo.outlines(n, d, hid)
            seg, _ = clip_segments(seg, [pl for j, pl in enumerate(planes) if j != i])
            if seg.size:
                segs.append(seg + offset * np.asarray(n))     # just in front of the face
        if segs:
            pts = np.concatenate(segs).reshape(-1, 3)
            lines = np.arange(pts.shape[0]).reshape(-1, 2)
            out["outline"] = payload(pts, [lines], "lines",
                                     colors=np.tile(np.array(hex_rgb(OUTLINE), np.uint8),
                                                    (lines.shape[0], 1)))
        else:
            out["outline"] = self._empty("lines")
        return out

    # ray tracing ---------------------------------------------------------------------
    # The deck's CSG can be ray traced instead of meshed (mcnpviz.raytrace / rtview): the
    # picture stands in for these layers, drawn as reference geometry over the results.
    ray_standins = ("geo", "outline")
    ray_style = "overlay"

    @property
    def can_trace(self) -> bool:
        from .csgview import CSGGeometry
        from . import raytrace
        return isinstance(self.geo, CSGGeometry) and raytrace.HAVE_NUMBA

    def ray_picture(self):
        if getattr(self, "_ray", None) is None:
            from .rtview import RayPicture
            self._ray = RayPicture(self.geo.model, self.geo.lo, self.geo.hi, self.geo.color)
        return self._ray

    def ray_hidden(self, hidden):
        """Cell ids a traced picture leaves out: the legend's hidden entries, and void
        cells (reference geometry over results shows materials only)."""
        return {int(k.split(":", 1)[1]) for k in (hidden or []) if k.startswith("geo:")}

    def ray_style_for(self, geostyle=None, draw=None) -> str:
        """How the traced picture is drawn: "solid", "ghost" or "overlay".  Reference
        geometry over results is an overlay unless the viewer's geometry style is
        "solid"; with fog on (draw "volume") solid geometry turns into a grey,
        half see-through ghost, so the fog shows through it."""
        look = geometry_look(geostyle, draw)
        return {"solid": "solid", "ghost": "ghost"}.get(look, self.ray_style)

    def ray_shot(self, cam, view_id, planes, hidden, cancel=None, geostyle=None, draw=None):
        """The traced picture of the geometry for the browser's camera (rtview.RT_JS).
        Over results a solid picture is drawn a hair nearer too (``bias``), so a cut face
        it shares with the results' cut face wins: the geometry is what was asked for."""
        pl = self.scene.planes(planes, None) if self.scene.cuts(planes) else []
        return self.ray_picture().shot(
            cam, view_id, pl, self.ray_hidden(hidden), style=self.ray_style_for(geostyle, draw),
            show_void=self.ray_style == "solid", bias=self.eps(), cancel=cancel)

    def ray_probe(self, u, v, opts=None, frame=None):
        """Read-out lines for the point (u, v) of the last traced picture (fractions from
        its top-left corner): where the ray ends and in which cell -- and, over results,
        the result there (the voxel or element at that point)."""
        if not self.can_trace:
            return []
        hit = self.ray_picture().probe(float(u), float(v))
        if hit is None:
            return []
        cid, p = hit
        label = self.geo.cell_label(cid)
        if isinstance(self, VolumeView) and opts is not None:
            try:
                g = self.geometry_probe(p)                 # (the mesh's guess: the ray knows)
                lines = [t for t in self.probe(p, None, None, opts, frame) if t != g]
                return lines + [label]
            except Exception:                            # noqa: BLE001 - geometry still shown
                pass
        return [f"({p[0]:.4g}, {p[1]:.4g}, {p[2]:.4g}) cm", label]

    def geometry_probe(self, p):
        if self.geo is None:
            return ""
        cid = self.geo.which_cell(p)
        return "" if cid is None else self.geo.cell_label(cid)

    def _empty(self, kind="polys"):
        return empty_payload(kind, self.scene.center)

    def eps(self):
        return 2e-3 * float(np.linalg.norm(self.scene.hi - self.scene.lo))


def _cuts_box(planes, lo, hi) -> bool:
    """Whether any plane (n, d) passes through the box lo..hi."""
    C = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    tol = 1e-9 * float(np.linalg.norm(np.asarray(hi) - np.asarray(lo)))
    return any((C @ np.asarray(n, float) - d).max() > tol for n, d in planes)


def geometry_look(geostyle=None, draw=None) -> str:
    """How reference geometry over results looks: "faint" (the default), "solid", or
    "ghost" -- solid geometry while the results are drawn as fog (draw "volume"): grey and
    half see-through, so the fog shows through it."""
    if geostyle != "solid":
        return "faint"
    return "ghost" if draw == "volume" else "solid"


# =============================================================================== volume base
class VolumeView(BaseView):
    """Shared by FMESH and UM: values per cell, frames over time, error mask, colour bar."""
    option_names = ["item", "energy", "threshold", "scale", "vmin", "vmax"]
    factor, unit = 1.0, ""               # results scaled (set_scale), e.g. per second

    def set_scale(self, factor=1.0, unit=""):
        """Results multiplied by ``factor`` and labelled ``unit`` (a host's normalisation,
        e.g. per second at a reactor's power); 1 and "" put MCNP's own back."""
        new = (float(factor or 1.0), unit or "")
        if new != (self.factor, self.unit):
            self.factor, self.unit = new
            self._setup.clear()

    def item_options(self):              # [(value, label)]
        raise NotImplementedError

    def setup(self, item):
        """(cells, values [t, e, cell], errors or None, energy labels, time labels,
        time_total, energy_total, quantity title)"""
        raise NotImplementedError

    def show_mask(self, cells, hidden):
        return None

    def frame_info(self, item):
        s = self.setup(item)
        labels = s["time_labels"]
        play = list(range(len(labels) - (1 if s["time_total"] else 0)))
        default = len(labels) - 1
        return labels, play, default

    def energy_options(self, item):
        s = self.setup(item)
        lab = s["energy_labels"]
        return [{"label": l, "value": i} for i, l in enumerate(lab)], len(lab) - 1

    def fog(self, item):
        """The fog grid of a result: (dims, origin, spacing, uid, grid -> cell map)."""
        cache = self.__dict__.setdefault("_fog", {})
        key = item if item is not None else self.default_item()
        if key not in cache:
            cells = self.setup(key)["cells"]
            dims, origin, spacing = fog_grid(cells.lo, cells.hi, FOG_POINTS)
            m = cell_of_grid(cells, dims, origin, spacing)
            cache[key] = (dims, origin, spacing, f"{id(self)}:{key}", m.astype(np.int32))
        return cache[key]

    def fog_map(self, item):
        """{"uid", "map"} for the browser's fog-map store (sent once per result)."""
        from .scene import b64_i32
        dims, origin, spacing, uid, m = self.fog(item)
        return {"uid": uid, "map": b64_i32(m)}

    def compute(self, normal, fraction, hidden, opts, frame=None, all_frames=False):
        """Payloads for the cut, drawn as cells (opts["draw"] = "cells": every voxel /
        element in its own colour, grey ones see-through) or as fog ("volume": volume
        rendering of the same values on a regular grid).  Every time frame is sent at once
        (one byte per cell per frame; the browser steps through them) unless that is more
        than FRAME_BUDGET bytes; then only ``frame`` is sent and ``mode`` is "server" (the
        caller recomputes when the frame changes)."""
        item = opts.get("item")
        s = self.setup(item)
        cells, vals, errs = s["cells"], s["values"], s["errors"]
        e = int(opts.get("energy") if opts.get("energy") is not None else vals.shape[1] - 1)
        e = min(max(e, 0), vals.shape[1] - 1)
        thr = opts.get("threshold")
        thr = None if thr in (None, "") else float(thr)
        log = (opts.get("scale") or "log") == "log"
        draw = opts.get("draw") or "cells"
        planes = self.scene.planes(normal, fraction)
        n, d = planes[0]
        show = self.show_mask(cells, hidden or [])
        V = vals[:, e]                                      # (t, cells)
        M = np.zeros_like(V, bool)
        if errs is not None and thr is not None:
            Er = errs[:, e]
            M = np.isfinite(Er) & (Er > thr)
        M |= ~np.isfinite(V)
        if log:
            M |= V <= 0
        else:
            M |= V == 0
        lo, hi = auto_range(V, M, log)
        vmin = opts.get("vmin")
        vmax = opts.get("vmax")
        if vmin not in (None, "") and (not log or float(vmin) > 0):
            lo = float(vmin)
        if vmax not in (None, "") and (not log or float(vmax) > 0):
            hi = float(vmax)
        cmap = Colormap(lo, hi, log, name=opts.get("cmap"))
        nfr = V.shape[0]
        fr = nfr - 1 if frame is None else min(max(int(frame), 0), nfr - 1)
        mode = "client" if all_frames or nfr == 1 or cells.n_cells * nfr <= FRAME_BUDGET \
            else "server"
        sel = list(range(nfr)) if mode == "client" else [fr]
        codes = [cmap.index(V[t], M[t]) for t in sel]       # one byte per cell per frame
        out = {"vol": self._empty(), "grey": self._empty(), "edges": self._empty("lines"),
               "fog": self._empty("volume")}
        if draw == "volume":
            dims, origin, spacing, uid, cmap_ = self.fog(item)
            if show is not None:
                codes = [np.where(show, c, 255).astype(np.uint8) for c in codes]
            cut = self.scene.cuts(normal, fraction)
            out["fog"] = volume_payload(dims, origin, spacing, uid, codes,
                                        cmap.fog_lut(opts.get("fog") or 1.0),
                                        planes=[[*pn, pd] for pn, pd in planes] if cut else None)
            out.update(self.extra_payloads(cells, None, None, None, np.zeros(0, np.int64),
                                           n, d, hidden or []))
        else:
            # cells labelled by their grey / coloured pattern over the frames sent, so the
            # faces between grey and coloured cells exist (grey ones are drawn see-through)
            Mf = M[sel]
            if Mf.shape[0] <= 62:
                lab = (Mf.astype(np.int64) << np.arange(Mf.shape[0])[:, None]).sum(0)
            else:
                lab = np.unique(Mf.T, axis=0, return_inverse=True)[1].reshape(-1)
            cut = exact_cut(cells, planes, None, show, lab)
            P, T, Q, owner = cut.merged()
            other = cut.merged_other()
            if owner.size:
                out["vol"] = cells_payload(P, [T, Q], owner, other, codes, cmap.lut)
                out["grey"] = {"ref": "vol", "part": "grey", "uid": out["vol"]["uid"],
                               "n": out["vol"]["n"]}
            nt = T.shape[0]
            hull = other < 0                                   # faces on the outside
            Th, Qh, oh = T[hull[:nt]], Q[hull[nt:]], owner[hull]
            if 0 < oh.size < EDGE_LIMIT:
                E, eo = cell_edges(P, Th, Qh, oh, owners=True)
                if E.size:
                    efr = [np.where((c[eo[:, 0]] < 254) | (c[eo[:, 1]] < 254), 0, 1)
                           .astype(np.uint8) for c in codes]
                    lut = list(hex_rgb(OUTLINE)) + list(hex_rgb(EDGE_FAINT)) + [0] * 762
                    out["edges"] = payload(P, [E], "lines", frames=efr, lut=lut)
            out.update(self.extra_payloads(cells, P, Th, Qh, oh, n, d, hidden or []))
        out.update(self.overlay_payloads(planes, hidden or [], self.eps(),
                                         geometry_look((opts or {}).get("geostyle"),
                                                       (opts or {}).get("draw"))))
        if errs is not None and thr is not None:
            masked = f"rel. error > {thr:g}, or no score"
        elif errs is None:
            masked = "no score (file has no errors: ERRORS=YES on the EMBEE card)" \
                if self.kind == "um" else "no score"
        else:
            masked = "no score"
        if getattr(self, "masked_text", None):
            masked = self.masked_text
        if draw == "volume":
            masked += ": not drawn"
        cb = {"title": s["quantity"], "gradient": cmap.css_gradient(), "ticks": cmap.ticks(),
              "masked": masked, "masked_color": MASKED}
        title = f"{s['title']} · {s['energy_labels'][e]}"
        return {"payloads": out, "colorbar": cb, "title": title, "n": n, "d": d,
                "planes": [(list(map(float, pn)), float(pd)) for pn, pd in planes],
                "frame_labels": s["time_labels"], "mode": mode}

    def _lines(self, P, E, color, opacity=None):
        if not E.size:
            return self._empty("lines")
        return payload(P, [E], "lines",
                       colors=np.tile(np.array(hex_rgb(color), np.uint8), (E.shape[0], 1)))

    def extra_payloads(self, cells, P, T, Q, owner, n, d, hidden):
        return {}

    def probe_value(self, s, cell, e, t):
        v = s["values"][t, e, cell]
        txt = f"value {v:.4g}" if np.isfinite(v) else "value —"
        if s["errors"] is not None:
            er = s["errors"][t, e, cell]
            if np.isfinite(er):
                txt += f" ± {100 * er:.3g} %"
        return txt


# =============================================================================== FMESH
class FmeshView(VolumeView):
    """An FMESH tally from a runtape, on its mesh, against the deck's geometry."""
    kind = "fmesh"

    def __init__(self, path, deck=None, max_facet_deg=6.0, geometry_resolution=80):
        super().__init__()
        self.path = path
        from . import meshtal                    # text MESHTAL, or a runtape (out=xdmf)
        self.tallies = meshtal.read(path) if meshtal.is_meshtal(path) else h5io.read_fmesh(path)
        self._cells: Dict[int, StructuredCells] = {}
        self._setup: Dict[int, dict] = {}
        self.max_facet_deg = max_facet_deg
        model = None if deck is None or _is_um_file(deck) else _load_deck(deck)
        if model is not None:
            self._deck_transforms(model)
        boxes = []
        for tid in self.tallies:
            c = self.cells(tid)
            boxes.append((c.lo, c.hi))
        lo, hi = _union_bounds(boxes)
        self._overlay(deck, lo, hi, geometry_resolution, model)
        self.scene = Scene(lo, hi)
        self.layers = [LayerSpec("vol", "polys", value_property()),
                       LayerSpec("edges", "lines", line_property(1.0, opacity=0.35))] \
            + self.overlay_layers()
        secs = self.overlay_legend_section()
        self.legend = Legend(secs) if secs else None
        for t in self.tallies.values():
            for note in t.notes:
                self.notes.append(f"FMESH {t.id}: {note}")

    def _deck_transforms(self, model) -> None:
        """An FMESH with TR = n on its card is placed by the deck's TRn (as a surface with
        TRn is, ``mcnpcsg``): the meshtal file carries no transformation, and the
        runtape's is read from a layout the manual leaves unclear (h5io), so the deck's
        card wins; a disagreement is noted."""
        from .csg import MCNPParseError
        for tid, n in model.fmesh_transforms().items():
            t = self.tallies.get(tid)
            if t is None:
                continue
            try:
                T = model.transform(n)
            except MCNPParseError as e:
                t.notes.append(f"TR{n} can't be applied: {e}")
                continue
            R, O = np.asarray(T.A, float), -np.asarray(T.A, float).T @ np.asarray(T.b, float)
            old = t.transform
            if old is not None and not (np.allclose(old[0], R, atol=1e-6)
                                        and np.allclose(old[1], O, atol=1e-6)):
                t.notes.append(f"placed by the deck's TR{n}; the runtape's transformation "
                               "matrix reads differently")
            t.notes = [x for x in t.notes if not x.startswith("TR applied from")]
            if old is None:
                t.notes.append(f"placed by the deck's TR{n}")
            t.transform = (R, O)

    def cells(self, tid) -> StructuredCells:
        if tid not in self._cells:
            t = self.tallies[tid]
            self._cells[tid] = StructuredCells(t.geometry, t.edges, t.origin, t.axis, t.vector,
                                               t.transform, self.max_facet_deg)
        return self._cells[tid]

    def item_options(self):
        return [(tid, t.label()) for tid, t in self.tallies.items()]

    def default_item(self):
        return next(iter(self.tallies))

    def setup(self, item):
        tid = int(item if item is not None else self.default_item())
        if tid not in self._setup:
            t = self.tallies[tid]
            nt, ne = t.mean.shape[:2]
            vals = t.mean.reshape(nt, ne, -1) * self.factor
            errs = t.rel_err.reshape(nt, ne, -1)
            unit = {"track_length_particle_flux": "1/cm² per source particle",
                    "track_length_energy_flux": "MeV/cm² per source particle"}.get(
                t.quantity, "per source particle")
            q = t.quantity.replace("track_length_", "").replace("_", " ") or t.tally_type
            if _flag_attr(t.attrs, "has_score_multiplier") or _flag_attr(
                    t.attrs, "has_dose_response_function"):
                unit = "with FM / DE-DF applied"
            if self.unit:
                unit = self.unit
            self._setup[tid] = {
                "cells": self.cells(tid), "values": vals, "errors": errs,
                "energy_labels": t.energy_labels(), "time_labels": t.time_labels(),
                "time_total": t.time_total, "energy_total": t.energy_total,
                "quantity": f"{q} ({unit})", "title": t.label()}
        return self._setup[tid]

    def probe(self, p, ray, rep, opts, frame):
        s = self.setup(opts.get("item"))
        cells = s["cells"]
        p = np.asarray(p, float)
        if ray is not None and len(ray) == 2:           # step into the face we hover
            r = np.asarray(ray[1], float) - np.asarray(ray[0], float)
            if np.linalg.norm(r) > 0:
                p = p + 1e-4 * float(np.linalg.norm(self.scene.hi - self.scene.lo)) * r / np.linalg.norm(r)
        ijk = cells.locate(p)
        lines = [f"({p[0]:.4g}, {p[1]:.4g}, {p[2]:.4g}) cm"]
        if ijk is not None:
            t = self.tallies[int(opts.get("item") or self.default_item())]
            e = int(opts.get("energy") if opts.get("energy") is not None else s["values"].shape[1] - 1)
            names = ("r", "z", "θ") if cells.cyl else ("x", "y", "z")
            rng = []
            for a in range(3):
                lo, hi = t.edges[a][ijk[a]], t.edges[a][ijk[a] + 1]
                if cells.cyl and a == 2:
                    lo, hi = 360 * lo, 360 * hi
                    rng.append(f"θ {lo:.4g}–{hi:.4g}°")
                else:
                    rng.append(f"{names[a]} {lo:.4g}–{hi:.4g}")
            lines.append(f"voxel {ijk}: " + ", ".join(rng))
            lines.append(self.probe_value(s, int(cells.flat(*ijk)), e, int(frame or 0)))
        g = self.geometry_probe(p)
        if g:
            lines.append(g)
        return lines


class WWView(VolumeView):
    """Mesh-based weight windows (wwio, manual Appendix A): every fine mesh cell coloured
    by its lower weight bound; one particle at a time (the result selector), one energy
    group at a time, time groups as frames. Cells without a window (bound 0) are grey.
    Cartesian and cylindrical meshes are drawn; spherical ones are reported, not drawn."""
    kind = "ww"
    masked_text = "lower bound ≤ 0: no window"

    def __init__(self, path, deck=None, max_facet_deg=6.0, geometry_resolution=80):
        from . import wwio
        super().__init__()
        self.path = path
        self.mesh = wwio.read(path)
        m = self.mesh
        if m.geometry == "sph":
            raise ValueError(f"{os.path.basename(path)}: spherical (r, φ, θ) weight-window "
                             "meshes can't be drawn yet")
        self.cells_ = StructuredCells(m.geometry, m.edges, m.origin, m.axis, m.vector, None,
                                      max_facet_deg)
        lo, hi = self.cells_.lo, self.cells_.hi
        self._overlay(deck, lo, hi, geometry_resolution)
        self.scene = Scene(lo, hi)
        self.layers = [LayerSpec("vol", "polys", value_property()),
                       LayerSpec("edges", "lines", line_property(1.0, opacity=0.35))] \
            + self.overlay_layers()
        secs = self.overlay_legend_section()
        self.legend = Legend(secs) if secs else None
        self.notes += [f"WW: {n}" for n in m.notes]
        self._setup: Dict[int, dict] = {}

    def item_options(self):
        shape = "×".join(str(n) for n in self.mesh.shape)
        return [(i, f"{p.symbol}: lower bounds, {p.energies.size} energy × "
                    f"{p.bounds.shape[0]} time groups, {shape} mesh")
                for i, p in self.mesh.particles.items()]

    def default_item(self):
        return next(iter(self.mesh.particles))

    def setup(self, item):
        i = int(item if item is not None else self.default_item())
        if i not in self._setup:
            p = self.mesh.particles[i]
            lo_e = np.concatenate([[0.0], p.energies[:-1]])
            elab = [f"{a:.4g}–{b:.4g} MeV" for a, b in zip(lo_e, p.energies)]
            if p.times.size:
                lo_t = np.concatenate([[-np.inf], p.times[:-1]])
                tlab = [f"{'−∞' if not np.isfinite(a) else f'{a:.4g}'}–{b:.4g} sh"
                        for a, b in zip(lo_t, p.times)]
            else:
                tlab = [""]
            self._setup[i] = {
                "cells": self.cells_, "values": p.bounds, "errors": None,
                "energy_labels": elab, "time_labels": tlab, "time_total": False,
                "energy_total": False, "quantity": f"weight-window lower bound ({p.symbol})",
                "title": f"{os.path.basename(self.path)} · {p.symbol}"
                         + (f" · {self.mesh.probid}" if self.mesh.probid else "")}
        return self._setup[i]

    def probe(self, p, ray, rep, opts, frame):
        s = self.setup(opts.get("item"))
        cells = s["cells"]
        p = np.asarray(p, float)
        if ray is not None and len(ray) == 2:
            r = np.asarray(ray[1], float) - np.asarray(ray[0], float)
            if np.linalg.norm(r) > 0:
                p = p + 1e-4 * float(np.linalg.norm(self.scene.hi - self.scene.lo)) * r / np.linalg.norm(r)
        lines = [f"({p[0]:.4g}, {p[1]:.4g}, {p[2]:.4g}) cm"]
        ijk = cells.locate(p)
        if ijk is not None:
            e = int(opts.get("energy") if opts.get("energy") is not None else s["values"].shape[1] - 1)
            t = int(frame or 0)
            v = s["values"][min(t, s["values"].shape[0] - 1), e, int(cells.flat(*ijk))]
            lines.append(f"mesh cell {tuple(int(x) + 1 for x in ijk)} · {s['energy_labels'][e]}")
            lines.append(f"lower bound {v:.4g}" if v > 0 else "no window (0)")
        g = self.geometry_probe(p)
        if g:
            lines.append(g)
        return lines


def _flag_attr(attrs, k):
    v = attrs.get(k)
    return h5io._flag(v)


# =============================================================================== UM / EEOUT
class UMView(VolumeView):
    """An unstructured mesh (EEOUT) and its edits."""
    kind = "um"

    def __init__(self, path, deck=None, geometry_resolution=80):
        super().__init__()
        self.path = path
        self.um = h5io.read_um(path)
        u = self.um
        self.cells_ = UnstructuredCells(u.nodes, u.elem_type, u.conn)
        self.notes += [f"EEOUT: {x}" for x in u.notes]
        if not u.edits:
            self.notes.append("the file has no elemental edits (EMBEE cards): geometry only")
        self._overlay(deck, self.cells_.lo, self.cells_.hi, geometry_resolution)
        self.scene = Scene(self.cells_.lo, self.cells_.hi)
        self.layers = [LayerSpec("vol", "polys", value_property()),
                       LayerSpec("edges", "lines", line_property(1.0, opacity=0.35)),
                       LayerSpec("bound", "lines", line_property(2.0))] + self.overlay_layers()
        # legend: pseudo-cells grouped by material
        mats = sorted(set(u.cell_material))
        groups = []
        for i, m in enumerate(mats):
            col = categorical(i)
            items = [(str(c), f"{u.cell_names[c]} (cell {u.cell_ids[c]})", col)
                     for c in range(len(u.cell_names)) if u.cell_material[c] == m]
            groups.append((f"mat {m}", col, items))
        self.legend = Legend([{"key": "um", "title": "Mesh cells", "groups": groups}]
                             + self.overlay_legend_section())
        self._setup = {}

    def item_options(self):
        if not self.um.edits:
            return [(0, "geometry only")]
        return [(k, e.label()) for k, e in self.um.edits.items()]

    def default_item(self):
        return next(iter(self.um.edits)) if self.um.edits else 0

    def setup(self, item):
        key = int(item if item is not None else self.default_item())
        if key not in self._setup:
            if not self.um.edits:
                m = self.cells_.n_cells
                self._setup[key] = {"cells": self.cells_, "values": np.ones((1, 1, m)),
                                    "errors": None, "energy_labels": ["—"], "time_labels": ["—"],
                                    "time_total": False, "energy_total": False,
                                    "quantity": "geometry", "title": "UM geometry"}
            else:
                e = self.um.edits[key]
                unit = self.unit or "per source particle"
                if self.um.histories:
                    unit += f", {self.um.histories:,} histories"
                self._setup[key] = {"cells": self.cells_, "values": e.values * self.factor,
                                    "errors": e.errors,
                                    "energy_labels": e.energy_labels, "time_labels": e.time_labels,
                                    "time_total": e.time_total, "energy_total": e.energy_total,
                                    "quantity": f"edit {e.number} ({unit})",
                                    "title": f"EEOUT {os.path.basename(self.path)} · {e.label()}"}
        return self._setup[key]

    def show_mask(self, cells, hidden):
        hid = [int(k.split(":", 1)[1]) for k in hidden if k.startswith("um:")]
        if not hid:
            return None
        return ~np.isin(self.um.elem_cell, np.asarray(hid))

    def extra_payloads(self, cells, P, T, Q, owner, n, d, hidden):
        if owner is None or not owner.size:
            return {"bound": self._empty("lines")}
        E = cell_edges(P, T, Q, self.um.elem_cell[owner])
        return {"bound": self._lines(P, E, OUTLINE)}

    def probe(self, p, ray, rep, opts, frame):
        s = self.setup(opts.get("item"))
        p = np.asarray(p, float)
        if ray is not None and len(ray) == 2:
            r = np.asarray(ray[1], float) - np.asarray(ray[0], float)
            if np.linalg.norm(r) > 0:
                p = p + 1e-4 * float(np.linalg.norm(self.scene.hi - self.scene.lo)) * r / np.linalg.norm(r)
        lines = [f"({p[0]:.4g}, {p[1]:.4g}, {p[2]:.4g}) cm"]
        el = self.cells_.locate(p)
        if el is not None:
            u = self.um
            c = int(u.elem_cell[el])
            lines.append(f"element {el + 1} in {u.cell_names[c]} (cell {u.cell_ids[c]}, "
                         f"mat {u.cell_material[c]})")
            if u.edits:
                e = int(opts.get("energy") if opts.get("energy") is not None else s["values"].shape[1] - 1)
                lines.append(self.probe_value(s, el, e, int(frame or 0)))
        g = self.geometry_probe(p)
        if g:
            lines.append(g)
        return lines


# =============================================================================== PTRAC
TIME_FRAMES = 48            # PTRAC: the player's steps through the events' times


class PtracView(BaseView):
    """PTRAC histories as tracks, coloured by particle, event or history. With event
    times, the player grows the tracks with time: each segment appears as the particle
    flies it (the browser cuts the segment in flight at the frame's time)."""
    kind = "ptrac"
    option_names = ["color_by", "histories"]

    def __init__(self, path, deck=None, geometry_resolution=80, max_histories=1000):
        super().__init__()
        self.path = path
        self.pt = h5io.read_ptrac(path)
        self.default_histories = max_histories
        self._tracks = {}
        tr = self.tracks(max_histories)
        P = tr.points[np.isfinite(tr.points).all(1)]
        if P.size:
            lo, hi = P.min(0), P.max(0)
        else:
            lo, hi = np.zeros(3), np.ones(3)
        self._overlay(deck, lo, hi, geometry_resolution)
        if self.geo is not None:
            lo, hi = np.minimum(lo, self.geo.lo), np.maximum(hi, self.geo.hi)
        self.scene = Scene(lo, hi)
        self.layers = [LayerSpec("tracks", "lines", line_property(1.5))] + self.overlay_layers()
        src = self.pt.events.get("source")
        parts = set(int(p) for p in np.unique(src["particle_type"])) if src is not None and \
            src.size else set()
        for k in ("bank", "collision", "termination", "surface_crossing"):
            a = self.pt.events.get(k)
            if a is not None and a.size:
                parts |= set(int(p) for p in np.unique(a["particle_type"]))
        self.particles = sorted(parts, key=lambda p: (p < 0, p))
        self.pcolor = {p: categorical(i) for i, p in enumerate(self.particles)}
        items = [(str(p), self.pt.particle_names.get(p, str(p)).lower(), self.pcolor[p])
                 for p in self.particles]
        self.legend = Legend([{"key": "pt", "title": "Particles", "groups": [(None, None, items)]}]
                             + self.overlay_legend_section())
        ev = self.pt.present_events()
        self.notes += [f"PTRAC: {x}" for x in self.pt.notes]
        self.notes.append(f"{self.pt.histories.size:,} histories; events written: "
                          f"{', '.join(ev) or 'none'}")
        if not {"source", "bank"} <= set(ev) or "termination" not in ev:
            self.notes.append("some event types were not written (PTRAC EVENT= / FILTER=): "
                              "lines join only the events in the file")

    def tracks(self, nmax):
        nmax = int(nmax or self.default_histories)
        if nmax not in self._tracks:
            self._tracks = {nmax: self.pt.tracks(max_histories=nmax)}
        return self._tracks[nmax]

    # -- time: the tracks grow as the player runs ----------------------------------------
    def frame_times(self) -> List[Optional[float]]:
        """The player's times (shakes): TIME_FRAMES - 1 steps over the events' times
        (log-spaced when they span more than two decades), then None = everything."""
        if hasattr(self, "_ftimes"):
            return self._ftimes
        t = self.tracks(None).time
        t = t[np.isfinite(t) & (t > 0)]
        out: List[Optional[float]] = []
        if t.size and t.max() > 0:
            hi = float(t.max())
            lo = float(np.quantile(t, 0.01))
            if lo > 0 and hi / lo > 100:
                out = [float(x) for x in np.geomspace(lo, hi, TIME_FRAMES - 1)]
            else:
                out = [float(x) for x in np.linspace(hi / (TIME_FRAMES - 1), hi,
                                                     TIME_FRAMES - 1)]
            out.append(None)
        self._ftimes = out
        return out

    def frame_info(self, item):
        times = self.frame_times()
        labels = [f"≤ {t:.3g} sh" if t is not None else "all" for t in times]
        return labels, list(range(len(labels))), max(len(labels) - 1, 0)

    def energy_options(self, item):
        return [], None

    def compute(self, normal, fraction, hidden, opts, frame=None):
        tr = self.tracks(opts.get("histories"))
        planes = self.scene.planes(normal, fraction)
        n, d = planes[0]
        hid = {int(k.split(":", 1)[1]) for k in (hidden or []) if k.startswith("pt:")}
        # segments within tracks
        npts = tr.points.shape[0]
        seg_start = np.arange(npts - 1)
        same = np.ones(max(npts - 1, 0), bool)
        if npts > 1:
            track_of = np.repeat(np.arange(tr.n_tracks), np.diff(tr.start))
            same = track_of[1:] == track_of[:-1]
            part = tr.particle[track_of[:-1]]
            ok = same & ~np.isin(part, list(hid)) if hid else same
            a, b = seg_start[ok], seg_start[ok] + 1
            A, B = tr.points[a], tr.points[b]
            fin = np.isfinite(A).all(1) & np.isfinite(B).all(1)
            a, b, A, B = a[fin], b[fin], A[fin], B[fin]
            seg, row = clip_segments(np.stack([A, B], 1), planes)
            A2, B2, a = seg[:, 0], seg[:, 1], a[row]
            A, B = A[row], B[row]
            seg_part = tr.particle[track_of[a]]
            seg_e = tr.energy[a]
            # the times at the (clipped) ends, for the player: tracks drawn up to its time
            ta, tb = tr.time[a], tr.time[a + 1]
            ta = np.where(np.isfinite(ta), ta, 0.0)
            tb = np.maximum(np.where(np.isfinite(tb), tb, ta), ta)
            L2 = np.maximum(np.einsum("ij,ij->i", B - A, B - A), 1e-300)
            sa = np.clip(np.einsum("ij,ij->i", A2 - A, B - A) / L2, 0, 1)
            sb = np.clip(np.einsum("ij,ij->i", B2 - A, B - A) / L2, 0, 1)
            seg_t0, seg_t1 = ta + sa * (tb - ta), ta + sb * (tb - ta)
            order = np.argsort(seg_t1, kind="stable")    # the browser shows a prefix
            A2, B2, seg_part, seg_e = A2[order], B2[order], seg_part[order], seg_e[order]
            seg_t0, seg_t1 = seg_t0[order], seg_t1[order]
        else:
            A2 = B2 = np.zeros((0, 3))
            seg_part = seg_e = seg_t0 = seg_t1 = np.zeros(0)
        out = {}
        cb = None
        if A2.shape[0]:
            pts = np.stack([A2, B2], 1).reshape(-1, 3)
            lines = np.arange(pts.shape[0]).reshape(-1, 2)
            if (opts.get("color_by") or "particle") == "energy":
                lo, hi = auto_range(seg_e, None, True)
                cmap = Colormap(lo, hi, True, name=opts.get("cmap"))
                out["tracks"] = payload(pts, [lines], "lines",
                                        colors=cmap.rgb(cmap.index(seg_e)))
                cb = {"title": "energy at segment start (MeV)", "gradient": cmap.css_gradient(),
                      "ticks": cmap.ticks(), "masked": None}
            else:
                lut = {p: np.array(hex_rgb(c), np.uint8) for p, c in self.pcolor.items()}
                col = np.array([lut.get(int(p), np.array(hex_rgb("#9a9890"), np.uint8))
                                for p in seg_part]) if seg_part.size < 200000 else \
                    _map_colors(seg_part, lut)
                out["tracks"] = payload(pts, [lines], "lines", colors=col)
            times = self.frame_times()
            if times:
                out["tracks"]["reveal"] = {"t0": b64_f32(seg_t0), "t1": b64_f32(seg_t1),
                                           "times": times}
        else:
            out["tracks"] = self._empty("lines")
        out.update(self.overlay_payloads(planes, hidden or [], self.eps(),
                                         geometry_look((opts or {}).get("geostyle"),
                                                       (opts or {}).get("draw"))))
        nh = np.unique(tr.nps).size
        title = f"PTRAC {os.path.basename(self.path)} · {nh:,} histories, {tr.n_tracks:,} tracks"
        return {"payloads": out, "colorbar": cb, "title": title, "n": n, "d": d,
                "frame_labels": []}

    def probe(self, p, ray, rep, opts, frame):
        tr = self.tracks(opts.get("histories"))
        p = np.asarray(p, float)
        lines = [f"({p[0]:.4g}, {p[1]:.4g}, {p[2]:.4g}) cm"]
        if tr.points.shape[0] > 1:
            A, B = tr.points[:-1], tr.points[1:]
            track_of = np.repeat(np.arange(tr.n_tracks), np.diff(tr.start))
            same = track_of[1:] == track_of[:-1]
            AB = B - A
            t = np.clip(np.einsum("ij,ij->i", p - A, AB) / np.maximum(
                np.einsum("ij,ij->i", AB, AB), 1e-30), 0, 1)
            dist = np.linalg.norm(A + t[:, None] * AB - p, axis=1)
            dist[~same | ~np.isfinite(dist)] = np.inf
            k = int(np.argmin(dist))
            if np.isfinite(dist[k]) and dist[k] < 0.01 * float(np.linalg.norm(self.scene.hi - self.scene.lo)):
                ti = track_of[k]
                name = self.pt.particle_names.get(int(tr.particle[ti]), "?").lower()
                lines.append(f"history {int(tr.nps[ti])}, {name} track {ti + 1}")
                lines.append(f"E = {tr.energy[k]:.4g} MeV, t = {tr.time[k]:.4g} sh, "
                             f"cell {int(tr.cell[k])}")
        g = self.geometry_probe(p)
        if g:
            lines.append(g)
        return lines


def _map_colors(keys, lut):
    out = np.tile(np.array(hex_rgb("#9a9890"), np.uint8), (keys.size, 1))
    for p, c in lut.items():
        out[keys == p] = c
    return out


# =============================================================================== CSG
class CSGView(BaseView):
    """A deck's geometry on its own (cells as surfaces, or ray traced)."""
    kind = "csg"
    option_names = []
    ray_standins = ("cells", "caps", "outline")
    ray_style = "solid"

    def ray_hidden(self, hidden):
        hid = super().ray_hidden(hidden)                 # + voids the legend cannot show
        listed = set(self.geo.legend_cells)
        return hid | {c.id for c in self.model.cells.values()
                      if c.is_void and c.id not in listed}

    def __init__(self, deck, bounds=None, resolution=90):
        super().__init__()
        from .csgview import CSGGeometry
        model = _load_deck(deck)
        self.path = deck if isinstance(deck, str) else None
        self.model = model
        self.geo = CSGGeometry(model, bounds=bounds, resolution=resolution)
        self.scene = Scene(self.geo.lo, self.geo.hi)
        self.layers = [LayerSpec("cells", "polys", surface_property()),
                       LayerSpec("caps", "polys", surface_property(0.6, 0.45, 0.0)),
                       LayerSpec("outline", "lines", line_property(2.0))]
        if self.can_trace:                   # the legend also lists what only a ray finds
            self.geo.unmeshed = [c for c in self.ray_picture().tracer.leaves()
                                 if c not in self.geo.surf]
        self.legend = Legend([{"key": "geo", "title": None, "groups": self.geo.legend_groups()}])
        self.initial_hidden = [f"geo:{c}" for c in self.geo.legend_cells
                               if model.cells[c].mat == 0]
        if self.geo.skipped:
            ids = sorted(self.geo.skipped)
            self.notes.append(f"{len(ids)} cell(s) not drawn: {ids[:8]} ({self.geo.skipped[ids[0]]})")
        self.notes += [f"deck: {w}" for w in model.warnings]

    def compute(self, normal, fraction, hidden, opts, frame=None):
        planes = self.scene.planes(normal, fraction)
        n, d = planes[0]
        hid = {int(k.split(":", 1)[1]) for k in (hidden or []) if k.startswith("geo:")}
        P, T, O = self.geo.surfaces(planes, None, hid)
        out = {}
        colors = {c: np.array(hex_rgb(self.geo.color(c)), np.uint8) for c in self.geo.cell_ids}
        if T.size:
            out["cells"] = payload(P, [T], "polys", colors=np.array([colors[int(c)] for c in O])
                                   if O.size < 300000 else _map_colors(O, colors))
        else:
            out["cells"] = self._empty()
        if self.scene.cuts(normal, fraction):
            Q, qo = self.geo.caps(planes, None, hid)
            if Q.size:
                pts = Q.reshape(-1, 3)
                out["caps"] = payload(pts, [np.arange(pts.shape[0]).reshape(-1, 4)], "polys",
                                      colors=_map_colors(qo, colors))
            else:
                out["caps"] = self._empty()
            segs = []
            for i, (pn, pd) in enumerate(planes):
                seg, _ = self.geo.outlines(pn, pd, hid)
                seg, _ = clip_segments(seg, [pl for j, pl in enumerate(planes) if j != i])
                if seg.size:
                    segs.append(seg + self.eps() * np.asarray(pn))
            if segs:
                seg = np.concatenate(segs)
                pts = seg.reshape(-1, 3)
                out["outline"] = payload(pts, [np.arange(pts.shape[0]).reshape(-1, 2)], "lines",
                                         colors=np.tile(np.array(hex_rgb(OUTLINE), np.uint8),
                                                        (seg.shape[0], 1)))
            else:
                out["outline"] = self._empty("lines")
        else:
            out["caps"] = self._empty()
            out["outline"] = self._empty("lines")
        title = f"{self.model.title or 'MCNP geometry'}"
        return {"payloads": out, "colorbar": None, "title": title, "n": n, "d": d,
                "frame_labels": []}

    def probe(self, p, ray, rep, opts, frame):
        p = np.asarray(p, float)
        if ray is not None and len(ray) == 2:
            r = np.asarray(ray[1], float) - np.asarray(ray[0], float)
            if np.linalg.norm(r) > 0:
                p = p + 1e-4 * float(np.linalg.norm(self.scene.hi - self.scene.lo)) * r / np.linalg.norm(r)
        lines = [f"({p[0]:.4g}, {p[1]:.4g}, {p[2]:.4g}) cm"]
        g = self.geometry_probe(p)
        if g:
            lines.append(g)
        return lines


def open_view(path=None, deck=None, **kw):
    """The right view for a file (by content), or the CSG view for a deck alone."""
    if path is None:
        if deck is None:
            raise ValueError("give an HDF5 file, a deck, or both")
        return CSGView(deck, **kw)
    from . import meshtal, wwio
    if wwio.is_ww(path):
        return WWView(path, deck, **kw)
    if meshtal.is_meshtal(path):
        return FmeshView(path, deck, **kw)
    import h5py
    if not h5py.is_hdf5(path):
        raise ValueError(f"{os.path.basename(path)} is not an HDF5 file (an input deck goes in "
                         "the geometry field; results come from the runtape, EEOUT or PTRAC .h5)")
    k = h5io.kind(path)
    if k == "runtape":
        return FmeshView(path, deck, **kw)
    if k == "um":
        return UMView(path, deck, **kw)
    if k == "ptrac":
        return PtracView(path, deck, **kw)
    raise ValueError(f"{path}: not a runtape (FMESH), MESHTAL, EEOUT (UM), PTRAC HDF5 or "
                     "mesh weight-window (WWOUT / WWINP) file")
