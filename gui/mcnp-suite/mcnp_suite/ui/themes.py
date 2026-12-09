"""Colour themes: one palette of named roles drives the whole suite.

    ROLES                        the roles, in the order the theme editor lists them
    BUILTIN                      "Light" (the original look) and "Nebula"
    current() / set_current()    the theme in use (kept in $MCNP_SUITE_LIBRARY/themes.json)
    save_custom(name, palette)   a theme of your own
    css(palette)                 the CSS variables the stylesheet is written against
    plotly_layout(...)           figure colours for the same palette

Everything on the page reads CSS variables (``--background``, ``--primary`` ...), so the
stylesheet never names a colour. Dash's own components (dropdowns, sliders, radio items)
read ``--Dash-*`` variables, which are derived here. Plotly figures and the 3-D views
are drawn on the server, so they take the palette when they are built (a theme change
reloads the page).

Derived tints (hover, selection, disabled) are mixed in CSS from the roles with
``color-mix()``, so a palette only has to name the roles.
"""
from __future__ import annotations

import json
import os
import re
from typing import Dict, Optional

ROLES = [
    ("background", "Background", "the page behind everything"),
    ("background2", "Secondary background", "the rail, the status bar, table headers"),
    ("surface", "Surface", "panels, cards, tables, inputs"),
    ("elevated", "Elevated surface", "menus, popovers, tooltips, the project drawer"),
    ("primary", "Primary", "buttons, selection, focus, the first data series"),
    ("secondary", "Secondary", "second accent: links, the second data series"),
    ("tertiary", "Tertiary", "third accent: highlights, the third data series"),
    ("text", "Main text", "body text"),
    ("text2", "Secondary text", "labels, values in tables"),
    ("muted", "Muted text", "hints, units, placeholders"),
    ("border", "Borders", "outlines and dividers"),
    ("success", "Success", "done, in the deck, converged"),
    ("warning", "Warning", "warnings"),
    ("error", "Error", "errors, missing tables"),
]
ROLE_KEYS = [r[0] for r in ROLES]

BUILTIN: Dict[str, Dict[str, str]] = {
    "Light": {
        "background": "#fbfbfa", "background2": "#f4f5f6", "surface": "#ffffff",
        "elevated": "#ffffff", "primary": "#2f5fd0", "secondary": "#0f7a8a",
        "tertiary": "#b6228f", "text": "#23262a", "text2": "#4b5157", "muted": "#8a9097",
        "border": "#e3e6e9", "success": "#1a7f37", "warning": "#9a6700", "error": "#b42318",
    },
    "Nebula": {
        "background": "#100B24", "background2": "#18102F", "surface": "#21143E",
        "elevated": "#302052", "primary": "#9855FF", "secondary": "#35DDEB",
        "tertiary": "#EF52B5", "text": "#F3EAFF", "text2": "#B8A8D9", "muted": "#82749F",
        "border": "#483367", "success": "#48E0A1", "warning": "#FFC857", "error": "#FF5470",
    },
}
DEFAULT = "Light"
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


# ============================================================================ storage
def _path() -> str:
    base = os.environ.get("MCNP_SUITE_LIBRARY") or os.path.join(
        os.path.expanduser("~"), ".mcnp-suite")
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "themes.json")


def _load() -> dict:
    try:
        with open(_path(), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _store(d: dict) -> None:
    tmp = _path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(d, fh, indent=1)
    os.replace(tmp, _path())


def all_themes() -> Dict[str, Dict[str, str]]:
    """Built-in themes, then your own (a name of your own can't hide a built-in)."""
    own = {k: v for k, v in (_load().get("custom") or {}).items() if k not in BUILTIN}
    return {**BUILTIN, **{k: complete(v) for k, v in own.items()}}


def current_name() -> str:
    """The name of the theme in use."""
    name = _load().get("current") or DEFAULT
    return name if name in all_themes() else DEFAULT


def current() -> Dict[str, str]:
    """The palette of the theme in use."""
    return all_themes()[current_name()]


def set_current(name: str) -> None:
    """Use theme ``name`` (from the next page load)."""
    if name not in all_themes():
        raise ValueError(f"no theme {name!r}")
    d = _load()
    d["current"] = name
    _store(d)


def save_custom(name: str, palette: Dict[str, str]) -> str:
    """Save a palette as your theme ``name``; returns the name."""
    name = (name or "").strip()
    if not name:
        raise ValueError("give the theme a name")
    if name in BUILTIN:
        raise ValueError(f"{name} is built in: save your version under another name")
    bad = [k for k in ROLE_KEYS if not HEX.match(str(palette.get(k, "")))]
    if bad:
        raise ValueError("not a #rrggbb colour: " + ", ".join(bad))
    d = _load()
    d.setdefault("custom", {})[name] = {k: palette[k] for k in ROLE_KEYS}
    _store(d)
    return name


def delete_custom(name: str) -> None:
    """Delete your theme ``name`` (the default is used if it was in use)."""
    d = _load()
    (d.get("custom") or {}).pop(name, None)
    if d.get("current") == name:
        d["current"] = DEFAULT
    _store(d)


def complete(palette: Dict[str, str]) -> Dict[str, str]:
    """Every role filled (missing ones from Light)."""
    return {k: palette.get(k) or BUILTIN[DEFAULT][k] for k in ROLE_KEYS}


# ============================================================================ colour maths
def _rgb(c: str):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def luminance(c: str) -> float:
    """WCAG relative luminance, 0 (black) .. 1 (white)."""
    def lin(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in _rgb(c))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    """The contrast ratio of two colours (WCAG: 1 to 21)."""
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def is_dark(palette: Dict[str, str]) -> bool:
    """Whether a palette is a dark one."""
    return luminance(palette["background"]) < 0.2


def mix(a: str, b: str, t: float) -> str:
    """a mixed with b, t of b (0 .. 1)."""
    ra, rb = _rgb(a), _rgb(b)
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ra, rb))


def rgba(c: str, alpha: float) -> str:
    """A colour with transparency, as CSS rgba()."""
    r, g, b = _rgb(c)
    return f"rgba({r}, {g}, {b}, {alpha:g})"


def on(c: str) -> str:
    """Text colour that reads on a fill of colour c: white where it reaches 4:1 (the
    usual look of a coloured button), else near-black."""
    return "#ffffff" if contrast(c, "#ffffff") >= 4.0 or \
        contrast(c, "#ffffff") >= contrast(c, "#14121a") else "#14121a"


def checks(palette: Dict[str, str]) -> list:
    """Readability warnings (WCAG contrast) for a palette."""
    p = complete(palette)
    out = []
    for fg, bg, need in (("text", "surface", 7.0), ("text2", "surface", 4.5),
                         ("muted", "surface", 3.0), ("text", "background", 7.0),
                         ("primary", "surface", 3.0), ("error", "surface", 3.0),
                         ("warning", "surface", 3.0), ("success", "surface", 3.0)):
        c = contrast(p[fg], p[bg])
        if c < need:
            out.append(f"{dict((k, l) for k, l, _ in ROLES)[fg]} on "
                       f"{dict((k, l) for k, l, _ in ROLES)[bg].lower()}: contrast "
                       f"{c:.1f} (aim for {need:g})")
    return out


# ============================================================================ CSS
def css(palette: Optional[Dict[str, str]] = None) -> str:
    """The theme's CSS: the roles as variables, and everything else derived from them in
    CSS (``color-mix``), so changing a role on the page (the theme editor's preview)
    changes every tint that depends on it."""
    p = complete(palette or current())
    dark = is_dark(p)
    roles = "\n".join(f"  --{k}: {p[k]};" for k in ROLE_KEYS)
    return f""":root {{
  color-scheme: {"dark" if dark else "light"};
{roles}
  --on-primary: {on(p["primary"])};
  --shadow: {"rgba(0, 0, 0, 0.5)" if dark else "rgba(20, 30, 50, 0.14)"};
}}
{DERIVED}"""


DERIVED = """:root {
  /* tints, all from the roles */
  --hover-border: color-mix(in srgb, var(--border), var(--text) 25%);
  --disabled: color-mix(in srgb, var(--muted), var(--surface) 45%);
  --selected: color-mix(in srgb, var(--surface), var(--primary) 11%);
  --active: color-mix(in srgb, var(--surface), var(--primary) 20%);
  --active-border: color-mix(in srgb, var(--surface), var(--primary) 60%);
  --tinted: color-mix(in srgb, var(--surface), var(--text) 6%);
  --stripe: color-mix(in srgb, var(--text) 4%, transparent);   /* tables' every other row */
  --code-bg: var(--background2);
  --primary-disabled: color-mix(in srgb, var(--primary), var(--surface) 60%);
  --editor-bg: var(--surface);
  --editor-gutter: var(--surface);
  --editor-line: color-mix(in srgb, var(--surface), var(--primary) 9%);
  --editor-sel: color-mix(in srgb, var(--surface), var(--primary) 30%);
  --plot-grid: color-mix(in srgb, var(--surface), var(--text) 8%);
  --plot-axis: color-mix(in srgb, var(--surface), var(--text) 22%);
  --legend-bg: color-mix(in srgb, var(--elevated) 85%, transparent);
  /* the names the stylesheet already used */
  --ink: var(--text);
  --line: var(--border);
  --divider: color-mix(in srgb, var(--border), var(--text) 20%);
  --bg: var(--background);
  --accent: var(--primary);
  --accent-ink: var(--on-primary);
  --muted-text: var(--muted);   /* DataTable shadows --muted inside its tables */
  /* Dash 4 components: dropdowns, sliders, radio items, inputs */
  --Dash-Fill-Interactive-Strong: var(--primary);
  --Dash-Fill-Interactive-Weak: color-mix(in srgb, var(--primary) 8%, transparent);
  --Dash-Fill-Inverse-Strong: var(--elevated);
  --Dash-Fill-Primary-Hover: color-mix(in srgb, var(--primary) 10%, transparent);
  --Dash-Fill-Primary-Active: color-mix(in srgb, var(--primary) 18%, transparent);
  --Dash-Fill-Disabled: color-mix(in srgb, var(--muted) 18%, transparent);
  --Dash-Stroke-Strong: color-mix(in srgb, var(--border), var(--text) 25%);
  --Dash-Stroke-Weak: var(--border);
  --Dash-Text-Strong: var(--text);
  --Dash-Text-Primary: var(--text);
  --Dash-Text-Weak: var(--text2);
  --Dash-Text-Disabled: var(--muted);
  --Dash-Shading-Strong: color-mix(in srgb, var(--background) 60%, transparent);
  --Dash-Shading-Weak: color-mix(in srgb, var(--background) 35%, transparent);
  --Dash-Tooltip-Background-Color: var(--elevated);
  --Dash-Tooltip-Border-Color: var(--border);
}
"""


# ============================================================================ figures
def series(palette: Optional[Dict[str, str]] = None) -> list:
    """Data colours: the three accents first, then the status colours, then fixed hues."""
    p = complete(palette or current())
    return [p["primary"], p["secondary"], p["tertiary"], p["success"], p["warning"],
            p["error"], "#6250d6" if not is_dark(p) else "#a3a0ff",
            "#008300" if not is_dark(p) else "#9be37a"]


def particle_colors(palette: Optional[Dict[str, str]] = None) -> dict:
    """A data colour per particle (photons, neutrons, electrons, positrons, alphas)."""
    sr = series(palette)
    return {"p": sr[0], "n": sr[2], "e": sr[3], "f": sr[1], "a": sr[4]}


def plot_colors(palette: Optional[Dict[str, str]] = None) -> dict:
    """Paper, plot, font, grid and axis colours for Plotly figures."""
    p = complete(palette or current())
    return {"paper": p["surface"], "plot": p["surface"], "ink": p["text"],
            "font": p["text2"], "muted": p["muted"],
            "grid": mix(p["surface"], p["text"], 0.08 if is_dark(p) else 0.06),
            "axis": mix(p["surface"], p["text"], 0.22 if is_dark(p) else 0.16),
            "hover": p["elevated"], "border": p["border"]}


def scene_theme(palette: Optional[Dict[str, str]] = None) -> dict:
    """mcnpviz's 3-D view keys (background, panes, text, legend) for the palette."""
    p = complete(palette or current())
    dark = is_dark(p)
    return {"paper": p["background2"] if dark else "#ffffff",
            "pane": p["surface"] if dark else "#E5ECF6",
            "font": p["text2"] if dark else "#2a3f5f",
            "edges": mix(p["text"], p["background"], 0.35) if dark else "#33415c",
            "legend_bg": rgba(p["elevated"], 0.85) if dark else "rgba(255,255,255,0.8)"}


def apply() -> None:
    """Hand the current theme to the parts drawn on the server: the 3-D views'
    module-level theme (read when a view is built) and Plotly's default template."""
    pal = current()
    from . import plots
    plots.use_theme(pal)
    try:
        from mcnpviz import scene
        scene.THEME.update(scene_theme(pal))
    except Exception:                                   # noqa: BLE001 - no 3-D views
        pass
    try:
        import plotly.graph_objects as go
        import plotly.io as pio
        c = plot_colors(pal)
        t = go.layout.Template(pio.templates["plotly_white"])
        t.layout.update(paper_bgcolor=c["paper"], plot_bgcolor=c["plot"],
                        font=dict(color=c["font"]), colorway=series(pal),
                        xaxis=dict(gridcolor=c["grid"], linecolor=c["axis"],
                                   zerolinecolor=c["axis"]),
                        yaxis=dict(gridcolor=c["grid"], linecolor=c["axis"],
                                   zerolinecolor=c["axis"]),
                        hoverlabel=dict(bgcolor=c["hover"], bordercolor=c["border"],
                                        font=dict(color=pal["text"])),
                        legend=dict(bgcolor="rgba(0,0,0,0)"))
        pio.templates["suite"] = t
        pio.templates.default = "suite"
    except Exception:                                   # noqa: BLE001
        pass


def figure_colors() -> dict:
    """Layout keys that put a figure on the current theme (for figures built in place)."""
    c = plot_colors()
    ax = dict(gridcolor=c["grid"], linecolor=c["axis"], zerolinecolor=c["axis"])
    return {"paper_bgcolor": c["paper"], "plot_bgcolor": c["plot"],
            "font": {"color": c["font"]}, "_axis": ax}
