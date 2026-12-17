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

    def as_dict(self) -> dict:
        return {
            "code": self.code,
            "subject": self.subject,
            "grade": self.grade,
            "name": self.name,
            "prereqs": list(self.prereqs),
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
        )
        for i, s in enumerate(raw["skills"])
    ]
    return SkillGraph(subject, skills)
