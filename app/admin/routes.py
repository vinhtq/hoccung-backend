"""Admin API (served to /admin in hoccung-frontend). Every route needs the admin role."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.security import require_admin
from app.chat.budget import budget_day
from app.config import get_settings
from app.db.models import DailyUsage, Family, Item, Message, Profile, User
from app.db.session import get_db

router = APIRouter(prefix="/v1/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/overview")
async def overview(db: AsyncSession = Depends(get_db)) -> dict:
    s = get_settings()
    today = budget_day()
    families = await db.scalar(select(func.count()).select_from(Family))
    learners = await db.scalar(select(func.count()).select_from(Profile).where(Profile.deleted_at.is_(None)))
    parents = await db.scalar(select(func.count()).select_from(User))
    turns, cost = (
        await db.execute(
            select(
                func.coalesce(func.sum(DailyUsage.full_turns + DailyUsage.saver_turns), 0),
                func.coalesce(func.sum(DailyUsage.cost_usd), 0.0),
            ).where(DailyUsage.day == today)
        )
    ).one()
    reported = await db.scalar(
        select(func.count()).select_from(Message).where(Message.reported_wrong.is_(True))
    )
    reported_items = await db.scalar(select(func.count()).select_from(Item).where(Item.status == "reported"))
    return {
        "families": families,
        "learners": learners,
        "users": parents,
        "today": {"day": today, "ai_turns": int(turns), "cost_vnd": round(float(cost) * s.usd_to_vnd)},
        "reported_wrong": reported,
        "reported_items": reported_items,
    }


@router.get("/reports")
async def reported_messages(db: AsyncSession = Depends(get_db)) -> list[dict]:
    rows = await db.scalars(
        select(Message).where(Message.reported_wrong.is_(True)).order_by(Message.created_at.desc()).limit(100)
    )
    return [
        {
            "id": m.id,
            "conversation_id": m.conversation_id,
            "content": m.content,
            "model": m.model,
            "tools": m.tool_calls,
            "created_at": m.created_at.isoformat(),
        }
        for m in rows
    ]


@router.get("/items")
async def list_items(
    status: Literal["reported", "hidden", "active"] = "reported", db: AsyncSession = Depends(get_db)
) -> list[dict]:
    """Question review queue: questions learners reported as wrong are hidden until checked."""
    rows = await db.scalars(
        select(Item).where(Item.status == status).order_by(Item.created_at.desc()).limit(100)
    )
    return [
        {
            "id": i.id,
            "skill": i.skill,
            "generator": i.generator,
            "seed": i.seed,
            "difficulty": i.difficulty,
            "kind": i.kind,
            "prompt": i.prompt,
            "answer": i.answer,
            "status": i.status,
            "created_at": i.created_at.isoformat(),
        }
        for i in rows
    ]


class ItemStatusIn(BaseModel):
    status: Literal["active", "hidden"]


@router.post("/items/{item_id}/status")
async def set_item_status(item_id: str, body: ItemStatusIn, db: AsyncSession = Depends(get_db)) -> dict:
    item = await db.get(Item, item_id)
    if item is None:
        raise HTTPException(404, "item_not_found")
    item.status = body.status
    await db.commit()
    return {"ok": True, "status": item.status}
