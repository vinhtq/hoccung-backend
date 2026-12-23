"""The skill graph (plan §4.6), loaded from hoccung-content/curriculum/<subject>.yaml.

Checked at load time: unknown prerequisites, cycles, or a skill without a generator stop the app.
"""

from dataclasses import dataclass
from functools import lru_cache

import yaml

from app.config import get_settings
from app.learning.generators import GENERATORS


@dataclass(frozen=True)
class Skill:
    code: str
    subject: str
    grade: int
    name: str
    prereqs: tuple[str, ...]
    order: int  # position in the programme, used to pick "the next topic"
    math_basis: tuple[str, ...] = ()  # maths skills a science topic leans on (informational)
    term: int = 1  # school semester the topic is taught in: 1 (Sep–mid-Jan) or 2 (mid-Jan–May)
    strong_after: int | None = None  # answers needed for "vững"; None: by grade (mastery.strong_rule)

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "subject": self.subject,
            "grade": self.grade,
            "term": self.term,
            "strong_after": self.strong_after,
            "name": self.name,
            "prereqs": list(self.prereqs),
            "math_basis": list(self.math_basis),
        }


class SkillGraph:
    def __init__(self, subject: str, skills: list[Skill]):
        self.subject = subject
        self.skills = skills
        self.by_code = {s.code: s for s in skills}
        self._check()

    def _check(self) -> None:
        if len(self.by_code) != len(self.skills):
            raise ValueError(f"{self.subject}: duplicate skill codes")
        for s in self.skills:
            missing = [p for p in s.prereqs if p not in self.by_code]
            if missing:
                raise ValueError(f"{s.code}: unknown prerequisites {missing}")
            if s.term not in (1, 2):
                raise ValueError(f"{s.code}: term must be 1 or 2")
            if s.code not in GENERATORS:
                raise ValueError(f"{s.code}: no question generator")
        # No cycles: depth-first search over prerequisites.
        state: dict[str, int] = {}

        def visit(code: str) -> None:
            if state.get(code) == 1:
                raise ValueError(f"{self.subject}: prerequisite cycle through {code}")
            if state.get(code) == 2:
                return
            state[code] = 1
            for p in self.by_code[code].prereqs:
                visit(p)
            state[code] = 2

        for s in self.skills:
            visit(s.code)

    def get(self, code: str) -> Skill | None:
        return self.by_code.get(code)


# Subjects with a practice pack (curriculum + generators). Chat works for every subject.
READY_SUBJECTS = ("math", "physics", "chemistry", "literature", "english")


@lru_cache
def get_graph(subject: str = "math") -> SkillGraph:
    path = get_settings().content_dir / "curriculum" / f"{subject}.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    skills = [
        Skill(
            code=s["code"],
            subject=subject,
            grade=int(s["grade"]),
            name=s["name"],
            prereqs=tuple(s.get("prereqs") or ()),
            order=i,
            math_basis=tuple(s.get("math_basis") or ()),
            term=int(s.get("term", 1)),
            strong_after=int(s["strong_after"]) if s.get("strong_after") else None,
        )
        for i, s in enumerate(raw["skills"])
    ]
    return SkillGraph(subject, skills)


def find_skill(code: str) -> Skill | None:
    """A skill of any ready subject (codes are unique across subjects: m…, p…, c…, v…, e…)."""
    for subject in READY_SUBJECTS:
        skill = get_graph(subject).get(code)
        if skill is not None:
            return skill
    return None


def check_all() -> None:
    """Start-up check: every ready subject loads, math_basis names real maths skills, and every
    textbook lesson (curriculum/books) practises known skills."""
    from app.learning.books import SERIES, load_series

    maths = get_graph("math")
    for subject in READY_SUBJECTS:
        graph = get_graph(subject)
        for series in SERIES:
            for grade, chapters in load_series(subject, series).items():
                for c in chapters:
                    for lesson in c.lessons:
                        unknown = [s for s in lesson.skills if s not in graph.by_code]
                        if unknown:
                            raise ValueError(
                                f"{c.code} bài {lesson.n} (lớp {grade}): unknown skills {unknown}"
                            )
    for subject in READY_SUBJECTS:
        for s in get_graph(subject).skills:
            unknown = [c for c in s.math_basis if c not in maths.by_code]
            if unknown:
                raise ValueError(f"{s.code}: unknown math_basis {unknown}")
