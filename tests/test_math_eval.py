import pytest

from app.evals import math_eval
from app.learning.skills import get_graph
from app.llm.base import StepDone, TextDelta, Usage


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Vậy...\nĐÁP ÁN: $\\frac{3}{4}$.", "(3)/(4)"),
        ("**ĐÁP ÁN:** x = 2; x = -3", "x = 2; x = -3"),
        ("đáp án: $\\dfrac{\\sqrt{3}}{2}$", "(sqrt(3))/(2)"),
        ("ĐÁP ÁN: $x \\le 2$ hoặc $x > 5$", "x <= 2 hoặc x > 5"),
        ("ĐÁP ÁN: $2^{10} \\cdot 3$", "2^(10) * 3"),
        ("no final line here", None),
    ],
)
def test_extract_answer(text, expected):
    assert math_eval.extract_answer(text) == expected


def test_build_set_is_deterministic_and_covers_every_skill():
    a, b = math_eval.build_set(60, seed=1), math_eval.build_set(60, seed=1)
    assert a == b
    n = len(get_graph("math").skills)
    assert len({q["skill"] for q in math_eval.build_set(2 * n, seed=1)}) == n


class Oracle:
    """A tutor that always knows the answer: the runner must then score 100%."""

    def __init__(self, keys: dict[str, str]):
        self.keys = keys

    async def step(self, model, instructions, tools, input_items=None, **kw):
        question = next(i["content"] for i in input_items if i["role"] == "user")
        text = f"Lời giải ...\nĐÁP ÁN: {self.keys[question]}"
        yield TextDelta(text)
        yield StepDone(response_id="r", text=text, usage=Usage(input=1000, output=200))


async def test_runner_scores_a_perfect_solver_at_100(monkeypatch):
    questions = math_eval.build_set(30, seed=3)
    oracle = Oracle({q["prompt"]: q["answer"]["display"] for q in questions})
    monkeypatch.setattr(math_eval, "get_provider", lambda: oracle)
    rows = await math_eval.run_set(questions, "cheap", concurrency=4)
    summary = math_eval.summarize(rows)
    assert summary["accuracy"] == 1.0 and summary["passed"]
    assert summary["cost_usd"] > 0
    assert "Accuracy 100.0%" in math_eval.summary_markdown(summary, "x.jsonl")


def test_openai_run_needs_cost_confirmation(monkeypatch, tmp_path):
    path = tmp_path / "set.jsonl"
    math_eval.main(["build", "--n", "3", "--out", str(path)])
    monkeypatch.setenv("HOCCUNG_LLM_PROVIDER", "openai")
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        assert math_eval.main(["run", "--set", str(path)]) == 2
    finally:
        monkeypatch.delenv("HOCCUNG_LLM_PROVIDER")
        get_settings.cache_clear()
