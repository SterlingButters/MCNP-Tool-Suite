"""Equations typed in the equation editor (MathQuill LaTeX), read and evaluated with numpy.

No eval and no sympy: a small parser turns the LaTeX the editor writes into a tree, and
the tree is evaluated on arrays. What it reads:

    numbers          2, 0.5, 1.5\\cdot10^{-3}
    names            one letter (x, E, a), a letter with a subscript (E_0, x_{1}), Greek
                     (\\mu, \\theta, \\varsigma …), a word as \\text{wgt} or \\mathrm{wgt};
                     juxtaposition multiplies: 2ab = 2·a·b
    constants        \\pi, e (Euler's number)
    operators        + - \\cdot \\times / \\div, ^{…}, \\frac{…}{…}, \\sqrt{…}, \\sqrt[n]{…}
    brackets         ( ) [ ] \\left( \\right) …, |x| and \\left|x\\right| (absolute value)
    functions        \\sin \\cos \\tan \\sinh \\cosh \\tanh \\arcsin \\arccos \\arctan
                     \\exp \\ln \\log (base 10) \\operatorname{erf} / erfc / abs / sign
                     / heaviside / max / min

    eq = parse(r"\\sqrt{E}e^{-E/a}")
    eq.names              {'E', 'a'}
    eq(E=np.array(...), a=1.29)
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Dict, List, Set, Tuple

import numpy as np

GREEK = ["alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta", "theta",
         "vartheta", "iota", "kappa", "lambda", "mu", "nu", "xi", "rho", "sigma", "tau",
         "upsilon", "phi", "varphi", "chi", "psi", "omega", "Gamma", "Delta", "Theta",
         "Lambda", "Xi", "Sigma", "Phi", "Psi", "Omega", "varsigma", "varrho", "varpi",
         "varkappa", "omicron", "Pi", "Upsilon", "ell"]
# a name of several letters: \text{wgt}, \mathrm{wgt} (\operatorname{} names a function)
WORD = ("text", "mathrm", "textrm", "mathit")
FUNCS = {"sin": np.sin, "cos": np.cos, "tan": np.tan, "sinh": np.sinh, "cosh": np.cosh,
         "tanh": np.tanh, "arcsin": np.arcsin, "arccos": np.arccos, "arctan": np.arctan,
         "exp": np.exp, "ln": np.log, "log": np.log10, "abs": np.abs, "sign": np.sign,
         "erf": None, "erfc": None, "heaviside": lambda x: np.where(np.asarray(x) >= 0, 1.0, 0.0),
         "sqrt": np.sqrt}
TWO_ARG = {"max": np.maximum, "min": np.minimum}
SPACES = re.compile(r"\\[ ,;:!]|\\quad|\\qquad|~")
# the editor's own operator names (MathQuill autoOperatorNames)
AUTO_OPERATORS = "sin cos tan sinh cosh tanh arcsin arccos arctan exp ln log erf erfc abs sign"


class EquationError(ValueError):
    pass


@dataclass
class Eq:
    tree: tuple
    latex: str

    @property
    def names(self) -> Set[str]:
        out: Set[str] = set()
        _names(self.tree, out)
        return out

    def __call__(self, **values):
        with np.errstate(all="ignore"):
            return _eval(self.tree, values)


# ============================================================================ tokens
def _tokens(latex: str) -> List[Tuple[str, str]]:
    s = SPACES.sub(" ", latex or "")
    s = s.replace("\\left", "").replace("\\right", "").replace("\\middle", "")
    s = s.replace("\\lbrace", "{").replace("\\rbrace", "}")
    out = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch.isspace():
            i += 1
            continue
        if ch.isdigit() or (ch == "." and i + 1 < len(s) and s[i + 1].isdigit()):
            m = re.match(r"\d*\.?\d+|\d+\.", s[i:])
            out.append(("num", m.group()))
            i += m.end()
            continue
        if ch == "\\":
            if i + 1 < len(s) and s[i + 1] in "{}|":
                out.append(("op", {"{": "(", "}": ")", "|": "|"}[s[i + 1]]))
                i += 2
                continue
            m = re.match(r"\\([A-Za-z]+)", s[i:])
            if not m:
                raise EquationError(f"can't read '{s[i:i + 6]}'")
            out.append(("cmd", m.group(1)))
            i += m.end()
            continue
        if ch.isalpha():
            out.append(("letter", ch))
            i += 1
            continue
        if ch in "+-*/^_()[]{}|,!=<>":
            out.append(("op", ch))
            i += 1
            continue
        raise EquationError(f"can't read '{ch}'")
    return out


# ============================================================================ parser
class _P:
    def __init__(self, toks):
        self.t = toks
        self.i = 0

    def peek(self, k=0):
        j = self.i + k
        return self.t[j] if j < len(self.t) else (None, None)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def expect(self, val):
        kind, v = self.take()
        if v != val:
            raise EquationError(f"expected '{val}'" + (f", found '{v}'" if v else ""))

    def group(self):
        """{…} as a whole expression, or one token (x^2, \\frac12)."""
        if self.peek()[1] == "{":
            self.take()
            e = self.expr()
            self.expect("}")
            return e
        kind, v = self.take()
        if kind == "num":
            if len(v) > 1 and "." not in v:            # \frac12: one digit per argument
                self.t.insert(self.i, ("num", v[1:]))
                return ("num", float(v[0]))
            return ("num", float(v))
        if kind == "letter":
            return ("var", v)
        if kind == "cmd":
            self.i -= 1
            return self.atom()
        raise EquationError("an argument is missing")

    def expr(self):
        node = self.term()
        while self.peek()[1] in ("+", "-"):
            op = self.take()[1]
            node = (op, node, self.term())
        return node

    def term(self):
        node = self.unary()
        while True:
            kind, v = self.peek()
            if v in ("*", "/") or (kind == "cmd" and v in ("cdot", "times", "div")):
                self.take()
                op = "/" if v in ("/", "div") else "*"
                node = (op, node, self.unary())
            elif self._starts_atom():
                node = ("*", node, self.power())         # juxtaposition
            else:
                return node

    def _starts_atom(self):
        kind, v = self.peek()
        if kind in ("num", "letter"):
            return True
        if kind == "cmd":
            return v not in ("cdot", "times", "div")
        return v in ("(", "[", "{", "|") and not (v == "|" and self.in_abs)

    in_abs = 0

    def unary(self):
        if self.peek()[1] in ("-", "+"):
            op = self.take()[1]
            node = self.unary()
            return ("neg", node) if op == "-" else node
        return self.power()

    def power(self):
        base = self.atom()
        while self.peek()[1] == "^":
            self.take()
            if self.peek()[1] == "-":
                self.take()
                ex = ("neg", self.group())
            else:
                ex = self.group()
            base = ("^", base, ex)
        return base

    def atom(self):
        kind, v = self.take()
        if kind == "num":
            # MathQuill writes 10^{-3} after \cdot, and "2x" as two tokens
            return ("num", float(v))
        if kind == "letter":
            name = v
            if self.peek()[1] == "_":
                self.take()
                name += "_" + self._sub()
            if name == "e":
                return ("num", math.e)
            return ("var", name)
        if kind == "op" and v in ("(", "[", "{"):
            close = {"(": ")", "[": "]", "{": "}"}[v]
            e = self.expr()
            if self.peek()[1] == "," and close == ")":
                raise EquationError("a comma is only for max(a, b) / min(a, b)")
            self.expect(close)
            return e
        if kind == "op" and v == "|":
            self.in_abs += 1
            e = self.expr()
            self.in_abs -= 1
            self.expect("|")
            return ("fn", "abs", e)
        if kind == "cmd":
            return self._command(v)
        raise EquationError("an operand is missing" if v is None else f"unexpected '{v}'")

    def _sub(self):
        if self.peek()[1] == "{":
            self.take()
            parts = []
            while self.peek()[1] not in ("}", None):
                parts.append(self.take()[1])
            self.expect("}")
            return "".join(parts)
        return self.take()[1] or ""

    def _command(self, v):
        if v == "frac" or v == "dfrac" or v == "tfrac":
            return ("/", self.group(), self.group())
        if v == "sqrt":
            if self.peek()[1] == "[":
                self.take()
                n = self.expr()
                self.expect("]")
                return ("^", self.group(), ("/", ("num", 1.0), n))
            return ("fn", "sqrt", self.group())
        if v == "pi":
            return ("num", math.pi)
        if v in GREEK:
            name = v
            if self.peek()[1] == "_":
                self.take()
                name += "_" + self._sub()
            return ("var", name)
        if v in WORD:                                   # \text{wgt}: one name
            self.expect("{")
            name = ""
            while self.peek()[1] not in ("}", None):
                name += self.take()[1] or ""
            self.expect("}")
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", name):
                raise EquationError(f"\\{v}{{{name}}}: letters and digits")
            if self.peek()[1] == "_":
                self.take()
                name += "_" + self._sub()
            return ("var", name)
        if v == "operatorname":
            self.expect("{")
            name = ""
            while self.peek()[1] not in ("}", None):
                name += self.take()[1]
            self.expect("}")
            v = name
        if v in FUNCS or v in TWO_ARG:
            power = None
            if self.peek()[1] == "^":                   # \sin^2 x
                self.take()
                power = self.group()
            if v in TWO_ARG:
                self.expect("(")
                a = self.expr()
                self.expect(",")
                b = self.expr()
                self.expect(")")
                node = ("fn2", v, a, b)
            elif self.peek()[1] in ("(", "[", "{"):
                node = ("fn", v, self.atom())
            else:
                node = ("fn", v, self.power())
            return ("^", node, power) if power is not None else node
        raise EquationError(f"unknown command \\{v}")


def parse(latex: str) -> Eq:
    """An equation from the editor's LaTeX, read (EquationError says what's wrong)."""
    toks = _tokens(latex)
    if not toks:
        raise EquationError("the equation is empty")
    p = _P(toks)
    tree = p.expr()
    if p.i < len(toks):
        raise EquationError(f"unexpected '{toks[p.i][1]}'")
    return Eq(tree, latex)


# ============================================================================ evaluation
def _names(node, out):
    kind = node[0]
    if kind == "var":
        out.add(node[1])
    elif kind == "num":
        pass
    elif kind == "fn":
        _names(node[2], out)
    elif kind == "fn2":
        _names(node[2], out)
        _names(node[3], out)
    elif kind == "neg":
        _names(node[1], out)
    else:
        _names(node[1], out)
        _names(node[2], out)


def _erf(x):
    from scipy.special import erf
    return erf(x)


def _erfc(x):
    from scipy.special import erfc
    return erfc(x)


def _eval(node, v: Dict):
    kind = node[0]
    if kind == "num":
        return node[1]
    if kind == "var":
        if node[1] not in v:
            raise EquationError(f"no value for {node[1]}")
        return v[node[1]]
    if kind == "neg":
        return -_eval(node[1], v)
    if kind == "fn":
        f = {"erf": _erf, "erfc": _erfc}.get(node[1]) or FUNCS[node[1]]
        return f(_eval(node[2], v))
    if kind == "fn2":
        return TWO_ARG[node[1]](_eval(node[2], v), _eval(node[3], v))
    a, b = _eval(node[1], v), _eval(node[2], v)
    if kind == "+":
        return a + b
    if kind == "-":
        return a - b
    if kind == "*":
        return a * b
    if kind == "/":
        return np.true_divide(a, b)
    if kind == "^":
        return np.power(np.asarray(a, float), b)
    raise EquationError(f"unknown node {kind}")


def _text(node, parent=0) -> str:
    prec = {"+": 1, "-": 1, "*": 2, "/": 2, "neg": 3, "^": 4}
    kind = node[0]
    if kind == "num":
        x = node[1]
        if x == math.pi:
            return "pi"
        if x == math.e:
            return "e"
        return f"{x:g}"
    if kind == "var":
        return node[1]
    if kind == "fn":
        return f"{node[1]}({_text(node[2])})"
    if kind == "fn2":
        return f"{node[1]}({_text(node[2])}, {_text(node[3])})"
    if kind == "neg":
        s = "-" + _text(node[1], 3)
        return f"({s})" if parent > 3 else s
    p = prec[kind]
    if kind == "^":
        s = f"{_text(node[1], 5)}^{_text(node[2], 5)}"
    else:
        s = f"{_text(node[1], p)}{kind}{_text(node[2], p + (kind in '-/'))}"
    return f"({s})" if p < parent else s


# numpy-syntax names (the arbitrary source's expressions) of the equation's functions
NUMPY_NAMES = {"ln": "log", "log": "log10", "heaviside": "step", "max": "maximum",
               "min": "minimum"}


def _py(node) -> str:
    kind = node[0]
    if kind == "num":
        x = node[1]
        return "pi" if x == math.pi else "e" if x == math.e else repr(float(x))
    if kind == "var":
        return node[1]
    if kind == "fn":
        return f"{NUMPY_NAMES.get(node[1], node[1])}({_py(node[2])})"
    if kind == "fn2":
        return f"{NUMPY_NAMES.get(node[1], node[1])}({_py(node[2])}, {_py(node[3])})"
    if kind == "neg":
        return f"(-{_py(node[1])})"
    op = "**" if kind == "^" else kind
    return f"({_py(node[1])} {op} {_py(node[2])})"
