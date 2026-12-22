import json
import random

from app.orchestrator.faq import find_fact, load_facts
from app.orchestrator.quick import quick_reply
from tests.conftest import learner, login


def q(text, last=None, **kw):
    return quick_reply("math", text, last, rng=random.Random(1), **kw)


def test_plain_sums_are_worked_out_with_a_new_one_to_try():
    r = q("15 + 27 bằng bao nhiêu?")
    assert r.startswith("**15 + 27 = 42**") and "viết **2** nhớ 1" in r and "= ?**" in r and "```suggest" in r
    assert "= 3** dư **2**" in q("17 : 5 bằng mấy?")
    assert q("71 - 38 bằng mấy").startswith("**71 − 38 = 33**")


def test_the_right_answer_gets_praise_and_a_similar_sum_a_wrong_one_goes_to_the_ai():
    assert "**71 − 38 = 33**" in q("33", "Bạn tính **71 - 38** bằng mấy nhé?")
    assert q("43", "Bạn tính **71 - 38** bằng mấy nhé?") is None
    assert q("10", "Ví dụ 9 + 1 = 10 đó.") is None  # not a question


def test_everything_else_goes_to_the_ai():
    for text in ["mình chưa hiểu", "ok", "15 + 27 + 3 bằng mấy", "2x + 3 = 7", "có 15 quả cam thêm 27 quả"]:
        assert q(text, "Mình làm bài nhé?") is None, text
    assert q("15 + 27 bằng mấy", linked_question=True) is None
    assert quick_reply("physics", "15 + 27 bằng mấy", None) is None
    assert q("cảm ơn bạn nhé").startswith("Không có gì")


def test_facts_match_only_the_same_question():
    assert {f.id for f in load_facts()} >= {"sun_rise_set", "whale_breathes"}
    assert find_fact("mặt trời mọc hướng nào?", "math", 2).id == "sun_rise_set"
    assert find_fact("mat troi moc huong nao", "literature", 3).id == "sun_rise_set"
    assert find_fact("cá voi thở bằng gì ạ", "math", 2).id == "whale_breathes"
    assert find_fact("tại sao cá voi thở bằng phổi", "math", 2) is None
    assert find_fact("công thức hoá học của nước", "math", 2) is None  # grade 7+
    assert find_fact("công thức hoá học của nước", "chemistry", 8).id == "water_formula"


async def test_a_quick_reply_uses_no_ai_turn(client):
    await login(client)
    await learner(client)
    before = (await client.get("/v1/budget")).json()["full_used"]
    conv = (await client.post("/v1/conversations", json={"subject": "math"})).json()
    r = await client.post(
        f"/v1/conversations/{conv['id']}/messages", json={"text": "mặt trời mọc hướng nào?"}
    )
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    text = "".join(e["text"] for e in events if e["type"] == "delta")
    assert "hướng Đông" in text and events[-1]["type"] == "done"
    assert events[-1]["budget"]["full_used"] == before


def test_latex_sums_from_the_opener_are_understood():
    opener = "Chào! Hôm nay mình học tiếp phần **Nhân** nhé.\n\nCâu đầu tiên: Tính: $33 \\times 2$"
    assert "**33 × 2 = 66**" in q("66", opener)
    assert q("60", opener) is None  # wrong: the AI explains
    assert q("10", "Ví dụ 9 + 1 = 10 đó.") is None
