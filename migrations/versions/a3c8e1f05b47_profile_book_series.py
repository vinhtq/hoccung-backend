"""profiles.book_series and study_offset: the learner's textbook and where the class is

Revision ID: a3c8e1f05b47
Revises: f1b7d4e92a36
Create Date: 2026-12-21 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3c8e1f05b47"
down_revision: str | Sequence[str] | None = "f1b7d4e92a36"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "profiles", sa.Column("book_series", sa.String(8), nullable=False, server_default="kntt")
    )
    op.add_column("profiles", sa.Column("study_offset", sa.JSON(), nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("profiles", "study_offset")
    op.drop_column("profiles", "book_series")
