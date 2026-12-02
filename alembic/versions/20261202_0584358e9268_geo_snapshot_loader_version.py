"""geo snapshot loader version

Revision ID: 0584358e9268
Revises: 6a9b91aba2c3
Create Date: 2026-12-02 15:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0584358e9268"
down_revision: str | Sequence[str] | None = "6a9b91aba2c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "geo_snapshot",
        sa.Column("loader_version", sa.Integer(), server_default="1", nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("geo_snapshot", "loader_version")
