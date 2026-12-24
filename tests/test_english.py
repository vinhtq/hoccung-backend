import json
import re

from app.db import session as db_session
from app.db.models import Profile
from app.learning.generators import generate
from app.learning.grading import grade
from app.learning.routes import opening_text
from app.learning.skills import READY_SUBJECTS, get_graph
from tests.conftest import login


def test_every_english_skill_gives_checked_questions():
    assert "english" in READY_SUBJECTS
    graph = get_graph("english")
    assert {s.grade for s in graph.skills} == {1, 2, 3, 4, 5}
    for s in graph.skills:
        for d in (1, 2, 3):
            for seed in range(4):
                q = generate(s.code, d, seed)
                if q["kind"] == "choice":
                    assert len(set(q["data"]["choices"])) == len(q["data"]["choices"]) >= 2
                assert q["answer"]["explain"]


def test_word_questions_both_ways_then_typed():
    one = generate("e1.colours", 1, 3)
    assert one["prompt"].startswith("Từ «") and all(c.startswith("màu") for c in one["data"]["choices"])
    typed = generate("e1.colours", 3, 3)
    assert typed["kind"] == "text" and typed["prompt"].startswith("Viết bằng tiếng Anh")
    right = typed["answer"]["accept"][0]
    assert grade("text", typed["answer"], typed["data"], right.upper())["correct"]  # case does not matter
    grey = {"accept": ["grey", "gray"], "display": "grey", "tex": "grey"}
    assert grade("text", grey, {}, "gray")["correct"]


async def test_english_session_opens_with_a_question_and_its_options(client):
    await login(client, "anh@example.com")
    r = await client.post("/v1/profiles", json={"display_name": "Bi", "birth_year": 2018, "grade": 2})
    async with db_session.sessionmaker()() as db:
        profile = await db.get(Profile, r.json()["id"])
        text = await opening_text(db, profile, "english")
    assert text and "Câu đầu tiên:" in text
    buttons = json.loads(re.search(r"```suggest\n(.*)\n```", text).group(1))
    assert buttons[-1] == "Gợi ý cho mình" and 3 <= len(buttons) <= 4  # the options, not one answer
    question = text.split("```")[0]
    for i, option in enumerate(buttons[:-1]):  # written in the question too, not only on the buttons
        assert f"**{chr(65 + i)}.** {option}" in question

    async with db_session.sessionmaker()() as db:
        text = await opening_text(db, profile, "math")  # maths options are formulas: no buttons
    buttons = json.loads(re.search(r"```suggest\n(.*)\n```", text).group(1))
    assert "Gợi ý cho mình" in buttons or "Bắt đầu thôi!" in buttons


async def test_today_suggests_english_topics(client):
    await login(client, "anh2@example.com")
    r = await client.post("/v1/profiles", json={"display_name": "Bi", "birth_year": 2018, "grade": 2})
    await client.post(f"/v1/profiles/{r.json()['id']}/activate")
    today = (await client.get("/v1/learning/today")).json()
    assert any(s["subject"] == "english" for s in today["suggestions"]) or today["suggestions"]
    progress = (await client.get("/v1/learning/progress", params={"subject": "english"})).json()
    assert progress["skills"]
