"""The building blocks every tab draws with, so the tabs look and behave alike.

section   a titled block of a tab (an optional control on the right of its title)
table     a DataTable in the suite's look: rows this tall at most, then it scrolls
field     a label above its control (the forms)
row       label | control | hint, one option per line (settings)
num       a number box: any real number, sent on Enter or when the box is left
text_input   a one-line box for deck text, paths and expressions (monospace)
segmented    one choice of a few, as joined buttons
card_preview deck lines as they are (or will be) written

and the styles they share (``HIDE`` / ``SHOW``, the table look, the graph toolbar).
"""
from __future__ import annotations

import base64

from dash import dash_table, dcc, html

HIDE, SHOW = {"display": "none"}, {"display": "block"}
GLYPH = {"error": "✕", "warn": "⚠", "info": "·"}      # a check's finding, by its level
MISSING = "var(--error)"         # table text: an error / a warning
WARN = "var(--warning)"
GRAPH_CONFIG = {"displaylogo": False, "modeBarButtonsToRemove": ["lasso2d", "select2d"]}

TABLE_HEIGHT = "320px"           # every table: this tall at most, then it scrolls
STRIPE = "linear-gradient(var(--stripe), var(--stripe))"
TABLE_STYLE = dict(
    style_as_list_view=True,
    style_table={"maxHeight": TABLE_HEIGHT, "overflowY": "auto", "overflowX": "auto",
                 "width": "100%"},
    style_header={"fontWeight": 500, "color": "var(--text2)", "background": "var(--background2)",
                  "borderBottom": "1px solid var(--border)", "textTransform": "uppercase",
                  "fontSize": "10.5px", "letterSpacing": "0.04em", "padding": "5px 8px"},
    style_cell={"fontFamily": "Inter, system-ui, sans-serif", "fontSize": "12.5px",
                "padding": "5.5px 8px 2.5px", "textAlign": "left", "border": "none",
                "borderBottom": "1px solid var(--tinted)", "backgroundColor": "transparent",
                "color": "var(--text)",
                "whiteSpace": "nowrap", "minWidth": "40px", "maxWidth": "240px",
                "overflow": "hidden", "textOverflow": "ellipsis"},
    # every other row faintly tinted, for reading across: an image over the cell's own
    # colour (a row's or a sticky column's), which the states replace
    style_data_conditional=[{"if": {"row_index": "odd"}, "backgroundImage": STRIPE},
                            {"if": {"state": "selected"}, "backgroundColor": "var(--selected)",
                             "backgroundImage": "none", "border": "none"},
                            {"if": {"state": "active"}, "backgroundColor": "var(--active)",
                             "backgroundImage": "none",
                             "border": "1px solid var(--active-border)"}],
)
FIT_CSS = [{"selector": "table", "rule": "table-layout: fixed; width: 100% !important;"}]
COMPACT_CSS = [                  # about half the usual row height
    # (Dash's selector rules prefix only the first selector of a list with the table id)
    {"selector": "tr", "rule": "height: 22px !important; min-height: 22px !important;"},
    {"selector": ".dash-spreadsheet", "rule": "--sel: var(--check);"},  # (style.css)
    # the header as tall as a full-size table's, so two tables side by side line up
    {"selector": "tr:first-of-type", "rule": "height: 30px !important; min-height: 30px !important;"},
    # (Inter's figures and capitals sit a pixel low in a 22 px line: lift them to centre)
    {"selector": "td.dash-cell .dash-cell-value", "rule": "position: relative; top: -1px;"},
    *({"selector": sel,
       "rule": "height: 22px !important; padding-top: 0 !important; padding-bottom: 0 !important; "
               "font-size: 12px !important; line-height: 21px;"}
      for sel in ("td.dash-cell", "td.dash-select-cell", "td.dash-delete-cell")),
    {"selector": "td.dropdown .Select-control",
     "rule": "height: 21px !important; min-height: 21px !important; border: none;"},
    *({"selector": f"td.dropdown {sel}", "rule": "line-height: 21px !important; height: 21px !important;"}
      for sel in (".Select-value", ".Select-placeholder", ".Select-input", ".Select",
                  ".dash-dropdown-cell-value-container")),
    {"selector": "td.dropdown .Select-value",
     "rule": "top: 0 !important; padding: 0 22px 0 2px !important;"},
    {"selector": "td.dropdown .Select-arrow-zone", "rule": "width: 16px !important; padding: 0 !important;"},
]


def section(title, *children, aside=None, id=None, style=None, className=None, info=None,
            open=True):
    """A titled block of a tab that folds: click its title (the state is remembered per
    browser, `assets/sections.js`). ``info``: what the section is for and how MCNP uses it,
    shown on the ⓘ beside the title (default: `ui.help.SECTIONS` by title or id).
    ``aside``: something shown at the right of the title (not a control: a click on the
    title row folds the section)."""
    from . import help as H
    info = info or H.section_info(title, id)
    head = [html.H3(title)]
    if info:
        head.append(html.Span("i", className="info-dot", title=info))
    if aside is not None:
        head.append(html.Span(aside, className="section-aside"))
    kw = {"id": id} if id else {}
    return html.Details([html.Summary(head, className="section-head",
                                      title="Click to fold or unfold this section"),
                         *children],
                        open=open,
                        className=f"section {className}" if className else "section",
                        style=style, **kw)


# A table as long as the deck (a row per cell) draws only the rows in view (DataTable's
# virtualization). Its rows scroll under the sticky header (assets/tables.js) in one
# table, the body's fragment (.cell-1-1), which DataTable sizes by measuring the table:
# - at 1e6 px wide when it was drawn hidden: the fragment and its table follow the
#   table's width instead (not the empty fixed-column fragment, .cell-1-0; and exactly
#   it: a width the columns may grow sets DataTable measuring again, without end);
# - as tall as its rows (the header not counted), so with a few rows (or none) the
#   header covers them: at least as tall as the header and the rows drawn;
# - with the borders collapsed they belong to the table's grid, not the sticky cells,
#   and the rows show through the header's lines: kept separate, each cell carries its
#   own (the header's in the rows' colour, as a collapsed table shows them).
# (One rule per selector: DataTable keeps the last of a selector's rules.)
_FULL = "width: 100% !important; max-width: 100% !important;"
IN_VIEW_CSS = [
    {"selector": ".cell-1-1", "rule": _FULL + " min-height: max-content;"},
    {"selector": ".cell-0-1", "rule": _FULL},
    {"selector": ".cell-0-1 table", "rule": _FULL},
    {"selector": ".cell-1-1 table",
     "rule": _FULL + " border-collapse: separate !important; border-spacing: 0;"},
    {"selector": ".cell-1-1 th", "rule": "border-bottom-color: var(--tinted) !important;"},
]


def table(id: str, columns, fit: bool = False, compact: bool = False, in_view: bool = False,
          **extra):
    """A DataTable in the suite's look. ``style_table`` / ``style_cell`` /
    ``style_header`` given here are merged into the shared ones (so every table keeps its
    height limit and scrolls); ``style_data_conditional`` rules are added to the shared
    ones. ``fit``: the columns share the table's width (fixed layout: widths from
    style_cell_conditional or equal; long values are cut with …) so it never scrolls
    sideways; a header edge can still be dragged to widen a column. ``compact``: rows
    about half the usual height. ``in_view``: only the rows scrolled into view are drawn
    (a table as long as the deck); it is always TABLE_HEIGHT tall."""
    style = {**TABLE_STYLE}
    if in_view:
        extra["virtualization"] = True
        extra["css"] = IN_VIEW_CSS + extra.get("css", [])
        given = extra.get("style_table", {})
        extra["style_table"] = {"height": given.get("maxHeight", TABLE_HEIGHT), **given}
    if fit:
        extra["css"] = FIT_CSS + extra.get("css", [])
    if compact:
        extra["css"] = COMPACT_CSS + extra.get("css", [])
    if "style_data_conditional" in extra:
        style["style_data_conditional"] = (TABLE_STYLE["style_data_conditional"]
                                           + extra.pop("style_data_conditional"))
    for key in ("style_table", "style_cell", "style_header"):
        if key in extra:
            style[key] = {**TABLE_STYLE[key], **extra.pop(key)}
    extra.pop("fixed_rows", None)           # headers stick by CSS (assets/tables.js) instead
    if extra.get("filter_action"):
        extra["filter_options"] = {"placeholder_text": "filter",
                                   **extra.get("filter_options", {})}
    extra.setdefault("data", [])
    return dash_table.DataTable(id=id, columns=columns, **{**style, **extra})


def field(label, control, title=None, id=None, style=None):
    """A label above its control (``title``: the hover help)."""
    kw = {"id": id} if id else {}
    return html.Label([html.Span(label, className="field-label"), control],
                      className="field", title=title, style=style, **kw)


def row(label, control, hint="", id=None, hint_id=None, style=None):
    """label | control | hint on one line. With an ``id`` the hint is ``<id>-hint`` (for
    a callback to fill) unless ``hint_id`` names it."""
    kw = {"id": id} if id else {}
    hint_id = hint_id or (f"{id}-hint" if id else None)
    tip = {"id": hint_id} if hint_id else {}
    return html.Div([html.Span(label, className="label"), control,
                     html.Span(hint or "", className="muted", **tip)],
                    className="wwg-row", style=style, **kw)


# A number as MCNP reads it (1, -2.5, .3, 1e6, 2.5E-3), for the pattern of text boxes
# that must hold numbers: the browser marks the box red as soon as it doesn't match, and
# the callbacks refuse it.
NUM_RE = r"[+\-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+\-]?\d+)?"   # valid in a pattern attribute (v flag)


def nums_pattern(n: int) -> str:
    """The pattern attribute for ``n`` numbers separated by spaces (or commas)."""
    return rf"\s*{NUM_RE}(?:[\s,]+{NUM_RE}){{{n - 1}}}\s*" if n > 1 else rf"\s*{NUM_RE}\s*"


def is_number(v) -> bool:
    """Whether a box's text is one number (blank is not)."""
    import re as _re
    return bool(_re.fullmatch(rf"\s*{NUM_RE}\s*", str(v if v is not None else "")))


def num(id, value=None, placeholder="", width=None, debounce=True, **kw):
    """A number box (any real number unless ``step``, ``min``, ``max`` … say otherwise),
    sent on Enter or when the box is left (``debounce=False``: as it is typed)."""
    return dcc.Input(id=id, type="number", value=value, placeholder=placeholder,
                     debounce=debounce, className="num",
                     style={"width": width} if width else None, **kw)


def text_input(id, value="", placeholder="", **kw):
    """A one-line box for deck text, file paths and expressions: monospace, no spell
    check or autocomplete, sent on Enter or when the box is left."""
    kw.setdefault("className", "mono grow")
    return dcc.Input(id=id, type="text", value=value, placeholder=placeholder, debounce=True,
                     autoComplete="off", spellCheck=False, **kw)


def segmented(id, value, options, **kw):
    """One choice of a few, as joined buttons; ``options``: (label, value) pairs or
    RadioItems option dicts."""
    opts = [o if isinstance(o, dict) else {"label": o[0], "value": o[1]} for o in options]
    return dcc.RadioItems(id=id, value=value, options=opts, inline=True,
                          className="segmented", **kw)


def card_preview(lines, limit: int | None = None, keep_end: int = 1, title: str | None = None):
    """Deck lines (a list, or text) in the card look. Over ``limit`` lines, the first ones
    and the last ``keep_end`` stand for the rest, with a ``c … n more lines`` comment
    between. ``title``: a subhead above (then a list of the two is returned)."""
    if isinstance(lines, str):
        lines = lines.split("\n")
    if limit and len(lines) > limit:
        head = limit - keep_end - 1
        lines = (lines[:head] + [f"c … {len(lines) - head - keep_end} more lines"]
                 + (lines[-keep_end:] if keep_end else []))
    pre = html.Pre("\n".join(lines), className="card-preview")
    return [html.Div(title, className="subhead"), pre] if title else pre


def uploaded(contents: str) -> bytes:
    """The bytes of a dcc.Upload's ``contents`` (a data: URL)."""
    return base64.b64decode(contents.split(",", 1)[1])


def uploaded_text(contents: str) -> str:
    """A dcc.Upload's ``contents`` as text (UTF-8; bad bytes replaced)."""
    return uploaded(contents).decode("utf-8", "replace")
