"""Which model answers a turn (plan §12.5 rule 1).

First cut, to be replaced by eval results: the cheap model by default; the strong model for
harder STEM and writing turns while the learner still has full turns today. Saver mode always
uses the cheap model.
"""

from dataclasses import replace
from functools import lru_cache

from app.config import Settings, get_settings
from app.llm.base import ModelSpec, Provider

_HARD_SUBJECTS = {"math", "physics", "chemistry", "programming", "literature"}
_HARD_WORDS = (
    "chứng minh",
    "tại sao",
    "vì sao",
    "giải thích",
    "sai ở đâu",
    "không hiểu",
    "bài văn",
    "nghị luận",
    "debug",
    "lỗi",
)


def models(settings: Settings | None = None) -> dict[str, ModelSpec]:
    s = settings or get_settings()
    return {
        "strong": ModelSpec("strong", s.model_strong, s.model_strong_price, s.model_strong_effort),
        "cheap": ModelSpec("cheap", s.model_cheap, s.model_cheap_price, s.model_cheap_effort),
    }


def choose_model(*, subject: str, text: str, tier: str, age: int, stuck: bool = False) -> ModelSpec:
    """`stuck`: the learner has said twice in a row they do not understand; a fresh explanation
    is worth the stronger model (full tier only)."""
    m = models()
    if tier == "saver":
        return m["cheap"]
    if stuck:
        return m["strong"]
    if age <= 10:
        return replace(m["cheap"], effort=get_settings().model_kids_effort)
    lowered = text.lower()
    if subject in _HARD_SUBJECTS and (len(text) > 220 or any(w in lowered for w in _HARD_WORDS)):
        return m["strong"]
    return m["cheap"]


@lru_cache
def get_provider() -> Provider:
    s = get_settings()
    if s.llm_provider == "openai":
        from app.llm.openai_provider import OpenAIProvider

        return OpenAIProvider(api_key=s.openai_api_key, max_output_tokens=s.max_output_tokens)
    from app.llm.fake_provider import FakeProvider

    return FakeProvider()
