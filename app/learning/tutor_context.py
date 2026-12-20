"""What the tutor is told about the learner's practice (plan §4.6–4.7), as LEARNER PROFILE lines.

The correct answer of a linked question is only included once the learner has seen it (solved,
or shown after 3 wrong practice tries). Before that the tutor checks with sympy_tool like any
other turn: a model that holds the answer can let it slip, so it simply doesn't get it.
"""

import json
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AssignmentItem, Attempt, Item, Mastery
from app.learning import mastery as mm
from app.learning.skills import find_skill, get_graph

WEAK_SKILLS_SHOWN = 3
ANSWERS_SHOWN = 3
MISTAKES_SHOWN = 3


def _pct(m: Mastery) -> str:
    return f"{m.correct}/{m.attempts} đúng" if m.attempts else "chưa làm"


async def learner_picture_lines(
    db: AsyncSession, profile_id: str, subject: str = "math", now: datetime | None = None
) -> list[str]:
    """What practice and homework show about the learner in this subject, so the tutor knows them:
    weak skills (with their latest mistakes), skills on the way, strong ones, reviews that are due.
    Skill codes are given so the tutor can make focused homework (make_homework)."""
    now = now or datetime.now(UTC)
    graph = get_graph(subject)
    rows = [
        m
        for m in (await db.scalars(select(Mastery).where(Mastery.profile_id == profile_id))).all()
        if m.skill in graph.by_code
    ]
    if not rows:
        return ["practice_history: none yet in this subject"]
    by_level: dict[str, list[Mastery]] = {}
    for m in sorted(rows, key=lambda m: m.p_known):
        by_level.setdefault(mm.level(m), []).append(m)

    def name(m: Mastery) -> str:
        return f"{graph.by_code[m.skill].name} [{m.skill}]"

    lines: list[str] = []
    weak = by_level.get("weak", [])[:WEAK_SKILLS_SHOWN]
    if weak:
        lines.append("weak_skills: " + "; ".join(f"{name(m)} ({_pct(m)})" for m in weak))
        wrong = (
            await db.scalars(
                select(Attempt)
                .where(
                    Attempt.profile_id == profile_id,
                    Attempt.skill.in_([m.skill for m in weak]),
                    Attempt.correct.is_(False),
                )
                .order_by(Attempt.created_at.desc())
                .limit(MISTAKES_SHOWN)
            )
        ).all()
        if wrong:
            mistakes = [
                {
                    "skill": graph.by_code[a.skill].name,
                    "answer": a.response[:60],
                    "grader": (a.feedback or "")[:120],
                    "wrong_step": a.error_step,
                }
                for a in wrong
            ]
            lines.append("recent_mistakes: " + json.dumps(mistakes, ensure_ascii=False))
    learning = by_level.get("learning", [])[:3]
    if learning:
        lines.append("improving_skills: " + "; ".join(f"{name(m)} ({_pct(m)})" for m in learning))
    strong = list(reversed(by_level.get("strong", [])))[:3]
    if strong:
        lines.append("strong_skills: " + "; ".join(graph.by_code[m.skill].name for m in strong))

    def due(m: Mastery) -> datetime | None:
        d = m.due_at
        return d if d is None or d.tzinfo else d.replace(tzinfo=UTC)

    review = [m for m in rows if m.attempts and due(m) and due(m) <= now][:3]
    if review:
        lines.append("review_due: " + "; ".join(name(m) for m in review))
    return lines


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
