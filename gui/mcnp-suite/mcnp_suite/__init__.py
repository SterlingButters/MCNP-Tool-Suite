"""MCNP suite: a Dash app for writing MCNP decks, running them and reading the results.

Importing the package puts the suite's sibling packages (mcnpviz, cadcsg, tetforge,
bateman, ordinates and the editors) on ``sys.path`` when they aren't installed
(``siblings``), so every module can import them plainly.
"""
from . import siblings

siblings.ensure_path()
