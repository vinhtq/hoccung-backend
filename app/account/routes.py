"""Login by email link (no passwords, decision 12), the family, and learner profiles."""

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.mailer import send_magic_link
from app.account.security import (
    as_utc,
    create_session,
    current_session,
    current_user,
    hash_token,
    new_token,
)
from app.config import get_settings
from app.db.models import AuthSession, Family, LoginToken, Profile, User
from app.db.session import get_db

router = APIRouter(prefix="/v1", tags=["account"])

MAX_LINKS_PER_HOUR = 5
TRIAL_DAYS = 7


class MagicLinkIn(BaseModel):
    email: EmailStr


class VerifyIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class ProfileIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=40)
    birth_year: int = Field(ge=1940, le=2025)
    grade: int | None = Field(default=None, ge=1, le=12)
    avatar: str = Field(default="owl", max_length=32)


def profile_out(p: Profile) -> dict:
    age = datetime.now(UTC).year - p.birth_year
    return {
        "id": p.id,
        "display_name": p.display_name,
        "birth_year": p.birth_year,
        "age": age,
        "grade": p.grade,
        "avatar": p.avatar,
        "kids_mode": age <= 10,
    }


async def me_out(db: AsyncSession, session: AuthSession) -> dict:
    user = session.user
    family = user.family
    profiles = (
        await db.scalars(select(Profile).where(Profile.family_id == family.id).order_by(Profile.created_at))
    ).all()
    return {
        "user": {"id": user.id, "email": user.email, "name": user.name, "role": user.role},
        "family": {
            "id": family.id,
            "status": family.status,
            "plan": family.plan,
            "trial_ends_at": family.trial_ends_at.isoformat() if family.trial_ends_at else None,
        },
        "profiles": [profile_out(p) for p in profiles],
        "active_profile_id": session.profile_id,
    }


@router.post("/auth/magic-link")
async def request_magic_link(body: MagicLinkIn, db: AsyncSession = Depends(get_db)) -> dict:
    s = get_settings()
    email = body.email.lower()
    since = datetime.now(UTC) - timedelta(hours=1)
    recent = await db.scalar(
        select(func.count())
        .select_from(LoginToken)
        .where(LoginToken.email == email, LoginToken.created_at > since)
    )
    if (recent or 0) >= MAX_LINKS_PER_HOUR:
        raise HTTPException(429, "too_many_links")
    token = new_token()
    db.add(
        LoginToken(
            token_hash=hash_token(token),
            email=email,
            expires_at=datetime.now(UTC) + timedelta(minutes=s.magic_link_minutes),
        )
    )
    await db.commit()
    link = f"{s.web_url}/xac-thuc?token={token}"
    await send_magic_link(email, link)
    out: dict = {"sent": True, "expires_in_minutes": s.magic_link_minutes}
    if s.env == "dev":
        out["dev_link"] = link  # no email sender in development
    return out


@router.post("/auth/verify")
async def verify(body: VerifyIn, response: Response, db: AsyncSession = Depends(get_db)) -> dict:
    s = get_settings()
    row = await db.get(LoginToken, hash_token(body.token))
    if row is None or row.used_at is not None:
        raise HTTPException(400, "link_used_or_invalid")
    if as_utc(row.expires_at) < datetime.now(UTC):
        raise HTTPException(400, "link_expired")
    row.used_at = datetime.now(UTC)

    user = await db.scalar(select(User).where(User.email == row.email))
    if user is None:
        family = Family(status="trial", trial_ends_at=datetime.now(UTC) + timedelta(days=TRIAL_DAYS))
        db.add(family)
        await db.flush()
        role = "admin" if row.email in {e.lower() for e in s.admin_emails} else "parent"
        user = User(email=row.email, family_id=family.id, role=role)
        db.add(user)
        await db.flush()
    session = await create_session(db, response, user)
    await db.commit()
    await db.refresh(session, ["user"])
    await db.refresh(session.user, ["family"])
    return await me_out(db, session)


@router.post("/auth/logout")
async def logout(
    response: Response, session: AuthSession = Depends(current_session), db: AsyncSession = Depends(get_db)
) -> dict:
    await db.delete(session)
    await db.commit()
    response.delete_cookie(get_settings().session_cookie, path="/")
    return {"ok": True}


@router.get("/me")
async def me(session: AuthSession = Depends(current_session), db: AsyncSession = Depends(get_db)) -> dict:
    return await me_out(db, session)


@router.post("/profiles", status_code=201)
async def create_profile(
    body: ProfileIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    count = await db.scalar(
        select(func.count()).select_from(Profile).where(Profile.family_id == user.family_id)
    )
    if (count or 0) >= 6:
        raise HTTPException(400, "too_many_profiles")
    profile = Profile(family_id=user.family_id, **body.model_dump())
    db.add(profile)
    await db.commit()
    return profile_out(profile)


@router.post("/profiles/{profile_id}/activate")
async def activate_profile(
    profile_id: str, session: AuthSession = Depends(current_session), db: AsyncSession = Depends(get_db)
) -> dict:
    profile = await db.get(Profile, profile_id)
    if profile is None or profile.family_id != session.user.family_id:
        raise HTTPException(404, "profile_not_found")
    session.profile_id = profile.id
    await db.commit()
    return profile_out(profile)


@router.post("/profiles/deactivate")
async def deactivate_profile(
    request: Request, session: AuthSession = Depends(current_session), db: AsyncSession = Depends(get_db)
) -> dict:
    # TODO(parent PIN): leaving learner mode will need the 6-digit parent PIN (screen A3).
    session.profile_id = None
    await db.commit()
    return {"ok": True}
