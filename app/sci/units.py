"""Physical quantities for the physics and chemistry packs (plan §4.5): "54 km/h", "2,5.10^3 N", "0,5 M".

Pint does the units. This module only turns what a Vietnamese learner types into something Pint
reads: decimal comma, "2,5.10^3" / "2,5×10^3" powers of ten, Vietnamese time words, Ω, µ, °C,
and counted particles ("nguyên tử", "phân tử": Pint's particle, 1/N_A mol).
"""

import re
from functools import lru_cache

import pint

# Vietnamese words and symbols → Pint names. Longest first, matched as whole words.
_UNIT_WORDS = [
    ("kWh", "kilowatt_hour"),
    ("độ C", "degC"),
    ("°C", "degC"),
    ("°F", "degF"),
    ("độ K", "kelvin"),
    ("giờ", "hour"),
    ("phút", "minute"),
    ("giây", "second"),
    ("ngày", "day"),
    ("năm", "year"),
    ("lít", "liter"),
    ("gam", "gram"),
    ("nguyên tử", "particle"),
    ("phân tử", "particle"),
    ("hạt", "particle"),
    ("đvC", "dalton"),
    ("ôm", "ohm"),
    ("Ω", "ohm"),
    ("Ohm", "ohm"),
    ("µ", "u"),
    ("μ", "u"),
    ("°", "degree"),
]


class UnitError(ValueError):
    """The unit could not be read."""


@lru_cache
def ureg() -> pint.UnitRegistry:
    return pint.UnitRegistry()


def normalize_unit(text: str) -> str:
    t = text.strip()
    for a, b in _UNIT_WORDS:
        # Symbols are glued to prefixes ("kΩ", "µF"); words stand alone ("3 giờ", "kWh").
        t = t.replace(a, b) if not a.isalpha() else re.sub(rf"(?<![\w]){re.escape(a)}(?![\w])", b, t)
    t = re.sub(r"(?<![\w])h(?![\w])", "hour", t)  # Pint reads "h" as hour, but be explicit
    t = t.replace("²", "^2").replace("³", "^3").replace("·", "*").replace("×", "*")
    t = re.sub(r"(?<=[A-Za-z])\.(?=[A-Za-z])", "*", t)  # N.m → N*m
    t = " ".join(t.split())
    t = re.sub(r"\s*/\s*", "/", t)
    t = re.sub(r"(?<=[A-Za-z0-9)])\s+(?=[A-Za-z(])", "*", t)  # "kg m" → "kg*m"
    t = re.sub(r"(?<=[A-Za-z])(\d)(?!\d)", r"^\1", t)  # m2 → m^2
    if t.count("/") == 1 and "(" not in t:
        num, den = t.split("/")
        if "*" in den:
            t = f"{num}/({den})"  # school notation: J/kg.K means J/(kg·K)
    return t


def parse_unit(text: str) -> pint.Unit:
    t = normalize_unit(text)
    if not t:
        raise UnitError("empty unit")
    try:
        q = ureg().parse_units(t)
    except Exception as e:  # UndefinedUnitError, DefinitionSyntaxError, …
        raise UnitError(str(e)) from e
    return q


def same_dimension(a: pint.Unit, b: pint.Unit) -> bool:
    r = ureg()
    return r.Quantity(1, a).dimensionality == r.Quantity(1, b).dimensionality


def convert(value: float, unit: pint.Unit, to: pint.Unit) -> float:
    r = ureg()
    return float(r.Quantity(value, unit).to(to).magnitude)


def dimension_name(unit: str) -> str:
    """A school name for what a unit measures (used in feedback)."""
    dim = ureg().Quantity(1, parse_unit(unit)).dimensionality
    for ref, name in _DIMENSION_NAMES:
        if ureg().Quantity(1, ref).dimensionality == dim:
            return name
    return "đại lượng này"


_DIMENSION_NAMES = [
    ("m", "độ dài"),
    ("kg", "khối lượng"),
    ("s", "thời gian"),
    ("m/s", "tốc độ"),
    ("m/s^2", "gia tốc"),
    ("N", "lực"),
    ("J", "năng lượng"),
    ("W", "công suất"),
    ("Pa", "áp suất"),
    ("kg/m^3", "khối lượng riêng"),
    ("N/m^3", "trọng lượng riêng"),
    ("m^3", "thể tích"),
    ("m^2", "diện tích"),
    ("A", "cường độ dòng điện"),
    ("V", "hiệu điện thế"),
    ("ohm", "điện trở"),
    ("C", "điện tích"),
    ("F", "điện dung"),
    ("Hz", "tần số"),
    ("K", "nhiệt độ"),
    ("kg*m/s", "động lượng"),
    ("T", "cảm ứng từ"),
    ("V/m", "cường độ điện trường"),
    ("J/(kg*K)", "nhiệt dung riêng"),
    ("mol", "lượng chất"),
    ("M", "nồng độ mol"),
    ("g/mol", "khối lượng mol"),
    ("g/L", "nồng độ khối lượng"),
    ("M/s", "tốc độ phản ứng"),
    ("kJ/mol", "năng lượng tính cho 1 mol"),
    ("percent", "tỉ lệ phần trăm"),
]
