"""families.unlimited: test accounts without a daily AI-turn limit

Revision ID: e5a9c3d71f20
Revises: d4f2b8c61a07
Create Date: 2026-12-20 23:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e5a9c3d71f20"
down_revision: str | Sequence[str] | None = "d4f2b8c61a07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("families", sa.Column("unlimited", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("families", "unlimited")
