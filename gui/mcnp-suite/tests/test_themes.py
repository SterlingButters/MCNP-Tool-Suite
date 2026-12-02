"""Colour themes: roles, storage, CSS and the server-drawn parts."""
import pytest

from mcnp_suite.ui import themes as T


@pytest.fixture(autouse=True)
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("MCNP_SUITE_LIBRARY", str(tmp_path))


def test_builtins_complete_and_readable():
    for name, pal in T.BUILTIN.items():
        assert set(pal) == set(T.ROLE_KEYS), name
        assert not T.checks(pal), (name, T.checks(pal))
    assert T.is_dark(T.BUILTIN["Nebula"]) and not T.is_dark(T.BUILTIN["Light"])


def test_current_custom_and_delete():
    assert T.current_name() == "Light"
    T.set_current("Nebula")
    assert T.current()["primary"] == "#9855FF"
    pal = dict(T.BUILTIN["Nebula"], primary="#00ff00")
    assert T.save_custom("Mine", pal) == "Mine"
    T.set_current("Mine")
    assert T.current()["primary"] == "#00ff00"
    with pytest.raises(ValueError):
        T.save_custom("Light", pal)                      # built-ins are read-only
    with pytest.raises(ValueError, match="primary"):
        T.save_custom("Bad", dict(pal, primary="green"))
    T.delete_custom("Mine")
    assert T.current_name() == "Light" and "Mine" not in T.all_themes()


def test_css_and_derived():
    css = T.css(T.BUILTIN["Nebula"])
    assert "color-scheme: dark" in css and "--primary: #9855FF;" in css
    for v in ("--selected", "--Dash-Fill-Interactive-Strong", "--ink", "--line", "--legend-bg"):
        assert v + ":" in css
    assert "--on-primary: #ffffff" in css
    assert T.on("#FFC857") == "#14121a"                 # dark text on yellow
    assert T.contrast("#000000", "#ffffff") == pytest.approx(21.0)


def test_apply_reaches_plots_and_views():
    T.set_current("Nebula")
    T.apply()
    from mcnp_suite.ui import plots
    assert plots.PAPER == T.BUILTIN["Nebula"]["surface"] and plots.SERIES[0] == "#9855FF"
    try:
        from mcnpviz import scene
    except ImportError:
        return
    assert scene.THEME["paper"] == T.BUILTIN["Nebula"]["background2"]
    T.set_current("Light")
    T.apply()
    assert scene.THEME["paper"] == "#ffffff"
