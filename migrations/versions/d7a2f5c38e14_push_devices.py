"""push_devices (push notifications through Firebase Cloud Messaging)

Revision ID: d7a2f5c38e14
Revises: c4d1e8f27a93
Create Date: 2026-12-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d7a2f5c38e14"
down_revision: str | Sequence[str] | None = "c4d1e8f27a93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "push_devices",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("family_id", sa.String(32), sa.ForeignKey("families.id"), nullable=False),
        sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("token", sa.String(512), nullable=False, unique=True),
        sa.Column("platform", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_push_devices_family_id", "push_devices", ["family_id"])
    op.create_index("ix_push_devices_user_id", "push_devices", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_push_devices_user_id", "push_devices")
    op.drop_index("ix_push_devices_family_id", "push_devices")
    op.drop_table("push_devices")
