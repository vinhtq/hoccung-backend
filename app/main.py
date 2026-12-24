import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.account.push import drain as push_drain
from app.account.push import router as push_router
from app.account.routes import router as account_router
from app.admin.routes import router as admin_router
from app.chat.routes import router as chat_router
from app.config import get_settings
from app.db.models import Base
from app.db.session import get_engine
from app.learning.exam import router as exam_router
from app.learning.fun import router as fun_router
from app.learning.habits import router as habits_router
from app.learning.handwriting import router as handwriting_router
from app.learning.league import router as league_router
from app.learning.routes import router as learning_router
from app.learning.skills import check_all
from app.learning.speech import router as speech_router
from app.learning.weekly_mail import router as weekly_mail_router
from app.learning.writing import check_tasks
from app.learning.writing import router as writing_router
from app.sci import runner

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_all()  # fail fast on a broken skill graph or a missing generator, for every subject
    check_tasks()  # and on a broken Ngữ văn writing task
    if get_settings().env != "prod":
        # Development and tests create tables directly; production runs `alembic upgrade head`.
        async with get_engine().begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    yield
    await push_drain()
    runner.shutdown()


app = FastAPI(title="Học cùng API", version="0.1.0", lifespan=lifespan)
if get_settings().cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_settings().cors_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Accept", "X-Hoccung-Client"],
    )
app.include_router(account_router)
app.include_router(chat_router)
app.include_router(learning_router)
app.include_router(writing_router)
app.include_router(handwriting_router)
app.include_router(speech_router)
app.include_router(fun_router)
app.include_router(league_router)
app.include_router(habits_router)
app.include_router(exam_router)
app.include_router(weekly_mail_router)
app.include_router(push_router)
app.include_router(admin_router)


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True}
