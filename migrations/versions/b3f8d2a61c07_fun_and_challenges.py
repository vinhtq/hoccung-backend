"""profiles.fun (games, interests), assignments.challenge (parent challenges), the weekly league

Revision ID: b3f8d2a61c07
Revises: a7c2e9f41b58
Create Date: 2026-12-23 21:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b3f8d2a61c07"
down_revision: str | Sequence[str] | None = "a7c2e9f41b58"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("profiles", sa.Column("fun", sa.JSON(), nullable=False, server_default="{}"))
    op.add_column("assignments", sa.Column("challenge", sa.String(120), nullable=True))
    op.add_column("assignments", sa.Column("challenge_done_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("assignments", sa.Column("challenge_seen_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("profiles", sa.Column("league_on", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "league_results",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("profile_id", sa.String(32), sa.ForeignKey("profiles.id"), nullable=False),
        sa.Column("week", sa.String(10), nullable=False),
        sa.Column("grade", sa.Integer(), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("tier_before", sa.Integer(), nullable=False),
        sa.Column("tier_after", sa.Integer(), nullable=False),
        sa.Column("stars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("mode", sa.String(8), nullable=False, server_default="rank"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("profile_id", "week"),
    )
    op.create_index("ix_league_results_profile_id", "league_results", ["profile_id"])
    op.create_index("ix_league_results_week", "league_results", ["week"])


def downgrade() -> None:
    op.drop_table("league_results")
    op.drop_column("profiles", "league_on")
    op.drop_column("assignments", "challenge_seen_at")
    op.drop_column("assignments", "challenge_done_at")
    op.drop_column("assignments", "challenge")
    op.drop_column("profiles", "fun")
