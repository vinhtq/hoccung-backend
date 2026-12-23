"""Tiếng Anh question generators, one per skill in curriculum/english.yaml (lớp 1–5, first cut).

The words and sentences live in hoccung-content (english/vocab.yaml, english/grammar.yaml), where
teachers can check them. A word skill asks, by difficulty: what an English word means (3 options),
which English word means a Vietnamese one (4 options), then to type the English word. A grammar
skill fills the blank of a sentence: the answer and one wrong word, then every wrong word, then
typing it (or all options again when the bank's answers are too long to type). The seed picks the
entry, the wrong options and their order, so (code, difficulty, seed) gives the same question.
"""

import random
from functools import lru_cache

import yaml

from app.config import get_settings
from app.learning.gen_literature import BLANK, choice
from app.learning.generators import Draft, Reject, gen

TYPE_FORMAT = "Viết từ tiếng Anh, ví dụ: red."


@lru_cache
def content() -> dict:
    root = get_settings().content_dir

    def load(path: str) -> dict:
        return yaml.safe_load((root / path).read_text(encoding="utf-8"))

    return {
        "skills": load("curriculum/english.yaml")["skills"],
        "vocab": load("english/vocab.yaml"),
        "grammar": load("english/grammar.yaml"),
    }


def q(s: str) -> str:
    return f"«{s}»"


def spellings(en: str) -> list[str]:
    """Accepted spellings: "grey/gray" gives grey and gray."""
    return [w.strip() for w in en.split("/") if w.strip()]


def typed(prompt: str, accept: list[str], explain: str) -> Draft:
    return Draft(
        prompt,
        "text",
        {"accept": accept, "display": accept[0], "tex": accept[0], "explain": explain},
        {"answer_format": TYPE_FORMAT},
    )


def word_question(topic: str, rng: random.Random, d: int) -> Draft:
    words = content()["vocab"][topic]
    en, vi = rng.choice(words)
    shown = spellings(en)[0]
    others = [w for w in words if w[1] != vi]
    explain = f"{shown} = {vi}."
    if d == 1:
        return choice(f"Từ {q(shown)} nghĩa là gì?", vi, [w[1] for w in others], rng, explain, n=3)
    if d == 2:
        wrong = [spellings(w[0])[0] for w in others]
        return choice(f"{q(vi).capitalize()} trong tiếng Anh là gì?", shown, wrong, rng, explain)
    return typed(f"Viết bằng tiếng Anh: {q(vi)}", spellings(en), explain)


def grammar_question(bank_name: str, rng: random.Random, d: int) -> Draft:
    bank = content()["grammar"][bank_name]
    item = rng.choice(bank["items"])
    sentence = item["s"].replace("___", BLANK)
    explain = f"{item['s'].replace('___', item['a'])} ({item['vi']})"
    ask = bank.get("ask", "Chọn từ đúng điền vào chỗ trống.")
    if d == 1:
        return choice(f"{ask}\n\n{sentence}", item["a"], item["w"][:1], rng, explain, n=2)
    if d == 2 or not bank.get("typed", True):
        if len(item["w"]) < 1:
            raise Reject
        return choice(f"{ask}\n\n{sentence}", item["a"], item["w"], rng, explain)
    return typed(f"Điền từ còn thiếu:\n\n{sentence}", [item["a"]], explain)


def _register() -> None:
    for skill in content()["skills"]:
        if "words" in skill:
            topic = skill["words"]
            gen(skill["code"])(lambda rng, d, topic=topic: word_question(topic, rng, d))
        elif "bank" in skill:
            bank = skill["bank"]
            gen(skill["code"])(lambda rng, d, bank=bank: grammar_question(bank, rng, d))
        else:
            raise ValueError(f"{skill['code']}: a skill needs `words` or `bank`")


_register()
