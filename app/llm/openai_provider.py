"""OpenAI Responses API provider (the calls measured in Phase 0, phase0-cost-spike/run.py)."""

from collections.abc import AsyncIterator

import openai
from openai import AsyncOpenAI

from app.llm.base import LLMError, ModelSpec, StepDone, StepEvent, TextDelta, ToolCall, ToolOutput, Usage


def _usage(resp) -> Usage:
    u = resp.usage
    if u is None:
        return Usage()
    in_d = getattr(u, "input_tokens_details", None)
    out_d = getattr(u, "output_tokens_details", None)
    return Usage(
        input=u.input_tokens,
        cached=(getattr(in_d, "cached_tokens", 0) or 0) if in_d else 0,
        output=u.output_tokens,
        reasoning=(getattr(out_d, "reasoning_tokens", 0) or 0) if out_d else 0,
    )


class OpenAIProvider:
    def __init__(self, api_key: str | None, max_output_tokens: int):
        self.client = AsyncOpenAI(api_key=api_key)
        self.max_output_tokens = max_output_tokens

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
        kwargs: dict = {
            "model": model.id,
            # Instructions and tools stay byte-identical across requests so the prefix can be cached.
            "instructions": instructions,
            "tools": tools,
            "max_output_tokens": self.max_output_tokens,
            "stream": True,
        }
        if cache_key:
            kwargs["prompt_cache_key"] = cache_key
        if json_schema:
            kwargs["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": json_schema["name"],
                    "schema": json_schema["schema"],
                    "strict": True,
                }
            }
        if tool_choice:
            # "none" keeps the tool list (and the cached prefix) but makes the model answer in text.
            kwargs["tool_choice"] = tool_choice
        if model.effort:
            kwargs["reasoning"] = {"effort": model.effort}
        if previous_response_id:
            kwargs["previous_response_id"] = previous_response_id
            kwargs["input"] = [
                {"type": "function_call_output", "call_id": o.call_id, "output": o.output}
                for o in tool_outputs or []
            ]
        else:
            kwargs["input"] = input_items or []

        try:
            stream = await self.client.responses.create(**kwargs)
            async for event in stream:
                if event.type == "response.output_text.delta":
                    yield TextDelta(event.delta)
                elif event.type == "response.completed":
                    resp = event.response
                    calls = [
                        ToolCall(call_id=o.call_id, name=o.name, arguments=o.arguments)
                        for o in resp.output
                        if getattr(o, "type", "") == "function_call"
                    ]
                    yield StepDone(
                        response_id=resp.id, text=resp.output_text or "", tool_calls=calls, usage=_usage(resp)
                    )
                    return
                elif event.type in ("response.failed", "response.incomplete", "error"):
                    resp = getattr(event, "response", None)
                    reason = getattr(getattr(resp, "error", None), "message", None) or getattr(
                        getattr(resp, "incomplete_details", None), "reason", None
                    )
                    raise LLMError(f"{event.type}: {reason or 'unknown'}")
        except openai.RateLimitError as e:
            raise LLMError("rate limited") from e
        except openai.APIConnectionError as e:
            raise LLMError("connection failed") from e
        except openai.APIStatusError as e:
            raise LLMError(f"API error {e.status_code}") from e
        raise LLMError("stream ended without a completed response")
