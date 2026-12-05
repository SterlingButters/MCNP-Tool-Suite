"""The workspace shell: rail order, fold-on-reclick, Modifiers / Responses, plotter views,
and the confirmation before a loaded geometry replaces the deck's."""
import pytest

dash = pytest.importorskip("dash")

from mcnp_suite import app as A  # noqa: E402
from mcnp_suite.tabs import geometry as G  # noqa: E402
from mcnp_suite.tabs import modifiers as M  # noqa: E402


def test_rail_order():
    assert A.PANELS[:11] == ["Geometry", "Materials", "Data", "Sources", "Bateman", "Tallies",
                             "Modifiers", "Responses", "Physics", "Deterministic", "VR"]
    assert A.PANELS[-4:] == ["Reports", "Run", "Outputs", "Manual"]


def test_responses_share_the_library_panel():
    # the rail / fold itself runs in the browser (clientside): tests/gui/test_layout.py
    assert A.PANEL_IDS.count("Modifiers") == 1 and "Responses" not in A.PANEL_IDS
    assert M.modifiers_or_responses("Responses", "binning")[1] == "response"
    assert M.modifiers_or_responses("Modifiers", "response")[1] == "binning"


def test_stage_views():
    # (model, results, weight windows, the manual's PDF, the history, the Data tab's views;
    # then the model's toolbar)
    show = lambda v: [s["display"] for s in A.switch_stage(v)]        # noqa: E731
    assert show("ww") == ["none", "none", "flex", "none", "none", "none", "none"]
    assert show("model") == ["flex", "none", "none", "none", "none", "none", "flex"]
    assert show("manual") == ["none", "none", "none", "flex", "none", "none", "none"]
    assert show("history") == ["none", "none", "none", "none", "flex", "none", "none"]
    assert show("data") == ["none", "none", "none", "none", "none", "flex", "none"]


def test_geometry_confirmation_text():
    assert G.is_deck_file("core.i") and G.is_deck_file("x.txt") and not G.is_deck_file("p.STEP")
    assert G.geometry_size(A.STARTER) == (3, 2)
    msg = G.confirm_message(A.STARTER, "shell.i", 3, 2)
    assert msg.startswith("You are about to replace your current geometry (3 cells, 2 surfaces)")
    assert G.confirm_message("", "part.step").startswith("Write the parts of part.step")


def _dash_cycles(callbacks):
    """Dependency cycles as Dash's renderer finds them (``computeGraphs``): an output that
    is also an input of the same callback is its own ``__output`` node, which feeds every
    *other* callback reading it; an allow_duplicate output (``prop@hash``) is a node of its
    own. ``callbacks``: (input names, output names) pairs."""
    graph, named = {}, []
    for ins, outs in callbacks:
        names = [o + "__output" if o in ins else o for o in outs]
        named.append((ins, outs, names))
        for i in ins:
            graph.setdefault(i, set()).update(names)
    for k, (_, outs, names) in enumerate(named):
        for o, n in zip(outs, names):
            if n.endswith("__output"):
                for j, (ins2, _, names2) in enumerate(named):
                    if j != k and o in ins2:
                        graph.setdefault(n, set()).update(names2)
    color, stack, cycles = {}, [], []

    def visit(u):
        color[u] = 1
        stack.append(u)
        for v in graph.get(u, ()):
            if color.get(v) == 1:
                cycles.append(stack[stack.index(v):] + [v])
            elif not color.get(v):
                visit(v)
        stack.pop()
        color[u] = 2
    for n in list(graph):
        if not color.get(n):
            visit(n)
    return cycles


def test_no_callback_cycles():
    """The browser refuses a callback graph with a cycle ("Circular Dependencies"); e.g. a
    tab drawn on ``view-<tab>`` must not write anything ``deck-model`` is built from."""
    import json

    from dash._callback import GLOBAL_CALLBACK_MAP

    def name(i, prop):
        return f"{json.dumps(dict(sorted(i.items()))) if isinstance(i, dict) else i}.{prop}"

    def outputs(key):
        for o in (key[2:-2].split("...") if key.startswith("..") else [key]):
            i, _, prop = o.rpartition(".")
            yield name(json.loads(i) if i.startswith("{") else i, prop)

    callbacks = [([name(x["id"], x["property"]) for x in cb["inputs"]], list(outputs(key)))
                 for key, cb in {**GLOBAL_CALLBACK_MAP, **A.app.callback_map}.items()]
    assert len(callbacks) > 250
    assert _dash_cycles(callbacks) == []
    # the rule itself: a loop through another callback is a cycle, one through itself isn't
    assert _dash_cycles([(["a.x"], ["b.y"]), (["b.y"], ["a.x"])])
    assert not _dash_cycles([(["a.x"], ["a.x", "b.y"])])


def test_dropdowns_start_with_their_value_among_the_options():
    """Dash 4 clears a dropdown's value that its options don't hold, so one whose options
    come from a callback (which no longer runs at page load) must list its starting
    value."""
    import json
    layout = json.loads(A.app.server.test_client().get("/_dash-layout").data)
    bad = []

    def walk(n):
        if isinstance(n, dict) and "type" in n:
            p = n["props"]
            if n["type"] == "Dropdown" and p.get("value") not in (None, [], ""):
                have = [o["value"] if isinstance(o, dict) else o for o in p.get("options") or []]
                v = p["value"]
                if any(x not in have for x in (v if isinstance(v, list) else [v])):
                    bad.append(p.get("id"))
            ch = p.get("children")
            for x in (ch if isinstance(ch, list) else [ch]):
                walk(x)
    walk(layout)
    assert not bad, bad
