"""Practice, homework, progress and the parent report (plan §4.5–4.6): every subject with a pack
(skills.READY_SUBJECTS: maths, physics).

Practice never uses AI turns: questions come from generators and SymPy grades them, so a learner
who is out of AI turns for the day can keep practising (screen-index state 15).
"""

import json
import secrets
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.account import push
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
    Mistake,
    Profile,
    User,
)
from app.db.session import get_db
from app.learning import books as bk
from app.learning import mastery as mm
from app.learning import rewards as rw
from app.learning.generators import VERSION
from app.learning.grading import clock_as_number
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


def book_for(profile: Profile, subject: str) -> bk.Position | None:
    """Where the learner's class is in its textbook for this subject (None: no book data)."""
    grade = learner_grade(profile.grade, profile.birth_year)
    offsets = profile.study_offset or {}
    offset = int(offsets.get(subject, 0))
    return bk.position(subject, profile.book_series, grade, offset, picked=offsets.get(f"{subject}@chapter"))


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


_SIGN = {"-": "−", "*": "×"}


def input_keys(item: Item) -> list[dict]:
    """Keys the answer needs beyond digits, from the answer itself, so the app's keypad can always type
    it (the app shows the ones its pad lacks). {"label", "insert"?}"""
    if item.kind == "time":
        return [{"label": "giờ", "insert": " giờ "}, {"label": "phút", "insert": " phút"}, {"label": ":"}]
    if item.kind in ("text", "choice"):
        return []
    keys: list[dict] = []
    for unit in item.data.get("units") or []:
        keys.append({"label": unit, "insert": f" {unit}"})
    display = str((item.answer or {}).get("display", ""))
    for ch in display:
        label = _SIGN.get(ch, ch)
        if ch.isdigit() or ch.isspace() or any(k["label"] == label for k in keys):
            continue
        if item.kind == "quantity" and ch.isalpha():
            continue  # units are keys of their own
        keys.append({"label": label})
    return keys[:12]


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
        "keys": input_keys(item),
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


def question_key(prompt: str, data: dict | None) -> str:
    """Two questions are the same when their text and their picture are."""
    fig = (data or {}).get("figure")
    return prompt + ("\n" + json.dumps(fig, sort_keys=True) if fig else "")


async def make_items(
    db: AsyncSession,
    profile: Profile,
    picks: list[Pick],
    rows: dict[str, Mastery],
    levels: list[int] | None = None,
) -> list[Item]:
    """levels: a fixed difficulty per pick (a worksheet the parent set); None follows mastery."""
    grade = learner_grade(profile.grade, profile.birth_year)
    specs = [
        {
            "code": p.skill.code,
            "difficulty": levels[i]
            if levels
            else mm.difficulty_for(rows.get(p.skill.code), p.skill.grade, grade),
            "seed": secrets.randbelow(2**31),
        }
        for i, p in enumerate(picks)
    ]
    # Never the same question twice: compare with this learner's recent questions of these skills
    # (and within the set), and draw again with a new seed for the repeats.
    codes = {s["code"] for s in specs}
    recent = await db.execute(
        select(Item.prompt, Item.data)
        .where(Item.profile_id == profile.id, Item.skill.in_(codes))
        .order_by(Item.created_at.desc())
        .limit(500)
    )
    seen = {question_key(prompt, data) for prompt, data in recent.all()}
    try:
        drafts = await run_generate(specs)
        for _ in range(8):
            repeats, used = [], set(seen)
            for i, d in enumerate(drafts):
                key = question_key(d["prompt"], d["data"])
                if key in used:
                    repeats.append(i)
                used.add(key)
            if not repeats:
                break
            for i in repeats:
                specs[i] = specs[i] | {"seed": secrets.randbelow(2**31)}
            again = await run_generate([specs[i] for i in repeats])
            for i, d in zip(repeats, again, strict=True):
                drafts[i] = d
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
        grade = learner_grade(profile.grade, profile.birth_year)
        pick = next_pick(graph, rows, grade, book=book_for(profile, graph.subject))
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
                Assignment.deleted_at.is_(None),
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
            "response": (
                clock_as_number(item.prompt, body.answer)
                if item.skill == "m2.clock" and item.kind == "number"
                else body.answer
            ),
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
    reward = None
    if result["correct"] and len(previous) < rw.MAX_TRIES_FOR_STAR:
        source = "homework" if homework_id else "practice"
        reward = await rw.award_star(db, profile, source, f"item:{item.id}")
    mistake = None
    if first_try:
        from app.learning.habits import note_attempt

        mistake = await note_attempt(db, profile, item, attempt)
        if mistake and mistake.get("reward"):
            reward = mistake["reward"]
    challenge = await _challenge_check(db, profile, homework_id, attempt) if homework_id else None
    if challenge and challenge.get("reward"):
        reward = challenge["reward"]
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
        "reward": reward,
        "challenge_done": challenge,
        "mistake": mistake,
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


Difficulty = Literal["auto", "easy", "medium", "hard", "mixed"]
LEVEL = {"easy": 1, "medium": 2, "hard": 3}


class HomeworkIn(BaseModel):
    """A worksheet. No topics: Học cùng mixes weak spots, the current lesson and review.
    With topics (1–6 skills, e.g. the lessons of one or two chapters): only those, split evenly.
    difficulty: auto follows each skill's mastery; mixed goes easy → hard inside each topic."""

    subject: str = SubjectField
    count: int = Field(default=10, ge=3, le=30)
    skill: str | None = Field(default=None, max_length=48)  # one topic (older apps)
    skills: list[Annotated[str, Field(max_length=48)]] = Field(default_factory=list, max_length=6)
    difficulty: Difficulty = "auto"
    due_in_days: int = Field(default=7, ge=1, le=30)
    title: str | None = Field(default=None, max_length=120)
    # A parent's challenge: what the learner gets for finishing (only from a parent).
    challenge: str | None = Field(default=None, max_length=120)


def topic_picks(topics: list[Skill], count: int) -> list[Pick]:
    """count questions split as evenly as possible over the topics, grouped topic by topic."""
    base, extra = divmod(count, len(topics))
    return [Pick(t, "current") for i, t in enumerate(topics) for _ in range(base + (i < extra))]


def worksheet_levels(picks: list[Pick], difficulty: str) -> list[int] | None:
    """Fixed levels for the worksheet, or None to follow mastery (auto)."""
    if difficulty in LEVEL:
        return [LEVEL[difficulty]] * len(picks)
    if difficulty != "mixed":
        return None
    sizes: dict[str, int] = defaultdict(int)
    for p in picks:
        sizes[p.skill.code] += 1
    levels, seen = [], defaultdict(int)
    for p in picks:
        i, n = seen[p.skill.code], sizes[p.skill.code]
        levels.append(1 + (3 * i) // n if n > 1 else 2)
        seen[p.skill.code] += 1
    return levels


CHALLENGE_STARS = 3


async def _challenge_check(
    db: AsyncSession, profile: Profile, homework_id: str, attempt: Attempt
) -> dict | None:
    """A parent's challenge set finished with this answer: mark it (the parent sees it) and give the
    bonus stars. Returns {"challenge", "reward"} the first time, else None."""
    hw = await db.scalar(
        select(Assignment).where(Assignment.id == homework_id).options(selectinload(Assignment.items))
    )
    if hw is None or not hw.challenge or hw.challenge_done_at is not None:
        return None
    await db.flush()
    attempts = (await db.scalars(select(Attempt).where(Attempt.assignment_id == hw.id))).all()
    if homework_summary(hw, list(attempts))["status"] != "done":
        return None
    hw.challenge_done_at = datetime.now(UTC)
    reward = await rw.award_bonus(db, profile, "challenge", f"challenge:{hw.id}", CHALLENGE_STARS)
    push.notify_family(
        profile.family_id,
        f"🏆 {profile.display_name} đã xong thử thách",
        f"“{hw.challenge}”, phiếu “{hw.title}”.",
        kind="challenge",
        profile_id=profile.id,
    )
    return {"challenge": hw.challenge, "title": hw.title, "reward": reward}


async def _create_homework(
    db: AsyncSession, profile: Profile, body: HomeworkIn, created_by: str, user_id: str | None
) -> Assignment:
    codes = list(dict.fromkeys([*body.skills, *([body.skill] if body.skill else [])]))
    topics = [skill_or_404(c) for c in codes][:6]
    if len({t.subject for t in topics}) > 1:
        raise HTTPException(422, "mixed_subjects")
    subject = require_subject(profile, topics[0].subject if topics else subject_or_404(body.subject))
    rows = await mastery_rows(db, profile.id)
    if topics:
        picks = topic_picks(topics, body.count)
    else:
        picks = homework_picks(
            get_graph(subject),
            rows,
            learner_grade(profile.grade, profile.birth_year),
            body.count,
            book=book_for(profile, subject),
        )
    items = await make_items(db, profile, picks, rows, levels=worksheet_levels(picks, body.difficulty))
    now = datetime.now(UTC)
    if body.title:
        title = body.title
    elif len(topics) == 1:
        title = f"Bài tập: {topics[0].name}"
    elif topics:
        title = f"Bài tập: {topics[0].name} + {len(topics) - 1} chủ đề"
    else:
        title = f"Bài tập ngày {now:%d/%m}"
    hw = Assignment(
        profile_id=profile.id,
        subject=subject,
        title=title,
        created_by=created_by,
        created_by_user_id=user_id,
        due_at=now + timedelta(days=body.due_in_days),
        challenge=(body.challenge or "").strip() or None if created_by == "parent" else None,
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
        "challenge": hw.challenge,
        "challenge_done": hw.challenge_done_at is not None,
    }


async def _homework_with_attempts(
    db: AsyncSession, profile_id: str, limit: int = 50
) -> list[tuple[Assignment, list[Attempt]]]:
    homeworks = (
        await db.scalars(
            select(Assignment)
            .where(Assignment.profile_id == profile_id, Assignment.deleted_at.is_(None))
            .options(selectinload(Assignment.items).selectinload(AssignmentItem.item))
            .order_by(Assignment.created_at.desc())
            .limit(limit)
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


ARCHIVE_AFTER = timedelta(days=30)  # a finished set moves to "Lưu trữ" this long after its last answer
HomeworkView = Literal["all", "open", "overdue", "done", "archived"]


def _fold(text: str) -> str:
    """Lower case without Vietnamese marks, so "phan so" finds "Phân số"."""
    import unicodedata

    t = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def browse_row(hw: Assignment, attempts: list[Attempt], now: datetime) -> dict:
    """A set as the list shows it: its summary, when it was finished, whether it is archived, and the
    text a search looks in (title and topic names)."""
    row = homework_summary(hw, attempts)
    finished = (
        max((as_utc(a.created_at) for a in attempts), default=None) if row["status"] == "done" else None
    )
    row["finished_at"] = finished.isoformat() if finished else None
    row["archived"] = bool(finished and now - finished > ARCHIVE_AFTER)
    skills = {ai.item.skill for ai in hw.items}
    row["topics"] = sorted((sk.name if (sk := find_skill(code)) else code) for code in skills)
    return row


def _in_view(row: dict, view: str) -> bool:
    if view == "archived":
        return row["archived"]
    if row["archived"]:
        return False
    return view == "all" or row["status"] == view


@router.get("/homework/browse")
async def browse_homework(
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
    view: HomeworkView = "all",
    q: str = Query("", max_length=80),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict:
    """The homework list with a view (tab), a search over titles and topics, counts per tab and pages.
    Sets to do come by due date (the soonest first); finished ones by when they were finished; the
    rest newest first. A finished set is archived 30 days after its last answer."""
    now = datetime.now(UTC)
    rows = [browse_row(hw, a, now) for hw, a in await _homework_with_attempts(db, profile.id, limit=2000)]
    words = _fold(q).split()
    if words:
        rows = [r for r in rows if all(w in _fold(" ".join([r["title"], *r["topics"]])) for w in words)]
    counts = {
        v: sum(1 for r in rows if _in_view(r, v)) for v in ("all", "open", "overdue", "done", "archived")
    }
    shown = [r for r in rows if _in_view(r, view)]
    if view in ("open", "overdue"):
        shown.sort(key=lambda r: r["due_at"])
    elif view in ("done", "archived"):
        shown.sort(key=lambda r: r["finished_at"] or "", reverse=True)
    page = shown[offset : offset + limit]
    more = offset + limit < len(shown)
    return {"items": page, "counts": counts, "next_offset": offset + limit if more else None}


@router.get("/homework")
async def list_homework(
    profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> list[dict]:
    return [homework_summary(hw, attempts) for hw, attempts in await _homework_with_attempts(db, profile.id)]


async def _delete_homework(db: AsyncSession, profile: Profile, homework_id: str, by_parent: bool) -> dict:
    hw = await db.scalar(
        select(Assignment).where(
            Assignment.id == homework_id, Assignment.profile_id == profile.id, Assignment.deleted_at.is_(None)
        )
    )
    if hw is None:
        raise HTTPException(404, "homework_not_found")
    if hw.created_by == "parent" and not by_parent:
        raise HTTPException(403, "parent_homework")  # a parent gave it: only a parent removes it
    hw.deleted_at = datetime.now(UTC)
    await db.commit()
    return {"ok": True}


@router.delete("/homework/{homework_id}")
async def delete_homework(
    homework_id: str, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    """Soft delete of a homework set the learner (or the tutor in chat) made; its answers are kept."""
    return await _delete_homework(db, profile, homework_id, by_parent=False)


@router.get("/parent/profiles/{profile_id}/homework")
async def list_child_homework(
    profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db)
) -> list[dict]:
    return [homework_summary(hw, attempts) for hw, attempts in await _homework_with_attempts(db, profile.id)]


@router.delete("/parent/profiles/{profile_id}/homework/{homework_id}")
async def delete_child_homework(
    homework_id: str, profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    return await _delete_homework(db, profile, homework_id, by_parent=True)


@router.get("/homework/{homework_id}")
async def homework_detail(
    homework_id: str, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    hw = await db.scalar(
        select(Assignment)
        .where(
            Assignment.id == homework_id, Assignment.profile_id == profile.id, Assignment.deleted_at.is_(None)
        )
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
    # the lesson the class is on this week (textbook position)
    "lesson": (
        "Bài trên lớp tuần này: {lesson}",
        "Tuần này trên lớp mình học «{lesson}». Mình luyện phần «{name}» nhé!",
    ),
}


def today_suggestions(
    rows: dict[str, Mastery],
    grade: int,
    subjects: list[str],
    homework: list[dict],
    limit: int = 5,
    books: dict[str, bk.Position | None] | None = None,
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
    books = books or {}
    by_subject = {
        s: pools(get_graph(s), rows, grade, book=books.get(s)) for s in subjects if s in READY_SUBJECTS
    }
    touched = {s for s in by_subject if any(c in get_graph(s).by_code for c in rows)}
    for kind in ("weak", "review", "current"):
        for subject, p in by_subject.items():
            if kind == "current" and subject not in touched and touched:
                continue  # a returning learner: next topics only in the subjects they use
            if not p[kind]:
                continue
            skill = p[kind][0]
            book = books.get(subject)
            lesson = book.lesson if book is not None and kind == "current" else None
            if lesson is not None and skill.code in lesson.skills:
                label, prompt = TODAY_TEXT["lesson"]
            else:
                label, prompt, lesson = *TODAY_TEXT[kind], None
            names = {"name": skill.name, "lesson": lesson.name if lesson else ""}
            out.append(
                {
                    "kind": kind,
                    "subject": subject,
                    "skill": skill.code,
                    "label": label.format(**names),
                    "prompt": prompt.format(**names),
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
        "suggestions": today_suggestions(
            rows, grade, subjects, homework, books={s: book_for(profile, s) for s in subjects}
        ),
    }


# ---------------------------------------------------------------- the session's first message

GREETINGS = ["Chào {name}! 👋", "Chào {name}, mình cùng học nhé! 😊", "Chào {name}! Sẵn sàng chưa nào? ✨"]
OPEN_WHY = {
    "lesson": "Tuần này trên lớp đang học **{lesson}**. Mình luyện phần **{name}** nhé.",
    "weak": "Lần trước phần **{name}** bạn còn hơi vướng. Mình luyện lại một chút nhé.",
    "review": "Đến lúc ôn lại phần **{name}** cho nhớ lâu rồi.",
    "current": "Hôm nay mình học tiếp phần **{name}** nhé.",
}


async def opening_text(db: AsyncSession, profile: Profile, subject: str) -> str | None:
    """The first message of a new session, written by the server (no AI, so it shows at once):
    a greeting, the one thing to work on (this week's lesson, a weak skill, a review due, the
    next topic) and, when a short text question exists for it, that first question.
    None when there is nothing to propose (the AI then opens the session)."""
    if subject not in READY_SUBJECTS:
        return None
    rows = await mastery_rows(db, profile.id)
    grade = learner_grade(profile.grade, profile.birth_year)
    picks = [
        p
        for p in today_suggestions(rows, grade, [subject], [], books={subject: book_for(profile, subject)})
        if p.get("skill")
    ]
    if not picks:
        return None
    pick = picks[0]
    skill = find_skill(pick["skill"])
    if skill is None:
        return None
    rng = secrets.SystemRandom()
    book = book_for(profile, subject)
    lesson = book.lesson.name if book is not None and book.lesson is not None else ""
    kind = "lesson" if pick["label"].startswith("Bài trên lớp") else pick["kind"]
    text = rng.choice(GREETINGS).format(name=profile.display_name) + " "
    text += OPEN_WHY[kind].format(name=skill.name, lesson=lesson)
    question = None
    options: list[str] = []
    try:
        draft = (await run_generate([{"code": skill.code, "difficulty": 1, "seed": rng.randrange(2**31)}]))[0]
        data = draft.get("data") or {}
        # Word options (Tiếng Anh, Tiếng Việt) can be reply buttons; maths options are formulas.
        words = subject in ("english", "literature")
        plain = not any(data.get(k) for k in ("figure", "passage", "steps", *(() if words else ("choices",))))
        if plain and len(draft["prompt"]) <= 220:
            question = draft["prompt"].strip()
            # A choice question: its options become the reply buttons (several answers to think
            # about, never the right one alone).
            options = [str(c) for c in data.get("choices") or []]
            if options and (len(options) > 4 or any(len(c) > 40 for c in options)):
                question, options = None, []  # too many or too long for buttons
    except Exception:  # no generator, a slow worker: the opener still works without a question
        question = None
    others = [p["label"] for p in picks[1:3]]
    goal = json.dumps({"title": skill.name[:40], "steps": 3, "done": 0}, ensure_ascii=False)
    if subject in ("math", "physics", "chemistry") and not (subject == "math" and grade <= 5):
        # Problem first (system prompt, "Teaching a topic"): the AI opens with a real-life
        # situation when the learner is ready; a plain drill question only if they ask for one.
        text += (
            "\n\nKế hoạch của mình: **1.** một tình huống thực tế để bạn đoán thử, **2.** cùng giải, "
            "**3.** bạn tự làm một bài. Mình bắt đầu nhé?"
        )
        suggest = ["Bắt đầu thôi!", "Cho mình bài tập luôn", *(others[:1] or ["Mình muốn hỏi bài khác"])]
        quoted = ", ".join(json.dumps(x, ensure_ascii=False) for x in suggest)
        return f"{text}\n\n```goal\n{goal}\n```\n\n```suggest\n[{quoted}]\n```"
    if question and options:
        # The options are in the question too: the buttons alone read as "which word?" with none shown.
        listed = "\n".join(f"**{chr(65 + i)}.** {o}" for i, o in enumerate(options))
        text += f"\n\nCâu đầu tiên: {question}\n\n{listed}"
        suggest = [*options, "Gợi ý cho mình"][:4]
    elif question:
        text += f"\n\nCâu đầu tiên: {question}"
        suggest = ["Gợi ý cho mình", "Mình chưa hiểu đề", *(others[:1] or ["Mình muốn hỏi bài khác"])]
    else:
        text += " Bắt đầu luôn chứ?"
        suggest = ["Bắt đầu thôi!", *others[:1], "Mình muốn hỏi bài khác"]
    quoted = ", ".join(json.dumps(s, ensure_ascii=False) for s in suggest[:4])
    return f"{text}\n\n```goal\n{goal}\n```\n\n```suggest\n[{quoted}]\n```"


# ---------------------------------------------------------------- textbook chapters


def chapters_out(profile: Profile, subject: str, rows: dict[str, Mastery]) -> dict:
    """The learner's textbook for this subject and grade, chapter by chapter, with the chapter
    and lesson the class is on now (calendar week, moved by what the learner or parent picked)."""
    grade = learner_grade(profile.grade, profile.birth_year)
    series = bk.series_used(profile.book_series)
    pos = book_for(profile, subject)
    out = {
        "subject": subject,
        "series": series,
        "series_name": bk.SERIES[series],
        "all_series": [{"code": c, "name": n} for c, n in bk.SERIES.items()],
        "grade": grade,
        "week": bk.school_week(),
        "offset": int((profile.study_offset or {}).get(subject, 0)),
        "picked": subject in (profile.study_offset or {}),
        "current": None,
        "chapters": [],
    }
    if pos is None:
        return out
    graph = get_graph(subject)
    out["week"] = pos.week
    if pos.chapter and pos.lesson:
        out["current"] = {"chapter": pos.chapter.code, "lesson": pos.lesson.n}
    for c in pos.chapters:
        first, last = c.weeks
        if pos.chapter is not None:
            # By book order from the chapter the class is on: neighbouring chapters can share a week.
            here = pos.chapters.index(pos.chapter)
            at = pos.chapters.index(c)
            status = "done" if at < here else "current" if at == here else "upcoming"
        else:
            status = "done" if last < pos.week else "upcoming" if first > pos.week else "current"
        out["chapters"].append(
            {
                "code": c.code,
                "n": c.n,
                "name": c.name,
                "volume": c.volume,
                "weeks": list(c.weeks),
                "status": status,
                "lessons": [
                    {
                        "n": ls.n,
                        "name": ls.name,
                        "weeks": list(ls.weeks),
                        "skills": [
                            {
                                "code": code,
                                "name": graph.by_code[code].name,
                                "level": mm.level(rows.get(code)),
                            }
                            for code in ls.skills
                            if code in graph.by_code
                        ],
                    }
                    for ls in c.lessons
                ],
            }
        )
    return out


class PositionIn(BaseModel):
    subject: str = SubjectField
    # The chapter the class is on now; null: follow the school calendar again.
    chapter: str | None = Field(default=None, max_length=32)


async def _set_position(db: AsyncSession, profile: Profile, body: PositionIn) -> dict:
    subject = require_subject(profile, subject_or_404(body.subject))
    offsets = dict(profile.study_offset or {})
    if body.chapter is None:
        offsets.pop(subject, None)
        offsets.pop(f"{subject}@chapter", None)
    else:
        grade = learner_grade(profile.grade, profile.birth_year)
        try:
            offsets[subject] = bk.offset_for(subject, profile.book_series, grade, body.chapter)
            offsets[f"{subject}@chapter"] = body.chapter
        except KeyError as e:
            raise HTTPException(404, "chapter_not_found") from e
    profile.study_offset = offsets
    await db.commit()
    return chapters_out(profile, subject, await mastery_rows(db, profile.id))


@router.get("/learning/chapters")
async def my_chapters(
    profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db), subject: str = "math"
) -> dict:
    return chapters_out(profile, subject_or_404(subject), await mastery_rows(db, profile.id))


@router.post("/learning/position")
async def set_my_position(
    body: PositionIn, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    """ "Trên lớp con đang học chương…": practice and suggestions start from that chapter."""
    return await _set_position(db, profile, body)


@router.get("/parent/profiles/{profile_id}/chapters")
async def child_chapters(
    profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db), subject: str = "math"
) -> dict:
    return chapters_out(profile, subject_or_404(subject), await mastery_rows(db, profile.id))


@router.post("/parent/profiles/{profile_id}/position")
async def set_child_position(
    body: PositionIn, profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    return await _set_position(db, profile, body)


# ---------------------------------------------------------------- progress and reports


def _progress(rows: dict[str, Mastery], profile: Profile, subject: str = "math") -> dict:
    grade = learner_grade(profile.grade, profile.birth_year)
    graph = get_graph(subject)
    skills = []
    counts = dict.fromkeys(mm.LEVEL_NAMES, 0)
    for s in graph.skills:
        m = rows.get(s.code)
        lv = mm.level(m)
        counts[lv] += 1
        skills.append(s.as_dict() | mastery_out(s.code, m))
    p = pools(graph, rows, grade, book=book_for(profile, subject))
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
    return _progress(rows, profile, subject_or_404(subject))


@router.get("/parent/profiles/{profile_id}/progress")
async def child_progress(
    profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db), subject: str = "math"
) -> dict:
    rows = await mastery_rows(db, profile.id)
    return _progress(rows, profile, subject_or_404(subject))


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
        "next_steps": _progress(rows, profile, subject)["next_steps"],
        "homework": {k: hw_status[k] for k in ("open", "overdue", "done")},
        "mistakes": await _mistakes_line(db, profile, since),
    }


async def _mistakes_line(db: AsyncSession, profile: Profile, since: datetime) -> dict:
    from app.learning.habits import mistake_counts

    fixed = await db.scalar(
        select(func.count()).where(Mistake.profile_id == profile.id, Mistake.fixed_at >= since)
    )
    return await mistake_counts(db, profile) | {"fixed": int(fixed or 0)}


@router.get("/parent/challenges")
async def parent_challenges(
    session: AuthSession = Depends(current_session), db: AsyncSession = Depends(get_db)
) -> list[dict]:
    """Challenges the parent's children finished that the parent hasn't seen yet (the parent page
    shows them as a notice), newest first."""
    if session.profile_id:
        raise HTTPException(403, "parent_area_only")
    rows = await db.execute(
        select(Assignment, Profile.display_name)
        .join(Profile, Profile.id == Assignment.profile_id)
        .join(User, User.family_id == Profile.family_id)
        .where(
            User.id == session.user_id,
            Profile.deleted_at.is_(None),
            Assignment.deleted_at.is_(None),
            Assignment.challenge_done_at.is_not(None),
            Assignment.challenge_seen_at.is_(None),
        )
        .order_by(Assignment.challenge_done_at.desc())
        .limit(20)
    )
    from app.learning.habits import goal_notice

    out = [
        {
            "kind": "challenge",
            "id": hw.id,
            "profile_id": hw.profile_id,
            "name": name,
            "title": hw.title,
            "challenge": hw.challenge,
            "done_at": as_utc(hw.challenge_done_at).isoformat(),
        }
        for hw, name in rows.all()
    ]
    # Parents' goals the children reached (the parent marks the reward given).
    kids = await db.scalars(
        select(Profile).where(Profile.family_id == session.user.family_id, Profile.deleted_at.is_(None))
    )
    goals = [n for p in kids if (n := goal_notice(p))]
    return sorted(goals + out, key=lambda n: n["done_at"], reverse=True)


@router.post("/parent/challenges/{homework_id}/seen")
async def parent_challenge_seen(
    homework_id: str, session: AuthSession = Depends(current_session), db: AsyncSession = Depends(get_db)
) -> dict:
    if session.profile_id:
        raise HTTPException(403, "parent_area_only")
    hw = await db.scalar(
        select(Assignment)
        .join(Profile, Profile.id == Assignment.profile_id)
        .join(User, User.family_id == Profile.family_id)
        .where(Assignment.id == homework_id, User.id == session.user_id)
    )
    if hw is None:
        raise HTTPException(404, "homework_not_found")
    hw.challenge_seen_at = datetime.now(UTC)
    await db.commit()
    return {"ok": True}


class InterestsIn(BaseModel):
    interests: list[Annotated[str, Field(max_length=24)]] = Field(default_factory=list, max_length=8)


@router.get("/parent/profiles/{profile_id}/interests")
async def child_interests(profile: Profile = Depends(parent_profile)) -> dict:
    from app.learning import fun

    return {
        "all": [{"id": i, "emoji": e, "name": n} for i, e, n in fun.INTERESTS],
        "mine": fun.interests_of(profile),
        "max": fun.MAX_INTERESTS,
    }


@router.put("/parent/profiles/{profile_id}/interests")
async def put_child_interests(
    body: InterestsIn, profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    from app.learning import fun

    mine = fun.set_interests(profile, body.interests)
    await db.commit()
    return {"mine": mine}


@router.get("/rewards")
async def my_rewards(profile: Profile = Depends(current_profile)) -> dict:
    """The learner's stars and sticker album (every sticker, with how many they have)."""
    return rw.album_out(profile)


@router.get("/parent/profiles/{profile_id}/rewards")
async def child_rewards(profile: Profile = Depends(parent_profile)) -> dict:
    return rw.album_out(profile)
