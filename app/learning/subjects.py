"""Which subjects a learner sees, by school grade (Chương trình GDPT 2018).

- Toán, Tiếng Việt / Ngữ văn and Tiếng Anh: every grade (Tiếng Anh is optional in grades 1-2 and
  compulsory from grade 3, so it stays available).
- Vật lí and Hoá học: from grade 6, where they start inside Khoa học tự nhiên.
- Lập trình (Python): from grade 6 (primary Tin học uses Scratch-style tools, not Python).

The grade is the profile's own, or estimated from the birth year (see learner_grade); adults count
as grade 12 and get everything. The clients show only these subjects and the API refuses the others.
"""

from fastapi import HTTPException

from app.db.models import Profile
from app.learning.select import learner_grade

ALL_SUBJECTS = ("math", "physics", "chemistry", "english", "literature", "programming")
FROM_GRADE = {"physics": 6, "chemistry": 6, "programming": 6}


def subjects_for(grade: int | None, birth_year: int) -> list[str]:
    g = learner_grade(grade, birth_year)
    return [s for s in ALL_SUBJECTS if g >= FROM_GRADE.get(s, 1)]


def school_level(grade: int | None, birth_year: int) -> str:
    """primary (lớp 1-5), lower_secondary (6-9) or upper_secondary (10-12 and adults)."""
    g = learner_grade(grade, birth_year)
    return "primary" if g <= 5 else "lower_secondary" if g <= 9 else "upper_secondary"


def require_subject(profile: Profile, subject: str) -> str:
    if subject not in subjects_for(profile.grade, profile.birth_year):
        raise HTTPException(403, "subject_not_for_grade")
    return subject
