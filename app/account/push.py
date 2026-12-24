"""Push notifications through Firebase Cloud Messaging (HTTP v1), to the family's phones and tablets.

The app sends its FCM token after signing in (POST /v1/push/devices); Firebase forwards to APNs for
iPad/iPhone with the APNs key uploaded in the Firebase console. The server signs in to Google with
the service account file in HOCCUNG_FCM_CREDENTIALS (never in the repo). Without it nothing is sent:
the message is logged and kept in `outbox` (development, tests).

notify_family() never blocks or fails the request that calls it: delivery runs in the background.
"""

import argparse
import asyncio
import base64
import json
import logging
import time

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.security import current_session
from app.config import get_settings
from app.db.models import AuthSession, PushDevice, User, now
from app.db.session import get_db, sessionmaker

log = logging.getLogger("hoccung.push")
router = APIRouter(prefix="/v1/push", tags=["push"])

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
# FCM answers these when a token is gone (app removed, token rotated): the device row is dropped.
GONE = {"UNREGISTERED", "NOT_FOUND"}

outbox: list[dict] = []
_tasks: set[asyncio.Task] = set()
_token: dict = {}  # {"value", "expires"}: the Google access token, reused until near its end


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _account() -> dict | None:
    path = get_settings().fcm_credentials
    if not path:
        return None
    return json.loads(path.read_text(encoding="utf-8"))


async def _access_token(client: httpx.AsyncClient, account: dict) -> str:
    if _token and _token["expires"] > time.time() + 300:
        return _token["value"]
    issued = int(time.time())
    head = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claims = _b64(
        json.dumps(
            {
                "iss": account["client_email"],
                "scope": SCOPE,
                "aud": account["token_uri"],
                "iat": issued,
                "exp": issued + 3600,
            }
        ).encode()
    )
    key = serialization.load_pem_private_key(account["private_key"].encode(), password=None)
    signature = key.sign(f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
    r = await client.post(
        account["token_uri"],
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": f"{head}.{claims}.{_b64(signature)}",
        },
    )
    r.raise_for_status()
    body = r.json()
    _token.update(value=body["access_token"], expires=issued + int(body.get("expires_in", 3600)))
    return _token["value"]


def fcm_message(token: str, title: str, body: str, data: dict) -> dict:
    return {
        "message": {
            "token": token,
            "notification": {"title": title, "body": body},
            "data": {k: str(v) for k, v in data.items()},
            "android": {"priority": "high", "notification": {"sound": "default"}},
            "apns": {"payload": {"aps": {"sound": "default"}}},
        }
    }


def _gone(r: httpx.Response) -> bool:
    if r.status_code == 404:
        return True
    try:
        details = r.json()["error"].get("details", [])
    except (ValueError, KeyError, AttributeError):
        return False
    return any(d.get("errorCode") in GONE for d in details)


async def deliver(family_id: str, title: str, body: str, data: dict) -> int:
    """Sends to every device of the family now; drops tokens FCM says are gone. → messages sent."""
    account = _account()
    async with sessionmaker()() as db:
        tokens = list(await db.scalars(select(PushDevice.token).where(PushDevice.family_id == family_id)))
        if not tokens:
            return 0
        if account is None:
            outbox.append({"family_id": family_id, "title": title, "body": body, "data": data})
            del outbox[:-50]
            log.warning("Push to family %s (no FCM set): %s", family_id, title)
            return len(tokens)
        sent, gone = 0, []
        async with httpx.AsyncClient(timeout=20) as client:
            access = await _access_token(client, account)
            url = f"https://fcm.googleapis.com/v1/projects/{account['project_id']}/messages:send"
            for t in tokens:
                r = await client.post(
                    url, json=fcm_message(t, title, body, data), headers={"Authorization": f"Bearer {access}"}
                )
                if r.is_success:
                    sent += 1
                elif _gone(r):
                    gone.append(t)
                else:
                    log.warning("Push failed (%s): %s", r.status_code, r.text[:300])
        if gone:
            await db.execute(delete(PushDevice).where(PushDevice.token.in_(gone)))
            await db.commit()
        return sent


async def _deliver_safely(family_id: str, title: str, body: str, data: dict) -> None:
    try:
        await deliver(family_id, title, body, data)
    except Exception:  # a notification must never break anything else
        log.exception("Push to family %s failed", family_id)


def notify_family(family_id: str, title: str, body: str, **data) -> None:
    """Queues a notification for the family's devices (sent in the background, after this returns)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(_deliver_safely(family_id, title, body, data))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def drain() -> None:
    """Waits for queued notifications (tests, shutdown, the command line)."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)


class DeviceIn(BaseModel):
    token: str = Field(min_length=20, max_length=512)
    platform: str = Field(pattern="^(ios|android)$")


@router.post("/devices")
async def add_device(
    body: DeviceIn, session: AuthSession = Depends(current_session), db: AsyncSession = Depends(get_db)
) -> dict:
    """The app's FCM token for the signed-in family (sent after sign-in and when it changes)."""
    user = session.user
    device = await db.scalar(select(PushDevice).where(PushDevice.token == body.token))
    if device is None:
        db.add(
            PushDevice(family_id=user.family_id, user_id=user.id, token=body.token, platform=body.platform)
        )
    else:
        device.family_id, device.user_id, device.platform, device.seen_at = (
            user.family_id,
            user.id,
            body.platform,
            now(),
        )
    await db.commit()
    return {"ok": True}


class DeviceOut(BaseModel):
    token: str = Field(min_length=20, max_length=512)


@router.post("/devices/remove")
async def remove_device(body: DeviceOut, db: AsyncSession = Depends(get_db)) -> dict:
    """Signing out on a device: it stops getting the family's notifications. Needs only the token
    (the device's own secret), so it works after the session has ended too."""
    await db.execute(delete(PushDevice).where(PushDevice.token == body.token))
    await db.commit()
    return {"ok": True}


async def _main() -> None:
    p = argparse.ArgumentParser(description="Send a test push notification to a family's devices")
    p.add_argument("email", help="an account of the family")
    p.add_argument("--title", default="Học cùng 🦉")
    p.add_argument("--body", default="Thông báo thử: điện thoại và máy tính bảng đã nhận được.")
    a = p.parse_args()
    async with sessionmaker()() as db:
        user = await db.scalar(select(User).where(User.email == a.email.lower()))
    if user is None:
        raise SystemExit("No account with that email")
    print("sent:", await deliver(user.family_id, a.title, a.body, {"kind": "test"}))


if __name__ == "__main__":
    asyncio.run(_main())
