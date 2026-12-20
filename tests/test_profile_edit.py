"""Parents can change a learner's details and delete a learner with everything they did."""

from sqlalchemy import func, select

from app.db.models import Conversation, DailyUsage, Message, Profile
from app.db.session import sessionmaker
from tests.conftest import learner, login


async def _with_some_work(client) -> str:
    await login(client)
    profile = await learner(client)
    conv = (await client.post("/v1/conversations", json={"subject": "math"})).json()["id"]
    assert (await client.post(f"/v1/conversations/{conv}/messages", json={"text": "chào"})).status_code == 200
    item = (await client.post("/v1/practice/next", json={"subject": "math"})).json()
    r = await client.post(
        f"/v1/items/{item['id']}/attempts", json={"answer": "1", "steps": [], "time_ms": 900}
    )
    assert r.status_code == 200
    r = await client.post("/v1/homework", json={"subject": "math", "count": 3})
    assert r.status_code == 201, r.text
    await client.post("/v1/profiles/deactivate")
    return profile["id"]


async def test_parent_edits_a_learner(client):
    await login(client)
    pid = (await learner(client))["id"]
    # Not from learner mode: the learner could change their own grade.
    assert (await client.patch(f"/v1/profiles/{pid}", json={"grade": 3})).status_code == 403
    await client.post("/v1/profiles/deactivate")
    r = await client.patch(f"/v1/profiles/{pid}", json={"display_name": "Minh Anh", "grade": 3})
    assert r.status_code == 200
    assert r.json()["display_name"] == "Minh Anh" and r.json()["grade"] == 3
    assert (await client.patch(f"/v1/profiles/{pid}", json={"grade": 13})).status_code == 422
    me = (await client.get("/v1/me")).json()
    assert [p["display_name"] for p in me["profiles"]] == ["Minh Anh"]


async def test_parent_deletes_a_learner_softly(client):
    pid = await _with_some_work(client)
    r = await client.delete(f"/v1/profiles/{pid}")
    assert r.status_code == 200, r.text
    assert (await client.get("/v1/me")).json()["profiles"] == []
    # Gone for the family: cannot be opened, changed or deleted again.
    assert (await client.post(f"/v1/profiles/{pid}/activate")).status_code == 404
    assert (await client.patch(f"/v1/profiles/{pid}", json={"grade": 2})).status_code == 404
    assert (await client.delete(f"/v1/profiles/{pid}")).status_code == 404
    assert (await client.get(f"/v1/parent/profiles/{pid}/progress")).status_code == 404
    # The learning data is kept (soft delete).
    async with sessionmaker()() as db:
        p = await db.get(Profile, pid)
        assert p is not None and p.deleted_at is not None
        for model, col in ((Conversation, Conversation.profile_id), (DailyUsage, DailyUsage.profile_id)):
            assert await db.scalar(select(func.count()).select_from(model).where(col == pid)) > 0
        assert await db.scalar(select(func.count()).select_from(Message)) > 0


async def test_other_families_cannot_touch_a_learner(client):
    pid = await _with_some_work(client)
    await login(client, "someone@example.com")
    assert (await client.patch(f"/v1/profiles/{pid}", json={"grade": 2})).status_code == 404
    assert (await client.delete(f"/v1/profiles/{pid}")).status_code == 404
