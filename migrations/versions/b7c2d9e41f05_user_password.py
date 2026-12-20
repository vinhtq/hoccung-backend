"""user password (email + password login for the app)

Revision ID: b7c2d9e41f05
Revises: a41eebc30337
Create Date: 2026-12-18 21:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7c2d9e41f05"
down_revision: str | Sequence[str] | None = "a41eebc30337"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("password_hash", sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "password_hash")
