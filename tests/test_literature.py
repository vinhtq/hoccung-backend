"""Ngữ văn pack: the content files hold together, typed answers, and the subject end to end."""

import pytest

from app.learning import gen_literature as gl
from app.learning.grading import grade
from app.learning.skills import get_graph
from tests.conftest import learner, login
from tests.test_learning_api import key_of


def test_bank_items_are_complete_and_point_at_real_passages():
    passages = gl.content()["passages"]
    skills = {s.code for s in get_graph("literature").skills}
    for it in gl.content()["bank"]:
        assert it["skill"] in skills and it["difficulty"] in (1, 2, 3), it
        assert it.get("passage") is None or it["passage"] in passages, it
        assert ("accept" in it) != ("answer" in it), it
        if "answer" in it:
            assert len(it["wrong"]) == 3 and it["answer"] not in it["wrong"], it
    for code in gl.BANK_SKILLS:
        assert {it["difficulty"] for it in gl.content()["bank"] if it["skill"] == code} == {1, 2, 3}, code


def test_every_poem_has_a_known_form():
    poems = [p for p in gl.content()["passages"].values() if p["form"] == "poem"]
    forms = {p["id"]: gl.poem_form(p["text"])[0] for p in poems}
    assert forms["qua_deo_ngang"] == "Thất ngôn bát cú Đường luật"
    assert forms["banh_troi_nuoc"] == "Thất ngôn tứ tuyệt Đường luật"
    assert forms["cong_cha"] == "Lục bát"
    assert forms["mua_dau_mua"] == "Thơ năm chữ"


def test_word_lists_have_one_answer_per_entry():
    w = gl.W()
    words = [x for ws in w["word_types"].values() for x in ws]
    assert len(words) == len(set(words))  # a word in two types would have two right answers
    struct = [x for k in ("từ đơn", "từ ghép", "từ láy") for x in w["word_structure"][k]]
    assert len(struct) == len(set(struct)) and not set(w["word_structure"]["traps"]) & set(struct)
    meanings = [e[1] for e in w["sino_vietnamese"]]
    assert len(meanings) == len(set(meanings))
    for right, wrong in (p for pairs in w["spelling"].values() for p in pairs):
        assert right != wrong


@pytest.mark.parametrize(
    ("answer", "correct", "reason"),
    [("thấp", True, "ok"), ("  Thấp. ", True, "ok"), ("thap", False, "form"), ("cao", False, "wrong")],
)
def test_typed_answers(answer, correct, reason):
    g = grade("text", {"accept": ["thấp"]}, {}, answer)
    assert g["correct"] is correct and g["reason"] == reason
    if reason == "form":
        assert g["score"] == 0.5 and "«thấp»" in g["feedback"]


def test_empty_typed_answer_does_not_count():
    assert grade("text", {"accept": ["thấp"]}, {}, " ... ")["status"] == "invalid"


async def test_literature_practice_shows_the_passage_and_explains_the_answer(client):
    await login(client)
    profile = await learner(client)
    item = (await client.post("/v1/practice/next", json={"skill": "v8.poem_reading"})).json()
    assert item["subject"] == "literature" and item["kind"] == "choice" and len(item["choices"]) == 4
    assert item["passage"]["title"] and item["passage"]["text"]
    key = await key_of(item["id"])
    r = (await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": key})).json()
    assert r["correct"] and r["solution"]["explain"]

    hw = (await client.post("/v1/homework", json={"subject": "literature", "count": 4})).json()
    assert hw["subject"] == "literature" and all(i["subject"] == "literature" for i in hw["items"])
    progress = (await client.get("/v1/learning/progress?subject=literature")).json()
    assert progress["subject"] == "literature"

    await client.post("/v1/profiles/deactivate")
    report = (await client.get(f"/v1/parent/profiles/{profile['id']}/report?subject=literature")).json()
    assert report["subject"] == "literature" and report["subjects"][0]["questions"] == 1
