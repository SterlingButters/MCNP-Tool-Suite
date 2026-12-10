"""The deck's geometry: cells (U, FILL, LAT, TRCL, LIKE BUT), universes and the
model built from a deck."""
from __future__ import annotations

import math
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional, Set, Tuple, Union

import numpy as np

from .cards import _KEY_RE, _PARAM_START, _SURF_ID, _cards, _to_float, parse_floats, split_input
from .common import MCNPParseError, Unsupported
from .expr import _parse_geometry, ast_refs
from .surfaces import Surface, Transform, _make_transform, _transform_values, build_surface

if TYPE_CHECKING:                                   # annotations only
    from .evaluate import Location
    from .lattice import _Lattice



@dataclass(eq=False)
class FillSpec:
    """A FILL keyword: one universe (``ranges is None``) or a lattice fill array.

    ``entries`` holds ``(universe, transform or None)``; for an array they are
    in MCNP order (i varies fastest, then j, then k).
    """
    ranges: Optional[Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]]
    entries: List[Tuple[int, Optional["Transform"]]]

    @property
    def is_array(self) -> bool:
        return self.ranges is not None

    def index(self, i: np.ndarray, j: np.ndarray, k: np.ndarray) -> np.ndarray:
        """Entry index for lattice element (i, j, k); -1 outside the array."""
        if self.ranges is None:
            return np.zeros(np.shape(i), np.int64)
        (i0, i1), (j0, j1), (k0, k1) = self.ranges
        ni, nj = i1 - i0 + 1, j1 - j0 + 1
        ok = (i >= i0) & (i <= i1) & (j >= j0) & (j <= j1) & (k >= k0) & (k <= k1)
        flat = (i - i0) + ni * ((j - j0) + nj * (k - k0))
        return np.where(ok, flat, -1).astype(np.int64)


@dataclass(eq=False)
class Cell:
    """A cell card as read: material, density, geometry (text and expression), parameters, and
    its place in repeated structures (U, FILL, LAT, TRCL, LIKE n BUT)."""
    id: int
    mat: int = 0
    density: Optional[float] = None
    geometry: str = ""
    ast: Optional[tuple] = field(default=None, repr=False)
    params: Dict[str, str] = field(default_factory=dict)
    importance: Dict[str, float] = field(default_factory=dict)
    universe: int = 0                      # U= (0 = the real world)
    fill: int = 0                          # universe of a single FILL (0 = none / array)
    fill_spec: Optional[FillSpec] = field(default=None, repr=False)
    lat: int = 0                           # LAT= (0, 1 or 2)
    trcl: Optional["Transform"] = field(default=None, repr=False)
    lattice: Optional["_Lattice"] = field(default=None, repr=False)
    like: Optional[int] = None
    error: Optional[str] = None
    line: int = 0

    @property
    def is_void(self) -> bool:
        return self.mat == 0

    @property
    def is_filled(self) -> bool:
        return self.fill_spec is not None

    @property
    def dead(self) -> bool:
        """True when the importance says particles never enter this cell."""
        imp = self.importance
        if "n" in imp:
            return imp["n"] == 0
        return bool(imp) and all(v == 0 for v in imp.values())


def _parse_params(text: str) -> Dict[str, str]:
    """Cell parameters as {keyword: value text}; a leading '*' is kept (*FILL, *TRCL)."""
    out: Dict[str, str] = {}
    ms = list(_KEY_RE.finditer(text))
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        out[(m.group(1) or m.group(2)).lower()] = text[m.end():end].strip()
    return out


def _param(params: Dict[str, str], key: str) -> Tuple[Optional[str], bool]:
    """(value, starred) for KEY or *KEY."""
    if "*" + key in params:
        return params["*" + key], True
    if key in params:
        return params[key], False
    return None, False


_PAREN_TOK = re.compile(r"\(|\)|[^\s()]+")


def _transform_from_group(vals: List[float], star: bool, transforms: Dict[int, "Transform"],
                          tr_errors: Dict[int, str], what: str) -> Optional["Transform"]:
    """A '(...)' transformation: a TR number, or explicit values."""
    if len(vals) == 1:
        n = int(round(vals[0]))
        if n == 0:
            return None
        if n not in transforms:
            raise MCNPParseError(tr_errors.get(n, f"{what} uses TR{n}, which is not defined"))
        return transforms[n]
    return _make_transform(vals, degrees=star)


def _parse_fill(text: str, star: bool, transforms, tr_errors) -> FillSpec:
    """FILL value: ``u``, ``u (n)``, ``u (o1 o2 o3 ...)`` or an array
    ``i1:i2 j1:j2 k1:k2 u u (tr) u ...`` (with nR repeats)."""
    toks = _PAREN_TOK.findall(text)
    if not toks:
        raise MCNPParseError("FILL has no value")
    pos = 0
    ranges = None
    if re.fullmatch(r"-?\d+:-?\d+", toks[0]):
        rr = []
        while pos < len(toks) and re.fullmatch(r"-?\d+:-?\d+", toks[pos]):
            a, b = (int(v) for v in toks[pos].split(":"))
            if b < a:
                raise MCNPParseError(f"FILL range {toks[pos]} is empty")
            rr.append((a, b))
            pos += 1
        if len(rr) != 3:
            raise MCNPParseError("a FILL array needs three index ranges (i1:i2 j1:j2 k1:k2)")
        ranges = tuple(rr)
    entries: List[Tuple[int, Optional[Transform]]] = []
    while pos < len(toks):
        t = toks[pos]
        if t == "(":
            end = toks.index(")", pos) if ")" in toks[pos:] else -1
            if end < 0:
                raise MCNPParseError("FILL has an unclosed '('")
            if not entries:
                raise MCNPParseError("FILL transformation without a universe")
            vals = _transform_values(toks[pos + 1:end], "FILL transformation")
            u, _ = entries[-1]
            entries[-1] = (u, _transform_from_group(vals, star, transforms, tr_errors, "FILL"))
            pos = end + 1
            continue
        m = re.fullmatch(r"(\d*)[rR]", t)
        if m:
            if not entries:
                raise MCNPParseError(f"FILL '{t}' has nothing to repeat")
            entries.extend([entries[-1]] * int(m.group(1) or 1))
        elif re.fullmatch(r"[+-]?\d+", t):
            entries.append((abs(int(t)), None))
        else:
            raise MCNPParseError(f"cannot read FILL entry '{t}'")
        pos += 1
    if ranges is None:
        if len(entries) != 1:
            raise MCNPParseError("FILL with several universes needs index ranges (i1:i2 j1:j2 k1:k2)")
    else:
        need = 1
        for a, b in ranges:
            need *= b - a + 1
        if len(entries) != need:
            raise MCNPParseError(f"FILL array has {len(entries)} entries, its ranges need {need}")
    return FillSpec(ranges, entries)


def _parse_trcl(text: str, star: bool, transforms, tr_errors) -> Optional["Transform"]:
    toks = [t for t in _PAREN_TOK.findall(text) if t not in "()"]
    vals = _transform_values(toks, "TRCL")
    if not vals:
        raise MCNPParseError("TRCL has no value")
    return _transform_from_group(vals, star, transforms, tr_errors, "TRCL")


_M_CARD = re.compile(r"^ {0,4}[mM](\d+)(?=\s|$)")


def _material_names(block) -> Dict[int, str]:
    """Material names as the deck gives them: the M card's ``$`` comment, else a comment
    line directly above it."""
    from .cards import _COMMENT_RE
    out: Dict[int, str] = {}
    prev = ""
    for _, raw in block:
        mm = _M_CARD.match(raw)
        if mm:
            name = raw.split("$", 1)[1].strip() if "$" in raw else ""
            if not name and _COMMENT_RE.match(prev):
                name = prev.strip()[1:].strip()
            if name:
                out[int(mm.group(1))] = name
        prev = raw
    return out


class MCNPModel:
    """Parsed MCNP geometry: ``cells``, ``surfaces``, ``transforms``, ``materials``."""

    def __init__(self) -> None:
        self.title = ""
        self.cells: "OrderedDict[int, Cell]" = OrderedDict()
        self.surfaces: Dict[int, Surface] = {}
        self.transforms: Dict[int, Transform] = {}
        self.materials: Dict[int, str] = {}
        self.material_names: Dict[int, str] = {}     # see _material_names
        self.universes: "OrderedDict[int, List[Cell]]" = OrderedDict()
        self.warnings: List[str] = []
        self.data_cards: List[Tuple[int, str]] = []  # (line, card) of the data block
        self._tr_errors: Dict[int, str] = {}

    def transform(self, n: int) -> "Transform":
        """TRn (or *TRn) as a Transform; MCNPParseError when the deck has none or it
        can't be read."""
        if n in self.transforms:
            return self.transforms[n]
        raise MCNPParseError(self._tr_errors.get(n) or f"TR{n} is not in the deck")

    def fmesh_transforms(self) -> Dict[int, int]:
        """{FMESH tally number: n} for the FMESH cards with ``TR = n`` (§5.11.2, Detail 8:
        the mesh is given in TRn's auxiliary system, as a surface with TRn is)."""
        out: Dict[int, int] = {}
        for _no, card in self.data_cards:
            mh = re.match(r"(?i)\s*fmesh(\d+)(?::\S+)?\s", card + " ")
            mt = re.search(r"(?i)(?:^|\s)tr\s*=?\s*(\d+)\b", card[mh.end():]) if mh else None
            if mt:
                out[int(mh.group(1))] = int(mt.group(1))
        return out

    def material_label(self, mat: int, unnamed: str = "m{}") -> str:
        """The material's name (``material_names``), else ``unnamed`` with its number."""
        return self.material_names.get(mat) or unnamed.format(mat)

    @property
    def has_universes(self) -> bool:
        return any(c.is_filled for c in self.cells.values())

    @property
    def has_lattices(self) -> bool:
        return any(c.lat for c in self.cells.values())

    # -- construction -------------------------------------------------------
    @classmethod
    def from_file(cls, path: Union[str, Path]) -> "MCNPModel":
        return cls.from_string(Path(path).read_text(errors="replace"),
                               folder=str(Path(path).resolve().parent))

    @classmethod
    def from_string(cls, text: str, folder: Optional[str] = None) -> "MCNPModel":
        """The deck's model; READ cards bring in their files (``reads.expand``: relative
        to ``folder``, else ``reads.FOLDER``)."""
        from . import reads
        m = cls()
        text, notes = reads.expand(text, folder)
        title, cell_lines, surf_lines, data_lines = split_input(text)
        m.title = title.strip()
        data_cards = _cards(data_lines)
        m.data_cards = list(data_cards)
        m._parse_data(data_cards)
        m.material_names = _material_names(data_lines)
        for no, card in _cards(surf_lines):
            m._parse_surface(no, card)
        for no, card in _cards(cell_lines):
            m._parse_cell(no, card)
        m._resolve_like()
        m._apply_data_importances(data_cards)
        m._apply_cell_data_cards(data_cards)
        m._add_trcl_surfaces()
        m._build_universes()
        m._collect_warnings()
        m.warnings[:0] = notes
        return m

    # -- cell parameters -------------------------------------------------------
    def _apply_params(self, cell: Cell) -> None:
        """Derive importance, U, LAT, FILL and TRCL from the raw parameter strings."""
        cell.importance = {}
        for key, val in cell.params.items():
            if key.startswith("imp:"):
                parts = key[4:].split(",")
                vals = parse_floats(val.split(), f"cell {cell.id} {key}")
                if not vals:
                    continue
                for i, pn in enumerate(parts):
                    cell.importance[pn] = vals[i] if len(vals) == len(parts) else vals[0]
        p = cell.params
        if "u" in p:
            m = re.match(r"\s*([+-]?\d+)\s*$", p["u"])
            if not m:
                raise MCNPParseError(f"cannot read U={p['u']}")
            cell.universe = abs(int(m.group(1)))      # U=-n is an MCNP speed hint
        if "lat" in p:
            m = re.match(r"\s*(\d+)\s*$", p["lat"])
            if not m or int(m.group(1)) not in (1, 2):
                raise MCNPParseError(f"LAT must be 1 or 2, got '{p['lat']}'")
            cell.lat = int(m.group(1))
        text, star = _param(p, "fill")
        if text is not None:
            spec = _parse_fill(text, star, self.transforms, self._tr_errors)
            self._set_fill(cell, spec)
        text, star = _param(p, "trcl")
        if text is not None:
            cell.trcl = _parse_trcl(text, star, self.transforms, self._tr_errors)

    @staticmethod
    def _set_fill(cell: Cell, spec: Optional[FillSpec]) -> None:
        if spec is not None and not spec.is_array and spec.entries[0][0] == 0 \
                and spec.entries[0][1] is None:
            spec = None                                  # FILL=0: not filled
        cell.fill_spec = spec
        cell.fill = spec.entries[0][0] if spec is not None and not spec.is_array else 0

    def _apply_cell_data_cards(self, cards) -> None:
        """U, LAT, FILL and TRCL given as data cards (one entry per cell, nR / nJ allowed)."""
        cells = list(self.cells.values())
        for no, card in cards:
            m = re.match(r"(?i)^(\*?)(u|lat|fill|trcl)\s+(.*)$", card)
            if not m:
                continue
            star, key, body = bool(m.group(1)), m.group(2).lower(), m.group(3)
            try:
                entries = self._data_entries(body)
                if len(entries) != len(cells):
                    raise MCNPParseError(f"{len(entries)} entries for {len(cells)} cells")
                for cell, (tok, group) in zip(cells, entries):
                    if tok is None or cell.error:
                        continue                         # J: keep the default
                    if key in cell.params or "*" + key in cell.params:
                        self.warnings.append(f"cell {cell.id}: {key.upper()} given on both the "
                                             "cell card and a data card; the cell card wins")
                        continue
                    v = int(tok)
                    if key == "u":
                        cell.universe = abs(v)
                    elif key == "lat":
                        if v not in (0, 1, 2):
                            raise MCNPParseError(f"LAT entry {v} for cell {cell.id}")
                        cell.lat = v
                    elif key == "fill":
                        tr = None if group is None else _transform_from_group(
                            group, star, self.transforms, self._tr_errors, "FILL")
                        self._set_fill(cell, FillSpec(None, [(abs(v), tr)]))
                    else:                                # trcl: a TR number per cell
                        if group is not None:
                            raise MCNPParseError("explicit transformations on a TRCL data card "
                                                 "are not supported; use TRn numbers")
                        cell.trcl = _transform_from_group([float(v)], star, self.transforms,
                                                          self._tr_errors, "TRCL")
            except (MCNPParseError, ValueError) as e:
                self.warnings.append(f"line {no}: {key.upper()} data card ignored ({e})")

    @staticmethod
    def _data_entries(body: str) -> List[Tuple[Optional[str], Optional[List[float]]]]:
        """Per-cell entries of a cell-parameter data card: (token or None for J, paren group)."""
        out: List[Tuple[Optional[str], Optional[List[float]]]] = []
        toks = _PAREN_TOK.findall(body)
        i = 0
        while i < len(toks):
            t = toks[i]
            if t == "(":
                end = toks.index(")", i)
                if not out or out[-1][0] is None:
                    raise MCNPParseError("transformation without an entry")
                out[-1] = (out[-1][0], parse_floats(toks[i + 1:end], "data card"))
                i = end + 1
                continue
            mj = re.fullmatch(r"(\d*)[jJ]", t)
            mr = re.fullmatch(r"(\d*)[rR]", t)
            if mj:
                out.extend([(None, None)] * int(mj.group(1) or 1))
            elif mr:
                if not out:
                    raise MCNPParseError(f"'{t}' has nothing to repeat")
                out.extend([out[-1]] * int(mr.group(1) or 1))
            elif re.fullmatch(r"[+-]?\d+", t):
                out.append((t, None))
            else:
                raise MCNPParseError(f"cannot read entry '{t}'")
            i += 1
        return out

    # -- universes, fills and lattices -----------------------------------------------
    def _build_universes(self) -> None:
        self.universes = OrderedDict()
        for c in self.cells.values():
            self.universes.setdefault(c.universe, []).append(c)
        self.universes.setdefault(0, [])
        for c in self.cells.values():
            if c.error:
                continue
            if c.lat and c.fill_spec is None:
                self.warnings.append(f"cell {c.id}: lattice without FILL (MCNP6 rejects this); "
                                     "every element is drawn as the lattice cell's own material")
                c.fill_spec = FillSpec(None, [(c.universe, None)])
            spec = c.fill_spec
            if spec is None:
                continue
            if spec.is_array and not c.lat:
                c.error = "a FILL array needs a lattice cell (LAT=1 or 2)"
                continue
            if not c.lat:
                v = spec.entries[0][0]
                if v == c.universe:
                    c.error = f"cell is filled with its own universe {v}"
                elif v not in self.universes:
                    c.error = f"FILL references universe {v}, which has no cells"
                continue
            missing = sorted({v for v, _ in spec.entries
                              if v not in (0, c.universe) and v not in self.universes})
            if missing:
                self.warnings.append(f"lattice cell {c.id}: FILL references universe(s) {missing} "
                                     "with no cells; those elements are drawn as undefined")
            try:
                from .lattice import _Lattice
                c.lattice = _Lattice(self, c)
            except (Unsupported, MCNPParseError) as e:
                c.error = f"lattice: {e}"
        self._check_universe_cycles()

    def _add_trcl_surfaces(self) -> None:
        """The surfaces MCNP generates for a cell with TRCL (§5.5.4 Detail 1): surface s
        of cell c, moved by the cell's transformation, is surface s + 1000 c, and other
        cells (and tallies) may use that number.  A surface the deck itself defines with
        that number is kept."""
        import dataclasses
        for c in self.cells.values():
            if c.trcl is not None and c.fill_spec is not None and any(
                    t is not None for _, t in c.fill_spec.entries):
                # §5.5.5.3 Detail 1 says only that the universe inherits the cell's TRCL
                # when the FILL has no transformation; with both, ours is applied inside
                # the TRCL'd frame (the two composed).
                self.warnings.append(
                    f"cell {c.id} has a TRCL and a FILL transformation: drawn with both "
                    "(the FILL's applied inside the cell's TRCL frame); check it in MCNP's "
                    "plotter if the contents look misplaced")
            if c.trcl is None or c.ast is None or c.id > 999999:
                continue
            refs, crefs = set(), set()
            ast_refs(c.ast, refs, crefs)
            for sid in refs:
                gid = sid + 1000 * c.id
                s = self.surfaces.get(sid)
                if sid >= 1000 or s is None or gid in self.surfaces:
                    continue
                t, own = c.trcl, s.transform
                if own is None:
                    moved = Transform(t.A.copy(), t.b.copy())
                else:                                # into the cell's frame, then the surface's
                    moved = Transform(own.A @ t.A, own.A @ t.b + own.b)
                self.surfaces[gid] = dataclasses.replace(s, id=gid, transform=moved, tr=None)

    def _fills_of(self, c: Cell) -> Set[int]:
        if c.fill_spec is None or c.error:
            return set()
        return {v for v, _ in c.fill_spec.entries
                if v not in (0, c.universe) and v in self.universes}

    def _check_universe_cycles(self) -> None:
        state: Dict[int, int] = {}               # 1 = on the stack, 2 = done

        def visit(u: int, chain: Tuple[int, ...]) -> None:
            state[u] = 1
            for c in self.universes.get(u, []):
                for v in self._fills_of(c):
                    if state.get(v) == 1:
                        loop = " -> ".join(str(x) for x in chain + (u, v))
                        c.error = f"universe nesting is circular ({loop})"
                    elif v not in state:
                        visit(v, chain + (u,))
            state[u] = 2

        for u in list(self.universes):
            if u not in state:
                visit(u, ())

    def _cells_leading_to(self, targets: Set[int]) -> Set[int]:
        """The target cells plus every cell that (transitively) contains one of them."""
        good = {self.cells[t].universe for t in targets if t in self.cells}
        changed = True
        while changed:
            changed = False
            for c in self.cells.values():
                if c.universe not in good and self._fills_of(c) & good:
                    good.add(c.universe)
                    changed = True
        return set(targets) | {c.id for c in self.cells.values() if self._fills_of(c) & good}


    def locate(self, x: float, y: float, z: float) -> "Location":
        """Which cell is at (x, y, z)?  See the module-level ``locate``."""
        from .evaluate import locate
        return locate(self, x, y, z)

    def used_universes(self) -> Set[int]:
        """Universes reachable from the real world (universe 0)."""
        seen, todo = {0}, [0]
        while todo:
            u = todo.pop()
            for c in self.universes.get(u, []):
                for v in self._fills_of(c):
                    if v not in seen:
                        seen.add(v)
                        todo.append(v)
        return seen

    # -- data block ---------------------------------------------------------
    def _parse_data(self, cards) -> None:
        for no, card in cards:
            head = card.split(None, 1)[0].lower()
            rest = card.split()[1:]
            mt = re.fullmatch(r"(\*?)tr(\d+)", head)
            if mt:
                n = int(mt.group(2))
                try:
                    self.transforms[n] = _make_transform(
                        _transform_values(rest, f"line {no} TR{n}"), degrees=bool(mt.group(1)))
                except MCNPParseError as e:
                    self._tr_errors[n] = f"TR{n}: {e}"
                continue
            mm = re.fullmatch(r"m(\d+)", head)
            if mm:
                self.materials[int(mm.group(1))] = " ".join(rest)

    def _apply_data_importances(self, cards) -> None:
        cells = list(self.cells.values())
        for no, card in cards:
            m = re.match(r"(?i)^imp:([a-z#,]+)\s+(.*)$", card)
            if not m:
                continue
            parts = m.group(1).lower().split(",")
            try:
                vals = parse_floats(m.group(2).split(), f"line {no} IMP")
            except MCNPParseError as e:
                self.warnings.append(str(e))
                continue
            if len(vals) != len(cells):
                self.warnings.append(
                    f"line {no}: IMP card has {len(vals)} values for {len(cells)} cells; ignored")
                continue
            for cell, v in zip(cells, vals):
                for pn in parts:
                    cell.importance.setdefault(pn, v)

    # -- surfaces -----------------------------------------------------------
    def _parse_surface(self, no: int, card: str) -> None:
        toks = card.split()
        m = _SURF_ID.match(toks[0])
        if not m:
            raise MCNPParseError(f"line {no}: bad surface number '{toks[0]}'")
        reflect, sid = m.group(1), int(m.group(2))
        if sid in self.surfaces:
            raise MCNPParseError(f"line {no}: surface {sid} is defined twice")
        rest = toks[1:]
        tr = None
        if rest and re.fullmatch(r"[+-]?\d+", rest[0]):
            tr = int(rest[0])
            rest = rest[1:]
        if not rest:
            raise MCNPParseError(f"line {no}: surface {sid} has no type")
        kind = rest[0].lower()
        s = Surface(id=sid, kind=kind, params=[], tr=tr, reflect=reflect, line=no)
        self.surfaces[sid] = s
        try:
            s.params = parse_floats(rest[1:], f"line {no} surface {sid}")
            s.pieces, s.facets, s.macro, s.extent = build_surface(kind, s.params)
        except (MCNPParseError, Unsupported) as e:
            s.error = str(e)
            return
        if tr is not None:
            if tr < 0:
                s.periodic, s.tr = -tr, None      # periodic with surface -tr: the same plane
            elif tr in self.transforms:
                s.transform = self.transforms[tr]
            else:
                s.error = self._tr_errors.get(tr, f"transformation TR{tr} is not defined")

    # -- cells --------------------------------------------------------------
    def _parse_cell(self, no: int, card: str) -> None:
        toks = card.split()
        if not re.fullmatch(r"\d+", toks[0]):
            raise MCNPParseError(f"line {no}: bad cell number '{toks[0]}'")
        cid = int(toks[0])
        if cid in self.cells:
            raise MCNPParseError(
                f"line {no}: cell {cid} is defined twice (is a blank line missing "
                "between the cell block and the surface block?)")
        cell = Cell(id=cid, line=no)
        self.cells[cid] = cell
        try:
            if len(toks) < 3:
                raise MCNPParseError("too few entries")
            if toks[1].lower() == "like":
                if len(toks) < 4 or toks[3].lower() != "but":
                    raise MCNPParseError("expected 'LIKE n BUT'")
                cell.like = int(toks[2])
                cell.params = _parse_params(" ".join(toks[4:]))
                return
            cell.mat = int(toks[1])
            idx = 2
            if cell.mat != 0:
                cell.density = _to_float(toks[2], f"cell {cid} density")
                idx = 3
            geo = []
            while idx < len(toks) and not _PARAM_START.match(toks[idx]):
                geo.append(toks[idx])
                idx += 1
            cell.geometry = " ".join(geo)
            cell.params = _parse_params(" ".join(toks[idx:]))
            cell.ast = _parse_geometry(cell.geometry)
            self._apply_params(cell)
        except (MCNPParseError, ValueError) as e:
            cell.error = f"line {no}: {e}"

    def _resolve_like(self) -> None:
        def resolve(cell: Cell, stack: Tuple[int, ...]) -> None:
            if cell.like is None or cell.ast is not None or cell.error:
                return
            base = self.cells.get(cell.like)
            if base is None or cell.like in stack or cell.id in stack:
                cell.error = f"LIKE {cell.like}: cell missing or circular"
                return
            resolve(base, stack + (cell.id,))
            if base.error or base.ast is None:
                cell.error = f"LIKE {cell.like}: base cell unusable ({base.error})"
                return
            own = dict(cell.params)
            inherited = dict(base.params)
            for key in list(own):                 # FILL in own replaces *FILL in base, etc.
                bare = key.lstrip("*")
                inherited.pop(bare, None)
                inherited.pop("*" + bare, None)
            cell.params = {**inherited, **own}
            cell.mat, cell.density = base.mat, base.density
            cell.geometry, cell.ast = base.geometry, base.ast
            try:
                if "mat" in own:
                    cell.mat = int(own["mat"].split()[0])
                if "rho" in own:
                    cell.density = _to_float(own["rho"].split()[0], f"cell {cell.id} rho")
                self._apply_params(cell)
            except (MCNPParseError, ValueError, IndexError) as e:
                cell.error = f"line {cell.line}: {e}"
        for c in list(self.cells.values()):
            resolve(c, ())

    def _collect_warnings(self) -> None:
        unused = sorted(set(self.universes) - self.used_universes())
        if unused:
            n = sum(len(self.universes[u]) for u in unused)
            self.warnings.append(
                f"universe(s) {unused[:10]}{'...' if len(unused) > 10 else ''} are never used "
                f"in a FILL reachable from the real world; their {n} cell(s) are not drawn")
        for s in self.surfaces.values():
            if s.error:
                self.warnings.append(f"surface {s.id}: {s.error}")
        for c in self.cells.values():
            if c.error:
                self.warnings.append(f"cell {c.id}: {c.error}")

    # -- queries ------------------------------------------------------------
    def guess_bounds(self, pad: float = 0.05, live_only: bool = True) -> Tuple[float, ...]:
        """Bounding box (xmin, xmax, ymin, ymax, zmin, zmax) from the surfaces.

        Only surfaces used by real-world (universe 0) cells with non-zero
        importance are considered, so a huge "outside world" sphere with IMP=0
        does not blow up the view (and universe contents, which live in their own
        coordinates, never move it).
        """
        sids: Set[int] = set()
        for c in self.cells.values():
            if c.ast is None or c.universe != 0 or (live_only and c.dead):
                continue
            cells_seen: Set[int] = set()
            todo = [c.ast]
            while todo:
                node = todo.pop()
                refs, crefs = set(), set()
                ast_refs(node, refs, crefs)
                sids |= refs
                for cid in crefs - cells_seen:
                    cells_seen.add(cid)
                    other = self.cells.get(cid)
                    if other is not None and other.ast is not None:
                        todo.append(other.ast)
        lo = np.full(3, math.inf)
        hi = np.full(3, -math.inf)
        for sid in sids:
            s = self.surfaces.get(sid)
            e = s.main_extent() if s is not None and s.supported else None
            if e is None:
                continue
            for ax in range(3):
                vals = [v for v in e[ax] if np.isfinite(v)]
                if vals:
                    lo[ax] = min(lo[ax], min(vals))
                    hi[ax] = max(hi[ax], max(vals))
        known = np.isfinite(lo)
        if not known.any():
            raise ValueError("cannot infer plot bounds from this geometry; pass bounds=")
        span = float((hi - lo)[known].max())
        span = span if span > 0 else 1.0
        for ax in range(3):
            if not known[ax]:                       # axis with no finite surface
                lo[ax], hi[ax] = -span / 2, span / 2
        margin = pad * np.maximum(hi - lo, 0.1 * span)
        box = []
        for ax in range(3):
            box += [float(lo[ax] - margin[ax]), float(hi[ax] + margin[ax])]
        return tuple(box)

    def summary(self) -> str:
        used_mats = sorted({c.mat for c in self.cells.values() if c.mat})
        lines = [f"title      : {self.title}",
                 f"cells      : {len(self.cells)}  "
                 f"({sum(c.is_void for c in self.cells.values())} void, "
                 f"{sum(c.dead for c in self.cells.values())} with zero importance)",
                 f"surfaces   : {len(self.surfaces)}  "
                 f"({sum(s.macro for s in self.surfaces.values())} macrobodies)",
                 f"materials  : {used_mats}",
                 f"transforms : {sorted(self.transforms)}"]
        if len(self.universes) > 1 or self.has_universes:
            lats = [c for c in self.cells.values() if c.lat]
            lines.append(f"universes  : {sorted(self.universes)}  ({len(lats)} lattice cell(s)"
                         + (": " + ", ".join(f"{c.id} LAT={c.lat}" for c in lats[:6])
                            + ("..." if len(lats) > 6 else "") if lats else "") + ")")
        try:
            lines.append("bounds     : " + ", ".join(f"{v:.6g}" for v in self.guess_bounds()))
        except ValueError as e:
            lines.append(f"bounds     : unknown ({e})")
        if self.warnings:
            lines.append("warnings   :")
            lines += [f"  - {w}" for w in self.warnings]
        return "\n".join(lines)
