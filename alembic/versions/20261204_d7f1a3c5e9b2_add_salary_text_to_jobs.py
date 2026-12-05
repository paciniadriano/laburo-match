"""add salary_text to jobs

Revision ID: d7f1a3c5e9b2
Revises: c3e7a9d1f5b8
Create Date: 2026-12-04 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d7f1a3c5e9b2"
down_revision: str | Sequence[str] | None = "c3e7a9d1f5b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Existing rows get "": the next search that sees them again fills in the real value.
    op.add_column("jobs", sa.Column("salary_text", sa.String(), server_default="", nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("jobs", "salary_text")
