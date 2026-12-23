"""Clock questions take a time ("8 giờ 15 phút", "8:15"), and every question tells the app which keys
its answer needs, so the keypad can always type the right answer."""

import pytest

from app.db.models import Item
from app.learning.grading import grade
from app.learning.routes import input_keys

QUARTER = {"hour": 8, "minute": 15, "display": "8 giờ 15 phút"}


@pytest.mark.parametrize("said", ["8 giờ 15 phút", "8 giờ 15", "8:15", "8h15", "20:15", "8 gio 15 phut"])
def test_a_time_is_read_in_the_usual_ways(said):
    assert grade("time", QUARTER, {}, said)["correct"]


def test_wrong_and_unreadable_times():
    assert grade("time", QUARTER, {}, "8 giờ")["correct"] is False
    assert grade("time", QUARTER, {}, "9:15")["correct"] is False
    assert grade("time", QUARTER, {}, "815")["status"] == "invalid"  # asks for the format, not "wrong"
    half = {"hour": 3, "minute": 30, "display": "3 giờ 30 phút"}
    assert grade("time", half, {}, "3 giờ rưỡi")["correct"]
    assert grade("time", {"hour": 7, "minute": 0, "display": "7 giờ"}, {}, "7")["correct"]


def test_keys_come_from_the_answer():
    def keys(kind, display, data=None):
        item = Item(
            kind=kind, prompt="", answer={"display": display}, data=data or {}, subject="math", skill="m2.x"
        )
        return [k["label"] for k in input_keys(item)]

    assert keys("time", "8 giờ 15 phút") == ["giờ", "phút", ":"]
    assert keys("number", "24") == []
    assert keys("number", "-3/4") == ["−", "/"]
    assert keys("number", "2,5") == [","]
    assert keys("quantity", "30 km", {"units": ["km", "m"]}) == ["km", "m"]
    assert keys("text", "xanh mướt") == []


async def test_clock_questions_in_practice_take_a_time(client):
    from tests.test_learning_api import setup

    await setup(client)
    seen = set()
    for _ in range(25):
        item = (await client.post("/v1/practice/next", json={"skill": "m2.clock"})).json()
        seen.add(item["kind"])
        if item["kind"] == "time":
            assert [k["label"] for k in item["keys"]] == ["giờ", "phút", ":"]
            assert item["figure"]["type"] == "clock"
    assert "time" in seen


def test_old_clock_questions_read_a_whole_time():
    from app.learning.grading import clock_as_number

    minutes = "Đồng hồ trong hình chỉ 8 giờ bao nhiêu phút?"
    assert clock_as_number(minutes, "8 giờ 15") == "15"
    assert clock_as_number(minutes, "8h15") == "15"
    assert clock_as_number(minutes, "8:15") == "15"
    assert clock_as_number(minutes, "15") == "15"
    hours = "Đồng hồ trong hình chỉ mấy giờ?"
    assert clock_as_number(hours, "7 giờ") == "7"
    assert clock_as_number(hours, "7 giờ 30") == "7 giờ 30"  # not an o'clock answer: left as written
    assert clock_as_number(hours, "abc") == "abc"
