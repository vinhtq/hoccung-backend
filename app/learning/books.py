"""Textbook series (bộ sách): chapters and lessons of each grade, and where the class is now.

Loaded from hoccung-content/curriculum/books/<subject>/<series>.yaml. Each lesson lists the
skills (curriculum/<subject>.yaml) it practises, and the school weeks (1–35) it is taught in.
The learner's position is the school week from the calendar, moved by a per-profile offset when
the learner or a parent says which chapter the class is on (Profile.study_offset).
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache

import yaml

from app.config import get_settings

SERIES = {
    "kntt": "Kết nối tri thức với cuộc sống",
    "ctst": "Chân trời sáng tạo",
    "cd": "Cánh diều",
}
DEFAULT_SERIES = "kntt"
# Since 23/12/2026 every learner follows one series, the most used one (the user's decision):
# profiles no longer ask which series the school uses, and a series stored before is ignored.
ONE_SERIES = True


def series_used(series: str | None) -> str:
    if ONE_SERIES or series not in SERIES:
        return DEFAULT_SERIES
    return series


WEEKS = 35  # 18 in học kì 1, 17 in học kì 2
TERM1_WEEKS = 18

# Tết Nguyên Đán (first day of the lunar year): schools break for about two weeks around it.
TET = {
    2025: date(2025, 1, 29),
    2026: date(2026, 2, 17),
    2027: date(2027, 2, 6),
    2028: date(2028, 1, 26),
    2029: date(2029, 2, 13),
    2030: date(2030, 2, 3),
    2031: date(2031, 1, 23),
    2032: date(2032, 2, 11),
}
TET_BREAK = timedelta(days=7)  # off from a week before Tết to a week after


@dataclass(frozen=True)
class Lesson:
    n: int
    name: str
    weeks: tuple[int, int]
    skills: tuple[str, ...]
    index: int  # position in the grade, 0-based


@dataclass(frozen=True)
class Chapter:
    code: str  # "<series>.<grade>.<chapter number>"
    n: int
    name: str
    volume: int
    lessons: tuple[Lesson, ...] = field(default_factory=tuple)

    @property
    def weeks(self) -> tuple[int, int]:
        return (self.lessons[0].weeks[0], self.lessons[-1].weeks[1]) if self.lessons else (0, 0)

    @property
    def skills(self) -> list[str]:
        out: list[str] = []
        for lesson in self.lessons:
            out += [c for c in lesson.skills if c not in out]
        return out


def school_week(now: datetime | None = None) -> int:
    """This school year's teaching week, 1–35. Week 1 is the week of 5 September (the next one
    when the 5th is a weekend); weeks starting inside the Tết break don't count, and during the
    break the week stays at the last one before it. June to August: 35 (the grade is done)."""
    today = (now or datetime.now(UTC)).date()
    if 6 <= today.month <= 8:
        return WEEKS
    year = today.year if today.month >= 9 else today.year - 1
    opening = date(year, 9, 5)
    first = opening - timedelta(days=opening.weekday())
    if opening.weekday() >= 5:
        first += timedelta(days=7)
    tet = TET.get(year + 1)
    if tet is not None and tet - TET_BREAK <= today <= tet + TET_BREAK:
        today = tet - TET_BREAK - timedelta(days=1)
    this_monday = today - timedelta(days=today.weekday())
    week = (this_monday - first).days // 7 + 1
    if tet is not None:
        m = tet - TET_BREAK
        m += timedelta(days=(7 - m.weekday()) % 7)  # first Monday in the break
        while m <= tet + TET_BREAK and m <= this_monday:
            week -= 1
            m += timedelta(days=7)
    return max(1, min(WEEKS, week))


def _spread(count: int, first: int, last: int, i: int) -> tuple[int, int]:
    """Weeks for lesson i of `count` lessons spread evenly over weeks first..last."""
    span = last - first + 1
    a = first + (i * span) // count
    b = first + ((i + 1) * span) // count - 1
    return (a, max(a, b))


@lru_cache
def load_series(subject: str, series: str) -> dict[int, list[Chapter]]:
    """grade → chapters. Lessons without weeks are spread over their volume's half of the year."""
    path = get_settings().content_dir / "curriculum" / "books" / subject / f"{series}.yaml"
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out: dict[int, list[Chapter]] = {}
    for grade, chapters in (raw.get("grades") or {}).items():
        flat = [(c, lesson) for c in chapters for lesson in c.get("lessons") or []]
        by_volume = {v: [x for x in flat if int(x[0].get("volume", 1)) == v] for v in (1, 2)}
        built: list[Chapter] = []
        index = 0
        for c in chapters:
            volume = int(c.get("volume", 1))
            lessons = []
            for lesson in c.get("lessons") or []:
                weeks = lesson.get("weeks")
                if weeks:
                    w = (int(weeks[0]), int(weeks[-1]))
                else:
                    group = by_volume[volume]
                    i = next(k for k, x in enumerate(group) if x[1] is lesson)
                    first, last = (1, TERM1_WEEKS) if volume == 1 else (TERM1_WEEKS + 1, WEEKS)
                    w = _spread(len(group), first, last, i)
                lessons.append(
                    Lesson(
                        n=int(lesson["n"]),
                        name=str(lesson["name"]),
                        weeks=w,
                        skills=tuple(lesson.get("skills") or ()),
                        index=index,
                    )
                )
                index += 1
            built.append(
                Chapter(
                    code=f"{series}.{grade}.{c['chapter']}",
                    n=int(c["chapter"]),
                    name=str(c["name"]),
                    volume=volume,
                    lessons=tuple(lessons),
                )
            )
        out[int(grade)] = built
    return out


def chapters_for(subject: str, series: str, grade: int) -> list[Chapter]:
    return load_series(subject, series_used(series)).get(grade, [])


@dataclass
class Position:
    """Where a learner's class is in the book: the basis for "what to learn today"."""

    series: str
    grade: int
    week: int  # effective teaching week (calendar + the profile's offset)
    chapters: list[Chapter]
    lesson: Lesson | None  # the lesson of this week
    chapter: Chapter | None
    taught: dict[str, int]  # skill code → index of the latest lesson taught that uses it
    mapped: set[str]  # every skill this grade's book uses

    @property
    def current_skills(self) -> list[str]:
        return list(self.lesson.skills) if self.lesson else []

    def next_lessons(self, count: int = 3) -> list[Lesson]:
        flat = [lesson for c in self.chapters for lesson in c.lessons]
        start = self.lesson.index + 1 if self.lesson else 0
        return flat[start : start + count]


def position(
    subject: str,
    series: str | None,
    grade: int,
    offset: int = 0,
    now: datetime | None = None,
    picked: str | None = None,
) -> Position | None:
    """None when there is no book for this subject and grade (selection then goes by semester).
    `picked`: the chapter the learner or a parent said the class is on; when its first lesson
    starts the same week as the last lesson of the chapter before, it wins the tie."""
    series = series_used(series)
    chapters = chapters_for(subject, series, grade)
    if not chapters:
        return None
    week = max(1, min(WEEKS, school_week(now) + offset))
    taught: dict[str, int] = {}
    mapped: set[str] = set()
    lesson = chapter = None
    for c in chapters:
        for ls in c.lessons:
            mapped.update(ls.skills)
            if ls.weeks[0] <= week:
                for code in ls.skills:
                    taught[code] = ls.index
                # Several lessons can start in the same week: show the first of them, unless a
                # later one opens the picked chapter.
                later = lesson is None or ls.weeks[0] > lesson.weeks[0]
                tie = lesson is not None and ls.weeks[0] == lesson.weeks[0]
                if later or (tie and c.code == picked and chapter.code != picked):
                    lesson, chapter = ls, c
    return Position(series, grade, week, chapters, lesson, chapter, taught, mapped)


def offset_for(
    subject: str, series: str | None, grade: int, chapter_code: str, now: datetime | None = None
) -> int:
    """The week offset that puts the class at the start of this chapter today."""
    for c in chapters_for(subject, series or DEFAULT_SERIES, grade):
        if c.code == chapter_code and c.lessons:
            return c.lessons[0].weeks[0] - school_week(now)
    raise KeyError(chapter_code)
