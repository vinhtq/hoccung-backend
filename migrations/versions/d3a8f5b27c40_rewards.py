"""rewards: profiles.stars / stickers / fun_effects and star_events (one star per correct answer)

Revision ID: d3a8f5b27c40
Revises: c9e4a2d61b35
Create Date: 2026-12-22 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d3a8f5b27c40"
down_revision: str | Sequence[str] | None = "c9e4a2d61b35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("profiles", sa.Column("stars", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("profiles", sa.Column("stickers", sa.JSON(), nullable=False, server_default="{}"))
    op.add_column("profiles", sa.Column("fun_effects", sa.Boolean(), nullable=True))
    op.create_table(
        "star_events",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("profile_id", sa.String(32), sa.ForeignKey("profiles.id"), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("ref", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("profile_id", "ref", name="uq_star_events_profile_ref"),
    )
    op.create_index("ix_star_events_profile_id", "star_events", ["profile_id"])


def downgrade() -> None:
    op.drop_index("ix_star_events_profile_id", "star_events")
    op.drop_table("star_events")
    op.drop_column("profiles", "fun_effects")
    op.drop_column("profiles", "stickers")
    op.drop_column("profiles", "stars")
