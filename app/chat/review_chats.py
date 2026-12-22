"""Weekly chat review: what to look at to make the tutor and the app better.

    python -m app.chat.review_chats --days 7 > chat-review.md

Markdown with: numbers for the week (replies, waiting times, cost), replies learners marked
«Báo sai» with the question before them, sessions where the learner said several times they did
not understand, the slowest replies, and the errors the apps met after their retries.

Learners' names are replaced by «[tên]» and nothing else that identifies them is printed, so the
file can go to teachers (hoccung-content/review/chat).
"""

import argparse
import asyncio
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db.models import ClientError, Conversation, Message, Profile
from app.db.session import sessionmaker

SUBJECT = {
    "math": "Toán",
    "physics": "Vật lí",
    "chemistry": "Hoá học",
    "literature": "Ngữ văn / Tiếng Việt",
    "english": "Tiếng Anh",
    "programming": "Lập trình",
}
STUCK = re.compile(r"(chưa|không|ko|k) hiểu|chịu|khó quá|hả\??$", re.IGNORECASE)
SLOW_MS = 10_000
FENCE = re.compile(r"```(suggest|visual)[\s\S]*?```")


def _clean(text: str, names: list[str], limit: int = 600) -> str:
    text = FENCE.sub("", text).strip()
    for n in names:
        if n:
            text = re.sub(re.escape(n), "[tên]", text, flags=re.IGNORECASE)
    text = text.replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + "…"


FIXED_KINDS = (
    ("quick", "phép tính / cảm ơn"),
    ("faq", "câu kiến thức"),
    ("off_topic", "ngoài lề"),
    ("opening", "lời chào mở phiên"),
)


def _fixed(rows: list, kind: str) -> int:
    """Replies the server wrote itself (no AI) of one kind."""
    return sum(
        1
        for m, _, _ in rows
        if m.model == "canned" and any(t.get("name") == kind for t in m.tool_calls or [])
    )


def _pct(values: list[int], p: float) -> str:
    if not values:
        return "–"
    v = sorted(values)[min(len(values) - 1, int(len(values) * p))]
    return f"{v / 1000:.1f}s"


async def build(days: int) -> str:
    since = datetime.now(UTC) - timedelta(days=days)
    async with sessionmaker()() as db:
        rows = (
            await db.execute(
                select(Message, Conversation.subject, Conversation.profile_id)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .where(Message.created_at >= since)
                .order_by(Message.conversation_id, Message.created_at)
            )
        ).all()
        names = {p.id: p.display_name for p in (await db.scalars(select(Profile))).all()}
        errors = (await db.scalars(select(ClientError).where(ClientError.created_at >= since))).all()

    by_conv: dict[str, list[tuple[Message, str, str]]] = defaultdict(list)
    for m, subject, pid in rows:
        by_conv[m.conversation_id].append((m, subject, pid))

    replies = [m for m, _, _ in rows if m.role == "assistant" and m.model != "canned"]
    first = [m.first_token_ms for m in replies if m.first_token_ms is not None]
    total = [m.total_ms for m in replies if m.total_ms is not None]
    per_subject = Counter(s for m, s, _ in rows if m.role == "assistant")
    out = [
        f"# Xem lại chat · {days} ngày đến {datetime.now(UTC):%d/%m/%Y}",
        "",
        "Tên học sinh được thay bằng «[tên]». Khối gợi ý và hình vẽ của AI được bỏ bớt cho dễ đọc.",
        "",
        "## Số liệu",
        "",
        f"- {len(by_conv)} phiên chat, {len(replies)} câu trả lời của AI, "
        f"chi phí {sum(m.cost_usd for m in replies):.2f} USD",
        "- Theo môn: " + ", ".join(f"{SUBJECT.get(s, s)} {n}" for s, n in per_subject.most_common()),
        f"- Chữ đầu tiên hiện ra sau: trung vị {_pct(first, 0.5)}, 90% dưới {_pct(first, 0.9)}",
        f"- Cả câu trả lời xong sau: trung vị {_pct(total, 0.5)}, 90% dưới {_pct(total, 0.9)}",
        f"- Báo sai: {sum(1 for m in replies if m.reported_wrong)} câu · lỗi phía app: {len(errors)}",
        "- Trả lời ngay không cần AI: " + ", ".join(f"{label} {_fixed(rows, k)}" for k, label in FIXED_KINDS),
        "",
    ]

    def context(conv: list[tuple[Message, str, str]], i: int) -> list[str]:
        pid = conv[i][2]
        lines = []
        if i > 0 and conv[i - 1][0].role == "user":
            lines.append(f"  - **Học sinh:** {_clean(conv[i - 1][0].content, [names.get(pid, '')])}")
        lines.append(f"  - **AI:** {_clean(conv[i][0].content, [names.get(pid, '')])}")
        return lines

    out += ["## Câu trả lời bị «Báo sai»", ""]
    found = False
    for conv in by_conv.values():
        for i, (m, subject, _) in enumerate(conv):
            if m.role == "assistant" and m.reported_wrong:
                found = True
                out.append(f"- {SUBJECT.get(subject, subject)} · {m.created_at:%d/%m %H:%M} · {m.model}")
                out += context(conv, i)
    out += ["", "_Không có._" if not found else "", ""]

    out += ["## Phiên học sinh nói chưa hiểu từ 2 lần", ""]
    found = False
    for conv in by_conv.values():
        stuck = [i for i, (m, _, _) in enumerate(conv) if m.role == "user" and STUCK.search(m.content)]
        if len(stuck) < 2:
            continue
        found = True
        m0, subject, pid = conv[0]
        out.append(f"- {SUBJECT.get(subject, subject)} · {m0.created_at:%d/%m %H:%M} · {len(stuck)} lần")
        for i in stuck[:3]:
            if i + 1 < len(conv):
                out += context(conv, i + 1)
    out += ["", "_Không có._" if not found else "", ""]

    out += [f"## Câu trả lời chậm (trên {SLOW_MS // 1000} giây)", ""]
    slow = sorted(
        ((m, s) for m, s, _ in rows if m.role == "assistant" and (m.total_ms or 0) > SLOW_MS),
        key=lambda x: -(x[0].total_ms or 0),
    )[:15]
    for m, subject in slow:
        tools = ", ".join(t.get("name", "") for t in m.tool_calls or []) or "không"
        out.append(
            f"- {m.total_ms / 1000:.1f}s (chữ đầu {(m.first_token_ms or 0) / 1000:.1f}s) · "
            f"{SUBJECT.get(subject, subject)} · {m.model} · công cụ: {tools} · {m.input_tokens} token vào"
        )
    out += ["", "_Không có._" if not slow else "", ""]

    out += ["## Lỗi phía app (sau khi đã tự thử lại)", ""]
    groups = Counter((e.platform, e.app_version or "?", e.where, e.code) for e in errors)
    for (platform, version, where, code), n in groups.most_common(30):
        out.append(f"- {n}× {where} · {code} · {platform} {version}")
    out += ["", "_Không có._" if not groups else ""]
    return "\n".join(out).rstrip() + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    print(asyncio.run(build(ap.parse_args().days)), end="")


if __name__ == "__main__":
    main()
