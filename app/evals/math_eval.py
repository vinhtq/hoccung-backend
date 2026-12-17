"""Maths accuracy eval (plan §8 Phase 1 target: ≥ 98% on 300 questions; §9).

The tutor is Socratic and won't hand over final answers to a learner, so the eval runs the same
tutor (same system prompt, tools and model routing) with one extra developer note: solve fully
and end with "ĐÁP ÁN: …". The final answer is marked by the same SymPy grader as practice. This
measures solving accuracy, not teaching quality (that needs its own review).

    uv run python -m app.evals.math_eval build --n 300 --out ../hoccung-content/evals/math-300.jsonl
    uv run python -m app.evals.math_eval run --set ../hoccung-content/evals/math-300.jsonl --limit 20

With HOCCUNG_LLM_PROVIDER=openai a run calls the API and costs money: it needs --confirm-cost.
"""

import argparse
import asyncio
import json
import random
import re
import statistics
import sys
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from app.config import get_settings
from app.learning.generators import VERSION, generate
from app.learning.grading import ANSWER_FORMAT
from app.learning.skills import get_graph
from app.llm.base import LLMError
from app.llm.routing import choose_model, get_provider, models
from app.orchestrator.tutor import TurnResult, run_turn
from app.sci.runner import run_grade, shutdown

TARGET = 0.98
EVAL_NOTE = (
    "EVAL MODE: this is an automatic accuracy test; no learner is reading. Solve the question "
    "completely, using sympy_tool for every calculation. End with one last line: `ĐÁP ÁN: ` "
    "followed by the final answer in plain text (no LaTeX, no $), in this format: {fmt}"
)


# ---------------------------------------------------------------- building a frozen set


def build_set(n: int = 300, seed: int = 2026) -> list[dict]:
    """n questions spread evenly over every skill and difficulty. Deterministic for a seed."""
    rng = random.Random(seed)
    skills = get_graph().skills
    out = []
    for i in range(n):
        skill = skills[i % len(skills)]
        difficulty = 1 + (i // len(skills)) % 3
        s = rng.randrange(2**31)
        q = generate(skill.code, difficulty, s)
        out.append(
            {
                "id": f"{skill.code}/d{difficulty}/{s}",
                "skill": skill.code,
                "grade": skill.grade,
                "difficulty": difficulty,
                "seed": s,
                "generator_version": VERSION,
                **q,
            }
        )
    return out


# ---------------------------------------------------------------- reading the model's answer

_FINAL = re.compile(r"(?:ĐÁP ÁN|ĐÁP SỐ|DAP AN|FINAL ANSWER)\s*[:：]\s*(.+)", re.IGNORECASE)
_LATEX = [
    (r"\\left|\\right", ""),
    (r"\\[,;:! ]", " "),
    (r"\\cdot|\\times", "*"),
    (r"\\div", "/"),
    (r"\\pi", "pi"),
    (r"\\infty", "oo"),
    (r"\\leq?\b", "<="),
    (r"\\geq?\b", ">="),
    (r"\\neq?\b", "!="),
    (r"\\pm", "±"),
    (r"\\\{|\\\}", ""),
    (r"\\(?:text|mathrm|mathbf)\{([^{}]*)\}", r"\1"),
    (r"\\sqrt\{([^{}]*)\}", r"sqrt(\1)"),
    (r"\\[dt]?frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)"),
    (r"\^\{([^{}]*)\}", r"^(\1)"),
    (r"\\ln\b", "ln"),
    (r"\\log\b", "log"),
    (r"\\(sin|cos|tan)\b", r"\1"),
]


def latex_to_plain(s: str) -> str:
    s = s.replace("$", "").replace("\\(", "").replace("\\)", "")
    for _ in range(4):  # nested \frac{\sqrt{3}}{2} needs more than one pass
        before = s
        for pattern, repl in _LATEX:
            s = re.sub(pattern, repl, s)
        if s == before:
            break
    return " ".join(s.split())


def extract_answer(text: str) -> str | None:
    matches = _FINAL.findall(text or "")
    if not matches:
        return None
    answer = matches[-1].strip().strip("*").strip()
    answer = re.sub(r"[.。]\s*$", "", answer)
    return latex_to_plain(answer) or None


# ---------------------------------------------------------------- running


def profile_block(q: dict) -> str:
    grade = q["grade"]
    return "\n".join(
        [
            "name: Eval",
            f"age: {grade + 6}",
            f"grade: {grade}",
            f"kids_mode: {'yes' if grade <= 4 else 'no'}",
            "subject: math",
            "mode: tutor",
            "homework_full_solution: allowed",
        ]
    )


async def run_one(q: dict, model_choice: str) -> dict:
    grade = q["grade"]
    if model_choice == "routed":
        model = choose_model(subject="math", text=q["prompt"], tier="full", age=grade + 6)
    else:
        model = models()[model_choice]
    fmt = q["data"].get("answer_format") or ANSWER_FORMAT[q["kind"]]
    result = TurnResult()
    started = time.perf_counter()
    status, extracted, graded = "error", None, None
    try:
        async for _ in run_turn(
            provider=get_provider(),
            model=model,
            profile_block=profile_block(q),
            history=[],
            user_text=q["prompt"],
            saver=False,
            max_tool_rounds=get_settings().max_tool_rounds,
            result=result,
            note=EVAL_NOTE.format(fmt=fmt),
        ):
            pass
        extracted = extract_answer(result.text)
        if extracted is None:
            status = "no_answer"
        else:
            graded = await run_grade(
                {"kind": q["kind"], "answer": q["answer"], "data": q["data"], "response": extracted}
            )
            if graded["status"] != "graded":
                status = "unreadable"
            else:
                status = "correct" if graded["correct"] else "wrong"
    except LLMError as e:
        result.text = f"LLMError: {e}"
    return {
        "id": q["id"],
        "skill": q["skill"],
        "grade": grade,
        "difficulty": q["difficulty"],
        "kind": q["kind"],
        "model": model.id,
        "status": status,
        "extracted": extracted,
        "key": q["answer"].get("display"),
        "feedback": graded.get("feedback") if graded else None,
        "sympy_calls": sum(1 for t in result.tool_calls if t["name"] == "sympy_tool"),
        "input_tokens": result.usage.input,
        "cached_tokens": result.usage.cached,
        "output_tokens": result.usage.output,
        "cost_usd": result.usage.cost_usd(model.price),
        "seconds": round(time.perf_counter() - started, 2),
        "reply": result.text,
    }


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    correct = sum(r["status"] == "correct" for r in rows)

    def acc(group: str) -> dict:
        buckets: dict = defaultdict(list)
        for r in rows:
            buckets[r[group]].append(r["status"] == "correct")
        return {k: round(sum(v) / len(v), 3) for k, v in sorted(buckets.items())}

    by_skill = acc("skill")
    statuses: dict = defaultdict(int)
    for r in rows:
        statuses[r["status"]] += 1
    seconds = sorted(r["seconds"] for r in rows) or [0]
    cost = sum(r["cost_usd"] for r in rows)
    usd_to_vnd = get_settings().usd_to_vnd
    return {
        "questions": n,
        "correct": correct,
        "accuracy": round(correct / n, 4) if n else 0,
        "target": TARGET,
        "passed": n > 0 and correct / n >= TARGET,
        "by_status": dict(statuses),
        "by_grade": acc("grade"),
        "by_difficulty": acc("difficulty"),
        "by_kind": acc("kind"),
        "weakest_skills": sorted(by_skill.items(), key=lambda kv: kv[1])[:8],
        "sympy_use_rate": round(sum(r["sympy_calls"] > 0 for r in rows) / n, 3) if n else 0,
        "cost_usd": round(cost, 4),
        "cost_vnd_per_question": round(cost * usd_to_vnd / n) if n else 0,
        "p50_seconds": statistics.median(seconds),
        "p90_seconds": seconds[int(0.9 * (len(seconds) - 1))],
        "models": sorted({r["model"] for r in rows}),
    }


def summary_markdown(s: dict, set_path: str) -> str:
    lines = [
        f"# Maths eval — {datetime.now(UTC):%Y-%m-%d %H:%M} UTC",
        "",
        f"Set: `{set_path}` · models: {', '.join(s['models'])}",
        "",
        f"**Accuracy {s['accuracy']:.1%}** ({s['correct']}/{s['questions']}), target {s['target']:.0%}: "
        + ("passed" if s["passed"] else "not passed"),
        "",
        f"Statuses: {s['by_status']} · SymPy used in {s['sympy_use_rate']:.0%} of questions",
        f"Cost: ${s['cost_usd']} total, {s['cost_vnd_per_question']} VND per question · "
        f"p50 {s['p50_seconds']} s, p90 {s['p90_seconds']} s",
        "",
        "| Grade | Accuracy |",
        "|---|---|",
        *[f"| {g} | {a:.0%} |" for g, a in s["by_grade"].items()],
        "",
        "Weakest skills: " + ", ".join(f"{k} {v:.0%}" for k, v in s["weakest_skills"]),
    ]
    return "\n".join(lines) + "\n"


async def run_set(questions: list[dict], model_choice: str, concurrency: int) -> list[dict]:
    sem = asyncio.Semaphore(concurrency)
    done = 0

    async def one(q: dict) -> dict:
        nonlocal done
        async with sem:
            row = await run_one(q, model_choice)
        done += 1
        print(f"[{done}/{len(questions)}] {row['status']:<10} {q['id']}", file=sys.stderr)
        return row

    return await asyncio.gather(*(one(q) for q in questions))


def load_set(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.evals.math_eval")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="write a frozen question set (JSONL)")
    b.add_argument("--n", type=int, default=300)
    b.add_argument("--seed", type=int, default=2026)
    b.add_argument("--out", type=Path, required=True)
    r = sub.add_parser("run", help="run the tutor on a set and grade it")
    r.add_argument("--set", type=Path, required=True)
    r.add_argument("--limit", type=int)
    r.add_argument("--model", choices=["routed", "strong", "cheap"], default="routed")
    r.add_argument("--concurrency", type=int, default=4)
    r.add_argument("--out", type=Path, default=Path("eval-results"))
    r.add_argument("--confirm-cost", action="store_true", help="required with the openai provider")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # Vietnamese text on a Windows console

    if args.cmd == "build":
        questions = build_set(args.n, args.seed)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in questions), encoding="utf-8"
        )
        print(f"wrote {len(questions)} questions to {args.out}")
        return 0

    questions = load_set(args.set)[: args.limit]
    if get_settings().llm_provider == "openai" and not args.confirm_cost:
        print(f"{len(questions)} questions would call the OpenAI API. Add --confirm-cost to run.")
        return 2
    try:
        rows = asyncio.run(run_set(questions, args.model, args.concurrency))
    finally:
        shutdown()
    summary = summarize(rows)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    out = args.out / stamp
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "summary.md").write_text(summary_markdown(summary, str(args.set)), encoding="utf-8")
    print(summary_markdown(summary, str(args.set)))
    print(f"results in {out}")
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
