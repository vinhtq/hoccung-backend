"""Chemistry pack: formulas, balanced equations, chemistry units, and the subject end to end."""

import pytest

from app.learning import gen_chemistry as gc
from app.learning.grading import grade
from tests.conftest import learner, login
from tests.test_learning_api import key_of


def test_formulas_parse_and_display():
    assert gc.counts("Fe2(SO4)3") == {"Fe": 2, "S": 3, "O": 12}
    assert gc.counts("CuSO4.5H2O") == {"Cu": 1, "S": 1, "O": 9, "H": 10}
    assert gc.M("(C17H35COO)3C3H5") == 890
    assert gc.M("BaCl2") == 208  # Cl = 35,5
    assert gc.f("Al2(SO4)3") == "Al₂(SO₄)₃" and gc.f("CuSO4.5H2O") == "CuSO₄·5H₂O"
    assert gc.ion("SO4", -2) == "SO₄²⁻" and gc.ion("NH4", 1) == "NH₄⁺"


def test_every_equation_in_the_banks_is_balanced():
    for e in gc.REACTIONS + gc.LIMITING + [r for r, _ in gc.REDOX]:
        assert gc.is_balanced(e), gc.eq_text(e)


def test_oxidation_numbers_follow_the_rules():
    assert gc.ox_number("KMnO4", 0, "Mn") == 7
    assert gc.ox_number("K2Cr2O7", 0, "Cr") == 6
    assert gc.ox_number("NH4", 1, "N") == -3
    assert gc.ox_number("Na2S2O3", 0, "S") == 2


@pytest.mark.parametrize(
    ("key", "answer", "ok"),
    [
        ({"value": "0.5", "unit": "M"}, "0,5 mol/L", True),
        ({"value": "0.5", "unit": "M"}, "0,5 mol/lít", True),
        ({"value": "0.25", "unit": "L"}, "250 mL", True),
        ({"value": "2.479", "unit": "L"}, "2,479 lít", True),
        ({"value": "44", "unit": "amu"}, "44 đvC", True),
        ({"value": "12.5", "unit": "%"}, "12,5%", True),
        ({"value": "56", "unit": "g/mol"}, "56 g/mol", True),
        ({"value": "3.2", "unit": "g"}, "3,2 gam", True),
        ({"value": "6022/1000*10**(23)", "unit": "nguyên tử"}, "6,022.10^23 nguyên tử", True),
        ({"value": "6022/1000*10**(23)", "unit": "nguyên tử"}, "6,02.10^23", False),  # unit missing
    ],
)
def test_chemistry_units(key, answer, ok):
    g = grade("quantity", key, {}, answer)
    assert g["status"] == "graded" and g["correct"] is ok, (answer, g)


def test_wrong_kind_of_unit_is_named():
    g = grade("quantity", {"value": "0.5", "unit": "M"}, {}, "0,5 mol")
    assert g["reason"] == "units" and "nồng độ mol" in g["feedback"]
    g = grade("quantity", {"value": "0.2", "unit": "mol"}, {}, "0,2 g")
    assert g["reason"] == "units" and "lượng chất" in g["feedback"]


def test_generators_keep_exact_numbers():
    with pytest.raises(TypeError):
        gc.numeric("?", 0.5, "")


async def test_chemistry_practice_homework_and_report(client):
    await login(client)
    profile = await learner(client)
    r = await client.get("/v1/learning/skills?subject=chemistry")
    assert r.status_code == 200 and r.json()["skills"][0]["code"].startswith("c7.")

    item = (await client.post("/v1/practice/next", json={"subject": "chemistry"})).json()
    assert item["subject"] == "chemistry" and item["skill"].startswith("c")
    r = await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": await key_of(item["id"])})
    assert r.json()["correct"]

    hw = (await client.post("/v1/homework", json={"subject": "chemistry", "count": 4})).json()
    assert hw["subject"] == "chemistry" and all(i["subject"] == "chemistry" for i in hw["items"])
    focused = (await client.post("/v1/homework", json={"skill": "c8.molar_concentration", "count": 3})).json()
    assert focused["subject"] == "chemistry"

    progress = (await client.get("/v1/learning/progress?subject=chemistry")).json()
    assert progress["subject"] == "chemistry"

    await client.post("/v1/profiles/deactivate")
    report = (await client.get(f"/v1/parent/profiles/{profile['id']}/report?subject=chemistry")).json()
    assert report["subject"] == "chemistry"
    assert [s["subject"] for s in report["subjects"]] == ["chemistry"]
