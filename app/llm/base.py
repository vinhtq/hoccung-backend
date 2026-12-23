"""Provider-neutral types for one model call ("step").

A tutor turn is one or more steps: the first step may ask for tool calls, the orchestrator runs
them, and the next step continues from the previous one until the model answers in text.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal, Protocol

Tier = Literal["strong", "cheap"]


@dataclass
class ModelSpec:
    tier: Tier
    id: str
    price: tuple[float, float, float]  # USD per 1M tokens: input, cached input, output
    effort: str | None = None


@dataclass
class Usage:
    input: int = 0
    cached: int = 0
    output: int = 0
    reasoning: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input + other.input,
            self.cached + other.cached,
            self.output + other.output,
            self.reasoning + other.reasoning,
        )

    def cost_usd(self, price: tuple[float, float, float]) -> float:
        p_in, p_cached, p_out = price
        return ((self.input - self.cached) * p_in + self.cached * p_cached + self.output * p_out) / 1e6


@dataclass
class ToolCall:
    call_id: str
    name: str
    arguments: str  # JSON text, exactly as the model produced it


@dataclass
class ToolOutput:
    call_id: str
    output: str


@dataclass
class TextDelta:
    text: str


@dataclass
class StepDone:
    response_id: str
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)


StepEvent = TextDelta | StepDone


class LLMError(RuntimeError):
    """The provider failed (overload, network, bad request). Safe to show a retry button."""


class Provider(Protocol):
    def step(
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
        """Stream one model call. Either `input_items` (first step) or
        `previous_response_id` + `tool_outputs` (a tool round trip) is given.

        `json_schema` ({"name", "schema"}): the reply must be JSON matching this strict schema
        (used for writing feedback); the text of StepDone is that JSON."""
        ...
