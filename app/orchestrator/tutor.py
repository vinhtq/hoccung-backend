"""The tutor turn loop (plan §4.1): call the model, run the tools it asks for, stream the reply."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path

from app.llm.base import LLMError, ModelSpec, Provider, StepDone, TextDelta, ToolOutput, Usage
from app.orchestrator.arith import checked_note
from app.orchestrator.tools import TOOL_LABELS, TOOLS, ToolContext, call_tool

SYSTEM_PROMPT = (Path(__file__).parent / "prompts" / "system.md").read_text(encoding="utf-8")
CACHE_KEY = "hoccung-tutor-v2"
HISTORY_ITEMS = 12  # the last 6 exchanges are sent verbatim

SAVER_NOTE = (
    "SAVER MODE: the learner has used today's full AI turns. Keep this reply under 3 short "
    "sentences and still end with one question."
)


@dataclass
class TurnResult:
    text: str = ""
    usage: Usage = field(default_factory=Usage)
    tool_calls: list[dict] = field(default_factory=list)
    model: str = ""


def build_input(
    profile_block: str, history: list[dict], user_text: str | None, saver: bool, note: str | None = None
) -> list[dict]:
    """`user_text` None: the tutor speaks first (the session opener), led by `note`."""
    # Stable prefix first (instructions + tools live outside `input`), then the per-learner block.
    items: list[dict] = [{"role": "developer", "content": f"LEARNER PROFILE\n{profile_block}"}]
    items += history[-HISTORY_ITEMS:]
    if saver:
        items.append({"role": "developer", "content": SAVER_NOTE})
    if note:
        items.append({"role": "developer", "content": note})
    # Sums in the learner's message or the tutor's last question, worked out here: saves the model
    # a sympy_tool round (2–3 s) on most primary maths turns.
    last_tutor = next((h["content"] for h in reversed(history) if h.get("role") == "assistant"), None)
    checked = checked_note(user_text, last_tutor if isinstance(last_tutor, str) else None)
    if checked:
        items.append({"role": "developer", "content": checked})
    if user_text is not None:
        items.append({"role": "user", "content": user_text})
    return items


async def run_turn(
    *,
    provider: Provider,
    model: ModelSpec,
    profile_block: str,
    history: list[dict],
    user_text: str | None,
    saver: bool,
    max_tool_rounds: int,
    result: TurnResult,
    note: str | None = None,
    tool_context: ToolContext | None = None,
) -> AsyncIterator[dict]:
    """Yield UI events; fill `result` as it goes so the caller can persist it afterwards.

    Events: {"type": "delta", "text"} · {"type": "tool", "name", "label", "status", "output"?}
    """
    result.model = model.id
    input_items = build_input(profile_block, history, user_text, saver, note)
    previous_id: str | None = None
    outputs: list[ToolOutput] | None = None

    for round_no in range(max_tool_rounds + 1):
        done: StepDone | None = None
        stream = provider.step(
            model,
            SYSTEM_PROMPT,
            TOOLS,
            input_items=None if previous_id else input_items,
            previous_response_id=previous_id,
            tool_outputs=outputs,
            cache_key=CACHE_KEY,
            # The last round may not call tools again: the learner gets an answer, not "Mình chưa chắc".
            tool_choice="none" if round_no == max_tool_rounds else None,
        )
        async for event in stream:
            if isinstance(event, TextDelta):
                result.text += event.text
                yield {"type": "delta", "text": event.text}
            elif isinstance(event, StepDone):
                done = event
        if done is None:
            raise LLMError("model step ended without a result")
        result.usage = result.usage + done.usage
        if not done.tool_calls:
            if not result.text and done.text:
                result.text = done.text
                yield {"type": "delta", "text": done.text}
            return
        if round_no == max_tool_rounds:
            break
        outputs = []
        for call in done.tool_calls:
            label = TOOL_LABELS.get(call.name, call.name)
            yield {"type": "tool", "name": call.name, "label": label, "status": "running"}
            output = await call_tool(call.name, call.arguments, tool_context)
            result.tool_calls.append({"name": call.name, "arguments": call.arguments, "output": output})
            yield {"type": "tool", "name": call.name, "label": label, "status": "done", "output": output}
            outputs.append(ToolOutput(call_id=call.call_id, output=output))
        previous_id = done.response_id

    if not result.text:
        fallback = "Mình chưa chắc. Bạn thử hỏi lại theo cách khác giúp mình nhé?"
        result.text = fallback
        yield {"type": "delta", "text": fallback}
