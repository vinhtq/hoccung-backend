import json
import re

from app.db import session as db_session
from app.db.models import Profile
from app.learning.routes import opening_text
from tests.conftest import login


def blocks(text: str, name: str) -> list:
    return [json.loads(m) for m in re.findall(rf"```{name}\n(.*?)\n```", text, re.S)]


async def test_secondary_sessions_open_problem_first_with_a_goal(client):
    await login(client, "mo@example.com")
    r = await client.post("/v1/profiles", json={"display_name": "Vinh", "birth_year": 2009, "grade": 11})
    async with db_session.sessionmaker()() as db:
        profile = await db.get(Profile, r.json()["id"])
        text = await opening_text(db, profile, "physics")
    assert text and "Câu đầu tiên" not in text and "tình huống thực tế" in text
    (goal,) = blocks(text, "goal")
    assert goal["steps"] == 3 and goal["done"] == 0 and goal["title"]
    (suggest,) = blocks(text, "suggest")
    assert suggest[:2] == ["Bắt đầu thôi!", "Cho mình bài tập luôn"]


async def test_primary_maths_still_opens_with_a_question_and_a_goal(client):
    await login(client, "mo2@example.com")
    r = await client.post("/v1/profiles", json={"display_name": "Bi", "birth_year": 2018, "grade": 2})
    async with db_session.sessionmaker()() as db:
        profile = await db.get(Profile, r.json()["id"])
        text = await opening_text(db, profile, "math")
    assert text and blocks(text, "goal")
