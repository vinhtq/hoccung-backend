"""Giải đấu tuần: learners of the same grade (khối) compete on the week's points, in groups of about
GROUP_SIZE.

- Only when a parent turns it on (profile.league_on). Children never see each other's names, schools
  or photos: each learner shows only a made-up nickname ("Cáo Xanh 27") and an emoji. There is no way to
  message other learners.
- Points come only from questions the server graded and the learner got right on the first try (practice,
  homework, the boss, the 60-second round), more for harder ones, at most DAILY_CAP a day, so learning a
  little every day beats one long night. Chat doesn't count.
- The week runs Monday 00:00 to Sunday CLOSE_HOUR:00 (Vietnam time). When it closes (lazily: the first
  call after it), every learner of the grade gets a LeagueResult, the top three get stars, and tiers move:
  the top third of a group with points goes up one tier; a learner only goes down after a week with no
  points at all.
"""

import hashlib
import math
import random
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.account import push
from app.account.security import as_utc, current_profile
from app.config import get_settings
from app.db.models import Attempt, Item, LeagueResult, Profile
from app.db.session import get_db
from app.learning import rewards as rw
from app.learning.routes import parent_profile
from app.learning.select import learner_grade

router = APIRouter(prefix="/v1", tags=["league"])

GROUP_SIZE = 30
DAILY_CAP = 150
CLOSE_HOUR = 21  # Sunday
PRIZES = {1: 10, 2: 7, 3: 5}  # stars for the top three of a group
PLAYED_STARS = 1  # for any week with points
TIERS = [
    ("dong", "🥉", "Đồng"),
    ("bac", "🥈", "Bạc"),
    ("vang", "🥇", "Vàng"),
    ("kim_cuong", "💎", "Kim cương"),
]

ANIMALS = [
    ("🦊", "Cáo"), ("🐼", "Gấu Trúc"), ("🐯", "Hổ"), ("🦉", "Cú"), ("🐬", "Cá Heo"), ("🐢", "Rùa"),
    ("🐧", "Cánh Cụt"), ("🦁", "Sư Tử"), ("🐨", "Koala"), ("🐸", "Ếch"), ("🦄", "Kỳ Lân"), ("🐝", "Ong"),
    ("🐙", "Bạch Tuộc"), ("🦒", "Hươu"), ("🐳", "Cá Voi"), ("🦜", "Vẹt"),
]  # fmt: skip
# Few learners yet (13/12/2026 launch): grades join up, companions fill small boards, small groups play
# against their own last week instead of for places.
MIN_GRADE = 8  # a grade with fewer joins the next grades of the same school level
MIN_REAL = 5  # fewer real learners in a group: no prizes for places, "beat your last week" instead
BOARD_MIN = 6  # rows on a small board (real learners, last week's self, companions)
BEAT_STARS = 3
PROMOTE_DAYS = 3  # days with points in the week needed to go up a tier
DEFAULT_WEEK = 200  # a companion's usual week before there are results to learn it from
LEVELS = [range(1, 6), range(6, 10), range(10, 13)]
BOTS = [
    ("🤖", "Rô-bốt Chăm Chỉ (bạn ảo)"),
    ("🛸", "Phi Thuyền Tò Mò (bạn ảo)"),
    ("🦾", "Rô-bốt Siêu Tốc (bạn ảo)"),
    ("🎈", "Bóng Bay Kiên Trì (bạn ảo)"),
    ("🚂", "Tàu Hoả Đều Đặn (bạn ảo)"),
]
BOT_PACE = (0.6, 0.85, 1.1, 1.35, 1.6)
COLOURS = ["Xanh", "Đỏ", "Vàng", "Tím", "Cam", "Hồng", "Bạc", "Lam", "Ngọc", "Nâu"]


def tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def week_of(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def week_now(now: datetime | None = None) -> str:
    return week_of((now or datetime.now(UTC)).astimezone(tz()).date())


def week_before(week: str) -> str:
    return week_of(week_start_date(week) - timedelta(days=7))


def week_start_date(week: str) -> date:
    y, w = week.split("-W")
    return date.fromisocalendar(int(y), int(w), 1)


def bounds(week: str) -> tuple[datetime, datetime]:
    """Monday 00:00 and Sunday CLOSE_HOUR:00, local time, as UTC."""
    monday = week_start_date(week)
    start = datetime(monday.year, monday.month, monday.day, tzinfo=tz())
    close = start + timedelta(days=6, hours=CLOSE_HOUR)
    return start.astimezone(UTC), close.astimezone(UTC)


def closed(week: str, now: datetime | None = None) -> bool:
    return (now or datetime.now(UTC)) >= bounds(week)[1]


def points_for(difficulty: int | None) -> int:
    return 10 + 5 * (max(1, difficulty or 1) - 1)


def tier_out(n: int) -> dict:
    code, emoji, name = TIERS[max(0, min(n, len(TIERS) - 1))]
    return {"n": n, "code": code, "emoji": emoji, "name": name}


def tier_of(p: Profile) -> int:
    return int((p.fun or {}).get("tier", 0))


def nick_of(p: Profile) -> dict:
    nick = (p.fun or {}).get("nick")
    return nick if isinstance(nick, dict) else {"name": "Bạn học", "emoji": "🙂"}


def new_nick(p: Profile) -> dict:
    emoji, animal = random.choice(ANIMALS)
    nick = {"name": f"{animal} {random.choice(COLOURS)} {random.randint(10, 99)}", "emoji": emoji}
    fun = dict(p.fun or {})
    fun["nick"] = nick
    p.fun = fun
    return nick


async def week_scores(db: AsyncSession, profile_ids: list[str], week: str) -> dict[str, tuple[int, int]]:
    """profile id → (points, days with points) of the week: first-try right answers, by difficulty,
    capped per local day."""
    if not profile_ids:
        return {}
    start, close = bounds(week)
    rows = await db.execute(
        select(Attempt.profile_id, Attempt.created_at, Item.difficulty)
        .join(Item, Item.id == Attempt.item_id)
        .where(
            Attempt.profile_id.in_(profile_ids),
            Attempt.first_try.is_(True),
            Attempt.correct.is_(True),
            Attempt.created_at >= start,
            Attempt.created_at < close,
        )
    )
    per_day: dict[tuple[str, date], int] = {}
    for pid, at, difficulty in rows.all():
        key = (pid, as_utc(at).astimezone(tz()).date())
        per_day[key] = min(DAILY_CAP, per_day.get(key, 0) + points_for(difficulty))
    out = dict.fromkeys(profile_ids, (0, 0))
    for (pid, _), pts in per_day.items():
        out[pid] = (out[pid][0] + pts, out[pid][1] + 1)
    return out


async def week_points(db: AsyncSession, profile_ids: list[str], week: str) -> dict[str, int]:
    return {pid: pts for pid, (pts, _) in (await week_scores(db, profile_ids, week)).items()}


def joined(p: Profile) -> datetime:
    at = (p.fun or {}).get("league_since")
    return datetime.fromisoformat(at) if at else datetime.max.replace(tzinfo=UTC)


def grade_of(p: Profile) -> int:
    return max(1, min(12, learner_grade(p.grade, p.birth_year)))


def level_of(grade: int) -> int:
    return next(i for i, lv in enumerate(LEVELS) if max(1, min(12, grade)) in lv)


async def members(db: AsyncSession, level: int) -> list[Profile]:
    """Everyone in the league in this school level (lớp 1–5, 6–9 or 10–12)."""
    rows = await db.scalars(select(Profile).where(Profile.league_on.is_(True), Profile.deleted_at.is_(None)))
    return [p for p in rows if grade_of(p) in LEVELS[level]]


def brackets(counts: dict[int, int]) -> list[list[int]]:
    """Grades that play together: a grade with fewer than MIN_GRADE learners joins the next grades of
    the same school level until there are enough (the rest join the last bracket of the level)."""
    out: list[list[int]] = []
    for lv in LEVELS:
        mine: list[list[int]] = []
        cur, n = [], 0
        for g in lv:
            if not counts.get(g):
                continue
            cur.append(g)
            n += counts[g]
            if n >= MIN_GRADE:
                mine.append(cur)
                cur, n = [], 0
        if cur:
            if mine:
                mine[-1].extend(cur)
            else:
                mine.append(cur)
        out += mine
    return out


def label(grades: list[int]) -> str:
    return f"lớp {grades[0]}" if len(grades) == 1 else f"lớp {grades[0]}–{grades[-1]}"


def bracket_groups(people: list[Profile], week: str) -> list[tuple[list[int], list[Profile]]]:
    counts: dict[int, int] = {}
    for p in people:
        counts[grade_of(p)] = counts.get(grade_of(p), 0) + 1
    out = []
    for grades in brackets(counts):
        for g in groups([p for p in people if grade_of(p) in grades], week):
            out.append((grades, g))
    return out


def groups(people: list[Profile], week: str) -> list[list[Profile]]:
    """Groups of GROUP_SIZE, shuffled again each week (the same for every call of that week)."""
    order = sorted(people, key=lambda p: hashlib.sha1(f"{week}:{p.id}".encode()).hexdigest())
    out = [order[i : i + GROUP_SIZE] for i in range(0, len(order), GROUP_SIZE)]
    if len(out) > 1 and len(out[-1]) < GROUP_SIZE // 2:
        out[-2].extend(out.pop())
    return out


def standings(group: list[Profile], points: dict[str, int]) -> list[tuple[int, Profile, int]]:
    """(rank, profile, points), best first; equal points share a rank."""
    rows = sorted(group, key=lambda p: (-points.get(p.id, 0), nick_of(p)["name"], p.id))
    out, rank = [], 0
    for i, p in enumerate(rows):
        if i == 0 or points.get(p.id, 0) != points.get(rows[i - 1].id, 0):
            rank = i + 1
        out.append((rank, p, points.get(p.id, 0)))
    return out


def next_tier(tier: int, rank: int, size: int, points: int, days: int = PROMOTE_DAYS) -> int:
    """A group with enough learners: the top third with points goes up (after PROMOTE_DAYS days of
    learning); only a week with no points at all goes down."""
    if points > 0 and rank <= max(1, size // 3) and days >= PROMOTE_DAYS:
        return min(tier + 1, len(TIERS) - 1)
    if points == 0:
        return max(tier - 1, 0)
    return tier


def self_result(tier: int, points: int, days: int, before: int) -> tuple[int, int]:
    """A small group (fewer than MIN_REAL learners): no prizes for places, the learner plays against
    their own last week. → (tier after, stars)."""
    if points == 0:
        return max(tier - 1, 0), 0
    beat = points > before
    up = beat and days >= PROMOTE_DAYS
    return (min(tier + 1, len(TIERS) - 1) if up else tier), PLAYED_STARS + (BEAT_STARS if beat else 0)


async def settle(db: AsyncSession, level: int, week: str) -> None:
    """Writes the results of a closed week for a school level, once."""
    if not closed(week):
        return
    done = await db.scalar(
        select(LeagueResult.id).where(LeagueResult.week == week, LeagueResult.grade.in_(list(LEVELS[level])))
    )
    if done is not None:
        return
    # Only learners who were in the league before the week closed (not those who joined since).
    close = bounds(week)[1]
    people = [p for p in await members(db, level) if joined(p) < close]
    if not people:
        return
    ids = [p.id for p in people]
    scores = await week_scores(db, ids, week)
    before = await week_points(db, ids, week_before(week))
    notices: list[tuple[Profile, str]] = []
    for _, group in bracket_groups(people, week):
        small = len(group) < MIN_REAL
        for rank, p, pts in standings(group, {i: v[0] for i, v in scores.items()}):
            tier, days = tier_of(p), scores[p.id][1]
            if small:
                after, stars = self_result(tier, pts, days, before.get(p.id, 0))
            else:
                after = next_tier(tier, rank, len(group), pts, days)
                stars = PRIZES.get(rank, 0) + PLAYED_STARS if pts > 0 else 0
            db.add(
                LeagueResult(
                    profile_id=p.id,
                    week=week,
                    grade=grade_of(p),
                    rank=rank,
                    size=len(group),
                    points=pts,
                    tier_before=tier,
                    tier_after=after,
                    stars=stars,
                    mode="self" if small else "rank",
                )
            )
            fun = dict(p.fun or {})
            fun["tier"] = after
            p.fun = fun
            if stars:
                await rw.award_bonus(db, p, "league", f"league:{week}", stars)
            if pts > 0:
                line = f"{pts} điểm" if small else f"hạng {rank}/{len(group)}"
                notices.append((p, line + (f", nhận {stars} ⭐" if stars else "")))
    try:
        await db.commit()
    except IntegrityError:  # settled at the same time by another request
        await db.rollback()
        return
    for p, line in notices:
        push.notify_family(
            p.family_id,
            "🏅 Giải đấu tuần đã có kết quả",
            f"{p.display_name}: {line}.",
            kind="league",
            profile_id=p.id,
        )


def result_out(r: LeagueResult) -> dict:
    return {
        "week": r.week,
        "rank": r.rank,
        "size": r.size,
        "points": r.points,
        "tier_before": tier_out(r.tier_before),
        "tier_after": tier_out(r.tier_after),
        "stars": r.stars,
        "mode": r.mode,
    }


async def typical_week(db: AsyncSession, level: int) -> int:
    """The usual points of a week with learning in this school level (recent results), for companions."""
    rows = (
        await db.scalars(
            select(LeagueResult.points)
            .where(LeagueResult.grade.in_(list(LEVELS[level])), LeagueResult.points > 0)
            .order_by(LeagueResult.id.desc())
            .limit(200)
        )
    ).all()
    return round(sum(rows) / len(rows)) if len(rows) >= 3 else DEFAULT_WEEK


def companions(n: int, key: str, week: str, typical: int, now: datetime | None = None) -> list[dict]:
    """Made-up companions for a small board, always marked as such: their points grow through the
    week around the usual pace (some slower, some faster), the same for everyone looking."""
    start, close = bounds(week)
    now = now or datetime.now(UTC)
    elapsed = max(0.0, min(1.0, (now - start) / (close - start)))
    day = int(elapsed * 7)
    out = []
    for i in range(n):
        emoji, name = BOTS[i % len(BOTS)]
        h = int(hashlib.sha1(f"{week}:{key}:{i}:{day}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        pts = typical * BOT_PACE[i % len(BOT_PACE)] * elapsed * (0.85 + 0.3 * h)
        out.append({"name": name, "emoji": emoji, "points": int(pts // 5 * 5)})
    return out


async def board_out(db: AsyncSession, profile: Profile) -> dict:
    grade = grade_of(profile)
    level = level_of(grade)
    week = week_now()
    start, close = bounds(week)
    out: dict = {
        "on": bool(profile.league_on),
        "fun": rw.fun_on(profile),
        "grade": grade,
        "week": week,
        "starts_at": start.isoformat(),
        "closes_at": close.isoformat(),
        "closed": closed(week),
        "rules": {
            "daily_cap": DAILY_CAP,
            "group_size": GROUP_SIZE,
            "prizes": PRIZES,
            "close_hour": CLOSE_HOUR,
            "min_real": MIN_REAL,
            "beat_stars": BEAT_STARS,
            "promote_days": PROMOTE_DAYS,
        },
        "tiers": [tier_out(i) for i in range(len(TIERS))],
    }
    if not profile.league_on:
        return out
    for w in (week_before(week), week):
        await settle(db, level, w)
    await db.refresh(profile)
    people = await members(db, level)
    if all(p.id != profile.id for p in people):
        people.append(profile)
    grades, group = next(bg for bg in bracket_groups(people, week) if any(p.id == profile.id for p in bg[1]))
    scores = await week_scores(db, [p.id for p in group], week)
    small = len(group) < MIN_REAL
    rows: list[dict] = [
        {
            **nick_of(p),
            "kind": "real",
            "tier": tier_out(tier_of(p))["emoji"],
            "points": scores[p.id][0],
            "me": p.id == profile.id,
        }
        for p in group
    ]
    last_week = 0
    if small:
        # A small board: last week's self to beat, and companions (marked as made up) so it isn't empty.
        last_week = (await week_points(db, [profile.id], week_before(week)))[profile.id]
        rows.append(
            {
                "name": "Bạn của tuần trước",
                "emoji": "🙂",
                "kind": "past",
                "tier": "",
                "points": last_week,
                "me": False,
            }
        )
        n = max(0, BOARD_MIN - len(rows))
        typical = await typical_week(db, level)
        rows += [
            {**c, "kind": "bot", "tier": "🤖", "me": False}
            for c in companions(n, label(grades), week, typical)
        ]
    kind_order = {"real": 0, "past": 1, "bot": 2}
    rows.sort(key=lambda r: (-r["points"], kind_order[r["kind"]], r["name"]))
    rank = 0
    for i, r in enumerate(rows):
        if i == 0 or r["points"] != rows[i - 1]["points"]:
            rank = i + 1
        r["rank"] = rank
    me = next(r for r in rows if r["me"])
    out.update(
        {
            "bracket": label(grades),
            "small": small,
            "real": len(group),
            "last_week_points": last_week if small else None,
        }
    )
    out["me"] = {
        **nick_of(profile),
        "tier": tier_out(tier_of(profile)),
        "rank": me["rank"],
        "points": me["points"],
        "days": scores[profile.id][1],
        "size": len(rows),
        "top_percent": math.ceil(100 * me["rank"] / len(rows)),
    }
    out["board"] = rows
    last = await db.scalar(
        select(LeagueResult)
        .where(LeagueResult.profile_id == profile.id)
        .order_by(LeagueResult.week.desc())
        .limit(1)
    )
    seen = (profile.fun or {}).get("league_seen")
    out["last"] = result_out(last) if last is not None and last.week != seen else None
    return out


@router.get("/league")
async def league(profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)) -> dict:
    return await board_out(db, profile)


class SeenIn(BaseModel):
    week: str = Field(max_length=10)


@router.post("/league/seen")
async def league_seen(
    body: SeenIn, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    """The learner saw last week's result (the app shows it once)."""
    fun = dict(profile.fun or {})
    fun["league_seen"] = body.week
    profile.fun = fun
    await db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- parent: turn it on or off


async def parent_league_out(db: AsyncSession, profile: Profile) -> dict:
    out = {"on": bool(profile.league_on), **nick_of(profile), "tier": tier_out(tier_of(profile))}
    if profile.league_on:
        week = week_now()
        out["points"] = (await week_points(db, [profile.id], week))[profile.id]
        last = await db.scalar(
            select(LeagueResult)
            .where(LeagueResult.profile_id == profile.id)
            .order_by(LeagueResult.week.desc())
            .limit(1)
        )
        out["last"] = result_out(last) if last else None
    return out


class LeagueIn(BaseModel):
    on: bool
    new_nick: bool = False  # draw another nickname


@router.get("/parent/profiles/{profile_id}/league")
async def child_league(
    profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    return await parent_league_out(db, profile)


@router.put("/parent/profiles/{profile_id}/league")
async def set_child_league(
    body: LeagueIn, profile: Profile = Depends(parent_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    """Only a parent turns the league on (children's data: Nghị định 13/2023 asks for a parent's consent).
    Turning it on gives the child a made-up nickname; nothing else about them is shown to others."""
    if body.new_nick or (body.on and not isinstance((profile.fun or {}).get("nick"), dict)):
        new_nick(profile)
    if body.on and not profile.league_on:
        fun = dict(profile.fun or {})
        fun["league_since"] = datetime.now(UTC).isoformat()
        profile.fun = fun
    profile.league_on = body.on
    await db.commit()
    return await parent_league_out(db, profile)
