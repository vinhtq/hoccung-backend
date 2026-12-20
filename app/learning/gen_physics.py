"""Physics question generators, one per skill in curriculum/physics.yaml (plan §4.5, Phase 2).

Same contract as the maths generators (app.learning.generators): seeded, the key computed by
SymPy from the question's own numbers, and every key graded by the real grader before a
question is shown. Answers are quantities (kind "quantity"): a number and a unit, graded with
Pint, so 45 km/h is right for 12,5 m/s.

Difficulty: 1 = the formula straight, 2 = with a unit conversion, 3 = the formula backwards or
two steps. School conventions: g = 10 m/s² (said in the question), decimal comma, 2,5.10^3.
"""

import math
import random

import sympy as sp

from app.learning.generators import Draft, Reject, dec_str, figure, gen

R = sp.Rational
G = 10  # m/s², as Vietnamese textbooks use in exercises

ROUND_NOTE = " (Làm tròn kết quả đến hai chữ số sau dấu phẩy.)"
SCI_NOTE = " (Viết kết quả dạng a.10^n, làm tròn a đến hai chữ số sau dấu phẩy.)"


# ---------------------------------------------------------------- formatting


def _terminating(r: sp.Rational, max_places: int = 4) -> bool:
    q = int(r.q)
    for f in (2, 5):
        while q % f == 0:
            q //= f
    if q != 1:
        return False
    return len(dec_str(r).split(",")[1]) <= max_places if "," in dec_str(r) else True


def num(v) -> str:
    """A number as written in a Vietnamese question: 12,5 · 2,5.10^-3 · 1 200."""
    r = sp.Rational(str(v)) if isinstance(v, float) else sp.Rational(v)
    if r != 0 and (abs(r) >= 10**6 or abs(r) < R(1, 1000)):
        e = math.floor(math.log10(abs(float(r))))
        m = r / sp.Integer(10) ** e
        return f"{dec_str(m)}.10^{e}"
    return dec_str(r)


def _sci_parts(f: float) -> tuple[float, int]:
    e = math.floor(math.log10(abs(f)))
    return round(f / 10**e, 2), e


def qty(value: sp.Expr, unit: str) -> tuple[dict, str]:
    """The answer key for a quantity, plus the rounding note the prompt needs ("" if exact)."""
    v = sp.Rational(str(value)) if isinstance(value, float) else sp.sympify(value)
    f = float(v)
    key = {"value": str(v), "unit": unit}
    if f != 0 and (abs(f) >= 10**6 or abs(f) < 1e-3):
        m, e = _sci_parts(f)
        mr = sp.Rational(str(m))
        text = f"{dec_str(mr)}.10^{e}"
        tex = f"{dec_str(mr).replace(',', '{,}')} \\cdot 10^{{{e}}}"
        exact = v.is_Rational and mr * sp.Integer(10) ** e == v
        if v.is_Rational:  # "6022/1000*10**23": the key parser refuses 16-digit numbers
            key["value"] = f"{sp.Rational(v / sp.Integer(10) ** e)}*10**({e})"
        note = "" if exact else SCI_NOTE
        if note:
            key["rel_tol"] = 0.006
    elif v.is_Rational and _terminating(v):
        text = dec_str(v)
        tex = text.replace(",", "{,}")
        note = ""
    else:
        r = sp.Rational(str(round(f, 2)))
        text = dec_str(r)
        tex = text.replace(",", "{,}")
        note = ROUND_NOTE
        key["abs_tol"] = 0.0051
    key["display"] = f"{text} {unit}"
    key["tex"] = f"{tex}\\ \\text{{{unit}}}"
    return key, note


def ask(prompt: str, value: sp.Expr, unit: str, units: list[str], formula: str) -> Draft:
    key, note = qty(value, unit)
    chips = [unit, *[u for u in units if u != unit]]
    return Draft(
        prompt + note,
        "quantity",
        key,
        {"units": chips[:5], "formula": formula},
    )


def pick(rng: random.Random, *values):
    return rng.choice(values)


# ---------------------------------------------------------------- lớp 6


@gen("p6.length_units")
def _(rng, d):
    pairs = [("km", "m", 1000), ("m", "cm", 100), ("m", "mm", 1000), ("dm", "cm", 10), ("cm", "mm", 10)]
    big, small, f = rng.choice(pairs)
    if d == 1:
        a = rng.randint(2, 40)
        return ask(f"Đổi {a} {big} sang {small}.", a * f, small, [big, "m", "km"], f"1 {big} = {f} {small}")
    if d == 2:
        a = R(rng.randint(11, 99), 10)
        return ask(f"Đổi {num(a)} {big} sang {small}.", a * f, small, [big], f"1 {big} = {f} {small}")
    a = rng.randint(120, 9800)
    return ask(f"Đổi {num(a)} {small} sang {big}.", R(a, f), big, [small], f"1 {big} = {f} {small}")


@gen("p6.mass_time_units")
def _(rng, d):
    pairs = [
        ("tấn", "kg", 1000, "t"),
        ("kg", "g", 1000, "kg"),
        ("giờ", "phút", 60, "h"),
        ("phút", "giây", 60, "min"),
    ]
    big, small, f, _sym = rng.choice(pairs)
    unit_of = {"tấn": "t", "kg": "kg", "g": "g", "giờ": "giờ", "phút": "phút", "giây": "giây"}
    if d == 1:
        a = rng.randint(2, 30)
        return ask(f"Đổi {a} {big} sang {small}.", a * f, unit_of[small], [], f"1 {big} = {f} {small}")
    if d == 2:
        a = R(rng.choice([5, 15, 25, 35, 45, 75]), 10)
        return ask(f"Đổi {num(a)} {big} sang {small}.", a * f, unit_of[small], [], f"1 {big} = {f} {small}")
    a = rng.choice([30, 90, 150, 450, 1500, 2500, 750])
    return ask(f"Đổi {num(a)} {small} sang {big}.", R(a, f), unit_of[big], [], f"1 {big} = {f} {small}")


@gen("p6.temperature_scales")
def _(rng, d):
    if d <= 2:
        c = rng.choice([0, 10, 20, 25, 30, 35, 37, 40, 50, 100]) if d == 1 else rng.randint(-20, 120)
        return ask(
            f"Nhiệt độ {c} °C ứng với bao nhiêu độ Fahrenheit?",
            R(9, 5) * c + 32,
            "°F",
            [],
            "t(°F) = t(°C) × 1,8 + 32",
        )
    f = rng.choice([32, 50, 68, 77, 86, 95, 104, 122, 212, 14, -4])
    return ask(
        f"Nhiệt độ {f} °F ứng với bao nhiêu độ Celsius?",
        R(f - 32) / R(9, 5),
        "°C",
        [],
        "t(°C) = (t(°F) − 32) : 1,8",
    )


@gen("p6.weight_mass")
def _(rng, d):
    if d == 1:
        m = rng.randint(2, 80)
        return ask(
            f"Một vật có khối lượng {m} kg. Tính trọng lượng của vật.", 10 * m, "N", ["kg"], "P = 10.m"
        )
    if d == 2:
        g = rng.choice([200, 250, 500, 750, 1500, 2500])
        return ask(
            f"Một hộp sữa có khối lượng {g} g. Tính trọng lượng của hộp sữa.",
            R(g, 100),
            "N",
            ["g"],
            "P = 10.m",
        )
    p = rng.choice([15, 45, 120, 350, 600, 2500])
    return ask(f"Một vật có trọng lượng {p} N. Tính khối lượng của vật.", R(p, 10), "kg", ["g"], "m = P : 10")


# ---------------------------------------------------------------- lớp 7


@gen("p7.speed")
def _(rng, d):
    if d == 1:
        t = rng.randint(2, 6)
        v = rng.choice([30, 40, 45, 50, 60])
        return ask(
            f"Một ô tô đi được {v * t} km trong {t} giờ. Tính tốc độ của ô tô.",
            v,
            "km/h",
            ["m/s"],
            "v = s : t",
        )
    if d == 2:
        t = rng.choice([20, 25, 40, 50, 80])
        v = rng.choice([2, 4, 5, 8, 10])
        return ask(
            f"Một học sinh chạy {v * t} m trong {t} giây. Tính tốc độ của học sinh.",
            v,
            "m/s",
            ["km/h"],
            "v = s : t",
        )
    minutes = rng.choice([15, 20, 30, 45])
    v = rng.choice([12, 16, 20, 24, 36, 40])
    s = R(v * minutes, 60)
    if s.q != 1 and not _terminating(s):
        raise Reject
    return ask(
        f"Một người đi xe đạp được {num(s)} km trong {minutes} phút. Tính tốc độ của người đó theo km/h.",
        v,
        "km/h",
        ["m/s"],
        "v = s : t (đổi phút ra giờ)",
    )


@gen("p7.speed_units")
def _(rng, d):
    if d <= 2:
        v = rng.choice([18, 36, 54, 72, 90, 108]) if d == 1 else rng.choice([9, 27, 45, 63, 81, 126])
        return ask(f"Đổi {v} km/h sang m/s.", R(v * 1000, 3600), "m/s", ["km/h"], "1 km/h = 1000 m : 3600 s")
    v = rng.choice([5, 10, 15, 20, 25, 30, 12, 8])
    return ask(f"Đổi {v} m/s sang km/h.", R(v * 3600, 1000), "km/h", ["m/s"], "1 m/s = 3,6 km/h")


@gen("p7.distance_time")
def _(rng, d):
    if d == 1:
        v, t = rng.choice([40, 50, 60]), rng.randint(2, 5)
        return ask(
            f"Một ô tô đi với tốc độ {v} km/h trong {t} giờ. Tính quãng đường ô tô đi được.",
            v * t,
            "km",
            ["m"],
            "s = v.t",
        )
    if d == 2:
        v, minutes = rng.choice([36, 48, 54, 60, 72]), rng.choice([10, 15, 20, 30, 40])
        return ask(
            f"Một xe máy đi với tốc độ {v} km/h trong {minutes} phút. Tính quãng đường xe đi được.",
            R(v * minutes, 60),
            "km",
            ["m"],
            "s = v.t",
        )
    v, t = rng.choice([4, 5, 6, 8, 10]), rng.choice([30, 45, 60, 90, 120])
    return ask(
        f"Một người chạy với tốc độ {v} m/s trên quãng đường {num(v * t)} m. Tính thời gian người đó chạy hết quãng đường.",
        t,
        "s",
        ["min"],
        "t = s : v",
    )


@gen("p7.sound_echo")
def _(rng, d):
    v = 340 if d < 3 else 1500
    t = R(rng.choice([2, 4, 5, 6, 8, 10, 12]), 10) if d < 3 else R(rng.choice([2, 4, 6, 8, 10]), 10)
    medium = "không khí" if d < 3 else "nước biển"
    where = "vách núi" if d < 3 else "đáy biển"
    if d == 1:
        return ask(
            f"Âm truyền trong {medium} với tốc độ {v} m/s. Sau {num(t)} s kể từ khi phát ra, âm đi được bao xa?",
            v * t,
            "m",
            ["km"],
            "s = v.t",
        )
    return ask(
        f"Âm truyền trong {medium} với tốc độ {num(v)} m/s. Một người nghe thấy tiếng vang từ {where} sau {num(t)} s "
        f"kể từ khi phát âm. Tính khoảng cách từ người (máy) đến {where}.",
        v * t / 2,
        "m",
        ["km"],
        "d = v.t : 2 (âm đi rồi quay lại)",
    )


# ---------------------------------------------------------------- lớp 8


@gen("p8.density")
def _(rng, d):
    materials = [("nhôm", 2700), ("sắt", 7800), ("nước", 1000), ("dầu ăn", 800), ("đồng", 8900)]
    name, D = rng.choice(materials)
    if d == 1:
        V = R(rng.choice([1, 2, 4, 5, 10]), 1000)
        return ask(
            f"Một khối {name} có khối lượng {num(D * V)} kg và thể tích {num(V)} m³. Tính khối lượng riêng của {name}.",
            D,
            "kg/m³",
            ["g/cm³"],
            "D = m : V",
        )
    if d == 2:
        cm3 = rng.choice([50, 100, 200, 250, 500])
        return ask(
            f"Một vật bằng {name} có thể tích {cm3} cm³. Biết khối lượng riêng của {name} là {num(D)} kg/m³. "
            f"Tính khối lượng của vật.",
            R(D * cm3, 10**6),
            "kg",
            ["g"],
            "m = D.V (đổi cm³ ra m³)",
        )
    m = rng.choice([27, 54, 78, 156, 89, 178])
    return ask(
        f"Một vật có khối lượng {m} g và khối lượng riêng {num(D)} kg/m³. Tính thể tích của vật theo cm³.",
        R(m * 1000, D),
        "cm³",
        ["m³", "dm³"],
        "V = m : D",
    )


@gen("p8.pressure")
def _(rng, d):
    if d == 1:
        S = R(rng.choice([2, 4, 5, 8]), 100)
        p = rng.choice([1000, 2000, 2500, 5000])
        return ask(
            f"Một vật đặt trên mặt bàn, tác dụng lực ép {num(p * S)} N lên diện tích {num(S)} m². Tính áp suất lên mặt bàn.",
            p,
            "Pa",
            ["N/m²"],
            "p = F : S",
        )
    if d == 2:
        m = rng.choice([40, 45, 50, 60])
        cm2 = rng.choice([150, 200, 250, 400])
        return ask(
            f"Một người có khối lượng {m} kg đứng trên sàn, tổng diện tích hai bàn chân là {cm2} cm². "
            f"Tính áp suất người đó tác dụng lên sàn.",
            R(10 * m * 10**4, cm2),
            "Pa",
            ["N/m²"],
            "p = F : S, F = P = 10.m (đổi cm² ra m²)",
        )
    p = rng.choice([20000, 25000, 40000, 50000])
    S = R(rng.choice([2, 5, 8, 10]), 100)
    return ask(
        f"Áp suất do một thùng hàng tác dụng lên sàn là {num(p)} Pa, diện tích mặt tiếp xúc là {num(S)} m². "
        f"Tính khối lượng của thùng hàng.",
        p * S / 10,
        "kg",
        ["N"],
        "F = p.S, m = F : 10",
    )


@gen("p8.liquid_pressure")
def _(rng, d):
    dw = 10000
    if d == 1:
        h = rng.choice([2, 3, 5, 8, 12])
        return ask(
            f"Tính áp suất của nước lên một điểm ở độ sâu {h} m. Biết trọng lượng riêng của nước là {num(dw)} N/m³.",
            dw * h,
            "Pa",
            ["N/m²"],
            "p = d.h",
        )
    if d == 2:
        cm = rng.choice([40, 60, 75, 120, 150])
        h_point = rng.choice([10, 20, 25, 30])
        if h_point >= cm:
            raise Reject
        return ask(
            f"Một bình cao {cm} cm chứa đầy nước. Tính áp suất của nước lên một điểm cách đáy bình {h_point} cm. "
            f"Trọng lượng riêng của nước là {num(dw)} N/m³.",
            R(dw * (cm - h_point), 100),
            "Pa",
            ["N/m²"],
            "p = d.h, h tính từ mặt thoáng (đổi cm ra m)",
        )
    p = rng.choice([30000, 50000, 120000, 250000])
    dsea = 10300
    return ask(
        f"Một thợ lặn chịu áp suất của nước biển là {num(p)} Pa. Trọng lượng riêng của nước biển là {num(dsea)} N/m³. "
        f"Thợ lặn ở độ sâu bao nhiêu mét?",
        R(p, dsea),
        "m",
        ["cm"],
        "h = p : d",
    )


@gen("p8.buoyancy")
def _(rng, d):
    dw = 10000
    if d == 1:
        V = R(rng.choice([2, 5, 10, 20]), 1000)
        return ask(
            f"Một vật có thể tích {num(V)} m³ nhúng chìm hoàn toàn trong nước (trọng lượng riêng {num(dw)} N/m³). "
            f"Tính lực đẩy Archimedes tác dụng lên vật.",
            dw * V,
            "N",
            [],
            "F = d.V",
        )
    if d == 2:
        cm3 = rng.choice([100, 200, 250, 500, 800])
        return ask(
            f"Một quả cầu có thể tích {cm3} cm³ nhúng chìm hoàn toàn trong nước (trọng lượng riêng {num(dw)} N/m³). "
            f"Tính lực đẩy Archimedes tác dụng lên quả cầu.",
            R(dw * cm3, 10**6),
            "N",
            [],
            "F = d.V (đổi cm³ ra m³)",
        )
    P_air = rng.choice([5, 8, 10, 12, 15])
    F = rng.choice([1, 2, 3, 4])
    if F >= P_air:
        raise Reject
    return ask(
        f"Treo một vật vào lực kế ngoài không khí, lực kế chỉ {P_air} N. Nhúng chìm vật trong nước, lực kế chỉ "
        f"{P_air - F} N. Tính thể tích của vật theo cm³ (trọng lượng riêng của nước {num(dw)} N/m³).",
        R(F * 10**6, dw),
        "cm³",
        ["m³", "dm³"],
        "F = P1 − P2, V = F : d",
    )


def lever_figure(d1, d2, left: str, right: str) -> dict:
    """A beam on a fulcrum O, a force pulling down at each end, the two arms labelled."""
    a, b = float(d1), float(d2)
    drop = max(a, b) * 0.45
    tip = max(a, b) * 0.12
    return figure(
        {
            "A": (-a, 0),
            "O": (0, 0),
            "B": (b, 0),
            "A1": (-a, -drop),
            "B1": (b, -drop),
            "P": (-tip, -tip * 1.6),
            "Q": (tip, -tip * 1.6),
        },
        segments=[["A", "B"]],
        polygons=[["O", "P", "Q"]],
        arrows=[["A", "A1"], ["B", "B1"]],
        seg_labels=[
            ["A", "O", f"{dec_str(sp.Rational(d1))} m"],
            ["O", "B", f"{dec_str(sp.Rational(d2))} m"],
            ["A", "A1", left],
            ["B", "B1", right],
        ],
        hide=["A1", "B1", "P", "Q"],
    )


@gen("p8.lever")
def _(rng, d):
    if d == 1:
        F1, d1 = rng.choice([20, 30, 40, 60]), rng.choice([1, 2, 3])
        d2 = rng.choice([1, 2, 3, 4, 6])
        F2 = R(F1 * d1, d2)
        if F2.q != 1:
            raise Reject
        draft = ask(
            f"Một đòn bẩy cân bằng (xem hình). Lực F1 = {F1} N cách điểm tựa {d1} m. "
            f"Lực F2 cách điểm tựa {d2} m. Tính F2.",
            F2,
            "N",
            [],
            "F1.d1 = F2.d2",
        )
        draft.data["figure"] = lever_figure(d1, d2, f"F1 = {F1} N", "F2 = ?")
        return draft
    if d == 2:
        F, cm = rng.choice([10, 20, 25, 50]), rng.choice([20, 30, 40, 50, 80])
        return ask(
            f"Một lực {F} N tác dụng vuông góc vào cờ lê, cách trục quay {cm} cm. Tính moment lực.",
            R(F * cm, 100),
            "N.m",
            [],
            "M = F.d (đổi cm ra m)",
        )
    m, d1, d2 = (
        rng.choice([20, 30, 40, 60]),
        R(rng.choice([2, 3, 5]), 10),
        R(rng.choice([10, 12, 15, 20]), 10),
    )
    draft = ask(
        f"Dùng xà beng để bẩy một vật có khối lượng {m} kg. Vật cách điểm tựa {num(d1)} m, tay đặt cách điểm tựa "
        f"{num(d2)} m. Tính lực tối thiểu tay cần tác dụng.",
        10 * m * d1 / d2,
        "N",
        [],
        "P.d1 = F.d2, P = 10.m",
    )
    draft.data["figure"] = lever_figure(d1, d2, f"P ({m} kg)", "F = ?")
    return draft


# ---------------------------------------------------------------- lớp 9


@gen("p9.work_power")
def _(rng, d):
    if d == 1:
        F, s = rng.choice([50, 100, 200, 250]), rng.choice([2, 5, 10, 20])
        return ask(
            f"Một người kéo xe bằng lực {F} N, xe đi được {s} m theo hướng của lực. Tính công của lực kéo.",
            F * s,
            "J",
            ["kJ"],
            "A = F.s",
        )
    if d == 2:
        m, h, t = rng.choice([20, 50, 80, 100]), rng.choice([3, 5, 6, 10]), rng.choice([10, 20, 25, 40, 60])
        return ask(
            f"Một máy nâng vật có khối lượng {m} kg lên cao {h} m trong {t} s. Tính công suất của máy (lấy P = 10.m).",
            R(10 * m * h, t),
            "W",
            ["kW"],
            "A = P.h, P(công suất) = A : t",
        )
    P_kw, minutes = rng.choice([1, 2, 5, 10]), rng.choice([2, 5, 10, 30])
    return ask(
        f"Một động cơ có công suất {P_kw} kW hoạt động trong {minutes} phút. Tính công động cơ thực hiện được.",
        P_kw * 1000 * minutes * 60,
        "J",
        ["kJ"],
        "A = P.t",
    )


@gen("p9.mechanical_energy")
def _(rng, d):
    if d == 1:
        m, v = rng.choice([1, 2, 4, 5, 10]), rng.choice([2, 3, 4, 6, 10])
        return ask(
            f"Một vật khối lượng {m} kg chuyển động với tốc độ {v} m/s. Tính động năng của vật.",
            R(m * v * v, 2),
            "J",
            [],
            "Wđ = ½.m.v²",
        )
    if d == 2:
        g, h = rng.choice([200, 500, 250, 400]), rng.choice([2, 3, 5, 10])
        return ask(
            f"Một quả bóng khối lượng {g} g ở độ cao {h} m so với mặt đất. Tính thế năng trọng trường của quả bóng "
            f"(chọn gốc thế năng ở mặt đất, g = 10 m/s²).",
            R(g, 1000) * G * h,
            "J",
            [],
            "Wt = m.g.h",
        )
    m, v_kmh = rng.choice([1000, 1200, 1500]), rng.choice([36, 54, 72])
    return ask(
        f"Một ô tô khối lượng {num(m)} kg đang chạy với tốc độ {v_kmh} km/h. Tính động năng của ô tô.",
        R(m, 2) * R(v_kmh * 10, 36) ** 2,
        "J",
        ["kJ"],
        "Wđ = ½.m.v² (đổi km/h ra m/s)",
    )


@gen("p9.ohm_law")
def _(rng, d):
    if d == 1:
        R_, I = rng.choice([4, 5, 10, 12, 20]), R(rng.choice([5, 10, 15, 20]), 10)
        return ask(
            f"Đặt hiệu điện thế {num(R_ * I)} V vào hai đầu điện trở {R_} Ω. Tính cường độ dòng điện qua điện trở.",
            I,
            "A",
            ["mA"],
            "I = U : R",
        )
    if d == 2:
        U, mA = rng.choice([3, 6, 9, 12]), rng.choice([100, 150, 200, 250, 300, 500])
        return ask(
            f"Dòng điện {mA} mA chạy qua một điện trở khi đặt vào hai đầu nó hiệu điện thế {U} V. Tính điện trở.",
            R(U * 1000, mA),
            "Ω",
            ["kΩ"],
            "R = U : I (đổi mA ra A)",
        )
    R_, I = rng.choice([20, 30, 40, 50]), R(rng.choice([2, 3, 4, 5]), 10)
    return ask(
        f"Một điện trở {R_} Ω có dòng điện {num(I)} A chạy qua. Tính hiệu điện thế giữa hai đầu điện trở.",
        R_ * I,
        "V",
        [],
        "U = I.R",
    )


@gen("p9.resistors")
def _(rng, d):
    if d == 1:
        r1, r2 = rng.choice([4, 6, 10, 12]), rng.choice([2, 8, 15, 20])
        return ask(
            f"Hai điện trở R1 = {r1} Ω và R2 = {r2} Ω mắc nối tiếp. Tính điện trở tương đương.",
            r1 + r2,
            "Ω",
            [],
            "Rtđ = R1 + R2",
        )
    if d == 2:
        r1, r2 = rng.choice([(6, 3), (12, 6), (20, 30), (10, 15), (4, 12), (12, 12), (10, 40)])
        return ask(
            f"Hai điện trở R1 = {r1} Ω và R2 = {r2} Ω mắc song song. Tính điện trở tương đương.",
            R(r1 * r2, r1 + r2),
            "Ω",
            [],
            "1/Rtđ = 1/R1 + 1/R2",
        )
    r1, r2, U = rng.choice([(6, 3), (12, 6), (20, 30), (10, 15)]) + (rng.choice([6, 12, 24]),)
    return ask(
        f"Hai điện trở R1 = {r1} Ω và R2 = {r2} Ω mắc song song vào hiệu điện thế {U} V. "
        f"Tính cường độ dòng điện trong mạch chính.",
        R(U * (r1 + r2), r1 * r2),
        "A",
        ["mA"],
        "Rtđ = R1.R2 : (R1 + R2), I = U : Rtđ",
    )


@gen("p9.electric_energy")
def _(rng, d):
    if d == 1:
        U, I = rng.choice([6, 12, 220]), R(rng.choice([5, 10, 20, 25]), 10)
        return ask(
            f"Một bóng đèn hoạt động ở hiệu điện thế {U} V, dòng điện qua đèn là {num(I)} A. Tính công suất của đèn.",
            U * I,
            "W",
            ["kW"],
            "P = U.I",
        )
    if d == 2:
        P, h = rng.choice([100, 500, 1000, 1500, 2000]), rng.choice([2, 3, 4, 5])
        return ask(
            f"Một ấm điện có công suất {num(P)} W, mỗi ngày dùng {h} giờ. Tính điện năng ấm tiêu thụ trong 30 ngày theo kWh.",
            R(P * h * 30, 1000),
            "kWh",
            ["J"],
            "A = P.t",
        )
    P, minutes = rng.choice([800, 1000, 1200, 1500]), rng.choice([10, 15, 20, 30])
    return ask(
        f"Một bàn là {num(P)} W hoạt động trong {minutes} phút. Tính điện năng tiêu thụ theo jun.",
        P * minutes * 60,
        "J",
        ["kWh", "kJ"],
        "A = P.t (đổi phút ra giây)",
    )


def lens_figure(f: int, dist, height: str | None) -> dict:
    """Principal axis, the lens at O with its foci F and F', the object AB standing on the axis.
    Heights are not to scale (a 2 cm object 60 cm away would be a dot)."""
    d = float(dist)
    left, right = -d - f * 0.4, max(2.2 * f, 0.4 * d)  # the image is not drawn: keep the right side short
    lens = (right - left) * 0.2
    obj = lens * 0.8
    labels = [["B", "O", f"d = {num(dist)} cm"]]  # f would not fit between O and F'; the text gives it
    if height:
        labels.append(["B", "A", height])
    return figure(
        {
            "X1": (left, 0),
            "X2": (right, 0),
            "O": (0, 0),
            "L1": (0, lens),
            "L2": (0, -lens),
            "F": (-f, 0),
            "F2": (f, 0),
            "B": (-d, 0),
            "A": (-d, obj),
        },
        segments=[["X1", "X2"]],
        arrows=[["O", "L1"], ["O", "L2"], ["B", "A"]],
        seg_labels=labels,
        hide=["X1", "X2", "L1", "L2"],
        names={"F2": "F'"},
    )


@gen("p9.thin_lens")
def _(rng, d):
    f = rng.choice([10, 12, 15, 20])
    dist = rng.choice([2, 3, 4]) * f if d < 3 else rng.choice([R(3, 2), R(5, 2), R(5, 4)]) * f
    image = sp.Rational(dist * f) / (dist - f)
    if d == 1:
        draft = ask(
            f"Một vật đặt trước thấu kính hội tụ có tiêu cự {f} cm, cách thấu kính {num(dist)} cm. "
            f"Ảnh thật cách thấu kính bao nhiêu?",
            image,
            "cm",
            ["m"],
            "1/f = 1/d + 1/d'",
        )
        draft.data["figure"] = lens_figure(f, dist, None)
        return draft
    h = rng.choice([1, 2, 3, 4])
    draft = ask(
        f"Một vật cao {h} cm đặt vuông góc với trục chính của thấu kính hội tụ tiêu cự {f} cm, cách thấu kính {num(dist)} cm. "
        f"Tính chiều cao của ảnh.",
        h * image / dist,
        "cm",
        ["mm"],
        "1/f = 1/d + 1/d', h'/h = d'/d",
    )
    draft.data["figure"] = lens_figure(f, dist, f"{h} cm")
    return draft


# ---------------------------------------------------------------- lớp 10


@gen("p10.uniform_acceleration")
def _(rng, d):
    if d == 1:
        v0, a, t = rng.choice([0, 2, 5, 10]), rng.choice([1, 2, 3]), rng.choice([2, 4, 5, 10])
        return ask(
            f"Một xe bắt đầu tăng tốc từ {v0} m/s với gia tốc {a} m/s². Tính vận tốc của xe sau {t} s.",
            v0 + a * t,
            "m/s",
            ["km/h"],
            "v = v0 + a.t",
        )
    if d == 2:
        v0_kmh, v_kmh, t = rng.choice([(36, 72), (18, 54), (0, 36), (54, 90)]) + (rng.choice([5, 10, 20]),)
        return ask(
            f"Một ô tô tăng tốc đều từ {v0_kmh} km/h lên {v_kmh} km/h trong {t} s. Tính gia tốc của ô tô.",
            R((v_kmh - v0_kmh) * 10, 36) / t,
            "m/s²",
            [],
            "a = (v − v0) : t (đổi km/h ra m/s)",
        )
    v0, a = rng.choice([10, 15, 20]), -rng.choice([1, 2, 4, 5])
    return ask(
        f"Một ô tô đang chạy với vận tốc {v0} m/s thì hãm phanh, chuyển động chậm dần đều với gia tốc có độ lớn "
        f"{-a} m/s². Tính quãng đường ô tô đi được cho đến khi dừng lại.",
        R(-(v0**2), 2 * a),
        "m",
        [],
        "v² − v0² = 2.a.s",
    )


@gen("p10.free_fall")
def _(rng, d):
    if d == 1:
        t = rng.choice([1, 2, 3, 4])
        return ask(
            f"Một vật rơi tự do từ trạng thái nghỉ. Lấy g = 10 m/s². Tính quãng đường vật rơi trong {t} s đầu.",
            R(G * t * t, 2),
            "m",
            [],
            "s = ½.g.t²",
        )
    if d == 2:
        h = rng.choice([5, 20, 45, 80, 125])
        return ask(
            f"Thả một vật rơi tự do từ độ cao {h} m. Lấy g = 10 m/s². Tính thời gian rơi của vật.",
            sp.sqrt(R(2 * h, G)),
            "s",
            [],
            "h = ½.g.t²",
        )
    h = rng.choice([5, 20, 45, 80, 30, 50])
    return ask(
        f"Thả một vật rơi tự do từ độ cao {h} m. Lấy g = 10 m/s². Tính vận tốc của vật ngay khi chạm đất.",
        sp.sqrt(2 * G * h),
        "m/s",
        ["km/h"],
        "v² = 2.g.h",
    )


@gen("p10.newton_second_law")
def _(rng, d):
    if d == 1:
        m, a = rng.choice([2, 5, 10, 50]), rng.choice([1, 2, 3, 4])
        return ask(
            f"Một vật khối lượng {m} kg chuyển động với gia tốc {a} m/s². Tính hợp lực tác dụng lên vật.",
            m * a,
            "N",
            [],
            "F = m.a",
        )
    if d == 2:
        F, g = rng.choice([2, 3, 5, 6]), rng.choice([200, 250, 500])
        return ask(
            f"Một lực {F} N tác dụng vào vật khối lượng {g} g. Tính gia tốc của vật.",
            R(F * 1000, g),
            "m/s²",
            [],
            "a = F : m (đổi g ra kg)",
        )
    m, v, t = rng.choice([1000, 1500, 2000]), rng.choice([10, 15, 20]), rng.choice([5, 10, 20])
    return ask(
        f"Một ô tô khối lượng {num(m)} kg tăng tốc đều từ nghỉ lên {v} m/s trong {t} s. Tính hợp lực tác dụng lên ô tô.",
        R(m * v, t),
        "N",
        ["kN"],
        "a = v : t, F = m.a",
    )


@gen("p10.friction")
def _(rng, d):
    mu = R(rng.choice([1, 2, 3, 4, 5]), 10)
    m = rng.choice([2, 5, 10, 20, 50])
    if d == 1:
        return ask(
            f"Một vật khối lượng {m} kg trượt trên mặt sàn nằm ngang, hệ số ma sát trượt {num(mu)}. Lấy g = 10 m/s². "
            f"Tính độ lớn lực ma sát trượt.",
            mu * m * G,
            "N",
            [],
            "Fms = μ.N = μ.m.g",
        )
    F = rng.choice([20, 30, 50, 100, 150])
    if F <= mu * m * G:
        raise Reject
    if d == 2:
        return ask(
            f"Kéo một vật khối lượng {m} kg trên sàn nằm ngang bằng lực {F} N theo phương ngang. Hệ số ma sát trượt "
            f"{num(mu)}, g = 10 m/s². Tính gia tốc của vật.",
            (F - mu * m * G) / m,
            "m/s²",
            [],
            "F − Fms = m.a",
        )
    v0 = rng.choice([4, 6, 8, 10])
    return ask(
        f"Một vật trượt trên sàn nằm ngang với vận tốc ban đầu {v0} m/s rồi dừng lại do ma sát. Hệ số ma sát trượt "
        f"{num(mu)}, g = 10 m/s². Tính quãng đường vật trượt được.",
        R(v0 * v0, 2) / (mu * G),
        "m",
        [],
        "a = −μ.g, v² − v0² = 2.a.s",
    )


@gen("p10.momentum")
def _(rng, d):
    if d == 1:
        m, v = rng.choice([2, 5, 10, 60]), rng.choice([2, 3, 5, 10])
        return ask(
            f"Tính động lượng của một vật khối lượng {m} kg chuyển động với vận tốc {v} m/s.",
            m * v,
            "kg.m/s",
            [],
            "p = m.v",
        )
    if d == 2:
        g, v_kmh = rng.choice([50, 100, 200, 400]), rng.choice([36, 72, 108])
        return ask(
            f"Một quả bóng khối lượng {g} g bay với tốc độ {v_kmh} km/h. Tính độ lớn động lượng của quả bóng.",
            R(g, 1000) * R(v_kmh * 10, 36),
            "kg.m/s",
            [],
            "p = m.v (đổi đơn vị)",
        )
    m1, v1, m2 = rng.choice([1, 2, 3, 4]), rng.choice([2, 3, 4, 6]), rng.choice([1, 2, 3, 4])
    return ask(
        f"Vật 1 khối lượng {m1} kg chuyển động với vận tốc {v1} m/s tới va chạm mềm với vật 2 khối lượng {m2} kg đang đứng yên. "
        f"Sau va chạm hai vật dính vào nhau. Tính vận tốc của hai vật ngay sau va chạm.",
        R(m1 * v1, m1 + m2),
        "m/s",
        [],
        "m1.v1 = (m1 + m2).v",
    )


@gen("p10.energy_conservation")
def _(rng, d):
    h = rng.choice([5, 20, 45, 80, 3, 10])
    if d <= 2:
        return ask(
            f"Một vật trượt không ma sát từ đỉnh một mặt dốc cao {h} m, vận tốc ban đầu bằng 0. Lấy g = 10 m/s². "
            f"Tính vận tốc của vật ở chân dốc.",
            sp.sqrt(2 * G * h),
            "m/s",
            [],
            "m.g.h = ½.m.v²",
        )
    v0 = rng.choice([10, 20, 30])
    return ask(
        f"Ném một vật thẳng đứng lên trên với vận tốc {v0} m/s, bỏ qua sức cản không khí, g = 10 m/s². "
        f"Tính độ cao cực đại vật đạt được so với điểm ném.",
        R(v0 * v0, 2 * G),
        "m",
        [],
        "½.m.v0² = m.g.h",
    )


@gen("p10.circular_motion")
def _(rng, d):
    if d == 1:
        v, r = rng.choice([2, 4, 5, 10]), rng.choice([1, 2, 4, 5])
        return ask(
            f"Một vật chuyển động tròn đều với tốc độ {v} m/s trên đường tròn bán kính {r} m. Tính gia tốc hướng tâm.",
            R(v * v, r),
            "m/s²",
            [],
            "aht = v² : r",
        )
    if d == 2:
        T, r = rng.choice([2, 4, 5, 10]), R(rng.choice([2, 5, 10]), 10)
        return ask(
            f"Một điểm trên vành bánh xe bán kính {num(r)} m quay đều với chu kì {T} s. Tính tốc độ của điểm đó.",
            2 * sp.pi * r / T,
            "m/s",
            [],
            "v = 2πr : T",
        )
    rpm = rng.choice([30, 60, 120, 300])
    return ask(
        f"Một quạt quay đều {rpm} vòng/phút. Tính tốc độ góc của quạt theo rad/s.",
        2 * sp.pi * rpm / 60,
        "rad/s",
        [],
        "ω = 2π.n (n tính theo vòng/giây)",
    )


# ---------------------------------------------------------------- lớp 11


@gen("p11.harmonic_oscillation")
def _(rng, d):
    if d == 1:
        T = R(rng.choice([2, 4, 5, 10, 20]), 10)
        return ask(
            f"Một vật dao động điều hòa với chu kì {num(T)} s. Tính tần số dao động.",
            1 / T,
            "Hz",
            [],
            "f = 1 : T",
        )
    if d == 2:
        n, t = rng.choice([10, 20, 30, 50]), rng.choice([5, 10, 20])
        return ask(
            f"Một vật thực hiện {n} dao động toàn phần trong {t} s. Tính chu kì dao động.",
            R(t, n),
            "s",
            [],
            "T = t : n",
        )
    A, f = rng.choice([2, 4, 5, 10]), rng.choice([1, 2, 5])
    return ask(
        f"Một vật dao động điều hòa với biên độ {A} cm và tần số {f} Hz. Tính tốc độ cực đại của vật theo cm/s.",
        2 * sp.pi * f * A,
        "cm/s",
        ["m/s"],
        "vmax = ω.A = 2πf.A",
    )


@gen("p11.spring_pendulum")
def _(rng, d):
    if d <= 2:
        m = R(rng.choice([100, 200, 250, 400, 500]), 1000) if d == 2 else rng.choice([1, 2, 4])
        k = rng.choice([40, 50, 100, 160])
        mass = f"{num(m * 1000)} g" if d == 2 else f"{m} kg"
        return ask(
            f"Một con lắc lò xo gồm vật nặng {mass} gắn vào lò xo có độ cứng {k} N/m. Tính chu kì dao động.",
            2 * sp.pi * sp.sqrt(sp.Rational(m) / k),
            "s",
            [],
            "T = 2π.√(m/k)",
        )
    l_cm = rng.choice([25, 64, 100, 160])
    return ask(
        f"Một con lắc đơn có chiều dài dây {l_cm} cm dao động nhỏ tại nơi có g = 9,8 m/s². Tính chu kì dao động.",
        2 * sp.pi * sp.sqrt(R(l_cm, 100) / R(98, 10)),
        "s",
        [],
        "T = 2π.√(l/g)",
    )


@gen("p11.waves")
def _(rng, d):
    if d == 1:
        lam, f = R(rng.choice([2, 5, 10, 20]), 10), rng.choice([2, 5, 10, 50])
        return ask(
            f"Một sóng có bước sóng {num(lam)} m, tần số {f} Hz. Tính tốc độ truyền sóng.",
            lam * f,
            "m/s",
            [],
            "v = λ.f",
        )
    if d == 2:
        v, f = rng.choice([340, 1500]), rng.choice([170, 440, 500, 1000])
        return ask(
            f"Âm có tần số {f} Hz truyền với tốc độ {v} m/s. Tính bước sóng theo cm.",
            R(v * 100, f),
            "cm",
            ["m"],
            "λ = v : f",
        )
    n, x = rng.choice([5, 6, 10]), rng.choice([2, 3, 4])
    t = rng.choice([4, 5, 10])
    return ask(
        f"Một người quan sát thấy một cánh hoa nhô lên {n + 1} lần trong {t} s, khoảng cách giữa hai đỉnh sóng liên tiếp "
        f"là {x} m. Tính tốc độ truyền sóng trên mặt nước.",
        R(x * n, t),
        "m/s",
        [],
        "T = t : n, v = λ : T",
    )


K_COULOMB = 9 * 10**9


@gen("p11.coulomb")
def _(rng, d):
    q1, q2 = rng.choice([1, 2, 3, 4, 5]), rng.choice([1, 2, 4, 6])
    r_cm = rng.choice([3, 5, 10, 20, 30])
    if d <= 2:
        unit_q = "µC" if d == 1 else "nC"
        scale = R(1, 10**6) if d == 1 else R(1, 10**9)
        return ask(
            f"Hai điện tích điểm q1 = {q1} {unit_q} và q2 = {q2} {unit_q} đặt cách nhau {r_cm} cm trong chân không. "
            f"Tính độ lớn lực tương tác giữa chúng (k = 9.10^9 N.m²/C²).",
            K_COULOMB * q1 * q2 * scale**2 / R(r_cm, 100) ** 2,
            "N",
            [],
            "F = k.|q1.q2| : r²",
        )
    F_ratio = rng.choice([4, 9, 16])
    return ask(
        f"Hai điện tích điểm đặt cách nhau {r_cm} cm. Muốn lực tương tác giữa chúng tăng {F_ratio} lần thì phải đặt chúng "
        f"cách nhau bao nhiêu?",
        R(r_cm, 1) / sp.sqrt(F_ratio),
        "cm",
        [],
        "F tỉ lệ nghịch với r²",
    )


@gen("p11.electric_field")
def _(rng, d):
    q, r_cm = rng.choice([1, 2, 4, 5]), rng.choice([3, 10, 20, 30])
    if d <= 2:
        unit_q, scale = ("nC", R(1, 10**9)) if d == 1 else ("µC", R(1, 10**6))
        return ask(
            f"Tính độ lớn cường độ điện trường do điện tích điểm Q = {q} {unit_q} gây ra tại điểm cách nó {r_cm} cm trong "
            f"chân không (k = 9.10^9 N.m²/C²).",
            K_COULOMB * q * scale / R(r_cm, 100) ** 2,
            "V/m",
            ["N/C"],
            "E = k.|Q| : r²",
        )
    E, nC = rng.choice([1000, 2000, 5000, 10000]), rng.choice([2, 4, 5, 10])
    return ask(
        f"Một điện tích q = {nC} nC đặt trong điện trường đều có cường độ {num(E)} V/m. Tính độ lớn lực điện tác dụng lên q.",
        E * R(nC, 10**9),
        "N",
        [],
        "F = |q|.E",
    )


@gen("p11.capacitor")
def _(rng, d):
    C, U = rng.choice([2, 5, 10, 20, 50]), rng.choice([6, 12, 50, 100])
    if d == 1:
        return ask(
            f"Một tụ điện có điện dung {C} µF được nối vào hiệu điện thế {U} V. Tính điện tích của tụ.",
            C * U * R(1, 10**6),
            "C",
            ["µC"],
            "Q = C.U",
        )
    if d == 2:
        return ask(
            f"Một tụ điện có điện dung {C} µF được nối vào hiệu điện thế {U} V. Tính năng lượng điện trường trong tụ.",
            R(1, 2) * C * R(1, 10**6) * U * U,
            "J",
            ["mJ"],
            "W = ½.C.U²",
        )
    Q_uC = C * U
    return ask(
        f"Một tụ điện tích được {Q_uC} µC khi nối vào hiệu điện thế {U} V. Tính điện dung của tụ.",
        C * R(1, 10**6),
        "F",
        ["µF", "nF"],
        "C = Q : U",
    )


@gen("p11.emf_circuit")
def _(rng, d):
    E, r = rng.choice([6, 9, 12, 24]), rng.choice([1, 2])
    Rn = rng.choice([2, 4, 5, 10, 11])
    if d == 1:
        return ask(
            f"Một nguồn điện có suất điện động {E} V, điện trở trong {r} Ω, mắc với điện trở ngoài {Rn} Ω. "
            f"Tính cường độ dòng điện trong mạch.",
            R(E, Rn + r),
            "A",
            ["mA"],
            "I = E : (R + r)",
        )
    if d == 2:
        return ask(
            f"Một nguồn điện có suất điện động {E} V, điện trở trong {r} Ω, mắc với điện trở ngoài {Rn} Ω. "
            f"Tính hiệu điện thế giữa hai cực của nguồn.",
            R(E * Rn, Rn + r),
            "V",
            [],
            "I = E : (R + r), U = I.R",
        )
    I = R(E, Rn + r)
    return ask(
        f"Một nguồn điện có suất điện động {E} V, điện trở trong {r} Ω, mắc với điện trở ngoài {Rn} Ω. "
        f"Tính công suất tiêu thụ ở mạch ngoài.",
        I * I * Rn,
        "W",
        [],
        "I = E : (R + r), P = I².R",
    )


# ---------------------------------------------------------------- lớp 12

WATER_C = 4200


@gen("p12.heat")
def _(rng, d):
    if d == 1:
        m, dt = rng.choice([1, 2, 3, 5]), rng.choice([10, 20, 30, 50, 80])
        return ask(
            f"Tính nhiệt lượng cần cung cấp để đun nóng {m} kg nước tăng thêm {dt} °C. Nhiệt dung riêng của nước "
            f"{num(WATER_C)} J/kg.K.",
            m * WATER_C * dt,
            "J",
            ["kJ"],
            "Q = m.c.Δt",
        )
    if d == 2:
        L, t0 = rng.choice([1, 2, R(3, 2)]), rng.choice([20, 25, 30])
        return ask(
            f"Đun {num(L)} lít nước từ {t0} °C đến khi sôi (100 °C). Tính nhiệt lượng nước thu vào theo kJ. "
            f"Khối lượng riêng của nước 1 kg/lít, nhiệt dung riêng {num(WATER_C)} J/kg.K.",
            sp.Rational(L) * WATER_C * (100 - t0) / 1000,
            "kJ",
            ["J"],
            "Q = m.c.Δt",
        )
    m1, t1, m2, t2 = (
        rng.choice([1, 2]),
        rng.choice([80, 90, 100]),
        rng.choice([1, 2, 3]),
        rng.choice([20, 25, 30]),
    )
    return ask(
        f"Đổ {m1} kg nước ở {t1} °C vào {m2} kg nước ở {t2} °C. Bỏ qua trao đổi nhiệt với bình và môi trường. "
        f"Tính nhiệt độ khi cân bằng nhiệt.",
        R(m1 * t1 + m2 * t2, m1 + m2),
        "°C",
        [],
        "m1.c.(t1 − t) = m2.c.(t − t2)",
    )


@gen("p12.ideal_gas")
def _(rng, d):
    if d == 1:
        p1, V1, V2 = rng.choice([1, 2, 3]), rng.choice([4, 6, 10, 12]), rng.choice([2, 3, 5])
        return ask(
            f"Một lượng khí ở nhiệt độ không đổi có áp suất {p1} atm, thể tích {V1} lít. Nén khí đến thể tích {V2} lít. "
            f"Tính áp suất của khí.",
            R(p1 * V1, V2),
            "atm",
            ["Pa"],
            "p1.V1 = p2.V2",
        )
    if d == 2:
        V1, t1, t2 = rng.choice([2, 3, 6]), rng.choice([27, 127]), rng.choice([127, 327, 227])
        if t2 <= t1:
            raise Reject
        return ask(
            f"Một lượng khí có thể tích {V1} lít ở {t1} °C. Đun nóng đẳng áp đến {t2} °C. Tính thể tích khí lúc sau.",
            R(V1 * (t2 + 273), t1 + 273),
            "L",
            ["mL", "m³"],
            "V1/T1 = V2/T2 (T = t + 273)",
        )
    p1, V1, T1 = rng.choice([1, 2]), rng.choice([10, 20, 30]), 300
    p2, T2 = rng.choice([2, 3, 4]), rng.choice([400, 450, 600])
    return ask(
        f"Một lượng khí có áp suất {p1} atm, thể tích {V1} lít, nhiệt độ {T1} K. Biến đổi đến áp suất {p2} atm và "
        f"nhiệt độ {T2} K. Tính thể tích lúc sau.",
        R(p1 * V1 * T2, T1 * p2),
        "L",
        ["mL"],
        "p1.V1/T1 = p2.V2/T2",
    )


@gen("p12.magnetic_force")
def _(rng, d):
    B, I = R(rng.choice([1, 2, 5]), 100) if d > 1 else R(rng.choice([1, 2, 5]), 10), rng.choice([2, 4, 5, 10])
    l_cm = rng.choice([10, 20, 50]) if d > 1 else None
    if d == 1:
        l = rng.choice([1, 2, R(1, 2)])
        return ask(
            f"Một đoạn dây dẫn dài {num(l)} m có dòng điện {I} A đặt vuông góc với đường sức của từ trường đều "
            f"B = {num(B)} T. Tính độ lớn lực từ tác dụng lên đoạn dây.",
            B * I * l,
            "N",
            [],
            "F = B.I.l",
        )
    angle = 90 if d == 2 else rng.choice([30, 150])
    return ask(
        f"Một đoạn dây dẫn dài {l_cm} cm có dòng điện {I} A đặt trong từ trường đều B = {num(B)} T, hợp với đường sức "
        f"góc {angle}°. Tính độ lớn lực từ tác dụng lên đoạn dây.",
        B * I * R(l_cm, 100) * sp.sin(sp.rad(angle)),
        "N",
        ["mN"],
        "F = B.I.l.sin α",
    )


@gen("p12.induction")
def _(rng, d):
    B, cm2 = R(rng.choice([1, 2, 4, 5]), 10), rng.choice([20, 50, 100, 200])
    S = R(cm2, 10**4)
    if d == 1:
        return ask(
            f"Một khung dây phẳng diện tích {cm2} cm² đặt trong từ trường đều B = {num(B)} T, mặt khung vuông góc với "
            f"đường sức từ. Tính từ thông qua khung.",
            B * S,
            "Wb",
            ["mWb"],
            "Φ = B.S.cos α",
        )
    N, t = rng.choice([1, 10, 50, 100]), R(rng.choice([1, 2, 5]), 100)
    if d == 2:
        return ask(
            f"Một khung dây gồm {N} vòng, diện tích mỗi vòng {cm2} cm², đặt vuông góc với đường sức của từ trường đều "
            f"B = {num(B)} T. Trong {num(t)} s, từ trường giảm đều về 0. Tính độ lớn suất điện động cảm ứng.",
            N * B * S / t,
            "V",
            ["mV"],
            "e = N.|ΔΦ| : Δt",
        )
    Rk = rng.choice([1, 2, 5, 10])
    return ask(
        f"Một khung dây gồm {N} vòng, diện tích mỗi vòng {cm2} cm², điện trở {Rk} Ω, đặt vuông góc với đường sức của "
        f"từ trường đều B = {num(B)} T. Trong {num(t)} s, từ trường giảm đều về 0. Tính cường độ dòng điện cảm ứng.",
        N * B * S / t / Rk,
        "A",
        ["mA"],
        "e = N.|ΔΦ| : Δt, I = e : R",
    )


@gen("p12.radioactive_decay")
def _(rng, d):
    T = rng.choice([2, 5, 8, 10, 30])
    k = rng.choice([1, 2, 3, 4])
    if d == 1:
        N0 = rng.choice([8, 16, 32, 64]) * 10
        return ask(
            f"Một mẫu chất phóng xạ có chu kì bán rã {T} ngày, ban đầu có {N0} g. Sau {k * T} ngày còn lại bao nhiêu gam?",
            R(N0, 2**k),
            "g",
            ["mg", "kg"],
            "m = m0 : 2^(t/T)",
        )
    if d == 2:
        m0 = rng.choice([100, 200, 400])
        return ask(
            f"Một mẫu chất phóng xạ ban đầu có {m0} g, chu kì bán rã {T} giờ. Sau {k * T} giờ, khối lượng đã bị phân rã "
            f"là bao nhiêu?",
            m0 - R(m0, 2**k),
            "g",
            ["mg"],
            "Δm = m0.(1 − 2^(−t/T))",
        )
    ratio = 2**k
    t = k * T
    return ask(
        f"Sau {t} ngày, khối lượng một chất phóng xạ giảm còn 1/{ratio} so với ban đầu. Tính chu kì bán rã của chất đó.",
        T,
        "ngày",
        ["giờ"],
        "m = m0 : 2^(t/T)",
    )
