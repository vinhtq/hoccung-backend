"""Practice, homework, progress and the parent report (plan §4.5–4.6): every subject with a pack
(skills.READY_SUBJECTS: maths, physics).

Practice never uses AI turns: questions come from generators and SymPy grades them, so a learner
who is out of AI turns for the day can keep practising (screen-index state 15).
"""

import secrets
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.account.security import as_utc, current_profile, current_session
from app.chat.budget import budget_day
from app.chat.routes import conversation_out
from app.db.models import (
    Assignment,
    AssignmentItem,
    Attempt,
    AuthSession,
    Conversation,
    DailyUsage,
    Family,
    Item,
    Mastery,
    Profile,
)
from app.db.session import get_db
from app.learning import mastery as mm
from app.learning.generators import VERSION
from app.learning.select import Pick, homework_picks, learner_grade, next_pick, pools, root_cause
from app.learning.skills import READY_SUBJECTS, Skill, find_skill, get_graph
from app.learning.subjects import require_subject, subjects_for
from app.sci.runner import run_generate, run_grade

router = APIRouter(prefix="/v1", tags=["learning"])

REVEAL_AFTER_TRIES = 3  # practice: show the answer after this many wrong tries
REPORT_MIN_ATTEMPTS = 5  # fewer answers than this → "report not ready yet"
MAX_TIME_PER_ATTEMPT_MS = 10 * 60_000  # a tab left open doesn't count as study time


# ---------------------------------------------------------------- helpers


def plan_active(family: Family) -> bool:
    if family.status in ("paused", "cancelled"):
        return False
    if family.status == "trial" and family.trial_ends_at and as_utc(family.trial_ends_at) < datetime.now(UTC):
        return False  # expired trial: review only, data kept 30 days
    return True


def require_active(session: AuthSession) -> None:
    if not plan_active(session.user.family):
        raise HTTPException(402, "plan_inactive")


async def parent_profile(
    profile_id: str, session: AuthSession = Depends(current_session), db: AsyncSession = Depends(get_db)
) -> Profile:
    """A learner of this family, seen from the parent area (no learner active on this device)."""
    if session.profile_id:
        raise HTTPException(403, "parent_area_only")
    profile = await db.get(Profile, profile_id)
    if profile is None or profile.deleted_at or profile.family_id != session.user.family_id:
        raise HTTPException(404, "profile_not_found")
    return profile


async def mastery_rows(db: AsyncSession, profile_id: str) -> dict[str, Mastery]:
    rows = await db.scalars(select(Mastery).where(Mastery.profile_id == profile_id))
    return {m.skill: m for m in rows}


SubjectField = Field(default="math", max_length=16)


def subject_or_404(subject: str) -> str:
    if subject not in READY_SUBJECTS:
        raise HTTPException(404, "subject_not_ready")
    return subject


def skill_or_404(code: str) -> Skill:
    skill = find_skill(code)
    if skill is None:
        raise HTTPException(404, "skill_not_found")
    return skill


def solution(item: Item) -> dict:
    out = {"display": item.answer.get("display"), "tex": item.answer.get("tex")}
    if item.answer.get("explain"):
        out["explain"] = item.answer["explain"]  # Ngữ văn: why this answer is right
    return out


def item_out(item: Item, state: dict | None = None) -> dict:
    skill = find_skill(item.skill)
    out = {
        "id": item.id,
        "subject": item.subject,
        "skill": item.skill,
        "skill_name": skill.name if skill else item.skill,
        "kind": item.kind,
        "prompt": item.prompt,
        "choices": item.data.get("choices"),
        "answer_format": item.data.get("answer_format"),
        "units": item.data.get("units"),
        "passage": item.data.get("passage"),  # Ngữ văn: the text the question is about
        "figure": item.data.get("figure"),  # drawn under the question (geometry or clock)
        "steps": bool(item.data.get("steps")),
        "difficulty": item.difficulty,
    }
    if state is not None:
        out["state"] = state
    return out


def mastery_out(code: str, m: Mastery | None) -> dict:
    lv = mm.level(m)
    return {
        "skill": code,
        "p_known": round(m.p_known, 3) if m else None,
        "level": lv,
        "level_name": mm.LEVEL_NAMES[lv],
        "attempts": m.attempts if m else 0,
        "correct": m.correct if m else 0,
        # the share of right first tries among the latest answers ("vững" from 80%)
        "recent_right": mm.recent_score(m)[0] if m else 0,
        "recent_answered": mm.recent_score(m)[1] if m else 0,
        "due_at": as_utc(m.due_at).isoformat() if m and m.due_at else None,
    }


async def make_items(
    db: AsyncSession, profile: Profile, picks: list[Pick], rows: dict[str, Mastery]
) -> list[Item]:
    grade = learner_grade(profile.grade, profile.birth_year)
    specs = [
        {
            "code": p.skill.code,
            "difficulty": mm.difficulty_for(rows.get(p.skill.code), p.skill.grade, grade),
            "seed": secrets.randbelow(2**31),
        }
        for p in picks
    ]
    try:
        drafts = await run_generate(specs)
    except TimeoutError as e:
        raise HTTPException(503, "generator_busy") from e
    items = []
    for pick, spec, draft in zip(picks, specs, drafts, strict=True):
        item = Item(
            profile_id=profile.id,
            subject=pick.skill.subject,
            skill=spec["code"],
            generator=f"{spec['code']}@{VERSION}",
            seed=spec["seed"],
            difficulty=spec["difficulty"],
            kind=draft["kind"],
            prompt=draft["prompt"],
            data=draft["data"],
            answer=draft["answer"],
        )
        db.add(item)
        items.append(item)
    return items


def item_states(attempts: list[Attempt], homework: bool) -> dict[str, dict]:
    """Per item: tries, solved, last feedback, and whether the answer may be shown."""
    by_item: dict[str, list[Attempt]] = defaultdict(list)
    for a in sorted(attempts, key=lambda a: as_utc(a.created_at)):
        by_item[a.item_id].append(a)
    states = {}
    for item_id, tries in by_item.items():
        solved = any(a.correct for a in tries)
        states[item_id] = {
            "tries": len(tries),
            "solved": solved,
            "first_try_correct": tries[0].correct,
            "done": solved or len(tries) >= REVEAL_AFTER_TRIES,
            "last_feedback": tries[-1].feedback,
            "last_answer": tries[-1].response,
            "reveal": solved or (not homework and len(tries) >= REVEAL_AFTER_TRIES),
        }
    return states


# ---------------------------------------------------------------- skills and practice


@router.get("/learning/skills")
async def list_skills(subject: str = "math") -> dict:
    subject_or_404(subject)
    return {"subject": subject, "skills": [s.as_dict() for s in get_graph(subject).skills]}


class PracticeIn(BaseModel):
    subject: str = SubjectField
    skill: str | None = Field(default=None, max_length=48)


@router.post("/practice/next", status_code=201)
async def practice_next(
    body: PracticeIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict:
    require_active(session)
    rows = await mastery_rows(db, profile.id)
    if body.skill:
        pick = Pick(skill_or_404(body.skill), "current")
        require_subject(profile, pick.skill.subject)
    else:
        graph = get_graph(require_subject(profile, subject_or_404(body.subject)))
        pick = next_pick(graph, rows, learner_grade(profile.grade, profile.birth_year))
    (item,) = await make_items(db, profile, [pick], rows)
    await db.commit()
    return item_out(item) | {"reason": pick.reason}


class AttemptIn(BaseModel):
    answer: str = Field(min_length=1, max_length=500)
    steps: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=20)
    homework_id: str | None = None
    time_ms: int | None = Field(default=None, ge=0, le=3_600_000)


@router.post("/items/{item_id}/attempts")
async def answer_item(
    item_id: str,
    body: AttemptIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict:
    require_active(session)
    item = await db.get(Item, item_id)
    if item is None or item.profile_id != profile.id:
        raise HTTPException(404, "item_not_found")
    if item.status != "active":
        raise HTTPException(409, "item_hidden")
    if body.homework_id:
        link = await db.scalar(
            select(AssignmentItem)
            .join(Assignment)
            .where(
                AssignmentItem.assignment_id == body.homework_id,
                AssignmentItem.item_id == item.id,
                Assignment.profile_id == profile.id,
            )
        )
        if link is None:
            raise HTTPException(404, "homework_item_not_found")
    else:
        # An item that belongs to a homework set is always answered as homework.
        link = await db.scalar(select(AssignmentItem).where(AssignmentItem.item_id == item.id))
    homework_id = link.assignment_id if link else None

    result = await run_grade(
        {
            "kind": item.kind,
            "answer": item.answer,
            "data": item.data,
            "response": body.answer,
            "steps": body.steps,
        }
    )
    if result["status"] != "graded":
        return {"status": "invalid", "feedback": result["feedback"]}

    previous = (
        await db.scalars(select(Attempt).where(Attempt.item_id == item.id, Attempt.profile_id == profile.id))
    ).all()
    first_try = not previous
    attempt = Attempt(
        profile_id=profile.id,
        item_id=item.id,
        assignment_id=homework_id,
        skill=item.skill,
        response=body.answer,
        steps=body.steps,
        correct=result["correct"],
        score=result["score"],
        error_step=result["error_step"],
        feedback=result["feedback"],
        first_try=first_try,
        time_ms=body.time_ms,
    )
    db.add(attempt)

    m = await db.scalar(select(Mastery).where(Mastery.profile_id == profile.id, Mastery.skill == item.skill))
    if first_try:
        if m is None:
            m = mm.new_mastery(profile.id, item.skill)
            db.add(m)
        mm.record(
            m,
            correct=result["correct"],
            kind=item.kind,
            n_choices=len(item.data.get("choices") or []),
            day=budget_day(),
        )
    await db.commit()

    state = item_states([*previous, attempt], homework=homework_id is not None)[item.id]
    out = {
        "status": "graded",
        "correct": result["correct"],
        "score": result["score"],
        "feedback": result["feedback"],
        "error_step": result["error_step"],
        "tries": state["tries"],
        "done": state["done"],
        "mastery": mastery_out(item.skill, m),
    }
    if state["reveal"]:
        out["solution"] = solution(item)
    return out


@router.post("/items/{item_id}/report")
async def report_item(
    item_id: str, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    """'This question is wrong': hidden until an admin checks it (plan §4.8)."""
    item = await db.get(Item, item_id)
    if item is None or item.profile_id != profile.id:
        raise HTTPException(404, "item_not_found")
    if item.status == "active":
        item.status = "reported"
        await db.commit()
    return {"ok": True}


@router.post("/items/{item_id}/ask", status_code=201)
async def ask_tutor(
    item_id: str, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    """Open a tutor chat about this question ("Hỏi Học cùng"). The tutor sees the question, the
    learner's answers and the grader's feedback; no AI turn is used until a message is sent."""
    item = await db.get(Item, item_id)
    if item is None or item.profile_id != profile.id:
        raise HTTPException(404, "item_not_found")
    skill = find_skill(item.skill)
    conv = Conversation(
        profile_id=profile.id,
        subject=item.subject,
        mode="tutor",
        item_id=item.id,
        title=f"Hỏi về: {skill.name if skill else item.skill}"[:120],
    )
    db.add(conv)
    await db.commit()
    return conversation_out(conv)


# ---------------------------------------------------------------- homework


class HomeworkIn(BaseModel):
    subject: str = SubjectField
    count: int = Field(default=10, ge=3, le=30)
    skill: str | None = Field(default=None, max_length=48)
    due_in_days: int = Field(default=7, ge=1, le=30)
    title: str | None = Field(default=None, max_length=120)


async def _create_homework(
    db: AsyncSession, profile: Profile, body: HomeworkIn, created_by: str, user_id: str | None
) -> Assignment:
    focus = skill_or_404(body.skill) if body.skill else None
    subject = require_subject(profile, focus.subject if focus else subject_or_404(body.subject))
    rows = await mastery_rows(db, profile.id)
    picks = homework_picks(
        get_graph(subject), rows, learner_grade(profile.grade, profile.birth_year), body.count, focus=focus
    )
    items = await make_items(db, profile, picks, rows)
    now = datetime.now(UTC)
    title = body.title or (f"Bài tập: {focus.name}" if focus else f"Bài tập ngày {now:%d/%m}")
    hw = Assignment(
        profile_id=profile.id,
        subject=subject,
        title=title,
        created_by=created_by,
        created_by_user_id=user_id,
        due_at=now + timedelta(days=body.due_in_days),
    )
    db.add(hw)
    await db.flush()
    for i, (pick, item) in enumerate(zip(picks, items, strict=True)):
        db.add(AssignmentItem(assignment_id=hw.id, item_id=item.id, position=i, reason=pick.reason))
    await db.commit()
    return hw


def homework_summary(hw: Assignment, attempts: list[Attempt]) -> dict:
    states = item_states(attempts, homework=True)
    total = len(hw.items)
    done = sum(1 for ai in hw.items if states.get(ai.item_id, {}).get("done"))
    solved = sum(1 for ai in hw.items if states.get(ai.item_id, {}).get("solved"))
    status = "done" if done == total else "overdue" if as_utc(hw.due_at) < datetime.now(UTC) else "open"
    return {
        "id": hw.id,
        "title": hw.title,
        "subject": hw.subject,
        "created_by": hw.created_by,
        "due_at": as_utc(hw.due_at).isoformat(),
        "created_at": as_utc(hw.created_at).isoformat(),
        "total": total,
        "done": done,
        "solved": solved,
        "status": status,
    }


async def _homework_with_attempts(
    db: AsyncSession, profile_id: str
) -> list[tuple[Assignment, list[Attempt]]]:
    homeworks = (
        await db.scalars(
            select(Assignment)
            .where(Assignment.profile_id == profile_id)
            .options(selectinload(Assignment.items))
            .order_by(Assignment.created_at.desc())
            .limit(50)
        )
    ).all()
    ids = [hw.id for hw in homeworks]
    attempts = (await db.scalars(select(Attempt).where(Attempt.assignment_id.in_(ids)))).all() if ids else []
    by_hw: dict[str, list[Attempt]] = defaultdict(list)
    for a in attempts:
        by_hw[a.assignment_id].append(a)
    return [(hw, by_hw[hw.id]) for hw in homeworks]


@router.post("/homework", status_code=201)
async def create_homework(
    body: HomeworkIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict:
    require_active(session)
    hw = await _create_homework(db, profile, body, "learner", None)
    return await homework_detail(hw.id, profile, db)


@router.get("/homework")
async def list_homework(
    profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> list[dict]:
    return [homework_summary(hw, attempts) for hw, attempts in await _homework_with_attempts(db, profile.id)]


@router.get("/homework/{homework_id}")
async def homework_detail(
    homework_id: str, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    hw = await db.scalar(
        select(Assignment)
        .where(Assignment.id == homework_id, Assignment.profile_id == profile.id)
        .options(selectinload(Assignment.items).selectinload(AssignmentItem.item))
    )
    if hw is None:
        raise HTTPException(404, "homework_not_found")
    attempts = (await db.scalars(select(Attempt).where(Attempt.assignment_id == hw.id))).all()
    states = item_states(list(attempts), homework=True)
    items = []
    for ai in hw.items:
        state = states.get(ai.item_id, {"tries": 0, "solved": False, "done": False, "reveal": False})
        out = item_out(ai.item, state) | {"reason": ai.reason}
        if state["reveal"]:
            out["solution"] = solution(ai.item)
        items.append(out)
    return homework_summary(hw, list(attempts)) | {"items": items}


# ---------------------------------------------------------------- today's suggestions

TODAY_TEXT = {
    # label on the button, then what the learner "says" to the tutor when they tap it
    "weak": ("Luyện lại: {name}", "Mình còn yếu phần «{name}». Giúp mình luyện lại từng bước nhé!"),
    "review": ("Ôn lại: {name}", "Mình muốn ôn lại «{name}» cho nhớ lâu. Cho mình vài câu nhé!"),
    "current": ("Học tiếp: {name}", "Mình muốn học tiếp phần «{name}». Bắt đầu từ ví dụ dễ nhé!"),
}


def today_suggestions(
    rows: dict[str, Mastery], grade: int, subjects: list[str], homework: list[dict], limit: int = 4
) -> list[dict]:
    """What to do now, for the chat's start screen: unfinished homework first, then a weak skill,
    a review that is due, and the next topic (plan §4.5), at most one of each kind per subject."""
    out: list[dict] = []
    open_hw = sorted(
        (h for h in homework if h["status"] != "done"),
        key=lambda h: (h["status"] != "overdue", h["due_at"]),
    )
    for h in open_hw[:2]:
        out.append(
            {
                "kind": "homework",
                "subject": h["subject"],
                "homework_id": h["id"],
                "label": f"Làm tiếp bài tập: {h['title']} ({h['done']}/{h['total']} câu)",
                "overdue": h["status"] == "overdue",
            }
        )
    by_subject = {s: pools(get_graph(s), rows, grade) for s in subjects if s in READY_SUBJECTS}
    touched = {s for s in by_subject if any(c in get_graph(s).by_code for c in rows)}
    for kind in ("weak", "review", "current"):
        for subject, p in by_subject.items():
            if kind == "current" and subject not in touched and touched:
                continue  # a returning learner: next topics only in the subjects they use
            if not p[kind]:
                continue
            skill = p[kind][0]
            label, prompt = TODAY_TEXT[kind]
            out.append(
                {
                    "kind": kind,
                    "subject": subject,
                    "skill": skill.code,
                    "label": label.format(name=skill.name),
                    "prompt": prompt.format(name=skill.name),
                }
            )
    return out[:limit]


@router.get("/learning/today")
async def today(profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)) -> dict:
    """Suggestions for the start of a session, so the tutor opens with what to do next."""
    rows = await mastery_rows(db, profile.id)
    homework = [homework_summary(hw, a) for hw, a in await _homework_with_attempts(db, profile.id)]
    grade = learner_grade(profile.grade, profile.birth_year)
    subjects = subjects_for(profile.grade, profile.birth_year)
    return {
        "returning": bool(rows) or bool(homework),
        "suggestions": today_suggestions(rows, grade, subjects, homework),
    }


# ---------------------------------------------------------------- progress and reports


def _progress(rows: dict[str, Mastery], grade: int, subject: str = "math") -> dict:
    graph = get_graph(subject)
    skills = []
    counts = dict.fromkeys(mm.LEVEL_NAMES, 0)
    for s in graph.skills:
        m = rows.get(s.code)
        lv = mm.level(m)
        counts[lv] += 1
        skills.append(s.as_dict() | mastery_out(s.code, m))
    p = pools(graph, rows, grade)
    next_steps = [
        {"skill": s.code, "name": s.name, "reason": reason}
        for reason in ("weak", "current", "review")
        for s in p[reason][:1]
    ]
    return {"subject": subject, "grade": grade, "levels": counts, "skills": skills, "next_steps": next_steps}


@router.get("/learning/progress")
async def my_progress(
    profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db), subject: str = "math"
) -> dict:
    """The learner's skill map ("Progress and skill map" screen) for one subject."""
    rows = await mastery_rows(db, profile.id)
    return _progress(rows, learner_grade(profile.grade, profile.birth_year), subject_or_404(subject))


@router.get("/parent/profiles/{profile_id}/progress")
async def child_progress(
    profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db), subject: str = "math"
) -> dict:
    rows = await mastery_rows(db, profile.id)
    return _progress(rows, learner_grade(profile.grade, profile.birth_year), subject_or_404(subject))


@router.post("/parent/profiles/{profile_id}/homework", status_code=201)
async def assign_homework(
    body: HomeworkIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(parent_profile),
    db: AsyncSession = Depends(get_db),
) -> dict:
    require_active(session)
    hw = await _create_homework(db, profile, body, "parent", session.user_id)
    return (await _homework_with_attempts_one(db, hw.id)) | {"profile_id": profile.id}


async def _homework_with_attempts_one(db: AsyncSession, homework_id: str) -> dict:
    hw = await db.scalar(
        select(Assignment).where(Assignment.id == homework_id).options(selectinload(Assignment.items))
    )
    attempts = (await db.scalars(select(Attempt).where(Attempt.assignment_id == homework_id))).all()
    return homework_summary(hw, list(attempts))


async def _writing_lines(db: AsyncSession, profile_id: str, since: datetime) -> list[dict]:
    """Ngữ văn writing in the period: what was written and how each checklist point went.
    The text itself stays with the learner; parents see the task and the feedback levels."""
    from app.db.models import Writing
    from app.learning.writing import tasks  # imports this module: keep the import local

    rows = await db.scalars(
        select(Writing)
        .where(Writing.profile_id == profile_id, Writing.created_at >= since)
        .order_by(Writing.created_at.desc())
        .limit(20)
    )
    out = []
    for w in rows:
        task = tasks().get(w.task_id)
        names = {c["id"]: c["name"] for c in task.checklist} if task else {}
        out.append(
            {
                "task_id": w.task_id,
                "title": task.title if task else w.task_id,
                "version": w.version,
                "words": w.word_count,
                "levels": [
                    {"name": names.get(c["id"], c["id"]), "level": c["level"]}
                    for c in w.feedback.get("criteria", [])
                ],
                "created_at": w.created_at.isoformat(),
            }
        )
    return out


@router.get("/parent/profiles/{profile_id}/notes")
async def child_notes(profile: Profile = Depends(parent_profile)) -> list[dict]:
    """What the tutor noted about the child to know them in later sessions (the `remember` tool)."""
    return (profile.memory or {}).get("notes", [])


@router.delete("/parent/profiles/{profile_id}/notes/{index}")
async def delete_child_note(
    index: int, profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db)
) -> list[dict]:
    notes = list((profile.memory or {}).get("notes", []))
    if not 0 <= index < len(notes):
        raise HTTPException(404, "note_not_found")
    del notes[index]
    profile.memory = {**(profile.memory or {}), "notes": notes}
    await db.commit()
    return notes


@router.get("/parent/profiles/{profile_id}/report")
async def child_report(
    profile: Profile = Depends(parent_profile),
    db: AsyncSession = Depends(get_db),
    days: int = Query(default=7, ge=1, le=90),
    subject: str = "math",
) -> dict:
    """Weekly report (plan §4.6): the totals over every subject, one line per subject, and for the
    chosen subject the strengths, weak skills with the questions that show it, the likely root
    cause and next steps. "ready": false while there is too little data in that subject."""
    graph = get_graph(subject_or_404(subject))
    now = datetime.now(UTC)
    since = now - timedelta(days=days)
    grade = learner_grade(profile.grade, profile.birth_year)
    attempts = (
        await db.scalars(
            select(Attempt)
            .where(Attempt.profile_id == profile.id, Attempt.created_at >= since)
            .order_by(Attempt.created_at)
        )
    ).all()
    rows = await mastery_rows(db, profile.id)
    all_first = [a for a in attempts if a.first_try]
    subjects = []
    for code in READY_SUBJECTS:
        g = get_graph(code)
        mine = [a for a in attempts if a.skill in g.by_code]
        mine_first = [a for a in mine if a.first_try]
        if mine:
            subjects.append(
                {
                    "subject": code,
                    "questions": len(mine_first),
                    "answers": len(mine),
                    "accuracy": round(sum(a.correct for a in mine_first) / len(mine_first), 2)
                    if mine_first
                    else None,
                    "time_minutes": round(
                        sum(min(a.time_ms or 0, MAX_TIME_PER_ATTEMPT_MS) for a in mine) / 60_000
                    ),
                    "skills": len({a.skill for a in mine}),
                }
            )
    first = [a for a in all_first if a.skill in graph.by_code]
    ai_turns = await db.scalar(
        select(func.coalesce(func.sum(DailyUsage.full_turns + DailyUsage.saver_turns), 0)).where(
            DailyUsage.profile_id == profile.id, DailyUsage.day >= budget_day(since)
        )
    )
    base = {
        "profile": {"id": profile.id, "display_name": profile.display_name},
        "period": {"from": since.isoformat(), "to": now.isoformat(), "days": days},
        "subject": subject,
        "subjects": subjects,
        "ready": len(first) >= REPORT_MIN_ATTEMPTS,
        "questions": len(all_first),
        "answers": len(attempts),
        "accuracy": round(sum(a.correct for a in all_first) / len(all_first), 2) if all_first else None,
        "time_minutes": round(sum(min(a.time_ms or 0, MAX_TIME_PER_ATTEMPT_MS) for a in attempts) / 60_000),
        "ai_turns": int(ai_turns or 0),
        "writings": await _writing_lines(db, profile.id, since),
    }

    by_skill: dict[str, list[Attempt]] = defaultdict(list)
    for a in first:
        by_skill[a.skill].append(a)
    practiced = [code for code in by_skill if code in graph.by_code]

    def skill_line(code: str) -> dict:
        tries = by_skill[code]
        return {
            "skill": code,
            "name": graph.by_code[code].name,
            "questions": len(tries),
            "accuracy": round(sum(a.correct for a in tries) / len(tries), 2),
        } | mastery_out(code, rows.get(code))

    strengths = sorted(
        (skill_line(c) for c in practiced if mm.level(rows.get(c)) == "strong"),
        key=lambda s: -s["p_known"],
    )[:3]

    weak = []
    wrong_items = {a.item_id for a in first if not a.correct}
    items = (
        {i.id: i for i in (await db.scalars(select(Item).where(Item.id.in_(wrong_items)))).all()}
        if wrong_items
        else {}
    )
    for code in sorted(practiced, key=lambda c: rows[c].p_known if c in rows else 1):
        if mm.level(rows.get(code)) != "weak":
            continue
        examples = [
            {
                "prompt": items[a.item_id].prompt,
                "answer": a.response,
                "feedback": a.feedback,
                "solution": items[a.item_id].answer.get("tex"),
            }
            for a in by_skill[code]
            if not a.correct and a.item_id in items
        ][:2]
        cause = root_cause(graph, code, rows, grade)
        weak.append(
            skill_line(code)
            | {
                "examples": examples,
                "root_cause": {"skill": cause.code, "name": cause.name} if cause else None,
            }
        )

    homeworks = await _homework_with_attempts(db, profile.id)
    hw_status = defaultdict(int)
    for hw, hw_attempts in homeworks:
        hw_status[homework_summary(hw, hw_attempts)["status"]] += 1

    return base | {
        "skills_practiced": [skill_line(c) for c in practiced],
        "strengths": strengths,
        "weak": weak[:5],
        "next_steps": _progress(rows, grade, subject)["next_steps"],
        "homework": {k: hw_status[k] for k in ("open", "overdue", "done")},
    }
