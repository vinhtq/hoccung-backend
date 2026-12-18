"""Chemistry question generators, one per skill in curriculum/chemistry.yaml (plan §4.5, Phase 2).

Same contract as the maths and physics generators: seeded, the key computed from the question's
own numbers, every key graded by the real grader before a question is shown. Most answers are
quantities (g, mol, L, M, %, kJ: graded with Pint, see gen_physics); pH, hoá trị, số oxi hoá and
tổng hệ số are numbers; formulas are a choice of four.

Amounts are drawn so that the keys come out exact wherever the textbook would: an "extent" ξ of a
few hundredths of a mol, times whole coefficients and molar masses, times 24,79 L/mol. Rounding
is asked for only where the chemistry itself gives a long decimal (percentages, Kc, Faraday).

Conventions (new textbooks): Cl = 35,5; N_A = 6,022.10^23; 24,79 L/mol at điều kiện chuẩn
(25 °C, 1 bar); air is 20 % oxygen by volume; F = 96 500 C/mol. Formulas are written with Unicode
subscripts (H₂SO₄), which read the same in the app and in the teachers' review files.
"""

import math
import random
import re
from collections import Counter

import sympy as sp

from app.learning.gen_physics import ROUND_NOTE, _terminating, num
from app.learning.gen_physics import ask as _ask
from app.learning.generators import Draft, Reject, dec_str, gen, number

R = sp.Rational
V_MOL = R(2479, 100)  # L/mol at điều kiện chuẩn
N_A = R(6022, 1000) * sp.Integer(10) ** 23
FARADAY = 96500

MASS = {
    "H": 1, "He": 4, "Li": 7, "C": 12, "N": 14, "O": 16, "F": 19, "Ne": 20, "Na": 23, "Mg": 24,
    "Al": 27, "Si": 28, "P": 31, "S": 32, "Cl": R(71, 2), "Ar": 40, "K": 39, "Ca": 40, "Cr": 52,
    "Mn": 55, "Fe": 56, "Ni": 59, "Cu": 64, "Zn": 65, "Br": 80, "Ag": 108, "I": 127, "Ba": 137,
    "Pb": 207,
}  # fmt: skip
# Atomic number and Vietnamese name (IUPAC names, as the 2018 textbooks use them).
ELEMENTS = {
    "H": (1, "hydrogen"), "He": (2, "helium"), "Li": (3, "lithium"), "Be": (4, "beryllium"),
    "B": (5, "boron"), "C": (6, "carbon"), "N": (7, "nitrogen"), "O": (8, "oxygen"),
    "F": (9, "fluorine"), "Ne": (10, "neon"), "Na": (11, "sodium"), "Mg": (12, "magnesium"),
    "Al": (13, "aluminium"), "Si": (14, "silicon"), "P": (15, "phosphorus"), "S": (16, "sulfur"),
    "Cl": (17, "chlorine"), "Ar": (18, "argon"), "K": (19, "potassium"), "Ca": (20, "calcium"),
    "Fe": (26, "iron"), "Cu": (29, "copper"), "Zn": (30, "zinc"),
}  # fmt: skip
MASS_NUMBER = {"H": 1, "He": 4, "Li": 7, "Be": 9, "B": 11, "C": 12, "N": 14, "O": 16, "F": 19,
               "Ne": 20, "Na": 23, "Mg": 24, "Al": 27, "Si": 28, "P": 31, "S": 32, "Cl": 35,
               "Ar": 40, "K": 39, "Ca": 40, "Fe": 56, "Cu": 64, "Zn": 65}  # fmt: skip

CHEM_UNITS = ["g", "mol", "L", "mL", "M", "%", "g/mol", "kJ"]


CHEM_FORMAT = "Viết số kèm đơn vị, ví dụ 0,25 mol; 2,479 L; 0,5 M hoặc 12,5 %."


def ask(prompt: str, value, unit: str, units: list[str], formula: str) -> Draft:
    """gen_physics.ask with chemistry examples in the answer-format hint."""
    draft = _ask(prompt, value, unit, units, formula)
    draft.data["answer_format"] = CHEM_FORMAT
    return draft


# ---------------------------------------------------------------- formulas


_SUB = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
_SUP = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")


def f(formula: str) -> str:
    """'Fe2(SO4)3' → 'Fe₂(SO₄)₃', 'CuSO4.5H2O' → 'CuSO₄·5H₂O'."""
    s = re.sub(r"(?<=[A-Za-z)])(\d+)", lambda m: m[1].translate(_SUB), formula)
    return s.replace(".", "·")


def sup(n: int) -> str:
    return str(n).translate(_SUP)


def ion(formula: str, charge: int) -> str:
    sign = "+" if charge > 0 else "-"
    mag = "" if abs(charge) == 1 else str(abs(charge))
    return f(formula) + (mag + sign).translate(_SUP)


_TOKEN = re.compile(r"[A-Z][a-z]?|\(|\)|\d+")


def counts(formula: str) -> Counter:
    """Atoms in a formula: 'Fe2(SO4)3' → {Fe: 2, S: 3, O: 12}; hydrates with '.'."""
    total: Counter = Counter()
    for part in formula.split("."):
        m = re.match(r"^(\d+)(.*)$", part)
        mult, body = (int(m[1]), m[2]) if m else (1, part)
        tokens = _TOKEN.findall(body)
        stack: list[Counter] = [Counter()]
        i = 0
        while i < len(tokens):
            t = tokens[i]
            nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
            k, step = (int(nxt), 2) if nxt.isdigit() else (1, 1)
            if t == "(":
                stack.append(Counter())
                step = 1
            elif t == ")":
                for e, c in stack.pop().items():
                    stack[-1][e] += c * k
            elif t.isdigit():
                raise ValueError(f"bad formula {formula!r}")
            else:
                stack[-1][t] += k
            i += step
        for e, c in stack[0].items():
            total[e] += c * mult
    return total


def M(formula: str) -> sp.Rational:
    return sum((MASS[e] * c for e, c in counts(formula).items()), sp.Integer(0))


def given(*formulas: str) -> str:
    """'(Cho H = 1; O = 16.)' for the elements in these formulas, in order of appearance."""
    seen: list[str] = []
    for fm in formulas:
        for e in _TOKEN.findall(fm):
            if e[0].isalpha() and e not in seen:
                seen.append(e)
    return " (Cho " + "; ".join(f"{e} = {dec_str(sp.Rational(MASS[e]))}" for e in seen) + ".)"


def numeric(prompt: str, value, formula: str, places: int = 2) -> Draft:
    """A plain-number answer; rounded to `places` decimals (and said so) when it doesn't terminate."""
    if isinstance(value, float):
        raise TypeError("pass exact numbers (int / Rational), not floats")
    v = sp.sympify(value)
    if v.is_Rational and _terminating(v):
        return Draft(prompt, "number", number(v, decimal=True), {"formula": formula})
    r = sp.Rational(str(round(float(v), places)))
    note = ROUND_NOTE if places == 2 else f" (Làm tròn đến {places} chữ số sau dấu phẩy.)"
    tol = 0.5 * 10**-places + 1e-9
    return Draft(prompt + note, "number", number(r, decimal=True, tol=tol), {"formula": formula})


def choose(prompt: str, right: str, wrong: list[str], rng: random.Random, formula: str) -> Draft:
    options = list(dict.fromkeys([right, *wrong]))
    if len(options) < 4:
        raise Reject
    options = [right, *rng.sample(options[1:], 3)]
    rng.shuffle(options)
    i = options.index(right)
    return Draft(
        prompt,
        "choice",
        {"index": i, "display": str(i), "tex": right},
        {"choices": options, "formula": formula},
    )


def n_str(x) -> str:
    """A number in a question: decimal comma, and a real minus sign (−0,44)."""
    return dec_str(sp.Rational(x)).replace("-", "−")


def xi(rng: random.Random, lo: int = 1, hi: int = 10, den: int = 20) -> sp.Rational:
    """A reaction extent of a few hundredths of a mol: every amount it gives stays exact."""
    return R(rng.randint(lo, hi), den)


# ---------------------------------------------------------------- equations

Side = list[tuple[int, str]]
Equation = tuple[Side, Side]


def eq(text: str) -> Equation:
    """'2 H2 + O2 -> 2 H2O' → ([(2, 'H2'), (1, 'O2')], [(2, 'H2O')])."""
    left, right = text.split("->")

    def side(s: str) -> Side:
        out = []
        for term in s.split(" + "):
            parts = term.split()
            out.append((int(parts[0]), parts[1]) if len(parts) == 2 else (1, parts[0]))
        return out

    return side(left), side(right)


def eq_text(e: Equation, balanced: bool = True, arrow: str = "→") -> str:
    def side(s: Side) -> str:
        return " + ".join((f"{c}" if balanced and c > 1 else "") + f(x) for c, x in s)

    return f"{side(e[0])} {arrow} {side(e[1])}"


def is_balanced(e: Equation) -> bool:
    left: Counter = Counter()
    right: Counter = Counter()
    for c, x in e[0]:
        for el, k in counts(x).items():
            left[el] += c * k
    for c, x in e[1]:
        for el, k in counts(x).items():
            right[el] += c * k
    return left == right


def coef(e: Equation, formula: str) -> int:
    for c, x in e[0] + e[1]:
        if x == formula:
            return c
    raise KeyError(formula)


GASES = {
    "H2",
    "O2",
    "CO2",
    "SO2",
    "Cl2",
    "N2",
    "NH3",
    "CH4",
    "C2H4",
    "C2H2",
    "C3H8",
    "C4H10",
    "NO",
    "NO2",
    "CO",
}

# Reactions for the stoichiometry skills: (equation, conditions shown in the question).
REACTIONS = [
    eq("2 H2 + O2 -> 2 H2O"),
    eq("C + O2 -> CO2"),
    eq("S + O2 -> SO2"),
    eq("4 P + 5 O2 -> 2 P2O5"),
    eq("2 Mg + O2 -> 2 MgO"),
    eq("4 Al + 3 O2 -> 2 Al2O3"),
    eq("3 Fe + 2 O2 -> Fe3O4"),
    eq("2 KClO3 -> 2 KCl + 3 O2"),
    eq("2 KMnO4 -> K2MnO4 + MnO2 + O2"),
    eq("CaCO3 -> CaO + CO2"),
    eq("Zn + 2 HCl -> ZnCl2 + H2"),
    eq("Mg + 2 HCl -> MgCl2 + H2"),
    eq("Fe + 2 HCl -> FeCl2 + H2"),
    eq("2 Al + 6 HCl -> 2 AlCl3 + 3 H2"),
    eq("2 Al + 3 H2SO4 -> Al2(SO4)3 + 3 H2"),
    eq("CuO + H2 -> Cu + H2O"),
    eq("Fe2O3 + 3 CO -> 2 Fe + 3 CO2"),
    eq("NaOH + HCl -> NaCl + H2O"),
    eq("2 NaOH + H2SO4 -> Na2SO4 + 2 H2O"),
    eq("BaCl2 + H2SO4 -> BaSO4 + 2 HCl"),
    eq("CuSO4 + 2 NaOH -> Cu(OH)2 + Na2SO4"),
    eq("2 Fe(OH)3 -> Fe2O3 + 3 H2O"),
    eq("CH4 + 2 O2 -> CO2 + 2 H2O"),
    eq("C2H4 + 3 O2 -> 2 CO2 + 2 H2O"),
    eq("2 C2H2 + 5 O2 -> 4 CO2 + 2 H2O"),
    eq("C3H8 + 5 O2 -> 3 CO2 + 4 H2O"),
    eq("2 Na + 2 H2O -> 2 NaOH + H2"),
    eq("Fe + CuSO4 -> FeSO4 + Cu"),
    eq("Na2CO3 + 2 HCl -> 2 NaCl + CO2 + H2O"),
    eq("CaCO3 + 2 HCl -> CaCl2 + CO2 + H2O"),
    eq("Fe + S -> FeS"),
]

# Redox reactions, balanced (c10.redox_balance): (equation, harder?).
REDOX = [
    (eq("2 Al + 3 Cl2 -> 2 AlCl3"), False),
    (eq("MnO2 + 4 HCl -> MnCl2 + Cl2 + 2 H2O"), False),
    (eq("Cu + 4 HNO3 -> Cu(NO3)2 + 2 NO2 + 2 H2O"), False),
    (eq("Cu + 2 H2SO4 -> CuSO4 + SO2 + 2 H2O"), False),
    (eq("Fe2O3 + 3 CO -> 2 Fe + 3 CO2"), False),
    (eq("2 H2S + 3 O2 -> 2 SO2 + 2 H2O"), False),
    (eq("4 NH3 + 5 O2 -> 4 NO + 6 H2O"), False),
    (eq("3 Cu + 8 HNO3 -> 3 Cu(NO3)2 + 2 NO + 4 H2O"), True),
    (eq("2 Fe + 6 H2SO4 -> Fe2(SO4)3 + 3 SO2 + 6 H2O"), True),
    (eq("2 KMnO4 + 16 HCl -> 2 KCl + 2 MnCl2 + 5 Cl2 + 8 H2O"), True),
    (eq("K2Cr2O7 + 14 HCl -> 2 KCl + 2 CrCl3 + 3 Cl2 + 7 H2O"), True),
    (eq("8 Al + 30 HNO3 -> 8 Al(NO3)3 + 3 N2O + 15 H2O"), True),
    (eq("4 Zn + 10 HNO3 -> 4 Zn(NO3)2 + NH4NO3 + 3 H2O"), True),
    (eq("3 Mg + 8 HNO3 -> 3 Mg(NO3)2 + 2 NO + 4 H2O"), True),
    (eq("10 FeSO4 + 2 KMnO4 + 8 H2SO4 -> 5 Fe2(SO4)3 + K2SO4 + 2 MnSO4 + 8 H2O"), True),
]


def amount_text(formula: str, n: sp.Rational, as_gas: bool) -> str:
    if as_gas:
        return f"{n_str(n * V_MOL)} L khí {f(formula)} (ở điều kiện chuẩn)"
    return f"{n_str(n * M(formula))} g {f(formula)}"


# ---------------------------------------------------------------- lớp 7


@gen("c7.atom_structure")
def _(rng, d):
    sym = rng.choice(list(MASS_NUMBER))
    z, name = ELEMENTS[sym]
    a = MASS_NUMBER[sym]
    n = a - z
    if d == 1:
        what = rng.choice(["electron", "neutron", "khối"])
        if what == "electron":
            return numeric(
                f"Nguyên tử {name} ({sym}) có {z} proton trong hạt nhân. Nguyên tử này có bao nhiêu electron?",
                z,
                "Nguyên tử trung hoà điện: số electron = số proton",
            )
        if what == "neutron":
            return numeric(
                f"Nguyên tử {name} ({sym}) có {z} proton và số khối là {a}. Hạt nhân có bao nhiêu neutron?",
                n,
                "Số neutron = số khối − số proton",
            )
        return numeric(
            f"Hạt nhân nguyên tử {name} ({sym}) có {z} proton và {n} neutron. Số khối của nguyên tử là bao nhiêu?",
            a,
            "Số khối = số proton + số neutron",
        )
    if d == 2:
        return numeric(
            f"Nguyên tử {name} có tổng số proton, neutron và electron là {2 * z + n}; số neutron là {n}. "
            "Nguyên tử này có bao nhiêu proton?",
            z,
            "Tổng số hạt = 2p + n (vì số electron = số proton)",
        )
    diff = 2 * z - n
    if diff <= 0:
        raise Reject
    return numeric(
        f"Nguyên tử X có tổng số hạt proton, neutron và electron là {2 * z + n}, trong đó số hạt mang điện "
        f"nhiều hơn số hạt không mang điện là {diff}. Số proton của X là bao nhiêu?",
        z,
        "2p + n = tổng; 2p − n = hiệu ⇒ p = (tổng + hiệu) : 4",
    )


EASY_MOLECULES = ["H2O", "CO2", "O2", "NH3", "CH4", "HCl", "NaCl", "SO2", "MgO", "CaO", "N2", "Cl2"]
MID_MOLECULES = ["H2SO4", "HNO3", "CaCO3", "Na2CO3", "Al2O3", "Fe2O3", "KMnO4", "C2H5OH", "C6H12O6", "NaOH"]
HARD_MOLECULES = [
    "Ca(OH)2",
    "Al2(SO4)3",
    "Fe2(SO4)3",
    "Ca3(PO4)2",
    "Cu(NO3)2",
    "CuSO4.5H2O",
    "Mg(NO3)2",
    "Fe(OH)3",
]


@gen("c7.molecular_mass")
def _(rng, d):
    fm = rng.choice([EASY_MOLECULES, MID_MOLECULES, HARD_MOLECULES][d - 1])
    if d < 3:
        return ask(
            f"Tính khối lượng phân tử của {f(fm)}." + given(fm),
            M(fm),
            "amu",
            ["đvC"],
            "Khối lượng phân tử = tổng khối lượng các nguyên tử trong phân tử",
        )
    return ask(
        f"Tính khối lượng phân tử của {f(fm)}." + given(fm),
        M(fm),
        "amu",
        ["đvC"],
        "Nhân khối lượng cả nhóm trong ngoặc (hoặc phân tử nước kết tinh) với chỉ số",
    )


# (element, valence) and (group, valence) for hoá trị and lập công thức.
METALS = [("Na", 1), ("K", 1), ("Ag", 1), ("Mg", 2), ("Ca", 2), ("Ba", 2), ("Zn", 2), ("Cu", 2),
          ("Fe", 2), ("Fe", 3), ("Al", 3)]  # fmt: skip
NONMETAL_OXIDES = [("C", 4), ("S", 4), ("S", 6), ("N", 5), ("N", 4), ("P", 5), ("N", 2), ("C", 2)]
ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI"}
GROUPS = {"O": 2, "Cl": 1, "OH": 1, "NO3": 1, "SO4": 2, "CO3": 2, "PO4": 3}


def build(el: str, a: int, group: str, b: int) -> str:
    def sub(k: int) -> str:
        return "" if k == 1 else str(k)

    g = (
        f"({group})"
        if b > 1 and (len(re.findall(r"[A-Z]", group)) > 1 or any(ch.isdigit() for ch in group))
        else group
    )
    return f"{el}{sub(a)}{g}{sub(b)}"


def formula_from(el: str, v: int, group: str) -> tuple[str, int, int]:
    w = GROUPS[group]
    lcm = v * w // math.gcd(v, w)
    a, b = lcm // v, lcm // w
    return build(el, a, group, b), a, b


@gen("c7.valence")
def _(rng, d):
    if d == 1:
        el, v = rng.choice(METALS + NONMETAL_OXIDES)
        group = "O"
    elif d == 2:
        el, v = rng.choice(METALS)
        group = rng.choice(["Cl", "OH", "NO3"])
    else:
        el, v = rng.choice([m for m in METALS if m[1] >= 2])
        group = rng.choice(["SO4", "PO4", "CO3"])
    fm, a, b = formula_from(el, v, group)
    w = ROMAN[GROUPS[group]]
    known = f"{group} có hoá trị {w}" if group in ("O", "Cl") else f"nhóm {f(group)} có hoá trị {w}"
    return numeric(
        f"Trong hợp chất {f(fm)}, {known}. Tính hoá trị của {el} (viết bằng số, ví dụ 3).",
        v,
        "a·x = b·y: hoá trị × chỉ số của nguyên tố = hoá trị × chỉ số của nhóm còn lại",
    )


@gen("c7.formula_from_valence")
def _(rng, d):
    if d == 1:
        el, v = rng.choice(METALS + NONMETAL_OXIDES)
        group = "O"
    elif d == 2:
        el, v = rng.choice(METALS)
        group = rng.choice(["Cl", "OH", "NO3"])
    else:
        el, v = rng.choice([m for m in METALS if m[1] >= 2])
        group = rng.choice(["SO4", "PO4", "CO3"])
    right, a, b = formula_from(el, v, group)
    g = GROUPS[group]
    shapes = [(b, a), (1, 1), (v, g), (1, v), (g, 1), (1, 2), (2, 1), (1, 3), (3, 1), (2, 3), (3, 2)]
    wrong = [build(el, x, group, y) for x, y in shapes]
    wrong = [f(w) for w in wrong if f(w) != f(right) and counts(w) != counts(right)]
    what = (
        "oxygen (hoá trị II)"
        if group == "O"
        else f"{'nguyên tố' if group == 'Cl' else 'nhóm'} {f(group)} (hoá trị {ROMAN[GROUPS[group]]})"
    )
    return choose(
        f"Chọn công thức hoá học đúng của hợp chất tạo bởi {el} (hoá trị {ROMAN[v]}) và {what}.",
        f(right),
        wrong,
        rng,
        "Quy tắc hoá trị: chỉ số tỉ lệ nghịch với hoá trị (lấy bội chung nhỏ nhất)",
    )


@gen("c7.percent_by_mass")
def _(rng, d):
    pools = [
        [
            ("H2O", "O"),
            ("CO2", "C"),
            ("SO2", "S"),
            ("CH4", "H"),
            ("MgO", "Mg"),
            ("NaCl", "Na"),
            ("CaO", "Ca"),
        ],
        [
            ("H2SO4", "S"),
            ("CaCO3", "Ca"),
            ("Fe2O3", "Fe"),
            ("NH4NO3", "N"),
            ("CuSO4", "Cu"),
            ("KMnO4", "Mn"),
            ("Al2O3", "Al"),
            ("CO(NH2)2", "N"),
        ],
        [
            ("Ca3(PO4)2", "P"),
            ("Al2(SO4)3", "O"),
            ("Fe3O4", "Fe"),
            ("C6H12O6", "C"),
            ("(NH4)2SO4", "N"),
            ("CuSO4.5H2O", "Cu"),
            ("Fe(OH)3", "Fe"),
        ],
    ]
    fm, el = rng.choice(pools[d - 1])
    share = MASS[el] * counts(fm)[el] / M(fm) * 100
    return ask(
        f"Tính phần trăm khối lượng của nguyên tố {el} trong hợp chất {f(fm)}." + given(fm),
        share,
        "%",
        [],
        "%X = (khối lượng X trong 1 phân tử : khối lượng phân tử) × 100%",
    )


# ---------------------------------------------------------------- lớp 8


MOLE_SUBSTANCES = [
    "H2O",
    "CO2",
    "NaCl",
    "Fe",
    "Cu",
    "Al",
    "CaCO3",
    "NaOH",
    "H2SO4",
    "Mg",
    "O2",
    "Zn",
    "KMnO4",
    "Fe2O3",
    "CuSO4",
]


@gen("c8.mole_mass")
def _(rng, d):
    fm = rng.choice(MOLE_SUBSTANCES)
    n = xi(rng, 1, 40, 20)
    m = n * M(fm)
    if d == 1:
        return ask(f"Tính số mol có trong {n_str(m)} g {f(fm)}." + given(fm), n, "mol", ["g"], "n = m : M")
    if d == 2:
        return ask(
            f"Tính khối lượng của {n_str(n)} mol {f(fm)}." + given(fm), m, "g", ["kg", "mol"], "m = n · M"
        )
    return ask(
        f"{n_str(n)} mol một chất có khối lượng {n_str(m)} g. Tính khối lượng mol của chất đó.",
        M(fm),
        "g/mol",
        ["g", "mol"],
        "M = m : n",
    )


@gen("c8.mole_particles")
def _(rng, d):
    fm, word = rng.choice(
        [
            ("Fe", "nguyên tử"),
            ("Cu", "nguyên tử"),
            ("Al", "nguyên tử"),
            ("Na", "nguyên tử"),
            ("H2O", "phân tử"),
            ("CO2", "phân tử"),
            ("O2", "phân tử"),
            ("NaCl", "phân tử"),
        ]
    )
    nt = "N_A = 6,022.10^23"
    if d == 1:
        n = R(rng.randint(1, 30), 10)
        return ask(
            f"Tính số {word} {f(fm)} có trong {n_str(n)} mol {f(fm)}. (Cho {nt}.)",
            n * N_A,
            word,
            ["mol"],
            "N = n · N_A",
        )
    if d == 2:
        n = R(rng.randint(1, 30), 10)
        return ask(
            f"Một lượng {f(fm)} chứa {num(n * N_A)} {word}. Tính số mol {f(fm)}. (Cho {nt}.)",
            n,
            "mol",
            [word],
            "n = N : N_A",
        )
    n = xi(rng, 1, 20, 10)
    return ask(
        f"Tính số {word} có trong {n_str(n * M(fm))} g {f(fm)}." + given(fm)[:-2] + f"; {nt}.)",
        n * N_A,
        word,
        ["mol", "g"],
        "n = m : M, rồi N = n · N_A",
    )


GAS_LIST = ["H2", "O2", "CO2", "N2", "SO2", "CH4", "NH3", "Cl2", "C2H4"]


@gen("c8.gas_volume")
def _(rng, d):
    fm = rng.choice(GAS_LIST)
    n = xi(rng, 1, 40, 20)
    cond = "ở điều kiện chuẩn (25 °C, 1 bar)"
    if d == 1:
        return ask(
            f"Tính thể tích của {n_str(n)} mol khí {f(fm)} {cond}.",
            n * V_MOL,
            "L",
            ["mL", "mol"],
            "V = n · 24,79",
        )
    if d == 2:
        return ask(
            f"Tính thể tích của {n_str(n * M(fm))} g khí {f(fm)} {cond}." + given(fm),
            n * V_MOL,
            "L",
            ["mL", "mol"],
            "n = m : M, rồi V = n · 24,79",
        )
    return ask(
        f"Tính khối lượng của {n_str(n * V_MOL)} L khí {f(fm)} {cond}." + given(fm),
        n * M(fm),
        "g",
        ["mol", "L"],
        "n = V : 24,79, rồi m = n · M",
    )


@gen("c8.gas_density")
def _(rng, d):
    if d == 1:
        a, b = rng.sample(["H2", "O2", "CO2", "N2", "SO2", "CH4", "NH3", "Cl2", "He"], 2)
        return numeric(
            f"Tính tỉ khối của khí {f(a)} đối với khí {f(b)}." + given(a, b),
            M(a) / M(b),
            "d(A/B) = M_A : M_B",
        )
    if d == 2:
        a = rng.choice(["CO2", "SO2", "CH4", "NH3", "Cl2", "C2H2", "C3H8", "O2"])
        return numeric(
            f"Tính tỉ khối của khí {f(a)} đối với không khí (lấy M không khí = 29 g/mol)." + given(a),
            M(a) / 29,
            "d(A/kk) = M_A : 29",
        )
    a = rng.choice(["CO2", "SO2", "CH4", "NH3", "C2H6", "C3H8", "C4H10", "O2", "NO2", "C2H4"])
    ref, mref = rng.choice([("H2", 2), ("He", 4), ("O2", 32)])
    return ask(
        f"Khí X có tỉ khối đối với khí {f(ref)} là {n_str(M(a) / mref)}. Tính khối lượng mol của X."
        + given(ref),
        M(a),
        "g/mol",
        ["g"],
        "M_X = d · M_chuẩn",
    )


@gen("c8.conservation_of_mass")
def _(rng, d):
    if d == 1:
        e = rng.choice([REACTIONS[9], REACTIONS[29], REACTIONS[30], REACTIONS[27], REACTIONS[18]])
        k = xi(rng, 1, 10, 10)
        species = e[0] + e[1]
        masses = {x: c * k * M(x) for c, x in species}
        hidden = rng.choice([x for _, x in species])
        known = ", ".join(f"{n_str(masses[x])} g {f(x)}" for _, x in species if x != hidden)
        return ask(
            f"Cho phản ứng: {eq_text(e)}. Biết khối lượng các chất tham gia và tạo thành gồm {known}. "
            f"Tính khối lượng {f(hidden)}.",
            masses[hidden],
            "g",
            ["kg"],
            "Tổng khối lượng các chất tham gia = tổng khối lượng các chất sản phẩm",
        )
    if d == 2:
        metal, oxide = rng.choice(
            [("Mg", "MgO"), ("Al", "Al2O3"), ("Cu", "CuO"), ("Zn", "ZnO"), ("Fe", "Fe3O4")]
        )
        k = xi(rng, 2, 20, 20)
        n_metal = k * counts(oxide)[metal]
        n_o = k * counts(oxide)["O"]
        return ask(
            f"Đốt cháy hoàn toàn {n_str(n_metal * MASS[metal])} g {metal} trong khí oxygen, thu được "
            f"{n_str(n_metal * MASS[metal] + n_o * 16)} g {f(oxide)}. Tính khối lượng oxygen đã phản ứng.",
            n_o * 16,
            "g",
            ["kg"],
            "m_oxygen = m_oxide − m_kim loại",
        )
    metal, salt, v = rng.choice(
        [("Mg", "MgCl2", 2), ("Zn", "ZnCl2", 2), ("Fe", "FeCl2", 2), ("Al", "AlCl3", 3)]
    )
    n_h2 = xi(rng, 1, 10, 20) * (3 if v == 3 else 1)
    n_metal = n_h2 * 2 / v
    m_metal = n_metal * MASS[metal]
    m_hcl = 2 * n_h2 * M("HCl")
    return ask(
        f"Cho {n_str(m_metal)} g {metal} tác dụng vừa đủ với dung dịch chứa {n_str(m_hcl)} g HCl, thu được muối "
        f"{f(salt)} và {n_str(n_h2 * V_MOL)} L khí H₂ (ở điều kiện chuẩn). Tính khối lượng muối thu được."
        + given("H"),
        m_metal + m_hcl - n_h2 * 2,
        "g",
        ["kg"],
        "n_H₂ = V : 24,79; m_muối = m_kim loại + m_HCl − m_H₂",
    )


@gen("c8.balance_equation")
def _(rng, d):
    pool = [e for e in REACTIONS if sum(c for c, _ in e[0] + e[1]) <= (5 if d == 1 else 9 if d == 2 else 20)]
    if d == 3:
        pool = [e for e in REACTIONS if sum(c for c, _ in e[0] + e[1]) >= 7]
    e = rng.choice(pool)
    total = sum(c for c, _ in e[0] + e[1])
    if total == len(e[0]) + len(e[1]):
        raise Reject  # nothing to balance
    if d == 1:
        target = rng.choice([x for c, x in e[0] + e[1] if c > 1] or [e[1][0][1]])
        return numeric(
            f"Cân bằng phương trình hoá học: {eq_text(e, balanced=False)}. "
            f"Với các hệ số là số nguyên tối giản, hệ số của {f(target)} là bao nhiêu?",
            coef(e, target),
            "Số nguyên tử mỗi nguyên tố ở hai vế phải bằng nhau",
        )
    return numeric(
        f"Cân bằng phương trình hoá học: {eq_text(e, balanced=False)}. "
        "Tính tổng các hệ số (số nguyên tối giản) của phương trình.",
        total,
        f"Phương trình đã cân bằng: {eq_text(e)}",
    )


def _stoich(rng, e: Equation, given_f: str, asked_f: str, given_gas: bool, asked_gas: bool) -> Draft:
    k = xi(rng, 1, 10, 20)
    n_given = coef(e, given_f) * k
    n_asked = coef(e, asked_f) * k
    made = any(x == asked_f for _, x in e[1])
    from_given = "tạo thành" if any(x == given_f for _, x in e[1]) else "phản ứng hết"
    prompt = (
        f"Cho phản ứng: {eq_text(e)}. Biết có {amount_text(given_f, n_given, given_gas)} {from_given}. Tính "
        + (f"thể tích khí {f(asked_f)} (ở điều kiện chuẩn)" if asked_gas else f"khối lượng {f(asked_f)}")
        + (" tạo thành." if made else " đã phản ứng.")
    )
    needs = [x for x in (given_f if not given_gas else "", asked_f if not asked_gas else "") if x]
    if needs:
        prompt += given(*needs)
    steps = (
        f"n_{given_f} = {'V : 24,79' if given_gas else 'm : M'}; "
        f"n_{asked_f} = n_{given_f} × {coef(e, asked_f)}/{coef(e, given_f)}; "
        + ("V = n · 24,79" if asked_gas else "m = n · M")
    )
    if asked_gas:
        return ask(prompt, n_asked * V_MOL, "L", ["mL", "g", "mol"], steps)
    return ask(prompt, n_asked * M(asked_f), "g", ["kg", "mol", "L"], steps)


def _species(e: Equation, solid_only: bool) -> list[str]:
    out = [x for _, x in e[0] + e[1] if x not in GASES or not solid_only]
    return [x for x in out if x != "H2O"]


@gen("c8.stoich_mass")
def _(rng, d):
    e = rng.choice(REACTIONS)
    sol = [x for x in _species(e, True)]
    if len(sol) < 2:
        raise Reject
    a, b = rng.sample(sol, 2)
    if d == 1 and coef(e, a) != coef(e, b):
        raise Reject
    if d == 3 and not (any(x == b for _, x in e[0]) and any(x == a for _, x in e[1])):
        raise Reject  # backwards: from a product to what must be used
    return _stoich(rng, e, a, b, False, False)


@gen("c8.stoich_gas")
def _(rng, d):
    e = rng.choice(REACTIONS)
    gases = [x for _, x in e[0] + e[1] if x in GASES]
    solids = _species(e, True)
    if not gases or not solids:
        raise Reject
    g, s = rng.choice(gases), rng.choice(solids)
    if d == 1 and coef(e, g) != coef(e, s):
        raise Reject
    if d == 3:
        return _stoich(rng, e, g, s, True, False)
    return _stoich(rng, e, s, g, False, True)


LIMITING = [eq("Zn + 2 HCl -> ZnCl2 + H2"), eq("Fe + S -> FeS"), eq("Mg + 2 HCl -> MgCl2 + H2"),
            eq("CuO + H2 -> Cu + H2O"), eq("NaOH + HCl -> NaCl + H2O"), eq("BaCl2 + H2SO4 -> BaSO4 + 2 HCl"),
            eq("Fe + CuSO4 -> FeSO4 + Cu"), eq("2 NaOH + H2SO4 -> Na2SO4 + 2 H2O"), eq("4 P + 5 O2 -> 2 P2O5")]  # fmt: skip


@gen("c8.limiting_reagent")
def _(rng, d):
    e = rng.choice(LIMITING)
    (ca, a), (cb, b) = e[0]
    ka, kb = xi(rng, 1, 10, 20), xi(rng, 1, 10, 20)
    if ka == kb:
        raise Reject
    na, nb = ca * ka, cb * kb
    stuff = f"{amount_text(a, na, a in GASES)} và {amount_text(b, nb, b in GASES)}"
    k = min(ka, kb)
    if d == 1:
        excess = a if ka > kb else b
        return choose(
            f"Cho {stuff} phản ứng với nhau theo phương trình {eq_text(e)}. Chất nào còn dư sau phản ứng?"
            + given(a, b),
            f(excess),
            [f(b if excess == a else a), "Cả hai chất đều hết", "Không xác định được"],
            rng,
            "So sánh n_A : hệ số A với n_B : hệ số B; tỉ số lớn hơn là chất dư",
        )
    if d == 2:
        prod = next(x for _, x in e[1] if x != "H2O" and x not in GASES)
        return ask(
            f"Cho {stuff} phản ứng hoàn toàn theo phương trình {eq_text(e)}. Tính khối lượng {f(prod)} thu được."
            + given(a, b, prod),
            coef(e, prod) * k * M(prod),
            "g",
            ["mol"],
            "Tính theo chất phản ứng hết (tỉ số n : hệ số nhỏ hơn)",
        )
    excess, ce, ke = (a, ca, ka) if ka > kb else (b, cb, kb)
    left = ce * (ke - k)
    if excess in GASES:
        return ask(
            f"Cho {stuff} phản ứng hoàn toàn theo phương trình {eq_text(e)}. Tính thể tích khí {f(excess)} "
            "còn dư (ở điều kiện chuẩn)." + given(a, b),
            left * V_MOL,
            "L",
            ["mL", "mol"],
            "n dư = n ban đầu − n phản ứng (tính theo chất hết)",
        )
    return ask(
        f"Cho {stuff} phản ứng hoàn toàn theo phương trình {eq_text(e)}. Tính khối lượng {f(excess)} còn dư."
        + given(a, b),
        left * M(excess),
        "g",
        ["mol"],
        "n dư = n ban đầu − n phản ứng (tính theo chất hết)",
    )


@gen("c8.reaction_yield")
def _(rng, d):
    h = rng.choice([50, 60, 70, 75, 80, 85, 90, 95])
    if d == 1:
        theory = rng.randint(4, 60) * 5
        actual = R(theory * h, 100)
        return ask(
            f"Theo tính toán lí thuyết, một phản ứng tạo ra {theory} g sản phẩm, nhưng thực tế chỉ thu được "
            f"{n_str(actual)} g. Tính hiệu suất phản ứng.",
            h,
            "%",
            [],
            "H = m_thực tế : m_lí thuyết × 100%",
        )
    e, src, prod = rng.choice(
        [
            (REACTIONS[9], "CaCO3", "CaO"),
            (REACTIONS[21], "Fe(OH)3", "Fe2O3"),
            (REACTIONS[16], "Fe2O3", "Fe"),
            (REACTIONS[15], "CuO", "Cu"),
        ]
    )
    k = xi(rng, 1, 10, 10)
    m_src = coef(e, src) * k * M(src)
    m_theory = coef(e, prod) * k * M(prod)
    if d == 2:
        return ask(
            f"Từ {n_str(m_src)} g {f(src)}, theo phản ứng {eq_text(e)}, thu được {n_str(m_theory * h / 100)} g "
            f"{f(prod)}. Tính hiệu suất phản ứng." + given(src, prod),
            h,
            "%",
            [],
            "m_lí thuyết theo phương trình, rồi H = m_thực tế : m_lí thuyết × 100%",
        )
    return ask(
        f"Cho {n_str(m_src)} g {f(src)} phản ứng theo phương trình {eq_text(e)} với hiệu suất {h}%. "
        f"Tính khối lượng {f(prod)} thu được." + given(src, prod),
        m_theory * h / 100,
        "g",
        ["kg"],
        "m_thực tế = m_lí thuyết × H : 100",
    )


SALTS_S = [("NaCl", 36), ("KNO3", 32), ("CuSO4", 20), ("KCl", 34), ("NaNO3", 88), ("Na2CO3", 22), ("KBr", 65)]


@gen("c8.solubility")
def _(rng, d):
    salt, s = rng.choice(SALTS_S)
    t = 25
    if d == 1:
        water = rng.choice([50, 150, 200, 250, 300, 400, 500])
        return ask(
            f"Ở {t} °C, hoà tan tối đa {n_str(R(s * water, 100))} g {f(salt)} vào {water} g nước thì được dung dịch "
            f"bão hoà. Tính độ tan của {f(salt)} ở nhiệt độ đó (số gam chất tan trong 100 g nước).",
            s,
            "g",
            [],
            "S = m_chất tan : m_nước × 100",
        )
    if d == 2:
        water = rng.choice([50, 75, 150, 200, 250, 350])
        return ask(
            f"Độ tan của {f(salt)} ở {t} °C là {s} g. Tính khối lượng {f(salt)} tối đa tan được trong {water} g nước "
            "ở nhiệt độ đó.",
            R(s * water, 100),
            "g",
            ["kg"],
            "m_chất tan = S × m_nước : 100",
        )
    return ask(
        f"Độ tan của {f(salt)} ở {t} °C là {s} g. Tính nồng độ phần trăm của dung dịch {f(salt)} bão hoà ở nhiệt "
        "độ đó.",
        R(s * 100, 100 + s),
        "%",
        [],
        "C% = S : (100 + S) × 100%",
    )


@gen("c8.mass_concentration")
def _(rng, d):
    salt = rng.choice(["NaCl", "KCl", "CuSO4", "NaOH", "KNO3", "đường"])
    name = salt if salt == "đường" else f(salt)
    c = rng.choice([4, 5, 8, 10, 12, 15, 16, 20, 25])
    m_dd = rng.choice([50, 80, 100, 150, 200, 250, 300, 400, 500])
    m_ct = R(c * m_dd, 100)
    if d == 1:
        return ask(
            f"Hoà tan {n_str(m_ct)} g {name} vào nước được {m_dd} g dung dịch. Tính nồng độ phần trăm của dung dịch.",
            c,
            "%",
            [],
            "C% = m_ct : m_dd × 100%",
        )
    if d == 2:
        return ask(
            f"Hoà tan {n_str(m_ct)} g {name} vào {n_str(m_dd - m_ct)} g nước. Tính nồng độ phần trăm của dung dịch.",
            c,
            "%",
            [],
            "m_dd = m_ct + m_nước; C% = m_ct : m_dd × 100%",
        )
    return ask(
        f"Tính khối lượng nước cần dùng để pha {m_dd} g dung dịch {name} {c}% từ {name} và nước.",
        m_dd - m_ct,
        "g",
        ["kg"],
        "m_ct = C% × m_dd : 100; m_nước = m_dd − m_ct",
    )


@gen("c8.molar_concentration")
def _(rng, d):
    fm = rng.choice(["NaOH", "NaCl", "KOH", "CuSO4", "HCl", "H2SO4", "KNO3", "Na2CO3"])
    c = rng.choice([R(1, 10), R(1, 5), R(1, 4), R(1, 2), 1, R(3, 2), 2])
    v_ml = rng.choice([100, 200, 250, 400, 500, 800])
    n = c * R(v_ml, 1000)
    if d == 1:
        return ask(
            f"Hoà tan {n_str(n)} mol {f(fm)} vào nước được {n_str(R(v_ml, 1000))} L dung dịch. "
            "Tính nồng độ mol của dung dịch.",
            c,
            "M",
            ["mol/L"],
            "C_M = n : V (V tính bằng lít)",
        )
    if d == 2:
        return ask(
            f"Hoà tan {n_str(n * M(fm))} g {f(fm)} vào nước được {v_ml} mL dung dịch. Tính nồng độ mol của dung dịch."
            + given(fm),
            c,
            "M",
            ["mol/L"],
            "n = m : M; đổi mL sang L; C_M = n : V",
        )
    return ask(
        f"Cần bao nhiêu gam {f(fm)} để pha {v_ml} mL dung dịch {f(fm)} {n_str(c)} M?" + given(fm),
        n * M(fm),
        "g",
        ["mol"],
        "n = C_M · V; m = n · M",
    )


@gen("c8.dilution_mixing")
def _(rng, d):
    if d == 1:
        c1 = rng.choice([1, 2, 3, 4])
        v1 = rng.choice([50, 100, 150, 200, 250])
        c2 = rng.choice([x for x in (R(1, 2), R(1, 4), R(1, 5), R(1, 10), 1) if x < c1])
        v2 = sp.Integer(c1 * v1) / c2
        return ask(
            f"Cần thêm bao nhiêu mL nước vào {v1} mL dung dịch NaCl {c1} M để được dung dịch NaCl {n_str(c2)} M?",
            v2 - v1,
            "mL",
            ["L"],
            "C₁V₁ = C₂V₂; V_nước = V₂ − V₁",
        )
    if d == 2:
        c1 = rng.choice([20, 25, 30, 40])
        c2 = rng.choice([x for x in (5, 8, 10, 12, 15) if x < c1])
        m1 = rng.choice([60, 80, 100, 120, 150, 200])
        m2 = R(m1 * c1, c2)
        return ask(
            f"Cần thêm bao nhiêu gam nước vào {m1} g dung dịch NaOH {c1}% để được dung dịch NaOH {c2}%?",
            m2 - m1,
            "g",
            ["kg"],
            "m_ct không đổi: m₁·C₁ = m₂·C₂; m_nước = m₂ − m₁",
        )
    c1, c2 = rng.sample([R(1, 10), R(1, 5), R(1, 2), 1, R(3, 2), 2], 2)
    v1, v2 = rng.sample([100, 150, 200, 250, 300, 400], 2)
    return ask(
        f"Trộn {v1} mL dung dịch HCl {n_str(c1)} M với {v2} mL dung dịch HCl {n_str(c2)} M. Tính nồng độ mol của "
        "dung dịch thu được (coi thể tích dung dịch bằng tổng hai thể tích).",
        (c1 * v1 + c2 * v2) / sp.Integer(v1 + v2),
        "M",
        ["mol/L"],
        "C = (C₁V₁ + C₂V₂) : (V₁ + V₂)",
    )


# ---------------------------------------------------------------- lớp 9

ACID_METALS = {"Mg": ("MgCl2", 2), "Zn": ("ZnCl2", 2), "Fe": ("FeCl2", 2), "Al": ("AlCl3", 3)}


@gen("c9.metal_acid")
def _(rng, d):
    if d < 3:
        metal = rng.choice(["Mg", "Zn", "Fe"] if d == 1 else ["Al", "Mg", "Fe"])
        salt, v = ACID_METALS[metal]
        k = xi(rng, 1, 10, 20)
        n_metal = 2 * k if v == 3 else k
        n_h2 = n_metal * v / 2
        e = eq(f"2 Al + 6 HCl -> 2 {salt} + 3 H2") if v == 3 else eq(f"{metal} + 2 HCl -> {salt} + H2")
        if d == 1:
            return ask(
                f"Cho {n_str(n_metal * MASS[metal])} g {metal} tác dụng hết với dung dịch HCl. Tính thể tích khí H₂ "
                f"thu được ở điều kiện chuẩn." + given(metal),
                n_h2 * V_MOL,
                "L",
                ["mL", "mol"],
                f"{eq_text(e)}; V = n_H₂ · 24,79",
            )
        return ask(
            f"Để thu được {n_str(n_h2 * V_MOL)} L khí H₂ (ở điều kiện chuẩn) cần cho bao nhiêu gam {metal} tác dụng "
            "với dung dịch HCl dư?" + given(metal),
            n_metal * MASS[metal],
            "g",
            ["mol"],
            f"{eq_text(e)}; n_kim loại theo tỉ lệ phương trình",
        )
    metal = rng.choice(["Mg", "Zn", "Fe", "Ca"])
    k = xi(rng, 1, 10, 20)
    return choose(
        f"Hoà tan hoàn toàn {n_str(k * MASS[metal])} g một kim loại R (hoá trị II) bằng dung dịch HCl dư, thu được "
        f"{n_str(k * V_MOL)} L khí H₂ (ở điều kiện chuẩn). R là kim loại nào? (Cho Mg = 24; Ca = 40; Fe = 56; "
        "Zn = 65; Cu = 64.)",
        metal,
        [m for m in ["Mg", "Zn", "Fe", "Ca", "Cu"] if m != metal],
        rng,
        "n_R = n_H₂ = V : 24,79; M_R = m : n",
    )


@gen("c9.mixture_percent")
def _(rng, d):
    if d == 1:
        a = xi(rng, 1, 10, 20)  # Fe
        m_cu = R(rng.randint(2, 40) * 8, 10)
        total = a * 56 + m_cu
        return ask(
            f"Cho {n_str(total)} g hỗn hợp Fe và Cu vào dung dịch HCl dư, thu được {n_str(a * V_MOL)} L khí H₂ "
            "(ở điều kiện chuẩn). Tính phần trăm khối lượng Fe trong hỗn hợp. (Cho Fe = 56; Cu = 64.)",
            a * 56 / total * 100,
            "%",
            [],
            "Cu không phản ứng với HCl: n_Fe = n_H₂; %Fe = m_Fe : m_hỗn hợp × 100%",
        )
    pairs = (
        [("Mg", "Fe"), ("Zn", "Fe"), ("Mg", "Zn")] if d == 2 else [("Al", "Mg"), ("Al", "Fe"), ("Al", "Zn")]
    )
    m1, m2 = rng.choice(pairs)
    v1, v2 = ACID_METALS[m1][1], ACID_METALS[m2][1]
    a, b = xi(rng, 1, 8, 20), xi(rng, 1, 8, 20)
    total = a * MASS[m1] + b * MASS[m2]
    n_h2 = a * v1 / 2 + b * v2 / 2
    return ask(
        f"Hoà tan hoàn toàn {n_str(total)} g hỗn hợp {m1} và {m2} bằng dung dịch HCl dư, thu được "
        f"{n_str(n_h2 * V_MOL)} L khí H₂ (ở điều kiện chuẩn). Tính phần trăm khối lượng {m1} trong hỗn hợp."
        + given(m1, m2),
        a * MASS[m1] / total * 100,
        "%",
        [],
        "Gọi x, y là số mol hai kim loại: hệ phương trình theo khối lượng hỗn hợp và số mol H₂",
    )


@gen("c9.alcohol_degree")
def _(rng, d):
    deg = rng.choice([12, 15, 20, 25, 30, 35, 40, 45, 46, 50, 60, 90, 96])
    v = rng.choice([100, 200, 250, 300, 500, 750, 1000])
    if d == 1:
        return ask(
            f"Tính thể tích ethanol nguyên chất có trong {v} mL rượu {deg}°.",
            R(deg * v, 100),
            "mL",
            ["L"],
            "V_ethanol = độ rượu × V_dung dịch : 100",
        )
    if d == 2:
        return numeric(
            f"Hoà tan {n_str(R(deg * v, 100))} mL ethanol nguyên chất vào nước được {v} mL dung dịch. "
            "Tính độ rượu của dung dịch (viết số, ví dụ 40).",
            deg,
            "Độ rượu = V_ethanol : V_dung dịch × 100",
        )
    low = rng.choice([x for x in (10, 12, 15, 20, 25, 30, 40) if x < deg])
    v2 = R(deg * v, low)
    return ask(
        f"Cần thêm bao nhiêu mL nước vào {v} mL rượu {deg}° để được rượu {low}°? (Coi thể tích dung dịch bằng "
        "tổng thể tích rượu và nước.)",
        v2 - v,
        "mL",
        ["L"],
        "V_ethanol không đổi: V₂ = V_ethanol × 100 : độ mới; V_nước = V₂ − V₁",
    )


@gen("c9.hydrocarbon_combustion")
def _(rng, d):
    e = rng.choice([REACTIONS[22], REACTIONS[23], REACTIONS[24]])
    hc = e[0][0][1]
    k = xi(rng, 1, 10, 20)
    n_hc = coef(e, hc) * k
    if d == 1:
        return ask(
            f"Đốt cháy hoàn toàn {n_str(n_hc)} mol {f(hc)}: {eq_text(e)}. Tính thể tích khí CO₂ thu được ở điều kiện "
            "chuẩn.",
            coef(e, "CO2") * k * V_MOL,
            "L",
            ["mL", "mol"],
            "n_CO₂ theo tỉ lệ phương trình; V = n · 24,79",
        )
    if d == 2:
        return ask(
            f"Đốt cháy hoàn toàn {n_str(n_hc * M(hc))} g {f(hc)}. Tính khối lượng nước tạo thành."
            + given(hc, "H2O"),
            coef(e, "H2O") * k * 18,
            "g",
            ["mol"],
            f"{eq_text(e)}; m_H₂O = n · 18",
        )
    v_hc = rng.randint(1, 20) * R(1, 2)
    return ask(
        f"Đốt cháy hoàn toàn {n_str(v_hc)} L khí {f(hc)} cần bao nhiêu lít không khí? (Các thể tích đo ở cùng điều "
        "kiện; oxygen chiếm 20% thể tích không khí.)",
        v_hc * R(coef(e, "O2"), coef(e, hc)) * 5,
        "L",
        ["mL"],
        f"{eq_text(e)}; V_O₂ theo tỉ lệ thể tích; V_không khí = 5 · V_O₂",
    )


# ---------------------------------------------------------------- lớp 10

ISOTOPES = [
    ("Cl", 35, 37),
    ("Cu", 63, 65),
    ("Br", 79, 81),
    ("B", 10, 11),
    ("Li", 6, 7),
    ("Ag", 107, 109),
    ("Ga", 69, 71),
]


@gen("c10.isotope_average")
def _(rng, d):
    el, a1, a2 = rng.choice(ISOTOPES)
    p = rng.randint(10, 90)
    avg = R(a1 * p + a2 * (100 - p), 100)
    if d == 1:
        return numeric(
            f"Nguyên tố {el} có hai đồng vị: {sup(a1)}{el} chiếm {p}% và {sup(a2)}{el} chiếm {100 - p}% số nguyên tử. "
            f"Tính nguyên tử khối trung bình của {el}.",
            avg,
            "A_tb = (A₁·x₁ + A₂·x₂) : 100",
        )
    if d == 2:
        x1, x2, x3 = rng.choice([(79, 10, 11), (78, 11, 11), (80, 10, 10), (75, 12, 13)])
        return numeric(
            f"Magnesium có ba đồng vị: ²⁴Mg ({x1}%), ²⁵Mg ({x2}%) và ²⁶Mg ({x3}%). Tính nguyên tử khối trung bình "
            "của magnesium.",
            R(24 * x1 + 25 * x2 + 26 * x3, 100),
            "A_tb = Σ(A·x) : 100",
        )
    return ask(
        f"Nguyên tố {el} có hai đồng vị là {sup(a1)}{el} và {sup(a2)}{el}; nguyên tử khối trung bình của {el} là "
        f"{n_str(avg)}. Tính phần trăm số nguyên tử của đồng vị {sup(a1)}{el}.",
        p,
        "%",
        [],
        "Gọi x là % của đồng vị thứ nhất: A₁·x + A₂·(100 − x) = 100·A_tb",
    )


def shells(z: int) -> list[int]:
    out, left = [], z
    for cap in (2, 8, 8, 2):
        if left <= 0:
            break
        out.append(min(cap, left))
        left -= cap
    return out


@gen("c10.electron_shells")
def _(rng, d):
    sym = rng.choice([s for s, (z, _) in ELEMENTS.items() if z <= 20 and (d < 3 or s not in ("He",))])
    z, name = ELEMENTS[sym]
    sh = shells(z)
    if d == 1:
        return numeric(
            f"Nguyên tử {name} ({sym}) có Z = {z}. Nguyên tử này có bao nhiêu electron ở lớp ngoài cùng?",
            sh[-1],
            "Xếp electron lần lượt vào các lớp 2, 8, 8, … (với Z ≤ 20)",
        )
    if d == 2:
        return numeric(
            f"Nguyên tố {name} có Z = {z}. Nguyên tố này nằm ở chu kì mấy trong bảng tuần hoàn?",
            len(sh),
            "Số thứ tự chu kì = số lớp electron",
        )
    return numeric(
        f"Nguyên tố {name} có Z = {z}. Nguyên tố này thuộc nhóm A số mấy (viết số, ví dụ 2 cho nhóm IIA)?",
        8 if sh[-1] == 8 else sh[-1],
        "Với nguyên tố nhóm A: số thứ tự nhóm = số electron lớp ngoài cùng",
    )


# Fixed oxidation numbers used to find the unknown one.
FIXED_OX = {"H": 1, "O": -2, "Na": 1, "K": 1, "Ca": 2, "Mg": 2, "Ba": 2, "Al": 3, "F": -1}
OX_NEUTRAL = [("H2SO4", "S"), ("SO2", "S"), ("SO3", "S"), ("H2S", "S"), ("NH3", "N"), ("HNO3", "N"), ("NO2", "N"),
              ("NO", "N"), ("N2O", "N"), ("CO2", "C"), ("CH4", "C"), ("P2O5", "P"), ("H3PO4", "P"), ("Cl2O7", "Cl"),
              ("Fe2O3", "Fe"), ("FeO", "Fe"), ("MnO2", "Mn")]  # fmt: skip
OX_SALTS = [("KMnO4", "Mn"), ("K2Cr2O7", "Cr"), ("KClO3", "Cl"), ("NaClO", "Cl"), ("NaClO4", "Cl"), ("K2MnO4", "Mn"),
            ("Na2SO3", "S"), ("CaCO3", "C"), ("Na2S2O3", "S"), ("K2CrO4", "Cr")]  # fmt: skip
OX_IONS = [("SO4", -2, "S"), ("NO3", -1, "N"), ("NH4", 1, "N"), ("MnO4", -1, "Mn"), ("Cr2O7", -2, "Cr"),
           ("PO4", -3, "P"), ("CO3", -2, "C"), ("ClO3", -1, "Cl"), ("SO3", -2, "S"), ("NO2", -1, "N")]  # fmt: skip


def ox_number(formula: str, charge: int, target: str) -> sp.Rational:
    c = counts(formula)
    rest = sum(FIXED_OX[e] * k for e, k in c.items() if e != target)
    return R(charge - rest, c[target])


@gen("c10.oxidation_number")
def _(rng, d):
    if d == 3:
        fm, charge, el = rng.choice(OX_IONS)
        shown = ion(fm, charge)
    else:
        fm, el = rng.choice(OX_NEUTRAL if d == 1 else OX_SALTS)
        charge, shown = 0, f(fm)
    v = ox_number(fm, charge, el)
    if not v.is_Integer:
        raise Reject
    return numeric(
        f"Xác định số oxi hoá của {el} trong {shown} (viết số có dấu, ví dụ +6 hoặc −2).",
        v,
        "H: +1, O: −2, kim loại nhóm IA: +1, IIA: +2, Al: +3; tổng số oxi hoá bằng điện tích của phân tử/ion",
    )


@gen("c10.redox_balance")
def _(rng, d):
    e, _hard = rng.choice([r for r in REDOX if r[1] == (d == 3)])
    if d == 1:
        ox = rng.choice([x for c, x in e[0] + e[1] if c > 1])
        return numeric(
            f"Cân bằng phản ứng oxi hoá – khử: {eq_text(e, balanced=False)}. Với các hệ số là số nguyên tối giản, "
            f"hệ số của {f(ox)} là bao nhiêu?",
            coef(e, ox),
            f"Phương pháp thăng bằng electron. Phương trình đã cân bằng: {eq_text(e)}",
        )
    return numeric(
        f"Cân bằng phản ứng oxi hoá – khử: {eq_text(e, balanced=False)}. Tính tổng các hệ số (số nguyên tối giản) "
        "của phương trình.",
        sum(c for c, _ in e[0] + e[1]),
        f"Phương pháp thăng bằng electron. Phương trình đã cân bằng: {eq_text(e)}",
    )


DF_H = {"CH4": R(-749, 10), "CO2": R(-3935, 10), "H2O(l)": R(-2858, 10), "H2O(g)": R(-2418, 10),
        "C2H4": R(525, 10), "C2H2": R(2274, 10), "NH3": R(-459, 10), "SO2": R(-2968, 10), "SO3": R(-3957, 10),
        "CaCO3": R(-12069, 10), "CaO": R(-6351, 10), "CO": R(-1105, 10), "Fe2O3": R(-8242, 10),
        "Al2O3": R(-16757, 10), "C2H6": R(-847, 10)}  # fmt: skip
ENTHALPY_RX = [
    ("CaCO3(s) -> CaO(s) + CO2(g)", [(1, "CaCO3")], [(1, "CaO"), (1, "CO2")], False),
    ("CH4(g) + 2O2(g) -> CO2(g) + 2H2O(l)", [(1, "CH4")], [(1, "CO2"), (2, "H2O(l)")], True),
    ("C2H4(g) + 3O2(g) -> 2CO2(g) + 2H2O(l)", [(1, "C2H4")], [(2, "CO2"), (2, "H2O(l)")], True),
    ("2C2H2(g) + 5O2(g) -> 4CO2(g) + 2H2O(l)", [(2, "C2H2")], [(4, "CO2"), (2, "H2O(l)")], True),
    ("2SO2(g) + O2(g) -> 2SO3(g)", [(2, "SO2")], [(2, "SO3")], True),
    ("N2(g) + 3H2(g) -> 2NH3(g)", [], [(2, "NH3")], True),
    ("2CO(g) + O2(g) -> 2CO2(g)", [(2, "CO")], [(2, "CO2")], True),
    ("Fe2O3(s) + 3CO(g) -> 2Fe(s) + 3CO2(g)", [(1, "Fe2O3"), (3, "CO")], [(3, "CO2")], True),
    ("2Al(s) + Fe2O3(s) -> Al2O3(s) + 2Fe(s)", [(1, "Fe2O3")], [(1, "Al2O3")], False),
    ("C2H4(g) + H2(g) -> C2H6(g)", [(1, "C2H4")], [(1, "C2H6")], False),
]


def _rx(text: str) -> str:
    out = re.sub(r"(?<=[A-Za-z)])(\d+)", lambda m: m[1].translate(_SUB), text)
    return out.replace("->", "→")


def _dfh_list(names: list[str]) -> str:
    def label(n: str) -> str:
        sp_, _, state = n.partition("(")
        return f(sp_) + (f"({state}" if state else "")

    return "; ".join(f"{label(n)}: {n_str(DF_H[n])}" for n in names)


@gen("c10.enthalpy_formation")
def _(rng, d):
    pool = [r for r in ENTHALPY_RX if r[3] == (d >= 2)]
    text, left, right, _ = rng.choice(pool)
    dh = sum(c * DF_H[x] for c, x in right) - sum(c * DF_H[x] for c, x in left)
    names = list(dict.fromkeys([x for _, x in left + right]))
    table = f"Enthalpy tạo thành chuẩn (kJ/mol): {_dfh_list(names)}; đơn chất có giá trị 0."
    if d < 3:
        return ask(
            f"Tính biến thiên enthalpy chuẩn của phản ứng: {_rx(text)}. {table}",
            dh,
            "kJ",
            ["J"],
            "Δ_rH° = Σ Δ_fH°(sản phẩm) − Σ Δ_fH°(chất đầu)",
        )
    if not left:
        raise Reject
    fuel_c, fuel = left[0]
    if fuel not in ("CH4", "C2H4", "C2H2", "CO"):
        raise Reject
    k = xi(rng, 1, 10, 10)
    n_fuel = fuel_c * k
    return ask(
        f"Cho phản ứng: {_rx(text)}. {table} Tính nhiệt lượng toả ra khi đốt cháy hoàn toàn "
        f"{n_str(n_fuel * M(fuel))} g {f(fuel)} (trả lời bằng số dương)." + given(fuel),
        -dh * k,
        "kJ",
        ["J"],
        "Tính Δ_rH° cho phương trình, rồi Q = |Δ_rH°| × (số mol : hệ số)",
    )


BOND = {"H–H": 436, "Cl–Cl": 243, "H–Cl": 432, "O=O": 498, "H–O": 467, "C–H": 413, "C–C": 347, "C=C": 614,
        "N≡N": 945, "N–H": 391, "F–F": 159, "H–F": 565, "Br–Br": 193, "H–Br": 366, "I–I": 151, "H–I": 299,
        "C=O": 799, "C–Cl": 339}  # fmt: skip
BOND_RX = [
    ("H2(g) + Cl2(g) -> 2HCl(g)", {"H–H": 1, "Cl–Cl": 1}, {"H–Cl": 2}, 1),
    ("H2(g) + F2(g) -> 2HF(g)", {"H–H": 1, "F–F": 1}, {"H–F": 2}, 1),
    ("H2(g) + Br2(g) -> 2HBr(g)", {"H–H": 1, "Br–Br": 1}, {"H–Br": 2}, 1),
    ("H2(g) + I2(g) -> 2HI(g)", {"H–H": 1, "I–I": 1}, {"H–I": 2}, 1),
    ("N2(g) + 3H2(g) -> 2NH3(g)", {"N≡N": 1, "H–H": 3}, {"N–H": 6}, 2),
    ("2H2(g) + O2(g) -> 2H2O(g)", {"H–H": 2, "O=O": 1}, {"H–O": 4}, 2),
    ("CH4(g) + 2O2(g) -> CO2(g) + 2H2O(g)", {"C–H": 4, "O=O": 2}, {"C=O": 2, "H–O": 4}, 2),
    ("C2H4(g) + H2(g) -> C2H6(g)", {"C=C": 1, "C–H": 4, "H–H": 1}, {"C–C": 1, "C–H": 6}, 2),
    ("CH4(g) + Cl2(g) -> CH3Cl(g) + HCl(g)", {"C–H": 4, "Cl–Cl": 1}, {"C–H": 3, "C–Cl": 1, "H–Cl": 1}, 2),
]


@gen("c10.bond_energy")
def _(rng, d):
    text, broken, formed, level = rng.choice([r for r in BOND_RX if r[3] == (1 if d == 1 else 2)])
    dh = sum(BOND[b] * k for b, k in broken.items()) - sum(BOND[b] * k for b, k in formed.items())
    bonds = list(dict.fromkeys([*broken, *formed]))
    if d < 3:
        table = "; ".join(f"{b}: {BOND[b]}" for b in bonds)
        return ask(
            f"Tính biến thiên enthalpy của phản ứng {_rx(text)} theo năng lượng liên kết (kJ/mol): {table}.",
            dh,
            "kJ",
            ["J"],
            "Δ_rH = Σ E_b(chất đầu) − Σ E_b(sản phẩm)",
        )
    unknown = rng.choice([b for b in formed if formed[b] > 0 and broken.get(b, 0) == 0])
    table = "; ".join(f"{b}: {BOND[b]}" for b in bonds if b != unknown)
    return ask(
        f"Phản ứng {_rx(text)} có Δ_rH = {n_str(dh)} kJ. Biết năng lượng liên kết (kJ/mol): {table}. "
        f"Tính năng lượng của liên kết {unknown} (kJ/mol).",
        BOND[unknown],
        "kJ/mol",
        ["kJ"],
        "Δ_rH = Σ E_b(chất đầu) − Σ E_b(sản phẩm), giải tìm liên kết chưa biết",
    )


@gen("c10.reaction_rate")
def _(rng, d):
    c1 = R(rng.randint(4, 20), 10)
    dc = R(rng.randint(1, int(c1 * 10) - 1), 10)
    t = rng.choice([10, 20, 25, 40, 50, 100, 200])
    if d == 1:
        return ask(
            f"Cho phản ứng A → B. Ban đầu nồng độ chất A là {n_str(c1)} M, sau {t} giây còn {n_str(c1 - dc)} M. "
            "Tính tốc độ trung bình của phản ứng trong khoảng thời gian đó.",
            dc / t,
            "M/s",
            ["mol/(L.s)"],
            "v = −ΔC_A : Δt",
        )
    if d == 2:
        mins = rng.choice([1, 2, 4, 5])
        v = R(rng.randint(1, 9), 10000)
        return ask(
            f"Cho phản ứng 2N₂O₅(g) → 4NO₂(g) + O₂(g). Sau {mins} phút, nồng độ NO₂ tăng thêm {n_str(4 * v * mins * 60)} M. "
            "Tính tốc độ trung bình của phản ứng (theo mol/(L.s)).",
            v,
            "M/s",
            ["mol/(L.s)"],
            "v = (1/4)·ΔC_NO₂ : Δt; đổi phút sang giây",
        )
    v = R(rng.randint(1, 9), 1000)
    t = rng.choice([20, 40, 50, 60, 100])
    if v * t >= c1:
        raise Reject
    return ask(
        f"Cho phản ứng A → B với tốc độ trung bình {n_str(v)} M/s. Ban đầu nồng độ A là {n_str(c1)} M. Tính nồng độ A "
        f"sau {t} giây.",
        c1 - v * t,
        "M",
        ["mol/L"],
        "ΔC = v · Δt; C_sau = C_đầu − ΔC",
    )


@gen("c10.temperature_coefficient")
def _(rng, d):
    gamma = rng.choice([2, 3])
    steps = rng.randint(1, 4)
    t1 = rng.choice([20, 25, 30, 40])
    t2 = t1 + 10 * steps
    if d == 1:
        return numeric(
            f"Hệ số nhiệt độ Van't Hoff của một phản ứng là γ = {gamma}. Khi tăng nhiệt độ từ {t1} °C lên {t2} °C, "
            "tốc độ phản ứng tăng bao nhiêu lần?",
            gamma**steps,
            "v₂ : v₁ = γ^((T₂ − T₁) : 10)",
        )
    if d == 2:
        base = gamma**steps * rng.choice([1, 2, 3, 5])
        options = [x for x in (base, 2 * base) if x <= 300]
        if not options:
            raise Reject
        mins = rng.choice(options)
        return ask(
            f"Ở {t1} °C một phản ứng kết thúc sau {mins} phút. Hệ số nhiệt độ γ = {gamma}. Ở {t2} °C phản ứng kết thúc "
            "sau bao lâu?",
            R(mins, gamma**steps),
            "phút",
            ["giây", "giờ"],
            "t₂ = t₁ : γ^((T₂ − T₁) : 10)",
        )
    return numeric(
        f"Khi tăng nhiệt độ từ {t1} °C lên {t2} °C, tốc độ một phản ứng tăng {gamma**steps} lần. Tính hệ số nhiệt độ "
        "Van't Hoff γ của phản ứng.",
        gamma,
        "γ^((T₂ − T₁) : 10) = v₂ : v₁",
    )


# ---------------------------------------------------------------- lớp 11


@gen("c11.equilibrium_constant")
def _(rng, d):
    def c() -> sp.Rational:
        return R(rng.randint(1, 20), 20)

    if d == 1:
        a, b, p, q = c(), c(), c(), c()
        return numeric(
            f"Cho cân bằng CO(g) + H₂O(g) ⇌ CO₂(g) + H₂(g). Tại trạng thái cân bằng: [CO] = {n_str(a)} M; "
            f"[H₂O] = {n_str(b)} M; [CO₂] = {n_str(p)} M; [H₂] = {n_str(q)} M. Tính hằng số cân bằng K_C.",
            p * q / (a * b),
            "K_C = [CO₂][H₂] : ([CO][H₂O])",
            places=3,
        )
    if d == 2:
        rx = rng.choice(
            [
                ("N₂O₄(g) ⇌ 2NO₂(g)", ["N₂O₄"], ["NO₂"], [1], [2]),
                ("H₂(g) + I₂(g) ⇌ 2HI(g)", ["H₂", "I₂"], ["HI"], [1, 1], [2]),
                ("2SO₂(g) + O₂(g) ⇌ 2SO₃(g)", ["SO₂", "O₂"], ["SO₃"], [2, 1], [2]),
                ("N₂(g) + 3H₂(g) ⇌ 2NH₃(g)", ["N₂", "H₂"], ["NH₃"], [1, 3], [2]),
            ]
        )
        text, left, right, cl, cr = rx
        vals = {s: c() for s in left + right}
        k = sp.Mul(*[vals[s] ** e for s, e in zip(right, cr, strict=True)]) / sp.Mul(
            *[vals[s] ** e for s, e in zip(left, cl, strict=True)]
        )
        given_c = "; ".join(f"[{s}] = {n_str(vals[s])} M" for s in left + right)
        return numeric(
            f"Cho cân bằng {text}. Tại trạng thái cân bằng: {given_c}. Tính hằng số cân bằng K_C.",
            k,
            "K_C = tích nồng độ sản phẩm (mũ hệ số) : tích nồng độ chất đầu (mũ hệ số)",
            places=3,
        )
    h0 = R(rng.randint(2, 10), 10)
    i0 = R(rng.randint(2, 10), 10)
    low = int(min(h0, i0) * 10)
    if low < 2:
        raise Reject
    x = R(rng.randint(1, low - 1), 10)
    return numeric(
        f"Cho {n_str(h0)} mol H₂ và {n_str(i0)} mol I₂ vào bình kín dung tích 1 L. Khi đạt cân bằng "
        f"H₂(g) + I₂(g) ⇌ 2HI(g), trong bình có {n_str(2 * x)} mol HI. Tính hằng số cân bằng K_C.",
        (2 * x) ** 2 / ((h0 - x) * (i0 - x)),
        "Lập bảng ban đầu – phản ứng – cân bằng; K_C = [HI]² : ([H₂][I₂])",
    )


@gen("c11.ph")
def _(rng, d):
    if d == 1:
        a = rng.randint(1, 5)
        acid = rng.choice(["HCl", "HNO3"])
        return numeric(
            f"Tính pH của dung dịch {f(acid)} {n_str(R(1, 10**a))} M.",
            a,
            "Acid mạnh: [H⁺] = C; pH = −lg[H⁺]",
        )
    if d == 2:
        kind = rng.choice(["H2SO4", "NaOH", "KOH", "Ba(OH)2"])
        a = rng.randint(1, 4)
        if kind == "H2SO4":
            return numeric(
                f"Tính pH của dung dịch H₂SO₄ {n_str(R(5, 10 ** (a + 1)))} M (coi H₂SO₄ phân li hoàn toàn cả hai nấc).",
                a,
                "[H⁺] = 2·C; pH = −lg[H⁺]",
            )
        if kind == "Ba(OH)2":
            return numeric(
                f"Tính pH của dung dịch Ba(OH)₂ {n_str(R(5, 10 ** (a + 1)))} M.",
                14 - a,
                "[OH⁻] = 2·C; pH = 14 + lg[OH⁻]",
            )
        return numeric(f"Tính pH của dung dịch {kind} {n_str(R(1, 10**a))} M.", 14 - a, "pH = 14 + lg[OH⁻]")
    v = rng.choice([100, 200, 250, 500])
    k = rng.choice([1, 2])
    c2 = R(rng.randint(1, 10), 100)
    acid_excess = rng.random() < 0.5
    c1 = c2 + 2 * R(1, 10**k)
    ca, cb = (c1, c2) if acid_excess else (c2, c1)
    return numeric(
        f"Trộn {v} mL dung dịch HCl {n_str(ca)} M với {v} mL dung dịch NaOH {n_str(cb)} M. Tính pH của dung dịch "
        "thu được.",
        k if acid_excess else 14 - k,
        "n_H⁺ và n_OH⁻; chất dư chia cho tổng thể tích; pH = −lg[H⁺] (hoặc 14 + lg[OH⁻])",
    )


ORGANIC = ["CH4O", "C2H6O", "C2H4O2", "C3H8O", "C3H6O", "C4H10", "C3H8", "C2H4", "C6H6", "C4H8O2", "C3H6O2",
           "C2H6", "C3H6", "C4H8", "C2H2", "C5H12", "CH2O", "C2H4O", "C6H12O6", "C3H8O3"]  # fmt: skip


def _pct(fm: str, el: str) -> sp.Rational:
    return MASS[el] * counts(fm)[el] / M(fm) * 100


@gen("c11.molecular_formula")
def _(rng, d):
    pool = [x for x in ORGANIC if ("O" in counts(x)) == (d >= 2)] if d < 3 else ORGANIC
    fm = rng.choice(pool)
    pc, ph = round(float(_pct(fm, "C")), 2), round(float(_pct(fm, "H")), 2)
    show = lambda v: dec_str(sp.Rational(str(v)))  # noqa: E731
    known = f"%C = {show(pc)}%; %H = {show(ph)}%" + ("; còn lại là oxygen" if "O" in counts(fm) else "")
    mm = M(fm)
    if d == 3:
        if mm % 2:
            raise Reject
        mass_info = f"tỉ khối hơi của X so với H₂ là {n_str(mm / 2)}"
    else:
        mass_info = f"khối lượng mol phân tử của X là {n_str(mm)} g/mol"
    # Distractors: real compounds closest in molar mass (same M first), so only the percentages decide.
    others = sorted((x for x in ORGANIC if counts(x) != counts(fm)), key=lambda x: abs(M(x) - mm))
    wrong = [f(x) for x in others[:4]]
    return choose(
        f"Hợp chất hữu cơ X có {known}; {mass_info}. Công thức phân tử của X là" + given("C", "H", "O") + "",
        f(fm),
        wrong,
        rng,
        "Số C = M·%C : (12·100); số H = M·%H : 100; số O từ phần còn lại",
    )


ALKANES = [(1, "methane"), (2, "ethane"), (3, "propane"), (4, "butane"), (5, "pentane")]


@gen("c11.alkane_combustion")
def _(rng, d):
    n, name = rng.choice(ALKANES)
    fm = f"C{n}H{2 * n + 2}".replace("C1H", "CH")
    k = xi(rng, 1, 10, 20)
    if d == 1:
        return ask(
            f"Đốt cháy hoàn toàn {n_str(k)} mol {name} ({f(fm)}). Tính thể tích khí CO₂ thu được ở điều kiện chuẩn.",
            n * k * V_MOL,
            "L",
            ["mL", "mol"],
            "CₙH₂ₙ₊₂ + (3n+1)/2 O₂ → nCO₂ + (n+1)H₂O",
        )
    if d == 2:
        return ask(
            f"Đốt cháy hoàn toàn {n_str(k * M(fm))} g {name} ({f(fm)}). Tính thể tích oxygen cần dùng ở điều kiện "
            "chuẩn." + given(fm),
            k * R(3 * n + 1, 2) * V_MOL,
            "L",
            ["mL", "mol"],
            "n_O₂ = (3n+1)/2 · n_alkane; V = n · 24,79",
        )
    return numeric(
        f"Đốt cháy hoàn toàn một alkane X thu được {n_str(n * k)} mol CO₂ và {n_str((n + 1) * k)} mol H₂O. "
        "Phân tử X có bao nhiêu nguyên tử carbon?",
        n,
        "n_alkane = n_H₂O − n_CO₂; số C = n_CO₂ : n_alkane",
    )


ALCOHOLS = [("CH3OH", "methanol", 1), ("C2H5OH", "ethanol", 1), ("C3H7OH", "propan-1-ol", 1),
            ("C2H4(OH)2", "ethylene glycol", 2), ("C3H5(OH)3", "glycerol", 3)]  # fmt: skip


@gen("c11.alcohol_sodium")
def _(rng, d):
    pool = ALCOHOLS[:3] if d < 3 else ALCOHOLS[3:]
    fm, name, oh = rng.choice(pool)
    k = xi(rng, 1, 10, 20) * (2 if oh != 2 else 1)
    n_h2 = k * oh / 2
    if d == 1:
        return ask(
            f"Cho {n_str(k)} mol {name} tác dụng với sodium dư. Tính thể tích khí H₂ thu được ở điều kiện chuẩn.",
            n_h2 * V_MOL,
            "L",
            ["mL", "mol"],
            "2ROH + 2Na → 2RONa + H₂: n_H₂ = n_alcohol : 2",
        )
    return ask(
        f"Cho {n_str(k * M(fm))} g {name} ({f(fm)}) tác dụng với sodium dư. Tính thể tích khí H₂ thu được ở điều kiện "
        "chuẩn." + given(fm),
        n_h2 * V_MOL,
        "L",
        ["mL", "mol"],
        "n_H₂ = (số nhóm OH) × n_alcohol : 2",
    )


# ---------------------------------------------------------------- lớp 12

ESTERS = [("HCOOCH3", "methyl formate", "HCOONa"), ("CH3COOCH3", "methyl acetate", "CH3COONa"),
          ("CH3COOC2H5", "ethyl acetate", "CH3COONa"), ("HCOOC2H5", "ethyl formate", "HCOONa"),
          ("C2H5COOCH3", "methyl propionate", "C2H5COONa")]  # fmt: skip


@gen("c12.ester_saponification")
def _(rng, d):
    if d < 3:
        fm, name, salt = rng.choice(ESTERS)
        k = xi(rng, 1, 10, 20)
        if d == 1:
            return ask(
                f"Thuỷ phân hoàn toàn {n_str(k * M(fm))} g {name} ({f(fm)}) bằng dung dịch NaOH vừa đủ. Tính khối "
                f"lượng muối {f(salt)} thu được." + given(fm, salt),
                k * M(salt),
                "g",
                ["mol"],
                "RCOOR' + NaOH → RCOONa + R'OH: n_muối = n_ester",
            )
        c = rng.choice([R(1, 2), 1, 2])
        return ask(
            f"Thuỷ phân hoàn toàn {n_str(k * M(fm))} g {name} ({f(fm)}) cần vừa đủ V mL dung dịch NaOH {n_str(c)} M. "
            "Tính V." + given(fm),
            k / c * 1000,
            "mL",
            ["L"],
            "n_NaOH = n_ester; V = n : C_M",
        )
    fat, salt, name = rng.choice(
        [
            ("(C17H35COO)3C3H5", "C17H35COONa", "tristearin"),
            ("(C15H31COO)3C3H5", "C15H31COONa", "tripalmitin"),
        ]
    )
    k = xi(rng, 1, 10, 100)
    return ask(
        f"Xà phòng hoá hoàn toàn {n_str(k * M(fat))} g {name} ({f(fat)}) bằng dung dịch NaOH vừa đủ. Tính khối lượng "
        f"xà phòng ({f(salt)}) thu được." + given(fat),
        3 * k * M(salt),
        "g",
        ["kg"],
        "(RCOO)₃C₃H₅ + 3NaOH → 3RCOONa + C₃H₅(OH)₃: n_muối = 3·n_chất béo",
    )


@gen("c12.glucose_fermentation")
def _(rng, d):
    k = xi(rng, 1, 20, 10)  # mol glucose
    m_glu = k * 180
    if d == 1:
        return ask(
            f"Lên men hoàn toàn {n_str(m_glu)} g glucose (C₆H₁₂O₆ → 2C₂H₅OH + 2CO₂). Tính khối lượng ethanol thu "
            "được. (Cho C = 12; H = 1; O = 16.)",
            2 * k * 46,
            "g",
            ["kg"],
            "n_ethanol = 2·n_glucose; m = n · 46",
        )
    h = rng.choice([50, 60, 75, 80, 90])
    if d == 2:
        return ask(
            f"Lên men {n_str(m_glu)} g glucose với hiệu suất {h}% (C₆H₁₂O₆ → 2C₂H₅OH + 2CO₂). Tính thể tích khí CO₂ "
            "thu được ở điều kiện chuẩn. (Cho C = 12; H = 1; O = 16.)",
            2 * k * V_MOL * h / 100,
            "L",
            ["mL"],
            "n_CO₂ = 2·n_glucose × H : 100; V = n · 24,79",
        )
    m_eth = 2 * k * 46
    return ask(
        f"Cần bao nhiêu gam glucose để lên men thu được {n_str(m_eth)} g ethanol, biết hiệu suất quá trình là {h}%? "
        "(Cho C = 12; H = 1; O = 16.)",
        m_glu * 100 / h,
        "g",
        ["kg"],
        "m_glucose lí thuyết theo phương trình, rồi chia cho H",
    )


AMINES = [("CH3NH2", "methylamine"), ("C2H5NH2", "ethylamine"), ("C6H5NH2", "aniline"),
          ("C3H7NH2", "propylamine"), ("(CH3)2NH", "dimethylamine")]  # fmt: skip


@gen("c12.amine_salt")
def _(rng, d):
    fm, name = rng.choice(AMINES)
    k = xi(rng, 1, 10, 20)
    m_amine = k * M(fm)
    m_salt = m_amine + k * M("HCl")
    if d == 1:
        return ask(
            f"Cho {n_str(m_amine)} g {name} ({f(fm)}) tác dụng vừa đủ với dung dịch HCl. Tính khối lượng muối thu được."
            + given(fm, "HCl"),
            m_salt,
            "g",
            ["mol"],
            "RNH₂ + HCl → RNH₃Cl; m_muối = m_amine + m_HCl",
        )
    if d == 2:
        c = rng.choice([R(1, 2), 1, 2])
        return ask(
            f"Cho {n_str(m_amine)} g {name} ({f(fm)}) tác dụng vừa đủ với V mL dung dịch HCl {n_str(c)} M. Tính V."
            + given(fm),
            k / c * 1000,
            "mL",
            ["L"],
            "n_HCl = n_amine; V = n : C_M",
        )
    return choose(
        f"Cho {n_str(m_amine)} g một amine đơn chức X tác dụng vừa đủ với HCl, thu được {n_str(m_salt)} g muối. "
        "Công thức của X là (cho H = 1; C = 12; N = 14; Cl = 35,5)",
        f(fm),
        [f(x) for x, _ in AMINES if M(x) != M(fm)],
        rng,
        "Bảo toàn khối lượng: m_HCl = m_muối − m_amine; n_X = n_HCl; M_X = m : n",
    )


POLYMERS = [("polyethylene (PE)", "C2H4", "CH₂=CH₂"), ("poly(vinyl chloride) (PVC)", "C2H3Cl", "CH₂=CHCl"),
            ("polystyrene (PS)", "C8H8", "C₆H₅CH=CH₂"), ("polypropylene (PP)", "C3H6", "CH₂=CH–CH₃")]  # fmt: skip


@gen("c12.polymer_degree")
def _(rng, d):
    name, mono, shown = rng.choice(POLYMERS)
    n = rng.randint(4, 60) * 100
    mm = M(mono)
    if d == 1:
        return numeric(
            f"Một mẫu {name} có phân tử khối trung bình là {n_str(n * mm)}. Tính hệ số polymer hoá của mẫu đó "
            f"(monomer: {shown})." + given(mono),
            n,
            "n = M_polymer : M_monomer",
        )
    if d == 2:
        return ask(
            f"Một mẫu {name} có hệ số polymer hoá là {n}. Tính khối lượng mol trung bình của mẫu (monomer: {shown})."
            + given(mono),
            n * mm,
            "g/mol",
            [],
            "M_polymer = n × M_monomer",
        )
    h = rng.choice([75, 80, 90])
    kg = rng.randint(1, 20) * 9
    return ask(
        f"Từ {kg} kg monomer {shown} sản xuất {name} với hiệu suất {h}%. Tính khối lượng polymer thu được.",
        R(kg * h, 100),
        "kg",
        ["g", "t"],
        "Khối lượng được bảo toàn: m_polymer = m_monomer × H : 100",
    )


E0 = {"K": R(-293, 100), "Na": R(-271, 100), "Mg": R(-237, 100), "Al": R(-166, 100), "Zn": R(-76, 100),
      "Fe": R(-44, 100), "Ni": R(-26, 100), "Sn": R(-14, 100), "Pb": R(-13, 100), "H": 0, "Cu": R(34, 100),
      "Ag": R(80, 100)}  # fmt: skip
CHARGE = {
    "K": 1,
    "Na": 1,
    "Mg": 2,
    "Al": 3,
    "Zn": 2,
    "Fe": 2,
    "Ni": 2,
    "Sn": 2,
    "Pb": 2,
    "H": 1,
    "Cu": 2,
    "Ag": 1,
}


def couple(m: str) -> str:
    if m == "H":
        return "2H⁺/H₂"
    c = CHARGE[m]
    return f"{m}{(str(c) if c > 1 else '') + '+'}/{m}".translate(str.maketrans("23+", "²³⁺"))


@gen("c12.cell_emf")
def _(rng, d):
    pool = ["Zn", "Fe", "Ni", "Pb", "Cu", "Ag", "Mg", "Al", "Sn"] + (["H"] if d == 2 else [])
    a, b = rng.sample(pool, 2)
    anode, cathode = (a, b) if E0[a] < E0[b] else (b, a)
    emf = E0[cathode] - E0[anode]
    table = f"E°({couple(anode)}) = {n_str(E0[anode])} V; E°({couple(cathode)}) = {n_str(E0[cathode])} V"
    if d < 3:
        return ask(
            f"Tính sức điện động chuẩn của pin điện hoá tạo bởi hai cặp oxi hoá – khử: {table}.",
            emf,
            "V",
            ["mV"],
            "E°_pin = E°(cathode) − E°(anode), cathode là cặp có thế điện cực lớn hơn",
        )
    return ask(
        f"Pin điện hoá {anode}–{cathode} có sức điện động chuẩn {n_str(emf)} V. Biết "
        f"E°({couple(cathode)}) = {n_str(E0[cathode])} V và {cathode} là cực dương. Tính thế điện cực "
        f"chuẩn E°({couple(anode)}).",
        E0[anode],
        "V",
        ["mV"],
        "E°(anode) = E°(cathode) − E°_pin",
    )


ELECTRO = [("Cu", "CuSO4", 2), ("Ag", "AgNO3", 1), ("Zn", "ZnSO4", 2), ("Ni", "NiSO4", 2)]


@gen("c12.electrolysis")
def _(rng, d):
    metal, salt, n = rng.choice(ELECTRO)
    a = MASS[metal]
    i = rng.choice([1, 2, R(5, 2), 3, 4, 5, 10])
    if d == 1:
        t = rng.choice([965, 1930, 3860, 4825, 9650])
        return ask(
            f"Điện phân dung dịch {f(salt)} với điện cực trơ, cường độ dòng điện {n_str(i)} A trong {t} giây. Tính "
            f"khối lượng {metal} bám vào cathode. (Cho {metal} = {a}; F = 96 500 C/mol.)",
            sp.Integer(a) * i * t / (n * FARADAY),
            "g",
            ["mg"],
            "m = A·I·t : (n·F)",
        )
    if d == 2:
        mins = rng.choice([16, 20, 30, 32, 45, 60, 64, 90])
        return ask(
            f"Điện phân dung dịch {f(salt)} với điện cực trơ, cường độ dòng điện {n_str(i)} A trong {mins} phút. "
            f"Tính khối lượng {metal} bám vào cathode. (Cho {metal} = {a}; F = 96 500 C/mol.)",
            sp.Integer(a) * i * mins * 60 / (n * FARADAY),
            "g",
            ["mg"],
            "Đổi phút sang giây; m = A·I·t : (n·F)",
        )
    k = xi(rng, 1, 10, 100)
    return ask(
        f"Điện phân dung dịch {f(salt)} với điện cực trơ, cường độ dòng điện {n_str(i)} A. Sau bao lâu thì thu được "
        f"{n_str(k * a)} g {metal} ở cathode? (Cho {metal} = {a}; F = 96 500 C/mol.)",
        k * n * FARADAY / i,
        "s",
        ["phút", "giờ"],
        "t = m·n·F : (A·I)",
    )
