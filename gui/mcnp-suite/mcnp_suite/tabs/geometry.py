"""Inputs › Geometry: the 3-D view, CAD ⇄ CSG conversion and tet meshing.

One place for each job:

* **View** draws the deck's cells, the open CAD file, or the last mesh, cut by up to three
  planes, in mcnpviz's vtk.js scene (legend, back walls, x / y / z axes bottom left).
  The deck's cells are drawn either as **Solids** (cadcsg builds every cell as an exact
  solid: repeated structures are flattened, so this is for models of modest size) or
  **Ray traced** (mcnpviz.raytrace follows one ray per pixel through the CSG, FILLs and
  lattices included: nothing is built, a whole core costs what one pin costs).  The traced
  picture is drawn into the same vtk.js view (``mcnpviz.rtview``) whenever the camera
  comes to rest; a coarse mesh shows while it moves.
* **CAD file** opens STEP / BREP (exact) or 3MF / STL / OBJ (triangles); its parts table
  holds the MCNP material, density and mesh size per part.
* **CAD ⇄ CSG**: *Convert to deck* writes the CAD parts as cells and surfaces into the
  editor (through ``dispatch``, the editor's only writer; the deck's data cards stay);
  *Export STEP* saves the deck's cells as solids.
* **Mesh** runs tetforge on the deck's cells or on the CAD parts, then offers the Abaqus
  file for MCNP's unstructured mesh, VTK, and the EMBED / pseudo-cell cards.

Long work (reading, converting, meshing, building the deck's solids) runs as background
jobs (``jobs.py``); a ``dcc.Interval`` polls their logs.  Big objects stay on the server
(``jobs.STORE``); the page only holds their keys.
"""
from __future__ import annotations

import base64
import time
import hashlib
import os
import re

import dash
from dash import (Input, Output, State, callback, clientside_callback, ctx, dash_table, dcc, html,
                  no_update, set_props)
from dash.exceptions import PreventUpdate

from .. import deck, jobs, siblings
from ..geometry import cad as geometry_cad
from ..geometry import mesh as geometry_mesh
from ..geometry import slices as geometry_slices
from ..geometry import views as geometry_views
from ..ui.widgets import GRAPH_CONFIG, HIDE, TABLE_STYLE, field, num, section, table
from . import (geometry_bounds, geometry_check, geometry_lattices, geometry_phantoms,
               geometry_refs, geometry_grids, geometry_regions,
               geometry_transforms, geometry_volumes, source_points)

TAB = "Geometry"
VIEW = f"view-{TAB}"                # (app.py: set while the tab is open)

VIEW_ID = "geo-view"
POLL_MS = 500                       # the background jobs' poll (slower for a long job)
CAD_ACCEPT = ".step,.stp,.brep,.brp,.3mf,.stl,.obj"
DECK_ACCEPT = ".i,.inp,.mcnp,.txt"
VIEW_OPTIONS = [{"label": "Deck", "value": "deck"}, {"label": "CAD", "value": "cad"},
        {"label": "Mesh", "value": "mesh"}]
SOLID_TIP = ("deck: the cells built as exact solids (cadcsg), lattices flattened · CAD: the "
             "parts' triangles drawn as meshes")
RAY_TIP = ("deck: one ray per pixel through the CSG, lattices and universes included, nothing "
           "built, so large repeated geometry stays fast · CAD: one ray per pixel through the "
           "parts' triangles, with solid cut faces")
SLICE_TIP = ("deck: 2-D cuts through the deck at the cut planes, one panel per plane in use; "
             "overlaps show red and places in no cell black · click a point for its cell")
PART_COLUMNS = [
    {"name": "Part", "id": "name", "editable": False},
    {"name": "cm³", "id": "volume", "editable": False},
    {"name": "M", "id": "mat", "editable": True},
    {"name": "Density", "id": "density", "editable": True},
]
# the mesh settings of each part: blank = the value for all parts
MESH_PART_FIELDS = [("size", "Max edge", "cm"), ("surface", "Surface edge", "cm"),
                    ("curv", "Curvature", "°"), ("across", "Cells across", "")]
MESH_PART_COLUMNS = (
    [{"name": "Part", "id": "name", "editable": False},
     {"name": "Mesh", "id": "mesh", "presentation": "dropdown", "editable": True}]
    + [{"name": f"{label} ({unit})" if unit else label, "id": key, "type": "numeric",
        "editable": True} for key, label, unit in MESH_PART_FIELDS])


# --------------------------------------------------------------------------- layout
def panel():
    """The Geometry tab."""
    need = siblings.missing()
    notes = [html.Div(f"⚠ {v}", className="hint warn") for v in need.values() if v]
    opts = [field(label, num(f"geo-opt-{key}", None if default is None else default,
                             "auto" if default is None else ""), title=note)
            for key, label, default, note in geometry_mesh.MESH_OPTIONS]
    adv = [field(label, num(f"geo-opt-{key}", None if default is None else default,
                            "auto" if default is None else ""), title=note)
           for key, label, default, note in geometry_mesh.MESH_ADVANCED]
    return html.Div([
        *notes,
        section(
            "Load geometry",
            html.Div([
                dcc.Upload(html.Button("Open CAD or MCNP deck…", className="primary"),
                           id="geo-cad-upload", accept=CAD_ACCEPT + "," + DECK_ACCEPT),
                html.Span(id="geo-cad-name", className="filename grow"),
                html.Span("STL / OBJ units", className="muted"),
                dcc.Dropdown(id="geo-cad-unit", options=list(geometry_cad.UNITS), value="mm",
                             clearable=False, searchable=False, className="unit"),
            ], className="row wrap"),
            html.P("An MCNP deck's cells and surfaces replace the editor's (after you confirm). "
                   "A CAD file (STEP / BREP exact; 3MF / STL / OBJ triangles) is shown in the "
                   "plotter first: set each part's material, then Replace geometry.",
                   className="hint"),
            html.Div([
                table("geo-parts", PART_COLUMNS, editable=True, page_action="none"),
                html.P("M and Density go on the cells (density < 0: g/cm³, > 0: atoms/b·cm), and "
                       "on the pseudo-cells and into the Abaqus file when meshing (each part's "
                       "mesh settings are under Unstructured mesh).", className="hint"),
                html.Details([html.Summary("Conversion options"), html.Div([
                    field("Margin", num("geo-cv-margin", 0.05, "auto"),
                          "world box margin, fraction of the model size"),
                    field("Solids per void", num("geo-cv-voidmax", 8, step=1),
                          "void boxes are split until each touches at most this many solids"),
                    field("Check points", num("geo-cv-verify", 3000, step=1),
                          "random points per cell compared with the CAD solid (0 = no check)"),
                    dcc.Checklist(id="geo-cv-macro",
                                  options=[{"label": "macrobodies", "value": "macro"}],
                                  value=["macro"], className="chips left"),
                ], className="row wrap")], className="fill"),
                html.Div([
                    html.Button("Replace geometry…", id="geo-convert", className="primary",
                                title="CAD parts → the deck's cells and surfaces (data cards stay)"),
                    html.Div(className="spacer"),
                    html.Button("Cancel", id="geo-cv-cancel", style=HIDE),
                ], className="row top-gap"),
            ], id="geo-parts-block", style=HIDE),
            html.Div(id="geo-convert-report", className="detail"),
            html.Details([html.Summary("Export the deck's cells as STEP"), html.Div([
                html.Button("Export STEP", id="geo-export",
                            title="the deck's cells as solids, one per cell, named by their $ comment"),
                dcc.Checklist(id="geo-export-void", options=[{"label": "void cells too",
                                                              "value": "void"}],
                              value=[], className="chips left"),
            ], className="row top-gap")], className="fill"),
            html.Details([html.Summary("Unstructured mesh (tetforge)"), html.Div([
                html.Div(id="geo-mesh-what", className="hint"),
                html.Div("All parts", className="subhead"),
                html.Div(opts, className="row wrap"),
                html.Details([html.Summary("More options"), html.Div([
                    *adv,
                    html.Div([
                        html.Span("Mesh", className="muted"),
                        dcc.RadioItems(id="geo-mesh-src",
                                       options=[{"label": "the CAD parts", "value": "cad"},
                                                {"label": "the deck's cells", "value": "deck"}],
                                       value="cad", inline=True, className="segmented"),
                    ], className="row", title="meshing the deck's cells (each cell built as a "
                                              "solid first) is for decks without a CAD file"),
                ], className="row wrap")], className="fill"),
                html.Div([
                    html.Div("Per part", className="subhead"),
                    html.Div("A part's own settings; blank = the value for all parts above. "
                             "Mesh = no leaves a part out.", className="hint"),
                    table("geo-mesh-parts", MESH_PART_COLUMNS, fit=True, editable=True,
                          filter_action="native", sort_action="native", page_action="none",
                          filter_options={"case": "insensitive"},
                          dropdown={"mesh": {"options": [{"label": "yes", "value": "yes"},
                                                         {"label": "no", "value": "no"}],
                                             "clearable": False}},
                          style_cell_conditional=[{"if": {"column_id": "name"}, "width": "30%"},
                                                  {"if": {"column_id": "mesh"}, "width": "12%"}]),
                    html.Div([
                        html.Span("Set", className="muted"),
                        dcc.Dropdown(id="geo-mp-col", clearable=False, searchable=False,
                                     value="size", className="mp-col",
                                     options=[{"label": "Mesh", "value": "mesh"}]
                                     + [{"label": label, "value": key}
                                        for key, label, _u in MESH_PART_FIELDS]),
                        dcc.Input(id="geo-mp-val", placeholder="value (blank = all-parts value)",
                                  className="grow"),
                        html.Button("for the shown parts", id="geo-mp-apply",
                                    title="every part the table shows (narrow them with the "
                                          "header filter first)"),
                    ], className="row top-gap"),
                ], id="geo-mesh-parts-block", style=HIDE),
                html.Div([
                    html.Button("Mesh in the Run tab →", id="geo-mesh-go", className="primary",
                                title="Meshing runs from the Run tab, here or on a cluster, "
                                      "with the settings above"),
                ], className="row top-gap"),
                html.Pre(id="geo-mesh-log", className="log", style=HIDE),
                html.Div(id="geo-mesh-report", className="detail"),
                # a finished mesh goes into the deck from here, like a CAD file's geometry
                html.Div([
                    html.Div("Use the mesh in the deck", className="subhead"),
                    html.Div([
                        html.Span("Put it", className="muted"),
                        dcc.Dropdown(id="geo-mesh-where", clearable=False, searchable=False,
                                     value="replace", className="grow",
                                     options=[{"label": "as the whole geometry", "value": "replace"}]),
                        html.Button("Replace geometry…", id="geo-mesh-replace", className="primary"),
                    ], className="row"),
                    html.Div(id="geo-mesh-where-hint", className="hint"),
                    html.Div(id="geo-mesh-place-msg", className="muted status-line"),
                ], id="geo-mesh-use", style=HIDE, className="top-gap"),
                html.P("Too many tets? Raise Min edge, or set Cells across to 1: sharp edges with an "
                       "angle under 90° count as thin walls.", className="hint"),
            ], className="top-gap")], className="fill")),
        dcc.ConfirmDialog(id="geo-confirm", message=""),
        dcc.Store(id="geo-pending"),
        geometry_phantoms.section_body(),
        geometry_phantoms.section_library(),
        geometry_lattices.section(),
        geometry_transforms.section(),
        geometry_volumes.section(),
        geometry_bounds.section(),
        geometry_refs.section(),
        geometry_check.section(),
        geometry_regions.section(),
        dcc.Store(id="geo-jobs", data={}), dcc.Store(id="geo-edit"),
        dcc.Store(id="geo-cad"), dcc.Store(id="geo-deckgeo"),
        dcc.Store(id="geo-deckray"), dcc.Store(id="geo-deckslice"),
        dcc.Store(id="geo-mesh"), dcc.Store(id="geo-converted"), dcc.Store(id="geo-view-key"),
        dcc.Store(id="geo-payloads"), dcc.Store(id="geo-frame", data=0),
        dcc.Download(id="geo-download"),
        dcc.Interval(id="geo-poll", interval=POLL_MS, disabled=True),
        *_scene_stores(),
    ], id=f"panel-{TAB}", className="panel")


def stage_tools():
    """The Model view's controls, shown in the plotter's own toolbar: what to draw (the
    deck, the CAD file being loaded, the last mesh) and how (solids or ray traced)."""
    why = geometry_views.can_trace()
    render = html.Div(dcc.RadioItems(
        id="geo-render", value="solid", inline=True, className="segmented",
        persistence=True, persistence_type="local",
        options=[{"label": "Solids", "value": "solid", "title": SOLID_TIP},
                 {"label": "Ray trace", "value": "ray", "title": why or RAY_TIP,
                  "disabled": bool(why)},
                 {"label": "Slices", "value": "slice", "title": SLICE_TIP}]),
        id="geo-render-grp")
    mesh_style = html.Div(dcc.RadioItems(
        id="geo-mesh-style", value="solid", inline=True, className="segmented",
        persistence=True, persistence_type="local",
        options=[{"label": "Solid", "value": "solid", "title": "the mesh's parts, coloured "
                  "like the CAD parts"},
                 {"label": "Edges", "value": "edges", "title": "solid, with the tet edges"},
                 {"label": "Wireframe", "value": "wire", "title": "the tet edges only"}]),
        id="geo-mesh-style-grp", style=HIDE)
    return html.Div([dcc.RadioItems(id="geo-show", options=VIEW_OPTIONS, value="deck", inline=True,
                                    className="segmented"),
                     render, mesh_style, source_points.tools(), geometry_bounds.tools(),
                     geometry_grids.tools(),
                     html.Button("↻", id="geo-refresh", className="geo-refresh",
                                 title="Draw the deck again from scratch (nothing kept from "
                                       "the last drawing)"),
                     html.Div(id="geo-view-msg", className="muted status-line grow")],
                    id="stage-model-tools", className="row stage-tools")


def stage():
    """The plotter's Model view: what the deck (or the open CAD file, or the last mesh) looks
    like, always on screen; the cut planes fold under it."""
    return html.Div([
        html.Div([
            html.Div(id="geo-root", className="geo-root"),
            dcc.Graph(id="geo-slices", className="geo-slices", style=HIDE,
                      config={**GRAPH_CONFIG, "responsive": True}),
            html.Div([html.Div("Building the deck's cells…", id="geo-placeholder-text"),
                      # CAD and meshes are made in the Geometry tab: this takes you there
                      html.Button("Go to the Geometry tab", id="geo-goto", className="primary",
                                  style=HIDE)],
                     id="geo-placeholder", className="geo-placeholder"),
            html.Div(id="geo-title", className="geo-title"),
            source_points.overlay(),                           # the source points' read-out
            html.Div([geometry_grids.overlay(), geometry_bounds.overlay()],  # the grids' and
                     className="geo-readouts"),                      # the boundaries' read-outs
        ], className="geo-stage"),
        html.Details([html.Summary("Cut planes"), _cut_bar()], className="stage-drawer"),
        *source_points.stores(),
    ], id="stage-model", className="stage-view")


def _scene_stores():
    try:
        from mcnpviz.scene import axes_stores, legend_stores
    except Exception:                                   # noqa: BLE001 - shown as a note
        from dash import dcc as _d
        return [_d.Store(id=f"geo-{k}") for k in ("hidden", "legend-members", "legend-event",
                                                    "legend-seen", "axes-on", "axes-done")]
    try:
        from mcnpviz import rtview
        rt = rtview.stores("geo")
    except Exception:                                   # noqa: BLE001 - an older mcnpviz
        rt = []
    return legend_stores("geo") + axes_stores("geo") + rt


# --------------------------------------------------------------------------- helpers
def _hash(text, void=False, folder=None):
    """The deck's drawing key: what its drawing depends on (``views.drawn_text``), and for
    a deck with an embedded mesh its folder and the mesh file's change time (a re-mesh
    under the same name is drawn again)."""
    extra = ""
    if folder is not None and re.search(r"(?im)^ {0,4}embed\d", text or ""):
        from ..geometry import umesh
        extra = "|" + folder + "|" + umesh.file_stamps(text, folder)
    return hashlib.sha1((geometry_views.drawn_text(text) + ("|void" if void else "")
                         + extra).encode()).hexdigest()


def _folder(efile):
    """The deck's folder (where its mesh files are), None for an unsaved deck."""
    path = (efile or {}).get("path")
    return os.path.dirname(path) if path else None


def _mesh_stem(src, cadname):
    """The mesh's file name stem: the CAD file's, or deck_mesh."""
    if src == "deck":
        return "deck_mesh"
    stem = os.path.splitext((cadname or "cad").split(" · ")[0])[0]
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", stem) or "mesh"


def _particles(text):
    mode = deck.parse(text or "").get("mode") or ["n"]
    return ",".join(mode)


def _options(ids_values):
    return {k: v for k, v in ids_values.items() if v not in (None, "")}


# the plotter builds a deck as solids up to this many (a 17 x 17 assembly of three-cell
# pins, 867 solids, takes ~15 s; a core of them minutes); beyond it the deck is ray traced
SOLIDS_LIMIT = 300


def _deck_geo(job, text, void, folder=None, meshes=True, limit=None):
    """The deck's solids (and embedded meshes), from the store when this exact text was
    built already. ``limit``: cadcsg.TooManySolids when more would be built."""
    key = "deck:" + _hash(text, void, folder if meshes else None) + ("" if meshes else ":csg")
    g = jobs.STORE.get(key)
    if g is None:
        g = geometry_cad.deck_geometry(text, include_void=void, log=job.log, folder=folder,
                                       meshes=meshes, max_solids=limit)
        jobs.STORE.put(g, key)
    return g, key


def _job_cad(job, data, filename, unit):
    g = geometry_cad.load_cad_bytes(data, filename, unit=unit, log=job.log)
    return jobs.STORE.put(g)


def _job_deck(job, text, folder=None):
    """The deck's solids for the plotter, or (a deck of more than SOLIDS_LIMIT solids,
    lattices of pins say) the deck read for ray tracing: its key starts "ray:" and the
    view carries ``solids_estimate``."""
    if not tracing:
        return _deck_geo(job, text, False, folder)[1]
    from cadcsg import TooManySolids
    try:
        return _deck_geo(job, text, False, folder, limit=SOLIDS_LIMIT)[1]
    except TooManySolids as e:
        job.log(f"{e}: ray tracing instead")
        key = _job_trace(job, text, folder)
        jobs.STORE.get(key).solids_estimate = e.estimate
        return key


def _job_trace(job, text, folder=None):
    """The deck ready to be ray traced (no solids are built). A deck with an embedded
    mesh is built as solids instead: the tracer follows CSG cells, not mesh elements."""
    key = "ray:" + _hash(text, False, folder)
    if jobs.STORE.get(key) is None:
        if re.search(r"(?im)^ {0,4}embed\d", text or ""):
            g, _ = _deck_geo(job, text, False, folder)
            g.notes_ray = "drawn as solids: ray tracing doesn't draw embedded meshes"
            jobs.STORE.put(g, key)
        else:
            jobs.STORE.put(geometry_views.TracedDeckView(text, log=job.log), key)
    return key


def _job_slice(job, text):
    """The deck read for 2-D slices (nothing is built: a slice classifies its pixels)."""
    key = "slice:" + _hash(text)
    if jobs.STORE.get(key) is None:
        jobs.STORE.put(geometry_slices.SliceView(text, log=job.log), key)
    return key


def _job_convert(job, cad_key, rows, particles, margin, void_max, macro, verify):
    g = jobs.STORE.get(cad_key)
    if g is None:
        raise ValueError("open the CAD file again (the server restarted)")
    conv = geometry_cad.convert(g, rows, particles=particles, margin=margin or 0.05,
                                void_max=void_max or 8, macrobodies=macro,
                                verify=0 if verify is None else verify, log=job.log)
    rep = _conv_report(conv)
    # parts with no material become void cells (the plotter hides voids): say so
    rep["nomat"] = [p.name for k, p in enumerate(g.parts)
                    if not geometry_cad.as_int((rows[k] if k < len(rows) else {}).get("mat"))]
    rep["mats"] = sorted({geometry_cad.as_int(r.get("mat")) for r in rows if geometry_cad.as_int(r.get("mat"))})
    return {"deck": conv.deck, "report": rep, "source": g.source}


def _job_export(job, text, void):
    g, _ = _deck_geo(job, text, void, meshes=False)        # STEP: the exact solids only
    return {"bytes": geometry_cad.step_bytes(g), "n": len(g.parts), "warnings": g.warnings[:5]}


def _job_mesh(job, src, text, cad_key, rows, options, cfg=None, name="mesh"):
    """The mesh, here (threads) or, with cluster settings ``cfg``, on the cluster under MPI
    (runs.meshjob there; the mesh comes back as a pickle)."""
    if src == "cad":
        g = jobs.STORE.get(cad_key)
        if g is None:
            raise ValueError("open a CAD file first")
    else:
        g, _ = _deck_geo(job, text, False, meshes=False)   # (a mesh in it stays as it is)
        rows = [{} for _ in g.parts]
    if cfg is None:
        res = geometry_mesh.mesh_geometry(g, rows, options, log=job.log)
        return jobs.STORE.put(res)
    import pickle
    import tempfile
    from ..runs import cluster, meshjob
    from .run import cluster_command
    model, opt, regions = geometry_mesh.mesh_inputs(g, rows, options)
    here = tempfile.mkdtemp(prefix="mcnp-suite-mesh-")
    with open(os.path.join(here, "mesh_job.pkl"), "wb") as fh:
        pickle.dump(meshjob.job(model, opt), fh)
    cluster.run(job, cfg, name, {"mesh_job.pkl": os.path.join(here, "mesh_job.pkl"),
                                 "meshjob.py": meshjob.__file__},
                cluster_command("mesh", cfg), ["mesh.pkl"], os.path.join(here, "back"))
    with open(os.path.join(here, "back", "mesh.pkl"), "rb") as fh:
        mesh = pickle.load(fh)
    return jobs.STORE.put(geometry_mesh.mesh_result(mesh, g.source, regions, job.log))


def _conv_report(conv) -> dict:
    r = conv.report or {}
    cells = r.get("cells", {})
    rows = [{"cell": c, "name": v["name"], "check": v.get("mismatch")} for c, v in cells.items()]
    bad = [s.name for s in conv.solids if s.expr is None]
    return {"rows": rows, "worst": r.get("worst_cell_mismatch"), "gaps": r.get("gaps"),
            "overlaps": r.get("overlaps"), "points": r.get("world_points"),
            "warnings": list(conv.warnings), "failed": bad, "n": len(conv.solids)}


def _report_view(rep) -> list:
    if not rep:
        return []
    out = []
    ok = rep["n"] - len(rep["failed"])
    line = f"{ok} of {rep['n']} solids converted"
    if rep.get("worst") is not None:
        exact = rep["worst"] == 0 and not rep["gaps"] and not rep["overlaps"]
        line += (" · checked against the CAD: " +
                 ("exact" if exact else f"worst cell {100 * rep['worst']:.2g} % of points differ, "
                  f"{rep['gaps']} gap / {rep['overlaps']} overlap points of {rep['points']}"))
    out.append(html.Div(line, className="" if not rep["failed"] else "warn"))
    nomat = rep.get("nomat") or []
    if nomat:
        names = ", ".join(nomat[:4]) + (f" and {len(nomat) - 4} more" if len(nomat) > 4 else "")
        out.append(html.Div(
            f"⚠ {len(nomat)} of {rep['n']} parts have no material ({names}): they are void "
            "cells now. Set M and Density in the parts table and Replace again to fill them.",
            className="warn"))
    if rep.get("mats"):
        out.append(html.Div("Materials used: " + ", ".join(f"M{m}" for m in rep["mats"])
                            + " — they need M cards (Materials tab).", className="muted"))
    for w in rep["warnings"][:8]:
        out.append(html.Div(f"⚠ {w}", className="warn"))
    return out


def _mesh_view(res) -> list:
    m = res.mesh
    ck = res.check
    bad = {k: v for k, v in ck.items() if v}
    head = (f"{m.tets.shape[0]:,} tets · {m.points.shape[0]:,} nodes · "
            + ("mesh check: all clear" if not bad else f"mesh check: {bad}"))
    rows = [{"region": r["region"], "tets": f"{r['tets']:,}", "volume": f"{r['volume']:.5g}",
             "mindih": f"{r['min_dihedral']:.1f}", "lt10": r["lt10deg"],
             "edge": f"{r['edge_mean']:.3g}"} for r in res.rows]
    cols = [{"name": n, "id": i} for n, i in (("Region", "region"), ("Tets", "tets"),
                                             ("cm³", "volume"), ("Min dih °", "mindih"),
                                             ("<10°", "lt10"), ("Edge mean", "edge"))]
    return [html.Div(head, className="" if not bad else "warn"),
            dash_table.DataTable(data=rows, columns=cols, page_action="none", **TABLE_STYLE),
            html.Div([html.Span("Download", className="muted"),
                      html.Button("Abaqus .inp (MCNP UM)", id="geo-dl-inp"),
                      html.Button("VTK (ParaView)", id="geo-dl-vtk")], className="row top-gap")]


def _cut_bar():
    """Up to three arbitrary cut planes (mcnpviz.cutbar): ids geo-p1-nx … geo-planes."""
    try:
        from mcnpviz import cutbar
    except ImportError:
        return html.Div([dcc.Store(id="geo-planes", data=[{"n": [0, 0, 1], "f": 1.0, "k": 1}]),
                         html.Span(id="geo-cut-eq")])
    return cutbar.layout("geo", fraction=1.0)


def _fill_view(view, result):
    """Put the current cut into a freshly built View, so its first picture does not
    depend on a later state update reaching components that are still mounting."""
    from mcnpviz.scene import state_from_payload
    pl = result["payloads"]
    for rep in view.children:
        key = str(getattr(rep, "id", "")).replace(f"{VIEW_ID}-", "", 1)
        if key in pl and getattr(rep, "children", None):
            rep.children[0].state = state_from_payload(pl[key])


def is_deck_file(name) -> bool:
    """An MCNP input deck (CSG) rather than a CAD file, judged by the extension."""
    ext = os.path.splitext(name or "")[1].lower()
    return ext not in CAD_ACCEPT.split(",")


def _cards(lines) -> int:
    """Cards in a block of deck lines (continuations and comments not counted)."""
    import re
    n, cont = 0, False
    for ln in lines or []:
        if not ln.strip() or re.match(r"^ {0,4}c( |$)", ln, re.I):
            continue
        if not cont and not ln.startswith("     "):
            n += 1
        cont = ln.rstrip().endswith("&")
    return n


def geometry_size(text) -> tuple[int, int]:
    """(cells, surfaces) in a deck."""
    _, _, cells, surfs, _, _ = geometry_cad.split_deck(text or "")
    return _cards(cells), _cards(surfs)


def confirm_message(current: str, source: str, new_cells=None, new_surfs=None) -> str:
    """What replacing the deck's geometry will do (the confirmation's text)."""
    c, sf = geometry_size(current)
    what = (f"{new_cells} cell{'s' if new_cells != 1 else ''} and {new_surfs} "
            f"surface{'s' if new_surfs != 1 else ''} from {source}" if new_cells is not None
            else f"the parts of {source}")
    if not c and not sf:
        return f"Write {what} into the deck? It has no geometry yet."
    return (f"You are about to replace your current geometry ({c} cell{'s' if c != 1 else ''}, "
            f"{sf} surface{'s' if sf != 1 else ''}) with {what}.\n\nThe title, materials, "
            "tallies and other data cards stay; the old TR cards go. Undo is Ctrl/Cmd+Z in "
            "the editor. Continue?")


# --------------------------------------------------------------------------- callbacks
try:
    from mcnpviz.scene import FRAME_STATE_JS, register_axes, register_legend
    try:
        from mcnpviz.scene import RESET_CAMERA_JS
    except ImportError:                              # an older mcnpviz
        RESET_CAMERA_JS = None
    have_scene = True
except Exception:                                    # noqa: BLE001 - noted in the panel
    have_scene = False
tracing = have_scene and not geometry_views.can_trace()
if tracing:
    from mcnpviz import rtview


@callback(Output("geo-jobs", "data"), Output("geo-poll", "disabled"),
          Output("geo-view-msg", "children"),
          Input("geo-cad-upload", "contents"), Input("geo-confirm", "submit_n_clicks"),
          Input("geo-export", "n_clicks"), Input("run-request", "data"),
          Input("geo-show", "value"), Input("stage-view", "data"),
          Input("geo-edit", "data"), Input("geo-refresh", "n_clicks"),
          Input("geo-cv-cancel", "n_clicks"),
          Input("geo-render", "value"),
          State("editor", "value"),
          State("geo-cad-upload", "filename"), State("geo-cad-unit", "value"),
          State("geo-jobs", "data"), State("geo-cad", "data"),
          State("geo-deckgeo", "data"), State("geo-deckray", "data"),
          State("geo-deckslice", "data"),
          State("geo-parts", "data"), State("geo-mesh-parts", "data"),
          State("geo-cv-margin", "value"), State("geo-cv-voidmax", "value"),
          State("geo-cv-macro", "value"), State("geo-cv-verify", "value"),
          State("geo-export-void", "value"), State("geo-mesh-src", "value"),
          State("geo-pending", "data"), State("editor-file", "data"),
          *[State(f"geo-opt-{k}", "value") for k, *_ in
            geometry_mesh.MESH_OPTIONS + geometry_mesh.MESH_ADVANCED])
def geo_start(upload, _cv, _ex, request, show, view, _edit, _refresh, _c1, render, text,
              filename, unit,
              running, cad_key, deckgeo, deckray, deckslice, rows, mesh_rows, margin,
              voidmax, macro,
              verify, export_void, src, pending, efile, *opt_values):
    """Starts the background jobs. Runs on page load too: the plotter is always on
    screen, so the deck's cells are drawn from the start. An edit reaches it through
    ``geo-edit``: typing once the keys have been quiet for a second (below)."""
    trig = ctx.triggered_id
    running = dict(running or {})
    busy = lambda kind: jobs.get(running.get(kind)) is not None and \
        jobs.get(running.get(kind)).status == "running"
    msg = no_update
    if trig == "geo-cad-upload" and upload:
        if is_deck_file(filename):           # an MCNP deck: geo_ask confirms, no job
            raise PreventUpdate
        data = base64.b64decode(upload.split(",", 1)[1])
        running["cad"] = jobs.start("cad", _job_cad, data, filename or "model.step", unit)
        msg = f"Reading {filename}…"
    elif trig == "geo-confirm":
        if (pending or {}).get("kind") != "cad":
            raise PreventUpdate               # a deck: geo_confirmed writes it
        if not cad_key:
            return no_update, no_update, "Open a CAD file first (STEP or BREP)."
        if busy("convert"):
            raise PreventUpdate
        running["convert"] = jobs.start(
            "convert", _job_convert, cad_key, rows or [], _particles(text), margin, voidmax,
            "macro" in (macro or []), verify)
        msg = "Converting the CAD parts…"
    elif trig == "geo-export":
        running["export"] = jobs.start("export", _job_export, text or "",
                                       "void" in (export_void or []))
        msg = "Building the deck's solids for STEP…"
    elif trig == "run-request":              # Run tab › Mesh › Run
        if (request or {}).get("kind") != "mesh" or busy("mesh"):
            raise PreventUpdate
        keys = [k for k, *_ in geometry_mesh.MESH_OPTIONS + geometry_mesh.MESH_ADVANCED]
        merged = [{**a, **b} for a, b in zip(rows or [], mesh_rows or [])]
        running["mesh"] = jobs.start("mesh", _job_mesh, src, text or "", cad_key,
                                     merged, _options(dict(zip(keys, opt_values))),
                                     request.get("cluster"), request.get("name") or "mesh")
        msg = "Meshing" + (" on the cluster…" if request.get("cluster") else "…")
    elif trig == "geo-cv-cancel":
        jobs.cancel(running.get("convert"))
        msg = "Cancelling the convert…"
    else:                                    # the deck's cells for the view
        if (view or "model") != "model" or show != "deck":
            raise PreventUpdate
        folder = _folder(efile)
        if trig == "geo-refresh":            # from scratch: nothing kept, nothing skipped
            jobs.STORE.forget(("deck:", "ray:", "slice:", "view:"))
            for kind in ("deck", "trace", "slice"):
                jobs.cancel(running.get(kind))
            deckgeo = deckray = deckslice = None
        if render == "slice":                # read the deck for 2-D slices
            if (deckslice and deckslice.get("hash") == _hash(text)) or busy("slice"):
                raise PreventUpdate
            running["slice"] = jobs.start("slice", _job_slice, text or "")
            return running, False, "Reading the deck for slices…"
        if render == "ray" and tracing:      # read the deck; nothing is built
            if (deckray and deckray.get("hash") == _hash(text, False, folder)) \
                    or busy("trace"):
                raise PreventUpdate
            running["trace"] = jobs.start("trace", _job_trace, text or "", folder)
            return running, False, "Reading the deck for ray tracing…"
        if deckgeo and deckgeo.get("hash") == _hash(text, False, folder):
            raise PreventUpdate
        if busy("deck"):                    # drawing a text that's gone: stop it
            jobs.cancel(running["deck"])
        running["deck"] = jobs.start("deck", _job_deck, text or "", folder)
        msg = "Building the deck's cells…"
    return running, False, msg


# An edit reaches geo_start through ``geo-edit``. A tab's edit goes straight on; typing in
# the editor waits until its keys have been quiet for SETTLE_MS (the editor reports its
# text at every half-second pause, and drawing the deck again at each would keep the
# browser busy while someone types).
SETTLE_MS = 1000
clientside_callback(
    """function (text) {
        if (!window.__editorKeys) {             // when the editor last had a key pressed
            window.__editorKeys = true;
            document.addEventListener('keydown', function (e) {
                if (e.target && e.target.closest && e.target.closest('.cm-editor'))
                    window.__editorKey = Date.now();
            }, true);
        }
        var a = document.activeElement;
        if (!(a && a.closest && a.closest('.cm-editor')))
            return {n: Date.now()};               // a tab's edit: drawn now
        clearTimeout(window.__geoSettle);
        (function wait() {
            var quiet = Date.now() - (window.__editorKey || 0);
            if (quiet < %d) { window.__geoSettle = setTimeout(wait, %d - quiet); return; }
            dash_clientside.set_props('geo-edit', {data: {n: Date.now()}});
        })();
        return dash_clientside.no_update;
    }""" % (SETTLE_MS, SETTLE_MS), Output("geo-edit", "data"), Input("editor", "value"))


# What a finished job made, by geo_poll's names for it. These reach their components with
# ``set_props``, not as declared outputs: while a callback is in flight the browser rechecks
# everything downstream of it, and a finished conversion reaches the editor, so declared
# here every poll would hold the whole app up for as long as a job runs.
RESULTS = {"cad": ("geo-cad", "data"), "cadname": ("geo-cad-name", "children"),
           "deckgeo": ("geo-deckgeo", "data"), "mesh": ("geo-mesh", "data"),
           "converted": ("geo-converted", "data"), "download": ("geo-download", "data"),
           "cvrep": ("geo-convert-report", "children"),
           "meshrep": ("geo-mesh-report", "children"), "show": ("geo-show", "value"),
           "deckray": ("geo-deckray", "data"), "render": ("geo-render", "value"),
           "deckslice": ("geo-deckslice", "data")}


@callback(Output("geo-jobs", "data", allow_duplicate=True),
          Output("geo-poll", "disabled", allow_duplicate=True),
          Output("geo-view-msg", "children", allow_duplicate=True),
          Output("geo-mesh-log", "children"), Output("geo-mesh-log", "style"),
          Output("geo-cv-cancel", "style"), Output("geo-poll", "interval"),
          Input("geo-poll", "n_intervals"), State("geo-jobs", "data"),
          State("editor", "value"), State("geo-show", "value"),
          State("stage-view", "data"), State("geo-deckgeo", "data"),
          State("geo-render", "value"), State("editor-file", "data"),
          State("geo-poll", "interval"), prevent_initial_call=True)
def geo_poll(_n, running, text, show, view, deckgeo, render, efile, every):
    """The background jobs' progress, and what they made when done (CAD parts, the deck's
    cells, a mesh, a conversion, a trace)."""
    folder = _folder(efile)
    tab = "Geometry" if (view or "model") == "model" else None   # the plotter shows it
    before = dict(running or {})
    running = dict(before)
    out = dict(cad=no_update, cadname=no_update, deckgeo=no_update, mesh=no_update,
               deckray=no_update, render=no_update, deckslice=no_update,
               converted=no_update, download=no_update, cvrep=no_update, log=no_update,
               logstyle=no_update, meshrep=no_update, show=no_update)
    msgs = []
    for kind, jid in list(running.items()):
        j = jobs.get(jid)
        if j is None:
            running.pop(kind)
            continue
        last = j.lines[-1] if j.lines else ""
        label = {"trace": "ray trace", "deck": "Building the deck's cells"}.get(kind, kind)
        if j.status == "running":
            msgs.append(f"{label}: {last} ({j.elapsed:.0f} s)")
            if kind == "mesh":
                out["log"] = "\n".join(j.lines[-8:])
                out["logstyle"] = {"display": "block"}
            continue
        running.pop(kind)
        if j.status != "done":
            why = "cancelled" if j.status == "cancelled" else j.error
            msgs.append(f"✕ {label}: {why}")
            if kind == "convert":
                out["cvrep"] = html.Div(f"✕ {why}", className="err")
            if kind == "mesh":
                out["logstyle"] = HIDE
                out["meshrep"] = html.Div(f"✕ {why}", className="err")
            continue
        if kind == "cad":
            g = jobs.STORE.get(j.result)
            out["cad"] = j.result
            out["cadname"] = f"{g.source} · {len(g.parts)} parts"
            out["show"] = "cad"
            msgs.append(f"Opened {g.source} ({j.elapsed:.1f} s)")
        elif kind == "deck" and j.result.startswith("ray:"):    # too many for solids
            h = j.result.split(":", 1)[1]
            out["deckray"] = {"key": j.result, "hash": h}
            if render == "solid":                    # (not when Slices was picked since)
                out["render"] = "ray"
            v = jobs.STORE.get(j.result)
            n = len(getattr(v, "cells", []) or [])
            msgs.append(f"Deck: {n} cell{'s' if n != 1 else ''} ray traced: its lattices make "
                        f"about {getattr(v, 'solids_estimate', 0):,} solids, more than "
                        f"{SOLIDS_LIMIT} can be built quickly ({j.elapsed:.1f} s)")
            if tab == "Geometry" and show == "deck" and h != _hash(text, False, folder):
                running["trace"] = jobs.start("trace", _job_trace, text or "",  # typed since
                                              folder)
        elif kind == "deck":
            built = j.result
            h = built.split(":")[1]
            out["deckgeo"] = {"key": built, "hash": h, "at": time.time()}
            g = jobs.STORE.get(built)
            n = len(g.parts)
            allvoid = bool(g.report.get("notes"))
            msgs.append(f"Deck: {n} {'void' if allvoid else 'material'} cell"
                        f"{'s' if n != 1 else ''} drawn"
                        + (" (no cell has a material)" if allvoid else ", voids hidden")
                        + f" ({j.elapsed:.1f} s)" +
                        (f" · {len(g.warnings)} not drawn: {g.warnings[0]}" if g.warnings else ""))
            if tab == "Geometry" and show == "deck" and h != _hash(text, False, folder) \
                    and not (render == "ray" and tracing):
                running["deck"] = jobs.start("deck", _job_deck, text or "",   # typed since
                                             folder)
        elif kind == "trace":
            built = j.result
            h = built.split(":", 1)[1]
            out["deckray"] = {"key": built, "hash": h, "at": time.time()}
            v = jobs.STORE.get(built)
            if v is not None and hasattr(v, "parts"):      # (an embedded mesh: solids)
                msgs.append(f"Deck: {len(v.parts)} cells {v.notes_ray} "
                            f"({j.elapsed:.1f} s)" +
                            (f" · {v.warnings[0]}" if v.warnings else ""))
            elif v is not None:
                n = len(v.cells)
                msgs.append(f"Deck: {n} cell{'s' if n != 1 else ''} ray traced, "
                            + ("no cell has a material" if getattr(v, "all_void", False)
                               else "voids hidden") + f" ({j.elapsed:.1f} s)" +
                            (f" · {len(v.warnings)} note{'s' if len(v.warnings) != 1 else ''}: "
                             f"{v.warnings[0]}" if v.warnings else ""))
            if tab == "Geometry" and show == "deck" and render == "ray" \
                    and h != _hash(text, False, folder):
                running["trace"] = jobs.start("trace", _job_trace, text or "",  # typed since
                                              folder)
        elif kind == "slice":
            h = j.result.split(":", 1)[1]
            out["deckslice"] = {"key": j.result, "hash": h, "at": time.time()}
            v = jobs.STORE.get(j.result)
            msgs.append(f"Deck: {v.title} ({j.elapsed:.1f} s)" +
                        (f" · {v.warnings[0]}" if v.warnings else ""))
            if tab == "Geometry" and show == "deck" and render == "slice" \
                    and h != _hash(text):
                running["slice"] = jobs.start("slice", _job_slice, text or "")   # typed since
        elif kind == "convert":
            r = j.result
            out["converted"] = {"deck": r["deck"], "source": r["source"], "id": j.id}
            out["cvrep"] = _report_view(r["report"])
            out["show"] = "deck"                     # the plotter shows the result
            msgs.append(f"Converted {r['source']} ({j.elapsed:.0f} s) — written to the editor")
        elif kind == "export":
            r = j.result
            out["download"] = dcc.send_bytes(r["bytes"], "deck_geometry.step")
            msgs.append(f"STEP with {r['n']} solids ({j.elapsed:.1f} s)")
        elif kind == "mesh":
            res = jobs.STORE.get(j.result)
            out["mesh"] = j.result
            out["meshrep"] = _mesh_view(res)
            out["logstyle"] = HIDE
            out["show"] = "mesh"
            msgs.append(f"Meshed: {res.mesh.tets.shape[0]:,} tets ({j.elapsed:.0f} s)")
    msg = " · ".join(msgs) if msgs else no_update
    cv_style = {"display": "inline-block"} if "convert" in running else HIDE
    for name, (cid, prop) in RESULTS.items():
        if out[name] is not no_update:
            set_props(cid, {prop: out[name]})
    same = running == before                      # (a poll of jobs still running)
    # every half second at first, then every 1.5 s for a long job (each poll costs the
    # browser a little; the editor shares it)
    ages = [jobs.get(j).elapsed for j in running.values() if jobs.get(j) is not None]
    want = POLL_MS if not ages or min(ages) < 3 else 3 * POLL_MS
    return (no_update if same else running, no_update if same else not running, msg,
            out["log"], out["logstyle"], cv_style, no_update if want == every else want)


# ---------------------------------------------------------- replacing the geometry
@callback(Output("geo-mesh-use", "style"), Output("geo-mesh-where", "options"),
          Output("geo-mesh-where", "value"),
          Input("geo-mesh", "data"), State("editor", "value"),
          State("geo-mesh-where", "value"), Input(VIEW, "data"), prevent_initial_call=True)
def geo_mesh_where(mesh_key, text, where, _view):
    """Where a finished mesh can go: the whole geometry, or (keeping the deck's cells)
    one of its universes -- the problem itself (0) or a universe used by FILL."""
    if jobs.STORE.get(mesh_key) is None:
        return HIDE, no_update, no_update
    opts = [{"label": "as the whole geometry (the deck's cells and surfaces go)",
             "value": "replace"}]
    for u, cells in geometry_mesh.mesh_universes(text or "") if geometry_size(text)[0] else []:
        some = ", ".join(map(str, cells[:6])) + ("…" if len(cells) > 6 else "")
        name = "the problem itself (universe 0)" if u == 0 else f"universe {u}"
        opts.append({"label": f"in {name}: cells {some} keep their place, the mesh's box "
                              "is cut out of them", "value": str(u)})
    if where not in [o["value"] for o in opts]:
        where = "replace"
    return {"display": "block"}, opts, where


@callback(Output("geo-mesh-replace", "children"), Output("geo-mesh-where-hint", "children"),
          Input("geo-mesh-where", "value"))
def geo_mesh_where_hint(where):
    """What placing the mesh at the picked place does."""
    if where in (None, "replace"):
        return ("Replace geometry…", "Cells: one pseudo-cell per part, a background "
                "pseudo-cell, the fill cell (a box around the mesh) and the graveyard; "
                "the EMBED card goes with the data cards, which stay. The Abaqus file is "
                "written next to the deck (or downloaded).")
    return ("Put it in the deck…", "Adds the pseudo-cells, a fill cell (a box around the "
            "mesh) in that universe and the EMBED card; the universe's other cells get the "
            "box cut out of them (their region is intersected with 'outside the box').")


@callback(Output("geo-confirm", "displayed"), Output("geo-confirm", "message"),
          Output("geo-pending", "data"),
          Output("geo-view-msg", "children", allow_duplicate=True),
          Input("geo-cad-upload", "contents"), Input("geo-convert", "n_clicks"),
          Input("geo-mesh-replace", "n_clicks"),
          State("geo-cad-upload", "filename"), State("editor", "value"),
          State("geo-cad", "data"), State("geo-mesh", "data"),
          State("geo-mesh-where", "value"), State("geo-mesh-src", "value"),
          State("geo-cad-name", "children"), prevent_initial_call=True)
def geo_ask(upload, _cv, _mr, filename, text, cad_key, mesh_key, where, src, cadname):
    """Nothing replaces the deck's geometry without a yes."""
    if ctx.triggered_id == "geo-mesh-replace":
        res = jobs.STORE.get(mesh_key)
        if res is None:
            return False, no_update, None, "Mesh first (the server may have restarted)."
        stem = _mesh_stem(src, cadname)
        what = (f"the mesh ({res.mesh.tets.shape[0]:,} tets, {len(res.regions)} "
                f"part{'s' if len(res.regions) != 1 else ''}, file {stem}.inp)")
        if where in (None, "replace"):
            msg = confirm_message(text, what)
        else:
            u = int(where)
            msg = (f"Put {what} into {'the problem (universe 0)' if u == 0 else f'universe {u}'}?"
                   "\n\nIts cells keep their place, with the box around the mesh cut out of "
                   "them. Undo is Ctrl/Cmd+Z in the editor.")
        return True, msg, {"kind": "mesh", "mesh": mesh_key, "where": where or "replace",
                           "stem": stem}, no_update
    if ctx.triggered_id == "geo-cad-upload":
        if not upload or not is_deck_file(filename):
            raise PreventUpdate               # CAD: read first, asked on Replace
        new = base64.b64decode(upload.split(",", 1)[1]).decode("utf-8", "replace")
        nc, ns = geometry_size(new)
        if not nc:
            return False, no_update, None, f"✕ {filename}: no cell cards found"
        return (True, confirm_message(text, filename, nc, ns),
                {"kind": "deck", "deck": new, "source": filename}, no_update)
    g = jobs.STORE.get(cad_key)
    if g is None:
        return False, no_update, None, "Open a CAD file first (STEP or BREP)."
    return True, confirm_message(text, g.source), {"kind": "cad"}, no_update


@callback(Output("geo-converted", "data", allow_duplicate=True),
          Output("geo-download", "data", allow_duplicate=True),
          Output("geo-mesh-place-msg", "children"),
          Input("geo-confirm", "submit_n_clicks"), State("geo-pending", "data"),
          State("editor-file", "data"), State("editor", "value"),
          prevent_initial_call=True)
def geo_confirmed(_ok, pending, efile, text):
    """A deck's geometry goes to the editor at once (through dispatch); a CAD file's
    goes through the convert job (geo_start); a mesh is written into the deck by
    dispatch, and its Abaqus file next to the deck (or downloaded)."""
    kind = (pending or {}).get("kind")
    if kind == "deck":
        return {"deck": pending["deck"], "source": pending["source"]}, no_update, no_update
    if kind != "mesh":
        raise PreventUpdate
    res = jobs.STORE.get(pending["mesh"])
    if res is None:
        return no_update, no_update, "✕ The mesh is gone (the server restarted): mesh again."
    stem = pending["stem"]
    path = (efile or {}).get("path")
    out = {"mesh": pending["mesh"], "where": pending["where"], "stem": stem,
           "particles": _particles(text), "source": f"{stem}.inp"}
    if path:
        target = os.path.join(os.path.dirname(path), f"{stem}.inp")
        try:
            with open(target, "wb") as fh:
                fh.write(geometry_mesh.abaqus_bytes(res))
            return out, no_update, f"Wrote {target} (the deck's EMBED card reads it)."
        except OSError as e:
            return (out, dcc.send_bytes(geometry_mesh.abaqus_bytes(res), f"{stem}.inp"),
                    f"Couldn't write next to the deck ({e}): {stem}.inp is downloaded "
                    "instead; put it next to the deck.")
    return (out, dcc.send_bytes(geometry_mesh.abaqus_bytes(res), f"{stem}.inp"),
            f"{stem}.inp is downloaded: put it next to the deck (the EMBED card reads it "
            "from where MCNP runs).")


@callback(Output("geo-parts", "data"), Output("geo-parts-block", "style"),
          Output("geo-mesh-parts", "data"),
          Input("geo-cad", "data"), prevent_initial_call=True)
def geo_parts(cad_key):
    """The CAD file's parts tables (materials, mesh settings)."""
    g = jobs.STORE.get(cad_key)
    if g is None:
        return [], HIDE, []
    return ([{"id": i, "name": p.name, "volume": f"{p.volume:.5g}", "mat": "", "density": ""}
             for i, p in enumerate(g.parts)], {"display": "block"},
            [{"id": i, "name": p.name, "mesh": "yes", **{k: None for k, *_ in MESH_PART_FIELDS}}
             for i, p in enumerate(g.parts)])


@callback(Output("panel-tabs", "data", allow_duplicate=True),
          Output("run-what", "value", allow_duplicate=True),
          Input("geo-mesh-go", "n_clicks"), prevent_initial_call=True)
def geo_mesh_to_run(n):
    """Meshing runs from the Run tab (here or on a cluster)."""
    if not n:
        raise PreventUpdate
    return "Run", "mesh"


@callback(Output("geo-mesh-what", "children"), Output("geo-mesh-parts-block", "style"),
          Output("geo-mesh-go", "disabled"),
          Input("geo-cad", "data"), Input("geo-mesh-src", "value"))
def geo_mesh_what(cad_key, src):
    """What Mesh will mesh: the CAD file's parts (each with its own settings, if
    any), or -- an option for decks without a CAD file -- the deck's cells."""
    if src == "deck":
        return ("Meshes the deck's cells (each built as a solid first), with the "
                "settings for all parts."), HIDE, False
    g = jobs.STORE.get(cad_key)
    if g is None:
        return "Open a CAD file above: its parts are what gets meshed.", HIDE, True
    n = len(g.parts)
    return (f"Meshes the {n} part{'s' if n != 1 else ''} of {g.source}: settings for all "
            "parts, then any part's own."), {"display": "block"}, False


@callback(Output("geo-mesh-parts", "data", allow_duplicate=True),
          Input("geo-mp-apply", "n_clicks"), State("geo-mp-col", "value"),
          State("geo-mp-val", "value"), State("geo-mesh-parts", "data"),
          State("geo-mesh-parts", "derived_virtual_data"), prevent_initial_call=True)
def geo_mesh_batch(_n, col, val, data, shown):
    """One setting for every part the table shows."""
    if not data or not col:
        raise PreventUpdate
    ids = {r["id"] for r in (shown if shown is not None else data)}
    if col == "mesh":
        v = "no" if str(val or "").strip().lower() in ("no", "n", "0", "false") else "yes"
    else:
        try:
            v = float(val) if str(val or "").strip() else None
        except ValueError:
            raise PreventUpdate from None
        if v is not None and v <= 0:
            raise PreventUpdate
    return [{**r, col: v} if r["id"] in ids else r for r in data]


@callback(Output("geo-root", "children"), Output("geo-view-key", "data"),
          Output("geo-placeholder-text", "children"), Output("geo-placeholder", "style"),
          Output("geo-goto", "style"),
          Output("geo-title", "children"),
          Output("geo-hidden", "data"), Output("geo-legend-members", "data"),
          Input("geo-show", "value"), Input("geo-cad", "data"),
          Input("geo-deckgeo", "data"), Input("geo-mesh", "data"),
          Input("geo-parts", "data_timestamp"),
          Input("geo-render", "value"), Input("geo-deckray", "data"),
          Input("geo-deckslice", "data"),
          State("geo-parts", "data"), State("geo-planes", "data"),
          State("geo-mesh-style", "value"), State("geo-fade", "data"))
def geo_view(show, cad_key, deckgeo, mesh_key, _ts, render, deckray, deckslice, rows, planes,
             style, fade):
    """The plotter's 3-D view of the deck, the CAD file or the mesh (or the deck's 2-D
    slices: geo_slices draws them)."""
    if show == "deck" and render == "slice":
        key = (deckslice or {}).get("key")
        v = jobs.STORE.get(key)
        if v is None:
            return ([], None, "Reading the deck for slices…", {"display": "flex"}, HIDE, "",
                    [], {})
        return [], key, "", HIDE, HIDE, v.title, [], {}
    ray = show == "deck" and render == "ray" and tracing
    cad_ray = show == "cad" and render == "ray" and tracing
    deck_key = (deckray if ray else deckgeo) or {}
    empty = {"deck": ("Reading the deck…" if ray else "Building the deck's cells…")
             if not deck_key else "No cells to draw.",
             "cad": "No CAD file loaded yet: CAD files (STEP, BREP, 3MF, STL, OBJ) are "
                    "opened in the Geometry tab.",
             "mesh": "No mesh yet: meshes are made in the Geometry tab."}[show]
    key = {"deck": deck_key.get("key"), "cad": cad_key, "mesh": mesh_key}[show]
    obj = jobs.STORE.get(key)
    if obj is None or not have_scene:
        msg = empty if have_scene else "The 3-D view needs dash-vtk and mcnpviz."
        goto = {} if have_scene and show in ("cad", "mesh") else HIDE
        return [], None, msg, {"display": "flex"}, goto, "", [], {}
    if getattr(obj, "traced", False):                # the deck itself: ray traced
        vkey, v = key, obj
    else:
        vkey = f"view:{show}{':ray' if cad_ray else ''}:{key}:{_ts or 0}"
        v = jobs.STORE.get(vkey)
        if v is None:
            if cad_ray:                              # the CAD parts, ray traced
                try:
                    v = geometry_views.TracedCadView(obj, rows)
                except Exception as e:               # noqa: BLE001 - say why, show meshes
                    v = geometry_views.GeometryView(obj, rows)
                    v.title += f" · ray trace unavailable: {e}"
            else:
                v = geometry_views.GeometryView(obj, rows if show == "cad" else None)
            jobs.STORE.put(v, vkey)
    from mcnpviz.cutbar import first_normal
    from mcnpviz.scene import axes_overlay
    planes = planes or [{"n": [0, 0, 1], "f": 1.0, "k": 1}]
    hidden = list(getattr(v, "initial_hidden", []))  # (a traced deck: its void cells)
    # the source points (srcview), drawn over the deck only; every view has the layer,
    # so a view replacing another (the same dash-vtk View) keeps its representations
    # (removing one from a live view throws in vtk.js's cube axes)
    layers = source_points.see_through(list(v.layers()), show == "deck" and bool(fade)) + [
        source_points.layer(), *geometry_check.layers(), geometry_regions.layer(),
        geometry_grids.layer(), *geometry_bounds.layers()]
    view = v.scene.view(VIEW_ID, layers, normal=first_normal(planes), picking=False)
    if getattr(v, "is_mesh", False):
        v.style = style or "solid"
    _fill_view(view, v.compute(planes, None, hidden))
    kids = [view, axes_overlay(VIEW_ID), v.legend.component("geo", hidden=hidden)]
    if tracing:                                      # "ray traced · 0.2 s", bottom right
        kids.insert(2, rtview.badge(VIEW_ID))
    return ([html.Div(kids, style={"position": "absolute", "inset": 0})], vkey, "", HIDE,
            HIDE, v.title, hidden, v.legend.members())


@callback(Output("panel-tabs", "data", allow_duplicate=True),
          Input("geo-goto", "n_clicks"), prevent_initial_call=True)
def geo_goto(n):
    """Open the Geometry tab (from the plotter's placeholder)."""
    if not n:
        raise PreventUpdate
    return "Geometry"


@callback(Output("geo-render-grp", "style"), Output("geo-mesh-style-grp", "style"),
          Output("src-grp", "style"), Output("geo-render", "options"),
          Output("geo-refresh", "style"), Output("bc-grp", "style"),
          Output("grid-grp", "style"),
          Input("geo-show", "value"), Input("geo-render", "value"),
          State("geo-render", "options"))
def geo_render_choice(show, render, options):
    """Solids | Ray trace | Slices for the deck's cells, Solids | Ray trace for the CAD
    file's parts; Solid | Edges | Wireframe for a mesh; the source points over the
    deck in 3-D."""
    opts = [{**o, "disabled": (o.get("disabled") and o["value"] != "slice") or
             (o["value"] == "slice" and show != "deck")} for o in options or []]
    for o in opts:
        if o["value"] == "slice":
            o["title"] = SLICE_TIP if show == "deck" else "Slices are of the deck"
    src = {} if show == "deck" and render != "slice" else HIDE
    return ({} if show in ("deck", "cad") else HIDE), ({} if show == "mesh" else HIDE), \
        src, (opts if opts != options else no_update), ({} if show == "deck" else HIDE), src, \
        ({} if show == "deck" else HIDE)


@callback(Output("geo-p1-f", "value", allow_duplicate=True), Input("geo-render", "value"),
          State("geo-planes", "data"), prevent_initial_call=True)
def geo_slice_start(render, planes):
    """Slices are taken at the cut planes: with none cutting yet, plane 1 moves to the
    middle of the box (a plane at its far end cuts nothing)."""
    from mcnpviz import cutbar
    if render != "slice" or cutbar.spec_cuts(planes):
        raise PreventUpdate
    return 0.5


@callback(Output("geo-slices", "figure"), Output("geo-slices", "style"),
          Input("geo-view-key", "data"), Input("geo-planes", "data"),
          Input("geo-hidden", "data"), Input("geo-slices", "relayoutData"),
          Input("grid-on", "value"), Input("ww-path", "value"), Input("grid-exact", "data"),
          State("editor", "value"), State("geo-show", "value"), prevent_initial_call=True)
def geo_slices(vkey, planes, hidden, relayout, grid_on, ww_path, _exact, text, show):
    """The deck's 2-D slices at the cut planes in use (geometry.slices), with the mesh
    grids where they cross them (Grids on; their legend's warnings exact once worked out);
    a panel zoomed or panned is sliced again over what it shows."""
    v = jobs.STORE.get(vkey)
    if not getattr(v, "slices", False):
        return no_update, HIDE
    if ctx.triggered_id == "grid-exact" and not geometry_grids.shown(grid_on, text, ww_path,
                                                                     show):
        raise PreventUpdate
    if ctx.triggered_id == "geo-slices" and not v.zoom_to(relayout):
        raise PreventUpdate
    hid = geometry_slices.hidden_cells(v, [h for h in hidden or []])
    fig = v.figure(planes or [], hid)
    gs = geometry_grids.shown(grid_on, text, ww_path, show)
    if gs:
        fig["data"] += geometry_grids.slice_traces(v, gs)
    return fig, {}


@callback(Output("geo-title", "children", allow_duplicate=True),
          Input("geo-slices", "clickData"), State("geo-view-key", "data"),
          State("geo-slices", "figure"), prevent_initial_call=True)
def geo_slice_point(click, vkey, fig):
    """What is at the clicked point of a slice: its cell, material and density, and where
    it sits in the repeated structures."""
    v = jobs.STORE.get(vkey)
    if not click or not getattr(v, "slices", False):
        raise PreventUpdate
    pt = click["points"][0]
    traces = (fig or {}).get("data") or []
    axis = traces[pt["curveNumber"]].get("xaxis", "x") if pt.get("curveNumber", -1) < \
        len(traces) else "x"
    k = int(axis[1:]) - 1 if len(axis) > 1 else 0
    return v.at(k, float(pt["x"]), float(pt["y"])) or no_update


@callback(Output("geo-payloads", "data"), Output("geo-cut-eq", "children"),
          Input("geo-view-key", "data"), Input("geo-planes", "data"),
          Input("geo-hidden", "data"), Input("geo-mesh-style", "value"), prevent_initial_call=True)
def geo_cut(vkey, planes, hidden, style):
    """The view cut by the planes, hidden cells left out."""
    from mcnpviz import cutbar
    v = jobs.STORE.get(vkey)
    if v is None:
        raise PreventUpdate
    planes = planes or [{"n": [0, 0, 1], "f": 1.0, "k": 1}]
    if getattr(v, "slices", False):                 # 2-D: geo_slices draws them
        cuts = cutbar.spec_cuts(planes)
        return no_update, cutbar.equations(v.scene.planes(planes), cuts).replace("≤", "=")
    if getattr(v, "is_mesh", False):
        v.style = style or "solid"
    r = v.compute(planes, None, hidden or [])
    return r["payloads"], cutbar.equations(r["planes"], cutbar.spec_cuts(planes))


@callback(Output(VIEW_ID, "cameraPosition"), Input("geo-p1-nx", "value"),
          Input("geo-p1-ny", "value"), Input("geo-p1-nz", "value"),
          State("geo-view-key", "data"), prevent_initial_call=True)
def geo_aim(nx, ny, nz, vkey):
    """Turn the camera toward plane 1's face when its orientation changes."""
    v = jobs.STORE.get(vkey)
    if v is None:
        raise PreventUpdate
    n = [float(x or 0) for x in (nx, ny, nz)]
    return v.scene.camera_for(n if any(n) else (0, 0, 1))


@callback(Output("geo-download", "data", allow_duplicate=True),
          Input("geo-dl-inp", "n_clicks"), Input("geo-dl-vtk", "n_clicks"),
          State("geo-mesh", "data"), State("geo-mesh-src", "value"),
          State("geo-cad-name", "children"), prevent_initial_call=True)
def geo_mesh_download(_a, _b, mesh_key, src, cadname):
    """Download the mesh (Abaqus .inp or VTK)."""
    res = jobs.STORE.get(mesh_key)
    if res is None or not ctx.triggered or not ctx.triggered[0]["value"]:
        raise PreventUpdate
    stem = _mesh_stem(src, cadname)
    if ctx.triggered_id == "geo-dl-inp":
        return dcc.send_bytes(geometry_mesh.abaqus_bytes(res), f"{stem}.inp")
    return dcc.send_bytes(geometry_mesh.vtk_bytes(res), f"{stem}.vtk")

if have_scene:
    for k in geometry_views.GeometryView.LAYERS:
        clientside_callback(FRAME_STATE_JS.replace("__KEY__", k),
                            Output(f"{VIEW_ID}-{k}-mesh", "state"),
                            Input("geo-payloads", "data"), Input("geo-frame", "data"))
    if RESET_CAMERA_JS:                              # frame each new view once
        clientside_callback(RESET_CAMERA_JS, Output(VIEW_ID, "triggerResetCamera"),
                            Input("geo-payloads", "data"), State("geo-view-key", "data"))
    try:                                             # one more frame once all layers landed
        from mcnpviz.scene import register_rerender
        register_rerender(dash, VIEW_ID, Input("geo-payloads", "data"))
    except ImportError:                              # an older mcnpviz
        pass
    register_legend(dash, "geo")
    register_axes(dash, "geo")
    from mcnpviz import cutbar
    cutbar.register(dash, "geo")
if tracing:
    # The traced picture: the browser reports the camera whenever it comes to rest
    # (and when the cut or the hidden cells change); the picture for it is drawn into
    # the View's own canvas, depth-tested against the walls and axes vtk.js drew.
    rtview.register(dash, "geo", refresh=[Input("geo-planes", "data"),
                                         Input("geo-hidden", "data"),
                                         Input("geo-fade", "data")])

    @callback(Output("geo-rt-cfg", "data"), Input("geo-view-key", "data"))
    def geo_rt_cfg(vkey):
        on = bool(getattr(jobs.STORE.get(vkey), "traced", False))
        ids = [f"{VIEW_ID}-{k}" for k in geometry_views.TracedDeckView.STANDINS] if on else []
        return rtview.config("geo", VIEW_ID, on, ids, vkey)

    @callback(Output("geo-rt-pic", "data"), Input("geo-rt-cam", "data"),
              State("geo-planes", "data"), State("geo-hidden", "data"),
              State("geo-view-key", "data"), State("geo-fade", "data"),
              prevent_initial_call=True)
    def geo_trace(cam, planes, hidden, vkey, fade):
        if not cam or not vkey or cam.get("key") != vkey:
            raise PreventUpdate
        v = jobs.STORE.get(vkey)
        if not getattr(v, "traced", False):
            raise PreventUpdate
        try:
            look = "ghost" if fade and \
                isinstance(v, geometry_views.TracedDeckView) else "solid"
            if look == "ghost":                      # what is drawn inside shows through
                return v.shot(cam, VIEW_ID, planes or [], hidden or [],
                              cancel=rtview.latest("geo", cam), look=look)
            return v.shot(cam, VIEW_ID, planes or [], hidden or [],
                          cancel=rtview.latest("geo", cam))
        except rtview.raytrace.Cancelled:
            raise PreventUpdate from None            # a newer camera is being traced
        except Exception as e:                       # noqa: BLE001 - shown in the corner
            return rtview.failed(VIEW_ID, cam, e)


# --------------------------------------------------------------------------- edits
# (dispatch, the app's single writer, listens to these for this tab and calls ``edit``)
EDIT_INPUTS = dict(geo=Input("geo-converted", "data"),
                   geo_body=Input("geo-body-add", "n_clicks"))
EDIT_STATE = dict(geo_body_kind=State("geo-body-kind", "value"),
                  geo_body_params=State("geo-body-params", "value"),
                  geo_body_mat=State("geo-body-mat", "value"),
                  geo_body_rho=State("geo-body-rho", "value"),
                  geo_body_name=State("geo-body-name", "value"))


def edit(trig, prop, text, v):
    """The deck with the converted CAD geometry, the mesh placed in it, or a body added
    (dispatch's outputs, by name); None when the edit isn't this tab's."""
    if trig == "geo-body-add":
        if not v.get("geo_body"):
            return None
        from ..geometry import bodies
        new, cid = bodies.add_body(text, v["geo_body_kind"], v["geo_body_params"],
                                   v["geo_body_mat"], v["geo_body_rho"], v["geo_body_name"])
        name = (v["geo_body_name"] or "").strip()
        return {"text": new, "message": f"Added cell {cid}"
                + (f" ({name})" if name else "") + f": {v['geo_body_kind']}"}
    geo = v["geo"]
    if trig != "geo-converted" or not geo:
        return None
    if geo.get("mesh"):
        res = jobs.STORE.get(geo["mesh"])
        if res is None:
            return {"message": "✕ The mesh is gone (the server restarted): mesh again"}
        where = geo.get("where") or "replace"
        new, facts = geometry_mesh.place_mesh(text, res, geo["stem"],
                                              where if where == "replace" else int(where),
                                              geo.get("particles") or "n")
        if facts["into"] is None:
            msg = (f"The mesh is the deck's geometry now (universe {facts['universe']}, "
                   f"fill cell {facts['fill']}), EMBED{facts['universe']} reads {geo['stem']}.inp")
        else:
            n = len(facts["carved"])
            msg = (f"Mesh put into {'the problem' if facts['into'] == 0 else 'universe ' + str(facts['into'])}"
                   f" (fill cell {facts['fill']}); the box was cut out of {n} cell{'s' if n != 1 else ''}"
                   + (" (the earlier placement of this mesh was taken out)" if facts.get("again") else ""))
        return {"text": new, "message": msg}
    new = geometry_cad.replace_geometry(text, geo["deck"])
    note = (" · check the tallies: they may name cells or surfaces of the old geometry"
            if deck.parse(text).get("tallies") else "")
    return {"text": new, "message": f"Geometry from {geo.get('source', 'CAD')} written to the deck{note}"}
