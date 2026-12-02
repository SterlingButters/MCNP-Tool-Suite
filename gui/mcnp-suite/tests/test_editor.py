"""The editor adapter: DashCodeMirror6 when its built package is found, a textarea
otherwise; either way an ``id`` + ``value`` component."""
from dash import dcc

from mcnp_suite import siblings
from mcnp_suite.ui import editor


def test_editor_contract():
    ed = editor.Editor("editor", "title\n1 0 -1\n\n1 so 1\n\nnps 1\n")
    assert ed.id == "editor" and ed.value.startswith("title")
    if editor.EDITOR == "codemirror":
        from dashcodemirror6 import Dashcodemirror6
        assert isinstance(ed, Dashcodemirror6)
        assert ed.language == "mcnp" and ed.maxColumns == 128
        assert "diagnostics" in ed._prop_names
    else:
        assert isinstance(ed, dcc.Textarea)


def test_siblings_know_the_editor_folder():
    assert "dashcodemirror6" in siblings.PACKAGES
