"""mistakes (sổ tay lỗi sai), users.weekly_email / mail_token / weekly_sent (the Sunday email)

Revision ID: c4d1e8f27a93
Revises: b3f8d2a61c07
Create Date: 2026-12-24 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4d1e8f27a93"
down_revision: str | Sequence[str] | None = "b3f8d2a61c07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mistakes",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("profile_id", sa.String(32), sa.ForeignKey("profiles.id"), nullable=False),
        sa.Column("skill", sa.String(48), nullable=False),
        sa.Column("subject", sa.String(16), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("times", sa.Integer(), nullable=False),
        sa.Column("streak", sa.Integer(), nullable=False),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fixed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_mistakes_profile_id", "mistakes", ["profile_id"])
    op.create_index("ix_mistakes_fixed_at", "mistakes", ["fixed_at"])
    with op.batch_alter_table("users") as t:
        t.add_column(sa.Column("weekly_email", sa.Boolean(), nullable=False, server_default=sa.true()))
        t.add_column(sa.Column("mail_token", sa.String(32), nullable=True))
        t.add_column(sa.Column("weekly_sent", sa.String(10), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as t:
        t.drop_column("weekly_sent")
        t.drop_column("mail_token")
        t.drop_column("weekly_email")
    op.drop_index("ix_mistakes_fixed_at", "mistakes")
    op.drop_index("ix_mistakes_profile_id", "mistakes")
    op.drop_table("mistakes")
