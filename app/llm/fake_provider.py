"""A deterministic provider for tests and offline development (HOCCUNG_LLM_PROVIDER=fake).

If the learner's message contains an equation or the word "giải", it first asks for a SymPy
call, then answers with the tool result. Otherwise it replies with a short canned hint.
Asked for JSON (writing feedback), it fills the schema with fixed text: every point "gan_dat",
and one spelling fix when the learner wrote "sinh nhựt". Asked to read handwriting, it reads
"17" from the writing pad, and "17" for every question listed for a worksheet page ("A" for a
multiple-choice one), so the flow can be tested without a model.
"""

import json
import re
from collections.abc import AsyncIterator

from app.llm.base import ModelSpec, StepDone, StepEvent, TextDelta, ToolCall, ToolOutput, Usage

_EQUATION = re.compile(r"([0-9a-z+\-*/^()]+=[0-9a-z+\-*/^()]+)", re.I)


class FakeProvider:
    def __init__(self) -> None:
        self._pending: dict[str, str] = {}
        self._n = 0

    def _id(self) -> str:
        self._n += 1
        return f"fake_{self._n}"

    async def step(
        self,
        model: ModelSpec,
        instructions: str,
        tools: list[dict],
        input_items: list[dict] | None = None,
        previous_response_id: str | None = None,
        tool_outputs: list[ToolOutput] | None = None,
        cache_key: str | None = None,
        json_schema: dict | None = None,
        tool_choice: str | None = None,
    ) -> AsyncIterator[StepEvent]:
        usage = Usage(input=len(instructions) // 4 + 50, cached=len(instructions) // 4, output=40)
        if json_schema:
            text = json.dumps(_fake_json(json_schema["schema"], input_items or []), ensure_ascii=False)
            yield StepDone(response_id=self._id(), text=text, usage=usage)
            return
        if previous_response_id and tool_outputs:
            result = tool_outputs[0].output
            text = f"Mình đã kiểm tra bằng SymPy: {result}. Bạn thử giải thích lại bước cuối cho mình nhé?"
            expr = self._pending.pop(previous_response_id, None)
            if expr:
                visual = json.dumps({"type": "graph", "expr": expr, "x_range": [-2, 8]})
                text += f"\n\n```visual\n{visual}\n```"
            for word in text.split(" "):
                yield TextDelta(word + " ")
            yield StepDone(response_id=self._id(), text=text, usage=usage)
            return

        items = input_items or []
        if items and items[-1].get("role") == "developer" and "has just opened" in items[-1]["content"]:
            text = (  # the session opener (coach.opening_note): the tutor speaks first
                "Chào bạn! Hôm nay mình cùng ôn phép cộng có nhớ nhé. Bạn thử tính: $8 + 5 = ?$"
                '\n\n```suggest\n["13", "Mình muốn hỏi bài khác", "Ôn phép trừ"]\n```'
            )
            for word in text.split(" "):
                yield TextDelta(word + " ")
            yield StepDone(response_id=self._id(), text=text, usage=usage)
            return
        last_user = next((i["content"] for i in reversed(items) if i.get("role") == "user"), "")
        match = _EQUATION.search(last_user)
        if match or "giải" in last_user.lower():
            expr = match.group(1).strip() if match else "x^2 - 4 = 0"
            call = ToolCall(
                call_id="call_" + self._id(),
                name="sympy_tool",
                arguments=json.dumps(
                    {"operation": "solve", "expression": expr, "variable": None, "other": None}
                ),
            )
            response_id = self._id()
            left = expr.split("=")[0].strip()
            if "x" in left and expr.replace(" ", "").endswith("=0"):
                self._pending[response_id] = left
            yield StepDone(response_id=response_id, text="", tool_calls=[call], usage=usage)
            return

        text = (
            "Câu hỏi hay đó! Trước khi mình gợi ý, bạn đã thử bước nào rồi?"
            '\n\n```suggest\n["Mình chưa biết bắt đầu từ đâu", "Cho mình một ví dụ"]\n```'
        )
        for word in text.split(" "):
            yield TextDelta(word + " ")
        yield StepDone(response_id=self._id(), text=text, usage=usage)


def _fake_json(schema: dict, input_items: list[dict]) -> dict:
    if "text" in schema["properties"] and "unreadable" in schema["properties"]:
        return {"text": "17", "tex": "17", "unreadable": False}
    if "sheet_visible" in schema["properties"]:
        text = " ".join(
            part.get("text", "")
            for i in input_items
            for part in (i.get("content") if isinstance(i.get("content"), list) else [])
        )
        answers = []
        for block in re.split(r"\nCâu ", "\n" + text)[1:]:
            number, _, rest = block.partition(":")
            if number.strip().isdigit():
                choice = "(multiple choice" in rest
                answers.append(
                    {
                        "number": int(number),
                        "answer": "A" if choice else "17",
                        "steps": [] if choice else ["17 = 17"],
                        "blank": False,
                    }
                )
        return {"sheet_visible": True, "answers": answers}
    return _fake_writing(schema, input_items)


def _fake_writing(schema: dict, input_items: list[dict]) -> dict:
    """Writing feedback in the shape of `schema` (see app.learning.writing.feedback_schema)."""
    ids = schema["properties"]["criteria"]["items"]["properties"]["id"]["enum"]
    text = " ".join(str(i.get("content", "")) for i in input_items)
    spelling = [{"wrong": "sinh nhựt", "right": "sinh nhật"}] if "sinh nhựt" in text else []
    return {
        "criteria": [
            {
                "id": i,
                "level": "gan_dat",
                "comment": "Bạn đã có ý đúng hướng, phần này còn có thể rõ hơn.",
                "question": "Bạn có thể thêm một chi tiết cụ thể cho ý này không?",
            }
            for i in ids
        ],
        "strength": "Bạn viết đúng chủ đề và câu văn dễ hiểu.",
        "next_step": "Thử thêm một ví dụ cụ thể từ trải nghiệm của bạn.",
        "spelling": spelling,
    }
