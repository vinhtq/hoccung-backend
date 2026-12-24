"""Push notifications (app/account/push.py): devices, what is sent, the Google sign-in."""

import base64
import json

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from sqlalchemy import select

from app.account import push
from app.db import session as db_session
from app.db.models import PushDevice
from tests.test_habits import answer, ask
from tests.test_learning_api import setup

TOKEN = "fcm-token-" + "x" * 40


async def test_devices_and_goal_notice(client):
    p = await setup(client)
    push.outbox.clear()
    assert (
        await client.post("/v1/push/devices", json={"token": TOKEN, "platform": "web"})
    ).status_code == 422
    assert (await client.post("/v1/push/devices", json={"token": TOKEN, "platform": "ios"})).json() == {
        "ok": True
    }
    # The same token again (a new sign-in on the device): one row.
    await client.post("/v1/push/devices", json={"token": TOKEN, "platform": "ios"})
    async with db_session.sessionmaker()() as db:
        assert len((await db.scalars(select(PushDevice))).all()) == 1

    await client.post("/v1/profiles/deactivate")
    await client.put(f"/v1/parent/profiles/{p['id']}/goal", json={"title": "Đi công viên", "target": 10})
    await client.post(f"/v1/profiles/{p['id']}/activate")
    for _ in range(10):
        await answer(client, (await ask(client))["id"])
    await push.drain()
    goal = [m for m in push.outbox if m["data"]["kind"] == "goal"]
    assert len(goal) == 1
    assert "Đi công viên" in goal[0]["body"] and goal[0]["data"]["profile_id"] == p["id"]

    # Signing out: no session needed, and nothing is sent any more.
    await client.post("/v1/push/devices/remove", json={"token": TOKEN})
    async with db_session.sessionmaker()() as db:
        assert (await db.scalars(select(PushDevice))).all() == []


def test_fcm_message():
    m = push.fcm_message(TOKEN, "Tiêu đề", "Nội dung", {"kind": "goal", "n": 3})["message"]
    assert m["token"] == TOKEN and m["notification"] == {"title": "Tiêu đề", "body": "Nội dung"}
    assert m["data"] == {"kind": "goal", "n": "3"}  # FCM data values are strings
    assert m["apns"]["payload"]["aps"]["sound"] == "default"


def test_gone_tokens():
    unregistered = {"error": {"details": [{"errorCode": "UNREGISTERED"}]}}
    assert push._gone(httpx.Response(400, json=unregistered))
    assert push._gone(httpx.Response(404, json={}))
    assert not push._gone(httpx.Response(500, text="oops"))
    assert not push._gone(httpx.Response(400, json={"error": {"details": [{"errorCode": "QUOTA_EXCEEDED"}]}}))


async def test_google_sign_in():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    account = {
        "client_email": "svc@x.iam.gserviceaccount.com",
        "token_uri": "https://oauth2.test/token",
        "private_key": pem,
    }
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        form = dict(x.split("=", 1) for x in request.content.decode().split("&"))
        head, claims, sig = form["assertion"].split(".")
        pad = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))  # noqa: E731
        key.public_key().verify(pad(sig), f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
        seen.append(json.loads(pad(claims)))
        return httpx.Response(200, json={"access_token": "ya29.test", "expires_in": 3600})

    push._token.clear()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        assert await push._access_token(c, account) == "ya29.test"
        assert await push._access_token(c, account) == "ya29.test"  # reused, not asked again
    assert len(seen) == 1
    assert seen[0]["iss"] == account["client_email"] and seen[0]["scope"] == push.SCOPE
    assert seen[0]["exp"] - seen[0]["iat"] == 3600
    push._token.clear()
