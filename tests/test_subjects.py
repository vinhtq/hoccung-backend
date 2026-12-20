from app.learning.subjects import school_level, subjects_for
from tests.conftest import login


def test_subjects_by_grade():
    assert subjects_for(2, 2019) == ["math", "english", "literature"]
    assert subjects_for(5, 2016) == ["math", "english", "literature"]
    assert subjects_for(6, 2015) == ["math", "physics", "chemistry", "english", "literature", "programming"]
    # No grade: estimated from the birth year; adults get everything.
    assert subjects_for(None, 2019) == ["math", "english", "literature"]
    assert len(subjects_for(None, 1985)) == 6
    assert school_level(2, 2019) == "primary"
    assert school_level(7, 2014) == "lower_secondary"
    assert school_level(None, 1985) == "upper_secondary"


async def kid(client) -> dict:
    await login(client)
    r = await client.post("/v1/profiles", json={"display_name": "Ninh", "birth_year": 2019, "grade": 2})
    assert r.status_code == 201, r.text
    profile = r.json()
    r = await client.post(f"/v1/profiles/{profile['id']}/activate")
    assert r.status_code == 200
    return profile


async def test_profile_lists_its_subjects_and_the_api_refuses_others(client):
    profile = await kid(client)
    assert profile["subjects"] == ["math", "english", "literature"]
    assert profile["school_level"] == "primary"

    r = await client.post("/v1/conversations", json={"subject": "physics"})
    assert r.status_code == 403
    assert r.json()["detail"] == "subject_not_for_grade"
    r = await client.post("/v1/conversations", json={"subject": "math"})
    assert r.status_code == 201

    r = await client.post("/v1/practice/next", json={"subject": "chemistry"})
    assert r.status_code == 403
    r = await client.post("/v1/homework", json={"subject": "physics", "count": 3})
    assert r.status_code == 403
