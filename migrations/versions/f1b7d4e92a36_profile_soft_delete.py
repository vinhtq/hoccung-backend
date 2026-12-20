"""profiles.deleted_at: a parent deletes a learner (soft delete, the data is kept)

Revision ID: f1b7d4e92a36
Revises: e5a9c3d71f20
Create Date: 2026-12-21 00:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f1b7d4e92a36"
down_revision: str | Sequence[str] | None = "e5a9c3d71f20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("profiles", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("profiles", "deleted_at")
