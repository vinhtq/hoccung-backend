"""Learning sessions: conversations, the streamed tutor reply (SSE), the daily budget."""

import json
import logging
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.security import current_profile, current_session
from app.chat.budget import get_budget, record_turn
from app.config import get_settings
from app.db.models import AuthSession, Conversation, Item, Message, Profile
from app.db.session import get_db, sessionmaker
from app.learning.skills import READY_SUBJECTS
from app.learning.tutor_context import linked_item_lines, weak_skill_lines
from app.llm.base import LLMError
from app.llm.routing import choose_model, get_provider
from app.orchestrator.tutor import TurnResult, run_turn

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


def profile_block(p: Profile, subject: str, mode: str) -> str:
    age = datetime.now(UTC).year - p.birth_year
    lines = [
        f"name: {p.display_name}",
        f"age: {age}",
        f"grade: {p.grade or 'unknown'}",
        f"kids_mode: {'yes' if age <= 10 else 'no'}",
        f"subject: {subject}",
        f"mode: {mode}",
        "homework_full_solution: not_allowed",
    ]
    if p.memory:
        lines.append("memory: " + json.dumps(p.memory, ensure_ascii=False))
    return "\n".join(lines)


async def _own_conversation(db: AsyncSession, conversation_id: str, profile: Profile) -> Conversation:
    conv = await db.get(Conversation, conversation_id)
    if conv is None or conv.profile_id != profile.id:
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
    conv = Conversation(profile_id=profile.id, subject=body.subject, mode=body.mode)
    db.add(conv)
    await db.commit()
    return conversation_out(conv)


@router.get("/conversations")
async def list_conversations(
    profile: Profile = Depends(current_profile), db: AsyncSession = Depends(get_db)
) -> list[dict]:
    rows = await db.scalars(
        select(Conversation)
        .where(Conversation.profile_id == profile.id)
        .order_by(Conversation.updated_at.desc())
        .limit(50)
    )
    return [conversation_out(c) for c in rows]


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


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.post("/conversations/{conversation_id}/messages")
async def send_message(
    conversation_id: str,
    body: MessageIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    s = get_settings()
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
    user_msg = Message(conversation_id=conv.id, role="user", content=body.text)
    db.add(user_msg)
    if conv.title is None:
        conv.title = body.text[:80]
    conv.updated_at = datetime.now(UTC)
    await db.commit()

    age = datetime.now(UTC).year - profile.birth_year
    model = choose_model(subject=conv.subject, text=body.text, tier=tier, age=age)
    extra = await weak_skill_lines(db, profile.id, conv.subject) if conv.subject in READY_SUBJECTS else []
    if conv.item_id:
        item = await db.get(Item, conv.item_id)
        if item is not None:
            extra += await linked_item_lines(db, item, profile.id)
    block = "\n".join([profile_block(profile, conv.subject, conv.mode), *extra])
    profile_id, conv_id = profile.id, conv.id

    async def events():
        result = TurnResult()
        yield _sse({"type": "start", "user_message_id": user_msg.id, "tier": tier})
        try:
            async for event in run_turn(
                provider=get_provider(),
                model=model,
                profile_block=block,
                history=history,
                user_text=body.text,
                saver=tier == "saver",
                max_tool_rounds=s.max_tool_rounds,
                result=result,
            ):
                yield _sse(event)
        except LLMError as e:
            log.warning("tutor turn failed: %s", e)
            yield _sse({"type": "error", "code": "ai_unavailable"})
            return
        cost = result.usage.cost_usd(model.price)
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
            )
            db2.add(reply)
            await record_turn(db2, profile_id, tier, cost)
            await db2.commit()
            new_budget = await get_budget(db2, profile_id, family_status)
        if any(t["name"] == "safety_flag" for t in result.tool_calls):
            log.warning("safety flag raised for profile %s (parent alert to be sent)", profile_id)
        yield _sse({"type": "done", "message_id": reply.id, "budget": new_budget.as_dict()})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
