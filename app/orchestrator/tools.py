"""Tools the tutor can call. Definitions are sent in a fixed order so the prompt prefix stays cacheable."""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.sci import math as sci_math
from app.sci.runner import run_math
from app.sci.shape_bank import describe_new
from app.sci.shapes import describe

TOOLS: list[dict] = [
    {
        "type": "function",
        "name": "sympy_tool",
        "description": (
            "Exact maths with SymPy. Use for every calculation, equation, simplification, derivative, "
            "integral and for checking a learner's numeric or algebraic answer."
        ),
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {
                "operation": {"type": "string", "enum": list(sci_math.OPERATIONS)},
                "expression": {
                    "type": "string",
                    "description": "SymPy syntax, e.g. x**2 - 6*x + 5, or an equation 2*x + 1 = 5",
                },
                "variable": {"type": ["string", "null"], "description": "Variable, e.g. x"},
                "other": {"type": ["string", "null"], "description": "Second expression for check_equal"},
            },
            "required": ["operation", "expression", "variable", "other"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "count_shapes",
        "description": (
            "Count exactly the triangles and quadrilaterals in a geometry figure, including the ones "
            "made of smaller parts and at points where lines cross. Call it BEFORE asking a learner to "
            "count shapes in a figure you draw, and again before saying whether their count is right. "
            "Never count shapes by eye."
        ),
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {
                "figure": {
                    "type": "string",
                    "description": "The geometry visual's JSON, exactly as in the visual block",
                },
            },
            "required": ["figure"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "shape_figure",
        "description": (
            "A new shape-counting figure (triangles and quadrilaterals) for a primary learner, with the "
            "exact counts. Use it whenever you give a shape-counting exercise instead of drawing one "
            "yourself; it never repeats a figure already shown in this chat. "
            "level 1 = easy, 2 = a bit harder."
        ),
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {"level": {"type": "integer", "enum": [1, 2]}},
            "required": ["level"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "safety_flag",
        "description": (
            "Call when the learner mentions self-harm, abuse, bullying or being in danger. "
            "The parent is told; the conversation itself is not shared."
        ),
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {
                "category": {"type": "string", "enum": ["self_harm", "abuse", "bullying", "danger", "other"]},
                "note": {"type": "string", "description": "One short sentence, no quotes from the learner"},
            },
            "required": ["category", "note"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "remember",
        "description": (
            "Save one short note about how this learner learns, so later sessions know them: a mistake "
            "they keep making, an explanation or example that worked, what they enjoy, a goal. The learner "
            "and their parent can see the notes. Never personal details (address, school, phone, family "
            "matters, health). Save only what will still matter next week."
        ),
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["mistake", "what_works", "interest", "goal"]},
                "note": {"type": "string", "description": "Vietnamese, at most 120 characters"},
            },
            "required": ["kind", "note"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "make_homework",
        "description": (
            "Create a short homework set focused on one skill (a code from the LEARNER PROFILE, e.g. "
            "m2.add_sub_100_carry), with automatically checked questions. Use it after explaining a "
            "weak skill, when the learner agrees to practise it. It appears in their Bài tập list."
        ),
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {
                "skill": {"type": "string", "description": "Skill code"},
                "count": {"type": "integer", "description": "Number of questions, 3 to 10"},
            },
            "required": ["skill", "count"],
            "additionalProperties": False,
        },
    },
]

TOOL_LABELS = {
    "sympy_tool": "Đang kiểm tra bằng SymPy",
    "count_shapes": "Đang đếm hình",
    "shape_figure": "Đang vẽ hình",
    "safety_flag": "Đang báo cho phụ huynh",
    "remember": "Đang ghi nhớ",
    "make_homework": "Đang tạo bài tập",
}


@dataclass
class ToolContext:
    """What tools that touch the learner's data need; given by the chat service."""

    remember: Callable[[str, str], Awaitable[str]]
    make_homework: Callable[[str, int], Awaitable[str]]
    # Figures already shown in this chat (shape_bank.signature), so shape_figure gives new ones.
    used_figures: frozenset[str] = frozenset()


async def call_tool(name: str, arguments_json: str, ctx: ToolContext | None = None) -> str:
    try:
        args = json.loads(arguments_json)
    except json.JSONDecodeError:
        return "tool error: arguments are not valid JSON"
    if not isinstance(args, dict):
        return "tool error: arguments must be an object"
    if name == "sympy_tool":
        return await run_math(
            {
                "operation": str(args.get("operation", "")),
                "expression": str(args.get("expression", "")),
                "variable": args.get("variable"),
                "other": args.get("other"),
            }
        )
    if name == "count_shapes":
        try:
            figure = json.loads(str(args.get("figure", "")))
            if not isinstance(figure, dict):
                raise ValueError
            return describe(figure)
        except (ValueError, TypeError, KeyError):
            return "tool error: figure must be the geometry visual's JSON object"
    if name == "shape_figure":
        level = 2 if args.get("level") == 2 else 1
        return describe_new(level, ctx.used_figures if ctx else frozenset())
    if name == "safety_flag":
        # Stored with the message (tool_calls) by the chat service; the alert is sent from there.
        return "ok: the parent will be told. Keep caring for the learner; pause the lesson."
    if name in ("remember", "make_homework") and ctx is None:
        return "tool error: not available here"
    if name == "remember":
        note = str(args.get("note", "")).strip()[:120]
        if not note:
            return "tool error: empty note"
        return await ctx.remember(str(args.get("kind", "what_works")), note)
    if name == "make_homework":
        try:
            count = max(3, min(10, int(args.get("count", 5))))
        except (TypeError, ValueError):
            count = 5
        return await ctx.make_homework(str(args.get("skill", "")).strip(), count)
    return f"tool error: unknown tool {name}"
