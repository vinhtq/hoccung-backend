"""Lộ trình ôn thi (decided 24/12/2026): for lớp 9 (Kỳ thi vào lớp 10) and lớp 12 (Kỳ thi tốt nghiệp
THPT), a week-by-week plan to the exam and "Đề thi thử": a timed set over the exam's scope, marked out
of 10.

The plan is worked out again from the learner's mastery each time (it follows their progress):
1. the topics of the scope not "vững" yet, the weakest first, spread over the weeks ("Học chắc");
2. then a mixed review with one practice test a week ("Ôn tổng hợp");
3. the last FINAL_WEEKS weeks: practice tests and the mistake notebook ("Nước rút").

The practice tests are questions made by the app over the exam's scope, not official papers: the app
says so. Scope: the exam grade and the grade before it (approximate; provinces differ for lớp 10).
"""

import math
import random
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.security import as_utc, current_profile, current_session
from app.chat.budget import budget_day
from app.db.models import Attempt, AuthSession, Profile
from app.db.session import get_db
from app.learning import mastery as mm
from app.learning import rewards as rw
from app.learning.select import Pick, learner_grade
from app.learning.skills import Skill, get_graph
from app.learning.subjects import require_subject

router = APIRouter(prefix="/v1/exam", tags=["exam"])

EXAM_SUBJECTS = {9: ("math", "literature"), 12: ("math", "literature", "physics", "chemistry")}
FINAL_WEEKS = 2
MOCK = {
    "math": (20, 45),
    "literature": (12, 30),
    "physics": (15, 30),
    "chemistry": (15, 30),
}  # questions, minutes
MOCK_GRACE_SECONDS = 120
MOCK_STARS = 3
MOCKS_KEPT = 12
NOTE = "Đề do Học cùng tạo theo phạm vi thi để luyện tập, không phải đề thi chính thức."


def exam_grade(profile: Profile) -> int | None:
    g = learner_grade(profile.grade, profile.birth_year)
    return g if g in EXAM_SUBJECTS else None


def scope(subject: str, grade: int) -> list[Skill]:
    graph = get_graph(subject)
    return sorted((s for s in graph.by_code.values() if s.grade in (grade - 1, grade)), key=lambda s: s.order)


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def plan_weeks(skills: list[Skill], levels: dict[str, str], today: date, exam_day: date) -> list[dict]:
    """The weeks from this one to the exam's, each with what to do."""
    first, last = monday(today), monday(exam_day)
    n_weeks = (last - first).days // 7 + 1
    if exam_day < today:
        return []
    final = min(FINAL_WEEKS, n_weeks)
    rank = {"weak": 0, "new": 1, "learning": 2}
    todo = sorted(
        (s for s in skills if levels.get(s.code) != "strong"),
        key=lambda s: (rank.get(levels.get(s.code), 2), s.order),
    )
    learn_weeks = n_weeks - final
    per_week = math.ceil(len(todo) / learn_weeks) if learn_weeks and todo else 0
    weeks = []
    for i in range(n_weeks):
        start = first + timedelta(days=7 * i)
        row = {
            "n": i + 1,
            "start": start.isoformat(),
            "end": (start + timedelta(days=6)).isoformat(),
            "current": i == 0,
        }
        if i >= n_weeks - final:
            row |= {
                "kind": "final",
                "title": "Nước rút: đề thi thử và sổ tay lỗi sai",
                "skills": [],
                "mocks": 2,
            }
        elif per_week and i * per_week < len(todo):
            chunk = todo[i * per_week : (i + 1) * per_week]
            row |= {
                "kind": "learn",
                "title": "Học chắc: " + ", ".join(s.name for s in chunk),
                "skills": [
                    {"code": s.code, "name": s.name, "level": levels.get(s.code, "new")} for s in chunk
                ],
                "mocks": 0,
            }
        else:
            row |= {
                "kind": "mixed",
                "title": "Ôn tổng hợp và một đề thi thử",
                "skills": [],
                "mocks": 1,
            }
        weeks.append(row)
    return weeks


def plan_out(profile: Profile, subject: str, rows: dict, now: datetime | None = None) -> dict:
    from app.learning.fun import exam_for

    grade = exam_grade(profile)
    exam = exam_for(profile, now)
    skills = scope(subject, grade)
    levels = {s.code: mm.level(rows.get(s.code)) for s in skills}
    today = (now or datetime.now(UTC)).date()
    counts = {k: sum(1 for v in levels.values() if v == k) for k in ("strong", "learning", "weak", "new")}
    mocks = (profile.fun or {}).get("mocks", {}).get(subject, [])
    questions, minutes = MOCK[subject]
    return {
        "exam": exam,
        "grade": grade,
        "subject": subject,
        "subjects": list(EXAM_SUBJECTS[grade]),
        "scope": {"grades": [grade - 1, grade], "total": len(skills), **counts},
        "skills": [
            {"code": s.code, "name": s.name, "grade": s.grade, "level": levels[s.code]} for s in skills
        ],
        "weeks": plan_weeks(skills, levels, today, date.fromisoformat(exam["date"])),
        "mock": {"questions": questions, "minutes": minutes, "stars": MOCK_STARS, "note": NOTE},
        "mocks": list(reversed(mocks)),
    }


def require_exam(profile: Profile, subject: str) -> int:
    grade = exam_grade(profile)
    if grade is None:
        raise HTTPException(404, "no_exam_plan")
    if subject not in EXAM_SUBJECTS[grade]:
        raise HTTPException(422, "subject_not_in_exam")
    require_subject(profile, subject)
    return grade


@router.get("/plan")
async def exam_plan(
    subject: str = "math", profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    from app.learning.routes import mastery_rows

    require_exam(profile, subject)
    return plan_out(profile, subject, await mastery_rows(db, profile.id))


class MockIn(BaseModel):
    subject: str = Field(default="math", max_length=16)


@router.post("/mock", status_code=201)
async def start_mock(
    body: MockIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """A timed set over the scope: every topic once, then more of the weaker ones."""
    from app.learning.fun import _save_run
    from app.learning.routes import item_out, make_items, mastery_rows, require_active

    require_active(session)
    grade = require_exam(profile, body.subject)
    rows = await mastery_rows(db, profile.id)
    skills = scope(body.subject, grade)
    questions, minutes = MOCK[body.subject]
    weight = {"weak": 3, "new": 2, "learning": 2, "strong": 1}
    picks = [Pick(s, "review") for s in skills[:questions]]
    pool = [s for s in skills for _ in range(weight.get(mm.level(rows.get(s.code)), 1))]
    while len(picks) < questions:
        picks.append(Pick(random.choice(pool), "review"))
    random.shuffle(picks)
    items = await make_items(db, profile, picks, rows)
    await db.flush()
    run_id = _save_run(
        profile,
        {
            "kind": "mock",
            "subject": body.subject,
            "minutes": minutes,
            "items": [i.id for i in items],
            "started": datetime.now(UTC).isoformat(),
        },
    )
    await db.commit()
    return {
        "run": run_id,
        "minutes": minutes,
        "stars": MOCK_STARS,
        "note": NOTE,
        "items": [item_out(i) for i in items],
    }


def mark(right: int, total: int) -> float:
    """Out of 10, to the quarter point like the real exams."""
    return round(10 * right / total * 4) / 4 if total else 0.0


async def finish_mock(
    db: AsyncSession, profile: Profile, run: dict, solved: set[str], attempts: list[Attempt]
) -> dict:
    """The mark counts first tries answered in time; stars once a day per subject."""
    end = datetime.fromisoformat(run["started"]) + timedelta(
        minutes=run["minutes"], seconds=MOCK_GRACE_SECONDS
    )
    right = len({a.item_id for a in attempts if a.correct and a.first_try and as_utc(a.created_at) <= end})
    total = len(run["items"])
    score = mark(right, total)
    day = budget_day()
    fun = dict(profile.fun or {})
    mocks = dict(fun.get("mocks", {}))
    mocks[run["subject"]] = [
        *mocks.get(run["subject"], []),
        {"day": day, "score": score, "right": right, "total": total},
    ][-MOCKS_KEPT:]
    fun["mocks"] = mocks
    profile.fun = fun
    reward = await rw.award_bonus(db, profile, "mock", f"mock:{run['subject']}:{day}", MOCK_STARS)
    best = max(m["score"] for m in mocks[run["subject"]])
    return {"kind": "mock", "score": score, "right": right, "total": total, "best": best, "reward": reward}
