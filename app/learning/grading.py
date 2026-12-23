"""Checks a learner's answer against an item's key with SymPy (plan §4.5). Never calls the LLM.

Answers are untrusted text from a math keyboard or a physical keyboard, so this module runs in
the science worker process with a timeout (app.sci.runner.run_grade). It accepts the ways
Vietnamese learners write maths: decimal comma (2,5), ":" for division, √, π, ≥, "x = 2; x = -3",
"vô nghiệm", "x < 1 hoặc x > 2".

Kinds and their keys (item.answer):
- number      {"value": "3/4", "form"?: "lowest", "tol"?: 0.006}
- expression  {"value": "x**2 - 1", "variable": "x", "form": any|expanded|factored|simplified|
               radical_simplified|antiderivative, "integrand"?: "..."}
- set         {"values": ["2", "-3"], "variable": "x"}  (an empty list means no solution)
- pair        {"values": ["2", "-1"], "variables": ["x", "y"]}
- inequality  {"problem": "3*x - 5 > 2*x + 1", "variable": "x"}
- choice      {"index": 1}, with item.data["choices"]
- quantity    {"value": "12.5", "unit": "m/s", "rel_tol"?, "abs_tol"?}  (physics: a number with its unit;
               any unit of the same kind is accepted and converted, e.g. 45 km/h for 12,5 m/s)
- text        {"accept": ["thấp"]}  (Ngữ văn: a short typed word or phrase; case, spacing and
               punctuation ignored; the right words with wrong accents get half credit)
"""

import math
import re
import unicodedata

import sympy as sp

from app.sci import math as sci_math


class Unreadable(ValueError):
    """The answer could not be read. It does not count as a try."""


ANSWER_FORMAT = {
    "number": "Viết một số, ví dụ 12, -3, 3/4 hoặc 2,5.",
    "expression": "Viết một biểu thức, ví dụ 2x^2 - 3x + 1.",
    "set": "Viết các nghiệm cách nhau bởi dấu ; (ví dụ: x "
    "= 2; x = -3). Nếu không có nghiệm, viết: vô nghiệm.",
    "pair": "Viết dạng (x; y), ví dụ (2; -1).",
    "inequality": "Viết dạng x > 3 hoặc 1 < x < 3; nối hai khoảng bằng chữ «hoặc».",
    "choice": "Chọn một đáp án.",
    "quantity": "Viết số kèm đơn vị, ví dụ 12,5 m/s hoặc 2,5.10^3 N.",
    "text": "Viết một từ hoặc cụm từ, có dấu đầy đủ.",
    "time": "Viết giờ và phút, ví dụ 8 giờ 15 phút (hoặc 8:15).",
}

FORM_HINT = {
    "lowest": "Giá trị đúng rồi, nhưng cần viết phân số tối giản.",
    "expanded": "Giá trị đúng rồi, nhưng cần khai triển và thu gọn.",
    "factored": "Giá trị đúng rồi, nhưng cần phân tích hết thành nhân tử.",
    "simplified": "Giá trị đúng rồi, nhưng phân thức chưa rút gọn hết.",
    "radical_simplified": "Giá trị đúng rồi, nhưng cần đưa thừa số ra ngoài dấu căn và thu gọn.",
}

_SUBS = [
    ("−", "-"),
    ("–", "-"),
    ("—", "-"),
    ("×", "*"),
    ("·", "*"),
    ("⋅", "*"),
    ("÷", "/"),
    ("²", "^2"),
    ("³", "^3"),
    ("π", "pi"),
    ("≥", ">="),
    ("≤", "<="),
    ("≠", "!="),
    ("∞", "oo"),
    ("√", "sqrt"),
    (" ", " "),
    ("{,}", ","),
]
_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_NO_SOLUTION = {
    "vô nghiệm",
    "vo nghiem",
    "vn",
    "∅",
    "{}",
    "không có nghiệm",
    "khong co nghiem",
    "phương trình vô nghiệm",
    "bất phương trình vô nghiệm",
    "no solution",
    "none",
    "s = ∅",
    "s = {}",
}
_ALL_REALS = {"mọi x", "moi x", "r", "ℝ", "x ∈ r", "x thuộc r", "mọi số thực", "với mọi x", "all x"}
_ARROWS = re.compile(r"^\s*(<=>|=>|⇔|⇒|→|->|=)\s*")
_SPLIT_WORDS = r"\bhoặc\b|\bhoac\b|\bor\b|\bvà\b|\bva\b|\band\b"
_REL = r"(<=|>=|!=|<|>)"


# ---------------------------------------------------------------- reading answers


def normalize(text: str) -> str:
    if not isinstance(text, str):
        raise Unreadable("not text")
    t = text.translate(_SUBSCRIPTS)
    for a, b in _SUBS:
        t = t.replace(a, b)
    t = re.sub(r"\|([^|]+)\|", r"(Abs(\1))", t)  # "ln|x|" → "ln(Abs(x))"
    t = re.sub(r"sqrt\s*(\d+(?:[.,]\d+)?)", r"sqrt(\1)", t)
    t = re.sub(r"sqrt\s+([a-z])\b", r"sqrt(\1)", t)
    t = re.sub(r"(?<!\w)e(?!\w)", "E", t)  # Euler's number
    return " ".join(t.split())


def _decimal_comma(t: str) -> str:
    return re.sub(r"(?<=\d),(?=\d)", ".", t)


def _rationalize(e: sp.Basic) -> sp.Basic:
    floats = e.atoms(sp.Float)
    return e.xreplace({f: sp.Rational(str(f)) for f in floats}) if floats else e


def parse_value(t: str) -> sp.Basic:
    t = t.strip()
    if not t:
        raise Unreadable("empty")
    try:
        e = sci_math.parse(t)
    except Exception as e:  # MathInputError, SympifyError, SyntaxError, TypeError, …
        raise Unreadable(str(e)) from e
    if isinstance(e, bool):
        raise Unreadable("not an expression")
    return _rationalize(e)


def _expr(t: str) -> sp.Expr:
    e = parse_value(t)
    if not isinstance(e, sp.Expr):
        raise Unreadable("expected an expression, got an equation")
    return e


def key_value(text: str) -> sp.Expr:
    """Keys are written by our generators, so they always parse."""
    return _rationalize(sci_math.parse(text))


def equal(a: sp.Basic, b: sp.Basic) -> bool:
    d = a - b
    if d == 0:
        return True
    try:
        if sp.simplify(d) == 0:
            return True
    except Exception:
        pass
    # Numeric fallback for identities simplify can't close (nested radicals, trig values).
    free = sorted(d.free_symbols, key=str)
    points = [{}] if not free else [dict.fromkeys(free, v) for v in (0.37, 1.91, -2.29)]
    try:
        for p in points:
            v = complex(sp.N(d.subs(p), 30))
            if not math.isfinite(abs(v)) or abs(v) > 1e-9:
                return False
        return True
    except (TypeError, ValueError):
        return False


def _split(t: str) -> list[str]:
    if re.search(rf";|{_SPLIT_WORDS}", t, flags=re.IGNORECASE):
        parts = re.split(rf";|{_SPLIT_WORDS}", t, flags=re.IGNORECASE)
    elif re.search(r",\s", t) or t.count("=") > 1:
        parts = t.split(",")
    else:
        parts = [t]
    return [p.strip() for p in parts if p.strip()]


def _strip_name(p: str) -> str:
    """'x1 = 2' → '2', "f'(x) = 3x" → '3x'."""
    return re.sub(r"^[A-Za-z]\w*'*\s*(\(\s*[a-z]\s*\))?\s*=\s*", "", p.strip())


# ---------------------------------------------------------------- the graders


def _result(correct: bool, feedback: str, reason: str, score: float | None = None) -> dict:
    return {
        "correct": correct,
        "score": score if score is not None else (1.0 if correct else 0.0),
        "feedback": feedback,
        "reason": reason,
    }


OK = "Chính xác!"
WRONG = "Chưa đúng rồi."


def _is_lowest(t: str, key: sp.Expr) -> bool:
    s = t.replace(" ", "")
    if key.is_Integer:
        return re.fullmatch(r"-?\d+", s) is not None
    m = re.fullmatch(r"-?\(?-?(\d+)\)?/\(?-?(\d+)\)?", s)
    return m is not None and int(m[2]) > 1 and math.gcd(int(m[1]), int(m[2])) == 1


def _grade_number(answer: dict, data: dict, response: str) -> dict:
    key = key_value(answer["value"])
    t = _strip_name(normalize(response))
    t = t.rstrip("%").strip().replace(":", "/")
    if key.is_Integer and re.fullmatch(r"-?\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")  # 12.345 written with a thousands dot
    t = re.sub(r"(?<=\d)\s(?=\d{3}(?!\d))", "", t)  # 12 345
    v = _expr(_decimal_comma(t))
    if v.free_symbols:
        raise Unreadable("the answer should be a number")
    if equal(v, key):
        if answer.get("form") == "lowest" and not _is_lowest(t, key):
            return _result(False, FORM_HINT["lowest"], "form", 0.5)
        m = re.fullmatch(r"-?(\d+)/(\d+)", t.replace(" ", ""))
        if m and math.gcd(int(m[1]), int(m[2])) > 1:
            return _result(True, OK + " Nhớ rút gọn phân số nhé.", "ok")
        return _result(True, OK, "ok")
    tol = answer.get("tol")
    if tol is not None and abs(float(sp.N(v - key))) <= tol:
        return _result(True, OK, "ok")
    return _result(False, WRONG, "wrong")


def _factored(e: sp.Expr) -> bool:
    if isinstance(e, sp.Add):
        return False
    for f in sp.Mul.make_args(e):
        base = f.base if isinstance(f, sp.Pow) else f
        if not base.free_symbols:
            continue
        factors = sp.factor_list(base)[1]
        if len(factors) > 1 or any(m > 1 for _, m in factors):
            return False
    return True


def _radical_simplified(t: str, key: sp.Expr) -> bool:
    radicands = re.findall(r"sqrt\((\d+)\)", t)
    if any(any(m > 1 for m in sp.factorint(int(n)).values()) for n in radicands):
        return False
    if re.search(r"/\s*\(?[^)]*sqrt", t):
        return False  # a root left in the denominator
    return t.count("sqrt") <= str(key).count("sqrt")


def _grade_expression(answer: dict, data: dict, response: str) -> dict:
    form = answer.get("form", "any")
    t = _decimal_comma(_strip_name(normalize(response)))
    v = _expr(t)
    if form == "antiderivative":
        var = sp.Symbol(answer["variable"])
        f = key_value(answer["integrand"])
        # The domain is given in the question (x > 0), so |x| = x there.
        v = v.replace(sp.Abs, lambda arg: arg)
        if equal(sp.diff(v, var), f):
            return _result(True, OK, "ok")
        return _result(False, WRONG + " Thử lấy đạo hàm kết quả của bạn để kiểm tra.", "wrong")
    key = key_value(answer["value"])
    if not equal(v, key):
        return _result(False, WRONG, "wrong")
    ok = {
        "any": True,
        "expanded": v == sp.expand(v),
        "factored": _factored(v),
        "simplified": sp.gcd(*sp.fraction(sp.together(v))).free_symbols == set(),
        "radical_simplified": _radical_simplified(t, key),
    }.get(form, True)
    if not ok:
        return _result(False, FORM_HINT[form], "form", 0.5)
    return _result(True, OK, "ok")


def _parse_set(response: str) -> list[sp.Expr]:
    t = normalize(response)
    if t.lower().strip(" .") in _NO_SOLUTION:
        return []
    t = re.sub(r"^S\s*=\s*", "", t).strip().strip("{}").strip()
    if not t or t.lower() in _NO_SOLUTION:
        return []
    values = []
    for p in _split(t):
        v = _expr(_decimal_comma(_strip_name(p)))
        if v.free_symbols:
            raise Unreadable("each solution should be a number")
        values.append(v)
    return values


def _match(learner: list, key: list) -> tuple[list, list]:
    """Returns (missing key values, extra learner values)."""
    missing = [k for k in key if not any(equal(v, k) for v in learner)]
    extra = [v for v in learner if not any(equal(v, k) for k in key)]
    return missing, extra


def _grade_set(answer: dict, data: dict, response: str) -> dict:
    key = [key_value(v) for v in answer["values"]]
    learner = _parse_set(response)
    missing, extra = _match(learner, key)
    if not missing and not extra:
        return _result(True, OK, "ok")
    if extra:
        return _result(False, WRONG + " Có giá trị không phải là nghiệm.", "extra")
    if not learner:
        return _result(False, WRONG + " Phương trình có nghiệm đấy, thử lại nhé.", "missing")
    return _result(False, "Đúng một phần: còn thiếu nghiệm.", "missing", 0.5)


def _parse_pair(response: str, names: list[str]) -> list[sp.Expr]:
    t = normalize(response)
    t = re.sub(r"^[A-Z]\s*(?=\()", "", t).strip()  # "I(2; -5)"
    t = t.strip("()").strip()
    parts = _split(t)
    if len(parts) == 1 and t.count(",") == 1:
        parts = [p.strip() for p in t.split(",")]
    if len(parts) != len(names):
        raise Unreadable(f"expected {len(names)} values")
    named: dict[str, str] = {}
    plain: list[str] = []
    for p in parts:
        m = re.fullmatch(r"([A-Za-z]\w*)\s*=\s*(.+)", p)
        if m:
            named[m[1]] = m[2]
        else:
            plain.append(p)
    if named and not plain and set(named) == set(names):
        ordered = [named[n] for n in names]
    elif not named:
        ordered = plain
    else:
        raise Unreadable("mixed or unknown names")
    values = [_expr(_decimal_comma(p)) for p in ordered]
    if any(v.free_symbols for v in values):
        raise Unreadable("values should be numbers")
    return values


def _grade_pair(answer: dict, data: dict, response: str) -> dict:
    key = [key_value(v) for v in answer["values"]]
    learner = _parse_pair(response, answer["variables"])
    if all(equal(a, b) for a, b in zip(learner, key, strict=True)):
        return _result(True, OK, "ok")
    if sum(equal(a, b) for a, b in zip(learner, key, strict=True)) == len(key) - 1:
        return _result(False, "Đúng một phần: còn một giá trị chưa đúng.", "partial", 0.5)
    return _result(False, WRONG, "wrong")


def _atom_set(atom: str, var: sp.Symbol) -> sp.Set:
    atom = atom.strip()
    m = re.fullmatch(rf"(.+?){_REL}(.+?){_REL}(.+)", atom)  # chained: 1 < x <= 3
    if m:
        return _atom_set(m[1] + m[2] + m[3], var) & _atom_set(m[3] + m[4] + m[5], var)
    m = re.fullmatch(rf"(.+?){_REL}(.+)", atom)
    if not m:
        raise Unreadable("expected <, >, ≤, ≥ or ≠")
    left, op, right = _expr(m[1]), m[2], _expr(m[3])
    if op == "!=":
        return sp.S.Reals - sp.solveset(sp.Eq(left, right), var, sp.S.Reals)
    rel = {"<": sp.Lt, "<=": sp.Le, ">": sp.Gt, ">=": sp.Ge}[op]
    result = sp.solveset(rel(left, right), var, sp.S.Reals)
    if isinstance(result, sp.ConditionSet):
        raise Unreadable("could not solve")
    return result


def solution_set(text: str, var: sp.Symbol) -> sp.Set:
    t = normalize(text)
    low = t.lower().strip(" .")
    if low in _NO_SOLUTION:
        return sp.S.EmptySet
    if low in _ALL_REALS:
        return sp.S.Reals
    t = _decimal_comma(t)
    union: sp.Set = sp.S.EmptySet
    for disjunct in re.split(r"\bhoặc\b|\bhoac\b|\bor\b", t, flags=re.IGNORECASE):
        inter: sp.Set = sp.S.Reals
        for atom in re.split(r"\bvà\b|\bva\b|\band\b", disjunct, flags=re.IGNORECASE):
            inter = inter & _atom_set(atom, var)
        union = union | inter
    return union


def _grade_inequality(answer: dict, data: dict, response: str) -> dict:
    var = sp.Symbol(answer.get("variable", "x"))
    key = solution_set(answer["problem"], var)
    learner = solution_set(response, var)
    if learner == key or sp.simplify(learner.symmetric_difference(key)) == sp.S.EmptySet:
        return _result(True, OK, "ok")
    return _result(False, WRONG, "wrong")


def _grade_choice(answer: dict, data: dict, response: str) -> dict:
    choices = data.get("choices", [])
    t = response.strip()
    if re.fullmatch(r"\d+", t):
        index = int(t)
    elif re.fullmatch(r"[A-Ha-h]", t):
        index = ord(t.upper()) - ord("A")
    elif t in choices:
        index = choices.index(t)
    else:
        raise Unreadable("unknown choice")
    if not 0 <= index < len(choices):
        raise Unreadable("unknown choice")
    return _result(index == answer["index"], OK if index == answer["index"] else WRONG, "ok")


_QTY = re.compile(
    r"^(?P<num>[-+]?\s*(?:\d[\d\s.,]*|[.,]\d+)(?:\s*/\s*\d+)?"
    r"(?:\s*\*\s*10\s*\^\s*\(?\s*[-+]?\d+\s*\)?)?(?:[eE][-+]?\d+)?)\s*(?P<unit>.*)$"
)
# A value off by exactly one of these factors is almost always a missed unit conversion.
_CONVERSION_SLIPS = (3.6, 10, 60, 100, 1000, 3600, 10**6)


def _numbers(num: str) -> list[sp.Expr]:
    """A typed number, read every way a Vietnamese learner might mean it ("1.500" → 1500 or 1,5)."""
    t = num.replace(" ", "")
    t = re.sub(r"(\d)\.10\^", r"\1*10^", t)  # 2,5.10^3
    t = re.sub(r"\^\(?([-+]?\d+)\)?", r"^(\1)", t)
    readings = [_decimal_comma(t)]
    if "," not in t and re.fullmatch(r"-?\d{1,3}(\.\d{3})+", t):
        readings.insert(0, t.replace(".", ""))  # dot as thousands separator
    values = []
    for r in readings:
        v = _expr(r)
        if v.free_symbols:
            raise Unreadable("the answer should be a number")
        values.append(v)
    return values


def split_quantity(response: str) -> tuple[list[sp.Expr], str]:
    t = _strip_name(normalize(response))
    t = re.sub(r"(\d)\s*\.\s*10\s*\^", r"\1*10^", t)  # 2,5.10^3 (school notation for ×10³)
    m = _QTY.match(t)
    if not m:
        raise Unreadable("expected a number followed by a unit")
    return _numbers(m["num"].strip()), m["unit"].strip()


def _grade_quantity(answer: dict, data: dict, response: str) -> dict:
    from app.sci import units  # Pint loads its registry on first use; maths items never pay for it

    key = float(key_value(answer["value"]))
    key_unit = units.parse_unit(answer["unit"])
    # Exact unless the question asks for rounding: then the generator sets abs_tol (half the last
    # digit asked for) or rel_tol. The small default absorbs float noise from unit conversion.
    tol = answer.get("rel_tol", 0.002)
    abs_tol = answer.get("abs_tol", 0.0)

    def close(v: float) -> bool:
        return abs(v - key) <= max(abs(key) * tol, abs_tol, 1e-12)

    values, unit_text = split_quantity(response)
    floats = [float(v) for v in values]
    if not unit_text:
        if any(close(v) for v in floats):
            return _result(False, f"Giá trị đúng rồi, nhưng thiếu đơn vị ({answer['unit']}).", "form", 0.5)
        return _result(False, WRONG + f" Nhớ ghi cả đơn vị ({answer['unit']}) nhé.", "wrong")
    try:
        unit = units.parse_unit(unit_text)
    except units.UnitError as e:
        raise Unreadable(f"unknown unit {unit_text!r}") from e
    if not units.same_dimension(unit, key_unit):
        kind = units.dimension_name(answer["unit"])
        return _result(
            False,
            f"Đơn vị chưa đúng: đáp án là {kind}, đo bằng {answer['unit']} hoặc đơn vị cùng loại.",
            "units",
        )
    converted = [units.convert(v, unit, key_unit) for v in floats]
    if any(close(v) for v in converted):
        return _result(True, OK, "ok")
    for v in converted:
        if key and v:
            ratio = abs(v / key)
            if any(abs(ratio - f) <= f * tol or abs(ratio * f - 1) <= tol for f in _CONVERSION_SLIPS):
                return _result(
                    False,
                    WRONG + " Có vẻ bạn chưa đổi đơn vị đúng: kiểm tra lại bước đổi đơn vị nhé.",
                    "units",
                )
    return _result(False, WRONG, "wrong")


def _plain(t: str) -> str:
    t = unicodedata.normalize("NFC", t).lower()
    t = re.sub(r"[^\w\s]", " ", t)
    return " ".join(t.split())


def _no_accents(t: str) -> str:
    t = unicodedata.normalize("NFD", t.replace("đ", "d"))
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def _grade_text(answer: dict, data: dict, response: str) -> dict:
    said = _plain(response)
    if not said:
        raise Unreadable("empty answer")
    if len(said) > 120:
        raise Unreadable("answer too long for a short-answer question")
    accept = [_plain(a) for a in answer["accept"]]
    if said in accept:
        return _result(True, OK, "ok")
    bare = _no_accents(said)
    for a, shown in zip(accept, answer["accept"], strict=True):
        if bare == _no_accents(a):
            return _result(False, f"Đúng từ rồi nhưng sai chính tả: viết đúng là «{shown}».", "form", 0.5)
    return _result(False, WRONG, "wrong")


_TIME = re.compile(
    r"^(\d{1,2})\s*(?:giờ|gio|g|h|:|\.)?\s*(?:(\d{1,2})|(rưỡi|ruoi))?\s*(?:phút|phut|p|')?\s*(?:đúng|dung)?$"
)


def read_time(response: str) -> tuple[int, int]:
    """(hour 0-23, minute) from "8 giờ 15 phút", "8 giờ 15", "8:15", "8h15", "8 giờ rưỡi" or "8"."""
    t = unicodedata.normalize("NFC", response).lower().strip().rstrip(".")
    t = re.sub(r"\s+", " ", t.replace("sáng", "").replace("chiều", "").replace("tối", "")).strip()
    m = _TIME.match(t)
    if not m:
        raise Unreadable("not a time")
    hour = int(m.group(1))
    minute = 30 if m.group(3) else int(m.group(2) or 0)
    if hour > 24 or minute > 59:
        raise Unreadable("not a time")
    return hour, minute


def clock_as_number(prompt: str, response: str) -> str:
    """Clock questions made before the "time" answer kind (23/12/2026) expect one number: the
    minutes ("…chỉ 8 giờ bao nhiêu phút?" → 15) or the hour ("…chỉ mấy giờ?" → 8). A learner who
    writes the whole time ("8 giờ 15", "8:15", "8h15") is read as that number."""
    if re.fullmatch(r"\s*\d+\s*", response):
        return response
    try:
        hour, minute = read_time(response)
    except Unreadable:
        return response
    if "phút" in prompt:
        return str(minute)
    return str(hour) if minute == 0 else response


def _grade_time(answer: dict, data: dict, response: str) -> dict:
    hour, minute = read_time(response)
    # On a clock face 8 giờ and 20 giờ look the same.
    if hour % 12 == int(answer["hour"]) % 12 and minute == int(answer["minute"]):
        return _result(True, OK, "ok")
    if hour % 12 == int(answer["hour"]) % 12:
        return _result(False, "Đúng số giờ rồi, xem lại kim dài chỉ bao nhiêu phút nhé.", "wrong", 0.5)
    return _result(False, WRONG, "wrong")


_GRADERS = {
    "time": _grade_time,
    "text": _grade_text,
    "quantity": _grade_quantity,
    "number": _grade_number,
    "expression": _grade_expression,
    "set": _grade_set,
    "pair": _grade_pair,
    "inequality": _grade_inequality,
    "choice": _grade_choice,
}


# ---------------------------------------------------------------- finding the wrong step


def _equation_values(text: str, var: sp.Symbol) -> list[sp.Expr] | None:
    """A step of an equation solution, as its solution set (None if it can't be judged)."""
    t = _decimal_comma(normalize(text))
    if re.search(rf";|{_SPLIT_WORDS}", t, flags=re.IGNORECASE) or t.lower().strip(" .") in _NO_SOLUTION:
        return _parse_set(text)
    e = parse_value(t)
    if not isinstance(e, sp.Equality):
        return None
    s = sp.solveset(e, var, sp.S.Reals)
    return list(s) if isinstance(s, sp.FiniteSet) or s == sp.S.EmptySet else None


def first_wrong_step(kind: str, answer: dict, steps: list[str]) -> int | None:
    """1-based index of the first step that is not equivalent to the problem, or None.

    Each step of a correct solution keeps the same solutions (equations, inequalities) or the
    same value (calculations), so the first step that changes it is where the mistake is.
    """
    form = answer.get("form")
    for i, raw in enumerate(steps[:20], start=1):
        step = _ARROWS.sub("", raw).strip()
        if not step:
            continue
        try:
            if kind == "set":
                var = sp.Symbol(answer.get("variable", "x"))
                values = _equation_values(step, var)
                if values is None:
                    continue
                missing, extra = _match(values, [key_value(v) for v in answer["values"]])
                if missing or extra:
                    return i
            elif kind == "inequality":
                var = sp.Symbol(answer.get("variable", "x"))
                if solution_set(step, var) != solution_set(answer["problem"], var):
                    return i
            elif kind == "number" or (kind == "expression" and form != "antiderivative"):
                v = _expr(_decimal_comma(_strip_name(normalize(step))))
                if not equal(v, key_value(answer["value"])):
                    return i
            else:
                return None
        except Unreadable:
            continue
    return None


def grade(kind: str, answer: dict, data: dict, response: str, steps: list[str] | None = None) -> dict:
    """{"status": "graded", correct, score, feedback, reason, error_step} or {"status": "invalid", …}."""
    data = data or {}
    try:
        result = _GRADERS[kind](answer, data, response)
    except Unreadable as e:
        fmt = data.get("answer_format") or ANSWER_FORMAT.get(kind, "")
        return {
            "status": "invalid",
            "feedback": f"Mình chưa đọc được câu trả lời. {fmt}".strip(),
            "detail": str(e),
        }
    result["error_step"] = None
    if not result["correct"] and steps:
        step = first_wrong_step(kind, answer, steps)
        if step is not None:
            result["error_step"] = step
            result["feedback"] += f" Bước {step} chưa đúng: nó không tương đương với bước trước."
    return {"status": "graded"} | result
