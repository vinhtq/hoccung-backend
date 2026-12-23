"""Shape-counting figures made by the server (shape_figure): simple, counted exactly, never repeated;
and a tutor turn that keeps calling tools still ends with an answer."""

import json
import random

from app.llm.base import StepDone, TextDelta, ToolCall, Usage
from app.llm.fake_provider import FakeProvider
from app.orchestrator.tools import ToolContext, call_tool
from app.sci.shape_bank import describe_new, figures_in, make_figure, signature
from app.sci.shapes import count_shapes


def test_figures_are_counted_and_have_no_unnamed_crossings():
    rng = random.Random(7)
    for level in (1, 2):
        for _ in range(60):
            made = make_figure(level, rng=rng)
            fig = made["figure"]
            assert fig["type"] == "geometry"
            counts = count_shapes(fig)
            assert not counts["unnamed"]
            assert (
                counts["triangles"] == made["triangles"]
                and counts["quadrilaterals"] == made["quadrilaterals"]
            )
            assert len(fig["points"]) <= 10  # small enough for a primary learner


def test_a_figure_shown_in_the_chat_is_not_given_again():
    shown = []
    for _ in range(8):
        out = describe_new(1, figures_in(shown))
        spec = json.loads(out.splitlines()[1])
        shown.append(f"Đếm nhé\n\n```visual\n{json.dumps(spec)}\n```")
    sigs = [signature(json.loads(t.split("```visual\n")[1].split("\n```")[0])) for t in shown]
    assert len(set(sigs)) == len(sigs)


async def test_shape_figure_tool_uses_the_chat_figures():
    async def nothing(*_):
        return ""

    first = await call_tool("shape_figure", '{"level": 1}', ToolContext(nothing, nothing))
    spec = json.loads(first.splitlines()[1])
    ctx = ToolContext(nothing, nothing, used_figures=frozenset({signature(spec)}))
    for _ in range(10):
        again = await call_tool("shape_figure", '{"level": 1}', ctx)
        assert signature(json.loads(again.splitlines()[1])) != signature(spec)
    assert "triangles:" in first and "quadrilaterals:" in first


class ToolHungry(FakeProvider):
    """Calls a tool every time it may; answers only when tool_choice is 'none'."""

    def __init__(self):
        super().__init__()
        self.choices = []

    async def step(self, model, instructions, tools, input_items=None, tool_choice=None, **kw):
        self.choices.append(tool_choice)
        usage = Usage(input=10, cached=0, output=5)
        if tool_choice == "none":
            yield TextDelta("Đây là hình mới nhé!")
            yield StepDone(response_id="r", text="Đây là hình mới nhé!", usage=usage)
            return
        call = ToolCall(f"c{len(self.choices)}", "shape_figure", '{"level": 1}')
        yield StepDone(response_id="r", text="", tool_calls=[call], usage=usage)


async def test_the_last_round_answers_instead_of_giving_up(client, monkeypatch):
    from tests.test_learning_api import setup
    from tests.test_tutor_knows_learner import sse_text

    ai = ToolHungry()
    monkeypatch.setattr("app.chat.routes.get_provider", lambda: ai)
    await setup(client)
    conv = (await client.post("/v1/conversations", json={"subject": "math"})).json()
    r = await client.post(f"/v1/conversations/{conv['id']}/messages", json={"text": "cho thêm bài đếm hình"})
    assert sse_text(r.text) == "Đây là hình mới nhé!"
    assert ai.choices[-1] == "none" and ai.choices[0] is None
