"""assignments.deleted_at: the learner or a parent removes a homework set (soft delete)

Revision ID: e6b1c9d48a52
Revises: d3a8f5b27c40
Create Date: 2026-12-23 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e6b1c9d48a52"
down_revision: str | Sequence[str] | None = "d3a8f5b27c40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("assignments", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("assignments", "deleted_at")
