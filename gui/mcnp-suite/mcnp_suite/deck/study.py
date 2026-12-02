"""Parameter studies: one template deck -> many MCNP decks.

Placeholders
    ``{name}`` anywhere in the deck (any card, any line, comments too), optionally
    with a Python format spec for numbers: ``{rho:.4f}``. A name can appear any
    number of times. ``{{`` / ``}}`` are literal braces.

Linking (the answer to "how do variations on several lines stay together")
    Parameters live in *groups*. A group is a table: each row is one case and sets
    every parameter in the group at once, wherever those placeholders appear.
    Rows within a group are paired (zipped); different groups combine as all
    permutations. So:
        one parameter per group   -> full factorial
        all parameters in a group -> hand-picked cases only
        anything in between       -> mixed designs
    *Derived* parameters are expressions of other parameters
    (``vol = 4/3*pi*{r}**3``), so dependent numbers can't drift apart.

Storage
    The study lives in the deck itself, after the blank line that ends the data
    block (MCNP ignores everything there), between marker comments:

        c ---- parameter study: read by the GUI, ignored by MCNP ----
        @pattern case-{n:03d}.i
        @group group 1
        | case | fuel_mat | fuel_rho |
        | UO2  | 1        | -10.4    |
        @derive vol = 4/3*pi*{r}**3
        c ---- end parameter study ----

    Generated decks have the block removed and a ``c case ...`` comment after the
    title line.
"""
from __future__ import annotations

import ast
import csv
import io
import itertools
import math
import operator
import re
import zipfile
from dataclasses import dataclass, field

from . import syntax
from .model import parse as parse_deck

BEGIN = "c ---- parameter study: read by the GUI, ignored by MCNP ----"
END = "c ---- end parameter study ----"
NAME = r"[A-Za-z0-9_][\w-]*"
PLACEHOLDER = re.compile(r"(?<!\{)\{(" + NAME + r")(?::([^{}]+))?\}(?!\})")
DEFAULT_PATTERN = "case-{n:03d}.i"
MAX_DECKS = 5000


# ------------------------------------------------------------------ model
@dataclass
class Group:
    name: str
    params: list[str]
    rows: list[dict]                    # {"case": label, param: value, ...}


@dataclass
class Study:
    groups: list[Group] = field(default_factory=list)
    derived: list[tuple[str, str]] = field(default_factory=list)   # (name, expression)
    pattern: str = DEFAULT_PATTERN

    @property
    def names(self) -> list[str]:
        return [p for g in self.groups for p in g.params] + [d for d, _ in self.derived]

    def group_of(self, name: str) -> Group | None:
        return next((g for g in self.groups if name in g.params), None)

    def count(self) -> int:
        return math.prod(len(g.rows) for g in self.groups) if self.groups else 0

    def to_json(self) -> dict:
        return {"groups": [{"name": g.name, "params": g.params, "rows": g.rows} for g in self.groups],
                "derived": [list(d) for d in self.derived], "pattern": self.pattern}


# -------------------------------------------------------------- the block
def _block_span(lines: list[str]) -> tuple[int, int] | None:
    try:
        a = next(i for i, l in enumerate(lines) if l.strip() == BEGIN)
    except StopIteration:
        return None
    b = next((i for i in range(a + 1, len(lines)) if lines[i].strip() == END), len(lines) - 1)
    return a, b


def template_body(text: str) -> str:
    """The deck without the study block (what placeholders are searched in)."""
    lines = text.split("\n")
    span = _block_span(lines)
    if span is None:
        return text
    a, b = span
    body = lines[:a] + lines[b + 1:]
    while body and not body[-1].strip():
        body.pop()
    return "\n".join(body) + "\n"


def parse(text: str) -> Study:
    """The study written in the deck's study block: placeholders, groups with their rows,
    derived values and the file-name pattern."""
    lines = text.split("\n")
    span = _block_span(lines)
    st = Study()
    if span is None:
        return st
    current: Group | None = None
    for raw in lines[span[0] + 1:span[1]]:
        line = raw.strip()
        if line.startswith("@pattern"):
            st.pattern = line[len("@pattern"):].strip() or DEFAULT_PATTERN
        elif line.startswith("@group"):
            current = Group(line[len("@group"):].strip() or f"group {len(st.groups) + 1}", [], [])
            st.groups.append(current)
        elif line.startswith("@derive"):
            name, _, expr = line[len("@derive"):].partition("=")
            if name.strip():
                st.derived.append((name.strip(), expr.strip()))
            current = None
        elif line.startswith("|") and current is not None:
            cells = [c.strip() for c in line.strip("|").split("|")]
            if not current.params and cells and cells[0].lower() == "case":
                current.params = cells[1:]
            elif current.params:
                cells += [""] * (len(current.params) + 1 - len(cells))
                row = {"case": cells[0]}
                row.update({p: cells[i + 1] for i, p in enumerate(current.params)})
                current.rows.append(row)
    st.groups = [g for g in st.groups if g.params]
    return st


def _table(g: Group) -> list[str]:
    cols = ["case"] + g.params
    rows = [[r.get(c, "") for c in cols] for r in g.rows]
    width = [max(len(str(x)) for x in [c] + [r[i] for r in rows]) for i, c in enumerate(cols)]
    fmt = lambda vals: "| " + " | ".join(str(v).ljust(w) for v, w in zip(vals, width)) + " |"
    return [fmt(cols)] + [fmt(r) for r in rows]


def write(text: str, st: Study) -> str:
    """Replace (or add, or remove when empty) the study block."""
    body = template_body(text).rstrip("\n")
    if not st.groups and not st.derived:
        return body + "\n"
    out = [BEGIN]
    if st.pattern and st.pattern != DEFAULT_PATTERN:
        out.append(f"@pattern {st.pattern}")
    for g in st.groups:
        out.append(f"@group {g.name}")
        out += _table(g)
    out += [f"@derive {n} = {e}" for n, e in st.derived]
    out.append(END)
    # the template's data block must end with a blank line before the block
    return body + "\n\n" + "\n".join(out) + "\n"


def check_value(v: str) -> None:
    """Raise ValueError for a value a study row can't hold ('|' or a line break)."""
    if "|" in v:
        raise ValueError("values can't contain |")
    if "\n" in v:
        raise ValueError("values are single-line; put each line's value in its own placeholder")


# ------------------------------------------------------------ placeholders
def placeholders(text: str) -> dict[str, list[int]]:
    """name -> 1-based line numbers in the template (study block excluded)."""
    out: dict[str, list[int]] = {}
    for i, line in enumerate(template_body(text).split("\n"), start=1):
        for m in PLACEHOLDER.finditer(line):
            out.setdefault(m.group(1), []).append(i)
    return out


# ---------------------------------------------------------- safe arithmetic
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
        ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"sqrt": math.sqrt, "log": math.log, "log10": math.log10, "exp": math.exp,
          "sin": math.sin, "cos": math.cos, "tan": math.tan, "abs": abs, "min": min,
          "max": max, "round": round}
_CONSTS = {"pi": math.pi, "e": math.e}


def evaluate(expr: str, values: dict[str, str]) -> float:
    """Arithmetic on numbers, {params}, pi, e and a few math functions. Nothing else."""
    names: dict[str, float] = {}

    def sub(m):
        key = f"_p{len(names)}"
        raw = values.get(m.group(1))
        if raw is None:
            raise ValueError(f"{{{m.group(1)}}} is not defined before this expression")
        try:
            names[key] = float(raw)
        except ValueError:
            raise ValueError(f"{{{m.group(1)}}} = '{raw}' is not a number") from None
        return key
    src = PLACEHOLDER.sub(sub, expr)
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError:
        raise ValueError(f"can't read expression '{expr}'") from None

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Name):
            if n.id in names:
                return names[n.id]
            if n.id in _CONSTS:
                return _CONSTS[n.id]
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS
                and not n.keywords):
            return _FUNCS[n.func.id](*[ev(a) for a in n.args])
        raise ValueError(f"'{expr}': only arithmetic, {{params}}, pi, e and "
                         f"{', '.join(_FUNCS)} are allowed")
    try:
        return float(ev(tree))
    except ZeroDivisionError:
        raise ValueError(f"'{expr}': division by zero") from None


def _fmt(value: float) -> str:
    return f"{value:.6g}"


# -------------------------------------------------------------------- cases
@dataclass
class Case:
    n: int
    labels: list[str]                   # one per group
    values: dict[str, str]
    errors: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return "_".join(self.labels)


def cases(st: Study, limit: int | None = None) -> list[Case]:
    """The cases of a study: every combination of one row per group, in order (at most
    ``limit``)."""
    out = []
    groups = [g for g in st.groups if g.rows]
    if not groups:
        return out
    rows_per_group = [[(r.get("case") or str(i + 1), r) for i, r in enumerate(g.rows)] for g in groups]
    for n, combo in enumerate(itertools.product(*rows_per_group), start=1):
        if limit and n > limit:
            break
        values, errors = {}, []
        for g, (_, row) in zip(groups, combo):
            for p in g.params:
                v = str(row.get(p, "")).strip()
                if not v:
                    errors.append(f"{{{p}}} is empty")
                values[p] = v
        for name, expr in st.derived:
            try:
                values[name] = _fmt(evaluate(expr, values))
            except ValueError as err:
                errors.append(str(err))
                values[name] = ""
        out.append(Case(n, [lbl for lbl, _ in combo], values, errors))
    return out


def render(template: str, values: dict[str, str]) -> tuple[str, list[str]]:
    """Substitute placeholders; returns (deck, problems). Undefined names stay as-is."""
    problems: list[str] = []

    def sub(m):
        name, spec = m.group(1), m.group(2)
        if name not in values:
            problems.append(f"{{{name}}} has no value")
            return m.group(0)
        v = values[name]
        if spec:
            try:
                return format(float(v), spec)
            except ValueError:
                problems.append(f"{{{name}:{spec}}} needs a number, got '{v}'")
                return v
        return v
    body = PLACEHOLDER.sub(sub, template_body(template))
    return body.replace("{{", "{").replace("}}", "}"), problems


def _insert_case_comment(text: str, comment: str) -> str:
    b = syntax.blocks(text)
    lines = b.lines
    lines.insert(b.title + 1, comment[:80])
    return "\n".join(lines)


def check_deck(text: str) -> list[tuple[str, str]]:
    """Cheap structural checks on a generated deck."""
    issues = []
    # manual §3.2.2: 128 columns after tabs expand to stops every 8 columns;
    # unprintable / non-ASCII characters are read as blanks
    for i, line in enumerate(text.split("\n"), start=1):
        width = len(line.expandtabs(8))
        if width > 128:
            issues.append(("error", f"line {i} is {width} columns (MCNP limit 128, tabs expanded)"))
        if not line.isascii() or any(not ch.isprintable() for ch in line.replace("\t", " ")):
            issues.append(("warn", f"line {i} has non-ASCII or unprintable characters; MCNP reads them as blanks"))
    model = parse_deck(text)
    if not model["ok"]:
        issues.append(("error", "no data block (check blank-line block separators)"))
    mats = {m["id"] for m in model.get("materials", [])}
    for c in model.get("cells", []):
        if c["mat"] and c["mat"] not in mats:
            issues.append(("error", f"cell {c['id']} uses M{c['mat']}, which isn't defined"))
        if c["mat"] and c["rho"] is None:
            issues.append(("error", f"cell {c['id']} has a material but no density"))
    return issues


def filename(st: Study, case: Case) -> str:
    """File name from the pattern: {n}, {label} and any parameter, with format specs."""
    vals = {**case.values, "n": str(case.n), "label": case.label}

    def sub(m):
        v = vals.get(m.group(1))
        if v is None:
            return m.group(0)
        if m.group(2):
            try:
                f = float(v)
                return format(int(f) if f.is_integer() and "d" in m.group(2) else f, m.group(2))
            except ValueError:
                return v
        return v
    name = PLACEHOLDER.sub(sub, st.pattern)
    return re.sub(r"[^\w.+-]+", "_", name).strip("_") or f"case-{case.n:03d}.i"


@dataclass
class Generated:
    files: list[tuple[str, str]]
    manifest: str
    issues: dict[int, list[tuple[str, str]]]


def generate(text: str, st: Study | None = None) -> Generated:
    """Every case's deck (file name, text), a manifest (CSV) and the problems found, for a
    study within MAX_DECKS."""
    st = st or parse(text)
    if st.count() > MAX_DECKS:
        raise ValueError(f"{st.count():,} decks is over the {MAX_DECKS:,} limit")
    groups = [g for g in st.groups if g.rows]
    files, issues, seen = [], {}, set()
    buf = io.StringIO()
    names = st.names
    w = csv.writer(buf)
    w.writerow(["n", "file"] + [g.name for g in groups] + names)
    for c in cases(st):
        body, problems = render(text, c.values)
        tag = "c case {}: {}".format(c.n, " ".join(f"{k}={c.values[k]}" for k in names))
        body = _insert_case_comment(body, tag)
        fname = filename(st, c)
        if fname in seen:
            stem, dot, ext = fname.rpartition(".")
            fname = f"{stem or fname}-{c.n}{dot}{ext if stem else ''}"
        seen.add(fname)
        found = [("error", e) for e in c.errors + problems] + check_deck(body)
        if found:
            issues[c.n] = found
        files.append((fname, body))
        w.writerow([c.n, fname] + c.labels + [c.values.get(k, "") for k in names])
    return Generated(files, buf.getvalue(), issues)


def zip_bytes(gen: Generated) -> bytes:
    """The generated decks and the manifest as a zip file's bytes."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in gen.files:
            z.writestr(name, body)
        z.writestr("manifest.csv", gen.manifest)
    return out.getvalue()


# ------------------------------------------------------------------ edits
def define(text: str, name: str, where: str, expr: str = "") -> tuple[str, str | None]:
    """Define placeholder ``name``: where = "new" | "derived" | <group name>.
    Returns (text, group name to focus)."""
    st = parse(text)
    _remove(st, name)
    focus = None
    if where == "derived":
        if not expr.strip():
            raise ValueError("give the derived value an expression, e.g. 4/3*pi*{r}**3")
        if re.search(r"\{" + re.escape(name) + r"[:}]", expr):
            raise ValueError("an expression can't refer to itself")
        st.derived.append((name, expr.strip()))
    elif where == "new":
        g = Group(_new_group_name(st), [name], [{"case": "1", name: ""}])
        st.groups.append(g)
        focus = g.name
    else:
        g = next((g for g in st.groups if g.name == where), None)
        if g is None:
            raise ValueError(f"no group '{where}'")
        g.params.append(name)
        for r in g.rows:
            r.setdefault(name, "")
        focus = g.name
    return write(text, st), focus


def undefine(text: str, name: str) -> str:
    """The deck with placeholder ``name``'s definition removed from the study block."""
    st = parse(text)
    _remove(st, name)
    return write(text, st)


def _remove(st: Study, name: str) -> None:
    for g in st.groups:
        if name in g.params:
            g.params.remove(name)
            for r in g.rows:
                r.pop(name, None)
    st.groups = [g for g in st.groups if g.params]
    st.derived = [d for d in st.derived if d[0] != name]


def _new_group_name(st: Study) -> str:
    used = {g.name for g in st.groups}
    return next(f"group {i}" for i in itertools.count(1) if f"group {i}" not in used)


def set_rows(text: str, group: str, rows: list[dict]) -> str:
    """The deck with group ``group``'s rows replaced by ``rows`` (the group table's data)."""
    st = parse(text)
    g = next((g for g in st.groups if g.name == group), None)
    if g is None:
        raise ValueError(f"no group '{group}'")
    clean = []
    for r in rows:
        row = {"case": str(r.get("case", "") or "").strip()}
        for p in g.params:
            v = str(r.get(p, "") if r.get(p) is not None else "").strip()
            check_value(v)
            row[p] = v
        check_value(row["case"])
        clean.append(row)
    g.rows = clean
    return write(text, st)


def add_row(text: str, group: str) -> str:
    """The deck with a row added to group ``group`` (a copy of its last row)."""
    st = parse(text)
    g = next(g for g in st.groups if g.name == group)
    last = dict(g.rows[-1]) if g.rows else {p: "" for p in g.params}
    last["case"] = str(len(g.rows) + 1)
    g.rows.append(last)
    return write(text, st)


def fill(text: str, group: str, param: str, spacing: str, start, stop, count, listed: str = "") -> str:
    """Set one column to a generated sequence; the group gets exactly that many rows
    (other columns keep their values row by row, new rows copy the last row)."""
    if spacing == "list":
        vals = [v for v in re.split(r"[,\s;]+", listed or "") if v]
    else:
        count = int(count or 0)
        if count < 1:
            raise ValueError("count must be at least 1")
        a, b = float(start), float(stop)
        if spacing == "log":
            if a <= 0 or b <= 0:
                raise ValueError("log spacing needs positive values")
            seq = [a * (b / a) ** (i / (count - 1)) if count > 1 else a for i in range(count)]
        else:
            seq = [a + (b - a) * i / (count - 1) if count > 1 else a for i in range(count)]
        vals = [_fmt(v) for v in seq]
    if not vals:
        raise ValueError("nothing to fill")
    st = parse(text)
    g = next(g for g in st.groups if g.name == group)
    if param not in g.params:
        raise ValueError(f"{{{param}}} is not in {group}")
    rows = []
    for i, v in enumerate(vals):
        base = dict(g.rows[i]) if i < len(g.rows) else (dict(g.rows[-1]) if g.rows else {})
        if i >= len(g.rows):
            base["case"] = str(i + 1)
        base[param] = v
        rows.append(base)
    g.rows = rows
    return write(text, st)


def set_pattern(text: str, pattern: str) -> str:
    """The deck with the generated decks' file-name pattern set (blank: the default)."""
    st = parse(text)
    st.pattern = (pattern or "").strip() or DEFAULT_PATTERN
    return write(text, st)
