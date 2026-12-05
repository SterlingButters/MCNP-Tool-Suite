"""The tabs, one module per tab, in the rail's order (a tab's sections: ``<tab>_<section>.py``).

Each tab module has ``TAB`` (its panel is ``panel-<TAB>``) and ``panel()``; its callbacks
are Dash's global ones, registered when it is imported. The tabs that change the deck
through the app's single writer (``app.dispatch``) also have ``EDIT_INPUTS`` /
``EDIT_STATE`` (what dispatch listens to and reads for them) and ``edit()``; the others
send their edits as text through the ``card-edit`` store, which dispatch writes.
"""
from . import (bateman, data, deterministic, geometry, history, manual, materials, modifiers, outputs,
               parameterization, physics, reports, run, source, tallies, tally_assign,
               variance_reduction)

# (tab, its label, its module) top to bottom; Responses is the Modifiers panel showing the
# response library
RAIL = [
    ("Geometry", "Geometry", geometry),
    ("Materials", "Materials", materials),
    ("Data", "Data", data),
    ("Sources", "Source", source),
    ("Bateman", "Bateman", bateman),
    ("Tallies", "Tallies", tallies),
    ("Modifiers", "Modifiers", modifiers),
    ("Responses", "Responses", modifiers),
    ("Physics", "Physics", physics),
    ("Deterministic", "Deterministic Solve", deterministic),
    ("VR", "Variance Reduction", variance_reduction),
    ("Parameterization", "Parameterization", parameterization),
    ("Reports", "Reports", reports),
    ("Run", "Run", run),
    ("Outputs", "Outputs", outputs),
    ("Manual", "MCNP Manual", manual),
]
# the tabs whose edits come through dispatch's own inputs
WRITERS = (geometry, materials, tallies, tally_assign, parameterization)
# not a tab: the open deck's history, drawn in the plotter (its switch: the project browser);
# imported for its callbacks
STAGES = (history,)
