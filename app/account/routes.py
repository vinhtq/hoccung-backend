"""Login (email link, or email and password since 18/12/2026 for the app), the family, and
learner profiles. The web keeps the session in a cookie; the app (header X-Hoccung-Client: app)
gets the token in the response and sends it as a bearer token."""

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.mailer import send_magic_link
from app.account.security import (
    as_utc,
    create_session,
    current_session,
    current_user,
    hash_password,
    hash_token,
    is_app,
    new_token,
    verify_password,
)
from app.config import get_settings
from app.db.models import AuthSession, Family, LoginToken, Profile, User
from app.db.session import get_db
from app.learning.books import DEFAULT_SERIES
from app.learning.rewards import fun_on
from app.learning.subjects import school_level, subjects_for

router = APIRouter(prefix="/v1", tags=["account"])

MAX_LINKS_PER_HOUR = 5
TRIAL_DAYS = 7


class MagicLinkIn(BaseModel):
    email: EmailStr
    # Asked from the app: the web page the link opens offers "open in the app" instead of logging
    # the browser in (a link works once).
    app: bool = False


class PasswordLoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class SetPasswordIn(BaseModel):
    password: str = Field(min_length=8, max_length=128)
    current_password: str | None = Field(default=None, max_length=128)


# Failed password logins per email. In memory: one API process (docker compose); a restart forgets.
MAX_FAILED_LOGINS = 10
FAILED_WINDOW = timedelta(minutes=15)
_failed: dict[str, list[datetime]] = {}


def _recent_failures(email: str) -> list[datetime]:
    since = datetime.now(UTC) - FAILED_WINDOW
    left = [t for t in _failed.get(email, []) if t > since]
    if left:
        _failed[email] = left
    else:
        _failed.pop(email, None)
    return left


class VerifyIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class ProfileIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=40)
    birth_year: int = Field(ge=1940, le=2025)
    grade: int | None = Field(default=None, ge=1, le=12)
    avatar: str = Field(default="owl", max_length=32)
    book_series: Literal["kntt", "ctst", "cd"] = DEFAULT_SERIES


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
        # Subjects for this learner's grade; the clients list only these (app/learning/subjects.py).
        "subjects": subjects_for(p.grade, p.birth_year),
        "school_level": school_level(p.grade, p.birth_year),
        "book_series": p.book_series or DEFAULT_SERIES,
        # Stars, confetti and stickers (app/learning/rewards.py): on for lớp 1–5 unless a parent changed it.
        "fun_effects": fun_on(p),
        "stars": p.stars or 0,
        # Giải đấu tuần: a parent turns it on (app/learning/league.py).
        "league_on": bool(p.league_on),
    }


async def me_out(db: AsyncSession, session: AuthSession) -> dict:
    user = session.user
    family = user.family
    profiles = (
        await db.scalars(
            select(Profile)
            .where(Profile.family_id == family.id, Profile.deleted_at.is_(None))
            .order_by(Profile.created_at)
        )
    ).all()
    return {
        "user": {
            "id": user.id,
            "email": user.email,
            "name": user.name,
            "role": user.role,
            "has_password": user.password_hash is not None,
        },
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
    link = f"{s.web_url}/xac-thuc?token={token}" + ("&app=1" if body.app else "")
    await send_magic_link(email, link)
    out: dict = {"sent": True, "expires_in_minutes": s.magic_link_minutes}
    if s.env == "dev":
        out["dev_link"] = link  # no email sender in development
    return out


async def _new_parent(db: AsyncSession, email: str, password_hash: str | None = None) -> User:
    """A first login makes the family (7-day trial) and its parent account."""
    family = Family(status="trial", trial_ends_at=datetime.now(UTC) + timedelta(days=TRIAL_DAYS))
    db.add(family)
    await db.flush()
    role = "admin" if email in {e.lower() for e in get_settings().admin_emails} else "parent"
    user = User(email=email, family_id=family.id, role=role, password_hash=password_hash)
    db.add(user)
    await db.flush()
    return user


async def _logged_in(db: AsyncSession, request: Request, response: Response, user: User) -> dict:
    session, token = await create_session(db, response, user)
    await db.commit()
    await db.refresh(session, ["user"])
    await db.refresh(session.user, ["family"])
    out = await me_out(db, session)
    if is_app(request):
        out["token"] = token
    return out


@router.post("/auth/verify")
async def verify(
    body: VerifyIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> dict:
    row = await db.get(LoginToken, hash_token(body.token))
    if row is None or row.used_at is not None:
        raise HTTPException(400, "link_used_or_invalid")
    if as_utc(row.expires_at) < datetime.now(UTC):
        raise HTTPException(400, "link_expired")
    row.used_at = datetime.now(UTC)

    user = await db.scalar(select(User).where(User.email == row.email))
    if user is None:
        user = await _new_parent(db, row.email)
    return await _logged_in(db, request, response, user)


@router.post("/auth/register", status_code=201)
async def register(
    body: RegisterIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> dict:
    email = body.email.lower()
    if await db.scalar(select(User.id).where(User.email == email)):
        # Already signed up (maybe by email link): log in, or use a link and set a password.
        raise HTTPException(409, "email_taken")
    user = await _new_parent(db, email, hash_password(body.password))
    return await _logged_in(db, request, response, user)


@router.post("/auth/login")
async def password_login(
    body: PasswordLoginIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> dict:
    email = body.email.lower()
    if len(_recent_failures(email)) >= MAX_FAILED_LOGINS:
        raise HTTPException(429, "too_many_attempts")
    user = await db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(body.password, user.password_hash):
        _failed.setdefault(email, []).append(datetime.now(UTC))
        # One answer for unknown email, no password set, and wrong password.
        raise HTTPException(400, "wrong_email_or_password")
    _failed.pop(email, None)
    return await _logged_in(db, request, response, user)


@router.post("/auth/password")
async def set_password(
    body: SetPasswordIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    """Set a password (account made by email link) or change it (needs the current one)."""
    if user.password_hash and not verify_password(body.current_password or "", user.password_hash):
        raise HTTPException(400, "wrong_current_password")
    user.password_hash = hash_password(body.password)
    await db.commit()
    return {"ok": True}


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
        select(func.count())
        .select_from(Profile)
        .where(Profile.family_id == user.family_id, Profile.deleted_at.is_(None))
    )
    if (count or 0) >= 6:
        raise HTTPException(400, "too_many_profiles")
    profile = Profile(family_id=user.family_id, **body.model_dump())
    db.add(profile)
    await db.commit()
    return profile_out(profile)


class ProfilePatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=40)
    birth_year: int | None = Field(default=None, ge=1940, le=2025)
    grade: int | None = Field(default=None, ge=1, le=12)
    avatar: str | None = Field(default=None, max_length=32)
    book_series: Literal["kntt", "ctst", "cd"] | None = None
    fun_effects: bool | None = None


async def _family_profile(db: AsyncSession, session: AuthSession, profile_id: str) -> Profile:
    """A learner of this family, changed from the parent area (no learner active on the device)."""
    if session.profile_id:
        raise HTTPException(403, "parent_area_only")
    profile = await db.get(Profile, profile_id)
    if profile is None or profile.deleted_at or profile.family_id != session.user.family_id:
        raise HTTPException(404, "profile_not_found")
    return profile


@router.patch("/profiles/{profile_id}")
async def update_profile(
    profile_id: str,
    body: ProfilePatch,
    session: AuthSession = Depends(current_session),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Change a learner's name, birth year, grade, avatar, textbook series or fun effects. Only the
    fields sent change; `grade: null` sent on purpose clears it (the grade is then estimated from the
    birth year)."""
    profile = await _family_profile(db, session, profile_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        if value is None and field != "grade":
            continue
        setattr(profile, field, value)
    await db.commit()
    return profile_out(profile)


@router.delete("/profiles/{profile_id}")
async def delete_profile(
    profile_id: str, session: AuthSession = Depends(current_session), db: AsyncSession = Depends(get_db)
) -> dict:
    """Delete a learner (the apps ask the parent to confirm). A soft delete: the profile disappears
    from the family and cannot be used, while its learning data stays in the database."""
    profile = await _family_profile(db, session, profile_id)
    profile.deleted_at = datetime.now(UTC)
    await db.execute(update(AuthSession).where(AuthSession.profile_id == profile.id).values(profile_id=None))
    await db.commit()
    return {"ok": True}


@router.post("/profiles/{profile_id}/activate")
async def activate_profile(
    profile_id: str, session: AuthSession = Depends(current_session), db: AsyncSession = Depends(get_db)
) -> dict:
    profile = await db.get(Profile, profile_id)
    if profile is None or profile.deleted_at or profile.family_id != session.user.family_id:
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
