"""Exact maths with SymPy (plan §4.3). Never calls the LLM.

Expressions come from the model, so they are untrusted:
- only a small character set and a whitelist of function names are accepted;
- parsing uses a restricted namespace (no builtins, no attribute access);
- callers run `run()` in a worker process with a timeout (see app.sci.runner), because
  some inputs (huge powers, hard integrals) can take very long.
"""

import re

import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

MAX_LEN = 300
_ALLOWED_CHARS = re.compile(r"^[0-9A-Za-z_+\-*/^().,=<>!\s]*$")
_NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_BIG_NUMBER = re.compile(r"\d{16,}")

_FUNCS = {
    name: getattr(sp, name)
    for name in (
        "sin cos tan cot asin acos atan sinh cosh tanh exp log ln sqrt root Abs factorial "
        "binomial floor ceiling gcd lcm Rational Integer Eq Ne Lt Le Gt Ge pi E I oo "
        "Matrix Sum Product Symbol"
    ).split()
}
_FUNCS["ln"] = sp.log
_TRANSFORMS = standard_transformations + (implicit_multiplication_application, convert_xor)

OPERATIONS = (
    "simplify",
    "expand",
    "factor",
    "solve",
    "evaluate",
    "check_equal",
    "complete_square",
    "derivative",
    "integrate",
)


class MathInputError(ValueError):
    pass


def parse(text: str) -> sp.Expr:
    if not isinstance(text, str) or not text.strip():
        raise MathInputError("empty expression")
    if len(text) > MAX_LEN:
        raise MathInputError(f"expression longer than {MAX_LEN} characters")
    if not _ALLOWED_CHARS.match(text) or "__" in text or re.search(r"\.\s*[A-Za-z_]", text):
        raise MathInputError("expression contains characters that are not allowed")
    if _BIG_NUMBER.search(text):
        raise MathInputError("number too large")
    if re.search(r"\*\*\s*\(?\s*\d+\s*\)?\s*\*\*", text) or re.search(r"\^\s*\d+\s*\^", text):
        raise MathInputError("stacked powers are not allowed")
    for name in _NAME.findall(text):
        if name not in _FUNCS and len(name) > 3:
            raise MathInputError(f"unknown name: {name}")
    # "x(x+3)" means x*(x+3): a lone letter before "(" is a variable, not a function name.
    text = re.sub(r"(?<![A-Za-z_])([A-Za-z])\s*\(", r"\1*(", text)
    # Float is produced by the parser's own number handling ("3.5"), not typed by users.
    namespace = {"__builtins__": {}, "Float": sp.Float} | _FUNCS
    # "=" is accepted as an equation: a = b → Eq(a, b)
    if "=" in text and not re.search(r"[<>!=]=|=[=<>]", text):
        left, _, right = text.partition("=")
        return sp.Eq(
            parse_expr(left, local_dict={}, global_dict=namespace, transformations=_TRANSFORMS),
            parse_expr(right, local_dict={}, global_dict=namespace, transformations=_TRANSFORMS),
        )
    return parse_expr(text, local_dict={}, global_dict=namespace, transformations=_TRANSFORMS)


def _var(expr: sp.Basic, variable: str | None) -> sp.Symbol:
    if variable:
        if not re.fullmatch(r"[A-Za-z]\w{0,2}", variable):
            raise MathInputError("bad variable name")
        return sp.Symbol(variable)
    free = sorted(expr.free_symbols, key=str)
    if not free:
        raise MathInputError("no variable in the expression")
    return free[0]


def run(operation: str, expression: str, variable: str | None = None, other: str | None = None) -> str:
    """Return the result as text the tutor can quote."""
    if operation not in OPERATIONS:
        raise MathInputError(f"unknown operation {operation}")
    expr = parse(expression)
    if operation == "simplify":
        return str(sp.simplify(expr))
    if operation == "expand":
        return str(sp.expand(expr))
    if operation == "factor":
        return str(sp.factor(expr))
    if operation == "solve":
        x = _var(expr, variable)
        sols = sp.solve(expr, x)
        return f"{x} ∈ {{{', '.join(str(s) for s in sols)}}}" if sols else "no solution"
    if operation == "evaluate":
        return str(sp.N(expr, 12))
    if operation == "check_equal":
        if not other:
            raise MathInputError("check_equal needs `other`")
        diff = sp.simplify(expr - parse(other))
        return "equal" if diff == 0 else f"not equal (difference {diff})"
    if operation == "derivative":
        x = _var(expr, variable)
        return str(sp.diff(expr, x))
    if operation == "integrate":
        x = _var(expr, variable)
        return f"{sp.integrate(expr, x)} + C"
    # complete_square
    x = _var(expr, variable)
    poly = sp.Poly(sp.expand(expr), x)
    if poly.degree() != 2:
        return "not a quadratic"
    a, b, c = poly.all_coeffs()
    h = sp.simplify(-b / (2 * a))
    k = sp.simplify(c - b**2 / (4 * a))
    return f"{a}*({x} - ({h}))**2 + ({k}); vertex ({h}, {k})"
