"""Daily AI budget per learner (plan §12.5 rule 4, decided 17/12/2026).

Paid plans: 100 full turns → 200 saver turns → practice only. Trial: 20 turns a day, then
practice only. The budget day starts at 06:00 Vietnam time. Top-up packs come later.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import DailyUsage, Family, Profile


def budget_day(at: datetime | None = None) -> str:
    s = get_settings()
    local = (at or datetime.now(UTC)).astimezone(ZoneInfo(s.timezone))
    return (local - timedelta(hours=s.budget_reset_hour)).date().isoformat()


def next_reset(at: datetime | None = None) -> datetime:
    s = get_settings()
    tz = ZoneInfo(s.timezone)
    local = (at or datetime.now(UTC)).astimezone(tz)
    reset = local.replace(hour=s.budget_reset_hour, minute=0, second=0, microsecond=0)
    if local >= reset:
        reset += timedelta(days=1)
    return reset


@dataclass
class Budget:
    full_used: int
    full_limit: int
    saver_used: int
    saver_limit: int
    resets_at: datetime

    @property
    def tier(self) -> str | None:
        """The tier the next turn would use, or None when only practice is left."""
        if self.full_used < self.full_limit:
            return "full"
        if self.saver_used < self.saver_limit:
            return "saver"
        return None

    def as_dict(self) -> dict:
        return {
            "full_used": self.full_used,
            "full_limit": self.full_limit,
            "saver_used": self.saver_used,
            "saver_limit": self.saver_limit,
            "tier": self.tier,
            "resets_at": self.resets_at.isoformat(),
        }


async def _row(db: AsyncSession, profile_id: str, day: str) -> DailyUsage | None:
    return await db.scalar(
        select(DailyUsage).where(DailyUsage.profile_id == profile_id, DailyUsage.day == day)
    )


UNLIMITED = 100_000  # "no limit" for test families (Family.unlimited)


async def get_budget(db: AsyncSession, profile_id: str, family_status: str) -> Budget:
    s = get_settings()
    row = await _row(db, profile_id, budget_day())
    unlimited = await db.scalar(
        select(Family.unlimited).join(Profile, Profile.family_id == Family.id).where(Profile.id == profile_id)
    )
    if unlimited:
        return Budget(
            full_used=row.full_turns if row else 0,
            full_limit=UNLIMITED,
            saver_used=row.saver_turns if row else 0,
            saver_limit=0,
            resets_at=next_reset(),
        )
    trial = family_status == "trial"
    return Budget(
        full_used=row.full_turns if row else 0,
        full_limit=s.trial_daily_turns if trial else s.daily_full_turns,
        saver_used=row.saver_turns if row else 0,
        saver_limit=0 if trial else s.daily_saver_turns,
        resets_at=next_reset(),
    )


async def record_turn(
    db: AsyncSession, profile_id: str, tier: str, cost_usd: float, count: bool = True
) -> None:
    """Adds the cost; `count` False (the tutor's session opener) uses no turn of the learner's."""
    day = budget_day()
    row = await _row(db, profile_id, day)
    if row is None:
        row = DailyUsage(profile_id=profile_id, day=day, full_turns=0, saver_turns=0, cost_usd=0.0)
        db.add(row)
    if count and tier == "full":
        row.full_turns += 1
    elif count:
        row.saver_turns += 1
    row.cost_usd += cost_usd
