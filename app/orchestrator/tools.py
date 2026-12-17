"""Tools the tutor can call. Definitions are sent in a fixed order so the prompt prefix stays cacheable."""

import json

from app.sci import math as sci_math
from app.sci.runner import run_math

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
]

TOOL_LABELS = {"sympy_tool": "Đang kiểm tra bằng SymPy", "safety_flag": "Đang báo cho phụ huynh"}


async def call_tool(name: str, arguments_json: str) -> str:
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
    if name == "safety_flag":
        # Stored with the message (tool_calls) by the chat service; the alert is sent from there.
        return "ok: the parent will be told. Keep caring for the learner; pause the lesson."
    return f"tool error: unknown tool {name}"
