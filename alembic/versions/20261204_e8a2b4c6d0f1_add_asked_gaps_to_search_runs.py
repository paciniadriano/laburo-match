"""add asked_gaps to search_runs

Revision ID: e8a2b4c6d0f1
Revises: d7f1a3c5e9b2
Create Date: 2026-12-04 21:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e8a2b4c6d0f1"
down_revision: str | Sequence[str] | None = "d7f1a3c5e9b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Searches made before this asked questions nobody recorded: they start with none.
    op.add_column(
        "search_runs",
        sa.Column(
            "asked_gaps",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("search_runs", "asked_gaps")
