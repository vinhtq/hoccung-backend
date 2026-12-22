"""Replies that need no AI: the answer is known or obvious, so the server writes it at once
(no model call, no waiting, no AI turn used).

- The learner answers the tutor's sum with the right number: praise and a similar sum.
- The learner asks a plain sum («15 + 27 bằng bao nhiêu?»): the answer worked out step by step
  the way primary school writes it (đặt tính rồi tính), then one to try.
- «Cảm ơn», «tạm biệt»: a short friendly reply.

Everything else (a wrong answer, «chưa hiểu», a word problem, any other question) goes to the AI,
which explains better when something is not obvious.
"""

import random
import re

from app.orchestrator.arith import _ANSWER, _normalise, _num, expressions

_SIMPLE = re.compile(r"^(\d{1,4}) ([-+*/]) (\d{1,4})$")
# The learner's message is only a sum and words asking for its value.
_ASK = re.compile(
    r"^\s*(?:(?:thế|vậy|còn|cho mình hỏi|mình hỏi|tính)\s+)?(?P<expr>[\d\s()+\-*/.,]+?)\s*"
    r"(?:=|bằng|là)?\s*(?:bao nhiêu|mấy|gì|\?)?\s*(?:ạ|ả|vậy|thế|nhỉ|nha|nhé|ơi)?\s*\??\s*$"
)
_THANKS = re.compile(
    r"^\s*(?:dạ\s+|vâng\s+|ok\s+|oke\s+)?(?:mình\s+|em\s+|con\s+)?"
    r"(?:cảm ơn|cám ơn|thank you|thanks)"
    r"(?:\s+(?:bạn|nhé|nha|nhiều|ạ))*\s*[!.😊❤️]*\s*$",
    re.IGNORECASE,
)
_BYE = re.compile(
    r"^\s*(?:mình\s+|em\s+|con\s+)?"
    r"(?:tạm biệt|bye|bai bai|bái bai|chào bạn nhé|mình đi ngủ đây|mình nghỉ đây)"
    r"(?:\s+(?:bạn|nhé|nha|ạ))*\s*[!.😊👋]*\s*$",
    re.IGNORECASE,
)
PRAISE = ["Đúng rồi! 🎉", "Chính xác! 👏", "Giỏi quá, đúng rồi! ⭐", "Đúng luôn! 💪"]
SIGN = {"+": "+", "-": "−", "*": "×", "/": ":"}


def _suggest(items: list[str]) -> str:
    quoted = ", ".join(f'"{s}"' for s in items)
    return f"\n\n```suggest\n[{quoted}]\n```"


def _digits(n: int) -> list[int]:
    return [int(c) for c in reversed(str(n))]


def _steps_add(a: int, b: int) -> list[str]:
    places = ["hàng đơn vị", "hàng chục", "hàng trăm", "hàng nghìn"]
    da, db = _digits(a), _digits(b)
    carry, out = 0, []
    for i in range(max(len(da), len(db))):
        x, y = (da[i] if i < len(da) else 0), (db[i] if i < len(db) else 0)
        s = x + y + carry
        extra = f" + {carry} (nhớ)" if carry else ""
        if s >= 10:
            out.append(f"{places[i]}: {x} + {y}{extra} = {s}, viết **{s % 10}** nhớ 1")
        else:
            out.append(f"{places[i]}: {x} + {y}{extra} = **{s}**")
        carry = s // 10
    if carry:
        out.append(f"còn nhớ 1, viết **1** ở {places[len(out)] if len(out) < 4 else 'hàng tiếp theo'}")
    return out


def _steps_sub(a: int, b: int) -> list[str]:
    places = ["hàng đơn vị", "hàng chục", "hàng trăm", "hàng nghìn"]
    da, db = _digits(a), _digits(b)
    borrow, out = 0, []
    for i in range(len(da)):
        x, y = da[i], (db[i] if i < len(db) else 0) + borrow
        if i >= len(db) and not borrow and i == len(da) - 1 and x == 0:
            break
        lead = f"{y - borrow} thêm 1 (nhớ) là {y}; " if borrow else ""
        if x < y:
            out.append(
                f"{places[i]}: {lead}{x} không trừ được {y}, lấy {x + 10} − {y} = **{x + 10 - y}**, nhớ 1"
            )
            borrow = 1
        else:
            out.append(f"{places[i]}: {lead}{x} − {y} = **{x - y}**")
            borrow = 0
    return out


def _similar(op: str, a: int, b: int, rng: random.Random) -> tuple[int, int]:
    """Same operation and size; keeps a carry or borrow when the original had one."""

    def size(n: int) -> tuple[int, int]:
        return (10 ** (len(str(n)) - 1) if n >= 10 else 1, 10 ** len(str(n)) - 1)

    for _ in range(200):
        x, y = rng.randint(*size(a)), rng.randint(*size(b))
        if (x, y) == (a, b):
            continue
        if op == "+":
            if ((a % 10 + b % 10) >= 10) == ((x % 10 + y % 10) >= 10):
                return x, y
        elif op == "-":
            if x > y and ((a % 10 < b % 10) == (x % 10 < y % 10)):
                return x, y
        elif op == "*":
            return x, y
        elif op == "/":
            y = rng.randint(2, 9) if b < 10 else y
            q = rng.randint(2, 9)
            if a % b == 0:
                return q * y, y  # an exact division again
            return q * y + rng.randint(1, y - 1), y  # with a remainder again
    return a + 1, b


def _sum_text(a: int, op: str, b: int) -> str:
    return f"{a} {SIGN[op]} {b}"


def _parse(expr: str) -> tuple[int, str, int] | None:
    m = _SIMPLE.match(expr)
    if not m:
        return None
    a, op, b = int(m[1]), m[2], int(m[3])
    if op == "-" and b > a:
        return None  # negative numbers: not primary, let the AI handle it
    if op == "/" and b == 0:
        return None
    if op == "*" and a * b > 100_000:
        return None
    return a, op, b


def _worked(a: int, op: str, b: int) -> str:
    text = _sum_text(a, op, b)
    if op == "+":
        lines = _steps_add(a, b) if a >= 10 or b >= 10 else []
        head = f"**{text} = {a + b}**"
    elif op == "-":
        lines = _steps_sub(a, b) if a >= 10 else []
        head = f"**{text} = {a - b}**"
    elif op == "*":
        head = f"**{text} = {a * b}**"
        lines = (
            [f"{a} × {b} nghĩa là {b} lần số {a}: " + " + ".join([str(a)] * b) + f" = {a * b}"]
            if b <= 5
            else []
        )
    else:
        q, r = divmod(a, b)
        head = f"**{text} = {q}**" + (f" dư **{r}**" if r else "")
        lines = [f"vì {q} × {b} = {q * b}" + (f", {a} − {q * b} = {r} là số dư" if r else "")]
    body = head
    if lines:
        body += ".\n\nCách làm (đặt tính rồi tính, từ phải sang trái):\n" if op in "+-" else ".\n\n"
        body += "\n".join(f"- {s}" for s in lines) if op in "+-" else lines[0][0].upper() + lines[0][1:] + "."
    return body


def quick_reply(
    subject: str,
    user_text: str,
    last_tutor: str | None,
    rng: random.Random | None = None,
    linked_question: bool = False,
) -> str | None:
    """The full reply (with its suggest block), or None when the AI should answer."""
    rng = rng or random.Random()
    text = user_text.strip()
    if _THANKS.match(text):
        return "Không có gì nè! 😊 Mình học tiếp nhé?" + _suggest(
            ["Cho mình bài tương tự", "Mình muốn học phần khác", "Mình nghỉ đây"]
        )
    if _BYE.match(text):
        return "Tạm biệt bạn nhé! 👋 Hôm nay bạn học chăm lắm. Hẹn gặp lại!" + _suggest(
            ["Cho mình thêm một bài nữa"]
        )
    if subject != "math" or linked_question:
        return None  # a question from homework or practice: the AI looks at the learner's own attempt

    # 1. The right answer to the tutor's last sum.
    answer = _ANSWER.match(text)
    if answer and last_tutor:
        asked = _asked_sum(last_tutor)
        if asked is None:
            return None
        a, op, b = asked
        value = _value(a, op, b)
        if value is None or _num(answer.group(1)) != value:
            return None  # wrong: the AI explains where it went wrong
        x, y = _similar(op, a, b, rng)
        return (
            f"{rng.choice(PRAISE)} **{_sum_text(a, op, b)} = {answer.group(1)}**.\n\n"
            f"Bạn thử bài này nhé: **{_sum_text(x, op, y)} = ?**"
            + _suggest(["Gợi ý cho mình", "Cho mình bài khó hơn", "Mình muốn học phần khác"])
        )

    # 2. A plain sum asked by the learner.
    m = _ASK.match(_normalise(text))
    if m:
        found = expressions(m.group("expr"))
        if len(found) == 1:
            parsed = _parse(found[0][0])
            if parsed:
                a, op, b = parsed
                x, y = _similar(op, a, b, rng)
                return (
                    _worked(a, op, b)
                    + f"\n\nGiờ bạn thử tự làm nhé: **{_sum_text(x, op, y)} = ?**"
                    + _suggest(["Gợi ý cho mình", "Giải thích lại cách làm", "Cho mình bài khó hơn"])
                )
    return None


def _value(a: int, op: str, b: int):
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    return None if a % b else a // b  # a division with remainder needs the AI (two numbers)


def _asked_sum(tutor: str) -> tuple[int, str, int] | None:
    """The sum the tutor's last message asks for: its last expression, not already followed by its
    result, with a question after it («= ?», «bằng mấy?», «?»)."""
    norm = _normalise(re.sub(r"```[\s\S]*?```", "", tutor)).replace("**", "")
    found = list(re.finditer(r"(\d{1,4}) ([-+*/]) (\d{1,4})", re.sub(r"\s*([-+*/])\s*", r" \1 ", norm)))
    if not found:
        return None
    last = found[-1]
    tail = re.sub(r"\s*([-+*/])\s*", r" \1 ", norm)[last.end() :]
    if re.match(r"\s*=\s*\d", tail):
        return None  # "9 + 1 = 10": an example, not a question
    spaced = re.sub(r"\s*([-+*/])\s*", r" \1 ", norm)
    before = spaced[max(0, last.start() - 25) : last.start()]
    asks = "?" in tail[:40] or re.search(r"bằng (mấy|bao nhiêu)|là (mấy|bao nhiêu)", tail[:40])
    # "Tính: 33 × 2" (the colon reads as a division sign after _normalise)
    if not asks and not re.search(r"\b(tính|đặt tính rồi tính)\s*[:/]?\s*$", before):
        return None
    return _parse(last.group(0))
