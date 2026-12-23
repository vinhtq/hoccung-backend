from tests.test_learning_api import setup


async def test_learner_deletes_own_homework_but_not_a_parents(client):
    profile = await setup(client)
    mine = (await client.post("/v1/homework", json={"count": 3, "skill": "m8.factor"})).json()
    first = mine["items"][0]

    assert (await client.delete(f"/v1/homework/{mine['id']}")).status_code == 200
    assert (await client.get("/v1/homework")).json() == []
    assert (await client.get(f"/v1/homework/{mine['id']}")).status_code == 404
    assert (await client.delete(f"/v1/homework/{mine['id']}")).status_code == 404
    r = await client.post(
        f"/v1/items/{first['id']}/attempts", json={"answer": "x", "homework_id": mine["id"]}
    )
    assert r.status_code == 404

    await client.post("/v1/profiles/deactivate")
    url = f"/v1/parent/profiles/{profile['id']}/homework"
    given = (await client.post(url, json={"count": 3, "skill": "m8.factor"})).json()
    await client.post(f"/v1/profiles/{profile['id']}/activate")
    assert (await client.delete(f"/v1/homework/{given['id']}")).status_code == 403

    await client.post("/v1/profiles/deactivate")
    assert [h["id"] for h in (await client.get(url)).json()] == [given["id"]]
    assert (await client.delete(f"{url}/{given['id']}")).status_code == 200
    assert (await client.get(url)).json() == []
    await client.post(f"/v1/profiles/{profile['id']}/activate")
    assert (await client.get("/v1/homework")).json() == []


async def test_browse_search_views_pages_and_archive(client):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from app.db import session as db_session
    from app.db.models import Attempt
    from tests.test_learning_api import key_of

    await setup(client)
    factor = (await client.post("/v1/homework", json={"count": 3, "skill": "m8.factor"})).json()
    for _ in range(3):
        await client.post("/v1/homework", json={"count": 3, "skill": "m8.linear_equation"})

    page = (await client.get("/v1/homework/browse", params={"limit": 2})).json()
    assert len(page["items"]) == 2 and page["next_offset"] == 2
    rest = (await client.get("/v1/homework/browse", params={"limit": 2, "offset": 2})).json()
    assert len(rest["items"]) == 2 and rest["next_offset"] is None
    assert page["counts"] == {"all": 4, "open": 4, "overdue": 0, "done": 0, "archived": 0}

    found = (await client.get("/v1/homework/browse", params={"q": "phan tich"})).json()
    assert [h["id"] for h in found["items"]] == [factor["id"]]  # no marks needed
    assert found["items"][0]["topics"] == ["Phân tích đa thức thành nhân tử"]

    for it in factor["items"]:
        await client.post(f"/v1/items/{it['id']}/attempts", json={"answer": await key_of(it["id"])})
    done = (await client.get("/v1/homework/browse", params={"view": "done"})).json()
    assert [h["id"] for h in done["items"]] == [factor["id"]] and done["items"][0]["finished_at"]

    async with db_session.sessionmaker()() as db:
        old = datetime.now(UTC) - timedelta(days=31)
        await db.execute(update(Attempt).where(Attempt.assignment_id == factor["id"]).values(created_at=old))
        await db.commit()
    counts = (await client.get("/v1/homework/browse")).json()["counts"]
    assert counts == {"all": 3, "open": 3, "overdue": 0, "done": 0, "archived": 1}
    archived = (await client.get("/v1/homework/browse", params={"view": "archived"})).json()
    assert archived["items"][0]["archived"] is True
