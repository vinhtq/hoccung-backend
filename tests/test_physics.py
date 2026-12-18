"""Physics pack: answers with units (Pint), and practice / homework / reports per subject."""

import pytest

from app.learning.gen_physics import num, qty
from app.learning.grading import grade
from app.sci.units import dimension_name, parse_unit
from tests.conftest import learner, login
from tests.test_learning_api import key_of

SPEED = {"value": "12.5", "unit": "m/s"}


@pytest.mark.parametrize(
    "answer",
    ["12,5 m/s", "12.5 m/s", "v = 12,5 m/s", "45 km/h", "1,25.10^1 m/s", "1,25×10^1 m/s", "12,5 m/giây"],
)
def test_quantity_accepts_any_way_of_writing_the_right_value(answer):
    g = grade("quantity", SPEED, {}, answer)
    assert g["status"] == "graded" and g["correct"], (answer, g)


def test_quantity_feedback_names_the_mistake():
    missing = grade("quantity", SPEED, {}, "12,5")
    assert not missing["correct"] and missing["reason"] == "form" and missing["score"] == 0.5
    wrong_kind = grade("quantity", SPEED, {}, "12,5 N")
    assert wrong_kind["reason"] == "units" and "tốc độ" in wrong_kind["feedback"]
    not_converted = grade("quantity", SPEED, {}, "45 m/s")  # 45 km/h written as m/s
    assert not_converted["reason"] == "units" and "đổi đơn vị" in not_converted["feedback"]
    assert not grade("quantity", SPEED, {}, "12,6 m/s")["correct"]


def test_unreadable_unit_does_not_count_as_a_try():
    assert grade("quantity", SPEED, {}, "12,5 abc")["status"] == "invalid"
    assert grade("quantity", SPEED, {}, "nhanh")["status"] == "invalid"


def test_school_notation_for_numbers_and_units():
    assert grade("quantity", {"value": "2500", "unit": "N"}, {}, "2.500 N")["correct"]  # thousands dot
    assert grade("quantity", {"value": "2500", "unit": "N"}, {}, "2,5 kN")["correct"]
    assert grade("quantity", {"value": "0.0025", "unit": "A"}, {}, "2,5 mA")["correct"]
    assert grade("quantity", {"value": "4200", "unit": "J/kg.K"}, {}, "4200 J/(kg.K)")["correct"]
    assert str(parse_unit("kΩ")) == "kiloohm" and str(parse_unit("N/m2")) == "newton / meter ** 2"
    assert dimension_name("kWh") == "năng lượng"


def test_rounded_keys_carry_their_tolerance():
    import sympy as sp

    key, note = qty(sp.sqrt(1000), "m/s")
    assert note and key["display"] == "31,62 m/s"
    assert grade("quantity", key, {}, "31,62 m/s")["correct"]
    assert grade("quantity", key, {}, "31,6 m/s")["correct"]  # within 0,2 %: accepted
    assert grade("quantity", key, {}, "31,2 m/s")["correct"] is False
    key, note = qty(sp.Rational(6, 10**7), "N")
    assert not note and key["display"] == "6.10^-7 N"
    assert num(sp.Rational(5, 2)) == "2,5"


async def test_physics_practice_homework_progress_and_report(client):
    await login(client)
    profile = await learner(client)
    r = await client.get("/v1/learning/skills?subject=physics")
    assert r.status_code == 200 and r.json()["skills"][0]["code"].startswith("p6.")
    assert (await client.get("/v1/learning/skills?subject=history")).status_code == 404

    item = (await client.post("/v1/practice/next", json={"subject": "physics"})).json()
    assert item["subject"] == "physics" and item["kind"] == "quantity" and item["skill"].startswith("p")
    r = await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": await key_of(item["id"])})
    assert r.json()["correct"]

    hw = (await client.post("/v1/homework", json={"subject": "physics", "count": 4})).json()
    assert hw["subject"] == "physics" and all(i["subject"] == "physics" for i in hw["items"])
    focused = (await client.post("/v1/homework", json={"skill": "p9.ohm_law", "count": 3})).json()
    assert focused["subject"] == "physics"

    progress = (await client.get("/v1/learning/progress?subject=physics")).json()
    assert progress["subject"] == "physics"
    assert next(s for s in progress["skills"] if s["skill"] == item["skill"])["attempts"] == 1
    maths = (await client.get("/v1/learning/progress")).json()
    assert all(s["skill"].startswith("m") for s in maths["skills"])

    await client.post("/v1/profiles/deactivate")
    report = (await client.get(f"/v1/parent/profiles/{profile['id']}/report?subject=physics")).json()
    assert report["subject"] == "physics"
    assert [s["subject"] for s in report["subjects"]] == ["physics"]
    assert report["subjects"][0]["questions"] == 1
