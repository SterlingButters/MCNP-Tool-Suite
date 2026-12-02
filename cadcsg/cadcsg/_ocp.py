"""OCP names that moved between releases.

OCP 7.x (OpenCASCADE 7.x) binds the collection typedefs under their OCCT names
(``OCP.TopTools.TopTools_ListOfShape`` ...).  OCP 8.0 (OpenCASCADE 8.0) dropped those
typedefs and binds the templates themselves in ``OCP.collections``
(``List_TopoDS_Shape``, ``IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher``,
``Sequence_TDF_Label``).  OCCT 8 also made ``TopoDS`` a namespace, so its casts are
plain functions (``TopoDS.Face``) instead of static methods (``TopoDS.Face_s``); other
classes keep the ``_s`` suffix.  Import these from here so cadcsg runs on both.
"""
from OCP.TopoDS import TopoDS as _TopoDS

try:                                                            # OCP >= 8
    from OCP.collections import (IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as
                                 IndexedMapOfShape, List_TopoDS_Shape as ListOfShape,
                                 Sequence_TDF_Label as LabelSequence)
except ImportError:                                             # OCP 7.x
    from OCP.TDF import TDF_LabelSequence as LabelSequence
    from OCP.TopTools import (TopTools_IndexedMapOfShape as IndexedMapOfShape,
                              TopTools_ListOfShape as ListOfShape)

try:
    from OCP import __version__ as OCP_VERSION
except ImportError:                                             # pragma: no cover
    OCP_VERSION = "unknown"



def _cast(name):
    return getattr(_TopoDS, name + "_s", None) or getattr(_TopoDS, name)


to_face, to_edge, to_solid = _cast("Face"), _cast("Edge"), _cast("Solid")

__all__ = ["IndexedMapOfShape", "ListOfShape", "LabelSequence", "OCP_VERSION",
           "to_face", "to_edge", "to_solid"]
