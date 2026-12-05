"""Views send only what changed (ui.drawn), and the per-edit helpers say "nothing" when
nothing changed (no callback chained, nothing re-rendered)."""
from dash import html, no_update

from mcnp_suite import deck
from mcnp_suite.ui import drawn


def test_changed_sends_only_what_differs():
    first = drawn.changed([[1, 2], "a", html.Div("x")], None)
    values, digests = first[:3], first[3]
    assert values == [[1, 2], "a", values[2]] and len(digests) == 3
    again = drawn.changed([[1, 2], "b", html.Div("x")], digests)
    assert again[0] is no_update and again[1] == "b" and again[2] is no_update
    assert again[3] != digests
    same = drawn.changed([[1, 2], "b", html.Div("x")], again[3])
    assert all(v is no_update for v in same)                  # the digests too
    forced = drawn.changed([[1, 2], "b", html.Div("x")], again[3], force=True)
    assert forced[0] == [1, 2] and forced[3] is no_update
    kept = drawn.changed([no_update, "c", html.Div("x")], again[3])
    assert kept[0] is no_update and kept[3][0] == again[3][0]  # a no_update keeps its digest


def test_strays_follow_a_tally_sequence():
    text = "t\n1 0 -1\n\n1 so 1\n\nF4:n 1\nE4 1 2\nnps 1\n"
    moved = text.replace("F4:n", "F14:n")
    new, what, left = deck.reassign_strays([4], moved)       # the tally numbers before
    assert what == ["E4 → E14"] and not left and "E14 1 2" in new


def test_study_cases_and_strays_say_nothing_when_nothing_changed():
    from mcnp_suite.tabs import parameterization, tallies
    assert parameterization.study_cases("t\n", None, []) == (no_update, no_update)
    text = "t\n1 0 -1\n\n1 so 1\n\nF4:n 1\nnps 1\n"
    assert tallies.stray_modifiers(text, {"seq": [4], "left": []}) == (no_update,) * 3
    assert tallies.stray_modifiers(text, {}) == (no_update, no_update,
                                                 {"seq": [4], "left": []})


def test_tally_tables_with_an_xsdir_key_are_kept(monkeypatch):
    """The xsdir key is a dict (the Materials tab's store): the tables' memo digests it."""
    from mcnp_suite.tabs import tallies, tally_assign
    monkeypatch.setattr(tallies, "_mt_checker", lambda model, key: None)
    monkeypatch.setattr(tally_assign, "_context",
                        lambda text, preview, xs: (deck.parse(text), None))
    text = "t\n1 0 -1\n\n1 so 1\n\nF4:n 1\nnps 1\n"
    key = {"path": "/x/xsdir", "mtime": 1}
    a = tallies._table(deck.parse(text), text, key)
    assert tallies._table(deck.parse(text), text, dict(key)) is a       # kept
    out = tally_assign._draw(tally_assign.ON_TALLIES, text, None, key, [[]] * 6,
                             [None] * 6, None, False)
    assert len(out) == 5 * 6 + 2 * 5 + 1


def test_view_wraps_a_callback():
    from dash._callback_context import context_value
    from dash._utils import AttributeDict
    outs = [{"id": "t", "property": "data"}, {"id": "v", "property": "value"},
            {"id": "t-drawn", "property": "data"}]
    f = drawn.view("value")(lambda a, b: (a, b))
    token = context_value.set(AttributeDict(outputs_list=outs))
    try:
        first = f([1], "x", None)
        assert first[:2] == [[1], "x"] and len(first[2]) == 2
        again = f([1], "x", first[2])
        assert again[0] is no_update and again[1] == "x"      # a value always goes
        assert again[2] is no_update
        assert drawn.view(lambda a: a)  # (bare: every output)
    finally:
        context_value.reset(token)
