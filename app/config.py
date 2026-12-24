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
    # Primary learners (age 10 and under): short, simple turns; thinking adds waiting, not quality
    # (measured 22/12/2026). gpt-6-luna takes none | low | medium | high | xhigh.
    model_kids_effort: str | None = "none"
    max_output_tokens: int = 4000
    max_tool_rounds: int = 4
    usd_to_vnd: int = 26_000

    # Daily AI budget per learner (plan §12.5, decided 17/12/2026). Resets at 06:00 Vietnam time.
    daily_full_turns: int = 100
    daily_saver_turns: int = 200
    trial_daily_turns: int = 20
    budget_reset_hour: int = 6

    # Handwriting (writing pad, photos of printed worksheets): read by the AI but not counted as
    # AI turns, since practice promises not to use them. Daily caps per learner keep the cost
    # bounded. "cheap" or "strong": which model reads.
    handwriting_model: str = "cheap"
    daily_ink_reads: int = 80
    trial_daily_ink_reads: int = 40
    daily_sheet_pages: int = 12
    trial_daily_sheet_pages: int = 6
    timezone: str = "Asia/Ho_Chi_Minh"

    # Read aloud with the server voice (chosen by the user 23/12/2026, app.learning.speech). Cached
    # audio is free; new audio counts against a daily cap, then the app uses the device voice.
    speech_model: str = "gpt-4o-mini-tts"
    speech_voice: str = "marin"
    speech_speed: float = 1.05
    daily_speech_reads: int = 60
    trial_daily_speech_reads: int = 30

    # Email (app/account/mailer.py). Without smtp_host nothing is sent (the message is logged).
    smtp_host: str | None = None
    smtp_port: int = 587  # 587 STARTTLS, 465 SSL
    smtp_user: str | None = None
    smtp_password: str | None = None
    mail_from: str = "hello@hoccung.com"
    mail_from_name: str = "Học cùng"
    # Public URL of the API, for the one-click "turn off the weekly email" link.
    api_url: str = "http://localhost:8000"

    # Push notifications through Firebase Cloud Messaging (app/account/push.py): the service account
    # JSON file from Firebase (Project settings → Service accounts). Without it nothing is sent.
    fcm_credentials: Path | None = None

    # The hoccung-content checkout (skill graphs, later the question bank and sources).
    content_dir: Path = Path(__file__).resolve().parents[2] / "hoccung-content"

    # Browser origins allowed to call the API directly (JSON list). Empty in production: the web
    # app goes through its same-origin proxy and the native app is not a browser. Development sets
    # it for the Flutter app run in Chrome, e.g. ["http://localhost:5800"].
    cors_origins: list[str] = []

    # Emails listed here get the admin role when they first log in.
    admin_emails: list[str] = []

    @property
    def cookie_secure(self) -> bool:
        return self.env == "prod"


@lru_cache
def get_settings() -> Settings:
    return Settings()
