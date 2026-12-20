"""mastery: the latest first tries, for "vững" by share of right answers

Revision ID: d4f2b8c61a07
Revises: c3e1a7d52b88
Create Date: 2026-12-20 20:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4f2b8c61a07"
down_revision: str | Sequence[str] | None = "c3e1a7d52b88"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("mastery", sa.Column("recent", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("mastery", "recent")
