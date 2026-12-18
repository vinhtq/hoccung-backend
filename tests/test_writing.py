"""Ngữ văn writing practice: tasks, checks without AI, feedback validation, and the API."""

import json

import pytest

from app.learning import writing as wr
from app.llm.base import StepDone, Usage
from tests.conftest import learner, login

PARAGRAPH = (
    "Theo em, học sinh có thể dùng điện thoại thông minh nhưng cần biết cách dùng. "
    "Điện thoại giúp chúng em tra cứu bài học, xem tin tức và liên lạc với bố mẹ khi cần. "
    "Ví dụ, bạn Lan lớp em hay dùng điện thoại để nghe bài đọc tiếng Anh mỗi tối. "
    "Tuy vậy, nếu dùng quá nhiều, chúng ta dễ mất ngủ, xao nhãng việc học và ít trò chuyện với gia đình. "
    "Có bạn chơi trò chơi đến khuya nên sáng hôm sau ngủ gật trong lớp. "
    "Vì thế, mỗi bạn nên tự đặt giờ dùng điện thoại, tắt máy trong giờ học và trước khi đi ngủ. "
    "Bố mẹ và thầy cô cũng có thể cùng chúng em lập ra những quy định hợp lí. "
    "Khi biết dùng đúng cách, điện thoại sẽ là người bạn có ích chứ không phải là thứ làm hại chúng ta. "
    "Em nghĩ đó là việc mỗi học sinh cần tập từ bây giờ, kể cả em vào dịp sinh nhựt vừa rồi."
)


def test_tasks_load_with_real_checklists_and_passages():
    tasks = wr.tasks()
    assert len(tasks) >= 15
    for t in tasks.values():
        assert [c["id"] for c in t.checklist] == ["y", "bo_cuc", "dan_chung", "dien_dat"]
        assert t.out()["passage"] is None or t.out()["passage"]["text"]
    covered = {g for t in tasks.values() for g in range(t.grades[0], t.grades[1] + 1)}
    assert covered == set(range(2, 13))


def test_word_count_and_checks():
    assert wr.count_words("Hôm nay, em đi học — rất vui!") == 7
    task = wr.tasks()["w7.dien_thoai"]
    found = wr.checks(task, "Một đoạn.\nHai đoạn.")
    assert found["paragraphs"] == 2 and len(found["notes"]) == 2
    assert wr.checks(task, PARAGRAPH)["notes"] == []
    essay = wr.tasks()["w9.biet_on"]
    assert any("ba phần" in n for n in wr.checks(essay, PARAGRAPH)["notes"])
    assert wr.too_short(task, 20) and not wr.too_short(task, 60)


def _fb(**over) -> dict:
    fb = {
        "criteria": [
            {"id": i, "level": "dat", "comment": "Tốt.", "question": ""}
            for i in ("y", "bo_cuc", "dan_chung", "dien_dat")
        ],
        "strength": "Rõ ý.",
        "next_step": "Thêm ví dụ.",
        "spelling": [{"wrong": "sinh nhựt", "right": "sinh nhật"}, {"wrong": "không có", "right": "x"}],
    }
    return fb | over


def test_clean_feedback_keeps_only_spelling_from_the_text():
    task = wr.tasks()["w7.dien_thoai"]
    fb = wr.clean_feedback(task, json.dumps(_fb()), PARAGRAPH)
    assert fb["spelling"] == [{"wrong": "sinh nhựt", "right": "sinh nhật"}]
    assert [c["id"] for c in fb["criteria"]] == ["y", "bo_cuc", "dan_chung", "dien_dat"]


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        json.dumps(_fb(criteria=[])),
        json.dumps(_fb(strength="")),
        json.dumps(_fb(next_step="x" * 400)),  # a rewritten essay does not fit
        json.dumps(
            _fb(
                criteria=[
                    {"id": i, "level": "tot", "comment": "a", "question": ""}
                    for i in ("y", "bo_cuc", "dan_chung", "dien_dat")
                ]
            )
        ),
    ],
)
def test_clean_feedback_rejects_bad_replies(bad):
    with pytest.raises(wr.BadFeedback):
        wr.clean_feedback(wr.tasks()["w7.dien_thoai"], bad, PARAGRAPH)


async def _turns(client) -> int:
    return (await client.get("/v1/budget")).json()["full_used"]


async def test_writing_flow(client):
    await login(client)
    await learner(client)  # lớp 8

    r = await client.get("/v1/writing/tasks")
    assert r.status_code == 200
    body = r.json()
    assert body["grade"] == 8
    ids = {t["id"] for t in body["tasks"]}
    assert {"w7.dien_thoai", "w8.banh_troi"} <= ids and "w2.do_choi" not in ids
    banh = next(t for t in body["tasks"] if t["id"] == "w8.banh_troi")
    assert banh["passage"]["title"] == "Bánh trôi nước" and len(banh["checklist"]) == 4
    assert len((await client.get("/v1/writing/tasks?all_grades=true")).json()["tasks"]) == len(wr.tasks())

    # Too short: sent back without spending an AI turn.
    r = await client.post("/v1/writing", json={"task_id": "w7.dien_thoai", "text": "Điện thoại tốt."})
    assert r.status_code == 422 and r.json()["detail"] == "writing_too_short"
    assert await _turns(client) == 0
    r = await client.post("/v1/writing", json={"task_id": "nope", "text": PARAGRAPH})
    assert r.status_code == 404

    r = await client.post("/v1/writing", json={"task_id": "w7.dien_thoai", "text": PARAGRAPH})
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["version"] == 1 and first["word_count"] == wr.count_words(PARAGRAPH)
    assert [c["id"] for c in first["feedback"]["criteria"]] == ["y", "bo_cuc", "dan_chung", "dien_dat"]
    assert first["feedback"]["spelling"] == [{"wrong": "sinh nhựt", "right": "sinh nhật"}]
    assert first["budget"]["full_used"] == 1

    # A revision must change the text, and links to the version it improves.
    r = await client.post(
        "/v1/writing", json={"task_id": "w7.dien_thoai", "text": PARAGRAPH, "parent_id": first["id"]}
    )
    assert r.status_code == 422 and r.json()["detail"] == "writing_unchanged"
    fixed = PARAGRAPH.replace("sinh nhựt", "sinh nhật")
    r = await client.post(
        "/v1/writing", json={"task_id": "w7.dien_thoai", "text": fixed, "parent_id": first["id"]}
    )
    second = r.json()
    assert r.status_code == 201 and second["version"] == 2 and second["parent_id"] == first["id"]
    assert second["feedback"]["spelling"] == []
    assert await _turns(client) == 2

    listed = (await client.get("/v1/writing?task_id=w7.dien_thoai")).json()
    assert [w["version"] for w in listed] == [2, 1] and "text" not in listed[0]
    assert (await client.get(f"/v1/writing/{first['id']}")).json()["text"] == PARAGRAPH
    latest = next(
        t for t in (await client.get("/v1/writing/tasks")).json()["tasks"] if t["id"] == "w7.dien_thoai"
    )
    assert latest["latest"]["version"] == 2
    assert (await client.post(f"/v1/writing/{second['id']}/report")).json() == {"ok": True}

    # Writing never touches skill mastery.
    prog = (await client.get("/v1/learning/progress?subject=literature")).json()
    assert all(s["attempts"] == 0 for s in prog["skills"])


async def test_another_learner_cannot_read_a_writing(client):
    await login(client)
    await learner(client)
    w = (await client.post("/v1/writing", json={"task_id": "w7.dien_thoai", "text": PARAGRAPH})).json()
    await client.post("/v1/auth/logout")
    await login(client, "other@example.com")
    await learner(client)
    assert (await client.get(f"/v1/writing/{w['id']}")).status_code == 404


async def test_bad_ai_reply_is_retried_then_not_charged(client, monkeypatch):
    await login(client)
    await learner(client)
    calls = []

    async def broken(self, *args, **kwargs):
        calls.append(1)
        yield StepDone(response_id="x", text='{"criteria": []}', usage=Usage(input=10, output=10))

    monkeypatch.setattr("app.llm.fake_provider.FakeProvider.step", broken)
    r = await client.post("/v1/writing", json={"task_id": "w7.dien_thoai", "text": PARAGRAPH})
    assert r.status_code == 503 and r.json()["detail"] == "ai_unavailable"
    assert len(calls) == 2
    assert await _turns(client) == 0


async def test_parent_report_lists_writing_without_the_text(client):
    await login(client)
    profile = await learner(client)
    await client.post("/v1/writing", json={"task_id": "w7.dien_thoai", "text": PARAGRAPH})
    await client.post("/v1/profiles/deactivate")
    report = (await client.get(f"/v1/parent/profiles/{profile['id']}/report?subject=literature")).json()
    [line] = report["writings"]
    assert line["title"] == "Học sinh và điện thoại" and line["version"] == 1
    assert [x["name"] for x in line["levels"]] == ["Luận điểm", "Lập luận", "Lí lẽ và dẫn chứng", "Diễn đạt"]
    assert "text" not in line
