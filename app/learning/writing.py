"""Ngữ văn writing practice (luyện viết): the learner writes, Học cùng gives feedback.

Tasks and their checklists live in hoccung-content/literature/writing_tasks.yaml so teachers can
review them. A submission goes through two steps:

1. Checks without AI (free): word count against the task's range, paragraph count for the form.
   A text far too short is sent back before any AI turn is spent.
2. AI feedback against the checklist (one AI turn from the daily budget): a level per point
   (đạt / gần đạt / chưa đạt), a comment and a guiding question, one strength, one next step and
   up to five spelling fixes. The reply is strict JSON, validated here; fields are capped in
   length so the model cannot hand back a rewritten essay, and spelling fixes must quote the
   learner's own text. A reply that fails validation is retried once, then the turn is not
   charged.

Writing does not count toward skill mastery: there is no mark, and the AI may be wrong.
Revisions are new versions linked to the one they improve, so progress is visible.
"""

import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.security import current_profile, current_session
from app.chat.budget import get_budget, record_turn
from app.config import get_settings
from app.db.models import AuthSession, Profile, Writing
from app.db.session import get_db
from app.learning.gen_literature import passage_data
from app.learning.routes import require_active
from app.learning.select import learner_grade
from app.llm.base import LLMError, ModelSpec, StepDone
from app.llm.routing import choose_model, get_provider

log = logging.getLogger("hoccung.writing")
router = APIRouter(prefix="/v1/writing", tags=["writing"])

PROMPT = (Path(__file__).resolve().parents[1] / "orchestrator" / "prompts" / "writing.md").read_text(
    encoding="utf-8"
)
CACHE_KEY = "hoccung-writing-v1"
MAX_CHARS = 8000
LEVELS = ("dat", "gan_dat", "chua_dat")
CAPS = {"comment": 400, "question": 250, "strength": 300, "next_step": 300}
Form = Literal["doan_van", "bai_van"]


# ---------------------------------------------------------------- tasks


@dataclass(frozen=True)
class Task:
    id: str
    grades: tuple[int, int]
    form: Form
    type: str
    title: str
    prompt: str
    words: tuple[int, int]
    passage: str | None
    checklist: tuple[dict, ...]

    def out(self) -> dict:
        return {
            "id": self.id,
            "grades": list(self.grades),
            "form": self.form,
            "type": self.type,
            "title": self.title,
            "prompt": self.prompt,
            "words": list(self.words),
            "passage": passage_data(self.passage) if self.passage else None,
            "checklist": [dict(c) for c in self.checklist],
        }


@lru_cache
def tasks() -> dict[str, Task]:
    path = get_settings().content_dir / "literature" / "writing_tasks.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    checklists = raw["checklists"]
    out: dict[str, Task] = {}
    for t in raw["tasks"]:
        if t["id"] in out:
            raise ValueError(f"writing task {t['id']}: duplicate id")
        if t["type"] not in checklists:
            raise ValueError(f"writing task {t['id']}: unknown type {t['type']}")
        if t["form"] not in ("doan_van", "bai_van"):
            raise ValueError(f"writing task {t['id']}: unknown form {t['form']}")
        lo, hi = t["words"]
        g1, g2 = t["grades"]
        if not (0 < lo < hi) or not (1 <= g1 <= g2 <= 12):
            raise ValueError(f"writing task {t['id']}: bad words or grades")
        if t.get("passage"):
            passage_data(t["passage"])  # KeyError on an unknown passage
        out[t["id"]] = Task(
            id=t["id"],
            grades=(g1, g2),
            form=t["form"],
            type=t["type"],
            title=t["title"],
            prompt=t["prompt"],
            words=(lo, hi),
            passage=t.get("passage"),
            checklist=tuple(checklists[t["type"]]),
        )
    for name, points in checklists.items():
        if [p["id"] for p in points] != ["y", "bo_cuc", "dan_chung", "dien_dat"]:
            raise ValueError(f"checklist {name}: points must be y, bo_cuc, dan_chung, dien_dat")
    return out


def check_tasks() -> None:
    """Start-up check: the writing tasks load and refer to real checklists and passages."""
    tasks()


# ---------------------------------------------------------------- checks without AI

_WORD = re.compile(r"\w", re.UNICODE)


def count_words(text: str) -> int:
    """Vietnamese "chữ": one per syllable, i.e. per whitespace-separated token with a letter."""
    return sum(1 for tok in text.split() if _WORD.search(tok))


def paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n|\n", text.strip()) if p.strip()]


def checks(task: Task, text: str) -> dict:
    """What can be said without AI: length and paragraphs, each with a note for the learner."""
    words = count_words(text)
    paras = len(paragraphs(text))
    lo, hi = task.words
    notes: list[str] = []
    if words < lo:
        notes.append(f"Bài mới có {words} chữ, đề cần khoảng {lo}–{hi} chữ: bạn viết thêm nhé.")
    elif words > hi:
        notes.append(f"Bài có {words} chữ, dài hơn yêu cầu ({lo}–{hi} chữ): thử bỏ bớt ý trùng lặp.")
    if task.form == "doan_van" and paras > 1:
        notes.append("Đề yêu cầu một đoạn văn: viết liền một mạch, không xuống dòng.")
    if task.form == "bai_van" and paras < 3:
        notes.append("Bài văn cần đủ ba phần (mở bài, thân bài, kết bài), mỗi phần ít nhất một đoạn.")
    return {"words": words, "paragraphs": paras, "notes": notes}


def too_short(task: Task, words: int) -> bool:
    """Too short to give useful feedback on: no AI turn is spent."""
    return words < max(15, task.words[0] // 3)


# ---------------------------------------------------------------- AI feedback


def feedback_schema(task: Task) -> dict:
    ids = [c["id"] for c in task.checklist]
    text = {"type": "string"}
    return {
        "name": "writing_feedback",
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["criteria", "strength", "next_step", "spelling"],
            "properties": {
                "criteria": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["id", "level", "comment", "question"],
                        "properties": {
                            "id": {"type": "string", "enum": ids},
                            "level": {"type": "string", "enum": list(LEVELS)},
                            "comment": text,
                            "question": text,
                        },
                    },
                },
                "strength": text,
                "next_step": text,
                "spelling": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["wrong", "right"],
                        "properties": {"wrong": text, "right": text},
                    },
                },
            },
        },
    }


def build_input(profile: Profile, task: Task, text: str, found: dict, previous: Writing | None) -> list[dict]:
    age = datetime.now(UTC).year - profile.birth_year
    lines = [
        "LEARNER",
        f"age: {age}",
        f"grade: {learner_grade(profile.grade, profile.birth_year)}",
        f"kids_mode: {'yes' if age <= 10 else 'no'}",
        "",
        "TASK",
        f"prompt: {task.prompt}",
        f"form: {task.form}",
        f"expected length: {task.words[0]}–{task.words[1]} chữ",
    ]
    if task.passage:
        p = passage_data(task.passage)
        by = f" ({p['author']})" if p["author"] else ""
        lines += ["", f"TEXT THE TASK IS ABOUT: «{p['title']}»{by}", p["text"]]
    lines += ["", "CHECKLIST"]
    lines += [f"- {c['id']} | {c['name']} | {c['ask']}" for c in task.checklist]
    lines += ["", "CHECKS WITHOUT AI", f"words: {found['words']}", f"paragraphs: {found['paragraphs']}"]
    lines += [f"note: {n}" for n in found["notes"]]
    if previous is not None:
        lines += ["", f"THIS IS VERSION {previous.version + 1}. YOUR FEEDBACK ON VERSION {previous.version}:"]
        lines.append(json.dumps(previous.feedback, ensure_ascii=False))
    lines += ["", "LEARNER'S TEXT (between the markers)", "<<<", text, ">>>"]
    return [{"role": "user", "content": "\n".join(lines)}]


class BadFeedback(ValueError):
    pass


def clean_feedback(task: Task, raw: str, text: str) -> dict:
    """Validate the model's JSON; drop spelling fixes that don't quote the learner's text."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise BadFeedback("not JSON") from e
    ids = [c["id"] for c in task.checklist]
    by_id = {c.get("id"): c for c in data.get("criteria", []) if isinstance(c, dict)}
    if sorted(by_id) != sorted(ids):
        raise BadFeedback(f"criteria {sorted(by_id)} != {sorted(ids)}")
    criteria = []
    for i in ids:
        c = by_id[i]
        if c.get("level") not in LEVELS:
            raise BadFeedback(f"level {c.get('level')}")
        criteria.append(
            {
                "id": i,
                "level": c["level"],
                "comment": _field(c.get("comment"), "comment"),
                "question": _field(c.get("question"), "question", allow_empty=True),
            }
        )
    lowered = text.lower()
    spelling = []
    for s in data.get("spelling", [])[:5]:
        wrong, right = str(s.get("wrong", "")).strip(), str(s.get("right", "")).strip()
        if wrong and right and wrong != right and len(right) <= 60 and wrong.lower() in lowered:
            spelling.append({"wrong": wrong, "right": right})
    return {
        "criteria": criteria,
        "strength": _field(data.get("strength"), "strength"),
        "next_step": _field(data.get("next_step"), "next_step"),
        "spelling": spelling,
    }


def _field(value, name: str, allow_empty: bool = False) -> str:
    s = str(value or "").strip()
    if not s and not allow_empty:
        raise BadFeedback(f"{name} empty")
    if len(s) > CAPS[name]:
        raise BadFeedback(f"{name} too long ({len(s)})")
    return s


@dataclass
class FeedbackResult:
    feedback: dict
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float


async def request_feedback(
    model: ModelSpec, task: Task, input_items: list[dict], text: str
) -> FeedbackResult:
    provider = get_provider()
    schema = feedback_schema(task)
    tokens_in = tokens_out = 0
    cost = 0.0
    for attempt in (1, 2):
        done: StepDone | None = None
        async for event in provider.step(
            model, PROMPT, [], input_items=input_items, cache_key=CACHE_KEY, json_schema=schema
        ):
            if isinstance(event, StepDone):
                done = event
        if done is None:
            raise LLMError("writing feedback ended without a result")
        tokens_in += done.usage.input
        tokens_out += done.usage.output
        cost += done.usage.cost_usd(model.price)
        try:
            fb = clean_feedback(task, done.text, text)
        except BadFeedback as e:
            log.warning("writing feedback rejected (try %d): %s", attempt, e)
            continue
        return FeedbackResult(fb, model.id, tokens_in, tokens_out, cost)
    raise LLMError("writing feedback failed validation twice")


# ---------------------------------------------------------------- routes


def writing_out(w: Writing, with_text: bool = True) -> dict:
    out = {
        "id": w.id,
        "task_id": w.task_id,
        "parent_id": w.parent_id,
        "version": w.version,
        "word_count": w.word_count,
        "checks": w.checks,
        "feedback": w.feedback,
        "reported_wrong": w.reported_wrong,
        "created_at": w.created_at.isoformat(),
    }
    if with_text:
        out["text"] = w.text
    return out


async def _own_writing(db: AsyncSession, writing_id: str, profile: Profile) -> Writing:
    w = await db.get(Writing, writing_id)
    if w is None or w.profile_id != profile.id:
        raise HTTPException(404, "writing_not_found")
    return w


@router.get("/tasks")
async def list_tasks(
    all_grades: bool = False, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    """Tasks for the learner's grade (or every task), each with the learner's latest version."""
    grade = learner_grade(profile.grade, profile.birth_year)
    rows = await db.scalars(
        select(Writing).where(Writing.profile_id == profile.id).order_by(Writing.created_at.desc())
    )
    latest: dict[str, Writing] = {}
    for w in rows:
        latest.setdefault(w.task_id, w)
    out = []
    for t in tasks().values():
        if not all_grades and not (t.grades[0] <= grade <= t.grades[1]):
            continue
        w = latest.get(t.id)
        out.append(t.out() | {"latest": writing_out(w, with_text=False) if w else None})
    return {"grade": grade, "tasks": out}


class WritingIn(BaseModel):
    task_id: str = Field(max_length=48)
    text: str = Field(min_length=1, max_length=MAX_CHARS)
    # The version this one revises, if any
    parent_id: str | None = Field(default=None, max_length=32)


@router.post("", status_code=201)
async def submit(
    body: WritingIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict:
    require_active(session)
    task = tasks().get(body.task_id)
    if task is None:
        raise HTTPException(404, "writing_task_not_found")
    text = body.text.strip()
    found = checks(task, text)
    if too_short(task, found["words"]):
        raise HTTPException(422, "writing_too_short")
    previous = None
    if body.parent_id:
        previous = await _own_writing(db, body.parent_id, profile)
        if previous.task_id != task.id:
            raise HTTPException(422, "writing_task_mismatch")
        if previous.text.strip() == text:
            raise HTTPException(422, "writing_unchanged")

    budget = await get_budget(db, profile.id, session.user.family.status)
    tier = budget.tier
    if tier is None:
        raise HTTPException(429, "out_of_ai_turns")
    age = datetime.now(UTC).year - profile.birth_year
    model = choose_model(subject="literature", text="bài văn " + text, tier=tier, age=age)
    try:
        result = await request_feedback(model, task, build_input(profile, task, text, found, previous), text)
    except LLMError as e:
        log.warning("writing feedback failed: %s", e)
        raise HTTPException(503, "ai_unavailable") from e

    w = Writing(
        profile_id=profile.id,
        task_id=task.id,
        parent_id=previous.id if previous else None,
        version=previous.version + 1 if previous else 1,
        text=text,
        word_count=found["words"],
        checks=found,
        feedback=result.feedback,
        tier=tier,
        model=result.model,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cost_usd=result.cost_usd,
    )
    db.add(w)
    await record_turn(db, profile.id, tier, result.cost_usd)
    await db.commit()
    new_budget = await get_budget(db, profile.id, session.user.family.status)
    return writing_out(w) | {"budget": new_budget.as_dict()}


@router.get("")
async def list_writings(
    task_id: str | None = None,
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    q = select(Writing).where(Writing.profile_id == profile.id)
    if task_id:
        q = q.where(Writing.task_id == task_id)
    rows = await db.scalars(q.order_by(Writing.created_at.desc()).limit(100))
    return [writing_out(w, with_text=False) for w in rows]


@router.get("/{writing_id}")
async def get_writing(
    writing_id: str, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    return writing_out(await _own_writing(db, writing_id, profile))


@router.post("/{writing_id}/report")
async def report_feedback(
    writing_id: str, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    """ "Nhận xét chưa đúng": kept for an adult to check, like a reported chat reply."""
    w = await _own_writing(db, writing_id, profile)
    w.reported_wrong = True
    await db.commit()
    return {"ok": True}
