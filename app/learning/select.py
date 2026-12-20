"""Chooses what to practise (plan §4.5–4.6): weak skills, the current topic, spaced review.

Pure functions over the skill graph and the learner's mastery rows, so they are easy to test.
"""

import random
from dataclasses import dataclass
from datetime import UTC, datetime

from app.db.models import Mastery
from app.learning import mastery as mm
from app.learning.books import Position
from app.learning.skills import Skill, SkillGraph

HOMEWORK_MIX = {"weak": 0.6, "current": 0.3, "review": 0.1}
# When the learner or parent picks a topic, most of the set is that topic.
FOCUS_MIX = {"weak": 0.2, "current": 0.7, "review": 0.1}


@dataclass
class Pick:
    skill: Skill
    reason: str  # weak | current | review


def school_year_start(now: datetime | None = None) -> int:
    """The calendar year the current school year began in (Vietnamese schools start in September)."""
    now = now or datetime.now(UTC)
    return now.year if now.month >= 9 else now.year - 1


def current_term(now: datetime | None = None) -> int:
    """The school semester: 1 from September to mid-January, 2 after that.

    June to August counts as 2: the summer after a grade, when all of it has been taught.
    """
    now = now or datetime.now(UTC)
    if now.month >= 9 or (now.month == 1 and now.day < 15):
        return 1
    return 2


def learner_grade(grade: int | None, birth_year: int, now: datetime | None = None) -> int:
    """The profile's grade, else estimated from the birth year by school year, not calendar year:
    a child born in 2019 starts grade 1 in September 2025 and stays in it until the next September.
    """
    if grade:
        return max(1, min(12, grade))
    return max(1, min(12, school_year_start(now) - birth_year - 5))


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


def taught(s: Skill, grade: int, term: int) -> bool:
    """Whether school has reached this topic: earlier grades, or this grade up to this semester."""
    return s.grade < grade or (s.grade == grade and s.term <= term)


def pools(
    graph: SkillGraph,
    rows: dict[str, Mastery],
    grade: int,
    now: datetime | None = None,
    book: Position | None = None,
) -> dict:
    """weak / current / review skills. With `book` (the learner's textbook position), "current"
    starts at the lesson the class is on now and goes back lesson by lesson; topics of the grade
    the class has not reached yet stay out. Without it, the semester decides (`taught`)."""
    now = now or datetime.now(UTC)
    term = current_term(now)

    def reached(s: Skill) -> bool:
        if book is not None and s.grade == book.grade and s.code in book.mapped:
            return s.code in book.taught
        return taught(s, grade, term)

    def recency(s: Skill) -> int:
        # Most recent lesson first; skills outside the book after the book's.
        return -book.taught[s.code] if book is not None and s.code in book.taught else 1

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
            # Also assumed known: what the class has already covered in the textbook.
            covered = book is not None and p in book.taught
            if lv in ("weak",) or (lv == "new" and graph.by_code[p].grade >= grade and not covered):
                return False
        return True

    current = [
        s
        for s in graph.skills
        if reached(s) and mm.level(rows.get(s.code)) != "strong" and ready(s) and s not in weak
    ]
    # The learner's own grade first (this week's lesson, then back), then the closest grades below.
    current.sort(key=lambda s: (grade - s.grade, recency(s), s.order))
    if not current and book is not None:
        # Everything taught so far is strong: the next lessons of the book.
        ahead = [c for ls in book.next_lessons(6) for c in ls.skills]
        current = [graph.by_code[c] for c in dict.fromkeys(ahead) if c in graph.by_code]
    if not current:
        # Everything taught so far is strong: move on to the rest of this grade, then the next one.
        current = [s for s in graph.skills if s.grade == grade and not reached(s) and ready(s)]
    if not current:
        current = [s for s in graph.skills if s.grade == min(grade + 1, 12) and ready(s)]
    return {"weak": weak, "current": current, "review": review}


def next_pick(
    graph: SkillGraph,
    rows: dict[str, Mastery],
    grade: int,
    rng: random.Random | None = None,
    now: datetime | None = None,
    book: Position | None = None,
) -> Pick:
    """One skill for "practise next": weighted choice between non-empty pools."""
    rng = rng or random.Random()
    p = pools(graph, rows, grade, now, book)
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
    now: datetime | None = None,
    book: Position | None = None,
) -> list[Pick]:
    """≈60% weak skills, 30% current topic, 10% review; short pools hand their share on."""
    p = pools(graph, rows, grade, now, book)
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
