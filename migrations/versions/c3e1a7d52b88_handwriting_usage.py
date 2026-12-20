"""handwriting usage (writing-pad reads and worksheet photos per day)

Revision ID: c3e1a7d52b88
Revises: b7c2d9e41f05
Create Date: 2026-12-19 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3e1a7d52b88"
down_revision: str | Sequence[str] | None = "b7c2d9e41f05"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("daily_usage", sa.Column("ink_reads", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("daily_usage", sa.Column("sheet_pages", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("daily_usage", "sheet_pages")
    op.drop_column("daily_usage", "ink_reads")
