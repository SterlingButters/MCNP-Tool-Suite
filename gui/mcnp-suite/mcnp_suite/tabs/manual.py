"""The Manual tab: the MCNP manual inside the app. The panel is the manual's table of
contents (its PDF bookmarks, foldable, with a filter); the plotter's area shows the PDF,
drawn by pdf.js (assets/manual.js, static/pdfjs), scrolled to the picked section.

The PDF is not shipped (it is LANL's): the app serves the first of $MCNP_MANUAL, a
``*MCNP*Manual*.pdf`` in the settings folder or the suite folder (the folder holding
``gui/``) at ``/_suite/manual.pdf``. The bookmarks are read from ``manual_outline.json``
(written from the 6.3 manual), or from the PDF itself when pypdf is installed and the PDF
is another edition.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

from html import escape

from dash import Input, Output, callback, dcc, html

from ..ui.widgets import HIDE, section

TAB = "Manual"
HERE = Path(__file__).resolve().parent.parent
SHIPPED = HERE / "manual_outline.json"
URL = "/_suite/manual.pdf"


def pdf_path():
    """Where the manual is (None: not found)."""
    env = os.environ.get("MCNP_MANUAL")
    if env and Path(env).is_file():
        return Path(env)
    for d in (Path.home() / ".mcnp-suite", HERE.parents[2], HERE.parents[1], Path.cwd()):
        try:
            hits = sorted(p for p in d.glob("*.pdf") if "mcnp" in p.name.lower()
                          and "manual" in p.name.lower())
        except OSError:
            continue
        if hits:
            return hits[0]
    return None


@lru_cache(maxsize=4)
def _outline_from_pdf(path: str, mtime: float):
    import pypdf                                               # optional
    r = pypdf.PdfReader(path)

    def walk(o):
        out, last = [], None
        for x in o:
            if isinstance(x, list):
                if last is not None:
                    last["children"] = walk(x)
            else:
                last = {"title": x.title.strip(), "page": r.get_destination_page_number(x) + 1}
                out.append(last)
        return out
    return {"manual": Path(path).stem, "pages": len(r.pages), "outline": walk(r.outline)}


def outline():
    """{"manual", "pages", "outline": [{title, page, children?}]}."""
    shipped = json.loads(SHIPPED.read_text())
    p = pdf_path()
    if p is not None and "23119" not in p.name:              # another edition: its own marks
        try:
            return _outline_from_pdf(str(p), p.stat().st_mtime)
        except Exception:                                     # no pypdf / no bookmarks
            pass
    return shipped


def flat(nodes=None, depth=0):
    """(depth, title, page) of every bookmark, in order."""
    for n in outline()["outline"] if nodes is None else nodes:
        yield depth, n["title"], n["page"]
        yield from flat(n.get("children", []), depth + 1)


def _link(title: str, page: int) -> str:
    t = escape(title)
    return f'<a class="man-link" data-page="{page}" title="{t} — page {page}">{t}</a>'


def _tree(nodes, depth=0) -> str:
    """The contents as HTML (one Markdown component, not a thousand Dash ones: the page
    loads faster); a click on an entry is handled in the browser (assets/manual.js)."""
    out = []
    for n in nodes:
        link = _link(n["title"], n["page"])
        kids = n.get("children")
        if kids:
            opened = " open" if depth == 0 and n["title"].startswith(("I ", "II ")) else ""
            out.append(f'<details{opened}><summary title="Click the arrow to fold, the title '
                       f'to open">{link}</summary><div class="man-kids">'
                       f'{_tree(kids, depth + 1)}</div></details>')
        else:
            out.append(f'<div class="man-leaf">{link}</div>')
    return "".join(out)


def _html(id, text, className):
    return dcc.Markdown(text, id=id, className=className, dangerously_allow_html=True)


def panel():
    o = outline()
    return html.Div([
        section(
            "Contents",
            dcc.Input(id="man-filter", type="search", debounce=True,
                      placeholder="Find a section (e.g. KCODE, 5.9, weight window)",
                      className="man-filter"),
            _html("man-hits", "", "man-hits"),
            _html("man-tree", _tree(o["outline"]), "man-tree"),
            id="man-section",
            aside=html.Span(f"{o['pages']} pages", className="muted"),
        ),
        html.Div("" if pdf_path() else
                 "The manual's PDF was not found. Put it in the suite folder (a name with "
                 "“MCNP” and “Manual”), or set MCNP_MANUAL to its path.",
                 id="man-missing", className="hint warn"),
    ], id=f"panel-{TAB}", className="panel", style=HIDE, **{"data-url": URL if pdf_path() else ""})


def stage():
    """The PDF in the plotter's area, drawn by pdf.js (assets/manual.js). It is loaded the
    first time the tab opens, not with the page."""
    tool = html.Div([
        html.Span("Page", className="muted"),
        dcc.Input(id="man-page", type="text", value="1", debounce=True,
                  className="man-num", autoComplete="off"),
        html.Span(id="man-total", className="muted"),
        html.Span(className="grow"),
        html.Button("−", **{"data-man": "out"}, title="Zoom out (Ctrl/⌘ −)",
                    className="man-btn"),
        dcc.Input(id="man-zoom", type="text", value="100 %", debounce=True,
                  className="man-num wide", autoComplete="off"),
        html.Button("+", **{"data-man": "in"}, title="Zoom in (Ctrl/⌘ +, or pinch)",
                    className="man-btn"),
        html.Button("Fit page", **{"data-man": "page"}, title="One whole page (Ctrl/⌘ 0)"),
        html.Button("Fit width", **{"data-man": "width"}, title="The page's width"),
        html.Span(id="man-status", className="muted"),
    ], className="row man-tools")
    return html.Div([tool, html.Div(id="man-view", className="man-view")],
                    id="stage-manual", className="stage-view", style=HIDE)


@callback(Output("man-hits", "children"), Input("man-filter", "value"), prevent_initial_call=True)
def find(q):
    """Bookmarks whose title has every word typed (a flat list over the tree)."""
    words = (q or "").lower().split()
    if not words:
        return ""
    hits = [(d, t, p) for d, t, p in flat() if all(w in t.lower() for w in words)][:60]
    if not hits:
        return '<div class="hint">No section title matches.</div>'
    return "".join(f'<div class="man-leaf">{_link(t, p)}</div>' for _d, t, p in hits)
