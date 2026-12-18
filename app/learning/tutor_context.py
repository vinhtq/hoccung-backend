"""What the tutor is told about the learner's practice (plan §4.6–4.7), as LEARNER PROFILE lines.

The correct answer of a linked question is only included once the learner has seen it (solved,
or shown after 3 wrong practice tries). Before that the tutor checks with sympy_tool like any
other turn: a model that holds the answer can let it slip, so it simply doesn't get it.
"""

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AssignmentItem, Attempt, Item, Mastery
from app.learning import mastery as mm
from app.learning.skills import find_skill, get_graph

WEAK_SKILLS_SHOWN = 3
ANSWERS_SHOWN = 3


async def weak_skill_lines(db: AsyncSession, profile_id: str, subject: str = "math") -> list[str]:
    graph = get_graph(subject)
    rows = (await db.scalars(select(Mastery).where(Mastery.profile_id == profile_id))).all()
    weak = sorted(
        (m for m in rows if mm.level(m) == "weak" and m.skill in graph.by_code), key=lambda m: m.p_known
    )
    names = [graph.by_code[m.skill].name for m in weak[:WEAK_SKILLS_SHOWN]]
    return [f"weak_skills: {'; '.join(names)}"] if names else []


async def linked_item_lines(db: AsyncSession, item: Item, profile_id: str) -> list[str]:
    skill = find_skill(item.skill)
    attempts = (
        await db.scalars(
            select(Attempt)
            .where(Attempt.item_id == item.id, Attempt.profile_id == profile_id)
            .order_by(Attempt.created_at)
        )
    ).all()
    homework = (
        await db.scalar(select(AssignmentItem.id).where(AssignmentItem.item_id == item.id))
    ) is not None
    solved = any(a.correct for a in attempts)
    revealed = solved or (not homework and len(attempts) >= 3)
    answers = [
        {
            "answer": a.response,
            "steps": a.steps or [],
            "correct": a.correct,
            "grader": a.feedback,
            "wrong_step": a.error_step,
        }
        for a in attempts[-ANSWERS_SHOWN:]
    ]
    lines = [
        f"linked_question_skill: {skill.name if skill else item.skill}",
        f"linked_question_is_homework: {'yes' if homework else 'no'}",
        f"linked_question: {json.dumps(item.prompt, ensure_ascii=False)}",
        f"learner_answers: {json.dumps(answers, ensure_ascii=False)}",
        f"answer_revealed: {'yes' if revealed else 'no'}",
    ]
    if revealed:
        lines.append(f"correct_answer: {item.answer.get('display')}")
    return lines
