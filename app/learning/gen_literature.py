"""Ngữ văn question generators, one per skill in curriculum/literature.yaml (plan §4.5, Phase 2).

Unlike maths and science there is nothing to compute: the knowledge lives in hoccung-content
(literature/wordlists.yaml, passages.yaml, bank.yaml), written there so teachers can check it.
Generators turn those lists into questions (which word is spelled right, which device a sentence
uses, what an idiom means…); the seed picks the entry, the distractors and the order of options,
so the same (code, difficulty, seed) still gives the same question. A poem's form is computed
from its lines. Reading skills draw hand-written questions from the bank.

Answers are a choice, or a short typed word (kind "text", graded by grading._grade_text). The key
carries an explanation, shown with the answer once it is revealed.
"""

import random
import re
from functools import lru_cache

import yaml

from app.config import get_settings
from app.learning.generators import Draft, Reject, gen


@lru_cache
def content() -> dict:
    root = get_settings().content_dir / "literature"

    def load(name: str) -> dict:
        return yaml.safe_load((root / name).read_text(encoding="utf-8"))

    passages = {p["id"]: p for p in load("passages.yaml")["passages"]}
    return {"words": load("wordlists.yaml"), "passages": passages, "bank": load("bank.yaml")["items"]}


def W() -> dict:
    return content()["words"]


# ---------------------------------------------------------------- building questions

BLANK = "……"


def show(text: str) -> str:
    """Markdown-safe: '___' would render as a rule or emphasis."""
    return text.replace("___", BLANK)


def passage_data(pid: str) -> dict:
    p = content()["passages"][pid]
    return {k: p[k] for k in ("title", "author", "origin", "form")} | {"text": p["text"].strip()}


def choice(
    prompt: str,
    right: str,
    wrong: list[str],
    rng: random.Random,
    explain: str = "",
    n: int = 4,
    passage: str | None = None,
    shuffle: bool = True,
) -> Draft:
    options = [right, *[w for w in dict.fromkeys(wrong) if w != right]]
    if len(options) < 2:
        raise Reject
    options = [right, *rng.sample(options[1:], min(n - 1, len(options) - 1))]
    if shuffle:
        rng.shuffle(options)
    i = options.index(right)
    data: dict = {"choices": options}
    if passage:
        data["passage"] = passage_data(passage)
    return Draft(prompt, "choice", {"index": i, "display": str(i), "tex": right, "explain": explain}, data)


def typed(prompt: str, accept: list[str], explain: str = "", passage: str | None = None) -> Draft:
    data: dict = {}
    if passage:
        data["passage"] = passage_data(passage)
    return Draft(
        prompt,
        "text",
        {"accept": accept, "display": accept[0], "tex": accept[0], "explain": explain},
        data,
    )


def q(s: str) -> str:
    return f"«{s}»"


# ---------------------------------------------------------------- Tiếng Việt lớp 2–5


@gen("v2.spelling")
def _(rng, d):
    groups = W()["spelling"]
    cat = rng.choice(list(groups))
    pairs = groups[cat]
    right, wrong = rng.choice(pairs)
    others = [p for p in pairs if p[0] != right]
    note = f"Viết đúng: {q(right)} ({cat})."
    if d == 1:
        return choice("Từ nào viết đúng chính tả?", right, [wrong], rng, note, n=2)
    if d == 2:
        return choice("Chọn từ viết đúng chính tả.", right, [wrong, *[p[1] for p in others]], rng, note)
    return choice(
        "Từ nào viết SAI chính tả?",
        wrong,
        [p[0] for p in others],
        rng,
        f"{q(wrong)} viết sai, phải viết là {q(right)} ({cat}).",
    )


TYPE_NAMES = {"sự vật": "sự vật", "hoạt động": "hoạt động", "đặc điểm": "đặc điểm"}


@gen("v2.word_types")
def _(rng, d):
    types = W()["word_types"]
    cat = rng.choice(list(types))
    word = rng.choice(types[cat])
    others = [w for c, ws in types.items() if c != cat for w in ws]
    if d == 1:
        return choice(
            f"Từ {q(word)} là từ chỉ gì?",
            cat,
            [c for c in types if c != cat],
            rng,
            f"{q(word)} là từ chỉ {cat}.",
            shuffle=False,
        )
    if d == 2:
        return choice(
            f"Từ nào là từ chỉ {cat}?", word, rng.sample(others, 3), rng, f"{q(word)} là từ chỉ {cat}."
        )
    right = ", ".join(rng.sample(types[cat], 3))
    wrong = [", ".join([*rng.sample(types[cat], 2), rng.choice(others)]) for _ in range(3)]
    wrong = [", ".join(rng.sample(w.split(", "), 3)) for w in wrong]
    return choice(
        f"Dòng nào gồm toàn từ chỉ {cat}?",
        right,
        wrong,
        rng,
        f"Các từ {right} đều là từ chỉ {cat}; mỗi dòng còn lại có một từ thuộc loại khác.",
    )


@gen("v4.sentence_purpose")
def _(rng, d):
    kinds = W()["sentence_purpose"]
    meaning = W()["sentence_purpose_meaning"]
    kind = rng.choice(list(kinds))
    s = rng.choice(kinds[kind])
    if d == 1:
        return choice(
            f"Câu {q(s)} thuộc kiểu câu nào?",
            kind,
            [k for k in kinds if k != kind],
            rng,
            f"Câu dùng để {meaning[kind]} là {kind}.",
            shuffle=False,
        )
    if d == 2:
        return choice(
            f"Câu nào là {kind}?",
            s,
            [rng.choice(kinds[k]) for k in kinds if k != kind],
            rng,
            f"{q(s)} dùng để {meaning[kind]}.",
        )
    return choice(
        f"Câu {q(s)} dùng để làm gì?",
        meaning[kind].capitalize(),
        [meaning[k].capitalize() for k in kinds if k != kind],
        rng,
        f"Đây là {kind}: câu dùng để {meaning[kind]}.",
    )


MARKS = {
    ".": "Dấu chấm (.)",
    ",": "Dấu phẩy (,)",
    "?": "Dấu chấm hỏi (?)",
    "!": "Dấu chấm than (!)",
    ":": "Dấu hai chấm (:)",
}


@gen("v4.punctuation")
def _(rng, d):
    if d == 1:
        kind, mark = rng.choice([("câu kể", "."), ("câu hỏi", "?"), ("câu cảm", "!")])
        s = rng.choice(W()["sentence_purpose"][kind])
        sentence, ans = s[:-1] + BLANK, mark
    else:
        pool = [p for p in W()["punctuation"] if (p[1] in ",.?!") == (d == 2)]
        sentence, ans = rng.choice(pool)
        sentence = show(sentence)
    return choice(
        f"Chọn dấu câu thích hợp điền vào chỗ trống: {q(sentence)}",
        MARKS[ans],
        [v for k, v in MARKS.items() if k != ans],
        rng,
        f"Điền {MARKS[ans].lower()}.",
    )


@gen("v5.synonyms")
def _(rng, d):
    groups = W()["synonyms"]
    g = rng.choice(groups)
    others = [x for x in groups if x is not g]
    if d == 1:
        w, s = rng.sample(g, 2)
        return choice(
            f"Từ nào đồng nghĩa với {q(w)}?",
            s,
            [rng.choice(o) for o in rng.sample(others, 3)],
            rng,
            f"Nhóm từ đồng nghĩa: {', '.join(g)}.",
        )
    if d == 2:
        if len(g) < 3:
            raise Reject
        out = rng.choice(rng.choice(others))
        members = rng.sample(g, 3)
        return choice(
            f"Từ nào không cùng nhóm nghĩa với các từ còn lại: {', '.join(rng.sample([*members, out], 4))}?",
            out,
            members,
            rng,
            f"{', '.join(members)} là các từ đồng nghĩa; {q(out)} thuộc nhóm nghĩa khác.",
        )
    if len(g) < 3:
        raise Reject
    right = ", ".join(rng.sample(g, 3))
    wrong = []
    for o in rng.sample(others, 3):
        if len(o) < 2:
            raise Reject
        stranger = rng.choice(rng.choice([x for x in groups if x is not o and x is not g]))
        wrong.append(", ".join(rng.sample([*rng.sample(o, 2), stranger], 3)))
    wrong = [w for w in wrong if len(set(w.split(", "))) == 3 and not set(w.split(", ")) <= set(g)]
    return choice("Dòng nào gồm các từ đồng nghĩa?", right, wrong, rng, f"{right} là các từ đồng nghĩa.")


@gen("v5.antonyms")
def _(rng, d):
    pairs = W()["antonyms"]
    word, accept = rng.choice(pairs)
    others = [p for p in pairs if p[0] != word]
    note = f"Từ trái nghĩa với {q(word)}: {', '.join(accept)}."
    if d == 1:
        return choice(
            f"Từ trái nghĩa với {q(word)} là",
            accept[0],
            [rng.choice([o[0], *o[1]]) for o in rng.sample(others, 3)],
            rng,
            note,
        )
    if d == 2:
        return typed(f"Viết một từ trái nghĩa với {q(word)}.", accept, note)
    syn = [g for g in W()["synonyms"] if len(g) >= 2]
    wrong = [" – ".join(rng.sample(g, 2)) for g in rng.sample(syn, 3)]
    return choice(
        "Cặp từ nào là cặp từ trái nghĩa?",
        f"{word} – {accept[0]}",
        wrong,
        rng,
        f"{q(word)} và {q(accept[0])} có nghĩa trái ngược nhau; các cặp còn lại là từ đồng nghĩa.",
    )


# ---------------------------------------------------------------- lớp 6–8


STRUCT = ("từ đơn", "từ ghép", "từ láy")


@gen("v6.word_structure")
def _(rng, d):
    ws = W()["word_structure"]
    kind = rng.choice(STRUCT)
    word = rng.choice(ws[kind])
    if d == 1:
        return choice(
            f"Từ {q(word)} thuộc loại từ nào?",
            kind.capitalize(),
            [k.capitalize() for k in STRUCT if k != kind],
            rng,
            f"{q(word)} là {kind}.",
            shuffle=False,
        )
    if d == 2:
        others = [w for k in STRUCT if k != kind for w in ws[k]]
        return choice(f"Từ nào là {kind}?", word, rng.sample(others, 3), rng, f"{q(word)} là {kind}.")
    trap = rng.choice(ws["traps"])
    return choice(
        "Từ nào KHÔNG phải là từ láy?",
        trap,
        rng.sample(ws["từ láy"], 3),
        rng,
        f"{q(trap)} là từ ghép: các tiếng đều có nghĩa, chúng chỉ giống nhau một phần về âm.",
    )


BASIC = ("so sánh", "nhân hoá", "ẩn dụ")
ADVANCED = ("hoán dụ", "nói quá", "nói giảm nói tránh", "điệp ngữ")


def _rhetoric(rng: random.Random, d: int, devices: tuple[str, ...]) -> Draft:
    examples = W()["rhetoric"]
    dev = rng.choice(devices)
    s = rng.choice(examples[dev])
    all_devs = list(examples)
    if d == 2:
        others = [rng.choice(examples[x]) for x in rng.sample([x for x in all_devs if x != dev], 3)]
        return choice(
            f"Câu nào sử dụng biện pháp tu từ {dev}?",
            s,
            others,
            rng,
            f"{q(s)} dùng biện pháp {dev}.",
        )
    pool = [x for x in (devices if d == 1 else all_devs) if x != dev]
    if len(pool) < 3:
        pool += [x for x in all_devs if x != dev and x not in pool]
    return choice(
        f"Câu {q(s)} sử dụng biện pháp tu từ nào?",
        dev.capitalize(),
        [x.capitalize() for x in pool],
        rng,
        f"Biện pháp {dev}.",
    )


@gen("v6.rhetoric_basic")
def _(rng, d):
    return _rhetoric(rng, d, BASIC)


@gen("v7.rhetoric_advanced")
def _(rng, d):
    return _rhetoric(rng, d, ADVANCED)


@gen("v6.idioms")
def _(rng, d):
    idioms = W()["idioms"]
    idiom, meaning, example = rng.choice(idioms)
    others = [x for x in idioms if x[0] != idiom]
    note = f"{q(idiom)}: {meaning}."
    if d == 1:
        return choice(
            f"Thành ngữ {q(idiom)} có nghĩa là gì?",
            meaning.capitalize(),
            [o[1].capitalize() for o in rng.sample(others, 3)],
            rng,
            note,
        )
    if d == 2:
        return choice(
            f"Thành ngữ nào có nghĩa: {q(meaning)}?", idiom, [o[0] for o in rng.sample(others, 3)], rng, note
        )
    return choice(
        f"Chọn thành ngữ thích hợp điền vào chỗ trống: {q(show(example))}",
        idiom,
        [o[0] for o in rng.sample(others, 3)],
        rng,
        note,
    )


@gen("v7.proverbs")
def _(rng, d):
    items = W()["proverbs"]
    text, meaning, theme = rng.choice(items)
    others = [x for x in items if x[0] != text]
    note = f"{q(text)}: {meaning}."
    if d == 1:
        return choice(
            f"Câu tục ngữ {q(text)} có nghĩa là gì?",
            meaning.capitalize(),
            [o[1].capitalize() for o in rng.sample(others, 3)],
            rng,
            note,
        )
    if d == 2:
        return choice(
            f"Câu tục ngữ nào khuyên hoặc nói về điều sau: {q(meaning)}?",
            text,
            [o[0] for o in rng.sample(others, 3)],
            rng,
            note,
        )
    themes = sorted({x[2] for x in items})
    return choice(
        f"Câu tục ngữ {q(text)} thuộc nhóm tục ngữ nào?",
        f"Tục ngữ về {theme}",
        [f"Tục ngữ về {t}" for t in themes if t != theme],
        rng,
        note,
        shuffle=False,
    )


@gen("v8.sino_vietnamese")
def _(rng, d):
    entries = W()["sino_vietnamese"]
    if d == 3:
        elem, senses = rng.choice(W()["sino_homonyms"])
        word, meaning = rng.choice(senses)
        wrong = [m for _, m in senses if m != meaning]
        wrong += [e[1] for e in rng.sample(entries, 4) if e[1] not in wrong and e[1] != meaning]
        return choice(
            f"Yếu tố Hán Việt {q(elem)} trong từ {q(word)} có nghĩa là gì?",
            meaning,
            wrong,
            rng,
            "Cùng một yếu tố có thể có nhiều nghĩa: "
            + "; ".join(f"{q(elem)} trong {q(w)} là {q(m)}" for w, m in senses)
            + ".",
        )
    elem, meaning, words = rng.choice(entries)
    others = [e for e in entries if e[1] != meaning]
    word = rng.choice(words)
    note = f"{q(elem)} nghĩa là {q(meaning)}, như trong {', '.join(words)}."
    if d == 1:
        return choice(
            f"Yếu tố Hán Việt {q(elem)} trong từ {q(word)} có nghĩa là gì?",
            meaning,
            [o[1] for o in rng.sample(others, 3)],
            rng,
            note,
        )
    wrong = [rng.choice(o[2]) for o in rng.sample(others, 3)]
    if any(elem in w.split() for w in wrong):
        raise Reject
    return choice(f"Từ nào có yếu tố Hán Việt mang nghĩa {q(meaning)}?", word, wrong, rng, note)


def _syllables(line: str) -> int:
    return len(re.sub(r"[^\w\s]", " ", line).split())


FORMS = [
    "Lục bát",
    "Thất ngôn bát cú Đường luật",
    "Thất ngôn tứ tuyệt Đường luật",
    "Thơ năm chữ",
    "Thơ bốn chữ",
    "Song thất lục bát",
]


def poem_form(text: str) -> tuple[str, int, list[int]]:
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    counts = [_syllables(ln) for ln in lines]
    if all(c == 7 for c in counts) and len(lines) in (4, 8):
        return (FORMS[1] if len(lines) == 8 else FORMS[2]), len(lines), counts
    if all(c == (6, 8)[i % 2] for i, c in enumerate(counts)):
        return FORMS[0], len(lines), counts
    if all(c == 5 for c in counts):
        return FORMS[3], len(lines), counts
    if all(c == 4 for c in counts):
        return FORMS[4], len(lines), counts
    raise ValueError(f"unknown poem form: {counts}")


@gen("v7.poem_form")
def _(rng, d):
    poems = [p for p in content()["passages"].values() if p["form"] == "poem"]
    pick = {1: (FORMS[0], FORMS[3]), 2: (FORMS[1], FORMS[2])}.get(d)
    pool = [p for p in poems if pick is None or poem_form(p["text"])[0] in pick]
    p = rng.choice(pool)
    form, n_lines, counts = poem_form(p["text"])
    who = (
        f"Bài ca dao {q(p['title'])}"
        if p["author"] == "Ca dao"
        else f"Bài thơ {q(p['title'])} ({p['author']})"
    )
    if d < 3:
        return choice(
            f"{who} được viết theo thể thơ nào?",
            form,
            [f for f in FORMS if f != form],
            rng,
            f"Bài thơ có {n_lines} dòng, số chữ mỗi dòng: {', '.join(map(str, counts))}: thể {form.lower()}.",
            passage=p["id"],
        )
    shape = (
        f"{n_lines} câu, xen kẽ câu 6 chữ và câu 8 chữ"
        if form == FORMS[0]
        else f"{n_lines} câu, mỗi câu {counts[0]} chữ"
    )
    wrong = [f"{n} câu, mỗi câu {c} chữ" for n in (4, 8) for c in (5, 7)] + [
        "4 câu, xen kẽ câu 6 chữ và câu 8 chữ"
    ]
    return choice(
        "Bài thơ trên có bao nhiêu câu, mỗi câu mấy chữ?",
        shape,
        [w for w in wrong if w != shape],
        rng,
        f"Đếm số dòng và số tiếng mỗi dòng: {', '.join(map(str, counts))}.",
        passage=p["id"],
    )


# ---------------------------------------------------------------- lớp 9–12

MODES = ["tự sự", "miêu tả", "biểu cảm", "nghị luận", "thuyết minh"]
MODE_LEVEL = {"tự sự": 1, "miêu tả": 1, "biểu cảm": 2, "thuyết minh": 2, "nghị luận": 3}


@gen("v9.expression_modes")
def _(rng, d):
    prose = [p for p in content()["passages"].values() if p["form"] == "prose" and MODE_LEVEL[p["mode"]] == d]
    p = rng.choice(prose)
    return choice(
        "Phương thức biểu đạt chính của văn bản trên là gì?",
        p["mode"].capitalize(),
        [m.capitalize() for m in MODES if m != p["mode"]],
        rng,
        f"Văn bản chủ yếu dùng phương thức {p['mode']}.",
        passage=p["id"],
    )


@gen("v12.argument_methods")
def _(rng, d):
    methods = W()["argument_methods"]
    m = rng.choice(list(methods))
    s = rng.choice(methods[m])
    if d == 2:
        return choice(
            f"Đoạn nào sử dụng thao tác lập luận {m}?",
            s,
            [rng.choice(methods[x]) for x in rng.sample([x for x in methods if x != m], 3)],
            rng,
            f"Đoạn {q(s)} dùng thao tác {m}.",
        )
    return choice(
        f"Đoạn văn sau chủ yếu sử dụng thao tác lập luận nào? {q(s)}",
        m.capitalize(),
        [x.capitalize() for x in methods if x != m],
        rng,
        f"Thao tác {m}.",
    )


# ---------------------------------------------------------------- reading skills: the bank


def _bank(skill: str):
    def generator(rng: random.Random, d: int) -> Draft:
        items = [it for it in content()["bank"] if it["skill"] == skill]
        level = [it for it in items if it["difficulty"] == d] or items
        it = rng.choice(level)
        if "accept" in it:
            return typed(it["prompt"], it["accept"], it.get("explain", ""), it.get("passage"))
        return choice(
            it["prompt"], it["answer"], it["wrong"], rng, it.get("explain", ""), passage=it.get("passage")
        )

    return generator


BANK_SKILLS = (
    "v6.narrative_reading",
    "v8.poem_reading",
    "v9.argument_reading",
    "v10.info_reading",
    "v11.rhetoric_effect",
)
for _code in BANK_SKILLS:
    gen(_code)(_bank(_code))
