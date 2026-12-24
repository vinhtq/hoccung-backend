"""Learning sessions: conversations, the streamed tutor reply (SSE), the daily budget."""

import json
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.security import current_profile, current_session
from app.chat.budget import get_budget, record_turn
from app.config import get_settings
from app.db.models import Assignment, AuthSession, ClientError, Conversation, Item, Message, Profile
from app.db.session import get_db, sessionmaker
from app.learning import books as bk
from app.learning.fun import interests_of as fun_interests
from app.learning.rewards import award_star
from app.learning.select import current_term, learner_grade, taught
from app.learning.skills import READY_SUBJECTS, find_skill, get_graph
from app.learning.subjects import require_subject, school_level
from app.learning.tutor_context import learner_picture_lines, linked_item_lines
from app.llm.base import LLMError
from app.llm.routing import choose_model, get_provider
from app.orchestrator.arith import answer_verdict
from app.orchestrator.coach import opening_note, stuck_note, stuck_streak
from app.orchestrator.faq import fact_reply, find_fact
from app.orchestrator.quick import quick_reply
from app.orchestrator.tools import ToolContext
from app.orchestrator.tutor import TurnResult, run_turn
from app.sci.shape_bank import figures_in

log = logging.getLogger("hoccung.chat")
router = APIRouter(prefix="/v1", tags=["chat"])

Subject = Literal["math", "physics", "chemistry", "english", "literature", "programming"]


class ConversationIn(BaseModel):
    subject: Subject
    mode: Literal["friend", "tutor"] = "tutor"


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


def message_out(m: Message) -> dict:
    return {
        "id": m.id,
        "role": m.role,
        "content": m.content,
        "tools": [{"name": t["name"], "output": t["output"]} for t in m.tool_calls or []],
        "tier": m.tier,
        "reported_wrong": m.reported_wrong,
        "created_at": m.created_at.isoformat(),
    }


def conversation_out(c: Conversation) -> dict:
    return {
        "id": c.id,
        "subject": c.subject,
        "mode": c.mode,
        "item_id": c.item_id,
        "title": c.title,
        "created_at": c.created_at.isoformat(),
        "updated_at": c.updated_at.isoformat(),
    }


def later_topics(subject: str, grade: int, term: int) -> list[str]:
    """This grade's topics that school only reaches in semester 2, while it is still semester 1."""
    if subject not in READY_SUBJECTS:
        return []
    return [s.name for s in get_graph(subject).skills if s.grade == grade and not taught(s, grade, term)]


def profile_block(p: Profile, subject: str, mode: str) -> str:
    age = datetime.now(UTC).year - p.birth_year
    lines = [
        f"name: {p.display_name}",
        f"age: {age}",
        f"grade: {p.grade}"
        if p.grade
        else f"grade: about {learner_grade(None, p.birth_year)} (estimated from age)",
        f"school_level: {school_level(p.grade, p.birth_year)}",
        f"school_term: {current_term()}",
        f"kids_mode: {'yes' if age <= 10 else 'no'}",
        f"subject: {subject}",
        f"mode: {mode}",
        "homework_full_solution: not_allowed",
    ]
    likes = [i["name"] for i in fun_interests(p)]
    if likes:
        lines.append("interests (use them in examples and word problems): " + ", ".join(likes))
    grade = learner_grade(p.grade, p.birth_year)
    offsets = p.study_offset or {}
    pos = bk.position(
        subject, p.book_series, grade, int(offsets.get(subject, 0)), picked=offsets.get(f"{subject}@chapter")
    )
    if pos is not None and pos.chapter and pos.lesson:
        lines.append(f"textbook: {bk.SERIES[pos.series]}")
        lines.append(
            f"class_is_on: chương {pos.chapter.n} «{pos.chapter.name}», "
            f"bài {pos.lesson.n} «{pos.lesson.name}» (start from here when the learner has no topic in mind)"
        )
        upcoming = [ls.name for ls in pos.next_lessons(40)]
        if upcoming:
            lines.append("not_taught_yet (later lessons of this grade): " + "; ".join(upcoming))
    else:
        later = later_topics(subject, grade, current_term())
        if later:
            lines.append("not_taught_yet: " + "; ".join(later))
    notes = (p.memory or {}).get("notes") or []
    if notes:
        lines.append(
            "learner_notes (yours, from earlier sessions): "
            + json.dumps([f"{n['kind']}: {n['text']}" for n in notes], ensure_ascii=False)
        )
    return "\n".join(lines)


async def _own_conversation(db: AsyncSession, conversation_id: str, profile: Profile) -> Conversation:
    conv = await db.get(Conversation, conversation_id)
    if conv is None or conv.profile_id != profile.id or conv.deleted_at:
        raise HTTPException(404, "conversation_not_found")
    return conv


@router.get("/budget")
async def budget(
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return (await get_budget(db, profile.id, session.user.family.status)).as_dict()


@router.post("/conversations", status_code=201)
async def create_conversation(
    body: ConversationIn, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    require_subject(profile, body.subject)
    conv = Conversation(profile_id=profile.id, subject=body.subject, mode=body.mode)
    db.add(conv)
    await db.commit()
    return conversation_out(conv)


@router.get("/conversations")
async def list_conversations(
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(default=20, ge=1, le=50),
    before: datetime | None = None,
) -> list[dict]:
    """The learner's recent sessions, newest first, `limit` at a time. For the next page pass
    `before` = the last one's updated_at; fewer than `limit` back means there are no more."""
    q = select(Conversation).where(Conversation.profile_id == profile.id, Conversation.deleted_at.is_(None))
    if before is not None:
        q = q.where(Conversation.updated_at < before)
    rows = await db.scalars(q.order_by(Conversation.updated_at.desc(), Conversation.id.desc()).limit(limit))
    return [conversation_out(c) for c in rows]


@router.delete("/conversations/{conversation_id}")
async def delete_conversation(
    conversation_id: str, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    """Remove a session from "Gần đây". A soft delete: parents' reports and reported answers keep it."""
    conv = await _own_conversation(db, conversation_id, profile)
    conv.deleted_at = datetime.now(UTC)
    await db.commit()
    return {"ok": True}


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: str, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    conv = await _own_conversation(db, conversation_id, profile)
    msgs = await db.scalars(
        select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
    )
    return conversation_out(conv) | {"messages": [message_out(m) for m in msgs]}


@router.post("/messages/{message_id}/report")
async def report_wrong(
    message_id: str, profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> dict:
    msg = await db.get(Message, message_id)
    if msg is None or msg.role != "assistant":
        raise HTTPException(404, "message_not_found")
    await _own_conversation(db, msg.conversation_id, profile)
    msg.reported_wrong = True
    await db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- staying on the subject

OFF_TOPIC = "[off_topic]"  # the tutor starts an off-topic reply with this (system prompt, rule 8)
CORRECT = "[correct]"  # the tutor starts its reply with this when the learner answered its question right


def strip_off_topic(text: str) -> str:
    return text.replace(OFF_TOPIC, "", 1).lstrip()


def strip_correct(text: str) -> str:
    start = text.lstrip()
    return start[len(CORRECT) :].lstrip() if start.startswith(CORRECT) else text


class OffTopicCut:
    """Hides the markers a reply can start with ([correct], [off_topic]) from the stream: holds back
    the first characters until it is clear whether the reply starts with one."""

    MARKS = (CORRECT, OFF_TOPIC)

    def __init__(self) -> None:
        self.head = ""
        self.decided = False
        self.off_topic = False
        self.correct = False

    def feed(self, text: str) -> str:
        if self.decided:
            return text
        self.head += text
        start = self.head.lstrip()
        if start.startswith(CORRECT) and not self.correct:
            self.correct = True
            self.head = start = start[len(CORRECT) :].lstrip()
        pending = [m for m in self.MARKS if not (m == CORRECT and self.correct)]
        if any(len(start) < len(m) and m.startswith(start) for m in pending):
            return ""  # could still be a marker
        self.decided = True
        if start.startswith(OFF_TOPIC):
            self.off_topic = True
            return strip_off_topic(start)
        return start if self.correct else self.head

    def flush(self) -> str:
        if self.decided:
            return ""
        self.decided = True
        return self.head


def is_off_topic(m: Message) -> bool:
    return any(t.get("name") == "off_topic" for t in (m.tool_calls or []))


def _was_canned(m: Message) -> bool:
    return m.model == "canned"


SUBJECT_VI = {
    "math": "Toán",
    "physics": "Vật lí",
    "chemistry": "Hoá học",
    "english": "Tiếng Anh",
    "literature": "Ngữ văn",
    "programming": "Lập trình",
}


def off_topic_text(subject: str) -> str:
    name = SUBJECT_VI.get(subject, subject)
    return (
        f"Ở đây mình chỉ cùng bạn luyện học môn {name} thôi nhé. 😊 "
        "Bạn có câu hỏi hay bài tập nào về môn này không?"
        f'\n\n```suggest\n["Cho mình một bài {name} vừa sức", "Mình muốn ôn lại bài cũ"]\n```'
    )


async def _canned_reply(
    conv_id: str,
    user_msg_id: str | None,
    text: str,
    profile_id: str,
    family_status: str,
    tier,
    kind: str,
    reward_ref: str | None = None,
):
    """A reply the server writes itself: no AI call, no waiting, no AI turn used.
    kind: off_topic (after two off-topic replies), quick (a sum or thanks), faq (a fixed fact),
    opening (the first message of a session). reward_ref: the learner answered the tutor's sum right,
    which earns a star."""
    started = time.monotonic()
    yield _sse({"type": "start", "user_message_id": user_msg_id, "tier": tier})
    yield _sse({"type": "delta", "text": text})
    async with sessionmaker()() as db2:
        reply = Message(
            conversation_id=conv_id,
            role="assistant",
            content=text,
            tool_calls=[{"name": kind, "arguments": "{}", "output": ""}],
            tier=tier,
            model="canned",
            first_token_ms=int((time.monotonic() - started) * 1000),
            total_ms=int((time.monotonic() - started) * 1000),
            input_tokens=0,
            cached_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
        )
        db2.add(reply)
        reward = None
        if reward_ref:
            reward = await award_star(db2, await db2.get(Profile, profile_id), "chat", reward_ref)
        await db2.commit()
        budget = await get_budget(db2, profile_id, family_status)
    if reward:
        yield _sse({"type": "reward", **reward})
    yield _sse({"type": "done", "message_id": reply.id, "budget": budget.as_dict()})


# ---------------------------------------------------------------- tools that touch the learner's data

MAX_NOTES = 15
MAX_TUTOR_HOMEWORK_PER_DAY = 3


def tool_context(profile_id: str, subject: str, used_figures: frozenset[str] = frozenset()) -> ToolContext:
    async def remember(kind: str, note: str) -> str:
        async with sessionmaker()() as db:
            p = await db.get(Profile, profile_id)
            if p is None:
                return "tool error: no learner"
            notes = [n for n in (p.memory or {}).get("notes", []) if n.get("text") != note]
            notes.append(
                {"kind": kind, "text": note, "subject": subject, "at": datetime.now(UTC).isoformat()}
            )
            p.memory = {**(p.memory or {}), "notes": notes[-MAX_NOTES:]}
            await db.commit()
        return "ok: saved"

    async def make_homework(skill: str, count: int) -> str:
        from app.learning.routes import HomeworkIn, _create_homework  # avoids an import cycle

        found = find_skill(skill)
        if found is None or found.subject != subject:
            return "tool error: unknown skill code for this subject (use one from the LEARNER PROFILE)"
        async with sessionmaker()() as db:
            p = await db.get(Profile, profile_id)
            if p is None:
                return "tool error: no learner"
            today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
            made = await db.scalar(
                select(func.count())
                .select_from(Assignment)
                .where(
                    Assignment.profile_id == profile_id,
                    Assignment.created_by == "tutor",
                    Assignment.created_at >= today,
                )
            )
            if made >= MAX_TUTOR_HOMEWORK_PER_DAY:
                return "not created: already 3 homework sets made in chat today. Suggest the Bài tập list."
            try:
                hw = await _create_homework(
                    db, p, HomeworkIn(subject=subject, count=count, skill=skill, due_in_days=3), "tutor", None
                )
            except HTTPException as e:
                return f"tool error: {e.detail} (use a skill code of this subject from the LEARNER PROFILE)"
            return f"ok: homework «{hw.title}» with {count} questions is in the learner's Bài tập list."

    return ToolContext(remember=remember, make_homework=make_homework, used_figures=used_figures)


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


async def _context_block(db: AsyncSession, profile: Profile, conv: Conversation) -> str:
    """The LEARNER PROFILE block: settings, what practice shows, and a linked question if any."""
    extra = (
        await learner_picture_lines(db, profile.id, conv.subject) if conv.subject in READY_SUBJECTS else []
    )
    if conv.item_id:
        item = await db.get(Item, conv.item_id)
        if item is not None:
            extra += await linked_item_lines(db, item, profile.id)
    return "\n".join([profile_block(profile, conv.subject, conv.mode), *extra])


async def _tutor_events(
    *,
    model,
    block: str,
    history: list[dict],
    user_text: str | None,
    note: str | None,
    tier: str,
    conv_id: str,
    profile_id: str,
    subject: str,
    family_status: str,
    user_message_id: str | None,
    count_turn: bool = True,
    reward_ref: str | None = None,
    verdict: bool | None = None,
):
    """Streams one tutor reply as SSE and saves it with its cost. reward_ref (the tutor message the
    learner answered) lets a right answer earn a star: right when the server's own check says so
    (verdict, arith.py) or, with nothing to check exactly, when the tutor marks it [correct]."""
    s = get_settings()
    result = TurnResult()
    started = time.monotonic()
    first_ms: int | None = None
    yield _sse({"type": "start", "user_message_id": user_message_id, "tier": tier})
    cut = OffTopicCut()
    try:
        async for event in run_turn(
            provider=get_provider(),
            model=model,
            profile_block=block,
            history=history,
            user_text=user_text,
            saver=tier == "saver",
            max_tool_rounds=s.max_tool_rounds,
            result=result,
            note=note,
            tool_context=tool_context(
                profile_id, subject, figures_in([h["content"] for h in history if h["role"] == "assistant"])
            ),
        ):
            if event["type"] == "delta":
                event = {"type": "delta", "text": cut.feed(event["text"])}
                if not event["text"]:
                    continue
                if first_ms is None:
                    first_ms = int((time.monotonic() - started) * 1000)
            yield _sse(event)
        rest = cut.flush()
        if rest:
            yield _sse({"type": "delta", "text": rest})
    except LLMError as e:
        log.warning("tutor turn failed: %s", e)
        yield _sse({"type": "error", "code": "ai_unavailable"})
        return
    cost = result.usage.cost_usd(model.price)
    result.text = strip_correct(result.text)
    if cut.off_topic:
        result.text = strip_off_topic(result.text)
        result.tool_calls.append({"name": "off_topic", "arguments": "{}", "output": ""})
    # The request's DB session may already be closed while streaming, so open a new one.
    async with sessionmaker()() as db2:
        reply = Message(
            conversation_id=conv_id,
            role="assistant",
            content=result.text,
            tool_calls=result.tool_calls,
            tier=tier,
            model=result.model,
            input_tokens=result.usage.input,
            cached_tokens=result.usage.cached,
            output_tokens=result.usage.output,
            cost_usd=cost,
            first_token_ms=first_ms,
            total_ms=int((time.monotonic() - started) * 1000),
        )
        db2.add(reply)
        await record_turn(db2, profile_id, tier, cost, count=count_turn)
        reward = None
        if reward_ref and not cut.off_topic and verdict is not False and (verdict or cut.correct):
            reward = await award_star(db2, await db2.get(Profile, profile_id), "chat", reward_ref)
        await db2.commit()
        new_budget = await get_budget(db2, profile_id, family_status)
    if any(t["name"] == "safety_flag" for t in result.tool_calls):
        log.warning("safety flag raised for profile %s (parent alert to be sent)", profile_id)
    if reward:
        yield _sse({"type": "reward", **reward})
    yield _sse({"type": "done", "message_id": reply.id, "budget": new_budget.as_dict()})


@router.post("/conversations/{conversation_id}/messages")
async def send_message(
    conversation_id: str,
    body: MessageIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    conv = await _own_conversation(db, conversation_id, profile)
    family_status = session.user.family.status
    if family_status in ("paused", "cancelled"):
        raise HTTPException(402, "plan_inactive")
    budget = await get_budget(db, profile.id, family_status)
    tier = budget.tier
    if tier is None:
        raise HTTPException(429, "out_of_ai_turns")

    previous = (
        await db.scalars(
            select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
        )
    ).all()
    history = [{"role": m.role, "content": m.content} for m in previous]
    replies = [m for m in previous if m.role == "assistant"]
    canned = len(replies) >= 2 and all(is_off_topic(m) for m in replies[-2:]) and not _was_canned(replies[-1])
    # Stuck for several messages in a row: the tutor must change how it explains (coach.py).
    streak = stuck_streak([m.content for m in previous if m.role == "user"] + [body.text])
    user_msg = Message(conversation_id=conv.id, role="user", content=body.text)
    db.add(user_msg)
    if conv.title is None:
        conv.title = body.text[:80]
    conv.updated_at = datetime.now(UTC)
    await db.commit()

    # Known or obvious answers need no AI (quick.py, faq.py): a plain sum, the right answer to the
    # tutor's sum, thanks, or a fact teachers checked.
    fixed, kind = (off_topic_text(conv.subject), "off_topic") if canned else (None, "")
    last_tutor = replies[-1].content if replies else None
    # The learner answering the tutor's last question: a right answer earns a star (rewards.py).
    reward_ref = f"msg:{replies[-1].id}" if replies and not canned else None
    verdict = answer_verdict(body.text, last_tutor)
    if fixed is None:
        fixed = quick_reply(conv.subject, body.text, last_tutor, linked_question=conv.item_id is not None)
        kind = "quick"
    if fixed is None and not conv.item_id:
        fact = find_fact(body.text, conv.subject, learner_grade(profile.grade, profile.birth_year))
        fixed, kind = (fact_reply(fact), "faq") if fact else (None, "")
    if fixed is not None:
        return StreamingResponse(
            _canned_reply(
                conv.id,
                user_msg.id,
                fixed,
                profile.id,
                family_status,
                tier,
                kind,
                reward_ref=reward_ref if kind == "quick" and verdict else None,
            ),
            media_type="text/event-stream",
            headers=SSE_HEADERS,
        )
    age = datetime.now(UTC).year - profile.birth_year
    model = choose_model(subject=conv.subject, text=body.text, tier=tier, age=age, stuck=streak >= 2)
    block = await _context_block(db, profile, conv)
    return StreamingResponse(
        _tutor_events(
            model=model,
            block=block,
            history=history,
            user_text=body.text,
            note=stuck_note(streak),
            tier=tier,
            conv_id=conv.id,
            profile_id=profile.id,
            subject=conv.subject,
            family_status=family_status,
            user_message_id=user_msg.id,
            reward_ref=reward_ref,
            verdict=verdict,
        ),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.post("/conversations/{conversation_id}/start")
async def start_conversation(
    conversation_id: str,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
):
    """The tutor speaks first in a new session: a concrete thing to work on from what practice
    shows, or, opened from a question, where the learner's attempt went wrong. Uses no turn of the
    learner's (only its cost is counted). 204 when the session already has messages, or when the
    learner has no AI turns left (the app then shows its own greeting)."""
    conv = await _own_conversation(db, conversation_id, profile)
    family_status = session.user.family.status
    if family_status in ("paused", "cancelled"):
        raise HTTPException(402, "plan_inactive")
    tier = (await get_budget(db, profile.id, family_status)).tier
    has_messages = await db.scalar(select(func.count()).where(Message.conversation_id == conv.id))
    if tier is None or has_messages:
        return Response(status_code=204)
    conv.updated_at = datetime.now(UTC)
    await db.commit()
    if conv.item_id is None:
        # Written by the server from what practice and the textbook show: no waiting for the AI.
        from app.learning.routes import opening_text  # avoids an import cycle

        opener = await opening_text(db, profile, conv.subject)
        if opener:
            return StreamingResponse(
                _canned_reply(conv.id, None, opener, profile.id, family_status, tier, "opening"),
                media_type="text/event-stream",
                headers=SSE_HEADERS,
            )
    age = datetime.now(UTC).year - profile.birth_year
    model = choose_model(subject=conv.subject, text="", tier=tier, age=age)
    block = await _context_block(db, profile, conv)
    return StreamingResponse(
        _tutor_events(
            model=model,
            block=block,
            history=[],
            user_text=None,
            note=opening_note(linked=conv.item_id is not None),
            tier=tier,
            conv_id=conv.id,
            profile_id=profile.id,
            subject=conv.subject,
            family_status=family_status,
            user_message_id=None,
            count_turn=False,
        ),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


# ---------------------------------------------------------------- errors the apps met


class ClientErrorIn(BaseModel):
    platform: Literal["ios", "android", "web"]
    app_version: str | None = Field(default=None, max_length=32)
    where: str = Field(max_length=64)
    code: str = Field(max_length=64)
    detail: str | None = Field(default=None, max_length=500)
    attempts: int = Field(default=1, ge=1, le=10)
    happened_at: datetime | None = None


@router.post("/client-errors", status_code=204)
async def report_client_errors(
    body: list[ClientErrorIn],
    session: AuthSession = Depends(current_session),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """The app sends the errors it met after its own retries (queued while offline). Kept for the
    weekly review of app bugs and network trouble. At most 200 an hour per device session."""
    if len(body) > 20:
        raise HTTPException(422, "too_many")
    since = datetime.now(UTC) - timedelta(hours=1)
    recent = await db.scalar(
        select(func.count()).where(
            ClientError.profile_id == session.profile_id, ClientError.created_at >= since
        )
    )
    if (recent or 0) + len(body) > 200:
        return Response(status_code=204)  # flooding: drop quietly
    for e in body:
        db.add(
            ClientError(
                profile_id=session.profile_id,
                platform=e.platform,
                app_version=e.app_version,
                where=e.where,
                code=e.code,
                detail=e.detail,
                attempts=e.attempts,
                happened_at=e.happened_at or datetime.now(UTC),
            )
        )
    await db.commit()
    return Response(status_code=204)
