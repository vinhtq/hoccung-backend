"""Questions with a fixed answer (hoccung-content/faq/facts.yaml, checked by teachers): answered at
once by the server, no AI call. A question that differs (more words, "tại sao…", a follow-up)
does not match and goes to the AI.

    python -m app.orchestrator.faq --export   # review/faq.md for teachers
"""

import re
import sys
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

import yaml

from app.config import get_settings

# Words that do not change the question: politeness, fillers, "cho mình hỏi".
_FILLER = {
    "ạ", "à", "ơi", "nhỉ", "nhé", "nha", "vậy", "thế", "hả", "hở", "ạh", "bạn", "học", "cùng",
    "cho", "mình", "em", "con", "tớ", "hỏi", "với", "đi", "có", "biết", "không", "ko", "k",
    "là", "ở",
}  # fmt: skip
MIN_SCORE = 0.9


@dataclass(frozen=True)
class Fact:
    id: str
    subject: str
    grades: tuple[int, int]
    questions: tuple[str, ...]
    answer: str
    suggest: tuple[str, ...]


def _strip_accents(s: str) -> str:
    s = unicodedata.normalize("NFD", s.replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _tokens(text: str, accents: bool) -> frozenset[str]:
    text = unicodedata.normalize("NFC", text.lower())
    text = text.replace("hóa", "hoá").replace("1 ", "một ")
    words = [w for w in re.findall(r"\w+", text) if w not in _FILLER]
    if not accents:
        words = [_strip_accents(w) for w in words]
    return frozenset(words)


@lru_cache
def load_facts() -> tuple[Fact, ...]:
    path = get_settings().content_dir / "faq" / "facts.yaml"
    if not path.exists():
        return ()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return tuple(
        Fact(
            id=f["id"],
            subject=f["subject"],
            grades=tuple(f.get("grades", [1, 12])),
            questions=tuple(f["questions"]),
            answer=f["answer"].strip(),
            suggest=tuple(f.get("suggest", [])),
        )
        for f in data.get("facts", [])
    )


def _score(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / max(len(a), len(b))


def find_fact(text: str, subject: str, grade: int) -> Fact | None:
    """The fact this message asks for, when it asks nothing else."""
    if len(text) > 120:
        return None
    accents = any(ord(c) > 127 for c in text)  # typed without accents: compare without them
    mine = _tokens(text, accents)
    best, best_score = None, 0.0
    for f in load_facts():
        if f.subject not in (subject, "science") or not f.grades[0] <= grade <= f.grades[1]:
            continue
        for q in f.questions:
            s = _score(mine, _tokens(q, accents))
            if s > best_score:
                best, best_score = f, s
    return best if best_score >= MIN_SCORE else None


def fact_reply(f: Fact) -> str:
    quoted = ", ".join(f'"{s}"' for s in f.suggest)
    return f.answer + (f"\n\n```suggest\n[{quoted}]\n```" if f.suggest else "")


def export() -> str:
    lines = [
        "# Câu hỏi có đáp án cố định (trả lời ngay, không gọi AI)",
        "",
        "Nguồn: `faq/facts.yaml`. Thầy cô kiểm tra: đáp án đúng theo SGK, dễ hiểu với các lớp ghi bên cạnh.",
        "",
    ]
    for f in load_facts():
        lines += [
            f"## {f.questions[0][0].upper() + f.questions[0][1:]}?",
            "",
            f"`{f.id}` · môn {f.subject} · lớp {f.grades[0]}–{f.grades[1]}",
            "",
            "Các cách hỏi: " + "; ".join(f.questions),
            "",
            f.answer,
            "",
            "Gợi ý bấm tiếp: " + " · ".join(f.suggest),
            "",
        ]
    return "\n".join(lines)


if __name__ == "__main__":
    if "--export" in sys.argv:
        out = get_settings().content_dir / "review" / "faq.md"
        out.write_text(export(), encoding="utf-8")
        print(f"wrote {out}")
