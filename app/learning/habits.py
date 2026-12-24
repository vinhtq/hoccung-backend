"""Coming back every day (decided 24/12/2026): "Ôn 5 phút" (spaced review of what was learned before),
"Sổ tay lỗi sai" (mistakes to fix), reminders the iPad schedules on the device, the star shop for the
mascot and the parent's goal with a real-life reward.

Review and mistake rounds are runs like the boss and the 60-second round (app.learning.fun): ordinary
practice items, graded by POST /v1/items/{id}/attempts, scored at the end from the server's attempts.
"""

import random
import secrets
from datetime import UTC, datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.security import as_utc, current_profile, current_session
from app.chat.budget import budget_day
from app.config import get_settings
from app.db.models import Attempt, AuthSession, Item, Mastery, Mistake, Profile
from app.db.session import get_db
from app.learning import rewards as rw
from app.learning.routes import parent_profile
from app.learning.select import Pick
from app.learning.skills import Skill, find_skill
from app.learning.subjects import subjects_for

router = APIRouter(prefix="/v1", tags=["habits"])

REVIEW_QUESTIONS = 5
REVIEW_STARS = 2
MISTAKE_READY_HOURS = 20  # "a day later", but the same evening tomorrow counts
MISTAKE_FIXES = 2  # right twice in a row
MISTAKE_STARS = 2
MISTAKE_EXAMPLES = 3
MISTAKE_ROUND = 6
REMINDER_DAYS = 7
REMINDER_EARLIEST, REMINDER_LATEST = time(16, 0), time(20, 30)  # after school, before bedtime
REMINDER_DEFAULT = "19:00"


def tz():
    from zoneinfo import ZoneInfo

    return ZoneInfo(get_settings().timezone)


def skills_of(profile: Profile) -> dict[str, Skill]:
    """Skill code → skill, for the subjects of the learner's grade."""
    from app.learning.skills import get_graph

    out: dict[str, Skill] = {}
    for subject in subjects_for(profile.grade, profile.birth_year):
        try:
            out |= get_graph(subject).by_code
        except (KeyError, FileNotFoundError):
            continue
    return out


# ---------------------------------------------------------------- Ôn 5 phút


def due_skills(
    rows: dict[str, Mastery], skills: dict[str, Skill], now: datetime | None = None
) -> list[Skill]:
    """Skills already practised whose FSRS review is due, the most overdue first."""
    now = now or datetime.now(UTC)
    due = [
        (as_utc(m.due_at), code)
        for code, m in rows.items()
        if code in skills and m.attempts > 0 and m.due_at is not None and as_utc(m.due_at) <= now
    ]
    return [skills[code] for _, code in sorted(due)]


def review_picks(
    rows: dict[str, Mastery], skills: dict[str, Skill], now: datetime | None = None
) -> list[Pick]:
    """REVIEW_QUESTIONS questions: the due skills (at most two questions each); with none due, the
    practised skills not seen for the longest time ("ôn thêm")."""
    due = due_skills(rows, skills, now)
    if not due:
        seen = sorted(
            (as_utc(m.last_seen), code)
            for code, m in rows.items()
            if code in skills and m.attempts > 0 and m.last_seen is not None
        )
        due = [skills[code] for _, code in seen[:REVIEW_QUESTIONS]]
    if not due:
        return []
    chosen = due[:REVIEW_QUESTIONS]
    picks = [Pick(s, "review") for s in chosen]
    i = 0
    while len(picks) < REVIEW_QUESTIONS and len(picks) < 2 * len(chosen):
        picks.append(Pick(chosen[i % len(chosen)], "review"))
        i += 1
    random.shuffle(picks)
    return picks


async def review_out(db: AsyncSession, profile: Profile) -> dict:
    from app.learning.routes import mastery_rows

    rows = await mastery_rows(db, profile.id)
    skills = skills_of(profile)
    due = due_skills(rows, skills)
    day = budget_day()
    done = day in (profile.fun or {}).get("reviewed", [])
    return {
        "due": len(due),
        "skills": [{"code": s.code, "name": s.name, "subject": s.subject} for s in due[:8]],
        "can_start": bool(due) or any(m.attempts > 0 and c in skills for c, m in rows.items()),
        "done_today": done,
        "questions": REVIEW_QUESTIONS,
        "stars": REVIEW_STARS,
    }


@router.get("/review")
async def review(profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)) -> dict:
    return await review_out(db, profile)


@router.post("/review/start", status_code=201)
async def start_review(
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict:
    from app.learning.fun import _save_run
    from app.learning.routes import item_out, make_items, mastery_rows, require_active

    require_active(session)
    rows = await mastery_rows(db, profile.id)
    picks = review_picks(rows, skills_of(profile))
    if not picks:
        raise HTTPException(422, "nothing_to_review")
    items = await make_items(db, profile, picks, rows)
    await db.flush()
    run_id = _save_run(
        profile, {"kind": "review", "items": [i.id for i in items], "started": datetime.now(UTC).isoformat()}
    )
    await db.commit()
    return {"run": run_id, "stars": REVIEW_STARS, "items": [item_out(i) for i in items]}


async def finish_review(
    db: AsyncSession, profile: Profile, run: dict, solved: set[str], attempts: list[Attempt]
) -> dict:
    """Done when at least half is right in the end: the day counts as reviewed, stars once a day."""
    hits = len([i for i in run["items"] if i in solved])
    total = len(run["items"])
    reward = None
    day = budget_day()
    if hits * 2 >= total:
        fun = dict(profile.fun or {})
        fun["reviewed"] = sorted({*fun.get("reviewed", []), day})[-60:]
        profile.fun = fun
        reward = await rw.award_bonus(db, profile, "review", f"review:{day}", REVIEW_STARS)
    return {"kind": "review", "hits": hits, "total": total, "reward": reward}


# ---------------------------------------------------------------- Sổ tay lỗi sai


async def note_attempt(db: AsyncSession, profile: Profile, item: Item, attempt: Attempt) -> dict | None:
    """After a first try: a wrong one goes into the notebook (or back to the start of its streak); a
    right one, from ready_at on, counts towards fixing it. Returns the fix to celebrate. Not committed."""
    now = datetime.now(UTC)
    open_one = await db.scalar(
        select(Mistake).where(
            Mistake.profile_id == profile.id, Mistake.skill == item.skill, Mistake.fixed_at.is_(None)
        )
    )
    if not attempt.correct:
        if open_one is None:
            db.add(
                Mistake(
                    profile_id=profile.id,
                    skill=item.skill,
                    subject=item.subject,
                    items=[item.id],
                    times=1,
                    streak=0,
                    ready_at=now + timedelta(hours=MISTAKE_READY_HOURS),
                    created_at=now,
                    updated_at=now,
                )
            )
        else:
            open_one.items = [*[i for i in open_one.items if i != item.id], item.id][-MISTAKE_EXAMPLES:]
            open_one.times += 1
            open_one.streak = 0
            open_one.ready_at = now + timedelta(hours=MISTAKE_READY_HOURS)
            open_one.updated_at = now
        return None
    if open_one is None or as_utc(open_one.ready_at) > now:
        return None
    open_one.streak += 1
    open_one.updated_at = now
    if open_one.streak < MISTAKE_FIXES:
        return {"skill": item.skill, "streak": open_one.streak, "need": MISTAKE_FIXES, "fixed": False}
    open_one.fixed_at = now
    skill = find_skill(item.skill)
    reward = await rw.award_bonus(db, profile, "mistake", f"fix:{open_one.id}", MISTAKE_STARS)
    return {
        "skill": item.skill,
        "name": skill.name if skill else item.skill,
        "streak": open_one.streak,
        "need": MISTAKE_FIXES,
        "fixed": True,
        "reward": reward,
    }


async def mistakes_out(db: AsyncSession, profile: Profile) -> dict:
    from app.learning.routes import solution

    now = datetime.now(UTC)
    rows = (
        await db.scalars(
            select(Mistake)
            .where(
                Mistake.profile_id == profile.id,
                (Mistake.fixed_at.is_(None)) | (Mistake.fixed_at >= now - timedelta(days=30)),
            )
            .order_by(Mistake.updated_at.desc())
        )
    ).all()
    item_ids = {i for m in rows for i in m.items}
    items = (
        {i.id: i for i in (await db.scalars(select(Item).where(Item.id.in_(item_ids)))).all()}
        if item_ids
        else {}
    )
    answers: dict[str, str] = {}
    if item_ids:
        for a in await db.scalars(
            select(Attempt).where(Attempt.item_id.in_(item_ids), Attempt.first_try.is_(True))
        ):
            answers[a.item_id] = a.response

    def one(m: Mistake) -> dict:
        skill = find_skill(m.skill)
        return {
            "id": m.id,
            "skill": m.skill,
            "name": skill.name if skill else m.skill,
            "subject": m.subject,
            "times": m.times,
            "streak": m.streak,
            "need": MISTAKE_FIXES,
            "ready": as_utc(m.ready_at) <= now,
            "ready_at": as_utc(m.ready_at).isoformat(),
            "fixed_at": as_utc(m.fixed_at).isoformat() if m.fixed_at else None,
            "examples": [
                {
                    "prompt": items[i].prompt,
                    "kind": items[i].kind,
                    "answer": answers.get(i),
                    "solution": solution(items[i]),
                }
                for i in reversed(m.items)
                if i in items
            ],
        }

    open_rows = [one(m) for m in rows if m.fixed_at is None]
    week_ago = now - timedelta(days=7)
    return {
        "open": open_rows,
        "ready": sum(1 for m in open_rows if m["ready"]),
        "fixed": [one(m) for m in rows if m.fixed_at is not None][:10],
        "fixed_week": sum(1 for m in rows if m.fixed_at is not None and as_utc(m.fixed_at) >= week_ago),
        "need": MISTAKE_FIXES,
        "stars": MISTAKE_STARS,
    }


async def mistake_counts(db: AsyncSession, profile: Profile) -> dict:
    rows = (
        await db.execute(
            select(Mistake.ready_at).where(Mistake.profile_id == profile.id, Mistake.fixed_at.is_(None))
        )
    ).all()
    now = datetime.now(UTC)
    return {"open": len(rows), "ready": sum(1 for (r,) in rows if as_utc(r) <= now)}


@router.get("/mistakes")
async def my_mistakes(
    profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    return await mistakes_out(db, profile)


class MistakeRoundIn(BaseModel):
    mistake: str | None = Field(default=None, max_length=32)  # one entry, or all the ready ones


@router.post("/mistakes/start", status_code=201)
async def start_mistakes(
    body: MistakeRoundIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """New questions of the skills in the notebook that are ready, two each, at the level of the
    question that went wrong."""
    from app.learning.fun import _save_run
    from app.learning.routes import item_out, make_items, mastery_rows, require_active

    require_active(session)
    q = select(Mistake).where(
        Mistake.profile_id == profile.id,
        Mistake.fixed_at.is_(None),
        Mistake.ready_at <= datetime.now(UTC),
    )
    if body.mistake:
        q = q.where(Mistake.id == body.mistake)
    rows = (await db.scalars(q.order_by(Mistake.ready_at))).all()
    skills = skills_of(profile)
    rows = [m for m in rows if m.skill in skills][: MISTAKE_ROUND // MISTAKE_FIXES]
    if not rows:
        raise HTTPException(422, "no_mistakes_ready")
    last = {
        i.id: i.difficulty
        for i in (await db.scalars(select(Item).where(Item.id.in_([m.items[-1] for m in rows])))).all()
    }
    picks, levels = [], []
    for m in rows:
        for _ in range(MISTAKE_FIXES):
            picks.append(Pick(skills[m.skill], "weak"))
            levels.append(last.get(m.items[-1], 2))
    items = await make_items(db, profile, picks, await mastery_rows(db, profile.id), levels=levels)
    await db.flush()
    run_id = _save_run(
        profile,
        {
            "kind": "mistakes",
            "items": [i.id for i in items],
            "mistakes": [m.id for m in rows],
            "started": datetime.now(UTC).isoformat(),
        },
    )
    await db.commit()
    return {"run": run_id, "need": MISTAKE_FIXES, "items": [item_out(i) for i in items]}


async def finish_mistakes(
    db: AsyncSession, profile: Profile, run: dict, solved: set[str], attempts: list[Attempt]
) -> dict:
    """The fixing itself happens per answer (note_attempt); this tells what the round fixed."""
    rows = (await db.scalars(select(Mistake).where(Mistake.id.in_(run.get("mistakes", []))))).all()
    fixed = []
    for m in rows:
        if m.fixed_at is not None:
            skill = find_skill(m.skill)
            fixed.append(skill.name if skill else m.skill)
    hits = len([i for i in run["items"] if i in solved])
    return {"kind": "mistakes", "hits": hits, "total": len(run["items"]), "fixed": fixed, "reward": None}


# ---------------------------------------------------------------- reminders (scheduled on the iPad)


def reminder_settings(profile: Profile) -> dict:
    r = (profile.fun or {}).get("reminders") or {}
    return {"on": bool(r.get("on", False)), "time": r.get("time") or REMINDER_DEFAULT}


def reminders_for(
    profile: Profile, active: set[str], streak_now: int, due: int, chest: dict, now: datetime | None = None
) -> list[dict]:
    """The next REMINDER_DAYS days of reminders, at the parent's time. Today only if nothing was done
    yet; the chest's on Sunday at 17:00 when it isn't open yet. Days are budget days (06:00 start)."""
    settings = reminder_settings(profile)
    if not settings["on"]:
        return []
    now = now or datetime.now(UTC)
    local = now.astimezone(tz())
    hh, mm_ = (int(x) for x in settings["time"].split(":"))
    out = []
    for i in range(REMINDER_DAYS):
        day = local.date() + timedelta(days=i)
        at = datetime.combine(day, time(hh, mm_), tz())
        if at <= now:
            continue
        if i == 0 and day.isoformat() in active:
            continue
        if i == 0 and streak_now > 0:
            title, body = f"Giữ chuỗi {streak_now} ngày 🔥", "Luyện một chút thôi là giữ được chuỗi rồi!"
        elif i == 0 and due:
            title, body = "Ôn 5 phút nhé 🧠", f"Có {due} chủ đề đến lúc ôn lại để nhớ lâu hơn."
        else:
            title, body = "Học cùng đang chờ bạn 🦉", "Ôn 5 phút mỗi ngày giúp nhớ bài lâu hơn!"
        out.append({"id": f"day:{day.isoformat()}", "at": at.isoformat(), "title": title, "body": body})
    if not chest.get("ready") and not chest.get("claimed"):
        sunday = local.date() + timedelta(days=6 - local.weekday())
        at = datetime.combine(sunday, time(17, 0), tz())
        left = max(0, chest.get("need", 0) - chest.get("have", 0))
        if at > now and left <= 1:
            out.append(
                {
                    "id": f"chest:{sunday.isoformat()}",
                    "at": at.isoformat(),
                    "title": "Rương tuần sắp đóng 🎁",
                    "body": "Luyện hôm nay là mở được rương tuần này!",
                }
            )
    return sorted(out, key=lambda r: r["at"])


@router.get("/reminders")
async def reminders(profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)) -> dict:
    """What the iPad schedules as local notifications (it replaces them each time the app opens)."""
    from app.learning.fun import active_days, streak, today_out

    days = await active_days(db, profile, days=30)
    today = budget_day()
    rv = await review_out(db, profile)
    chest = (await today_out(db, profile))["chest"]
    return reminder_settings(profile) | {
        "items": reminders_for(profile, set(days), streak(days, today), rv["due"], chest)
    }


class RemindersIn(BaseModel):
    on: bool
    time: str = Field(default=REMINDER_DEFAULT, pattern=r"^\d{2}:\d{2}$")


def set_reminders(profile: Profile, body: RemindersIn) -> dict:
    hh, mm_ = (int(x) for x in body.time.split(":"))
    if mm_ > 59 or not REMINDER_EARLIEST <= time(min(hh, 23), mm_) <= REMINDER_LATEST:
        raise HTTPException(422, "reminder_time_out_of_range")
    fun = dict(profile.fun or {})
    fun["reminders"] = {"on": body.on, "time": body.time}
    profile.fun = fun
    return reminder_settings(profile)


# ---------------------------------------------------------------- Cửa hàng sao


def shop_out(profile: Profile) -> dict:
    owned = set((profile.fun or {}).get("owned", []))
    wear = rw.wear_out(profile)
    return {
        "fun": rw.fun_on(profile),
        "stars": profile.stars or 0,
        "balance": rw.balance(profile),
        "wear": wear,
        "slots": list(rw.SLOTS),
        "items": [
            rw.shop_item(i[0]) | {"owned": i[0] in owned, "worn": wear.get(i[1], {}).get("id") == i[0]}
            for i in rw.SHOP
        ],
    }


@router.get("/shop")
async def shop(profile: Profile = Depends(current_profile)) -> dict:
    return shop_out(profile)


class BuyIn(BaseModel):
    item: str = Field(max_length=32)


@router.post("/shop/buy")
async def buy(
    body: BuyIn, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    """Buys and puts on the item. Stars spent stay counted everywhere else (stickers, goals)."""
    if body.item not in rw._SHOP:
        raise HTTPException(404, "item_not_found")
    item = rw.shop_item(body.item)
    fun = dict(profile.fun or {})
    owned = list(fun.get("owned", []))
    if body.item not in owned:
        if rw.balance(profile) < item["price"]:
            raise HTTPException(409, "not_enough_stars")
        fun["spent"] = int(fun.get("spent", 0)) + item["price"]
        owned.append(body.item)
    fun["owned"] = owned
    fun["wear"] = {**fun.get("wear", {}), item["slot"]: body.item}
    profile.fun = fun
    await db.commit()
    return shop_out(profile)


class WearIn(BaseModel):
    slot: Literal["hat", "glasses", "pet", "thing", "bg"]
    item: str | None = Field(default=None, max_length=32)  # None takes it off


@router.post("/shop/wear")
async def wear(
    body: WearIn, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    fun = dict(profile.fun or {})
    wear_now = dict(fun.get("wear", {}))
    if body.item is None:
        wear_now.pop(body.slot, None)
    else:
        if body.item not in fun.get("owned", []) or rw._SHOP[body.item][1] != body.slot:
            raise HTTPException(409, "not_owned")
        wear_now[body.slot] = body.item
    fun["wear"] = wear_now
    profile.fun = fun
    await db.commit()
    return shop_out(profile)


# ---------------------------------------------------------------- the parent's goal


@router.get("/goal")
async def my_goal(profile: Profile = Depends(current_profile)) -> dict:
    return {"goal": rw.goal_out(profile), "fun": rw.fun_on(profile)}


class GoalIn(BaseModel):
    title: str = Field(min_length=2, max_length=80)
    target: int = Field(ge=rw.GOAL_MIN, le=rw.GOAL_MAX)


def set_goal(profile: Profile, body: GoalIn) -> dict | None:
    """A new goal: counts the stars earned from now on. Replaces the one before (kept in history if
    it was reached)."""
    fun = dict(profile.fun or {})
    old = fun.get("goal")
    if old and old.get("done_at"):
        fun["goals_done"] = [*fun.get("goals_done", []), old][-10:]
    fun["goal"] = {
        "id": secrets.token_hex(6),
        "title": body.title.strip(),
        "target": body.target,
        "start": profile.stars or 0,
        "created": datetime.now(UTC).isoformat(),
    }
    profile.fun = fun
    return rw.goal_out(profile)


def end_goal(profile: Profile, given: bool) -> None:
    """The parent gave the reward (or took the goal away)."""
    fun = dict(profile.fun or {})
    g = fun.pop("goal", None)
    if g and given and g.get("done_at"):
        fun["goals_done"] = [*fun.get("goals_done", []), {**g, "given_at": datetime.now(UTC).isoformat()}][
            -10:
        ]
    profile.fun = fun


def goals_history(profile: Profile) -> list[dict]:
    return [
        {
            "title": g["title"],
            "target": g["target"],
            "done_at": g.get("done_at"),
            "given_at": g.get("given_at"),
        }
        for g in reversed((profile.fun or {}).get("goals_done", []))
    ]


def goal_notice(profile: Profile) -> dict | None:
    """For the parent page: a reached goal not given yet."""
    g = rw.goal_out(profile)
    if not g or not g["done_at"]:
        return None
    return {
        "kind": "goal",
        "id": g["id"],
        "profile_id": profile.id,
        "name": profile.display_name,
        "title": g["title"],
        "challenge": f"Đủ {g['target']} ⭐",
        "done_at": g["done_at"],
    }


# ---------------------------------------------------------------- parent endpoints


@router.get("/parent/profiles/{profile_id}/mistakes")
async def child_mistakes(
    profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    return await mistakes_out(db, profile)


@router.get("/parent/profiles/{profile_id}/reminders")
async def child_reminders(profile: Profile = Depends(parent_profile)) -> dict:
    return reminder_settings(profile)


@router.put("/parent/profiles/{profile_id}/reminders")
async def put_child_reminders(
    body: RemindersIn, profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    out = set_reminders(profile, body)
    await db.commit()
    return out


@router.get("/parent/profiles/{profile_id}/goal")
async def child_goal(profile: Profile = Depends(parent_profile)) -> dict:
    return {
        "goal": rw.goal_out(profile),
        "history": goals_history(profile),
        "min": rw.GOAL_MIN,
        "max": rw.GOAL_MAX,
    }


@router.put("/parent/profiles/{profile_id}/goal")
async def put_child_goal(
    body: GoalIn, profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    goal = set_goal(profile, body)
    await db.commit()
    return {"goal": goal, "history": goals_history(profile)}


@router.post("/parent/profiles/{profile_id}/goal/given")
async def child_goal_given(
    profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    g = rw.goal_out(profile)
    if not g or not g["done_at"]:
        raise HTTPException(409, "goal_not_reached")
    end_goal(profile, given=True)
    await db.commit()
    return {"goal": None, "history": goals_history(profile)}


@router.delete("/parent/profiles/{profile_id}/goal")
async def delete_child_goal(
    profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    end_goal(profile, given=False)
    await db.commit()
    return {"goal": None, "history": goals_history(profile)}
