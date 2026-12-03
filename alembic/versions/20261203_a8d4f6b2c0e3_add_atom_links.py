"""add atom_links

Revision ID: a8d4f6b2c0e3
Revises: f2a6c8e4b1d9
Create Date: 2026-12-03 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a8d4f6b2c0e3"
down_revision: str | Sequence[str] | None = "f2a6c8e4b1d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "atom_links",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("atom_key", sa.String(), nullable=False),
        sa.Column("version_hash", sa.String(), nullable=False),
        sa.Column("evidence_hash", sa.String(), nullable=False),
        sa.Column("links", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_atom_links_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "user_id", "atom_key", "version_hash", "evidence_hash", name=op.f("pk_atom_links")
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("atom_links")
