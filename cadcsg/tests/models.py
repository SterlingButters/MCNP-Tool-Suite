"""Test models built with OpenCASCADE (all lengths in cm)."""
from __future__ import annotations

import math

from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
from OCP.BRepPrimAPI import (BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder,
                             BRepPrimAPI_MakeSphere, BRepPrimAPI_MakeTorus)
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp_Explorer

from OCP.BRep import BRep_Tool
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec


def box(x0, y0, z0, dx, dy, dz):
    return BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), dx, dy, dz).Shape()


def cyl(x, y, z, r, h, d=(0, 0, 1)):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(*d)), r, h).Shape()


def cone(x, y, z, r1, r2, h, d=(0, 0, 1)):
    return BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(*d)), r1, r2, h).Shape()


def sphere(x, y, z, r):
    return BRepPrimAPI_MakeSphere(gp_Pnt(x, y, z), r).Shape()


def torus(x, y, z, R, r, d=(0, 0, 1)):
    return BRepPrimAPI_MakeTorus(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(*d)), R, r).Shape()


def cut(a, *bs):
    for b in bs:
        a = BRepAlgoAPI_Cut(a, b).Shape()
    return a


def fuse(a, *bs):
    for b in bs:
        a = BRepAlgoAPI_Fuse(a, b).Shape()
    return a


def common(a, b):
    return BRepAlgoAPI_Common(a, b).Shape()


def moved(shape, dx=0.0, dy=0.0, dz=0.0, axis=None, angle_deg=0.0, centre=(0, 0, 0)):
    t = gp_Trsf()
    if axis is not None and angle_deg:
        t.SetRotation(gp_Ax1(gp_Pnt(*centre), gp_Dir(*axis)), math.radians(angle_deg))
    s = BRepBuilderAPI_Transform(shape, t, True).Shape()
    t2 = gp_Trsf()
    t2.SetTranslation(gp_Vec(dx, dy, dz))
    return BRepBuilderAPI_Transform(s, t2, True).Shape()


def fillet_edges(shape, r, pick):
    """Fillet the edges for which pick(midpoint) is True."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.TopExp import TopExp
    from cadcsg._ocp import IndexedMapOfShape, to_edge
    mk = BRepFilletAPI_MakeFillet(shape)
    m = IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, m)
    n = 0
    for i in range(1, m.Extent() + 1):
        ed = to_edge(m.FindKey(i))
        a = BRepAdaptor_Curve(ed)
        p = a.Value(0.5 * (a.FirstParameter() + a.LastParameter()))
        if pick((p.X(), p.Y(), p.Z())):
            mk.Add(r, ed)
            n += 1
    if n == 0:
        raise ValueError("no edge picked")
    return mk.Shape()


# ---------------------------------------------------------------------------
def basic():
    plate = cut(box(0, 0, 0, 10, 6, 2), cyl(3, 3, -1, 1, 4), cyl(7, 3, -1, 1.5, 4))
    L = fuse(box(12, 0, 0, 4, 1, 2), box(12, 0, 0, 1, 4, 2))
    pipe = cut(cyl(20, 3, 0, 2, 5), cyl(20, 3, -1, 1.5, 7))
    return [("plate", plate), ("L block", L), ("pipe", pipe),
            ("ball", sphere(5, 12, 1, 1.5)), ("frustum", cone(12, 10, 0, 2, 1, 3))]


def hard():
    out = []
    # convex fillet on one vertical edge of a box
    b = box(0, 0, 0, 4, 3, 2)
    out.append(("convex fillet", fillet_edges(b, 1.0, lambda p: abs(p[0] - 4) < 1e-6 and abs(p[1] - 3) < 1e-6)))
    # concave fillet in the inner corner of an L
    L = fuse(box(6, 0, 0, 4, 1, 2), box(6, 0, 0, 1, 4, 2))
    out.append(("concave fillet", fillet_edges(L, 0.5, lambda p: abs(p[0] - 7) < 1e-6 and abs(p[1] - 1) < 1e-6)))
    # countersunk hole
    cs = cut(box(12, 0, 0, 4, 4, 1.5), cyl(14, 2, -1, 0.4, 3), cone(14, 2, 0.9, 0.4, 1.0, 0.6))
    out.append(("countersunk plate", cs))
    # tilted bar with a tilted hole (needs TR frames)
    bar = cut(box(0, -0.5, -0.5, 5, 1, 1), cyl(2.5, 0, -1, 0.25, 2))
    out.append(("tilted bar", moved(bar, 0, 8, 1, axis=(0, 1, 1), angle_deg=33, centre=(2.5, 0, 0))))
    # O-ring and a grooved shaft
    out.append(("o-ring", torus(10, 8, 1, 1.5, 0.3)))
    shaft = cut(cyl(16, 8, 0, 1, 4), torus(16, 8, 2, 1.0, 0.3))
    out.append(("grooved shaft", shaft))
    # dome (sphere cut by a plane) and a bead (sphere with a hole)
    out.append(("dome", cut(sphere(2, 14, 0, 2), box(-1, 11, -3, 6, 6, 3))))
    out.append(("bead", cut(sphere(8, 14, 1, 1.2), cyl(8, 14, -1, 0.4, 4))))
    # rounded rim: cylinder with a fillet on its top circular edge (torus face)
    rim = fillet_edges(cyl(13, 14, 0, 1.5, 2), 0.4, lambda p: abs(p[2] - 2) < 1e-6)
    out.append(("rounded puck", rim))
    return out


def assembly():
    """Touching parts: a base plate, a block sitting on it, a bolt through both."""
    base = cut(box(0, 0, 0, 10, 10, 1), cyl(5, 5, -1, 0.5, 3))
    block = cut(box(3, 3, 1, 4, 4, 2), cyl(5, 5, 0, 0.5, 4))
    bolt = fuse(cyl(5, 5, -0.5, 0.5, 4.0), cyl(5, 5, 3.0, 0.9, 0.5))
    return [("base plate", base), ("block", block), ("bolt", bolt)]


def skew():
    """Tilted cones and cylinders: two-sheet cones with an apex plane, per-surface TR
    frames, and isolated primitives that become macrobodies."""
    out = []
    # an isolated tilted frustum (TRC in its own TR frame)
    out.append(("tilted frustum", moved(cone(0, 0, 0, 1.2, 0.6, 2.5), 2, 2, 1,
                                        axis=(1, 0, 0), angle_deg=30)))
    # an axis-aligned block with a tilted drilled hole (the hole gets its own TR)
    blk = box(6, 0, 0, 4, 4, 2)
    hole = moved(cyl(0, 0, -3, 0.5, 6), 8, 2, 1, axis=(1, 1, 0), angle_deg=25)
    out.append(("block with tilted hole", cut(blk, hole)))
    # an axis-aligned plate with a tilted countersink (two-sheet cone + apex plane in one TR)
    plate = box(12, 0, 0, 4, 4, 1.5)
    sink = moved(cone(0, 0, -0.9, 0.0001, 1.2, 1.2), 14, 2, 1.5, axis=(0, 1, 0), angle_deg=20)
    out.append(("tilted countersink", cut(plate, sink)))
    # an isolated skew rod (RCC with a skew axis, written without a TR)
    out.append(("skew rod", moved(cyl(0, 0, 0, 0.4, 3), 3, 8, 0.5, axis=(1, 1, 1), angle_deg=40)))
    # an isolated box turned about z (RPP in a TR frame)
    out.append(("turned box", moved(box(-1, -0.5, 0, 2, 1, 1), 10, 9, 0, axis=(0, 0, 1),
                                    angle_deg=17)))
    return out


def flange(tilt: float = 0.0):
    """A realistic part: weld-neck style flange (disk, raised hub, bore, six bolt
    holes, a fillet between disk and hub), optionally tilted by ``tilt`` degrees."""
    disk = cyl(0, 0, 0, 5.0, 1.2)
    hub = cyl(0, 0, 1.2, 2.6, 2.0)
    body = fuse(disk, hub)
    body = fillet_edges(body, 0.4, lambda p: abs(p[2] - 1.2) < 1e-6 and abs(math.hypot(p[0], p[1]) - 2.6) < 1e-6)
    body = cut(body, cyl(0, 0, -1, 1.6, 6))
    for k in range(6):
        a = math.radians(60 * k + 30)
        body = cut(body, cyl(3.8 * math.cos(a), 3.8 * math.sin(a), -1, 0.45, 4))
    if tilt:
        body = moved(body, axis=(1, 0, 0), angle_deg=tilt)
    return [("flange", body)]
