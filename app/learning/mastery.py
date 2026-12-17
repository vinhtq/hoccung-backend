"""The learner model (plan §4.6): how well each skill is known, and when to review it.

- Mastery estimate: Bayesian Knowledge Tracing. Only the first try on an item counts, so
  retrying after feedback doesn't inflate it.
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
STRONG = 0.8
WEAK = 0.4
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


def level(m: Mastery | None) -> str:
    if m is None or m.attempts == 0:
        return "new"
    if m.p_known >= STRONG:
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
