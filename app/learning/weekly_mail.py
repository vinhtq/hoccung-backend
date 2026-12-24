"""The Sunday email to parents (decided 24/12/2026): each child's week in a few lines (days, questions,
what went well, what to practise, mistakes fixed, the exam countdown) and a link to the full report.
Sent Sunday evening by cron (deploy/weekly-mail.sh): `python -m app.learning.weekly_mail`.

On for every parent; one click in the email (or the parent page) turns it off. Once per week per
parent (users.weekly_sent). Children's real names stay in the family's own email only.
"""

import argparse
import asyncio
import html
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account import mailer
from app.account.security import current_session
from app.chat.budget import budget_day
from app.config import get_settings
from app.db.models import Attempt, AuthSession, Family, Mistake, Profile, User
from app.db.session import get_db, sessionmaker
from app.learning import mastery as mm
from app.learning import rewards as rw
from app.learning.skills import find_skill

router = APIRouter(prefix="/v1", tags=["weekly-mail"])

MAX_TIME_PER_ATTEMPT_MS = 5 * 60_000


def week_key(now: datetime | None = None) -> str:
    from app.learning.fun import week_of

    return week_of(budget_day(now))


async def child_week(db: AsyncSession, profile: Profile, now: datetime | None = None) -> dict:
    """The numbers of the last 7 days, for the email."""
    from app.learning.fun import active_days, exam_for, streak
    from app.learning.routes import mastery_rows

    now = now or datetime.now(UTC)
    since = now - timedelta(days=7)
    attempts = (
        await db.scalars(select(Attempt).where(Attempt.profile_id == profile.id, Attempt.created_at >= since))
    ).all()
    first = [a for a in attempts if a.first_try]
    days = await active_days(db, profile, days=8)
    week_days = [d for d in days if d >= budget_day(since)]
    rows = await mastery_rows(db, profile.id)
    by_skill: dict[str, list[Attempt]] = {}
    for a in first:
        by_skill.setdefault(a.skill, []).append(a)

    def name(code: str) -> str:
        s = find_skill(code)
        return s.name if s else code

    good = sorted(
        (c for c, tries in by_skill.items() if len(tries) >= 3 and mm.level(rows.get(c)) == "strong"),
        key=lambda c: -len(by_skill[c]),
    )[:2]
    weak = sorted(
        (c for c in by_skill if mm.level(rows.get(c)) == "weak"),
        key=lambda c: rows[c].p_known if c in rows else 1,
    )[:2]
    fixed_n = await db.scalar(
        select(func.count()).where(Mistake.profile_id == profile.id, Mistake.fixed_at >= since)
    )
    open_n = await db.scalar(
        select(func.count()).where(Mistake.profile_id == profile.id, Mistake.fixed_at.is_(None))
    )
    return {
        "id": profile.id,
        "name": profile.display_name,
        "days": len(week_days),
        "questions": len(first),
        "accuracy": round(100 * sum(a.correct for a in first) / len(first)) if first else None,
        "minutes": round(sum(min(a.time_ms or 0, MAX_TIME_PER_ATTEMPT_MS) for a in attempts) / 60_000),
        "chat": sum(d["chat"] for k, d in days.items() if k in week_days),
        "streak": streak(days, budget_day(now)),
        "stars": profile.stars or 0,
        "good": [name(c) for c in good],
        "weak": [name(c) for c in weak],
        "fixed": fixed_n,
        "open_mistakes": open_n,
        "goal": rw.goal_out(profile),
        "exam": exam_for(profile, now),
    }


def child_lines(c: dict) -> list[str]:
    """Plain sentences, shared by the text and the HTML version."""
    if not c["questions"] and not c["chat"]:
        return [
            "Tuần này con chưa luyện tập.",
            "Một lời nhắc nhẹ của bố mẹ (hoặc bật nhắc nhở trên iPad trong hồ sơ của con) "
            "sẽ giúp con quay lại.",
        ]
    lines = [f"Luyện {c['days']}/7 ngày · {c['questions']} câu hỏi · khoảng {c['minutes']} phút."]
    if c["accuracy"] is not None:
        lines.append(f"Đúng ngay lần đầu: {c['accuracy']}%.")
    if c["streak"] >= 2:
        lines.append(f"Chuỗi {c['streak']} ngày liên tiếp 🔥")
    if c["good"]:
        lines.append("Đã vững: " + ", ".join(c["good"]) + ".")
    if c["fixed"]:
        lines.append(f"Đã sửa được {c['fixed']} lỗi sai cũ trong sổ tay lỗi sai.")
    if c["weak"]:
        lines.append("Nên luyện thêm: " + ", ".join(c["weak"]) + ".")
    elif c["open_mistakes"]:
        lines.append(f"Còn {c['open_mistakes']} chủ đề trong sổ tay lỗi sai chờ con làm lại.")
    g = c["goal"]
    if g and not g["done_at"]:
        lines.append(f"Mục tiêu “{g['title']}”: {g['have']}/{g['target']} ⭐.")
    elif g:
        lines.append(f"Con đã đạt mục tiêu “{g['title']}” 🎉 Bố mẹ nhớ trao thưởng nhé!")
    if c["exam"] and c["exam"]["days"] <= 200:
        lines.append(f"{c['exam']['name']}: còn khoảng {c['exam']['days']} ngày.")
    return lines


def unsubscribe_url(user: User) -> str:
    return f"{get_settings().api_url}/v1/mail/weekly-off?t={user.mail_token}"


def render(user: User, children: list[dict]) -> tuple[str, str, str]:
    s = get_settings()
    names = ", ".join(c["name"] for c in children)
    subject = f"Tuần luyện học của {names}"
    text = ["Chào bố mẹ,", "", "Đây là tóm tắt tuần này trên Học cùng:", ""]
    parts = []
    for c in children:
        link = f"{s.web_url}/phu-huynh/bao-cao/{c['id']}"
        lines = child_lines(c)
        text += [f"■ {c['name']}", *[f"  - {line}" for line in lines], f"  Xem báo cáo đầy đủ: {link}", ""]
        items = "".join(f"<li>{html.escape(line)}</li>" for line in lines)
        parts.append(
            f'<h2 style="font-size:18px;margin:24px 0 8px">{html.escape(c["name"])}</h2>'
            f'<ul style="padding-left:20px;line-height:1.6">{items}</ul>'
            f'<p><a href="{html.escape(link)}" style="color:#7c3aed;font-weight:bold">'
            "Xem báo cáo đầy đủ →</a></p>"
        )
    off = unsubscribe_url(user)
    text += ["Chúc cả nhà một tuần mới vui vẻ!", "Học cùng", "", f"Tắt email hằng tuần: {off}"]
    body = (
        '<div style="font-family:system-ui,sans-serif;max-width:560px;margin:auto;color:#1f2937">'
        "<p>Chào bố mẹ,</p><p>Đây là tóm tắt tuần này trên <b>Học cùng</b>:</p>"
        + "".join(parts)
        + '<p style="margin-top:24px">Chúc cả nhà một tuần mới vui vẻ!<br>Học cùng</p>'
        f'<p style="font-size:12px;color:#6b7280">Không muốn nhận email này? '
        f'<a href="{html.escape(off)}" style="color:#6b7280">Tắt email hằng tuần</a>.</p></div>'
    )
    return subject, "\n".join(text), body


async def send_week(db: AsyncSession, user: User, now: datetime | None = None, force: bool = False) -> bool:
    """One parent's email. False when skipped (off, already sent this week, no children)."""
    from app.learning.routes import plan_active

    week = week_key(now)
    if not user.weekly_email or (user.weekly_sent == week and not force):
        return False
    family = await db.get(Family, user.family_id)
    if family is None or not plan_active(family):
        return False
    kids = (
        await db.scalars(
            select(Profile)
            .where(Profile.family_id == user.family_id, Profile.deleted_at.is_(None))
            .order_by(Profile.created_at)
        )
    ).all()
    if not kids:
        return False
    if not user.mail_token:
        user.mail_token = secrets.token_urlsafe(18)
    children = [await child_week(db, p, now) for p in kids]
    subject, text, body = render(user, children)
    ok = await mailer.send(
        user.email, subject, text, body, headers={"List-Unsubscribe": f"<{unsubscribe_url(user)}>"}
    )
    if ok:
        user.weekly_sent = week
    await db.commit()
    return ok


async def send_all(dry_run: bool = False, only: str | None = None) -> int:
    n = 0
    async with sessionmaker()() as db:
        q = select(User).where(User.role == "parent", User.weekly_email.is_(True))
        if only:
            q = q.where(User.email == only)
        for user in (await db.scalars(q)).all():
            if dry_run:
                kids = (
                    await db.scalars(
                        select(Profile).where(
                            Profile.family_id == user.family_id, Profile.deleted_at.is_(None)
                        )
                    )
                ).all()
                for p in kids:
                    print(user.id, p.id, child_lines(await child_week(db, p)))
                continue
            n += await send_week(db, user, force=bool(only))
    return n


# ---------------------------------------------------------------- turning it off / on


@router.get("/mail/weekly-off", response_class=HTMLResponse)
async def weekly_off(t: str = Query(min_length=10, max_length=64), db: AsyncSession = Depends(get_db)) -> str:
    """The one-click link in the email (no login needed: the token is the parent's own)."""
    user = await db.scalar(select(User).where(User.mail_token == t))
    if user is None:
        raise HTTPException(404, "link_not_found")
    user.weekly_email = False
    await db.commit()
    return (
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        '<div style="font-family:system-ui,sans-serif;max-width:480px;margin:15vh auto;text-align:center">'
        "<h1>Đã tắt email hằng tuần</h1><p>Bố mẹ vẫn xem báo cáo của con trong trang phụ huynh, và có thể"
        " bật lại email ở đó bất cứ lúc nào.</p></div>"
    )


class WeeklyIn(BaseModel):
    on: bool


@router.get("/me/weekly-email")
async def get_weekly(session: AuthSession = Depends(current_session)) -> dict:
    return {"on": bool(session.user.weekly_email), "email": session.user.email}


@router.put("/me/weekly-email")
async def put_weekly(
    body: WeeklyIn, session: AuthSession = Depends(current_session), db: AsyncSession = Depends(get_db)
) -> dict:
    if session.profile_id:
        raise HTTPException(403, "parent_area_only")
    user = await db.get(User, session.user_id)
    user.weekly_email = body.on
    await db.commit()
    return {"on": user.weekly_email, "email": user.email}


def main() -> None:
    ap = argparse.ArgumentParser(description="Send the Sunday email to parents.")
    ap.add_argument("--dry-run", action="store_true", help="print the lines, send nothing")
    ap.add_argument("--to", help="only this parent's email (sent again even if sent this week)")
    args = ap.parse_args()
    n = asyncio.run(send_all(args.dry_run, args.to))
    print(f"{datetime.now(UTC).isoformat()} sent {n}")


if __name__ == "__main__":
    main()
