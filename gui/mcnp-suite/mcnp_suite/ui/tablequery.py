"""Filtering, sorting and paging of a DataTable in a callback (filter_action, sort_action
and page_action "custom"), for tables whose shown values are text but sort and compare as
numbers: a row keeps the number of a column ``c`` as ``_c`` (half-lives in seconds,
branchings as fractions …), used for sorting and for typed comparisons.

What can be typed in a column's filter cell:

* number columns: ``> 1``, ``<= 0.5``, ``= 3``, ``!= 0``; half-life columns take a unit
  (``> 1 d``, ``< 10 min``); anything else is looked for in the shown text;
* text columns: words, any of them (``Pu, Am``), found in the shown text, case ignored;
* menu columns (a dcc.Store ``<table id>-ddf``, assets/tables.js): the values picked.
"""
from __future__ import annotations

import math
import re


# one clause of the table's filter_query: {column} op value (Dash writes the value in
# quotes when it holds spaces; op carries an s / i prefix for the case)
_CLAUSE = re.compile(r'\{(\w+)\}\s+[si]?(contains|datestartswith|>=|<=|!=|=|>|<)\s+'
                     r'("(?:[^"\\]|\\.)*"|\S+)')
UNITS = {"ns": 1e-9, "us": 1e-6, "µs": 1e-6, "ms": 1e-3, "s": 1.0, "min": 60.0, "m": 60.0,
         "h": 3600.0, "d": 86400.0, "y": 3.15576e7, "a": 3.15576e7}
_NUM = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([a-zµ]*)\s*$")


def filters(query: str) -> dict:
    """{column: (op, text)} of what is typed in the table's filter row."""
    out = {}
    for col, op, val in _CLAUSE.findall(query or ""):
        if val.startswith('"'):
            val = re.sub(r'\\(.)', r"\1", val[1:-1])
        out[col] = (op, val.strip())
    return out


def _number(text: str, time: bool):
    m = _NUM.match(text or "")
    if not m:
        return None
    v, unit = float(m.group(1)), m.group(2)
    if unit:
        if not time or unit not in UNITS:
            return None
        v *= UNITS[unit]
    return v


def _key(row: dict, col: str):
    """A row's number for a column (its ``_col``, else the shown text read as one)."""
    v = row.get("_" + col)
    if v is None:
        try:
            v = float(str(row.get(col, "")).replace("%", "").strip())
        except ValueError:
            return None
    return v if isinstance(v, (int, float)) and not (isinstance(v, float) and math.isnan(v)) \
        else None


def query(rows: list, filter_query: str = "", sort_by=None, numbers=(), times=(),
          menus=(), page: int | None = None, size: int | None = None):
    """(rows shown, page count): ``rows`` through the filter row, sorted by ``sort_by``
    (Dash's list of {column_id, direction}) and cut to page ``page`` of ``size`` rows (no
    size: all). ``numbers``: columns compared and sorted as numbers (``times`` too, typed
    with a time unit); ``menus``: columns filtered by a menu (exact values)."""
    numbers = set(numbers) | set(times)
    tests = []
    for col, (op, text) in filters(filter_query).items():
        text = text.strip()
        if not text:
            continue
        if col in menus:
            want = {w.strip() for w in text.split(",") if w.strip()}
            tests.append(lambda r, c=col, w=want: str(r.get(c, "")) in w)
            continue
        if col in numbers:
            v = _number(text, col in times)
            if v is not None and op in (">", "<", ">=", "<=", "=", "!=", "contains"):
                o = "=" if op == "contains" else op
                tests.append(lambda r, c=col, o=o, v=v: _compare(_key(r, c), o, v))
                continue
        words = [w.strip().lower() for w in text.split(",") if w.strip()]
        tests.append(lambda r, c=col, ws=words: any(w in str(r.get(c, "")).lower()
                                                    for w in ws))
    out = [r for r in rows if all(t(r) for t in tests)]
    for s in reversed(sort_by or []):
        col, rev = s["column_id"], s["direction"] == "desc"
        if col in numbers:
            have = [r for r in out if _key(r, col) is not None]
            rest = [r for r in out if _key(r, col) is None]
            out = sorted(have, key=lambda r: _key(r, col), reverse=rev) + rest
        else:
            out = sorted(out, key=lambda r: _natural(str(r.get(col, ""))), reverse=rev)
    if not size:
        return out, 1
    pages = max(1, math.ceil(len(out) / size))
    p = min(max(page or 0, 0), pages - 1)
    return out[p * size:(p + 1) * size], pages


def _compare(x, op, v) -> bool:
    if x is None:
        return False
    if op == "=":
        return math.isclose(x, v, rel_tol=1e-3, abs_tol=1e-12)
    return {">": x > v, "<": x < v, ">=": x >= v, "<=": x <= v, "!=": x != v}[op]


def _natural(s: str):
    """Text with its numbers ordered as numbers (Pu-239 before Pu-241, U-235 before U-1000)."""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t.lower())
            for t in re.findall(r"\d+|\D+", s)]


def menu(rows: list, col: str) -> dict:
    """A menu filter's choices: the column's values, in the order they come."""
    vals = list(dict.fromkeys(str(r.get(col, "")) for r in rows if r.get(col) not in (None, "")))
    return {"multi": True, "options": [{"label": v, "value": v} for v in vals]}
