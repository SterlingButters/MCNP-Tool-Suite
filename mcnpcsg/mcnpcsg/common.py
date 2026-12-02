"""Constants and errors shared by the parser and the evaluator."""
from __future__ import annotations

OVERLAP = -1   # sentinel "cell id" for points covered by more than one cell
GAP = -2       # sentinel "cell id" for points covered by no cell


class MCNPParseError(ValueError):
    """The input cannot be parsed (structurally broken deck or card)."""


class Unsupported(Exception):
    """A cell or surface uses something this tool does not implement."""
