"""
OpenCASCADE (OCP) helpers: reading CAD with names, faces -> analytic surfaces,
splitting a box by surfaces, interior points, point classification, building
primitives and writing STEP.  Everything works in the caller's units; readers
scale to cm.
"""
from __future__ import annotations

import math
import os
from typing import Iterable, List, Optional, Sequence, Tuple

import numpy as np

from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import (BRepAlgoAPI_Splitter)
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,
                                BRepBuilderAPI_Transform)
from OCP.BRepClass import BRepClass_FaceClassifier
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRepTools import BRepTools
from OCP.Bnd import Bnd_Box
from OCP.Geom import (Geom_ConicalSurface, Geom_CylindricalSurface, Geom_SphericalSurface, Geom_ToroidalSurface)
from OCP.GeomAbs import (GeomAbs_BSplineSurface, GeomAbs_BezierSurface, GeomAbs_Cone,
                         GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus)
from OCP.GeomConvert import GeomConvert_SurfToAnaSurf
from OCP.GeomLProp import GeomLProp_SLProps
from OCP.GProp import GProp_GProps
from OCP.gp import gp_Ax3, gp_Dir, gp_Pln, gp_Pnt, gp_Pnt2d, gp_Trsf
from OCP.Message import Message
from OCP.TopAbs import (TopAbs_FACE, TopAbs_IN, TopAbs_OUT, TopAbs_REVERSED,
                        TopAbs_SOLID)
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS_Compound, TopoDS_Shape
from OCP.BRep import BRep_Builder

from ._ocp import LabelSequence, ListOfShape, to_face, to_solid
from .geom import Cone, Cylinder, Plane, Sphere, Surface, Tolerances, Torus

_SILENT = False


def silence() -> None:
    """Stop OpenCASCADE printing transfer statistics to stdout."""
    global _SILENT
    if _SILENT:
        return
    try:
        msgr = Message.DefaultMessenger_s()
        printers = msgr.Printers()
        for i in range(printers.Length(), 0, -1):
            msgr.RemovePrinter(printers.Value(i))
    except Exception:                                       # pragma: no cover
        pass
    _SILENT = True


# --------------------------------------------------------------------------
# shapes
# --------------------------------------------------------------------------
def explore(shape, kind) -> List:
    """The sub-shapes of a kind (faces, solids) of a shape."""
    out, e = [], TopExp_Explorer(shape, kind)
    cast = to_face if kind == TopAbs_FACE else to_solid
    while e.More():
        out.append(cast(e.Current()))
        e.Next()
    return out


def solids_of(shape) -> List:
    """A shape's solids."""
    return explore(shape, TopAbs_SOLID)


def faces_of(shape) -> List:
    """A shape's faces."""
    return explore(shape, TopAbs_FACE)


def bbox(shape, fast: bool = False) -> np.ndarray:
    """(xmin, xmax, ymin, ymax, zmin, zmax): tight (optimal) box, or with ``fast``
    a quick one that may be somewhat larger (fine for sampling)."""
    b = Bnd_Box()
    if fast:
        BRepBndLib.Add_s(shape, b, False)
    else:
        BRepBndLib.AddOptimal_s(shape, b, False, False)
    lo, hi = b.CornerMin(), b.CornerMax()        # (Get() returns a struct in OCCT 8)
    return np.array([lo.X(), hi.X(), lo.Y(), hi.Y(), lo.Z(), hi.Z()])


def volume(shape) -> float:
    """A shape's volume."""
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g)
    return float(g.Mass())


def centre(shape) -> np.ndarray:
    """A shape's centre of mass."""
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g)
    c = g.CentreOfMass()
    return np.array([c.X(), c.Y(), c.Z()])


def scaled(shape, factor: float):
    """A shape scaled by ``factor`` about the origin."""
    if factor == 1.0:
        return shape
    t = gp_Trsf()
    t.SetScale(gp_Pnt(0, 0, 0), factor)
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def make_box(bounds) -> TopoDS_Shape:
    """A box from (x0, x1, y0, y1, z0, z1)."""
    x0, x1, y0, y1, z0, z1 = [float(v) for v in bounds]
    return BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), x1 - x0, y1 - y0, z1 - z0).Shape()


def compound(shapes: Iterable) -> TopoDS_Compound:
    """Shapes as one compound."""
    c, b = TopoDS_Compound(), BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


# --------------------------------------------------------------------------
# reading CAD files
# --------------------------------------------------------------------------
def read_cad(path: str, scale: float = 0.1) -> List[Tuple[str, TopoDS_Shape]]:
    """Solids of a STEP (with names from the product structure) or BREP file.

    ``scale`` converts the file's length unit to cm (STEP is read in mm, so 0.1).
    Returns [(name, solid)], names made unique with #n suffixes.
    """
    silence()
    ext = os.path.splitext(path)[1].lower()
    out: List[Tuple[str, TopoDS_Shape]] = []
    if ext in (".brep", ".brp"):
        shape = TopoDS_Shape()
        if not BRepTools.Read_s(shape, path, BRep_Builder()):
            raise IOError(f"cannot read {path}")
        base = os.path.splitext(os.path.basename(path))[0]
        for i, s in enumerate(solids_of(shape), 1):
            out.append((f"{base} {i}", scaled(s, scale)))
        return out
    if ext not in (".step", ".stp"):
        raise ValueError(f"unsupported CAD format '{ext}' (use STEP or BREP)")
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from OCP.TopLoc import TopLoc_Location

    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    r = STEPCAFControl_Reader()
    r.SetNameMode(True)
    if r.ReadFile(path) != IFSelect_RetDone or not r.Transfer(doc):
        raise IOError(f"cannot read {path}")
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

    def name_of(label) -> str:
        attr = TDataStd_Name()
        if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
            return attr.Get().ToExtString().strip()
        return ""

    def walk(label, loc: TopLoc_Location, prefix: str):
        nm = name_of(label)
        if st.IsReference_s(label):
            ref = label.__class__()
            st.GetReferredShape_s(label, ref)
            loc = loc.Multiplied(st.GetLocation_s(label))
            walk(ref, loc, prefix if not nm else (prefix + "/" + nm if prefix else nm))
            return
        if st.IsAssembly_s(label):
            kids = LabelSequence()
            st.GetComponents_s(label, kids)
            p = prefix + "/" + nm if prefix and nm else (prefix or nm)
            for i in range(1, kids.Length() + 1):
                walk(kids.Value(i), loc, p)
            return
        shape = st.GetShape_s(label).Moved(loc)
        base = prefix if prefix else nm
        if nm and prefix and not prefix.endswith(nm):
            base = prefix + "/" + nm
        sols = solids_of(shape)
        for i, s in enumerate(sols, 1):
            out.append((base + (f" #{i}" if len(sols) > 1 else ""), scaled(s, scale)))

    labels = LabelSequence()
    st.GetFreeShapes(labels)
    for i in range(1, labels.Length() + 1):
        walk(labels.Value(i), TopLoc_Location(), "")
    seen = {}
    named = []
    for nm, s in out:
        nm = nm or "solid"
        seen[nm] = seen.get(nm, 0) + 1
        named.append((nm if seen[nm] == 1 else f"{nm} ({seen[nm]})", s))
    return named


def write_step(named: Sequence[Tuple[str, TopoDS_Shape]], path: str, scale: float = 10.0,
               colors: Optional[Sequence[Optional[Tuple[float, float, float]]]] = None) -> None:
    """Write shapes (in cm; ``scale`` 10 writes mm) with names and optional RGB colours."""
    silence()
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_ColorSurf, XCAFDoc_DocumentTool

    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    for i, (nm, s) in enumerate(named):
        lab = st.AddShape(scaled(s, scale), False)
        TDataStd_Name.Set_s(lab, TCollection_ExtendedString(nm))
        if colors and colors[i] is not None:
            r, g, b = colors[i]
            ct.SetColor(lab, Quantity_Color(r, g, b, Quantity_TOC_RGB), XCAFDoc_ColorSurf)
    w = STEPCAFControl_Writer()
    w.SetNameMode(True)
    w.SetColorMode(True)
    w.Transfer(doc)
    if w.Write(path) != IFSelect_RetDone:
        raise IOError(f"cannot write {path}")


# --------------------------------------------------------------------------
# faces -> analytic surfaces
# --------------------------------------------------------------------------
def _pnt(p) -> np.ndarray:
    return np.array([p.X(), p.Y(), p.Z()])


def _dir(d) -> np.ndarray:
    return np.array([d.X(), d.Y(), d.Z()])


class UnsupportedFace(ValueError):
    """A face whose surface isn't one MCNP has."""
    pass


def surface_of_face(face, tol: Tolerances) -> Surface:
    """The analytic surface a face lies on.  B-spline / Bezier faces that are
    really planes, cylinders, ... (within tolerance) are converted."""
    a = BRepAdaptor_Surface(face, True)
    t = a.GetType()
    if t in (GeomAbs_BSplineSurface, GeomAbs_BezierSurface):
        surf = BRep_Tool.Surface_s(face)
        conv = GeomConvert_SurfToAnaSurf(surf)
        ana = conv.ConvertToAnalytical(max(tol.dist, 1e-7))
        if ana is None:
            raise UnsupportedFace("free-form (B-spline) face that is not a plane, cylinder, "
                                  "cone, sphere or torus")
        a = BRepAdaptor_Surface(BRepBuilderAPI_MakeFace(ana, 1e-7).Face(), True)
        t = a.GetType()
    if t == GeomAbs_Plane:
        p = a.Plane()
        return Plane.make(_dir(p.Axis().Direction()), _pnt(p.Location()), tol)
    if t == GeomAbs_Cylinder:
        c = a.Cylinder()
        return Cylinder.make(_dir(c.Axis().Direction()), _pnt(c.Location()), c.Radius(), tol)
    if t == GeomAbs_Cone:
        c = a.Cone()
        apex = _pnt(c.Apex())
        ax = _dir(c.Axis().Direction())
        u = 0.5 * (a.FirstUParameter() + a.LastUParameter())
        v = 0.5 * (a.FirstVParameter() + a.LastVParameter())
        pf = _pnt(a.Value(u, v))
        toward = ax if (pf - apex) @ ax > 0 else -ax       # nappe the face is on
        return Cone.make(apex, toward, math.tan(abs(c.SemiAngle())), tol)
    if t == GeomAbs_Sphere:
        s = a.Sphere()
        return Sphere.make(_pnt(s.Location()), s.Radius(), tol)
    if t == GeomAbs_Torus:
        s = a.Torus()
        if s.MinorRadius() >= s.MajorRadius():
            raise UnsupportedFace("spindle / horn torus (minor radius >= major radius)")
        return Torus.make(_pnt(s.Location()), _dir(s.Axis().Direction()), s.MajorRadius(),
                          s.MinorRadius(), tol)
    names = {GeomAbs_BSplineSurface: "B-spline", GeomAbs_BezierSurface: "Bezier"}
    raise UnsupportedFace(f"{names.get(t, str(t).split('_')[-1])} face")


def face_area(face) -> float:
    """A face's area."""
    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, g)
    return float(g.Mass())


# --------------------------------------------------------------------------
# splitting tools
# --------------------------------------------------------------------------
def tool_face(s: Surface, bounds) -> TopoDS_Shape:
    """A face of surface ``s`` large enough to cut everything inside ``bounds``."""
    b = np.asarray(bounds, float)
    c = np.array([b[0] + b[1], b[2] + b[3], b[4] + b[5]]) / 2
    L = 1.5 * np.linalg.norm([b[1] - b[0], b[3] - b[2], b[5] - b[4]]) + 1.0
    if isinstance(s, Plane):
        p = c - (s.n @ c - s.d) * s.n
        return BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*p), gp_Dir(*s.n)), -L, L, -L, L).Face()
    if isinstance(s, Cylinder):
        p = s.p0 + ((c - s.p0) @ s.a) * s.a
        surf = Geom_CylindricalSurface(gp_Ax3(gp_Pnt(*p), gp_Dir(*s.a)), s.r)
        return BRepBuilderAPI_MakeFace(surf, 0.0, 2 * math.pi, -L, L, 1e-7).Face()
    if isinstance(s, Cone):
        # each nappe only as far as the box reaches: long cone faces that cross the
        # other tools far outside the box can make the splitter fail
        ang = math.atan(s.t)
        corners = np.array([[x, y, z] for x in b[0:2] for y in b[2:4] for z in b[4:6]])
        faces = []
        for d in ([s.a * s.sheet] if s.sheet else [s.a, -s.a]):
            reach = float(np.max((corners - s.v) @ d))
            if reach <= 0:
                continue
            reach += 0.05 * L
            surf = Geom_ConicalSurface(gp_Ax3(gp_Pnt(*s.v), gp_Dir(*d)), ang, 0.0)
            faces.append(BRepBuilderAPI_MakeFace(surf, 0.0, 2 * math.pi, 0.0,
                                                 reach / math.cos(ang), 1e-7).Face())
        if not faces:
            return None
        return faces[0] if len(faces) == 1 else compound(faces)
    if isinstance(s, Sphere):
        surf = Geom_SphericalSurface(gp_Ax3(gp_Pnt(*s.c), gp_Dir(0, 0, 1)), s.r)
        return BRepBuilderAPI_MakeFace(surf, 1e-7).Face()
    if isinstance(s, Torus):
        surf = Geom_ToroidalSurface(gp_Ax3(gp_Pnt(*s.c), gp_Dir(*s.a)), s.R, s.r)
        return BRepBuilderAPI_MakeFace(surf, 1e-7).Face()
    raise TypeError(type(s))


def split(shape, tools: Sequence[TopoDS_Shape], fuzzy: float = 0.0) -> List:
    """Solids of ``shape`` cut by tool faces.  All tools at once; if the result does
    not add up to the shape's volume (the splitter occasionally drops pieces or
    gives up silently), the tools are applied one at a time instead."""
    tools = [t for t in tools if t is not None]
    if not tools:
        return [shape]
    v0 = volume(shape)
    try:
        out = _split_once(shape, tools, fuzzy)
    except RuntimeError:
        out = []
    if out and abs(sum(volume(f) for f in out) - v0) <= 1e-6 * v0 and \
            (len(out) > 1 or len(tools) == 1):
        return out
    out = [shape]
    for t in tools:
        nxt = []
        for f in out:
            try:
                nxt += _split_once(f, [t], fuzzy) or [f]
            except RuntimeError:
                nxt.append(f)
        out = nxt
    return out


def _split_once(shape, tools: Sequence[TopoDS_Shape], fuzzy: float = 0.0) -> List:
    sp = BRepAlgoAPI_Splitter()
    args, tl = ListOfShape(), ListOfShape()
    args.Append(shape)
    for t in tools:
        tl.Append(t)
    sp.SetArguments(args)
    sp.SetTools(tl)
    if fuzzy:
        sp.SetFuzzyValue(fuzzy)
    sp.SetRunParallel(True)
    sp.Build()
    if not sp.IsDone():
        raise RuntimeError("OpenCASCADE could not split the shape")
    return solids_of(sp.Shape())


# --------------------------------------------------------------------------
# classification and interior points
# --------------------------------------------------------------------------
class Classifier:
    """Point-in-solid tests: 1 inside, 0 outside, -1 on the boundary."""

    def __init__(self, solid, tol: float = 1e-7):
        self.c = BRepClass3d_SolidClassifier(solid)
        self.tol = tol

    def state(self, p) -> int:
        self.c.Perform(gp_Pnt(float(p[0]), float(p[1]), float(p[2])), self.tol)
        s = self.c.State()
        return 1 if s == TopAbs_IN else (0 if s == TopAbs_OUT else -1)

    def states(self, P: np.ndarray) -> np.ndarray:
        return np.array([self.state(p) for p in P], np.int8)


def interior_point(solid, rng: Optional[np.random.Generator] = None) -> Optional[np.ndarray]:
    """A point strictly inside a solid (None if none was found)."""
    clf = Classifier(solid)
    c = centre(solid)
    if clf.state(c) == 1:
        return c
    bb = bbox(solid, fast=True)
    size = float(np.linalg.norm(bb[1::2] - bb[0::2]))
    for face in faces_of(solid):
        a = BRepAdaptor_Surface(face, True)
        u0, u1, v0, v1 = a.FirstUParameter(), a.LastUParameter(), a.FirstVParameter(), a.LastVParameter()
        fc = BRepClass_FaceClassifier()
        for fu, fv in ((0.5, 0.5), (0.25, 0.25), (0.75, 0.75), (0.25, 0.75), (0.75, 0.25),
                       (0.1, 0.5), (0.9, 0.5), (0.5, 0.1), (0.5, 0.9)):
            u, v = u0 + fu * (u1 - u0), v0 + fv * (v1 - v0)
            fc.Perform(face, gp_Pnt2d(u, v), 1e-9)
            if fc.State() != TopAbs_IN:
                continue
            props = GeomLProp_SLProps(BRep_Tool.Surface_s(face), u, v, 1, 1e-9)
            if not props.IsNormalDefined():
                continue
            n = _dir(props.Normal())
            if face.Orientation() == TopAbs_REVERSED:
                n = -n                                   # now the outward normal
            p = _pnt(props.Value())
            for eps in (1e-4, 1e-3, 1e-2, 3e-2):
                q = p - eps * size * n
                if clf.state(q) == 1:
                    return q
    rng = rng or np.random.default_rng(0)
    for _ in range(4000):
        q = bb[0::2] + rng.random(3) * (bb[1::2] - bb[0::2])
        if clf.state(q) == 1:
            return q
    return None


def sample_interior(solid, k: int, rng: np.random.Generator, tries: int = 60) -> np.ndarray:
    """Up to k points inside a solid: ``interior_point`` first, then random points
    in its bounding box that the classifier puts inside (rejection sampling)."""
    p = interior_point(solid, rng)
    if p is None:
        return np.empty((0, 3))
    out = [p]
    if k <= 1:
        return np.array(out)
    clf = Classifier(solid)
    bb = bbox(solid, fast=True)
    Q = bb[0::2] + rng.random((tries, 3)) * (bb[1::2] - bb[0::2])
    for q in Q:
        if clf.state(q) == 1:
            out.append(q)
            if len(out) >= k:
                break
    return np.array(out)


def face_samples(solid, per_face: int = 6, rel: Sequence[float] = (2e-4, 2e-3)) -> np.ndarray:
    """Points just inside and just outside every face of a solid: points on the face
    (inside its boundary) moved along the normal by ``rel`` times the solid's size.
    Small regions next to the faces (fillet corners, slivers between tangent
    faces) are then sampled even when a fragment of the arrangement hides them."""
    bb = bbox(solid, fast=True)
    size = float(np.linalg.norm(bb[1::2] - bb[0::2]))
    grid = [(0.5, 0.5), (0.2, 0.3), (0.8, 0.7), (0.3, 0.8), (0.7, 0.2), (0.1, 0.9),
            (0.9, 0.1), (0.5, 0.1), (0.5, 0.9), (0.1, 0.5), (0.9, 0.5)][:max(1, per_face)]
    out = []
    for face in faces_of(solid):
        a = BRepAdaptor_Surface(face, True)
        u0, u1, v0, v1 = a.FirstUParameter(), a.LastUParameter(), a.FirstVParameter(), a.LastVParameter()
        if not all(map(math.isfinite, (u0, u1, v0, v1))):
            continue
        fc = BRepClass_FaceClassifier()
        surf = BRep_Tool.Surface_s(face)
        for fu, fv in grid:
            u, v = u0 + fu * (u1 - u0), v0 + fv * (v1 - v0)
            fc.Perform(face, gp_Pnt2d(u, v), 1e-9)
            if fc.State() != TopAbs_IN:
                continue
            props = GeomLProp_SLProps(surf, u, v, 1, 1e-9)
            if not props.IsNormalDefined():
                continue
            n = _dir(props.Normal())
            if face.Orientation() == TopAbs_REVERSED:
                n = -n                                       # outward
            p = _pnt(props.Value())
            for e in rel:
                out.append(p - e * size * n)
                out.append(p + e * size * n)
    return np.array(out).reshape(-1, 3)


def tessellate(shape, sag: Optional[float] = None, angle_deg: float = 10.0):
    """Triangles of a shape's faces (OpenCASCADE's BRepMesh), oriented outward:
    (V (n, 3), F (m, 3)) in the shape's units.  ``sag`` is the largest distance between
    a triangle and the surface (default 0.1 % of the bounding-box diagonal), and no
    triangle spans more than ``angle_deg`` of a curved surface.  Vertices are not welded
    across faces."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopLoc import TopLoc_Location
    b = bbox(shape, fast=True)
    diag = float(np.linalg.norm(b[1::2] - b[0::2])) or 1.0
    sag = float(sag) if sag else 1e-3 * diag
    BRepMesh_IncrementalMesh(shape, sag, False, math.radians(angle_deg), True)
    Vs, Fs, base = [], [], 0
    for face in faces_of(shape):
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None or tri.NbTriangles() == 0:
            continue
        T = loc.Transformation()
        P = np.array([[q.X(), q.Y(), q.Z()] for q in
                      (tri.Node(i).Transformed(T) for i in range(1, tri.NbNodes() + 1))])
        F = np.array([tri.Triangle(i).Get() for i in range(1, tri.NbTriangles() + 1)],
                     np.int64) - 1
        if face.Orientation() == TopAbs_REVERSED:
            F = F[:, ::-1]
        Vs.append(P)
        Fs.append(F + base)
        base += P.shape[0]
    if not Vs:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    return weld(np.concatenate(Vs), np.concatenate(Fs), 1e-7 * diag)


def weld(V: np.ndarray, F: np.ndarray, tol: float):
    """Merge vertices closer than ``tol`` (faces share edge nodes exactly, but a periodic
    face's seam nodes differ by round-off) and drop triangles that collapse."""
    key = np.round(V / tol).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    # neighbours across a rounding boundary: snap them too
    U = V[first]
    try:
        from scipy.spatial import cKDTree
        pairs = cKDTree(U).query_pairs(tol, output_type="ndarray")
    except ImportError:                       # rounding alone (scipy is optional)
        pairs = np.zeros((0, 2), np.int64)
    if pairs.size:
        parent = np.arange(U.shape[0])
        for a, b in pairs:
            ra, rb = a, b
            while parent[ra] != ra:
                ra = parent[ra]
            while parent[rb] != rb:
                rb = parent[rb]
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
        for i in range(parent.size):
            r = i
            while parent[r] != r:
                r = parent[r]
            parent[i] = r
        keep, remap = np.unique(parent, return_inverse=True)
        U = U[keep]
        inv = remap[inv.ravel()]
    G = inv.ravel()[F]
    ok = (G[:, 0] != G[:, 1]) & (G[:, 1] != G[:, 2]) & (G[:, 0] != G[:, 2])
    return U, G[ok]
