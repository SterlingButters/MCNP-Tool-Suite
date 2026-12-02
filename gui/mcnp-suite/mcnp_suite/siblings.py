"""Find the suite's sibling packages (mcnpcsg, cadcsg, tetforge, mcnpviz, bateman, ordinates
and the two editors).

Installed packages win (``pip install -e <folder>``).  Otherwise the folders next to the
GUI in the MCNP Tool Suite folder are put on ``sys.path``::

    MCNP Tool Suite/
        gui/mcnp-suite/mcnp_suite/     <- this package
        mcnpcsg/mcnpcsg/   cadcsg/cadcsg/   tetforge/tetforge/   mcnpviz/mcnpviz/
        DashCodeMirror6/dashcodemirror6/dashcodemirror6/   (the editor; needs its
                                                            `npm run build` output)
        DashEquationEditor/dashequationeditor/dashequationeditor/   (the equation editor)
"""
from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from typing import Dict, Optional

PACKAGES = ("mcnpcsg", "cadcsg", "tetforge", "mcnpviz", "dashcodemirror6", "bateman", "ordinates",
            "dashequationeditor")
# where each project folder sits under the suite root, and a file that must be there
_FOLDERS = {"dashcodemirror6": (os.path.join("DashCodeMirror6", "dashcodemirror6"),
                                "dashcodemirror6.min.js"),
            "dashequationeditor": (os.path.join("DashEquationEditor", "dashequationeditor"),
                                   "dashequationeditor.min.js")}


def _search_roots():
    here = os.path.dirname(os.path.abspath(__file__))
    d = here
    for _ in range(6):
        d = os.path.dirname(d)
        yield d


def ensure_path() -> None:
    """Put sibling package folders on sys.path when they are not importable already."""
    for name in PACKAGES:
        if importlib.util.find_spec(name) is not None:
            continue
        folder, needed = _FOLDERS.get(name, (name, "__init__.py"))
        for root in _search_roots():
            proj = os.path.join(root, folder)
            if os.path.isfile(os.path.join(proj, name, needed)):
                sys.path.insert(0, proj)
                break


def missing() -> Dict[str, Optional[str]]:
    """{feature: None if usable, else what to install} for the Geometry tab."""
    ensure_path()
    out: Dict[str, Optional[str]] = {}

    def check(feature, modules, hint):
        for m in modules:
            try:
                importlib.import_module(m)
            except Exception as e:                     # noqa: BLE001 - report, never crash
                out[feature] = f"{hint} ({type(e).__name__}: {e})"
                return
        out[feature] = None

    try:
        import OCP
        ocp = f"OCP {getattr(OCP, '__version__', '?')} is installed, but cadcsg did not load"
    except Exception:                                  # noqa: BLE001
        ocp = "CAD needs cadquery-ocp:  pip install cadquery-ocp"
    check("cad", ["OCP", "cadcsg"], ocp)
    check("mesh", ["numba", "tetforge"], "meshing needs tetforge and numba:  pip install numba")
    check("view", ["dash_vtk", "mcnpviz.scene", "mcnpviz.csgview"],
          "the 3-D view needs dash-vtk:  pip install dash-vtk")
    return out
