from datetime import UTC, datetime

from app.learning import books as bk


def at(y: int, m: int, d: int) -> datetime:
    return datetime(y, m, d, 9, tzinfo=UTC)


def test_school_week_follows_the_calendar_and_skips_tet():
    assert bk.school_week(at(2026, 9, 7)) == 1  # the week of 5 September 2026
    assert bk.school_week(at(2026, 9, 14)) == 2
    assert bk.school_week(at(2026, 12, 21)) == 16
    # Tết 2027 is 6 February: the break holds the week, and later weeks shift by two.
    before = bk.school_week(at(2027, 1, 29))
    assert bk.school_week(at(2027, 2, 6)) == before
    assert bk.school_week(at(2027, 2, 15)) == before + 1
    assert bk.school_week(at(2027, 5, 31)) == 35  # capped
    assert bk.school_week(at(2027, 7, 1)) == 35  # summer: the whole grade is taught


def test_lessons_without_weeks_are_spread_over_their_half_year():
    assert bk._spread(4, 1, 18, 0) == (1, 4)
    assert bk._spread(4, 1, 18, 3) == (14, 18)
    assert bk._spread(40, 1, 18, 39)[1] == 18


async def _grade2(client) -> dict:
    from tests.conftest import login

    await login(client)
    r = await client.post("/v1/profiles", json={"display_name": "Duy", "birth_year": 2018, "grade": 2})
    assert r.status_code == 201, r.text
    assert r.json()["book_series"] == "kntt"
    return r.json()


async def test_one_series_for_everyone_and_the_class_chapter(client):
    p = await _grade2(client)
    # An older app can still send a series: it is kept but not used (one series since 23/12/2026).
    r = await client.patch(f"/v1/profiles/{p['id']}", json={"book_series": "ctst"})
    assert r.status_code == 200
    assert (await client.patch(f"/v1/profiles/{p['id']}", json={"book_series": "xyz"})).status_code == 422

    book = (await client.get(f"/v1/parent/profiles/{p['id']}/chapters")).json()
    assert book["series_name"] == "Kết nối tri thức với cuộc sống"
    assert book["grade"] == 2 and not book["picked"]
    assert len(book["chapters"]) >= 5 and book["current"] is not None
    assert all(c["code"].startswith("kntt.2.") for c in book["chapters"])

    # The class is on chương 5: practice starts there.
    r = await client.post(f"/v1/parent/profiles/{p['id']}/position", json={"chapter": "kntt.2.5"})
    assert r.status_code == 200, r.text
    book = r.json()
    assert book["picked"] and book["current"]["chapter"] == "kntt.2.5"
    assert [c["status"] for c in book["chapters"]][:5] == ["done", "done", "done", "done", "current"]
    other_book = await client.post(f"/v1/parent/profiles/{p['id']}/position", json={"chapter": "ctst.2.5"})
    assert other_book.status_code == 404

    await client.post(f"/v1/profiles/{p['id']}/activate")
    item = (await client.post("/v1/practice/next", json={"subject": "math"})).json()
    assert item["skill"].startswith(("m2.", "m1."))
    today = (await client.get("/v1/learning/today")).json()["suggestions"]
    lesson = [s for s in today if s["label"].startswith("Bài trên lớp tuần này")]
    assert lesson and "Điểm, đoạn thẳng" in lesson[0]["label"]  # chương 5: Làm quen với hình phẳng

    # The learner can say it too, and go back to the calendar.
    back = (await client.post("/v1/learning/position", json={"chapter": None})).json()
    assert not back["picked"]
