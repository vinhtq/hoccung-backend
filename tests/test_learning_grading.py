import pytest

from app.learning.grading import grade


def g(kind, answer, response, data=None, steps=None):
    return grade(kind, answer, data or {}, response, steps)


@pytest.mark.parametrize(
    "response",
    ["2,5", "2.5", "5/2", "x = 2,5", "2,50", "(5)/(2)"],
)
def test_number_accepts_vietnamese_formats(response):
    assert g("number", {"value": "5/2"}, response)["correct"]


@pytest.mark.parametrize("response", ["12 345", "12.345", "12345"])
def test_number_thousands_separators(response):
    assert g("number", {"value": "12345"}, response)["correct"]


def test_number_percent_division_and_roots():
    assert g("number", {"value": "75/2"}, "37,5%")["correct"]
    assert g("number", {"value": "3"}, "12 : 4")["correct"]
    assert g("number", {"value": "2*sqrt(5)"}, "2√5")["correct"]
    assert g("number", {"value": "sqrt(3)/2"}, "√3/2")["correct"]
    assert g("number", {"value": "exp(2) - 1"}, "e^2 - 1")["correct"]
    assert not g("number", {"value": "2*sqrt(5)"}, "4,47")["correct"]


def test_lowest_fraction_form():
    key = {"value": "3/4", "form": "lowest"}
    assert g("number", key, "3/4")["correct"]
    r = g("number", key, "6/8")
    assert not r["correct"] and r["reason"] == "form" and r["score"] == 0.5
    # Outside a "simplify" question an unreduced fraction is right, with a reminder.
    r = g("number", {"value": "3/4"}, "6/8")
    assert r["correct"] and "rút gọn" in r["feedback"]


def test_unreadable_answer_is_invalid_not_wrong():
    r = g("number", {"value": "5"}, "năm", data={"answer_format": "Viết một số."})
    assert r["status"] == "invalid" and "Viết một số." in r["feedback"]
    assert g("number", {"value": "5"}, "__import__('os')")["status"] == "invalid"


def test_expression_forms():
    expanded = {"value": "x**2 + 2*x + 1", "variable": "x", "form": "expanded"}
    assert g("expression", expanded, "x² + 2x + 1")["correct"]
    assert g("expression", expanded, "(x+1)^2")["reason"] == "form"

    factored = {"value": "2*x*(x + 3)", "variable": "x", "form": "factored"}
    assert g("expression", factored, "2x(x+3)")["correct"]
    assert g("expression", factored, "x(2x + 6)")["correct"]
    assert g("expression", factored, "2x^2 + 6x")["reason"] == "form"
    diff = {"value": "(x - 2)*(x + 2)*x", "variable": "x", "form": "factored"}
    assert g("expression", diff, "x(x^2 - 4)")["reason"] == "form"

    simplified = {"value": "(x - 2)/(x + 3)", "variable": "x", "form": "simplified"}
    assert g("expression", simplified, "(x-2)/(x+3)")["correct"]
    assert g("expression", simplified, "(x^2-4)/((x+2)(x+3))")["reason"] == "form"


def test_radicals_must_be_simplified():
    key = {"value": "5*sqrt(3)", "variable": "x", "form": "radical_simplified"}
    assert g("expression", key, "5√3")["correct"]
    assert g("expression", key, "√75")["reason"] == "form"
    assert g("expression", key, "15/√3")["reason"] == "form"
    assert g("expression", key, "2√3 + 3√3")["reason"] == "form"


def test_antiderivative_any_constant():
    key = {"value": "x**3 - x", "variable": "x", "form": "antiderivative", "integrand": "3*x**2 - 1"}
    assert g("expression", key, "x^3 - x + C")["correct"]
    assert g("expression", key, "F(x) = x^3 - x + 7")["correct"]
    assert not g("expression", key, "3x^2 - 1")["correct"]
    log_key = {"value": "5*log(x)", "variable": "x", "form": "antiderivative", "integrand": "5/x"}
    assert g("expression", log_key, "5ln|x|")["correct"]


def test_solution_sets():
    key = {"values": ["-3", "2"], "variable": "x"}
    for response in ["x = 2; x = -3", "x1 = -3, x2 = 2", "x = 2 hoặc x = -3", "{2; -3}", "S = {-3; 2}"]:
        assert g("set", key, response)["correct"], response
    assert g("set", key, "x = 2")["reason"] == "missing"
    assert g("set", key, "x = 2; x = 3")["reason"] == "extra"
    assert g("set", {"values": [], "variable": "x"}, "vô nghiệm")["correct"]
    assert g("set", {"values": [], "variable": "x"}, "Vô nghiệm.")["correct"]
    assert not g("set", key, "vô nghiệm")["correct"]
    irrational = {"values": ["1 - sqrt(2)", "1 + sqrt(2)"], "variable": "x"}
    assert g("set", irrational, "x = 1 + √2; x = 1 - √2")["correct"]


def test_pairs():
    key = {"values": ["2", "-1"], "variables": ["x", "y"]}
    for response in ["(2; -1)", "(2, -1)", "x = 2; y = -1", "y = -1; x = 2", "I(2; -1)"]:
        assert g("pair", key, response)["correct"], response
    assert g("pair", key, "(-1; 2)")["status"] == "graded"
    assert not g("pair", key, "(-1; 2)")["correct"]
    assert g("pair", key, "(2; 5)")["reason"] == "partial"


def test_inequalities():
    key = {"problem": "x**2 - 3*x + 2 > 0", "variable": "x"}
    assert g("inequality", key, "x < 1 hoặc x > 2")["correct"]
    assert g("inequality", key, "x > 2 or x < 1")["correct"]
    assert not g("inequality", key, "1 < x < 2")["correct"]
    inside = {"problem": "x**2 - 3*x + 2 <= 0", "variable": "x"}
    assert g("inequality", inside, "1 ≤ x ≤ 2")["correct"]
    assert g("inequality", inside, "x >= 1 và x <= 2")["correct"]
    double = {"problem": "x**2 - 4*x + 4 > 0", "variable": "x"}
    assert g("inequality", double, "x ≠ 2")["correct"]
    assert g("inequality", {"problem": "x**2 + 1 > 0", "variable": "x"}, "mọi x")["correct"]
    assert g("inequality", {"problem": "x**2 + 1 < 0", "variable": "x"}, "vô nghiệm")["correct"]


def test_choice():
    key, data = {"index": 1}, {"choices": ["<", ">", "="]}
    assert g("choice", key, "1", data)["correct"]
    assert g("choice", key, ">", data)["correct"]
    assert g("choice", key, "B", data)["correct"]
    assert not g("choice", key, "0", data)["correct"]
    assert g("choice", key, "7", data)["status"] == "invalid"


def test_first_wrong_step_in_an_equation():
    key = {"values": ["2"], "variable": "x"}
    steps = ["3x + 5 = 11", "3x = 16", "x = 16/3"]
    r = g("set", key, "x = 16/3", steps=steps)
    assert not r["correct"] and r["error_step"] == 2 and "Bước 2" in r["feedback"]
    good = g("set", key, "x = 2", steps=["3x + 5 = 11", "3x = 6", "x = 2"])
    assert good["correct"] and good["error_step"] is None


def test_first_wrong_step_in_a_calculation_and_quadratic():
    r = g("number", {"value": "36"}, "66", steps=["6 + 5*6", "11*6", "66"])
    assert r["error_step"] == 2
    key = {"values": ["2", "3"], "variable": "x"}
    r = g("set", key, "x = -2; x = -3", steps=["x^2 - 5x + 6 = 0", "(x + 2)(x + 3) = 0", "x = -2; x = -3"])
    assert r["error_step"] == 2
