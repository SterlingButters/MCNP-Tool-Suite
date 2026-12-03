"""The arbitrary source's file and its deck: the particles sampled from the variables
(``source.generic.sample``) written as an RSSA file MCNP reads with SSR, and the deck linked
to it. Always a volume source (SSR Detail 5): the records sit on a dummy surface that no
cell uses, and ``SSR OLD=d TR=Dk`` with an identity TR makes MCNP find each particle's cell
after the (null) transformation, so the particles may be anywhere.

    Spec / Sample                     what was sampled; the particles (arrays) + a report
    dummy_surface(deck_text) -> d     a free surface number from 9999
    write(sample, path, …)            the RSSA file (MCNP 6.x, or any flavour from a template)
    use_in_deck(text, written)        the deck reading it (its SDEF replaced)
    run_line(deck_path, rssa_path)    ``mcnp6 i=… rssa=…``;  ssr_in(text): the SSR card
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np

MARK = "surface source (written by the MCNP suite)"
TAG = "$ suite surface source"


@dataclass
class Spec:
    """What was sampled (the rest is in the variables)."""
    particle: str = "n"
    n: int = 100_000
    seed: Optional[int] = None
    strength: float = 1.0                # every weight × this (e.g. particles / s)


@dataclass
class Sample:
    spec: Spec
    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    u: np.ndarray
    v: np.ndarray
    w: np.ndarray
    erg: np.ndarray
    tme: np.ndarray
    cosine: np.ndarray                   # the record's cosine column (here: w)
    local: Dict[str, np.ndarray]         # every sampled variable (s, t, mu, phi, E …)
    report: List[str]
    seconds: float
    wgt: Optional[np.ndarray] = None     # None = all equal to spec.strength
    sid: Optional[int] = None            # the dummy surface's number on the records
    by_var: Dict[str, List[str]] = field(default_factory=dict)   # notes per variable

    def __len__(self):
        return len(self.x)

    @property
    def weights(self) -> np.ndarray:
        return (self.wgt if self.wgt is not None
                else np.full(len(self.x), float(self.spec.strength)))


def dummy_surface(deck_text: str) -> int:
    """A surface number for a volume source's records: free in the deck, 9999 or above."""
    from ..geometry import csg_model
    try:
        ids = set(csg_model(deck_text).surfaces)
    except Exception:                                # noqa: BLE001
        ids = set()
    d = max([9998] + [i for i in ids if i < 10 ** 7]) + 1
    return d


def particle_number(p: str) -> int:
    """MCNP 6's particle number of a symbol ('n' → 1) for the RSSA file."""
    from .rssa import PARTICLES6
    k = PARTICLES6.get((p or "n").strip().lower())
    if k is None:
        raise ValueError(f"unknown particle '{p}'")
    return k


def _header(sid: int, version: str, template: Optional[str], title: str):
    from . import rssa
    if template:
        h = rssa.read(template).header
        if not any(s.id == sid for s in h.surfaces):
            raise ValueError(f"the template's surfaces are {[s.id for s in h.surfaces]}, "
                             f"not {sid}: write it with SSW {sid}")
        return h
    # record 5's surface: MCNP does not track with it (the primer); a placeholder sphere
    return rssa.new_header([rssa.SurfaceRecord(sid, rssa.KST["so"], [1.0])],
                           version=version, title=title)


def _records(h, smp: Sample, first: int = 1):
    from . import rssa
    n = len(smp)
    return rssa.encode(h, x=smp.x, y=smp.y, z=smp.z, u=smp.u, v=smp.v, w=smp.w,
                       erg=smp.erg, tme=smp.tme, wgt=smp.weights,
                       ptype=particle_number(smp.spec.particle), surface=smp.sid,
                       cosine=smp.cosine, history=np.arange(first, first + n, dtype=float))


def write(smp: Sample, path: str, version: str = "6.3", template: Optional[str] = None,
          title: str = "") -> str:
    """The RSSA file: MCNP 6.x from scratch, or any flavour from a ``template`` file
    (a WSSA written by your MCNP; only its header is used)."""
    from . import rssa
    h = _header(smp.sid, version, template, title)
    return rssa.write(path, h, _records(h, smp), histories=len(smp))


BYTES_PER_PARTICLE = 96        # one MCNP6 track: 11 float64 between two 4-byte markers


def write_pieces(samples: Iterable[Sample], path: str, n: int, version: str = "6.3",
                 template: Optional[str] = None, title: str = "") -> str:
    """``write`` for a source sampled in pieces (``samples``, ``n`` particles in all):
    each piece is written as it comes, so memory holds one piece, whatever ``n``."""
    from . import rssa
    it = iter(samples)
    first = next(it)
    h = _header(first.sid, version, template, title)

    def pieces():
        k = 1
        for smp in itertools.chain([first], it):
            yield _records(h, smp, k)
            k += len(smp)

    return rssa.write_pieces(path, h, pieces(), histories=n)


def ssr_card(surface: int, tr_dist: int) -> str:
    """The SSR card of a volume source: the dummy surface and the TR distribution."""
    return f"SSR OLD={surface} TR=D{tr_dist}"


def run_line(deck_path: Optional[str], rssa_path: str) -> str:
    """How to run the deck with the file (MCNP's execution line: rssa=…)."""
    import os
    deck = os.path.basename(deck_path) if deck_path else "<deck>.i"
    p = os.path.abspath(os.path.expanduser(rssa_path))
    if deck_path:
        try:
            rel = os.path.relpath(p, os.path.dirname(os.path.abspath(deck_path)))
            if not rel.startswith(".."):
                p = rel
        except ValueError:
            pass
    return f"mcnp6 i={deck} rssa={p}"


def ssr_in(text: str) -> Optional[str]:
    """The deck's SSR card as written (first line), or None."""
    import re
    m = re.search(r"(?im)^ {0,4}ssr\b.*$", text or "")
    return m.group(0).strip() if m else None


def detectors_in(text: str) -> Tuple[List[str], bool]:
    """(the deck's point / ring / image detector tallies, whether it has DXTRAN)."""
    import re
    det = [m.group(1).upper() for m in re.finditer(
        r"(?im)^ {0,4}\*?((?:f|fi[prc])\d*5)(?::[a-z,|!/*<>?#%^~@+_-]+)?\s", text or "")]
    return det, bool(re.search(r"(?im)^ {0,4}dxt(?::\S+)?\s", text or ""))


def _free(used: set, top: int = 999) -> int:
    for k in range(top, 0, -1):
        if k not in used:
            return k
    raise ValueError("no free number below 1000")


def _strip_ours(lines: List[str]) -> List[str]:
    import re
    out = []
    for ln in lines:
        if TAG in ln:
            continue
        if re.match(r"(?i)^ {0,4}c ", ln) and (MARK in ln or ln.strip().startswith(
                ("c   ", "C   ")) and "rssa=" in ln):
            continue
        out.append(ln)
    return out


def use_in_deck(text: str, written: dict) -> Tuple[str, List[str]]:
    """The deck reading a written file (``written``: path, surface, n). Its SDEF (and the
    distributions it uses) — or an SSR card already there — is replaced; cards from an
    earlier link are removed first. SSR Detail 5 ("treated as a volume source … the cell
    for the source particle is determined after transformation"): a dummy surface d that
    no cell uses, ``SSR OLD=d TR=Dk`` with ``SIk L t``, ``SPk 1`` and an identity ``TRt``."""
    import os
    import re

    from .. import deck as deckmod
    from . import decay
    notes: List[str] = []
    sid, n = int(written["surface"]), int(written["n"])
    text0 = text
    lines = _strip_ours(text.splitlines())
    text = "\n".join(lines)
    det, dxt = detectors_in(text)
    name = os.path.basename(written["path"])
    head = [f"c {MARK}: {name}",
            f"c   {n} particles in a volume (dummy surface {sid}); run with rssa=<file>"]
    trs = {int(m.group(1)) for m in re.finditer(r"(?im)^ {0,4}\*?tr(\d+)\b", text)}
    dist = decay.used_distributions(text) - decay.source_distributions(text)
    t, k = _free(trs), _free(dist)
    block = head + [f"{ssr_card(sid, k)}   {TAG}", f"SI{k} L {t}   {TAG}",
                    f"SP{k} 1   {TAG}", f"TR{t} 0 0 0   {TAG}"]
    if det or dxt:
        notes.append("detectors / DXTRAN: MCNP's direct (source) contribution from a "
                     "volume surface source is approximate — bin it out with FT INC and "
                     "FU 0 1e10 (bin 0 = direct)")
    m = re.search(r"(?im)^ {0,4}ssr\b", text)
    if m:
        i = text[:m.start()].count("\n")
        j = i + 1
        while j < len(lines) and (re.match(r"^ {5,}\S", lines[j])
                                  or lines[j - 1].split("$")[0].rstrip().endswith("&")):
            j += 1
        lines[i:j] = block
        new = "\n".join(lines)
    else:
        new = decay.replace_source(text, block)
    if re.search(rf"(?m)^ {{0,4}}{sid}\s", "\n".join(_surface_lines(new))):
        raise ValueError(f"surface {sid} is in the deck now: write the file again")
    b = deckmod.syntax.blocks(new)
    out = new.split("\n")
    at = (b.data[0] - 1) if b.data else len(out)
    while at > 0 and not out[at - 1].strip():
        at -= 1
    out[at:at] = [f"{sid}  so  1e-3   {TAG}: dummy, no cell uses it"]
    new = "\n".join(out)
    if text0.endswith("\n") and not new.endswith("\n"):
        new += "\n"
    if re.search(r"(?im)^ {0,4}kcode\b", new):
        notes.append("the deck has KCODE: SSR is for fixed-source problems")
    if re.search(r"(?im)^ {0,4}ssw\b", new):
        notes.append("the deck also has SSW — it would write a new surface source")
    m = re.search(r"(?im)^ {0,4}nps\s+(\S+)", new)
    try:
        nps = float(m.group(1)) if m else None
    except ValueError:
        nps = None
    if nps is None:
        notes.append(f"no NPS card: MCNP runs the file's {n} particles once")
    elif int(nps) != n:
        notes.append(f"NPS {m.group(1)} ≠ {n} particles in the file: MCNP "
                     + ("uses a random subset" if nps < n else
                        "reuses particles (each history's weight scaled by np1/NPS)"))
    return new, notes


def _surface_lines(text: str) -> List[str]:
    from .. import deck as deckmod
    b = deckmod.syntax.blocks(text)
    if not b.data:
        return []
    lines = b.lines
    # the surface block: between the first and second blank separators
    i, seps = 0, 0
    start = None
    while i < len(lines):
        if not lines[i].strip():
            seps += 1
            if seps == 1:
                start = i + 1
            if seps == 2:
                return lines[start:i]
        i += 1
    return []
