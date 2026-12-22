"""The tutor leads: it opens a session itself and changes its explanation when the learner is stuck."""

import pytest

from app.chat import routes as chat_routes
from app.llm.routing import models
from app.orchestrator.coach import is_confused, opening_note, stuck_note, stuck_streak
from app.orchestrator.tutor import build_input
from tests.test_chat import parse_sse, start


@pytest.mark.parametrize(
    "text",
    [
        "mình không hiểu",
        "ko hiểu gì cả",
        "chưa hiểu bước 2",
        "khó quá",
        "chịu",
        "hả?",
        "?",
        "là sao ạ",
        "giải thích lại đi",
        "I don't get it",
    ],
)
def test_confused_messages(text):
    assert is_confused(text)


@pytest.mark.parametrize("text", ["13", "x = 2", "bằng 5 phải không", "cho mình bài khác", "hiểu rồi"])
def test_ordinary_messages(text):
    assert not is_confused(text)


def test_stuck_streak_counts_the_latest_run():
    assert stuck_streak(["giải giúp mình", "không hiểu", "vẫn chưa hiểu"]) == 2
    assert stuck_streak(["không hiểu", "à 13"]) == 0
    assert stuck_note(0) is None
    one, two, three = stuck_note(1), stuck_note(2), stuck_note(4)
    assert "ONE tiny question" in one
    assert "cách khác" in two
    assert "simpler problem" in three and "4 messages" in three


def test_opener_has_no_user_message():
    items = build_input("name: An", [], None, saver=False, note=opening_note(linked=False))
    assert [i["role"] for i in items] == ["developer", "developer"]
    assert "Speak first" in items[-1]["content"]
    assert "linked_question" in opening_note(linked=True)


async def test_tutor_opens_the_session_without_using_a_turn(client):
    conv = await start(client)
    before = (await client.get("/v1/budget")).json()["full_used"]
    r = await client.post(f"/v1/conversations/{conv}/start")
    assert r.status_code == 200
    events = parse_sse(r.text)
    assert events[0]["type"] == "start" and events[0]["user_message_id"] is None
    assert events[-1]["type"] == "done"
    text = "".join(e["text"] for e in events if e["type"] == "delta")
    # Written by the server (no AI): a greeting, what to work on, then the suggestions.
    assert text.startswith("Chào ") and "**" in text and "```suggest" in text
    detail = (await client.get(f"/v1/conversations/{conv}")).json()
    assert [m["role"] for m in detail["messages"]] == ["assistant"]
    assert (await client.get("/v1/budget")).json()["full_used"] == before
    # Only once: a session that has started is not opened again.
    assert (await client.post(f"/v1/conversations/{conv}/start")).status_code == 204


async def test_stuck_learner_gets_a_different_explanation(client, monkeypatch):
    seen = []
    real = chat_routes.run_turn

    def spy(**kw):
        seen.append((kw["note"], kw["model"].id))
        return real(**kw)

    monkeypatch.setattr(chat_routes, "run_turn", spy)
    conv = await start(client)
    for text in ["Lan có 8 quả, thêm 5 quả là mấy quả?", "mình không hiểu", "vẫn chưa hiểu"]:
        r = await client.post(f"/v1/conversations/{conv}/messages", json={"text": text})
        assert r.status_code == 200
    notes = [n for n, _ in seen]
    assert notes[0] is None
    assert "ONE tiny question" in notes[1]
    assert "cách khác" in notes[2]
    # Stuck twice in a row: the stronger model writes the new explanation, whatever the age.
    assert seen[2][1] == models()["strong"].id


def test_a_stuck_child_gets_the_strong_model_unless_saving():
    from app.llm.routing import choose_model

    kw = {"subject": "math", "text": "chưa hiểu", "age": 7}
    assert choose_model(tier="full", **kw).id == models()["cheap"].id
    assert choose_model(tier="full", stuck=True, **kw).id == models()["strong"].id
    assert choose_model(tier="saver", stuck=True, **kw).id == models()["cheap"].id
