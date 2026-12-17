"""Chooses what to practise (plan §4.5–4.6): weak skills, the current topic, spaced review.

Pure functions over the skill graph and the learner's mastery rows, so they are easy to test.
"""

import random
from dataclasses import dataclass
from datetime import UTC, datetime

from app.db.models import Mastery
from app.learning import mastery as mm
from app.learning.skills import Skill, SkillGraph

HOMEWORK_MIX = {"weak": 0.6, "current": 0.3, "review": 0.1}
# When the learner or parent picks a topic, most of the set is that topic.
FOCUS_MIX = {"weak": 0.2, "current": 0.7, "review": 0.1}


@dataclass
class Pick:
    skill: Skill
    reason: str  # weak | current | review


def learner_grade(grade: int | None, birth_year: int, now: datetime | None = None) -> int:
    if grade:
        return max(1, min(12, grade))
    age = (now or datetime.now(UTC)).year - birth_year
    return max(1, min(12, age - 5))


def root_cause(graph: SkillGraph, code: str, rows: dict[str, Mastery], grade: int) -> Skill | None:
    """The weakest prerequisite that is itself weak: the real gap is often one level down."""
    candidates = []
    for p in graph.by_code[code].prereqs:
        m = rows.get(p)
        if mm.level(m) == "weak":
            candidates.append((m.p_known, graph.by_code[p]))
    if not candidates:
        return None
    return min(candidates, key=lambda c: c[0])[1]


def pools(graph: SkillGraph, rows: dict[str, Mastery], grade: int, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)

    def due(m: Mastery) -> datetime:
        d = m.due_at
        return d if d is None or d.tzinfo else d.replace(tzinfo=UTC)

    review = sorted(
        (
            graph.by_code[c]
            for c, m in rows.items()
            if c in graph.by_code and m.attempts and due(m) and due(m) <= now
        ),
        key=lambda s: due(rows[s.code]),
    )

    weak: list[Skill] = []
    for code, m in sorted(rows.items(), key=lambda kv: kv[1].p_known):
        if code in graph.by_code and mm.level(m) == "weak":
            cause = root_cause(graph, code, rows, grade)
            for s in (cause, graph.by_code[code]):
                if s is not None and s not in weak:
                    weak.append(s)

    def ready(s: Skill) -> bool:
        # Prerequisites below the learner's grade are assumed known until shown otherwise.
        for p in s.prereqs:
            lv = mm.level(rows.get(p))
            if lv in ("weak",) or (lv == "new" and graph.by_code[p].grade >= grade):
                return False
        return True

    current = [
        s
        for s in graph.skills
        if s.grade <= grade and mm.level(rows.get(s.code)) != "strong" and ready(s) and s not in weak
    ]
    # The learner's own grade first, then the closest grades below.
    current.sort(key=lambda s: (grade - s.grade, s.order))
    if not current:
        current = [s for s in graph.skills if s.grade == min(grade + 1, 12) and ready(s)]
    return {"weak": weak, "current": current, "review": review}


def next_pick(
    graph: SkillGraph, rows: dict[str, Mastery], grade: int, rng: random.Random | None = None
) -> Pick:
    """One skill for "practise next": weighted choice between non-empty pools."""
    rng = rng or random.Random()
    p = pools(graph, rows, grade)
    available = [(name, w) for name, w in HOMEWORK_MIX.items() if p[name]]
    if not available:
        return Pick(graph.skills[0], "current")
    name = rng.choices([n for n, _ in available], weights=[w for _, w in available])[0]
    # Mostly the top of the pool (weakest / next topic / most overdue), sometimes the next ones.
    pool = p[name][:3]
    return Pick(pool[0] if rng.random() < 0.6 else rng.choice(pool), name)


def homework_picks(
    graph: SkillGraph,
    rows: dict[str, Mastery],
    grade: int,
    count: int,
    focus: Skill | None = None,
) -> list[Pick]:
    """≈60% weak skills, 30% current topic, 10% review; short pools hand their share on."""
    p = pools(graph, rows, grade)
    mix = FOCUS_MIX if focus is not None else HOMEWORK_MIX
    want = {name: round(count * share) for name, share in mix.items()}
    want["current"] += count - sum(want.values())
    picks: list[Pick] = []
    for name in ("weak", "review", "current"):
        pool = p[name]
        if focus is not None and name == "current":
            pool = [focus]  # the parent or learner asked for this topic
        n = want[name] if pool else 0
        if name != "current" and n > len(pool) * 2:
            n = len(pool) * 2  # at most two questions per weak/review skill
        picks += [Pick(pool[i % len(pool)], name) for i in range(n)]
        if name != "current":
            want["current"] += want[name] - n
    if len(picks) < count:
        fallback = p["current"] or p["weak"] or graph.skills
        picks += [Pick(fallback[i % len(fallback)], "current") for i in range(count - len(picks))]
    return picks[:count]
