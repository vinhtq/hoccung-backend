import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.db.models import AuthSession, Profile, User
from app.db.session import get_db


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# Passwords: scrypt from the standard library, stored as "scrypt$n$r$p$salt$hash" (hex).
_SCRYPT = (2**14, 8, 1)


def hash_password(password: str) -> str:
    n, r, p = _SCRYPT
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${key.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        algo, n, r, p, salt, key = stored.split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=len(key) // 2
        )
    except ValueError:
        return False
    return secrets.compare_digest(got.hex(), key)


def is_app(request: Request) -> bool:
    """The iPad/Android app sends this header; it gets the session token in the body (no cookies)."""
    return request.headers.get("x-hoccung-client") == "app"


def as_utc(dt: datetime) -> datetime:
    # SQLite returns naive datetimes; everything we store is UTC.
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def create_session(db: AsyncSession, response: Response, user: User) -> tuple[AuthSession, str]:
    """Start a login session. The web gets an httpOnly cookie; the app uses the returned token
    as `Authorization: Bearer <token>`."""
    s = get_settings()
    token = new_token()
    session = AuthSession(
        token_hash=hash_token(token),
        user_id=user.id,
        expires_at=datetime.now(UTC) + timedelta(days=s.session_days),
    )
    db.add(session)
    response.set_cookie(
        s.session_cookie,
        token,
        max_age=s.session_days * 86400,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        path="/",
    )
    return session, token


async def current_session(request: Request, db: AsyncSession = Depends(get_db)) -> AuthSession:
    token = request.cookies.get(get_settings().session_cookie)
    auth = request.headers.get("authorization", "")
    if not token and auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    if not token:
        raise HTTPException(401, "not_logged_in")
    session = await db.scalar(
        select(AuthSession)
        .where(AuthSession.token_hash == hash_token(token))
        .options(selectinload(AuthSession.user).selectinload(User.family))
    )
    if session is None or as_utc(session.expires_at) < datetime.now(UTC):
        raise HTTPException(401, "session_expired")
    return session


async def current_user(session: AuthSession = Depends(current_session)) -> User:
    return session.user


async def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "admin_only")
    return user


async def current_profile(
    session: AuthSession = Depends(current_session), db: AsyncSession = Depends(get_db)
) -> Profile:
    """The learner using this device. Set by POST /v1/profiles/{id}/activate."""
    if not session.profile_id:
        raise HTTPException(409, "no_active_profile")
    profile = await db.get(Profile, session.profile_id)
    if profile is None or profile.deleted_at or profile.family_id != session.user.family_id:
        raise HTTPException(403, "profile_not_in_family")
    return profile
