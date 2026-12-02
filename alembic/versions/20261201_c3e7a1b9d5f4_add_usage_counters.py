"""add usage counters

Revision ID: c3e7a1b9d5f4
Revises: a1c5d9e3f7b2
Create Date: 2026-12-01 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3e7a1b9d5f4"
down_revision: str | Sequence[str] | None = "a1c5d9e3f7b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "usage_counters",
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("period", sa.String(), nullable=False),
        sa.Column("used", sa.Integer(), nullable=False),
        sa.CheckConstraint("used >= 0", name=op.f("ck_usage_counters_used")),
        sa.PrimaryKeyConstraint("name", "period", name=op.f("pk_usage_counters")),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("usage_counters")
