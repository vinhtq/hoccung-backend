"""conversations.deleted_at: the learner removes a session from "Gần đây" (soft delete)

Revision ID: b7d2f4a91c08
Revises: a3c8e1f05b47
Create Date: 2026-12-21 14:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7d2f4a91c08"
down_revision: str | Sequence[str] | None = "a3c8e1f05b47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("conversations", "deleted_at")
