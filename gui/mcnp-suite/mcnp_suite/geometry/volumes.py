"""Cell volumes (VOL, manual §5.5.6) and surface areas (AREA, §5.5.7): what the deck says,
and a sampled estimate of each real-world cell's volume to check it against.

    read_vol(text) -> ({cell: "value" | ""}, form, no)   form "data" | "cell" | ""; no: VOL NO
    set_vol(text, {cell: "value" | ""}) -> text           in the form the deck uses
    read_area(text) -> {surface: "value" | ""}            set_area(text, {surface: …}) -> text
    estimate(text, n) -> {"lo", "hi", "n", "cells": {id: (volume, sigma, reaches_box)}}

The estimate samples n points uniformly in the box around the cells with non-zero
importance in universe 0 (mcnpcsg's bounds): a cell's volume is the box's volume times the
fraction of points in it, ±1σ = V·√(p(1−p)/n). A cell reaching the box (points in it within
0.5 % of a face) may go on past it: its estimate is then a lower bound. MCNP computes the
volumes of cells it can (bounded by planes, spheres, cylinders … about an axis) and needs
VOL for the rest when a tally divides by volume. Plain Python (numpy; mcnpcsg).
"""
from __future__ import annotations

from typing import Dict, Tuple

import numpy as np

from ..deck import cardio, syntax

EDGE = 0.005


def _cells(text: str) -> list:
    lines = (text or "").replace("\r\n", "\n").split("\n")
    return [c["id"] for c in syntax.cells(lines)]


def read_vol(text: str) -> Tuple[Dict[int, str], str, bool]:
    """The deck's VOL entries by cell ('' = none given), the form ('data', 'cell' or ''),
    and whether a VOL data card starts with NO (no volumes computed)."""
    toks = cardio.get(text or "", "VOL")
    ids = _cells(text)
    if toks is not None:
        no = bool(toks) and toks[0].upper() == "NO"
        vals = cardio.expand(toks[1:] if no else toks)
        out = {cid: (vals[i] if i < len(vals) and vals[i].upper() != "J" else "")
               for i, cid in enumerate(ids)}
        return out, "data", no
    got = {c["id"]: c["params"].get("VOL", "") for c in cardio.cells(text or "")}
    out = {cid: got.get(cid, "") for cid in ids}
    return out, ("cell" if any(out.values()) else ""), False


def set_vol(text: str, values: Dict[int, str]) -> str:
    """VOL written for the given cells ('' clears one), as the deck already gives it (a
    data card, or vol= on the cell cards; vol= when it has neither)."""
    current, form, no = read_vol(text)
    values = {int(k): ("" if v is None else str(v).strip()) for k, v in values.items()}
    if form == "data":
        merged = {**current, **values}
        ordered = [merged[c] or "J" for c in _cells(text)]
        while ordered and ordered[-1] == "J":
            ordered.pop()
        if not ordered and not no:
            return cardio.put(text, "VOL", None)
        return cardio.put(text, "VOL", (["NO"] if no else []) + cardio.compress(ordered))
    for cid, v in values.items():
        text = cardio._set_cell_param(text, cid, "VOL", v)
    return text


def _surfaces(text: str) -> list:
    lines = (text or "").replace("\r\n", "\n").split("\n")
    return [int(s["id"]) for s in syntax.surfaces(lines)]


def read_area(text: str) -> Dict[int, str]:
    """The AREA card's entries by surface, in the order of the surface cards."""
    ids = _surfaces(text)
    vals = cardio.expand(cardio.get(text or "", "AREA") or [])
    return {sid: (vals[i] if i < len(vals) and vals[i].upper() != "J" else "")
            for i, sid in enumerate(ids)}


def set_area(text: str, values: Dict[int, str]) -> str:
    """The AREA card with the given surfaces' entries ('' clears one; no entries: no card)."""
    merged = {**read_area(text), **{int(k): ("" if v is None else str(v).strip())
                                    for k, v in values.items()}}
    ordered = [merged.get(s) or "J" for s in _surfaces(text)]
    while ordered and ordered[-1] == "J":
        ordered.pop()
    return cardio.put(text, "AREA", cardio.compress(ordered) if ordered else None,
                      after=["VOL"])


def estimate(text: str, n: int = 200_000, seed: int = 1, batch: int = 50_000) -> dict:
    """Sampled volumes of the cells with non-zero importance in universe 0."""
    from ..siblings import ensure_path
    ensure_path()
    from mcnpcsg import MCNPModel
    from mcnpcsg.evaluate import PointEval
    m = MCNPModel.from_string(text)
    b = m.guess_bounds(pad=0.05)          # (a bounded cell stays clear of the faces)
    lo, hi = np.array(b[0::2], float), np.array(b[1::2], float)
    span = np.maximum(hi - lo, 1e-9)
    live = [c for c in m.cells.values() if c.universe == 0 and not c.dead and c.ast is not None]
    hits = {c.id: 0 for c in live}
    edge = {c.id: 0 for c in live}
    rng = np.random.default_rng(seed)
    n = int(max(1000, n))
    done = 0
    while done < n:
        k = min(batch, n - done)
        P = lo + span * rng.random((k, 3))
        near = (np.minimum(P - lo, hi - P) / span < EDGE).any(axis=1)
        ev = PointEval(m, P[:, 0], P[:, 1], P[:, 2])
        for c in live:
            inside = np.asarray(ev.cell_region(c), bool)
            hits[c.id] += int(inside.sum())
            edge[c.id] += int((inside & near).sum())
        done += k
    V = float(np.prod(span))
    cells = {}
    for c in live:
        p = hits[c.id] / n
        cells[c.id] = (V * p, V * float(np.sqrt(p * (1 - p) / n)), edge[c.id] > 0)
    return {"lo": lo.tolist(), "hi": hi.tolist(), "n": n, "cells": cells}
