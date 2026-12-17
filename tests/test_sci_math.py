import pytest

from app.sci.math import MathInputError, run
from app.sci.runner import run_math


@pytest.mark.parametrize(
    ("operation", "expression", "kwargs", "expected"),
    [
        ("solve", "2x+1=5", {}, "x ∈ {2}"),
        ("solve", "x^2-5x+6", {"variable": "x"}, "x ∈ {2, 3}"),
        ("complete_square", "x^2-6x+5", {}, "vertex (3, -4)"),
        ("check_equal", "(x-3)^2-4", {"other": "x**2-6*x+5"}, "equal"),
        ("derivative", "x^3", {}, "3*x**2"),
        ("factor", "x^2-4", {}, "(x - 2)*(x + 2)"),
    ],
)
def test_operations(operation, expression, kwargs, expected):
    assert expected in run(operation, expression, **kwargs)


@pytest.mark.parametrize(
    "bad",
    [
        '__import__("os").system("x")',
        "x.__class__",
        "().__class__.__bases__",
        "eval(1)",
        "open(1)",
        "lambda: 1",
        "9**9**9",
        "2^3^9",
        "1" * 20,
        "x" * 400,
    ],
)
def test_rejects_unsafe_input(bad):
    with pytest.raises(MathInputError):
        run("simplify", bad)


async def test_runner_reports_input_errors():
    out = await run_math({"operation": "simplify", "expression": "eval(1)", "variable": None, "other": None})
    assert out.startswith("input error")
