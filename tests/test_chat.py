import json

from app.config import get_settings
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
