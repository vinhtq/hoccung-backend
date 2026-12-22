"""Stars and stickers for right answers (app/learning/rewards.py): from practice, from chat (the server's
own check or the tutor's [correct] mark), one per question, a daily cap, and fun effects by school level."""

import json

from app.chat.routes import OffTopicCut
from app.db import session as db_session
from app.db.models import Profile
from app.learning import rewards as rw
from app.orchestrator.arith import answer_verdict
from tests.conftest import login
from tests.test_learning_api import key_of, setup
from tests.test_tutor_knows_learner import Scripted, sse_text


def sse_events(body: str) -> list[dict]:
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


async def answer(client, item_id: str, text: str | None = None) -> dict:
    text = text if text is not None else await key_of(item_id)
    return (await client.post(f"/v1/items/{item_id}/attempts", json={"answer": text})).json()


def test_correct_marker_is_cut_from_the_stream():
    cut = OffTopicCut()
    parts = [cut.feed(p) for p in ["[cor", "rect", "] Giỏi", " lắm!"]]
    assert "".join(parts) + cut.flush() == "Giỏi lắm!"
    assert cut.correct and not cut.off_topic
    cut = OffTopicCut()
    parts = [cut.feed(p) for p in ["[c", "] bước một"]]
    assert "".join(parts) + cut.flush() == "[c] bước một" and not cut.correct


def test_answer_verdict():
    assert answer_verdict("35", "Câu đầu tiên: Tính: $26 + 9$") is True
    assert answer_verdict("34", "Bạn tính 26 + 9 bằng mấy?") is False
    assert answer_verdict("con chưa hiểu", "Bạn tính 26 + 9 bằng mấy?") is None
    assert answer_verdict("35", "Bạn kể tên một con vật nhé?") is None


async def test_practice_gives_a_star_once_and_not_after_guessing(client):
    profile = await setup(client)
    assert profile["fun_effects"] is False and profile["stars"] == 0  # lớp 8: effects off by default

    item = (await client.post("/v1/practice/next", json={"skill": "m8.linear_equation"})).json()
    body = await answer(client, item["id"])
    assert body["correct"] and body["reward"]["stars"] == 1 and body["reward"]["fun"] is False
    assert body["reward"]["next_sticker_in"] == 9 and body["reward"]["sticker"] is None
    again = await answer(client, item["id"])
    assert again["reward"] is None  # one star per question

    item = (await client.post("/v1/practice/next", json={"skill": "m8.linear_equation"})).json()
    for guess in ["123456", "654321"]:
        assert (await answer(client, item["id"], guess))["reward"] is None
    third = await answer(client, item["id"])
    assert third["correct"] and third["reward"] is None  # right only on the third try: no star

    album = (await client.get("/v1/rewards")).json()
    assert album["stars"] == 1 and len(album["stickers"]) == len(rw.STICKERS)


async def test_stickers_every_ten_stars_and_a_daily_cap(client):
    profile = await setup(client)
    async with db_session.sessionmaker()() as db:
        p = await db.get(Profile, profile["id"])
        rewards = [await rw.award_star(db, p, "practice", f"item:{i}") for i in range(rw.DAILY_CAP + 5)]
        await db.commit()
    assert rewards[9]["sticker"]["id"] == rw.STICKERS[0][0] and rewards[9]["next_sticker_in"] == 10
    assert rewards[19]["sticker"]["id"] == rw.STICKERS[1][0]
    assert all(r is None for r in rewards[rw.DAILY_CAP :])
    album = (await client.get("/v1/rewards")).json()
    assert album["stars"] == rw.DAILY_CAP
    owned = {s["id"]: s["count"] for s in album["stickers"] if s["count"]}
    assert len(owned) == rw.DAILY_CAP // rw.STARS_PER_STICKER


async def test_fun_effects_by_school_level_and_a_parent_can_change_them(client):
    await login(client)
    r = await client.post("/v1/profiles", json={"display_name": "Bé", "birth_year": 2019, "grade": 2})
    small = r.json()
    assert small["fun_effects"] is True
    r = await client.post("/v1/profiles", json={"display_name": "Anh", "birth_year": 2012, "grade": 8})
    big = r.json()
    assert big["fun_effects"] is False
    r = await client.patch(f"/v1/profiles/{big['id']}", json={"fun_effects": True})
    assert r.status_code == 200 and r.json()["fun_effects"] is True
    r = await client.patch(f"/v1/profiles/{small['id']}", json={"fun_effects": False})
    assert r.json()["fun_effects"] is False


async def test_chat_stars_from_the_server_check_and_the_tutor_mark(client, monkeypatch):
    ai = Scripted(
        [
            "Bạn tính 26 + 9 bằng mấy?",
            "[correct] Chuẩn luôn! Thế 30 + 5 thì sao?",  # a wrong number marked [correct]: no star
            "[correct] Đúng rồi, con mèo có 4 chân! Còn con gà có mấy chân?",
            "Gần đúng rồi, bạn đếm lại nhé.",
        ]
    )
    monkeypatch.setattr("app.chat.routes.get_provider", lambda: ai)
    await setup(client)
    conv = (await client.post("/v1/conversations", json={"subject": "math"})).json()
    url = f"/v1/conversations/{conv['id']}/messages"
    await client.post(url, json={"text": "Cho mình một bài cộng"})

    quick = sse_events((await client.post(url, json={"text": "35"})).text)  # right: the server answers
    reward = next(e for e in quick if e["type"] == "reward")
    assert reward["stars"] == 1 and ai.calls == 1

    wrong = await client.post(url, json={"text": "1"})  # wrong answer to the quick reply's new sum
    assert not any(e["type"] == "reward" for e in sse_events(wrong.text))
    assert sse_text(wrong.text).startswith("Chuẩn luôn!")

    marked = sse_events((await client.post(url, json={"text": "con mèo có 4 chân"})).text)
    assert next(e for e in marked if e["type"] == "reward")["stars"] == 2

    plain = sse_events((await client.post(url, json={"text": "2 chân"})).text)
    assert not any(e["type"] == "reward" for e in plain)

    msgs = (await client.get(f"/v1/conversations/{conv['id']}")).json()["messages"]
    assert not any("[correct]" in m["content"] for m in msgs)
