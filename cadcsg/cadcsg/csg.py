"""
The CSG evaluator cadcsg checks conversions with: ``mcnpcsg`` (the MCNP deck parser and
point classifier, numpy only), shared with mcnpviz.
"""
from __future__ import annotations

import mcnpcsg as _csg
import numpy as np
from mcnpcsg import GAP, OVERLAP, MCNPModel  # noqa: F401  (cadcsg.csg.MCNPModel …)

backend = f"mcnpcsg {_csg.__version__}"


def cell_inside(model, cell_id: int, P: np.ndarray) -> np.ndarray:
    """Boolean: is each point of P (m x 3) inside the cell's own region?"""
    ev = _csg.PointEval(model, P[:, 0], P[:, 1], P[:, 2], "bool")
    return np.asarray(ev.cell_region(model.cells[cell_id])).ravel()


def classify(model, P: np.ndarray) -> np.ndarray:
    """Innermost cell id per point (GAP / OVERLAP sentinels), following fills."""
    return _csg.Classifier(model).run(P[:, 0], P[:, 1], P[:, 2])[0]
