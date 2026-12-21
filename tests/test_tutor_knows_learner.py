"""The tutor knows the learner (mistakes, notes, focused homework), stays on the subject, and the
chat start screen suggests what to do today."""

import json

from app.chat.routes import OffTopicCut, tool_context
from app.llm.base import StepDone, TextDelta, ToolCall, Usage
from app.llm.fake_provider import FakeProvider
from tests.test_learning_api import setup
from tests.test_learning_tutor import Recorder


class Scripted(FakeProvider):
    """Answers each turn with the next scripted reply (text, or a tool call then text)."""

    def __init__(self, replies: list):
        super().__init__()
        self.replies = replies
        self.calls = 0

    async def step(self, model, instructions, tools, input_items=None, previous_response_id=None, **kw):
        usage = Usage(input=10, cached=0, output=5)
        if previous_response_id:  # after a tool call: the text part of the reply
            text = self.replies.pop(0)
            yield TextDelta(text)
            yield StepDone(response_id="r2", text=text, usage=usage)
            return
        self.calls += 1
        reply = self.replies.pop(0)
        if isinstance(reply, ToolCall):
            yield StepDone(response_id="r1", text="", tool_calls=[reply], usage=usage)
            return
        for i in range(0, len(reply), 3):  # stream in small pieces, like the real model
            yield TextDelta(reply[i : i + 3])
        yield StepDone(response_id="r1", text=reply, usage=usage)


def sse_text(body: str) -> str:
    out = ""
    for line in body.splitlines():
        if line.startswith("data: "):
            e = json.loads(line[6:])
            if e["type"] == "delta":
                out += e["text"]
    return out


def test_off_topic_marker_is_cut_from_the_stream():
    cut = OffTopicCut()
    parts = [cut.feed(p) for p in ["[off", "_top", "ic] Mình", " chỉ học Toán"]]
    assert "".join(parts) + cut.flush() == "Mình chỉ học Toán"
    assert cut.off_topic
    cut = OffTopicCut()
    parts = [cut.feed(p) for p in ["[1", "] bước một"]]
    assert "".join(parts) + cut.flush() == "[1] bước một" and not cut.off_topic


async def test_off_topic_twice_then_a_canned_reply_without_the_ai(client, monkeypatch):
    off = "[off_topic] Mình chỉ cùng bạn luyện Toán thôi nhé!"
    ai = Scripted([off, off, "Đúng rồi, 2 + 2 = 4."])
    monkeypatch.setattr("app.chat.routes.get_provider", lambda: ai)
    await setup(client)
    conv = (await client.post("/v1/conversations", json={"subject": "math"})).json()
    url = f"/v1/conversations/{conv['id']}/messages"

    r1 = await client.post(url, json={"text": "Kể chuyện cười đi"})
    assert sse_text(r1.text) == "Mình chỉ cùng bạn luyện Toán thôi nhé!"
    await client.post(url, json={"text": "Chơi game không?"})
    r3 = await client.post(url, json={"text": "Bạn thích phim gì?"})
    assert "chỉ cùng bạn luyện học môn Toán" in sse_text(r3.text)
    assert ai.calls == 2  # the third answer did not call the AI
    await client.post(url, json={"text": "Có 2 bạn, thêm 2 bạn nữa là mấy bạn?"})
    assert ai.calls == 3  # and the next message goes to the AI again

    msgs = (await client.get(f"/v1/conversations/{conv['id']}")).json()["messages"]
    assert not any("[off_topic]" in m["content"] for m in msgs)


async def test_tutor_sees_recent_mistakes_and_its_notes(client, monkeypatch):
    remember = ToolCall("c1", "remember", json.dumps({"kind": "interest", "note": "Thích bóng đá"}))
    ai = Scripted([remember, "Mình nhớ rồi!"])
    monkeypatch.setattr("app.chat.routes.get_provider", lambda: ai)
    await setup(client)
    for _ in range(3):
        item = (await client.post("/v1/practice/next", json={"skill": "m6.gcd_lcm"})).json()
        await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": "1"})
    conv = (await client.post("/v1/conversations", json={"subject": "math"})).json()
    await client.post(f"/v1/conversations/{conv['id']}/messages", json={"text": "Mình thích bóng đá"})

    recorder = Recorder()
    monkeypatch.setattr("app.chat.routes.get_provider", lambda: recorder)
    await client.post(f"/v1/conversations/{conv['id']}/messages", json={"text": "Học tiếp nhé"})
    block = recorder.blocks[-1]
    assert "weak_skills: Ước chung lớn nhất, bội chung nhỏ nhất [m6.gcd_lcm] (0/3 đúng)" in block
    assert 'recent_mistakes: [{"skill": "Ước chung lớn nhất, bội chung nhỏ nhất", "answer": "1"' in block
    assert "interest: Thích bóng đá" in block


async def test_tutor_makes_focused_homework_within_limits(client, monkeypatch):
    await setup(client, "hw@example.com")
    me = (await client.get("/v1/me")).json()
    ctx = tool_context(me["active_profile_id"], "math")
    assert (await ctx.make_homework("m6.gcd_lcm", 5)).startswith("ok: homework «Bài tập: Ước chung")
    assert "tool error" in await ctx.make_homework("p8.density", 5)  # not this subject
    for _ in range(2):
        await ctx.make_homework("m6.powers", 3)
    assert (await ctx.make_homework("m6.powers", 3)).startswith("not created")
    homework = (await client.get("/v1/homework")).json()
    assert len(homework) == 3 and homework[0]["created_by"] == "tutor"


async def test_today_suggests_homework_weak_skills_and_the_next_topic(client):
    await setup(client)  # born 2012
    fresh = (await client.get("/v1/learning/today")).json()
    assert fresh["returning"] is False
    assert {s["kind"] for s in fresh["suggestions"]} == {"current"}

    for _ in range(3):
        item = (await client.post("/v1/practice/next", json={"skill": "m6.gcd_lcm"})).json()
        await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": "1"})
    await client.post("/v1/homework", json={"count": 3, "skill": "m6.powers"})
    today = (await client.get("/v1/learning/today")).json()
    assert today["returning"] is True
    kinds = [s["kind"] for s in today["suggestions"]]
    assert kinds[0] == "homework" and "weak" in kinds
    weak = next(s for s in today["suggestions"] if s["kind"] == "weak")
    assert weak["skill"] == "m6.gcd_lcm" and "Ước chung" in weak["prompt"]
    assert len(kinds) <= 4


async def test_parent_sees_and_deletes_the_tutors_notes(client):
    await setup(client, "notes@example.com")
    me = (await client.get("/v1/me")).json()
    pid = me["active_profile_id"]
    ctx = tool_context(pid, "math")
    await ctx.remember("mistake", "Hay quên nhớ 1 khi cộng")
    await ctx.remember("interest", "Thích khủng long")
    await client.post("/v1/profiles/deactivate")  # the parent area
    notes = (await client.get(f"/v1/parent/profiles/{pid}/notes")).json()
    assert [n["text"] for n in notes] == ["Hay quên nhớ 1 khi cộng", "Thích khủng long"]
    left = (await client.delete(f"/v1/parent/profiles/{pid}/notes/0")).json()
    assert [n["text"] for n in left] == ["Thích khủng long"]
    assert (await client.delete(f"/v1/parent/profiles/{pid}/notes/5")).status_code == 404
