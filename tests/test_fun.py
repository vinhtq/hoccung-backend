"""Games (app/learning/fun.py): daily quests, streak, the weekly chest, the map and its bosses, the
60-second round, mini-game cards, interests, and a parent's challenge on a homework set."""

from datetime import UTC, date, datetime, timedelta

from app.chat.budget import budget_day
from app.chat.routes import profile_block
from app.db import session as db_session
from app.db.models import Profile
from app.learning import fun
from tests.conftest import login
from tests.test_learning_api import key_of, setup


async def answer(client, item_id: str, right: bool = True, choices: list | None = None) -> dict:
    key = await key_of(item_id)
    text = key if right else next((c for c in choices or [] if c != key), "987654")
    r = await client.post(f"/v1/items/{item_id}/attempts", json={"answer": text})
    assert r.status_code == 200, r.text
    return r.json()


async def primary(client) -> dict:
    await login(client)
    r = await client.post("/v1/profiles", json={"display_name": "Bé", "birth_year": 2018, "grade": 2})
    p = r.json()
    await client.post(f"/v1/profiles/{p['id']}/activate")
    return p


def test_streak_and_week():
    days = {"2026-12-21": {}, "2026-12-22": {}, "2026-12-23": {}, "2026-12-19": {}}
    assert fun.streak(days, "2026-12-23") == 3
    assert fun.streak(days, "2026-12-24") == 3  # today not started yet: the streak holds
    assert fun.streak(days, "2026-12-26") == 0
    assert fun.week_of("2026-12-23") == fun.week_of("2026-12-27") != fun.week_of("2026-12-28")


def test_exam_countdown():
    class P:
        birth_year = 2008
        grade = 12

    when = datetime(2026, 12, 23, tzinfo=UTC)
    exam = fun.exam_for(P(), when)
    assert exam["name"] == "Kỳ thi tốt nghiệp THPT" and exam["date"] == "2027-06-11"
    P.grade = 9
    assert fun.exam_for(P(), when)["date"] == "2027-06-01"
    P.grade = 7
    exam = fun.exam_for(P(), datetime(2026, 12, 1, tzinfo=UTC))
    assert exam["name"] == "Kiểm tra cuối học kỳ 1" and exam["days"] == 19
    P.grade = 2
    assert fun.exam_for(P(), when) is None


async def test_quests_bonus_and_chest(client):
    await primary(client)
    state = (await client.get("/v1/fun/today")).json()
    assert state["fun"] is True and [q["id"] for q in state["quests"]] == ["correct", "chat", "game"]
    assert not state["quests_bonus"]["ready"] and state["streak"] == 0
    assert (await client.post("/v1/fun/claim", json={"what": "quests"})).status_code == 409

    for _ in range(5):
        item = (await client.post("/v1/practice/next", json={"subject": "math"})).json()
        await answer(client, item["id"])
    r = await client.post("/v1/fun/played", json={"game": "math_race", "score": 12})
    assert r.json()["new_best"] and r.json()["reward"]["added"] == 1
    state = (await client.get("/v1/fun/today")).json()
    q = {x["id"]: x for x in state["quests"]}
    assert q["correct"]["done"] and q["game"]["done"] and not q["chat"]["done"]
    assert state["streak"] == 1 and state["best"]["math_race"] == 12

    # Four days this week (chat turns made on earlier days) open the chest.
    async with db_session.sessionmaker()() as db:
        p = (await db.execute(Profile.__table__.select())).first()
        prof = await db.get(Profile, p.id)
        today = date.fromisoformat(budget_day())
        monday = today - timedelta(days=today.weekday())
        f = dict(prof.fun or {})
        f["played"] = sorted(
            {*f.get("played", []), *[(monday + timedelta(days=i)).isoformat() for i in range(4)]}
        )
        prof.fun = f
        await db.commit()
    state = (await client.get("/v1/fun/today")).json()
    if state["chest"]["have"] >= fun.CHEST_DAYS:  # the week has had four days (not on a Monday-Wednesday run)
        r = await client.post("/v1/fun/claim", json={"what": "chest"})
        assert r.status_code == 200 and r.json()["reward"]["added"] == fun.CHEST_STARS
        assert (await client.post("/v1/fun/claim", json={"what": "chest"})).status_code == 409


async def test_map_boss_and_speed(client):
    await primary(client)
    m = (await client.get("/v1/fun/map?subject=math")).json()
    stages = m["stages"]
    assert stages and sum(s["status"] == "current" for s in stages) == 1
    assert all(s["boss"]["name"] and s["island"] for s in stages)
    stage = next(s for s in stages if s["status"] == "current")

    r = await client.post("/v1/fun/boss", json={"subject": "math", "stage": stage["code"]})
    assert r.status_code == 201, r.text
    boss = r.json()
    assert len(boss["items"]) == fun.BOSS_QUESTIONS and boss["boss"]["hp"] == fun.BOSS_QUESTIONS
    assert all("answer" not in i for i in boss["items"])
    for i in boss["items"][:-1]:
        await answer(client, i["id"])
    lost = (await client.post(f"/v1/fun/runs/{boss['run']}/finish")).json()
    assert lost["won"] is False and lost["hits"] == fun.BOSS_QUESTIONS - 1 and lost["reward"] is None
    await answer(client, boss["items"][-1]["id"])
    won = (await client.post(f"/v1/fun/runs/{boss['run']}/finish")).json()
    assert won["won"] and won["reward"]["added"] == fun.BOSS_STARS
    m = (await client.get("/v1/fun/map?subject=math")).json()
    beaten = next(s for s in m["stages"] if s["code"] == stage["code"])
    assert beaten["boss"]["won"] and beaten["status"] == "done"
    again = (await client.post(f"/v1/fun/runs/{boss['run']}/finish")).json()
    assert again["reward"] is None  # a boss gives its stars once

    r = await client.post("/v1/fun/speed", json={"subject": "math"})
    assert r.status_code == 201, r.text
    speed = r.json()
    assert speed["seconds"] == 60 and len(speed["items"]) == fun.SPEED_QUESTIONS
    assert all(i["difficulty"] == 1 for i in speed["items"])
    for i in speed["items"][:3]:
        await answer(client, i["id"])
    later = next(i for i in speed["items"][3:] if i["kind"] in ("number", "choice"))
    wrong = await answer(client, later["id"], right=False, choices=later["choices"])
    assert wrong["status"] == "graded" and not wrong["correct"]
    await answer(client, later["id"])  # right on the second try: not counted
    done = (await client.post(f"/v1/fun/runs/{speed['run']}/finish")).json()
    assert done["score"] == 3 and done["new_best"] and done["best"] == 3

    assert (await client.post("/v1/fun/runs/nope/finish")).status_code == 404
    r = await client.post("/v1/fun/boss", json={"subject": "math", "stage": "nope"})
    assert r.status_code == 404


async def test_cards_and_interests(client):
    await setup(client)  # lớp 8
    r = await client.get("/v1/fun/cards?kind=formulas&subject=math&n=6")
    pairs = r.json()["pairs"]
    assert len(pairs) == 6 and all(p["grade"] <= 8 for p in pairs) and pairs[0]["grade"] == 8
    r = await client.get("/v1/fun/cards?kind=formulas&subject=chemistry")
    assert r.status_code == 200 and all(p["grade"] <= 8 for p in r.json()["pairs"])
    r = await client.get("/v1/fun/cards?kind=words&n=6")
    assert r.status_code == 200 and len(r.json()["pairs"]) == 6
    assert (await client.get("/v1/fun/cards?kind=formulas&subject=literature")).status_code == 404

    choices = (await client.get("/v1/fun/interests")).json()
    assert len(choices["all"]) >= 10 and choices["mine"] == []
    r = await client.put("/v1/fun/interests", json={"interests": ["bong_da", "vu_tru", "bong_da", "xxx"]})
    assert [i["id"] for i in r.json()["mine"]] == ["bong_da", "vu_tru"]
    async with db_session.sessionmaker()() as db:
        p = (await db.execute(Profile.__table__.select())).first()
        block = profile_block(await db.get(Profile, p.id), "math", "tutor")
    assert "interests (use them in examples and word problems): Bóng đá, Vũ trụ" in block


async def test_parent_challenge_and_notice(client):
    profile = await setup(client)
    await client.post("/v1/profiles/deactivate")
    url = f"/v1/parent/profiles/{profile['id']}"
    r = await client.put(f"{url}/interests", json={"interests": ["khung_long"]})
    assert r.json()["mine"][0]["name"] == "Khủng long"
    r = await client.post(
        f"{url}/homework", json={"count": 3, "challenge": "Cuối tuần đi công viên", "subject": "math"}
    )
    assert r.status_code == 201, r.text
    hw = r.json()
    assert hw["challenge"] == "Cuối tuần đi công viên" and hw["challenge_done"] is False
    assert (await client.get("/v1/parent/challenges")).json() == []

    await client.post(f"/v1/profiles/{profile['id']}/activate")
    detail = (await client.get(f"/v1/homework/{hw['id']}")).json()
    assert detail["challenge"] == "Cuối tuần đi công viên"
    results = [await answer(client, i["id"]) for i in detail["items"]]
    assert results[0]["challenge_done"] is None
    last = results[-1]["challenge_done"]
    assert last["challenge"] == "Cuối tuần đi công viên" and last["reward"]["added"] == 3
    assert (await client.get("/v1/parent/challenges")).status_code == 403  # a learner device

    await client.post("/v1/profiles/deactivate")
    notices = (await client.get("/v1/parent/challenges")).json()
    assert len(notices) == 1 and notices[0]["name"] == "Minh" and notices[0]["challenge"]
    await client.post(f"/v1/parent/challenges/{hw['id']}/seen")
    assert (await client.get("/v1/parent/challenges")).json() == []


async def test_a_learner_cannot_set_a_challenge(client):
    await setup(client)
    r = await client.post("/v1/homework", json={"count": 3, "challenge": "Kẹo", "subject": "math"})
    assert r.status_code == 201 and r.json()["challenge"] is None
