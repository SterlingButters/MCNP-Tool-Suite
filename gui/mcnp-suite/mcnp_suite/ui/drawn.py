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

``view`` does the same for a callback as it stands: its last output the digests, its last
argument them (State); ``always`` names outputs sent every time.

    @callback(*outputs, Output("x-drawn", "data"), ..., State("x-drawn", "data"))
    @drawn.view
    def draw(...):
        return a, b

A table the user types in, drawn by such a view, is reset by its edit's callback writing
``[]`` to the digests (``Output("x-drawn", "data", allow_duplicate=True)``): the next
redraw sends everything, so a refused edit doesn't stay on screen.

``closed`` keeps a closed tab's view from drawing when something other than its view
store sets it off (a library changed, a background result came): the store is cleared
instead, so the view draws when the tab opens.

    if drawn.closed("Tallies", active, "view-Tallies"):
        return (no_update,) * n             # (not PreventUpdate: it would drop the clearing)
"""
from __future__ import annotations

import functools
import hashlib
import json

from dash import ctx, dcc, no_update


def closed(tab: str, active, view: str) -> bool:
    """In a view of the tab labelled ``tab`` (its view store ``view``): True when it was
    set off by anything but that store while the tab is closed (``active``: the tab open)
    — then nothing is to be drawn now, and the store is cleared so the tab draws when it
    opens. The caller returns ``no_update`` for every output (raising PreventUpdate would
    drop the clearing with the rest of the response)."""
    from dash import set_props
    if ctx.triggered_id == view or active == tab:
        return False
    set_props(view, {"data": None})
    return True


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


def _named(spec, names) -> bool:
    prop = spec.get("property")
    return prop in names or f"{spec.get('id')}.{prop}" in names


def view(*always):
    """Wrap a view (under ``@callback``) to send only what changed. ``@drawn.view`` looks at
    every output; ``@drawn.view("value")`` sends those always (by property, or output:
    "x.value"): an input's value the user may have changed since it was drawn."""
    if len(always) == 1 and callable(always[0]):
        return _view(always[0], set())
    return lambda fn: _view(fn, set(always))


def _view(fn, always):
    @functools.wraps(fn)
    def wrapper(*args):
        *args, last = args
        out = fn(*args)
        specs = ctx.outputs_list[:-1]
        values = [out] if len(specs) == 1 else list(out)
        res = changed(values, last)
        for i, spec in enumerate(specs):
            if always and _named(spec, always):
                res[i] = values[i]
        return res
    return wrapper
