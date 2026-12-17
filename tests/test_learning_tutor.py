from app.llm.fake_provider import FakeProvider
from tests.test_learning_api import key_of, setup


class Recorder(FakeProvider):
    """The fake tutor, keeping the LEARNER PROFILE block of each turn."""

    def __init__(self):
        super().__init__()
        self.blocks: list[str] = []

    async def step(self, model, instructions, tools, input_items=None, **kw):
        if input_items:
            self.blocks.append(input_items[0]["content"])
        async for event in super().step(model, instructions, tools, input_items=input_items, **kw):
            yield event


async def ask(client, item_id, recorder, text="Mình sai ở đâu?"):
    r = await client.post(f"/v1/items/{item_id}/ask")
    assert r.status_code == 201, r.text
    conv = r.json()
    assert conv["item_id"] == item_id and conv["title"].startswith("Hỏi về:")
    r = await client.post(f"/v1/conversations/{conv['id']}/messages", json={"text": text})
    assert r.status_code == 200
    return recorder.blocks[-1]


async def test_tutor_sees_the_question_but_not_an_unrevealed_homework_answer(client, monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr("app.chat.routes.get_provider", lambda: recorder)
    await setup(client)
    hw = (await client.post("/v1/homework", json={"count": 3, "skill": "m8.linear_equation"})).json()
    item = hw["items"][0]
    await client.post(
        f"/v1/items/{item['id']}/attempts",
        json={"answer": "x = 999", "steps": ["x = 999"]},
    )

    block = await ask(client, item["id"], recorder)
    assert "linked_question_is_homework: yes" in block
    assert "answer_revealed: no" in block
    assert "correct_answer" not in block
    assert '"answer": "x = 999"' in block
    assert "linked_question_skill: Phương trình bậc nhất một ẩn" in block

    await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": await key_of(item["id"])})
    block = await ask(client, item["id"], recorder, "Giải thích lại giúp mình")
    assert "answer_revealed: yes" in block and "correct_answer: x = " in block


async def test_tutor_sees_weak_skills(client, monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr("app.chat.routes.get_provider", lambda: recorder)
    await setup(client)
    for _ in range(3):
        item = (await client.post("/v1/practice/next", json={"skill": "m6.gcd_lcm"})).json()
        await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": "1"})
    conv = (await client.post("/v1/conversations", json={"subject": "math"})).json()
    await client.post(f"/v1/conversations/{conv['id']}/messages", json={"text": "chào"})
    assert "weak_skills: Ước chung lớn nhất, bội chung nhỏ nhất" in recorder.blocks[-1]


async def test_cannot_ask_about_someone_elses_item(client):
    await setup(client)
    item = (await client.post("/v1/practice/next", json={"skill": "m6.powers"})).json()
    await client.post("/v1/auth/logout")
    await setup(client, "other@example.com")
    assert (await client.post(f"/v1/items/{item['id']}/ask")).status_code == 404
