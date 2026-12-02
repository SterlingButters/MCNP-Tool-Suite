"""The generated Python class (run `npm run build` first)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dashcodemirror6 import Dashcodemirror6  # noqa: E402


def test_props():
    ed = Dashcodemirror6(id="deck", value="title\n", language="mcnp", maxColumns=128)
    for p in ("value", "diagnostics", "cells", "surfaces", "materials", "tallies", "theme"):
        assert p in ed._prop_names
    assert ed.to_plotly_json()["type"] == "Dashcodemirror6"


def test_bundle_is_built():
    here = os.path.join(os.path.dirname(__file__), "..", "dashcodemirror6")
    assert os.path.getsize(os.path.join(here, "dashcodemirror6.min.js")) > 100_000


def test_usage_app_imports():
    import usage  # noqa: F401
