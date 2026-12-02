"""Views that send only what changed.

An open tab redraws from the whole deck after every edit, and most edits leave most of what
it draws as it was. An output sent again still costs the browser: the component renders
again, and every callback listening to it fires. ``changed`` compares each output of a view
with what that view sent last (a digest per output, kept in the browser in the view's
``store``) and turns the equal ones into ``no_update``.

    @callback(*outputs, Output("x-drawn", "data"), ..., State("x-drawn", "data"))
    def draw(..., last):
        values = [...]
        return drawn.changed(values, last, force=ctx.triggered_id == "x-refresh")

``force`` sends everything (a refused edit puts the table back as the deck has it, even
where that equals what was drawn before the user typed over it).
"""
from __future__ import annotations

import hashlib
import json

from dash import dcc, no_update


def store(id: str):
    """The view's digests (one per output, in output order)."""
    return dcc.Store(id=id, data=[])


def _plain(o):
    return o.to_plotly_json() if hasattr(o, "to_plotly_json") else str(o)


def digest(value) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), default=_plain)
    return hashlib.blake2b(raw.encode(), digest_size=8).hexdigest()


def changed(values, last, force: bool = False) -> list:
    """``values`` with each one equal to last time's as ``no_update``, then the new digests
    (``no_update`` too when none changed)."""
    last = list(last or [])
    if len(last) != len(values):
        last = [None] * len(values)
    out, now = [], []
    for v, d0 in zip(values, last):
        if v is no_update:
            out.append(no_update)
            now.append(d0)
            continue
        d = digest(v)
        out.append(v if force or d != d0 else no_update)
        now.append(d)
    return [*out, no_update if now == last else now]
