import json

from sqlalchemy import select

from app.config import get_settings
from app.db import session as db_session
from app.db.models import ClientError, Message
from tests.conftest import learner, login


def parse_sse(text: str) -> list[dict]:
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


async def start(client, subject="math"):
    await login(client)
    await learner(client)
    r = await client.post("/v1/conversations", json={"subject": subject})
    assert r.status_code == 201
    return r.json()["id"]


async def test_tutor_turn_uses_sympy_and_is_saved(client):
    conv = await start(client)
    r = await client.post(f"/v1/conversations/{conv}/messages", json={"text": "giải 2x+1=5"})
    assert r.status_code == 200
    events = parse_sse(r.text)
    types = [e["type"] for e in events]
    assert types[0] == "start" and types[-1] == "done"
    tool_done = [e for e in events if e["type"] == "tool" and e["status"] == "done"]
    assert tool_done and "x ∈ {2}" in tool_done[0]["output"]
    reply = "".join(e["text"] for e in events if e["type"] == "delta")
    assert "x ∈ {2}" in reply

    detail = (await client.get(f"/v1/conversations/{conv}")).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["messages"][1]["tools"][0]["name"] == "sympy_tool"
    assert detail["title"] == "giải 2x+1=5"


async def test_budget_counts_and_trial_limit(client):
    conv = await start(client)
    limit = get_settings().trial_daily_turns
    assert (await client.get("/v1/budget")).json()["full_limit"] == limit
    for _ in range(limit):
        r = await client.post(f"/v1/conversations/{conv}/messages", json={"text": "chào bạn"})
        assert r.status_code == 200
    budget = (await client.get("/v1/budget")).json()
    assert budget["full_used"] == limit and budget["tier"] is None
    r = await client.post(f"/v1/conversations/{conv}/messages", json={"text": "chào bạn"})
    assert r.status_code == 429 and r.json()["detail"] == "out_of_ai_turns"


async def test_report_wrong_answer(client):
    conv = await start(client)
    r = await client.post(f"/v1/conversations/{conv}/messages", json={"text": "chào"})
    message_id = parse_sse(r.text)[-1]["message_id"]
    assert (await client.post(f"/v1/messages/{message_id}/report")).status_code == 200
    detail = (await client.get(f"/v1/conversations/{conv}")).json()
    assert detail["messages"][1]["reported_wrong"] is True


async def test_chat_needs_active_profile(client):
    await login(client)
    r = await client.post("/v1/conversations", json={"subject": "math"})
    assert r.status_code == 409


async def test_other_learner_cannot_read_conversation(client):
    conv = await start(client)
    other = await client.post("/v1/profiles", json={"display_name": "Lan", "birth_year": 2015})
    await client.post(f"/v1/profiles/{other.json()['id']}/activate")
    assert (await client.get(f"/v1/conversations/{conv}")).status_code == 404


async def test_unlimited_test_family_has_no_daily_limit(client):
    from sqlalchemy import update

    from app.db.models import Family
    from app.db.session import sessionmaker

    conv = await start(client)
    async with sessionmaker()() as db:
        await db.execute(update(Family).values(unlimited=True))
        await db.commit()
    for _ in range(get_settings().trial_daily_turns + 2):
        r = await client.post(f"/v1/conversations/{conv}/messages", json={"text": "chào bạn"})
        assert r.status_code == 200
    budget = (await client.get("/v1/budget")).json()
    assert budget["tier"] == "full" and budget["full_limit"] >= 100_000


async def test_recent_sessions_page_by_20_and_can_be_deleted(client):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from app.db import session as db_session
    from app.db.models import Conversation

    await login(client)
    await learner(client)
    ids = [(await client.post("/v1/conversations", json={"subject": "math"})).json()["id"] for _ in range(25)]
    # Spread them in time: the last created is the newest.
    base = datetime(2026, 12, 1, tzinfo=UTC)
    async with db_session.sessionmaker()() as db:
        for i, cid in enumerate(ids):
            at = base + timedelta(minutes=i)
            await db.execute(update(Conversation).where(Conversation.id == cid).values(updated_at=at))
        await db.commit()

    first = (await client.get("/v1/conversations")).json()
    assert len(first) == 20 and first[0]["id"] == ids[-1]
    more = (await client.get("/v1/conversations", params={"before": first[-1]["updated_at"]})).json()
    assert [c["id"] for c in more] == ids[4::-1]

    assert (await client.delete(f"/v1/conversations/{ids[-1]}")).json() == {"ok": True}
    assert (await client.get(f"/v1/conversations/{ids[-1]}")).status_code == 404
    assert (await client.delete(f"/v1/conversations/{ids[-1]}")).status_code == 404
    after = (await client.get("/v1/conversations")).json()
    assert after[0]["id"] == ids[-2] and ids[-1] not in {c["id"] for c in after}


async def test_reply_timing_saved_and_client_errors_reported(client):
    await login(client)
    await learner(client)
    conv = (await client.post("/v1/conversations", json={"subject": "math"})).json()
    await client.post(f"/v1/conversations/{conv['id']}/messages", json={"text": "3 + 4 bằng mấy?"})
    async with db_session.sessionmaker()() as db:
        reply = await db.scalar(select(Message).where(Message.role == "assistant"))
        assert reply.total_ms is not None and reply.first_token_ms is not None
        assert reply.first_token_ms <= reply.total_ms

    errors = [
        {"platform": "ios", "app_version": "1.0.3", "where": "chat.send", "code": "network", "attempts": 3}
    ]
    assert (await client.post("/v1/client-errors", json=errors)).status_code == 204
    assert (await client.post("/v1/client-errors", json=errors * 21)).status_code == 422
    async with db_session.sessionmaker()() as db:
        saved = (await db.scalars(select(ClientError))).all()
        assert [(e.where, e.code, e.attempts) for e in saved] == [("chat.send", "network", 3)]


async def test_weekly_chat_review_hides_names(client):
    from app.chat.review_chats import build

    await login(client)
    await learner(client)
    conv = (await client.post("/v1/conversations", json={"subject": "math"})).json()
    await client.post(f"/v1/conversations/{conv['id']}/messages", json={"text": "mình chưa hiểu"})
    await client.post(f"/v1/conversations/{conv['id']}/messages", json={"text": "vẫn chưa hiểu"})
    text = await build(7)
    assert "## Số liệu" in text and "2 lần" in text
