"""Overlaps and gaps found everywhere, without lines or points: the full check.

``geometry.check`` traces lines and finds what they cross — quickly, but a problem no line
crosses is missed. This check covers all of space instead, universe by universe, with the
box classification of ``geometry.certify``:

- **Where each universe is used** (a *domain*): the real world inside the check box; a
  universe that fills a cell, inside that cell (in the universe's own coordinates, TRCL
  and the fill's transformation applied); a universe in a lattice's elements, inside
  element 0 (every element it fills looks the same from inside; elements whose window
  is the same are one domain, counted as many times as they appear). A lattice cell
  covers its fill array (LAT=1: the array's box; LAT=2: its hexagons), so a point of the
  lattice's universe beyond the array is a lattice miss.
- **Every box decided or split.** A box in exactly one cell is fine; in none, a gap; in
  two, an overlap — certain once every surface's sense is known over the whole box
  (``certify``, ``cover`` judgement), or once every way the box's few undecided surfaces'
  senses can go gives the same answer. Other boxes are integrated along exact line
  intervals (36 lines each, the surfaces' roots found exactly), which confirms any
  problem they cross however thin, and split while they could still hold a problem not
  confirmed yet — down to ``H_REL`` of the model's size, past which a box is left
  *unresolved* (where surfaces touch, or a corner where too many meet).
- **Confirmed by the classifier.** Each problem's points are carried into the real world
  through the domain's instances and located there (``mcnpcsg``'s Classifier, as the
  line check does): a problem no instance reaches (a lattice element cut away by its
  window) is dropped, and its volume is scaled by the share of instances that reach it.

    report = check(text, budget=600, progress=None, cancel=None)   # check.Report
    merged, new = merge(quick, full)       # the line check's report with the full one's

What is not reported was proven fine, apart from the unresolved spots (``Report.
unresolved``: how many, their volume, one of them).
"""
from __future__ import annotations

import copy
import math
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from . import certify as C
from .check import MAX_PIECES, SHELL_SECONDS, SHELLS, Problem, Report, _box, shell

INSTANCES = 48                 # instances of a domain kept (to confirm and draw problems)
H_REL = 2e-6                   # boxes are split down to this share of the model's size
MAX_BOXES = 400_000            # per domain
BOXES_KEPT = 400               # decided problem boxes kept per problem (to confirm, draw)
VOL_TOL = 0.01                 # a problem's volume is settled when a level moves it less
P_PLANE = C.P_PLANE


@dataclass
class Domain:
    """A universe where it is used: its cells and the window it is seen through, in its
    own coordinates; how often it appears and where (``instances``: main = A x + b)."""
    universe: int
    kinds: list
    data: list
    progs: list                     # its cells' programs …
    ids: list                       # … and their ids (a hexagonal lattice: one per element)
    region: Optional[list]          # the window's program (None: the check box)
    lo: np.ndarray
    hi: np.ndarray
    lattice: Optional[int] = None   # its lattice cell (a gap is outside the fill array)
    instances: list = field(default_factory=list)
    count: int = 0
    label: str = ""


@dataclass
class Found:
    """What a domain holds of one problem: its volume there, some of its decided boxes
    and pieces of line (in the domain's coordinates)."""
    vol: float = 0.0
    boxes: list = field(default_factory=list)
    pieces: list = field(default_factory=list)


@dataclass
class DomainResult:
    found: Dict[int, Found]
    unresolved: float               # volume of the boxes left undecided
    unresolved_n: int
    unresolved_at: Optional[np.ndarray]
    boxes: int
    levels: int
    stopped: str = ""


# ============================================================================ the domains
def _ab(T):
    return None if T is None else (np.asarray(T.A, float), np.asarray(T.b, float))


def _then(f, g):
    """x -> g(f(x)) for (A, b) maps (None: identity)."""
    if f is None:
        return g
    if g is None:
        return f
    return g[0] @ f[0], g[0] @ f[1] + g[1]


def _inv(f):
    if f is None:
        return None
    A, b = f
    return A.T, -A.T @ b


def _map_box(lo, hi, f):
    """The box around the corners of (lo, hi) carried by f."""
    if f is None:
        return np.asarray(lo, float), np.asarray(hi, float)
    P = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1])
                  for z in (lo[2], hi[2])], float)
    Q = P @ f[0].T + f[1]
    return Q.min(0), Q.max(0)


def _sig(window) -> tuple:
    if window is None:
        return ()
    wk, wd, wp = window
    return (tuple(wk), tuple(np.round(np.concatenate([np.ravel(q) for q in wd]), 9).tolist())
            if wd else (), tuple(wp))


class _Builder:
    """Walks the deck from the real world down through fills and lattices, collecting the
    domains (``visit``)."""

    def __init__(self, model):
        from mcnpviz import raytrace as RT
        self.RT = RT
        self.model = model
        self.c = RT.compile_model(model)
        self.cidx = {cell.id: i for i, cell in enumerate(self.c.cells)}
        self.domains: Dict[tuple, Domain] = {}
        self.skipped: Dict[int, str] = dict(self.c.skipped)

    def prog(self, ci) -> List[int]:
        start, n = int(self.c.cinfo[ci, 0]), int(self.c.cinfo[ci, 1])
        return [int(t) for t in self.c.prog[start:start + n]]

    def bad(self, ci) -> bool:
        return bool(self.c.cinfo[ci, self.RT.C_BAD])

    def window(self, prog, f):
        """A program over the compiled primitives, seen from coordinates x where the
        primitives' own are f(x): (kinds, data, program) of its own."""
        kinds, data, index = [], [], {}
        out = []
        for t in prog:
            if t < 0:
                out.append(t)
                continue
            if t not in index:
                k, q = int(self.c.ptype[t]), np.asarray(self.c.pdata[t], float)
                if f is not None:
                    k, q = self.RT.transform_piece(k, q, f[0], f[1])
                index[t] = len(kinds)
                kinds.append(int(k))
                data.append(np.asarray(q, float))
            out.append(index[t])
        return kinds, data, out

    def planes_window(self, U, Cs, f):
        """The inside of planes U·x < C (x: element-local), seen from coordinates x' with
        x = f(x')."""
        kinds, data, out = [], [], []
        for m in range(len(U)):
            k, q = self.RT._plane(np.asarray(U[m], float), float(Cs[m]))
            if f is not None:
                k, q = self.RT.transform_piece(k, q, f[0], f[1])
            kinds.append(int(k))
            data.append(np.asarray(q, float))
            out += [m, -3] if m == 0 else [m, -3, -1]
        return kinds, data, out

    def cells_of(self, u, add, glob):
        """The programs of universe u's cells over the domain's primitives (``glob``: a
        compiled primitive's index there; ``add``: a new one)."""
        progs, ids, lat = [], [], None
        for cell in self.model.universes.get(u, []):
            ci = self.cidx[cell.id]
            if self.bad(ci):
                continue
            if cell.lattice is not None:
                lat = cell.id
                for p in self.lattice_cover(cell, add):
                    progs.append(p)
                    ids.append(cell.id)
                continue
            p = self.prog(ci)
            if p:
                progs.append([glob(t) if t >= 0 else t for t in p])
                ids.append(cell.id)
        return progs, ids, lat

    def lattice_cover(self, cell, add) -> List[list]:
        """What a lattice cell covers in its universe: its fill array (one program for a
        LAT=1 box, one per element for LAT=2); everything when its fill has no array."""
        lat, spec = cell.lattice, cell.fill_spec
        tr = _ab(cell.trcl)

        def plane(n, d):
            k, q = self.RT._plane(np.asarray(n, float), float(d))
            if tr is not None:
                k, q = self.RT.transform_piece(k, q, tr[0], tr[1])
            return add(k, q)
        if spec is None or spec.ranges is None:
            return [[plane([1.0, 0.0, 0.0], -1e30)]]            # x > -1e30: everywhere
        rng = spec.ranges
        if lat.kind == 1:
            prog: list = []
            for q_, n in enumerate(lat.normals):
                a, b = rng[q_]
                lo_ = lat.lows[q_] + a * lat.widths[q_]
                hi_ = lat.lows[q_] + (b + 1) * lat.widths[q_]
                part = [plane(n, lo_), plane(n, hi_), -3, -1]
                prog += part if not prog else part + [-1]
            return [prog]
        out = []
        for i in range(rng[0][0], rng[0][1] + 1):
            for j in range(rng[1][0], rng[1][1] + 1):
                for k in range(rng[2][0], rng[2][1] + 1):
                    t = lat.vectors.T @ np.array([i, j, k], float)
                    prog = []
                    for m in range(len(lat.U)):
                        part = [plane(lat.U[m], lat.C[m] + float(lat.U[m] @ t)), -3]
                        prog += part if not prog else part + [-1]
                    out.append(prog)
        return out

    def visit(self, u, window, lo, hi, inst, count, depth, label) -> None:
        """Universe u seen through ``window`` (None: the check box) within (lo, hi),
        ``count`` times (``inst``: some of them, local → main); then what it fills."""
        key = (u, _sig(window))
        d = self.domains.get(key)
        if d is None:
            kinds, data, index = [], [], {}

            def add(k, q):
                kinds.append(int(k))
                data.append(np.asarray(q, float))
                return len(kinds) - 1

            def glob(t):
                if t not in index:
                    index[t] = add(self.c.ptype[t], self.c.pdata[t])
                return index[t]
            progs, ids, lat = self.cells_of(u, add, glob)
            region = None
            if window is not None:
                base = len(kinds)
                for k_, q_ in zip(window[0], window[1]):
                    add(k_, q_)
                region = [t + base if t >= 0 else t for t in window[2]]
            if region is not None:
                lo, hi = _shrink(kinds, data, region, np.asarray(lo, float),
                                 np.asarray(hi, float))
            d = self.domains[key] = Domain(u, kinds, data, progs, ids, region,
                                           np.asarray(lo, float), np.asarray(hi, float), lat,
                                           [], 0, label)
        lo, hi = d.lo, d.hi
        d.count += count
        d.instances += inst[:max(0, INSTANCES - len(d.instances))]
        if depth > 24:
            return
        for cell in self.model.universes.get(u, []):
            ci = self.cidx[cell.id]
            if self.bad(ci) or cell.fill_spec is None:
                continue
            tr = _ab(cell.trcl)
            if cell.lattice is None:
                v, T = cell.fill_spec.entries[0]
                if v not in self.model.universes or v == u:
                    continue
                f = _then(tr, _ab(T))                    # x_v = f(x_u)
                back = _inv(f)
                clo, chi = _map_box(lo, hi, f)
                kids = [_then(back, p) for p in inst]
                self.visit(v, self.window(self.prog(ci), back), clo, chi, kids, count,
                           depth + 1, f"universe {v} (fills cell {cell.id})")
            else:
                self.lattice_children(cell, lo, hi, inst, count, depth, tr)

    def lattice_children(self, cell, lo, hi, inst, count, depth, tr) -> None:
        """The universes in a lattice's elements: one domain per (universe,
        transformation), seen through element 0."""
        lat, spec = cell.lattice, cell.fill_spec
        Llo, Lhi = _map_box(lo, hi, tr)                  # the box in the lattice's frame
        elo, ehi = _element_box(lat, Llo, Lhi)
        if spec.ranges is not None:
            (i0, i1), (j0, j1), (k0, k1) = spec.ranges
        else:
            P = np.array([[x, y, z] for x in (Llo[0], Lhi[0]) for y in (Llo[1], Lhi[1])
                          for z in (Llo[2], Lhi[2])], float)
            i, j, k, *_ = lat.locate(P[:, 0], P[:, 1], P[:, 2])
            i0, i1, j0, j1 = i.min() - 1, i.max() + 1, j.min() - 1, j.max() + 1
            k0, k1 = k.min() - 1, k.max() + 1
        ii, jj, kk = (a.ravel() for a in np.meshgrid(np.arange(i0, i1 + 1),
                                                    np.arange(j0, j1 + 1),
                                                    np.arange(k0, k1 + 1), indexing="ij"))
        if ii.size > 2_000_000:
            self.skipped[cell.id] = f"lattice cell {cell.id}: too many elements to check"
            return
        e = spec.index(ii, jj, kk)
        t = np.stack([ii, jj, kk], 1).astype(float) @ lat.vectors
        ok = (e >= 0) & np.all(elo + t <= Lhi + 1e-9, 1) & np.all(ehi + t >= Llo - 1e-9, 1)
        groups: Dict[tuple, list] = {}
        for n in np.flatnonzero(ok):
            v, T = spec.entries[int(e[n])]
            if v in (0, cell.universe) or v not in self.model.universes:
                continue
            groups.setdefault((v, 0 if T is None else id(T)), [T, []])[1].append(n)
        back_tr = _inv(tr)
        for (v, _), (T, members) in groups.items():
            fT = _ab(T)                                  # x_v = fT(x_local)
            local_from_v = _inv(fT)
            win = self.planes_window(lat.U, lat.C, local_from_v)
            vlo, vhi = _map_box(elo, ehi, fT)
            kids = []
            pick = members if len(members) <= INSTANCES else \
                [members[int(q)] for q in np.linspace(0, len(members) - 1, INSTANCES)]
            for p in inst[:max(1, INSTANCES // max(1, len(pick)))]:
                for n in pick:
                    shift = (np.eye(3), t[n])
                    f = _then(_then(_then(local_from_v, shift), back_tr), p)
                    kids.append(f if f is not None else (np.eye(3), np.zeros(3)))
            self.visit(v, win, vlo, vhi, kids[:INSTANCES], count * len(members), depth + 1,
                       f"universe {v} (in lattice cell {cell.id})")


def _shrink(kinds, data, region, lo, hi, cap: int = 256, rel: float = 1e-7):
    """The box around the part of (lo, hi) the region's program can hold: along each
    axis, each way, boxes are split only where the extreme could be (at most ``cap`` at a
    time), until it is known within ``rel`` of the box's size — the bound kept is the
    outer one, so the box never cuts the region."""
    pr = C.Problem(kinds, data, [], region, ids=[])
    none = np.zeros(0, np.int64)
    tol = rel * float(np.linalg.norm(hi - lo))
    out_lo, out_hi = lo.copy(), hi.copy()
    for a in range(3):
        for sign in (1.0, -1.0):
            L, H = lo[None], hi[None]
            best = -math.inf                        # sign · coordinate surely in it
            for _ in range(60):
                s = pr.senses(L, H, none, none)
                r = C.run_program(pr.region, s)
                far = np.where(sign > 0, H[:, a], -L[:, a])
                inn = r == C.T
                if inn.any():
                    best = max(best, float(far[inn].max()))
                und = np.flatnonzero((r == C.U) & (far > best + tol))
                if not und.size:
                    L = H = np.zeros((0, 3))
                    break
                und = und[np.argsort(-far[und], kind="stable")[:cap]]
                L, H = C._split(L[und], H[und])
            edge = max([best] + ([float(np.where(sign > 0, H[:, a], -L[:, a]).max())]
                                 if len(L) else []))
            if not math.isfinite(edge):
                continue
            if sign > 0:
                out_hi[a] = min(hi[a], edge + tol)
            else:
                out_lo[a] = max(lo[a], -edge - tol)
    if np.any(out_hi <= out_lo):
        return lo, hi
    return out_lo, out_hi


def _element_box(lat, Llo, Lhi):
    """Element 0's box in the lattice's frame: bounded by its planes; along a direction
    they leave free (a 2-D lattice's axis), by the box (Llo, Lhi)."""
    from scipy.optimize import linprog
    U, Cs = np.asarray(lat.U, float), np.asarray(lat.C, float)
    _, sv, Vt = np.linalg.svd(U)
    free = [Vt[i] for i in range(3) if i >= len(sv) or sv[i] < 1e-9 * max(sv[0], 1.0)]
    A, b = [U], [Cs]
    corners = np.array([[x, y, z] for x in (Llo[0], Lhi[0]) for y in (Llo[1], Lhi[1])
                        for z in (Llo[2], Lhi[2])], float)
    for f in free:
        proj = corners @ f
        A += [f[None], -f[None]]
        b += [np.array([proj.max()]), np.array([-proj.min()])]
    A, b = np.vstack(A), np.concatenate(b)
    lo, hi = np.zeros(3), np.zeros(3)
    for a in range(3):
        c = np.zeros(3)
        c[a] = 1.0
        r1 = linprog(c, A_ub=A, b_ub=b, bounds=[(None, None)] * 3, method="highs")
        r2 = linprog(-c, A_ub=A, b_ub=b, bounds=[(None, None)] * 3, method="highs")
        if not (r1.success and r2.success):
            return Llo, Lhi
        lo[a], hi[a] = r1.x[a], r2.x[a]
    pad = 1e-9 * max(1.0, float(np.abs(np.r_[lo, hi]).max()))
    return lo - pad, hi + pad


def domains(model, box) -> Tuple[List[Domain], Dict[int, str]]:
    """Every universe where it is used, from the real world (inside ``box``) down."""
    b = _Builder(model)
    lo, hi = np.array(box[0::2], float), np.array(box[1::2], float)
    b.visit(0, None, lo, hi, [(np.eye(3), np.zeros(3))], 1, 0, "the real world")
    return list(b.domains.values()), b.skipped


# ============================================================================ one domain
def check_domain(d: Domain, h_min: float, max_boxes: int = MAX_BOXES,
                 deadline: Optional[float] = None,
                 cancel: Optional[Callable[[], bool]] = None,
                 report: Optional[Callable[[int, int], None]] = None) -> DomainResult:
    """Every box of the domain decided (fine, a gap, an overlap), confirmed along lines,
    or split while it could hold a problem not confirmed yet (see the module's doc)."""
    pr = C.Problem(d.kinds, d.data, d.progs, d.region, ids=d.ids)
    lo, hi = d.lo[None].astype(float), d.hi[None].astype(float)
    n = len(pr.cells)
    pk, pb = np.arange(n), np.zeros(n, np.int64)
    found: Dict[int, Found] = {}
    unres, unres_n, unres_at = 0.0, 0, None
    nboxes = level = 0
    stopped = ""
    prev: Dict[int, float] = {}
    min_len = 1e-9 * float(np.linalg.norm(d.hi - d.lo))
    while lo.shape[0]:
        N = lo.shape[0]
        nboxes += N
        if report is not None:
            report(level, nboxes)
        s = pr.senses(lo, hi, pk, pb)
        key, vals = pr.judge(s, pk, pb, N)
        und = np.flatnonzero(key == C.UND)
        if und.size:
            key[und] = C._shannon(pr, s, pk, pb, vals, und, lo, hi)
        v = np.prod(hi - lo, axis=1)
        bad = np.flatnonzero((key != 0) & (key != C.UND))
        for kk in np.unique(key[bad]):
            sel = bad[key[bad] == kk]
            f = found.setdefault(int(kk), Found())
            f.vol += float(v[sel].sum())
            room = BOXES_KEPT - len(f.boxes)
            if room > 0:
                f.boxes += [(lo[i].copy(), hi[i].copy()) for i in sel[:room]]
        und = np.flatnonzero(key == C.UND)
        if not und.size:
            break
        isund = np.zeros(N, bool)
        isund[und] = True
        m = isund[pb] & (vals != C.F)
        pk, pb = pk[m], pb[m]
        ln = C.lines(pr, lo, hi, s, pk, pb, und, min_len)
        for kk, got in ln.pieces.items():
            if kk == 0:
                continue
            f = found.setdefault(int(kk), Found())
            room = MAX_PIECES - len(f.pieces)
            f.pieces += [(a, b) for a, b in got[:max(0, room)]]
        for kk in np.unique(ln.key):
            if kk != 0:
                found.setdefault(int(kk), Found())
        # each problem's volume if no box were split further; settled when it hardly
        # moved since the last level
        settled = set()
        for kk, f in found.items():
            e = f.vol + float(ln.vol[ln.key == kk].sum())
            p_ = prev.get(kk)
            if p_ is not None and abs(e - p_) <= VOL_TOL * max(e, 1e-300):
                settled.add(kk)
            prev[kk] = e
        # split what could still hold a problem not confirmed yet, or whose volume
        # isn't settled
        need = ln.skipped.copy()
        open_ = (ln.pkey != 0) & ~np.isin(ln.pkey, list(settled))
        need[ln.pbox[open_]] = True
        size = (hi[und] - lo[und]).max(1)
        late = (deadline is not None and time.monotonic() > deadline) or \
            (cancel is not None and cancel())
        full = nboxes + 8 * int(need.sum()) > max_boxes
        if late or full:
            stopped = "out of time" if late else "box budget spent"
        stop = need & ((size < 2 * h_min) | late | full)
        go = need & ~stop
        kept = ~go[ln.box]                       # boxes not split: their lines' volumes
        for kk in np.unique(ln.key[kept]):
            if kk != 0:
                found[int(kk)].vol += float(ln.vol[kept & (ln.key == kk)].sum())
        if stop.any():
            unres += float(v[und[stop]].sum())
            unres_n += int(stop.sum())
            if unres_at is None:
                i = und[np.flatnonzero(stop)[0]]
                unres_at = (lo[i] + hi[i]) / 2
        if not go.any():
            break
        idx = und[go]
        keep = np.zeros(N, bool)
        keep[idx] = True
        m = keep[pb]
        lo, hi, pk, pb = C.split(lo, hi, idx, pk[m], pb[m])
        level += 1
    return DomainResult(found, unres, unres_n, unres_at, nboxes, level, stopped)


# ============================================================================ the deck
def check(text: str, budget: float = 600.0,
          progress: Optional[Callable[[str], None]] = None,
          cancel: Optional[Callable[[], bool]] = None) -> Report:
    """The full check of the deck's geometry (see the module's doc)."""
    from ..siblings import ensure_path
    ensure_path()
    from mcnpcsg import MCNPModel
    t0 = time.monotonic()
    model = MCNPModel.from_string((text or "") + "\n")
    box = _box(model)
    doms, skipped = domains(model, box)
    doms = [d for d in doms if d.progs]
    scale = float(np.linalg.norm(np.subtract(box[1::2], box[0::2])))
    h_min = H_REL * scale
    deadline = t0 + budget
    found: Dict[tuple, Problem] = {}
    unres, unres_n, unres_at, nboxes = 0.0, 0, None, 0
    stopped = ""
    for n, d in enumerate(doms):
        if cancel is not None and cancel():
            stopped = "stopped"
            break
        if time.monotonic() > deadline:
            stopped = f"stopped after {budget:g} s"
            break
        def said(level, boxes, d=d, n=n, before=nboxes):
            if progress is not None and (level == 0 or level % 2 == 0):
                progress(f"{d.label} ({n + 1} of {len(doms)}) · {before + boxes:,} boxes")
        res = check_domain(d, h_min, MAX_BOXES, deadline, cancel, said)
        nboxes += res.boxes
        if res.unresolved_n:
            unres += res.unresolved * d.count
            unres_n += res.unresolved_n
            if unres_at is None and d.instances and res.unresolved_at is not None:
                A, b = d.instances[0]
                unres_at = tuple(float(x) for x in A @ res.unresolved_at + b)
        for key, f in res.found.items():
            p = _confirm(model, d, key, f)
            if p is None:
                continue
            old = found.get(p.key)
            if old is None:
                found[p.key] = p
            else:
                old.volume += p.volume
                old.pieces = (old.pieces + p.pieces)[:MAX_PIECES]
                old.thinnest = min(old.thinnest, p.thinnest)
    probs = sorted(found.values(), key=lambda p: (-p.volume, p.kind, p.cells))
    kinds = _kinds()
    t_shell = time.monotonic()
    for p in probs[:SHELLS]:
        if (cancel is not None and cancel()) or time.monotonic() - t_shell > SHELL_SECONDS:
            break
        p.shell = shell(model, p, kinds, box)
    rep = Report(probs, 0, 0, time.monotonic() - t0, box, nboxes, skipped, stopped)
    rep.method = "full"
    rep.unresolved, rep.unresolved_n, rep.unresolved_at = unres, unres_n, unres_at
    rep.domains = len(doms)
    return rep


def _kinds():
    from mcnpcsg.evaluate import WHY_GAP, WHY_LATTICE, WHY_MISSING, WHY_OVERLAP
    return {WHY_OVERLAP: "overlap", WHY_GAP: "gap", WHY_LATTICE: "lattice",
            WHY_MISSING: "missing"}


def _confirm(model, d: Domain, key: int, f: Found) -> Optional[Problem]:
    """The domain's problem as the real world sees it: its points carried through the
    domain's instances and located (Classifier); None when no instance reaches it."""
    from mcnpcsg.evaluate import WHY_GAP, WHY_LATTICE, WHY_OVERLAP, Classifier
    if key == C.GAP:
        kind, cells = ("lattice", (d.lattice,)) if d.lattice is not None else ("gap", ())
    else:
        kind, cells = "overlap", tuple(sorted(C.overlap_cells(key)))
    pts = [(a + b) / 2 for a, b in f.boxes[:24]] + [(a + b) / 2 for a, b in f.pieces[:24]]
    if not pts or not d.instances:
        return None
    L = np.array(pts, float)
    inst = d.instances
    P = np.concatenate([L @ A.T + b for A, b in inst])
    clf = Classifier(model)
    clf.run(P[:, 0], P[:, 1], P[:, 2])
    if kind == "gap":
        hit = (clf.why == WHY_GAP) & (clf.where == d.universe)
    elif kind == "lattice":
        hit = (clf.why == WHY_LATTICE) & (clf.pair[:, 0] == d.lattice)
    else:
        hit = (clf.why == WHY_OVERLAP) & (clf.where == d.universe)
    hit = hit.reshape(len(inst), len(pts))
    reach = hit.any(1)
    if not reach.any():
        return None
    p = Problem(kind, d.universe, cells)
    p.volume = f.vol * d.count * float(reach.mean())
    first = int(np.flatnonzero(reach)[0])
    j = int(np.flatnonzero(hit[first])[0])
    p.where = tuple(float(x) for x in P[first * len(pts) + j])
    # about how thin: the smallest side of the box around what was found of it (the
    # pieces and boxes themselves are cut at the boxes' faces)
    ends = np.array([q for a, b in f.pieces for q in (a, b)] +
                    [q for lo, hi in f.boxes for q in (lo, hi)], float)
    side = ends.max(0) - ends.min(0)
    p.thinnest = float(side.min())
    p.longest = float(side.max())
    segs = [(a, b) for a, b in f.pieces] + [(lo, hi) for lo, hi in f.boxes]
    for i in np.flatnonzero(reach)[:6]:
        A, b = inst[i]
        for a, c in segs:
            if len(p.pieces) >= MAX_PIECES:
                break
            p.pieces.append((tuple(float(x) for x in A @ a + b),
                             tuple(float(x) for x in A @ c + b)))
    p.found = "full"
    return p


# ============================================================================ both checks
def merge(quick: Report, full: Report) -> Tuple[Report, List[Problem]]:
    """The line check's report with the full check's: problems both found keep the line
    check's pieces and take the full check's volume; those only the full check found are
    added (and returned: what the lines missed)."""
    quick = copy.deepcopy(quick)                 # (the line check's report stays as it was)
    have = {p.key: p for p in quick.problems}
    new = []
    for p in full.problems:
        q = have.get(p.key)
        if q is None:
            new.append(p)
            continue
        q.volume = p.volume
        q.found = "both"
        if q.shell is None:
            q.shell = p.shell
        q.pieces = (q.pieces + p.pieces)[:MAX_PIECES]
    probs = sorted(list(have.values()) + new, key=lambda p: (-p.volume, p.kind, p.cells))
    out = Report(probs, quick.lines, quick.asked, quick.seconds, quick.box, quick.pieces,
                 {**quick.skipped, **full.skipped}, quick.stopped)
    out.method = "both"
    out.full_seconds = full.seconds
    out.full_stopped = full.stopped
    out.unresolved, out.unresolved_n = full.unresolved, full.unresolved_n
    out.unresolved_at = full.unresolved_at
    out.domains = full.domains
    out.new = [p.key for p in new]
    return out, new


def run(report, text: str, budget: float = 600.0):
    """The full check as a job in its own process (``jobs.start_process``)."""
    return check(text, budget=budget, progress=report)
