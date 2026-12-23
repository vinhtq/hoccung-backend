from datetime import UTC, datetime

import pytest

from app.chat.routes import later_topics
from app.db.models import Mastery
from app.learning.generators import GENERATORS, generate
from app.learning.select import current_term, homework_picks, learner_grade, pools
from app.learning.skills import READY_SUBJECTS, Skill, SkillGraph, check_all, get_graph

GRAPH = get_graph()


def test_every_skill_has_a_generator_and_the_graph_is_valid():
    check_all()
    codes = {s.code for subject in READY_SUBJECTS for s in get_graph(subject).skills}
    assert codes == set(GENERATORS)
    assert {s.grade for s in GRAPH.skills} == set(range(1, 13))
    assert {s.grade for s in get_graph("physics").skills} == set(range(6, 13))
    assert {s.grade for s in get_graph("chemistry").skills} == set(range(7, 13))
    assert {s.grade for s in get_graph("literature").skills} == {2, 4, 5, *range(6, 13)}


def test_graph_rejects_cycles_and_unknown_prerequisites():
    a = Skill("m1.add_sub_10", "math", 1, "a", ("m1.compare_100",), 0)
    b = Skill("m1.compare_100", "math", 1, "b", ("m1.add_sub_10",), 1)
    with pytest.raises(ValueError, match="cycle"):
        SkillGraph("math", [a, b])
    with pytest.raises(ValueError, match="unknown prerequisites"):
        SkillGraph("math", [Skill("m1.add_sub_10", "math", 1, "a", ("nope",), 0)])


@pytest.mark.parametrize("code", sorted(GENERATORS))
def test_generator_makes_valid_questions(code):
    """generate() only returns a question whose key passes the grader; it raises otherwise."""
    for difficulty in (1, 2, 3):
        for seed in range(8):
            item = generate(code, difficulty, seed)
            assert item["prompt"] and item["answer"]["display"] is not None


def test_same_seed_same_question():
    assert generate("m9.quadratic_equation", 3, 42) == generate("m9.quadratic_equation", 3, 42)
    assert generate("m9.quadratic_equation", 3, 42) != generate("m9.quadratic_equation", 3, 43)


def _m(skill, p, attempts=3):
    if p >= 0.8:  # "vững": enough answers for the topic, 80% of them right
        from app.learning.mastery import strong_after

        attempts = max(attempts, strong_after(skill))
        return Mastery(
            profile_id="p", skill=skill, p_known=p, attempts=attempts, correct=attempts, recent=[1] * attempts
        )
    weak = Mastery(profile_id="p", skill=skill, p_known=p, attempts=attempts, correct=0)
    weak.recent = [0] * attempts
    return weak


def test_learner_grade_from_age_when_unknown():
    assert learner_grade(8, 2000) == 8
    assert 1 <= learner_grade(None, 2019) <= 3


def test_weak_skill_brings_its_weak_prerequisite():
    rows = {"m9.quadratic_equation": _m("m9.quadratic_equation", 0.1), "m8.factor": _m("m8.factor", 0.2)}
    weak = pools(GRAPH, rows, 9)["weak"]
    assert [s.code for s in weak][:2] == ["m8.factor", "m9.quadratic_equation"]


def test_new_learner_gets_current_grade_topics():
    picks = homework_picks(GRAPH, {}, 7, 10)
    assert len(picks) == 10
    assert all(p.reason == "current" for p in picks)
    assert all(p.skill.grade <= 7 for p in picks)
    assert any(p.skill.grade == 7 for p in picks)


def test_homework_mix_with_weak_and_due_skills():
    from datetime import UTC, datetime, timedelta

    rows = {
        "m7.poly_mul": _m("m7.poly_mul", 0.15),
        "m7.proportion": _m("m7.proportion", 0.2),
        "m6.powers": _m("m6.powers", 0.9),
    }
    rows["m6.powers"].due_at = datetime.now(UTC) - timedelta(days=1)
    picks = homework_picks(GRAPH, rows, 7, 10)
    reasons = [p.reason for p in picks]
    assert reasons.count("weak") == 4  # two weak skills, at most two questions each
    assert reasons.count("review") == 1
    assert reasons.count("current") == 5


def test_focus_topic_dominates():
    focus = GRAPH.get("m8.factor")
    picks = homework_picks(GRAPH, {}, 8, 10, focus=focus)
    assert sum(p.skill == focus for p in picks) >= 7


def test_strong_skills_leave_the_current_pool():
    rows = {s.code: _m(s.code, 0.95) for s in GRAPH.skills if s.grade <= 3}
    # In the summer all of grade 3 has been taught: on to grade 4.
    current = pools(GRAPH, rows, 3, datetime(2027, 6, 15, tzinfo=UTC))["current"]
    assert current and all(s.grade == 4 for s in current)
    # In semester 1, the rest of grade 3 comes first.
    rows = {c: m for c, m in rows.items() if GRAPH.by_code[c].term == 1 or GRAPH.by_code[c].grade < 3}
    current = pools(GRAPH, rows, 3, datetime(2026, 11, 2, tzinfo=UTC))["current"]
    assert current and all(s.grade == 3 and s.term == 2 for s in current)


DEC = datetime(2026, 12, 20, tzinfo=UTC)
FEB = datetime(2027, 2, 10, tzinfo=UTC)


def test_school_term_and_grade_follow_the_school_year():
    assert current_term(datetime(2026, 9, 5, tzinfo=UTC)) == 1
    assert current_term(DEC) == 1
    assert current_term(datetime(2027, 1, 10, tzinfo=UTC)) == 1
    assert current_term(FEB) == 2
    assert current_term(datetime(2027, 7, 1, tzinfo=UTC)) == 2  # summer: the whole grade is done
    # Born 2019: grade 2 for the whole 2026–27 school year, not grade 3 from January.
    assert learner_grade(None, 2019, DEC) == 2
    assert learner_grade(None, 2019, FEB) == 2
    assert learner_grade(None, 2019, datetime(2027, 9, 6, tzinfo=UTC)) == 3


def test_semester_two_topics_wait_until_semester_two():
    term2 = {s.code for s in GRAPH.skills if s.grade == 2 and s.term == 2}
    assert "m2.mul_div_2_5" in term2
    dec = {p.skill.code for p in homework_picks(GRAPH, {}, 2, 20, now=DEC)}
    assert not dec & term2
    assert "m2.add_sub_20_carry" in dec
    feb = {p.skill.code for p in homework_picks(GRAPH, {}, 2, 20, now=FEB)}
    assert feb & term2


def test_semester_two_topics_come_once_semester_one_is_strong():
    strong = {
        s.code: _m(s.code, 0.99, 10) for s in GRAPH.skills if s.grade < 2 or (s.grade == 2 and s.term == 1)
    }
    for m in strong.values():
        m.due_at = datetime(2030, 1, 1, tzinfo=UTC)
    current = pools(GRAPH, strong, 2, DEC)["current"]
    assert current and all(s.grade == 2 and s.term == 2 for s in current)


def test_chat_lists_topics_not_taught_yet():
    assert "Bảng nhân 2, 5; bảng chia 2, 5" in later_topics("math", 2, 1)
    assert later_topics("math", 2, 2) == []
    assert later_topics("english", 2, 1) == ["Đồ ăn, đồ uống", "Đồ chơi"]  # semester 2 of lớp 2
    assert later_topics("english", 2, 2) == []


def test_strong_is_80_percent_of_the_latest_answers():
    from app.learning import mastery as mm

    m = mm.new_mastery("p", "m2.clock")
    days = iter(f"2026-12-{d:02d}" for d in range(1, 32))

    def answer(*results):
        for r in results:
            mm.record(m, correct=r, kind="number", n_choices=0, day=next(days))

    answer(True)
    assert mm.level(m) == "learning"  # one lucky answer is not "vững"
    answer(True, False, True, True)
    assert mm.level(m) == "strong"  # 4 of 5
    answer(False, False)
    assert mm.level(m) == "learning"  # 4 of 7
    answer(False, False, False, False, False, True, True, True, True, True, True, True, True)
    assert mm.recent_score(m) == (8, 10) and mm.level(m) == "strong"  # improved: early misses drop out


def test_harder_topics_need_more_answers():
    from app.learning import mastery as mm

    codes = ("m2.clock", "m4.average", "m7.poly_mul", "m11.derivative")
    assert [mm.strong_after(c) for c in codes] == [5, 6, 8, 10]
    m = mm.new_mastery("p", "m11.derivative")
    for i in range(9):
        mm.record(m, correct=True, kind="expression", n_choices=0, day=f"2026-12-{i + 1:02d}")
    assert mm.level(m) == "learning"  # 9 right is not enough for a grade-11 topic
    mm.record(m, correct=True, kind="expression", n_choices=0, day="2026-12-11")
    assert mm.level(m) == "strong"


def test_a_topic_can_set_its_own_number(monkeypatch):
    from dataclasses import replace

    from app.learning import mastery as mm
    from app.learning import skills

    clock = replace(skills.find_skill("m2.clock"), strong_after=3)
    monkeypatch.setattr(skills, "find_skill", lambda code: clock)
    assert mm.strong_after("m2.clock") == 3


@pytest.mark.parametrize(
    "code",
    ["m2.broken_line", "m2.clock", "m5.area_triangle_trapezoid", "m8.pythagoras", "p8.lever", "p9.thin_lens"],
)
def test_questions_about_a_figure_carry_it(code):
    figures = [generate(code, d, s)["data"].get("figure") for d in (1, 2, 3) for s in range(12)]
    shown = [f for f in figures if f]
    assert shown, code
    for f in shown:
        assert f["type"] in ("geometry", "clock")
        if f["type"] == "geometry":
            names = set(f["points"])
            for key in ("segments", "dashed", "arrows", "seg_labels", "polygons", "right_angles"):
                for part in f.get(key, []):
                    ends = part[:2] if key == "seg_labels" else part
                    assert set(ends) <= names, (code, key, part)
