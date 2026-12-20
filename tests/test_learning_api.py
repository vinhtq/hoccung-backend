from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from app.db import session as db_session
from app.db.models import Family, Item
from tests.conftest import learner, login


async def key_of(item_id: str) -> str:
    async with db_session.sessionmaker()() as db:
        return (await db.get(Item, item_id)).answer["display"]


async def setup(client, email="me@example.com"):
    await login(client, email)
    return await learner(client)


async def test_skills_list(client):
    r = await client.get("/v1/learning/skills")
    assert r.status_code == 200
    assert len(r.json()["skills"]) >= 50


async def test_practice_answer_updates_mastery(client):
    await setup(client)
    r = await client.post("/v1/practice/next", json={"skill": "m8.linear_equation"})
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["skill_name"] == "Phương trình bậc nhất một ẩn"
    assert "answer" not in item and "solution" not in item

    r = await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": await key_of(item["id"])})
    body = r.json()
    assert body["status"] == "graded" and body["correct"] and body["done"]
    assert body["solution"]["display"]
    assert body["mastery"]["p_known"] > 0.2

    progress = (await client.get("/v1/learning/progress")).json()
    row = next(s for s in progress["skills"] if s["skill"] == "m8.linear_equation")
    assert row["attempts"] == 1 and row["correct"] == 1 and row["due_at"]


async def test_unreadable_answer_is_not_counted(client):
    await setup(client)
    item = (await client.post("/v1/practice/next", json={"skill": "m6.powers"})).json()
    r = await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": "không biết"})
    assert r.json()["status"] == "invalid"
    progress = (await client.get("/v1/learning/progress")).json()
    assert next(s for s in progress["skills"] if s["skill"] == "m6.powers")["attempts"] == 0


async def test_practice_reveals_after_three_wrong_tries_and_only_first_try_counts(client):
    await setup(client)
    item = (await client.post("/v1/practice/next", json={"skill": "m6.powers"})).json()
    url = f"/v1/items/{item['id']}/attempts"
    first = (await client.post(url, json={"answer": "-1"})).json()
    assert not first["correct"] and "solution" not in first
    p_after_first = first["mastery"]["p_known"]
    await client.post(url, json={"answer": "-2"})
    third = (await client.post(url, json={"answer": "-3"})).json()
    assert third["tries"] == 3 and third["done"] and third["solution"]
    assert third["mastery"]["p_known"] == p_after_first


async def test_adaptive_pick_without_skill(client):
    await setup(client)
    r = await client.post("/v1/practice/next", json={})
    assert r.status_code == 201 and r.json()["reason"] == "current"


async def test_homework_flow_hides_answers_until_solved(client):
    await setup(client)
    r = await client.post("/v1/homework", json={"count": 4, "skill": "m8.factor"})
    assert r.status_code == 201, r.text
    hw = r.json()
    assert hw["total"] == 4 and hw["status"] == "open" and hw["title"].startswith("Bài tập:")
    first = hw["items"][0]
    assert "solution" not in first and first["state"]["tries"] == 0

    url = f"/v1/items/{first['id']}/attempts"
    for wrong in ["1", "2", "3"]:
        res = (await client.post(url, json={"answer": f"x + {wrong}"})).json()
        assert "solution" not in res  # homework: no answer after wrong tries
    res = (await client.post(url, json={"answer": await key_of(first["id"])})).json()
    assert res["correct"] and res["solution"]

    listing = (await client.get("/v1/homework")).json()
    assert listing[0]["done"] == 1 and listing[0]["solved"] == 1
    detail = (await client.get(f"/v1/homework/{hw['id']}")).json()
    assert detail["items"][0]["state"]["solved"] and detail["items"][0]["solution"]


async def test_worksheet_on_chosen_topics_with_mixed_difficulty(client):
    await setup(client)
    body = {"count": 7, "skills": ["m8.factor", "m8.linear_equation"], "difficulty": "mixed"}
    r = await client.post("/v1/homework", json=body)
    assert r.status_code == 201, r.text
    hw = r.json()
    assert hw["total"] == 7 and hw["title"] == "Bài tập: Phân tích đa thức thành nhân tử + 1 chủ đề"
    items = hw["items"]
    assert [i["skill"] for i in items] == ["m8.factor"] * 4 + ["m8.linear_equation"] * 3
    assert [i["difficulty"] for i in items] == [1, 1, 2, 3, 1, 2, 3]  # easy → hard in each topic
    assert len({i["prompt"] for i in items}) == 7

    hard = (
        await client.post("/v1/homework", json={"count": 3, "skills": ["m8.factor"], "difficulty": "hard"})
    ).json()
    assert [i["difficulty"] for i in hard["items"]] == [3, 3, 3]

    mixed = {"count": 4, "skills": ["m8.factor", "p6.length_units"]}
    assert (await client.post("/v1/homework", json=mixed)).status_code == 422
    too_many = {"count": 10, "skills": [f"m8.s{i}" for i in range(7)]}
    assert (await client.post("/v1/homework", json=too_many)).status_code == 422


async def test_parent_report_and_parent_area_only(client):
    profile = await setup(client)
    r = await client.get(f"/v1/parent/profiles/{profile['id']}/report")
    assert r.status_code == 403  # a learner is active on this device
    await client.post("/v1/profiles/deactivate")
    report = (await client.get(f"/v1/parent/profiles/{profile['id']}/report")).json()
    assert report["ready"] is False and report["questions"] == 0

    await client.post(f"/v1/profiles/{profile['id']}/activate")
    for _ in range(3):
        item = (await client.post("/v1/practice/next", json={"skill": "m7.poly_mul"})).json()
        await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": "x", "time_ms": 60_000})
    for _ in range(3):
        item = (await client.post("/v1/practice/next", json={"skill": "m6.gcd_lcm"})).json()
        await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": await key_of(item["id"])})
    await client.post("/v1/profiles/deactivate")

    report = (await client.get(f"/v1/parent/profiles/{profile['id']}/report")).json()
    assert report["ready"] and report["questions"] == 6 and report["accuracy"] == 0.5
    assert report["time_minutes"] == 3
    weak = report["weak"][0]
    assert weak["skill"] == "m7.poly_mul" and weak["examples"][0]["answer"] == "x"
    assert any(s["skill"] == "m6.gcd_lcm" for s in report["skills_practiced"])

    r = await client.post(f"/v1/parent/profiles/{profile['id']}/homework", json={"count": 5})
    assert r.status_code == 201 and r.json()["total"] == 5
    other = await client.get("/v1/parent/profiles/nope/report")
    assert other.status_code == 404


async def test_inactive_plan_blocks_practice(client):
    await setup(client)
    async with db_session.sessionmaker()() as db:
        await db.execute(update(Family).values(trial_ends_at=datetime.now(UTC) - timedelta(days=1)))
        await db.commit()
    r = await client.post("/v1/practice/next", json={})
    assert r.status_code == 402 and r.json()["detail"] == "plan_inactive"
    assert (await client.get("/v1/learning/progress")).status_code == 200  # review stays open


async def test_reported_item_is_hidden_and_reviewed_by_admin(client):
    await setup(client, "admin@example.com")
    item = (await client.post("/v1/practice/next", json={"skill": "m5.percent"})).json()
    assert (await client.post(f"/v1/items/{item['id']}/report")).json()["ok"]
    r = await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": "1"})
    assert r.status_code == 409

    queue = (await client.get("/v1/admin/items")).json()
    assert [i["id"] for i in queue] == [item["id"]]
    assert (await client.get("/v1/admin/overview")).json()["reported_items"] == 1
    r = await client.post(f"/v1/admin/items/{item['id']}/status", json={"status": "active"})
    assert r.json()["status"] == "active"


async def test_items_are_private_to_their_learner(client):
    await setup(client)
    item = (await client.post("/v1/practice/next", json={"skill": "m6.powers"})).json()
    await client.post("/v1/auth/logout")
    await setup(client, "other@example.com")
    r = await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": "1"})
    assert r.status_code == 404


async def test_questions_do_not_repeat_for_a_learner(client):
    await setup(client)
    prompts = []
    for _ in range(3):
        # 20 different questions at difficulty 1: repeats are likely without the check
        r = await client.post("/v1/homework", json={"count": 5, "skill": "m2.mul_div_2_5"})
        assert r.status_code == 201, r.text
        prompts += [i["prompt"] for i in r.json()["items"]]
    assert len(prompts) == 15 and len(set(prompts)) == 15
