"""Simple arithmetic, done by the server instead of a tool round with the model.

Primary maths chats are mostly about sums like «15 + 27», «71 − 38» or «6 × 7». Asking the model to
call `sympy_tool` for each costs a second model round (2–3 s of waiting). Here the server finds
those expressions in the learner's message and in the tutor's last question, computes them exactly
(Fractions, no floats), and gives the model the results as a CHECKED note. When the learner answers
with just a number, the note also says whether it matches.
"""

import re
from fractions import Fraction

_WORDS = [
    (r"\bcộng\b", "+"),
    (r"\btrừ\b", "-"),
    (r"\b(nhân|lần)\b", "*"),
    (r"\bchia\b", "/"),
]
_SYMBOLS = str.maketrans({"×": "*", "x": "*", "X": "*", "·": "*", ":": "/", "÷": "/", "−": "-", "–": "-"})
_NUM = r"\d{1,9}(?:[.,]\d{1,6})?"
# Two to six numbers joined by + - * / with optional brackets, e.g. "46+28", "(12 - 4) * 3".
_EXPR = re.compile(rf"\(?\s*{_NUM}\s*\)?(?:\s*[-+*/]\s*\(?\s*{_NUM}\s*\)?){{1,5}}")
_ANSWER = re.compile(rf"^\s*(?:=\s*)?(-?{_NUM})\s*[.!]?\s*$")
MAX_ITEMS = 4


def _normalise(text: str) -> str:
    # Maths written as LaTeX by the tutor or a question generator: $33 \times 2$, 12 \div 4.
    text = text.replace("\\times", "×").replace("\\cdot", "×").replace("\\div", ":").replace("$", " ")
    text = text.lower()
    for pattern, op in _WORDS:
        text = re.sub(pattern, f" {op} ", text)
    # "x" is a times sign only between numbers (not in words or algebra like 2x)
    text = re.sub(r"(?<=\d)\s*[x×]\s*(?=\d)", " * ", text)
    return text.translate(_SYMBOLS)


def _num(s: str) -> Fraction:
    # Vietnamese decimals use a comma; a dot between groups of three is a thousands separator.
    if "," in s:
        return Fraction(s.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        return Fraction(s.replace(".", ""))
    return Fraction(s)


def _eval(expr: str) -> Fraction | None:
    tokens = re.findall(rf"{_NUM}|[-+*/()]", expr)
    pos = 0

    def peek() -> str | None:
        return tokens[pos] if pos < len(tokens) else None

    def take() -> str:
        nonlocal pos
        pos += 1
        return tokens[pos - 1]

    def atom() -> Fraction:
        t = take()
        if t == "(":
            v = add()
            if take() != ")":
                raise ValueError
            return v
        if t == "-":
            return -atom()
        return _num(t)

    def mul() -> Fraction:
        v = atom()
        while peek() in ("*", "/"):
            op, rhs = take(), atom()
            v = v * rhs if op == "*" else v / rhs
        return v

    def add() -> Fraction:
        v = mul()
        while peek() in ("+", "-"):
            op, rhs = take(), mul()
            v = v + rhs if op == "+" else v - rhs
        return v

    try:
        v = add()
        return v if pos == len(tokens) else None
    except (ValueError, ZeroDivisionError, IndexError):
        return None


def _show(v: Fraction) -> str:
    if v.denominator == 1:
        return str(v.numerator)
    d = v.denominator
    while d % 2 == 0:
        d //= 2
    while d % 5 == 0:
        d //= 5
    if d == 1:  # a terminating decimal, written the Vietnamese way
        return f"{float(v):.6f}".rstrip("0").replace(".", ",")
    return f"{v.numerator}/{v.denominator}"


_INT_DIV = re.compile(r"^(\d+) / (\d+)$")
_DATE_OR_FRACTION = re.compile(r"^\d+/\d+$")  # "20/12", "3/4": a date or a written fraction


def expressions(text: str) -> list[tuple[str, Fraction]]:
    """The arithmetic expressions in a text, with their exact values (at most MAX_ITEMS)."""
    out: list[tuple[str, Fraction]] = []
    for m in _EXPR.finditer(_normalise(text)):
        expr = m.group(0).strip()
        if expr.count("(") != expr.count(")"):
            expr = expr.strip("()").strip()
        if _DATE_OR_FRACTION.match(expr):
            continue
        v = _eval(expr)
        if v is None or any(e == expr for e, _ in out):
            continue
        out.append((re.sub(r"\s+", " ", expr), v))
        if len(out) == MAX_ITEMS:
            break
    return out


def _given(text: str) -> Fraction:
    return _num(text.lstrip("-")) * (-1 if text.startswith("-") else 1)


def answer_verdict(user_text: str | None, last_tutor: str | None) -> bool | None:
    """True / False when the learner's message is a bare number answering the last sum the tutor wrote,
    None when there is nothing to check exactly."""
    answer = _ANSWER.match(user_text or "")
    asked = expressions(last_tutor or "")
    if not answer or not asked:
        return None
    return _given(answer.group(1)) == asked[-1][1]


def checked_note(user_text: str | None, last_tutor: str | None) -> str | None:
    """A developer note with exact results, or None when there is nothing to compute."""
    mine = expressions(user_text or "")
    asked = expressions(last_tutor or "")
    lines = []
    for e, v in [*mine, *[a for a in asked if a not in mine]]:
        line = f"- {e} = {_show(v)}"
        whole = _INT_DIV.match(e)
        if whole and v.denominator != 1:
            q, r = divmod(int(whole[1]), int(whole[2]))
            line += f" (chia có dư: {whole[1]} : {whole[2]} = {q} dư {r})"
        lines.append(line)
    answer = _ANSWER.match(user_text or "")
    if answer and asked:
        e, v = asked[-1]
        verdict = "khớp (đúng)" if _given(answer.group(1)) == v else f"KHÔNG khớp (đúng là {_show(v)})"
        lines.append(f"- the learner answered {answer.group(1)} for {e}: {verdict}")
    if not lines:
        return None
    return (
        "CHECKED (computed exactly by Học cùng; these are correct, do not call sympy_tool for them):\n"
        + "\n".join(lines)
    )
