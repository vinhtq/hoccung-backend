"""speech_audio (cached server voice) and daily_usage.speech_reads

Revision ID: a7c2e9f41b58
Revises: e6b1c9d48a52
Create Date: 2026-12-23 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c2e9f41b58"
down_revision: str | Sequence[str] | None = "e6b1c9d48a52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("daily_usage", sa.Column("speech_reads", sa.Integer(), nullable=False, server_default="0"))
    op.create_table(
        "speech_audio",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("audio", sa.LargeBinary(), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_speech_audio_created_at", "speech_audio", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_speech_audio_created_at", table_name="speech_audio")
    op.drop_table("speech_audio")
    op.drop_column("daily_usage", "speech_reads")
