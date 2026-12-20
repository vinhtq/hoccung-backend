"""messages.first_token_ms / total_ms (how long the learner waited) and client_errors (errors the
app or web page met after its own retries)

Revision ID: c9e4a2d61b35
Revises: b7d2f4a91c08
Create Date: 2026-12-20 22:10:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9e4a2d61b35"
down_revision: str | Sequence[str] | None = "b7d2f4a91c08"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("first_token_ms", sa.Integer(), nullable=True))
    op.add_column("messages", sa.Column("total_ms", sa.Integer(), nullable=True))
    op.create_table(
        "client_errors",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("profile_id", sa.String(32), nullable=True),
        sa.Column("platform", sa.String(16), nullable=False),
        sa.Column("app_version", sa.String(32), nullable=True),
        sa.Column("where", sa.String(64), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("detail", sa.String(500), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("happened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_client_errors_profile_id", "client_errors", ["profile_id"])
    op.create_index("ix_client_errors_created_at", "client_errors", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_client_errors_created_at", "client_errors")
    op.drop_index("ix_client_errors_profile_id", "client_errors")
    op.drop_table("client_errors")
    op.drop_column("messages", "total_ms")
    op.drop_column("messages", "first_token_ms")
