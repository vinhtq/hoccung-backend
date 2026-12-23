"""Maths question generators, one per skill in curriculum/math.yaml (plan §4.5).

Each generator picks numbers with a seeded random generator, builds the question, and lets
SymPy compute the answer key from the question itself. `generate()` then grades the key's own
display text with the real grader: a question whose key doesn't pass is never shown. Same
(code, difficulty, seed) → same question, so an item can always be rebuilt.

Difficulty: 1 = first contact, 2 = standard, 3 = harder (still within the grade).
Prompts are Markdown with $…$ maths (KaTeX in the web app), in Vietnamese.
"""

import math
import random
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from itertools import product

import sympy as sp

from app.learning import grading
from app.sci.math import MathInputError

VERSION = 2  # 2: questions about a figure carry it (data.figure)
x, y = sp.symbols("x y")


@dataclass
class Draft:
    prompt: str
    kind: str
    answer: dict
    data: dict = field(default_factory=dict)


class Reject(Exception):
    """These numbers gave no valid, unique answer: draw again."""


Generator = Callable[[random.Random, int], Draft]
GENERATORS: dict[str, Generator] = {}


def gen(code: str) -> Callable[[Generator], Generator]:
    def register(f: Generator) -> Generator:
        GENERATORS[code] = f
        return f

    return register


def _answer_format(code: str, kind: str) -> str:
    """The format hint. Primary maths shows only examples the grade knows
    (phân số from lớp 4, số thập phân from lớp 5)."""
    m = re.match(r"m(\d+)\.", code)
    if kind == "number" and m and int(m.group(1)) <= 5:
        return {4: "Viết một số, ví dụ 12 hoặc 3/4.", 5: "Viết một số, ví dụ 12, 3/4 hoặc 2,5."}.get(
            int(m.group(1)), "Viết một số, ví dụ 12."
        )
    return grading.ANSWER_FORMAT[kind]


def generate(code: str, difficulty: int, seed: int) -> dict:
    rng = random.Random(f"{code}:{difficulty}:{seed}")
    for _ in range(60):
        try:
            draft = GENERATORS[code](rng, difficulty)
        except (Reject, ZeroDivisionError):
            continue
        draft.data.setdefault("answer_format", _answer_format(code, draft.kind))
        try:
            check = grading.grade(draft.kind, draft.answer, draft.data, draft.answer["display"])
        except MathInputError:
            continue  # e.g. a number too large for the grader: draw again
        if check["status"] == "graded" and check["correct"]:
            return asdict(draft)
    raise RuntimeError(f"generator {code} gave no valid question (difficulty {difficulty}, seed {seed})")


def generate_many(specs: list[dict]) -> list[dict]:
    """specs: [{"code", "difficulty", "seed"}] → drafts (one worker call for a whole homework set)."""
    return [generate(s["code"], s["difficulty"], s["seed"]) for s in specs]


# ---------------------------------------------------------------- formatting helpers


def T(e: sp.Basic) -> str:
    return sp.latex(e)


def dec_str(r: sp.Rational, comma: bool = True) -> str:
    d = (Decimal(int(r.p)) / Decimal(int(r.q))).normalize()
    s = format(d, "f")
    return s.replace(".", ",") if comma else s


def dec_tex(r: sp.Rational) -> str:
    return dec_str(sp.Rational(r)).replace(",", "{,}")


def int_tex(n: int) -> str:
    s = f"{abs(n):,}".replace(",", "\\,") if abs(n) >= 10_000 else str(abs(n))
    return ("-" if n < 0 else "") + s


def frac_tex(r: sp.Rational, paren_negative: bool = False) -> str:
    r = sp.Rational(r)
    if r.q == 1:
        s = str(r.p)
    else:
        s = ("-" if r < 0 else "") + f"\\frac{{{abs(r.p)}}}{{{r.q}}}"
    return f"\\left({s}\\right)" if paren_negative and r < 0 else s


def p(n: int) -> str:
    """A number inside an expression string: negatives in parentheses."""
    return f"({n})" if n < 0 else str(n)


def vn_ops(expr: str, times: str = "\\times") -> str:
    """'12*3 + 8/2' → '12 \\times 3 + 8 : 2' (Vietnamese school notation)."""
    s = expr.replace("*", f" {times} ").replace("/", " : ")
    s = s.replace("(", "\\left(").replace(")", "\\right)")
    s = s.replace(".", "{,}")
    return " ".join(s.split())


def number(key: sp.Expr, *, decimal: bool = False, **extra) -> dict:
    key = sp.nsimplify(key) if isinstance(key, sp.Float) else key
    return {
        "value": str(key),
        "display": dec_str(key) if decimal else str(key),
        "tex": dec_tex(key) if decimal else T(key),
    } | extra


def calc(
    expr: str, *, tex: str | None = None, ask: str = "Tính", decimal: bool = False, times: str = "\\times"
) -> Draft:
    key = grading.key_value(expr)
    if key.free_symbols:
        raise Reject
    shown = tex or vn_ops(expr, times)
    return Draft(f"{ask}: ${shown}$", "number", number(key, decimal=decimal))


def figure(points: dict, **parts) -> dict:
    """A figure drawn under the question (data.figure), same spec as the tutor's `geometry` visual:
    points name → [x, y] (y up); polygons, segments, dashed, arrows ([from, to], head at `to`),
    right_angles ([p, vertex, q]), seg_labels ([a, b, text]: a side's length), hide (unnamed points),
    names (shown name of a point, e.g. F2 → F')."""
    spec: dict = {
        "type": "geometry",
        "points": {k: [round(float(x), 3), round(float(y), 3)] for k, (x, y) in points.items()},
    }
    spec.update({k: v for k, v in parts.items() if v})
    return spec


def clock_figure(hour: int, minute: int) -> dict:
    return {"type": "clock", "hour": hour, "minute": minute}


def cm(v) -> str:
    return f"{dec_str(sp.Rational(v))} cm"


def nz(rng: random.Random, a: int, b: int) -> int:
    while True:
        v = rng.randint(a, b)
        if v:
            return v


def set_display(s: sp.Set) -> tuple[str, str]:
    """A solution set as text a learner would write (and the grader reads), plus LaTeX."""
    if s == sp.S.EmptySet:
        return "vô nghiệm", "\\text{vô nghiệm}"
    if s == sp.S.Reals:
        return "mọi x", "x \\in \\mathbb{R}"
    if isinstance(s, sp.Union) and len(s.args) == 2:
        a, b = sorted(s.args, key=lambda i: float(i.inf))
        if a.inf == -sp.oo and b.sup == sp.oo and a.sup == b.inf and a.right_open and b.left_open:
            return f"x != {a.sup}", f"x \\neq {T(a.sup)}"
        pa, pb = set_display(a), set_display(b)
        return f"{pa[0]} hoặc {pb[0]}", f"{pa[1]} \\text{{ hoặc }} {pb[1]}"
    if isinstance(s, sp.Interval):
        lo, hi = s.inf, s.sup
        if lo == -sp.oo:
            op = "<" if s.right_open else "<="
            return f"x {op} {hi}", f"x {'<' if s.right_open else '\\le'} {T(hi)}"
        if hi == sp.oo:
            op = ">" if s.left_open else ">="
            return f"x {op} {lo}", f"x {'>' if s.left_open else '\\ge'} {T(lo)}"
        lop = "<" if s.left_open else "<="
        rop = "<" if s.right_open else "<="
        ltex = "<" if s.left_open else "\\le"
        rtex = "<" if s.right_open else "\\le"
        return f"{lo} {lop} x {rop} {hi}", f"{T(lo)} {ltex} x {rtex} {T(hi)}"
    raise Reject


def roots_answer(eq: sp.Equality, var: sp.Symbol = x) -> dict:
    s = sp.solveset(eq, var, sp.S.Reals)
    if not (isinstance(s, sp.FiniteSet) or s == sp.S.EmptySet):
        raise Reject
    values = sorted(s, key=lambda v: float(v))
    display = "; ".join(f"x = {v}" for v in values) if values else "vô nghiệm"
    tex = "; ".join(f"x = {T(v)}" for v in values) if values else "\\text{vô nghiệm}"
    return {"values": [str(v) for v in values], "variable": str(var), "display": display, "tex": tex}


def eq_tex(lhs: sp.Basic, rhs: sp.Basic) -> str:
    return f"{T(lhs)} = {T(rhs)}"


# ---------------------------------------------------------------- Lớp 1–2


@gen("m1.add_sub_10")
def _(rng, d):
    top = 5 if d == 1 else 10
    if d == 3 and rng.random() < 0.6:
        a, total = rng.randint(0, 9), rng.randint(1, 10)
        if a > total:
            a, total = total, a
        key = sp.solve(sp.Eq(a + x, total), x)[0]
        return Draft(f"Điền số thích hợp vào ô trống: ${a} + \\square = {total}$", "number", number(key))
    if rng.random() < 0.5:
        a = rng.randint(0, top)
        return calc(f"{a} + {rng.randint(0, top - a)}")
    a = rng.randint(1, top)
    return calc(f"{a} - {rng.randint(0, a)}")


@gen("m1.compare_100")
def _(rng, d):
    hi = 20 if d == 1 else 100
    a = rng.randint(0, hi)
    b = (a // 10) * 10 + rng.randint(0, 9) if d == 3 else rng.randint(0, hi)
    if rng.random() < 0.15:
        b = a
    choices = ["<", ">", "="]
    index = 0 if sp.Integer(a) < b else 1 if sp.Integer(a) > b else 2
    return Draft(
        f"Chọn dấu thích hợp: ${a} \\;\\square\\; {b}$",
        "choice",
        {"index": index, "display": str(index), "tex": choices[index]},
        {"choices": choices},
    )


@gen("m1.add_sub_100_no_carry")
def _(rng, d):
    if d == 1:
        a, b = rng.randint(1, 8) * 10, rng.randint(1, 8) * 10
        return (
            calc(f"{a} + {b}") if a + b < 100 and rng.random() < 0.5 else calc(f"{max(a, b)} - {min(a, b)}")
        )
    a1, b1 = rng.randint(1, 8), rng.randint(0 if d == 2 else 1, 8)
    if rng.random() < 0.5:
        if a1 + b1 > 9:
            raise Reject
        a0 = rng.randint(0, 9)
        b0 = rng.randint(0, 9 - a0)
        return calc(f"{a1 * 10 + a0} + {b1 * 10 + b0}")
    if b1 > a1:
        a1, b1 = b1, a1
    a0 = rng.randint(0, 9)
    return calc(f"{a1 * 10 + a0} - {b1 * 10 + rng.randint(0, a0)}")


@gen("m2.add_sub_100_carry")
def _(rng, d):
    if rng.random() < 0.5:
        a = rng.randint(11, 89)
        b = rng.randint(2, 9) if d == 1 else rng.randint(11, 89)
        if a % 10 + b % 10 < 10 or a + b >= 100:
            raise Reject
        return calc(f"{a} + {b}")
    a = rng.randint(20, 99)
    b = rng.randint(2, 9) if d == 1 else rng.randint(11, a - 1)
    if a % 10 >= b % 10 or b >= a:
        raise Reject
    return calc(f"{a} - {b}")


@gen("m2.mul_div_2_5")
def _(rng, d):
    t, k = rng.choice([2, 5]), rng.randint(1, 10)
    r = rng.random()
    if r < 0.35:
        return calc(f"{t}*{k}")
    if r < 0.55:
        return calc(f"{t * k}/{t}")
    if r < 0.7:
        if rng.random() < 0.5:
            return ask_number(f"Điền số thích hợp: ${t} \\times \\square = {t * k}$", k)
        return ask_number(f"Điền số thích hợp: ${t * k} : \\square = {k}$", t)
    if r < 0.85:
        what, unit = rng.choice([("con gà", "chân"), ("chiếc xe đạp", "bánh"), ("đôi đũa", "chiếc đũa")])
        if t == 5:
            what, unit = rng.choice([("bàn tay", "ngón tay"), ("bông hoa", "cánh hoa"), ("túi", "quả cam")])
        return ask_number(f"Mỗi {what} có {t} {unit}. Hỏi {k} {what} có bao nhiêu {unit}?", t * k)
    name = rng.choice(["Lan", "Minh", "Hoa", "Nam"])
    return ask_number(
        f"{name} có {t * k} cái kẹo, chia đều vào {t} túi. Mỗi túi có mấy cái kẹo?"
        if rng.random() < 0.5
        else f"{name} có {t * k} cái kẹo, chia vào các túi, mỗi túi {t} cái. Được mấy túi?",
        k,
    )


@gen("m2.add_sub_1000")
def _(rng, d):
    if d == 1:
        a, b = rng.randint(1, 9) * 100, rng.randint(1, 9) * 100
    elif d == 2:
        a, b = rng.randint(100, 999), rng.randint(10, 99)
    else:
        a, b = rng.randint(100, 999), rng.randint(100, 999)
    if rng.random() < 0.5 and a + b <= 1000:
        return calc(f"{a} + {b}")
    return calc(f"{max(a, b)} - {min(a, b)}")


def ask_time(prompt: str, hour: int, minute: int) -> Draft:
    """Reading a clock: the learner writes "8 giờ 15 phút" (or 8:15, 8h15; "8" for o'clock)."""
    display = f"{hour} giờ" + (f" {minute} phút" if minute else "")
    return Draft(
        prompt,
        "time",
        {"hour": hour, "minute": minute, "display": display, "tex": display},
        {
            "answer_format": "Viết giờ và phút, ví dụ 8 giờ 15 phút."
            if minute
            else "Viết số giờ, ví dụ 8 giờ."
        },
    )


def ask_number(prompt: str, key: int) -> Draft:
    """A word problem or fill-in whose answer is one whole number."""
    return Draft(prompt, "number", number(sp.Integer(key)))


@gen("m2.add_sub_20_carry")
def _(rng, d):
    # Bảng cộng, bảng trừ qua 10: 9 + 5, 13 - 6 …
    a, b = rng.randint(2, 9), rng.randint(2, 9)
    if a + b <= 10:
        raise Reject
    if d == 2 and rng.random() < 0.4:
        return Draft(
            f"Điền số thích hợp vào ô trống: ${a} + \\square = {a + b}$", "number", number(sp.Integer(b))
        )
    return calc(f"{a} + {b}") if rng.random() < 0.5 else calc(f"{a + b} - {b}")


NAMES = ["Lan", "Minh", "An", "Hoa", "Nam", "Mai", "Bình", "Linh"]
THINGS = [
    ("quả táo", "quả"),
    ("bông hoa", "bông"),
    ("viên bi", "viên"),
    ("quyển vở", "quyển"),
    ("cái kẹo", "cái"),
]


@gen("m2.more_less")
def _(rng, d):
    # Bài toán về nhiều hơn, ít hơn một số đơn vị.
    p1, p2 = rng.sample(NAMES, 2)
    thing, unit = rng.choice(THINGS)
    a = rng.randint(5, 20) if d == 1 else rng.randint(12, 60)
    k = rng.randint(2, 9) if d == 1 else rng.randint(5, 30)
    if rng.random() < 0.5:
        if a + k > 99:
            raise Reject
        return ask_number(
            f"{p1} có {a} {thing}. {p2} có nhiều hơn {p1} {k} {thing}. Hỏi {p2} có bao nhiêu {thing}?", a + k
        )
    if k >= a:
        raise Reject
    return ask_number(
        f"{p1} có {a} {thing}. {p2} có ít hơn {p1} {k} {unit}. Hỏi {p2} có bao nhiêu {thing}?", a - k
    )


@gen("m2.kg_litre")
def _(rng, d):
    unit, what = rng.choice([("kg", "gạo"), ("kg", "đường"), ("l", "nước mắm"), ("l", "sữa")])
    name = "ki-lô-gam" if unit == "kg" else "lít"
    a, b = rng.randint(3, 20), rng.randint(2, 15)
    if d == 1:
        return Draft(
            f"Tính: ${a}\\,\\text{{{unit}}} + {b}\\,\\text{{{unit}}} = \\square\\,\\text{{{unit}}}$",
            "number",
            number(sp.Integer(a + b)),
        )
    if b >= a:
        a, b = b + a, b
    return ask_number(
        f"Nhà Lan có {a} {name} {what}, đã dùng hết {b} {name}. Hỏi nhà Lan còn lại bao nhiêu {name} {what}?",
        a - b,
    )


@gen("m2.broken_line")
def _(rng, d):
    n = 3 if d == 1 else rng.choice([3, 4])
    sides = [rng.randint(2, 9) if d == 1 else rng.randint(5, 25) for _ in range(n)]
    names = "ABCDE"[: n + 1]
    parts = ", ".join(f"{names[i]}{names[i + 1]} = {s}\\,\\text{{cm}}" for i, s in enumerate(sides))
    draft = ask_number(
        f"Đường gấp khúc ${names}$ có ${parts}$ (xem hình). "
        f"Độ dài đường gấp khúc ${names}$ là bao nhiêu xăng-ti-mét?",
        sum(sides),
    )
    # A zigzag, each piece drawn to its length.
    pts, xy = {names[0]: (0.0, 0.0)}, (0.0, 0.0)
    for i, s in enumerate(sides):
        a = math.radians(35 if i % 2 == 0 else -35)
        xy = (xy[0] + s * math.cos(a), xy[1] + s * math.sin(a))
        pts[names[i + 1]] = xy
    draft.data["figure"] = figure(
        pts,
        segments=[[names[i], names[i + 1]] for i in range(n)],
        seg_labels=[[names[i], names[i + 1], f"{s} cm"] for i, s in enumerate(sides)],
    )
    return draft


@gen("m2.clock")
def _(rng, d):
    r = rng.random()
    if d == 1 and r < 0.3:
        return ask_number("Một ngày có bao nhiêu giờ?", 24)
    if r < 0.55:
        # Read the clock in the picture: o'clock, then half and quarter past (lớp 2).
        h = rng.randint(1, 12)
        minute = 0 if d == 1 else rng.choice([0, 15, 30])
        draft = ask_time("Đồng hồ trong hình chỉ mấy giờ?", h, minute)
        draft.data["figure"] = clock_figure(h, minute)
        return draft
    if r < 0.75:
        h = rng.randint(13, 23)
        return ask_number(f"{h} giờ còn gọi là mấy giờ chiều (hoặc tối)?", h - 12)
    start = rng.randint(6, 10)
    span = rng.randint(1, 4)
    return ask_number(
        f"Lan bắt đầu học lúc {start} giờ sáng và học xong lúc {start + span} giờ. "
        "Lan học trong bao nhiêu giờ?",
        span,
    )


@gen("m2.numbers_1000")
def _(rng, d):
    h, t, u = rng.randint(1, 9), rng.randint(0, 9), rng.randint(0, 9)
    n = 100 * h + 10 * t + u
    r = rng.random()
    if d == 2 and r < 0.35:
        a = rng.randint(100, 999)
        b = (a // 100) * 100 + rng.randint(0, 99)
        choices = ["<", ">", "="]
        index = 0 if a < b else 1 if a > b else 2
        return Draft(
            f"Chọn dấu thích hợp: ${a} \\;\\square\\; {b}$",
            "choice",
            {"index": index, "display": str(index), "tex": choices[index]},
            {"choices": choices},
        )
    if r < 0.6:
        return ask_number(f"Số gồm {h} trăm, {t} chục và {u} đơn vị viết là số nào?", n)
    place, digit = rng.choice([("hàng trăm", h), ("hàng chục", t), ("hàng đơn vị", u)])
    return ask_number(f"Trong số {n}, chữ số {place} là chữ số nào?", digit)


@gen("m2.length_units")
def _(rng, d):
    facts = [("m", "dm", 10), ("dm", "cm", 10), ("m", "cm", 100), ("km", "m", 1000)]
    if d == 1:
        what, unit, key = rng.choice(facts)
        return ask_number(f"Điền số thích hợp: $1\\,\\text{{{what}}} = \\square\\,\\text{{{unit}}}$", key)
    k = rng.randint(2, 9)
    big, small, f = rng.choice([("m", "dm", 10), ("dm", "cm", 10), ("m", "cm", 100)])
    if rng.random() < 0.5:
        return ask_number(f"Điền số thích hợp: ${k}\\,\\text{{{big}}} = \\square\\,\\text{{{small}}}$", k * f)
    extra = rng.randint(1, 9)
    return ask_number(
        f"Điền số thích hợp: ${k}\\,\\text{{{big}}}\\;{extra}\\,\\text{{{small}}}"
        f" = \\square\\,\\text{{{small}}}$",
        k * f + extra,
    )


@gen("m2.money")
def _(rng, d):
    notes = [100, 200, 500, 1000]
    if d == 1:
        a, b = rng.sample([100, 200, 500], 2)
        return ask_number(f"Mẹ có một tờ {a} đồng và một tờ {b} đồng. Mẹ có tất cả bao nhiêu đồng?", a + b)
    pay = rng.choice(notes[1:])
    price = rng.randint(1, pay // 100 - 1) * 100 if pay > 100 else 0
    if price <= 0:
        raise Reject
    return ask_number(
        f"An mua một cái bút giá {price} đồng và đưa cô bán hàng tờ {pay} đồng. "
        "Cô trả lại An bao nhiêu đồng?",
        pay - price,
    )


# ---------------------------------------------------------------- Lớp 3–4


@gen("m3.mul_div_tables")
def _(rng, d):
    t = rng.randint(2, 5) if d == 1 else rng.randint(6, 9) if d == 2 else rng.randint(2, 9)
    k = rng.randint(1, 10)
    if d == 3 and rng.random() < 0.4:
        key = sp.solve(sp.Eq(x * t, t * k), x)[0]
        return Draft(
            f"Điền số thích hợp vào ô trống: $\\square \\times {t} = {t * k}$", "number", number(key)
        )
    return calc(f"{t}*{k}") if rng.random() < 0.5 else calc(f"{t * k}/{t}")


@gen("m3.mul_by_one_digit")
def _(rng, d):
    a = rng.randint(10, 49) if d == 1 else rng.randint(10, 99) if d == 2 else rng.randint(100, 999)
    b = rng.randint(2, 5) if d == 1 else rng.randint(2, 9)
    if a * b > 9999:
        raise Reject
    return calc(f"{a}*{b}")


@gen("m3.div_by_one_digit")
def _(rng, d):
    q = rng.randint(10, 30) if d == 1 else rng.randint(10, 99) if d == 2 else rng.randint(100, 199)
    b = rng.randint(2, 5) if d == 1 else rng.randint(2, 9)
    return calc(f"{q * b}/{b}")


@gen("m3.order_of_operations")
def _(rng, d):
    a, b, c = rng.randint(2, 50), rng.randint(2, 9), rng.randint(2, 9)
    templates = {
        1: [f"{a} + {b}*{c}", f"{b}*{c} - {min(a, b * c)}"],
        2: [f"({a} + {b})*{c}", f"{c}*({a} - {min(a, b)})", f"({a * c} - {b * c})/{c}"],
        3: [f"{a}*{b} + {c}*{rng.randint(2, 9)}", f"({a} + {b})*{c} - {a}", f"{a} + {b * c}/{c}*{b}"],
    }[d]
    draft = calc(rng.choice(templates), ask="Tính giá trị của biểu thức")
    if sp.Rational(draft.answer["value"]) < 0:
        raise Reject
    return draft


@gen("m4.add_sub_large")
def _(rng, d):
    lo, hi = {1: (1000, 9999), 2: (10_000, 99_999), 3: (100_000, 999_999)}[d]
    a, b = rng.randint(lo, hi), rng.randint(lo // 10, hi)
    if rng.random() < 0.5:
        return calc(f"{a} + {b}", tex=f"{int_tex(a)} + {int_tex(b)}")
    a, b = max(a, b), min(a, b)
    return calc(f"{a} - {b}", tex=f"{int_tex(a)} - {int_tex(b)}")


@gen("m4.mul_div_multi_digit")
def _(rng, d):
    if d == 3 or (d == 2 and rng.random() < 0.4):
        q, b = rng.randint(12, 250), rng.randint(11, 99)
        return calc(f"{q * b}/{b}", tex=f"{int_tex(q * b)} : {b}")
    a = rng.randint(11, 99) if d == 1 else rng.randint(100, 999)
    b = rng.randint(11, 99)
    return calc(f"{a}*{b}")


@gen("m4.average")
def _(rng, d):
    n = d + 2
    avg = rng.randint(10, 60) if d == 1 else rng.randint(20, 200)
    deltas = [rng.randint(-9 * d, 9 * d) for _ in range(n - 1)]
    nums = [avg + v for v in deltas] + [avg - sum(deltas)]
    if min(nums) <= 0:
        raise Reject
    rng.shuffle(nums)
    key = sp.Rational(sum(sp.Integer(v) for v in nums), n)
    listed = "; ".join(str(v) for v in nums)
    return Draft(f"Tìm số trung bình cộng của các số: ${listed}$.", "number", number(key))


@gen("m4.fraction_simplify")
def _(rng, d):
    q = rng.randint(2, 9 if d == 1 else 12 if d == 2 else 20)
    num = rng.randint(1, q - 1) if d < 3 else rng.randint(1, 2 * q)
    k = rng.randint(2, 5 if d == 1 else 9 if d == 2 else 12)
    if sp.gcd(num, q) != 1 or num % q == 0:
        raise Reject
    key = sp.Rational(num * k, q * k)
    return Draft(
        f"Rút gọn phân số: $\\dfrac{{{num * k}}}{{{q * k}}}$",
        "number",
        number(key, form="lowest"),
        {"answer_format": "Viết phân số tối giản, ví dụ 3/4."},
    )


def _fraction_pair(rng: random.Random, d: int) -> tuple[sp.Rational, sp.Rational]:
    if d == 1:
        n = rng.randint(3, 12)
        return sp.Rational(rng.randint(1, n - 1), n), sp.Rational(rng.randint(1, n - 1), n)
    if d == 2:
        n, m = rng.randint(2, 6), rng.randint(2, 4)
        return sp.Rational(rng.randint(1, n), n), sp.Rational(rng.randint(1, n * m), n * m)
    n, m = rng.randint(2, 9), rng.randint(2, 9)
    if sp.gcd(n, m) != 1:
        raise Reject
    return sp.Rational(rng.randint(1, n), n), sp.Rational(rng.randint(1, m), m)


FRACTION_FORMAT = "Viết dạng phân số, ví dụ 5/6 (nên rút gọn)."


@gen("m4.fraction_add_sub")
def _(rng, d):
    a, b = _fraction_pair(rng, d)
    if a.q == 1 or b.q == 1:
        raise Reject
    if rng.random() < 0.5:
        key, op = a + b, "+"
    else:
        a, b = max(a, b), min(a, b)
        key, op = a - b, "-"
    if key == 0:
        raise Reject
    return Draft(
        f"Tính: ${frac_tex(a)} {op} {frac_tex(b)}$",
        "number",
        number(key),
        {"answer_format": FRACTION_FORMAT},
    )


@gen("m4.fraction_mul_div")
def _(rng, d):
    a, b = _fraction_pair(rng, max(d, 2))
    if a.q == 1 or b.q == 1:
        raise Reject
    key, op = (a * b, "\\times") if rng.random() < 0.5 else (a / b, ":")
    return Draft(
        f"Tính: ${frac_tex(a)} {op} {frac_tex(b)}$",
        "number",
        number(key),
        {"answer_format": FRACTION_FORMAT},
    )


# ---------------------------------------------------------------- Lớp 5


def _dec(rng: random.Random, lo: int, hi: int, places: int) -> sp.Rational:
    return sp.Rational(rng.randint(lo * 10**places, hi * 10**places), 10**places)


@gen("m5.decimal_add_sub")
def _(rng, d):
    a = _dec(rng, 1, 50 if d == 1 else 500, 1 if d == 1 else 2)
    b = _dec(rng, 1, 50 if d == 1 else 500, 1 if d < 3 else 2)
    if rng.random() < 0.5:
        return calc(f"{dec_str(a, False)} + {dec_str(b, False)}", decimal=True)
    a, b = max(a, b), min(a, b)
    return calc(f"{dec_str(a, False)} - {dec_str(b, False)}", decimal=True)


@gen("m5.decimal_mul_div")
def _(rng, d):
    if d == 1:
        a, b = _dec(rng, 1, 50, 1), sp.Integer(rng.randint(2, 9))
        return calc(f"{dec_str(a, False)}*{b}", decimal=True)
    if d == 2:
        a, b = _dec(rng, 1, 30, 1), _dec(rng, 1, 9, 1)
        return calc(f"{dec_str(a, False)}*{dec_str(b, False)}", decimal=True)
    b = rng.choice([sp.Integer(rng.randint(2, 9)), sp.Rational(1, 2), sp.Rational(1, 4), sp.Rational(3, 2)])
    q = _dec(rng, 1, 40, rng.randint(1, 2))
    return calc(f"{dec_str(q * b, False)}/{dec_str(b, False)}", decimal=True)


@gen("m5.percent")
def _(rng, d):
    if d == 1:
        pct = rng.choice([10, 20, 25, 50, 75])
        total = rng.randint(1, 20) * 20
        key = sp.Rational(pct, 100) * total
        return Draft(f"Tìm ${pct}\\%$ của ${total}$.", "number", number(key, decimal=True))
    if d == 2:
        b = rng.choice([20, 25, 40, 50, 80, 200, 400])
        a = rng.randint(1, b)
        key = sp.Rational(a, b) * 100
        if key.q > 10:
            raise Reject
        return Draft(
            f"Tìm tỉ số phần trăm của ${a}$ và ${b}$.",
            "number",
            number(key, decimal=True),
            {"answer_format": "Viết số phần trăm, ví dụ 37,5 hoặc 37,5%."},
        )
    pct, price = rng.choice([5, 10, 15, 20, 25, 30, 40]), rng.randint(4, 120) * 10_000
    key = sp.Integer(price) * (100 - pct) / 100
    return Draft(
        f"Một món đồ giá ${int_tex(price)}$ đồng được giảm giá "
        f"${pct}\\%$. Hỏi giá sau khi giảm là bao nhiêu đồng?",
        "number",
        number(key, decimal=True),
    )


@gen("m5.area_triangle_trapezoid")
def _(rng, d):
    places = 0 if d == 1 else 1
    if rng.random() < 0.5:
        a, h = _dec(rng, 2, 20, places), _dec(rng, 2, 15, places)
        key = a * h / 2
        q = f"Hình tam giác $ABC$ có độ dài đáy $BC = {dec_tex(a)}$ cm và chiều cao $AH = {dec_tex(h)}$ cm."
        foot = float(a) * rng.uniform(0.25, 0.75)
        fig = figure(
            {"A": (foot, h), "B": (0, 0), "C": (a, 0), "H": (foot, 0)},
            polygons=[["A", "B", "C"]],
            dashed=[["A", "H"]],
            right_angles=[["A", "H", "C"]],
            seg_labels=[["B", "C", cm(a)], ["A", "H", cm(h)]],
        )
        return Draft(
            f"{q} Tính diện tích (đơn vị cm²).", "number", number(key, decimal=True), {"figure": fig}
        )
    else:
        a, b, h = _dec(rng, 4, 20, places), _dec(rng, 2, 15, places), _dec(rng, 2, 12, places)
        if a == b:
            raise Reject
        a, b = max(a, b), min(a, b)
        key = (a + b) * h / 2
        q = (
            f"Hình thang $ABCD$ có hai đáy $DC = {dec_tex(a)}$ cm và $AB = {dec_tex(b)}$ cm, "
            f"chiều cao $AH = {dec_tex(h)}$ cm."
        )
        left = float(a - b) * rng.uniform(0.2, 0.8)
        fig = figure(
            {"A": (left, h), "B": (left + float(b), h), "C": (a, 0), "D": (0, 0), "H": (left, 0)},
            polygons=[["A", "B", "C", "D"]],
            dashed=[["A", "H"]],
            right_angles=[["A", "H", "C"]],
            seg_labels=[["D", "C", cm(a)], ["A", "B", cm(b)], ["A", "H", cm(h)]],
        )
    return Draft(f"{q} Tính diện tích (đơn vị cm²).", "number", number(key, decimal=True), {"figure": fig})


# ---------------------------------------------------------------- Lớp 6


@gen("m6.powers")
def _(rng, d):
    if d == 1:
        a, n = rng.randint(2, 5), rng.randint(2, 4)
        return calc(f"{a}**{n}", tex=f"{a}^{{{n}}}", ask="Tính giá trị")
    if d == 2:
        a, m, n = rng.randint(2, 3), rng.randint(1, 5), rng.randint(1, 4)
        return calc(f"{a}**{m} * {a}**{n}", tex=f"{a}^{{{m}}} \\cdot {a}^{{{n}}}", ask="Tính giá trị")
    a, m, n = rng.randint(2, 5), rng.randint(4, 7), rng.randint(1, 3)
    b, k = rng.randint(2, 4), rng.randint(2, 3)
    return calc(
        f"{a}**{m} / {a}**{n} + {b}**{k}", tex=f"{a}^{{{m}}} : {a}^{{{n}}} + {b}^{{{k}}}", ask="Tính giá trị"
    )


@gen("m6.gcd_lcm")
def _(rng, d):
    g = rng.randint(2, 12)
    nums = [g * rng.randint(2, 9) for _ in range(2 if d < 3 else 3)]
    if len(set(nums)) < len(nums):
        raise Reject
    listed = ", ".join(str(v) for v in nums)
    if d == 1 or (d == 3 and rng.random() < 0.5):
        key = sp.Integer(sp.igcd(*nums))
        return Draft(f"Tìm $\\text{{ƯCLN}}({listed})$.", "number", number(key))
    if max(nums) > 60 and d == 2:
        raise Reject
    key = sp.ilcm(*nums)
    return Draft(f"Tìm $\\text{{BCNN}}({listed})$.", "number", number(sp.Integer(key)))


@gen("m6.integer_ops")
def _(rng, d):
    a, b, c = nz(rng, -20, 20), nz(rng, -20, 20), nz(rng, -9, 9)
    if d == 1:
        expr = rng.choice([f"{p(a)} + {p(b)}", f"{p(a)} - {p(b)}"])
    elif d == 2:
        expr = rng.choice([f"{p(c)}*({a} - {p(b)})", f"{p(a)}*{p(c)} + {p(b)}"])
    else:
        e = nz(rng, -6, 6)
        expr = rng.choice([f"{p(a)}*{p(c)} - {p(b * e)}/{p(e)}", f"({a} - {p(b)})*{p(c)} + {p(e)}"])
    return calc(expr, times="\\cdot")


def _neg_fraction(rng: random.Random, max_den: int = 9) -> sp.Rational:
    q = rng.randint(2, max_den)
    r = sp.Rational(nz(rng, -q * 2, q * 2), q)
    if r.q == 1:
        raise Reject
    return r


@gen("m6.fraction_ops")
def _(rng, d):
    a, b = _neg_fraction(rng), _neg_fraction(rng)
    if d == 1:
        key, tex = a + b, f"{frac_tex(a)} + {frac_tex(b, True)}"
    elif d == 2:
        key, tex = (
            (a * b, f"{frac_tex(a)} \\cdot {frac_tex(b, True)}")
            if rng.random() < 0.5
            else (
                a / b,
                f"{frac_tex(a)} : {frac_tex(b, True)}",
            )
        )
    else:
        c = _neg_fraction(rng)
        key, tex = a + b * c, f"{frac_tex(a)} + {frac_tex(b, True)} \\cdot {frac_tex(c, True)}"
    return Draft(f"Tính: ${tex}$", "number", number(key), {"answer_format": FRACTION_FORMAT})


# ---------------------------------------------------------------- Lớp 7


def _mixed(rng: random.Random) -> tuple[sp.Rational, str]:
    """A rational shown either as a decimal or as a fraction."""
    q = rng.choice([2, 4, 5, 10])
    r = sp.Rational(nz(rng, -3 * q, 3 * q), q)
    return r, dec_tex(r) if rng.random() < 0.5 else frac_tex(r)


def _wrap(r: sp.Rational, tex: str) -> str:
    return f"\\left({tex}\\right)" if r < 0 else tex


@gen("m7.rational_ops")
def _(rng, d):
    (a, at), (b, bt) = _mixed(rng), _mixed(rng)
    if d == 1:
        key, tex = a + b, f"{at} + {_wrap(b, bt)}"
    elif d == 2:
        c, ct = _mixed(rng)
        key, tex = a * b - c, f"{at} \\cdot {_wrap(b, bt)} - {_wrap(c, ct)}"
    else:
        c, ct = _mixed(rng)
        base = f"\\left({at}\\right)"
        key, tex = a**2 + b / c, f"{base}^2 + {_wrap(b, bt)} : {_wrap(c, ct)}"
    return Draft(
        f"Tính: ${tex}$", "number", number(key), {"answer_format": "Viết dạng phân số hoặc số thập phân."}
    )


@gen("m7.proportion")
def _(rng, d):
    a, b, c = rng.randint(2, 15), rng.randint(1, 15), rng.randint(2, 15)
    if sp.igcd(b, c) != 1:
        raise Reject  # show b/c already in lowest terms
    if d == 1:
        eq, tex = sp.Eq(x / a, sp.Rational(b, c)), f"\\dfrac{{x}}{{{a}}} = \\dfrac{{{b}}}{{{c}}}"
    elif d == 2:
        eq, tex = sp.Eq(sp.Integer(a) / x, sp.Rational(b, c)), f"\\dfrac{{{a}}}{{x}} = \\dfrac{{{b}}}{{{c}}}"
    else:
        m = nz(rng, -5, 5)
        eq = sp.Eq((x + m) / a, sp.Rational(b, c))
        tex = f"\\dfrac{{{T(x + m)}}}{{{a}}} = \\dfrac{{{b}}}{{{c}}}"
    sols = sp.solve(eq, x)
    if len(sols) != 1 or (d < 3 and not sols[0].is_Integer):
        raise Reject
    return Draft(
        f"Tìm $x$ biết: ${tex}$",
        "number",
        number(sols[0]),
        {"answer_format": "Viết giá trị của x, ví dụ 6 hoặc x = 6."},
    )


@gen("m7.sqrt_basic")
def _(rng, d):
    if d == 1:
        n = rng.randint(1, 15)
        return Draft(f"Tính: $\\sqrt{{{n * n}}}$", "number", number(sp.sqrt(n * n)))
    if d == 2:
        a, b = rng.randint(1, 12), rng.randint(1, 12)
        if rng.random() < 0.5:
            return Draft(
                f"Tính: $\\sqrt{{{a * a}}} + \\sqrt{{{b * b}}}$",
                "number",
                number(sp.sqrt(a * a) + sp.sqrt(b * b)),
            )
        if a == b:
            raise Reject
        r = sp.Rational(a * a, b * b)
        return Draft(f"Tính: $\\sqrt{{{frac_tex(r)}}}$", "number", number(sp.sqrt(r)))
    a, b, c = rng.randint(1, 9), rng.randint(1, 3), rng.randint(1, 7)
    r1, r2 = sp.Rational(a * a, 100), sp.Rational(c * c, 4)
    key = sp.sqrt(r1) * sp.sqrt(100 * b * b) - sp.sqrt(r2)
    tex = f"\\sqrt{{{dec_tex(r1)}}} \\cdot \\sqrt{{{100 * b * b}}} - \\sqrt{{{frac_tex(r2)}}}"
    return Draft(f"Tính: ${tex}$", "number", number(key))


@gen("m7.evaluate_expression")
def _(rng, d):
    v = nz(rng, -4, 4)
    if d < 3:
        expr = nz(rng, -6, 6) * x + rng.randint(-9, 9)
        if d == 2:
            expr += nz(rng, -3, 3) * x**2
        key = expr.subs(x, v)
        return Draft(f"Tính giá trị của biểu thức $A = {T(expr)}$ tại $x = {v}$.", "number", number(key))
    w = nz(rng, -4, 4)
    expr = x**2 - nz(rng, -3, 3) * x * y + rng.randint(-5, 5) * y
    key = expr.subs({x: v, y: w})
    return Draft(
        f"Tính giá trị của biểu thức $B = {T(expr)}$ tại $x = {v}$, $y = {w}$.", "number", number(key)
    )


def _poly(rng: random.Random, degree: int) -> sp.Expr:
    return nz(rng, -5, 5) * x**degree + sum(rng.randint(-7, 7) * x**k for k in range(degree))


EXPAND_FORMAT = "Viết đa thức đã thu gọn, ví dụ 3x^2 - 2x + 1."


def _expr_answer(key: sp.Expr, form: str, **extra) -> dict:
    return {"value": str(key), "variable": "x", "form": form, "display": str(key), "tex": T(key)} | extra


@gen("m7.poly_add_sub")
def _(rng, d):
    P, Q = _poly(rng, 2 if d == 1 else 3), _poly(rng, 2 if d < 3 else 3)
    add = d == 1 or rng.random() < 0.5
    key = sp.expand(P + Q if add else P - Q)
    if key.is_number:
        raise Reject
    return Draft(
        f"Cho $P(x) = {T(P)}$ và $Q(x) = {T(Q)}$. Tính $P(x) {'+' if add else '-'} Q(x)$.",
        "expression",
        _expr_answer(key, "expanded"),
        {"answer_format": EXPAND_FORMAT},
    )


@gen("m7.poly_mul")
def _(rng, d):
    A = nz(rng, -3, 3) * x + nz(rng, -6, 6)
    B = {1: nz(rng, -3, 3) * x + nz(rng, -6, 6), 2: x**2 + rng.randint(-4, 4) * x + nz(rng, -5, 5)}.get(
        d, x**2 + nz(rng, -3, 3) * x + nz(rng, -4, 4)
    )
    if d == 3:
        A = x**2 + nz(rng, -3, 3)
    key = sp.expand(A * B)
    return Draft(
        f"Thực hiện phép nhân: $\\left({T(A)}\\right)\\left({T(B)}\\right)$",
        "expression",
        _expr_answer(key, "expanded"),
        {"answer_format": EXPAND_FORMAT},
    )


# ---------------------------------------------------------------- Lớp 8


@gen("m8.identities")
def _(rng, d):
    a, b = rng.randint(2, 4), nz(rng, -7, 7)
    shown = {
        1: (x + b) ** 2,
        2: rng.choice([(a * x + b) ** 2, sp.Mul(a * x - abs(b), a * x + abs(b), evaluate=False)]),
        3: (x + rng.choice([-3, -2, -1, 1, 2, 3])) ** 3,
    }[d]
    key = sp.expand(shown)
    return Draft(
        f"Khai triển: ${T(shown)}$",
        "expression",
        _expr_answer(key, "expanded"),
        {"answer_format": EXPAND_FORMAT},
    )


@gen("m8.factor")
def _(rng, d):
    if d == 1:
        k, a = rng.randint(2, 6), nz(rng, -9, 9)
        expr = sp.expand(k * x * (x + a))
    elif d == 2:
        a, b = rng.randint(1, 4), rng.randint(1, 9)
        expr = rng.choice([sp.expand((a * x) ** 2 - b**2), sp.expand((x + rng.choice([-b, b])) ** 2)])
    else:
        r1, r2 = nz(rng, -8, 8), nz(rng, -8, 8)
        expr = rng.choice([sp.expand((x - r1) * (x - r2)), sp.expand(abs(r1) * x * (x - r2) * (x + r2))])
    key = sp.factor(expr)
    if isinstance(key, sp.Add):
        raise Reject
    return Draft(
        f"Phân tích đa thức thành nhân tử: ${T(expr)}$",
        "expression",
        _expr_answer(key, "factored"),
        {"answer_format": "Viết tích các nhân tử, ví dụ (x - 2)(x + 3) hoặc 2x(x + 1)."},
    )


@gen("m8.rational_expr")
def _(rng, d):
    r = nz(rng, -6, 6)
    if d == 1:
        expr = (x**2 - r**2) / (x - r)
    elif d == 2:
        s = nz(rng, -6, 6)
        if s in (r, -r):
            raise Reject
        expr = sp.expand((x - r) * (x - s)) / sp.expand((x - r) * (x + s))
    else:
        k, s = rng.randint(2, 4), nz(rng, -5, 5)
        if s in (r, -r):
            raise Reject
        expr = sp.expand(k * (x**2 - r**2)) / sp.expand((x + r) * (x + s))
    num, den = sp.fraction(expr)
    key = sp.cancel(expr)
    return Draft(
        f"Rút gọn phân thức (với điều kiện xác định): $\\dfrac{{{T(num)}}}{{{T(den)}}}$",
        "expression",
        _expr_answer(key, "simplified"),
        {"answer_format": "Viết phân thức đã rút gọn, ví dụ (x - 2)/(x + 3)."},
    )


STEPS_FORMAT = "Viết nghiệm, ví dụ x = 2. Bạn có thể ghi thêm từng bước biến đổi để mình tìm bước sai."


@gen("m8.linear_equation")
def _(rng, d):
    root = rng.randint(-9, 9)
    if d == 1:
        a, b = nz(rng, -9, 9), rng.randint(-20, 20)
        lhs, rhs = a * x + b, sp.Integer(a * root + b)
    elif d == 2:
        a, c, b = nz(rng, -9, 9), nz(rng, -9, 9), rng.randint(-20, 20)
        if a == c:
            raise Reject
        lhs, rhs = a * x + b, c * x + (a * root + b - c * root)
    else:
        # |a|, |c| ≥ 2 so the bracket shows ("1(x + 6)" reads oddly)
        a, c = (rng.choice([-1, 1]) * rng.randint(2, 6) for _ in range(2))
        m = nz(rng, -6, 6)
        if a == c:
            raise Reject
        lhs = sp.Mul(a, x - m, evaluate=False)
        n = rng.randint(-8, 8)
        rhs = sp.Mul(c, x + n, evaluate=False) + rng.randint(-10, 10)
    answer = roots_answer(sp.Eq(lhs, rhs))
    if len(answer["values"]) != 1:
        raise Reject
    return Draft(
        f"Giải phương trình: ${eq_tex(lhs, rhs)}$",
        "set",
        answer,
        {"answer_format": STEPS_FORMAT, "steps": True},
    )


@gen("m8.pythagoras")
def _(rng, d):
    triples = [(3, 4, 5), (6, 8, 10), (5, 12, 13), (8, 15, 17), (9, 12, 15), (7, 24, 25), (12, 16, 20)]
    if d == 1:
        a, b, _c = rng.choice(triples)
        key = sp.sqrt(a**2 + b**2)
        q = f"có $AB = {a}$ cm, $AC = {b}$ cm. Tính $BC$ (cm)."
        labels = [["A", "B", f"{a} cm"], ["A", "C", f"{b} cm"], ["B", "C", "?"]]
    elif d == 2:
        a, b, c = rng.choice(triples)
        key = sp.sqrt(c**2 - a**2)
        q = f"có $AB = {a}$ cm, $BC = {c}$ cm. Tính $AC$ (cm)."
        labels = [["A", "B", f"{a} cm"], ["B", "C", f"{c} cm"], ["A", "C", "?"]]
    else:
        a, b = rng.randint(1, 9), rng.randint(1, 9)
        key = sp.sqrt(a**2 + b**2)
        q = f"có $AB = {a}$ cm, $AC = {b}$ cm. Tính $BC$ (cm)."
        labels = [["A", "B", f"{a} cm"], ["A", "C", f"{b} cm"], ["B", "C", "?"]]
    fig = figure(
        {"A": (0, 0), "B": (0, a), "C": (b, 0)},
        polygons=[["A", "B", "C"]],
        right_angles=[["B", "A", "C"]],
        seg_labels=labels,
    )
    return Draft(
        f"Tam giác $ABC$ vuông tại $A$ {q}",
        "number",
        number(key),
        {"answer_format": "Viết số đo, có thể dùng căn, ví dụ 13 hoặc 2√5.", "figure": fig},
    )


# ---------------------------------------------------------------- Lớp 9

SQUARE_FREE = [2, 3, 5, 6, 7, 10, 11]
RADICAL_FORMAT = "Viết kết quả gọn nhất, ví dụ 5√3 hoặc 5sqrt(3)."


def _coef(m: int, first: bool) -> str:
    """A coefficient in front of a root: 1 → '', -1 → '-', and a sign between terms."""
    sign = ("-" if m < 0 else "") if first else ("- " if m < 0 else "+ ")
    return sign + ("" if abs(m) == 1 else str(abs(m)))


@gen("m9.radicals")
def _(rng, d):
    b = rng.choice(SQUARE_FREE)
    if d == 1:
        k = rng.randint(2, 6)
        tex, key = f"\\sqrt{{{k * k * b}}}", sp.sqrt(k * k * b)
    elif d == 2:
        k1, k2 = rng.sample(range(1, 6), 2)
        m, n = nz(rng, -3, 3), nz(rng, -3, 3)
        key = m * sp.sqrt(k1 * k1 * b) + n * sp.sqrt(k2 * k2 * b)
        tex = f"{_coef(m, True)}\\sqrt{{{k1 * k1 * b}}} {_coef(n, False)}\\sqrt{{{k2 * k2 * b}}}"
    else:
        a = b * rng.randint(1, 4)
        k = rng.randint(2, 5)
        key = sp.Integer(a) / sp.sqrt(b) + sp.sqrt(k * k * b)
        tex = f"\\dfrac{{{a}}}{{\\sqrt{{{b}}}}} + \\sqrt{{{k * k * b}}}"
    key = sp.nsimplify(key)
    if key == 0:
        raise Reject
    answer = {
        "value": str(key),
        "variable": "x",
        "form": "radical_simplified",
        "display": str(key),
        "tex": T(key),
    }
    return Draft(f"Rút gọn: ${tex}$", "expression", answer, {"answer_format": RADICAL_FORMAT})


@gen("m9.linear_system")
def _(rng, d):
    x0, y0 = rng.randint(-5, 5), rng.randint(-5, 5)
    if d == 1:
        a1, b1, a2 = nz(rng, -3, 3), nz(rng, -3, 3), nz(rng, -3, 3)
        b2 = -b1
    else:
        top = 4 if d == 2 else 7
        a1, b1, a2, b2 = (nz(rng, -top, top) for _ in range(4))
    if a1 * b2 - a2 * b1 == 0:
        raise Reject
    e1, e2 = sp.Eq(a1 * x + b1 * y, a1 * x0 + b1 * y0), sp.Eq(a2 * x + b2 * y, a2 * x0 + b2 * y0)
    sol = sp.solve([e1, e2], [x, y], dict=True)
    if len(sol) != 1:
        raise Reject
    vx, vy = sol[0][x], sol[0][y]
    return Draft(
        f"Giải hệ phương trình: $\\begin{{cases}} {eq_tex(e1.lhs, e1.rhs)} "
        f"\\\\ {eq_tex(e2.lhs, e2.rhs)} \\end{{cases}}$",
        "pair",
        {
            "values": [str(vx), str(vy)],
            "variables": ["x", "y"],
            "display": f"({vx}; {vy})",
            "tex": f"(x; y) = ({T(vx)}; {T(vy)})",
        },
        {"answer_format": "Viết nghiệm dạng (x; y), ví dụ (2; -1)."},
    )


def _ineq(rel: sp.core.relational.Relational, prompt_tex: str, ask: str = "Giải bất phương trình") -> Draft:
    s = sp.solveset(rel, x, sp.S.Reals)
    display, tex = set_display(s)
    return Draft(
        f"{ask}: ${prompt_tex}$",
        "inequality",
        {"problem": f"{rel.lhs} {rel.rel_op} {rel.rhs}", "variable": "x", "display": display, "tex": tex},
    )


REL_TEX = {"<": "<", "<=": "\\le", ">": ">", ">=": "\\ge"}
RELS = {"<": sp.Lt, "<=": sp.Le, ">": sp.Gt, ">=": sp.Ge}


@gen("m9.linear_inequality")
def _(rng, d):
    op = rng.choice(list(RELS))
    if d == 1:
        lhs, rhs = rng.randint(1, 9) * x + rng.randint(-10, 10), sp.Integer(rng.randint(-10, 10))
    elif d == 2:
        a, c = nz(rng, -9, 9), nz(rng, -9, 9)
        if a == c:
            raise Reject
        lhs, rhs = a * x + rng.randint(-10, 10), c * x + rng.randint(-10, 10)
    else:
        lhs, rhs = (
            -rng.randint(2, 9) * x + rng.randint(-10, 10),
            sp.Rational(rng.randint(-10, 10), rng.randint(2, 4)),
        )
    rel = RELS[op](lhs, rhs)
    if rel in (sp.true, sp.false):
        raise Reject
    return _ineq(rel, f"{T(lhs)} {REL_TEX[op]} {T(rhs)}")


@gen("m9.quadratic_equation")
def _(rng, d):
    if d == 1:
        if rng.random() < 0.5:
            k = rng.randint(1, 12) ** 2
            poly = x**2 - k
        else:
            a, b = nz(rng, -5, 5), nz(rng, -12, 12)
            poly = a * x**2 + b * x
    elif d == 2:
        a, r1, r2 = rng.choice([1, 1, 2, -1]), nz(rng, -9, 9), rng.randint(-9, 9)
        poly = sp.expand(a * (x - r1) * (x - r2))
    else:
        kind = rng.choice(["double", "none", "irrational", "rational"])
        if kind == "double":
            poly = sp.expand((x - nz(rng, -7, 7)) ** 2)
        elif kind == "none":
            poly = x**2 + rng.randint(-4, 4) * x + rng.randint(6, 15)
        elif kind == "irrational":
            poly = x**2 + rng.randint(-6, 6) * x + rng.randint(-5, -1)
        else:
            poly = sp.expand((2 * x - nz(rng, -5, 5)) * (x - rng.randint(-5, 5)))
        disc = sp.discriminant(poly, x)
        if (kind == "none" and disc >= 0) or (kind == "irrational" and sp.sqrt(disc).is_Integer):
            raise Reject
    answer = roots_answer(sp.Eq(poly, 0))
    return Draft(
        f"Giải phương trình: ${T(poly)} = 0$",
        "set",
        answer,
        {"answer_format": grading.ANSWER_FORMAT["set"], "steps": True},
    )


@gen("m9.vieta")
def _(rng, d):
    r1, r2 = nz(rng, -8, 8), nz(rng, -8, 8)
    poly = sp.expand((x - r1) * (x - r2))
    roots = sp.solve(poly, x)
    if len(roots) == 1:
        roots = roots * 2
    a, b = roots
    asks = {
        1: [("x_1 + x_2", a + b), ("x_1 x_2", a * b)],
        2: [("x_1^2 + x_2^2", a**2 + b**2)],
        3: [("\\dfrac{1}{x_1} + \\dfrac{1}{x_2}", 1 / a + 1 / b), ("x_1^3 + x_2^3", a**3 + b**3)],
    }[d]
    label, key = rng.choice(asks)
    return Draft(
        f"Gọi $x_1, x_2$ là hai nghiệm của phương trình ${T(poly)} "
        f"= 0$. Không giải phương trình, tính ${label}$.",
        "number",
        number(sp.nsimplify(key)),
    )


# ---------------------------------------------------------------- Lớp 10


@gen("m10.parabola_vertex")
def _(rng, d):
    a = 1 if d == 1 else rng.choice([-2, -1, 1, 2])
    h = rng.randint(-5, 5) if d < 3 else sp.Rational(nz(rng, -9, 9), 2)
    k = rng.randint(-9, 9)
    f = sp.expand(a * (x - h) ** 2 + k)
    c2, c1, _c0 = sp.Poly(f, x).all_coeffs()
    xv = -c1 / (2 * c2)
    yv = f.subs(x, xv)
    return Draft(
        f"Tìm tọa độ đỉnh $I$ của parabol $y = {T(f)}$.",
        "pair",
        {
            "values": [str(xv), str(yv)],
            "variables": ["x", "y"],
            "display": f"({xv}; {yv})",
            "tex": f"I\\left({T(xv)}; {T(yv)}\\right)",
        },
        {"answer_format": "Viết dạng (x; y), ví dụ (2; -5)."},
    )


@gen("m10.quadratic_inequality")
def _(rng, d):
    op = rng.choice(list(RELS))
    if d < 3:
        r1, r2 = sorted(rng.sample(range(-6, 7), 2))
        a = 1 if d == 1 else rng.choice([-1, 1, 2])
        poly = sp.expand(a * (x - r1) * (x - r2))
    else:
        poly = rng.choice(
            [
                sp.expand((x - nz(rng, -5, 5)) ** 2),
                x**2 + rng.randint(-3, 3) * x + rng.randint(5, 12),
                sp.expand(-2 * (x - rng.randint(-4, 4)) * (x - rng.randint(-4, 4))),
            ]
        )
    rel = RELS[op](poly, 0)
    if rel in (sp.true, sp.false):
        raise Reject
    return _ineq(rel, f"{T(poly)} {REL_TEX[op]} 0")


@gen("m10.dot_product")
def _(rng, d):
    if d == 2:
        m, n = rng.randint(1, 6), rng.randint(1, 6)
        ang = rng.choice([30, 45, 60, 90, 120, 135, 150])
        key = m * n * sp.cos(sp.pi * ang / 180)
        return Draft(
            f"Cho $|\\vec a| = {m}$, $|\\vec b| = {n}$ và góc giữa hai vectơ bằng ${ang}^\\circ$. "
            "Tính $\\vec a \\cdot \\vec b$.",
            "number",
            number(sp.nsimplify(key)),
            {"answer_format": "Viết giá trị chính xác, ví dụ 6 hoặc 3√2."},
        )
    a = sp.Matrix([rng.randint(-6, 6), rng.randint(-6, 6)])
    b = sp.Matrix([rng.randint(-6, 6), rng.randint(-6, 6)])
    vec = f"$\\vec a = ({a[0]}; {a[1]})$, $\\vec b = ({b[0]}; {b[1]})$"
    if d == 1:
        return Draft(f"Cho {vec}. Tính $\\vec a \\cdot \\vec b$.", "number", number(a.dot(b)))
    return Draft(
        f"Cho {vec}. Tính $(\\vec a + \\vec b) \\cdot (\\vec a - \\vec b)$.",
        "number",
        number((a + b).dot(a - b)),
    )


@gen("m10.counting")
def _(rng, d):
    if d == 1:
        n = rng.randint(3, 7)
        return Draft(
            f"Có bao nhiêu cách xếp ${n}$ bạn học sinh ngồi vào một hàng ghế có ${n}$ chỗ?",
            "number",
            number(sp.factorial(n)),
        )
    if d == 2:
        n, k = rng.randint(5, 12), rng.randint(2, 3)
        if rng.random() < 0.5:
            roles = "lớp trưởng, lớp phó" if k == 2 else "lớp trưởng, lớp phó và thủ quỹ"
            return Draft(
                f"Lớp có ${n}$ bạn. Có bao nhiêu cách chọn ra {roles} (mỗi bạn giữ nhiều nhất một chức vụ)?",
                "number",
                number(sp.ff(n, k)),
            )
        return Draft(
            f"Có bao nhiêu cách chọn ${k}$ bạn từ ${n}$ bạn để đi trực nhật?",
            "number",
            number(sp.binomial(n, k)),
        )
    boys, girls, kb, kg = rng.randint(4, 9), rng.randint(4, 9), rng.randint(1, 3), rng.randint(1, 3)
    return Draft(
        f"Một nhóm có ${boys}$ bạn nam và ${girls}$ bạn nữ. Có "
        f"bao nhiêu cách chọn ${kb}$ bạn nam và ${kg}$ bạn nữ?",
        "number",
        number(sp.binomial(boys, kb) * sp.binomial(girls, kg)),
    )


@gen("m10.binomial")
def _(rng, d):
    if d == 1:
        n = rng.randint(4, 7)
        base, k = x + 1, rng.randint(1, n - 1)
    elif d == 2:
        n = rng.randint(4, 6)
        base, k = rng.choice([2 * x - 1, x + 2, 3 * x + 1, x - 3]), rng.randint(1, n - 1)
    else:
        n = rng.choice([4, 6, 8])
        c = rng.choice([1, 2, -1, -2])
        base, k = x + c / x, 0
    key = sp.expand(base**n).coeff(x, k)
    if key == 0:
        raise Reject
    what = "số hạng không chứa $x$" if k == 0 else f"hệ số của $x^{{{k}}}$" if k > 1 else "hệ số của $x$"
    return Draft(f"Tìm {what} trong khai triển $\\left({T(base)}\\right)^{{{n}}}$.", "number", number(key))


PROB_FORMAT = "Viết dạng phân số, ví dụ 1/6."


@gen("m10.probability")
def _(rng, d):
    if d == 1:
        events = {
            "số chấm là số chẵn": lambda v: v % 2 == 0,
            "số chấm là số nguyên tố": lambda v: sp.isprime(v),
            "số chấm chia hết cho 3": lambda v: v % 3 == 0,
        }
        k = rng.randint(2, 5)
        events[f"số chấm lớn hơn {k}"] = lambda v, k=k: v > k
        name, test = rng.choice(list(events.items()))
        key = sp.Rational(sum(1 for v in range(1, 7) if test(v)), 6)
        return Draft(
            f"Gieo một con xúc xắc cân đối. Tính xác suất để {name}.",
            "number",
            number(key),
            {"answer_format": PROB_FORMAT},
        )
    if d == 2:
        s = rng.randint(3, 11)
        at_least = rng.random() < 0.4
        hits = sum(1 for a, b in product(range(1, 7), repeat=2) if (a + b >= s if at_least else a + b == s))
        what = f"không nhỏ hơn {s}" if at_least else f"bằng {s}"
        return Draft(
            f"Gieo hai con xúc xắc cân đối. Tính xác suất để tổng số chấm {what}.",
            "number",
            number(sp.Rational(hits, 36)),
            {"answer_format": PROB_FORMAT},
        )
    red, blue = rng.randint(2, 7), rng.randint(2, 7)
    total = sp.binomial(red + blue, 2)
    asks = [
        ("cả hai quả đều màu đỏ", sp.binomial(red, 2) / total),
        ("có đúng một quả màu đỏ", sp.Integer(red * blue) / total),
        ("có ít nhất một quả màu đỏ", 1 - sp.binomial(blue, 2) / total),
    ]
    what, key = rng.choice(asks)
    return Draft(
        f"Một hộp có ${red}$ quả bóng đỏ và ${blue}$ quả bóng "
        f"xanh. Lấy ngẫu nhiên $2$ quả. Tính xác suất để {what}.",
        "number",
        number(key),
        {"answer_format": PROB_FORMAT},
    )


# ---------------------------------------------------------------- Lớp 11

TRIG = {"sin": sp.sin, "cos": sp.cos, "tan": sp.tan}


@gen("m11.trig_values")
def _(rng, d):
    if d == 1:
        deg = rng.choice([0, 30, 45, 60, 90])
        f = rng.choice(list(TRIG))
        if f == "tan" and deg == 90:
            raise Reject
        key = TRIG[f](sp.pi * deg / 180)
        tex = f"\\{f} {deg}^\\circ"
    else:
        num, den = rng.choice(
            [(1, 6), (1, 4), (1, 3), (2, 3), (3, 4), (5, 6), (1, 1), (7, 6), (5, 4), (4, 3), (5, 3)]
        )
        angle = sp.pi * num / den
        f = rng.choice(list(TRIG))
        if f == "tan" and sp.cos(angle) == 0:
            raise Reject
        key = TRIG[f](angle)
        tex = f"\\{f} {T(angle)}"
        if d == 3:
            g = rng.choice(["sin", "cos"])
            num2, den2 = rng.choice([(1, 6), (1, 3), (1, 4), (2, 3)])
            key = 2 * key + TRIG[g](sp.pi * num2 / den2)
            tex = f"2{tex} + \\{g} {T(sp.pi * num2 / den2)}"
    return Draft(
        f"Tính: ${tex}$",
        "number",
        number(sp.nsimplify(key)),
        {"answer_format": "Viết giá trị chính xác, ví dụ 1/2 hoặc √3/2."},
    )


@gen("m11.arithmetic_seq")
def _(rng, d):
    u1, dd = rng.randint(-10, 10), nz(rng, -6, 6)
    n = sp.Symbol("n")
    un = u1 + (n - 1) * dd
    if d == 1:
        k = rng.randint(5, 20)
        return Draft(
            f"Cấp số cộng $(u_n)$ có $u_1 = {u1}$ và công sai $d = {dd}$. Tính $u_{{{k}}}$.",
            "number",
            number(un.subs(n, k)),
        )
    if d == 2:
        k = rng.randint(5, 20)
        key = sp.summation(un, (n, 1, k))
        return Draft(
            f"Cấp số cộng $(u_n)$ có $u_1 = {u1}$ và công sai $d = {dd}$. Tính tổng ${k}$ số hạng đầu tiên.",
            "number",
            number(key),
        )
    i, j, k = sorted(rng.sample(range(2, 15), 3))
    a, b = sp.symbols("a b")
    sol = sp.solve([sp.Eq(a + (i - 1) * b, un.subs(n, i)), sp.Eq(a + (j - 1) * b, un.subs(n, j))], [a, b])
    key = sol[a] + (k - 1) * sol[b]
    return Draft(
        f"Cấp số cộng $(u_n)$ có $u_{{{i}}} = {un.subs(n, i)}$ "
        f"và $u_{{{j}}} = {un.subs(n, j)}$. Tính $u_{{{k}}}$.",
        "number",
        number(key),
    )


@gen("m11.geometric_seq")
def _(rng, d):
    u1, q = nz(rng, -5, 5), rng.choice([-3, -2, 2, 3] + ([sp.Rational(1, 2)] if d > 1 else []))
    n = sp.Symbol("n")
    un = u1 * q ** (n - 1)
    if d == 1:
        k = rng.randint(3, 7)
        return Draft(
            f"Cấp số nhân $(u_n)$ có $u_1 = {u1}$ và công bội $q = {T(q)}$. Tính $u_{{{k}}}$.",
            "number",
            number(un.subs(n, k)),
        )
    if d == 2:
        k = rng.randint(3, 7)
        key = sp.summation(un, (n, 1, k))
        return Draft(
            f"Cấp số nhân $(u_n)$ có $u_1 = {u1}$ và công bội "
            f"$q = {T(q)}$. Tính tổng ${k}$ số hạng đầu tiên.",
            "number",
            number(sp.nsimplify(key)),
        )
    if not isinstance(q, int):
        raise Reject
    qq = sp.Symbol("q")
    roots = [r for r in sp.solve(sp.Eq(u1 * qq**3, un.subs(n, 4)), qq) if r.is_real]
    if len(roots) != 1:
        raise Reject
    k = rng.randint(5, 7)
    key = u1 * roots[0] ** (k - 1)
    return Draft(
        f"Cấp số nhân $(u_n)$ có $u_1 = {u1}$ và $u_4 = {un.subs(n, 4)}$. Tính $u_{{{k}}}$.",
        "number",
        number(key),
    )


@gen("m11.exp_log")
def _(rng, d):
    if d == 1:
        a, k = rng.choice([2, 3, 5]), rng.randint(2, 5)
        key = sp.simplify(sp.expand_log(sp.log(a**k) / sp.log(a), force=True))
        return Draft(f"Tính: $\\log_{{{a}}} {a**k}$", "number", number(key))
    if d == 2:
        a = rng.choice([2, 3, 6, 10])
        m = rng.randint(2, 3)
        b = rng.choice([v for v in range(2, a**m) if (a**m) % v == 0 and v != 1])
        c = a**m // b
        key = sp.simplify(sp.expand_log((sp.log(b) + sp.log(c)) / sp.log(a), force=True))
        if not key.is_Integer:
            raise Reject
        return Draft(f"Tính: $\\log_{{{a}}} {b} + \\log_{{{a}}} {c}$", "number", number(key))
    if rng.random() < 0.5:
        k, m = rng.randint(1, 5), rng.randint(-3, 5)
        eq = sp.Eq(sp.log(x + m, 2), k)
        tex = f"\\log_2\\left({T(x + m)}\\right) = {k}"
    else:
        a, k, m = rng.choice([2, 3]), rng.randint(1, 4), rng.randint(-2, 2)
        eq = sp.Eq(a ** (x + m), a**k)
        tex = f"{a}^{{{T(x + m)}}} = {a**k}"
    sols = [s for s in sp.solve(eq, x) if s.is_real]
    if len(sols) != 1:
        raise Reject
    return Draft(
        f"Giải phương trình: ${tex}$",
        "number",
        number(sols[0]),
        {"answer_format": "Viết giá trị của x, ví dụ x = 7."},
    )


@gen("m11.limits")
def _(rng, d):
    a = nz(rng, -5, 5)
    if d == 1:
        f = rng.randint(1, 3) * x**2 + rng.randint(-5, 5) * x + rng.randint(-5, 5)
        point, ptex = a, str(a)
    elif d == 2:
        s = nz(rng, -6, 6)
        if s == a:
            raise Reject
        f = sp.expand((x - a) * (x - s)) / (x - a)
        point, ptex = a, str(a)
    else:
        c1, c2 = nz(rng, -5, 5), nz(rng, 1, 5)
        f = (c1 * x**2 + rng.randint(-5, 5) * x + rng.randint(-5, 5)) / (c2 * x**2 + rng.randint(1, 5))
        point, ptex = sp.oo, "+\\infty"
    key = sp.limit(f, x, point)
    if not key.is_finite:
        raise Reject
    num, den = sp.fraction(f)
    ftex = f"\\left({T(f)}\\right)" if den == 1 else f"\\dfrac{{{T(num)}}}{{{T(den)}}}"
    return Draft(f"Tính: $\\displaystyle\\lim_{{x \\to {ptex}}} {ftex}$", "number", number(key))


@gen("m11.derivative")
def _(rng, d):
    if d == 1:
        f = _poly(rng, 3)
        return Draft(
            f"Tính đạo hàm của hàm số $y = {T(f)}$.",
            "expression",
            _expr_answer(sp.expand(sp.diff(f, x)), "any"),
            {"answer_format": "Viết biểu thức của y', ví dụ 6x^2 - 2x + 5."},
        )
    A, B = nz(rng, -4, 4) * x + rng.randint(-5, 5), x**2 + rng.randint(-5, 5)
    if d == 2:
        f = sp.Mul(A, B, evaluate=False)
        return Draft(
            f"Tính đạo hàm của hàm số $y = \\left({T(A)}\\right)\\left({T(B)}\\right)$.",
            "expression",
            _expr_answer(sp.expand(sp.diff(f, x)), "any"),
            {"answer_format": "Viết biểu thức của y', ví dụ 6x^2 - 2x + 5."},
        )
    c = nz(rng, -4, 4)
    point = rng.randint(-3, 3)
    if point == c:
        raise Reject
    f = B / (x - c)
    key = sp.diff(f, x).subs(x, point)
    return Draft(
        f"Cho $f(x) = \\dfrac{{{T(B)}}}{{{T(x - c)}}}$. Tính $f'({point})$.",
        "number",
        number(sp.nsimplify(key)),
    )


# ---------------------------------------------------------------- Lớp 12


@gen("m12.extrema")
def _(rng, d):
    if d == 1:
        a, h = rng.choice([1, 2, -1]), rng.randint(-5, 5)
        f = sp.expand(a * (x - h) ** 2 + rng.randint(-6, 6))
        crit = sp.solve(sp.diff(f, x), x)
        kind = "cực tiểu" if sp.diff(f, x, 2) > 0 else "cực đại"
        return Draft(f"Hàm số $y = {T(f)}$ đạt {kind} tại $x$ bằng bao nhiêu?", "number", number(crit[0]))
    p0 = rng.randint(-4, 3)
    q0 = p0 + 2 * rng.randint(1, 3)  # p + q even → integer coefficients
    a = rng.choice([1, -1])
    f = sp.integrate(3 * a * (x - p0) * (x - q0), x) + rng.randint(-5, 5)
    crit = sp.solve(sp.diff(f, x), x)
    f2 = sp.diff(f, x, 2)
    maxima = [c for c in crit if f2.subs(x, c) < 0]
    minima = [c for c in crit if f2.subs(x, c) > 0]
    if len(maxima) != 1 or len(minima) != 1:
        raise Reject
    if d == 2:
        return Draft(f"Tìm giá trị cực đại của hàm số $y = {T(f)}$.", "number", number(f.subs(x, maxima[0])))
    return Draft(
        f"Gọi $x_1$ là điểm cực đại, $x_2$ là điểm cực tiểu của hàm số $y = {T(f)}$. Tính $f(x_1) - f(x_2)$.",
        "number",
        number(f.subs(x, maxima[0]) - f.subs(x, minima[0])),
    )


@gen("m12.antiderivative")
def _(rng, d):
    f = _poly(rng, rng.randint(1, 3))
    domain = ""
    if d == 2:
        k = nz(rng, -4, 4)
        f = f + k * rng.choice([sp.exp(x), sp.cos(x), sp.sin(x)])
    elif d == 3:
        k = nz(rng, 1, 5)
        f = f + k / x
        domain = " trên khoảng $(0; +\\infty)$"
    F = sp.integrate(f, x)
    answer = {
        "value": str(F),
        "variable": "x",
        "form": "antiderivative",
        "integrand": str(f),
        "display": str(F),
        "tex": f"{T(F)} + C",
    }
    return Draft(
        f"Tìm một nguyên hàm $F(x)$ của hàm số $f(x) = {T(f)}${domain}.",
        "expression",
        answer,
        {"answer_format": "Viết F(x), ví dụ x^3 - 2x + C (có thể bỏ C)."},
    )


@gen("m12.integral")
def _(rng, d):
    f = _poly(rng, 1 if d == 1 else 2 if d == 2 else 3)
    a = 0 if d == 1 else rng.randint(-2, 1)
    b = a + rng.randint(1, 3)
    if d == 3 and rng.random() < 0.5:
        f = f + rng.choice([1, 2]) * sp.exp(x)
    key = sp.integrate(f, (x, a, b))
    return Draft(
        f"Tính tích phân: $\\displaystyle\\int_{{{a}}}^{{{b}}} \\left({T(f)}\\right) dx$",
        "number",
        number(sp.nsimplify(key)),
        {"answer_format": "Viết giá trị chính xác, ví dụ 14/3 hoặc e^2 - 1."},
    )


@gen("m12.distance_3d")
def _(rng, d):
    A = [rng.randint(-5, 5) for _ in range(3)]
    if d == 1:
        dx, dy, dz = rng.choice([(1, 2, 2), (2, 3, 6), (1, 4, 8), (2, 6, 9), (4, 4, 7), (2, 1, 2)])
        signs = [rng.choice([-1, 1]) for _ in range(3)]
        B = [A[0] + signs[0] * dx, A[1] + signs[1] * dy, A[2] + signs[2] * dz]
    else:
        top = 5 if d == 2 else 9
        B = [rng.randint(-top, top) for _ in range(3)]
    key = sp.sqrt(sum((sp.Integer(b) - a) ** 2 for a, b in zip(A, B, strict=True)))
    if key == 0:
        raise Reject
    return Draft(
        f"Trong không gian $Oxyz$, cho $A({A[0]}; {A[1]}; {A[2]})$ "
        f"và $B({B[0]}; {B[1]}; {B[2]})$. Tính độ dài $AB$.",
        "number",
        number(key),
        {"answer_format": "Viết giá trị chính xác, ví dụ 7 hoặc √29."},
    )


# Other subjects register into the same GENERATORS table (imported last: they use gen() and Draft).
from app.learning import gen_chemistry, gen_english, gen_literature, gen_physics, gen_primary  # noqa: E402, F401
