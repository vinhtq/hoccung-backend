import os

os.environ["HOCCUNG_ENV"] = "test"
os.environ["HOCCUNG_LLM_PROVIDER"] = "fake"
os.environ["HOCCUNG_ADMIN_EMAILS"] = '["admin@example.com"]'

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import session as db_session  # noqa: E402
from app.db.models import Base  # noqa: E402
from app.llm.routing import get_provider  # noqa: E402


@pytest.fixture
async def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HOCCUNG_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    get_settings.cache_clear()
    get_provider.cache_clear()
    await db_session.reset_engine()
    async with db_session.get_engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    sent: dict[str, str] = {}

    async def fake_send(email: str, link: str) -> None:
        sent[email] = link

    monkeypatch.setattr("app.account.routes.send_magic_link", fake_send)

    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        c.sent_links = sent  # type: ignore[attr-defined]
        yield c
    await db_session.reset_engine()


async def login(client: httpx.AsyncClient, email: str = "me@example.com") -> dict:
    r = await client.post("/v1/auth/magic-link", json={"email": email})
    assert r.status_code == 200, r.text
    token = client.sent_links[email].split("token=")[1]  # type: ignore[attr-defined]
    r = await client.post("/v1/auth/verify", json={"token": token})
    assert r.status_code == 200, r.text
    return r.json()


async def learner(client: httpx.AsyncClient, birth_year: int = 2012) -> dict:
    r = await client.post("/v1/profiles", json={"display_name": "Minh", "birth_year": birth_year, "grade": 8})
    assert r.status_code == 201, r.text
    profile = r.json()
    r = await client.post(f"/v1/profiles/{profile['id']}/activate")
    assert r.status_code == 200
    return profile
