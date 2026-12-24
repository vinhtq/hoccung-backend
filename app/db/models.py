"""Core tables (plan §7, account model in docs/02-screen-index.md).

Types are kept portable (no Postgres-only columns yet) so development and tests run on SQLite.
pgvector tables arrive with the knowledge layer.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    false,
    true,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def now() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return uuid.uuid4().hex


class Base(DeclarativeBase):
    pass


class Family(Base):
    """The paying household. Owns the plan and every learner profile."""

    __tablename__ = "families"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    # trial | active | grace | paused | cancelled
    status: Mapped[str] = mapped_column(String(16), default="trial")
    plan: Mapped[str] = mapped_column(String(16), default="family")
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Test accounts only: no daily limit on AI turns (set by hand in the database).
    unlimited: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    users: Mapped[list["User"]] = relationship(back_populates="family")
    profiles: Mapped[list["Profile"]] = relationship(back_populates="family", order_by="Profile.created_at")


class User(Base):
    """An adult login (parent, admin, or a 16+ learner who owns their account)."""

    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(120))
    # parent | admin
    role: Mapped[str] = mapped_column(String(16), default="parent")
    # scrypt hash (app/account/security.py); None for accounts that only use email links.
    password_hash: Mapped[str | None] = mapped_column(String(200))
    family_id: Mapped[str] = mapped_column(ForeignKey("families.id"))
    # The Sunday email about the children's week (app/learning/weekly_mail.py): on unless the parent
    # turns it off; mail_token signs the one-click "turn off" link; the last week sent.
    weekly_email: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    mail_token: Mapped[str | None] = mapped_column(String(32))
    weekly_sent: Mapped[str | None] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    family: Mapped[Family] = relationship(back_populates="users")


class Profile(Base):
    """A learner. Under-16 learners have no login of their own."""

    __tablename__ = "profiles"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    family_id: Mapped[str] = mapped_column(ForeignKey("families.id"), index=True)
    display_name: Mapped[str] = mapped_column(String(60))
    birth_year: Mapped[int] = mapped_column(Integer)
    grade: Mapped[int | None] = mapped_column(Integer)
    avatar: Mapped[str] = mapped_column(String(32), default="owl")
    # Hash of the optional 4-digit PIN used on a shared device.
    pin_hash: Mapped[str | None] = mapped_column(String(128))
    # Short notes the learner can see and edit ("friend memory", plan §4.7).
    memory: Mapped[dict] = mapped_column(JSON, default=dict)
    # Textbook series the learner's school uses (app/learning/books.py SERIES), set by a parent.
    book_series: Mapped[str] = mapped_column(String(8), default="kntt", server_default="kntt")
    # subject → weeks the class is ahead (+) or behind (−) the calendar, set by "đang học chương…".
    study_offset: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    # Rewards (app/learning/rewards.py): stars earned, sticker id → how many, and whether the fun
    # effects show (None = by school level: on for lớp 1–5, off from lớp 6; a parent can change it).
    stars: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    stickers: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    fun_effects: Mapped[bool | None] = mapped_column(Boolean)
    # Games and interests (app/learning/fun.py): {"interests": [...], "best": {game: score},
    # "bosses": [stage codes won], "runs": {run id: {...}}}.
    fun: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    # Giải đấu tuần (app/learning/league.py): only when a parent turns it on.
    league_on: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Deleted by a parent: hidden everywhere, its learning data kept (soft delete).
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    family: Mapped[Family] = relationship(back_populates="profiles")


class LoginToken(Base):
    """A one-time magic-link token. Only its hash is stored."""

    __tablename__ = "login_tokens"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AuthSession(Base):
    """A browser session. The cookie holds the raw token; the table holds its hash."""

    __tablename__ = "auth_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    # The learner currently using this device ("Ai đang học?"); null while in the parent area.
    profile_id: Mapped[str | None] = mapped_column(ForeignKey("profiles.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    user: Mapped[User] = relationship()


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"), index=True)
    subject: Mapped[str] = mapped_column(String(16))
    # friend | tutor
    mode: Mapped[str] = mapped_column(String(8), default="tutor")
    # Set when the learner opened the chat from a practice or homework question ("Hỏi Học cùng").
    item_id: Mapped[str | None] = mapped_column(ForeignKey("items.id"))
    title: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Deleted by the learner from "Gần đây": hidden from the list, kept for reports (soft delete).
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", order_by="Message.created_at", cascade="all, delete-orphan"
    )


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    # user | assistant
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    # Which tool calls backed the answer (plan §4.7 "logging"): [{name, arguments, output}]
    tool_calls: Mapped[list] = mapped_column(JSON, default=list)
    # full | saver (assistant messages only)
    tier: Mapped[str | None] = mapped_column(String(8))
    model: Mapped[str | None] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    reported_wrong: Mapped[bool] = mapped_column(Boolean, default=False)
    # How long the learner waited (assistant replies): to the first word, and to the end.
    first_token_ms: Mapped[int | None] = mapped_column(Integer)
    total_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class Item(Base):
    """One question. Generated items belong to the learner they were made for (plan §4.5)."""

    __tablename__ = "items"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    # Owner of a generated item; null for a shared, reviewed bank item (later).
    profile_id: Mapped[str | None] = mapped_column(ForeignKey("profiles.id"), index=True)
    subject: Mapped[str] = mapped_column(String(16))
    skill: Mapped[str] = mapped_column(String(48), index=True)
    # "<skill code>@<generator version>", with the seed it rebuilds the same question
    generator: Mapped[str | None] = mapped_column(String(64))
    seed: Mapped[int | None] = mapped_column(Integer)
    difficulty: Mapped[int] = mapped_column(Integer, default=2)
    # number | expression | set | pair | inequality | choice
    kind: Mapped[str] = mapped_column(String(16))
    prompt: Mapped[str] = mapped_column(Text)
    # choices, answer_format, steps (whether working steps are checked)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    # The key; never sent to the client until the item is solved or revealed.
    answer: Mapped[dict] = mapped_column(JSON, default=dict)
    verified_by: Mapped[str] = mapped_column(String(16), default="sympy")
    # active | reported (hidden until an admin checks it) | hidden
    status: Mapped[str] = mapped_column(String(12), default="active", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Assignment(Base):
    """A homework set: items chosen by the learner model, with a due date (plan §4.5)."""

    __tablename__ = "assignments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"), index=True)
    subject: Mapped[str] = mapped_column(String(16), default="math")
    title: Mapped[str] = mapped_column(String(120))
    # learner | parent
    created_by: Mapped[str] = mapped_column(String(8), default="learner")
    created_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # A parent's challenge: what the learner gets for finishing the set ("Cuối tuần đi công viên").
    # When the set is finished: done_at is set and the parent sees it until seen_at.
    challenge: Mapped[str | None] = mapped_column(String(120))
    challenge_done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    challenge_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Deleted by the learner or a parent: hidden from every list, its attempts kept (soft delete).
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    items: Mapped[list["AssignmentItem"]] = relationship(
        order_by="AssignmentItem.position", cascade="all, delete-orphan"
    )


class AssignmentItem(Base):
    __tablename__ = "assignment_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    assignment_id: Mapped[str] = mapped_column(ForeignKey("assignments.id"), index=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id"))
    position: Mapped[int] = mapped_column(Integer)
    # weak | current | review: why the learner model picked it
    reason: Mapped[str] = mapped_column(String(12))

    item: Mapped[Item] = relationship()


class Attempt(Base):
    """One answer to one item. Unreadable answers are not stored (they don't count as a try)."""

    __tablename__ = "attempts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"), index=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("items.id"), index=True)
    assignment_id: Mapped[str | None] = mapped_column(ForeignKey("assignments.id"), index=True)
    skill: Mapped[str] = mapped_column(String(48), index=True)
    response: Mapped[str] = mapped_column(Text)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    correct: Mapped[bool] = mapped_column(Boolean)
    score: Mapped[float] = mapped_column(Float)
    # 1-based index of the first wrong working step (SymPy), if any
    error_step: Mapped[int | None] = mapped_column(Integer)
    feedback: Mapped[str] = mapped_column(Text)
    # The first try on an item is the one that moves the mastery estimate.
    first_try: Mapped[bool] = mapped_column(Boolean)
    time_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class Mastery(Base):
    """What the learner model believes about one skill (plan §4.6): BKT estimate + FSRS review card."""

    __tablename__ = "mastery"
    __table_args__ = (UniqueConstraint("profile_id", "skill"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"), index=True)
    skill: Mapped[str] = mapped_column(String(48))
    p_known: Mapped[float] = mapped_column(Float)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    correct: Mapped[int] = mapped_column(Integer, default=0)
    # 1/0 for the latest first tries (newest last): "vững" is 80% of them (mastery.level)
    recent: Mapped[list | None] = mapped_column(JSON)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # py-fsrs Card.to_dict(); reviewed at most once per budget day
    fsrs: Mapped[dict | None] = mapped_column(JSON)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_day: Mapped[str | None] = mapped_column(String(10))


class DailyUsage(Base):
    """AI turns used per learner per budget day (the day starts at 06:00 Vietnam time)."""

    __tablename__ = "daily_usage"
    __table_args__ = (UniqueConstraint("profile_id", "day"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"), index=True)
    day: Mapped[str] = mapped_column(String(10))  # YYYY-MM-DD
    full_turns: Mapped[int] = mapped_column(Integer, default=0)
    saver_turns: Mapped[int] = mapped_column(Integer, default=0)
    # Handwriting reads (writing pad) and worksheet photos: they don't use AI turns, but have
    # their own daily caps (app.learning.handwriting).
    ink_reads: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    sheet_pages: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Messages read aloud by the server voice (cached audio is free and not counted).
    speech_reads: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)


class Writing(Base):
    """One version of a Ngữ văn writing task and the AI feedback on it (luyện viết).

    A revision is a new row with `parent_id` set to the version it improves. Writing does not
    count toward skill mastery: the feedback is a checklist, not a mark.
    """

    __tablename__ = "writings"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"), index=True)
    # id from hoccung-content/literature/writing_tasks.yaml
    task_id: Mapped[str] = mapped_column(String(48), index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("writings.id"))
    version: Mapped[int] = mapped_column(Integer, default=1)
    text: Mapped[str] = mapped_column(Text)
    word_count: Mapped[int] = mapped_column(Integer)
    # Checks made without AI: words, paragraphs
    checks: Mapped[dict] = mapped_column(JSON, default=dict)
    # {criteria: [{id, level, comment, question}], strength, next_step, spelling: [{wrong, right}]}
    feedback: Mapped[dict] = mapped_column(JSON, default=dict)
    tier: Mapped[str | None] = mapped_column(String(8))
    model: Mapped[str | None] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    reported_wrong: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class ClientError(Base):
    """An error the app or web page met (after its own retries), sent so we can find app bugs and
    network trouble. No personal details: where it happened, an error code, the app version."""

    __tablename__ = "client_errors"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    profile_id: Mapped[str | None] = mapped_column(String(32), index=True)
    platform: Mapped[str] = mapped_column(String(16))  # ios | android | web
    app_version: Mapped[str | None] = mapped_column(String(32))
    where: Mapped[str] = mapped_column(String(64))  # e.g. chat.send, homework.create
    code: Mapped[str] = mapped_column(String(64))  # e.g. network, timeout, http_502
    detail: Mapped[str | None] = mapped_column(String(500))
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    happened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class StarEvent(Base):
    """One star earned for a correct answer. ref says what it was for (item:<id> for a practice or
    homework question, msg:<id> for the tutor's question in chat) so one question gives one star."""

    __tablename__ = "star_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"), index=True)
    source: Mapped[str] = mapped_column(String(16))  # practice | homework | chat
    ref: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    __table_args__ = (UniqueConstraint("profile_id", "ref", name="uq_star_events_profile_ref"),)


class LeagueResult(Base):
    """A learner's place in a finished week of the Giải đấu tuần (written once, when the week closes)."""

    __tablename__ = "league_results"
    __table_args__ = (UniqueConstraint("profile_id", "week"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"), index=True)
    week: Mapped[str] = mapped_column(String(10), index=True)  # 2026-W52
    grade: Mapped[int] = mapped_column(Integer)
    rank: Mapped[int] = mapped_column(Integer)
    size: Mapped[int] = mapped_column(Integer)
    points: Mapped[int] = mapped_column(Integer)
    tier_before: Mapped[int] = mapped_column(Integer)
    tier_after: Mapped[int] = mapped_column(Integer)
    stars: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # rank: places in a group with enough learners; self: a small group, against the learner's last week
    mode: Mapped[str] = mapped_column(String(8), default="rank", server_default="rank")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Mistake(Base):
    """Sổ tay lỗi sai (app/learning/habits.py): a skill the learner got wrong on a first try. One open
    entry per skill; right twice in a row (on first tries, from ready_at on) fixes it."""

    __tablename__ = "mistakes"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"), index=True)
    skill: Mapped[str] = mapped_column(String(48))
    subject: Mapped[str] = mapped_column(String(16))
    # The questions that went wrong (newest last, at most 3)
    items: Mapped[list] = mapped_column(JSON, default=list)
    times: Mapped[int] = mapped_column(Integer, default=1)
    streak: Mapped[int] = mapped_column(Integer, default=0)
    # A day later: the learner tries again once the solution is no longer fresh.
    ready_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fixed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SpeechAudio(Base):
    """A message read aloud by the server voice (app.learning.speech), kept so reading the same
    text again plays at once, sounds the same and costs nothing. key = sha256 of voice + parts."""

    __tablename__ = "speech_audio"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    audio: Mapped[bytes] = mapped_column(LargeBinary)  # MP3, mono
    seconds: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PushDevice(Base):
    """A phone or tablet that gets push notifications (app/account/push.py), for the family whose
    account is signed in on it. The FCM token is replaced when the app sends a new one."""

    __tablename__ = "push_devices"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    family_id: Mapped[str] = mapped_column(ForeignKey("families.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    token: Mapped[str] = mapped_column(String(512), unique=True)
    platform: Mapped[str] = mapped_column(String(16))  # ios | android
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
