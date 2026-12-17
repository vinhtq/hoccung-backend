"""Settings, read from the environment (and .env in development)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="HOCCUNG_", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    # SQLite for local development and tests; Postgres (asyncpg) in docker compose and production.
    database_url: str = "sqlite+aiosqlite:///./hoccung-dev.db"
    # Public URL of the web app, used in magic-link emails.
    web_url: str = "http://localhost:3000"
    # Name of the session cookie. Secure is on everywhere except dev.
    session_cookie: str = "hc_session"
    session_days: int = 30
    magic_link_minutes: int = 15

    # LLM. "fake" needs no key and is used by tests and offline development.
    llm_provider: Literal["openai", "fake"] = "fake"
    openai_api_key: str | None = None
    # Two tiers, as measured in Phase 0 (prices are USD per 1M tokens: input, cached input, output).
    model_strong: str = "gpt-6.2-sol"
    model_strong_price: tuple[float, float, float] = (2.00, 0.10, 10.00)
    model_strong_effort: str | None = "medium"
    model_cheap: str = "gpt-6-luna"
    model_cheap_price: tuple[float, float, float] = (0.10, 0.01, 0.50)
    model_cheap_effort: str | None = "low"
    max_output_tokens: int = 4000
    max_tool_rounds: int = 4
    usd_to_vnd: int = 26_000

    # Daily AI budget per learner (plan §12.5, decided 17/12/2026). Resets at 06:00 Vietnam time.
    daily_full_turns: int = 100
    daily_saver_turns: int = 200
    trial_daily_turns: int = 20
    budget_reset_hour: int = 6
    timezone: str = "Asia/Ho_Chi_Minh"

    # The hoccung-content checkout (skill graphs, later the question bank and sources).
    content_dir: Path = Path(__file__).resolve().parents[2] / "hoccung-content"

    # Emails listed here get the admin role when they first log in.
    admin_emails: list[str] = []

    @property
    def cookie_secure(self) -> bool:
        return self.env == "prod"


@lru_cache
def get_settings() -> Settings:
    return Settings()
