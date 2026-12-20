"""The learner model (plan §4.6): how well each skill is known, and when to review it.

- Mastery estimate: Bayesian Knowledge Tracing. Only the first try on an item counts, so
  retrying after feedback doesn't inflate it.
- "Vững" (strong) is the share of right first tries among the latest answers, a rule parents and
  teachers can check: at least 80%. How many answers it takes grows with the grade (a grade-2
  topic is small, a grade-11 one is not); a topic can set its own number (`strong_after`).
- Spaced review: FSRS (py-fsrs, MIT), one review per skill per budget day, scheduled in days.
"""

from datetime import UTC, datetime

from fsrs import Card, Rating, Scheduler

from app.db.models import Mastery

P_INIT = 0.2
P_LEARN = 0.15
P_SLIP = 0.1
# Chance of a right answer without knowing the skill.
GUESS = {"choice": None, "number": 0.05, "expression": 0.02, "set": 0.03, "pair": 0.02, "inequality": 0.05}

# Thresholds shown to learners and parents.
WEAK = 0.4
STRONG_ACCURACY = 0.8  # share of right first tries among the latest answers
# Answers needed before a topic can be "vững", by grade; the latest 2× that many count, so a
# learner who improved is not held back by early mistakes.
STRONG_AFTER_BY_GRADE = ((3, 5), (5, 6), (9, 8), (12, 10))
MAX_RECENT = 40
LEVEL_NAMES = {"new": "Chưa học", "weak": "Cần luyện", "learning": "Đang tiến bộ", "strong": "Vững"}

_scheduler = Scheduler(learning_steps=(), relearning_steps=(), enable_fuzzing=False)


def guess_for(kind: str, n_choices: int = 0) -> float:
    if kind == "choice":
        return 1 / max(n_choices, 2)
    return GUESS.get(kind) or 0.05


def bkt_update(p: float, correct: bool, guess: float, slip: float = P_SLIP, learn: float = P_LEARN) -> float:
    if correct:
        posterior = p * (1 - slip) / (p * (1 - slip) + (1 - p) * guess)
    else:
        posterior = p * slip / (p * slip + (1 - p) * (1 - guess))
    return posterior + (1 - posterior) * learn


def strong_after(skill_code: str) -> int:
    """How many answers a topic needs before it can be "vững"."""
    from app.learning.skills import find_skill  # skills imports the generators; keep this light

    skill = find_skill(skill_code)
    if skill is None:
        return STRONG_AFTER_BY_GRADE[0][1]
    if skill.strong_after:
        return skill.strong_after
    return next(n for top, n in STRONG_AFTER_BY_GRADE if skill.grade <= top)


def recent_score(m: Mastery) -> tuple[int, int]:
    """(right, answered) over the topic's latest first tries (2× its strong_after); rows from before
    the latest answers were kept use all of them."""
    if m.recent:
        window = m.recent[-2 * strong_after(m.skill) :]
        return sum(window), len(window)
    return m.correct, m.attempts


def level(m: Mastery | None) -> str:
    if m is None or m.attempts == 0:
        return "new"
    right, answered = recent_score(m)
    if answered >= strong_after(m.skill) and right >= STRONG_ACCURACY * answered:
        return "strong"
    if m.p_known < WEAK and m.attempts >= 2:
        return "weak"
    return "learning"


def new_mastery(profile_id: str, skill: str) -> Mastery:
    return Mastery(profile_id=profile_id, skill=skill, p_known=P_INIT, attempts=0, correct=0)


def record(
    m: Mastery, *, correct: bool, kind: str, n_choices: int, day: str, at: datetime | None = None
) -> None:
    """Update one skill after the first try on an item."""
    at = at or datetime.now(UTC)
    m.p_known = bkt_update(m.p_known, correct, guess_for(kind, n_choices))
    m.attempts += 1
    m.correct += int(correct)
    m.recent = [*(m.recent or []), int(correct)][-MAX_RECENT:]
    m.last_seen = at
    if m.review_day != day:
        card = Card.from_dict(m.fsrs) if m.fsrs else Card()
        card, _ = _scheduler.review_card(card, Rating.Good if correct else Rating.Again, at)
        m.fsrs = card.to_dict()
        m.due_at = card.due
        m.review_day = day


def difficulty_for(m: Mastery | None, skill_grade: int, learner_grade: int) -> int:
    """1–3: start easy on a new or weak skill, harder as the estimate grows."""
    if m is None or m.attempts == 0:
        d = 1 if skill_grade >= learner_grade else 2
    elif m.p_known < WEAK:
        d = 1
    elif m.p_known < 0.75:
        d = 2
    else:
        d = 3
    return min(d, 2) if learner_grade <= 2 else d
