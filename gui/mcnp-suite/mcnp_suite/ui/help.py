"""The suite's built-in documentation: what each section is for (the ⓘ beside its title),
what each control does and what MCNP makes of it (the tooltip on the control), and what
each table column means (its header's tooltip). A good GUI should not need the manual
open beside it: the texts say what a thing is, what the card it writes means to MCNP,
and what to watch out for, citing the MCNP 6.3 manual's section where it helps.

    SECTIONS   {section title or id: text}       section_info(title, id)
    TIPS       {component id: text}              pattern ids: "type" or "type:value"
    COLUMNS    {table id: {column id: text}}     apply_tables(layout) sets tooltip_header
    tip(id) -> text | None

The control tooltips are put on the page by `assets/help_tips.js` (from
``/_suite/help.json``): Dash's Input, Dropdown, RadioItems, … take no ``title``, and that
way callback-drawn controls get theirs too. `tests/test_help.py` checks every control of
the layout has a text. Texts are plain text; a blank line starts a paragraph.
"""
from __future__ import annotations

import json
from typing import Dict, Optional

from ._help_texts import (CARDS, COLUMNS, SECTIONS, SUMMARIES, TIPS,  # noqa: F401
                          field_help)


def section_info(title, id=None) -> Optional[str]:
    """The ⓘ text of a section, by its id, else its title."""
    if id and id in SECTIONS:
        return SECTIONS[id]
    if isinstance(title, str):
        return SECTIONS.get(title)
    t_id = getattr(title, "id", None)               # a title that is a component (Span)
    return SECTIONS.get(t_id) if t_id else None


def _key(i) -> list:
    if isinstance(i, dict):
        other = [str(v) for k, v in sorted(i.items()) if k != "type"]
        t = str(i.get("type", ""))
        return ([f"{t}:{other[0]}"] if other else []) + [t]
    return [i]


def tip(i) -> Optional[str]:
    """The tooltip for a component id (a pattern id: by "type:value", then "type")."""
    for k in _key(i):
        if k in TIPS:
            return TIPS[k]
    return None


def apply_tables(node):
    """Every DataTable in ``node`` gets header tooltips from COLUMNS (its own kept); every
    fold-out Summary its SUMMARIES text."""
    if isinstance(node, (list, tuple)):
        for x in node:
            apply_tables(x)
        return node
    if not hasattr(node, "_type"):
        return node
    if node._type == "Summary" and not getattr(node, "title", None):
        ch = getattr(node, "children", None)
        if isinstance(ch, str) and ch in SUMMARIES:
            node.title = SUMMARIES[ch]
    if node._type == "DataTable":
        i = getattr(node, "id", None)
        cols = COLUMNS.get((i.get("type") if isinstance(i, dict) else i) or "", {})
        if cols:
            have = dict(getattr(node, "tooltip_header", None) or {})
            for c, text in cols.items():
                have.setdefault(c, {"value": text, "type": "text"})
            node.tooltip_header = have
            node.tooltip_delay = 300
            node.tooltip_duration = None
    ch = getattr(node, "children", None)
    if ch is not None and not isinstance(ch, str):
        apply_tables(ch)
    return node


def payload() -> str:
    """What `assets/help_tips.js` fetches: {key: text} (pattern ids as "type:value")."""
    return json.dumps(TIPS)


def column_tips(table: str) -> Dict[str, dict]:
    """tooltip_header for a table drawn by a callback (same texts as COLUMNS)."""
    return {c: {"value": t, "type": "text"} for c, t in COLUMNS.get(table, {}).items()}
