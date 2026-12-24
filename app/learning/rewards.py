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

from app.account import push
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

# Cửa hàng sao: things for the mascot, bought with stars (the stars stay counted for stickers, the league
# and parents' goals; only the balance goes down). id, slot, emoji, name, price. Emoji again: no image
# files, the same on iPad and the web. New items go at the end (stored by id).
SHOP: list[tuple[str, str, str, str, int]] = [
    ("no_hong", "hat", "🎀", "Nơ hồng", 15),
    ("mu_luoi_trai", "hat", "🧢", "Mũ lưỡi trai", 20),
    ("vuong_mien", "hat", "👑", "Vương miện", 60),
    ("mu_tot_nghiep", "hat", "🎓", "Mũ tốt nghiệp", 40),
    ("mu_phu_thuy", "hat", "🧙", "Mũ phù thuỷ", 50),
    ("hoa_cai_dau", "hat", "🌸", "Hoa cài đầu", 15),
    ("kinh_ram", "glasses", "🕶️", "Kính râm", 25),
    ("kinh_tron", "glasses", "👓", "Kính tròn", 20),
    ("cun_con", "pet", "🐶", "Bạn cún", 35),
    ("meo_con", "pet", "🐱", "Bạn mèo", 35),
    ("ga_con", "pet", "🐥", "Bạn gà con", 25),
    ("khung_long", "pet", "🦖", "Bạn khủng long", 70),
    ("rong_con", "pet", "🐉", "Bạn rồng", 100),
    ("bong_bay", "thing", "🎈", "Bóng bay", 10),
    ("dieu", "thing", "🪁", "Diều", 20),
    ("ten_lua", "thing", "🚀", "Tên lửa", 45),
    ("nen_troi", "bg", "☁️", "Nền bầu trời", 30),
    ("nen_bien", "bg", "🌊", "Nền biển xanh", 30),
    ("nen_rung", "bg", "🌳", "Nền rừng cây", 30),
    ("nen_vu_tru", "bg", "🌌", "Nền vũ trụ", 80),
]
SLOTS = ("hat", "glasses", "pet", "thing", "bg")
_SHOP = {i[0]: i for i in SHOP}
GOAL_MIN, GOAL_MAX = 10, 1000


def shop_item(item_id: str) -> dict:
    iid, slot, emoji, name, price = _SHOP[item_id]
    return {"id": iid, "slot": slot, "emoji": emoji, "name": name, "price": price}


def balance(profile: Profile) -> int:
    return (profile.stars or 0) - int((profile.fun or {}).get("spent", 0))


def wear_out(profile: Profile) -> dict:
    """slot → the item the mascot wears (only items still in the shop)."""
    wear = (profile.fun or {}).get("wear", {})
    return {slot: shop_item(wear[slot]) for slot in SLOTS if wear.get(slot) in _SHOP}


def goal_out(profile: Profile) -> dict | None:
    """The parent's goal ("Đủ 150 ⭐ → đi công viên"): stars earned since it was set, out of target."""
    g = (profile.fun or {}).get("goal")
    if not g:
        return None
    have = min(g["target"], (profile.stars or 0) - g["start"])
    return {
        "id": g["id"],
        "title": g["title"],
        "target": g["target"],
        "have": max(0, have),
        "created_at": g["created"],
        "done_at": g.get("done_at"),
    }


def goal_check(profile: Profile) -> dict | None:
    """Marks the goal reached when the stars are there; the goal to celebrate, once."""
    fun = dict(profile.fun or {})
    g = fun.get("goal")
    if not g or g.get("done_at") or (profile.stars or 0) - g["start"] < g["target"]:
        return None
    fun["goal"] = {**g, "done_at": datetime.now(UTC).isoformat()}
    profile.fun = fun
    push.notify_family(
        profile.family_id,
        f"🎁 {profile.display_name} đã đạt mục tiêu!",
        f"Đủ {g['target']} sao cho “{g['title']}”. Phụ huynh trao thưởng cho con nhé.",
        kind="goal",
        profile_id=profile.id,
    )
    return goal_out(profile)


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
        "balance": balance(profile),
        "wear": wear_out(profile),
        "goal": goal_out(profile),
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
        "balance": balance(profile),
        "next_sticker_in": next_sticker_in(profile.stars),
        "sticker": sticker,
        "goal_done": goal_check(profile),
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
