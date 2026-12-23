"""Handwriting: the writing pad in the app, and photos of printed worksheets.

1. Writing pad (`POST /v1/items/{id}/ink`): the learner writes one answer or one working step
   with a pen; the app sends a picture of the strokes and gets back what the AI read, in the
   same plain syntax as the on-screen maths keys. The learner checks it and taps "Nộp", which
   grades it with SymPy as usual: a misread is fixed before grading, never graded.
2. Worksheet photo (`POST /v1/homework/{id}/scan`): a homework set printed from the app, done on
   paper and photographed. The QR code on each page names the set and its question numbers. The
   AI reads every answer box on the page; the learner checks the list, then each answer is
   submitted as a normal attempt.

The AI sees the questions (to tell a 1 from an l) but never the correct answers, so it cannot
"read" the right answer into a wrong one. Pictures are only kept in memory while they are read:
nothing is stored except the usage count and cost. These reads don't use AI turns (practice
promises not to), but have their own daily caps.
"""

import base64
import binascii
import io
import json
import logging
import re
from dataclasses import dataclass

from fastapi import APIRouter, Depends, HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.account.security import current_profile, current_session
from app.chat.budget import budget_day
from app.config import get_settings
from app.db.models import Assignment, AssignmentItem, AuthSession, DailyUsage, Item, Profile
from app.db.session import get_db
from app.learning.routes import require_active
from app.llm.base import LLMError, ModelSpec, StepDone
from app.llm.routing import get_provider, models

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["handwriting"])

MAX_IMAGE_BYTES = 8 * 1024 * 1024
INK_MAX_SIDE = 1200
SHEET_MAX_SIDE = 2000
MAX_TEXT = 300
CHOICE_LETTERS = "ABCDEF"
SHEET_CODE = re.compile(r"^hoccung:hw:([0-9a-zA-Z]{8,32}):(\d{1,2})-(\d{1,2})$")

INK_PROMPT = """You read a school learner's handwriting for Học cùng, a Vietnamese practice app.
The picture shows ONE answer or ONE working step, written with a pen on a blank pad.

Transcribe exactly what is written. Do not correct mistakes, do not finish or solve anything, do
not guess a "better" answer: a wrong answer must stay wrong. If the writing is empty, scribbled
out or cannot be read with confidence, set unreadable to true and leave text and tex empty.

text: the plain syntax the app's maths keys type:
- digits, letters, + - × ÷ = < > ≤ ≥ ≠ ( ) , ; π and |x| for absolute value
- powers with ^ (x^2, 2^(n+1)), fractions with / (3/4, (x+1)/2), roots with √ (√5, 2√3, √(x+1))
- Vietnamese decimal comma as written (2,5); "hoặc" between alternatives; "vô nghiệm" for no
  solution; units as written (12 cm, 3,5 m/s); Vietnamese words with their accents
tex: the same thing in LaTeX, for display only.

The question is given for context only (to tell 1 from l, x from ×, 0 from O)."""

SHEET_PROMPT = """You read a photo of a printed Học cùng worksheet that a learner did on paper.
Each question has a box labelled "Câu N" with space for working ("Bài làm") and a final line
"Đáp số:". The questions on the sheet are listed below with their numbers.

For every question box you can see in the photo, transcribe what the learner wrote:
- answer: the final answer, from the "Đáp số" line (or the last line if there is none). For a
  multiple-choice question, only the letter the learner chose (A, B, C, ...).
- steps: the working lines above it, one string per line, top to bottom (empty if none).
- blank: true if the learner wrote nothing in that box.
Transcribe exactly what is written. Do not correct mistakes, do not solve anything, do not use
the printed question text as an answer: a wrong answer must stay wrong. If a line cannot be read
with confidence, write "?" for the unclear part.

Use the plain syntax of the app's maths keys: digits, letters, + - × ÷ = < > ≤ ≥ ≠ ( ) , ; π,
powers with ^, fractions with /, roots with √, the decimal comma as written, "hoặc" between
alternatives, "vô nghiệm", units as written, Vietnamese words with their accents.

sheet_visible: false if the photo is not a Học cùng worksheet page (and return no answers).
Leave out question boxes that are not in the photo."""

_STR = {"type": "string"}
INK_SCHEMA = {
    "name": "ink_reading",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["text", "tex", "unreadable"],
        "properties": {"text": _STR, "tex": _STR, "unreadable": {"type": "boolean"}},
    },
}
SHEET_SCHEMA = {
    "name": "sheet_reading",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["sheet_visible", "answers"],
        "properties": {
            "sheet_visible": {"type": "boolean"},
            "answers": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["number", "answer", "steps", "blank"],
                    "properties": {
                        "number": {"type": "integer"},
                        "answer": _STR,
                        "steps": {"type": "array", "items": _STR},
                        "blank": {"type": "boolean"},
                    },
                },
            },
        },
    },
}


# ---------------------------------------------------------------- pictures


def decode_image(data: str, max_side: int) -> Image.Image:
    """A base64 picture (optionally a data: URL) as an upright RGB image no larger than
    `max_side`. Transparent pixels (the writing pad) become white."""
    if data.startswith("data:"):
        data = data.split(",", 1)[-1]
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(422, "image_invalid") from e
    if len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "image_too_large")
    try:
        img = Image.open(io.BytesIO(raw))
        if img.format not in ("PNG", "JPEG", "WEBP"):
            raise HTTPException(422, "image_invalid")
        img = ImageOps.exif_transpose(img)
        img.load()
    except (UnidentifiedImageError, OSError) as e:
        raise HTTPException(422, "image_invalid") from e
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        white = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(white, img)
    img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    return img


def data_url(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def is_blank(img: Image.Image) -> bool:
    """Nothing written: no AI call for an empty pad."""
    lo, _ = img.convert("L").getextrema()
    return lo > 200


@dataclass
class SheetCode:
    homework_id: str
    first: int
    last: int


def read_sheet_code(img: Image.Image) -> SheetCode | None:
    """The QR code printed on each worksheet page: hoccung:hw:<homework id>:<first>-<last>."""
    import zxingcpp

    for code in zxingcpp.read_barcodes(img):
        m = SHEET_CODE.match(code.text.strip())
        if m:
            first, last = int(m.group(2)), int(m.group(3))
            if 1 <= first <= last:
                return SheetCode(m.group(1), first, last)
    return None


# ---------------------------------------------------------------- AI calls


def reader_model() -> ModelSpec:
    s = get_settings()
    return models()["strong" if s.handwriting_model == "strong" else "cheap"]


async def _read(
    model: ModelSpec, prompt: str, schema: dict, text: str, img: Image.Image
) -> tuple[dict, float]:
    content = [
        {"type": "input_text", "text": text},
        {"type": "input_image", "image_url": data_url(img), "detail": "high"},
    ]
    provider = get_provider()
    cost = 0.0
    for attempt in (1, 2):
        done: StepDone | None = None
        async for event in provider.step(
            model,
            prompt,
            [],
            input_items=[{"role": "user", "content": content}],
            cache_key=schema["name"],
            json_schema=schema,
        ):
            if isinstance(event, StepDone):
                done = event
        if done is None:
            raise LLMError("handwriting read ended without a result")
        cost += done.usage.cost_usd(model.price)
        try:
            return json.loads(done.text), cost
        except json.JSONDecodeError:
            log.warning("handwriting reply is not JSON (try %d)", attempt)
    raise LLMError("handwriting reply was not JSON twice")


def _clean(s: object, cap: int = MAX_TEXT) -> str:
    return " ".join(str(s or "").split())[:cap]


def question_text(item: Item) -> str:
    """A question for the reader: the prompt, and the choices as letters."""
    lines = [_clean(item.prompt, 600)]
    for i, c in enumerate(item.data.get("choices") or []):
        lines.append(f"  {CHOICE_LETTERS[i]}. {_clean(c, 120)}")
    if item.data.get("choices"):
        lines.append("  (multiple choice: the learner writes a letter)")
    return "\n".join(lines)


def choice_answer(item: Item, read: str) -> str | None:
    """A letter read on paper → the choice index the grader expects."""
    choices = item.data.get("choices") or []
    letter = read.strip().rstrip(".)").upper()
    if len(letter) == 1 and letter in CHOICE_LETTERS[: len(choices)]:
        return str(CHOICE_LETTERS.index(letter))
    return None


# ---------------------------------------------------------------- daily caps


async def _usage_row(db: AsyncSession, profile_id: str) -> DailyUsage:
    day = budget_day()
    row = await db.scalar(
        select(DailyUsage).where(DailyUsage.profile_id == profile_id, DailyUsage.day == day)
    )
    if row is None:
        row = DailyUsage(
            profile_id=profile_id,
            day=day,
            full_turns=0,
            saver_turns=0,
            ink_reads=0,
            sheet_pages=0,
            cost_usd=0.0,
        )
        db.add(row)
    return row


def limits(family_status: str) -> tuple[int, int]:
    s = get_settings()
    if family_status == "trial":
        return s.trial_daily_ink_reads, s.trial_daily_sheet_pages
    return s.daily_ink_reads, s.daily_sheet_pages


def usage_out(row: DailyUsage, family_status: str) -> dict:
    ink, pages = limits(family_status)
    return {
        "ink_reads_left": max(0, ink - (row.ink_reads or 0)),
        "sheet_pages_left": max(0, pages - (row.sheet_pages or 0)),
    }


# ---------------------------------------------------------------- routes


class InkIn(BaseModel):
    image: str = Field(min_length=20, max_length=12_000_000)
    target: str = Field(default="answer", pattern="^(answer|step)$")


@router.post("/items/{item_id}/ink")
async def read_ink(
    item_id: str,
    body: InkIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict:
    require_active(session)
    item = await db.get(Item, item_id)
    if item is None or item.profile_id != profile.id:
        raise HTTPException(404, "item_not_found")
    img = decode_image(body.image, INK_MAX_SIDE)
    status = session.user.family.status
    row = await _usage_row(db, profile.id)
    if is_blank(img):
        return {"text": "", "tex": "", "unreadable": True, "usage": usage_out(row, status)}
    if (row.ink_reads or 0) >= limits(status)[0]:
        raise HTTPException(429, "out_of_ink_reads")

    what = "one working step" if body.target == "step" else "the final answer"
    text = f"QUESTION\n{question_text(item)}\n\nThe picture is {what}."
    if item.data.get("answer_format"):
        text += f"\nExpected answer format: {_clean(item.data['answer_format'], 200)}"
    try:
        reply, cost = await _read(reader_model(), INK_PROMPT, INK_SCHEMA, text, img)
    except LLMError as e:
        log.warning("ink read failed: %s", e)
        raise HTTPException(503, "ai_unavailable") from e
    row.ink_reads = (row.ink_reads or 0) + 1
    row.cost_usd += cost
    await db.commit()

    unreadable = bool(reply.get("unreadable")) or not _clean(reply.get("text"))
    return {
        "text": "" if unreadable else _clean(reply.get("text")),
        "tex": "" if unreadable else _clean(reply.get("tex"), 400),
        "unreadable": unreadable,
        "usage": usage_out(row, status),
    }


class ScanIn(BaseModel):
    image: str = Field(min_length=20, max_length=12_000_000)


@router.post("/homework/{homework_id}/scan")
async def scan_sheet(
    homework_id: str,
    body: ScanIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Read the answers on one photographed page. Nothing is graded here: the app shows what was
    read, the learner fixes any misread, then submits each answer as a normal attempt."""
    require_active(session)
    hw = await db.scalar(
        select(Assignment)
        .where(
            Assignment.id == homework_id, Assignment.profile_id == profile.id, Assignment.deleted_at.is_(None)
        )
        .options(selectinload(Assignment.items).selectinload(AssignmentItem.item))
    )
    if hw is None:
        raise HTTPException(404, "homework_not_found")
    img = decode_image(body.image, SHEET_MAX_SIDE)
    code = read_sheet_code(img)
    if code is not None and code.homework_id != hw.id:
        raise HTTPException(422, "wrong_sheet")

    status = session.user.family.status
    row = await _usage_row(db, profile.id)
    if (row.sheet_pages or 0) >= limits(status)[1]:
        raise HTTPException(429, "out_of_sheet_scans")

    numbered = {ai.position + 1: ai.item for ai in hw.items}
    on_page = {n: it for n, it in numbered.items() if code.first <= n <= code.last} if code else numbered
    if not on_page:
        raise HTTPException(422, "wrong_sheet")
    lines = [f"WORKSHEET: {_clean(hw.title, 120)}", ""]
    for n, it in on_page.items():
        lines += [f"Câu {n}:", question_text(it), ""]
    try:
        reply, cost = await _read(reader_model(), SHEET_PROMPT, SHEET_SCHEMA, "\n".join(lines), img)
    except LLMError as e:
        log.warning("sheet read failed: %s", e)
        raise HTTPException(503, "ai_unavailable") from e
    row.sheet_pages = (row.sheet_pages or 0) + 1
    row.cost_usd += cost
    await db.commit()

    answers = []
    if reply.get("sheet_visible"):
        seen: set[int] = set()
        for a in reply.get("answers") or []:
            n = a.get("number")
            if not isinstance(n, int) or n not in on_page or n in seen:
                continue
            seen.add(n)
            it = on_page[n]
            shown = _clean(a.get("answer"))
            blank = bool(a.get("blank")) or not shown
            answer = shown
            if it.kind == "choice" and not blank:
                answer = choice_answer(it, shown) or ""
            answers.append(
                {
                    "number": n,
                    "item_id": it.id,
                    "kind": it.kind,
                    "read": shown,
                    "answer": answer,
                    "steps": [s for s in (_clean(x) for x in (a.get("steps") or [])[:20]) if s],
                    "blank": blank,
                }
            )
        answers.sort(key=lambda a: a["number"])
    return {
        "homework_id": hw.id,
        "sheet_code": {"first": code.first, "last": code.last} if code else None,
        "sheet_visible": bool(reply.get("sheet_visible")),
        "answers": answers,
        "usage": usage_out(row, status),
    }
