"""Giải đấu tuần (app/learning/league.py): parent consent, nicknames only, points from first-try right
answers capped per day, groups by grade, the week's close with stars and tiers."""

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db import session as db_session
from app.db.models import Attempt, LeagueResult, Profile
from app.learning import league as lg
from tests.conftest import login
from tests.test_learning_api import key_of


async def family(client, email: str, name: str, grade: int = 8, on: bool = True) -> dict:
    """A family with one learner, the league turned on by the parent, the learner active."""
    await login(client, email)
    r = await client.post("/v1/profiles", json={"display_name": name, "birth_year": 2012, "grade": grade})
    p = r.json()
    if on:
        r = await client.put(f"/v1/parent/profiles/{p['id']}/league", json={"on": True})
        assert r.status_code == 200, r.text
        assert r.json()["on"] and r.json()["name"] and r.json()["emoji"]
    await client.post(f"/v1/profiles/{p['id']}/activate")
    return p


async def right_answers(client, n: int, skill: str = "m8.linear_equation") -> None:
    for _ in range(n):
        item = (await client.post("/v1/practice/next", json={"skill": skill})).json()
        r = await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": await key_of(item["id"])})
        assert r.json()["correct"]


def test_week_and_points_rules():
    week = lg.week_of(datetime(2026, 12, 24).date())
    assert week == "2026-W52" and lg.week_before(week) == "2026-W51"
    start, close = lg.bounds(week)
    assert start == datetime(2026, 12, 20, 17, 0, tzinfo=UTC)  # Monday 00:00 in Vietnam
    assert close == datetime(2026, 12, 27, 14, 0, tzinfo=UTC)  # Sunday 21:00
    assert lg.closed(week, close) and not lg.closed(week, close - timedelta(seconds=1))
    assert lg.points_for(1) == 10 and lg.points_for(3) == 20
    assert lg.next_tier(0, 1, 30, 50) == 1 and lg.next_tier(0, 10, 30, 5) == 1
    assert lg.next_tier(1, 11, 30, 5) == 1 and lg.next_tier(1, 25, 30, 0) == 0
    assert lg.next_tier(3, 1, 30, 99) == 3 and lg.next_tier(0, 30, 30, 0) == 0
    assert lg.next_tier(0, 1, 30, 50, days=2) == 0  # first place, but only two days of learning
    # A small group plays against last week: beat it (+3 stars), go up after three days of learning.
    assert lg.self_result(0, 80, 3, 60) == (1, 4) and lg.self_result(0, 80, 2, 60) == (0, 4)
    assert lg.self_result(1, 40, 5, 60) == (1, 1) and lg.self_result(1, 0, 0, 60) == (0, 0)


def test_brackets_join_small_grades_within_a_school_level():
    assert lg.brackets({8: 30, 9: 12}) == [[8], [9]]
    assert lg.brackets({6: 3, 7: 2, 8: 4, 9: 20}) == [[6, 7, 8], [9]]
    assert lg.brackets({2: 3, 3: 2}) == [[2, 3]]
    assert lg.brackets({5: 2, 6: 2}) == [[5], [6]]  # primary never plays with secondary
    assert lg.brackets({10: 9, 11: 1, 12: 2}) == [[10, 11, 12]]
    assert lg.brackets({10: 9, 12: 2}) == [[10, 12]]  # a short leftover joins the level's last bracket
    assert lg.label([2, 3]) == "lớp 2–3" and lg.label([8]) == "lớp 8"


def test_companions_are_marked_and_steady():
    week = "2026-W52"
    start, close = lg.bounds(week)
    mid = start + (close - start) / 2
    bots = lg.companions(3, "lớp 2", week, 200, mid)
    assert len(bots) == 3 and all("(bạn ảo)" in b["name"] for b in bots)
    assert bots == lg.companions(3, "lớp 2", week, 200, mid)  # the same for everyone looking
    assert all(0 < b["points"] < 200 for b in bots) and all(b["points"] % 5 == 0 for b in bots)
    assert all(b["points"] == 0 for b in lg.companions(3, "lớp 2", week, 200, start))
    late = lg.companions(3, "lớp 2", week, 200, close)
    assert all(x["points"] >= y["points"] * 0.8 for x, y in zip(late, bots, strict=True))


def test_groups_and_ties():
    people = [Profile(id=f"p{i:03d}", fun={"nick": {"name": f"N{i}", "emoji": "🦊"}}) for i in range(70)]
    gs = lg.groups(people, "2026-W52")
    assert [len(g) for g in gs] == [30, 40]  # the 10 left over join the last group
    assert lg.groups(people, "2026-W52") == gs and lg.groups(people, "2026-W53") != gs
    rows = lg.standings(people[:4], {"p000": 30, "p001": 30, "p002": 10})
    assert [r[0] for r in rows] == [1, 1, 3, 4]


async def test_parent_consent_nicknames_and_board(client):
    lonely = await family(client, "off@example.com", "Không Bật", on=False)
    r = await client.get("/v1/league")
    assert r.json()["on"] is False and "board" not in r.json()
    # A learner device can't turn it on.
    r = await client.put(f"/v1/parent/profiles/{lonely['id']}/league", json={"on": True})
    assert r.status_code == 403

    await family(client, "a@example.com", "Nguyễn Văn An")
    await right_answers(client, 3)
    b = await family(client, "b@example.com", "Trần Bình")
    await right_answers(client, 1)
    await family(client, "c@example.com", "Lớp Khác", grade=9)

    await login(client, "b@example.com")
    await client.post(f"/v1/profiles/{b['id']}/activate")
    board = (await client.get("/v1/league")).json()
    # Joined this week: no result for last week.
    assert board["on"] and board["grade"] == 8
    # Few learners: grades 8 and 9 play together, a small board with last week's self and companions.
    assert board["bracket"] == "lớp 8–9" and board["small"] and board["real"] == 3
    real = [row for row in board["board"] if row["kind"] == "real"]
    first, second, third = (row["points"] for row in real)
    assert first >= 30 and 10 <= second < first and third == 0  # harder questions give more
    assert [row["me"] for row in real] == [False, True, False]
    past = [row for row in board["board"] if row["kind"] == "past"]
    assert len(past) == 1 and past[0]["points"] == 0 and board["last_week_points"] == 0
    bots = [row for row in board["board"] if row["kind"] == "bot"]
    assert len(board["board"]) == lg.BOARD_MIN and len(bots) == 2
    assert all("bạn ảo" in row["name"] and row["tier"] == "🤖" for row in bots)
    assert board["me"]["size"] == lg.BOARD_MIN and sum(row["me"] for row in board["board"]) == 1
    text = json.dumps(board, ensure_ascii=False)
    for real in ("Nguyễn Văn An", "Trần Bình", "Không Bật", "Lớp Khác", "@example.com"):
        assert real not in text  # only nicknames
    assert board["last"] is None
    async with db_session.sessionmaker()() as db:
        assert (await db.scalars(select(LeagueResult))).all() == []

    await client.post("/v1/profiles/deactivate")
    r = await client.put(f"/v1/parent/profiles/{b['id']}/league", json={"on": True, "new_nick": True})
    assert r.json()["points"] == second
    r = await client.put(f"/v1/parent/profiles/{b['id']}/league", json={"on": False})
    assert r.json()["on"] is False


async def test_daily_cap(client):
    await family(client, "a@example.com", "An")
    await right_answers(client, 16)  # at least 160 points of answers in one day
    board = (await client.get("/v1/league")).json()
    assert board["me"]["points"] == lg.DAILY_CAP


async def three_last_week(client) -> tuple[dict, dict, dict]:
    """An (2 right answers), Bình (1) and Chi (none), all of it last week, which they joined then."""
    a = await family(client, "a@example.com", "An")
    await right_answers(client, 2)
    b = await family(client, "b@example.com", "Bình")
    await right_answers(client, 1)
    c = await family(client, "c@example.com", "Chi")  # no points

    last = lg.week_before(lg.week_now())
    start, _ = lg.bounds(last)
    async with db_session.sessionmaker()() as db:
        for att in (await db.scalars(select(Attempt))).all():
            att.created_at = start + timedelta(days=2)
        for pid in (a["id"], b["id"], c["id"]):
            prof = await db.get(Profile, pid)
            since = (start + timedelta(days=1)).isoformat()
            prof.fun = {**(prof.fun or {}), "tier": 1 if pid == c["id"] else 0, "league_since": since}
        await db.commit()
    return a, b, c


async def test_week_close_gives_results_stars_and_tiers(client, monkeypatch):
    # A group big enough to play for places (made small here so three learners count).
    monkeypatch.setattr(lg, "MIN_REAL", 3)
    monkeypatch.setattr(lg, "PROMOTE_DAYS", 1)
    a, b, c = await three_last_week(client)
    last = lg.week_before(lg.week_now())

    board = (await client.get("/v1/league")).json()  # Chi's device: settles last week
    assert not board["small"] and all(row["kind"] == "real" for row in board["board"])
    assert board["me"]["points"] == 0 and board["last"]["rank"] == 3 and board["last"]["mode"] == "rank"
    assert board["last"]["tier_before"]["n"] == 1 and board["last"]["tier_after"]["n"] == 0  # no points: down
    async with db_session.sessionmaker()() as db:
        results = {r.profile_id: r for r in (await db.scalars(select(LeagueResult))).all()}
        assert results[a["id"]].rank == 1 and results[a["id"]].tier_after == 1  # top third: up
        assert results[b["id"]].rank == 2 and results[b["id"]].tier_after == 0
        assert [results[p["id"]].stars for p in (a, b, c)] == [11, 8, 0]
        stars = {pid: (await db.get(Profile, pid)).stars for pid in (a["id"], b["id"], c["id"])}
    # An: 2 practice stars + 10 + 1; Bình: 1 + 7 + 1; Chi: nothing.
    assert stars == {a["id"]: 13, b["id"]: 9, c["id"]: 0}

    await client.get("/v1/league")  # settling again changes nothing
    async with db_session.sessionmaker()() as db:
        assert len((await db.scalars(select(LeagueResult))).all()) == 3
        assert (await db.get(Profile, a["id"])).stars == 13

    await client.post("/v1/league/seen", json={"week": last})
    assert (await client.get("/v1/league")).json()["last"] is None


async def test_small_group_plays_against_last_week(client):
    a, b, c = await three_last_week(client)
    await client.get("/v1/league")  # fewer than MIN_REAL learners: no places, beat your last week
    async with db_session.sessionmaker()() as db:
        results = {r.profile_id: r for r in (await db.scalars(select(LeagueResult))).all()}
        assert {r.mode for r in results.values()} == {"self"}
        # Beat last week's 0 (+1 +3 stars), but one day of learning isn't enough to go up.
        assert [results[p["id"]].stars for p in (a, b, c)] == [4, 4, 0]
        assert [results[p["id"]].tier_after for p in (a, b, c)] == [0, 0, 0]
        stars = [(await db.get(Profile, p["id"])).stars for p in (a, b, c)]
    assert stars == [6, 5, 0]
