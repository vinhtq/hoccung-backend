"""More primary maths generators (lớp 1–5), so every lesson of the three textbook series has
practice (curriculum/books/math/*.yaml map lessons to these skills).

Same contract as app.learning.generators: seeded, the key computed from the question's own
numbers, every key graded by the real grader before the question is shown. Each skill mixes
several question types (dạng) so a learner meets the topic from different sides.
"""

import random

import sympy as sp

from app.learning.generators import Draft, Reject, ask_number, calc, clock_figure, figure, gen, number
from app.sci.shapes import count_shapes

R = sp.Rational

DAYS = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ nhật"]
MONTH_DAYS = {1: 31, 2: 28, 3: 31, 4: 30, 5: 31, 6: 30, 7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}
THINGS = [
    ("🍎", "quả táo"),
    ("⭐", "ngôi sao"),
    ("🐟", "con cá"),
    ("🌸", "bông hoa"),
    ("🚗", "ô tô"),
    ("🎈", "quả bóng bay"),
]
NAMES = ["An", "Bình", "Mai", "Lan", "Minh", "Hà", "Nam", "Hoa", "Tú", "Linh"]


def choice(prompt: str, choices: list[str], index: int, data: dict | None = None) -> Draft:
    return Draft(
        prompt,
        "choice",
        {"index": index, "display": str(index), "tex": choices[index]},
        {"choices": choices} | (data or {}),
    )


def shuffled_choice(rng: random.Random, prompt: str, right: str, wrong: list[str]) -> Draft:
    options = [right, *wrong]
    rng.shuffle(options)
    return choice(prompt, options, options.index(right))


def compare_sign(a, b) -> Draft:
    signs = ["<", ">", "="]
    index = 0 if a < b else 1 if a > b else 2
    return choice(f"Chọn dấu thích hợp: ${a} \\;\\square\\; {b}$", signs, index)


UNITS = ["", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"]


def words(n: int) -> str:
    """0–999 in Vietnamese words, as primary textbooks write them (hai mươi mốt, mười lăm)."""
    if n == 0:
        return "không"
    out = []
    h, t, u = n // 100, n // 10 % 10, n % 10
    if h:
        out.append(f"{UNITS[h]} trăm")
        if t == 0 and u:
            out.append("linh")
    if t == 1:
        out.append("mười")
    elif t > 1:
        out.append(f"{UNITS[t]} mươi")
    if u:
        if u == 5 and (t or h) and not (h and t == 0):
            out.append("lăm")
        elif u == 1 and t > 1:
            out.append("mốt")
        else:
            out.append(UNITS[u])
    return " ".join(out)


def row(icon: str, k: int) -> str:
    return " ".join([icon] * k)


# ---------------------------------------------------------------- Lớp 1


@gen("m1.numbers_10")
def _(rng, d):
    r = rng.random()
    if r < 0.35:
        icon, name = rng.choice(THINGS)
        k = rng.randint(1, 10 if d > 1 else 6)
        return ask_number(f"{row(icon, k)}\n\nCó bao nhiêu {name}?", k)
    if r < 0.6:
        n = rng.randint(1, 9)
        if rng.random() < 0.5:
            return ask_number(f"Số liền sau của số {n} là số nào?", n + 1)
        return ask_number(f"Số liền trước của số {n} là số nào?", n - 1)
    if r < 0.8:
        start = rng.randint(0, 6)
        seq = list(range(start, start + 5))
        gap = rng.randrange(1, 5)
        shown = ", ".join("□" if i == gap else str(v) for i, v in enumerate(seq))
        return ask_number(f"Điền số còn thiếu vào dãy số: {shown}", seq[gap])
    nums = rng.sample(range(0, 11), 4)
    if rng.random() < 0.5:
        return ask_number(f"Trong các số {', '.join(map(str, nums))}, số nào lớn nhất?", max(nums))
    return ask_number(f"Trong các số {', '.join(map(str, nums))}, số nào bé nhất?", min(nums))


@gen("m1.compare_10")
def _(rng, d):
    r = rng.random()
    if r < 0.4:
        a, b = rng.randint(0, 10), rng.randint(0, 10)
        return compare_sign(a, b)
    if r < 0.75:
        icon, name = rng.choice(THINGS)
        a, b = rng.randint(1, 8), rng.randint(1, 8)
        return choice(
            f"Hàng trên: {row(icon, a)}\n\nHàng dưới: {row(icon, b)}\n\nSố {name} ở hàng trên so với hàng dưới thế nào?",
            ["Nhiều hơn", "Ít hơn", "Bằng nhau"],
            0 if a > b else 1 if a < b else 2,
        )
    nums = rng.sample(range(0, 11), 3)
    order = sorted(nums)
    gap = rng.randrange(3)
    return ask_number(
        f"Xếp các số {', '.join(map(str, nums))} theo thứ tự từ bé đến lớn. Số đứng ở vị trí thứ {gap + 1} là số nào?",
        order[gap],
    )


@gen("m1.split_10")
def _(rng, d):
    total = rng.randint(2 if d == 1 else 4, 6 if d == 1 else 10)
    a = rng.randint(1, total - 1)
    r = rng.random()
    if r < 0.4:
        return ask_number(f"{total} gồm {a} và mấy?", total - a)
    if r < 0.7:
        return ask_number(f"Gộp {a} và {total - a} được mấy?", total)
    icon, name = rng.choice(THINGS)
    return ask_number(
        f"Có {total} {name}, trong đó {a} {name} ở trong hộp. Có bao nhiêu {name} ở ngoài hộp?\n\n"
        f"{row(icon, total)}",
        total - a,
    )


def _shapes_row(rng: random.Random, kinds: list[str]) -> tuple[dict, dict]:
    """Separate shapes side by side: counts by kind, and the figure."""
    points: dict = {}
    polygons = []
    counts = {"tam giác": 0, "vuông": 0, "chữ nhật": 0}
    x0 = 0.0
    for i, kind in enumerate(kinds):
        p = [f"P{i}{j}" for j in range(4)]
        if kind == "tam giác":
            pts = [(x0, 0), (x0 + 2, 0), (x0 + rng.choice([0.4, 1.0, 1.6]), 2)]
            w = 2
        elif kind == "vuông":
            pts = [(x0, 0), (x0 + 2, 0), (x0 + 2, 2), (x0, 2)]
            w = 2
        else:
            pts = [(x0, 0), (x0 + 3, 0), (x0 + 3, 1.5), (x0, 1.5)]
            w = 3
        for name, xy in zip(p, pts, strict=False):
            points[name] = xy
        polygons.append(p[: len(pts)])
        counts[kind] += 1
        x0 += w + 1
    return counts, figure(points, polygons=polygons, hide=list(points))


@gen("m1.shapes_2d")
def _(rng, d):
    r = rng.random()
    if r < 0.55:
        kinds = [rng.choice(["tam giác", "vuông", "chữ nhật"]) for _ in range(rng.randint(3, 6))]
        counts, fig = _shapes_row(rng, kinds)
        kind = rng.choice([k for k, v in counts.items() if v] or ["tam giác"])
        name = {"tam giác": "hình tam giác", "vuông": "hình vuông", "chữ nhật": "hình chữ nhật"}[kind]
        draft = ask_number(f"Trong hình bên có bao nhiêu {name}?", counts[kind])
        draft.data["figure"] = fig
        return draft
    facts = [
        ("Hình tam giác có mấy cạnh?", 3),
        ("Hình vuông có mấy cạnh?", 4),
        ("Hình chữ nhật có mấy cạnh?", 4),
        ("Hình tam giác có mấy đỉnh (góc)?", 3),
    ]
    if r < 0.8:
        q, k = rng.choice(facts)
        return ask_number(q, k)
    return shuffled_choice(
        rng,
        "Mặt đồng hồ treo tường thường có dạng hình gì?",
        "Hình tròn",
        ["Hình vuông", "Hình tam giác", "Hình chữ nhật"],
    )


@gen("m1.solids_position")
def _(rng, d):
    r = rng.random()
    if r < 0.5:
        cube = ["con xúc xắc", "khối rubik"]
        box = ["hộp bánh", "viên gạch", "hộp sữa giấy", "bao diêm"]
        if rng.random() < 0.5:
            thing, right = rng.choice(cube), "Khối lập phương"
        else:
            thing, right = rng.choice(box), "Khối hộp chữ nhật"
        options = ["Khối lập phương", "Khối hộp chữ nhật"]
        return choice(f"Đồ vật «{thing}» có dạng khối gì?", options, options.index(right))
    a, b = rng.sample(NAMES, 2)
    pairs = [("bên trái", "bên phải"), ("phía trên", "phía dưới"), ("phía trước", "phía sau")]
    one, other = rng.choice(pairs)
    if rng.random() < 0.5:
        one, other = other, one
    options = sorted({one, other})
    return choice(f"{a} ở {one} {b}. Vậy {b} ở … {a}?", options, options.index(other))


@gen("m1.numbers_100")
def _(rng, d):
    t, u = rng.randint(1, 9), rng.randint(0, 9)
    n = 10 * t + u
    r = rng.random()
    if r < 0.3:
        return ask_number(f"Số gồm {t} chục và {u} đơn vị là số nào?", n)
    if r < 0.5:
        if rng.random() < 0.5:
            return ask_number(f"Số {n} gồm mấy chục?", t)
        return ask_number(f"Số {n} gồm {t} chục và mấy đơn vị?", u)
    if r < 0.75:
        return ask_number(f"Số «{words(n)}» viết là số nào?", n)
    m = rng.randint(10, 98)
    if rng.random() < 0.5:
        return ask_number(f"Số liền sau của {m} là số nào?", m + 1)
    return ask_number(f"Số liền trước của {m + 1} là số nào?", m)


@gen("m1.length_cm")
def _(rng, d):
    a, b = rng.sample(range(3, 20), 2)
    r = rng.random()
    if r < 0.35:
        things = [("bút chì", "thước kẻ"), ("cục tẩy", "hộp bút"), ("chiếc lá", "cành cây")]
        x1, x2 = rng.choice(things)
        return choice(
            f"Cái {x1} dài {a} cm, cái {x2} dài {b} cm. Vật nào dài hơn?",
            [f"Cái {x1}", f"Cái {x2}"],
            0 if a > b else 1,
        )
    if r < 0.7:
        big, small = max(a, b), min(a, b)
        draft = ask_number(
            f"Đoạn thẳng AB dài {big} cm, đoạn thẳng CD dài {small} cm. AB dài hơn CD bao nhiêu xăng-ti-mét?",
            big - small,
        )
        draft.data["figure"] = figure(
            {"A": (0, 1.5), "B": (big / 2, 1.5), "C": (0, 0), "D": (small / 2, 0)},
            segments=[["A", "B"], ["C", "D"]],
            seg_labels=[["A", "B", f"{big} cm"], ["C", "D", f"{small} cm"]],
        )
        return draft
    if a + b > 20:
        raise Reject
    return ask_number(
        f"Nối hai đoạn thẳng dài {a} cm và {b} cm thành một đoạn thẳng. Đoạn thẳng mới dài bao nhiêu xăng-ti-mét?",
        a + b,
    )


@gen("m1.clock_days")
def _(rng, d):
    r = rng.random()
    if r < 0.4:
        h = rng.randint(1, 12)
        draft = ask_number("Đồng hồ trong hình chỉ mấy giờ?", h)
        draft.data["figure"] = clock_figure(h, 0)
        return draft
    if r < 0.8:
        i = rng.randrange(7)
        step, word = rng.choice([(1, "Ngày mai"), (-1, "Hôm qua")])
        return shuffled_choice(
            rng,
            f"Hôm nay là {DAYS[i]}. {word} là thứ mấy?",
            DAYS[(i + step) % 7],
            [DAYS[(i - step) % 7], DAYS[(i + 2 * step) % 7], DAYS[i]],
        )
    return ask_number("Một tuần lễ có mấy ngày?", 7)


# ---------------------------------------------------------------- Lớp 2


@gen("m2.review_100")
def _(rng, d):
    r = rng.random()
    if r < 0.3:
        step = rng.choice([1, 10] if d > 1 else [1])
        start = rng.randint(0, 100 - 5 * step)
        seq = [start + i * step for i in range(5)]
        gap = rng.randrange(1, 5)
        shown = ", ".join("□" if i == gap else str(v) for i, v in enumerate(seq))
        return ask_number(f"Trên tia số, các số cách đều nhau. Điền số còn thiếu: {shown}", seq[gap])
    if r < 0.55:
        n = rng.randint(11, 98)
        if rng.random() < 0.5:
            return ask_number(f"Số liền trước của {n} là số nào?", n - 1)
        return ask_number(f"Số liền sau của {n} là số nào?", n + 1)
    if r < 0.8:
        nums = rng.sample(range(10, 100), 4)
        big = rng.random() < 0.5
        return ask_number(
            f"Trong các số {', '.join(map(str, nums))}, số nào {'lớn' if big else 'bé'} nhất?",
            max(nums) if big else min(nums),
        )
    a = rng.randint(10, 99)
    b = (a // 10) * 10 + rng.randint(0, 9)
    return compare_sign(a, b)


@gen("m2.terms_add_sub")
def _(rng, d):
    r = rng.random()
    if r < 0.3:
        a, b = rng.randint(10, 60), rng.randint(10, 39)
        if rng.random() < 0.5:
            what = rng.choice([("số hạng", a), ("tổng", a + b)])
            q = f"Trong phép cộng ${a} + {b} = {a + b}$, số ${what[1]}$ được gọi là gì?"
            right = what[0]
        else:
            what = rng.choice([("số bị trừ", a + b), ("số trừ", b), ("hiệu", a)])
            q = f"Trong phép trừ ${a + b} - {b} = {a}$, số ${what[1]}$ được gọi là gì?"
            right = what[0]
        options = ["số hạng", "tổng", "số bị trừ", "số trừ", "hiệu"]
        return choice(q, options, options.index(right))
    if r < 0.55:
        a, b = rng.randint(10, 50), rng.randint(10, 49)
        if rng.random() < 0.5:
            return ask_number(f"Tổng của {a} và {b} là bao nhiêu?", a + b)
        return ask_number(f"Hiệu của {a + b} và {b} là bao nhiêu?", a)
    a, b = rng.sample(NAMES, 2)
    x1, x2 = sorted(rng.sample(range(5, 40), 2))
    if x2 - x1 < 2:
        raise Reject
    things = rng.choice(["nhãn vở", "viên bi", "cái kẹo", "quyển truyện"])
    if rng.random() < 0.5:
        return ask_number(
            f"{a} có {x2} {things}, {b} có {x1} {things}. {a} có nhiều hơn {b} bao nhiêu {things}?", x2 - x1
        )
    return ask_number(f"Hai số {x2} và {x1} hơn kém nhau bao nhiêu đơn vị?", x2 - x1)


def _split_triangle(rng: random.Random, cuts: int) -> dict:
    """Triangle ABC with `cuts` lines from A to points on BC."""
    pts = {"A": (2.5, 3.5), "B": (0, 0), "C": (5, 0)}
    names = "DEFG"
    xs = sorted(rng.sample([1, 1.5, 2, 2.5, 3, 3.5, 4], cuts))
    for name, xv in zip(names, xs, strict=False):
        pts[name] = (xv, 0)
    return {
        "points": pts,
        "polygons": [["A", "B", "C"]],
        "segments": [["A", n] for n in names[:cuts]],
    }


def _split_rectangle(rng: random.Random, cuts: int) -> dict:
    """Rectangle ABCD with `cuts` vertical lines."""
    pts = {"A": (0, 0), "B": (6, 0), "C": (6, 3), "D": (0, 3)}
    bottom, top = "EFG", "HIK"
    xs = sorted(rng.sample([1, 2, 3, 4, 5], cuts))
    for i, xv in enumerate(xs):
        pts[bottom[i]] = (xv, 0)
        pts[top[i]] = (xv, 3)
    return {
        "points": pts,
        "polygons": [["A", "B", "C", "D"]],
        "segments": [[bottom[i], top[i]] for i in range(cuts)],
    }


def _square_diagonal(rng: random.Random, both: bool) -> dict:
    pts = {"A": (0, 0), "B": (4, 0), "C": (4, 4), "D": (0, 4)}
    segs = [["A", "C"]]
    if both:
        pts["O"] = (2, 2)
        segs.append(["B", "D"])
    return {"points": pts, "polygons": [["A", "B", "C", "D"]], "segments": segs}


@gen("m2.count_shapes")
def _(rng, d):
    """Đếm hình (tam giác, tứ giác): the key comes from app.sci.shapes, never from eyeballing."""
    kind = rng.random()
    if kind < 0.4:
        fig = _split_triangle(rng, 1 if d == 1 else rng.randint(1, 3))
        what = "tam giác"
    elif kind < 0.75:
        fig = _split_rectangle(rng, 1 if d == 1 else rng.randint(1, 3))
        what = "tứ giác"
    else:
        fig = _square_diagonal(rng, both=d > 1 and rng.random() < 0.5)
        what = "tam giác"
    counts = count_shapes(fig)
    key = len(counts["triangles"] if what == "tam giác" else counts["quadrilaterals"])
    draft = ask_number(f"Hình bên có bao nhiêu hình {what}?", key)
    names = counts["triangles"] if what == "tam giác" else counts["quadrilaterals"]
    draft.answer["explain"] = f"Có {key} hình {what}: " + ", ".join(names) + "."
    draft.data["figure"] = figure(
        {k: tuple(v) for k, v in fig["points"].items()}, polygons=fig["polygons"], segments=fig["segments"]
    )
    return draft


@gen("m2.calendar")
def _(rng, d):
    r = rng.random()
    if r < 0.3:
        m = rng.choice([1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])
        return ask_number(f"Tháng {m} có bao nhiêu ngày?", MONTH_DAYS[m])
    if r < 0.65:
        day = rng.randint(1, 20)
        i = rng.randrange(7)
        later = rng.choice([7, 14]) if d == 1 else rng.randint(1, 10)
        if day + later > 30:
            raise Reject
        return shuffled_choice(
            rng,
            f"Ngày {day} là {DAYS[i]}. Ngày {day + later} cùng tháng đó là thứ mấy?",
            DAYS[(i + later) % 7],
            [DAYS[(i + later + 1) % 7], DAYS[(i + later - 1) % 7], DAYS[(i + later + 3) % 7]],
        )
    day = rng.randint(1, 20)
    weeks = rng.randint(1, 1 if d == 1 else 2)
    return ask_number(
        f"Hôm nay là ngày {day}. Sau đúng {weeks} tuần lễ nữa là ngày bao nhiêu (cùng tháng)?",
        day + 7 * weeks,
    )


@gen("m2.mul_div_terms")
def _(rng, d):
    t, k = rng.choice([2, 5]), rng.randint(2, 10)
    r = rng.random()
    if r < 0.3:
        if rng.random() < 0.5:
            what = rng.choice([("thừa số", t), ("tích", t * k)])
            q = f"Trong phép nhân ${t} \\times {k} = {t * k}$, số ${what[1]}$ được gọi là gì?"
        else:
            what = rng.choice([("số bị chia", t * k), ("thương", k)])
            q = f"Trong phép chia ${t * k} : {t} = {k}$, số ${what[1]}$ được gọi là gì?"
        options = ["thừa số", "tích", "số bị chia", "số chia", "thương"]
        return choice(q, options, options.index(what[0]))
    if r < 0.5:
        terms = " + ".join([str(t)] * k)
        return ask_number(f"Viết tổng thành phép nhân: ${terms} = {t} \\times \\square$", k)
    icon, name = rng.choice([("🍊", "quả cam"), ("🖍️", "cây bút màu"), ("🍬", "cái kẹo")])
    if r < 0.75:
        return ask_number(f"Mỗi đĩa có {t} {name}. Hỏi {k} đĩa như thế có tất cả bao nhiêu {name}?", t * k)
    return ask_number(f"Có {t * k} {name} chia đều cho {t} bạn. Mỗi bạn được mấy {name}?", k)


@gen("m2.solids")
def _(rng, d):
    things = [
        ("quả bóng", "Khối cầu"),
        ("viên bi", "Khối cầu"),
        ("lon nước ngọt", "Khối trụ"),
        ("hộp sữa bò hình ống", "Khối trụ"),
        ("con xúc xắc", "Khối lập phương"),
        ("hộp bánh", "Khối hộp chữ nhật"),
    ]
    thing, right = rng.choice(things)
    options = ["Khối trụ", "Khối cầu", "Khối lập phương", "Khối hộp chữ nhật"]
    return choice(f"Đồ vật «{thing}» có dạng khối gì?", options, options.index(right))


@gen("m2.place_value_1000")
def _(rng, d):
    h, t, u = rng.randint(1, 9), rng.randint(0, 9), rng.randint(0, 9)
    n = 100 * h + 10 * t + u
    r = rng.random()
    if r < 0.35:
        gap = rng.choice(["h", "t", "u"])
        parts = {"h": 100 * h, "t": 10 * t, "u": u}
        if parts[gap] == 0:
            raise Reject
        shown = " + ".join("\\square" if k == gap else str(v) for k, v in parts.items() if v or k == gap)
        return ask_number(f"Điền số thích hợp: ${n} = {shown}$", parts[gap])
    if r < 0.6:
        return ask_number(f"Số «{words(n)}» viết là số nào?", n)
    if r < 0.8:
        m = rng.randint(1, 8) * 100
        if rng.random() < 0.5:
            return ask_number(f"Số tròn trăm liền sau số {m} là số nào?", m + 100)
        k = rng.randint(11, 98) * 10
        return ask_number(f"Số tròn chục liền sau số {k} là số nào?", k + 10)
    a = rng.randint(100, 999)
    b = (a // 100) * 100 + rng.randint(0, 99)
    return compare_sign(a, b)


@gen("m2.data_chance")
def _(rng, d):
    r = rng.random()
    if r < 0.5:
        red, blue = rng.randint(0, 5), rng.randint(0, 5)
        if red + blue == 0:
            raise Reject
        color = rng.choice(["đỏ", "xanh", "vàng"])
        have = {"đỏ": red, "xanh": blue, "vàng": 0}[color]
        total = red + blue
        right = "Chắc chắn" if have == total else "Không thể" if have == 0 else "Có thể"
        return choice(
            f"Trong hộp có {red} viên bi đỏ và {blue} viên bi xanh. Lấy ra 1 viên bi. "
            f"Viên bi lấy ra … là bi {color}.",
            ["Chắc chắn", "Có thể", "Không thể"],
            ["Chắc chắn", "Có thể", "Không thể"].index(right),
        )
    icon = rng.choice(["🍎", "⭐", "🌸"])
    classes = ["2A", "2B", "2C"]
    counts = [rng.randint(1, 7) for _ in classes]
    chart = "\n\n".join(f"Lớp {c}: {row(icon, k)}" for c, k in zip(classes, counts, strict=True))
    i, j = rng.sample(range(3), 2)
    if counts[i] == counts[j]:
        raise Reject
    if rng.random() < 0.5:
        return ask_number(
            f"Biểu đồ tranh (mỗi {icon} là 1 bông hoa điểm tốt):\n\n{chart}\n\nLớp {classes[i]} có bao nhiêu bông hoa?",
            counts[i],
        )
    big, small = (i, j) if counts[i] > counts[j] else (j, i)
    return ask_number(
        f"Biểu đồ tranh (mỗi {icon} là 1 bông hoa điểm tốt):\n\n{chart}\n\n"
        f"Lớp {classes[big]} nhiều hơn lớp {classes[small]} bao nhiêu bông hoa?",
        counts[big] - counts[small],
    )


def ask(prompt: str, key, *, decimal: bool = False) -> Draft:
    """One number as the answer: whole, fraction (3/4) or decimal (2,5)."""
    return Draft(prompt, "number", number(sp.Rational(key), decimal=decimal))


def vn_int(n: int) -> str:
    """12 345 the Vietnamese way (a thin space between thousands), inside $…$."""
    return f"{n:,}".replace(",", "\\,") if n >= 10_000 else str(n)


ROMAN = [(10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]


def roman(n: int) -> str:
    out = ""
    for v, s in ROMAN:
        while n >= v:
            out += s
            n -= v
    return out


def round_to(n: int, step: int) -> int:
    """School rounding: 5 and up rounds up."""
    return (n + step // 2) // step * step


# ---------------------------------------------------------------- Lớp 3


@gen("m3.find_component")
def _(rng, d):
    r = rng.random()
    if r < 0.5 or d == 1:
        a, b = rng.randint(100, 500), rng.randint(100, 499)
        form = rng.randrange(3)
        if form == 0:
            return ask(f"Tìm $x$, biết: $x + {a} = {a + b}$", b)
        if form == 1:
            return ask(f"Tìm $x$, biết: $x - {a} = {b}$", a + b)
        return ask(f"Tìm $x$, biết: ${a + b} - x = {b}$", a)
    t, k = rng.randint(2, 9), rng.randint(2, 10)
    form = rng.randrange(3)
    if form == 0:
        return ask(f"Tìm $x$, biết: $x \\times {t} = {t * k}$", k)
    if form == 1:
        return ask(f"Tìm $x$, biết: $x : {t} = {k}$", t * k)
    return ask(f"Tìm $x$, biết: ${t * k} : x = {t}$", k)


@gen("m3.fraction_of")
def _(rng, d):
    n = rng.randint(2, 9)
    k = rng.randint(2, 9)
    r = rng.random()
    if r < 0.5:
        return ask(f"Tìm $\\frac{{1}}{{{n}}}$ của ${n * k}$.", k)
    things = rng.choice(["quả cam", "quyển vở", "viên bi", "cái kẹo"])
    if r < 0.8:
        return ask(
            f"Mẹ có {n * k} {things}, mẹ cho em $\\frac{{1}}{{{n}}}$ số {things} đó. Em được mấy {things}?", k
        )
    return ask(f"$\\frac{{1}}{{{n}}}$ của một số là ${k}$. Số đó là bao nhiêu?", n * k)


@gen("m3.geometry_basic")
def _(rng, d):
    r = rng.random()
    if r < 0.3:
        half = rng.randint(2, 15)
        draft = ask(
            f"M là trung điểm của đoạn thẳng AB. Biết AB = {2 * half} cm. Đoạn thẳng AM dài bao nhiêu xăng-ti-mét?",
            half,
        )
        draft.data["figure"] = figure(
            {"A": (0, 0), "M": (3, 0), "B": (6, 0)},
            segments=[["A", "B"]],
            seg_labels=[["A", "B", f"{2 * half} cm"]],
        )
        return draft
    if r < 0.6:
        rad = rng.randint(2, 20)
        if rng.random() < 0.5:
            return ask(
                f"Hình tròn tâm O có bán kính {rad} cm. Đường kính của hình tròn đó dài bao nhiêu xăng-ti-mét?",
                2 * rad,
            )
        return ask(
            f"Hình tròn tâm O có đường kính {2 * rad} cm. Bán kính của hình tròn đó dài bao nhiêu xăng-ti-mét?",
            rad,
        )
    facts = [
        ("Hình chữ nhật có mấy góc vuông?", 4),
        ("Hình vuông có mấy góc vuông?", 4),
        ("Hình vuông có mấy cạnh bằng nhau?", 4),
        ("Hình tam giác có mấy góc?", 3),
        ("Hình tứ giác có mấy đỉnh?", 4),
    ]
    if r < 0.8:
        q, k = rng.choice(facts)
        return ask(q, k)
    a = rng.randint(2, 9)
    return ask(f"Hình vuông ABCD có cạnh AB = {a} cm. Cạnh CD dài bao nhiêu xăng-ti-mét?", a)


@gen("m3.times_more_less")
def _(rng, d):
    a, k = rng.randint(2, 12 if d == 1 else 20), rng.randint(2, 9)
    r = rng.random()
    if r < 0.3:
        return ask(f"Gấp {a} lên {k} lần được bao nhiêu?", a * k)
    if r < 0.55:
        return ask(f"Giảm {a * k} đi {k} lần được bao nhiêu?", a)
    if r < 0.8:
        return ask(f"Số lớn là {a * k}, số bé là {a}. Số lớn gấp mấy lần số bé?", k)
    name = rng.choice(NAMES)
    return ask(
        f"{name} có {a} con tem, anh của {name} có số tem gấp {k} lần số tem của {name}. Anh có bao nhiêu con tem?",
        a * k,
    )


@gen("m3.div_remainder")
def _(rng, d):
    b = rng.randint(2, 9)
    q = rng.randint(2, 9 if d == 1 else 30)
    rem = rng.randint(1, b - 1) if b > 1 else 0
    a = b * q + rem
    r = rng.random()
    if r < 0.4:
        return ask(f"Thực hiện phép chia ${a} : {b}$. Số dư là bao nhiêu?", rem)
    if r < 0.65:
        return ask(f"Thực hiện phép chia ${a} : {b}$. Thương là bao nhiêu?", q)
    if r < 0.85:
        return ask(f"Trong phép chia cho {b}, số dư lớn nhất có thể là bao nhiêu?", b - 1)
    return ask(
        f"Có {a} học sinh, mỗi bàn ngồi {b} bạn. Cần ít nhất bao nhiêu bàn để tất cả các bạn đều có chỗ ngồi?",
        q + 1,
    )


@gen("m3.two_step_problem")
def _(rng, d):
    r = rng.random()
    if r < 0.35:
        a, more = rng.randint(20, 90), rng.randint(5, 30)
        return ask(
            f"Thùng thứ nhất có {a} lít dầu, thùng thứ hai có nhiều hơn thùng thứ nhất {more} lít. "
            "Cả hai thùng có bao nhiêu lít dầu?",
            2 * a + more,
        )
    if r < 0.7:
        k, price, pay = rng.randint(2, 5), rng.randint(2, 9) * 1000, None
        pay = rng.choice([20_000, 50_000])
        if k * price >= pay:
            raise Reject
        return ask(
            f"Mua {k} quyển vở, mỗi quyển giá {price} đồng. Đưa cô bán hàng {pay} đồng. Cô trả lại bao nhiêu đồng?",
            pay - k * price,
        )
    a, k = rng.randint(5, 30), rng.randint(2, 5)
    return ask(
        f"Bao gạo thứ nhất nặng {a} kg, bao thứ hai nặng gấp {k} lần bao thứ nhất. Cả hai bao nặng bao nhiêu ki-lô-gam?",
        a + a * k,
    )


@gen("m3.units_small")
def _(rng, d):
    r = rng.random()
    if r < 0.25:
        k = rng.randint(2, 9)
        extra = rng.randint(0, 9) if d > 1 else 0
        return ask(
            f"Điền số thích hợp: ${k}\\,\\text{{cm}}"
            + (f"\\;{extra}\\,\\text{{mm}}" if extra else "")
            + " = \\square\\,\\text{mm}$",
            10 * k + extra,
        )
    if r < 0.5:
        k = rng.randint(1, 9)
        g = rng.choice([0, 100, 250, 500]) if d > 1 else 0
        return ask(
            f"Điền số thích hợp: ${k}\\,\\text{{kg}}"
            + (f"\\;{g}\\,\\text{{g}}" if g else "")
            + " = \\square\\,\\text{g}$",
            1000 * k + g,
        )
    if r < 0.7:
        k = rng.randint(1, 5)
        ml = rng.choice([200, 250, 500])
        return (
            ask(
                f"Một chai nước {k} lít. Rót ra các cốc, mỗi cốc {ml} ml. Rót được bao nhiêu cốc?",
                k * 1000 // ml,
            )
            if k * 1000 % ml == 0
            else ask(f"Điền số thích hợp: ${k}\\,\\ell = \\square\\,\\text{{ml}}$", 1000 * k)
        )
    t1 = rng.randint(15, 30)
    up = rng.randint(2, 9)
    return ask(
        f"Buổi sáng nhiệt độ là {t1} °C, buổi trưa tăng thêm {up} °C. Buổi trưa nhiệt độ là bao nhiêu độ C?",
        t1 + up,
    )


@gen("m3.numbers_100000")
def _(rng, d):
    r = rng.random()
    big = 10_000 if d == 1 else 100_000
    n = rng.randint(1000, big - 1)
    if r < 0.2:
        digits = [int(c) for c in str(n)]
        places = ["hàng đơn vị", "hàng chục", "hàng trăm", "hàng nghìn", "hàng chục nghìn"]
        i = rng.randrange(len(digits))
        return ask(
            f"Trong số ${vn_int(n)}$, chữ số ở {places[len(digits) - 1 - i]} là chữ số nào?", digits[i]
        )
    if r < 0.4:
        m = n + rng.choice([-1, 1, 10, -10, 100, -100, 1000]) if rng.random() < 0.7 else n
        if m <= 0:
            raise Reject
        draft = compare_sign(n, m)
        draft.prompt = f"Chọn dấu thích hợp: ${vn_int(n)} \\;\\square\\; {vn_int(m)}$"
        return draft
    if r < 0.65:
        step, name = rng.choice(
            [(10, "hàng chục"), (100, "hàng trăm"), (1000, "hàng nghìn")]
            + ([(10_000, "hàng chục nghìn")] if d > 1 else [])
        )
        return ask(f"Làm tròn số ${vn_int(n)}$ đến {name} ta được số nào?", round_to(n, step))
    if r < 0.85:
        k = rng.randint(1, 20)
        return ask(f"Số La Mã ${roman(k)}$ là số nào?", k)
    return ask(f"Số liền sau của ${vn_int(n)}$ là số nào?", n + 1)


@gen("m3.perimeter_area")
def _(rng, d):
    a, b = rng.randint(3, 20), rng.randint(2, 15)
    if a == b:
        raise Reject
    r = rng.random()
    if r < 0.25:
        return ask(
            f"Hình chữ nhật có chiều dài {max(a, b)} cm, chiều rộng {min(a, b)} cm. Tính chu vi hình chữ nhật (cm).",
            2 * (a + b),
        )
    if r < 0.45:
        return ask(f"Hình vuông có cạnh {a} cm. Tính chu vi hình vuông (cm).", 4 * a)
    if r < 0.65:
        return ask(
            f"Hình chữ nhật có chiều dài {max(a, b)} cm, chiều rộng {min(a, b)} cm. Tính diện tích hình chữ nhật (cm²).",
            a * b,
        )
    if r < 0.8:
        return ask(f"Hình vuông có cạnh {b} cm. Tính diện tích hình vuông (cm²).", b * b)
    c = rng.randint(3, 20)
    if not (a + b > c and a + c > b and b + c > a):
        raise Reject
    draft = ask(
        f"Hình tam giác ABC có các cạnh AB = {a} cm, BC = {b} cm, CA = {c} cm. Tính chu vi hình tam giác (cm).",
        a + b + c,
    )
    return draft


@gen("m3.add_sub_100000")
def _(rng, d):
    lo, hi = (1000, 9999) if d == 1 else (10_000, 99_999)
    a, b = rng.randint(lo, hi), rng.randint(lo, hi)
    if rng.random() < 0.5:
        if a + b >= 100_000:
            raise Reject
        return calc(f"{a} + {b}", tex=f"{vn_int(a)} + {vn_int(b)}")
    a, b = max(a, b), min(a, b)
    return calc(f"{a} - {b}", tex=f"{vn_int(a)} - {vn_int(b)}")


@gen("m3.mul_div_100000")
def _(rng, d):
    b = rng.randint(2, 9)
    if rng.random() < 0.5:
        a = rng.randint(1000, 9999 if d == 1 else 19_999)
        if a * b >= 100_000:
            raise Reject
        return calc(f"{a}*{b}", tex=f"{vn_int(a)} \\times {b}")
    q = rng.randint(1000, 9999 if d == 1 else 19_999)
    if q * b >= 100_000:
        raise Reject
    return calc(f"{q * b}/{b}", tex=f"{vn_int(q * b)} : {b}")


@gen("m3.clock_month_money")
def _(rng, d):
    r = rng.random()
    if r < 0.35:
        h, m = rng.randint(1, 12), rng.choice(range(5, 60, 5))
        draft = ask(f"Đồng hồ trong hình chỉ {h} giờ bao nhiêu phút?", m)
        draft.data["figure"] = clock_figure(h, m)
        return draft
    if r < 0.55:
        m = rng.randint(1, 12)
        if m == 2:
            raise Reject
        return ask(f"Tháng {m} có bao nhiêu ngày?", MONTH_DAYS[m])
    if r < 0.75:
        start_h, start_m = rng.randint(7, 15), rng.choice([0, 15, 30])
        dur = rng.choice([15, 20, 30, 45])
        end = start_h * 60 + start_m + dur
        return ask(
            f"Bộ phim bắt đầu lúc {start_h} giờ {start_m} phút và kéo dài {dur} phút. "
            f"Phim kết thúc lúc {end // 60} giờ bao nhiêu phút?",
            end % 60,
        )
    notes = [1000, 2000, 5000, 10_000, 20_000, 50_000]
    k = rng.sample(notes, 3)
    return ask(
        f"Em có các tờ tiền {k[0]} đồng, {k[1]} đồng và {k[2]} đồng. Em có tất cả bao nhiêu đồng?", sum(k)
    )


@gen("m3.data_table")
def _(rng, d):
    names = rng.sample(NAMES, 4)
    books = [rng.randint(3, 25) for _ in names]
    table = (
        "| Bạn | "
        + " | ".join(names)
        + " |\n|---|"
        + "---|" * 4
        + "\n| Số sách đã đọc | "
        + " | ".join(map(str, books))
        + " |"
    )
    r = rng.random()
    if r < 0.35:
        i = rng.randrange(4)
        return ask(f"Bảng số liệu:\n\n{table}\n\n{names[i]} đã đọc bao nhiêu quyển sách?", books[i])
    if r < 0.6:
        return ask(f"Bảng số liệu:\n\n{table}\n\nCả bốn bạn đã đọc tất cả bao nhiêu quyển sách?", sum(books))
    if r < 0.8:
        i, j = rng.sample(range(4), 2)
        if books[i] <= books[j]:
            raise Reject
        return ask(
            f"Bảng số liệu:\n\n{table}\n\n{names[i]} đọc nhiều hơn {names[j]} bao nhiêu quyển sách?",
            books[i] - books[j],
        )
    color = rng.choice(["đỏ", "xanh"])
    red, blue = rng.randint(0, 4), rng.randint(1, 4)
    have = red if color == "đỏ" else blue
    right = "Chắc chắn" if have == red + blue else "Không thể" if have == 0 else "Có thể"
    options = ["Chắc chắn", "Có thể", "Không thể"]
    return choice(
        f"Túi có {red} quả bóng đỏ và {blue} quả bóng xanh. Lấy 1 quả, … lấy được quả bóng {color}.",
        options,
        options.index(right),
    )


def unit(u: str) -> str:
    """km^2 → \\text{km}^2 (upright unit names, as textbooks print them)."""
    base, _, power = u.partition("^")
    return f"\\text{{{base}}}" + (f"^{power}" if power else "")


def frac(a: int, b: int) -> str:
    return f"\\frac{{{a}}}{{{b}}}"


def dec(r) -> str:
    """A decimal inside $…$, Vietnamese comma."""
    from app.learning.generators import dec_tex

    return dec_tex(sp.Rational(r))


# ---------------------------------------------------------------- Lớp 4


@gen("m4.numbers_large")
def _(rng, d):
    n = rng.randint(100_000, 999_999 if d < 3 else 999_999_999)
    r = rng.random()
    if r < 0.2:
        digits = [int(c) for c in str(n)]
        places = [
            "đơn vị",
            "chục",
            "trăm",
            "nghìn",
            "chục nghìn",
            "trăm nghìn",
            "triệu",
            "chục triệu",
            "trăm triệu",
        ]
        i = rng.randrange(len(digits))
        return ask(
            f"Trong số ${vn_int(n)}$, chữ số hàng {places[len(digits) - 1 - i]} là chữ số nào?", digits[i]
        )
    if r < 0.4:
        step, name = rng.choice(
            [(1000, "hàng nghìn"), (10_000, "hàng chục nghìn"), (100_000, "hàng trăm nghìn")]
        )
        return ask(f"Làm tròn số ${vn_int(n)}$ đến {name} ta được số nào?", round_to(n, step))
    if r < 0.55:
        m = n + rng.choice([1, -1, 1000, -1000, 100_000])
        draft = compare_sign(n, m)
        draft.prompt = f"Chọn dấu thích hợp: ${vn_int(n)} \\;\\square\\; {vn_int(m)}$"
        return draft
    if r < 0.75:
        k = rng.randint(100, 9999)
        options = ["Số chẵn", "Số lẻ"]
        return choice(f"Số ${vn_int(k)}$ là số chẵn hay số lẻ?", options, k % 2)
    a = rng.randint(10, 500)
    which = rng.choice(["chẵn", "lẻ"])
    nxt = a + 1 if (a + 1) % 2 == (0 if which == "chẵn" else 1) else a + 2
    return ask(f"Số {which} liền sau số {a} là số nào?", nxt)


@gen("m4.letter_expr")
def _(rng, d):
    a, b, c = rng.randint(2, 50), rng.randint(2, 9), rng.randint(2, 9)
    templates = [
        ("a + b \\times c", a + b * c),
        ("(a + b) \\times c", (a + b) * c),
        ("a \\times b - c", a * b - c),
        ("a - b + c", a - b + c),
    ]
    tex, key = rng.choice(templates[:2] if d == 1 else templates)
    if key < 0:
        raise Reject
    return ask(f"Tính giá trị của biểu thức ${tex}$ với $a = {a}$, $b = {b}$, $c = {c}$.", key)


@gen("m4.three_step_problem")
def _(rng, d):
    r = rng.random()
    if r < 0.5:
        k1, k2, per = rng.randint(2, 6), rng.randint(2, 6), rng.randint(10, 40)
        eaten = rng.randint(5, 30)
        if (k1 + k2) * per <= eaten:
            raise Reject
        return ask(
            f"Một cửa hàng có {k1} thùng táo và {k2} thùng cam, mỗi thùng có {per} kg. "
            f"Cửa hàng đã bán {eaten} kg. Cửa hàng còn lại bao nhiêu ki-lô-gam hoa quả?",
            (k1 + k2) * per - eaten,
        )
    p1, p2, n1, n2 = rng.randint(5, 20) * 1000, rng.randint(2, 9) * 1000, rng.randint(2, 4), rng.randint(2, 5)
    pay = 100_000
    if n1 * p1 + n2 * p2 >= pay:
        raise Reject
    return ask(
        f"Mẹ mua {n1} hộp sữa, mỗi hộp {p1} đồng và {n2} gói bánh, mỗi gói {p2} đồng. "
        f"Mẹ đưa {pay} đồng. Mẹ được trả lại bao nhiêu đồng?",
        pay - n1 * p1 - n2 * p2,
    )


@gen("m4.angles")
def _(rng, d):
    r = rng.random()
    if r < 0.6:
        deg = rng.choice([rng.randint(10, 85), 90, rng.randint(95, 175), 180])
        options = ["Góc nhọn", "Góc vuông", "Góc tù", "Góc bẹt"]
        right = 0 if deg < 90 else 1 if deg == 90 else 2 if deg < 180 else 3
        return choice(f"Góc có số đo ${deg}^\\circ$ là góc gì?", options, right)
    if r < 0.8:
        a = rng.randint(20, 160)
        return ask(
            f"Góc bẹt được chia thành hai góc, một góc bằng ${a}^\\circ$. Góc còn lại bằng bao nhiêu độ?",
            180 - a,
        )
    a = rng.randint(10, 80)
    return ask(
        f"Góc vuông được chia thành hai góc, một góc bằng ${a}^\\circ$. Góc còn lại bằng bao nhiêu độ?",
        90 - a,
    )


@gen("m4.units")
def _(rng, d):
    facts = [
        ("yến", "kg", 10),
        ("tạ", "kg", 100),
        ("tấn", "kg", 1000),
        ("tấn", "tạ", 10),
        ("m^2", "dm^2", 100),
        ("dm^2", "cm^2", 100),
        ("cm^2", "mm^2", 100),
        ("phút", "giây", 60),
        ("giờ", "phút", 60),
    ]
    r = rng.random()
    if r < 0.6:
        big, small, f = rng.choice(facts)
        k = rng.randint(2, 9)
        big_t, small_t = unit(big), unit(small)
        return ask(f"Điền số thích hợp: ${k}\\,{big_t} = \\square\\,{small_t}$", k * f)
    if r < 0.85:
        year = rng.randint(1001, 2100)
        return ask(f"Năm {year} thuộc thế kỉ thứ bao nhiêu? (Viết số, ví dụ 21.)", (year - 1) // 100 + 1)
    k = rng.randint(2, 9)
    return ask(f"Điền số thích hợp: ${k}\\,\\text{{thế kỉ}} = \\square\\,\\text{{năm}}$", 100 * k)


@gen("m4.properties")
def _(rng, d):
    r = rng.random()
    if r < 0.3:
        a, b = rng.randint(2, 999), rng.choice([10, 100, 1000])
        if rng.random() < 0.5:
            return calc(f"{a}*{b}")
        return calc(f"{a * b}/{b}")
    if r < 0.6:
        a, b = rng.choice([(25, 4), (50, 2), (125, 8), (20, 5)])
        c = rng.randint(2, 99)
        return calc(f"{a}*{c}*{b}", ask="Tính bằng cách thuận tiện")
    if r < 0.8:
        a, b = rng.randint(11, 99), rng.randint(2, 9)
        c = 10 - b if rng.random() < 0.5 else 100 - b
        return calc(f"{a}*{b} + {a}*{c}", ask="Tính bằng cách thuận tiện")
    a, b, c = rng.randint(100, 999), rng.randint(10, 99), rng.randint(10, 99)
    e = 100 - b % 100 if b % 100 else 0
    return calc(f"{a} + {b} + {100 - b}", ask="Tính bằng cách thuận tiện") if e else calc(f"{a} + {c}")


@gen("m4.sum_difference")
def _(rng, d):
    small = rng.randint(5, 80 if d < 3 else 500)
    diff = rng.randint(2, 40 if d < 3 else 200)
    total = 2 * small + diff
    r = rng.random()
    if r < 0.5:
        return ask(f"Tổng của hai số là {total}, hiệu của hai số là {diff}. Tìm số lớn.", small + diff)
    if r < 0.8:
        return ask(f"Tổng của hai số là {total}, hiệu của hai số là {diff}. Tìm số bé.", small)
    a, b = rng.sample(NAMES, 2)
    return ask(
        f"{a} và {b} có tất cả {total} viên bi. {a} có nhiều hơn {b} {diff} viên bi. {b} có bao nhiêu viên bi?",
        small,
    )


@gen("m4.lines_shapes")
def _(rng, d):
    facts = [
        ("Hình chữ nhật có mấy cặp cạnh song song?", 2),
        ("Hình bình hành có mấy cặp cạnh song song?", 2),
        ("Hình thoi có mấy cạnh bằng nhau?", 4),
        ("Hình vuông có mấy cặp cạnh vuông góc với nhau?", 4),
        ("Hình chữ nhật có mấy góc vuông?", 4),
    ]
    r = rng.random()
    if r < 0.4:
        q, k = rng.choice(facts)
        return ask(q, k)
    a, b = rng.randint(3, 20), rng.randint(2, 15)
    if r < 0.7:
        return ask(
            f"Hình bình hành ABCD có AB = {a} cm, BC = {b} cm. Tính chu vi hình bình hành (cm).", 2 * (a + b)
        )
    return ask(f"Hình thoi ABCD có cạnh {a} cm. Tính chu vi hình thoi (cm).", 4 * a)


@gen("m4.unitary")
def _(rng, d):
    unit, k1, k2 = rng.randint(2, 30), rng.randint(2, 9), rng.randint(2, 12)
    if k1 == k2:
        raise Reject
    things = rng.choice([("hộp bút", "cái bút"), ("túi gạo", "kg gạo"), ("thùng", "chai nước")])
    return ask(
        f"{k1} {things[0]} như nhau có {k1 * unit} {things[1]}. Hỏi {k2} {things[0]} như thế có bao nhiêu {things[1]}?",
        k2 * unit,
    )


@gen("m4.statistics")
def _(rng, d):
    months = ["Tháng 1", "Tháng 2", "Tháng 3", "Tháng 4"]
    vals = [rng.randint(2, 30) * 5 for _ in months]
    chart = "\n".join(f"- {m}: {'▇' * (v // 10)} {v}" for m, v in zip(months, vals, strict=True))
    r = rng.random()
    if r < 0.3:
        return ask(
            f"Biểu đồ cột số cây trồng được:\n\n{chart}\n\nCả bốn tháng trồng được bao nhiêu cây?", sum(vals)
        )
    if r < 0.55:
        i = vals.index(max(vals))
        if vals.count(max(vals)) > 1:
            raise Reject
        return choice(
            f"Biểu đồ cột số cây trồng được:\n\n{chart}\n\nTháng nào trồng được nhiều cây nhất?", months, i
        )
    if r < 0.8:
        data = [rng.randint(1, 9) for _ in range(rng.randint(5, 8))]
        return ask(f"Cho dãy số liệu: {', '.join(map(str, data))}. Dãy số liệu có bao nhiêu số?", len(data))
    tosses = rng.randint(10, 30)
    heads = rng.randint(1, tosses - 1)
    return ask(
        f"Tung một đồng xu {tosses} lần, có {heads} lần xuất hiện mặt sấp. Có bao nhiêu lần xuất hiện mặt ngửa?",
        tosses - heads,
    )


@gen("m4.fraction_concept")
def _(rng, d):
    b = rng.randint(2, 12)
    a = rng.randint(1, b - 1)
    r = rng.random()
    if r < 0.25:
        return ask(
            f"Một cái bánh chia thành {b} phần bằng nhau, đã ăn {a} phần. Viết phân số chỉ phần bánh đã ăn.",
            R(a, b),
        )
    if r < 0.45:
        p, q = rng.randint(1, 20), rng.randint(2, 12)
        return ask(f"Viết thương của phép chia ${p} : {q}$ dưới dạng phân số.", R(p, q))
    if r < 0.7:
        c, e = rng.randint(1, 11), rng.randint(2, 12)
        x1, x2 = R(a, b), R(c, e)
        draft = compare_sign(x1, x2)
        draft.prompt = f"Chọn dấu thích hợp: ${frac(a, b)} \\;\\square\\; {frac(c, e)}$"
        return draft
    k = rng.randint(2, 6)
    return ask(f"Điền số thích hợp: ${frac(a, b)} = \\frac{{\\square}}{{{b * k}}}$", a * k)


@gen("m4.fraction_of_number")
def _(rng, d):
    b = rng.randint(2, 9)
    a = rng.randint(1, b - 1)
    k = rng.randint(2, 12)
    if rng.random() < 0.6:
        return ask(f"Tìm ${frac(a, b)}$ của ${b * k}$.", a * k)
    return ask(
        f"Lớp có {b * k} học sinh, trong đó ${frac(a, b)}$ số học sinh là nữ. Lớp có bao nhiêu học sinh nữ?",
        a * k,
    )


# ---------------------------------------------------------------- Lớp 5


@gen("m5.fraction_review")
def _(rng, d):
    r = rng.random()
    if r < 0.3:
        whole, b = rng.randint(1, 9), rng.randint(2, 9)
        a = rng.randint(1, b - 1)
        if sp.gcd(a, b) > 1:
            raise Reject
        return ask(f"Chuyển hỗn số ${whole}{frac(a, b)}$ thành phân số.", R(whole * b + a, b))
    if r < 0.55:
        q = rng.choice([10, 100, 1000])
        p = rng.randint(1, q - 1)
        return ask(f"Viết phân số thập phân ${frac(p, q)}$ dưới dạng số thập phân.", R(p, q), decimal=True)
    if r < 0.8:
        b = rng.choice([2, 4, 5, 20, 25, 50])
        a = rng.randint(1, b - 1)
        q = 100 if 100 % b == 0 else 10
        return ask(f"Điền số thích hợp: ${frac(a, b)} = \\frac{{\\square}}{{{q}}}$", a * q // b)
    b, e = rng.randint(2, 9), rng.randint(2, 9)
    if b == e:
        raise Reject
    a, c = rng.randint(1, b - 1), rng.randint(1, e - 1)
    return ask(f"Tính: ${frac(a, b)} + {frac(c, e)}$ (viết kết quả là phân số tối giản)", R(a, b) + R(c, e))


@gen("m5.decimal_concept")
def _(rng, d):
    r = rng.random()
    x = R(rng.randint(1, 9999), rng.choice([10, 100, 1000]))
    if r < 0.25:
        y = x + rng.choice([R(1, 10), R(-1, 100), R(1, 1000), 0])
        if y <= 0:
            raise Reject
        draft = compare_sign(x, y)
        draft.prompt = f"Chọn dấu thích hợp: ${dec(x)} \\;\\square\\; {dec(y)}$"
        return draft
    if r < 0.5:
        places = rng.choice([0, 1])
        step = R(1, 10**places)
        rounded = sp.floor(x / step + R(1, 2)) * step
        name = "số tự nhiên gần nhất" if places == 0 else "hàng phần mười"
        return ask(f"Làm tròn số ${dec(x)}$ đến {name}.", rounded, decimal=True)
    if r < 0.75:
        m, cm_ = rng.randint(1, 20), rng.randint(1, 99)
        return ask(
            f"Viết số đo dưới dạng số thập phân: ${m}\\,\\text{{m}}\\;{cm_}\\,\\text{{cm}} = \\square\\,\\text{{m}}$",
            m + R(cm_, 100),
            decimal=True,
        )
    kg, g = rng.randint(1, 20), rng.randint(1, 999)
    return ask(
        f"Viết số đo dưới dạng số thập phân: ${kg}\\,\\text{{kg}}\\;{g}\\,\\text{{g}} = \\square\\,\\text{{kg}}$",
        kg + R(g, 1000),
        decimal=True,
    )


@gen("m5.area_units")
def _(rng, d):
    facts = [("km^2", "ha", 100), ("ha", "m^2", 10_000), ("km^2", "m^2", 1_000_000), ("m^2", "dm^2", 100)]
    big, small, f = rng.choice(facts)
    k = rng.randint(2, 9)
    tex = unit
    if rng.random() < 0.6:
        return ask(f"Điền số thích hợp: ${k}\\,{tex(big)} = \\square\\,{tex(small)}$", k * f)
    return ask(f"Điền số thích hợp: ${vn_int(k * f)}\\,{tex(small)} = \\square\\,{tex(big)}$", k)


@gen("m5.decimal_shift")
def _(rng, d):
    x = R(rng.randint(1, 99999), rng.choice([10, 100, 1000]))
    k = rng.choice([10, 100, 1000])
    r = rng.random()
    if r < 0.3:
        return ask(f"Tính: ${dec(x)} \\times {k}$", x * k, decimal=True)
    if r < 0.6:
        return ask(f"Tính: ${dec(x)} : {k}$", x / k, decimal=True)
    small = rng.choice([R(1, 10), R(1, 100), R(1, 1000)])
    return ask(f"Tính: ${dec(x)} \\times {dec(small)}$", x * small, decimal=True)


@gen("m5.circle")
def _(rng, d):
    rad = R(rng.randint(1, 20) if d == 1 else rng.randint(5, 120), 1 if d == 1 else rng.choice([1, 10]))
    pi = R(314, 100)
    r = rng.random()
    if r < 0.4:
        return ask(
            f"Tính chu vi hình tròn có bán kính ${dec(rad)}$ cm (lấy $\\pi = 3{{,}}14$).",
            2 * rad * pi,
            decimal=True,
        )
    if r < 0.6:
        return ask(
            f"Tính chu vi hình tròn có đường kính ${dec(2 * rad)}$ cm (lấy $\\pi = 3{{,}}14$).",
            2 * rad * pi,
            decimal=True,
        )
    return ask(
        f"Tính diện tích hình tròn có bán kính ${dec(rad)}$ cm (lấy $\\pi = 3{{,}}14$), đơn vị cm².",
        rad * rad * pi,
        decimal=True,
    )


@gen("m5.ratio_scale")
def _(rng, d):
    r = rng.random()
    if r < 0.4:
        a, b = rng.randint(1, 20), rng.randint(1, 20)
        return ask(f"Viết tỉ số của ${a}$ và ${b}$ dưới dạng phân số tối giản.", R(a, b))
    scale = rng.choice([1000, 10_000, 100_000, 1_000_000])
    cm_ = rng.randint(1, 15)
    real_m = cm_ * scale // 100
    if rng.random() < 0.6:
        return ask(
            f"Trên bản đồ tỉ lệ $1 : {vn_int(scale)}$, một đoạn dài {cm_} cm. Độ dài thật là bao nhiêu mét?",
            real_m,
        )
    return ask(
        f"Trên bản đồ tỉ lệ $1 : {vn_int(scale)}$, quãng đường thật dài {vn_int(real_m)} m. Trên bản đồ dài bao nhiêu xăng-ti-mét?",
        cm_,
    )


@gen("m5.sum_diff_ratio")
def _(rng, d):
    n = rng.randint(2, 9)
    m = rng.randint(1, n - 1)
    unit = rng.randint(2, 30)
    small, big = m * unit, n * unit
    r = rng.random()
    if r < 0.5:
        q = rng.choice(["lớn", "bé"])
        return ask(
            f"Tổng của hai số là {small + big}. Tỉ số của số bé và số lớn là ${frac(m, n)}$. Tìm số {q}.",
            big if q == "lớn" else small,
        )
    q = rng.choice(["lớn", "bé"])
    return ask(
        f"Hiệu của hai số là {big - small}. Tỉ số của số bé và số lớn là ${frac(m, n)}$. Tìm số {q}.",
        big if q == "lớn" else small,
    )


@gen("m5.volume_units")
def _(rng, d):
    facts = [("dm^3", "cm^3", 1000), ("m^3", "dm^3", 1000), ("m^3", "cm^3", 1_000_000)]
    big, small, f = rng.choice(facts[:2] if d == 1 else facts)
    k = rng.randint(2, 9)
    if rng.random() < 0.6:
        return ask(f"Điền số thích hợp: ${k}\\,{unit(big)} = \\square\\,{unit(small)}$", k * f)
    return ask(f"Điền số thích hợp: ${vn_int(k * f)}\\,{unit(small)} = \\square\\,{unit(big)}$", k)


@gen("m5.box_area_volume")
def _(rng, d):
    a, b, c = rng.randint(2, 15), rng.randint(2, 12), rng.randint(2, 10)
    r = rng.random()
    if r < 0.3:
        return ask(
            f"Hình hộp chữ nhật có chiều dài {a} cm, chiều rộng {b} cm, chiều cao {c} cm. Tính thể tích (cm³).",
            a * b * c,
        )
    if r < 0.5:
        return ask(f"Hình lập phương có cạnh {a} cm. Tính thể tích (cm³).", a**3)
    if r < 0.7:
        return ask(
            f"Hình hộp chữ nhật có chiều dài {a} cm, chiều rộng {b} cm, chiều cao {c} cm. Tính diện tích xung quanh (cm²).",
            2 * (a + b) * c,
        )
    if r < 0.85:
        return ask(
            f"Hình hộp chữ nhật có chiều dài {a} cm, chiều rộng {b} cm, chiều cao {c} cm. Tính diện tích toàn phần (cm²).",
            2 * (a + b) * c + 2 * a * b,
        )
    return ask(f"Hình lập phương có cạnh {a} cm. Tính diện tích toàn phần (cm²).", 6 * a * a)


@gen("m5.time_units")
def _(rng, d):
    r = rng.random()
    if r < 0.3:
        h = rng.choice([R(1, 2), R(1, 4), R(3, 4), R(3, 2), R(5, 2), R(1, 5)])
        return ask(f"Điền số thích hợp: ${dec(h)}\\,\\text{{giờ}} = \\square\\,\\text{{phút}}$", h * 60)
    if r < 0.6:
        h1, m1, h2, m2 = rng.randint(1, 5), rng.randint(10, 50), rng.randint(1, 5), rng.randint(10, 50)
        total = (h1 + h2) * 60 + m1 + m2
        return ask(
            f"Tính: {h1} giờ {m1} phút + {h2} giờ {m2} phút = … giờ … phút. Số phút trong kết quả là bao nhiêu?",
            total % 60,
        )
    if r < 0.8:
        m, k = rng.randint(2, 20), rng.randint(2, 6)
        return ask(f"Mỗi ngày Lan đọc sách {m} phút. Trong {k} ngày Lan đọc bao nhiêu phút?", m * k)
    days = rng.randint(2, 5)
    return ask(f"Điền số thích hợp: ${days}\\,\\text{{ngày}} = \\square\\,\\text{{giờ}}$", days * 24)


@gen("m5.motion")
def _(rng, d):
    v = rng.randint(4, 60)
    t = rng.choice([1, 2, 3, 4, R(1, 2), R(3, 2), R(5, 2)] if d > 1 else [1, 2, 3, 4])
    s = v * t
    tt = dec(t)
    r = rng.random()
    if r < 0.4:
        return ask(
            f"Một ô tô đi quãng đường {dec(s)} km trong ${tt}$ giờ. Tính vận tốc của ô tô (km/giờ).", v
        )
    if r < 0.75:
        return ask(
            f"Một người đi xe máy với vận tốc {v} km/giờ trong ${tt}$ giờ. Tính quãng đường đi được (km).",
            s,
            decimal=True,
        )
    return ask(
        f"Một người đi được {dec(s)} km với vận tốc {v} km/giờ. Tính thời gian đi (giờ).", t, decimal=True
    )


@gen("m5.pie_chart_freq")
def _(rng, d):
    total = rng.choice([20, 25, 40, 50, 200])
    pct = rng.choice([10, 20, 25, 30, 40, 50])
    r = rng.random()
    if r < 0.5:
        if pct * total % 100:
            raise Reject  # whole learners only
        sport = rng.choice(["bóng đá", "cầu lông", "bơi"])
        return ask(
            f"Biểu đồ hình quạt tròn cho biết {pct}% trong {total} học sinh của khối thích {sport}. "
            f"Có bao nhiêu học sinh thích {sport}?",
            R(pct * total, 100),
            decimal=True,
        )
    n = rng.randint(10, 50)
    k = rng.randint(1, n - 1)
    return ask(
        f"Tung xúc xắc {n} lần, có {k} lần xuất hiện mặt 6 chấm. Viết tỉ số của số lần xuất hiện mặt 6 chấm và tổng số lần tung dưới dạng phân số tối giản.",
        R(k, n),
    )
