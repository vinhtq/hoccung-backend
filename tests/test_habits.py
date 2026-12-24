"""Coming back every day (app/learning/habits.py, exam.py, weekly_mail.py): Ôn 5 phút, the mistake
notebook, reminders, the star shop, the parent's goal, the exam plan and practice tests, the Sunday email."""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select

from app.account import mailer
from app.db import session as db_session
from app.db.models import Mastery, Mistake, Profile, User
from app.learning import exam, habits, weekly_mail
from app.learning.skills import get_graph
from tests.conftest import login
from tests.test_learning_api import key_of, setup

SKILL = "m8.linear_equation"


async def ask(client, skill: str = SKILL) -> dict:
    r = await client.post("/v1/practice/next", json={"skill": skill})
    assert r.status_code == 201, r.text
    return r.json()


async def answer(client, item_id: str, right: bool = True) -> dict:
    text = await key_of(item_id) if right else "987654"
    r = await client.post(f"/v1/items/{item_id}/attempts", json={"answer": text})
    assert r.status_code == 200 and r.json()["status"] == "graded", r.text
    return r.json()


async def edit_profile(profile_id: str, **values) -> None:
    async with db_session.sessionmaker()() as db:
        p = await db.get(Profile, profile_id)
        for k, v in values.items():
            setattr(p, k, v)
        await db.commit()


async def test_mistake_notebook(client):
    p = await setup(client)
    wrong = await ask(client)
    out = await answer(client, wrong["id"], right=False)
    assert out["mistake"] is None
    book = (await client.get("/v1/mistakes")).json()
    assert len(book["open"]) == 1 and book["ready"] == 0
    entry = book["open"][0]
    assert entry["skill"] == SKILL and not entry["ready"] and entry["examples"][0]["answer"] == "987654"
    assert entry["examples"][0]["solution"]["display"]
    # Right straight after seeing the solution: doesn't count yet.
    assert (await answer(client, (await ask(client))["id"]))["mistake"] is None
    r = await client.post("/v1/mistakes/start", json={})
    assert r.status_code == 422

    async with db_session.sessionmaker()() as db:
        m = await db.scalar(select(Mistake))
        m.ready_at = datetime.now(UTC) - timedelta(minutes=1)
        await db.commit()
    run = (await client.post("/v1/mistakes/start", json={})).json()
    assert len(run["items"]) == habits.MISTAKE_FIXES
    first = await answer(client, run["items"][0]["id"])
    assert first["mistake"] == {"skill": SKILL, "streak": 1, "need": 2, "fixed": False}
    second = await answer(client, run["items"][1]["id"])
    assert second["mistake"]["fixed"] and second["reward"]["added"] == habits.MISTAKE_STARS
    done = (await client.post(f"/v1/fun/runs/{run['run']}/finish")).json()
    assert done["kind"] == "mistakes" and done["hits"] == 2 and len(done["fixed"]) == 1
    book = (await client.get("/v1/mistakes")).json()
    assert book["open"] == [] and book["fixed_week"] == 1 and len(book["fixed"]) == 1
    assert (await client.get("/v1/fun/today")).json()["mistakes"] == {"open": 0, "ready": 0}

    await client.post("/v1/profiles/deactivate")
    report = (await client.get(f"/v1/parent/profiles/{p['id']}/report")).json()
    assert report["mistakes"] == {"open": 0, "ready": 0, "fixed": 1}
    assert (await client.get(f"/v1/parent/profiles/{p['id']}/mistakes")).json()["fixed_week"] == 1


async def test_wrong_again_starts_the_streak_over(client):
    await setup(client)
    await answer(client, (await ask(client))["id"], right=False)
    async with db_session.sessionmaker()() as db:
        m = await db.scalar(select(Mistake))
        m.ready_at = datetime.now(UTC) - timedelta(minutes=1)
        await db.commit()
    assert (await answer(client, (await ask(client))["id"]))["mistake"]["streak"] == 1
    await answer(client, (await ask(client))["id"], right=False)
    book = (await client.get("/v1/mistakes")).json()
    assert book["open"][0]["streak"] == 0 and book["open"][0]["times"] == 2 and not book["open"][0]["ready"]


async def test_daily_review(client):
    p = await setup(client)
    state = (await client.get("/v1/review")).json()
    assert state["due"] == 0 and not state["can_start"]
    assert (await client.post("/v1/review/start")).status_code == 422
    for _ in range(2):
        await answer(client, (await ask(client))["id"])
    state = (await client.get("/v1/review")).json()
    assert state["due"] == 0 and state["can_start"]  # nothing due: "ôn thêm" the oldest

    async with db_session.sessionmaker()() as db:
        m = await db.scalar(select(Mastery).where(Mastery.profile_id == p["id"]))
        m.due_at = datetime.now(UTC) - timedelta(hours=1)
        await db.commit()
    state = (await client.get("/v1/review")).json()
    assert state["due"] == 1 and state["skills"][0]["code"] == SKILL
    run = (await client.post("/v1/review/start")).json()
    assert len(run["items"]) == 2  # one skill due: two questions
    for item in run["items"]:
        await answer(client, item["id"])
    done = (await client.post(f"/v1/fun/runs/{run['run']}/finish")).json()
    assert done == {"kind": "review", "hits": 2, "total": 2, "reward": done["reward"]}
    assert done["reward"]["added"] == habits.REVIEW_STARS
    assert (await client.get("/v1/review")).json()["done_today"]
    again = (await client.post(f"/v1/fun/runs/{run['run']}/finish")).json()
    assert again["reward"] is None  # once a day


def test_review_picks_most_overdue_first():
    graph = get_graph("math")
    now = datetime(2026, 12, 24, tzinfo=UTC)
    rows = {
        code: Mastery(skill=code, attempts=3, p_known=0.5, due_at=now - timedelta(days=d), last_seen=now)
        for code, d in (("m8.linear_equation", 1), ("m7.ratio", 5), ("m6.fractions", -2))
        if code in graph.by_code
    }
    due = habits.due_skills(rows, graph.by_code, now)
    assert [s.code for s in due] == sorted(
        (c for c in rows if c != "m6.fractions"), key=lambda c: c != "m7.ratio"
    )
    picks = habits.review_picks(rows, graph.by_code, now)
    assert len(picks) == min(habits.REVIEW_QUESTIONS, 2 * len(due))


def test_reminders_respect_the_day_and_the_hours():
    p = Profile(fun={"reminders": {"on": True, "time": "19:00"}})
    now = datetime(2026, 12, 24, 5, 0, tzinfo=UTC)  # Thursday 12:00 in Vietnam
    out = habits.reminders_for(p, set(), 3, 0, {"ready": False, "claimed": False, "need": 4, "have": 3}, now)
    days = [r for r in out if r["id"].startswith("day:")]
    assert len(days) == habits.REMINDER_DAYS and days[0]["title"] == "Giữ chuỗi 3 ngày 🔥"
    assert all(r["at"].endswith("19:00:00+07:00") for r in days)
    assert any(r["id"] == "chest:2026-12-27" and r["at"].startswith("2026-12-27T17:00") for r in out)
    # Learned already today: no reminder today; the chest is open: no chest reminder.
    out = habits.reminders_for(p, {"2026-12-24"}, 3, 0, {"ready": True, "claimed": False}, now)
    assert out[0]["id"] == "day:2026-12-25" and not any(r["id"].startswith("chest") for r in out)
    assert habits.reminders_for(Profile(fun={}), set(), 0, 0, {}, now) == []  # off until a parent turns it on


async def test_reminder_settings(client):
    p = await setup(client)
    assert (await client.get("/v1/reminders")).json() == {"on": False, "time": "19:00", "items": []}
    await client.post("/v1/profiles/deactivate")
    url = f"/v1/parent/profiles/{p['id']}/reminders"
    assert (await client.put(url, json={"on": True, "time": "22:00"})).status_code == 422
    assert (await client.put(url, json={"on": True, "time": "18:30"})).json() == {"on": True, "time": "18:30"}
    await client.post(f"/v1/profiles/{p['id']}/activate")
    state = (await client.get("/v1/reminders")).json()
    assert state["on"] and state["items"] and all("18:30:00+07:00" in r["at"] for r in state["items"][:3])


async def test_star_shop(client):
    p = await setup(client)
    await edit_profile(p["id"], stars=50)
    shop = (await client.get("/v1/shop")).json()
    assert shop["balance"] == 50 and not any(i["owned"] for i in shop["items"])
    shop = (await client.post("/v1/shop/buy", json={"item": "kinh_ram"})).json()
    assert shop["balance"] == 25 and shop["stars"] == 50 and shop["wear"]["glasses"]["emoji"] == "🕶️"
    assert (await client.post("/v1/shop/buy", json={"item": "vuong_mien"})).status_code == 409
    shop = (await client.post("/v1/shop/buy", json={"item": "kinh_ram"})).json()  # owned: no charge
    assert shop["balance"] == 25
    assert (await client.post("/v1/shop/wear", json={"slot": "pet", "item": "rong_con"})).status_code == 409
    shop = (await client.post("/v1/shop/wear", json={"slot": "glasses", "item": None})).json()
    assert shop["wear"] == {} and (await client.get("/v1/rewards")).json()["balance"] == 25


async def test_parent_goal(client):
    p = await setup(client)
    await client.post("/v1/profiles/deactivate")
    url = f"/v1/parent/profiles/{p['id']}/goal"
    assert (await client.put(url, json={"title": "Đi công viên", "target": 5})).status_code == 422
    goal = (await client.put(url, json={"title": "Đi công viên", "target": 10})).json()["goal"]
    assert goal["have"] == 0 and goal["target"] == 10
    assert (await client.post(f"{url}/given")).status_code == 409

    await client.post(f"/v1/profiles/{p['id']}/activate")
    reached = None
    for _ in range(10):
        out = await answer(client, (await ask(client))["id"])
        reached = reached or out["reward"]["goal_done"]
    assert reached["title"] == "Đi công viên" and reached["have"] == 10
    assert (await client.get("/v1/goal")).json()["goal"]["done_at"]

    await client.post("/v1/profiles/deactivate")
    notices = (await client.get("/v1/parent/challenges")).json()
    assert notices[0]["kind"] == "goal" and notices[0]["title"] == "Đi công viên"
    out = (await client.post(f"{url}/given")).json()
    assert out["goal"] is None and out["history"][0]["given_at"]
    assert (await client.get("/v1/parent/challenges")).json() == []


def test_exam_plan_weeks():
    skills = exam.scope("math", 12)
    assert skills and all(s.grade in (11, 12) for s in skills)
    levels = {skills[0].code: "strong", skills[1].code: "weak"}
    weeks = exam.plan_weeks(skills, levels, date(2027, 4, 1), date(2027, 6, 11))
    assert weeks[0]["current"] and weeks[0]["start"] == "2027-03-29" and weeks[-1]["end"] == "2027-06-13"
    assert [w["kind"] for w in weeks[-2:]] == ["final", "final"]
    learn = [w for w in weeks if w["kind"] == "learn"]
    planned = [s["code"] for w in learn for s in w["skills"]]
    assert planned[0] == skills[1].code  # the weak one first
    assert skills[0].code not in planned and len(planned) == len(skills) - 1  # "vững" ones skipped
    assert all(w["kind"] == "mixed" for w in weeks[len(learn) : -2])
    assert exam.plan_weeks(skills, {}, date(2027, 6, 12), date(2027, 6, 11)) == []
    assert exam.mark(13, 20) == 6.5 and exam.mark(1, 3) == 3.25


async def test_exam_plan_and_mock(client):
    await setup(client)  # lớp 8: no exam plan
    assert (await client.get("/v1/exam/plan")).status_code == 404
    assert (await client.get("/v1/fun/today")).json()["exam_plan"] is False

    await login(client, "lop12@example.com")
    r = await client.post("/v1/profiles", json={"display_name": "An", "birth_year": 2009, "grade": 12})
    await client.post(f"/v1/profiles/{r.json()['id']}/activate")
    plan = (await client.get("/v1/exam/plan?subject=math")).json()
    assert plan["exam"]["name"] == "Kỳ thi tốt nghiệp THPT" and plan["scope"]["grades"] == [11, 12]
    assert plan["weeks"][0]["current"] and plan["weeks"][-1]["kind"] == "final"
    assert "physics" in plan["subjects"] and plan["mock"]["note"] == exam.NOTE
    assert (await client.get("/v1/exam/plan?subject=english")).status_code == 422

    mock = (await client.post("/v1/exam/mock", json={"subject": "math"})).json()
    questions, minutes = exam.MOCK["math"]
    assert len(mock["items"]) == questions and mock["minutes"] == minutes
    for item in mock["items"][:2]:
        await answer(client, item["id"])
    done = (await client.post(f"/v1/fun/runs/{mock['run']}/finish")).json()
    assert done["kind"] == "mock" and done["right"] == 2 and done["score"] == exam.mark(2, questions)
    assert done["reward"]["added"] == exam.MOCK_STARS
    plan = (await client.get("/v1/exam/plan?subject=math")).json()
    assert plan["mocks"][0]["score"] == done["score"]


async def test_weekly_email(client):
    p = await setup(client)
    for _ in range(3):
        await answer(client, (await ask(client))["id"])
    mailer.sent.clear()
    async with db_session.sessionmaker()() as db:
        user = await db.scalar(select(User).where(User.email == "me@example.com"))
        assert await weekly_mail.send_week(db, user)
        assert not await weekly_mail.send_week(db, user)  # once a week
        token = user.mail_token
    msg = mailer.sent[-1]
    text = msg.get_body(("plain",)).get_content()
    assert "Minh" in msg["Subject"] and "3 câu hỏi" in text and f"/phu-huynh/bao-cao/{p['id']}" in text
    assert token in msg["List-Unsubscribe"]

    r = await client.get(f"/v1/mail/weekly-off?t={token}")
    assert r.status_code == 200 and "Đã tắt" in r.text
    await client.post("/v1/profiles/deactivate")
    assert (await client.get("/v1/me/weekly-email")).json()["on"] is False
    assert (await client.put("/v1/me/weekly-email", json={"on": True})).json()["on"] is True


def test_quiet_week_line():
    lines = weekly_mail.child_lines(
        {"questions": 0, "chat": 0, "days": 0, "goal": None, "exam": None, "name": "Bé"}
    )
    assert lines[0] == "Tuần này con chưa luyện tập."
