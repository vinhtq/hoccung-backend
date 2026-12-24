"""Games that make practice fun: daily quests, the streak of days, the weekly chest, the island map
(stages of the book), a boss at the end of each stage, "Giải nhanh 60 giây", mini-games and the
learner's interests.

Every question of the boss and of the 60-second round is an ordinary practice item (make_items),
answered and graded with POST /v1/items/{id}/attempts like any other: mastery and stars follow. This
module only keeps the run (which items, when it started) in profile.fun and scores it at the end, from
the attempts the server graded.

Primary learners see all of it with the fun look; from lớp 6 the app shows a calmer version (a mastery
map, an exam countdown); the data is the same.
"""

import random
import secrets
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from typing import Literal

import yaml
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.security import as_utc, current_profile, current_session
from app.chat.budget import budget_day
from app.config import get_settings
from app.db.models import Attempt, AuthSession, Conversation, Message, Profile, StarEvent
from app.db.session import get_db
from app.learning import mastery as mm
from app.learning import rewards as rw
from app.learning.select import Pick, learner_grade
from app.learning.skills import Skill, get_graph
from app.learning.subjects import require_subject, school_level

router = APIRouter(prefix="/v1/fun", tags=["fun"])

STAGE_SIZE = 4  # skills per stage when the subject has no book data
BOSS_QUESTIONS = 5
BOSS_STARS = 3
SPEED_SECONDS = 60
SPEED_GRACE_SECONDS = 15  # network time on top of the minute
SPEED_QUESTIONS = 15
SPEED_SUBJECTS = ("math", "physics", "chemistry", "english")
CHEST_DAYS = 4  # active days in a week (Mon–Sun) that open the chest
CHEST_STARS = 5
QUEST_STARS = 3
MAX_RUNS_KEPT = 6
MAX_INTERESTS = 5
GAMES = ("speed", "boss", "word_match", "flip_cards", "math_race", "formula_cards")

BOSSES = [
    ("🐲", "Rồng Lửa"),
    ("🐙", "Bạch Tuộc Khổng Lồ"),
    ("🦖", "Khủng Long Bạo Chúa"),
    ("👾", "Quái Vật Số"),
    ("🦈", "Cá Mập Răng Cưa"),
    ("🧙", "Phù Thuỷ Câu Đố"),
    ("🤖", "Rô-bốt Sắt"),
    ("🦂", "Bọ Cạp Sa Mạc"),
]
ISLANDS = ["🏝️", "🌋", "🏔️", "🌲", "🏜️", "🏰", "🌸", "❄️", "🍄", "🌈"]

# Interests a learner (or parent) can pick; the tutor uses them in word problems.
INTERESTS = [
    ("bong_da", "⚽", "Bóng đá"),
    ("khung_long", "🦕", "Khủng long"),
    ("vu_tru", "🚀", "Vũ trụ"),
    ("dong_vat", "🐾", "Động vật"),
    ("ve", "🎨", "Vẽ"),
    ("am_nhac", "🎵", "Âm nhạc"),
    ("nau_an", "🍳", "Nấu ăn"),
    ("game", "🎮", "Trò chơi điện tử"),
    ("xe", "🚗", "Xe cộ"),
    ("sieu_anh_hung", "🦸", "Siêu anh hùng"),
    ("cong_chua", "👑", "Công chúa, hoàng tử"),
    ("thien_nhien", "🌳", "Thiên nhiên"),
    ("the_thao", "🏸", "Thể thao"),
    ("doc_sach", "📚", "Đọc sách"),
    ("cong_nghe", "💻", "Công nghệ"),
]
_INTEREST = {i[0]: i for i in INTERESTS}


def interests_of(profile: Profile) -> list[dict]:
    return [
        {"id": i, "emoji": _INTEREST[i][1], "name": _INTEREST[i][2]}
        for i in (profile.fun or {}).get("interests", [])
        if i in _INTEREST
    ]


# ---------------------------------------------------------------- days, quests, streak, chest


def week_of(day: str) -> str:
    y, w, _ = date.fromisoformat(day).isocalendar()
    return f"{y}-W{w:02d}"


async def active_days(db: AsyncSession, profile: Profile, days: int = 60) -> dict[str, dict]:
    """budget day → {"correct": n, "chat": n, "game": bool} for the learner's last `days` days."""
    since = datetime.now(UTC) - timedelta(days=days)
    out: dict[str, dict] = {}

    def at(day: str) -> dict:
        return out.setdefault(day, {"correct": 0, "answers": 0, "chat": 0, "game": False})

    rows = await db.execute(
        select(Attempt.created_at, Attempt.correct).where(
            Attempt.profile_id == profile.id, Attempt.created_at >= since
        )
    )
    for created, correct in rows.all():
        d = at(budget_day(as_utc(created)))
        d["answers"] += 1
        d["correct"] += 1 if correct else 0
    msgs = await db.scalars(
        select(Message.created_at)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.profile_id == profile.id, Message.role == "user", Message.created_at >= since)
    )
    for created in msgs:
        at(budget_day(as_utc(created)))["chat"] += 1
    for day in (profile.fun or {}).get("played", []):
        at(day)["game"] = True
    return out


def streak(days: dict[str, dict], today: str) -> int:
    """Days in a row with any learning, up to today (today not started yet doesn't break it)."""
    d = date.fromisoformat(today)
    if today not in days:
        d -= timedelta(days=1)
    n = 0
    while d.isoformat() in days:
        n += 1
        d -= timedelta(days=1)
    return n


def quests_for(profile: Profile, today: dict) -> list[dict]:
    primary = school_level(profile.grade, profile.birth_year) == "primary"
    goal_correct = 5 if primary else 8
    rows = [
        ("correct", "✅", f"Làm đúng {goal_correct} câu", today["correct"], goal_correct),
        ("chat", "💬", "Hỏi Học cùng 3 lần", today["chat"], 3),
        ("game", "🎮", "Chơi một trò chơi", 1 if today["game"] else 0, 1),
    ]
    return [
        {
            "id": qid,
            "emoji": emoji,
            "title": title,
            "progress": min(have, goal),
            "goal": goal,
            "done": have >= goal,
        }
        for qid, emoji, title, have, goal in rows
    ]


def exam_for(profile: Profile, now: datetime | None = None) -> dict | None:
    """The next big test for secondary learners, with approximate dates (schools and provinces differ)."""
    grade = learner_grade(profile.grade, profile.birth_year)
    if grade <= 5:
        return None
    today = (now or datetime.now(UTC)).date()
    y = today.year

    def nxt(month: int, day: int) -> date:
        d = date(y, month, day)
        return d if d >= today else date(y + 1, month, day)

    if grade == 12:
        name, when = "Kỳ thi tốt nghiệp THPT", nxt(6, 11)
    elif grade == 9:
        name, when = "Kỳ thi vào lớp 10", nxt(6, 1)
    else:
        end1, end2 = nxt(12, 20), nxt(5, 5)
        name, when = ("Kiểm tra cuối học kỳ 1", end1) if end1 <= end2 else ("Kiểm tra cuối học kỳ 2", end2)
    return {"name": name, "date": when.isoformat(), "days": (when - today).days, "approx": True}


async def today_out(db: AsyncSession, profile: Profile) -> dict:
    from app.learning import habits
    from app.learning.exam import exam_grade

    day = budget_day()
    days = await active_days(db, profile)
    today = days.get(day, {"correct": 0, "answers": 0, "chat": 0, "game": False})
    quests = quests_for(profile, today)
    week = week_of(day)
    week_days = sorted(d for d in days if week_of(d) == week)
    refs = set(
        await db.scalars(
            select(StarEvent.ref).where(
                StarEvent.profile_id == profile.id,
                StarEvent.ref.in_([f"quests:{day}", f"chest:{week}"]),
            )
        )
    )
    monday = date.fromisoformat(day) - timedelta(days=date.fromisoformat(day).weekday())
    return {
        "fun": rw.fun_on(profile),
        "day": day,
        "quests": quests,
        "quests_bonus": {
            "stars": QUEST_STARS,
            "ready": all(q["done"] for q in quests),
            "claimed": f"quests:{day}" in refs,
        },
        "streak": streak(days, day),
        "chest": {
            "week": week,
            "need": CHEST_DAYS,
            "have": len(week_days),
            "days": [
                {
                    "day": (monday + timedelta(days=i)).isoformat(),
                    "active": (monday + timedelta(days=i)).isoformat() in days,
                }
                for i in range(7)
            ],
            "stars": CHEST_STARS,
            "ready": len(week_days) >= CHEST_DAYS,
            "claimed": f"chest:{week}" in refs,
        },
        "best": (profile.fun or {}).get("best", {}),
        "exam": exam_for(profile),
        "interests": interests_of(profile),
        "review": await habits.review_out(db, profile),
        "mistakes": await habits.mistake_counts(db, profile),
        "goal": rw.goal_out(profile),
        "wear": rw.wear_out(profile),
        "balance": rw.balance(profile),
        "exam_plan": exam_grade(profile) is not None,
    }


@router.get("/today")
async def today(profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)) -> dict:
    return await today_out(db, profile)


class ClaimIn(BaseModel):
    what: Literal["quests", "chest"]


@router.post("/claim")
async def claim(
    body: ClaimIn, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    state = await today_out(db, profile)
    if body.what == "quests":
        box, ref, n = state["quests_bonus"], f"quests:{state['day']}", QUEST_STARS
    else:
        box, ref, n = state["chest"], f"chest:{state['chest']['week']}", CHEST_STARS
    if not box["ready"]:
        raise HTTPException(409, "not_ready")
    reward = await rw.award_bonus(db, profile, body.what, ref, n)
    if reward is None:
        raise HTTPException(409, "already_claimed")
    await db.commit()
    return {"reward": reward, "today": await today_out(db, profile)}


def mark_played(profile: Profile, game: str, score: int | None = None) -> bool:
    """Records today as a game day and the best score; True when the score is a new best."""
    fun = dict(profile.fun or {})
    day = budget_day()
    played = [
        d for d in fun.get("played", []) if d >= (date.fromisoformat(day) - timedelta(days=60)).isoformat()
    ]
    if day not in played:
        played.append(day)
    fun["played"] = played
    new_best = False
    if score is not None:
        best = dict(fun.get("best", {}))
        if score > int(best.get(game, 0)):
            best[game] = score
            new_best = True
        fun["best"] = best
    profile.fun = fun
    return new_best


class PlayedIn(BaseModel):
    game: Literal["word_match", "flip_cards", "math_race", "formula_cards"]
    score: int = Field(ge=0, le=1000)


@router.post("/played")
async def played(
    body: PlayedIn, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    """A mini-game played on the device (its questions are made on the device): today counts as a
    game day, the best score is kept, and the first game of the day gives a star."""
    new_best = mark_played(profile, body.game, body.score)
    reward = await rw.award_star(db, profile, "game", f"game:{body.game}:{budget_day()}")
    await db.commit()
    return {"new_best": new_best, "best": profile.fun["best"].get(body.game, 0), "reward": reward}


# ---------------------------------------------------------------- the map: stages, bosses


def stages_for(profile: Profile, subject: str, rows: dict) -> list[dict]:
    """The learner's year in stages: the book's chapters when there is book data, else the grade's
    topics in groups of STAGE_SIZE. Each stage: its skills, how much is "vững", and its boss."""
    from app.learning.routes import book_for  # routes imports this module's router

    graph = get_graph(subject)
    grade = learner_grade(profile.grade, profile.birth_year)
    won = set((profile.fun or {}).get("bosses", []))
    pos = book_for(profile, subject)
    groups: list[tuple[str, str, list[Skill]]] = []
    current_code = None
    if pos is not None and pos.chapters:
        for c in pos.chapters:
            codes = list(
                dict.fromkeys(code for ls in c.lessons for code in ls.skills if code in graph.by_code)
            )
            if codes:
                groups.append((c.code, f"Chương {c.n}: {c.name}", [graph.by_code[x] for x in codes]))
        current_code = pos.chapter.code if pos.chapter else None
    else:
        mine = [s for s in graph.skills if s.grade == grade]
        if not mine:
            lower = [s.grade for s in graph.skills if s.grade < grade]
            mine = [s for s in graph.skills if lower and s.grade == max(lower)]
        mine.sort(key=lambda s: (s.term, s.order))
        for i in range(0, len(mine), STAGE_SIZE):
            part = mine[i : i + STAGE_SIZE]
            groups.append((f"{subject}.g{grade}.{i // STAGE_SIZE + 1}", part[0].name, part))
    out = []
    for i, (code, name, skills) in enumerate(groups):
        levels = [mm.level(rows.get(s.code)) for s in skills]
        strong = sum(1 for lv in levels if lv == "strong")
        started = sum(1 for lv in levels if lv != "new")
        emoji, boss = BOSSES[i % len(BOSSES)]
        out.append(
            {
                "code": code,
                "n": i + 1,
                "name": name,
                "island": ISLANDS[i % len(ISLANDS)],
                "skills": [
                    {"code": s.code, "name": s.name, "level": lv}
                    for s, lv in zip(skills, levels, strict=True)
                ],
                "strong": strong,
                "started": started,
                "total": len(skills),
                "percent": round(100 * strong / len(skills)),
                "boss": {"emoji": emoji, "name": boss, "won": code in won},
                "status": "",
            }
        )
    # done: the boss is beaten or every topic is "vững"; current: the class's chapter, else the first
    # stage not done; the ones after it are still to come (they can be visited, the map doesn't lock).
    for s in out:
        s["status"] = "done" if s["boss"]["won"] or s["strong"] == s["total"] else ""
    # The class's chapter, or (when it is done) the next stage not done after it.
    start = next((k for k, s in enumerate(out) if s["code"] == current_code), 0)
    here = next((s for s in out[start:] if s["status"] != "done"), None) or next(
        (s for s in out if s["status"] != "done"), None
    )
    after = False
    for s in out:
        if s is here:
            s["status"], after = "current", True
        elif not s["status"]:
            s["status"] = "upcoming" if after else "open"
    return out


@router.get("/map")
async def stage_map(
    subject: str = "math", profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    from app.learning.routes import mastery_rows, subject_or_404

    subject = require_subject(profile, subject_or_404(subject))
    stages = stages_for(profile, subject, await mastery_rows(db, profile.id))
    return {
        "subject": subject,
        "fun": rw.fun_on(profile),
        "grade": learner_grade(profile.grade, profile.birth_year),
        "stages": stages,
        "exam": exam_for(profile),
    }


# ---------------------------------------------------------------- runs: the boss and the 60-second round


def _save_run(profile: Profile, run: dict) -> str:
    fun = dict(profile.fun or {})
    runs = dict(fun.get("runs", {}))
    run_id = secrets.token_hex(8)
    runs[run_id] = run
    fun["runs"] = dict(sorted(runs.items(), key=lambda kv: kv[1]["started"])[-MAX_RUNS_KEPT:])
    profile.fun = fun
    return run_id


class BossIn(BaseModel):
    subject: str = Field(max_length=16)
    stage: str = Field(max_length=48)


@router.post("/boss", status_code=201)
async def start_boss(
    body: BossIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict:
    from app.learning.routes import item_out, make_items, mastery_rows, require_active, subject_or_404

    require_active(session)
    subject = require_subject(profile, subject_or_404(body.subject))
    rows = await mastery_rows(db, profile.id)
    stage = next((s for s in stages_for(profile, subject, rows) if s["code"] == body.stage), None)
    if stage is None:
        raise HTTPException(404, "stage_not_found")
    graph = get_graph(subject)
    skills = [graph.by_code[s["code"]] for s in stage["skills"]]
    random.shuffle(skills)
    picks = [Pick(skills[i % len(skills)], "review") for i in range(BOSS_QUESTIONS)]
    items = await make_items(db, profile, picks, rows)
    await db.flush()
    run_id = _save_run(
        profile,
        {
            "kind": "boss",
            "subject": subject,
            "stage": stage["code"],
            "items": [i.id for i in items],
            "started": datetime.now(UTC).isoformat(),
        },
    )
    await db.commit()
    return {
        "run": run_id,
        "boss": stage["boss"] | {"hp": BOSS_QUESTIONS, "lives": 3, "stars": BOSS_STARS},
        "stage": {"code": stage["code"], "name": stage["name"]},
        "items": [item_out(i) for i in items],
    }


class SpeedIn(BaseModel):
    subject: str = Field(default="math", max_length=16)


@router.post("/speed", status_code=201)
async def start_speed(
    body: SpeedIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Easy questions (difficulty 1) of the topics the learner has started, as many as they can in a
    minute. The score is the questions right on the first try, counted on the server."""
    from app.learning.routes import item_out, make_items, mastery_rows, require_active, subject_or_404

    require_active(session)
    subject = require_subject(profile, subject_or_404(body.subject))
    if subject not in SPEED_SUBJECTS:
        raise HTTPException(422, "no_speed_round")
    rows = await mastery_rows(db, profile.id)
    stages = stages_for(profile, subject, rows)
    here = next((i for i, s in enumerate(stages) if s["status"] == "current"), 0)
    graph = get_graph(subject)
    codes = [sk["code"] for s in stages[: here + 1] for sk in s["skills"] if sk["level"] != "new"] or [
        sk["code"] for sk in (stages[here]["skills"] if stages else [])
    ]
    if not codes:
        raise HTTPException(422, "no_speed_round")
    pool = [graph.by_code[c] for c in codes]
    picks = [Pick(random.choice(pool), "review") for _ in range(SPEED_QUESTIONS)]
    items = await make_items(db, profile, picks, rows, levels=[1] * len(picks))
    await db.flush()
    run_id = _save_run(
        profile,
        {
            "kind": "speed",
            "subject": subject,
            "items": [i.id for i in items],
            "started": datetime.now(UTC).isoformat(),
        },
    )
    await db.commit()
    best = int((profile.fun or {}).get("best", {}).get(f"speed:{subject}", 0))
    return {"run": run_id, "seconds": SPEED_SECONDS, "best": best, "items": [item_out(i) for i in items]}


@router.post("/runs/{run_id}/finish")
async def finish_run(
    run_id: str, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    run = (profile.fun or {}).get("runs", {}).get(run_id)
    if run is None:
        raise HTTPException(404, "run_not_found")
    started = datetime.fromisoformat(run["started"])
    attempts = (
        await db.scalars(
            select(Attempt).where(Attempt.profile_id == profile.id, Attempt.item_id.in_(run["items"]))
        )
    ).all()
    solved = {a.item_id for a in attempts if a.correct}
    reward = None
    if run["kind"] in ("review", "mistakes", "mock"):
        from app.learning import exam, habits

        finish = {
            "review": habits.finish_review,
            "mistakes": habits.finish_mistakes,
            "mock": exam.finish_mock,
        }
        out = await finish[run["kind"]](db, profile, run, solved, attempts)
        await db.commit()
        return out
    if run["kind"] == "speed":
        end = started + timedelta(seconds=SPEED_SECONDS + SPEED_GRACE_SECONDS)
        score = len(
            {a.item_id for a in attempts if a.correct and a.first_try and as_utc(a.created_at) <= end}
        )
        game = f"speed:{run['subject']}"
        new_best = mark_played(profile, game, score)
        if new_best and score > 0:
            reward = await rw.award_bonus(db, profile, "speed", f"best:{game}:{score}", 1)
        out = {"kind": "speed", "score": score, "best": profile.fun["best"][game], "new_best": new_best}
    else:
        won = all(i in solved for i in run["items"])
        mark_played(profile, "boss")
        if won:
            fun = dict(profile.fun)
            fun["bosses"] = sorted({*fun.get("bosses", []), run["stage"]})
            profile.fun = fun
            reward = await rw.award_bonus(db, profile, "boss", f"boss:{run['stage']}", BOSS_STARS)
        out = {
            "kind": "boss",
            "won": won,
            "hits": len([i for i in run["items"] if i in solved]),
            "hp": len(run["items"]),
        }
    await db.commit()
    return out | {"reward": reward}


# ---------------------------------------------------------------- cards for mini-games


@lru_cache
def _content(path: str) -> dict:
    return yaml.safe_load((get_settings().content_dir / path).read_text(encoding="utf-8"))


@router.get("/cards")
async def cards(
    kind: Literal["words", "formulas"],
    subject: str = "math",
    n: int = 8,
    profile: Profile = Depends(current_profile),
) -> dict:
    """Pairs for the mini-games: English words (word match, flip cards) or formulas (lớp 6+)."""
    grade = learner_grade(profile.grade, profile.birth_year)
    n = max(4, min(n, 12))
    if kind == "words":
        require_subject(profile, "english")
        vocab = _content("english/vocab.yaml")
        topic = random.choice([t for t, words in vocab.items() if len(words) >= n])
        words = random.sample(vocab[topic], n)
        pairs = [{"front": w[0].split("/")[0], "back": w[1]} for w in words]
        return {"kind": kind, "topic": topic, "pairs": pairs}
    if subject not in ("math", "physics", "chemistry"):
        raise HTTPException(404, "no_formulas")
    require_subject(profile, subject)
    rows = [r for r in _content("fun/formulas.yaml").get(subject, []) if r[2] <= grade]
    if not rows:
        raise HTTPException(404, "no_formulas")
    # This year's formulas first, then earlier ones to review.
    rows.sort(key=lambda r: (r[2] != grade, random.random()))
    return {
        "kind": kind,
        "subject": subject,
        "pairs": [{"front": r[0], "back": r[1], "grade": r[2]} for r in rows[:n]],
    }


# ---------------------------------------------------------------- interests


class InterestsIn(BaseModel):
    interests: list[str] = Field(default_factory=list, max_length=MAX_INTERESTS)


def set_interests(profile: Profile, ids: list[str]) -> list[dict]:
    fun = dict(profile.fun or {})
    fun["interests"] = [i for i in dict.fromkeys(ids) if i in _INTEREST][:MAX_INTERESTS]
    profile.fun = fun
    return interests_of(profile)


@router.get("/interests")
async def list_interests(profile: Profile = Depends(current_profile)) -> dict:
    return {
        "all": [{"id": i, "emoji": e, "name": n} for i, e, n in INTERESTS],
        "mine": interests_of(profile),
        "max": MAX_INTERESTS,
    }


@router.put("/interests")
async def put_interests(
    body: InterestsIn, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    mine = set_interests(profile, body.interests)
    await db.commit()
    return {"mine": mine}


SUBJECT_NAMES = {"math": "Toán", "physics": "Vật lí", "chemistry": "Hoá học"}


def export_review() -> str:
    """review/fun.md: the formula cards of the mini-game, for teachers to check.
    python -m app.learning.fun"""
    md = [
        "# Thẻ công thức (trò chơi «Thẻ công thức», «Ghép công thức», lớp 6 trở lên)",
        "",
        "Nguồn: fun/formulas.yaml. Thầy cô kiểm tra tên, công thức và lớp; ghi chú sửa vào cột cuối.",
        "",
    ]
    for subject, rows in _content("fun/formulas.yaml").items():
        md += [
            f"## {SUBJECT_NAMES.get(subject, subject)}",
            "",
            "| Lớp | Tên | Công thức | Ghi chú |",
            "|---|---|---|---|",
        ]
        cell = lambda t: t.replace("|", "\\|")  # noqa: E731
        md += [
            f"| {g} | {cell(front)} | {cell(back)} | |" for front, back, g in sorted(rows, key=lambda r: r[2])
        ]
        md.append("")
    out = get_settings().content_dir / "review" / "fun.md"
    out.write_text("\n".join(md), encoding="utf-8")
    return str(out)


if __name__ == "__main__":
    print(export_review())
