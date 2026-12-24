"""Stars and stickers for correct answers, so learning feels fun for primary learners.

One correct answer gives one star (once per question, see StarEvent.ref); every STARS_PER_STICKER stars
give the next sticker of the album. Stars are counted for every learner; whether the app shows the
effects (confetti, sound, the star counter) is `fun_on`: on for lớp 1–5 by default, off from lớp 6, and a
parent can change it per learner.

Against guessing: a practice question gives a star only on the first or second try, and a day gives at
most DAILY_CAP stars.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.security import as_utc
from app.chat.budget import budget_day
from app.db.models import Profile, StarEvent
from app.learning.subjects import school_level

STARS_PER_STICKER = 10
DAILY_CAP = 40
MAX_TRIES_FOR_STAR = 2

# id, emoji, name. Emoji need no image files and look the same on iPad and the web. New stickers go at
# the end: a learner's album is stored by id.
STICKERS: list[tuple[str, str, str]] = [
    ("cun", "🐶", "Cún con"),
    ("meo", "🐱", "Mèo con"),
    ("tho", "🐰", "Thỏ trắng"),
    ("gau_truc", "🐼", "Gấu trúc"),
    ("su_tu", "🦁", "Sư tử"),
    ("cao", "🦊", "Cáo nhỏ"),
    ("ech", "🐸", "Ếch xanh"),
    ("khi", "🐵", "Khỉ con"),
    ("ho", "🐯", "Hổ con"),
    ("cu", "🦉", "Cú mèo"),
    ("rua", "🐢", "Rùa con"),
    ("ca_heo", "🐬", "Cá heo"),
    ("chim_canh_cut", "🐧", "Chim cánh cụt"),
    ("voi", "🐘", "Voi con"),
    ("huou", "🦒", "Hươu cao cổ"),
    ("buom", "🦋", "Bươm bướm"),
    ("ong", "🐝", "Ong chăm chỉ"),
    ("bach_tuoc", "🐙", "Bạch tuộc"),
    ("gau_koala", "🐨", "Gấu koala"),
    ("ky_lan", "🦄", "Kỳ lân"),
    ("khung_long", "🦕", "Khủng long"),
    ("ca_vang", "🐠", "Cá vàng"),
    ("cau_vong", "🌈", "Cầu vồng"),
    ("ten_lua", "🚀", "Tên lửa"),
    ("bong_bay", "🎈", "Bóng bay"),
    ("tau_hoa", "🚂", "Tàu hoả"),
    ("dua_hau", "🍉", "Dưa hấu"),
    ("kem", "🍦", "Kem ốc quế"),
    ("bong_da", "⚽", "Quả bóng"),
    ("lau_dai", "🏰", "Lâu đài"),
]
_BY_ID = {s[0]: s for s in STICKERS}


def fun_on(profile: Profile) -> bool:
    if profile.fun_effects is not None:
        return profile.fun_effects
    return school_level(profile.grade, profile.birth_year) == "primary"


def sticker_out(sticker_id: str) -> dict:
    sid, emoji, name = _BY_ID[sticker_id]
    return {"id": sid, "emoji": emoji, "name": name}


def next_sticker_in(stars: int) -> int:
    return STARS_PER_STICKER - stars % STARS_PER_STICKER


def album_out(profile: Profile) -> dict:
    owned = profile.stickers or {}
    return {
        "fun": fun_on(profile),
        "stars": profile.stars or 0,
        "next_sticker_in": next_sticker_in(profile.stars or 0),
        "stars_per_sticker": STARS_PER_STICKER,
        "stickers": [{**sticker_out(sid), "count": int(owned.get(sid, 0))} for sid, _, _ in STICKERS],
    }


async def _stars_today(db: AsyncSession, profile_id: str) -> int:
    since = datetime.now(UTC) - timedelta(hours=30)
    rows = await db.scalars(
        select(StarEvent.created_at).where(StarEvent.profile_id == profile_id, StarEvent.created_at >= since)
    )
    today = budget_day()
    return sum(1 for at in rows if budget_day(as_utc(at)) == today)


async def award_star(db: AsyncSession, profile: Profile, source: str, ref: str) -> dict | None:
    """Adds one star (not committed: the caller commits). Returns the reward to send to the app, or
    None when this question already gave a star or today's cap is reached."""
    seen = await db.scalar(
        select(StarEvent.id).where(StarEvent.profile_id == profile.id, StarEvent.ref == ref)
    )
    if seen is not None or await _stars_today(db, profile.id) >= DAILY_CAP:
        return None
    db.add(StarEvent(profile_id=profile.id, source=source, ref=ref))
    return give_stars(profile, 1)


def give_stars(profile: Profile, n: int) -> dict:
    """Adds n stars to the profile and the stickers they complete; the reward to send to the app."""
    sticker = None
    owned = dict(profile.stickers or {})
    for _ in range(n):
        profile.stars = (profile.stars or 0) + 1
        if profile.stars % STARS_PER_STICKER == 0:
            sid = STICKERS[(profile.stars // STARS_PER_STICKER - 1) % len(STICKERS)][0]
            owned[sid] = int(owned.get(sid, 0)) + 1
            sticker = sticker_out(sid)
    profile.stickers = owned  # a new dict, so the JSON column is saved
    return {
        "added": n,
        "stars": profile.stars,
        "next_sticker_in": next_sticker_in(profile.stars),
        "sticker": sticker,
        "fun": fun_on(profile),
    }


async def award_bonus(db: AsyncSession, profile: Profile, source: str, ref: str, n: int) -> dict | None:
    """A bonus (a chest, a boss, a challenge): n stars once per ref, not counted in the daily cap's
    guessing rule (the ref makes it one-off). Not committed."""
    seen = await db.scalar(
        select(StarEvent.id).where(StarEvent.profile_id == profile.id, StarEvent.ref == ref)
    )
    if seen is not None:
        return None
    db.add(StarEvent(profile_id=profile.id, source=source, ref=ref))
    return give_stars(profile, n)
